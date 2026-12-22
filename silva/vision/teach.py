"""Teaching Silva what things are, and fixing her when she gets it wrong.

  - "no, that's not it" (and hundreds of other ways to say no): she takes back the thing she just saved, or her
    guess, and asks what it really is
  - "no, I said an orange golf ball", "not an orange, a golf ball", "call it my lucky ball": she renames what she saved
  - "that's my right hand": she had your hands the wrong way round, so she swaps them for good
  - "look it up", "look up what this is", "search for a golf ball": ONLY when you ask, she searches online, shows you
    the picture she found next to what she sees, and saves nothing until you say yes
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path

from silva.config import load_config, save_config
from silva.logger import log_info



def _vdir() -> Path:
    from silva.vision import eyes

    return eyes.VDIR


class _Paths:  # follow eyes.VDIR (tests point it somewhere else)
    @property
    def things(self) -> Path:
        return _vdir() / "training" / "things"

    @property
    def pending(self) -> Path:
        return _vdir() / "training" / "pending"

    @property
    def lookup(self) -> Path:
        return _vdir() / "lookup"


P = _Paths()

_LAST: dict = {}     # the last thing she saved: {"name", "file": "slug/stamp", "t", "where"}
_ASK: dict = {}      # she took something back and asked "what is it then?": {"file" (in pending), "until"}
_LOOKUP: dict = {}   # a lookup waiting for your yes/no: {"name", "file", "pictures", "index", "until", ...}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")[:40]


def remember_save(name: str, file: str, where: str = "") -> None:
    """Called after every save, so "no, that's not it" knows what to take back."""
    _LAST.clear()
    _LAST.update(name=name, file=file, where=where, t=time.time())
    _ASK.clear()


def forget_guess() -> None:
    _ASK.clear()


# ------------------------------------------------------------------ the ways to say no
_LEAD = r"^(?:(?:no+|nope|nah|um+|uh+|well|actually|silva|hey|wait|hold on|oh|oops|sorry|note|okay|ok)[,.!]? )*"
_NOT_IT = (r"(?:no+|nope|nah|nay|negative|wrong|incorrect|not quite|not really|not even close|no way|uh uh|nuh uh|false|"
           r"that'?s (?:not it|wrong|not right|incorrect|not correct|false|not what (?:it is|that is|i said|i meant|i told you))|"
           r"that (?:isn'?t|is not|ain'?t|was not|wasn'?t) (?:it|right|correct|what it is|what i said)|"
           r"(?:it|this|that)'?s not (?:it|that|right|correct)|it (?:isn'?t|is not) (?:it|that|right)|"
           r"you(?:'re| are) wrong|you got (?:it|that) wrong|you(?:'re| are) mistaken|you (?:heard|got) (?:me |it )?wrong|"
           r"you misheard(?: me)?|try again|guess again|not that|wrong (?:thing|item|one|name|answer|guess)|"
           r"(?:that|it)'?s (?:not|n'?t) (?:a|an|the|my) [a-z][a-z' -]{1,40}|(?:that|it) is not (?:a|an|the|my) [a-z][a-z' -]{1,40}|"
           r"not (?:a|an|the|my) [a-z][a-z' -]{1,40}|bad guess|not what i(?:'m| am) holding|that'?s not what i(?:'m| am) holding|"
           r"don'?t save (?:it|that)|take (?:it|that) back|undo (?:it|that)|forget (?:it|that)|delete (?:it|that)|scratch that)")
_NO_IT = re.compile(_LEAD + _NOT_IT + r"(?: (?:silva|at all|sorry|please))?$")
_NAME = r"(?:a |an |the |some |my )?(?P<what>[a-z0-9][a-z0-9' &-]{1,60}?)"
_RENAME = re.compile(_LEAD + r"(?:"
                     r"(?:i said|i told you|i meant|i was saying|what i said was|i was trying to say)(?: (?:that )?(?:it|that|this) "
                     r"(?:was|is|'s)| that)?(?: (?:a|an|the|my))? (?P<a>.+?)|"
                     r"(?:it'?s|that'?s|this is|it is|that is|it was|that was) (?:actually|really|supposed to be) (?P<b>.+?)|"
                     r"(?:it'?s|that'?s|this is|it is|that is|it was|that was)? ?not (?:a |an |the |my )?[a-z][a-z' -]{1,40}?"
                     r"(?:, |,? (?:it'?s|that'?s|it is|but|but it'?s|it was|i said) )(?:a |an |the |my )?(?P<c>[a-z][a-z' &-]{1,60}?)|"
                     r"(?:call|name|rename|change|switch|save|label) (?:it|that|this)(?: to| as)? (?P<d>.+?)(?: instead)?|"
                     r"it should (?:be|say|have been) (?P<e>.+?)|(?:the )?(?:right|correct|real|actual) (?:name|word|thing) is (?P<f>.+?)|"
                     r"(?:it'?s|that'?s) (?:called|named) (?P<g>.+?)|"
                     r"(?!(?:it|that|this|they)\b)(?P<h>[a-z][a-z' &-]{1,60}?), not (?:a |an |the |my )?[a-z][a-z' -]{1,40}"
                     r")(?: (?:silva|please|instead))?$")
_SAID_PREFIX = re.compile(r"^(?:(?:no+|nope|nah|wrong|actually|note|wait)[,.!]? )+(?:it'?s|that'?s|this is|it is|that is|it was|"
                          r"that was)(?: a| an| the)? (?P<what>.+)$")
_REPLY = re.compile(r"^(?:(?:um+|uh+|well|ok|okay|it'?s|that'?s|this is|it is|that is|its)[,]? )*(?:a |an |the |some |my )?"
                     r"(?P<what>[a-z0-9][a-z0-9' &-]{1,60})$")
_HAND_FIX = re.compile(_LEAD + r"(?:(?:that'?s|this is|it'?s|that is|it is|i'?m holding it in|i am holding it in|it'?s in|"
                       r"that'?s in|i'?m using) my (?P<side>left|right)(?: hand)?(?:,? not (?:my )?(?:left|right)(?: hand)?)?|"
                       r"you (?:have|got|mixed up|switched|swapped|flipped) my (?:hands|left and right|right and left)"
                       r"(?: (?:backwards|mixed up|the wrong way(?: round| around)?|switched|swapped|flipped))?|"
                       r"(?:my )?(?:left and right|right and left|hands) (?:are|is) (?:backwards|switched|swapped|flipped|mixed up|"
                       r"the wrong way(?: round| around)?)|(?:wrong|other) hand)$")
_LOOK_UP = re.compile(r"^(?:(?:can you|could you|would you|please|silva|ok|okay|then|just|go ahead and|now|so|well|and)[,]? )*"
                      r"(?:look (?:it|that|this|this thing|that thing) up|look up what (?:this|that|it|i'?m holding) is|"
                      r"look up what i'?m holding|search (?:for )?(?:it|that|this|what (?:this|that|it) is|what i'?m holding)|"
                      r"google (?:it|that|this)|find out what (?:this|that|it) is|search (?:it|that) up|"
                      r"(?:search|check|look) (?:online|on the internet|on the web)(?: for it| for that| for this)?|"
                      r"see what (?:this|it|that) is online)(?: (?:for me|online|please|on the internet|on the web|and show me|"
                      r"and save it))*$")
_LOOK_UP_NAME = re.compile(r"^(?:(?:can you|could you|would you|please|silva|ok|okay|then|just|go ahead and|now|so|well|and)[,]? )*"
                           r"(?:look up|search (?:for|up|online for)?|google|look online for|find (?:a picture of|pictures of)|"
                           r"show me (?:a picture of|pictures of))(?: what)? ?(?:a |an |the |some )?(?P<what>[a-z0-9][a-z0-9' &-]{1,60}?)"
                           r"(?: (?:is|looks like))?(?: (?:online|for me|please|on the internet|and save it|and show me))*$")
_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|correct|right|that'?s it|that'?s right|exactly|save it|yes save it|that'?s the one|"
                  r"that matches|it matches|looks right|looks like it|go ahead|do it)(?: silva| please)?")
_NO = re.compile(r"(?:no|nope|nah|wrong|that'?s not it|not it|not that|don'?t save it|skip it|cancel|never ?mind|stop)(?: silva| please)?")
_NEXT = re.compile(r"(?:(?:show me )?(?:the )?(?:next|another|a different|other)(?: one| picture| result)?|try (?:another|the next)(?: one)?|"
                   r"no,? (?:show me )?(?:the )?(?:next|another)(?: one)?)(?: please)?")
_NOT_NAMES = {"it", "that", "this", "me", "you", "him", "her", "them", "right", "wrong", "fine", "good", "okay", "ok", "what", "sure",
              "not", "no", "was", "is"}


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=True)
    except TypeError:
        assistant.say(line)


def _a(name: str) -> str:
    if name.startswith("my "):
        return "your " + name[3:]
    if name.endswith("s") and not name.endswith("ss"):
        return name
    return ("an " if name[:1] in "aeiou" else "a ") + name


def _clean(what: str) -> dict:
    from silva.knowledge import items
    from silva.vision.eyes import clean_name

    what, extra = clean_name(re.sub(r" in (?:my|your) (?:left|right)? ?hand$", "", what))
    parsed = items.parse(what)
    if extra and extra not in parsed["colours"]:
        parsed["colours"].append(extra)
        parsed["name"] = f"{extra} {parsed['name']}" if not parsed["name"].startswith("my ") else parsed["name"]
    return parsed


def _files(file: str) -> list[Path]:
    folder, _sep, stamp = file.partition("/")
    return [P.things / folder / f"{stamp}{ext}" for ext in (".jpg", ".npy", ".json")]


def _reload() -> None:
    try:
        from silva.vision import eyes

        if eyes.running():
            eyes.send_command("reload", timeout=3.0)
    except Exception:
        pass


def take_back() -> str:
    """Move the last save out of her trainer (kept in pending, so you can still name it). -> its pending name."""
    if not _LAST.get("file"):
        return ""
    stamp = _LAST["file"].partition("/")[2]
    keep = f"undo_{stamp}"
    P.pending.mkdir(parents=True, exist_ok=True)
    for src in _files(_LAST["file"]):
        if src.exists():
            shutil.move(str(src), str(P.pending / f"{keep}{src.suffix}"))
    folder = P.things / _LAST["file"].partition("/")[0]
    try:
        if folder.exists() and not any(folder.glob("*.jpg")):
            shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass
    _LAST.clear()
    _reload()
    return keep


def rename_last(new_name: str) -> bool:
    if not _LAST.get("file"):
        return False
    old_files = _files(_LAST["file"])
    if not old_files[0].exists():
        return False
    stamp = _LAST["file"].partition("/")[2]
    dest = P.things / slug(new_name)
    dest.mkdir(parents=True, exist_ok=True)
    for src in old_files:
        if src.exists():
            shutil.move(str(src), str(dest / src.name))
    meta_path = dest / f"{stamp}.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    meta.update(name=new_name, renamed_from=_LAST.get("name", ""), time=meta.get("time", time.time()))
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    old_folder = P.things / _LAST["file"].partition("/")[0]
    if old_folder != dest and old_folder.exists() and not any(old_folder.glob("*.jpg")):
        shutil.rmtree(old_folder, ignore_errors=True)
    _LAST.update(name=new_name, file=f"{slug(new_name)}/{stamp}", t=time.time())
    _reload()
    return True


def _save_pending(assistant, file: str, parsed: dict, *, web_picture: str = "") -> None:
    from silva.vision import eyes

    name = parsed["name"]
    ok = eyes._save_thing(name, file, ", ".join(parsed.get("colours") or []))
    if not ok:
        _say(assistant, "I lost the picture of it. Hold it up again and tell me what it is.")
        return
    folder = P.things / slug(name)
    newest = max(folder.glob("*.jpg"), key=lambda p: p.stat().st_mtime, default=None)
    if newest is not None:
        remember_save(name, f"{slug(name)}/{newest.stem}", "")
    if web_picture and Path(web_picture).exists():
        try:
            shutil.copy2(web_picture, folder / f"web_reference{Path(web_picture).suffix or '.png'}")
        except OSError:
            pass
    _reload()
    count = len(list(folder.glob("*.jpg")))
    _say(assistant, f"Saved: that's {_a(name)}. I'll know it by its name, shape and colour"
         + (f", and I have {count} pictures of it now." if count > 1 else ". If that's wrong, just say no."))


_CHECK_HANDS = re.compile(_LEAD + r"(?:(?:can you |let'?s |please )?(?:check|test|learn|figure out|sort out|fix|set up|calibrate) "
                          r"(?:my |which )?(?:hands|left and right|right and left|left hand and right hand|hand sides|which hand is which)|"
                          r"which hand is which|do you know (?:my )?left from right)(?: please| again)?$")


def _check_hands(assistant) -> None:
    """She asks you to hold up your right hand, and sets left and right from that (for good)."""
    from silva.vision import eyes

    _say(assistant, "Hold up just your right hand, keep your left one down, and hold still for a moment.")
    time.sleep(2.5)
    seen: dict[str, int] = {}
    end = time.time() + 8.0
    while time.time() < end:
        state = eyes.read_state() or {}
        hands = [h for h in state.get("hands") or [] if h.get("side")]
        if len(hands) == 1:
            side = str(hands[0]["side"]).lower()
            seen[side] = seen.get(side, 0) + 1
            if max(seen.values()) >= 6:
                break
        time.sleep(0.15)
    if not seen:
        _say(assistant, "I couldn't see one hand on its own. Say check my hands to try again.")
        return
    side = max(seen, key=seen.get)
    if side == "right":
        _say(assistant, "Good, I already had that as your right hand. Left and right are set.")
        return
    cfg = load_config()
    cfg["vision_swap_hands"] = not bool(cfg.get("vision_swap_hands", True))
    save_config(cfg)
    eyes.send_command("flip_sides", timeout=3.0)
    log_info(f"Vision: hand check flipped sides (vision_swap_hands={cfg['vision_swap_hands']}).")
    _say(assistant, "I had that as your left hand, so your camera sends a mirror picture. Fixed: left and right are the right way "
                    "round now, the mirror shows you the right way too, and I'll keep it that way.")


def _fix_hands(assistant, t: str) -> bool:
    if _CHECK_HANDS.match(t):
        from silva.vision import eyes

        if not eyes.running():
            _say(assistant, "My eyes are off. Say turn on your eyes, then check my hands.")
            return True
        threading.Thread(target=_check_hands, args=(assistant,), name="silva-hand-check", daemon=True).start()
        return True
    m = _HAND_FIX.match(t)
    if not m:
        return False
    from silva.vision import eyes

    state = eyes.read_state() if eyes.running() else None
    hands = (state or {}).get("hands") or []
    side = m.group("side")
    recent = time.time() - float(_LAST.get("t", 0)) < 180 or any(h.get("side") for h in hands)
    if not recent:
        return False
    if side and hands and any(str(h.get("side", "")).lower() == side for h in hands) and len(hands) == 1:
        _say(assistant, f"Yes, I have that as your {side} hand.")
        return True
    cfg = load_config()
    cfg["vision_swap_hands"] = not bool(cfg.get("vision_swap_hands", True))
    save_config(cfg)
    if eyes.running():
        eyes.send_command("flip_sides", timeout=3.0)
    if _LAST.get("file") and side:
        _LAST["where"] = f"in your {side} hand"
    _say(assistant, "Sorry, I had your left and right hands the wrong way round. I've swapped them and I'll keep it that way. "
         "If it ever gets mixed up again, say check my hands and hold up your right hand.")
    log_info(f"Vision: hands swapped by you (vision_swap_hands={cfg['vision_swap_hands']}).")
    return True


# ------------------------------------------------------------------ looking things up (only when you ask)
def _guess_name() -> str:
    from silva.vision import eyes

    if _LAST.get("name") and time.time() - float(_LAST.get("t", 0)) < 300:
        return _LAST["name"]
    guess = eyes._TRAIN.get("guess") or {}
    if guess.get("name") and time.time() < float(guess.get("until", 0)) + 120:
        return guess["name"]
    state = eyes.read_state() if eyes.running() else None
    for g in (state or {}).get("hand_guess") or []:
        if g.get("taught"):
            return g["taught"]
        if g.get("guess") and g.get("guess_pct", 0) >= 20:
            return g["guess"]
    return ""


def _ask_picture_model(jpg: Path) -> str:
    """The small picture model (moondream, which you allowed) names what's in her picture, if it's installed."""
    try:
        import base64

        import requests

        from silva.vision.eyes import _picture_model

        model = _picture_model()
        if not model:
            return ""
        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        body = {"model": model, "stream": False, "options": {"num_predict": 12, "temperature": 0},
                "prompt": "What object is the person holding? Answer with only its name, two or three words.",
                "images": [base64.b64encode(jpg.read_bytes()).decode()]}
        text = requests.post(f"{url}/api/generate", json=body, timeout=40).json().get("response", "")
        text = re.sub(r"[^a-z0-9' -]", " ", text.lower()).strip()
        text = re.sub(r"^(?:the person is holding |it is |this is |a |an |the )+", "", text).strip()
        return " ".join(text.split()[:4])
    except Exception:
        return ""


def _wiki(name: str) -> tuple[str, str]:
    """(one sentence about it, a picture of it) from Wikipedia."""
    try:
        from urllib.parse import quote

        import requests

        from silva.commands.wikipedia import USER_AGENT, _search_title

        title = _search_title(name) or name
        data = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_")),
                            timeout=8, headers=USER_AGENT).json()
        extract = str(data.get("extract") or "")
        first = re.split(r"(?<=[.!?])\s", extract, maxsplit=1)[0][:220]
        picture = str((data.get("thumbnail") or {}).get("source") or (data.get("originalimage") or {}).get("source") or "")
        return first, picture
    except Exception:
        return "", ""


def _pictures(name: str) -> list[str]:
    urls = []
    wiki_pic = _LOOKUP.get("wiki_pic", "")
    if wiki_pic:
        urls.append(wiki_pic)
    try:
        from silva.commands.scene_look import search_saveable_images

        for item in search_saveable_images(name, 5):
            url = str(item.get("url") or "")
            if url and url not in urls:
                urls.append(url)
    except Exception:
        pass
    return urls


def _check_picture(mine: Path | None, found: Path, name: str, about: str, number: int, total: int) -> Path | None:
    """What she sees and what she found, side by side, for you to check before anything is saved."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps

        W, H, pad = 900, 520, 20
        sheet = Image.new("RGB", (W, H), (8, 22, 30))
        draw = ImageDraw.Draw(sheet)
        def font(names, size):
            for name in names:
                try:
                    return ImageFont.truetype(name, size)
                except OSError:
                    continue
            try:
                return ImageFont.load_default(size=size)
            except TypeError:
                return ImageFont.load_default()

        big = font(("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"), 22)
        small = font(("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"), 16)
        box_w, box_h = (W - 3 * pad) // 2, 340
        for i, (path, title) in enumerate(((mine, "WHAT I SEE"), (found, f"WHAT I FOUND: {name.upper()}  ({number}/{total})"))):
            x = pad + i * (box_w + pad)
            size = 22
            head = big
            while draw.textlength(title, font=head) > box_w and size > 12:
                size -= 2
                head = font(("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"), size)
            draw.text((x, 16), title, fill=(63, 224, 255), font=head)
            draw.rectangle((x, 50, x + box_w, 50 + box_h), outline=(31, 111, 143), width=2)
            if path is not None and Path(path).exists():
                img = ImageOps.contain(Image.open(path).convert("RGB"), (box_w - 8, box_h - 8))
                sheet.paste(img, (x + (box_w - img.width) // 2, 50 + (box_h - img.height) // 2))
            else:
                draw.text((x + 20, 60 + box_h // 2), "(no picture)", fill=(120, 160, 170), font=small)
        y = 50 + box_h + 16
        words, line = (about or f"This is a picture of {_a(name)} from the internet.").split(), ""
        for word in words:
            if draw.textlength(line + " " + word, font=small) > W - 2 * pad:
                draw.text((pad, y), line.strip(), fill=(216, 246, 255), font=small)
                y, line = y + 22, ""
            line += " " + word
        draw.text((pad, y), line.strip(), fill=(216, 246, 255), font=small)
        draw.text((pad, H - 34), 'Does it match? Say "yes" to save it, "no" to skip, or "next one" for another picture.',
                  fill=(255, 176, 46), font=small)
        P.lookup.mkdir(parents=True, exist_ok=True)
        sheet.save((P.lookup / "check.png"))
        return (P.lookup / "check.png")
    except Exception as exc:
        log_info(f"Look-up picture failed: {exc}")
        return None


def _show_window() -> None:
    from silva.vision import eyes

    for flag in ((P.lookup / "close.flag"), (P.lookup / "answer.json")):
        try:
            flag.unlink()
        except OSError:
            pass
    if _LOOKUP.get("window") is None or _LOOKUP["window"].poll() is not None:
        _LOOKUP["window"] = eyes._spawn("silva.vision.lookup_window", str((P.lookup / "check.png")))


def close_window() -> None:
    try:
        P.lookup.mkdir(parents=True, exist_ok=True)
        (P.lookup / "close.flag").write_text("1", encoding="utf-8")
    except OSError:
        pass


def _show(assistant, index: int) -> bool:
    from silva.commands.scene_look import _download_image as _download_picture

    pics = _LOOKUP.get("pictures") or []
    while index < len(pics):
        found = _download_picture(pics[index])
        if found is not None:
            mine = P.pending / f"{_LOOKUP['file']}.jpg" if _LOOKUP.get("file") else None
            sheet = _check_picture(mine, found, _LOOKUP["name"], _LOOKUP.get("about", ""), index + 1, len(pics))
            if sheet is not None:
                _LOOKUP.update(index=index, web=str(found), until=time.time() + 180)
                _show_window()
                return True
        index += 1
    return False


def _look_up(assistant, name: str) -> None:
    """Runs in the background: grab a picture of what you're holding, search, show you, wait for your yes."""
    from silva.vision import eyes

    file = ""
    if eyes.running():
        result = eyes.send_command("grab_held", timeout=8.0)
        if result and result.get("ok"):
            file = result["file"]
    if not file and _ASK.get("file"):
        file = _ASK["file"]
    if not name and file:
        name = _ask_picture_model(P.pending / f"{file}.jpg")
    if not name:
        name = _guess_name()
    if not name:
        _say(assistant, "I don't have a name to look up yet. Say look up and then what you think it is, like "
             "\"look up golf ball\".")
        return
    parsed = _clean(name)
    name = parsed["name"] or name
    search = re.sub(r"^my ", "", name)
    _LOOKUP.clear()
    _LOOKUP.update(name=name, parsed=parsed, file=file, index=0, until=time.time() + 180)
    about, wiki_pic = _wiki(parsed.get("kind") or search)
    _LOOKUP.update(about=about, wiki_pic=wiki_pic)
    _LOOKUP["pictures"] = _pictures(search)
    if not _show(assistant, 0):
        _LOOKUP.clear()
        _say(assistant, f"I couldn't find a picture of {_a(name)} online. Is the internet on? You can still just tell me what it is.")
        return
    threading.Thread(target=_watch_buttons, args=(assistant,), name="silva-look-up-buttons", daemon=True).start()
    _say(assistant, f"Here's what I found for {name}." + (f" {about}" if about else "")
         + " It's on your screen next to what I see. Does it match? Say yes to save it, no, or next one.")
    log_info(f"Look-up: {name} ({len(_LOOKUP['pictures'])} pictures), waiting for your yes before saving.")


def _watch_buttons(assistant) -> None:
    """The window's buttons do the same as saying yes / next one / no."""
    path = P.lookup / "answer.json"
    while _LOOKUP and time.time() < float(_LOOKUP.get("until", 0)):
        time.sleep(0.5)
        try:
            word = json.loads(path.read_text(encoding="utf-8")).get("answer", "")
            path.unlink()
        except Exception:
            continue
        _lookup_answer(assistant, {"yes": "yes", "no": "no", "next": "next one"}.get(word, ""))


def _lookup_answer(assistant, t: str) -> bool:
    if not _LOOKUP or time.time() > float(_LOOKUP.get("until", 0)):
        return False
    if _NEXT.fullmatch(t):
        if not _show(assistant, int(_LOOKUP.get("index", 0)) + 1):
            _say(assistant, "That was the last picture I found. Say yes if one of them matched, or tell me what it is.")
        else:
            _say(assistant, "Here's another one. Does this match?")
        return True
    if _YES.fullmatch(t):
        look = dict(_LOOKUP)
        _LOOKUP.clear()
        close_window()
        if not look.get("file"):
            if _LAST.get("file") and slug(_LAST.get("name", "")) != slug(look["name"]):
                rename_last(look["name"])
            _say(assistant, f"Good, that's {_a(look['name'])}. Hold it up and say \"this is {_a(look['name'])}\" and I'll save a "
                 "picture of yours too." if not _LAST.get("file") else f"Good, I've got it as {_a(look['name'])}.")
            return True
        _save_pending(assistant, look["file"], look["parsed"], web_picture=look.get("web", ""))
        return True
    if _NO.fullmatch(t) or _NO_IT.match(t):
        _LOOKUP.clear()
        close_window()
        _say(assistant, "Okay, I didn't save anything. Tell me what it is, or say look up and a name.")
        return True
    return False


# ------------------------------------------------------------------ outlines (outline mode: silva/vision/hand_play.py + vision.py)
_WHATS_THAT = re.compile(r"^(?:(?:so|ok|okay|and|silva|hey silva)[, ]+)*(?:what(?:'s| is) (?:that|this|it)(?: thing)?|what am i pointing (?:at|to)(?: right (?:now|here))?|"
                         r"what(?:'s| is) (?:that|this|the thing|this thing|that thing)(?: that)? (?:i'?m|i am) pointing (?:at|to)(?: right (?:now|here))?|"
                         r"what(?:'s| is) (?:that|this) over there|do you know what (?:that|this) is|"
                         r"what do you think (?:that|this) is|can you tell what (?:that|this) is)$")
_OUTLINE_NAME = re.compile(r"^(?:(?:no|actually|okay|ok|so|note|well)[,.]? )*(?:that'?s|thats|that is|it'?s|its|it is|this is|this'?s)"
                           r"(?: called)?(?: a| an| the)? (?P<what>[a-z0-9][a-z0-9' &-]{1,50})$")
# "what I'm pointing at right here is the microphone", "it's a microphone, not a remote"
_POINT_NAME = re.compile(r"^(?:(?:no|actually|okay|ok|so|well|silva)[,.]? )*(?:what|the thing|this thing|that thing) (?:i'?m|i am) pointing (?:at|to)"
                         r"(?: right (?:here|now|there))?(?: right now)? (?:is|it'?s)(?: called)?(?: a| an| the| my)? (?P<what>[a-z0-9][a-z0-9' &-]{1,50}?)"
                         r"(?:,? not (?:a |an |the |my )?[a-z0-9' -]{1,30})?$")
# Other ways you name what you point at or hold, put the way the naming understands them
_NAMING_WAYS = (
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*(?:this|that|it),? when (?:i'?m|i am) pointing(?: at)?(?: it| this| that)?,? (?:is|'s) "
                r"(?:a |an |the |my |our )?(?P<x>.+)$"), "what i'm pointing at is {x}"),
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*from what (?:i'?m|i am) pointing at,? (?:this|that|it) (?:is|'s) "
                r"(?:a |an |the |my |our )?(?P<x>.+)$"), "what i'm pointing at is {x}"),
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*(?:what )?(?:i'?m|i am) pointing at (?:is|it'?s) (?:a |an |the |my |our )?(?P<x>.+)$"),
     "what i'm pointing at is {x}"),
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*(?:while|when) (?:i'?m|i am) pointing at (?:a |an |the |my |our )?(?P<x>.+)$"),
     "what i'm pointing at is {x}"),
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*(?:when|while) (?:i'?m|i am) holding(?: (?:it|this))?(?: in my hand)?,? "
                r"(?:that'?s|this is|it'?s|that is) (?:a |an |the |my )?(?P<x>.+)$"), "the thing in my hand is {x}"),
    (re.compile(r"^(?:(?:no|okay|ok|so|well|note|alright)[,.]? )*(?:that|it|this)(?: is|'s) not (?:a |an |the |my )?[a-z0-9' -]+?,? "
                r"(?:that|it|this)(?: is|'s) (?:a |an |the |my )?(?P<x>.+)$"), "no, i said {x}"),
)


def plain_naming(t: str) -> str:
    """"this, when I'm pointing it, is a microphone" -> "what i'm pointing at is microphone" (and the other ways)."""
    for pattern, plain in _NAMING_WAYS:
        m = pattern.match(t)
        if m:
            x = re.sub(r"^(?:a |an |the |my |our )", "", m.group("x").strip(" ,."))
            return plain.format(x=x)
    return t


_NOT_X = re.compile(r"^(?P<what>[a-z0-9][a-z0-9' &-]{1,50}?),? not (?:a |an |the |my )?[a-z0-9' -]{1,30}$")
# "not my hand, what I'm pointing at" / "you outlined my hand": outline further out along the finger
_NOT_HAND = re.compile(r"^(?:(?:no|nope|silva|ok|okay)[,.]? )*(?:(?:it'?s |that'?s |thats )?not (?:my|the) (?:hand|fingers?|arm)|"
                       r"you(?:'re| are)? (?:outlin(?:ed|ing)|circl(?:ed|ing)|got) my (?:hand|fingers?|arm)|don'?t outline my (?:hand|fingers?))"
                       r"(?:[,.]? (?:outline |look at |i mean |the thing |it'?s )?(?:what|the thing) (?:i'?m|i am) pointing (?:at|to))?(?: please)?$")
_MOVE_HERE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|no)[, ]+)*(?:move|put|drag|shift|bring) (?:it|the outline|the line|that|your outline)"
                        r"(?: over)? (?:here|there|to (?:here|this spot|this|that|this one|that one|where i'?m pointing|what i'?m pointing at|"
                        r"the thing i'?m pointing at))(?: please)?$|^(?:no,? )?(?:outline|look at) (?:this|that|this one|that one|"
                        r"what i'?m pointing at)(?: instead)?(?: please)?$")
_SHOW_SHAPE = re.compile(r"^(?:(?:can you|please|silva|ok|okay)[, ]+)*(?:show me|bring up|pull up|open|let me see) (?:the |your )?"
                         r"(?:outline|shape|line) (?:of|for) (?:the |my |your )?(?P<what>.+?)|what does (?:the |my |your )?(?P<what2>.+?) look like "
                         r"to you|how do you (?:remember|know) (?:the |my |your )?(?P<what3>.+?)$")


def _outline() -> dict:
    try:
        return json.loads((_vdir() / "outline.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _outline_mode() -> bool:
    try:
        panels = json.loads((_vdir() / "panels.json").read_text(encoding="utf-8"))
        return "outline" in (panels.get("hands") or {}).values()
    except Exception:
        return False


def _write_outline(data: dict) -> None:
    path = _vdir() / "outline.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def _say_outline(assistant, r: dict) -> None:
    if r.get("name"):
        bits = [f"{r['shape']}% by shape" if r.get("shape") else "", f"{r['look']}% by how it looks" if r.get("look") else ""]
        why = " and ".join(b for b in bits if b)
        _say(assistant, f"That's {_a(r['name'])}, {r['pct']}% sure" + (f": {why}." if why else ".")
             + (" Tell me if that's wrong." if r["pct"] < 80 else ""))
    else:
        _say(assistant, "I've outlined it, but I don't know it yet" + (f". It might be {_a(r['guess'])}" if r.get("guess") else "")
             + ". Tell me what it is and I'll remember its shape and look.")


# ------------------------------------------------------------------ naming what you point at or hold, said any way
_CONFIRM = re.compile(r"^(?:(?:yes|yeah|yep|yup|ok|okay|silva|well)[,.!]? )*(?:(?:that'?s|that is|it'?s|it is|you'?re|you are|this is) )?"
                      r"(?:correct|right|exactly|true|exactly right|spot on|the one|it)(?: silva)?$|"
                      r"^(?:yes|yeah|yep|yup|correct|exactly|you got it|good job|nice|perfect)(?: silva| it is| that'?s it)?$")
_CLAUSES = [r",? (?:that|which) (?:i'?m|i am|i'?ve been|i have been|i was|you'?re|you are) (?:pointing|holding|showing you)(?: (?:at|to|up))?",
            r",? (?:when|while|where) i'?m (?:pointing|holding)(?: (?:at|to|up))?(?: it)?",
            r",? (?:from|by) what i'?m pointing (?:at|to)",
            r",? (?:in|with) my (?:left |right )?hands?",
            r",? right (?:here|now|there)",
            r",? (?:that|which) (?:is|'s) (?:on|over there|there|here|on the desk|behind me)",
            r",? over there", r",? behind me"]
_IS_X = re.compile(r"^.*(?:^|\b|(?<=[a-z]))(?:is|'s|it'?s|that'?s|thats|this'?s|its|is called|are)\s+(?P<what>[a-z0-9][a-z0-9' &,-]{0,60})$")
_LEAD_JUNK = re.compile(r"^(?:(?:still|also|actually|just|really|definitely|called|the same|same|a|an|the|that|one)\s+)+")


def _said_name(t: str) -> tuple[str, str]:
    """("microphone boom arm", "pointing") from "from what I'm pointing at, this is a microphone boom arm",
    ("orange golf ball", "holding") from "when I'm holding in my hand, that's an orange golf ball". ("", "") if none."""
    mode = "pointing" if re.search(r"\bpoint(?:ing|ed)?\b", t) else "holding" if re.search(
        r"\b(?:holding|in my (?:left |right )?hands?|i'?m showing you)\b", t) else ""
    text = t.strip(" .!?")
    if not mode and not re.match(r"^(?:(?:no|nope|ok|okay|so|well|yeah|yes|and|actually|silva)[,.]? )*(?:this|that|it|thats|its)\b", text):
        return "", ""  # "the weather is nice" isn't naming anything
    for c in _CLAUSES:
        text = re.sub(c + r",?", "", text)
    text = re.sub(r"\s+", " ", text).strip(" ,")
    m = _IS_X.search(text)
    if not m:
        return "", ""
    what = m.group("what").strip(" ,")
    what = re.split(r",? not (?:a |an |the |my )?", what)[0].strip(" ,")  # "a microphone, not a remote"
    what = _LEAD_JUNK.sub("", what).strip()
    if not what or what.split()[0] in _NOT_NAMES or what.split()[0] in ("not", "correct", "true", "wrong", "same", "still") \
            or len(what.split()) > 6:
        return "", ""
    return what, mode


def _rename_file(file: str, new_name: str) -> str:
    """Move one saved picture (slug/stamp) under a new name. -> its new slug/stamp."""
    keep = dict(_LAST)
    _LAST.clear()
    _LAST.update(name="", file=file, t=time.time())
    ok = rename_last(new_name)
    new = _LAST.get("file", "") if ok else ""
    _LAST.clear()
    _LAST.update(keep)
    return new


def _name_pointed(assistant, o: dict, raw: str) -> bool:
    """Name (or rename) the thing she outlined. Every outline is one more look at it."""
    from silva.vision import eyes

    parsed = _clean(raw)
    name = parsed["name"]
    if not name or not parsed["core"] or parsed["core"].split()[0] in _NOT_NAMES:
        return False
    before = str(o.get("name") or o.get("said") or "")
    pending = (P.pending / f"{o.get('file', '')}.jpg").exists()
    if o.get("saved") and _files(o["saved"])[0].exists():
        if o["saved"].partition("/")[0] != slug(name):  # you corrected it after she saved it: move that look
            o["saved"] = _rename_file(o["saved"], name) or o["saved"]
    elif pending:
        if not eyes._save_thing(name, o["file"]):
            return False
        folder = P.things / slug(name)
        newest = max(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, default=None)
        if newest is not None:
            meta = json.loads(newest.read_text(encoding="utf-8"))
            meta.update(outline=o.get("sig") or [], outline_poly=o.get("unit") or [], at=o.get("center") or [],
                        poly_abs=o.get("poly") or [], box_abs=o.get("box") or [])  # the whole outline you agreed to
            newest.write_text(json.dumps(meta), encoding="utf-8")
            o["saved"] = f"{folder.name}/{newest.stem}"
            remember_save(name, o["saved"], "")
    else:
        return False
    o.update(name=name, said=name, pct=100, shape=100, look=100, until=time.time() + 8.0, ask=False)
    _write_outline(o)
    _reload()
    count = len(list((P.things / slug(name)).glob("*.jpg")))
    fixed = f", not {_a(before)}. Sorry" if before and slug(before) != slug(name) else ""
    same = before and slug(before) == slug(name)
    _say(assistant, (f"Yes, {_a(name)}. I'll remember it" if same else f"Got it: {_a(name)}{fixed}. I saved its outline, how it looks and where it is")
         + (f", {count} looks now." if count > 1 else ". Point at it again from another side and I'll get surer."))
    return True


def _naming(assistant, t: str) -> bool:
    from silva.vision import eyes

    now = time.time()
    o = _outline()
    o_age = now - float(o.get("t", 0)) if o.get("file") else 1e9
    held_age = now - float(_LAST.get("t", 0)) if _LAST.get("file") else 1e9
    pointed_last = o_age < held_age or (bool(o.get("saved")) and o.get("saved") == _LAST.get("file"))
    if _CONFIRM.match(t):  # "that is correct": keep this look under the name she said
        if pointed_last and o_age < 120 and (o.get("name") or o.get("said")):
            return _name_pointed(assistant, o, str(o.get("name") or o.get("said")))
        if held_age < 180 and _LAST.get("name"):
            r = eyes.send_command("save_thing", timeout=8.0, name=_LAST["name"]) if eyes.running() else None
            if r and r.get("ok"):
                remember_save(_LAST["name"], str(r.get("file") or ""), str(r.get("where") or ""))
            _say(assistant, f"Good, it's {_a(_LAST['name'])}." + (f" {r.get('samples')} pictures of it now." if r and r.get("ok") else ""))
            return True
        return False
    what, mode = _said_name(t)
    if not what:
        return False
    if mode == "pointing" or (not mode and pointed_last and o_age < 90):
        if not eyes.running():
            _say(assistant, "My eyes are off. Say turn on your eyes, then point at it and tell me again.")
            return True
        if mode == "pointing" and o_age > 25:  # outline what you're pointing at right now, then name it
            r = eyes.send_command("outline_now", timeout=8.0)
            if not r or not r.get("ok"):
                _say(assistant, (r or {}).get("message") or "Point at it with one finger and tell me again.")
                return True
            o = _outline()
        return _name_pointed(assistant, o, what)
    if mode == "holding" or (not mode and held_age < 180):
        parsed = _clean(what)
        old = str(_LAST.get("name") or "")
        if held_age < 180 and old and parsed["name"]:
            old_kind = _clean(old)["kind"] or _clean(old)["core"]
            if slug(old) == slug(parsed["name"]):
                return _naming(assistant, "that's correct")
            if (parsed["kind"] and parsed["kind"] == old_kind) or old_kind in parsed["name"] or parsed["core"] in old:
                if rename_last(parsed["name"]):  # "golf ball" -> "orange golf ball": the same thing, better named
                    fixed = parsed.get("fixed")
                    _say(assistant, f"Fixed: it's {_a(parsed['name'])}, not just {_a(old)}." if old_kind in parsed["name"]
                         else f"Fixed: it's {_a(parsed['name'])}, not {_a(old)}." + (f" I heard \"{fixed[0]}\"." if fixed else ""))
                    return True
        if mode == "holding":
            return eyes._name_held(assistant, f"i'm holding {what}")
    return False  # "no, it's my lucky ball": the renaming below takes care of it


_DESCRIBE = re.compile(_LEAD + r"(?:(?:can|could|will) you |please |now )?(?:zoom (?:in )?(?:on|into|onto) (?:this|that|it|what i'?m holding|the thing in my hand)"
                       r"(?: object| thing| one)?(?:,? and| then)? )?(?:(?:tell|describe)(?: to)? me what (?:you think )?(?:this|that|it) (?:is|might be)|"
                       r"describe (?:this|that|it|what i'?m holding)(?: (?:object|thing))?(?: to me)?(?: and tell me what (?:you think )?it is)?|"
                       r"what do you think (?:this|that|it) is)(?: please)?[.?!]?$")
_ZOOM_DESCRIBE = re.compile(_LEAD + r"(?:(?:can|could|will) you |please |now )?zoom (?:in )?(?:on|into|onto) (?:this|that|it|what i'?m holding)"
                            r"(?: object| thing)?(?: please)?$")
_GROW = re.compile(_LEAD + r"(?:that'?s |it'?s |you'?ve got |you got |you only (?:got|have) )?(?:only |just )?(?:part|half|a bit|some|a piece) of it|"
                   + _LEAD + r"(?:get|grab|outline|map|trace|take|do) (?:the )?(?:whole|entire|full|all of the|all of)(?: thing| object| piece| of it| microphone| mic)?(?: please)?$|"
                   + _LEAD + r"(?:make|grow) (?:the |your )?outline bigger$|" + _LEAD + r"(?:it'?s|that'?s) (?:bigger|larger) than that$")
_SHRINK = re.compile(_LEAD + r"(?:that'?s |it'?s )?too (?:much|big|wide)|" + _LEAD + r"(?:make|shrink) (?:the |your )?outline smaller$|"
                     + _LEAD + r"(?:just|only) the (?:thing|object) (?:not|without) (?:the )?(?:background|chair|wall|me)$")


_NOT_A_NAME = re.compile(r"^(?:what|how|who|when|where|why|which|can|could|would|will|do|does|did|is|are|turn|open|close|play|"
                         r"tell|show|set|go|stop|start|zoom|make|put|take|give|look|search|find|say|thank|thanks|yes|yeah|no|nope|"
                         r"never ?mind|forget|cancel|hi|hello|hey|good|nice|cool|wait|hold)\b")


def _any_name(t: str) -> bool:
    """After "what is it? tell me and I'll remember it", a short answer like "my fifine mic" counts as its name,
    even if it isn't a word she knows (but not a question or a command)."""
    return bool(_ASK.get("any")) and len(t.split()) <= 5 and not _NOT_A_NAME.match(t)


def _describe(assistant, zoom_only: bool = False, t: str = "") -> bool:
    """"Zoom in on this object and describe to me what you think it is": the mirror zooms onto what you're holding,
    she says what she thinks (what she's been taught, her bigger brain, the picture model), and asks you to tell
    her if she's wrong or doesn't know. Your answer is saved to her memory."""
    from silva.vision import eyes

    if not eyes.running():
        if not re.search(r"\b(?:zoom|holding|object)\b", t):
            return False  # "what do you think this is" may be about something else when her eyes are off
        _say(assistant, "My eyes are off. Say open the mirror, hold it up, and ask me again.")
        return True
    if not eyes.hud_running("glass") and not eyes.hud_running("visual"):
        eyes._show_one("glass")
    r = eyes.send_command("grab_held", timeout=8.0, zoom=12)
    if not r or not r.get("ok"):
        _say(assistant, (r or {}).get("message") or "I can't see anything in your hand. Hold it up a bit closer to the camera.")
        return True
    if zoom_only:
        _say(assistant, "Zoomed in on it. Ask me what it is if you want my guess.")
        return True
    _say(assistant, "Let me have a close look.")

    def work() -> None:
        file = r["file"]
        state = eyes.read_state() or {}
        taught = next((g for g in state.get("hand_guess") or [] if g.get("taught")), None)
        clip = [n for n, p in r.get("clip") or [] if p >= 20]
        model = _ask_picture_model(P.pending / f"{file}.jpg")
        if not eyes._picture_model():
            eyes._get_picture_model()  # the moondream model you okayed: fetched once through Ollama, for next time
        if taught and taught["pct"] >= 75:
            _LAST.update(name=taught["taught"], t=time.time())
            _ASK.update(file=file, until=time.time() + 120, any=True)
            _say(assistant, f"That's your {taught['taught']}, {taught['pct']}% sure. If I'm wrong, just tell me what it is.")
            return
        ideas = []
        for n in ([model] if model else []) + clip:
            if n and all(n not in x and x not in n for x in ideas):
                ideas.append(n)
        _ASK.update(file=file, until=time.time() + 180, any=True)
        if not ideas:
            _say(assistant, "I don't know what that is. What is it? Tell me and I'll remember it.")
        elif len(ideas) == 1:
            _say(assistant, f"I think it's {_a(ideas[0])}, but I'm not sure. What is it? Tell me and I'll save it to my memory.")
        else:
            _say(assistant, f"I think it's {_a(ideas[0])}, or maybe {_a(ideas[1])}. Which is it, or what is it really? "
                 "Tell me and I'll save it to my memory.")
        log_info(f"Describe: picture model={model!r}, clip={r.get('clip')}, taught={taught}")

    threading.Thread(target=work, name="silva-describe", daemon=True).start()
    return True


def _outline_commands(assistant, t: str) -> bool:
    from silva.vision import eyes

    if _DESCRIBE.match(t):
        return _describe(assistant, t=t)
    if _ZOOM_DESCRIBE.match(t):
        return _describe(assistant, zoom_only=True, t=t)
    o = _outline()
    recent = bool(o.get("file")) and time.time() - float(o.get("t", 0)) < 120
    if recent and (_GROW.match(t) or _SHRINK.match(t)) and eyes.running():
        grow = bool(_GROW.match(t))
        r = eyes.send_command("outline_grow", timeout=8.0, factor=1.9 if grow else 0.6)
        if r and r.get("ok"):
            _say(assistant, ("I looked wider and joined it up. " if grow else "I pulled the outline in. ")
                 + "Is that the whole thing now? If it is, tell me its name and I'll remember the whole outline.")
        else:
            _say(assistant, (r or {}).get("message") or "I couldn't redo the outline. Point at it again.")
        return True
    pointing = False
    if _WHATS_THAT.match(t) and not (_outline_mode() or recent):
        state = eyes.read_state() if eyes.running() else None
        pointing = "pointing at" in t or any(h.get("gesture") == "pointing" for h in (state or {}).get("hands") or [])
    if _WHATS_THAT.match(t) and (_outline_mode() or recent or pointing):
        r = eyes.send_command("outline_now", timeout=8.0) if eyes.running() else None
        if r and r.get("ok"):
            _say_outline(assistant, r)
        elif recent:
            _say_outline(assistant, o)
        else:
            _say(assistant, (r or {}).get("message") or "My eyes are off. Say turn on your eyes, then point at it.")
        return True
    far = bool(_NOT_HAND.match(t))
    m = _MOVE_HERE.match(t) or far
    if m and eyes.running():
        r = eyes.send_command("outline_now", timeout=8.0, push=far)
        if r and r.get("ok"):
            o2 = _outline()
            o2["ask"] = True
            _write_outline(o2)
            moved = "Sorry, I'll leave your hand out of it. Outlined further along your finger." if far else "Moved it."
            _say(assistant, f"{moved} Is that your {r['name']}? I'm {r['pct']}% sure." if r.get("name") else f"{moved} What is it?")
        else:
            _say(assistant, (r or {}).get("message") or "Point at the spot with one finger, then say move it here.")
        return True
    if _naming(assistant, t):
        return True
    m = _SHOW_SHAPE.match(t)
    if m:
        want = (m.group("what") or m.group("what2") or m.group("what3") or "").strip()
        target = P.things / slug(want)
        metas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(target.glob("*.json"))] if target.exists() else []
        shapes = [mt for mt in metas if mt.get("outline_poly")]
        if not shapes:
            if metas or _outline_mode():
                _say(assistant, f"I know {_a(want)} by how it looks, but I haven't outlined it yet. Point at it in outline mode.")
                return True
            return False
        unit = shapes[-1]["outline_poly"]
        poly = [[round(0.5 + 0.17 * x, 4), round(0.5 + 0.17 * y, 4)] for x, y in unit]
        _write_outline({"t": time.time(), "poly": poly, "center": [0.5, 0.5], "name": shapes[-1].get("name") or want, "pct": 100,
                        "kind": "memory", "samples": len(shapes), "until": time.time() + 6.0})
        if not eyes.hud_running("glass") and not eyes.hud_running("visual"):
            eyes.show_hud("glass")
        _say(assistant, f"Here's the shape I remember for {_a(want)}, from {len(shapes)} outline{'s' if len(shapes) != 1 else ''}. "
             "When you point at something, I compare its outline with this one, and how it looks, to get the percentage.")
        return True
    return False


# ------------------------------------------------------------------ the main entry, called from eyes.handle
def handle(assistant, t: str) -> bool:
    """t is already lower-case and tidy. True when handled."""
    try:
        if _lookup_answer(assistant, t):
            return True
        if _outline_commands(assistant, t):
            return True
        now = time.time()
        recent_save = bool(_LAST.get("file")) and now - float(_LAST.get("t", 0)) < 180
        from silva.vision import eyes

        guess = eyes._TRAIN.get("guess") or {}
        recent_guess = bool(guess.get("file")) and now < float(guess.get("until", 0)) + 90
        # 1) "no, I said an orange golf ball": rename what she saved (or answer her guess)
        m = _RENAME.match(t)
        what = next((g for g in (m.groupdict().values() if m else []) if g), "") if m else ""
        if not what and (recent_save or recent_guess) and not _NO_IT.match(t):
            m2 = _SAID_PREFIX.match(t)
            what = m2.group("what") if m2 else ""
        if what and (recent_save or recent_guess):
            parsed = _clean(what)
            core = parsed["core"]
            if parsed["name"] and core and core.split()[0] not in _NOT_NAMES and len(parsed["name"].split()) <= 7:
                old = _LAST.get("name", "")
                fixed = parsed.get("fixed")
                if recent_save and rename_last(parsed["name"]):
                    _say(assistant, f"Sorry about that. Fixed: it's {_a(parsed['name'])}, not {_a(old)}."
                         + (f" I heard \"{fixed[0]}\", so I went with {fixed[1]}." if fixed else "")
                         + " Say look it up if you want me to check a picture of it.")
                    return True
                if recent_guess:
                    eyes._TRAIN.pop("guess", None)
                    _save_pending(assistant, guess["file"], parsed)
                    return True
        # 2) a plain "no, that's not it": take it back and ask
        fresh = (recent_save and now - float(_LAST.get("t", 0)) < 90) or recent_guess
        if fresh and _NO_IT.match(t):
            if recent_save:
                name = _LAST.get("name", "it")
                keep = take_back()
                _ASK.update(file=keep, until=now + 120)
                _say(assistant, f"Okay, I took back {_a(name)}. What is it then? Or say look it up and I'll search for it.")
            else:
                eyes._TRAIN.pop("guess", None)
                _ASK.update(file=guess["file"], until=now + 120)
                _say(assistant, "Okay, not that. What is it? Or say look it up.")
            return True
        # 3) she asked "what is it then?": this line is the answer
        if _ASK.get("file") and now < float(_ASK.get("until", 0)):
            if _LOOK_UP.match(t) or _LOOK_UP_NAME.match(t):
                pass  # handled below
            else:
                a = _REPLY.match(t)
                if a and len(a.group("what").split()) <= 6:
                    parsed = _clean(a.group("what"))
                    if parsed["core"] and parsed["core"].split()[0] not in _NOT_NAMES and (parsed["known"] or t.startswith(("it", "that", "this")) or _any_name(t)):
                        file = _ASK.pop("file")
                        _ASK.clear()
                        _save_pending(assistant, file, parsed)
                        return True
        # 4) which hand is which
        if _fix_hands(assistant, t):
            return True
        # 5) look it up (only because you asked)
        name = ""
        if _LOOK_UP.match(t):
            name = ""
        else:
            m = _LOOK_UP_NAME.match(t)
            if not m:
                return False
            name = m.group("what")
            from silva.knowledge import items

            in_view = eyes.running() and bool(((eyes.read_state() or {}).get("hands")))
            if not (in_view or recent_save or _ASK.get("file")) or not items.parse(name)["known"]:
                return False  # "look up the weather": not about a thing you're showing her
        _say(assistant, "Looking it up online, one moment." if not name else f"Looking up {name} online, one moment.")
        threading.Thread(target=_look_up, args=(assistant, name), name="silva-look-up", daemon=True).start()
        return True
    except Exception as exc:
        log_info(f"Teaching: {exc}")
        return False
