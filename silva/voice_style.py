"""Silva's speaking voice: which Kokoro voice, accent, speed, and voices she makes herself (blends).

Say or type, for example:
  "what voices do you have" / "what accents can you do"
  "use a British accent" / "talk with an American accent" / "try a French accent"
  "use a male voice" / "use a female voice" / "use the Emma voice" / "switch your voice to George"
  "make a new voice called Nova that's 70 percent Bella and 30 percent Emma" / "mix Bella and Sky"
  "make your voice a bit deeper" / "make your voice brighter"
  "talk faster" / "talk slower" / "normal speed"
  "go back to your normal voice"
Everything runs on the processor (Kokoro), offline. Settings: kokoro_voice, kokoro_speed, kokoro_custom_voices.
"""

from __future__ import annotations

import re
import time
from typing import Any

from silva.config import load_config, save_config

DEFAULT = "af_bella"

VOICES: dict[str, tuple[str, str, str, str]] = {
    # id: (name, accent, kind, sound)
    "af_bella": ("Bella", "American", "female", "warm (your usual)"),
    "af_heart": ("Heart", "American", "female", "bright and friendly"),
    "af_nicole": ("Nicole", "American", "female", "soft, close-up"),
    "af_sarah": ("Sarah", "American", "female", "clear"),
    "af_sky": ("Sky", "American", "female", "light and young"),
    "af_nova": ("Nova", "American", "female", "smooth"),
    "af_jessica": ("Jessica", "American", "female", "casual"),
    "af_river": ("River", "American", "female", "calm"),
    "af_alloy": ("Alloy", "American", "female", "even"),
    "af_aoede": ("Aoede", "American", "female", "airy"),
    "af_kore": ("Kore", "American", "female", "firm"),
    "am_michael": ("Michael", "American", "male", "steady"),
    "am_adam": ("Adam", "American", "male", "deep"),
    "am_eric": ("Eric", "American", "male", "plain"),
    "am_liam": ("Liam", "American", "male", "young"),
    "am_onyx": ("Onyx", "American", "male", "low and rich"),
    "am_puck": ("Puck", "American", "male", "playful"),
    "am_echo": ("Echo", "American", "male", "soft"),
    "am_fenrir": ("Fenrir", "American", "male", "rough"),
    "bf_emma": ("Emma", "British", "female", "warm"),
    "bf_isabella": ("Isabella", "British", "female", "bright"),
    "bf_alice": ("Alice", "British", "female", "crisp"),
    "bf_lily": ("Lily", "British", "female", "gentle"),
    "bm_george": ("George", "British", "male", "deep"),
    "bm_daniel": ("Daniel", "British", "male", "clear"),
    "bm_lewis": ("Lewis", "British", "male", "warm"),
    "bm_fable": ("Fable", "British", "male", "storyteller"),
    # English spoken by voices made for other languages: an accent (experimental, can sound odd)
    "ff_siwis": ("Siwis", "French", "female", "French accent (experimental)"),
    "ef_dora": ("Dora", "Spanish", "female", "Spanish accent (experimental)"),
    "em_alex": ("Alex", "Spanish", "male", "Spanish accent (experimental)"),
    "if_sara": ("Sara", "Italian", "female", "Italian accent (experimental)"),
    "im_nicola": ("Nicola", "Italian", "male", "Italian accent (experimental)"),
    "pf_dora": ("Dora (Portuguese)", "Portuguese", "female", "Brazilian accent (experimental)"),
    "hf_alpha": ("Alpha", "Indian", "female", "Indian accent (experimental)"),
    "hm_omega": ("Omega", "Indian", "male", "Indian accent (experimental)"),
}
ACCENT_PICK = {  # accent -> (female, male)
    "american": ("af_bella", "am_michael"), "british": ("bf_emma", "bm_george"), "english": ("bf_emma", "bm_george"),
    "uk": ("bf_emma", "bm_george"), "french": ("ff_siwis", "ff_siwis"), "spanish": ("ef_dora", "em_alex"),
    "italian": ("if_sara", "im_nicola"), "portuguese": ("pf_dora", "pf_dora"), "brazilian": ("pf_dora", "pf_dora"),
    "indian": ("hf_alpha", "hm_omega"),
}


def _config() -> dict:
    return load_config()


def current() -> tuple[str, str, float]:
    """(voice id or custom name, Kokoro language, speed)."""
    cfg = _config()
    voice = str(cfg.get("kokoro_voice") or DEFAULT)
    speed = max(0.6, min(1.5, float(cfg.get("kokoro_speed") or 1.0)))
    base = voice
    custom = (cfg.get("kokoro_custom_voices") or {}).get(voice)
    if custom:
        base = max(custom.get("mix") or [[DEFAULT, 1.0]], key=lambda m: m[1])[0]
    lang = "en-gb" if base.startswith(("bf_", "bm_")) else "en-us"
    return voice, lang, speed


_STYLE_CACHE: dict = {}


def style_for(engine, voice: str):
    """A Kokoro voice name, or a blended style for a voice she made."""
    custom = (_config().get("kokoro_custom_voices") or {}).get(voice)
    if not custom:
        return voice if voice in VOICES or voice.count("_") == 1 else DEFAULT
    key = (voice, tuple(tuple(m) for m in custom.get("mix") or []))
    if key in _STYLE_CACHE:
        return _STYLE_CACHE[key]
    total = sum(float(w) for _v, w in custom["mix"]) or 1.0
    style = None
    for name, weight in custom["mix"]:
        part = engine.get_voice_style(name) * (float(weight) / total)
        style = part if style is None else style + part
    _STYLE_CACHE.clear()
    _STYLE_CACHE[key] = style
    return style


def set_voice(voice: str) -> None:
    cfg = _config()
    cfg["kokoro_voice"] = voice
    save_config(cfg)


def describe(voice: str) -> str:
    custom = (_config().get("kokoro_custom_voices") or {}).get(voice)
    if custom:
        parts = ", ".join(f"{int(round(w * 100))}% {VOICES.get(v, (v,))[0]}" for v, w in custom["mix"])
        return f"{voice} (my own voice: {parts})"
    name, accent, kind, sound = VOICES.get(voice, (voice, "", "", ""))
    return f"{name}, {accent} {kind}, {sound}".strip(", ")


def _find_voice(text: str) -> str:
    text = text.lower()
    custom = _config().get("kokoro_custom_voices") or {}
    for name in sorted(custom, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name.lower())}\b", text):
            return name
    for vid, (name, *_rest) in VOICES.items():
        if re.search(rf"\b{re.escape(name.lower())}\b", text) or vid in text:
            return vid
    return ""


def _named_parts(text: str) -> list[tuple[str, float]]:
    """"70 percent bella and 30 percent emma" / "bella and emma" / "mostly bella with a bit of george"."""
    found = []
    for vid, (name, *_rest) in VOICES.items():
        m = re.search(rf"(?:(\d{{1,3}})\s*(?:%|percent)\s*(?:of\s+)?)?\b{re.escape(name.lower())}\b", text)
        if m:
            found.append((m.start(), vid, float(m.group(1)) if m.group(1) else None))
    found.sort()
    if not found:
        return []
    if all(w is None for _p, _v, w in found):
        if "mostly" in text and len(found) >= 2:
            weights = [0.75] + [0.25 / (len(found) - 1)] * (len(found) - 1)
        else:
            weights = [1.0 / len(found)] * len(found)
    else:
        given = sum(w for _p, _v, w in found if w is not None)
        rest = [i for i, (_p, _v, w) in enumerate(found) if w is None]
        weights = [(w / 100.0) if w is not None else max(0.0, (100 - given) / 100.0 / max(1, len(rest))) for _p, _v, w in found]
    return [(vid, round(w, 3)) for (_p, vid, _w), w in zip(found, weights) if w > 0]


def _save_custom(name: str, mix: list[tuple[str, float]]) -> str:
    cfg = _config()
    customs = dict(cfg.get("kokoro_custom_voices") or {})
    name = name.strip().title()[:30] or f"Voice {len(customs) + 1}"
    customs[name] = {"mix": [[v, w] for v, w in mix], "made": time.time()}
    cfg["kokoro_custom_voices"] = customs
    cfg["kokoro_voice"] = name
    save_config(cfg)
    return name


def handle(assistant, text: str) -> bool:
    """Voice and accent commands. True when handled."""
    t = " " + text.lower().strip(" .!?") + " "

    def say(line: str) -> None:
        try:
            assistant.say(line, interruptible=False)
        except TypeError:
            assistant.say(line)

    voice_words = r"(voice|voices|accent|accents|speak|talk|sound)"
    mixing = re.search(r"\b(mix|blend|combine)\b", t) and len(_named_parts(t)) >= 2
    if not re.search(voice_words, t) and not re.search(r"\b(faster|slower|normal speed)\b", t) and not mixing:
        return False
    if re.search(r"\b(what|which|list|show)\b.*\b(voices|accents)\b.*\b(have|got|do|can|know)?", t):
        cfg = _config()
        mine = list((cfg.get("kokoro_custom_voices") or {}).keys())
        accents = sorted({a for _n, a, _k, _s in VOICES.values()})
        say(f"I can speak with {', '.join(accents[:-1])} and {accents[-1]} accents, in about {len(VOICES)} voices, "
            f"female and male. Right now I'm {describe(current()[0])}."
            + (f" Voices I made: {', '.join(mine)}." if mine else " I can also make new voices by mixing them."))
        return True
    if re.search(r"\b(normal|usual|regular|default|original|old) voice\b|\bgo back to (?:your )?(?:normal|usual) (?:voice|accent)\b", t):
        set_voice(DEFAULT)
        say("This is my normal voice again.")
        return True
    speed = re.search(r"\b(talk|speak|say things)\s+(a (?:bit|little) )?(faster|quicker|slower)\b|\bnormal speed\b", t)
    if speed:
        cfg = _config()
        now = float(cfg.get("kokoro_speed") or 1.0)
        if "normal" in speed.group(0):
            now = 1.0
        else:
            step = 0.08 if speed.group(2) else 0.15
            now = now + step if speed.group(3) in ("faster", "quicker") else now - step
        cfg["kokoro_speed"] = round(max(0.6, min(1.5, now)), 2)
        save_config(cfg)
        say("Is this better?" if cfg["kokoro_speed"] != 1.0 else "Back to my normal speed.")
        return True
    make = re.search(r"\b(?:make|create|build|add) (?:a |an |your |yourself a |me a )?(?:new |own )*voice\b(?: called ([a-z][a-z0-9 ]{0,20}?))?(?= that| which| with|,| from| by| mixing| out of| $)", t)
    mix = re.search(r"\b(?:mix|blend|combine)\b", t)
    if make or mix:
        parts = _named_parts(t)
        if len(parts) < 2:
            say("Tell me which voices to mix, like \"make a new voice called Nova that's 70 percent Bella and 30 percent Emma\". "
                "Say \"what voices do you have\" to hear the names.")
            return True
        name = (make.group(1) if make and make.group(1) else "") or "-".join(VOICES[v][0] for v, _w in parts[:2])
        name = _save_custom(name, parts)
        say(f"I made a new voice called {name}. This is how it sounds.")
        return True
    tone = re.search(r"\b(?:make|give) (?:your |you a |me a )?voice (?:a (?:bit|little) )?(deeper|lower|higher|brighter|softer|warmer)\b", t)
    if tone:
        voice, _lang, _speed = current()
        base_mix = (_config().get("kokoro_custom_voices") or {}).get(voice, {}).get("mix") or [[voice, 1.0]]
        add = {"deeper": "am_onyx", "lower": "am_onyx", "higher": "af_sky", "brighter": "af_heart", "softer": "af_nicole",
               "warmer": "bf_emma"}[tone.group(1)]
        mix_now = [(v, w * 0.78) for v, w in base_mix if v != add] + [(add, 0.22)]
        name = _save_custom(f"{VOICES.get(base_mix[0][0], (voice,))[0]} {tone.group(1)}", mix_now)
        say(f"Okay, a little {tone.group(1)}. I saved it as {name}.")
        return True
    accent = re.search(r"\b(american|british|english|uk|french|spanish|italian|portuguese|brazilian|indian)\s+(?:accent|voice)\b", t)
    gender = re.search(r"\b(male|man's|female|woman's|girl's|guy's)\s+voice\b", t)
    if accent or gender:
        voice, _lang, _speed = current()
        male_now = voice.startswith(("am_", "bm_", "em_", "im_", "hm_"))
        want_male = (gender.group(1) in ("male", "man's", "guy's")) if gender else male_now
        if accent:
            female, male = ACCENT_PICK[accent.group(1)]
        else:
            british = voice.startswith(("bf_", "bm_"))
            female, male = ("bf_emma", "bm_george") if british else ("af_bella", "am_michael")
        chosen = male if want_male else female
        set_voice(chosen)
        say(f"Hi, I'm {VOICES[chosen][0]}. How's this?" + (" This accent is experimental." if "experimental" in VOICES[chosen][3] else ""))
        return True
    switch = re.search(r"\b(?:use|switch|change|try|sound like|be|talk like|speak like)\b", t) and re.search(r"\b(voice|accent|sound|talk|speak)\b", t)
    if switch:
        found = _find_voice(t)
        if found:
            set_voice(found)
            say(f"This is {describe(found)}.")
            return True
    return False
