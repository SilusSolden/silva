"""All the ways to open (and close) her vision and the hologram, in plain words or expert words.

  vision:    "show me what you see", "what are you looking at, show me", "open your eyes screen",
             "let me see through your eyes", "pull up the camera feed", "launch the vision HUD overlay",
             "spin up the CV feed", "hey silva can you bring up the heads up display for me" ...
  hologram:  "show me the hologram", "open the 3d model", "pull up the wireframe",
  glass:     "open the glass window", "show me the mirror", "bring up the see-through view" (the glass window: see-through,
             separate from the visual unless you say "tie them together")
  render:    "show me the render", "bring up the 3d render", "open the rendered picture" (her solid picture of the design)
             "launch the 3d viewer", "can you put the holographic view on screen" ...

Every start x verb x thing x ending below is one way to say it; count_ways() says how many
(thousands each). Ways you say it that she doesn't know yet, she picks up from normal conversation
(you say it one way, she misses it, you say it another way: she asks if your first way means the same).
"""

from __future__ import annotations

import re

STARTS = ("", "silva", "hey silva", "ok silva", "okay", "ok", "alright", "all right", "now", "so", "please", "can you",
          "could you", "would you", "will you", "can you please", "could you please", "go ahead and", "i want you to",
          "i need you to", "i'd like you to", "let's", "i want to", "i wanna", "can i", "could i", "may i", "just")
VERBS = ("show me", "show", "let me see", "let me look at", "let me check", "open", "open up", "bring up", "pull up",
         "put up", "throw up", "pop up", "display", "launch", "start", "turn on", "switch on", "fire up", "spin up", "boot up",
         "load", "load up", "render", "put", "throw", "give me", "pop open", "flip on", "kick on", "bring back", "reopen",
         "open back up", "put back up", "turn back on", "show me again", "pull back up", "bring back up", "get up", "see", "look at", "view", "check", "enable", "activate", "run", "go to", "get")
ENDS = ("", "please", "for me", "now", "right now", "real quick", "on screen", "on the screen", "on my screen", "silva",
        "please silva", "for a second")

VISION_THINGS = (
    "what you see", "what you can see", "what you're seeing", "what you are seeing", "what you're looking at",
    "what you are looking at", "what you're watching", "what your eyes see", "what your camera sees", "what the camera sees",
    "what the camera is seeing", "through your eyes", "your eye view", "your vision", "the vision", "vision",
    "your visual", "the visual", "the visuals", "the vision screen", "the vision window", "the vision view",
    "your view", "the view", "your camera", "the camera", "the camera view", "your camera view", "the camera feed",
    "your camera feed", "the webcam", "the webcam view", "the live feed", "the video feed", "your feed", "the feed",
    "your point of view", "your pov", "the eye view", "the eyes screen", "your eyes screen", "the eye thing", "the camera thing",
    "the seeing screen", "the hud", "your hud", "the heads up display", "your heads up display",
    "the vision hud", "the vision hud overlay", "the camera overlay", "the vision overlay", "the hud overlay", "the tracking", "the tracking view", "the tracking overlay",
    "the face tracking", "the hand tracking", "the body tracking", "the cv feed", "the computer vision", "the computer vision feed",
    "the vision feed", "the vision pipeline", "the detection view", "the detections", "the bounding boxes", "the overlay",
    "the iron man view", "the jarvis view", "the targeting view", "the vision window", "the camera window", "the camera screen",
    "your sight", "your view of me", "the live view", "the live camera", "the preview", "the camera preview", "the visual window",
    "the visual screen", "your vision screen", "the vision panel", "the vision display", "the visual display", "your visuals",
    "what you're looking at right now", "what you see right now", "the tracking screen", "the camera overlay window",
)
HOLO_THINGS = (
    "the hologram", "a hologram", "your hologram", "the holo", "holo", "the hologram view", "the holographic view",
    "the holographic model", "the holographic display", "the 3d model", "a 3d model", "the 3d view", "the 3d viewer",
    "the 3d hologram", "the 3d version", "the 3d design", "the 3d", "3d", "it in 3d", "that in 3d",
    "this in 3d", "my design in 3d", "my project in 3d", "the design in 3d", "the project in 3d", "the model", "the model viewer", "the wireframe", "the 3d wireframe", "the wire model",
    "the blueprint model", "the schematic model", "the floating model", "the cad model", "the cad view", "the mesh",
    "the 3d mesh", "the hologram viewer", "the holo viewer", "the model in the air",
)
# the 3D render = her solid, lit picture of the design (the Design page), not the hologram
RENDER_THINGS = ("the render", "that render", "the rendering", "the 3d render", "a 3d render", "the rendered picture",
                 "the rendered image", "the picture of it", "the picture of my design", "the shaded view", "the solid view",
                 "the design picture", "the blender render", "the realistic view")
# the glass window: the see-through mirror (only her tracking lines over your desktop), separate from the visual
GLASS_THINGS = ("the glass", "the glass window", "your glass window", "glass mode", "the glass view", "the glass screen",
                "the glass panel", "the glass hud", "the mirror", "your mirror", "the mirror window", "the mirror view",
                "the mirror hud", "mirror mode", "the smart mirror", "the magic mirror", "the see through window",
                "the see through view", "the see through hud", "the see through screen", "the transparent window",
                "the transparent view", "the transparent hud", "the clear window", "the clear view", "the clear screen",
                "the overlay window", "the desktop overlay", "the floating overlay", "the window overlay", "the glass overlay",
                "the hologram glass", "the invisible window", "the ghost window", "the clear hud")
CLOSE_VERBS = ("close", "hide", "turn off", "switch off", "shut", "shut off", "stop", "get rid of", "put away", "dismiss",
               "exit", "kill", "end", "take down", "close out", "minimize")


def _alt(items) -> str:
    return "|".join(re.escape(i).replace("'", "'?").replace(r"\ ", r"\s+") for i in sorted(items, key=len, reverse=True) if i)


def _grammar(things, verbs) -> re.Pattern:
    return re.compile(rf"^(?:(?:{_alt(STARTS)})[\s,]+)*(?:{_alt(verbs)})\s+(?:(?:me|us)\s+)?(?:{_alt(things)})"
                      rf"(?:[\s,]+(?:{_alt(ENDS)}))*$")


_VISION_OPEN = _grammar(VISION_THINGS, VERBS)
_HOLO_OPEN = _grammar(HOLO_THINGS, VERBS)
_RENDER_OPEN = _grammar(RENDER_THINGS, VERBS)
_GLASS_OPEN = _grammar(GLASS_THINGS, VERBS)
_GLASS_CLOSE = _grammar(GLASS_THINGS, CLOSE_VERBS)
# tie the visual and the glass window together (they open and close as a pair), or separate them again
_TIE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now|go ahead and|i want you to)[\s,]+)*(?:tie|link|connect|join|sync|pair|combine|merge|lock)"
                  r"(?: up)? (?:them|the two|both|the (?:glass(?: window)?|mirror) and the (?:visual|vision)|the (?:visual|vision) and the "
                  r"(?:glass(?: window)?|mirror)|the windows|the two windows|both windows)(?: (?:together|up))?(?: please)?$|"
                  r"^(?:open|show|bring up|pull up|use)(?: me)? both(?: of them| windows| the visual and the (?:glass|mirror)| the glass and the visual)?"
                  r"(?: together| at the same time)?$")
_UNTIE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:untie|unlink|disconnect|separate|split|unpair|unsync|unlock)"
                    r"(?: up)? (?:them|the two|both|the (?:glass(?: window)?|mirror) and the (?:visual|vision)|the (?:visual|vision) and the "
                    r"(?:glass(?: window)?|mirror)|the windows|the two windows)(?: again)?(?: please)?$|^keep them (?:apart|separate)$")
_VISION_CLOSE = _grammar(VISION_THINGS, CLOSE_VERBS)
_HOLO_CLOSE = _grammar(HOLO_THINGS, CLOSE_VERBS)
# questions that mean "show me": "what are you looking at? show me", "what do you see, can I see"
_VISION_QUESTION = re.compile(r"^(?:what (?:are you|do you|can you) (?:looking at|see|seeing|watching)|what'?s (?:on )?your (?:camera|eyes|view))"
                              r"[\s,?]+(?:show me|let me see|can i see|i want to see|let me look)(?:\s+(?:please|silva|for me))*$")
def _norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' ,?]+", " ", t)
    return " ".join(t.split()).strip(" ,.?")


def which(text: str) -> str:
    """'vision', 'glass', 'hologram', 'render', 'vision_off', 'glass_off', 'hologram_off', 'tie', 'untie' or ''."""
    t = _norm(re.sub(r"[?.!]+", " ", str(text or "")))
    # "for now, can you open the mirror?", "right, open the mirror for now": the extra words aren't part of it
    t = re.sub(r"^(?:(?:for now|right|alright|all right|ok|okay|so|now|hey silva|silva|um|uh|well|and|then|no|"
               r"i told you to|i said to|i said|i asked you to|i asked you|i want you to)[\s,]+)+", "", t)
    t = re.sub(r"\b(visual|mirror|hologram)s\b", r"\1", t)  # "open the visuals"
    t = re.sub(r"[\s,]+(?:so (?:that )?(?:i|we) can|so i could|that way i can) (?:look|see|check)(?: to see)?\b.*$", "", t).strip(" ,")
    t = re.sub(r"[\s,]+(?:for now|for a bit|for a second|for a minute|right now|please|now)$", "", t).strip(" ,")
    # "open the visual so I can see what you're looking at", "... to see what you see": the reason isn't part of it
    t = re.sub(r"[\s,]+(?:so (?:that )?(?:i|we) can|so you can|to|for me to|and let me|and show me|so i could|that way i can)"
               r" (?:see|look|watch|check|view)\b.*$", "", t).strip(" ,")
    if not t:
        return ""
    if _TIE.match(t):
        return "tie"
    if _UNTIE.match(t):
        return "untie"
    if _GLASS_OPEN.match(t):
        return "glass"
    if _GLASS_CLOSE.match(t):
        return "glass_off"
    if _RENDER_OPEN.match(t):
        return "render"
    if _HOLO_OPEN.match(t):
        return "hologram"
    if _HOLO_CLOSE.match(t):
        return "hologram_off"
    if _VISION_OPEN.match(t) or _VISION_QUESTION.match(t):
        return "vision"
    if _VISION_CLOSE.match(t):
        return "vision_off"
    return ""


def count_ways() -> dict:
    middle = len(STARTS) * len(ENDS)
    return {"vision": middle * len(VERBS) * len(VISION_THINGS), "hologram": middle * len(VERBS) * len(HOLO_THINGS),
            "render": middle * len(VERBS) * len(RENDER_THINGS), "glass": middle * len(VERBS) * len(GLASS_THINGS),
            "close": middle * len(CLOSE_VERBS) * (len(VISION_THINGS) + len(HOLO_THINGS) + len(GLASS_THINGS))}
