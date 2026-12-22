"""Learn a video in the background, then plan how to build its features into Silva.

Paste a video link in the link box, then say:
  "use this link"              "learn from this video"       "study that video"
  "watch this video in the background"   "watch the video and learn it"

What happens (quietly, nothing opens on your screen, no browser page):
  1. reads the video's title and description (already saved by the link box)
  2. reads its captions / spoken words, if the video has them
  3. grabs a small preview of the video, looks at about 8 frames with a local
     picture model (if you have one in Ollama) to see what's on screen, and
     reads visible text, code or menus; the preview file is deleted afterwards
  4. saves everything as notes next to the link
  5. says one short line, then the code helper explains what the video is about,
     the features it shows, what Silva already has, and how to build the rest

Kept light: one frame at a time, the smallest picture model you have, low priority.
For on-screen details, a small picture model helps:  ollama pull moondream
Turn it off in config.json:  "video_learn_enabled": false
"""

from __future__ import annotations

import base64
import json
import re
import tempfile
import threading
import time
from pathlib import Path

from silva.logger import log_error, log_info

FRAMES = 8
_VISION_MODELS = ("moondream", "llava-phi3", "llava", "llama3.2-vision", "qwen2.5vl", "minicpm-v", "gemma3")
_LOCK = threading.Lock()
_RUNNING: dict[str, threading.Thread] = {}

_LEARN_RE = re.compile(
    r"\b(?:use|take|try|study|learn|learn from|go through|analy[sz]e|break down|check out)\s+"
    r"(?:this|that|the|my)\s+(?:last |saved |pasted |youtube )?(?:link|video|clip|url)\b"
    r"|\b(?:watch|look at|see)\s+(?:this|that|the|my)\s+(?:last |saved |pasted |youtube )?(?:link|video|clip)\s+"
    r"(?:silently|quietly|in the background|and learn|to learn|and study|for (?:the )?code|for ideas|for features|"
    r"and (?:tell|show) me (?:what|the) features)\b"
    r"|\blearn (?:the|this|that) video\b",
    re.I,
)


def is_learn_video_request(text: str) -> bool:
    said = " ".join(str(text or "").split())
    if not said or len(said.split()) > 30:
        return False
    return bool(_LEARN_RE.search(said))


# ---------------------------------------------------------------- the saved link

def _latest() -> tuple[dict, Path | None]:
    try:
        from silva.commands.link_box import latest_link

        row = latest_link()
    except Exception:
        row = None
    if not row:
        return {}, None
    path = Path(str(row.get("file") or ""))
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = dict(row)
    return (record if isinstance(record, dict) else dict(row)), (path if path.is_file() else None)


def _save(record: dict, path: Path | None) -> None:
    if path is None:
        return
    try:
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    except OSError:
        pass


def latest_notes() -> dict:
    """The watch notes for the last pasted link, if it was learned."""
    record, _path = _latest()
    notes = record.get("watch_notes")
    return notes if isinstance(notes, dict) else {}


def is_learning() -> bool:
    with _LOCK:
        return any(thread.is_alive() for thread in _RUNNING.values())


def wait_until_learned(seconds: float = 180.0) -> None:
    end = time.time() + seconds
    while is_learning() and time.time() < end:
        time.sleep(0.5)


# ---------------------------------------------------------------- looking at it

def _captions(url: str) -> str:
    try:
        from silva.commands.video_captions import timed_captions

        cues = timed_captions(url)
    except Exception:
        cues = []
    lines = []
    for start, words in cues:
        minute, second = divmod(int(start), 60)
        lines.append(f"[{minute}:{second:02d}] {words}")
    return "\n".join(lines)


def _vision_model(url: str) -> str:
    try:
        from silva.config import load_config

        chosen = str(load_config().get("video_learn_vision_model") or "").strip()
        if chosen:
            return chosen
        import requests

        names = [str(m.get("name") or "") for m in requests.get(f"{url}/api/tags", timeout=4).json().get("models", [])]
    except Exception:
        return ""
    for wanted in _VISION_MODELS:  # smallest first
        for name in names:
            if name.lower().startswith(wanted):
                return name
    return ""


def _preview_frames(url: str, folder: Path) -> list:
    """About 8 frames from a small preview copy. The copy is deleted right after."""
    try:
        from silva.commands.link_box import _youtube_id
        from silva.commands.link_frames import _download, _player, _sample_file, _smallest_mp4

        video_id = _youtube_id(url)
        if not video_id:
            return []
        stream = _smallest_mp4(_player(video_id))
        if not stream:
            return []
        clip = folder / "preview.mp4"
        if not _download(stream, clip):
            return []
        try:
            return _sample_file(clip, limit=FRAMES)
        finally:
            try:
                clip.unlink()
            except OSError:
                pass
    except Exception as exc:
        log_info(f"Video learn: no preview frames ({exc})")
        return []


def _describe_frame(frame, model: str, url: str) -> str:
    import cv2
    import requests

    height, width = frame.shape[:2]
    if width > 512:
        frame = cv2.resize(frame, (512, int(height * 512 / width)))
    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        return ""
    response = requests.post(
        f"{url}/api/generate",
        json={
            "model": model,
            "prompt": "Describe this video frame in 2 short sentences: what is shown, and read out any visible "
                      "text, code, menus or on-screen labels word for word.",
            "images": [base64.b64encode(jpg.tobytes()).decode("ascii")],
            "stream": False,
            "keep_alive": "1m",
            "options": __import__("silva.gpu_policy", fromlist=["x"]).ollama_options(
                {"num_thread": 2, "num_predict": 120, "temperature": 0.2}, model),
        },
        timeout=(5, 120),
    )
    response.raise_for_status()
    return " ".join(str(response.json().get("response") or "").split())


def learn_video(record: dict) -> dict:
    """Read and look at the video. Returns the notes (also usable without any picture model)."""
    url = str(record.get("url") or "")
    notes: dict = {
        "title": str(record.get("title") or url),
        "url": url,
        "learned_at": time.strftime("%Y-%m-%d %H:%M"),
        "about": " ".join(str(record.get("about") or record.get("description") or "").split())[:3000],
        "captions": "",
        "frames": [],
        "vision_model": "",
    }
    notes["captions"] = _captions(url)[:12000]
    try:
        from silva.commands.coding_tutor import _settings
        from silva.commands.ollama_limits import OllamaGuard, performance

        ollama = _settings()["url"]
        model = _vision_model(ollama)
        notes["vision_model"] = model
        if model:
            with tempfile.TemporaryDirectory() as tmp:
                frames = _preview_frames(url, Path(tmp))
            if frames:
                total = len(frames)
                with OllamaGuard(performance()):
                    for index, frame in enumerate(frames):
                        try:
                            text = _describe_frame(frame, model, ollama)
                        except Exception as exc:
                            log_info(f"Video learn: frame {index + 1} skipped ({exc})")
                            continue
                        if text:
                            notes["frames"].append(f"Frame {index + 1} of {total}: {text}")
                        time.sleep(0.3)  # gentle on the PC
    except Exception as exc:
        log_info(f"Video learn: picture step skipped ({exc})")
    return notes


def notes_text(notes: dict) -> str:
    lines = [f"VIDEO NOTES: {notes.get('title')}", f"Link: {notes.get('url')}", f"Learned: {notes.get('learned_at')}", ""]
    if notes.get("about"):
        lines += ["What it says about itself:", notes["about"], ""]
    if notes.get("frames"):
        lines += ["What's on screen (looked at with " + str(notes.get("vision_model")) + "):"] + list(notes["frames"]) + [""]
    elif not notes.get("vision_model"):
        lines += ["(No picture model in Ollama, so on-screen details were skipped. To add one: ollama pull moondream)", ""]
    if notes.get("captions"):
        lines += ["What's said in it (captions):", notes["captions"], ""]
    return "\r\n".join(lines)


def notes_for_ai(notes: dict, limit: int = 6000) -> str:
    parts = [f"VIDEO NOTES (Silva studied the video quietly): {notes.get('title')}"]
    if notes.get("about"):
        parts.append("Description: " + re.sub(r"https?://\S+", "", notes["about"])[:1200])
    if notes.get("frames"):
        parts.append("On screen: " + " | ".join(notes["frames"])[:2000])
    if notes.get("captions"):
        parts.append("Spoken in the video: " + re.sub(r"\[\d+:\d+\]\s*", "", notes["captions"])[: max(800, limit - 3500)])
    return "\n".join(parts)[:limit]


# ---------------------------------------------------------------- doing it by voice

def start_learning(assistant, *, then_plan: bool = True, request: str = "") -> bool:
    from silva.config import load_config

    if not bool(load_config().get("video_learn_enabled", True)):
        return False
    record, path = _latest()
    if not record.get("url"):
        assistant.say("Paste the video link in the link box first, then say use this link.", interruptible=True)
        return True
    with _LOCK:
        running = _RUNNING.get("video")
        if running is not None and running.is_alive():
            assistant.say("I'm still studying that video. I'll tell you when I'm done.", interruptible=True)
            return True
    title = str(record.get("title") or "that video")
    assistant.say(f"Okay, I'll study {title} quietly in the background. You can keep working.", interruptible=True)

    def work() -> None:
        try:
            notes = learn_video(record)
            fresh, fresh_path = _latest()
            target = fresh if str(fresh.get("url") or "") == notes["url"] else record
            target["watch_notes"] = notes
            _save(target, fresh_path if target is fresh else path)
            try:
                folder = (fresh_path or path).parent if (fresh_path or path) else None
                if folder is not None:
                    (folder / f"{(fresh_path or path).stem}-video-notes.txt").write_text(notes_text(notes), encoding="utf-8")
            except OSError:
                pass
            seen = len(notes.get("frames") or [])
            heard = bool(notes.get("captions"))
            how = []
            if heard:
                how.append("listened to what's said")
            if seen:
                how.append(f"looked at {seen} moments")
            done = f"I finished studying {notes['title']}" + (f": I {' and '.join(how)}." if how else ", from its description.")
            log_info(f"Video learned: {notes['title']} (captions: {heard}, frames: {seen})")
            if not then_plan:
                assistant.say(done, interruptible=True)
                return
            assistant.say(done + " Now I'll explain it and check how we could build it in your code.", interruptible=True)
            from silva.commands.coding_tutor import _start_answer

            ask = request or (
                "Tell me what this video is about in 1 or 2 sentences, list the main features it shows, "
                "then tell me which of them Silva's code already has and how I could build the rest."
            )
            about = re.sub(r"https?://\S+", "", str(notes.get("about") or ""))[:300]
            topic = f" The video is {notes['title']}. {about}".rstrip()
            _start_answer(assistant, f"I want to add this feature to Silva's code: {ask}{topic}\n\n[{notes_for_ai(notes)}]", feature=True)
        except Exception as exc:
            log_error("Video learn failed", exc=exc)
            assistant.say("I couldn't study that video. Say show me any errors to see why.", interruptible=True)
        finally:
            with _LOCK:
                _RUNNING.pop("video", None)

    thread = threading.Thread(target=work, name="silva-video-learn", daemon=True)
    with _LOCK:
        _RUNNING["video"] = thread
    thread.start()
    return True


def handle_video_learn_speech(assistant, text: str) -> bool:
    if not is_learn_video_request(text):
        return False
    return start_learning(assistant)
