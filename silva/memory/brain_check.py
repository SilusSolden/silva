"""'What is your current brain on?': Silva checks the PC she runs on the way Task Manager would, page by page
(Processes, Performance: CPU, Memory, Disks, Network, GPU, Startup apps), says it, and stores it.
"Brain" means this computer's parts here. If she doesn't know your power supply she asks for it once
("what's your PSU and its rating?") and works out how much headroom it has.

Nothing opens on screen: she reads the same numbers Task Manager shows, with hidden, windowless checks.
Stored in ~/.silva/memory/my_brain.json ("full_checks", "psu").
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_ASK = re.compile(
    r"^(?:(?:ok|okay|so|hey|silva|now|and)[, ]+)*(?:what(?:'s| is)|whats|what are) (?:your|you) (?:current |whole |full )?"
    r"(?:brain|brains|hardware|system|pc|computer|parts)(?: running)? (?:on|using|doing|at)(?: right now| now| today)?$|"
    r"^(?:(?:ok|okay|so|silva|now)[, ]+)*(?:check|scan|look at|read|test) (?:your|my|the) (?:brain|hardware|system|pc|computer|task manager)"
    r"(?: (?:usage|now|right now|for me|again))*$|"
    r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:what(?:'s| is)|whats) (?:your|my|the) (?:brain|pc|computer|system) using(?: right now| now)?$|"
    r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:how(?:'s| is)|hows) your brain (?:running|holding up|looking)(?: right now| now)?$")
_PSU_Q = re.compile(r"^(?:what(?:'s| is)|whats) (?:your|my|the) (?:psu|power supply)(?: rating)?$|^how (?:big|strong) is (?:your|my|the) (?:psu|power supply)$")
_PSU_SET = re.compile(r"\b(?:psu|power supply)\b.*?\b(?P<w>\d{3,4}) ?(?:w|watts?)\b|\b(?P<w2>\d{3,4}) ?(?:w|watts?)\b", re.I)
_RATING = re.compile(r"\b(?:80 ?(?:\+|plus) ?)?(?P<r>titanium|platinum|gold|silver|bronze|white|standard)\b|\b80 ?(?:\+|plus)\b", re.I)
_PENDING: dict = {"psu_until": 0.0}

# rough most-power-under-load for common processors (watts); anything else: 125 W
_CPU_WATTS = ((r"7600x|7700x|9600x|9700x", 105), (r"7600\b|7700\b|9600\b|9700\b", 65), (r"7800x3d|9800x3d", 120),
              (r"7900x3d|7950x3d", 120), (r"7900x|7950x|9900x|9950x", 170), (r"5600x|5800x\b|5700x", 105),
              (r"i5-1[234]\d00k|i5-14600k", 181), (r"i7-1[234]\d00k", 253), (r"i9-1[234]\d00k", 253))
_RATING_EFF = {"titanium": 0.94, "platinum": 0.92, "gold": 0.90, "silver": 0.88, "bronze": 0.85, "white": 0.80, "standard": 0.80}


def _store():
    from silva.memory import my_brain

    return my_brain


def _run(cmd: list[str], timeout: float = 15.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW).stdout
    except Exception:
        return ""


# ------------------------------------------------------------------ the pages of Task Manager
def _cpu_busy(seconds: float = 0.6) -> float:
    try:
        import psutil

        return float(psutil.cpu_percent(interval=seconds))
    except Exception:
        pass
    if os.name != "nt":
        return 0.0
    import ctypes

    class FT(ctypes.Structure):
        _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]

    def times():
        idle, kernel, user = FT(), FT(), FT()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return [(t.hi << 32) | t.lo for t in (idle, kernel, user)]

    a = times()
    time.sleep(seconds)
    b = times()
    idle, total = b[0] - a[0], (b[1] - a[1]) + (b[2] - a[2])
    return round(100.0 * (1 - idle / total), 1) if total else 0.0


def _memory() -> dict:
    try:
        import psutil

        vm = psutil.virtual_memory()
        return {"total_gb": round(vm.total / 1024 ** 3, 1), "used_gb": round((vm.total - vm.available) / 1024 ** 3, 1), "pct": float(vm.percent)}
    except Exception:
        pass
    if os.name != "nt":
        return {}
    import ctypes

    class MS(ctypes.Structure):
        _fields_ = [("len", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64), ("avail", ctypes.c_uint64),
                    ("tp", ctypes.c_uint64), ("ap", ctypes.c_uint64), ("tv", ctypes.c_uint64), ("av", ctypes.c_uint64), ("x", ctypes.c_uint64)]

    m = MS()
    m.len = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return {"total_gb": round(m.total / 1024 ** 3, 1), "used_gb": round((m.total - m.avail) / 1024 ** 3, 1), "pct": float(m.load)}


def parse_nvidia(text: str) -> list[dict]:
    out = []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 7:
            continue

        def num(v):
            try:
                return float(v)
            except ValueError:
                return 0.0

        out.append({"name": parts[0], "busy_pct": num(parts[1]), "vram_used_gb": round(num(parts[2]) / 1024, 1),
                    "vram_total_gb": round(num(parts[3]) / 1024, 1), "temp_c": num(parts[4]), "power_w": num(parts[5]),
                    "power_limit_w": num(parts[6])})
    return out


def _gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    return parse_nvidia(_run([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
                              "--format=csv,noheader,nounits"], 6))


def _disks() -> list[dict]:
    out = []
    letters = [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ"] if os.name == "nt" else ["/"]
    for root in letters:
        if not os.path.exists(root):
            continue
        try:
            du = shutil.disk_usage(root)
        except OSError:
            continue
        if du.total < 4 * 1024 ** 3:
            continue
        out.append({"drive": root[:1] if os.name == "nt" else root, "total_gb": round(du.total / 1024 ** 3), "free_gb": round(du.free / 1024 ** 3)})
    return out


def parse_tasklist(text: str, top: int = 5) -> list[dict]:
    """Task Manager's Processes page: the programs using the most memory."""
    import csv
    import io

    totals: dict[str, float] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 5:
            continue
        name = row[0].removesuffix(".exe")
        kb = re.sub(r"[^\d]", "", row[4])
        if kb:
            totals[name] = totals.get(name, 0.0) + int(kb) / 1024.0
    return [{"name": n, "mb": round(mb)} for n, mb in sorted(totals.items(), key=lambda kv: -kv[1])[:top]]


def _processes() -> list[dict]:
    try:
        import psutil

        totals: dict[str, float] = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                totals[str(p.info["name"]).removesuffix(".exe")] = totals.get(str(p.info["name"]).removesuffix(".exe"), 0.0) + p.info["memory_info"].rss / 1024 ** 2
            except Exception:
                continue
        return [{"name": n, "mb": round(mb)} for n, mb in sorted(totals.items(), key=lambda kv: -kv[1])[:5]]
    except Exception:
        pass
    return parse_tasklist(_run(["tasklist", "/fo", "csv", "/nh"], 10)) if os.name == "nt" else []


def parse_netstat(text: str) -> int:
    m = re.search(r"^\s*Bytes\s+(\d+)\s+(\d+)", text, re.M)
    return int(m.group(1)) + int(m.group(2)) if m else 0


def _network_mbps(seconds: float = 1.0) -> float:
    try:
        import psutil

        a = psutil.net_io_counters()
        time.sleep(seconds)
        b = psutil.net_io_counters()
        return round((b.bytes_sent + b.bytes_recv - a.bytes_sent - a.bytes_recv) * 8 / 1e6 / seconds, 2)
    except Exception:
        pass
    if os.name != "nt":
        return 0.0
    a = parse_netstat(_run(["netstat", "-e"], 5))
    time.sleep(seconds)
    b = parse_netstat(_run(["netstat", "-e"], 5))
    return round(max(0, b - a) * 8 / 1e6 / seconds, 2) if a and b else 0.0


def _startup_apps() -> int:
    if os.name != "nt":
        return 0
    try:
        import winreg

        count = 0
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Run")
            except OSError:
                continue
            count += winreg.QueryInfoKey(key)[1]
        return count
    except Exception:
        return 0


def _uptime_hours() -> float:
    if os.name != "nt":
        return 0.0
    try:
        import ctypes

        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_uint64
        return round(ctypes.windll.kernel32.GetTickCount64() / 3_600_000, 1)
    except Exception:
        return 0.0


def _own_usage() -> dict:
    """Silva's own share (the "under 10%" she keeps to)."""
    try:
        import psutil

        p = psutil.Process()
        cpu = p.cpu_percent(interval=0.5) / max(1, psutil.cpu_count() or 1)
        mem = p.memory_info().rss / 1024 ** 2
        return {"cpu_pct": round(cpu, 1), "ram_mb": round(mem)}
    except Exception:
        return {}


_DETAILS = (r"$b=Get-CimInstance Win32_BaseBoard|Select -First 1;'BOARD|'+$b.Manufacturer+' '+$b.Product;"
            r"Get-CimInstance Win32_Processor|%{'CPU|'+$_.Name+'|'+$_.NumberOfCores+'|'+$_.NumberOfLogicalProcessors+'|'+$_.MaxClockSpeed};"
            r"Get-CimInstance Win32_PhysicalMemory|%{'RAM|'+$_.Capacity+'|'+$_.ConfiguredClockSpeed};"
            r"Get-PhysicalDisk|%{'DISK|'+$_.FriendlyName+'|'+$_.MediaType+'|'+$_.Size}")


def parse_details(text: str) -> dict:
    out: dict = {"ram_sticks": [], "drives": []}
    for line in text.splitlines():
        kind, _, rest = line.strip().partition("|")
        bits = rest.split("|")
        if kind == "BOARD":
            out["board"] = rest.strip()
        elif kind == "CPU" and len(bits) >= 4:
            out.update(cpu=bits[0].strip(), cores=int(bits[1] or 0), threads=int(bits[2] or 0), max_mhz=int(bits[3] or 0))
        elif kind == "RAM" and len(bits) >= 2 and bits[0].strip().isdigit():
            out["ram_sticks"].append({"gb": round(int(bits[0]) / 1024 ** 3), "mhz": int(bits[1] or 0) if bits[1].strip().isdigit() else 0})
        elif kind == "DISK" and len(bits) >= 3:
            size = int(bits[2]) if bits[2].strip().isdigit() else 0
            out["drives"].append({"name": bits[0].strip(), "type": bits[1].strip(), "gb": round(size / 1e9)})
    return out


def _details(refresh: bool = False) -> dict:
    """Parts that don't change (board, processor cores, memory sticks, drive types): read once a day."""
    data = _store()._load()
    cached = data.get("parts") or {}
    if cached and not refresh and time.time() - float(cached.get("checked", 0)) < 86400:
        return cached
    if os.name != "nt":
        return cached
    got = parse_details(_run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _DETAILS], 25))
    if got.get("cpu") or got.get("board"):
        got["checked"] = time.time()
        data["parts"] = got
        _store()._save(data)
        return got
    return cached


def full_check() -> dict:
    hw = _store().hardware()
    parts = _details()
    check = {"t": time.time(), "cpu": {"name": parts.get("cpu") or hw.get("cpu"), "cores": parts.get("cores"),
                                       "threads": parts.get("threads") or hw.get("threads"), "max_mhz": parts.get("max_mhz"),
                                       "busy_pct": _cpu_busy()},
             "memory": {**_memory(), "sticks": parts.get("ram_sticks") or []}, "gpus": _gpus(), "disks": _disks(),
             "drive_types": parts.get("drives") or [], "network_mbps": _network_mbps(), "top_programs": _processes(),
             "startup_apps": _startup_apps(), "uptime_hours": _uptime_hours(), "board": parts.get("board", ""), "silva": _own_usage()}
    data = _store()._load()
    data["full_checks"] = (data.get("full_checks") or [])[-9:] + [check]
    data["last_full_check"] = check
    _store()._save(data)
    return check


# ------------------------------------------------------------------ power supply
def psu() -> dict:
    return _store()._load().get("psu") or {}


def parse_psu(text: str) -> dict:
    t = str(text or "").lower().replace("-", " ")
    m = _PSU_SET.search(t)
    watts = int(m.group("w") or m.group("w2")) if m else 0
    r = _RATING.search(t)
    rating = (r.group("r") or "standard").lower() if r else ""
    if not watts or not (300 <= watts <= 2000):
        return {}
    return {"watts": watts, "rating": ("80 Plus " + rating.title()) if rating and rating != "standard" else ("80 Plus" if r else ""),
            "said": text.strip()[:120]}


def estimate_draw(check: dict) -> int:
    cpu = str((check.get("cpu") or {}).get("name") or "").lower()
    cpu_w = next((w for pat, w in _CPU_WATTS if re.search(pat, cpu)), 125)
    gpu_w = sum(int(g.get("power_limit_w") or 0) or 220 for g in check.get("gpus") or []) or 0
    return int(cpu_w + gpu_w + 80)  # + board, memory, drives, fans, USB


def psu_words(check: dict | None = None) -> str:
    p = psu()
    if not p:
        return ""
    check = check or (_store()._load().get("last_full_check") or {})
    need = estimate_draw(check)
    head = p["watts"] - need
    rating = f" {p['rating']}" if p.get("rating") else ""
    verdict = ("plenty of room" if head >= 200 else "enough room" if head >= 80 else "it's cutting it close")
    return (f"Power supply: {p['watts']} watts{rating}. Flat out, this PC needs about {need} watts, so that's {verdict}"
            f" ({max(0, head)} watts spare).")


# ------------------------------------------------------------------ talking
def spoken(check: dict) -> str:
    cpu, mem = check.get("cpu") or {}, check.get("memory") or {}
    bits = []
    name = str(cpu.get("name") or "a processor").strip()
    cores = f", {cpu['cores']} cores and {cpu['threads']} threads" if cpu.get("cores") and cpu.get("threads") else ""
    bits.append(f"{name}{cores}, {cpu.get('busy_pct', 0):.0f}% busy")
    if mem:
        speed = (mem.get("sticks") or [{}])[0].get("mhz")
        bits.append(f"{mem.get('total_gb', 0):.0f} GB of memory" + (f" at {speed} MHz" if speed else "") + f", {mem.get('pct', 0):.0f}% used")
    for g in check.get("gpus") or []:
        bits.append(f"{g['name']}, {g['busy_pct']:.0f}% busy, {g['vram_used_gb']} of {g['vram_total_gb']} GB used, {g['temp_c']:.0f} degrees")
    for d in check.get("disks") or []:
        bits.append(f"drive {d['drive']}: {d['free_gb']} GB free of {d['total_gb']}")
    text = "My brain right now: " + "; ".join(bits) + "."
    if check.get("network_mbps"):
        text += f" The network is moving about {check['network_mbps']} megabits a second."
    top = check.get("top_programs") or []
    if top:
        text += " Using the most memory: " + ", ".join(f"{p['name']} ({p['mb']} MB)" for p in top[:3]) + "."
    own = check.get("silva") or {}
    if own:
        text += f" My own share is {own.get('cpu_pct', 0)}% of the processor and {own.get('ram_mb', 0)} MB."
    p = psu_words(check)
    text += (" " + p) if p else ""
    return text + " I saved all of it."


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=False)
    except TypeError:
        assistant.say(line)


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t:
        return False
    if time.time() < _PENDING["psu_until"] and (re.search(r"\d{3,4} ?(?:w|watts?)\b", t) or _RATING.search(t)):
        got = parse_psu(t)
        if not got:
            _say(assistant, "I didn't catch the watts. What's the number on it, like 750 watts?")
            return True
        _PENDING["psu_until"] = 0.0
        data = _store()._load()
        data["psu"] = got
        _store()._save(data)
        _say(assistant, "Got it, saved. " + psu_words())
        return True
    if re.search(r"\b(?:psu|power supply)\b", t) and not parse_psu(t) and re.search(r"\b(?:psu|power supply) is\b", t):
        named = re.sub(r"^.*?\b(?:psu|power supply) is (?:a |an |the )?", "", t).replace(" for your brain", "").strip(" .")
        if re.search(r"\b(?:[bxzha]\d{3}[a-z]*|motherboard|tomahawk|tuf|rog|strix|aorus|gaming plus)\b", named):
            _PENDING["psu_until"] = time.time() + 180
            _say(assistant, f"{named.upper() if len(named) < 30 else named} sounds like a motherboard, not a power supply. Your power supply has its "
                            "own sticker with the watts, like 750 W, and maybe a rating like 80 Plus Gold. What does yours say?")
            return True
        if named:
            _PENDING["psu_until"] = time.time() + 180
            _say(assistant, f"Got it, {named}. How many watts is it? It's on the sticker, like 750 watts.")
            return True
    if re.search(r"\b(?:psu|power supply)\b", t) and parse_psu(t) and re.search(r"\b(?:my|the|your|it'?s|is)\b", t):
        data = _store()._load()
        data["psu"] = parse_psu(t)
        _store()._save(data)
        _say(assistant, "Saved. " + psu_words())
        return True
    if _PSU_Q.match(t):
        words = psu_words()
        if words:
            _say(assistant, words)
        else:
            _PENDING["psu_until"] = time.time() + 120
            _say(assistant, "I can't read the power supply from Windows. What's your PSU, and its rating? Like 750 watts, 80 Plus Gold.")
        return True
    if not _ASK.match(t):
        return False
    _say(assistant, "Checking my brain, the way Task Manager sees it. One moment.")

    def work() -> None:
        try:
            check = full_check()
            line = spoken(check)
        except Exception as exc:
            line = f"I couldn't read all of it: {exc}"
            check = {}
        if not psu():
            _PENDING["psu_until"] = time.time() + 180
            line += " One thing I can't see is your power supply. What's your PSU, and its rating? Like 750 watts, 80 Plus Gold."
        _say(assistant, line)

    threading.Thread(target=work, name="silva-brain-check", daemon=True).start()
    return True


def can_handle(need: dict) -> tuple[bool, str]:
    """Could this PC take something new (for her wishlist)? need: {"ram_gb", "vram_gb", "cpu_pct"}."""
    check = _store()._load().get("last_full_check") or {}
    hw = _store().hardware()
    ram_total = float((check.get("memory") or {}).get("total_gb") or hw.get("ram_gb") or 16)
    vram = float(sum(g.get("vram_total_gb", 0) for g in check.get("gpus") or []) or hw.get("vram_gb") or 0)
    want_ram, want_vram, want_cpu = float(need.get("ram_gb", 0)), float(need.get("vram_gb", 0)), float(need.get("cpu_pct", 0))
    if want_vram and not vram:
        return False, "it needs a graphics card I can't find"
    if want_vram > vram * 0.25:
        return False, f"it needs {want_vram:g} GB of graphics memory, and I keep your {vram:g} GB card free for games"
    if want_ram > ram_total * 0.1:
        return False, f"it needs {want_ram:g} GB of memory, more than the 10% of your {ram_total:g} GB I allow myself"
    if want_cpu > 10:
        return False, f"it would use about {want_cpu:g}% of the processor, over my 10% limit"
    return True, (f"yes: about {want_ram:g} GB of your {ram_total:g} GB of memory" + (f" and {want_vram:g} GB of graphics memory" if want_vram else "")
                  + f", under {max(1, int(want_cpu or 1))}% of the processor")
