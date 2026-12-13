"""Screen colors and the Monster light strips on the local network.

The look runs beside the rest of Silva. It does not speak and it does not touch the game.
A refresh looks for about five seconds. It does not keep scanning the network.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_LOCK = threading.Lock()
_SCAN_LOCK = threading.Lock()
_STARTED = False
_BOOT = time.time()
_STRIPS: list[dict] = []
_EDGES: list[dict] = []
_LOOKED = False
_SCANNING = False
_SCAN_STARTED = 0.0
_NOTE = ""
_ERRORS: list[str] = []
_USE_PROFILE = True
_PROFILE_LOADED = False
_LIGHT_PORT = 6668
_SCAN_BUDGET = 5.0
_LIGHT_NAME = re.compile(r"monster|rgbic|light\s*strip|led\s*strip|\bstrip\b|govee|xtreme|\brgb\b", re.I)
_SKIP_NAME = re.compile(
    r"enumerator|radio|avrcp|headset|headphone|mouse|keyboard|controller|xbox|realtek|intel|peripheral|generic",
    re.I,
)


def subnet_of(ip: str) -> str:
    parts = str(ip or "").split(".")
    if len(parts) != 4 or not all(part.isdigit() for part in parts):
        return ""
    return ".".join(parts[:3])


def local_subnet() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return subnet_of(sock.getsockname()[0])
    except OSError:
        return ""
    finally:
        sock.close()


def port_open(ip: str, port: int = _LIGHT_PORT, timeout: float = 0.25) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((ip, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def looks_like_light(name: str) -> bool:
    text = " ".join(str(name or "").split())
    if not text or text.lower().startswith("scan-error") or _SKIP_NAME.search(text):
        return False
    return bool(_LIGHT_NAME.search(text))


def _wifi_address(prefixes: list[str]) -> str:
    if not prefixes:
        return ""
    wanted = prefixes[0]
    wireless = False
    for raw in _ipconfig_text().splitlines():
        if raw[:1].strip():
            wireless = any(word in raw.lower() for word in ("wi-fi", "wifi", "wireless", "wlan"))
            continue
        if not wireless:
            continue
        match = re.search(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", raw, re.I)
        if match and subnet_of(match.group(1)) == wanted:
            return match.group(1)
    return ""


def wifi_prefixes_from_ipconfig(text: str) -> list[str]:
    """IPv4 networks on a wireless adapter."""
    prefixes: list[str] = []
    wireless = False
    for raw in str(text or "").splitlines():
        if raw[:1].strip():
            wireless = any(word in raw.lower() for word in ("wi-fi", "wifi", "wireless", "wlan"))
            continue
        if not wireless:
            continue
        match = re.search(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", raw, re.I)
        if not match:
            continue
        prefix = subnet_of(match.group(1))
        if prefix and not prefix.startswith("169.254") and prefix not in prefixes:
            prefixes.append(prefix)
    return prefixes


def _fresh_zones() -> list[list[str]]:
    on = "#3dff8a"
    return [[on, on, on, on], ["", "", "", ""], ["", "", "", ""], ["", "", "", ""]]


def _ipconfig_text() -> str:
    try:
        result = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout or ""


def find_strips(subnet: str | None = None, budget: float = _SCAN_BUDGET) -> list[dict]:
    """Lights that answer on the Wi-Fi network the Monster app uses."""
    if subnet is not None:
        prefixes = [subnet] if subnet else []
    else:
        prefixes = wifi_prefixes_from_ipconfig(_ipconfig_text())
        if not prefixes:
            fallback = local_subnet()
            prefixes = [fallback] if fallback else []
    addresses = [f"{prefix}.{host}" for prefix in prefixes for host in range(1, 255)]
    if not addresses:
        _add_errors(["No Wi-Fi network was found, so the strip look had nowhere to search."])
        return []
    found: list[dict] = []
    pool = ThreadPoolExecutor(max_workers=32)
    futures = {pool.submit(port_open, ip): ip for ip in addresses}
    try:
        for fut in as_completed(futures, timeout=max(0.2, budget)):
            ip = futures[fut]
            try:
                open_ = bool(fut.result())
            except Exception:
                open_ = False
            if open_:
                found.append({"ip": ip, "port": _LIGHT_PORT, "source": "wifi"})
    except TimeoutError:
        pass
    finally:
        for fut in futures:
            fut.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
    return _merge([], found)


def _merge(previous: list[dict], found: list[dict]) -> list[dict]:
    by_ip = {str(item.get("ip") or ""): item for item in previous if item.get("ip")}
    by_id = {str(item.get("device_id") or ""): item for item in previous if item.get("device_id")}
    merged: list[dict] = []
    for index, item in enumerate(found[:8]):
        ip = str(item.get("ip") or "")
        device_id = str(item.get("device_id") or "")
        if not ip and not device_id:
            continue
        prior = by_id.get(device_id) or by_ip.get(ip) or {}
        if not ip:
            ip = str(prior.get("ip") or device_id)
        merged.append({
            "ip": ip,
            "port": int(item.get("port") or prior.get("port") or _LIGHT_PORT),
            "name": str(prior.get("name") or item.get("name") or f"Light strip {index + 1}"),
            "power": True if prior.get("power") is None else bool(prior.get("power", True)),
            "color": str(prior.get("color") or "#ffffff"),
            "brightness": int(prior.get("brightness", 100) or 100),
            "match": str(prior.get("match") or ""),
            "source": str(item.get("source") or prior.get("source") or "wifi"),
            "device_id": str(item.get("device_id") or prior.get("device_id") or ""),
            "version": str(item.get("version") or prior.get("version") or ""),
            "product_key": str(item.get("product_key") or prior.get("product_key") or ""),
            "mac": str(item.get("mac") or prior.get("mac") or ""),
            "chroma": bool(prior.get("chroma", False)),
            "zones": _copy_zones(prior.get("zones")),
            "screen": dict(prior.get("screen")) if isinstance(prior.get("screen"), dict) else {},
            "area": dict(prior.get("area")) if isinstance(prior.get("area"), dict) else {},
            "properties": dict(item.get("properties") or prior.get("properties") or {}),
            "online": True,
        })
    return merged


def _merge_keep(previous: list[dict], found: list[dict]) -> list[dict]:
    """Update strips this look saw and keep the ones already saved on the profile."""
    by_id = {str(item.get("device_id") or ""): item for item in previous if item.get("device_id")}
    by_ip = {str(item.get("ip") or ""): item for item in previous if item.get("ip")}
    seen: set[str] = set()
    updated: list[dict] = []
    for item in found:
        prior = by_id.get(str(item.get("device_id") or "")) or by_ip.get(str(item.get("ip") or "")) or {}
        row = _merge([prior] if prior else [], [item])
        if not row:
            continue
        updated.append(row[0])
        if prior.get("device_id"):
            seen.add(str(prior.get("device_id")))
        if prior.get("ip"):
            seen.add(str(prior.get("ip")))
    for item in previous:
        marker = str(item.get("device_id") or item.get("ip") or "")
        if marker and marker not in seen and str(item.get("ip") or "") not in seen:
            updated.append(dict(item))
    return updated[:8]


def _copy_zones(zones) -> list[list[str]]:
    if not isinstance(zones, list) or len(zones) != 4:
        return _fresh_zones()
    copied: list[list[str]] = []
    for zone in zones:
        slots = list(zone) if isinstance(zone, list) else []
        slots = [str(item or "") for item in slots[:4]]
        while len(slots) < 4:
            slots.append("")
        copied.append(slots)
    return copied


def _profile_file() -> Path:
    from silva.config import CONFIG_DIR

    user_id = "guest"
    try:
        from silva.users.manager import get_active_user

        user_id = str(get_active_user().get("id") or "guest")
    except Exception:
        pass
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", user_id) or "guest"
    return CONFIG_DIR / "lights" / f"{safe}.json"


def load_profile(path: Path | None = None) -> list[dict]:
    target = path or _profile_file()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = payload.get("strips") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    restored: list[dict] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        loaded = _merge([item], [item])
        if loaded:
            restored.append(loaded[0])
    return left_to_right(restored)


def chroma_saved(path: Path | None = None) -> bool:
    target = path or _profile_file()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    if isinstance(payload, dict) and "chroma_sync" in payload:
        return bool(payload.get("chroma_sync"))
    return True


def _profile_dict(target: Path) -> dict:
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list):
        return {"strips": payload}
    return {}


def remember_chroma(on: bool, path: Path | None = None) -> None:
    """Keep the chroma switch on disk so a later sync still matches the screens."""
    if not _USE_PROFILE and path is None:
        return
    target = path or _profile_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = _profile_dict(target)
    payload["chroma_sync"] = bool(on)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def lights_held_off(path: Path | None = None) -> bool:
    """The check mark that turns every strip off while the screens stay on."""
    payload = _profile_dict(path or _profile_file())
    return bool(payload.get("lights_off"))


def held_off_ids(path: Path | None = None) -> set[str]:
    payload = _profile_dict(path or _profile_file())
    raw = payload.get("lights_off_ids")
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if item}


def strip_marker(strip: dict) -> str:
    return str(strip.get("device_id") or strip.get("ip") or "")


def screen_left(strip: dict) -> int:
    """The left edge of the screen this strip follows."""
    for key in ("area", "screen"):
        box = strip.get(key)
        if isinstance(box, dict) and box.get("left") is not None:
            try:
                return int(box["left"])
            except (TypeError, ValueError):
                return 0
    return 0


def left_to_right(strips: list[dict]) -> list[dict]:
    """Keep the left monitor's strip first. Saves and updates must not flip that."""
    return sorted(
        strips,
        key=lambda item: (screen_left(item), str(item.get("name") or ""), strip_marker(item)),
    )


def strip_is_held(strip: dict, path: Path | None = None) -> bool:
    """This strip stays off when every strip is held, or when its own box is checked."""
    if lights_held_off(path):
        return True
    marker = strip_marker(strip)
    return bool(marker) and marker in held_off_ids(path)


def lights_should_run(screens_on: bool, held_off: bool) -> bool:
    """Strips follow the screens only while those screens are on and the all-off check is clear."""
    return bool(screens_on) and not held_off


def remember_lights_off(off: bool, path: Path | None = None) -> None:
    """Remember the manual lights-off check without changing chroma sync."""
    if not _USE_PROFILE and path is None:
        return
    target = path or _profile_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = _profile_dict(target)
    payload["lights_off"] = bool(off)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def remember_strip_off(marker: str, off: bool, path: Path | None = None) -> None:
    """Remember one strip's own off check. The other strip is left as it was."""
    if not _USE_PROFILE and path is None:
        return
    target = path or _profile_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = _profile_dict(target)
    ident = str(marker or "")
    ids = {str(item) for item in (payload.get("lights_off_ids") or []) if item}
    if off and ident:
        ids.add(ident)
    else:
        ids.discard(ident)
    payload["lights_off_ids"] = sorted(ids)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _push_marked(wanted: dict[str, bool], saved: list[dict]) -> None:
    from silva.lights.feed import monster_strips, push_power, settle_strips

    try:
        found, _problems = monster_strips(force=False)
    except Exception:
        found = []
    for strip in settle_strips((found or []) + saved):
        marker = strip_marker(strip)
        if marker not in wanted:
            continue
        try:
            push_power(strip, wanted[marker])
        except Exception:
            pass


def hold_lights(off: bool) -> None:
    """Turn every strip off or back on from the main check mark. The screens stay as they are."""
    remember_lights_off(off)
    saved = load_profile()
    alone = held_off_ids()

    def _send() -> None:
        wanted = {}
        for strip in saved:
            marker = strip_marker(strip)
            if not marker:
                continue
            wanted[marker] = not off and marker not in alone
        _push_marked(wanted, saved)

    threading.Thread(target=_send, name="silva-light-power", daemon=True).start()


def hold_one(marker: str, off: bool) -> None:
    """Turn one strip off or on. The other strip and the screens stay as they are."""
    ident = str(marker or "")
    saved = load_profile()
    if lights_held_off() and not off:
        others = [strip_marker(strip) for strip in saved if strip_marker(strip) and strip_marker(strip) != ident]
        remember_lights_off(False)
        for other in others:
            remember_strip_off(other, True)
        remember_strip_off(ident, False)
        wanted = {ident: True}
        wanted.update({other: False for other in others})
    else:
        remember_strip_off(ident, off)
        wanted = {ident: not off}

    def _send() -> None:
        _push_marked(wanted, saved)

    threading.Thread(target=_send, name="silva-light-one", daemon=True).start()


def save_profile(strips: list[dict], path: Path | None = None) -> None:
    target = path or _profile_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    stored = [_public_strip(item) for item in left_to_right(list(strips))]
    payload = _profile_dict(target)
    payload["chroma_sync"] = chroma_saved(target)
    payload["strips"] = stored
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _load_profile_once() -> None:
    global _PROFILE_LOADED, _STRIPS, _LOOKED
    if not _USE_PROFILE or _PROFILE_LOADED:
        return
    _PROFILE_LOADED = True
    rows = load_profile()
    if not rows:
        return
    with _LOCK:
        if not _STRIPS:
            _STRIPS = rows
            _LOOKED = True


def sync_found(found: list[dict], path: Path | None = None) -> list[dict]:
    """Merge a look into the strips saved on this profile."""
    global _STRIPS, _LOOKED
    with _LOCK:
        if found:
            _STRIPS = _merge_keep(list(_STRIPS), found)
        _LOOKED = True
        rows = [_public_strip(item) for item in _STRIPS]
    if _USE_PROFILE or path is not None:
        save_profile(_STRIPS if found else rows, path)
    return rows


def bluetooth_problem(line: str) -> str:
    name, _, message = str(line or "").partition("\t")
    if not name.strip().lower().startswith("scan-error"):
        return ""
    return message.strip() or "The Bluetooth look failed."


def strips_from_beacon(payload: bytes, addr: str) -> dict | None:
    """A strip announcement. This does not send anything back."""
    text = payload.decode("utf-8", errors="ignore")
    start = text.find("{")
    end = text.rfind("}")
    ip = str(addr or "").strip()
    device_id = ""
    if start >= 0 and end > start:
        try:
            item = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            item = {}
        if isinstance(item, dict):
            ip = str(item.get("ip") or ip).strip()
            device_id = str(item.get("gwId") or item.get("id") or "").strip()
    if not ip or ip.startswith("127.") or ip == "0.0.0.0":
        return None
    return {"ip": ip, "device_id": device_id, "port": _LIGHT_PORT, "source": "wifi"}


def discovery_payload(local_ip: str) -> bytes:
    """A Wi-Fi presence ping. It is not a color frame."""
    return json.dumps({
        "ip": local_ip,
        "gwId": "",
        "active": 2,
        "encrypt": True,
        "productKey": "",
        "version": "3.1",
    }).encode("utf-8")


def listen_beacons(budget: float = _SCAN_BUDGET) -> tuple[list[dict], list[str]]:
    """Ask the Wi-Fi for strip announcements, then listen. No color data is sent."""
    errors: list[str] = []
    socks: list[socket.socket] = []
    for port in (6666, 6667):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            sock.settimeout(0.2)
            socks.append(sock)
        except OSError as exc:
            errors.append(
                f"Light port {port} is already in use ({exc}). The Monster app may be holding it."
            )
            sock.close()
    if not socks:
        return [], errors
    prefixes = wifi_prefixes_from_ipconfig(_ipconfig_text())
    local_ip = _wifi_address(prefixes)
    if prefixes and local_ip:
        ping = discovery_payload(local_ip)
        for sock in socks:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.sendto(ping, (f"{prefixes[0]}.255", sock.getsockname()[1]))
            except OSError as exc:
                errors.append(f"The Wi-Fi ping did not send ({exc}).")
                break
    elif not prefixes:
        errors.append("No Wi-Fi network was found, so the strip look had nowhere to search.")
    found: list[dict] = []
    seen: set[str] = set()
    deadline = time.time() + max(0.2, budget)
    try:
        while time.time() < deadline:
            for sock in socks:
                try:
                    payload, addr = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError as exc:
                    errors.append(f"The light announcement stopped ({exc}).")
                    continue
                row = strips_from_beacon(payload, str(addr[0] if addr else ""))
                if row is None or row["ip"] in seen:
                    continue
                seen.add(row["ip"])
                found.append(row)
    finally:
        for sock in socks:
            sock.close()
    return found, errors


def scan_bluetooth(budget: float = _SCAN_BUDGET) -> tuple[list[dict], list[str]]:
    """Nearby and paired Bluetooth devices whose names look like light strips."""
    script = Path(__file__).with_name("ble_scan.ps1")
    if not script.exists():
        return [], ["The Bluetooth look is missing."]
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Seconds", str(int(max(1, budget)))],
            capture_output=True,
            text=True,
            timeout=max(3.0, budget + 4),
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], [f"The Bluetooth look did not finish ({exc})."]
    found: list[dict] = []
    problems: list[str] = []
    seen: set[str] = set()
    if result.returncode not in (0, None):
        err = " ".join((result.stderr or "").split())
        if err:
            problems.append(err[:180])
    for raw in (result.stdout or "").splitlines():
        problem = bluetooth_problem(raw)
        if problem:
            problems.append(problem)
            continue
        name, _, ident = raw.partition("\t")
        name = " ".join(name.split())
        if not looks_like_light(name):
            continue
        key = ident.strip() or name.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append({
            "ip": f"bt:{key}",
            "port": 0,
            "name": name,
            "source": "bluetooth",
        })
    return found[:6], problems


def area_from_drag(x0: int, y0: int, x1: int, y1: int, origin_x: int = 0, origin_y: int = 0) -> dict | None:
    """A dragged box in screen coordinates. Too-small drags are ignored."""
    left, right = sorted((int(x0), int(x1)))
    top, bottom = sorted((int(y0), int(y1)))
    if right - left < 20 or bottom - top < 20:
        return None
    return {
        "left": left + int(origin_x),
        "top": top + int(origin_y),
        "right": right + int(origin_x),
        "bottom": bottom + int(origin_y),
    }


def apply_found(found: list[dict]) -> list[dict]:
    """Keep each strip's own power and color when a later scan sees it again."""
    global _STRIPS, _LOOKED
    with _LOCK:
        _STRIPS = _merge(list(_STRIPS), found)
        _LOOKED = True
        return [dict(item) for item in _STRIPS]


def remember_found(found: list[dict]) -> list[dict]:
    """Add strips this look saw without dropping one that already has a saved screen."""
    global _STRIPS, _LOOKED
    with _LOCK:
        if found:
            _STRIPS = _merge_keep(list(_STRIPS), found)
            seen = {str(item.get("ip") or "") for item in found}
            for strip in _STRIPS:
                if str(strip.get("ip") or "") not in seen and not strip.get("area"):
                    strip["online"] = False
        _LOOKED = True
        return [dict(item) for item in _STRIPS]


def update_strip(ip: str, **fields) -> None:
    with _LOCK:
        for strip in _STRIPS:
            if strip.get("ip") != ip:
                continue
            sampling = bool(fields.pop("from_sample", False))
            if "color" in fields and "match" not in fields and not sampling:
                fields["match"] = ""
            strip.update(fields)
            changed = dict(strip) if any(key in fields for key in ("power", "color", "brightness")) else None
            break
        else:
            changed = None
            sampling = False
    if changed and _USE_PROFILE and not sampling:
        if chroma_saved() and changed.get("area") and "color" in fields and "power" not in fields and "brightness" not in fields:
            return
        from silva.lights.feed import push_strip

        def _send(row: dict) -> None:
            problem = push_strip(row)
            if problem:
                _add_errors([problem])

        threading.Thread(target=_send, args=(changed,), name="silva-light-feed", daemon=True).start()


def save_screen_area(ip: str, screen: dict, area: dict) -> None:
    """Remember which monitor and box this strip follows. It stays on disk."""
    update_strip(ip, screen=dict(screen), area=dict(area), match="area")
    if not _USE_PROFILE:
        return
    with _LOCK:
        rows = list(_STRIPS)
    save_profile(rows)


def set_all_power(on: bool) -> None:
    with _LOCK:
        ips = [str(strip.get("ip") or "") for strip in _STRIPS]
    for ip in ips:
        if ip:
            update_strip(ip, power=bool(on))


def _apply_match_locked() -> None:
    if not _EDGES:
        return
    edges = (_EDGES[0].get("edges") or {}) if _EDGES else {}
    for strip in _STRIPS:
        side = str(strip.get("match") or "")
        color = edges.get(side)
        if side and color:
            strip["color"] = color


def _set_note(text: str) -> None:
    global _NOTE
    with _LOCK:
        _NOTE = text


def _remember_errors(lines: list[str]) -> None:
    global _ERRORS
    with _LOCK:
        _ERRORS = [str(line).strip() for line in lines if str(line).strip()][:8]


def _add_errors(lines: list[str]) -> None:
    with _LOCK:
        current = list(_ERRORS)
    for line in lines:
        text = str(line or "").strip()
        if text and text not in current:
            current.append(text)
    _remember_errors(current)


def _scan_worker(budget: float) -> None:
    global _SCANNING, _LOOKED
    started = time.time()
    wifi: list[dict] = []
    bluetooth: list[dict] = []
    beacons: list[dict] = []
    beacon_errors: list[str] = []
    ble_errors: list[str] = []
    link_errors: list[str] = []

    def _wifi() -> None:
        nonlocal wifi
        wifi = find_strips(budget=budget)

    def _beacons() -> None:
        nonlocal beacons, beacon_errors
        beacons, beacon_errors = listen_beacons(budget)

    def _bluetooth() -> None:
        nonlocal bluetooth, ble_errors
        bluetooth, ble_errors = scan_bluetooth(budget)

    try:
        from silva.lights.chroma import note_started, sync_enabled

        if sync_enabled():
            note_started()
            _set_note("Syncing…")
        else:
            _set_note("Looking for strips on the Wi-Fi…")
        workers = [
            threading.Thread(target=_wifi, name="silva-light-wifi", daemon=True),
            threading.Thread(target=_beacons, name="silva-light-beacon", daemon=True),
            threading.Thread(target=_bluetooth, name="silva-light-bluetooth", daemon=True),
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(max(budget, 1) + 6)
        seen = {str(item.get("ip") or "") for item in wifi}
        for item in beacons:
            if str(item.get("ip") or "") not in seen:
                wifi.append(item)
        found = list(wifi) + list(bluetooth)
        problems = list(link_errors) + list(beacon_errors) + list(ble_errors)
        _load_profile_once()
        from silva.lights.feed import monster_strips

        app_rows, app_problems = monster_strips(force=True)
        with _LOCK:
            saved = [dict(item) for item in _STRIPS]
        if app_rows:
            from silva.lights.feed import settle_strips

            app_rows = settle_strips(app_rows + saved)
        if len(app_rows) >= 2:
            found = app_rows
        elif app_rows:
            known = {str(item.get("device_id") or item.get("ip") or "") for item in app_rows}
            found = app_rows + [
                item for item in found
                if str(item.get("device_id") or item.get("ip") or "") not in known
            ]
        else:
            problems.extend(app_problems)
        remember_found(found)
        if _USE_PROFILE and any(str(item.get("source") or "") == "monster" for item in found):
            with _LOCK:
                rows = list(_STRIPS)
            save_profile(rows)
        from silva.lights.chroma import sync_enabled as chroma_on

        if chroma_on():
            _paint_screens(found)
        if len(found) == 1:
            problems.append("Only one strip answered. Press Refresh if the other one is on.")
        if not found:
            prefixes = wifi_prefixes_from_ipconfig(_ipconfig_text())
            if prefixes:
                problems.append(f"Checked Wi-Fi {prefixes[0]}. No strip answered on the network.")
            elif not any("No Wi-Fi network" in item for item in problems):
                problems.append("No Wi-Fi network was found, so the strip look had nowhere to search.")
        _add_errors(problems)
        from silva.lights.chroma import note_result, sync_enabled

        if sync_enabled():
            note_result(len(found))
            from silva.lights.chroma import status as chroma_status

            _set_note(chroma_status())
        elif found:
            _set_note(f"Found {len(found)} strip{'s' if len(found) != 1 else ''}.")
        else:
            _set_note("No strips answered on the Wi-Fi.")
        remain = budget - (time.time() - started)
        if remain > 0:
            time.sleep(remain)
    except Exception as exc:
        with _LOCK:
            _LOOKED = True
        _add_errors([f"The light look did not finish ({exc})."])
        _set_note("The Wi-Fi and Bluetooth look did not finish.")
    finally:
        with _SCAN_LOCK:
            _SCANNING = False


def _paint_screens(strips: list[dict]) -> None:
    """Send each saved screen as that strip's picture, not the single color that was set."""
    try:
        from PIL import ImageGrab
    except Exception:
        ImageGrab = None
    from silva.lights.feed import attach_segment, push_segments

    for strip in strips:
        if not strip.get("power", True):
            continue
        area = strip.get("area") if isinstance(strip.get("area"), dict) else None
        if ImageGrab is None or not area:
            continue
        try:
            box = (int(area["left"]), int(area["top"]), int(area["right"]) + 1, int(area["bottom"]) + 1)
        except (KeyError, TypeError, ValueError):
            continue
        if box[2] <= box[0] + 3 or box[3] <= box[1] + 3:
            continue
        try:
            attach_segment(strip)
            image = ImageGrab.grab(bbox=box, all_screens=True)
            colors = segment_colors(image, int(strip.get("ic_count") or 90))
        except Exception:
            continue
        if not colors:
            continue
        strip["color"] = colors[len(colors) // 2]
        update_strip(str(strip.get("ip") or strip.get("device_id") or ""), color=strip["color"], from_sample=True)
        try:
            problem = push_segments(strip, colors)
        except Exception as exc:
            problem = str(exc)
        if problem:
            _add_errors([problem])


def refresh_lights() -> None:
    """Reload the light send code, paint both screens, and keep the tray app available."""
    import importlib
    import os

    from silva.lights import chroma as chroma_mod
    from silva.lights import feed as feed_mod
    from silva.lights.stay_on import _read_pid, restart_background

    importlib.reload(feed_mod)
    importlib.reload(chroma_mod)
    chroma_mod.load_saved()
    saved = load_profile()
    try:
        found, problems = feed_mod.monster_strips(force=True)
    except Exception as exc:
        _add_errors([f"The strips did not connect ({exc})."])
        found, problems = [], []
    strips = feed_mod.settle_strips((found or []) + saved)
    if strips:
        remember_found(strips)
        if _USE_PROFILE:
            save_profile(list(snapshot().get("strips") or strips))
        _paint_screens(strips)
    if problems:
        _add_errors(problems)
    show = _read_pid() == os.getpid()
    restart_background(show=show)
    if not show:
        request_scan()


def match_saved_screens() -> None:
    """Connect the strips, then use the saved screen for each one."""
    if not _USE_PROFILE:
        return
    from silva.lights.chroma import note_result, note_started

    note_started()
    _set_note("Syncing the strips, then matching their saved screens.")
    _load_profile_once()
    saved = load_profile()
    try:
        from silva.lights.feed import monster_strips, settle_strips

        found, problems = monster_strips(force=True)
    except Exception as exc:
        _add_errors([f"The strips did not connect ({exc})."])
        _set_note("Chroma sync is on, but the strips did not connect.")
        return
    strips = settle_strips((found or []) + saved)
    if strips:
        remember_found(strips)
        save_profile(list(snapshot().get("strips") or strips))
        _paint_screens(strips)
    try:
        from silva.lights.stay_on import ensure_background

        ensure_background()
    except Exception:
        pass
    note_result(len(strips))
    from silva.lights.chroma import status as chroma_status

    _set_note(chroma_status() or "Chroma sync is matching the saved screens.")
    if problems:
        _add_errors(problems)


def request_scan(budget: float = _SCAN_BUDGET) -> bool:
    """Look on Wi-Fi and Bluetooth for a few seconds."""
    global _SCANNING, _SCAN_STARTED
    with _SCAN_LOCK:
        if _SCANNING and (time.time() - _SCAN_STARTED) < budget + 2:
            return False
        _SCANNING = True
        _SCAN_STARTED = time.time()
    _remember_errors([])
    from silva.lights.chroma import note_started, sync_enabled

    if sync_enabled():
        note_started()
        _set_note("Syncing…")
    else:
        _set_note("Looking for strips on the Wi-Fi…")
    threading.Thread(
        target=_scan_worker,
        args=(budget,),
        name="silva-light-scan",
        daemon=True,
    ).start()
    return True


def _sample_screens() -> list[dict]:
    try:
        from PIL import ImageGrab
        from silva.gui.monitors import list_monitors, ordered_monitors

        monitors = ordered_monitors(list_monitors())
    except Exception:
        return []
    sampled = []
    for index, monitor in enumerate(monitors[:2]):
        bbox = (monitor.left, monitor.top, monitor.right, monitor.bottom)
        try:
            image = ImageGrab.grab(bbox=bbox, all_screens=False)
        except Exception:
            continue
        sampled.append({"monitor": "main" if index == 0 else "other", "edges": edges_of(image)})
    return sampled


def _sample_mapped() -> None:
    with _LOCK:
        mapped = [dict(item) for item in _STRIPS if isinstance(item.get("area"), dict) and item.get("area")]
    if not mapped:
        return
    try:
        from PIL import ImageGrab
    except Exception:
        return
    for strip in mapped:
        area = strip.get("area") or {}
        try:
            box = (int(area["left"]), int(area["top"]), int(area["right"]), int(area["bottom"]))
        except (KeyError, TypeError, ValueError):
            continue
        if box[2] <= box[0] + 3 or box[3] <= box[1] + 3:
            continue
        try:
            image = ImageGrab.grab(bbox=box, all_screens=True)
        except Exception:
            continue
        color = picture_color(image)
        update_strip(str(strip.get("ip") or ""), color=color, from_sample=True)


def _engine() -> None:
    _load_profile_once()
    request_scan(_SCAN_BUDGET)
    while True:
        try:
            edges = _sample_screens()
            with _LOCK:
                global _EDGES
                _EDGES = edges
                _apply_match_locked()
            _sample_mapped()
        except Exception:
            pass
        time.sleep(3)


def ensure_started() -> None:
    global _STARTED
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
    threading.Thread(target=_engine, name="silva-light-match", daemon=True).start()
    try:
        from silva.lights.stay_on import ensure_background

        ensure_background()
    except Exception:
        pass


def tick() -> None:
    """Start the light match about a minute after Silva is up. It stays in the background."""
    if time.time() - _BOOT < 60:
        return
    ensure_started()


def snapshot() -> dict:
    _load_profile_once()
    with _LOCK:
        strips = [_public_strip(item) for item in _STRIPS]
        edges = list(_EDGES)
        looked = _LOOKED
        note = _NOTE
        errors = list(_ERRORS)
    with _SCAN_LOCK:
        scanning = _SCANNING
    from silva.lights.chroma import status as chroma_status
    from silva.lights.chroma import sync_enabled

    strips = left_to_right(strips)
    global_off = lights_held_off()
    alone = held_off_ids()
    for strip in strips:
        strip["held_off"] = global_off or strip_marker(strip) in alone
    return {
        "strips": strips,
        "edges": edges,
        "looked": looked,
        "scanning": scanning,
        "note": note,
        "errors": errors,
        "chroma_sync": sync_enabled(),
        "chroma_note": chroma_status(),
        "lights_off": global_off,
    }


def _public_strip(item: dict) -> dict:
    row = dict(item)
    row["zones"] = _copy_zones(item.get("zones"))
    return row


def reset_for_tests() -> None:
    global _STRIPS, _EDGES, _LOOKED, _SCANNING, _STARTED, _NOTE, _ERRORS, _USE_PROFILE, _PROFILE_LOADED
    with _LOCK:
        _STRIPS = []
        _EDGES = []
        _LOOKED = False
        _STARTED = False
        _NOTE = ""
        _ERRORS = []
        _USE_PROFILE = False
        _PROFILE_LOADED = True
    with _SCAN_LOCK:
        _SCANNING = False
    from silva.lights.chroma import reset_for_tests as reset_chroma
    from silva.lights.feed import reset_for_tests as reset_feed

    reset_chroma()
    reset_feed()


def _average(image, box: tuple[int, int, int, int]) -> str:
    crop = image.crop(box).convert("RGB")
    if crop.size[0] < 1 or crop.size[1] < 1:
        return "#000000"
    red, green, blue = crop.resize((1, 1)).getpixel((0, 0))[:3]
    return f"#{int(red):02x}{int(green):02x}{int(blue):02x}"


def segment_colors(image, count: int = 90) -> list[str]:
    """One color per LED, starting at the bottom left and snaking across the picture."""
    count = max(1, min(90, int(count or 90)))
    width, height = image.size
    if width < 2 or height < 2:
        return [_average(image, (0, 0, max(1, width), max(1, height)))] * count
    rows = 6 if count >= 24 else max(1, int(count ** 0.5))
    cols = max(1, (count + rows - 1) // rows)
    colors: list[str] = []
    for row in range(rows):
        top = height - (row + 1) * height // rows
        bottom = height - row * height // rows
        if bottom <= top:
            bottom = min(height, top + 1)
        across = range(cols) if row % 2 == 0 else range(cols - 1, -1, -1)
        for col in across:
            if len(colors) >= count:
                return colors
            left = col * width // cols
            right = (col + 1) * width // cols
            if right <= left:
                right = min(width, left + 1)
            colors.append(_average(image, (left, top, min(width, right), min(height, bottom))))
    while len(colors) < count:
        colors.append(colors[-1] if colors else "#000000")
    return colors


def picture_color(image) -> str:
    """The color of what this monitor is showing, not the corners or the taskbar."""
    width, height = image.size
    if width < 8 or height < 8:
        return _average(image, (0, 0, max(1, width), max(1, height)))
    margin_x = max(1, width // 14)
    margin_y = max(1, height // 12)
    taskbar = max(1, height // 16)
    box = (margin_x, margin_y, max(margin_x + 2, width - margin_x), max(margin_y + 2, height - margin_y - taskbar))
    return _average(image, box)


def corner_color(image) -> str:
    """The color of this screen's four corners, starting at the bottom left.

    The strip is taped from that corner around the back of the monitor.
    The middle of the picture is not what the strip should copy.
    """
    width, height = image.size
    if width < 4 or height < 4:
        return _average(image, (0, 0, max(1, width), max(1, height)))
    band_x = max(2, width // 6)
    band_y = max(2, height // 6)
    boxes = (
        (0, height - band_y, band_x, height),
        (width - band_x, height - band_y, width, height),
        (width - band_x, 0, width, band_y),
        (0, 0, band_x, band_y),
    )
    total = [0, 0, 0]
    for box in boxes:
        crop = image.crop(box).convert("RGB").resize((1, 1))
        red, green, blue = crop.getpixel((0, 0))[:3]
        total[0] += int(red)
        total[1] += int(green)
        total[2] += int(blue)
    red, green, blue = (part // 4 for part in total)
    return f"#{int(red):02x}{int(green):02x}{int(blue):02x}"


def edges_of(image) -> dict[str, str]:
    width, height = image.size
    band_x = max(1, width // 8)
    band_y = max(1, height // 8)
    return {
        "left": _average(image, (0, 0, band_x, height)),
        "right": _average(image, (width - band_x, 0, width, height)),
        "top": _average(image, (0, 0, width, band_y)),
        "bottom": _average(image, (0, height - band_y, width, height)),
    }
