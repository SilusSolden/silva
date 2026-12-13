"""Learn the game that is playing, including owned DLC, and stay quiet.

She reads the open launcher's library, skims public pages once, and saves it.
She speaks only when asked, or when a developer update is inside two days.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import log_error, log_info

STORE_FILE = CONFIG_DIR / "game_library.json"
SCAN_SECONDS = 180.0
RELEASE_WINDOW = timedelta(hours=48)

_LAUNCHER_EXES = {
    "steam.exe": "steam",
    "steamwebhelper.exe": "steam",
    "epicgameslauncher.exe": "epic",
    "galaxyclient.exe": "gog",
    "battle.net.exe": "battlenet",
    "upc.exe": "ubisoft",
    "eadesktop.exe": "ea",
    "riotclientservices.exe": "riot",
}

_SKIP_EXES = frozenset(
    {
        "python.exe",
        "pythonw.exe",
        "cmd.exe",
        "powershell.exe",
        "windowsterminal.exe",
        "explorer.exe",
        "searchhost.exe",
        "shellexperiencehost.exe",
        "applicationframehost.exe",
        "discord.exe",
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "voicemod.exe",
        "streamdeck.exe",
        "obs64.exe",
        "obs.exe",
        "vtubestudio.exe",
        "vtube-studio.exe",
    }
)

_ASK_RE = re.compile(
    r"\b(?:what game am i playing|what am i playing|what dlc|which dlc|my dlc|owned dlc|dlc do i|"
    r"tell me about (?:the |this )?game|about this game|game i am playing|"
    r"any updates? (?:for|on) (?:the |this )?game|game updates?)\b",
    re.I,
)
_PLAYING_RE = re.compile(
    r"\b(?:"
    r"what(?: game)? (?:am i|i am|im) playing(?: right now)?"
    r"|which game (?:am i|i am|im) playing(?: right now)?"
    r"|what game is (?:running|open|active)"
    r"|(?:see|tell me) what game (?:am i|i am|im) playing(?: right now)?"
    r")\b",
    re.I,
)
_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


def _load() -> dict:
    if not STORE_FILE.exists():
        return {"games": {}, "last_scan": 0}
    try:
        data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"games": {}, "last_scan": 0}
    if not isinstance(data, dict):
        return {"games": {}, "last_scan": 0}
    data.setdefault("games", {})
    return data


def _save(data: dict) -> None:
    STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _acf_value(text: str, key: str) -> str:
    match = re.search(rf'"{re.escape(key)}"\s+"([^"]*)"', text)
    return match.group(1).strip() if match else ""


def parse_app_manifest(text: str) -> dict:
    depots = re.findall(r'"(\d{3,})"\s*\{', text)
    appid = _acf_value(text, "appid")
    return {
        "appid": appid,
        "name": _acf_value(text, "name"),
        "installdir": _acf_value(text, "installdir"),
        "depots": [item for item in depots if item != appid],
    }


def parse_library_paths(text: str) -> list[str]:
    return re.findall(r'"path"\s+"([^"]+)"', text)


def steam_root() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            raw, _kind = winreg.QueryValueEx(key, "SteamPath")
    except OSError:
        return None
    path = Path(str(raw))
    return path if path.is_dir() else None


def installed_steam_games(root: Path | None = None) -> list[dict]:
    root = root or steam_root()
    if root is None:
        return []
    folders = [root]
    library_file = root / "steamapps" / "libraryfolders.vdf"
    if library_file.is_file():
        try:
            for raw in parse_library_paths(library_file.read_text(encoding="utf-8", errors="replace")):
                folder = Path(raw.replace("\\\\", "\\"))
                if folder.is_dir():
                    folders.append(folder)
        except OSError:
            pass
    games: list[dict] = []
    seen: set[str] = set()
    for folder in folders:
        apps = folder / "steamapps"
        if not apps.is_dir():
            continue
        for manifest in apps.glob("appmanifest_*.acf"):
            try:
                parsed = parse_app_manifest(manifest.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            appid = parsed.get("appid") or ""
            if not appid or appid in seen or not parsed.get("name"):
                continue
            seen.add(appid)
            install = apps / "common" / str(parsed.get("installdir") or "")
            games.append(
                {
                    "service": "steam",
                    "appid": appid,
                    "name": parsed["name"],
                    "installdir": str(install),
                    "owned_dlc": [f"depot {item}" for item in parsed.get("depots") or []],
                }
            )
    return games


def installed_epic_games() -> list[dict]:
    root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    if not root.is_dir():
        return []
    items: list[dict] = []
    for path in root.glob("*.item"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        name = str(data.get("DisplayName") or "").strip()
        if not name:
            continue
        items.append(
            {
                "service": "epic",
                "appid": str(data.get("AppName") or name),
                "name": name,
                "installdir": str(data.get("InstallLocation") or ""),
                "parent": str(data.get("MainGameAppName") or ""),
            }
        )
    games: list[dict] = []
    for item in items:
        if item["parent"]:
            continue
        dlc = [other["name"] for other in items if other["parent"] and other["parent"] == item["appid"]]
        games.append(
            {
                "service": "epic",
                "appid": item["appid"],
                "name": item["name"],
                "installdir": item["installdir"],
                "owned_dlc": dlc,
            }
        )
    return games


def match_installed_game(exe: str, games: list[dict]) -> dict | None:
    lowered = str(exe or "").replace("/", "\\").lower()
    if not lowered:
        return None
    best = None
    best_len = -1
    for game in games:
        folder = str(game.get("installdir") or "").replace("/", "\\").lower().rstrip("\\")
        if folder and lowered.startswith(folder) and len(folder) > best_len:
            best = game
            best_len = len(folder)
    return best


def playing_mode(title: str) -> str:
    lowered = str(title or "").lower()
    if "online" in lowered:
        return "online"
    if any(word in lowered for word in ("story mode", "singleplayer", "single player", "offline")):
        return "story"
    return ""


def dual_modes(name: str, summary: str) -> list[str]:
    """Online and story notes when the game actually has both."""
    blob = f"{name} {summary}".lower()
    if "grand theft auto" in blob or re.search(r"\bgta\b", blob):
        return ["online", "story"]
    has_online = "online" in blob or "multiplayer" in blob
    has_story = any(word in blob for word in ("story", "singleplayer", "single player", "offline", "campaign"))
    if has_online and has_story:
        return ["online", "story"]
    return []


def match_running_game(processes: list[dict], games: list[dict]) -> tuple[dict, dict] | None:
    """Pick the installed game Task Manager is running. Foreground wins."""
    found: list[tuple[dict, dict]] = []
    for process in processes:
        exe = str(process.get("exe") or "")
        exe_name = Path(exe).name.lower()
        title = str(process.get("title") or "")
        if not exe_name or exe_name in _SKIP_EXES or exe_name in _LAUNCHER_EXES:
            continue
        if "vtube" in exe_name or "vtube" in title.lower():
            continue
        game = match_installed_game(exe, games)
        if game is None:
            continue
        found.append((game, process))
    if not found:
        return None
    for game, process in found:
        if process.get("foreground"):
            return game, process
    return found[0]


def foreground_process() -> dict | None:
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    title_buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title_buf, length + 1)
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    access = 0x1000
    handle = kernel32.OpenProcess(access, False, pid.value)
    exe = ""
    if handle:
        try:
            size = ctypes.c_ulong(32768)
            path_buf = ctypes.create_unicode_buffer(size.value)
            kernel32.QueryFullProcessImageNameW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_ulong),
            ]
            kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int
            if kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                exe = path_buf.value
        finally:
            kernel32.CloseHandle(handle)
    return {"hwnd": int(hwnd), "title": title_buf.value, "exe": exe, "pid": int(pid.value)}


def task_manager_processes() -> list[dict]:
    """Visible programs Task Manager would list, with the executable path."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    foreground = int(user32.GetForegroundWindow() or 0)
    found: list[dict] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _enum(hwnd, _lparam):
        window = foreground_process_from_hwnd(int(hwnd))
        if window and window.get("exe"):
            window["foreground"] = int(hwnd) == foreground
            found.append(window)
        return True

    user32.EnumWindows(_enum, 0)
    return found


def foreground_process_from_hwnd(hwnd: int) -> dict | None:
    if sys.platform != "win32" or not hwnd:
        return None
    user32 = ctypes.windll.user32
    if not user32.IsWindowVisible(hwnd):
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    title_buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title_buf, length + 1)
    if not str(title_buf.value or "").strip():
        return None
    kernel32 = ctypes.windll.kernel32
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    access = 0x1000
    handle = kernel32.OpenProcess(access, False, pid.value)
    exe = ""
    if handle:
        try:
            size = ctypes.c_ulong(32768)
            path_buf = ctypes.create_unicode_buffer(size.value)
            kernel32.QueryFullProcessImageNameW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_ulong),
            ]
            kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int
            if kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                exe = path_buf.value
        finally:
            kernel32.CloseHandle(handle)
    if not exe:
        return None
    return {"hwnd": int(hwnd), "title": title_buf.value, "exe": exe, "pid": int(pid.value)}


def _service_open(names: set[str]) -> str:
    for exe, service in _LAUNCHER_EXES.items():
        if exe in names:
            return service
    return ""


def running_exe_names() -> set[str]:
    if sys.platform != "win32":
        return set()
    try:
        import subprocess

        completed = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    names: set[str] = set()
    for line in completed.stdout.splitlines():
        parts = [part.strip('"') for part in line.split('","')]
        if parts and parts[0]:
            names.add(parts[0].lower())
    return names


def _skim(name: str) -> tuple[str, str]:
    from silva.commands.visual_guide_search import search_snippets

    info = search_snippets(f"{name} video game overview", max_results=3)
    updates = search_snippets(f"{name} upcoming update release date", max_results=3)
    info_text = " ".join(str(item.get("snippet") or "") for item in info)[:500].strip()
    update_text = " ".join(str(item.get("snippet") or "") for item in updates)[:500].strip()
    return info_text, update_text


def release_is_soon(text: str, now: datetime | None = None) -> bool:
    stamp = now or datetime.now()
    lowered = str(text or "").lower()
    if not lowered:
        return False
    if any(word in lowered for word in ("today", "tonight", "tomorrow")):
        return True
    for match in re.finditer(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?", lowered):
        month = _MONTHS[match.group(1)[:3]]
        day = int(match.group(2))
        year = int(match.group(3) or stamp.year)
        try:
            found = datetime(year, month, day)
        except ValueError:
            continue
        if stamp - timedelta(days=1) <= found <= stamp + RELEASE_WINDOW:
            return True
    return False


def _glance_steam(appid: str, hwnd: int) -> None:
    if not appid:
        return

    def _run() -> None:
        try:
            os.startfile(f"steam://nav/games/details/{appid}")
        except OSError:
            return
        if hwnd and sys.platform == "win32":
            time.sleep(1.2)
            try:
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    threading.Thread(target=_run, name="silva-game-glance", daemon=True).start()


def learn_playing_game(*, snapshot: dict | None = None, games: list[dict] | None = None, skim=None, glance=True) -> dict | None:
    """Save the foreground game. Returns the record. Does not speak."""
    window = snapshot if snapshot is not None else foreground_process()
    if not window:
        return None
    exe = str(window.get("exe") or "")
    exe_name = Path(exe).name.lower()
    title = str(window.get("title") or "")
    if not exe_name or exe_name in _SKIP_EXES or exe_name in _LAUNCHER_EXES:
        return None
    if "vtube" in exe_name or "vtube" in title.lower():
        return None
    library = games if games is not None else installed_steam_games() + installed_epic_games()
    game = match_installed_game(exe, library)
    if game is None:
        title = re.sub(r"\s+", " ", str(window.get("title") or "")).strip()
        if len(title) < 3:
            return None
        game = {"service": "window", "appid": exe_name, "name": title, "installdir": exe, "owned_dlc": []}
    data = _load()
    key = f"{game.get('service')}:{game.get('appid') or game.get('name')}"
    current = dict(data["games"].get(key) or {})
    fresh = not current.get("summary")
    summary = str(current.get("summary") or "")
    update_note = str(current.get("update_note") or "")
    if fresh:
        try:
            reader = skim or _skim
            summary, update_note = reader(str(game.get("name") or ""))
        except Exception as exc:
            log_error("Game skim failed", exc=exc)
    modes = dict(current.get("modes") or {})
    reader = skim or _skim
    for mode in dual_modes(str(game.get("name") or ""), summary):
        if str(modes.get(mode) or "").strip():
            continue
        try:
            mode_summary, _mode_note = reader(f"{game.get('name') or ''} {mode} mode")
        except Exception as exc:
            log_error("Game mode skim failed", exc=exc)
            mode_summary = ""
        if str(mode_summary or "").strip():
            modes[mode] = str(mode_summary).strip()
    record = {
        "service": game.get("service") or "",
        "appid": game.get("appid") or "",
        "name": game.get("name") or "",
        "owned_dlc": list(game.get("owned_dlc") or []),
        "summary": summary,
        "update_note": update_note,
        "modes": modes,
        "active_mode": playing_mode(str(window.get("title") or "")),
        "learned_at": current.get("learned_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "announced_release": bool(current.get("announced_release")),
        "glanced": bool(current.get("glanced")),
    }
    data["games"][key] = record
    data["current"] = key
    _save(data)
    log_info(f"Game library saved {record['name']} ({record['service']})")
    if glance and record["service"] == "steam" and not record["glanced"]:
        record["glanced"] = True
        data["games"][key] = record
        _save(data)
        _glance_steam(str(record.get("appid") or ""), int(window.get("hwnd") or 0))
    return record


def refresh_update_note(name: str, note: str) -> None:
    data = _load()
    key = str(data.get("current") or "")
    record = dict(data["games"].get(key) or {})
    if not record or record.get("name") != name:
        return
    record["update_note"] = note
    if not release_is_soon(note):
        record["announced_release"] = False
    data["games"][key] = record
    _save(data)


def due_release_line(now: datetime | None = None) -> str | None:
    data = _load()
    key = str(data.get("current") or "")
    record = data["games"].get(key) or {}
    note = str(record.get("update_note") or "")
    if not note or record.get("announced_release"):
        return None
    if not release_is_soon(note, now):
        return None
    record["announced_release"] = True
    data["games"][key] = record
    _save(data)
    name = str(record.get("name") or "the game")
    short = note[:220].rsplit(" ", 1)[0] if len(note) > 220 else note
    return f"An update for {name} is about to be released. {short}"


_OWNED_CACHE: dict = {"at": 0.0, "games": []}


def _flat_title(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()


def cached_owned_games(loader=None) -> list[dict]:
    if loader is not None:
        return list(loader())
    now = time.time()
    if _OWNED_CACHE["games"] and now - float(_OWNED_CACHE["at"]) < 120:
        return list(_OWNED_CACHE["games"])
    games = installed_steam_games() + installed_epic_games()
    _OWNED_CACHE["at"] = now
    _OWNED_CACHE["games"] = games
    return games


def match_owned_title(text: str, games: list[dict]) -> dict | None:
    hay = f" {_flat_title(text)} "
    best = None
    best_len = 3
    for game in games:
        title = _flat_title(game.get("name") or "")
        if len(title) <= best_len:
            continue
        if f" {title} " in hay and len(title) > best_len:
            best = game
            best_len = len(title)
    return best


def mentions_owned_game(text: str, games: list[dict] | None = None) -> bool:
    raw = str(text or "")
    if not re.search(r"\b(?:tell me|about|info|information|what|anything|describe|explain|learned)\b", raw, re.I):
        return False
    library = games if games is not None else cached_owned_games()
    return match_owned_title(raw, library) is not None


def answer_owned_game(text: str, games: list[dict] | None = None, skim=None) -> str | None:
    """Answer about a game they own even when that game was never the one running."""
    raw = str(text or "")
    if re.search(r"\bhow (?:do|to|can)\b", raw, re.I):
        return None
    if not re.search(r"\b(?:tell me|about|info|information|what|anything|describe|explain|learned)\b", raw, re.I):
        return None
    library = games if games is not None else cached_owned_games()
    game = match_owned_title(raw, library)
    if game is None:
        return None
    data = _load()
    key = f"{game.get('service')}:{game.get('appid') or game.get('name')}"
    record = dict(data["games"].get(key) or {})
    summary = str(record.get("summary") or "").strip()
    update_note = str(record.get("update_note") or "")
    if not summary:
        try:
            reader = skim or _skim
            summary, update_note = reader(str(game.get("name") or ""))
        except Exception as exc:
            log_error("Owned game skim failed", exc=exc)
            summary = ""
        record = {
            "service": game.get("service") or "",
            "appid": game.get("appid") or "",
            "name": game.get("name") or "",
            "owned_dlc": list(game.get("owned_dlc") or record.get("owned_dlc") or []),
            "summary": summary,
            "update_note": update_note,
            "learned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "announced_release": False,
            "glanced": False,
        }
        data["games"][key] = record
        _save(data)
        log_info(f"Owned game looked up without a running session: {record['name']}")
    name = str(record.get("name") or game.get("name") or "that game")
    if not summary:
        return f"You own {name}. I could not pull a description just now."
    return f"You own {name}. {summary[:400]}"


def asks_playing_now(text: str) -> bool:
    """True when they want the game that is open, including speech-to-text 'im'."""
    cleaned = str(text or "").lower().replace("'", "")
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return bool(cleaned and _PLAYING_RE.search(cleaned))


def answer_playing_now(text: str, processes: list[dict] | None = None, games: list[dict] | None = None, skim=None) -> str | None:
    """Name the game Task Manager is running, then store its notes, including both modes."""
    if not asks_playing_now(text):
        return None
    library = games if games is not None else cached_owned_games()
    running = processes if processes is not None else task_manager_processes()
    matched = match_running_game(running, library)
    if matched is None:
        return "I checked Task Manager and I do not see one of your installed games running."
    game, process = matched
    record = learn_playing_game(snapshot=process, games=library, skim=skim, glance=False)
    name = str((record or game).get("name") or "that game")
    mode = playing_mode(str(process.get("title") or ""))
    modes = dict((record or {}).get("modes") or {})
    if mode == "online":
        where = " You are in online mode."
    elif mode == "story":
        where = " You are in story mode."
    elif "online" in modes and "story" in modes:
        where = " I cannot see online or story from the window, so I saved notes for both."
    else:
        where = ""
    saved = ""
    if "online" in modes and "story" in modes:
        saved = " Notes for online and story mode are ready when you ask."
    return f"You are playing {name}.{where}{saved}"


def _mode_answer(record: dict, text: str) -> str | None:
    modes = record.get("modes") if isinstance(record.get("modes"), dict) else {}
    lowered = str(text or "").lower()
    name = str(record.get("name") or "that game")
    if any(word in lowered for word in ("online", "multiplayer")) and modes.get("online"):
        return f"Online mode for {name}. {str(modes['online'])[:400]}"
    if any(word in lowered for word in ("story", "singleplayer", "single player", "offline")) and modes.get("story"):
        return f"Story mode for {name}. {str(modes['story'])[:400]}"
    return None


def answer_saved_game(text: str) -> str | None:
    raw = str(text or "")
    if re.search(r"\bhow (?:do|to|can)\b", raw, re.I):
        return None
    data = _load()
    key = str(data.get("current") or "")
    record = data["games"].get(key) or {}
    if record:
        mode_line = _mode_answer(record, text)
        if mode_line:
            return mode_line
    if not _ASK_RE.search(raw):
        return None
    if not record:
        return "I do not have a game saved yet. Start one and I will read it in the background."
    name = str(record.get("name") or "that game")
    lowered = str(text or "").lower()
    if "dlc" in lowered or "add-on" in lowered or "addon" in lowered:
        owned = [str(item) for item in record.get("owned_dlc") or []]
        if not owned:
            return f"I did not find extra owned DLC for {name} in the launcher library."
        shown = ", ".join(owned[:8])
        return f"Owned add-ons I found for {name}: {shown}."
    if "update" in lowered:
        note = str(record.get("update_note") or "").strip()
        if not note:
            return f"I have not seen a developer update note for {name} yet."
        return f"Here is the latest update note I saved for {name}. {note[:400]}"
    summary = str(record.get("summary") or "").strip()
    service = str(record.get("service") or "the launcher")
    if not summary:
        return f"You are on {name} through {service}. I am still reading about it."
    return f"You are on {name} through {service}. {summary[:400]}"


def tick_game_library(*, snapshot: dict | None = None, games: list[dict] | None = None, skim=None, glance: bool = True) -> str | None:
    """Background pass. Returns speech only for a release inside two days."""
    data = _load()
    now = time.time()
    if snapshot is None and now - float(data.get("last_scan") or 0) < SCAN_SECONDS:
        return due_release_line()
    data["last_scan"] = now
    _save(data)
    try:
        launcher_open = False
        if snapshot is None:
            launcher_open = bool(_service_open(running_exe_names()))
        learn_playing_game(
            snapshot=snapshot,
            games=games,
            skim=skim,
            glance=bool(glance and snapshot is None and launcher_open),
        )
    except Exception as exc:
        log_error("Game library scan failed", exc=exc)
    return due_release_line()
