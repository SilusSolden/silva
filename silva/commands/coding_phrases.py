"""Every way to start or stop the code helper (coding mode).

Two layers:
  1. A generated list: lead-in x action x name x ending.
     count_phrases() shows how many (well over 30,000 each way).
  2. A flexible check for anything the list missed: a start/stop word plus a
     code-helper name anywhere in the sentence ("could you maybe switch the
     coding tutor on for me").

Examples that work:
  start: "let's code", "open the code helper", "can you turn on coding mode please",
         "hey silva start the coding tutor", "fire up programming mode", "I wanna code"
  stop:  "I'm done coding", "close the code helper", "turn off coding mode",
         "exit the coding tutor now", "that's enough coding", "back to normal"
"""

from __future__ import annotations

import itertools
import re
from functools import lru_cache

# What people call the code helper.
NAMES = (
    "coding mode", "code mode", "programming mode", "coder mode", "developer mode", "dev mode",
    "code helper", "coding helper", "programming helper", "code tutor", "coding tutor",
    "programming tutor", "code teacher", "coding teacher", "coding buddy", "code buddy",
    "coding help", "code help", "programming help", "coding lesson", "coding lessons",
    "coding session", "code session", "programming session", "coding class", "coding practice",
    "the coder", "coding", "programming",
)

START_ACTIONS = (
    "start", "open", "turn on", "switch on", "launch", "begin", "activate", "enable", "enter",
    "switch to", "go into", "go to", "bring up", "pull up", "fire up", "boot up", "run", "load",
    "use", "get into", "jump into", "kick off", "put on", "do", "resume", "restart", "wake up",
)
STOP_ACTIONS = (
    "stop", "close", "turn off", "switch off", "exit", "end", "quit", "leave", "shut down",
    "shut off", "disable", "deactivate", "get out of", "cancel", "finish", "kill", "pause",
    "drop", "close out", "wrap up", "turn of", "exit out of", "back out of", "step out of",
)

LEAD_INS = (
    "", "hey silva", "silva", "please", "can you", "could you", "can you please", "i want to",
    "i wanna", "i'd like to", "let's", "lets", "go ahead and", "time to", "can we", "okay",
)
ENDINGS = ("", "please", "now")
THE = ("", "the ")

# Whole sentences that don't fit the pattern above.
START_EXTRA = (
    "let's code", "lets code", "let's do some coding", "lets do some coding", "let's program",
    "lets program", "time to code", "coding time", "code time", "i want to code", "i wanna code",
    "i want to learn to code", "i want to learn coding", "i want to learn how to code",
    "let's work on code", "lets work on code", "let's work on my code", "lets work on my code",
    "let's work on my project", "lets work on my project", "start coding", "teach me to code",
    "teach me how to code", "teach me coding", "teach me programming", "let's write some code",
    "lets write some code", "i'm ready to code", "im ready to code", "ready to code",
    "help me code something", "i feel like coding", "let's get coding", "lets get coding",
    "let's start coding", "lets start coding", "back to coding", "let's keep coding",
    "lets keep coding", "coding mode please", "code with me", "let's build something",
    "lets build something", "i want to work on my code", "it's coding time", "its coding time",
)
STOP_EXTRA = (
    "i'm done coding", "im done coding", "done coding", "stop coding", "that's enough coding",
    "thats enough coding", "no more coding", "back to normal", "normal mode", "let's stop coding",
    "lets stop coding", "i'm finished coding", "im finished coding", "finished coding",
    "we're done coding", "were done coding", "enough coding for today", "coding is done",
    "i'm done with coding", "im done with coding", "done with the code", "i'm done with the code",
    "let's take a break from coding", "lets take a break from coding", "take a break from coding",
    "go back to normal", "back to regular mode", "regular mode", "exit code", "quit coding",
    "end coding", "i'm out of coding mode", "that's it for coding", "thats it for coding",
)

_START_WORDS = re.compile(
    r"\b(?:start|open|turn on|switch on|launch|begin|activate|enable|enter|switch to|go into|"
    r"bring up|pull up|fire up|boot up|load|get into|jump into|kick off|resume|restart|"
    r"put (?:on|in)|(?:switch|turn) (?:\w+ ){1,3}on|wanna|want to|let'?s)\b"
)
_STOP_WORDS = re.compile(
    r"\b(?:stop|close|turn off|switch off|exit|end|quit|leave|shut (?:down|off)|disable|deactivate|"
    r"get out of|cancel|finish(?:ed)?|kill|pause|wrap up|done(?: with)?|enough|back out of|"
    r"(?:switch|turn) (?:\w+ ){1,3}off|no more)\b"
)
_NAME_RE = re.compile(
    r"\b(?:(?:coding|code|programming|coder|developer|dev)\s+"
    r"(?:mode|helper|tutor|teacher|buddy|help|lessons?|session|class|practice)|"
    r"(?:the\s+)?coder)\b"
)
_NOT_MINE = re.compile(r"\b(?:code assist|placement notes?|update|vroid|stream deck|screen monitor)\b")


def _norm(text: str) -> str:
    text = str(text or "").lower().replace("’", "'")
    text = re.sub(r"[^\w\s']", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _build(actions: tuple[str, ...], extra: tuple[str, ...]) -> frozenset[str]:
    phrases: set[str] = set(_norm(e) for e in extra)
    for lead, action, the, name, end in itertools.product(LEAD_INS, actions, THE, NAMES, ENDINGS):
        if name in {"coding", "programming"} and the:
            continue  # "start the coding" sounds wrong; "start coding" is fine
        phrases.add(_norm(" ".join(part for part in (lead, action, the + name, end) if part)))
    return frozenset(phrases)


@lru_cache(maxsize=1)
def start_phrases() -> frozenset[str]:
    return _build(START_ACTIONS, START_EXTRA)


@lru_cache(maxsize=1)
def stop_phrases() -> frozenset[str]:
    return _build(STOP_ACTIONS, STOP_EXTRA)


def count_phrases() -> tuple[int, int]:
    """(ways to start, ways to stop) in the generated list."""
    return len(start_phrases()), len(stop_phrases())


def is_stop_coding(text: str) -> bool:
    said = _norm(text)
    if not said:
        return False
    if said in stop_phrases():
        return True
    if _NOT_MINE.search(said) or len(said.split()) > 14:
        return False
    names = _NAME_RE.search(said) or re.search(r"\bcoding\b", said)
    return bool(names and _STOP_WORDS.search(said))


_SHORT_START_RE = re.compile(
    r"^(?:(?:hey |ok |okay )?silva,? )?(?:start|open|go to|go into|enter|begin|launch|switch to|jump into|get into|"
    r"let'?s|lets|time to|i wanna|i want to)\s+(?:the |some |a little )?(?:code|coding|program|programming)"
    r"(?:\s+(?:section|area|part|side|stuff|time|now|please|mode))*$"
    r"|^(?:code|coding|programming) (?:mode|section|area|time)(?: on| please| now)?$"
)


def is_start_coding(text: str) -> bool:
    said = _norm(text)
    if not said or is_stop_coding(said):
        return False
    if said in start_phrases():
        return True
    if _SHORT_START_RE.match(said):  # "start code", "go to the code section", "code mode"
        return True
    if _NOT_MINE.search(said) or len(said.split()) > 14:
        return False
    return bool(_NAME_RE.search(said) and _START_WORDS.search(said))


def _warm() -> None:
    start_phrases()
    stop_phrases()


# Build the lists in the background so the first "let's code" is instant.
import threading as _threading  # noqa: E402

_threading.Thread(target=_warm, name="silva-coding-phrases", daemon=True).start()
