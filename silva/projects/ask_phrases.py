"""The ways you can ask about a project you're working on, in plain or expert words.

  review:   "what's wrong with it", "any weak points", "examine the structure", "is this design sound",
            "run a stress check on the frame", "find the problems in my build" ...
  info:     "tell me about it", "explain the design", "walk me through the build", "what are the specs" ...
  improve:  "how can I improve it", "how do I make it stronger", "what should I change", "any suggestions" ...
  output:   "I'd rather it be a 3D render" / "make it a 3D model" / "I want the hologram" / "both"
"""

from __future__ import annotations

import re

STARTS = ("", "silva", "hey silva", "ok", "okay", "alright", "so", "hey", "now", "can you", "could you", "would you", "will you",
          "please", "can you please", "i want you to", "i need you to", "go ahead and", "let's", "tell me", "i wonder",
          "be honest", "real quick", "quick question")
OBJECTS = ("it", "this", "that", "this thing", "that thing", "the design", "my design", "this design", "the project", "my project",
           "this project", "the model", "my model", "this model", "the build", "my build", "this build", "the structure",
           "the frame", "the circuit", "my circuit", "the wiring", "the parts", "the whole thing", "what i made", "what i built",
           "what i designed", "the drawing", "the diagram", "the schematic", "the layout", "the setup", "the prototype")
ENDS = ("", "please", "for me", "silva", "now", "real quick", "at all", "so far", "right now", "honestly", "in detail")

REVIEW = ("what's wrong with", "what is wrong with", "is anything wrong with", "is there anything wrong with", "anything wrong with",
          "any problems with", "are there problems with", "are there any problems with", "any issues with", "what problems do you see in",
          "what issues do you see in", "find the problems in", "find problems in", "find the issues in", "find issues in",
          "check", "check over", "look over", "look at", "take a look at", "have a look at", "examine", "inspect", "analyze",
          "analyse", "review", "go over", "go through", "evaluate", "assess", "critique", "double check", "sanity check",
          "stress test", "run a stress check on", "run an engineering check on", "do an engineering review of",
          "find the weak points in", "find weak points in", "any weak points in", "any weak spots in", "any weak points", "any weak spots",
          "weak points", "weak spots", "weak points in", "any flaws in", "any flaws", "flaws in", "any mistakes in", "mistakes in", "where are the weak points in", "what are the weak points of",
          "what are the weak spots in", "is there a weak point in", "what could break on", "what will break on", "what might fail in",
          "what needs reinforcing on", "what needs to be reinforced on", "does anything need reinforcing on", "is it safe to use",
          "is it sound", "is it strong enough", "will it hold up", "will it work", "does it make sense", "what do you think of",
          "what do you think about", "how does it look", "how's", "is this right", "is it right", "is it correct", "does it match")
INFO = ("tell me about", "tell me more about", "explain", "describe", "summarize", "break down", "walk me through", "talk me through",
        "give me info on", "give me information on", "give me the details on", "what do you know about", "what are the specs of",
        "what are the details of", "help me understand", "how does it work", "what's in", "what is in", "give me an overview of",
        "teach me about", "what's special about", "what are the parts of", "how big is", "how heavy is")
IMPROVE = ("how can i improve", "how do i improve", "how could i improve", "how should i improve", "how would you improve",
           "how to improve", "how can we improve", "what would improve", "what would make better", "how can i make better",
           "how do i make better", "how can i make stronger", "how do i make stronger", "how can i strengthen", "how do i strengthen",
           "how can i reinforce", "how do i reinforce", "what should i change in", "what should i change about", "what can i change in",
           "what would you change in", "what would you change about", "any suggestions for", "any ideas for", "suggestions for",
           "ideas for", "ideas to improve", "tips for", "any tips for", "help me improve", "upgrade", "optimize", "optimise",
           "make better", "make stronger", "improve")

RENDER = ("3d render", "render", "rendering", "rendered picture", "rendered image", "picture", "image", "still picture", "photo",
          "realistic picture", "realistic render", "nice picture", "pretty picture", "solid picture", "shaded picture", "blender render")
MODEL = ("3d model", "model", "hologram", "holographic model", "holo", "interactive model", "3d hologram", "model i can grab",
         "model i can hold", "model i can move", "model i can touch", "model i can play with", "one i can grab", "one i can move",
         "something i can grab", "wireframe", "3d wireframe", "floating model")
BOTH = ("both", "both of them", "both of those", "render and model", "model and render", "a render and a model", "either", "both please")
CHOOSE = ("i'd rather", "i would rather", "i rather", "rather", "i want", "i'd like", "i would like", "i prefer", "i'd prefer",
          "make", "make it", "let's do", "lets do", "let's go with", "go with", "i choose", "i pick", "i'll take", "give me",
          "show it as", "show me it as", "turn it into", "do", "can it be", "can you make it", "i want it to be", "i'd rather it be",
          "i rather it be", "have it be", "it should be", "make this", "i think")
_BE = r"(?:\s+(?:it|this|that|the project|my project|the design))?(?:\s+(?:to be|be|as|into|in|is))?(?:\s+(?:a|an|the))?"


def _alt(items) -> str:
    return "|".join(re.escape(i).replace("'", "'?").replace(r"\ ", r"\s+") for i in sorted(items, key=len, reverse=True) if i)


def _grammar(verbs) -> re.Pattern:
    return re.compile(rf"^(?:(?:{_alt(STARTS)})[\s,]+)*(?:{_alt(verbs)})(?:\s+(?:{_alt(OBJECTS)}))?"
                      rf"(?:[\s,]+(?:{_alt(ENDS)}))*$")


_REVIEW, _INFO, _IMPROVE = _grammar(REVIEW), _grammar(INFO), _grammar(IMPROVE)
# "how do I make it stronger", "can you make the frame sturdier"
_MAKE_BETTER = re.compile(rf"^(?:(?:{_alt(STARTS)})[\s,]+)*(?:how (?:do|can|could|should|would) (?:i|we|you) |what would )?make\s+"
                          rf"(?:{_alt(OBJECTS)})\s+(?:stronger|better|sturdier|tougher|lighter|safer|cheaper|faster|more stable|"
                          rf"more solid|last longer|work better|hold more)(?:[\s,]+(?:{_alt(ENDS)}))*$")
_CHOICE = re.compile(rf"^(?:(?:{_alt(STARTS)})[\s,]+)*(?:(?:{_alt(CHOOSE)}){_BE}\s+)?(?:(?:a|an|the)\s+)?(?P<what>{_alt(RENDER + MODEL + BOTH)})"
                     rf"(?:\s+(?:instead|then|one|version|view|please|for it|for this|for the project|silva))*$")


def norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return " ".join(t.split())


def intent(text: str, *, choosing: bool = False) -> str:
    """'review' | 'info' | 'improve' | 'render' | 'model' | 'both' | ''.
    choosing=True: she just asked render or model, so a bare "the hologram" or "both" counts."""
    t = norm(text)
    if not t:
        return ""
    m = _CHOICE.match(t)
    if m and (choosing or re.search(rf"\b(?:{_alt(CHOOSE)})\b", t)):
        what = m.group("what")
        if re.fullmatch(_alt(BOTH), what):
            return "both"
        return "render" if re.fullmatch(_alt(RENDER), what) else "model"
    if _IMPROVE.match(t) or (_MAKE_BETTER.match(t) and t.startswith(("how", "what", "silva", "hey", "so", "ok", "now"))):
        return "improve"
    if _REVIEW.match(t):
        return "review"
    if _INFO.match(t) and len(t.split()) > 1:
        return "info"
    return ""


def count_ways() -> dict:
    mid = len(STARTS) * (len(OBJECTS) + 1) * len(ENDS)
    return {"review": mid * len(REVIEW), "info": mid * len(INFO), "improve": mid * len(IMPROVE),
            "render_or_model": (len(STARTS) * (len(CHOOSE) + 1) * (len(RENDER) + len(MODEL) + len(BOTH)))}
