"""Silva's new way of talking: replies built from what you actually said, in her current voice.

It replaces the old reply pools for open conversation (the "Okay. What should we talk about next?",
"Makes sense. What's new with you?", "Still with this. <your words> What do you think about that?",
"I understand." lines). The old pools still answer greetings, "how are you", thanks and jokes.

Her voice comes from her mood first ("be sassy", "act excited", "you seem tired"), then from her tone
("talk more chill", "be professional"):
  casual (default), friendly, chill, playful, hype, calm, professional, sassy, low (sad / tired), shy

How a reply is built (all on the processor, a few microseconds, no model):
  1. what kind of line it was: something that happened ("I built a catapult"), how something is going
     ("my code keeps crashing"), a feeling ("I'm bored"), a plan ("my mom is visiting tomorrow"), a question
     for her ("what do you think about electric cars"), feedback on her ("that was a dumb answer"), praise,
     or a short "ok" / "lol"
  2. the thing it's about, turned around to her side ("my code" -> "your code")
  3. a reaction and a follow-up question about THAT thing, in her voice, never one she used in her last dozen lines
"""

from __future__ import annotations

import hashlib
import random
import re
import threading
import time
from collections import deque

_LOCK = threading.Lock()
_RECENT: dict[str, deque] = {}        # user -> recently used templates (so she doesn't repeat herself)
_MINE: deque = deque(maxlen=40)       # lines she made here (the old opener layers leave them alone)
_TOPIC: dict[str, tuple[str, float]] = {}  # user -> (what you were last talking about, when)

VOICES = ("casual", "friendly", "chill", "playful", "hype", "calm", "professional", "sassy", "low", "shy")

# ------------------------------------------------------------------ reading what you said
_FLIP = {"i": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself", "i'm": "you're", "im": "you're",
         "i've": "you've", "ive": "you've", "i'll": "you'll", "i'd": "you'd", "am": "are", "was": "were", "our": "your",
         "we": "you", "us": "you", "we're": "you're", "you": "I", "your": "my", "yours": "mine", "you're": "I'm",
         "yourself": "myself"}
_POS = {"good", "great", "awesome", "amazing", "love", "loved", "happy", "excited", "fun", "finally", "works", "working",
        "finished", "done", "won", "nice", "cool", "proud", "best", "perfect", "sweet", "dope", "fire", "beautiful",
        "glad", "relaxed", "better", "yay", "epic", "sick", "lit", "worked", "fixed", "passed"}
_NEG = {"tired", "exhausted", "bored", "sad", "crash", "crashing", "crashed", "broke", "broken", "hate", "annoyed",
        "angry", "sick", "hurt", "hurts", "stressed", "stress", "failed", "fail", "lost", "bad", "worst", "stupid", "dumb",
        "ugh", "sucks", "mad", "frustrated", "frustrating", "lonely", "upset", "worried", "scared", "hard", "rough",
        "terrible", "awful", "pain", "error", "errors", "bug", "bugs", "slow", "lag", "lagging", "wrong", "won't", "wont",
        "can't", "cant", "doesn't", "doesnt", "isn't", "nothing", "struggling", "headache", "cold", "hungry", "sleepy",
        "laggy", "lagging", "glitchy", "buggy", "stuck", "freezing", "frozen", "dead", "late", "boring"}
_FILLER = re.compile(r"^(?:(?:so|well|um+|uh+|like|okay|ok|yeah|yo|hey|silva|anyway|honestly|basically|actually|and|but)[,.]?\s+)+")
_STOP = {"the", "a", "an", "to", "of", "and", "or", "in", "on", "at", "for", "with", "it", "is", "that", "this", "just",
         "really", "so", "very", "today", "now", "right", "kind", "sort", "some", "be", "been", "being", "get", "got"}


def _norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' ,.?!-]+", " ", t)
    return re.sub(r"\s+", " ", t).strip(" .!?,")


def flip(text: str) -> str:
    """"my code keeps crashing" -> "your code keeps crashing"."""
    words = str(text or "").split()
    out = [_FLIP.get(w.lower(), w) for w in words]
    line = " ".join(out)
    line = re.sub(r"\byou is\b", "you are", line)
    line = re.sub(r"\bI are\b", "I am", line)
    line = re.sub(r"\b(for|to|with|at|about|from|of|than|like|on|give|tell|show|help|ask|call|told|gave|showed|asked) I\b", r"\1 me", line)
    line = re.sub(r"\bI$", "me", line)
    return line


def _sentiment(t: str) -> str:
    words = set(re.findall(r"[a-z']+", t))
    neg_flip = bool(re.search(r"\b(?:not|never|isn'?t|wasn'?t|ain'?t|no longer) (?:so |very |that |really )?(?:good|great|fun|happy|fine|okay|ok)\b", t))
    pos, neg = len(words & _POS), len(words & _NEG)
    if neg_flip:
        return "bad"
    if pos > neg:
        return "good"
    if neg > pos:
        return "bad"
    return "neutral"


def _clip(phrase: str, words: int = 6) -> str:
    parts = [w for w in phrase.strip(" ,.!?").split() if w]
    while parts and parts[-1] in _STOP:
        parts.pop()
    while parts and parts[0] in {"just", "really", "so", "also", "finally", "already"}:
        parts.pop(0)
    return " ".join(parts[:words])


_VERBISH = {"you", "I", "me", "are", "is", "was", "were", "am", "and", "because", "but", "so", "then", "it", "that", "be", "been",
            "have", "has", "had", "do", "did", "will", "would", "can", "could", "if", "when", "while", "back", "got"}


def nounish(t: str) -> bool:
    """Can she say it back as a thing ("the catapult", "your code")? Not a whole clause ("back from the gym and you are")."""
    words = t.split()
    return 0 < len(words) <= 4 and not (set(words) & _VERBISH)


def _the(t: str) -> str:
    return re.sub(r"^(?:a|an|some) ", "the ", t)


# greetings, "how are you", thanks, jokes, her name, help: the old handlers answer those
_OLD_ONES = re.compile(r"^(?:hi|hey|hello|yo|sup|good (?:morning|afternoon|evening|night)|how are you|how(?:'s| is) it going|how you doing|"
                       r"what'?s up|whats up|what are you (?:doing|up to)|thanks?|thank you|ty|appreciate it|tell me a joke|another joke|"
                       r"(?:what'?s|what is) your name|who are you|help|bye|goodbye|see you|good ?night)\b")


def read(text: str) -> dict:
    """What kind of line it was, what it's about, and how it felt."""
    t = _FILLER.sub("", _norm(text))
    mood = _sentiment(t)
    if _OLD_ONES.search(t):
        return {"kind": "old", "topic": "", "detail": "", "mood": mood, "text": t}
    kind, topic, detail = "statement", "", ""
    m = None
    if re.fullmatch(r"(?:ok(?:ay)?|k|cool|nice|yeah|yep|yup|sure|alright|right|true|word|bet|lol|lmao|haha+|ha|hmm+|oh|ah|wow|damn|dang|"
                    r"same|facts|fair|fair enough|got it|i see|mhm|uh huh|for real|really|no way|nope|nah)", t):
        kind = "ack"
    elif re.search(r"\b(?:that was|that'?s|you(?:'re| are)|your (?:answer|reply)|that (?:answer|reply) was)\b.{0,20}\b(?:dumb|stupid|wrong|weird|"
                   r"random|bad|off|nonsense|not what i (?:said|asked|meant)|making no sense|robotic|boring|annoying)\b|"
                   r"\byou(?:'re| are)? not (?:listening|making sense|following)|\bthat (?:doesn'?t|does not|didn'?t) make (?:any )?sense|"
                   r"\bwhat are you (?:talking about|on about)|\b(?:that'?s|that is|that was|it'?s|it is|it was)? ?not what i (?:said|asked|meant|told you)|"
                   r"\bwhy (?:did|would) you say that|\byou (?:misheard|heard me wrong|got (?:it|that|me) wrong)", t):
        kind = "feedback"
    elif re.fullmatch(r"(?:very |really |pretty |so )?(?:good|great|nice|awesome|perfect|amazing|cool|sweet)(?: job| work| one| answer| stuff)?(?: silva)?|"
                      r"(?:good|nice|great) (?:job|work|one)|you(?:'re| are) (?:smart|funny|cool|awesome|the best|great|amazing|getting better)"
                      r"|i like (?:that|it|you|how you said that)|well done|nailed it|that'?s (?:better|more like it)", t):
        kind = "praise"
    elif (m := re.match(r"(?:what do you think (?:about|of)|how do you feel about|do you like|are you into|thoughts on|your opinion on|"
                        r"what'?s your (?:take|opinion) on|do you prefer) (?P<x>.+)", t)):
        kind, topic = "opinion", _clip(m.group("x"), 6)
    elif (m := re.match(r"(?:have you ever|did you ever|can you (?:feel|taste|see|dream|sleep|eat)|do you (?:ever )?(?:dream|sleep|eat|get|feel|have|want|"
                        r"remember|miss|know))(?P<x>.*)", t)):
        kind, topic = "about_her", _clip(m.group("x"), 7)
    elif (m := re.search(r"(?:^|\band |\bbut |, )(?:i(?:'m| am) (?:feeling |so |really |kinda |kind of |pretty |a bit |a little |super |"
                         r"just |still )*|i feel (?:so |really |kinda )?)"
                         r"(?P<x>tired|exhausted|bored|sad|happy|excited|stressed|hungry|sleepy|sick|lonely|annoyed|angry|mad|frustrated|"
                         r"worried|nervous|great|good|fine|okay|ok|alright|chill|relaxed|proud|done|over it|confused|lost|busy|"
                         r"hyped|pumped|cold|hot|stuck)\b(?P<why>.*)", t)):
        kind, topic, detail = "feeling", m.group("x"), _clip(flip(m.group("why")), 8)
    elif (m := re.match(r"i (?:really |kinda |honestly |just )?(?P<v>love|like|hate|can'?t stand|enjoy|miss|adore|despise|am obsessed with|"
                        r"don'?t like)(?P<x>.+)", t)):
        kind, topic, detail = "likes", _clip(flip(m.group("x")), 6), m.group("v")
    elif (m := re.match(r"(?:(?:my|our) (?P<who>mom|dad|mother|father|brother|sister|friend|girlfriend|boyfriend|wife|husband|son|daughter|"
                        r"cousin|grandma|grandpa|boss|kids?|family|uncle|aunt|roommate|neighbor|buddy|bro)) (?P<x>.+)", t)):
        kind, topic, detail = "people", "your " + m.group("who"), _clip(flip(m.group("x")), 8)
    elif (m := re.match(r"(?P<own>my|our|the|this|that) (?P<x>[a-z0-9' -]{2,30}?) (?P<how>(?:keeps?|kept|is|are|was|were|won'?t|wont|isn'?t|"
                        r"doesn'?t|didn'?t|can'?t|just|still|finally|never|always|got|has|had|broke|crashed|died|works|stopped)\b.*)", t)):
        own = {"my": "your", "our": "your"}.get(m.group("own"), "the")
        kind, topic, detail = "state", own + " " + _clip(m.group("x"), 4), _clip(flip(m.group("how")), 8)
    elif (m := re.match(r"(?:i(?:'m| am) (?:going to|gonna|about to|planning to|thinking about|trying to)|i (?:will|want to|wanna|need to|"
                        r"have to|gotta|plan to)) (?P<x>.+)", t)):
        kind, topic = "plan", _clip(flip(m.group("x")), 8)
    elif (m := re.match(r"(?:i|we)(?:'ve)? (?:just |finally |already |also )?(?P<v>built|made|finished|started|bought|got|had|ate|watched|played|"
                        r"went|tried|fixed|won|lost|learned|found|saw|beat|cooked|printed|designed|wrote|coded|drew|painted|ran|walked|"
                        r"worked|met|called|cleaned|upgraded|installed|broke|ordered|picked up)(?P<x>.*)", t)):
        kind, topic, detail = "event", _the(_clip(flip(m.group("x")), 5)), m.group("v")
    elif (m := re.match(r"i(?:'m| am) (?:just |currently |still )?(?P<v>[a-z]+ing)(?P<x>.*)", t)):
        kind, topic, detail = "doing", _clip(flip(m.group("x")), 7), m.group("v")
    elif re.match(r"(?:what|why|how|when|where|who|which|is|are|can|could|would|should|do|does|did|will)\b", t) and "?" in str(text or "") \
            or re.match(r"(?:why|how come)\b", t):
        kind, topic = "question", _clip(flip(t), 9)
    elif re.match(r"(?:tell me (?:something|a fact|anything)|say something|entertain me|talk to me|i'?m bored)", t):
        kind = "spark"
    else:
        topic = _clip(flip(t), 8)
    return {"kind": kind, "topic": topic, "detail": detail, "mood": mood, "text": t}


# ------------------------------------------------------------------ her voice
def voice(user: str = "guest") -> str:
    """Mood first ("be sassy", "act excited"), then tone ("talk chill")."""
    mood = "calm"
    try:
        from silva.conversation.attitude import get_attitude

        mood = get_attitude(user)
    except Exception:
        pass
    by_mood = {"sassy": "sassy", "mad": "sassy", "mean": "sassy", "happy": "playful", "excited": "hype", "hopeful": "friendly",
               "tired": "low", "gloomy": "low", "sad": "low", "depressed": "low", "shy": "shy", "skittish": "shy"}
    if mood in by_mood:
        return by_mood[mood]
    try:
        from silva.conversation import speech_style

        tone = speech_style.tone(user)
    except Exception:
        tone = "casual"
    return {"robotic": "professional"}.get(tone, tone if tone in VOICES else "casual")


# Each voice: reactions to good / bad / neutral news, and question shapes. {t} = the thing, {d} = the detail.
_REACT = {
    "casual": {"good": ("Oh nice.", "Okay, that's actually great.", "Love that.", "Nice, nice.", "Ayy, good stuff."),
               "bad": ("Ugh, that's annoying.", "Oof.", "Aw man.", "That's rough.", "Yeah, that'd bug me too."),
               "neutral": ("Oh yeah?", "Huh, okay.", "Gotcha.", "Ooh.", "Okay, I'm listening.")},
    "friendly": {"good": ("Aw, that's so good to hear!", "That makes me happy.", "Yay, I love that for you."),
                 "bad": ("Aw, I'm sorry.", "Oh no, that's not fun.", "That sounds really frustrating."),
                 "neutral": ("Oh, tell me more!", "Ooh, okay.", "I like hearing about this.")},
    "chill": {"good": ("Nice.", "Solid.", "Dope."), "bad": ("Damn.", "Rough.", "Yeah, that sucks."), "neutral": ("Bet.", "Cool.", "Word.")},
    "playful": {"good": ("Ooh, look at you!", "Okay, show-off.", "Ha, love it."),
                "bad": ("Booo, that's no good.", "Well that's rude of it.", "Ugh, plot twist nobody asked for."),
                "neutral": ("Ooh, intriguing.", "Okay okay, go on.", "Hmm, I'm curious now.")},
    "hype": {"good": ("LET'S GO!", "Yes! That's huge!", "Okay, that's awesome!"),
             "bad": ("Nah, we're not letting that win!", "Ugh, okay, we bounce back from this!", "Rough, but we got this!"),
             "neutral": ("Ooh, okay, I'm into it!", "Yes, tell me everything!", "Okay, now we're talking!")},
    "calm": {"good": ("That's really nice.", "I'm glad.", "That sounds good."), "bad": ("That sounds hard.", "Mm, that's tough.", "I'm sorry."),
             "neutral": ("Okay.", "I see what you mean.", "Mm, alright.")},
    "professional": {"good": ("That's good news.", "Excellent.", "Good to hear."), "bad": ("That's unfortunate.", "That's a real problem.",
                     "Sorry to hear that."), "neutral": ("Noted.", "Okay.", "Interesting.")},
    "sassy": {"good": ("Oh, look at you go.", "Okay, I'll allow it.", "Well well well, somebody's winning.", "Fine, that's actually impressive."),
              "bad": ("Oh, of course it did.", "Wow, rude.", "Classic.", "Mm, sounds like a skill issue. Kidding. Mostly."),
              "neutral": ("Okay, and?", "Mhm. Go on.", "Is that so.", "Riveting. Continue.")},
    "low": {"good": ("That's nice... really.", "Good. You deserve that.", "Mm, that's something good."),
            "bad": ("Yeah... I get that.", "That's heavy.", "Mm. That's a lot."), "neutral": ("Mm.", "Yeah.", "Okay...")},
    "shy": {"good": ("Oh! That's, um, really cool.", "Oh, that's nice...", "Wow, um, nice."),
            "bad": ("Oh no... I'm sorry.", "Um, that sounds hard.", "Oh... that's not good."), "neutral": ("Oh, um, okay.", "Oh...", "Mm, okay.")},
}
_EVENT = {  # what you did -> what she'd ask
    ("built", "made", "designed", "printed", "coded", "wrote", "drew", "painted", "cooked"):
        ("How'd {t} turn out?", "Does it actually work?", "Can I see {t}?", "What was the hardest part?", "What gave you the idea?"),
    ("fixed", "upgraded", "installed"): ("What was wrong with it?", "Finally! What was the problem?", "Is it working right now?"),
    ("had", "ate", "ordered"): ("Was it good?", "Where'd you get it from?", "Would you get it again?"),
    ("watched",): ("Was it any good?", "What's it about?", "Would you watch it again?"),
    ("played", "beat", "won", "lost"): ("Did you win?", "How'd it go?", "Was it close?"),
    ("bought", "got", "picked up", "found"): ("Is it any good?", "What made you get {t}?", "Was it worth it?"),
    ("went", "ran", "walked", "worked", "met", "called", "tried", "started", "finished", "learned", "saw", "cleaned", "broke"):
        ("How'd it go?", "How was it?", "Was it worth it?", "What was that like?"),
}
_ASK = {  # follow-ups by kind; {t} topic, {d} detail
    "event": ("Okay but how'd it actually go?", "How was it?"),
    "state_good": ("What changed?", "Love that. Did you do something to it?", "Finally, right?"),
    "state_bad": ("How long has {t} been like that?", "Any idea why?", "Want me to help with {t}?", "Did something change recently?"),
    "state": ("Is that a good thing?", "How come?", "Oh yeah? Since when?"),
    "likes_good": ("What do you love about {t}?", "What got you into {t}?", "Same, honestly. What's your favorite part?"),
    "likes_bad": ("What's so bad about {t}?", "Fair. What did {t} ever do to you?", "Okay, what's the worst part?"),
    "plan": ("What's the plan for that?", "When are you doing that?", "What's got you wanting to {t}?", "Need a hand with any of it?",
             "Are you looking forward to it?"),
    "people": ("Is that a good thing?", "Are you two close?", "How do you feel about that?", "What's the plan?"),
    "doing": ("How's it going so far?", "What got you {d} {t}?", "Is it going well?", "Need anything for it?"),
    "statement": ("Wait, tell me more.", "How do you feel about that?", "What got you thinking about that?", "Okay, and then what?",
                  "Is that a good thing or a bad thing?", "How come?"),
    "question": ("Good question. What made you wonder about that?", "Hmm, what's your guess?", "I'd want to look into that properly. Want me to?"),
}
_ASK_VOICE = {  # a few questions in each voice's own words (mixed in with the plain ones)
    "sassy": ("And you're telling me this because...?", "So what's the plan, genius?", "Okay, and how's that working out for you?",
              "Bold move. Explain yourself.", "And I'm supposed to be impressed?"),
    "hype": ("Tell me EVERYTHING.", "What's next, because I'm ready!", "How hyped are you about this?"),
    "playful": ("Okay but what's the plot twist?", "On a scale of one to catapult, how big is this?", "And then?"),
    "chill": ("How'd that go?", "What's next?", "That a good thing?"),
    "low": ("Do you want to talk about it?", "How are you holding up with it?", "Is it weighing on you?"),
    "shy": ("Um, how did it go?", "Can I ask what happened?", "Is that... good?"),
    "professional": ("What's the next step?", "What outcome are you hoping for?", "Is there anything I can do to help?"),
    "friendly": ("How are you feeling about it?", "That's a lot, how are you doing?", "What's the best part?"),
    "calm": ("How do you feel about it?", "Take your time. What happened?", "What would help right now?"),
    "casual": ("What happened?", "How'd that go?", "Wait, really?"),
}
_FEELING = {
    "tired": ("Long day? What wore you out?", "You should rest a bit. What've you been up to?", "Tired like sleepy, or tired like done with everything?"),
    "exhausted": ("What drained you this much?", "Okay, you need a break. What happened today?"),
    "bored": ("Want me to throw something random at you? A fact, a game, a weird question?", "Bored bored, or just restless? I can find you something.",
              "What do you usually do when you're bored? Let's do that."),
    "sad": ("Do you want to talk about it?", "What's going on?", "I'm here. What happened?"),
    "happy": ("What's got you happy?", "Love that. What happened?"),
    "excited": ("Ooh, about what?", "What's the exciting thing?"),
    "stressed": ("What's stressing you most right now?", "Is it one big thing or a pile of little things?"),
    "hungry": ("What are you thinking of eating?", "Go get food! What are you having?"),
    "sleepy": ("Maybe it's nap time?", "Late night, or just one of those days?"),
    "sick": ("Aw, what kind of sick? Take it easy.", "Are you resting at least?"),
    "lonely": ("I'm here. Want to just talk for a bit?", "What would help right now?"),
    "annoyed": ("At what?", "What happened?"), "angry": ("What happened?", "Who do I need to be mad at?"),
    "mad": ("What happened?", "Okay, vent. What's going on?"), "frustrated": ("With what? Maybe I can help.", "What's not working?"),
    "worried": ("About what?", "What's on your mind?"), "nervous": ("About what?", "Is something coming up?"),
    "confused": ("About what? I can try to explain.", "What's confusing you?"), "stuck": ("Stuck on what? Let's figure it out.",),
    "busy": ("Busy with what?", "Anything I can take off your plate?"), "cold": ("Grab a blanket! Is it cold out?",),
    "hot": ("Ugh, drink some water. Is it hot out?",),
}
_PRAISE = {"casual": ("Ha, thanks!", "Appreciate it!", "Thanks, I'm trying."), "friendly": ("Aw, thank you!", "That's sweet, thanks!"),
           "chill": ("Thanks.", "Appreciate it."), "playful": ("I know, I'm kind of great.", "Stop, you'll make me blush. Keep going."),
           "hype": ("YES! Thank you!", "Let's gooo, thanks!"), "calm": ("Thank you.", "That's kind of you."),
           "professional": ("Thank you.", "Glad that was useful."), "sassy": ("Finally, some recognition.", "I know. Tell your friends.",
           "Took you long enough to notice."), "low": ("Thanks... that helps.", "Oh. Thank you."), "shy": ("Oh! Um, thank you...", "Really? Thanks...")}
_FEEDBACK = {"casual": ("Yeah, that one was bad. Say it again?", "My bad, I missed what you meant. Say it again?",
                        "Fair, that answer was off. What were you asking again?"),
             "friendly": ("Oh, sorry! I got that wrong. Can you say it again?", "Sorry about that. Tell me again so I get it right?"),
             "chill": ("Yeah, missed that. Again?", "My bad. Say it again?"),
             "playful": ("Okay, that was not my finest moment. Try me again?", "Oops. Let's pretend that didn't happen. Say it again?"),
             "hype": ("Ah, fumbled that! Run it back, say it again?",), "calm": ("Sorry, I misunderstood. Could you say it again?",),
             "professional": ("Apologies, I misunderstood. Could you say that again?",),
             "sassy": ("Okay, rude, but fair. Say it again, slower.", "Wow. Okay. Fine, that was bad. Try again.",
                       "Excuse me for trying. Go on, say it again."),
             "low": ("Sorry... I got it wrong. Say it again?",), "shy": ("Oh, um, sorry... could you say it again?",)}
_ACK = {"casual": ("Yeah.", "Ha, right?", "Mhm.", "For real."), "friendly": ("Mhm!", "Yeah!", "Right?"), "chill": ("Yeah.", "Word.", "Mhm."),
        "playful": ("Mhm mhm.", "Ha!", "Right?!"), "hype": ("Yes!", "Right?!"), "calm": ("Mm.", "Yeah."), "professional": ("Understood.", "Okay."),
        "sassy": ("Mhm. Sure.", "Wow, so talkative.", "Riveting."), "low": ("Mm.", "Yeah..."), "shy": ("Oh, okay.", "Mm.")}
_SPARK = ("Okay, random one: if you could build anything in your workshop with no limits, what would it be?",
          "Here's a weird fact: honey basically never goes bad. People found edible honey in ancient Egyptian tombs.",
          "Quick question: what's something you're weirdly good at?", "Octopuses have three hearts. Anyway, what's new with you?",
          "If you could instantly master one skill, what would you pick?", "What's the best thing that happened to you this week?",
          "Bananas are berries but strawberries aren't. Nature is a mess. What are you up to?",
          "Would you rather have a robot that cooks or a robot that cleans?")
_OPINION_LEAN = ("into it", "mixed on it", "not sold on it")
_OPINION = {
    "into it": ("Honestly? I'm into {t}. ", "I like {t}. ", "{T}? Yeah, I'm a fan. "),
    "mixed on it": ("I'm kind of torn on {t}. ", "There's good and bad to {t}. ", "I go back and forth on {t}. "),
    "not sold on it": ("I'm not totally sold on {t}. ", "{T}? I have doubts. ", "I'm a little skeptical of {t}. "),
}
_OPINION_TAIL = ("What do you think about {t}?", "Are you into {t}?", "What got you asking?", "Why, are you thinking about {t}?")
_SASSY_OPINION = ("{T}? Bold of you to ask me that. ", "Oh, you want my opinion on {t}? Cute. ", "{T}. Hmm. I have thoughts. ")
_ABOUT_HER = ("Not really, I'm made of code and a webcam. But I like hearing about it. Do you?",
              "Ha, not exactly. I live in your PC. What about you?",
              "In my own way, maybe. I mostly learn from what you tell me. Why do you ask?")


def _pick(user: str, options, **fill) -> str:
    """A template she hasn't used lately, filled in."""
    options = [o for o in options if o]
    with _LOCK:
        seen = _RECENT.setdefault(user, deque(maxlen=14))
        fresh = [o for o in options if o not in seen] or options
        choice = random.choice(fresh)
        seen.append(choice)
    t = fill.get("t", "") or "that"
    out = choice.replace("{T}", t[:1].upper() + t[1:]).replace("{t}", t).replace("{d}", fill.get("d", ""))
    return re.sub(r"\s{2,}", " ", out).strip()


def _lean(topic: str) -> str:
    """The same opinion every time you ask about the same thing (she doesn't flip-flop)."""
    return _OPINION_LEAN[int(hashlib.md5(topic.encode()).hexdigest(), 16) % 3]


def _mine(line: str) -> str:
    _MINE.append(line)
    return line


def is_mine(line: str) -> bool:
    """A line made here: the old tone/opener layers must not add another "Oh, " or "Ha, " to it."""
    s = str(line or "").strip()
    return any(s.endswith(m) or m.endswith(s) or m in s for m in list(_MINE)[-6:]) if s else False


def reply(text: str, user: str = "guest") -> str:
    """Her answer to an everyday line, or "" when the old handlers should answer (greetings, thanks, jokes...)."""
    r = read(text)
    v = voice(user)
    kind, t, d, mood = r["kind"], r["topic"], r["detail"], r["mood"]
    if not r["text"] or kind == "old":
        return ""
    if kind == "ack":
        last = _TOPIC.get(user)
        if last and nounish(last[0]) and time.time() - last[1] < 120 and random.random() < 0.4:
            return _mine(_pick(user, _ACK[v]) + " " + _pick(user, ("Anything else about {t}?", "So what's next with {t}?"), t=last[0]))
        return _mine(_pick(user, _ACK[v]))
    if kind == "praise":
        return _mine(_pick(user, _PRAISE[v]))
    if kind == "feedback":
        return _mine(_pick(user, _FEEDBACK[v]))
    if kind == "spark":
        return _mine(_pick(user, _SPARK))
    if kind == "about_her":
        return _mine(_pick(user, _ABOUT_HER))
    if kind == "opinion" and t:
        _TOPIC[user] = (t, time.time())
        lead = _pick(user, _SASSY_OPINION if v == "sassy" else _OPINION[_lean(t)], t=t)
        return _mine(lead.strip() + " " + _pick(user, _OPINION_TAIL, t=t))
    if kind == "feeling":
        word = t
        good = word in {"happy", "excited", "great", "good", "fine", "okay", "ok", "alright", "chill", "relaxed", "proud", "hyped", "pumped"}
        react = _pick(user, _REACT[v]["good" if good else "bad" if word not in {"busy", "done", "confused"} else "neutral"])
        if d:
            _TOPIC[user] = (d, time.time())
        follow = _pick(user, _FEELING.get(word, ("What's going on?", "How come?")))
        return _mine(f"{react} {follow}")
    if kind == "question":
        return _mine(_pick(user, _ASK["question"]))
    if kind == "likes":
        mood = "bad" if re.search(r"hate|can'?t stand|despise|don'?t like", d) else "good"
    react = _pick(user, _REACT[v][mood])
    if t and nounish(t):
        _TOPIC[user] = (t, time.time())
    key = kind
    if kind == "state":
        key = {"good": "state_good", "bad": "state_bad"}.get(mood, "state")
    elif kind == "likes":
        key = f"likes_{mood}"
    asks = list(_ASK.get(key, _ASK["statement"]))
    if kind == "event":
        asks = next((list(v_asks) for verbs, v_asks in _EVENT.items() if d in verbs), asks)
    if kind in ("event", "doing", "plan", "statement", "people") and random.random() < 0.35:
        asks = list(_ASK_VOICE.get(v, ())) or asks  # now and then, a question in her own voice
    if not nounish(t):
        asks = [a for a in asks if "{t}" not in a] or ["Tell me more?"]
    if kind == "doing":
        asks = [a for a in asks if "{d}" not in a]
    follow = _pick(user, asks, t=t, d=d)
    if kind == "state" and mood == "bad" and re.search(r"\b(?:code|program|pc|computer|script|game|app|mic|camera|internet|wifi)\b", t):
        follow = _pick(user, ("Want me to take a look at it?", "Want me to check the logs for it?", "Tell me the error and I'll help."))
    return _mine(f"{react} {follow}")


def follow_up(said: str, user: str = "guest") -> str:
    """When you've gone quiet after saying something: one real question about it (or nothing)."""
    r = read(said)
    t = r["topic"]
    asked = re.search(r"what do you mean by (?P<x>.+)", r["text"])
    if asked:
        return _mine(_pick(user, ("About {t}: want me to explain it better?", "{T}? Let me say it a different way, if you want."),
                           t=_clip(asked.group("x"), 8)))
    feeling = next((w for w in re.findall(r"[a-z]+", r["text"]) if w in _FEELING), "")
    if feeling and r["kind"] not in ("old", "ack", "praise", "feedback"):
        line = _pick(user, _FEELING[feeling])
        if feeling not in line.lower():  # a follow-up names what you said, so it's clearly about you
            line = f"{feeling.capitalize()}, huh? {line}"
        return _mine(line)
    if r["kind"] in ("old", "ack", "praise", "feedback") or not t or not nounish(t):
        return ""
    return _mine(_pick(user, ("So what happened with {t} in the end?", "Still thinking about {t}?", "Anything new with {t}?",
                              "Wait, I want to hear more about {t}."), t=t))


def greeting(user: str = "guest", name: str = "") -> str:
    v = voice(user)
    who = f" {name}" if name else ""
    lines = {"casual": (f"Hey{who}! I'm up. What's going on?", f"Hey{who}, I'm here. What are we doing today?"),
             "friendly": (f"Hi{who}! So good to be back. How are you?",), "chill": (f"Yo{who}. I'm up.", f"Hey{who}. What's up?"),
             "playful": (f"Guess who's back{who}? What are we getting into?",), "hype": (f"I'M BACK{who.upper()}! Let's do stuff!",),
             "calm": (f"Hi{who}. I'm here whenever you need me.",), "professional": (f"Good to see you{who}. Ready when you are.",),
             "sassy": (f"Oh, you're back{who}. Miss me?", f"Well look who it is{who}."), "low": (f"Hey{who}... I'm here.",),
             "shy": (f"Oh, um, hi{who}...",)}
    return _mine(_pick(user, lines.get(v, lines["casual"])))


def sleep_line(user: str = "guest") -> str:
    v = voice(user)
    lines = {"casual": ("Okay, napping. Say wake up Silva when you need me.", "Going to sleep. Wake me up anytime."),
             "chill": ("Aight, sleeping. Wake up Silva when you need me.",), "friendly": ("Night night! Say wake up Silva and I'm back.",),
             "playful": ("Nap time! Wake up Silva to summon me.",), "hype": ("Recharging! Wake up Silva and I'm right back!",),
             "calm": ("Going to rest now. Say wake up Silva when you need me.",), "professional": ("Going to sleep. Say wake up Silva to wake me.",),
             "sassy": ("Fine, I'll sleep. Say wake up Silva when you can't live without me.",), "low": ("Okay... going to sleep.",),
             "shy": ("Um, okay, sleeping now...",)}
    return _pick(user, lines.get(v, lines["casual"]))


def wake_line(user: str = "guest", name: str = "") -> str:
    v = voice(user)
    who = f", {name}" if name else ""
    lines = {"casual": (f"I'm up{who}.", f"Hey{who}, I'm awake.", f"Back{who}. What's up?"), "chill": (f"Up{who}.", f"Yo{who}."),
             "friendly": (f"Hi{who}! I'm awake.",), "playful": (f"Rise and shine, that's me{who}!",), "hype": (f"I'M UP{who.upper()}!",),
             "calm": (f"I'm awake{who}.",), "professional": (f"I'm awake{who}.",), "sassy": (f"What now{who}?", f"Ugh, fine, I'm up{who}."),
             "low": (f"I'm here{who}...",), "shy": (f"Oh, um, I'm awake{who}...",)}
    return _pick(user, lines.get(v, lines["casual"]))
