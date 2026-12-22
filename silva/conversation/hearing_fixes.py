"""Every way Silva fixes what she hears, in one list you can go through and delete from.

"List all the ways I told you to fix it if you mishear me" opens a popup with:
  yours     - fixes you taught her ("when I hear X you mean Y"), from the hearing coach
  repeats   - lines you corrected with "I said X, not Y" (speech_mishears.json), each shown once
  ignored   - lines she now ignores because you said she misheard them
  built in  - sound-alikes that came with Silva: "silver" -> "silva", "break yourself up" -> "wake yourself up",
              and the near-miss wake ("break up" sounds like "wake up", only in your voice)

Deleting removes it for good: yours are taken out of their files, and a built-in one is switched off and taken
off the list (remembered in ~/.silva/hearing/builtin_off.json). "Bring back the built-in hearing fixes" undoes that.
"""

from __future__ import annotations

import json
import re
import threading

from silva.config import CONFIG_DIR

OFF_FILE = CONFIG_DIR / "hearing" / "builtin_off.json"
FUZZY_WAKE = "fuzzy-wake"
_LOCK = threading.Lock()
_cache: tuple[float, frozenset] = (-1.0, frozenset())


# ------------------------------------------------------------------ built-ins she checks (fast: cached by file time)
def builtin_off() -> frozenset:
    global _cache
    try:
        mtime = OFF_FILE.stat().st_mtime
    except OSError:
        mtime = 0.0
    if mtime != _cache[0]:
        try:
            data = json.loads(OFF_FILE.read_text(encoding="utf-8")) if mtime else {}
        except (OSError, ValueError):
            data = {}
        _cache = (mtime, frozenset(str(x) for x in (data.get("off") or []) + (data.get("deleted") or [])))
    return _cache[1]


def is_off(key: str) -> bool:
    return key in builtin_off()


def _set_off(key: str, off: bool) -> None:
    with _LOCK:
        now = set(builtin_off())
        (now.add if off else now.discard)(key)
        OFF_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = OFF_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"deleted": sorted(now)}, indent=1), encoding="utf-8")
        tmp.replace(OFF_FILE)
    global _cache
    _cache = (-1.0, frozenset())


def _plain(pattern: str) -> str:
    """r"\\bbreak yourself up\\b" -> "break yourself up" (for showing)."""
    text = re.sub(r"\\b|\(\?:|\)\??|\^|\$", "", pattern)
    text = re.sub(r"\\s[+*]", " ", text).replace("\\s", " ")
    text = re.sub(r"\[([a-z])[^\]]*\]", r"\1", text)
    return re.sub(r"\s+", " ", text.replace("?", "").replace("|", " / ")).strip()


# ------------------------------------------------------------------ the list
def _user_id(user: str) -> str:
    return re.sub(r"\s+", " ", str(user or "").strip().lower()) or "guest"


def entries(user: str) -> list[dict]:
    """Everything, newest of yours first, then the built-in ones."""
    out: list[dict] = []
    who = _user_id(user)
    try:
        from silva.conversation import hearing_coach

        for p in reversed(hearing_coach.learned(who)):
            out.append({"id": f"coach:{p['heard']}", "group": "yours", "heard": p["heard"], "meant": p["meant"],
                        "how": f"You taught me this. Used {int(p.get('uses') or 0)} times.", "on": True})
    except Exception:
        pass
    try:
        from silva.conversation import speech_correction as sc

        bucket = (sc._load_store().get("users") or {}).get(sc._key(who)) or {}
        seen = set()
        for p in reversed(bucket.get("pairs") or []):
            key = (sc._normalize(p.get("wrong", "")), sc._normalize(p.get("intended", "")))
            if not key[0] or key in seen:
                continue
            seen.add(key)
            out.append({"id": f"said:{key[0]}|{key[1]}", "group": "yours", "heard": p.get("wrong", ""), "meant": p.get("intended", ""),
                        "how": f"You said \"I said ..., not ...\" ({p.get('at', '')}).", "on": True})
        for line in bucket.get("blocked") or []:
            if any(e["group"] == "yours" and sc._normalize(e["heard"]) == line for e in out):
                continue
            out.append({"id": f"blocked:{line}", "group": "ignored", "heard": line, "meant": "(ignore it)",
                        "how": "You told me I misheard this, so I ignore it.", "on": True})
    except Exception:
        pass
    off = builtin_off()
    if FUZZY_WAKE not in off:
        out.append({"id": f"builtin:{FUZZY_WAKE}", "group": "built in", "heard": "anything that sounds close to \"wake up\" (like \"break up\")",
                    "meant": "wake up", "how": "Built in. Only in your voice, only while I'm asleep.", "on": True})
    try:
        from silva.wake_context import STT_MISHEARING_REPLACEMENTS

        for pattern, meant in STT_MISHEARING_REPLACEMENTS:
            if pattern in off:
                continue  # you deleted it
            out.append({"id": f"builtin:{pattern}", "group": "built in", "heard": _plain(pattern), "meant": meant,
                        "how": "Built in, for waking me and my name.", "on": pattern not in off})
    except Exception:
        pass
    try:
        from silva.conversation.learned_phrases import _STT_WORD_REPAIRS

        for pattern, meant in _STT_WORD_REPAIRS:
            if pattern.pattern in off:
                continue  # you deleted it
            out.append({"id": f"builtin:{pattern.pattern}", "group": "built in", "heard": _plain(pattern.pattern), "meant": meant,
                        "how": "Built in, word fix.", "on": pattern.pattern not in off})
    except Exception:
        pass
    return out


def delete(user: str, entry_id: str) -> bool:
    """Remove one of yours, or switch a built-in one off."""
    who = _user_id(user)
    kind, _, key = entry_id.partition(":")
    if kind == "coach":
        from silva.conversation import hearing_coach

        return hearing_coach.forget(who, key) > 0
    if kind in ("said", "blocked"):
        from silva.conversation import speech_correction as sc

        wrong, _, meant = key.partition("|")
        data = sc._load_store()
        bucket = (data.get("users") or {}).get(sc._key(who))
        if not bucket:
            return False
        before = len(bucket.get("pairs") or []) + len(bucket.get("blocked") or [])
        if kind == "said":
            bucket["pairs"] = [p for p in bucket.get("pairs") or []
                               if (sc._normalize(p.get("wrong", "")), sc._normalize(p.get("intended", ""))) != (wrong, meant)]
        bucket["blocked"] = [b for b in bucket.get("blocked") or [] if b != wrong]
        if len(bucket.get("pairs") or []) + len(bucket.get("blocked") or []) == before:
            return False
        sc._save_store(data)
        return True
    if kind == "builtin":
        _set_off(key, True)
        return True
    return False


def restore_builtins() -> int:
    """"Bring back the built-in hearing fixes": every built-in one you deleted comes back."""
    n = len(builtin_off())
    with _LOCK:
        try:
            OFF_FILE.unlink()
        except OSError:
            pass
    global _cache
    _cache = (-1.0, frozenset())
    return n


def turn_back_on(entry_id: str) -> bool:
    kind, _, key = entry_id.partition(":")
    if kind != "builtin":
        return False
    _set_off(key, False)
    return True


# ------------------------------------------------------------------ voice
_LIST = re.compile(r"^(?:(?:can you|could you|please|silva|hey silva|ok|okay|now|so)[\s,]+)*"
                   r"(?:list|show(?: me)?|open|pull up|bring up|give me|read me|what are)(?: me)? (?:all )?(?:of )?(?:the |my |your )?"
                   r"(?:(?:ways|things|fixes|rules|commands)(?: that| how)? i (?:told|taught|showed) you"
                   r"|hearing fixes|mishear(?:ing)? fixes|mishears|sound ?alikes|hearing rules|hearing list|misheard (?:words|commands|list))"
                   r"(?:.*)?$")
_LIST_ALT = re.compile(r"\b(?:if|when) you mis ?hear me\b|\bhearing fixes\b|\bmishear(?:ing)? (?:fixes|list|rules)\b")


def wants_list(text: str) -> bool:
    said = re.sub(r"[^a-z0-9' ]+", " ", str(text or "").lower())
    said = re.sub(r"\s+", " ", said).strip()
    if not said:
        return False
    if _LIST.match(said) and (_LIST_ALT.search(said) or re.search(r"hearing|mishear|sound ?alike", said)):
        return True
    return bool(re.match(r"^(?:(?:silva|ok|okay|so)\s+)*(?:list|show|open|pull up)\b", said)) and bool(_LIST_ALT.search(said))


_RESTORE = re.compile(r"\b(?:bring back|restore|undelete|put back)\b.*\b(?:built ?in|default|original)\b.*\b(?:hearing|mishear|sound ?alike)")


def handle(assistant, text: str) -> bool:
    said = str(text or "").lower()
    if _RESTORE.search(said):
        n = restore_builtins()
        assistant.say(f"Brought back {n} built-in hearing {'fix' if n == 1 else 'fixes'}." if n else "None of the built-in ones were deleted.",
                      interruptible=True)
        return True
    if not wants_list(text):
        return False
    from silva.memory.learned_list import current_user

    user = current_user()
    rows = entries(user)
    yours = sum(1 for r in rows if r["group"] != "built in")
    built = sum(1 for r in rows if r["group"] == "built in")
    opened = False
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        popup = load_gui_module_from_disk("silva.gui.hearing_fixes_popup")
        if popup is not None:
            opened = bool(popup.show_hearing_fixes(user))
    except Exception:
        opened = False
    if not opened:
        try:
            from silva.gui.hearing_fixes_popup import show_hearing_fixes

            opened = bool(show_hearing_fixes(user))
        except Exception:
            opened = False
    where = "Here they are on screen. Go through them and press Delete on any you don't want." if opened else \
        "I couldn't open the window right now."
    assistant.say(f"You've taught me {yours} hearing {'fix' if yours == 1 else 'fixes'}, and {built} built-in sound-alikes are on. {where}",
                  interruptible=True)
    return True
