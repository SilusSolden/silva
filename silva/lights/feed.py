"""Send power, brightness, or the screen picture to each Monster strip the app already has.

The strips are separate devices. A chosen color is one property update.
A screen match writes the app's per-LED picture, which is the multi-color control.
"""

from __future__ import annotations

import base64
import colorsys
import json
import re
import threading
import time
import urllib.error
import urllib.request

_ADS = "https://ads-field.aylanetworks.com/apiv1"
_LOCK = threading.Lock()
_CACHE_AT = 0.0
_CACHE_TOKEN = ""
_CACHE_ROWS: list[dict] = []
_PROP_NAMES = ("power", "brightness", "color_select", "color_saturation", "color_bright", "mode")
_SEGMENT_NAMES = ("pic00", "per_ic_pat", "mode")
# These two strips stay separate even when a scan only answers for one of them.
_PAIR = (
    ("RGBIC Flow Light Strip 3m", "AC000W035778155"),
    ("Xtreme RGBIC 1.2", "AC000W036318530"),
)


def rgb_int(color: str) -> int:
    """The strip stores one color as 0xRRGGBB. 16711680 is red. A hue of 0 is off."""
    text = str(color or "").lstrip("#")
    if len(text) != 6:
        return 0
    try:
        red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return 0
    return (red << 16) | (green << 8) | blue


def power_on(strip: dict) -> bool:
    """A missing power flag stays on. Only an explicit off turns the strip off."""
    if "power" not in strip or strip.get("power") is None:
        return True
    return bool(strip.get("power"))


def hsv_from_hex(color: str) -> tuple[int, int, int]:
    text = str(color or "").lstrip("#")
    if len(text) != 6:
        return 0, 0, 100
    try:
        red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return 0, 0, 100
    hue, sat, val = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    return int(round(hue * 360)) % 360, int(round(sat * 100)), int(round(val * 100))


def datapoint_body(value) -> bytes:
    return json.dumps({"datapoint": {"value": value}}).encode("utf-8")


def segment_body(colors: list[str], brightness: int = 100) -> str:
    """The per-LED picture the RGB control stores: each color is e4, red, green, blue."""
    raw = bytearray()
    for color in colors:
        text = str(color or "").lstrip("#")
        try:
            red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
        except (ValueError, IndexError):
            red = green = blue = 0
        raw.extend((0xE4, red & 255, green & 255, blue & 255))
    encoded = base64.b64encode(bytes(raw)).decode("ascii")
    return json.dumps(
        {
            "n": "screen",
            "b": max(1, min(100, int(brightness or 100))),
            "v": "2.1",
            "reset": False,
            "ca_b64": encoded,
        },
        separators=(",", ":"),
    )


def commands_for(strip: dict, *, power: bool | None = None, color: str = "", brightness: int | None = None) -> list[tuple[str, object]]:
    """One value per property. A chosen color stays a single color."""
    props = strip.get("properties") if isinstance(strip.get("properties"), dict) else {}
    commands: list[tuple[str, object]] = []
    if power is not None and props.get("power"):
        commands.append((str(props["power"]), 1 if power else 0))
    if brightness is not None and props.get("brightness"):
        commands.append((str(props["brightness"]), max(1, min(100, int(brightness)))))
    if color and props.get("color_select"):
        if props.get("mode"):
            commands.append((str(props["mode"]), "color"))
        commands.append((str(props["color_select"]), rgb_int(color)))
    return commands


def devices_from_text(text: str) -> list[dict]:
    """Every strip named in the Monster app's device list, kept apart by serial."""
    raw = str(text or "")
    by_dsn: dict[str, dict] = {}
    patterns = (
        re.compile(
            r'"product_name"\s*:\s*"(?P<name>[^"]+)"[^}]{0,400}"dsn"\s*:\s*"(?P<dsn>AC[0-9A-Z]+)"',
            re.I,
        ),
        re.compile(
            r'"dsn"\s*:\s*"(?P<dsn>AC[0-9A-Z]+)"[^}]{0,400}"product_name"\s*:\s*"(?P<name>[^"]+)"',
            re.I,
        ),
    )
    for pattern in patterns:
        for match in pattern.finditer(raw):
            dsn = match.group("dsn")
            name = " ".join(match.group("name").split())
            if not dsn or not name:
                continue
            row = by_dsn.setdefault(dsn, {"dsn": dsn, "name": name, "properties": {}})
            row["name"] = name or row["name"]
    for name, dsn in _PAIR:
        if name not in raw and dsn not in raw:
            continue
        if any(row["name"] == name or row["dsn"] == dsn for row in by_dsn.values()):
            continue
        by_dsn[dsn] = {"dsn": dsn, "name": name, "properties": {}}
    prop = re.compile(
        r'"key"\s*:\s*(\d+)\s*,\s*"device_key"\s*:\s*(\d+)\s*,\s*"product_name"\s*:\s*"([^"]+)"[\s\S]{0,160}?'
        r'"display_name"\s*:\s*"(' + "|".join(_PROP_NAMES) + r')"',
        re.I,
    )
    for key, _device_key, product, name in prop.findall(raw):
        product = " ".join(product.split())
        for row in by_dsn.values():
            if row["name"] == product:
                row["properties"][name] = str(key)
    strips = []
    for dsn, row in by_dsn.items():
        strips.append({
            "ip": dsn,
            "port": 0,
            "name": row["name"],
            "device_id": dsn,
            "source": "monster",
            "properties": dict(row["properties"]),
            "online": True,
        })
    strips.sort(key=lambda item: item["name"])
    return strips


def session_token(text: str) -> str:
    raw = str(text or "")
    for pattern in (
        r'access_token["\s:=]+([A-Za-z0-9._+/=-]{20,})',
        r'accessToken["\s:=]+([A-Za-z0-9._+/=-]{20,})',
        r'auth_token["\s:=]+([A-Za-z0-9._+/=-]{20,})',
        r'Chroma Token\s*:\s*([A-Za-z0-9._+/=-]{20,})',
    ):
        match = re.search(pattern, raw)
        if not match:
            continue
        token = match.group(1).strip("._-")
        if len(token) < 20 or "__" in token:
            continue
        return token
    return ""


def _monster_pid() -> int:
    """The open Monster app, found in this process so no console window appears."""
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel.Process32FirstW.restype = wintypes.BOOL
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel.Process32NextW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return 0
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel.Process32FirstW(snap, ctypes.byref(entry)):
            return 0
        while True:
            if str(entry.szExeFile).lower() == "monster smart lighting.exe":
                return int(entry.th32ProcessID)
            if not kernel.Process32NextW(snap, ctypes.byref(entry)):
                return 0
    finally:
        kernel.CloseHandle(snap)


def _app_open() -> bool:
    return _monster_pid() > 0


def _app_text() -> str:
    import ctypes
    from ctypes import wintypes

    pid = _monster_pid()
    if not pid:
        return ""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class MEMORY_BASIC_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", wintypes.DWORD),
            ("PartitionId", wintypes.WORD),
            ("RegionSize", ctypes.c_size_t),
            ("State", wintypes.DWORD),
            ("Protect", wintypes.DWORD),
            ("Type", wintypes.DWORD),
        ]

    kernel.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t]
    kernel.VirtualQueryEx.restype = ctypes.c_size_t
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel.ReadProcessMemory.restype = wintypes.BOOL
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x0410, False, pid)
    if not handle:
        return ""
    needles = (
        b"AC000W035778155",
        b"AC000W036318530",
        b"RGBIC Flow Light Strip 3m",
        b"Xtreme RGBIC 1.2",
        b'"display_name":"power"',
        b'"display_name":"color_select"',
        b'"display_name":"brightness"',
        b'"display_name":"mode"',
        b'"access_token":"',
        b'"access_token": "',
        b'"accessToken":"',
        b'"accessToken": "',
        b"access_token=",
        b"auth_token ",
        b"Authorization: auth_token",
        b"Chroma Token",
    )
    session_needles = {
        b'"access_token":"',
        b'"access_token": "',
        b'"accessToken":"',
        b'"accessToken": "',
        b"access_token=",
        b"auth_token ",
        b"Authorization: auth_token",
        b"Chroma Token",
    }
    wide = tuple(item.decode("ascii").encode("utf-16le") for item in needles)
    parts: list[str] = []
    name_parts: list[str] = []
    session_parts: list[str] = []
    address = 0
    regions = 0
    read_bytes = 0
    info = MEMORY_BASIC_INFORMATION()
    name_needles = {
        b"AC000W035778155",
        b"AC000W036318530",
        b"RGBIC Flow Light Strip 3m",
        b"Xtreme RGBIC 1.2",
    }
    try:
        while address < 0x7FFFFFFFFFFF and regions < 8000 and read_bytes < 256 * 1024 * 1024 and (
            "Xtreme RGBIC 1.2" not in "\n".join(name_parts)
            or "RGBIC Flow Light Strip 3m" not in "\n".join(name_parts)
            or not session_token("\n".join(session_parts))
        ):
            if not kernel.VirtualQueryEx(handle, ctypes.c_void_p(address), ctypes.byref(info), ctypes.sizeof(info)):
                break
            size = int(info.RegionSize or 0)
            base = int(info.BaseAddress or 0)
            if info.State == 0x1000 and (info.Protect & 0xFF) in {0x02, 0x04, 0x08, 0x20, 0x40, 0x80} and size > 0:
                regions += 1
                chunk = b""
                offset = 0
                step = 2 * 1024 * 1024
                while offset < size and offset < 32 * 1024 * 1024:
                    take = min(step, size - offset)
                    buf = (ctypes.c_char * take)()
                    read = ctypes.c_size_t()
                    if kernel.ReadProcessMemory(handle, ctypes.c_void_p(base + offset), buf, take, ctypes.byref(read)) and read.value:
                        chunk += bytes(buf[: read.value])
                        read_bytes += int(read.value)
                    offset += take
                if chunk:
                    for needle in needles:
                        if needle in session_needles:
                            bucket, limit = session_parts, 4
                        elif needle in name_needles:
                            bucket, limit = name_parts, 8
                        else:
                            bucket, limit = parts, 80
                        start = 0
                        while len(bucket) < limit:
                            at = chunk.find(needle, start)
                            if at < 0:
                                break
                            window = chunk[max(0, at - 40) : at + 700]
                            plain = window.decode("latin1", errors="ignore").replace("\x00", "")
                            if needle in session_needles and not session_token(plain):
                                start = at + max(len(needle), 1)
                                continue
                            bucket.append(plain)
                            start = at + max(len(needle), 1)
                    for needle in wide:
                        raw = needle.decode("utf-16le").encode("ascii")
                        if raw in session_needles:
                            bucket, limit = session_parts, 4
                        elif raw in name_needles:
                            bucket, limit = name_parts, 8
                        else:
                            bucket, limit = parts, 80
                        start = 0
                        while len(bucket) < limit:
                            at = chunk.find(needle, start)
                            if at < 0:
                                break
                            window = chunk[max(0, at - 80) : at + 1400]
                            plain = window.decode("utf-16le", errors="ignore").replace("\x00", "")
                            if raw in session_needles and not session_token(plain):
                                start = at + max(len(needle), 1)
                                continue
                            bucket.append(plain)
                            start = at + max(len(needle), 1)
            address = base + max(size, 1)
            if size <= 0:
                break
    finally:
        kernel.CloseHandle(handle)
    joined = "\n".join(session_parts + name_parts + parts)
    if "\x00" in joined:
        joined = joined + "\n" + joined.replace("\x00", "")
    return joined


def _request(method: str, url: str, token: str, body: bytes | None = None, timeout: float = 6) -> dict:
    headers = {
        "Authorization": f"auth_token {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = resp.read()
    if not payload:
        return {}
    try:
        data = json.loads(payload.decode("utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {"rows": data}


_LAST_RESCAN = {"at": 0.0}


def _post(key: str, value, timeout: float = 6) -> str:
    """Send one setting to a strip. If the session expired, find a fresh one and try once more.
    Returns "" when it worked, otherwise a short reason."""
    global _CACHE_TOKEN
    for attempt in (1, 2):
        with _LOCK:
            token = _CACHE_TOKEN
        if not token:
            return "no session"
        try:
            _request("POST", f"{_ADS}/properties/{key}/datapoints.json", token, datapoint_body(value), timeout=timeout)
            return ""
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403) and attempt == 1 and time.time() - _LAST_RESCAN["at"] > 30:
                _LAST_RESCAN["at"] = time.time()
                with _LOCK:
                    _CACHE_TOKEN = ""  # expired: look for the app's new one
                monster_strips(force=True)
                continue
            return f"HTTP {exc.code}"
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            return str(exc)
    return "session expired"


def _controls(token: str, dsn: str) -> tuple[dict[str, str], int]:
    """Property keys for this strip, plus how many LEDs its picture uses."""
    if not token or not dsn:
        return {}, 90
    try:
        payload = _request("GET", f"{_ADS}/dsns/{dsn}/properties.json", token)
    except (OSError, urllib.error.URLError, TimeoutError):
        return {}, 90
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}, 90
    keep = set(_PROP_NAMES) | set(_SEGMENT_NAMES)
    found: dict[str, str] = {}
    count = 90
    for item in rows:
        prop = item.get("property") if isinstance(item, dict) and isinstance(item.get("property"), dict) else item
        if not isinstance(prop, dict):
            continue
        name = str(prop.get("display_name") or "")
        key = str(prop.get("key") or "")
        if name == "RGB IC Count":
            try:
                count = max(8, min(90, int(prop.get("value") or 90)))
            except (TypeError, ValueError):
                count = 90
        if name in keep and key:
            found[name] = key
    return found, count


def _properties_for(token: str, dsn: str) -> dict[str, str]:
    found, _count = _controls(token, dsn)
    return {name: key for name, key in found.items() if name in _PROP_NAMES}


def attach_segment(strip: dict) -> dict:
    """Remember the picture property and the LED count for this strip."""
    props = dict(strip.get("properties") or {})
    if props.get("pic00") and props.get("per_ic_pat") and strip.get("ic_count"):
        strip["properties"] = props
        return strip
    with _LOCK:
        token = _CACHE_TOKEN
    if not token:
        monster_strips(force=True)
        with _LOCK:
            token = _CACHE_TOKEN
    loaded, count = _controls(token, str(strip.get("device_id") or ""))
    props.update(loaded)
    strip["properties"] = props
    strip["ic_count"] = count
    return strip


def _remember(rows: list[dict], token: str) -> None:
    """Keep what we know. A scan that only caught one strip, or missed the session, no longer
    wipes out the other strip or the working session (that's why strips 'dropped' before)."""
    global _CACHE_AT, _CACHE_TOKEN, _CACHE_ROWS
    with _LOCK:
        _CACHE_AT = time.time()
        if token:
            _CACHE_TOKEN = token
        merged = {str(item.get("device_id") or ""): dict(item) for item in _CACHE_ROWS}
        for item in rows:
            key = str(item.get("device_id") or "")
            old = merged.get(key, {})
            fresh = dict(item)
            if not fresh.get("properties") and old.get("properties"):
                fresh["properties"] = dict(old["properties"])
            merged[key] = fresh
        _CACHE_ROWS = [row for key, row in merged.items() if key]


def settle_strips(strips: list[dict]) -> list[dict]:
    """Keep one card per real strip and give a saved screen box to a strip that has none."""
    known = {dsn: name for name, dsn in _PAIR}
    real: list[dict] = []
    donors: list[dict] = []
    seen: set[str] = set()
    for item in strips:
        marker = str(item.get("device_id") or "")
        if marker in known or (str(item.get("source") or "") == "monster" and marker.startswith("AC")):
            if marker and marker in seen:
                current = next(row for row in real if str(row.get("device_id") or "") == marker)
                if not current.get("area") and isinstance(item.get("area"), dict) and item.get("area"):
                    current["area"] = dict(item["area"])
                    current["screen"] = dict(item.get("screen") or {})
                    current["match"] = str(item.get("match") or "area")
                if not current.get("properties") and item.get("properties"):
                    current["properties"] = dict(item["properties"])
                continue
            real.append(dict(item))
            if marker:
                seen.add(marker)
        elif isinstance(item.get("area"), dict) and item.get("area"):
            donors.append(item)
    if real:
        for dsn, name in known.items():
            if dsn in seen:
                continue
            real.append({
                "ip": dsn,
                "port": 0,
                "name": name,
                "device_id": dsn,
                "source": "monster",
                "properties": {},
                "power": True,
                "color": "#ffffff",
                "brightness": 100,
                "online": True,
            })
            seen.add(dsn)
    for item in real:
        if isinstance(item.get("area"), dict) and item.get("area"):
            continue
        if not donors:
            break
        donor = donors.pop(0)
        item["area"] = dict(donor.get("area") or {})
        item["screen"] = dict(donor.get("screen") or {})
        item["match"] = "area"
        item["chroma"] = True
    from silva.lights.match import left_to_right

    return left_to_right(real)


def monster_strips(force: bool = False) -> tuple[list[dict], list[str]]:
    """Both strips from the open Monster app, one record each."""
    global _CACHE_AT
    with _LOCK:
        fresh = (time.time() - _CACHE_AT) < 20 and bool(_CACHE_ROWS)
        cached = [dict(item) for item in _CACHE_ROWS]
    if fresh and not force:
        return cached, []
    if not _app_open():
        return cached, ["Monster Smart Lighting is not open, so the strips cannot be reached."]
    rows: list[dict] = []
    token = ""
    # The app doesn't always have both strips (and its session) in memory at the same moment,
    # so look up to 3 times, a moment apart, and combine what each look finds.
    for attempt in range(3 if force else 1):
        text = _app_text()
        for row in devices_from_text(text):
            if not any(r["device_id"] == row["device_id"] for r in rows):
                rows.append(row)
        token = token or session_token(text)
        if len(rows) >= len(_PAIR) and token:
            break
        if attempt < 2 and force:
            time.sleep(1.5)
    with _LOCK:
        token = token or _CACHE_TOKEN  # the last working session is still good
        for row in _CACHE_ROWS:  # a strip seen before but missed this time stays
            if not any(r["device_id"] == row.get("device_id") for r in rows):
                rows.append(dict(row))
    known = {dsn: name for name, dsn in _PAIR}
    for row in rows:
        dsn = str(row.get("device_id") or "")
        if dsn in known:
            row["name"] = known[dsn]  # each strip keeps its own name (both were showing as "Xtreme")
        if token:
            # Ask the cloud for THIS strip's controls by its serial number. Matching by name gave
            # both strips the same controls, so commands for one went to the other.
            loaded = _properties_for(token, dsn)
            if loaded:
                row["properties"] = loaded
    if rows:
        _remember(rows, token)
    problems = []
    if len(rows) < 2:
        problems.append("The Monster app is open, but both strips were not in its device list.")
    if rows and not token:
        problems.append("The strips are listed, but the Monster app did not share a session for commands.")
    return rows, problems


def push_power(strip: dict, on: bool) -> str:
    """Turn this strip on or off. A power change does not send a color."""
    props = strip.get("properties") if isinstance(strip.get("properties"), dict) else {}
    with _LOCK:
        token = _CACHE_TOKEN
        cached = next((item for item in _CACHE_ROWS if item.get("device_id") == strip.get("device_id")), None)
    if not props.get("power") and cached:
        props = dict(cached.get("properties") or {})
        strip = dict(strip)
        strip["properties"] = props
    if not token or not props.get("power"):
        rows, _problems = monster_strips(force=True)
        match = next((item for item in rows if item.get("device_id") == strip.get("device_id") or item.get("ip") == strip.get("ip")), None)
        if match:
            strip = dict(strip)
            strip["properties"] = dict(match.get("properties") or props)
        with _LOCK:
            token = _CACHE_TOKEN
    commands = commands_for(strip, power=bool(on))
    if not commands:
        return "This strip has no power control yet."
    if not token:
        return "Monster Smart Lighting is open, but it did not share a session for this strip."
    for key, value in commands:
        problem = _post(key, value, timeout=4)
        if problem:
            return f"The strip did not take the power change ({problem})."
    return ""


def push_segments(strip: dict, colors: list[str]) -> str:
    """Send the screen's colors as the strip's per-LED picture, not one solid color."""
    row = attach_segment(strip)
    props = row.get("properties") if isinstance(row.get("properties"), dict) else {}
    with _LOCK:
        token = _CACHE_TOKEN
    if not token or not props.get("pic00"):
        return "The strip has no picture control yet. Leave Monster Smart Lighting open."
    picture = segment_body(colors, int(row.get("brightness") or 100))
    commands: list[tuple[str, object]] = [(str(props["pic00"]), picture)]
    if props.get("mode"):
        commands.append((str(props["mode"]), "per_ic"))
    if props.get("per_ic_pat"):
        commands.append((str(props["per_ic_pat"]), 0))
    for key, value in commands:
        problem = _post(key, value, timeout=8)
        if problem:
            return f"The strip did not take the screen picture ({problem})."
    return ""


def push_color(strip: dict) -> str:
    """Send the screen color the same way a chosen color is sent, so the strip actually changes."""
    props = strip.get("properties") if isinstance(strip.get("properties"), dict) else {}
    with _LOCK:
        token = _CACHE_TOKEN
        cached = next((item for item in _CACHE_ROWS if item.get("device_id") == strip.get("device_id")), None)
    if not props and cached:
        props = dict(cached.get("properties") or {})
        strip = dict(strip)
        strip["properties"] = props
    commands = commands_for(strip, color=str(strip.get("color") or ""))
    if not commands or not token:
        return push_strip(strip)
    for key, value in commands:
        problem = _post(key, value, timeout=1.2)
        if problem:
            return f"The strip did not take the color ({problem})."
    return ""


def push_strip(strip: dict) -> str:
    """Send this strip's power, color, and brightness. Empty when it went through."""
    props = strip.get("properties") if isinstance(strip.get("properties"), dict) else {}
    token = ""
    with _LOCK:
        token = _CACHE_TOKEN
        cached = next((item for item in _CACHE_ROWS if item.get("device_id") == strip.get("device_id")), None)
    if not props and cached:
        props = dict(cached.get("properties") or {})
        strip = dict(strip)
        strip["properties"] = props
    if not token or not props:
        rows, _problems = monster_strips(force=True)
        match = next((item for item in rows if item.get("device_id") == strip.get("device_id") or item.get("ip") == strip.get("ip")), None)
        if match:
            strip = dict(strip)
            strip["properties"] = dict(match.get("properties") or props)
        with _LOCK:
            token = _CACHE_TOKEN
    commands = commands_for(
        strip,
        power=power_on(strip),
        color=str(strip.get("color") or ""),
        brightness=int(strip.get("brightness", 100) or 100),
    )
    from silva.lights.chroma import send_color, sync_enabled

    chroma_on = sync_enabled() or bool(strip.get("chroma"))
    if chroma_on:
        shown = "#000000" if not power_on(strip) else str(strip.get("color") or "#ffffff")
        send_color(shown)
    if not commands:
        return "This strip has no control to send yet. Press Refresh with Monster Smart Lighting open."
    if not token:
        return "Monster Smart Lighting is open, but it did not share a session for this strip."
    for key, value in commands:
        problem = _post(key, value)
        if problem:
            return f"The strip did not take the command ({problem})."
    return ""


def has_session() -> bool:
    with _LOCK:
        return bool(_CACHE_TOKEN)


def reset_for_tests() -> None:
    global _CACHE_AT, _CACHE_TOKEN, _CACHE_ROWS
    with _LOCK:
        _CACHE_AT = 0.0
        _CACHE_TOKEN = ""
        _CACHE_ROWS = []
