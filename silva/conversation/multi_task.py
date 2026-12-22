"""Several things in one breath: "turn off your eyes and go to sleep", "I want you to open the hologram,
take it apart, and then show me the schematic", "first check the weather, then read my notes",
and several questions: "what's the weather and what time is it", "how are you? what are you doing?".

She splits the line at "and", "then", "and then", "after that", "also", "plus", "finally" or commas, and does
each part in order, but only when EVERY part is something she can do (a command) or a question. A normal sentence with
"and" in it ("me and my brother went out") stays one sentence. Going to sleep or closing always happens last,
so the other things still get done. At most 6 things at a time.
"""

from __future__ import annotations

import re

from silva.logger import log_info

_LEAD = re.compile(r"^(?:(?:ok(?:ay)?|alright|all right|so|now|hey silva|silva|please|then|first(?: of all)?|first off|i want you to|"
                   r"i need you to|i'?d like you to|can you|could you|would you|will you|go ahead and|let'?s|you can|you should|"
                   r"and|also|plus|next|after that|finally|lastly|to)[\s,]+)+")
_SPLIT = re.compile(r"\s*(?:,\s*)?\b(?:and then|and after that|and also|and next|and finally|after that|then|also|plus|finally|"
                    r"lastly|and)\b\s+|\s*,\s*(?=\S)")
_NOT_A_COMMAND = re.compile(r"^(?:i|i'?m|im|we|we'?re|he|she|they|it|it'?s|its|that|this|there|my|our|his|her|their|me|us|the|a|an|"
                            r"what|why|how|who|when|where|is|are|was|were|do|does|did)\b")
_VERBS = ("turn", "open", "close", "show", "hide", "start", "stop", "go", "make", "take", "put", "look", "check", "tell", "set", "add",
          "remove", "delete", "play", "pause", "resume", "learn", "design", "test", "explode", "read", "find", "search", "update",
          "wake", "mute", "unmute", "zoom", "save", "send", "call", "remind", "note", "write", "draw", "build", "approve", "reject",
          "pull", "bring", "launch", "run", "switch", "enable", "disable", "measure", "record", "move", "rotate", "spin", "fix",
          "give", "get", "help", "clear", "reset", "list", "count", "compare", "price", "order", "export", "import", "copy",
          "rename", "translate", "summarize", "explain", "describe", "lower", "raise", "dim", "brighten", "lock", "unlock",
          "forget", "remember", "keep", "let", "sleep", "assemble", "rebuild", "split", "teach", "train", "study", "practice",
          "figure", "watch", "listen", "speak", "talk", "say", "sing", "answer", "ask", "skip", "next", "undo", "redo", "restart")
_QUESTION = re.compile(r"^(?:what|what's|whats|how|how's|hows|who|who's|when|where|where's|why|which|is|are|was|were|do|does|did|can|could|"
                       r"will|would|should|have|has|tell me|give me)\b")
_LAST = re.compile(r"\b(?:sleep|bed|good ?night|close (?:yourself|silva|down)|shut down|exit|quit|goodbye|bye)\b")


def _norm(text: str) -> str:
    t = re.sub(r"\?\s*(?=\S)", ", ", str(text or "")).lower().replace("’", "'")  # "what's the weather? what time is it?"
    t = re.sub(r"[^a-z0-9' ,]+", " ", t)
    return " ".join(t.split()).strip(" ,")


def _clean(part: str) -> str:
    return _LEAD.sub("", part.strip(" ,")).strip(" ,")


def is_command(part: str) -> bool:
    """Something she does (not a sentence about something)."""
    p = _clean(part)
    if not p:
        return False
    if _QUESTION.match(p):  # each question is its own task: answered one after the other
        return len(p.split()) >= 2
    if _NOT_A_COMMAND.match(p):
        return False
    try:
        from silva.wake import is_sleep_command

        if is_sleep_command(p):
            return True
    except Exception:
        pass
    try:
        from silva.vision import eyes, open_phrases

        if open_phrases.which(p) or eyes._ON.search(p) or eyes._OFF.search(p) or eyes._HUD_ON.search(p) or eyes._HUD_OFF.search(p):
            return True
    except Exception:
        pass
    try:
        from silva.commands.intent import matches_registered_command

        if matches_registered_command(p):
            return True
    except Exception:
        pass
    first = p.split()[0]
    return first in _VERBS and len(p.split()) >= 2 or p in ("update", "stop", "help", "sleep", "undo", "next")


def split(text: str) -> list[str]:
    """The separate things to do, or [] if it's one thing (or a normal sentence)."""
    t = _norm(text)
    if not re.search(r"\b(?:and|then|also|plus|after that|finally|lastly)\b|,", t):  # ("?" became "," above)
        return []
    t = _clean(t)
    try:  # "make a program where ... and when ...": one description, not two commands
        from silva.memory import tasks

        if tasks.match(t):
            return []
    except Exception:
        pass
    parts = [_clean(x) for x in _SPLIT.split(t) if x and _clean(x)]
    for i in range(1, len(parts)):  # "close the mirror and your eyes": the second one borrows the verb
        if not is_command(parts[i]) and re.fullmatch(r"(?:your|the|my) (?:eyes|camera|webcam|mirror|glass(?: window)?|visual|hud|vision)", parts[i]):
            verb = parts[i - 1].split()[0]
            if is_command(f"{verb} {parts[i]}"):
                parts[i] = f"{verb} {parts[i]}"
    if len(parts) < 2 or len(parts) > 6:
        return []
    if not all(is_command(x) for x in parts):
        return []
    last = [x for x in parts if _LAST.search(x)]
    return [x for x in parts if x not in last] + last  # sleep / close always last


def run(assistant, text: str) -> bool:
    """Do each part in order. True if it was a multi-task line."""
    parts = split(text)
    if not parts:
        return False
    log_info(f"Multi-task: {len(parts)} things: " + " | ".join(parts))
    for part in parts:
        if getattr(assistant, "_asleep", False):
            break
        try:
            assistant._handle_input(part, _phrase_retry=True)
        except TypeError:
            assistant._handle_input(part)
    return True
