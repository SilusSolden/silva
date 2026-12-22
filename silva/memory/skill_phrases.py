"""All the ways you can ask Silva to learn something, so you never have to say it one exact way.

A request is built from four parts, each one optional except the learning words:
    [how you start]  [the learning words]  [about / how to ...]  TOPIC  [how you end]
    "hey silva, could you"  "get good at"  "the basics of"  "welding"  "while I sleep"
Every mix of them works. count_ways() says how many there are (over a million, before counting the
topic itself, which can be anything). Words a casual learner might mean something else by
("look up the weather", "work on my project", "pick up the phone") are left out on purpose.
New ways you say it can still be taught like any phrase ("when I say X, I mean Y").
"""

from __future__ import annotations

import re

STARTS = (
    "", "silva", "hey silva", "ok silva", "okay silva", "yo silva", "can you", "could you", "would you", "will you",
    "can you please", "could you please", "would you please", "please", "please go", "i want you to", "i need you to",
    "i'd like you to", "id like you to", "i would like you to", "i wish you would", "i want you to go", "you should",
    "you need to", "you have to", "you gotta", "you got to", "you oughta", "go", "go ahead and", "go and", "try to",
    "try and", "start to", "begin to", "time to", "it's time to", "its time to", "it would be nice if you would",
    "how about you", "why don't you", "why dont you", "let's have you", "lets have you", "make sure you", "i want to see you",
    "do me a favour and", "do me a favor and", "when you get a chance", "when you can", "in your free time",
)
VERBS = (
    "learn", "study", "figure out", "master", "get good at", "get better at", "teach yourself", "train yourself on",
    "train yourself in", "train on", "learn about", "study up on", "read up on", "read about", "brush up on",
    "become an expert in", "become an expert at", "become an expert on", "get familiar with", "familiarize yourself with",
    "familiarise yourself with", "educate yourself on", "educate yourself about", "learn everything about", "learn all about",
    "learn how to", "figure out how to", "work out how to", "find out how to", "teach yourself how to", "learn to",
    "understand", "get to know", "dig into", "dive into", "get into", "explore", "make a skill for", "make a skill about",
    "create a skill for", "add a skill for", "build a skill for", "forge a skill for", "make a new skill for",
    "start a skill for", "give yourself a skill for", "learn the skill of", "pick up the skill of", "practice", "practise",
    "go learn", "go study", "get smart about", "get smarter about", "skill up on", "level up in", "level up on", "upskill in",
    "absorb", "soak up", "wrap your head around",
)
MIDDLES = (
    "", "about", "how to", "the basics of", "everything about", "all about", "more about", "a bit about", "a little about",
    "some", "what", "how", "all of",
)
ENDS = (
    "", "yourself", "on your own", "by yourself", "as a skill", "for me", "when you can", "while i sleep", "while im asleep",
    "while i'm asleep", "while you're asleep", "while youre asleep", "tonight", "later", "in the background", "when you have time",
    "please", "for us", "so you know it", "and get good at it", "as much as you can", "until you're good at it",
    "until youre good at it", "in your spare time", "when im not around", "when i'm not around", "for real", "properly",
    "from scratch", "from the ground up",
)
# topics that are really other commands or not a subject at all
_NOT_TOPIC = re.compile(r"^(?:my|me|your|you|this|that|it|what i|what you|who|why|if|whether|the weather|to sleep|now|"
                        r"a bit|more|math now|skills?)\b|^(?:now|later|tonight)$")


def count_ways() -> int:
    return len(STARTS) * len(VERBS) * len(MIDDLES) * len(ENDS)


def _alt(items) -> str:
    words = sorted((re.escape(w) for w in items if w), key=len, reverse=True)
    return "(?:" + "|".join(words) + ")"


_RE = re.compile(
    rf"^(?:{_alt(STARTS)},?\s+)?(?:{_alt(VERBS)})\s+(?:{_alt(MIDDLES)}\s+)?(?P<topic>.+?)"
    rf"(?:,?\s+{_alt(ENDS)})*$"
)


def match(text: str) -> str:
    """The topic you asked her to learn, or "" if this isn't a learning request."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    t = re.sub(r"^(?:hey |ok |okay |yo )?silva,?\s+", "", t)
    m = _RE.match(t)
    if not m:
        return ""
    topic = m.group("topic").strip(" ,")
    topic = re.sub(r"^(?:now|then|also|more)[, ]+(?:about |how )?", "", topic)
    # the reason isn't the subject: "...works so that you can put things together" -> "...works"
    topic = re.split(r",?\s+(?:so that|so you can|so you could|so i can|in order to|because|that way|which means)\b", topic)[0].strip(" ,")
    clause = re.match(r"how\s+(.+\b(?:is|are|was|were|work|works|worked|made|built|done|happen|happens|grow|grows|move|moves)\b.*)", topic)
    if clause:  # "how circuit boards are made" stays a question, it isn't "circuit boards are made"
        topic = "how " + clause.group(1)
    elif re.search(r"\b(?:is|are|was|were|work|works|made|built|done|happen|happens)\b", topic) and re.search(
            r"\bhow\s+(?:the\s+|a\s+|an\s+)?" + re.escape(topic.split()[0]), t):
        topic = "how " + topic  # the grammar took "learn how" as the verb
    else:
        topic = re.sub(r"^(?:the|a|an|some|about|how to|how)\s+", "", topic).strip(" ,")
    topic = re.sub(r"^(?:a |an )?new skill (?:for|on|about|in|that|to|where|so)\s+", "", topic)
    if len(topic) < 3 or _NOT_TOPIC.match(topic) or re.match(r"(?:that|this)\b.*\bmeans?\b", topic):
        return ""
    return topic
