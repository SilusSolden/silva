"""Walk a beginner through code changes, one safe step at a time.

The AI only suggests the code. Silva does the careful part herself:
  - finds the REAL file on your PC, even if it's several folders deep,
    and tells you every folder to open, in order
  - finds the REAL line number of the spot, so you can jump straight to it
  - fixes the spaces in front of the code (indentation) so it lines up
    with the code around it. Wrong spaces are the #1 thing that breaks Python.
  - removes code-box labels like "python" or ``` so they never get pasted
  - copies the code for you, so you only press Ctrl+V
  - after you paste and save, she CHECKS the file. If something's wrong
    she tells you exactly what and where, and can undo it for you.
  - keeps a backup of every file before each step

Say during a walkthrough:
  "next" / "done" / "got it"     -> she checks your paste, then the next step
  "repeat"                        -> this step again
  "where does it go"              -> just the directions again
  "open the file"                 -> opens the file at the right line for you
  "paste it for me"               -> she puts it in, checks it, and undoes it if it breaks
  "undo that" / "put it back"     -> restores the file from before this step
  "go back" / "step 3"            -> move around
  "copy it again" / "read the code" / "show all steps" / "stop the steps"
"""

from __future__ import annotations

import difflib
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path

STEPS_IDLE_SECONDS = 30 * 60  # forget the walkthrough after 30 quiet minutes

STEP_FORMAT_RULES = (
    "When the answer involves adding or changing code in a file, give the changes as numbered steps "
    "in exactly this format, one small code block per step, and nothing between the steps:\n"
    "STEP 1: one plain sentence saying what this step does and why, for a beginner\n"
    "FILE: the file path relative to the project folder, exactly as written in the PROJECT MAP "
    "(or NEW FILE: folder/name.py when the file does not exist yet)\n"
    "FIND: one exact line that already exists in that file, copied character for character from the "
    "file contents you were shown (or START OF FILE or END OF FILE)\n"
    "PLACE: AFTER or BEFORE or REPLACE\n"
    "```python\n# only the lines to paste for this step\n```\n"
    "Rules: never invent a file or a line that is not in what you were shown. Put each new import "
    "at the top of the file in its own step. Write code with correct Python indentation relative to "
    "itself; Silva lines it up with the file. Keep each step small (1 to 15 lines). "
    "To add to an existing class, give ONLY the new method and use FIND with a line inside that class; never "
    "rewrite a whole existing class or function you weren't asked to change, never add example usage or "
    "if __name__ == '__main__' blocks, and never import a silva module that isn't in the PROJECT MAP. "
    "After the steps, add one sentence on how to test it. Keep any code you write LIGHT on the PC: no busy "
    "loops (sleep inside loops), no extra threads or background work unless it's needed, small buffers, and "
    "nothing that keeps the CPU or graphics card busy."
)


@dataclass
class CodeStep:
    number: int
    what: str
    file: str
    find: str
    place: str
    code: str
    new_file: bool = False
    # Filled in by locate_step() from the real files on this PC:
    path: Path | None = None
    root: Path | None = None
    line_no: int = 0  # 1-based line of FIND in the real file
    find_found: bool = False
    paste_code: str = ""  # code with the right indentation for that spot
    notes: list[str] = field(default_factory=list)
    end_line: int = 0  # for REPLACE_DEF: last line of the function/class being replaced


_STEP_RE = re.compile(r"^\s*(?:#+\s*)?(?:\*\*)?\s*STEP\s*(\d+)\s*[:.)-]\s*(.*?)(?:\*\*)?\s*$", re.I | re.M)
_FIELD_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(NEW FILE|FILE|FIND|PLACE)(?:\*\*)?\s*:\s*(.*?)\s*$", re.I | re.M)
_CODE_RE = re.compile(r"```[\w+#.-]*[ \t]*\r?\n(.*?)```", re.S)
_LABEL_LINE_RE = re.compile(r"^\s*(?:```[\w+#-]*|python3?|py|javascript|bash|powershell)\s*$", re.I)


_MAIN_RE = re.compile(r"^if\s+__name__\s*==\s*['\"]__main__['\"]\s*:")
_PATH_COMMENT_RE = re.compile(r"^\s*#\s*[\w./\\-]+\.py\s*$")


def clean_code(code: str) -> str:
    """Remove pasted code-box labels and fix tabs, so nothing stray gets into a file.
    Also drops a '# silva/x.py' file-name comment on top and 'Example usage' /
    if __name__ == '__main__' demo blocks (examples for you, not part of the feature)."""
    lines = [l.replace("\t", "    ").rstrip() for l in str(code or "").replace("\r\n", "\n").split("\n")]
    lines = [l for l in lines if not _LABEL_LINE_RE.match(l)]
    while lines and (not lines[0].strip() or _PATH_COMMENT_RE.match(lines[0])):
        lines.pop(0)
    cut = next((i for i, line in enumerate(lines) if _MAIN_RE.match(line)), None)
    if cut is not None:
        lines = lines[:cut]
    while lines and (not lines[-1].strip() or re.match(r"^\s*#\s*example", lines[-1], re.I)):
        lines.pop()
    return "\n".join(lines)


def parse_steps(answer: str) -> list[CodeStep]:
    """Pull STEP / FILE / FIND / PLACE / code blocks out of the tutor's answer."""
    text = str(answer or "")
    starts = list(_STEP_RE.finditer(text))
    steps: list[CodeStep] = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        block = text[match.end():end]
        fields = {name.upper(): value.strip().strip("`") for name, value in _FIELD_RE.findall(block)}
        code_match = _CODE_RE.search(block)
        code = clean_code(code_match.group(1)) if code_match else ""
        if not code:
            continue
        if not (fields.get("FILE") or fields.get("NEW FILE")):
            continue  # a heading like "Step 1: ..." without a FILE line is not a real step
        place = (fields.get("PLACE") or "AFTER").upper()
        place = "REPLACE" if "REPLACE" in place else "BEFORE" if "BEFORE" in place else "AFTER"
        steps.append(
            CodeStep(
                number=len(steps) + 1,
                what=match.group(2).strip().strip("*").strip(),
                file=(fields.get("NEW FILE") or fields.get("FILE") or "").strip().strip("\"'"),
                find=fields.get("FIND", ""),
                place=place,
                code=code,
                new_file="NEW FILE" in fields,
            )
        )
    return steps


_LOOSE_STEP_RE = re.compile(r"(?im)^\s*(?:#+\s*)?(?:\*\*)?\s*step\s*(\d+)\s*[:.)-]?\s*(.*?)(?:\*\*)?\s*$")
_PATH_RE = re.compile(r"([\w./\\-]+\.py)\b")


def parse_steps_loose(answer: str) -> list[CodeStep]:
    """For answers that didn't use the exact format: 'Step 1: ...' + a file name + a code block.
    Steps with no file name are left out (Silva never guesses a file)."""
    text = str(answer or "")
    starts = list(_LOOSE_STEP_RE.finditer(text))
    blocks = []
    if starts:
        for index, match in enumerate(starts):
            end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
            blocks.append((match.group(2).strip().strip("*:") or f"Step {index + 1}", text[match.end():end], match.group(0)))
    else:
        # No "Step" headings: each code block is a step, with the text just above it.
        last = 0
        for match in _CODE_RE.finditer(text):
            blocks.append(("Add this code", text[last:match.end()], ""))
            last = match.end()
    steps: list[CodeStep] = []
    for what, block, heading in blocks:
        code_match = _CODE_RE.search(block)
        if not code_match:
            continue
        code = clean_code(code_match.group(1))
        if not code.strip():
            continue
        raw_first = code_match.group(1).strip().split("\n", 1)[0]
        paths = _PATH_RE.findall(heading + " " + block[: code_match.start()]) or _PATH_RE.findall(raw_first)
        if not paths:
            continue
        fields = {name.upper(): value.strip().strip("`") for name, value in _FIELD_RE.findall(block)}
        place = (fields.get("PLACE") or "AFTER").upper()
        steps.append(
            CodeStep(
                number=len(steps) + 1,
                what=re.sub(r"\s+", " ", what)[:120],
                file=paths[-1].replace("\\", "/").strip("`'\""),
                find=fields.get("FIND", ""),
                place="REPLACE" if "REPLACE" in place else "BEFORE" if "BEFORE" in place else "AFTER",
                code=code,
            )
        )
    return steps


# ---------------------------------------------------------------- finding the real spot

_SKIP_DIRS = {".git", ".git-backup", ".kilo", ".cursor", ".cptr", "__pycache__", "node_modules", "venv", ".venv", "fix_backups"}


def _find_file(rel: str, roots: list[Path]) -> tuple[Path | None, Path | None]:
    """Turn 'silva/conversation/talking_head.py' (or just the name) into the real file."""
    rel = rel.replace("\\", "/").strip("/ ")
    if not rel:
        return None, None
    for root in roots:
        candidate = root / rel
        if candidate.is_file():
            return candidate, root
    name = rel.split("/")[-1].lower()
    matches: list[tuple[int, Path, Path]] = []
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
            for file_name in files:
                if file_name.lower() == name:
                    path = Path(folder) / file_name
                    tail = str(path.relative_to(root)).replace("\\", "/").lower()
                    score = sum(1 for part in rel.lower().split("/") if part in tail.split("/"))
                    matches.append((score, path, root))
    if not matches:
        return None, None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1], matches[0][2]


def _new_file_target(rel: str, roots: list[Path]) -> tuple[Path | None, Path | None]:
    rel = rel.replace("\\", "/").strip("/ ")
    if not rel or not roots:
        return None, None
    return roots[0] / rel, roots[0]


def _locate_line(lines: list[str], find: str) -> tuple[int, bool]:
    """1-based line number of FIND, using a close match if the AI changed it slightly."""
    wanted = find.strip()
    if not wanted:
        return 0, False
    for number, line in enumerate(lines, start=1):
        if line.strip() == wanted:
            return number, True
    best, best_ratio = 0, 0.0
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        ratio = difflib.SequenceMatcher(None, line.strip(), wanted).ratio()
        if ratio > best_ratio:
            best, best_ratio = number, ratio
    return (best, True) if best_ratio >= 0.85 else (0, False)


def _indent_unit(lines: list[str]) -> str:
    for line in lines:
        match = re.match(r"^( +)\S", line)
        if match and len(match.group(1)) in (2, 4):
            return " " * len(match.group(1))
    return "    "


def _target_indent(lines: list[str], index: int, place: str) -> str:
    """How many spaces the pasted code needs at that spot."""
    line = lines[index]
    indent = re.match(r"^\s*", line).group(0).replace("\t", "    ")
    if place == "AFTER" and line.rstrip().endswith(":"):
        return indent + _indent_unit(lines)  # inside the block that line opens
    if place == "AFTER":
        # After the last line of a block: line up with the next real line if it is deeper.
        for nxt in lines[index + 1:]:
            if nxt.strip():
                nxt_indent = re.match(r"^\s*", nxt).group(0).replace("\t", "    ")
                return nxt_indent if len(nxt_indent) > len(indent) else indent
    return indent


def _reindent(code: str, indent: str) -> str:
    body = textwrap.dedent(code)
    return "\n".join((indent + l) if l.strip() else "" for l in body.split("\n"))


def _existing_definition(step: CodeStep, lines: list[str]) -> tuple[int, int, int] | None:
    """(start line, end line, indent) of the function/class this code is a new version of."""
    import ast

    try:
        new_tree = ast.parse(textwrap.dedent(step.code))
    except SyntaxError:
        return None
    defs = [n for n in new_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    others = [n for n in new_tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom))]
    if not defs or others:
        return None
    try:
        old_tree = ast.parse("\n".join(lines))
    except SyntaxError:
        return None
    found: list[tuple[int, int, int]] = []
    wanted = {d.name for d in defs}
    for node in ast.walk(old_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in wanted:
            start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            found.append((start, int(getattr(node, "end_lineno", node.lineno) or node.lineno), node.col_offset))
    if len(defs) == 1 and len(found) == 1:
        new_def = defs[0]
        if isinstance(new_def, ast.ClassDef):
            old_node = next(
                n for n in ast.walk(old_tree)
                if isinstance(n, ast.ClassDef) and n.name == new_def.name
            )
            old_methods = {n.name for n in old_node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            new_methods = {n.name for n in new_def.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            if old_methods and len(old_methods & new_methods) < len(old_methods) * 0.6:
                # The "new" class would throw away most of the real one (the AI made up its own version).
                step.notes.append("rewrites_class")
                return None
        return found[0]
    if found:
        step.notes.append("two_copies")  # several functions at once, or the name is used twice: don't guess
    return None


def locate_step(step: CodeStep, roots: list[Path]) -> CodeStep:
    """Check the AI's step against the real files and prepare safe paste code."""
    if step.new_file:
        step.path, step.root = _new_file_target(step.file, roots)
        if step.path is not None and step.path.exists():
            step.new_file = False  # it exists after all; add to the end instead
            step.find = step.find or "END OF FILE"
        else:
            step.paste_code = textwrap.dedent(step.code)
            return step
    if not step.path:
        step.path, step.root = _find_file(step.file, roots)
    if step.path is None:
        step.notes.append("missing_file")
        step.paste_code = textwrap.dedent(step.code)
        return step
    try:
        lines = step.path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    same = _existing_definition(step, lines)
    if same is not None:
        # The code is a new version of a function/class that's ALREADY in the file:
        # swap that one out instead of adding a second copy (a second copy silently
        # replaces the first one and breaks things, like engine.py did).
        start, end, col = same
        step.place, step.line_no, step.end_line, step.find_found = "REPLACE_DEF", start, end, True
        step.find = lines[start - 1].strip()
        step.paste_code = _reindent(textwrap.dedent(step.code), " " * col)
        return step
    if "two_copies" in step.notes:
        step.notes.append("missing_line")
        step.paste_code = textwrap.dedent(step.code)
        return step
    upper = step.find.upper()
    if not step.find or "END OF FILE" in upper:
        step.line_no, step.find_found = len(lines), True
        step.place = "END"
        step.paste_code = textwrap.dedent(step.code)
    elif "START OF FILE" in upper or "TOP OF FILE" in upper:
        step.line_no, step.find_found = 1, True
        step.place = "START"
        step.paste_code = textwrap.dedent(step.code)
    else:
        step.line_no, step.find_found = _locate_line(lines, step.find)
        if step.find_found:
            indent = _target_indent(lines, step.line_no - 1, step.place)
            step.paste_code = _reindent(step.code, indent)
            step.find = lines[step.line_no - 1].strip()  # use the real line text
        else:
            step.notes.append("missing_line")
            step.paste_code = textwrap.dedent(step.code)
    return step


# ---------------------------------------------------------------- clipboard / editor

def copy_to_clipboard(text: str) -> bool:
    """Put text on the Windows clipboard so you can paste it with Ctrl+V."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    cf_unicodetext, gmem_moveable = 13, 0x0002
    data = str(text).replace("\r\n", "\n").replace("\n", "\r\n")
    raw = data.encode("utf-16-le") + b"\x00\x00"
    for _attempt in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(gmem_moveable, len(raw))
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, raw, len(raw))
        kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(cf_unicodetext, handle))
    finally:
        user32.CloseClipboard()


def open_in_editor(path: Path, line: int = 0) -> str:
    """Open the file at the line. VS Code jumps to the line; Notepad just opens it."""
    code = shutil.which("code") or shutil.which("code.cmd")
    if code:
        try:
            target = f"{path}:{max(1, line)}" if line else str(path)
            subprocess.Popen([code, "--goto", target], shell=False)
            return "vscode"
        except OSError:
            pass
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
        return "default"
    except (AttributeError, OSError):
        return ""


# ---------------------------------------------------------------- checking a file

_FILE_LABEL_RE = re.compile(r"(?m)^[ \t]*(?:```[\w+#-]*|python3?|javascript|bash|powershell)[ \t]*\r?$")


def check_file(path: Path) -> tuple[bool, str, int]:
    """(ok, plain-English problem, line). Python files are test-compiled, nothing is run."""
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False, "I couldn't open the file. Is it saved?", 0
    label = _FILE_LABEL_RE.search(source)
    if label:
        line = source.count("\n", 0, label.start()) + 1
        return False, f"line {line} just says {label.group(0).strip() or 'three backticks'}. That came from a code box. Delete that line", line
    if path.suffix.lower() != ".py":
        return True, "", 0
    try:
        compile(source, str(path), "exec")
    except SyntaxError as exc:
        line = int(exc.lineno or 0)
        message = str(exc.msg or "a typing mistake")
        plain = {
            "unexpected indent": "that line has too many spaces in front of it",
            "expected an indented block": "the line after a colon needs to be pushed in with spaces",
            "unindent does not match any outer indentation level": "the spaces in front of that line don't line up with the lines above",
            "invalid syntax": "something on that line isn't valid Python, maybe a missing bracket, quote or colon",
        }
        for key, value in plain.items():
            if message.startswith(key):
                message = value
                break
        return False, f"on line {line}, {message}", line
    return True, "", 0


# ---------------------------------------------------------------- speaking a step

def _folder_directions(step: CodeStep) -> str:
    if step.path is None or step.root is None:
        return f"I couldn't find {step.file or 'that file'} on your PC, so check the name on screen"
    rel = step.path.relative_to(step.root)
    folders = list(rel.parts[:-1])
    home = f"your {step.root.name} folder"
    if step.root.parent.name.lower() == "desktop":
        home += " on your Desktop"
    if not folders:
        return f"In {home}, {'make' if step.new_file else 'open'} the file {rel.name}"
    route = ", then ".join(folders)
    return f"In {home}, open the folder {route}, and {'in there make' if step.new_file else 'open'} the file {rel.name}"


def _lead_words(line: str) -> str:
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", line)[:4]
    return " ".join(w.replace("_", " ") for w in words)


def describe_step(step: CodeStep, total: int, *, copied: bool) -> str:
    head = f"Step {step.number} of {total}. {step.what.rstrip('.')}."
    clip = "I already copied the code" if copied else "The code is on your screen"
    where = _folder_directions(step) + ". Or say open the file and I'll open it for you."
    if step.new_file:
        return (
            f"{head} This is a new file. {where} To make it: right-click an empty spot in that folder, "
            f"choose New, then Text Document, and name it {step.path.name if step.path else step.file}. "
            f"If Windows asks about changing the ending, click Yes. Open it, press Control V, then Control S to save. "
            f"Or say make the file for me. Then say next and I'll check it."
        )
    if "missing_file" in step.notes:
        return f"{head} {where}. I won't guess, so ask me again and name the file, or say skip it."
    if "missing_line" in step.notes:
        return (
            f"{head} {where}. I couldn't find the line the AI pointed at, so it may have guessed wrong. "
            "Say skip it, or ask me again so I can look closer. I won't make you paste into the wrong spot."
        )
    if step.place == "END":
        action = (
            "Press Control End to go to the very bottom. Press Enter to make an empty line, "
            "press Shift Home then Backspace so the cursor is all the way at the left, then press Control V."
        )
    elif step.place == "START":
        action = (
            "Press Control Home to go to the very top. Press Enter, then the Up arrow, so you're on an empty "
            "first line, then press Control V."
        )
    else:
        jump = f"Press Control G, type {step.line_no}, and press Enter. That's the line that starts with {_lead_words(step.find)}."
        if step.place == "AFTER":
            action = (
                f"{jump} Press End, then Enter to make a new line under it. Press Shift Home, then Backspace, "
                "so nothing is in front of the cursor. Then press Control V."
            )
        elif step.place == "BEFORE":
            action = (
                f"{jump} Press Home until the cursor is all the way at the left, press Enter, then the Up arrow. "
                "You're now on an empty line above it. Press Control V."
            )
        else:
            action = f"{jump} Press Home twice, then Shift End to select the whole line, then press Control V to replace it."
    return (
        f"{head} {where} {action} {clip}, and I already put the right spaces in front of it, "
        "so don't add or remove any. Save with Control S, then say next and I'll check it for you."
    )


def print_step(step: CodeStep, total: int) -> None:
    where = str(step.path) if step.path else f"{step.file} (not found on this PC)"
    if step.place in {"END", "START"}:
        spot = "very bottom of the file" if step.place == "END" else "very top of the file"
    elif step.new_file:
        spot = "new file"
    else:
        spot = f"{step.place.lower()} line {step.line_no}:  {step.find}" if step.find_found else f"(line not found: {step.find})"
    print(
        f"\n=== Step {step.number} of {total}: {step.what}\n"
        f"File:  {where}\n"
        f"Spot:  {spot}\n"
        f"--- code to paste (spaces already correct) ---\n{step.paste_code}\n"
        f"----------------------------------------------\n",
        flush=True,
    )


# ---------------------------------------------------------------- the spot, in plain text (no animation)

_NOTE_PROC: dict = {"proc": None}


def open_note() -> bool:
    """Open the last note in Notepad (only when you ask)."""
    path = note_path()
    if not path.exists():
        return False
    return show_text_note(path.read_text(encoding="utf-8", errors="replace"), open_it=True) is not None


def note_path() -> Path:
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "code_tutor" / "WHERE_TO_PASTE.txt"


def _nearby_lines(path: Path, line_no: int, place: str, before: int = 4, after: int = 4) -> list[str]:
    """The lines around the spot, with an arrow showing exactly where the paste goes."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if not lines:
        return ["   (the file is empty: paste on line 1)"]
    if place == "END":
        line_no, place = len(lines), "AFTER"
    elif place == "START":
        line_no, place = 1, "BEFORE"
    if not (1 <= line_no <= len(lines)):
        return []
    marker = "   >>>>>>>>>>  PASTE YOUR CODE HERE  <<<<<<<<<<"
    out: list[str] = []
    start, end = max(1, line_no - before), min(len(lines), line_no + after)
    for number in range(start, end + 1):
        if number == line_no and place == "BEFORE":
            out.append(marker + f"   (new line ABOVE line {line_no})")
        text = lines[number - 1].replace("\t", "    ")
        flag = "   <== this line" if number == line_no else ""
        if number == line_no and place == "REPLACE":
            flag = "   <== REPLACE this whole line with your code"
        out.append(f"{number:>6} | {text[:110]}{flag}")
        if number == line_no and place == "AFTER":
            out.append(marker + f"   (new line BELOW line {line_no})")
    return out


def step_note_text(step: CodeStep, total: int, *, copied: bool) -> str:
    rule = "-" * 60
    lines = [f"STEP {step.number} OF {total}:  {step.what}", "=" * 60, ""]
    if step.path is None:
        lines += [f"FILE:  {step.file}  (NOT FOUND on this PC - don't guess, ask Silva again)", ""]
    else:
        lines += [
            "1) OPEN THIS FILE:",
            f"     {step.path}",
            f"     How to get there: {_folder_directions(step)}.",
            "",
        ]
    if step.new_file:
        lines += [
            "2) THIS IS A NEW FILE. Make it in that folder:",
            "     right-click an empty spot > New > Text Document,",
            f"     name it  {step.path.name if step.path else step.file}  (click Yes if Windows asks about the ending).",
            "",
        ]
    elif step.path is not None and "missing_line" not in step.notes:
        place = step.place
        if place == "END":
            how = "Press Ctrl+End to go to the very bottom of the file."
        elif place == "START":
            how = "Press Ctrl+Home to go to the very top of the file."
        else:
            how = f"Press Ctrl+G, type {step.line_no}, press Enter."
        lines += ["2) GO TO THE SPOT:", f"     {how}", "", "   This is what it looks like there:", ""]
        lines += _nearby_lines(step.path, step.line_no, place) or ["     (couldn't read the file)"]
        lines.append("")
    else:
        lines += ["2) I COULDN'T FIND THE EXACT LINE. Don't paste yet: say skip it, or ask Silva again.", ""]
    lines += [
        "3) THE CODE TO PASTE" + ("  (already copied - just press Ctrl+V):" if copied else ":"),
        "   The spaces in front are already right. Don't add or remove any.",
        rule,
        step.paste_code.rstrip() or "(no code)",
        rule,
        "",
        "4) SAVE with Ctrl+S, then say \"next\" and Silva checks it.",
        "",
        "Other things you can say: \"repeat\", \"open the file\", \"paste it for me\", \"undo that\", \"skip it\", \"stop the steps\".",
    ]
    return "\r\n".join(lines) + "\r\n"


def show_text_note(text: str, *, open_it: bool = False) -> Path | None:
    """Write the note (always the SAME file, so nothing piles up on the drive).

    Notepad only opens when you ask how to do it yourself ("how do I add it myself",
    "show me where to paste it", "open the note"). Closes the note Silva opened last
    time first, so windows don't pile up. Turn it off in config.json: "code_step_note": false
    """
    try:
        from silva.config import load_config, running_under_tests

        if not bool(load_config().get("code_step_note", True)):
            return None
        path = note_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
        if not open_it or running_under_tests() or sys.platform != "win32":
            return path
        old = _NOTE_PROC.get("proc")
        if old is not None and old.poll() is None:
            try:
                old.terminate()
            except OSError:
                pass
        _NOTE_PROC["proc"] = subprocess.Popen(["notepad.exe", str(path)])
        return path
    except Exception:
        return None


# ---------------------------------------------------------------- backups and doing it for you

def _backup_dir() -> Path:
    from silva.config import CONFIG_DIR

    folder = CONFIG_DIR / "code_tutor" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    try:  # keep only the newest 40 backups so they don't pile up
        old = sorted(folder.glob("*"), key=lambda p: p.stat().st_mtime)[:-40]
        for path in old:
            path.unlink(missing_ok=True)
    except OSError:
        pass
    return folder


def _remember_original(assistant, step: CodeStep) -> None:
    store = getattr(assistant, "_code_step_backups", None)
    if store is None:
        store = assistant._code_step_backups = {}
    if step.number in store or step.path is None:
        return
    if step.path.exists():
        content = step.path.read_bytes()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            (_backup_dir() / f"{stamp}_step{step.number}_{step.path.name}").write_bytes(content)
        except OSError:
            pass
        store[step.number] = content
    else:
        store[step.number] = None  # the file didn't exist; undo deletes it


def undo_step(assistant, step: CodeStep) -> bool:
    store = getattr(assistant, "_code_step_backups", {}) or {}
    if step.number not in store or step.path is None:
        return False
    original = store[step.number]
    try:
        if original is None:
            if step.path.exists():
                step.path.unlink()
        else:
            step.path.write_bytes(original)
    except OSError:
        return False
    return True


def _newline_of(raw: bytes) -> str:
    return "\r\n" if b"\r\n" in raw else "\n"


def paste_for_you(step: CodeStep) -> tuple[bool, str]:
    """Insert the code at the spot, check the file, and put it back if it breaks."""
    if step.path is None:
        return False, "I don't know which file this goes in."
    if step.new_file:
        step.path.parent.mkdir(parents=True, exist_ok=True)
        step.path.write_text(step.paste_code + "\n", encoding="utf-8")
        ok, problem, _ = check_file(step.path)
        if not ok:
            step.path.unlink()
            return False, f"The new file had a problem, {problem}, so I didn't keep it."
        return True, f"I made {step.path.name} and checked it."
    if not step.find_found:
        return False, "I couldn't find the right spot, so I didn't change anything."
    raw = step.path.read_bytes()
    newline = _newline_of(raw)
    text = raw.decode("utf-8", errors="replace")
    lines = text.split(newline) if newline in text else text.split("\n")
    new_lines = step.paste_code.split("\n")
    index = step.line_no - 1
    if step.place == "END":
        while lines and lines[-1] == "":
            lines.pop()
        gap = ["", ""] if re.match(r"\s*(?:def|class|async def|@)\b", step.paste_code) else [""]
        lines += gap + new_lines + [""]
    elif step.place == "START":
        lines = new_lines + lines
    elif step.place == "AFTER":
        lines[index + 1:index + 1] = new_lines
    elif step.place == "BEFORE":
        lines[index:index] = new_lines
    elif step.place == "REPLACE_DEF":
        lines[index:step.end_line] = new_lines
    else:
        lines[index:index + 1] = new_lines
    step.path.write_bytes(newline.join(lines).encode("utf-8"))
    ok, problem, _ = check_file(step.path)
    if not ok:
        step.path.write_bytes(raw)
        return False, f"When I tried it, {problem}, so I put the file back the way it was. The AI's code may be wrong; ask me again."
    where = f"after line {step.line_no}" if step.place == "AFTER" else f"at line {step.line_no}"
    if step.place == "REPLACE_DEF":
        where = f"in place of the old {step.find.split('(')[0].replace('def ', '').replace('class ', '').strip(':')} at line {step.line_no}"
    if step.place in {"END", "START"}:
        where = "at the bottom" if step.place == "END" else "at the top"
    return True, f"Done. I put it in {step.path.name} {where} and checked it. No problems."


def _pasted(step: CodeStep) -> bool:
    if step.path is None or not step.path.exists():
        return False
    try:
        text = step.path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    first = next((l.strip() for l in step.paste_code.split("\n") if l.strip()), "")
    return bool(first) and first in text


# ---------------------------------------------------------------- placing a whole feature (only when you say so)

_PLACE_ALL = {
    "place them all", "place it all", "place all of them", "place all the steps", "place all steps",
    "put them all in", "put it all in", "put all of it in", "put all the code in", "put all the steps in",
    "add them all", "add it all", "add all the steps", "add all of it", "place the code", "place everything",
    "do all the steps", "do all of them", "do them all", "place the feature", "put the feature in",
    "place them for me", "put them in for me", "place it for me", "place all of it",
}
_REMOVE_ALL = {
    "remove that change", "remove the change", "remove that", "remove it", "delete that change", "delete the change",
    "delete that", "delete it", "undo everything", "undo all", "undo all of it", "undo the whole thing",
    "take it out", "take it all out", "take that out", "remove it all", "remove all of it", "remove the feature",
    "delete the feature", "i don't like it", "i dont like it", "i don't like that", "i dont like that",
    "start over", "lets start over", "let's start over", "scrap it", "scrap that", "get rid of it", "get rid of that",
}
_PLACE_RE = re.compile(
    r"^(?:can you |could you |please |now |ok |okay |go ahead and |just )*"
    r"(?:place|put|insert|add|paste|write)\s+(?:them|it|that|this|the code|all the code|all of it|everything|all|"
    r"the steps|all the steps|the feature|the changes|those|these)\b"
    r"(?:\s+(?:in|into|for me|in the right spots?|in the right places?|where (?:it|they) goes?|the way you said|like you said|"
    r"in (?:my|the) (?:code|files?)|now|please|all|too))*[.!]*$"
)


def is_place_request(said: str) -> bool:
    """'place them all', 'can you place them for me in the right spots', 'place it the way you said'."""
    line = " ".join(str(said or "").lower().replace("?", "").split())
    if re.search(r"\b(?:how do i|how can i|myself|show me)\b", line):
        return False  # they want to do it themselves
    return bool(_PLACE_RE.match(line))


_START_OVER = re.compile(r"\b(?:start over|something (?:more|better|else)|more advanced|advanced|different)\b")


def _diff_text(path: Path, before: bytes | None) -> str:
    try:
        after = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        after = []
    old = (before or b"").decode("utf-8", errors="replace").splitlines()
    diff = difflib.unified_diff(old, after, fromfile=f"{path.name} (before)", tofile=f"{path.name} (now)", lineterm="", n=2)
    return "\n".join(list(diff)[:200])


def _explain_placed(assistant, placed: list[CodeStep]) -> tuple[str, str]:
    """(short spoken explanation, full text for the note) of what the placed code does."""
    intro = re.sub(r"```.*?```", " ", str(getattr(assistant, "_code_steps_intro", "") or ""), flags=re.S)
    intro = re.sub(r"[#*`>]+", " ", intro)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(intro.split())) if len(s.strip()) > 3]
    filler = re.compile(r"^(?:sure|okay|ok|certainly|of course|great|alright|absolutely|let'?s (?:break|start|look|go)|here'?s how)\b", re.I)
    sentences = [x for x in sentences if not filler.match(x)] or sentences
    what_it_does = " ".join(sentences[:3])
    step_lines = []
    for step in placed:
        where = f"{step.path.name}" + (f", line {step.line_no}" if step.line_no and not step.new_file else "")
        what = re.sub(r"\s*(?:in|to|inside)?\s*`?[\w./\\-]+\.py`?", "", step.what).strip(" .:-") or "a change"
        step_lines.append(f"{what[0].lower() + what[1:]} ({where})")
    spoken = what_it_does or "Here's what it adds."
    if step_lines:
        spoken += " In short: " + "; then ".join(step_lines[:4]) + "."
    note = [
        "WHAT I PLACED, AND WHAT IT DOES",
        "=" * 60,
        "",
        "Your request: " + str(getattr(assistant, "_code_steps_question", "") or ""),
        "",
        "What it does:",
        "  " + (" ".join(sentences) or "(the AI didn't give a description)"),
        "",
        "Each step:",
    ]
    for step in placed:
        note.append(f"  {step.number}. {step.what}")
        note.append(f"     in {step.path}" + (f" at line {step.line_no}" if step.line_no and not step.new_file else ""))
    note += [
        "",
        "Nothing is running yet. Say UPDATE when you want to try it.",
        "Don't like it? Say REMOVE THAT CHANGE and every file goes back exactly how it was.",
        "",
        "EXACT CHANGES (- removed, + added):",
    ]
    return spoken, "\r\n".join(note)


def _made_up_imports(code: str, roots: list[Path]) -> list[str]:
    """'from silva.gui.panel import Panel' when silva/gui/panel.py doesn't exist."""
    missing = []
    for module in re.findall(r"^\s*(?:from\s+(silva(?:\.\w+)+)\s+import|import\s+(silva(?:\.\w+)+))", code, re.M):
        name = module[0] or module[1]
        rel = Path(*name.split("."))
        if not any((root / f"{rel}.py").exists() or (root / rel / "__init__.py").exists() for root in roots):
            missing.append(name)
    return missing


def _duplicate_names(path: Path) -> set[str]:
    """Top-level functions/classes defined more than once (the second copy silently wins)."""
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return set()
    seen: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            seen[node.name] = seen.get(node.name, 0) + 1
    return {name for name, count in seen.items() if count > 1}


def place_all(assistant, say) -> None:
    """Put every remaining step in, check every file, and undo it ALL if anything breaks.
    Only runs when you ask. Nothing is loaded until you say update."""
    steps: list[CodeStep] = assistant._code_steps
    start = int(getattr(assistant, "_code_step_index", 0) or 0)
    originals: dict[str, bytes | None] = {}
    placed: list[CodeStep] = []

    def restore() -> None:
        for name, content in originals.items():
            target = Path(name)
            try:
                if content is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(content)
            except OSError:
                pass

    for step in steps[start:]:
        try:
            _relocate(assistant, step)
        except Exception:
            pass
        if "rewrites_class" in step.notes:
            restore()
            say(
                assistant,
                f"I stopped at step {step.number}: the AI wrote its own made-up version of a class that already exists "
                f"in {step.path.name if step.path else step.file}, which would break it. I didn't change anything. "
                "Ask me again and say add to the existing class.",
            )
            return
        fake = _made_up_imports(step.code, list(getattr(assistant, "_code_step_roots", []) or []))
        if fake:
            restore()
            say(
                assistant,
                f"I stopped at step {step.number}: it uses {', '.join(fake)}, which doesn't exist in your project, "
                "so it would crash. I didn't change anything. Ask me again.",
            )
            return
        if any(step.paste_code.strip() and step.paste_code.strip() == done.paste_code.strip() for done in placed):
            continue  # the same code twice: place it once
        if step.path is None or "missing_file" in step.notes or (not step.new_file and not step.find_found):
            restore()
            say(
                assistant,
                f"I stopped at step {step.number}: I couldn't find the right spot for it, so I didn't guess. "
                "I put every file back the way it was. Ask me again, or go one step at a time.",
            )
            return
        before_dupes = _duplicate_names(step.path) if step.path.exists() else set()
        key = str(step.path)
        if key not in originals:
            originals[key] = step.path.read_bytes() if step.path.exists() else None
            try:
                if originals[key] is not None:
                    stamp = time.strftime("%Y%m%d-%H%M%S")
                    (_backup_dir() / f"{stamp}_feature_{step.path.name}").write_bytes(originals[key])
            except OSError:
                pass
        ok, message = paste_for_you(step)
        if not ok:
            restore()
            say(assistant, f"Step {step.number} didn't work: {message} I put every file back the way it was, so nothing changed.")
            return
        dupes = _duplicate_names(step.path) - before_dupes
        if dupes:
            restore()
            say(
                assistant,
                f"Step {step.number} would make a second copy of {', '.join(sorted(dupes))} in {step.path.name}. "
                "A second copy quietly replaces the real one and breaks things, so I put every file back. Ask me again.",
            )
            return
        placed.append(step)
        rel = step.path.relative_to(step.root).as_posix() if step.root else str(step.path)
        how = {
            "AFTER": f"after line {step.line_no}", "BEFORE": f"before line {step.line_no}", "END": "at the bottom",
            "START": "at the top", "REPLACE": f"replacing line {step.line_no}",
            "REPLACE_DEF": f"replacing the old version at lines {step.line_no}-{step.end_line}",
        }.get(step.place, f"at line {step.line_no}")
        print(f"  Placed step {step.number}: {step.what.rstrip('.')}  ->  {rel}, {how}" + (" (new file)" if step.new_file else ""), flush=True)
    # Final checks over the whole project: typing mistakes and pasted code-box labels.
    try:
        from silva.commands.update_handler import find_code_mistakes

        problems = find_code_mistakes()
    except Exception:
        problems = []
    touched = {Path(name).name for name in originals}
    mine = [p for p in problems if Path(str(p[0])).name in touched]
    if mine:
        restore()
        name, line, what, _text = mine[0]
        say(assistant, f"After placing it, {name} had a problem on line {line}: {what}. I put every file back, so nothing changed. Ask me again.")
        return
    assistant._last_placed = {"originals": originals, "at": time.time(), "steps": [s.number for s in placed]}
    assistant._code_steps = []
    spoken, note = _explain_placed(assistant, placed)
    diffs = "\r\n\r\n".join(_diff_text(Path(name), content) for name, content in originals.items())
    try:
        from silva.commands.code_steps import show_text_note

        show_text_note(note + "\r\n" + diffs.replace("\n", "\r\n") + "\r\n")
    except Exception:
        pass
    files = ", ".join(sorted(touched))
    try:
        from silva.commands.done_phrases import next_done_phrase

        done = next_done_phrase()
    except Exception:
        done = "All done! Every piece of code you asked for is in place and checked. Say update or test it."
    print(f"  {done}\n", flush=True)
    say(
        assistant,
        f"I placed {len(placed)} step{'s' if len(placed) != 1 else ''} in {files}; the exact spots are in the console. "
        f"Here's what it does: {spoken} {done}",
    )


def remove_last_placed(assistant, say, text: str = "") -> bool:
    last = getattr(assistant, "_last_placed", None)
    if not last:
        return False
    for name, content in last["originals"].items():
        target = Path(name)
        try:
            if content is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(content)
        except OSError:
            pass
    assistant._last_placed = None
    files = ", ".join(sorted(Path(n).name for n in last["originals"]))
    line = (
        f"Okay, I removed it. {files} is back exactly how it was."
        if len(last["originals"]) == 1
        else f"Okay, I removed it. {files} are back exactly how they were."
    )
    if _START_OVER.search(str(text or "").lower()):
        try:
            from silva.commands.coding_tutor import start_waiting_for_details

            say(assistant, line)
            start_waiting_for_details(assistant, "add this feature")
            return True
        except Exception:
            pass
    say(assistant, line + " If you already said update, say update again to load the old version. Tell me what you'd like instead, maybe something more advanced.")
    return True


# ---------------------------------------------------------------- the walkthrough

_NEXT = {
    "next", "next step", "next one", "done", "okay done", "ok done", "did it", "i did it", "got it",
    "pasted it", "i pasted it", "finished", "ok next", "okay next", "all set", "what's next", "whats next",
    "go on", "continue", "keep going", "ready", "next please", "saved", "i saved it", "check it",
    "check my work", "is it right", "did i do it right", "okay i pasted it", "ok i pasted it",
}
_REPEAT = {"repeat", "repeat that", "repeat the step", "say that again", "again", "what was that", "come again", "one more time"}
_WHERE = {"where does it go", "where do i put it", "where does this go", "where do i paste it", "which file", "what file", "what line", "which line", "where"}
_BACK = {"go back", "go back a step", "previous step", "last step", "previous", "step back", "the step before"}
_COPY = {"copy it again", "copy the code", "copy that again", "copy again", "copy it"}
_READ = {"read the code", "read it to me", "read me the code", "what's the code", "whats the code"}
_ALL = {"show all steps", "show me all the steps", "show the steps", "show me the steps", "all steps"}
_OPEN = {"open the file", "open it", "open it for me", "open that file", "open the file for me", "show me the file", "take me there"}
_AUTO = {
    "paste it for me", "do it for me", "put it in for me", "add it for me", "you do it", "you paste it",
    "make the file for me", "create the file for me", "make it for me", "can you do it", "can you paste it",
}
_MANUAL = {
    "how do i add it myself", "how do i do it myself", "i'll do it myself", "ill do it myself", "let me do it myself",
    "i want to do it myself", "show me where to paste it", "show me where it goes", "show me the note", "open the note",
    "show me how to add it", "show me how to do it myself", "how do i add it", "show me the spot", "where do i paste it myself",
}
_UNDO = {"undo", "undo that", "undo it", "put it back", "undo the step", "undo my change", "go back to how it was", "restore it"}
_SKIP = {"skip it", "skip", "skip this step", "skip that step"}
_STOP = {"stop the steps", "cancel steps", "stop steps", "cancel the steps", "forget the steps", "skip the rest", "that's enough steps"}
_JUMP_RE = re.compile(r"^(?:go to |skip to |jump to )?step (\d+|one|two|three|four|five|six|seven|eight|nine|ten)$")
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _said(text: str) -> str:
    said = re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", str(text or "").lower())).strip()
    if said in _NEXT:
        return said
    return re.sub(r"^(?:hey silva|silva|okay|ok|alright|um|uh|so)\s+", "", said)


def has_active_steps(assistant) -> bool:
    steps = getattr(assistant, "_code_steps", None)
    if not steps:
        return False
    if time.time() - float(getattr(assistant, "_code_steps_at", 0.0) or 0.0) > STEPS_IDLE_SECONDS:
        assistant._code_steps = []
        return False
    return True


def start_walkthrough(assistant, steps: list[CodeStep], say, roots: list[Path] | None = None) -> str:
    """Check every step against the real files, store them, and return the line for step 1."""
    for step in steps:
        locate_step(step, roots or [])
    assistant._code_steps = steps
    assistant._code_step_roots = list(roots or [])
    assistant._code_step_index = 0
    assistant._code_steps_at = time.time()
    assistant._code_step_backups = {}
    return _present(assistant, say_now=False)


def _current(assistant) -> CodeStep:
    return assistant._code_steps[assistant._code_step_index]


def _relocate(assistant, step: CodeStep) -> None:
    """Earlier steps may have added lines, so find this step's spot again right before showing it."""
    if step.new_file and step.path is not None and step.path.exists():
        return
    if "missing_file" in step.notes:
        return
    step.notes = [n for n in step.notes if n != "missing_line"]
    step.find_found = False
    if step.place in {"END", "START"}:
        step.find = "END OF FILE" if step.place == "END" else "START OF FILE"
        step.place = "AFTER"
    locate_step(step, list(getattr(assistant, "_code_step_roots", []) or []))


def _present(assistant, *, say_now: bool = True, say=None) -> str:
    steps: list[CodeStep] = assistant._code_steps
    step = _current(assistant)
    try:
        _relocate(assistant, step)
    except Exception:
        pass
    _remember_original(assistant, step)
    copied = copy_to_clipboard(step.paste_code)
    print_step(step, len(steps))
    show_text_note(step_note_text(step, len(steps), copied=copied))  # saved; opens only if you ask
    line = describe_step(step, len(steps), copied=copied)
    line = line.replace("so don't add or remove any.", "so don't add or remove any. Say show me the note if you want to see the exact spot.", 1)
    if say_now and say is not None:
        say(assistant, line)
    return line


def _advance(assistant, say) -> None:
    steps: list[CodeStep] = assistant._code_steps
    if assistant._code_step_index + 1 >= len(steps):
        assistant._code_steps = []
        say(assistant, "That was the last step, and everything checked out! Restart Silva or say update, then try it. Tell me what happens.")
        return
    assistant._code_step_index += 1
    _present(assistant, say=say)


def _check_and_advance(assistant, say) -> None:
    step = _current(assistant)
    if step.path is not None and ("missing_file" not in step.notes):
        if not step.path.exists():
            say(assistant, f"I don't see {step.path.name} yet. Make it, paste the code, save, then say next. Or say make the file for me.")
            return
        ok, problem, _line = check_file(step.path)
        if not ok:
            say(
                assistant,
                f"Hold on, there's a problem in {step.path.name}: {problem}. "
                "Fix it and say next, or say undo that and I'll put the file back the way it was.",
            )
            return
        if not _pasted(step):
            say(assistant, f"The file looks fine, but I don't see the new code in {step.path.name} yet. Did you save with Control S? Say next when it's in, or skip it.")
            return
    _advance(assistant, say)


def handle_step_speech(assistant, text: str, say) -> bool:
    """Commands while a walkthrough is active. Returns True when it used the line."""
    said_now = _said(text)
    last = getattr(assistant, "_last_placed", None)
    if last and said_now in _REMOVE_ALL:
        age = time.time() - float(last.get("at") or 0)
        specific = bool(re.search(r"\b(?:change|feature|code|everything|all|whole|start over|scrap)\b", said_now))
        # Clear phrases ("remove that change") work for 6 hours. Short ones ("delete that",
        # "I don't like it") only right after placing or in coding mode, so they can't
        # undo code when you meant something else.
        if (specific and age < 6 * 3600) or (age < 30 * 60 or getattr(assistant, "_coding_mode", False)):
            return remove_last_placed(assistant, say, text)
    if not has_active_steps(assistant):
        return False
    said = _said(text)
    steps: list[CodeStep] = assistant._code_steps
    step = _current(assistant)
    assistant._code_steps_at = time.time()
    if said in _NEXT:
        _check_and_advance(assistant, say)
        return True
    if said in _SKIP:
        _advance(assistant, say)
        return True
    if said in _REPEAT:
        _present(assistant, say=say)
        return True
    if said in _WHERE:
        say(assistant, _folder_directions(step) + (f", line {step.line_no}." if step.find_found and step.line_no else "."))
        return True
    if said in _OPEN:
        if step.path is None:
            say(assistant, "I couldn't find that file on your PC.")
        elif step.new_file and not step.path.exists():
            say(assistant, "That file doesn't exist yet. Say make the file for me, or make it yourself first.")
        else:
            how = open_in_editor(step.path, step.line_no if step.place not in {"END", "START"} else 0)
            if how == "vscode":
                say(assistant, f"I opened {step.path.name} right at line {step.line_no}." if step.line_no else f"I opened {step.path.name}.")
            elif how:
                say(assistant, f"I opened {step.path.name}. Press Control G and type {step.line_no} to jump to the line." if step.line_no else f"I opened {step.path.name}.")
            else:
                say(assistant, f"I couldn't open it. The full path is on your screen: {step.path}")
        return True
    if said in _PLACE_ALL or is_place_request(said):
        place_all(assistant, say)
        return True
    if said in _MANUAL:
        _present(assistant, say_now=False)
        open_note()
        say(assistant, f"I opened the note for step {step.number}. It shows the file, the line, and the code to paste.")
        return True
    if said in _AUTO:
        _remember_original(assistant, step)
        ok, message = paste_for_you(step)
        say(assistant, message + (" Say next for the next step." if ok else ""))
        return True
    if said in _UNDO:
        if undo_step(assistant, step):
            say(assistant, f"Okay, I put {step.path.name} back the way it was before this step.")
        else:
            say(assistant, "There's nothing to undo for this step.")
        return True
    if said in _BACK:
        assistant._code_step_index = max(0, assistant._code_step_index - 1)
        _present(assistant, say=say)
        return True
    jump = _JUMP_RE.match(said)
    if jump:
        raw = jump.group(1)
        number = int(raw) if raw.isdigit() else _NUMBERS[raw]
        if 1 <= number <= len(steps):
            assistant._code_step_index = number - 1
            _present(assistant, say=say)
        else:
            say(assistant, f"There are only {len(steps)} steps.")
        return True
    if said in _COPY:
        ok = copy_to_clipboard(step.paste_code)
        say(assistant, "Copied, with the right spaces. Paste it with Control V." if ok else "I couldn't reach the clipboard. The code is on your screen.")
        return True
    if said in _READ:
        lines = [re.sub(r"\s+", " ", re.sub(r"[(){}\[\]:;\"'`]", " ", l)).replace("_", " ").strip() for l in step.paste_code.splitlines() if l.strip()]
        say(assistant, "Here it is, line by line. " + ". ".join(lines[:12]) + ".")
        return True
    if said in _ALL:
        from silva.commands.coding_tutor import ANSWER_DIR

        path = ANSWER_DIR / "latest.md"
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
            say(assistant, "I opened all the steps in a note.")
        except (AttributeError, OSError):
            say(assistant, f"All the steps are saved in {path}.")
        return True
    if said in _STOP:
        assistant._code_steps = []
        say(assistant, "Okay, I stopped the steps. They're still saved in your notes, and backups of your files are kept.")
        return True
    return False
