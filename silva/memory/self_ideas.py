"""Ask Silva what she'd like you to try with her: "what ideas would you like me to try?",
"how can I help you get better?". She looks at what she has (what she's been taught, what's installed,
what she's tried) and suggests a few things, each with the words to say and why it would help.
Nothing here changes anything: they're suggestions for you to try."""

from __future__ import annotations

import json
import re
from pathlib import Path

from silva.config import CONFIG_DIR, load_config

_ASK = re.compile(
    r"^(?:(?:ok|okay|so|now|silva|alright|hey|and|also)[, ]+)*"
    r"(?:(?:do you have |got |have you got )?any )?"
    r"(?:(?:what|which) (?:ideas|things|stuff)(?: do| would)? you (?:like|want|have)(?: for)?(?: me)? (?:to )?(?:try|give you|do|teach you|show you)"
    r"(?: (?:with you|to help you|so you can (?:do|learn|help)(?: more)?|to (?:help you )?(?:improve|get better|do more|learn more)))*|"
    r"ideas (?:(?:you'?d|you would) like me to try|for me to (?:try|give you)|(?:you'?d|you would) like(?: me)? to (?:try|have)|i (?:can|could) (?:try|give you))"
    r"(?: (?:to help you|so you can (?:do|learn|help)(?: more)?|to (?:help you )?(?:improve|get better|do more)))*|"
    r"how (?:can|could) i help you (?:improve|get better|do more|learn(?: more)?|grow)|"
    r"what (?:can|could|should) i (?:do|try|teach you|give you|show you) to help you (?:improve|get better|do more|learn(?: more)?|grow)|"
    r"what would (?:help you|make you better)(?: the most)?|"
    r"(?:what|how) (?:can|could|should) i (?:do to )?(?:improve|upgrade|help) you(?: more| better)?|how (?:can|could) i make you better|"
    r"(?:do you have |got )?any ideas (?:you(?:'?d| would) like|you want) (?:me )?to try(?: and give you)?(?: (?:so|to) (?:you can )?(?:do|help|improve|learn|get better)(?: (?:more|or (?:help )?improve|and improve))*)?|"
    r"what do you (?:want|need) (?:me )?to (?:help you )?(?:improve|get better|learn)(?: next)?)"
    r"(?: please)?$")

THINGS = CONFIG_DIR / "vision" / "training" / "things"


def _things() -> dict[str, dict]:
    """name -> {"pictures": n, "whole_outline": bool}"""
    out: dict[str, dict] = {}
    if not THINGS.exists():
        return out
    for folder in THINGS.iterdir():
        if not folder.is_dir():
            continue
        pics = list(folder.glob("*.jpg"))
        whole = False
        for meta in folder.glob("*.json"):
            try:
                whole = whole or bool(json.loads(meta.read_text(encoding="utf-8")).get("poly_abs"))
            except (OSError, ValueError):
                pass
        out[folder.name.replace("_", " ")] = {"pictures": len(pics), "whole_outline": whole}
    return out


def _count(path: Path, pattern: str = "*") -> int:
    try:
        return len(list(path.glob(pattern))) if path.exists() else 0
    except OSError:
        return 0


def ideas() -> list[tuple[str, str]]:
    """[(what to say or do, why it helps)], most useful first."""
    cfg = load_config()
    out: list[tuple[str, str]] = []
    try:
        from silva.vision import clip

        if not clip.installed():
            out.append(("say \"install your bigger vision brain\"",
                        "I'd know about 4,800 everyday things by sight instead of 1,000, so fewer wrong guesses like remote."))
    except Exception:
        pass
    try:
        from silva.vision.eyes import _picture_model

        if not _picture_model():
            out.append(("let me get the moondream picture model you okayed (open Ollama, then say describe this)",
                        "then when you say describe this, I can say what something is even if nobody taught me."))
    except Exception:
        pass
    things = _things()
    no_whole = [n for n, d in things.items() if not d["whole_outline"]]
    if no_whole:
        name = no_whole[0]
        out.append((f"point at your {name} in the mirror and name it once more",
                    "I'd save its whole outline and where it sits, so next time I outline all of it, not half."))
    few = [n for n, d in things.items() if d["pictures"] < 3]
    if few:
        out.append((f"hold your {few[0]} up and say describe this, from a couple of different sides",
                    f"I only have {things[few[0]]['pictures']} picture(s) of it, and more angles stop me mixing it up with other things."))
    if not things:
        out.append(("hold something up and say zoom in on this object and describe it",
                    "then tell me what it is and I'll remember it. The more things I know, the more I can help."))
    if "vision_swap_hands" not in cfg:
        out.append(("say \"check my hands\" and hold up your right hand",
                    "so I never mix up your left and right."))
    if _count(CONFIG_DIR / "faces") <= 1:
        out.append(("introduce me to your family: when one of them is in front of the camera, say \"remember this face as\" and their name",
                    "so I can greet them and know who's talking before you share me with them."))
    if _count(CONFIG_DIR / "tasks", "*/main.py") + _count(CONFIG_DIR / "tasks", "*/*/main.py") == 0:
        out.append(("ask me to make a small program, like \"make a program that reminds me to drink water\"",
                    "I'd build it in test mode first and only keep it when you say yes, and I learn from each one."))
    if _count(CONFIG_DIR / "vision" / "instruments") == 0:
        out.append(("say \"guitar mode\" and draw your own strings in the air",
                    "it tests my hand tracking, and every time you correct me it gets steadier."))
    if _count(CONFIG_DIR / "projects") == 0:
        out.append(("ask me to design something, like a small robot body under 300 dollars",
                    "I can sketch it, price it, show it as a hologram and check where the wires go."))
    out.append(("say \"show my hearing fixes\" and fix any words I keep getting wrong",
                "so I hear your voice right the first time."))
    return out


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not _ASK.match(t):
        return False
    found = ideas()[:4]
    words = ["Here's what would help me most."]
    for i, (what, why) in enumerate(found, 1):
        words.append(f"{i}: {what}. {why[0].upper() + why[1:]}")
    words.append("None of these change anything on your PC by themselves. Try whichever you like.")
    try:
        assistant.say(" ".join(words), interruptible=False)
    except TypeError:
        assistant.say(" ".join(words))
    return True
