"""Lead-ins Kevin actually uses, stripped before every command.

The combinations are the different ways to ask. The command underneath stays the same.
"""

from __future__ import annotations

import re

# Longer lines first so "so now can you tell me" is removed in one pass.
_LEADS: tuple[str, ...] = (
    "now can you please tell me",
    "now could you please tell me",
    "now can you tell me",
    "now could you tell me",
    "now would you tell me",
    "now can you",
    "now could you",
    "so tell me",
    "so now can you please tell me",
    "so now could you please tell me",
    "so now can you tell me",
    "so now could you tell me",
    "so now would you tell me",
    "so now can you",
    "so now could you",
    "so now would you",
    "so now please",
    "so now",
    "all right can you tell me",
    "all right could you tell me",
    "alright can you tell me",
    "alright could you tell me",
    "all right can you",
    "alright can you",
    "all right then",
    "all right",
    "alright then",
    "alright",
    "ok silva can you",
    "okay silva can you",
    "hey silva can you",
    "hey silva",
    "ok silva",
    "okay silva",
    "can you please tell me",
    "could you please tell me",
    "would you please tell me",
    "will you please tell me",
    "please can you tell me",
    "please could you tell me",
    "can you tell me",
    "could you tell me",
    "would you tell me",
    "will you tell me",
    "please tell me",
    "can you please",
    "could you please",
    "would you please",
    "will you please",
    "please can you",
    "please could you",
    "i said",
    "i want you to",
    "i need you to",
    "id like you to",
    "i would like you to",
    "go ahead and",
    "can you",
    "could you",
    "would you",
    "will you",
    "please",
    "tell me",
    "hey",
    "ok",
    "okay",
    "just",
    "then",
    "well",
    "um",
    "uh",
)

_TRAILS: tuple[str, ...] = (
    "for now",
    "right now",
    "please",
    "thanks",
    "thank you",
    "silva",
)

# One plain wording for each command. Each lead in front of each of these is another way to ask.
_CORES: tuple[str, ...] = (
    "how do i make a bearing",
    "how to make a bearing",
    "what do i need to get",
    "show me the items",
    "show the checklist",
    "how do i assemble it",
    "go to sleep",
    "wake up",
    "what are the commands",
    "whats the weather",
    "what is the news",
    "help",
    "update",
    "take a note",
    "what is 2 plus 2",
    "open the blur",
    "voice library",
    "open the safe link",
    "open the link box",
    "next step",
    "open the planner",
    "read my notes",
    "list my appointments",
    "look up how to make pancakes",
    "translate that",
    "what did you think",
    "open the diy folder",
    "record my screen",
    "what is this",
    "hide the console",
    "show the console",
    "good night",
    "stop",
    "search wikipedia for bearings",
    "how do i build a shelf",
    "remind me of the checklist",
    "open the voice library",
    "switch to the original voice",
    "what step am i on",
    "continue",
)


def _flat(text: str) -> str:
    return " ".join(str(text or "").lower().replace("'", "").split())


def core_command(text: str) -> str:
    """Drop the polite wrapper. Leave the line alone when nothing would remain."""
    line = _flat(text)
    if not line:
        return ""
    previous = None
    while line and line != previous:
        previous = line
        stripped = False
        for lead in _LEADS:
            if line.startswith(lead + " "):
                rest = line[len(lead) :].strip()
                if rest:
                    line = rest
                    stripped = True
                    break
        if stripped:
            continue
        for trail in _TRAILS:
            if line.endswith(" " + trail):
                rest = line[: -(len(trail) + 1)].strip()
                if rest:
                    line = rest
                    stripped = True
                    break
        if not stripped:
            break
    return line


_REPEAT_LEAD = __import__("re").compile(
    r"^(?:no[,.]?\s+|nope[,.]?\s+|i\s+)?(?:i\s+)?(?:said|meant|asked you to|told you to|said to|want you to)\s+(?:to\s+)?",
    __import__("re").I,
)


def command_wording(text: str) -> str:
    """The command text when the wrapper was only how it was asked."""
    raw = " ".join(str(text or "").split())
    # "I said close the cost board", "no, I meant open the graph": you're repeating a command
    repeated = _REPEAT_LEAD.sub("", raw, count=1).strip(" ,.")
    if repeated != raw and len(repeated.split()) >= 2 and not re.match(
            r"^(?:that|it|so|you|i|we|he|she|they|this|there|the reason|because|yes|no)\b", repeated, re.I):
        raw = repeated  # what follows is a command, not a sentence ("I said that I like pizza" stays)
    core = core_command(raw)
    if not core or core == _flat(raw):
        return raw
    from silva.commands.intent import is_action_command

    if is_action_command(core):
        return core
    return raw


def all_ways() -> tuple[str, ...]:
    """Every lead in front of every command core."""
    return tuple(f"{lead} {core}" for lead in _LEADS for core in _CORES)


def way_count() -> int:
    return len(_LEADS) * len(_CORES)
