"""Voice coding assistant: reads your local Python codebase and answers coding
questions out loud, without freezing while multitasking.

This is NOT game-specific. It is the assistant that:
- loads STT/TTS/LLM models once,
- speaks replies sentence-by-sentence on a non-blocking background thread,
- reads your codebase read-only,
- answers with the LLM (Ollama) or a pure-Python no-LLM path,
- optionally uses the SQLite local memory/brain.

Kept separate from game modules so game code stays game-only.
"""

from __future__ import annotations

import os
import re
import queue
import threading
from typing import Optional

try:  # Optional voice stack: sounddevice, faster-whisper, kokoro, openai
    import sounddevice as sd
    from faster_whisper import WhisperModel
    from kokoro import KPipeline
    from openai import OpenAI
except ImportError:  # pragma: no cover - voice stack not installed on this machine
    sd = None  # type: ignore[assignment]
    WhisperModel = None  # type: ignore[assignment, misc]
    KPipeline = None  # type: ignore[assignment, misc]
    OpenAI = None  # type: ignore[assignment, misc]

try:
    from silva.commands.custom_brain import (
        index_project,
        force_reindex,
        purge_old_topic,
        scan_newest_files_first,
        clear_chat_history,
        search_keywords,
        get_symbols_for_file,
        indexed_file_count,
        teach_ai,
        search_knowledge,
    )
except ImportError:  # pragma: no cover - custom_brain is shipped alongside this module
    def index_project(*args, **kwargs):  # type: ignore[no-redef]
        return 0

    def force_reindex(*args, **kwargs):  # type: ignore[no-redef]
        return 0

    def purge_old_topic(*args, **kwargs):  # type: ignore[no-redef]
        return 0

    def scan_newest_files_first(*args, **kwargs):  # type: ignore[no-redef]
        return []

    def clear_chat_history(*args, **kwargs):  # type: ignore[no-redef]
        return False

    def search_keywords(*args, **kwargs):  # type: ignore[no-redef]
        return []

    def get_symbols_for_file(*args, **kwargs):  # type: ignore[no-redef]
        return []

    def indexed_file_count(*args, **kwargs):  # type: ignore[no-redef]
        return 0

    def teach_ai(*args, **kwargs):  # type: ignore[no-redef]
        pass

    def search_knowledge(*args, **kwargs):  # type: ignore[no-redef]
        return None

# Non-blocking background audio: speak_fast enqueues text and returns
# immediately; a dedicated daemon thread generates and plays audio so the
# calling thread never freezes while multitasking.
_audio_queue: "queue.Queue[str | None]" = queue.Queue()
_audio_thread: Optional[threading.Thread] = None
_audio_started = False


def _ensure_audio_thread() -> None:
    """Start the background audio worker once."""
    global _audio_thread, _audio_started
    if _audio_started:
        return
    _audio_started = True

    def _worker() -> None:
        while True:
            item = _audio_queue.get()
            if item is None:  # shutdown sentinel
                break
            try:
                _load_models()
                if _TTS_PIPELINE is None or sd is None:
                    continue
                for _, _, audio in _TTS_PIPELINE(item, voice="af_heart", speed=1.1):
                    sd.play(audio, samplerate=24000)
                    sd.wait()
            except Exception:
                # Never let an audio error kill the background thread.
                pass
            finally:
                _audio_queue.task_done()

    _audio_thread = threading.Thread(target=_worker, name="silva-voice-audio", daemon=True)
    _audio_thread.start()


def _load_models() -> None:
    """Initialise the voice models once, cached for the life of the process."""
    global _STT_MODEL, _TTS_PIPELINE, _OPENAI
    if _STT_MODEL is not None and _TTS_PIPELINE is not None and _OPENAI is not None:
        return
    if WhisperModel is None or KPipeline is None or OpenAI is None or sd is None:
        raise RuntimeError(
            "Voice coding assistant requires sounddevice, faster-whisper, kokoro "
            "and openai. Install them, then call ask_ai / speak_fast again."
        )
    _STT_MODEL = WhisperModel("base.en", device="cuda", compute_type="float16")
    _TTS_PIPELINE = KPipeline(lang_code="a")
    _OPENAI = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")


_STT_MODEL: WhisperModel | None = None
_TTS_PIPELINE: KPipeline | None = None
_OPENAI: OpenAI | None = None


def speak_fast(text: str) -> None:
    """Queue text for background audio playback; returns immediately so the
    calling thread never blocks while multitasking."""
    _ensure_audio_thread()
    _audio_queue.put(text)


def get_read_only_codebase(project_folder: str) -> str:
    """Read every .py file under project_folder as read-only context.

    Virtualenvs, caches and .git are skipped so the AI's memory stays small
    and it never writes to your project.
    """
    code_context: list[str] = []
    ignore_dirs = {".venv", "venv", "__pycache__", ".git"}
    for root, dirs, files in os.walk(project_folder):
        dirs[:] = [d for d in dirs if d not in ignore_dirs]
        for file in files:
            if file.endswith(".py"):
                path = os.path.join(root, file)
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    code_context.append(f"--- FILE: {path} ---\n{f.read()}")
    return "\n\n".join(code_context)


def ensure_brain_indexed(project_path: str) -> int:
    """Ensure the project's Python files are indexed in SQLite for instant
    lookups.

    Before indexing it runs startup cleanup: clears stale chat history
    (Fix C) and purges old-topic rows from the AI memory (Fix A) so the
    AI never gets stuck on old notes. Returns the number of
    (new/changed) files indexed."""
    clear_chat_history("chat_history.json")
    purge_old_topic("custom_ai_brain.db", "factorio")
    return index_project(project_path)


def startup_cleanup() -> dict:
    """Run all three fresh-start fixes once: clear chat history (Fix C),
    purge old-topic memory rows (Fix A). Returns a summary."""
    cleared_history = clear_chat_history("chat_history.json")
    purged = purge_old_topic("custom_ai_brain.db", "factorio")
    return {
        "chat_history_cleared": cleared_history,
        "old_topic_rows_purged": purged,
    }


def scan_newest(project_path: str, keywords, max_age_days: int | None = 14, limit: int = 3):
    """Public wrapper around custom_brain.scan_newest_files_first (Fix B)."""
    return scan_newest_files_first(project_path, keywords, max_age_days=max_age_days, limit=limit)


def get_indexed_context(project_folder: str, keywords: list[str], max_files: int = 8) -> str:
    """Build a compact, read-only code context from the SQLite index.

    Uses newest-files-first ordering (Fix B) so brand-new code appears above
    old update logs, then reads only the matching files so the LLM
    never receives more than it needs.
    """
    matches = scan_newest_files_first(
        project_folder, keywords, max_age_days=14, limit=max_files
    )
    code_context: list[str] = []
    for path, _mtime, matched_kws in matches:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
        except OSError:
            continue
        code_context.append(
            f"--- FILE: {path} (matched: {', '.join(matched_kws[:5])}) ---\n{source}"
        )
    return "\n\n".join(code_context)


def ask_ai(user_speech_text: str, project_path: str) -> str:
    """Answer a Python coding question from the local codebase, streaming out
    loud one finished sentence at a time and never speaking raw code blocks.

    Uses the SQLite index for instant file lookups, then streams the LLM
    response through the non-blocking background audio thread.
    Returns the spoken sentences so the caller can also print/display them.
    """
    _load_models()
    keywords = [
        w for w in re.findall(r"\w+", str(user_speech_text or "").lower())
        if w not in {"how", "do", "i", "make", "add", "this", "the", "a", "to", "my",
                       "can", "you", "give", "me", "ideas", "implement", "feature"}
    ]
    codebase = get_indexed_context(project_path, keywords) if keywords else ""

    system_prompt = (
        "You are a fast, helpful Python coding assistant. "
        "Below is the relevant read-only code from the user's codebase (found via "
        "instant SQLite index lookups). Use it to answer questions about how to "
        "build or add new features. Keep spoken explanations concise. "
        "When you tell the user where to add code, name the exact file and the "
        "function or block it goes inside, and give a short copy-pasteable snippet. "
        "Never read raw code out loud.\n\n"
        f"{codebase}"
    )

    stream = _OPENAI.chat.completions.create(
        model=__import__("silva.commands.ollama_limits", fromlist=["performance"]).performance()["model"],  # always the small model
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_speech_text},
        ],
        stream=True,
    )

    sentence_buffer = ""
    spoken: list[str] = []
    for chunk in stream:
        token = chunk.choices[0].delta.content or ""
        print(token, end="", flush=True)
        sentence_buffer += token
        if any(punct in token for punct in [".", "!", "?", "\n"]):
            clean_line = sentence_buffer.strip()
            if clean_line and not clean_line.startswith("```"):
                speak_fast(clean_line)
                spoken.append(clean_line)
            sentence_buffer = ""
    if sentence_buffer.strip():
        clean_line = sentence_buffer.strip()
        if not clean_line.startswith("```"):
            speak_fast(clean_line)
            spoken.append(clean_line)
    return "\n".join(spoken)


def analyze_python_file(filepath: str):
    """Reads a Python file safely and lists its classes and functions using built-in AST.

    Returns (classes, functions, source).
    """
    import ast

    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        source = f.read()
    tree = ast.parse(source, filename=filepath)
    functions = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    classes = [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    return classes, functions, source


def inspect_codebase_readonly(project_path: str, keywords):
    """Instant read-only lookup via the SQLite index: returns up to three
    (filename, [function names]) matches that use any of the keywords, without
    walking the disk on every call."""
    if not keywords:
        return []
    found_parts = []
    keywords_lower = [str(k).lower() for k in keywords]
    # Fix B: newest-files-first so old update logs sink.
    matches = scan_newest_files_first(project_path, keywords_lower, limit=6)
    for path, _mtime, _kws in matches:
        symbols = get_symbols_for_file(path, db_path="custom_ai_brain.db")
        funcs = [s.name for s in symbols if s.kind == "function"]
        if funcs:
            found_parts.append((os.path.basename(path), funcs))
        if len(found_parts) >= 3:
            break
    return found_parts


def ask_pure_python_ai(user_speech_text: str, project_path: str) -> str:
    """Fast read-only, no-LLM answer: use the SQLite index for instant lookups,
    then list the matching file's classes and functions and tell you where to
    add your new feature. Speaks the reply out loud."""
    query = user_speech_text.lower()
    words = [w for w in re.findall(r"\w+", query) if w not in {
        "how", "do", "i", "make", "add", "this", "the", "a", "to", "my",
    }]

    # Instant lookup via the custom_brain SQLite index (Fix B: newest first).
    matches = scan_newest_files_first(project_path, words, limit=5)

    if not matches:
        reply = "I searched your codebase, but I did not find any existing files matching those keywords yet."
        print(reply)
        try:
            speak_fast(reply)
        except Exception:
            pass
        return reply

    top_file = matches[0][0]
    classes, functions, source = analyze_python_file(top_file)
    file_name = os.path.basename(top_file)

    spoken_reply = f"I found a match in {file_name}. "
    if functions:
        spoken_reply += f"It already has {len(functions)} functions, including {', '.join(functions[:3])}. "
    if "add" in query or "make" in query:
        target = functions[-1] if functions else "your imports"
        spoken_reply += f"To add your new feature, open {file_name} and define a new function right below {target}."

    print(f"\n[Top Match]: {top_file}")
    print(f"[Classes]: {classes}")
    print(f"[Functions]: {functions}")
    print(f"[AI Reply]: {spoken_reply}\n")
    try:
        speak_fast(spoken_reply)
    except Exception:
        pass
    return spoken_reply


def ask_my_custom_ai(user_speech_text: str, project_path: str) -> str:
    """Answer using your local learned memory first, then a read-only scan of
    your existing Python files, then speak the reply out loud."""
    words = set(re.findall(r"\w+", str(user_speech_text or "").lower())) - {
        "how", "do", "i", "make", "add", "this", "the", "a", "to", "my",
        "can", "you", "give", "me", "ideas",
    }

    response_parts: list[str] = []

    # Step A: your AI's own learned memory first
    learned = search_knowledge(user_speech_text)
    if learned:
        topic, idea, code = learned
        response_parts.append(f"From my memory on {topic}: {idea}")
        if code:
            print(f"\n--- SAVED CODE TEMPLATE ({topic}) ---\n{code}\n")

    # Step B: your existing files in read-only mode
    existing_code = inspect_codebase_readonly(project_path, words)
    if existing_code:
        file_name, funcs = existing_code[0]
        response_parts.append(
            f"In your project, {file_name} already has functions like "
            f"{', '.join(funcs[:3])}. You can import those directly instead of "
            f"writing them from scratch."
        )

    if not response_parts:
        reply = (
            f"I don't have a saved pattern for {' '.join(words)} yet, and none "
            f"of your files use those exact names. Tell me how you want it "
            f"structured and I will save it to my database."
        )
    else:
        reply = " ".join(response_parts)

    print(f"[AI]: {reply}")
    try:
        speak_fast(reply)
    except Exception:
        pass
    return reply


# Teach the AI a couple of reusable Python patterns once so it can recall them.
teach_ai(
    topic="hotkey listener",
    idea_text="Use the keyboard library to trigger a function when a specific key is pressed without blocking your main loop.",
    code_template="import keyboard\nkeyboard.add_hotkey('ctrl+shift+s', your_function)\nkeyboard.wait()",
)

teach_ai(
    topic="background thread",
    idea_text="Run a sensor or audio loop in a daemon thread so your main script stays responsive.",
    code_template="import threading\nthreading.Thread(target=your_loop, daemon=True).start()",
)
