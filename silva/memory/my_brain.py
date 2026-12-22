"""Her brain = this computer. Silva knows what she runs on, treats it well, and plans for upgrades.

"Brain" here means computer parts (processor, graphics card, memory, drives), never the human brain:
  "this is your brain", "what you see behind me is your brain", "this PC is your body", "these are your parts"
      -> she looks at the hardware she's running on and says what it is
  "treat it well", "don't overload your brain", "keep your code simple"
      -> she remembers it, and every program or fix she writes is checked against what this PC can take
  "I'm planning to get you a new faster brain soon", "your new brain will be a Ryzen 9 9950X",
  "this is your new graphics card: RTX 5090"
      -> she notes the plan, looks the part up, and puts it on a cost board ("Silva's new brain") under her own
         title for it ("Brain core (processor): AMD Ryzen 9 9950X")
  "what's your brain", "what are you running on", "what are your parts", "how's your brain doing"
      -> what she runs on, how busy it is right now, and the limits she keeps
  "what AI do you use", "how do you hear / see / think / talk", "explain your brain in detail", "what can you run"
      -> the programs and models she really uses (from her own settings and files), plain or in detail
  "can you run llama 3 70b?", "could your brain handle a 7b model?"
      -> worked out from its size against her memory and graphics card (which she leaves to your games)
Questions about the HUMAN brain ("how does the brain work", "my brain hurts") are left alone: they aren't about her.

Phrases: thousands of ways (count_ways()); STARTS x THINGS x HER_WORDS x ENDS, plus care and upgrade forms.
Stored in ~/.silva/memory/my_brain.json.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR

STORE = CONFIG_DIR / "memory" / "my_brain.json"
_LOCK = threading.Lock()


# ------------------------------------------------------------------ what she runs on
def _cpu_name() -> str:
    if os.name == "nt":
        try:
            import winreg

            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except Exception:
            pass
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or "unknown processor"


def _ram_gb() -> float:
    try:
        import psutil

        return psutil.virtual_memory().total / 1024 ** 3
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MEM(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEM()
            m.dwLength = ctypes.sizeof(MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 1024 ** 3
        except Exception:
            pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
    except Exception:
        return 0.0


def _gpu() -> tuple[str, float]:
    exe = shutil.which("nvidia-smi")
    if exe:
        try:
            flags = 0x08000000 if os.name == "nt" else 0  # no window
            out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True,
                                 text=True, timeout=4, creationflags=flags).stdout.strip().splitlines()
            if out:
                name, mem = [x.strip() for x in out[0].split(",")[:2]]
                return name, float(mem) / 1024
        except Exception:
            pass
    if os.name == "nt":
        try:
            import winreg

            base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            for i in range(4):
                try:
                    key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + f"\\{i:04d}")
                    return str(winreg.QueryValueEx(key, "DriverDesc")[0]), 0.0
                except OSError:
                    continue
        except Exception:
            pass
    return "", 0.0


def hardware(refresh: bool = False) -> dict:
    """What she runs on (checked once a day; it barely changes)."""
    data = _load()
    hw = data.get("hardware") or {}
    if hw and not refresh and time.time() - float(hw.get("checked", 0)) < 86400:
        return hw
    gpu, vram = _gpu()
    try:
        disk = shutil.disk_usage(str(Path.home()))
        disk_free, disk_total = disk.free / 1024 ** 3, disk.total / 1024 ** 3
    except Exception:
        disk_free = disk_total = 0.0
    def num(value) -> float:
        try:
            return float(value)
        except Exception:
            return 0.0

    hw = {"cpu": str(_cpu_name()), "threads": int(os.cpu_count() or 1), "ram_gb": round(num(_ram_gb()), 1), "gpu": str(gpu or ""),
          "vram_gb": round(num(vram), 1),
          "disk_free_gb": round(num(disk_free)), "disk_total_gb": round(num(disk_total)), "os": platform.platform(terse=True),
          "checked": time.time()}
    data["hardware"] = hw
    _save(data)
    return hw


def busy_now() -> dict:
    """How hard the PC is working right now (processor and memory, percent)."""
    try:
        import psutil

        return {"cpu": float(psutil.cpu_percent(interval=0.3)), "ram": float(psutil.virtual_memory().percent)}
    except Exception:
        return {}


def limits() -> dict:
    """What her own programs may use, from this PC's size (a small slice, so games and you come first)."""
    hw = hardware()
    threads = int(hw.get("threads") or os.cpu_count() or 2)
    ram = float(hw.get("ram_gb") or 8)
    gentle = bool(_load().get("care"))
    return {"threads": max(1, threads // (6 if gentle else 4)), "memory_mb": int(min(4096, ram * 1024 * (0.06 if gentle else 0.1))),
            "seconds": 60, "gpu": False}


_RISKS = (
    (re.compile(r"\bwhile\s+(?:True|1)\s*:(?![\s\S]{0,400}?\b(?:sleep|break|return)\b)"), "an endless loop with no pause or way out"),
    (re.compile(r"\b(?:multiprocessing|ProcessPoolExecutor|os\.fork)\b"), "starting extra processes"),
    (re.compile(r"\bmax_workers\s*=\s*(\d+)"), "workers"),
    (re.compile(r"\brange\(\s*(?:10\s*\*\*\s*(?:[89]|\d\d)|\d{9,})"), "a loop of a billion steps or more"),
    (re.compile(r"\[\s*[^\]]{0,20}\]\s*\*\s*(?:10\s*\*\*\s*(?:[89]|\d\d)|\d{9,})"), "a list of a billion items"),
    (re.compile(r"\b(?:torch|cupy|tensorflow|\.cuda\(|device\s*=\s*['\"]cuda)"), "using the graphics card"),
    (re.compile(r"\bnp\.(?:zeros|ones|empty|random\.\w+)\(\s*\(?\s*(?:10\s*\*\*\s*(?:[89]|\d\d)|\d{9,})"), "a huge array"),
)


def code_risks(code: str) -> list[str]:
    """Why this code could overload her brain (empty list = fine). Used before she runs anything she wrote."""
    out = []
    lim = limits()
    for rx, why in _RISKS:
        for m in rx.finditer(code or ""):
            if why == "workers":
                if int(m.group(1)) > lim["threads"]:
                    out.append(f"{m.group(1)} workers (my limit on this PC is {lim['threads']})")
                continue
            out.append(why)
            break
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------ memory
def _load() -> dict:
    try:
        data = json.loads(Path(STORE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: dict) -> None:
    path = Path(STORE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def note(kind: str, text: str) -> None:
    with _LOCK:
        data = _load()
        data.setdefault("notes", []).append({"kind": kind, "text": text, "t": time.time()})
        data["notes"] = data["notes"][-200:]
        if kind == "care":
            data["care"] = True
        _save(data)


# ------------------------------------------------------------------ the parts of a computer
PART_KINDS = (
    ("processor", "Brain core (processor)", r"\b(?:cpu|processor|ryzen|threadripper|epyc|intel core|core i[3579]|core ultra|i[3579][- ]\d{4,5}\w*|xeon|apple m\d)\b"),
    ("graphics card", "Vision and math card (graphics card)", r"\b(?:gpu|graphics card|video card|rtx|gtx|radeon|rx ?\d{4}|arc a\d{3}|geforce)\b"),
    ("memory", "Short-term memory (RAM)", r"\b(?:ram|memory|ddr[45]|dimm|\d+ ?gb (?:of )?(?:ram|memory)|corsair vengeance|g\.?skill)\b"),
    ("storage", "Long-term memory (drive)", r"\b(?:ssd|nvme|hard drive|hdd|m\.2|\d+ ?tb|samsung 9[89]0|wd black|drive)\b"),
    ("motherboard", "Nervous system (motherboard)", r"\b(?:motherboard|mobo|mainboard|[abxz]\d{3}[e]?\b|b650|x670|x870|z790|b850)\b"),
    ("power supply", "Heart (power supply)", r"\b(?:psu|power supply|\d{3,4} ?w(?:att)?s?\b)"),
    ("cooler", "Cooling (cooler)", r"\b(?:cooler|aio|liquid cool\w*|heatsink|noctua|fans?)\b"),
    ("case", "Body (case)", r"\b(?:case|chassis|tower)\b"),
)


def part_kind(name: str) -> tuple[str, str]:
    t = name.lower()
    for kind, title, rx in PART_KINDS:
        if re.search(rx, t):
            return kind, title
    return "part", "Upgrade part"


def add_upgrade_part(name: str) -> dict:
    """Look the part up and put it on the "Silva's new brain" cost board under her own title."""
    kind, title = part_kind(name)
    note("upgrade_part", f"{title}: {name}")
    try:
        from silva.projects import kinds

        board, total, found = kinds.fill_cost_board({"name": "Silva's new brain"}, [{"name": name, "role": title, "qty": 1}], pause=0)
        return {"kind": kind, "title": title, "board": board, "total": total, "found": bool(found)}
    except Exception as exc:
        return {"kind": kind, "title": title, "board": "", "total": 0.0, "found": False, "error": str(exc)}


# ------------------------------------------------------------------ the many ways to say it
STARTS = ("", "silva", "hey silva", "okay", "ok", "alright", "so", "listen", "look", "hey", "you know", "just so you know", "fyi",
          "remember", "remember that", "i want you to know", "i want you to know that", "understand that", "know that", "now",
          "well", "see", "by the way", "real quick", "check it out")
THINGS = ("this", "that", "this computer", "this pc", "this machine", "this tower", "this box", "this rig", "this setup",
          "this system", "that computer", "that pc", "that machine", "that tower", "the computer", "the pc", "my computer",
          "my pc", "what you see behind me", "the thing behind me", "the computer behind me", "the pc behind me",
          "what's behind me", "what you're running on", "what you run on", "the hardware", "this hardware", "these",
          "these parts", "those parts", "all this", "all of this", "everything in here", "this right here",
          "the computer you're on", "the pc you're on")
BE = ("is", "'s", "are", "is basically", "is kind of", "is like", "pretty much is", "is literally", "will always be", "counts as")
HER = ("your brain", "your body", "your system", "your parts", "your hardware", "your home", "your computer", "your pc",
       "your rig", "your machine", "your head", "your mind", "your house", "you", "what you are", "what you run on",
       "what you live on", "what keeps you running", "your engine", "your heart", "your insides", "your guts", "your core",
       "your physical body", "your own brain", "your own parts", "your own system")
ENDS = ("", "silva", "okay", "ok", "alright", "got it", "you know", "remember that", "so treat it well", "so take care of it",
        "so be careful", "so don't overload it", "so don't break it", "so keep it simple", "so be nice to it", "right")

_CARE = re.compile(
    r"\b(?:treat (?:it|them|this|that|your (?:brain|body|system|parts|computer|pc|self)|yourself) (?:well|right|good|gently|nicely|with care)"
    r"|take (?:good )?care of (?:it|them|this|your (?:brain|body|system|parts|computer|pc|hardware)|yourself)"
    r"|(?:don'?t|do not|never|try not to) (?:overload|overwork|overheat|crash|fry|burn out|max out|stress|break|push|hurt|kill|slam|choke)"
    r"(?: out)? (?:it|them|this|that|your (?:brain|body|system|parts|computer|pc|hardware|cpu|gpu|processor|memory|ram)|yourself)"
    r"|(?:keep|make) (?:your )?(?:code|programs|scripts|stuff|things|it|everything) (?:simple|light|small|easy|lean|gentle)(?: on (?:it|your (?:brain|system|parts)))?"
    r"|(?:don'?t|do not|never) (?:write|run|make) (?:code|programs|scripts|anything) (?:that|which) (?:will |could |might |would )?"
    r"(?:overload|crash|overheat|fry|max out|break|freeze|hurt)(?: (?:it|them|you|your (?:brain|system|parts)))?"
    r"|be (?:gentle|careful|nice) (?:with|on|to) (?:it|them|your (?:brain|body|system|parts|computer|pc|hardware)|yourself))\b")
_UPGRADE = re.compile(
    r"\b(?:i'?m|i am|we'?re|we are|i'?ll|i will|i plan(?:ning)?(?: on| to)?|i'?m planning(?: on| to)?|i want to|i'?m going to|i'?m gonna|"
    r"gonna|going to|soon i'?ll|someday i'?ll|eventually i'?ll|at some point i'?ll)\s+(?:be\s+)?(?:get(?:ting)?|buy(?:ing)?|build(?:ing)?|"
    r"upgrad(?:e|ing)|giv(?:e|ing))\s+(?:you\s+)?(?:a\s+|an\s+|some\s+)?(?:(?:new|faster|better|bigger|stronger|upgraded|more powerful|"
    r"quicker|smarter|and)\s+){0,4}(?:brain|body|computer|pc|rig|system|parts|hardware|machine|setup|home)"
    r"(?:\s+for you)?|\bupgrad(?:e|ing) (?:your )?(?:brain|body|computer|pc|rig|system|parts|hardware)")
_NEW_PART = re.compile(
    r"^(?:(?:your|the) )?new (?:brain|part|parts|processor|cpu|graphics card|gpu|video card|ram|memory|drive|ssd|motherboard|"
    r"power supply|psu|cooler|case)(?: (?:will be|is going to be|is gonna be|is|will be an?|is an?))?[\s,:]+(?P<p>.+)$"
    r"|^(?:i'?m|i am|i'?ll be|i will be|i'?m going to be|i'?m gonna be) (?:getting|buying|ordering|grabbing) you (?:an? |the )?(?P<q>.+)$"
    r"|^(?:this|that|it) (?:is|'s) (?:the|your|a) (?:new )?(?:part|parts|piece|upgrade)[\s,:]+(?P<r>.+)$"
    r"|^add (?P<s>.+?) to (?:your|the) (?:new brain|brain upgrade|upgrade) (?:list|board|cost board)$")
_ASK = re.compile(
    r"^(?:what(?:'s| is) (?:your brain|in your brain|your body|your system|your hardware)|what are your parts|what (?:are|do) you run(?:ning)? on|"
    r"what computer are you (?:on|running on|in)|what (?:pc|hardware|computer) (?:are you|do you) (?:use|have|run on)|"
    r"how(?:'s| is) your brain(?: doing)?|how (?:busy|hot|tired) is your brain|how much can your brain (?:take|handle)|"
    r"what are your (?:limits|specs)|what(?:'s| are) your specs|tell me about your (?:brain|body|parts|hardware|computer))$")
_SOFTWARE = re.compile(
    r"^(?:what|which) (?:ai|a i|models?|programs?|software|brains?)(?: (?:do|are) you)? (?:use|using|run|running|have|made of|built on)(?: on)?"
    r"|^what(?:'s| is| are) (?:your|ur) (?:ai|a i) ?(?:brain|system|models?|programs?|setup)?$|^what are you made of"
    r"|^how do you (?:think|hear|listen|see|talk|speak|work|learn|understand)|^what can(?:'?t| not)? you run|^what can(?:'?t| not)? your brain (?:run|handle)"
    r"|^(?:explain|tell me about|describe) (?:your (?:ai|a i|brain|system|models?|programs?)|how you work)"
    r"|^how (?:does|do) your (?:brain|ai|system|mind) work")
_CAN_RUN = re.compile(r"^(?:can|could|would|will) (?:you|your brain|your (?:pc|computer|system)) (?:run|handle|load|use|fit) (?:a |an |the )?(?P<what>.+?)(?: model)?$"
                      r"|^(?:are you|is your brain) able to run (?:a |an |the )?(?P<what2>.+?)(?: model)?$")
_DETAIL = re.compile(r"\b(?:in detail|detailed|advanced|technical|deep ?dive|the nerdy version|everything|all of it|specs)\b")
# the human brain: never about her
_HUMAN = re.compile(r"\b(?:human brain|the brain (?:works|does|is made)|how does the brain|my brain|his brain|her brain|their brain|"
                    r"brain (?:cells?|surgery|damage|tumou?r|injury|freeze|fog|waves?|scan|stem|health|power food)|neurons?|"
                    r"cerebr\w*|lobes?|brainstorm\w*|brain teaser|no brainer|brainwash\w*)\b")


def _alt(items) -> str:
    return "|".join(re.escape(i).replace("'", "'?").replace(r"\ ", r"\s+") for i in sorted(items, key=len, reverse=True) if i)


_IS_YOURS = re.compile(rf"^(?:(?:{_alt(STARTS)})[\s,]+)*(?:{_alt(THINGS)})\s+(?:{_alt(BE)})\s+(?:{_alt(HER)})"
                       rf"(?:[\s,.]+(?:{_alt(ENDS)}))*$")


def count_ways() -> int:
    return len(STARTS) * len(THINGS) * len(BE) * len(HER) * len(ENDS)


def _norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' .,:]+", " ", t)
    return " ".join(t.split()).strip(" .,")


def intent(text: str) -> tuple[str, str]:
    """('yours'|'care'|'upgrade'|'part'|'ask'|'', detail)."""
    t = _norm(text)
    if not t or _HUMAN.search(t):
        return "", ""
    m = _NEW_PART.match(t)
    if m:
        part = (m.group("p") or m.group("q") or m.group("r") or m.group("s") or "").strip(" .,")
        if m.group("q") and part_kind(part)[0] == "part":
            part = ""  # "I'm getting you a present" isn't a computer part
        if part and not re.fullmatch(r"(?:brain|computer|pc|one|faster one|better one|new brain|new computer)", part):
            return "part", part
    if _ASK.match(t):
        return "ask", ""
    m = _CAN_RUN.match(t)
    if m and re.search(r"\d+(?:\.\d+)? ?b\b|\b(?:llama|mistral|qwen|phi|gemma|deepseek|gpt|stable diffusion|sdxl|flux|whisper|model)\b", t):
        return "canrun", (m.group("what") or m.group("what2") or "").strip()
    if _SOFTWARE.search(t):
        return "software", "detail" if _DETAIL.search(t) else ""
    if _IS_YOURS.match(t):
        return "yours", ""
    if _UPGRADE.search(t):
        return "upgrade", ""
    if _CARE.search(t):
        return "care", ""
    return "", ""


# ------------------------------------------------------------------ the AI parts she really runs
def _have(rel: str) -> bool:
    return (CONFIG_DIR / "models" / rel).exists()


def software() -> list[dict]:
    """What each part of her is, from her own settings and files: {"part", "basic", "detail"}."""
    try:
        from silva.config import load_config

        cfg = load_config()
    except Exception:
        cfg = {}
    whisper = str(cfg.get("stt_offline_model", "small.en"))
    threads = cfg.get("stt_offline_threads", 2)
    coder = str(cfg.get("coding_model") or "qwen2.5-coder:7b")
    seeing = [name for name, rel in (("YOLO11n (objects and body points)", "yolo11n_320.onnx"),
                                     ("InsightFace (faces)", "insightface/w600k_mbf.onnx"),
                                     ("FER+ (expressions)", "emotion-ferplus-8.onnx"),
                                     ("MobileNetV2 (what things are)", "mobilenetv2-12.onnx"),
                                     ("MediaPipe (hands, face mesh)", "hand_landmarker.task")) if _have(rel)]
    return [
        {"part": "hearing", "basic": "I hear with Whisper, a speech-to-text model that runs right on this PC, after a small "
                                     "noise cleaner and a voice detector that tells your talking from background sound.",
         "detail": f"Hearing: Silero voice detection, a spectral-gating noise cleaner, then Whisper {whisper} (int8) on {threads} "
                   "processor threads, with your confirmed words given to it as hints. Only runs while you talk."},
        {"part": "voice", "basic": "I talk with Kokoro, a small voice model on this PC.",
         "detail": f"Voice: Kokoro text-to-speech on the processor (voice {cfg.get('kokoro_voice', 'af_bella')}), "
                   "with my tone and your words applied to each line first."},
        {"part": "talking", "basic": "My conversation comes from my own rules and memories, not a big chat model, "
                                     "so I'm quick and private but I don't make things up the way big AIs do.",
         "detail": "Conversation: rule-based wording plus my memories and live facts (weather, news, what you taught me). "
                   f"For coding help I use a local model through Ollama ({coder}, falling back to qwen2.5-coder:3b)."},
        {"part": "seeing", "basic": "I see through the webcam with a few small vision models that find faces, hands, "
                                    "your body, and things around you.",
         "detail": "Seeing: " + (", ".join(seeing) if seeing else "not set up yet") + ", plus moondream (through Ollama) "
                   "to name pictures I saved. All on the processor, a few frames a second, under about 2% of it."},
        {"part": "learning", "basic": "I learn skills from Wikipedia and quick web searches, and from how you talk to me, "
                                      "and nothing gets added to me until you say yes.",
         "detail": "Learning: skills from Wikipedia and DuckDuckGo snippets, hearing fixes and wording from our "
                   "conversations, all waiting on my Learning page for your approval; code changes are tested on a copy of me first."},
    ]


def _params_b(name: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)\s*b\b", name.lower())
    if m:
        return float(m.group(1))
    known = {"phi": 3.8, "gemma": 7, "mistral": 7, "llama": 8, "qwen": 7, "deepseek": 7, "whisper": 0.25, "moondream": 1.9}
    return next((v for k, v in known.items() if k in name.lower()), 0.0)


def can_run(name: str) -> str:
    """Can her brain run this model? Worked out from its size, her memory and her graphics card."""
    hw = hardware()
    ram = float(hw.get("ram_gb") or 8)
    vram = float(hw.get("vram_gb") or 0)
    low = name.lower()
    if re.search(r"stable diffusion|sdxl|flux|image generat", low):
        return (f"Image models like {name} really want the graphics card. I have {hw.get('gpu') or 'no graphics card'}"
                + (f" with {vram:.0f} GB, so it fits, but I only use it when you're not gaming and you've allowed it."
                   if vram >= 6 else ", so it would be very slow on the processor."))
    size_b = _params_b(name)
    if not size_b:
        return f"I can't tell how big {name} is. Tell me its size, like 7B or 70B, and I'll work it out."
    need = size_b * 0.6 + 0.5  # 4-bit: about 0.6 GB per billion parameters, plus working room
    mine = ram * 0.5  # half the memory, so your games and Windows keep the rest
    if need <= 2.5:
        verdict = f"Yes, easily: about {need:.1f} GB. It runs fine on the processor."
    elif need <= mine:
        verdict = (f"Yes: it needs about {need:.0f} GB and I can use about {mine:.0f} GB of my {ram:.0f} GB. On the processor it's "
                   f"slow-ish (a few words a second)" + (f"; on the {vram:.0f} GB graphics card it'd be quick, but that's yours for games." if need <= vram else "."))
    elif need <= ram * 0.8:
        verdict = (f"Barely: it needs about {need:.0f} GB of my {ram:.0f} GB, so it would be very slow and squeeze everything else. "
                   "Not while you're gaming.")
    else:
        verdict = f"No: it needs about {need:.0f} GB and I only have {ram:.0f} GB of memory" + (f" and {vram:.0f} GB on the graphics card." if vram else ".")
    return f"{name}: {verdict}"


def explain_ai(detail: bool = False) -> str:
    parts = software()
    if detail:
        return " ".join(p["detail"] for p in parts) + " " + describe(short=False)
    return " ".join(p["basic"] for p in parts[:4]) + " Ask me for the detailed version any time."


# ------------------------------------------------------------------ talking
def describe(short: bool = False) -> str:
    hw = hardware()
    def a(word: str) -> str:
        return ("an " if word[:1].lower() in "aeiou" else "a ") + word

    bits = [f"{a(hw.get('cpu') or 'processor')} with {hw.get('threads')} threads", f"{hw.get('ram_gb', 0):.0f} GB of memory"]
    if hw.get("gpu"):
        bits.append(a(hw["gpu"]) + (f" with {hw['vram_gb']:.0f} GB" if hw.get("vram_gb") else "") + " that I leave alone for your games")
    if hw.get("disk_total_gb"):
        bits.append(f"{hw['disk_free_gb']} GB free of {hw['disk_total_gb']} GB")
    line = "My brain is this PC: " + ", ".join(bits[:-1]) + (", and " if len(bits) > 1 else "") + bits[-1] + "."
    if short:
        return line
    lim = limits()
    return (line + f" I keep my own programs to {lim['threads']} thread{'s' if lim['threads'] != 1 else ''} and about "
            f"{lim['memory_mb'] // 100 * 100} MB, no graphics card, and stop them after {lim['seconds']} seconds, so I never overload it.")


def handle(assistant, text: str, say) -> bool:
    kind, detail = intent(text)
    if not kind:
        return False
    if kind == "ask":
        now = busy_now()
        say(assistant, describe() + (f" Right now it's {now['cpu']:.0f}% busy and {now['ram']:.0f}% of memory is used." if now else ""))
        return True
    if kind == "software":
        say(assistant, explain_ai(detail=bool(detail)))
        return True
    if kind == "canrun":
        say(assistant, can_run(detail))
        return True
    if kind == "yours":
        note("identity", _norm(text))
        try:  # if her eyes are on, she takes a look at it too
            from silva.vision import eyes

            if eyes.running():
                eyes.send_command("look", timeout=6.0)
        except Exception:
            pass
        say(assistant, describe(short=True) + " Got it, this is me, so I'll take care of it: everything I write is checked so it "
            "can't overload it.")
        return True
    if kind == "care":
        note("care", _norm(text))
        lim = limits()
        say(assistant, f"I will. I'll keep my code simple and light: at most {lim['threads']} thread{'s' if lim['threads'] != 1 else ''}, "
            f"about {lim['memory_mb'] // 100 * 100} MB, no graphics card, and anything that could run away gets stopped before it starts.")
        return True
    if kind == "upgrade":
        note("upgrade_plan", _norm(text))
        say(assistant, "A new brain? That's exciting. I'll remember it. When you know the parts, just tell me, like "
            "\"your new processor will be a Ryzen 9\", and I'll price them on a cost board for it.")
        return True
    if kind == "part":
        k, title = part_kind(detail)
        say(assistant, f"Ooh, nice. Looking up {detail} as my {title.split(' (')[0].lower()}; it'll go on the Silva's new brain cost board.")

        def work():
            got = add_upgrade_part(detail)
            if got.get("board"):
                say(assistant, f"Added {title}: {detail} to the {got['board']} cost board"
                    + (f". Total so far about ${got['total']:,.0f}." if got.get("found") else ". I couldn't find a price yet; the board keeps checking."))
            else:
                say(assistant, "I couldn't open the cost board right now, but I wrote the part down.")

        threading.Thread(target=work, name="silva-brain-part", daemon=True).start()
        return True
    return False
