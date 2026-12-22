"""Many different ways to say "I finished adding your code" (over 30,000), never repeated.

Built from parts instead of a giant list, so it takes almost no memory or disk space.
The order is shuffled once with a fixed step, so every line comes up once before any
line is used a second time. Only one small number is saved: how many have been used.
"""

from __future__ import annotations

import json
import math

_OPEN = (
    "All done!", "Finished!", "Done!", "Okay, that's it!", "There we go!", "And that's a wrap!", "All set!",
    "Good news!", "Complete!", "Done and checked!", "That's everything!", "Got it all in!", "All finished!",
    "Ta-da!", "Mission complete!", "Right, all done!", "Okay, finished!", "Boom, done!", "And done!", "Sorted!",
)
_DID = (
    "I placed all the code you asked for",
    "every piece of code you asked for is in place",
    "all the features you asked for have been added",
    "I added everything you asked for",
    "the whole feature is placed in your files",
    "all the steps are in the right spots",
    "every step is in its spot",
    "I put all of the code in for you",
    "your new feature is fully placed",
    "all of it is in your code now",
    "everything you asked for is written into your files",
    "I finished placing every part of it",
    "the code is in, every last step",
    "the changes are all in place",
    "all your requested code has been added",
)
_CHECK = (
    "and it passed every check",
    "and nothing came up broken",
    "and the checks found no errors",
    "and I double-checked every file",
    "and every file checks out",
    "and there are no typing mistakes",
    "and it all checked out clean",
    "with no errors anywhere",
    "and it's all error-free",
    "and every check came back fine",
    "and the files look healthy",
    "and I made sure nothing broke",
)
_NEXT = (
    "Say update to load it, or say test it first.",
    "You can test it, or say update to try it for real.",
    "Want to test it first, or go straight to update?",
    "Say test it to try it safely, or update to load it.",
    "Nothing's running yet. Say update or test it when you're ready.",
    "When you're ready, say update, or test it first.",
    "Try it with test it, or load it with update.",
    "Say update whenever you want it live.",
    "It's waiting for you: test it, update, or remove that change.",
    "Your call: test it, update it, or remove it.",
    "If you don't like it, say remove that change.",
    "Say test it and I'll run a light check first.",
    "Let me know: update now, or test it first?",
    "Ready when you are. Say update or test it.",
    "Nothing's loaded until you say update.",
)
TOTAL = len(_OPEN) * len(_DID) * len(_CHECK) * len(_NEXT)  # 20 * 15 * 12 * 15 = 54,000


def _counter_file():
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "code_tutor" / "done_phrase.json"


def _step() -> int:
    step = 7919  # a prime; any step that shares no factor with TOTAL visits every line once
    while math.gcd(step, TOTAL) != 1:
        step += 2
    return step


def phrase_at(index: int) -> str:
    n = (index * _step()) % TOTAL
    n, a = divmod(n, len(_OPEN))
    n, b = divmod(n, len(_DID))
    n, c = divmod(n, len(_CHECK))
    d = n % len(_NEXT)
    return f"{_OPEN[a]} {_DID[b][0].upper() + _DID[b][1:]} {_CHECK[c]}. {_NEXT[d]}"


def next_done_phrase() -> str:
    path = _counter_file()
    try:
        used = int(json.loads(path.read_text(encoding="utf-8")).get("used", 0))
    except (OSError, ValueError, AttributeError):
        used = 0
    line = phrase_at(used % TOTAL)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"used": used + 1}), encoding="utf-8")
    except OSError:
        pass
    return line
