"""The mood of each line Silva speaks, so the sphere on her screen can move with it.

  agree     "Yes", "Got it", "On it"                  two quick nods of the voice bars
  think     "Let me check", "One moment", "Looking"   a slow amber sweep around the sphere
  excited   "Done!", "Great", "Perfect"               bigger, brighter, faster bars
  sorry     "Sorry", "I couldn't", "That failed"      soft blue, low bars that droop
  question  any line ending in "?"                    bars rise toward the top, purple
  calm      "Goodnight", "Rest", "Take care"          slow breathing glow
  neutral   everything else                           her normal talking bars
"""

from __future__ import annotations

import re

_RULES = (
    ("sorry", re.compile(r"\b(sorry|apologi[sz]e|unfortunately|can'?t|couldn'?t|wasn'?t able|not able|failed|didn'?t work|"
                         r"no luck|my mistake|i messed up)\b", re.I)),
    ("think", re.compile(r"\b(let me (?:look|check|think|see)|looking (?:into|at|it up)|checking|thinking|one (?:moment|sec(?:ond)?)|"
                         r"give me a (?:second|moment|minute)|working on it|hang on|hmm)\b", re.I)),
    ("agree", re.compile(r"^(?:yes|yeah|yep|sure|okay|ok|got it|alright|all right|you got it|will do|on it|of course|absolutely|"
                         r"right|done deal|sounds good)\b", re.I)),
    ("excited", re.compile(r"!|\b(great|awesome|amazing|perfect|nice|excellent|congrat\w*|finished|it worked|all done|mastered|"
                           r"brilliant|love it)\b", re.I)),
    ("calm", re.compile(r"\b(good ?night|sleep well|going to sleep|rest|relax|take care|calm|sweet dreams)\b", re.I)),
)


def mood(line: str) -> str:
    text = str(line or "").strip()
    if not text:
        return "neutral"
    for name, pattern in _RULES[:2]:
        if pattern.search(text):
            return name
    if text.endswith("?"):
        return "question"
    for name, pattern in _RULES[2:]:
        if pattern.search(text):
            return name
    return "neutral"
