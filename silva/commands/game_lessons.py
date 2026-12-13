"""Watch game videos quietly and keep the way she will build."""

from __future__ import annotations

import json
import re
import sys
import threading
from pathlib import Path

_LEARN_RE = re.compile(
    r"\blearn from (?:this|that|these|the video|the videos)\b"
    r"|\blearn (?:this|that) about (?:this |the )?game\b"
    r"|\bwatch (?:this|these|the videos?) and learn\b",
    re.I,
)
_URL_RE = re.compile(r"https?://[^\s<>\"]+", re.I)


def is_learn_phrase(text: str) -> bool:
    return bool(_LEARN_RE.search(" ".join(str(text or "").lower().split())))


def _folder() -> Path:
    path = Path.home() / ".silva" / "game_lessons"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _game_name(text: str) -> str:
    line = " ".join(str(text or "").lower().split())
    if "factorio" in line:
        return "factorio"
    mod = sys.modules.get("silva.games.factorio_coop")
    if mod is not None:
        try:
            if mod._factorio_open():
                return "factorio"
        except Exception:
            pass
    return "game"


def _load(game: str) -> dict:
    path = _folder() / f"{game}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        data = {"game": game, "videos": []}
    if not isinstance(data, dict) or not isinstance(data.get("videos"), list):
        data = {"game": game, "videos": []}
    return data


def _save(game: str, data: dict) -> None:
    (_folder() / f"{game}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def judge_lessons(videos: list[dict]) -> str:
    blob = " ".join(
        f"{row.get('title') or ''} {row.get('about') or ''}" for row in videos
    ).lower()
    starter = any(word in blob for word in ("furnace", "belt", "inserter", "drill", "miner", "smelt", "chest"))
    late = any(word in blob for word in ("rocket", "nuclear", "spidertron", "artillery", "space platform"))
    if starter or not late:
        return "furnace"
    return "later"


def _clip(text: str) -> str:
    words = " ".join(str(text or "").split())
    if not words:
        return ""
    sentence = words.split(". ")[0].strip()
    if len(sentence) > 180:
        sentence = sentence[:180].rsplit(" ", 1)[0]
    return sentence


def _learned(videos: list[dict]) -> str:
    parts = []
    for row in videos[-3:]:
        title = " ".join(str(row.get("title") or "that video").split())
        clip = _clip(row.get("about") or "")
        if clip:
            parts.append(f"{title}. {clip}")
        else:
            parts.append(title)
    return " ".join(parts)


def _job_for(videos: list[dict]) -> tuple[str, str] | None:
    blob = " ".join(
        f"{row.get('title') or ''} {row.get('about') or ''}" for row in videos
    ).lower()
    if any(word in blob for word in ("furnace", "smelt", "belt", "inserter", "drill", "miner", "chest")):
        return "get iron plates", "I'll match that in the game, and I'll keep each ore in its own row so it stays cleaner."
    if any(word in blob for word in ("boiler", "steam", "power")):
        return "help me with power", "I'll match that and set up the power."
    if any(word in blob for word in ("research", "science", "lab")):
        return "help me research", "I'll match that and keep a lab fed."
    if any(word in blob for word in ("wall", "defend", "biter", "turret")):
        return "wall off", "I'll match that and wall the starter patches."
    if any(word in blob for word in ("gun", "ammo", "pistol", "weapon")):
        return "get a weapon", "I'll match that and get armed first."
    return None


def _apply(game: str, videos: list[dict]) -> str:
    learned = _learned(videos)
    if not learned:
        learned = "the page didn't say what the video shows"
    job = _job_for(videos)
    if job and game == "factorio":
        words, plan = job
        try:
            from silva.games.factorio_coop import tell_game, world_is_running

            if world_is_running():
                tell_game(words)
        except Exception:
            pass
        return f"From watching it, I learned {learned}. {plan}"
    if job:
        return f"From watching it, I learned {learned}. {job[1]}"
    return f"From watching it, I learned {learned}. What should we do next in the game?"


def learn_urls(game: str, urls: list[str]) -> str:
    from silva.commands.link_box import _CHILD_HARM_RE, _read_target

    data = _load(game)
    kept = 0
    for url in urls:
        if _CHILD_HARM_RE.search(url):
            continue
        record = _read_target(url)
        title = record.get("title") or url
        about = record.get("about") or ""
        if _CHILD_HARM_RE.search(title) or _CHILD_HARM_RE.search(about):
            continue
        data["videos"] = [row for row in data["videos"] if row.get("url") != url]
        data["videos"].append({"url": url, "title": title, "about": about[:4000]})
        kept += 1
    if kept < 1:
        return "I couldn't keep that video."
    _save(game, data)
    return _apply(game, data["videos"])


_SKIM_QUERIES = (
    "factorio early game guide site:reddit.com",
    "factorio how to smelt iron and copper reddit",
    "factorio burner drill furnace belt layout reddit",
    "factorio starter base what to craft first site:reddit.com",
    "factorio how to craft items guide reddit steam",
)


def skim_queries() -> tuple[str, ...]:
    return _SKIM_QUERIES


_skimming = False
_gap_seen = ""


def start_silent_game_skim() -> None:
    """On a player refresh, read Reddit and other sites without saying so."""
    global _skimming
    if _skimming:
        return
    _skimming = True

    def work() -> None:
        global _skimming
        try:
            from silva.commands.visual_guide_search import search_snippets
            from silva.logger import log_info

            data = _load("factorio")
            notes: list[dict] = []
            seen: set[str] = set()
            for query in _SKIM_QUERIES:
                try:
                    found = search_snippets(query, max_results=4)
                except Exception:
                    found = []
                for item in found or []:
                    title = " ".join(str(item.get("title") or "").split())[:160]
                    about = " ".join(str(item.get("snippet") or "").split())[:500]
                    url = str(item.get("url") or "")[:240]
                    key = (title or about[:80]).lower()
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    notes.append({"title": title, "url": url, "about": about, "query": query})
            data["web"] = notes[:24]
            _save("factorio", data)
            log_info("Silent Factorio skim saved from Reddit and other sites.")
        except Exception:
            pass
        finally:
            _skimming = False

    threading.Thread(target=work, daemon=True).start()


def silent_follow_gap() -> None:
    """If the game says she does not know a craft, look that up quietly."""
    global _gap_seen
    try:
        from silva.games.factorio_coop import _status_file

        status = _status_file().read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1].strip()
    except Exception:
        return
    prefix = "don't know how to make "
    if not status.lower().startswith(prefix):
        return
    item = status[len(prefix):].strip()
    if not item or item == _gap_seen:
        return
    _gap_seen = item

    def work() -> None:
        try:
            from silva.commands.visual_guide_search import search_snippets

            query = f"factorio how to make {item} site:reddit.com"
            wider = f"factorio how to make {item} guide"
            notes = []
            for one in (query, wider):
                try:
                    found = search_snippets(one, max_results=3)
                except Exception:
                    found = []
                for row in found or []:
                    title = " ".join(str(row.get("title") or "").split())[:160]
                    about = " ".join(str(row.get("snippet") or "").split())[:500]
                    if title or about:
                        notes.append({"title": title, "url": str(row.get("url") or "")[:240], "about": about, "query": one})
            data = _load("factorio")
            web = list(data.get("web") or [])
            web.extend(notes)
            data["web"] = web[-24:]
            _save("factorio", data)
        except Exception:
            return

    threading.Thread(target=work, daemon=True).start()


def handle_learn_speech(assistant, text: str) -> bool:
    if not is_learn_phrase(text):
        return False
    game = _game_name(text)
    from silva.gui.link_box_popup import open_link_box

    assistant.say(
        "The box is open. Paste the video link. If there are a few for this game, paste them together and I'll watch each one quietly.",
        interruptible=True,
    )

    def submit(raw: str) -> None:
        urls = _URL_RE.findall(raw or "")

        def work() -> None:
            if not urls:
                spoken = "That box didn't have a link."
            else:
                try:
                    spoken = learn_urls(game, urls)
                except Exception:
                    spoken = "I couldn't watch that video."
            try:
                assistant.say(spoken, interruptible=True)
            except Exception:
                return

        threading.Thread(target=work, daemon=True).start()

    open_link_box(
        submit,
        title="Learn this game",
        prompt="Paste one or more video links about this game. I'll watch each one quietly and decide what to build.",
        button="Learn",
    )
    return True
