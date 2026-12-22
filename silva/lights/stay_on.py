"""Keep each saved strip on its screen color after Silva closes.

This process is started beside Silva and is not stopped when Silva exits.
Monster Smart Lighting stays the session that can reach the strips.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from silva.config import CONFIG_DIR

_PID = CONFIG_DIR / "lights" / "stay.pid"


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    kernel.CloseHandle(handle)
    return True


def running() -> bool:
    try:
        pid = int(_PID.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return _alive(pid)


def _read_pid() -> int:
    try:
        return int(_PID.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def _exe_name(pid: int) -> str:
    if pid <= 0 or sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return str(buf.value)
    finally:
        kernel.CloseHandle(handle)


def _end_process(pid: int) -> None:
    if pid <= 0 or sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x0001, False, pid)
    if not handle:
        return
    try:
        kernel.TerminateProcess(handle, 0)
    finally:
        kernel.CloseHandle(handle)


def _hidden_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        windowless = exe.with_name("pythonw.exe")
        if windowless.exists():
            return str(windowless)
    return str(exe)


def _wait_until_stopped(pid: int) -> None:
    for _ in range(25):
        if not pid or not _alive(pid):
            return
        time.sleep(0.2)


def _is_python(pid: int) -> bool:
    return Path(_exe_name(pid)).name.lower() in {"python.exe", "pythonw.exe"}


def _spawn_hidden(env: dict | None = None) -> None:
    _PID.parent.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    flags = 0
    startup = None
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    if _tied_to_silva():
        # The light sync belongs to Silva: it stops when Silva closes. When the light program
        # restarts itself, it hands on the same Silva process id.
        run_env["SILVA_PARENT_PID"] = os.environ.get("SILVA_PARENT_PID") or str(os.getpid())
    subprocess.Popen(
        [_hidden_python(), "-m", "silva.lights.stay_on"],
        cwd=str(root),
        creationflags=flags,
        startupinfo=startup,
        close_fds=True,
        env=run_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _tied_to_silva() -> bool:
    """config.json "screen_lights_with_silva": true (default) = the screen lights only run
    while Silva runs. false = the old way: its own program that starts with Windows."""
    try:
        from silva.config import load_config

        return bool(load_config().get("screen_lights_with_silva", True))
    except Exception:
        return True


def _startup_link() -> Path:
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return folder / "Screen lights.lnk"


def _stop_own_autostart() -> None:
    """Take the 'Screen lights' shortcut out of Windows startup (kept in .silva/lights so it
    can be put back), because Silva starts the lights now."""
    link = _startup_link()
    if not link.exists():
        return
    try:
        keep = _PID.parent / "Screen lights.lnk (startup, turned off)"
        _PID.parent.mkdir(parents=True, exist_ok=True)
        os.replace(link, keep)
    except OSError:
        pass


def start_with_silva() -> None:
    """Called when Silva starts: run the screen lights as part of Silva (only if you use them)."""
    if not _tied_to_silva():
        return
    _stop_own_autostart()
    try:
        from silva.lights.match import chroma_saved

        if not chroma_saved():
            return  # screen matching isn't turned on: nothing to run
    except Exception:
        return
    pid = _read_pid()
    if pid and _alive(pid) and _is_python(pid):
        if _parent_of(pid) == os.getpid():
            return  # already running for this Silva
        # a copy that started on its own (old way): hand over to one that belongs to Silva
        restart_background(show=False)
        return
    _spawn_hidden()


def _parent_of(pid: int) -> int:
    try:
        return int((_PID.parent / "stay.parent").read_text(encoding="utf-8").strip() or 0) if pid == _read_pid() else 0
    except (OSError, ValueError):
        return 0


def _watch_silva() -> None:
    """Close the light sync within a few seconds after Silva closes."""
    parent = int(os.environ.get("SILVA_PARENT_PID") or 0)
    if not parent:
        return
    try:
        (_PID.parent / "stay.parent").write_text(str(parent), encoding="utf-8")
    except OSError:
        pass

    def watch() -> None:
        while True:
            time.sleep(5)
            if not _alive(parent):
                os._exit(0)

    threading.Thread(target=watch, name="silva-light-parent", daemon=True).start()


def ensure_background() -> None:
    """Start the screen sync if it is not already running. Leave it running later."""
    pid = _read_pid()
    if pid and _alive(pid):
        # A console Python copy steals the keyboard each time it syncs. Replace it.
        if not _exe_name(pid).lower().endswith("python.exe"):
            return
        _end_process(pid)
        _wait_until_stopped(pid)
    _spawn_hidden()


def restart_background(*, show: bool = False) -> None:
    """Start a fresh sync first, then let the old one leave so the tray stays available."""
    me = os.getpid()
    old = _read_pid()
    extra = {"SILVA_LIGHTS_TAKEOVER": "1"}
    if show or old == me:
        extra["SILVA_LIGHTS_SHOW"] = "1"
    _spawn_hidden(extra)

    def _hand_off() -> None:
        for _ in range(20):
            time.sleep(0.25)
            current = _read_pid()
            if not current or current == me or current == old or not _alive(current):
                continue
            if old == me:
                os._exit(0)
            if old and _alive(old) and _is_python(old):
                _end_process(old)
                _wait_until_stopped(old)
            return

    threading.Thread(target=_hand_off, name="silva-light-restart", daemon=True).start()


def ensure_startup() -> None:
    """Register Screen lights once so Task Manager can turn auto-start on or off.
    Skipped when the lights are tied to Silva (the default): Silva starts them instead."""
    if _tied_to_silva():
        _stop_own_autostart()
        return
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    link = folder / "Screen lights.lnk"
    if not folder.is_dir() or link.exists():
        return
    pythonw = _hidden_python()
    boot = str(Path(__file__).resolve().parent / "boot.pyw")
    repo = str(Path(__file__).resolve().parents[2])
    command = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('" + str(link).replace("'", "''") + "');"
        "$s.TargetPath = '" + pythonw.replace("'", "''") + "';"
        "$s.Arguments = '\"" + boot.replace("'", "''") + "\"';"
        "$s.WorkingDirectory = '" + repo.replace("'", "''") + "';"
        "$s.WindowStyle = 7;"
        "$s.Description = 'Screen lights';"
        "$s.Save()"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", command],
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def _strip_box(strip: dict) -> tuple[int, int, int, int] | None:
    area = strip.get("area") if isinstance(strip.get("area"), dict) else None
    if not area:
        return None
    try:
        box = (int(area["left"]), int(area["top"]), int(area["right"]), int(area["bottom"]))
    except (KeyError, TypeError, ValueError):
        return None
    if box[2] <= box[0] + 3 or box[3] <= box[1] + 3:
        return None
    return box


def _color_moved(previous: str, color: str) -> bool:
    if len(previous) != 7 or len(color) != 7:
        return previous != color
    try:
        gap = sum(abs(int(previous[i : i + 2], 16) - int(color[i : i + 2], 16)) for i in (1, 3, 5))
    except ValueError:
        return True
    return gap >= 18


def _prepare_strips() -> list[dict]:
    from silva.lights.feed import attach_segment, monster_strips, settle_strips
    from silva.lights.match import load_profile

    saved = load_profile()
    found, _problems = monster_strips(force=True)
    strips = settle_strips((found or []) + saved)
    ready = []
    for strip in strips:
        if not _strip_box(strip):
            continue
        row = dict(strip)
        row["power"] = True if row.get("power") is None else bool(row.get("power"))
        row["match"] = "area"
        attach_segment(row)
        ready.append(row)
    return ready


def _ssid_from_netsh(text: str) -> str:
    for line in str(text or "").splitlines():
        if "SSID" not in line or "BSSID" in line:
            continue
        parts = line.split(":", 1)
        if len(parts) == 2 and parts[1].strip():
            return parts[1].strip()
    return ""


def _network_mark() -> str:
    """The Wi-Fi name and this PC's address, so a network change can be seen."""
    ssid = ""
    if sys.platform == "win32":
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            done = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                creationflags=flags,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=False,
                text=True,
                timeout=3,
            )
            ssid = _ssid_from_netsh(done.stdout or "")
        except (OSError, subprocess.TimeoutExpired):
            ssid = ""
    ip = ""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.4)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
    except OSError:
        ip = ""
    return f"{ssid}|{ip}"


def _internet_ready() -> bool:
    """The strips are reached through the internet, so wait until that path answers."""
    try:
        sock = socket.create_connection(("ads-field.aylanetworks.com", 443), timeout=2)
    except OSError:
        return False
    sock.close()
    return True


def _make_grabber(image_grab):
    """Screen capture. mss is about twice as fast as Pillow's ImageGrab on Windows, so use it
    when it's installed; otherwise fall back to ImageGrab."""
    try:
        import mss
        from PIL import Image

        shooter = mss.mss()
        broken = {"mss": False}

        def grab(box):
            if not broken["mss"]:
                try:
                    shot = shooter.grab({"left": box[0], "top": box[1], "width": box[2] - box[0], "height": box[3] - box[1]})
                    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                except Exception:
                    broken["mss"] = True  # fall back to ImageGrab from now on
            if image_grab is None:
                raise RuntimeError("no screen capture")
            return image_grab.grab(bbox=box, all_screens=True)

        return grab
    except Exception:
        if image_grab is None:
            return None
        return lambda box: image_grab.grab(bbox=box, all_screens=True)


def _sync_forever() -> None:
    """Read each saved monitor and send that picture. Do not rescan between frames."""
    from silva.lights.feed import monster_strips, push_segments
    from silva.lights.match import save_profile, segment_colors

    from silva.lights.match import chroma_saved, lights_held_off, lights_should_run, strip_is_held, strip_marker

    try:
        from PIL import ImageGrab
    except Exception:
        ImageGrab = None
    strips: list[dict] = []
    matching = False
    sent: dict[str, str] = {}
    sent_at: dict[str, float] = {}
    busy: dict[str, threading.Thread] = {}
    session = threading.Thread(target=lambda: None)
    next_save = time.time() + 20
    next_session = time.time() + 40
    next_net = 0.0
    online = False
    net_mark = ""
    forced_off = False
    off_sent = 0.0
    quiet_until: dict[str, float] = {}
    failures: dict[str, int] = {}  # sends in a row that didn't go through, per strip
    next_rebuild = 0.0  # look for the strips again at most once a minute
    expected = 0  # the most strips we've had working at once
    try:
        from silva.config import load_config

        fps = float(load_config().get("screen_lights_fps", 4) or 4)
    except Exception:
        fps = 4.0
    frame_gap = 1.0 / max(1.0, min(10.0, fps))  # 4 screen looks a second by default (was about 5)
    grab = _make_grabber(ImageGrab)
    while True:
        if not chroma_saved():
            matching = False
            time.sleep(0.3)
            continue
        now = time.time()
        if now >= next_net:
            next_net = now + 5
            online = _internet_ready()
            mark = _network_mark()
            if mark != net_mark:
                net_mark = mark
                matching = False
                sent.clear()
                sent_at.clear()
        if not online:
            time.sleep(0.5)
            continue
        if not lights_should_run(monitors_on(), lights_held_off()):
            if not strips:
                try:
                    strips = _prepare_strips()
                except Exception:
                    strips = []
            if strips and (not forced_off or time.time() - off_sent >= 5):
                _set_strip_power(strips, False)
                forced_off = True
                off_sent = time.time()
            time.sleep(0.5)
            continue
        if forced_off:
            for strip in strips:
                if not strip_is_held(strip):
                    try:
                        from silva.lights.feed import push_power

                        push_power(strip, True)
                    except Exception:
                        pass
            forced_off = False
            sent.clear()
            sent_at.clear()
        if not matching:
            strips = _prepare_strips()
            sent.clear()
            sent_at.clear()
            matching = True
        if grab is not None:
            for strip in strips:
                if not strip.get("power", True):
                    continue
                ident = strip_marker(strip)
                if strip_is_held(strip):
                    if time.time() - quiet_until.get(ident, 0) >= 5:
                        try:
                            from silva.lights.feed import push_power

                            push_power(strip, False)
                        except Exception:
                            pass
                        quiet_until[ident] = time.time()
                    continue
                if ident in quiet_until:
                    try:
                        from silva.lights.feed import push_power

                        push_power(strip, True)
                    except Exception:
                        pass
                    quiet_until.pop(ident, None)
                    sent.pop(ident, None)
                    sent_at.pop(ident, None)
                box = _strip_box(strip)
                if box is None:
                    continue
                try:
                    image = grab(box)
                    # 90 LEDs don't need 2 million pixels: shrink to about 192 wide first
                    # (much less work for the 90 color averages below).
                    factor = max(1, image.size[0] // 192)
                    if factor > 1:
                        image = image.reduce(factor)
                    colors = segment_colors(image, int(strip.get("ic_count") or 90))
                except Exception:
                    continue
                ident = str(strip.get("device_id") or strip.get("ip") or "")
                signature = "".join(colors)
                due = time.time() - sent_at.get(ident, 0) >= 1.0
                if not due and not _color_moved(sent.get(ident, ""), signature):
                    continue
                worker = busy.get(ident)
                if worker is not None and worker.is_alive():
                    continue
                strip["color"] = colors[len(colors) // 2]
                sent[ident] = signature
                sent_at[ident] = time.time()

                def _send(row: dict = strip, shades: list[str] = colors, key: str = ident) -> None:
                    problem = push_segments(row, shades)
                    failures[key] = failures.get(key, 0) + 1 if problem else 0

                job = threading.Thread(target=_send, name="silva-light-color", daemon=True)
                busy[ident] = job
                job.start()
        now = time.time()
        # Self-repair: a strip that keeps failing, has no picture control, or a missing strip
        # means the connection went stale. Find the strips again (not more than once a minute).
        unhealthy = any(count >= 3 for count in failures.values()) or any(
            not (row.get("properties") or {}).get("pic00") for row in strips
        ) or len(strips) < expected
        expected = max(expected, len(strips))
        if matching and unhealthy and now >= next_rebuild:
            next_rebuild = now + 60
            failures.clear()
            matching = False  # next loop rebuilds the strip list from a fresh look
        if strips and now >= next_save:
            try:
                save_profile(strips)
            except Exception:
                pass
            next_save = now + 20
        if now >= next_session and not session.is_alive():
            # Only re-read the Monster app when the session is missing. Reading it every
            # 40 seconds scanned up to 256 MB of its memory each time for no reason.
            next_session = now + 120

            def _refresh() -> None:
                try:
                    from silva.lights.feed import has_session

                    if not has_session():
                        monster_strips(force=True)
                except Exception:
                    pass

            session = threading.Thread(target=_refresh, name="silva-light-session", daemon=True)
            session.start()
        time.sleep(frame_gap)


def _hide_console() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 0)


_OPEN = threading.Event()
_UI_LOCK = threading.Lock()
_UI_STARTED = False
_MONITORS_ON = True
_MON_LOCK = threading.Lock()


def monitors_on() -> bool:
    with _MON_LOCK:
        return _MONITORS_ON


def note_monitors(on: bool) -> None:
    global _MONITORS_ON
    with _MON_LOCK:
        _MONITORS_ON = bool(on)


def _set_strip_power(strips: list[dict], on: bool) -> None:
    from silva.lights.feed import push_power

    for strip in strips:
        try:
            push_power(strip, on)
        except Exception:
            pass


def _request_window() -> None:
    """The user clicked the tray icon. That is the only time the window opens."""
    global _UI_STARTED
    _OPEN.set()
    with _UI_LOCK:
        if _UI_STARTED:
            return
        _UI_STARTED = True
    threading.Thread(target=_ui_loop, name="silva-light-window", daemon=True).start()


def _ui_loop() -> None:
    import tkinter as tk

    from silva.gui.light_popup import present_on

    root = tk.Tk()
    root.overrideredirect(True)
    root.withdraw()

    def pump() -> None:
        if _OPEN.is_set():
            _OPEN.clear()
            present_on(root)
        root.after(150, pump)

    root.after(0, pump)
    root.mainloop()


def _tray_loop() -> None:
    """A tray icon only. The message window is never shown and never takes the keyboard."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    WM_APP = 0x8000
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_DESTROY = 0x0002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002

    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    WM_POWERBROADCAST = 0x0218
    PBT_APMSUSPEND = 0x0004
    PBT_POWERSETTINGCHANGE = 0x8013

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

    class POWERBROADCAST_SETTING(ctypes.Structure):
        _fields_ = [
            ("PowerSetting", GUID),
            ("DataLength", wintypes.DWORD),
            ("Data", wintypes.DWORD),
        ]

    def wnd_proc(hwnd, message, wparam, lparam):
        if message == WM_APP and (int(lparam) & 0xFFFF) in {WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP}:
            _request_window()
            return 0
        if message == WM_POWERBROADCAST:
            event = int(wparam)
            if event == PBT_APMSUSPEND:
                note_monitors(False)
                return 1
            if event == PBT_POWERSETTINGCHANGE and lparam:
                setting = ctypes.cast(lparam, ctypes.POINTER(POWERBROADCAST_SETTING)).contents
                if int(setting.DataLength) >= 4:
                    note_monitors(int(setting.Data) != 0)
                return 1
        if message == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    callback = WNDPROC(wnd_proc)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    instance = kernel32.GetModuleHandleW(None)
    window_class = WNDCLASSW()
    window_class.lpfnWndProc = callback
    window_class.hInstance = instance
    window_class.lpszClassName = "SilvaLightSync"
    user32.RegisterClassW(ctypes.byref(window_class))
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    hwnd = user32.CreateWindowExW(
        0,
        "SilvaLightSync",
        "Screen lights",
        0,
        0,
        0,
        0,
        0,
        wintypes.HWND(-3),
        None,
        instance,
        None,
    )
    if not hwnd:
        while True:
            time.sleep(30)
    import uuid

    display_guid = GUID.from_buffer_copy(uuid.UUID("6fe69556-704a-47a0-8f24-c28d936fda47").bytes_le)
    user32.RegisterPowerSettingNotification.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), wintypes.DWORD]
    user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
    user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(display_guid), 0)
    data = NOTIFYICONDATAW()
    data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    data.hWnd = hwnd
    data.uID = 2
    data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    data.uCallbackMessage = WM_APP
    data.hIcon = user32.LoadIconW(None, ctypes.c_void_p(32512))
    data.szTip = "Screen lights. Click to open."
    shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data))
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))


def main() -> None:
    try:
        from silva.com_guard import install_com_guard

        install_com_guard()
    except Exception:
        pass
    _hide_console()
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    takeover = os.environ.get("SILVA_LIGHTS_TAKEOVER") == "1"
    show = os.environ.get("SILVA_LIGHTS_SHOW") == "1"
    existing = _read_pid()
    if not takeover and existing and existing != os.getpid() and _alive(existing) and _is_python(existing):
        return
    _PID.parent.mkdir(parents=True, exist_ok=True)
    _PID.write_text(str(os.getpid()), encoding="utf-8")
    if show:
        _request_window()
    _watch_silva()
    try:
        ensure_startup()
    except Exception:
        pass
    try:
        from silva.lights.chroma import load_saved

        load_saved()
    except Exception:
        pass
    threading.Thread(target=_sync_forever, name="silva-light-sync", daemon=True).start()
    try:
        _tray_loop()
    except Exception:
        while True:
            time.sleep(30)


if __name__ == "__main__":
    main()
