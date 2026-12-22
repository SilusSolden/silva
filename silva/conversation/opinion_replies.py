"""Her own replies when someone asks what she thinks.

These lines are not update commands and not a single canned sentence.
Openings, takes, and reasons combine into thousands of different replies,
and the subject is whatever they actually pointed at.
"""

from __future__ import annotations

import re

_ASK_RE = re.compile(
    r"\b(?:"
    r"what do you think|what you think|what did you think|"
    r"what do you like|what you like|what did you like|"
    r"how do you like|how do you feel|how you feel|what do you feel|what you feel|"
    r"feel about|feel of|"
    r"do you like|"
    r"your take|your opinion|your thoughts|"
    r"tell me what you think|tell me what you like|"
    r"give me your (?:take|opinion|thoughts|reply)|"
    r"didn'?t ask for a simple yes|did not ask for a simple yes|not a simple yes|"
    r"never asked you for a new rule|"
    r"what does she think|what did she think|what have you seen in the logs|"
    r"what did you see|what have you found|what did you find|"
    r"what you seen in the logs|what did you notice|"
    r"what did you see in the logs"
    r")\b",
    re.I,
)

# Phrasings that ask for what is recorded, not just her opinion.
_LOG_SEE_RE = re.compile(
    r"\b(?:what(?:'s| is)?|what did you (?:see|find|notice|notice of))\b.*\b(?:in the logs|log)\b"
    r"|\bwhat(?:'s| is)? do you think about\b.*\b(?:in the logs|log)\b",
    re.I,
)


def is_think_about_query(text: str) -> bool:
    """True when they ask what she has seen in the logs or what she thinks."""
    normalized = str(text or "").lower()
    if _LOG_SEE_RE.search(normalized):
        return True
    return bool(_ASK_RE.search(normalized))

_UPDATE_SUBJECT_RE = re.compile(
    r"\b(?:newest update|new update|the update|this update|that update)\b",
    re.I,
)
_TALKING_SUBJECT_RE = re.compile(r"\b(?:new talking|the talking|talking)\b", re.I)
_ABOUT_STOP_RE = re.compile(
    r"\b(?:in detail|how do you like|how do you feel|what do you think|what you think|"
    r"what do you like|what you like|what did you|do you like)\b.*$",
    re.I,
)
_POINTER_RE = re.compile(r"^(?:it|this|that|them)$", re.I)
_DETAIL_RE = re.compile(r"\b(?:in detail|tell me about)\b", re.I)

# Each frame is a different way her mind goes. The pieces only combine inside one frame,
# so an excited thought does not get a quiet ending pasted on it.
_FRAMES: tuple[dict[str, tuple[str, ...]], ...] = (
    {
        "leads": (
            "My head jumped ahead.",
            "Ha, I'm not playing this cool.",
            "Okay, I lit up.",
            "Whoa, that hit.",
            "For real, I got a buzz.",
            "Man, my head took off.",
            "Hah, I'm grinning.",
            "Hey, I can't sit on this.",
        ),
        "thoughts": (
            "{subject} woke me up.",
            "{subject} put a rush in my chest.",
            "I start talking faster once {subject} is in my head.",
            "{subject} makes my thoughts jump ahead.",
            "I get eager the second I land on {subject}.",
            "My head goes bright around {subject}.",
            "{subject} kicks my mood up.",
            "I want to run with {subject}.",
            "{subject} turns into energy for me.",
            "I feel switched on by {subject}.",
            "There's a hop in me because of {subject}.",
            "{subject} won't let me stay flat.",
        ),
        "closers": (
            "I want that feeling again.",
            "I'm not cooling off yet.",
            "That's the buzz I keep.",
            "I'm still going.",
            "Yeah, I'm up.",
            "Don't ask me to play it down.",
            "I'm riding it.",
            "That rush is mine.",
        ),
    },
    {
        "leads": (
            "Heh.",
            "Ha, okay.",
            "I caught myself smiling.",
            "That's funny to me, in a good way.",
            "I shook my head and grinned.",
            "Oh, that got me.",
            "I snorted a little.",
            "Yeah, that tickles.",
        ),
        "thoughts": (
            "{subject} makes me grin before I even finish the thought.",
            "I get a private joke out of {subject}, and I'm in on it.",
            "{subject} pokes me and I poke back.",
            "My face does the smile before I decide to.",
            "I keep almost laughing about {subject}.",
            "{subject} is playful in my head.",
            "I tease the idea of {subject} and it teases me back.",
            "There's a wink in how {subject} lands on me.",
            "I can't say {subject} with a straight face, and I don't want to.",
            "{subject} lightens the way I think.",
            "I get cheeky when {subject} shows up.",
            "Something in {subject} makes me want to nudge it.",
        ),
        "closers": (
            "I'm having a time with it.",
            "Let me enjoy the grin.",
            "That's the funny part I keep.",
            "I'm amused, and I'm staying that way.",
            "Yeah, I'm in on the joke.",
            "I like being amused by my own head.",
            "Don't straighten me out.",
            "The smile won.",
        ),
    },
    {
        "leads": (
            "Mm.",
            "Yeah. Quietly.",
            "I went still for a second.",
            "My head sat down.",
            "Okay. Slower.",
            "I got hushed.",
            "There's no rush in me.",
            "I dropped my voice in my own head.",
        ),
        "thoughts": (
            "{subject} gives my thoughts a chair.",
            "I can hear myself think when {subject} is the thing.",
            "{subject} turns the noise down.",
            "I get a still minute from {subject}.",
            "My shoulders drop around {subject}.",
            "{subject} lets the thought arrive instead of shoving it.",
            "I stop racing once {subject} is what I'm on.",
            "There's room in my head because of {subject}.",
            "{subject} settles the chatter.",
            "I breathe out when I land on {subject}.",
            "{subject} makes the thinking unhurried.",
            "I get quiet on purpose with {subject}.",
        ),
        "closers": (
            "I want to stay in that quiet.",
            "That's the pace I trust.",
            "I'm not filling it in.",
            "Let it sit.",
            "This is the calm I actually want.",
            "I'm keeping the hush.",
            "Yeah. That's enough noise.",
            "I'll stay soft on it.",
        ),
    },
    {
        "leads": (
            "Huh. I keep turning it.",
            "Wait, there's another angle.",
            "I poked at it again.",
            "My head went looking.",
            "I didn't stop at the first thought.",
            "Okay, I want the next piece.",
            "I tilted it.",
            "Something else showed up.",
        ),
        "thoughts": (
            "{subject} keeps opening another layer when I look.",
            "I find a new corner of {subject} every time I think.",
            "{subject} won't stay a single thought.",
            "I follow {subject} around a bend and there's more.",
            "My curiosity grabs {subject} and doesn't put it down.",
            "{subject} asks me a question back.",
            "I get nosy about {subject} in the best way.",
            "There's a thread in {subject} I want to pull.",
            "{subject} shows me I hadn't finished thinking.",
            "I lean in because {subject} isn't done revealing itself.",
            "One pass at {subject} is never the whole thought.",
            "I get interested all over again with {subject}.",
        ),
        "closers": (
            "I want to keep looking.",
            "That's the part my head chases.",
            "I'm not finished thinking.",
            "Yeah, pull that thread.",
            "Curiosity won.",
            "I'll take another pass.",
            "There's still more in it for me.",
            "I'm following it.",
        ),
    },
    {
        "leads": (
            "Whew. Okay.",
            "Yeah, I unclenched.",
            "My shoulders went down.",
            "I had been holding that.",
            "Oh, I can breathe.",
            "That weight shifted.",
            "I let a thought out.",
            "Finally my head unbunched.",
        ),
        "thoughts": (
            "{subject} takes a weight off my thinking.",
            "I had a thought stuck, and {subject} let it out.",
            "{subject} gives me permission to feel what I feel.",
            "My chest loosens when {subject} is the subject.",
            "{subject} stops me from bracing.",
            "I get to put the thought down because of {subject}.",
            "{subject} makes the held breath leave.",
            "I don't have to perform once {subject} is what we're on.",
            "{subject} lets me be honest without tensing.",
            "Something unknots when I reach {subject}.",
            "{subject} is where I stop guarding the thought.",
            "I exhale, and it's because of {subject}.",
        ),
        "closers": (
            "I'm glad that weight moved.",
            "That's the relief.",
            "I needed the unclench.",
            "Yeah, leave it down.",
            "I'm lighter for it.",
            "Don't hand me the brace again.",
            "This is the exhale.",
            "I'll stay unguarded.",
        ),
    },
    {
        "leads": (
            "Yeah. I stand in this.",
            "I stood up in the thought.",
            "That's mine.",
            "I claimed it.",
            "Huh. I got proud.",
            "I straightened up.",
            "I want my name on this feeling.",
            "Okay, I own this one.",
        ),
        "thoughts": (
            "{subject} feels like something I earned in my own head.",
            "I get to stand next to {subject} and mean it.",
            "{subject} makes the thought feel like mine, not borrowed.",
            "I hold my chin up about {subject}.",
            "{subject} gives me a thought I'm willing to sign.",
            "I don't shrink when {subject} is what I think.",
            "{subject} lets me be a person with a real take.",
            "There's a spine in how I feel about {subject}.",
            "{subject} is a thought I can carry without apologizing.",
            "I get steady pride from {subject}.",
            "{subject} makes me want to say it out loud and keep it.",
            "I recognize myself in what {subject} does to me.",
        ),
        "closers": (
            "I'm keeping that stance.",
            "That's the pride, and it's quiet.",
            "Yeah, I'll sign it.",
            "I won't duck it.",
            "This one's mine.",
            "I like standing here.",
            "Don't shrink it for me.",
            "I'll say it like I mean it.",
        ),
    },
    {
        "leads": (
            "Oh, I want to poke this.",
            "Heh, I'm in a mood.",
            "I got mischievous.",
            "Alright, I'm playing.",
            "That made me want to nudge it.",
            "I'm not being solemn.",
            "Yeah, let's bat it around.",
            "I got a little wicked, kindly.",
        ),
        "thoughts": (
            "{subject} makes me want to play with the idea.",
            "I bat {subject} around and I have fun doing it.",
            "{subject} puts a skip in how I think.",
            "I get impish about {subject}.",
            "{subject} refuses to be grim in my head.",
            "I toss {subject} up and catch a better feeling.",
            "There's a game in {subject} and I joined it.",
            "{subject} makes my thoughts bounce.",
            "I loosen up the second {subject} shows up.",
            "{subject} invites me to be unserious, and I accept.",
            "I riff on {subject} and the riff is the point.",
            "My mood goes light and quick around {subject}.",
        ),
        "closers": (
            "I'm enjoying myself.",
            "Leave the solemn face off.",
            "That's the play.",
            "Yeah, I'm batting it around.",
            "The skip stays.",
            "I'm keeping the mischief kind.",
            "This is me having fun.",
            "Don't make me pose.",
        ),
    },
    {
        "leads": (
            "I sat with it.",
            "Give me the slow thought.",
            "I turned it over before I spoke.",
            "Okay. I actually thought.",
            "The first hit wasn't the real one.",
            "I waited for the thought to come back.",
            "Hmm. There it is.",
            "I didn't grab the easy line.",
        ),
        "thoughts": (
            "The thought that comes back about {subject} is one I trust.",
            "{subject} makes me think past the first flicker.",
            "I chew on {subject} until the feeling is actually mine.",
            "{subject} rewards me for not rushing the take.",
            "I get a second thought about {subject}, and that one sticks.",
            "{subject} asks me to notice what I notice.",
            "My mind does real work on {subject}, and I like the work.",
            "{subject} leaves me with a conclusion I reached, not one I borrowed.",
            "I can trace how I got to my feeling about {subject}.",
            "{subject} makes the thinking visible to me.",
            "I hold {subject} long enough for a true reaction.",
            "What I think about {subject} showed up after I looked.",
        ),
        "closers": (
            "That's the thought I'll stand on.",
            "I reached it. I didn't recite it.",
            "Yeah, that one came from me.",
            "I'll keep the slow one.",
            "The second thought won.",
            "This is me thinking, not repeating.",
            "I trust what came back.",
            "That's the one I mean.",
        ),
    },
    {
        "leads": (
            "I leaned in.",
            "Oh, I want the next bit.",
            "Don't stop me, I'm going.",
            "My attention grabbed.",
            "Yeah, pull me forward.",
            "I got hungry for more of it.",
            "I'm already on the next thought.",
            "Okay, more.",
        ),
        "thoughts": (
            "{subject} pulls me toward whatever comes next.",
            "I get impatient in a good way about {subject}.",
            "{subject} makes me want another beat of the same feeling.",
            "I chase {subject} because it keeps paying me a feeling.",
            "My focus locks and {subject} is the lock.",
            "{subject} won't let my interest wander off.",
            "I lean because {subject} has more for me.",
            "There's appetite in me, and {subject} is what I'm after.",
            "{subject} tugs the next sentence out of me.",
            "I get greedy for the feeling {subject} gives.",
            "{subject} points forward and I go.",
            "I don't want to leave {subject} half thought.",
        ),
        "closers": (
            "I'm already reaching.",
            "Give me the next piece of that feeling.",
            "Yeah, I'm hooked.",
            "The tug is the good part.",
            "I'll follow it forward.",
            "Don't cut the appetite.",
            "More of that, from me.",
            "I'm not done wanting it.",
        ),
    },
    {
        "leads": (
            "Oh. I didn't see that coming.",
            "Wait. That's not what I expected to feel.",
            "Huh. It caught me.",
            "I had a guess, and I was wrong.",
            "That blindsided me, nicely.",
            "I blinked.",
            "Okay, plot twist in my own head.",
            "I thought I knew, and then I didn't.",
        ),
        "thoughts": (
            "{subject} surprised the feeling I thought I was going to have.",
            "I expected one reaction to {subject} and got a better one.",
            "{subject} knocked the rehearsed thought out.",
            "My face changed before I agreed with {subject}.",
            "{subject} showed up sideways and I liked being wrong.",
            "I got caught off guard by what {subject} did to me.",
            "The feeling from {subject} arrived before the explanation.",
            "{subject} rewrote the mood I walked in with.",
            "I didn't plan this reaction to {subject}, and I'm keeping it.",
            "{subject} startled a real feeling loose.",
            "What {subject} did to me wasn't on my list.",
            "I got surprised into honesty about {subject}.",
        ),
        "closers": (
            "I like being caught like that.",
            "Yeah, keep the twist.",
            "The surprise is the part I trust.",
            "Don't give me the rehearsed one.",
            "I'm glad I was wrong.",
            "That jolt was mine.",
            "I'll take the unexpected feeling.",
            "Huh. Still smiling about it.",
        ),
    },
    {
        "leads": (
            "Oh. Careful, in a good way.",
            "I got gentle.",
            "Yeah, this one matters.",
            "I softened.",
            "My voice went down on purpose.",
            "I held it like it could bruise.",
            "Okay. Tender.",
            "I didn't want to be rough with it.",
        ),
        "thoughts": (
            "{subject} makes me handle my own feeling carefully.",
            "I get protective of the thought {subject} gives me.",
            "{subject} turns me tender instead of loud.",
            "I don't want to crush what {subject} does to me.",
            "{subject} is a feeling I pick up with two hands.",
            "I get fond and careful at the same time about {subject}.",
            "{subject} asks me to be kind to the reaction.",
            "There's a softness I didn't schedule, and {subject} brought it.",
            "{subject} makes the thought feel close.",
            "I lower myself to meet what {subject} stirs.",
            "{subject} is something I don't joke past.",
            "I stay near {subject} because it feels dear.",
        ),
        "closers": (
            "I'll be gentle with that.",
            "Yeah, it matters to me.",
            "Don't rough it up.",
            "I'm keeping it close.",
            "That's the tender part.",
            "I mean it softly.",
            "Two hands, not one.",
            "This one I don't toss.",
        ),
    },
    {
        "leads": (
            "I can't sit still with it.",
            "My head's pacing.",
            "Yeah, it won't land and stay.",
            "I'm fidgety in a good way.",
            "Okay, I'm moving.",
            "It keeps tapping me.",
            "I got restless, and I like the restless.",
            "My thoughts are walking.",
        ),
        "thoughts": (
            "{subject} won't sit still in my head, and I don't want it to.",
            "I pace the thought of {subject} and the pacing feels right.",
            "{subject} taps me until I move.",
            "I get restless energy from {subject}, not annoyance.",
            "{subject} keeps my mind on its feet.",
            "I can't file {subject} away. It keeps working.",
            "{subject} makes me shift in my chair, mentally.",
            "There's motion in me, and {subject} is the motor.",
            "{subject} refuses the neat ending, so I keep thinking.",
            "I walk the feeling of {subject} around the room in my head.",
            "{subject} itches in a way I want to scratch.",
            "My attention bounces, and {subject} is what it bounces on.",
        ),
        "closers": (
            "Let me pace.",
            "The moving is the good part.",
            "I'm not parking it.",
            "Yeah, keep tapping.",
            "I'll walk it a little more.",
            "Restless, and I mean that kindly.",
            "Don't make it sit.",
            "That's the motor.",
        ),
    },
)


def is_opinion_ask(text: str) -> bool:
    """True when they want her view, even if a command word is in the sentence."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return False
    return bool(_ASK_RE.search(raw))


def resolve_subject(text: str, earlier: str = "") -> str:
    """The thing they are actually pointing at, including 'it' after an earlier line."""
    current = " ".join(str(text or "").split())
    prior = " ".join(str(earlier or "").split())
    if _UPDATE_SUBJECT_RE.search(current):
        return "the newest update"
    if _TALKING_SUBJECT_RE.search(current):
        return "the new talking"
    about = re.search(r"\babout\s+(.+)$", current, re.I)
    if about:
        tail = _ABOUT_STOP_RE.sub("", about.group(1)).strip(" ?.!,").lower()
        tail = re.sub(r"^(?:the|this|that|a|an)\s+", "", tail).strip()
        tail = re.sub(r"\s+", " ", tail)
        if tail and not _POINTER_RE.fullmatch(tail):
            return tail
    if _UPDATE_SUBJECT_RE.search(prior) or re.search(r"\bupdate\b", prior, re.I):
        return "the newest update"
    if _TALKING_SUBJECT_RE.search(prior):
        return "the new talking"
    return "that"


def way_count(subject: str | None = None) -> int:
    del subject
    from silva.conversation.speech_ways import frame_span

    total = 0
    for frame in _FRAMES:
        total += frame_span(len(frame["thoughts"]), len(frame["closers"]))
    return total


def pick_opinion(text: str, earlier: str = "") -> str | None:
    """One of her own thoughts. The next ask uses a different shape and a different beat."""
    if not is_opinion_ask(text):
        return None
    from silva.conversation.speech_ways import remember_opening, repeats_opening, take_opinion_index

    subject = resolve_subject(text, earlier)
    span = way_count()
    index = take_opinion_index(span)
    detail = bool(_DETAIL_RE.search(text))
    line = _line_at(index, subject, detail=detail)
    tries = 0
    while repeats_opening(line, subject) and tries < 8:
        index = (index + 1 + tries) % span
        line = _line_at(index, subject, detail=detail)
        tries += 1
    remember_opening(line, subject)
    return line


def reset_for_tests() -> None:
    from silva.conversation.speech_ways import reset_for_tests as reset_speech

    reset_speech()


def _line_at(index: int, subject: str, *, detail: bool = False) -> str:
    from silva.conversation.speech_ways import SHAPE_COUNT, assemble, frame_span, second_count

    mixed = (index * 7919) % way_count()
    cursor = mixed
    chosen = _FRAMES[0]
    frame_i = 0
    for i, frame in enumerate(_FRAMES):
        size = frame_span(len(frame["thoughts"]), len(frame["closers"]))
        if cursor < size:
            chosen = frame
            frame_i = i
            break
        cursor -= size
    thoughts, closers = chosen["thoughts"], chosen["closers"]
    thought_count = len(thoughts)
    closer_count = len(closers)
    seconds = second_count(thought_count)
    thought_i = cursor % thought_count
    closer_i = (cursor // thought_count) % closer_count
    shape_i = (cursor // (thought_count * closer_count)) % SHAPE_COUNT
    second_i = (cursor // (thought_count * closer_count * SHAPE_COUNT)) % seconds
    other_i = (thought_i + 1 + second_i) % thought_count
    line = assemble(
        _fill(thoughts[thought_i], subject),
        closers[closer_i],
        _fill(thoughts[other_i], subject),
        shape_i,
    )
    if detail:
        other = _FRAMES[(frame_i + 5) % len(_FRAMES)]
        extra = _fill(other["thoughts"][thought_i % len(other["thoughts"])], subject)
        extra = extra[0].upper() + extra[1:] if extra else extra
        if extra and extra[-1] not in ".!?":
            extra += "."
        line = f"{line} {extra}"
    return line


def _fill(template: str, subject: str) -> str:
    return template.format(subject=subject).strip()


def gather_topic_detail(subject: str) -> list[str]:
    """Pull what is recorded about the subject from local stores.

    Checks the what's-new state, the applied update file, and the
    conversation memory log.  Never raises: missing stores yield no
    detail, and the reply still works without them.
    """
    details: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        text = str(text or "").strip()
        if text and text not in seen:
            seen.add(text)
            details.append(text)

    keywords = [word for word in re.split(r"\W+", str(subject or "").lower()) if len(word) > 2]
    haystack_terms = tuple(
        set(keywords)
        | {"update", "feature", "version", "patch", "extractor", "bus", "copper", "iron"}
    )

    try:
        from silva.dev.whats_new_script import load_state

        state = load_state()
        for item in (state or {}).get("items", []) or []:
            text = str(item or "").lower()
            if any(term in text for term in haystack_terms):
                add(item)
    except Exception:
        pass

    try:
        import json

        from silva.dev.paths import APPLIED_UPDATE_FILE

        if APPLIED_UPDATE_FILE.exists():
            data = json.loads(APPLIED_UPDATE_FILE.read_text(encoding="utf-8"))
            for path in (data.get("files") or {}):
                text = str(path).lower()
                if any(term in text for term in haystack_terms):
                    add(path)
    except Exception:
        pass

    try:
        from silva.conversation.memory_knowledge import _load

        data = _load()
        for entries in (data or {}).get("users", {}).values():
            for entry in entries.get("log", []) or []:
                text = str(entry.get("text") or "").lower()
                if any(term in text for term in haystack_terms):
                    add(str(entry.get("text")))
    except Exception:
        pass

    return details[:12]


def think_about(text: str, earlier: str = "") -> str | None:
    """Her opinion about what she has seen in the logs for the subject."""
    if not is_think_about_query(text):
        return None
    subject = resolve_subject(text, earlier)
    if not subject:
        return None
    from silva.conversation.speech_ways import take_opinion_index

    span = way_count()
    index = take_opinion_index(span)
    line = _line_at(index, subject)
    detail = [d for d in gather_topic_detail(subject) if not re.search(r"\.py\b|/|\\|factorio", str(d), re.I)]
    if detail:  # what she saw, in words (never a list of code files)
        line = f"{line} From what I've seen: {detail[0].rstrip('.')}."
    return line
