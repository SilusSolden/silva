"""Silva finds real files, folders and code spots herself. No AI guessing.

The coding AI sometimes makes up file names (it said "conversation.py",
which does not exist; "conversation" is a folder). So for anything about
WHERE code is, Silva looks at your actual files:

  "where is talking_head.py"          -> the folder route, and a green highlight on it
  "where is conversation dot pie"     -> mishears like "dot pie / dot P / dot by" mean .py
  "where are the sleep phrases"       -> searches the code itself: wake.py, line 32,
                                         DEFAULT_SLEEP_PHRASES
  "find the file for the weather"     -> the best matching files
  "show me where that goes again"     -> highlights the last spot again

It also checks every AI answer: if the AI names a file that doesn't exist,
Silva says so and points at the closest real spot instead.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_SKIP_DIRS = {".git", ".git-backup", ".kilo", ".cursor", ".cptr", "__pycache__", "node_modules", "venv", ".venv", "fix_backups", "tests"}
_CODE_SUFFIXES = {".py", ".js", ".ts", ".json", ".html", ".css", ".lua", ".bat", ".md", ".txt", ".toml", ".yaml", ".yml"}
_INDEX: dict[str, tuple[float, list["Symbol"]]] = {}
_INDEX_LOCK = threading.Lock()
_FILES_CACHE: dict[str, tuple[float, list[Path], list[Path]]] = {}


@dataclass
class Symbol:
    name: str
    kind: str  # function, class, setting
    path: Path
    line: int
    end_line: int
    doc: str = ""


@dataclass
class Spot:
    path: Path
    root: Path
    line: int = 0
    end_line: int = 0
    what: str = ""  # e.g. "DEFAULT_SLEEP_PHRASES"
    is_folder: bool = False


# ---------------------------------------------------------------- the project's files

def _walk(root: Path) -> tuple[list[Path], list[Path]]:
    cached = _FILES_CACHE.get(str(root))
    if cached and time.time() - cached[0] < 60:
        return cached[1], cached[2]
    files: list[Path] = []
    folders: list[Path] = []
    if root.is_dir():
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
            for d in dirs:
                folders.append(Path(folder) / d)
            for name in names:
                path = Path(folder) / name
                if path.suffix.lower() in _CODE_SUFFIXES:
                    files.append(path)
    _FILES_CACHE[str(root)] = (time.time(), files, folders)
    return files, folders


def _symbols_for(path: Path) -> list[Symbol]:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    key = str(path)
    with _INDEX_LOCK:
        cached = _INDEX.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    found: list[Symbol] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                doc = (ast.get_docstring(node) or "").strip().split("\n")[0][:160]
                found.append(Symbol(node.name, kind, path, node.lineno, getattr(node, "end_lineno", node.lineno) or node.lineno, doc))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and getattr(node, "col_offset", 1) == 0:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        found.append(Symbol(target.id, "setting", path, node.lineno, getattr(node, "end_lineno", node.lineno) or node.lineno))
    with _INDEX_LOCK:
        _INDEX[key] = (mtime, found)
    return found


# ---------------------------------------------------------------- words

_PY_MISHEAR_RE = re.compile(
    r"\s*\b(?:dot|.)\s*(?:p\s*y|py|pie|pi|pee|p|by|bye|buy|pine|pay|pi why|pe why|python)\b", re.I
)
_STOP = {
    "where", "is", "the", "a", "an", "are", "my", "file", "files", "folder", "located", "exactly",
    "in", "detail", "tell", "me", "find", "locate", "show", "which", "what", "for", "of", "to", "do",
    "i", "put", "add", "go", "goes", "does", "it", "this", "that", "can", "you", "please", "silva",
    "code", "coding", "stuff", "thing", "things", "at", "on", "part", "spot", "place", "and", "how",
    "want", "make", "many", "more", "different", "new", "be", "able", "so", "like", "with", "get",
}
# Words people use for "a list of things she listens for".
_SYNONYMS = {
    "way": "phrase", "ways": "phrase", "say": "phrase", "saying": "phrase", "word": "phrase",
    "words": "phrase", "command": "phrase", "commands": "phrase", "trigger": "phrase",
    "triggers": "phrase", "phrases": "phrase", "phrase": "phrase", "asleep": "sleep", "nap": "sleep",
    "awake": "wake", "talk": "speech", "voice": "speech",
}


def fix_py_words(text: str) -> str:
    """'conversation dot pie' -> 'conversation.py'."""
    return _PY_MISHEAR_RE.sub(".py", str(text or ""))


def _stem(word: str) -> str:
    word = word.lower()
    for suffix in ("ing", "ed", "s"):
        if len(word) > 4 and word.endswith(suffix) and not word.endswith("ss"):
            return word[: -len(suffix)]
    return word


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9]+", fix_py_words(text).replace("_", " "))
    out = []
    for w in words:
        low = w.lower()
        if low in _STOP or len(low) < 2:
            continue
        out.append(_SYNONYMS.get(low, _stem(low)))
    return out


def _name_tokens(name: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").replace(".", " ")
    return {_stem(w) for w in spaced.split() if w}


# ---------------------------------------------------------------- finding things

def find_named(text: str, roots: list[Path]) -> list[Spot]:
    """Files or folders whose NAME matches what was asked ("talking_head.py", "conversation")."""
    fixed = fix_py_words(text).lower()
    wanted_files: list[str] = []
    for match in re.findall(r"([a-z0-9_\-]+(?:\s+[a-z0-9_\-]+){0,2})\.py\b", fixed):
        parts = match.split()
        # "talking head.py" -> try "head", "talking_head", "the_talking_head"
        for size in range(1, len(parts) + 1):
            wanted_files.append("_".join(parts[-size:]))
    words = _tokens(text)
    spots: list[Spot] = []
    for root in roots:
        files, folders = _walk(root)
        file_hits = [Spot(p, root) for p in files for w in wanted_files if p.stem.lower() == w]
        if file_hits:
            spots.extend(file_hits)
        else:
            spots.extend(Spot(f, root, is_folder=True) for f in folders for w in wanted_files if f.name.lower() == w)
        if not wanted_files and words:
            joined = "_".join(words)
            for path in files:
                if path.stem.lower() in {joined, "_".join(w for w in words)}:
                    spots.append(Spot(path, root))
            for folder in folders:
                if folder.name.lower() in set(words) | {joined}:
                    spots.append(Spot(folder, root, is_folder=True))
    unique: dict[str, Spot] = {}
    for spot in spots:
        unique.setdefault(str(spot.path), spot)
    return list(unique.values())


def close_names(text: str, roots: list[Path], limit: int = 3) -> list[Spot]:
    """Similar file names, for 'I don't see that file' moments."""
    fixed = fix_py_words(text).lower()
    wanted = re.findall(r"([a-z0-9_]{2,40})\.py\b", fixed) or _tokens(text)[:2]
    scored: list[tuple[float, Spot]] = []
    for root in roots:
        files, folders = _walk(root)
        for path in files:
            if path.suffix != ".py":
                continue
            ratio = max((difflib.SequenceMatcher(None, w, path.stem.lower()).ratio() for w in wanted), default=0)
            if any(w in path.stem.lower() for w in wanted):
                ratio += 0.3
            if ratio >= 0.6:
                scored.append((ratio, Spot(path, root)))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [spot for _r, spot in scored[:limit]]


def find_code_spot(question: str, roots: list[Path], limit: int = 3) -> list[Spot]:
    """Where in the code a feature lives: 'sleep phrases' -> wake.py, DEFAULT_SLEEP_PHRASES, line 32."""
    words = set(_tokens(question))
    if not words:
        return []
    scored: list[tuple[float, Spot]] = []
    for root in roots:
        files, _folders = _walk(root)
        for path in files:
            if path.suffix != ".py":
                continue
            file_words = _name_tokens(path.stem) | _name_tokens(path.parent.name)
            file_hit = len(words & file_words)
            for symbol in _symbols_for(path):
                name_hit = len(words & _name_tokens(symbol.name))
                if not name_hit:
                    continue
                doc_hit = len(words & {_stem(w) for w in re.findall(r"[a-zA-Z]+", symbol.doc)})
                score = name_hit * 3 + file_hit * 2 + doc_hit
                if symbol.kind == "setting" and name_hit >= 2:
                    score += 2  # lists of phrases/words are usually what people want to extend
                if symbol.name.startswith("_"):
                    score -= 0.5
                scored.append((score, Spot(path, root, symbol.line, symbol.end_line, symbol.name)))
    scored.sort(key=lambda item: item[0], reverse=True)
    picked: list[Spot] = []
    seen: set[str] = set()
    for _score, spot in scored:
        key = f"{spot.path}:{spot.what}"
        if key in seen:
            continue
        seen.add(key)
        picked.append(spot)
        if len(picked) >= limit:
            break
    return picked


def project_has_file(name: str, roots: list[Path]) -> bool:
    base = name.replace("\\", "/").split("/")[-1].lower()
    for root in roots:
        files, _ = _walk(root)
        if any(p.name.lower() == base for p in files):
            return True
    return False


def made_up_files(answer: str, roots: list[Path]) -> list[str]:
    """File names in an AI answer that don't exist anywhere in the project."""
    names = set(re.findall(r"[\w\-./\\]*?([A-Za-z0-9_\-]+\.py)\b", str(answer or "")))
    return sorted(n for n in names if not project_has_file(n, roots))


# ---------------------------------------------------------------- saying where

def route_words(spot: Spot) -> str:
    rel = spot.path.relative_to(spot.root)
    home = f"your {spot.root.name} folder"
    if spot.root.parent.name.lower() == "desktop":
        home += " on your Desktop"
    folders = list(rel.parts[:-1])
    if spot.is_folder:
        inside = ", then ".join(list(rel.parts))
        return f"In {home}, open {inside}"
    if not folders:
        return f"It's right in {home}: {rel.name}"
    return f"In {home}, open the folder {', then '.join(folders)}, and there's {rel.name}"


_WHERE_RE = re.compile(
    r"^(?:(?:can you |could you |please )?(?:tell me |show me )?(?:in detail )?(?:exactly )?"
    r"(?:where(?:'s| is| are| do i find| can i find| would i find| exactly is| exactly are|"
    r" do i (?:add|put|paste|change|edit|write)| should i (?:add|put|paste|change|edit|write)| does (?:it|this|that) go)|"
    r"find|locate|show me|highlight|point (?:me )?to|take me to|which (?:file|folder) (?:has|is|holds|contains)))\b",
    re.I,
)
_AGAIN_RE = re.compile(
    r"\b(?:show|highlight|point|bring)(?: me)?(?: (?:it|that|where (?:it|that) (?:goes|is)|the spot|the place))? again\b|"
    r"\bwhere was (?:it|that)\b|\bi (?:lost|can'?t find|cant find) (?:it|the spot|the file)\b",
    re.I,
)


def is_where_question(text: str) -> bool:
    said = re.sub(r"\s+", " ", str(text or "").strip().lower())
    said = re.sub(r"^(?:hey silva|silva|okay|ok|so|um|uh|all right|alright)[, ]+", "", said)
    if _AGAIN_RE.search(said):
        return True
    if not _WHERE_RE.search(said):
        return False
    if re.search(r"\bwhere (?:do|should|would|can) i (?:add|put|paste|change|edit|write|find)\b", said):
        return True
    fixed = fix_py_words(said)
    return bool(
        ".py" in fixed
        or re.search(r"\b(?:file|folder|function|script|code|setting|list|phrases?|words?|class|module)\b", fixed)
    )


def wants_again(text: str) -> bool:
    return bool(_AGAIN_RE.search(str(text or "").lower()))


# ---------------------------------------------------------------- "is this feature already in my code?"

_FEATURE_STOP = {
    "feature", "features", "codebase", "replicate", "own", "try", "here", "same", "time", "understand",
    "correctly", "learn", "describe", "well", "some", "there", "way", "your", "yours", "would", "could",
    "should", "them", "they", "then", "than", "also", "from", "about", "into", "when", "while", "just",
    "really", "need", "have", "has", "had", "will", "was", "were", "its", "out", "all", "any", "one",
    "implement", "build", "create", "write", "work", "works", "working", "help", "someth", "something",
    "whats", "what's", "tare", "are", "is", "been", "being", "know", "let", "lets", "got", "gonna",
    "phrase", "speech", "user", "able", "use", "using", "said", "tell", "show", "see", "look",
    "say", "her", "him", "his", "she", "set", "mode", "read", "control", "play", "open", "add", "make",
    "smart", "new", "thing", "own", "mine", "silva", "assistant", "ai", "agent", "everything", "anything",
    "change", "kinda", "kind", "located", "advance", "advanced", "modern", "there", "where", "like", "more",
}
_FEATURE_SYNONYMS = {
    "url": "link", "links": "link", "youtube": "video", "videos": "video", "clip": "video",
    "pop": "popup", "popups": "popup", "window": "popup", "dialog": "popup", "box": "popup",
    "pasting": "paste", "pasted": "paste", "pic": "image", "picture": "image", "photo": "image",
    "pictures": "image", "photos": "image", "img": "image", "mic": "microphone", "weather": "weather",
    "forecast": "weather", "timer": "timer", "alarm": "timer", "reminder": "reminder", "remind": "reminder",
    "song": "music", "songs": "music", "spotify": "music", "translat": "translate", "summar": "summary",
    "transcript": "transcript", "subtitle": "transcript", "caption": "transcript", "captions": "transcript",
    "cmd": "console", "terminal": "console", "powershell": "console", "consol": "console",
    "bat": "run", "launcher": "run", "startup": "run", "theme": "look", "style": "look", "colour": "color",
}


@dataclass
class FeatureMatch:
    path: Path
    root: Path
    score: float
    matched: list[str]
    summary: str  # what the file says it does (its own docstring)
    functions: list[tuple[str, int, str]]  # (name, line, first doc line) for the parts that match


def _feature_words(question: str) -> list[str]:
    words: list[str] = []
    for raw in re.findall(r"[a-zA-Z][a-zA-Z0-9']+", fix_py_words(question).replace("_", " ")):
        low = raw.lower().strip("'")
        if low in _STOP or low in _FEATURE_STOP or len(low) < 3:
            continue
        word = _FEATURE_SYNONYMS.get(low) or _FEATURE_SYNONYMS.get(_stem(low)) or _stem(low)
        if word in _FEATURE_STOP or word in _STOP:
            continue
        if word not in words:
            words.append(word)
    return words


def _module_doc(path: Path) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return ""
    return (ast.get_docstring(tree) or "").strip()


def find_existing_feature(question: str, roots: list[Path], limit: int = 4) -> list[FeatureMatch]:
    """Files that already do (part of) what's being asked for, best first.

    Looks at each file's name, what it says it does (its docstring) and its function names,
    so "paste a link in a popup and say what the video is about" finds link_box_popup.py
    and link_study.py instead of guessing.
    """
    words = _feature_words(question)
    if len(words) < 1:
        return []
    wanted = set(words)
    results: list[FeatureMatch] = []
    for root in roots:
        files, _folders = _walk(root)
        for path in files:
            if path.suffix != ".py" or path.name == "__init__.py":
                continue
            name_words = _name_tokens(path.stem)
            name_words |= {_FEATURE_SYNONYMS.get(w, w) for w in name_words}
            name_hit = wanted & name_words
            if not name_hit:
                continue  # the file's own name has to be about it
            doc = _module_doc(path)
            doc_words = {_FEATURE_SYNONYMS.get(_stem(w.lower()), _stem(w.lower())) for w in re.findall(r"[a-zA-Z]+", doc[:600])}
            doc_hit = wanted & doc_words
            symbols = [s for s in _symbols_for(path) if s.kind in {"function", "class"} and not s.name.startswith("_")]
            sym_hits: list[tuple[str, int, str]] = []
            sym_words: set[str] = set()
            for symbol in symbols:
                hit = wanted & {_FEATURE_SYNONYMS.get(w, w) for w in _name_tokens(symbol.name)}
                if hit:
                    sym_words |= hit
                    sym_hits.append((symbol.name, symbol.line, symbol.doc))
            matched = sorted(name_hit | doc_hit | sym_words, key=words.index)
            score = len(name_hit) * 3 + len(doc_hit) * 2 + min(len(sym_words), 2) * 0.5 + len(matched) * 0.5
            if path.parent.name in {"tests", "fix_backups"}:
                continue
            first = re.split(r"(?<=[.!?])\s", re.sub(r"\s+", " ", doc))[0][:200] if doc else ""
            results.append(FeatureMatch(path, root, score, matched, first, sym_hits[:4]))
    # One shared word (like "layout" in "planner_layout.py") isn't enough when the request
    # has several words: it needs two of them, or one in the file's name AND its description.
    if len(set(words)) >= 3:
        results = [m for m in results if len(m.matched) >= 2]
    results.sort(key=lambda m: m.score, reverse=True)
    best = results[0].score if results else 0
    return [m for m in results if m.score >= max(4.0, best * 0.45)][:limit]


def feature_exists_words(matches: list[FeatureMatch], question: str) -> tuple[str, list[str]]:
    """('yes' | 'partly' | 'no', words from the request nothing covers yet)."""
    words = _feature_words(question)
    if not matches:
        return "no", words
    covered = set()
    for match in matches:
        covered |= set(match.matched)
    missing = [w for w in words if w not in covered]
    share = len(covered) / max(1, len(set(words)))
    if share >= 0.7:
        return "yes", missing
    return "partly", missing
