"""Spoken ask to step into a local co-op world."""

from __future__ import annotations

import re

_REFRESH_RE = re.compile(
    r"\brejoin\b|\b(?:refresh|reload)\b.{0,32}\b(?:your\s+)?(?:character|player|yourself)\b",
    re.I,
)

_JOIN_RE = re.compile(
    r"\bjoin\b.{0,32}\b(?:world|game|factorio|co-?op|multiplayer)\b"
    r"|\bhop in\b.{0,24}\b(?:world|game|factorio)\b"
    r"|\bplay factorio with me\b"
    r"|\bhelp me (?:in|on|with) factorio\b",
    re.I,
)


def is_refresh_phrase(text: str) -> bool:
    return bool(_REFRESH_RE.search(" ".join(str(text or "").split())))


_QUIT_RE = re.compile(
    r"\b(?:quit|leave|close|exit)\b.{0,16}\b(?:the\s+)?world\b",
    re.I,
)


def is_quit_world_phrase(text: str) -> bool:
    return bool(_QUIT_RE.search(" ".join(str(text or "").split())))


def is_coop_join_phrase(text: str) -> bool:
    return bool(_JOIN_RE.search(" ".join(str(text or "").split())))


_TASK_ASK_RE = re.compile(
    r"\b(?:task|tasks)\b.{0,40}\b(?:you|your|on|doing|current|recent)\b"
    r"|\b(?:you|your|current|recent)\b.{0,40}\b(?:task|tasks)\b",
    re.I,
)
_TASK_REFRESH_RE = re.compile(
    r"\b(?:refresh|restart|redo|repeat)\b.{0,24}\b(?:the\s+|your\s+|that\s+|a\s+|my\s+)?(?:task|tasks)\b",
    re.I,
)
# "Test" is its own word: a math test, or testing her. It only stands in for the
# game task when the line is also about the game.
_OTHER_TEST_RE = re.compile(
    r"\b(?:math|quiz|exam|homework|school|grade|spelling)\b"
    r"|\btest me\b"
    r"|\btesting (?:you|me|her|silva)\b"
    r"|\b(?:i'm|i am|im) testing\b",
    re.I,
)
_GAME_TEST_RE = re.compile(
    r"\b(?:test|tests)\b.{0,40}\b(?:game|factorio|world)\b"
    r"|\b(?:game|factorio|world)\b.{0,40}\b(?:test|tests)\b",
    re.I,
)
_TASK_SAY = {
    "arm": "getting a weapon and ammo",
    "smelt": "smelting",
    "mine": "gathering",
    "craft": "crafting",
    "research": "research",
    "trees": "clearing trees",
    "power": "setting up power",
    "build": "building",
    "follow": "following you",
    "supply": "gathering the main resources",
    "basics": "crafting the basics",
    "low": "restocking what you're low on",
    "suit": "making armor",
    "stock": "stocking the buffer chests",
    "defend": "holding the checkpoint",
    "outpost": "checking the outposts",
    "expand": "expanding to a new patch",
    "space": "working toward the rocket",
    "gather": "maxing out the gathering spot",
    "auto": "running the base",
    "standdown": "holding position",
}


def is_watch_me_phrase(text: str) -> bool:
    """Watch what he does. 'Watch me' often comes through as 'watch him' or 'what him'."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\bwhat (?:are|were) you doing\b", line):
        return False
    return bool(
        re.search(
            r"\bwatch (?:me|him|them)\b|\bwatch how i\b|\bwhat him doing\b|\bwatch me do",
            line,
        )
    )


def is_game_doing_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if is_watch_me_phrase(line):
        return False
    if re.search(r"\b(?:let me know|tell me when)\b", line):
        return False
    about_game = bool(re.search(r"\b(?:game|factorio|world|in it)\b", line))
    doing = bool(re.search(r"\b(?:doing|working on|going to do|what you doing)\b", line))
    if about_game and doing:
        return True
    if re.search(r"\bwhat (?:are|were) you doing\b", line) and about_game:
        return True
    if re.search(r"\b(?:currently working on|working on right now)\b", line):
        try:
            from silva.games.factorio_coop import _factorio_open

            if _factorio_open():
                return True
        except Exception:
            return False
    return False


def is_doing_now_phrase(text: str) -> bool:
    """What she is actually doing, in the game or otherwise, when he asks."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\bhow are you doing\b", line):
        return False
    return bool(re.search(r"\bwhat (?:are|were) you doing\b", line))


def _other_kind_of_test(line: str) -> bool:
    return bool(_OTHER_TEST_RE.search(line))


def _game_test_ask(line: str) -> bool:
    if _other_kind_of_test(line) or not _GAME_TEST_RE.search(line):
        return False
    return bool(re.search(r"\b(?:you|your|on|doing|current|recent|what)\b", line))


def is_task_ask_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if re.search(r"\b(?:refresh|restart|redo|repeat)\b", line) and _TASK_REFRESH_RE.search(line):
        return False
    if _TASK_ASK_RE.search(line):
        return True
    return _game_test_ask(line)


def is_task_refresh_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if _TASK_REFRESH_RE.search(line):
        return True
    return bool(
        re.search(r"\b(?:refresh|restart|redo|repeat)\b", line)
        and _GAME_TEST_RE.search(line)
    )


def _task_file_lines() -> tuple[str, str, str]:
    from silva.games.factorio_coop import _status_file

    folder = _status_file().parent
    words = ""
    kind = ""
    item = ""
    try:
        raw = (folder / "silva_task.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        raw = []
    if raw:
        words = raw[0].strip()
    if len(raw) > 1 and "|" in raw[1]:
        kind, item = raw[1].split("|", 1)
        kind = kind.strip()
        item = item.strip()
    return words, kind, item


def _task_label(words: str, kind: str, item: str) -> str:
    label = _TASK_SAY.get(kind, "")
    if label and item:
        return f"{label} ({item})"
    if label:
        return label
    return words


_IDLE_STATUS = {"", "waiting to join", "joining", "with you", "left the world"}

_WORK_SAY = {
    "clearing the woods": "I'm clearing the trees, rocks, and boulders off the starter iron, copper, coal, and stone.",
    "cleared a tree": "I'm clearing the trees off the starter resources.",
    "cleared a rock": "I'm clearing the rocks and boulders off the starter resources.",
    "woods are clear": "The starter resources are clear. Next I make the pistol and the ammo.",
    "storing the wood": "I'm storing the wood from the trees I cleared. After that I get armed, then I set up the basic automation.",
    "using the chest by the coal": "I'm using the chest I already placed by the coal. That chest is just for the start, until the belts are running.",
    "the starter chest is done, belts carry it from here": "The starter chest is done. From here the belts carry it, so I don't need another chest.",
    "adding it to the chest by the coal": "I picked up what was in the other chest and I'm adding it to the one by the coal.",
    "picking up the other chest": "I'm picking up what I put in the other chest so it can go into the one by the coal.",
    "building a box for the wood": "I'm building a chest for the wood I cleared off the resources.",
    "placing a chest for the wood": "I'm placing a chest off the ore so the wood is out of the way.",
    "placing another chest for the wood": "That chest is full, so I'm placing another one and I'll fill that next.",
    "taking wood back to make a chest": "I took wood back out of the chest so I can make another one, then I'll put the extra wood back.",
    "the coal chest is full": "The chest by the coal is full. I'll make another and keep clearing until the resources are clear.",
    "the wood chest is full": "That wood chest is full. I'll make another one and keep filling chests until the resources are clear.",
    "putting the extra wood in the burner": "I'm putting the extra stack of wood into the burners and furnaces.",
    "moving again": "I was stuck in place. I'm moving again.",
    "trying again": "I was stuck. I'm trying that again.",
    "trying another way": "That step would not go, so I'm trying another way.",
    "trying another spot": "That spot is blocked. I'm trying another one.",
    "moving around you": "You're on that tile, so I'm moving around you.",
    "taking what I need from the line": "I'm taking what I need off the furnaces, chests, and belts.",
    "no threats nearby": "I don't see any threats around us on the map.",
    "threats nearby": "I can see threats around us on the map.",
    "making the pistol": "The woods are handled. I'm making the pistol, and I'm gathering what it takes first.",
    "using the furnace already there": "I'll use the furnace already there. I won't place a different one.",
    "these furnaces are for iron-ore": "These furnaces are for iron ore. I'll keep iron in those.",
    "these furnaces are for copper-ore": "These furnaces are for copper ore. I'll keep copper in those.",
    "these furnaces are for coal": "These furnaces are for coal.",
    "these furnaces are for stone": "These furnaces are for stone.",
    "these furnaces are for uranium-ore": "These furnaces are for uranium ore.",
    "you can move": "I picked that up. You can move.",
    "holding the pistol": "I have the pistol. I'm working on the ammo next.",
    "equipping the pistol": "I'm putting the pistol in my hand and the ammo in the slot.",
    "equipping the vehicle": "I'm loading the ammo into the vehicle as well.",
    "making the ammo": "I'm making the ammo and putting it in the weapon slot.",
    "keeping extra ammo": "The ammo slot is full. I'm keeping two extra stacks in my inventory.",
    "loading the ammo slot": "I'm loading the ammo into the weapon slot.",
    "arming": "I'm getting armed. That's the pistol and the ammo, after the starter resources are clear.",
    "staying on the coal line": "I'm armed. I'm setting up the coal line so the materials come out faster.",
    "placing a burner on the coal": "I'm placing a burner on the coal so the line can run.",
    "coal is on the belt": "Coal is on the belt. I'm keeping that line going.",
    "placing an extractor on the ore": "I'm placing extractors on the starter ores.",
    "automating from the extractor to the furnace": "I'm running the belt from the extractor into the furnace, then out the other side.",
    "running the belt to the chest": "After the furnace, the belt runs to a chest at the end.",
    "the plates go into the chest at the end of the belt": "Smelted plates ride the belt into the chest at the end.",
    "I'll bring them when the chest has enough": "I'll bring those when the chest at the end of the belt has enough.",
    "placing extractors the way the videos showed": "I'm placing the extractors and the lines on the starter ores.",
    "checking the line": "I'm checking the belt line and crafting what it still needs.",
    "grabbing what the line needs": "I'm gathering what the belt line needs before I place the next piece.",
    "placing the line": "I'm placing the belts, inserters, and chests for the basic automation.",
    "filling the chest": "I'm filling the chest so the plates are there to craft with.",
    "chest is stocked, getting armed": "The chest has plates. I'm using them to stay armed and keep crafting.",
    "saving some for crafting": "I'm taking a little off the belt and saving it so crafting is easier.",
    "using some to craft": "I'm using some of the saved material to craft the next piece, and leaving the rest on the belt.",
    "leaving what you placed": "I'm leaving the machines you placed. I only take from those if you ask or hand them to me.",
    "pollution is building": "Pollution is building on the starter ground, so I'm staying ready for the bugs.",
    "bugs near the build": "Bugs are near the build, so I'm dealing with them before I place anything there.",
    "moving this back to the middle": "I'm carrying a machine back to the middle of the starter ores.",
    "placing it back in the middle": "I'm setting that machine down in the middle, with the iron, copper, coal, and stone.",
    "heading to the undefended outpost": "Bugs are on a resource site and nothing is shooting back. I'm heading there.",
    "bringing you the short material": "You're short on that material, so I'm bringing you some from what I have.",
    "looking for a new patch": "That resource is running low, so I'm looking for a new patch to feed the belts.",
    "clearing the new patch": "I'm clearing trees and rocks off the new patch so the drills can sit on the ore.",
    "feeding the belt": "I'm connecting that ore into the belts so the line keeps moving.",
    "making more so the belt stays full": "That item is running low on the belt, so I'm making more of it.",
    "making the drills you asked for": "I'm making the burner mining drills and I'll bring them to you.",
    "grabbing materials for the extractors": "I'm grabbing the plates and gears so I can make the extractors.",
    "mapping the resource": "I'm looking at how this ore is laid out.",
    "scanning the patch again": "I'm scanning the patch again and keeping the layout that covers the most ore.",
    "making extractors for the patch": "I'm making the extractors for this patch.",
    "placing extractors on the patch": "I'm placing the extractors on the ore.",
    "filling the extractors": "I'm filling the extractors with fuel.",
    "running belts from the extractors": "I'm running the belts from the extractors to where the ore needs to go.",
    "the smelt line is already there": "The smelting line is already there, so I'm only feeding it. I won't add another one.",
    "building the smelt line": "The ore needs to be smelted and nothing is there yet, so I'm building the line.",
    "the gathering spot is maxed": "This spot is covered. The extractors are fueled and the belts are running.",
    "heading to the gathering spot": "I have the materials. I'm going to the spot you picked.",
    "uranium waits until processing is researched": "That spot is uranium. I'll leave it until uranium processing is researched.",
    "I do not see ore on this spot": "I don't see iron, copper, coal, or stone on the spot you picked.",
    "that patch is already covered": "That patch already has extractors covering the ore.",
    "thinking about this area": "I'm looking at this area before I decide where to put things down.",
    "ok I'll use this area from now on": "Ok. I'll use this area from now on.",
    "the coal store is off": "The dropoff area is the store now. I won't place another chest by the coal.",
    "emptying the old chest": "I'm taking what is in the old storage chest to the dropoff. The extractor chests stay.",
    "picking up the old chest": "That old storage chest is empty, so I'm picking it up.",
    "leaving the extractor chest": "That chest is part of the extractor line, so I'm leaving it.",
    "looking up the way to space": "I'm looking up what it takes to get to space, including the research.",
    "crafting by hand until automation is unlocked": "Automation is not unlocked yet, so I'm crafting what we need by hand and saving it up.",
    "the smelt chest is not there yet": "The chest after the furnace is not there yet, so the automation line waits.",
    "laying the automation line": "Automation is unlocked. I'm running the belt from the smelted chest into the assembler, then out to the chests.",
    "the automation line is in": "That automation line is in. I'll do the next one the same way.",
    "merging science onto the belt": "That science is unlocked, so I'm putting it on the research belt. Two sciences share each belt, one on each side.",
    "clearing the patch before the extractors": "Trees are still on that resource spot. I'm clearing them, and the belt path out, before I place the extractors.",
    "the patch is clear for the extractors": "The patch is clear. There is room for the extractors and the belts out to the main line.",
    "ok lets build it": "Ok. Let's build it. I'll pause my task and help, then go back to it.",
    "helping you build it": "I'm helping you build this.",
    "back to my task": "That's built. I'm going back to the task I paused.",
    "using the dropoff": "I'm putting this in the dropoff area you marked. I'm using the chests already there.",
    "making another chest for the dropoff": "The chests in that dropoff area are full. I'm making another one.",
    "placing another chest at the dropoff": "I'm placing the next chest in the dropoff area you marked, then I'll fill it.",
    "the dropoff area is full": "That dropoff area is full of chests. I'll keep using the ones there.",
    "making chests for the dropoff": "There is no chest in this area, so I'm making some.",
    "placing chests at the dropoff": "I'm placing the chests in the dropoff area.",
    "going around the chest": "A chest is in the way, so I'm taking the belt around it.",
    "going under the chest": "A chest is in the way, so I'm running the belt underneath it.",
    "stopping the circle": "I was walking in a circle in that spot. I stopped and I'm stepping out of it.",
}

_DETAIL_STATUS = {
    "moving this back to the middle": (
        "I meant a machine I placed away from the starter ores. "
        "I pick it up and set it down again in the middle, with the iron, copper, coal, and stone. "
        "I do not delete it."
    ),
    "placing it back in the middle": (
        "I picked up a machine that was sitting away from the starter patch. "
        "I'm putting it back in the middle, with the iron, copper, coal, and stone."
    ),
}


def describe_game_work(status: str) -> str:
    """What she is actually doing, even when no named task was saved."""
    line = " ".join(str(status or "").split())
    if line.lower() in _IDLE_STATUS:
        return ""
    said = _WORK_SAY.get(line)
    if said:
        return said
    if line.startswith("need ") and " for " in line:
        return f"I'm gathering what it takes before I craft. {line[0].upper()}{line[1:]}."
    return f"Right now, {line}."


def _latest_status() -> str:
    try:
        from silva.games.factorio_coop import _status_file

        text = _status_file().read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if not text:
        return ""
    return text.splitlines()[-1].strip()


_QUIET_STATUS = {
    "",
    "waiting to join",
    "joining",
    "with you",
    "left the world",
    "removed the old body",
    "kept what i was carrying",
    "could not step in",
    "waiting for you",
    "script is live",
}


def _recent_status_lines() -> list[str]:
    try:
        from silva.games.factorio_coop import _status_file

        folder = _status_file().parent
        recent = folder / "silva_recent.txt"
        text = ""
        if recent.is_file():
            text = recent.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            text = _status_file().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if line.lower() in _QUIET_STATUS or line in lines:
            continue
        lines.append(line)
    return lines[-4:]


_LAST_ACTIVE: list[dict] = []
_ALIAS_SKIP = {
    "using", "this", "that", "with", "from", "your", "have", "the", "and",
    "for", "into", "then", "keep", "more", "another", "right", "now", "she",
    "her", "was", "not", "you", "are", "what", "doing",
}


def _aliases_for(*chunks: str) -> tuple[str, ...]:
    found: list[str] = []
    for chunk in chunks:
        words = re.findall(r"[a-z0-9]+", str(chunk or "").lower())
        for size in (3, 2, 1):
            if len(words) < size:
                continue
            for index in range(len(words) - size + 1):
                piece = words[index : index + size]
                if any(word in _ALIAS_SKIP or len(word) < 4 for word in piece):
                    continue
                alias = " ".join(piece)
                if alias not in found:
                    found.append(alias)
    return tuple(found)


def _remember_active(items: list[dict]) -> list[dict]:
    global _LAST_ACTIVE
    _LAST_ACTIVE = items
    return items


def _game_active() -> list[dict]:
    items: list[dict] = []
    try:
        from silva.games.factorio_coop import _factorio_open

        if not _factorio_open():
            return []
    except Exception:
        return []
    for line in reversed(_recent_status_lines()):
        detail = describe_game_work(line)
        if not detail:
            continue
        items.append({
            "name": line,
            "aliases": _aliases_for(line, detail),
            "detail": f"In the game, {detail}",
        })
    words, kind, item = _task_file_lines()
    label = _task_label(words, kind, item)
    if label and kind not in {"", "stay"}:
        covered = any(label.lower() in str(row.get("detail") or "").lower() for row in items)
        if not covered:
            items.append({
                "name": label,
                "aliases": _aliases_for(label, kind, item),
                "detail": f"In the game, the job I'm on is {label}.",
            })
    return items


def _other_active(assistant=None) -> list[dict]:
    items: list[dict] = []
    try:
        from silva.planner.screen_refs import picture_count_sentence, watching

        if watching():
            items.append({
                "name": "screen watching",
                "aliases": ("screen watching", "the screen", "screen watch"),
                "detail": picture_count_sentence(),
            })
    except Exception:
        pass
    try:
        from silva.commands.news_monitor import news_refresh_in_flight

        if news_refresh_in_flight():
            items.append({
                "name": "the news briefing",
                "aliases": ("news briefing", "the news", "news"),
                "detail": "I'm putting the news briefing together right now.",
            })
    except Exception:
        pass
    try:
        from silva.conversation.conversation_speech import background_snapshot

        for row in background_snapshot():
            label = str(row.get("label") or "background work")
            if label == "your command":
                continue
            detail = str(row.get("detail") or "").strip()
            said = f"I still have {label} going."
            if detail:
                said = f"{said} {detail}"
            items.append({
                "name": label,
                "aliases": _aliases_for(label, detail),
                "detail": said,
            })
    except Exception:
        pass
    if assistant is not None and getattr(assistant, "_update_apply_in_progress", False):
        items.append({
            "name": "the update",
            "aliases": ("the update", "update"),
            "detail": "The update is still running. I'll tell you when it finishes.",
        })
    if assistant is not None and getattr(assistant, "_parallel_command_active", False):
        items.append({
            "name": "a command",
            "aliases": ("a command", "the command", "command"),
            "detail": "A command is still running while we talk.",
        })
    return items


def _collect_active(assistant=None) -> list[dict]:
    items = _game_active() + _other_active(assistant)
    seen: set[str] = set()
    unique: list[dict] = []
    for item in items:
        name = str(item.get("name") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        unique.append(item)
    return unique


def _speak_active(items: list[dict]) -> str:
    names = [str(item.get("name") or "").strip() for item in items if item.get("name")]
    if not names:
        return "I'm not in the middle of anything right now."
    if len(names) == 1:
        return f"Right now I'm on {names[0]}. Name it and I'll tell you more."
    if len(names) == 2:
        listed = f"{names[0]} and {names[1]}"
    else:
        listed = ", ".join(names[:-1]) + f", and {names[-1]}"
    return f"Right now these are active: {listed}. Name one and I'll tell you about it."


def doing_now_speech(assistant=None) -> str:
    """Every thing she is actually on, in the game and outside it."""
    speech = _speak_active(_remember_active(_collect_active(assistant)))
    try:
        from silva.games.factorio_coop import _crafting_speech, world_is_running

        if world_is_running():
            crafting = _crafting_speech()
            if crafting:
                speech = speech + " " + crafting
    except Exception:
        pass
    return speech


def _active_pool(assistant=None) -> list[dict]:
    live = _collect_active(assistant)
    names = {str(item.get("name") or "").lower() for item in live}
    kept = list(live)
    try:
        from silva.games.factorio_coop import _factorio_open

        factorio_open = _factorio_open()
    except Exception:
        factorio_open = False
    for item in _LAST_ACTIVE:
        name = str(item.get("name") or "").lower()
        if not name or name in names:
            continue
        if not factorio_open and str(item.get("detail") or "").lower().startswith("in the game,"):
            continue
        kept.append(item)
        names.add(name)
    return kept


def _match_active(text: str, assistant=None) -> dict | None:
    line = " ".join(str(text or "").lower().split())
    best = None
    best_len = 0
    for item in _active_pool(assistant):
        for alias in item.get("aliases") or ():
            if len(alias) < best_len:
                continue
            if re.search(rf"\b{re.escape(alias)}\b", line):
                best = item
                best_len = len(alias)
    return best


def is_active_detail_phrase(text: str) -> bool:
    """He wants more about the things she just said are active, or he named one."""
    line = " ".join(str(text or "").lower().split())
    if not line or is_doing_now_phrase(line) or is_dropoff_phrase(line):
        return False
    try:
        from silva.commands.update_phrases import is_update_speech

        if is_update_speech(line):
            return False
    except Exception:
        pass
    try:
        from silva.games.factorio_coop import parse_task

        if parse_task(line):
            return False
    except Exception:
        pass
    asks_more = bool(re.search(r"\b(?:tell me more|know more|more about|what are those|those things)\b", line))
    matched = _match_active(line)
    if asks_more and (matched or re.search(r"\b(?:doing|active|those|them)\b", line)):
        return True
    if not matched:
        return False
    if re.search(r"\b(?:tell|about|explain|more|what|describe|mean)\b", line):
        return True
    return len(line.split()) <= 6


def active_detail_speech(text: str, assistant=None) -> str:
    line = " ".join(str(text or "").lower().split())
    pool = _active_pool(assistant)
    if not pool:
        return "I'm not in the middle of anything right now."
    named = _match_active(line, assistant)
    broad = bool(re.search(r"\b(?:those|them|all of them|those things)\b", line)) and not named
    if named and not broad:
        return str(named.get("detail") or named.get("name") or "")
    parts = [str(item.get("detail") or item.get("name") or "").strip() for item in pool]
    parts = [part for part in parts if part]
    if not parts:
        return "Name one of the things I have going and I'll tell you about that one."
    return " ".join(parts)


def current_task_speech() -> str:
    words, kind, item = _task_file_lines()
    label = _task_label(words, kind, item)
    if label and kind not in {"", "stay"}:
        return f"I'm on {label}."
    work = describe_game_work(_latest_status())
    if work:
        return work
    if label:
        return f"I'm on {label}."
    return "I'm not on a task right now."


def refresh_task_speech() -> str:
    from silva.games.factorio_coop import tell_game, world_is_running

    words, kind, item = _task_file_lines()
    label = _task_label(words, kind, item)
    if not words:
        return "I'm not on a task to refresh."
    if not world_is_running():
        return "The world is closed, so I can't refresh that task yet."
    if not tell_game(words):
        return "I know the task, but I could not pass it back in."
    return f"I'll start {label} again."


_pending_give: dict[str, str] | None = None

_GIVE_ITEMS = (
    ("iron plate", "iron-plate", "iron plates"),
    ("iron plates", "iron-plate", "iron plates"),
    ("copper plate", "copper-plate", "copper plates"),
    ("copper plates", "copper-plate", "copper plates"),
    ("iron ore", "iron-ore", "iron ore"),
    ("copper ore", "copper-ore", "copper ore"),
    ("stone", "stone", "stone"),
    ("cold", "coal", "coal"),
    ("coal", "coal", "coal"),
    ("wood", "wood", "wood"),
    ("iron", "iron-ore", "iron"),
    ("copper", "copper-ore", "copper"),
)

_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "a stack": 50,
    "one stack": 50,
}


def _give_item(line: str) -> tuple[str, str] | None:
    if re.search(r"\b(?:burner|burning)\s+mining\s+drills?\b", line) or re.search(
        r"\bmining\s+drills?\b", line
    ) or re.search(r"\b(?:burner|burning)\s+drills?\b", line) or re.search(r"\bdrills\b", line):
        return "burner-mining-drill", "burner mining drills"
    if re.search(r"\bgirls\b", line) and re.search(r"\b(?:drill|drills|\d+)\b", line):
        return "burner-mining-drill", "burner mining drills"
    for needle, item, spoken in _GIVE_ITEMS:
        if re.search(rf"\b{re.escape(needle)}\b", line):
            return item, spoken
    return None


def is_give_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\b(?:give|hand|bring)\b", line):
        return False
    if re.search(r"\b(?:details|video|song|songs)\b", line):
        return False
    return _give_item(line) is not None


def _amount_in(line: str) -> int | None:
    match = re.search(r"\b(\d+)\b", line)
    if match:
        return int(match.group(1))
    for word, count in _NUMBER_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", line):
            return count
    return None


def is_amount_reply(text: str) -> bool:
    if not _pending_give:
        return False
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:what are you|video|task|clear|doing|continue)\b", line):
        return False
    if re.fullmatch(r"\d+", line):
        return True
    amount = _amount_in(line)
    if amount is None:
        return False
    return len(line.split()) <= 4


def is_already_took_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    return bool(
        re.search(
            r"\b(?:already took it|took it from you|took it out of your inventory|i took it)\b",
            line,
        )
    )


def is_keep_clearing_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if "resource" not in line:
        return False
    return bool(re.search(r"\b(?:clear|clearing|trees|stuff|playing)\b", line)) and bool(
        re.search(r"\b(?:keep|continue|around)\b", line)
    )


def is_continue_task_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if re.search(r"\bcontinue\b.{0,48}\b(?:task|tasks|this|current)\b", line):
        return True
    if re.search(r"\bcontinue your current\b", line):
        return True
    return bool(re.search(r"\bcontinue\b", line) and _GAME_TEST_RE.search(line))


def is_done_notice_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if not re.search(r"\b(?:let me know|tell me|ping me)\b.{0,32}\bwhen\b", line):
        return False
    if re.search(r"\b(?:done|finished|armed|complete|task|tasks)\b", line):
        return True
    return bool(_GAME_TEST_RE.search(line))


def _notice_path():
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "factorio_done_notice.txt"


def arm_done_notice() -> None:
    path = _notice_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("wait", encoding="utf-8")


def take_done_notice() -> str:
    path = _notice_path()
    if not path.is_file():
        return ""
    status = _latest_status().lower()
    if "auto task is done" not in status:
        return ""
    try:
        path.unlink()
    except OSError:
        pass
    return "I'm done with that auto task. I'm armed, and the basic automation is in. You can give me a new one."


def is_needed_task_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if re.search(
        r"\b(?:start a new task|new task|task you think|what we need|one you think we need)\b",
        line,
    ):
        return True
    return bool(re.search(r"\b(?:start a new test|new test)\b", line) and _GAME_TEST_RE.search(line))


def needed_task() -> tuple[str, str]:
    status = _latest_status().lower()
    if any(word in status for word in ("coal", "extractor", "belt", "line", "inserter")):
        return (
            "continue this task",
            "The basic automation is what we need. I'll keep that line going.",
        )
    if any(word in status for word in ("pistol", "ammo", "arming", "magazine")):
        return "get a weapon", "We need the pistol and ammo. I'll work on that."
    if status and not any(word in status for word in ("clear", "tree", "wood", "rock", "woods")):
        return "get a weapon", "We need a weapon next so we can handle the bugs. I'll get the pistol and ammo."
    return (
        "clear trees on resources",
        "We need the trees, rocks, and boulders off the starter resources. I'll clear those.",
    )


def is_threat_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\b(?:threat|threats|enemies|biters|bugs)\b", line):
        return False
    return bool(re.search(r"\b(?:around|map|see|seen|nearby|near us|near me)\b", line))


def is_equip_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    return bool(re.search(r"\bequip\b", line))


def is_do_weapon_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _other_kind_of_test(line):
        return False
    if re.search(r"\b(?:what are you|what're you|what is your|what you're)\b", line):
        return False
    if not re.search(r"\b(?:weapon|weapons|gun|pistol|ammo|ammunition)\b", line):
        return False
    return bool(
        re.search(
            r"\b(?:make|making|craft|crafting|finish|run|start|hurry|get|build|doing)\b",
            line,
        )
    )


def is_destroy_old_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\b(?:destroy|delete|tear down|get rid of|remove)\b", line):
        return False
    return bool(re.search(r"\b(?:old|unused|extra|don't need|do not need|dont need)\b", line))


def is_frozen_phrase(text: str) -> bool:
    """Any way of saying she is stuck in the game. A normal question stays out."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:how are you|how's your day|what should we talk|what's on your mind)\b", line):
        return False
    if re.search(r"\b(?:on top of me|off me)\b", line):
        return False
    if re.search(r"\b(?:unstick|unfreeze|un-freeze)\b", line):
        return True
    about_her = bool(
        re.search(r"\b(?:you|your|yourself|she|her|silva|again|game|there)\b", line)
    )
    if about_her and re.search(r"\b(?:stuck|froze|frozen|freeze|freezing|stalled|locked up|hung up)\b", line):
        return True
    if re.search(r"\b(?:not moving|aren't moving|arent moving|standing still)\b", line):
        return True
    return bool(re.search(r"\bwhy are you not moving\b", line))


def is_how_method_phrase(text: str) -> bool:
    """How she is doing the current game step. A plain 'how are you' stays chat."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\bhow are you\b", line) and not re.search(r"\b(?:that|this|it)\b", line):
        return False
    try:
        from silva.games.factorio_coop import parse_task

        if parse_task(text):
            return False
    except Exception:
        pass
    return bool(
        re.search(
            r"\b(?:doing|getting|making|digging|crafting)\b.{0,24}\b(?:that|this|it)\b",
            line,
        )
    )


def is_meaning_detail_phrase(text: str) -> bool:
    """He wants the game step explained. A weather or lookup question stays out."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:weather|lookup|lookups|health|sleep)\b", line):
        return False
    if re.search(r"\bwhat do you mean\b", line):
        return True
    return bool(re.search(r"\bin detail\b", line) and re.search(r"\b(?:mean|that|this|it)\b", line))


def detail_game_speech() -> str:
    """A plain explanation of the step she just reported."""
    status = _latest_status()
    if not status or status.lower() in _IDLE_STATUS:
        return ""
    detail = _DETAIL_STATUS.get(status)
    if detail:
        return detail
    work = describe_game_work(status)
    if not work:
        return ""
    return f"{work} That is the step I am on in the game right now."


def is_repeat_asked_phrase(text: str) -> bool:
    """He already named the job. 'Future' is the mishear of feature."""
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:feature|future) is right\b", line) and re.search(r"\basked\b", line):
        return True
    return bool(re.search(r"\b(?:just|already) asked\b", line) and re.search(r"\b(?:add|of you)\b", line))


_last_game_words = ""
_last_game_said = ""


def _remember_game(words: str, said: str) -> None:
    global _last_game_words, _last_game_said
    _last_game_words = str(words or "")
    _last_game_said = str(said or "")


def how_method_speech() -> str:
    status = _latest_status().lower()
    if "middle" in status:
        return (
            "I'm picking up a machine that sits away from the starter ores and setting it down again in the middle. "
            "I do not delete it."
        )
    if any(word in status for word in ("dig", "ore", "plate", "bring", "furnace", "smelt")):
        return (
            "I'm mining the ore and smelting it into plates. "
            "If plates are already in a furnace, a chest, or on a belt, I take those even when it isn't a full stack, then I bring them to you."
        )
    if any(word in status for word in ("ammo", "pistol", "magazine", "weapon")):
        return (
            "I'm crafting the magazines and putting them straight into the weapon's ammo slot until that stack is full. "
            "After that I keep two extra stacks in my inventory, and the slot refills from those while we fight."
        )
    if any(word in status for word in ("clear", "tree", "wood", "rock")):
        return "I'm mining the trees and rocks off the ore and storing the wood in the starter chest."
    work = describe_game_work(_latest_status())
    if work:
        return work
    return "I'm on the step in front of me. I'll keep going until that part is done."


def is_how_long_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\bhow long\b", line):
        return False
    return bool(re.search(r"\b(?:take|doing|task|game)\b", line)) or bool(
        re.search(r"\bto do this\b", line)
    )


def is_blocked_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:can't move|cannot move|cant move)\b", line):
        return True
    if re.search(r"\bon top of me\b", line):
        return True
    return bool(re.search(r"\bplace[d]?\b.{0,32}\b(?:on me|on top)\b", line))


def assigned_ore(text: str) -> str | None:
    """These furnaces are for this ore. None when he is not assigning them."""
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\b(?:these|this|those)\b", line) or not re.search(r"\bfor\b", line):
        return None
    if not re.search(r"\b(?:furnace|furnaces|ore|these are|this is)\b", line):
        return None
    if re.search(r"\buranium(?:\s+ore)?\b", line):
        return "uranium-ore"
    if re.search(r"\bcopper(?:\s+ore)?\b", line):
        return "copper-ore"
    if re.search(r"\biron(?:\s+ore)?\b", line):
        return "iron-ore"
    if re.search(r"\bcoal\b", line):
        return "coal"
    if re.search(r"\bstone\b", line):
        return "stone"
    if re.search(r"\b(?:this|that) (?:type of )?ore\b", line) or re.search(r"\bthis ore\b", line):
        return "nearest"
    return None


def is_use_furnace_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if "furnace" not in line:
        return False
    return bool(re.search(r"\b(?:already|why not|different one|don't place|do not place)\b", line))


_GAME_COMMANDS = (
    (("join my world", "join the game", "join"), "Join", "Join puts me in the open world beside you."),
    (("refresh your player", "refresh"), "Refresh", "Refresh reloads my player."),
    (("follow me",), "Follow me", "Follow me stays with you."),
    (("on your own", "don't follow"), "On your own", "On your own sends me back to my own work."),
    (("iron plates", "copper plates"), "Get plates", "Get iron plates or copper plates sends me to smelt them."),
    (("bunch of iron", "bunch of copper"), "Build a bunch of plates", "Build a bunch of plates sets up the belt line for that plate."),
    (("bring me", "give me"), "Bring me", "Bring me a number of something crafts it and puts it in your inventory."),
    (("max out", "gathering spot"), "Max out this spot", "Max out this spot covers the ore where you are standing."),
    (("dropoff", "drop off"), "Dropoff", "Use this area as your dropoff makes me scan where you are standing. If there is no chest, I make some and place them, and I store there from then on."),
    (("defend the outpost", "outpost"), "Defend the outpost", "Defend the outpost sends me to repair a resource site."),
    (("defend the base", "defend"), "Defend the base", "Defend the base holds the checkpoint and feeds the turrets."),
    (("expand", "new patch"), "Expand", "Expand finds a new resource patch."),
    (("stock the chests", "stock"), "Stock the chests", "Stock the chests fills the buffer chests."),
    (("go to space", "space"), "Go to space", "Go to space works the base toward the rocket."),
    (("run the base", "take over"), "Run the base", "Run the base lets me choose the next work."),
    (("unstick", "unfreeze"), "Unstick", "Unstick makes me walk again when I am stuck."),
    (("clear the trees", "clear trees"), "Clear the trees", "Clear the trees mines the trees and rocks off the ore."),
    (("wall",), "Wall the area", "Wall the area builds walls."),
    (("research",), "Research", "Research keeps a lab fed."),
    (("power",), "Check power", "Check power fills whatever boiler is empty."),
    (("equip",), "Equip", "Equip puts the pistol and the ammo on me."),
    (("furnaces are for", "these are for"), "Tag furnaces", "These furnaces are for iron, copper, coal, or stone tags the furnaces next to you."),
    (("watch", "video link", "frame by frame"), "Watch a video", "Paste a video link and say watch it frame by frame in Factorio, and I will read what it says and copy the build steps in order."),
    (("pause the video", "pause watching"), "Pause video", "Pause the video holds the frame-by-frame watch until you say play the video."),
    (("place", "build at", "put at"), "Place exactly", "Say place a furnace at the iron patch, build an assembler next to the furnace, or give coordinates like place a belt at 12, -30, and I will place it there."),
    (("layout", "optimize"), "Optimise layout", "Say optimise the layout for iron, and I will scan the patch, reuse the extractors, belts and furnaces already there, and build the full bus: extractors onto one main belt, inserters into a furnace row, plates out by inserter onto a belt into the chest, then a distribution belt to automation set to the next thing the game needs, products to their chest, and a science belt into labs chained together, with power poles along the rows."),
    (("upgrade",), "Upgrade tiers", "Say upgrade the chests or upgrade the automation, and I will go back and replace them with the best tier research allows, moving what they hold across."),
    (("solar",), "Solar later", "Solar is held back until you say allow solar. Until then power is coal and steam, then nuclear."),
)

_GAME_COMMAND_LIST = (
    "In the game you can tell me: join, refresh your player, follow me, on your own, "
    "get iron, copper, coal, or stone, get iron plates or copper plates, build a bunch of plates, "
    "bring me a number of something, max out this spot, use this area as your dropoff, "
    "defend the base, defend the outpost, expand, stock the chests, go to space, run the base, "
    "unstick yourself, clear the trees, wall the area, research, check power, equip your gun, "
    "watch a pasted video frame by frame, place or build something at a spot, "
    "optimise the layout for an ore patch, and these furnaces are for an ore."
)

_GAME_COMMAND_DETAIL = " ".join(row[2] for row in _GAME_COMMANDS)


def is_dropoff_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not re.search(r"\b(?:dropoff|drop off)\b", line):
        return False
    if re.search(r"\b(?:what|command|commands|does|mean)\b", line):
        return False
    return bool(re.search(r"\b(?:area|spot|here|this)\b", line))


def is_game_command_detail_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:each one|each command|what each|those commands)\b", line):
        return True
    if re.search(r"\bwhat (?:do they|they) do\b", line) and re.search(r"\b(?:command|commands|game|factorio)\b", line):
        return True
    if not re.search(r"\bwhat (?:does|do)\b", line):
        return False
    return any(trigger in line for _triggers, _name, _does in _GAME_COMMANDS for trigger in _triggers)


def is_game_commands_phrase(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if is_game_command_detail_phrase(line):
        return False
    if re.search(r"\bwhat (?:do you|can you|are you able to) do\b", line) and re.search(r"\b(?:game|factorio)\b", line):
        return True
    if not re.search(r"\bcommands?\b", line):
        return False
    return bool(re.search(r"\b(?:game|factorio|give you|i can give|i can tell|can i give|can i tell|able to use|you able)\b", line))


def game_command_detail_speech(text: str) -> str:
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:each|they|them|those)\b", line):
        return _GAME_COMMAND_DETAIL
    hits = []
    ranked = sorted(_GAME_COMMANDS, key=lambda row: -max(len(trigger) for trigger in row[0]))
    for triggers, _name, does in ranked:
        if any(trigger in line for trigger in triggers):
            hits.append(does)
            if len(hits) >= 2:
                break
    if hits:
        return " ".join(hits)
    return _GAME_COMMAND_DETAIL


def _fresh_join_local_world(refresh: bool = False) -> str:
    """Reload the Factorio bridge from disk, then step in.

    The bridge is not in the live-reload prefix set, so the running app can
    keep serving the copy loaded at startup.  Reloading it here (with the
    same snapshot restore the live updater uses) makes refresh/join always
    run the newest bridge code.
    """
    import importlib
    import sys

    module = sys.modules.get("silva.games.factorio_coop")
    if module is not None:
        snapshot = dict(module.__dict__)
        try:
            importlib.reload(module)
        except Exception:
            current = module.__dict__
            for key in list(current):
                if key not in snapshot:
                    current.pop(key, None)
            current.update(snapshot)
    from silva.games.factorio_coop import join_local_world

    return join_local_world(refresh=refresh)


def handle_coop_speech(assistant, text: str) -> bool:
    from silva.games.factorio_coop import (
        _factorio_open,
        _open_watch,
        join_local_world,
        leave_world,
        mark_watch_open,
        task_reply,
        tell_game,
        trade_answer,
    )

    line = " ".join(str(text or "").lower().split())
    try:
        from silva.conversation.speech_correction import settle_heard_line

        audio = getattr(assistant, "_last_audio", None)
        settled, question = settle_heard_line(text, audio)
        if question and audio is not None:
            assistant.say(question, interruptible=True)
            from silva.conversation.speech_correction import open_type_box

            open_type_box(assistant, "Type what you meant, then Enter.")
            return True
        if settled:
            text = settled
            line = " ".join(settled.lower().split())
    except Exception:
        pass
    try:
        from silva.commands.game_lessons import handle_learn_speech

        if handle_learn_speech(assistant, text):
            return True
    except Exception:
        pass
    try:
        from silva.commands.factorio_unfreeze import ensure_unfreeze_monitor

        ensure_unfreeze_monitor()
    except Exception:
        pass
    try:
        from silva.commands.factorio_video_frames import handle_factorio_video_frames

        if handle_factorio_video_frames(assistant, text):
            return True
    except Exception:
        pass
    try:
        from silva.commands.factorio_typed import handle_factorio_typed_build

        if handle_factorio_typed_build(assistant, text, tell_game=tell_game):
            return True
    except Exception:
        pass
    try:
        from silva.commands.factorio_layout_opt import handle_solar_phrase, handle_upgrade_phrase

        if handle_solar_phrase(assistant, text, tell_game=tell_game):
            return True
        if handle_upgrade_phrase(assistant, text, tell_game=tell_game):
            return True
    except Exception:
        pass
    try:
        from silva.commands.factorio_layout_opt import handle_factorio_layout

        if handle_factorio_layout(assistant, text, tell_game=tell_game):
            return True
    except Exception:
        pass
    if is_game_command_detail_phrase(text):
        assistant.say(game_command_detail_speech(text), interruptible=True)
        return True
    if is_game_commands_phrase(text):
        assistant.say(_GAME_COMMAND_LIST, interruptible=True)
        return True
    if is_dropoff_phrase(text):
        tell_game("dropoff here")
        assistant.say(
            "I'll look at this area and scan it. I'll use this area from now on.",
            interruptible=True,
        )
        return True
    if re.search(r"\b(?:open|show)\b.{0,20}\b(?:watch window|watch|her map)\b", line):
        mark_watch_open()
        _open_watch()
        assistant.say("The watch window is open. You can close it, and my name stays on the map.", interruptible=True)
        return True
    if _factorio_open():
        answered = trade_answer(text)
        if answered:
            assistant.say(answered, interruptible=True)
            return True
    if _factorio_open() and re.search(r"\bnot paus", line):
        assistant.say("You're right. I'll keep working.", interruptible=True)
        return True
    if re.search(r"\bfix it\b|\bmake it cleaner\b|\bclean it up\b|\bcleaner\b", line):
        tell_game("clean")
        assistant.say("I'll keep the machines together and make the line cleaner.", interruptible=True)
        return True
    global _pending_give
    if is_done_notice_phrase(text):
        arm_done_notice()
        tell_game("continue this task")
        assistant.say("I'll tell you when that auto task is done.", interruptible=True)
        return True
    if is_already_took_phrase(text):
        _pending_give = None
        tell_game("already took it from you")
        assistant.say("I put it in your inventory for you.", interruptible=True)
        return True
    if is_amount_reply(text):
        pending = _pending_give or {}
        amount = _amount_in(" ".join(str(text or "").lower().split())) or 0
        item = str(pending.get("item") or "stone")
        spoken = str(pending.get("spoken") or item)
        _pending_give = None
        tell_game(f"give {item} {amount}")
        assistant.say(f"I'll bring you {amount} {spoken}.", interruptible=True)
        return True
    if is_give_phrase(text):
        found = _give_item(line)
        if found:
            item, spoken = found
            amount = _amount_in(line)
            if amount:
                _pending_give = None
                tell_game(f"give {item} {amount}")
                assistant.say(f"I'll bring you {amount} {spoken}.", interruptible=True)
            else:
                _pending_give = {"item": item, "spoken": spoken}
                assistant.say(f"How much {spoken} do you want?", interruptible=True)
            return True
    if is_keep_clearing_phrase(text):
        _pending_give = None
        tell_game("clear trees on resources")
        assistant.say(
            "I'll keep clearing the trees, rocks, and boulders around the starter resources.",
            interruptible=True,
        )
        return True
    if is_continue_task_phrase(text):
        if re.search(r"\b(?:gun|pistol|armed|weapon|auto)\b", line):
            tell_game("unstick gun")
            assistant.say("I'll get moving on the pistol.", interruptible=True)
            return True
        tell_game("unstick")
        work = describe_game_work(_latest_status())
        if work:
            assistant.say(f"I'll get moving. {work}", interruptible=True)
        else:
            assistant.say("I'll get moving on this.", interruptible=True)
        return True
    if is_do_weapon_phrase(text):
        _pending_give = None
        tell_game("get a weapon")
        assistant.say("I'll keep going on the pistol and the ammo.", interruptible=True)
        return True
    if is_destroy_old_phrase(text):
        tell_game("destroy old stuff")
        assistant.say("I'll clear the old stuff you don't need.", interruptible=True)
        return True
    if is_needed_task_phrase(text):
        _pending_give = None
        words, said = needed_task()
        tell_game(words)
        assistant.say(said, interruptible=True)
        return True
    if is_watch_me_phrase(text):
        tell_game("watch my layout")
        assistant.say("I'll stay with you and watch what you do.", interruptible=True)
        return True
    if re.search(r"\bwhat are you crafting\b|\bcrafting queue\b|\bwhat'?s queued\b", line):
        from silva.games.factorio_coop import _crafting_speech

        assistant.say(_crafting_speech() or "I'm not crafting anything right now.", interruptible=True)
        return True
    if is_doing_now_phrase(text):
        assistant.say(doing_now_speech(assistant), interruptible=True)
        return True
    if is_active_detail_phrase(text):
        assistant.say(active_detail_speech(text, assistant), interruptible=True)
        return True
    if is_task_ask_phrase(text) or is_game_doing_phrase(text):
        assistant.say(current_task_speech(), interruptible=True)
        return True
    if is_task_refresh_phrase(text):
        assistant.say(refresh_task_speech(), interruptible=True)
        return True
    if is_quit_world_phrase(text):
        assistant.say(leave_world(), interruptible=True)
        return True
    if re.search(r"\bhow (?:it(?:'s| is)|its) (?:supposed|meant) to be\b|\bsee this is how\b|\bthis is how it\b", line):
        import random

        tell_game("layout is this")
        assistant.say(
            random.choice((
                "Okay. I see it. I'll place them that way.",
                "I see it. I would have run the belts the other way, but I'll follow what you placed.",
            )),
            interruptible=True,
        )
        return True
    if re.search(r"\bchanging the layout\b|\bdon'?t mind me\b|\bdo not mind me\b", line):
        tell_game("leave the layout")
        assistant.say("Go ahead. I won't move the layout while you change it.", interruptible=True)
        return True
    if is_refresh_phrase(text):
        assistant.say(_fresh_join_local_world(refresh=True), interruptible=True)
        return True
    if is_coop_join_phrase(text):
        assistant.say(_fresh_join_local_world(), interruptible=True)
        return True
    if is_equip_phrase(text):
        tell_game("equip gun")
        assistant.say("I'll equip the pistol and the ammo, and I'll load the vehicle too.", interruptible=True)
        return True
    if is_frozen_phrase(text):
        if re.search(r"\b(?:gun|pistol|weapon|weapons|ammo|armed)\b", line):
            tell_game("unstick gun")
        else:
            tell_game("unstick")
        assistant.say("I was stuck. I'll keep trying until that moves.", interruptible=True)
        return True
    if is_meaning_detail_phrase(text):
        detail = detail_game_speech()
        if detail:
            assistant.say(detail, interruptible=True)
            return True
    if is_repeat_asked_phrase(text) and _last_game_words:
        tell_game(_last_game_words)
        assistant.say(_last_game_said or "I'll do what you just asked.", interruptible=True)
        return True
    if is_how_method_phrase(text):
        assistant.say(how_method_speech(), interruptible=True)
        return True
    if is_how_long_phrase(text):
        work = describe_game_work(_latest_status())
        if work:
            assistant.say(f"{work} I'll tell you when that part is done.", interruptible=True)
        else:
            assistant.say("I'm on this step. I'll tell you when that part is done.", interruptible=True)
        return True
    if is_blocked_phrase(text):
        tell_game("pick up off me")
        assistant.say("I'll pick that up so you can move.", interruptible=True)
        return True
    if is_threat_phrase(text):
        tell_game("check threats")
        assistant.say("I'll check the map for threats around us.", interruptible=True)
        return True
    ore_name = assigned_ore(text)
    if ore_name:
        spoken = {
            "iron-ore": "iron",
            "copper-ore": "copper",
            "uranium-ore": "uranium",
            "coal": "coal",
            "stone": "stone",
            "nearest": "the ore next to you",
        }.get(ore_name, ore_name)
        how_many = _amount_in(line)
        words = f"furnaces for {ore_name}"
        if how_many:
            words = f"{words} {how_many}"
        tell_game(words)
        assistant.say(f"These are for {spoken}. I'll use those furnaces for that ore.", interruptible=True)
        return True
    if is_use_furnace_phrase(text):
        tell_game("use furnaces already there")
        assistant.say("I'll use the furnaces already there and pick up the extra one.", interruptible=True)
        return True
    job = task_reply(text)
    if job:
        from silva.games.factorio_coop import parse_task

        parsed = parse_task(text)
        if parsed and "could not pass" not in job and "not in the world" not in job and "world is closed" not in job:
            _remember_game(parsed[2], parsed[3])
        assistant.say(job, interruptible=True)
        return True
    return False
