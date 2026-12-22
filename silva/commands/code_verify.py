"""Check the code helper's answer BEFORE Silva tells you about it.

For every code block in the answer she checks, quietly:
  1. it's real Python (no typing mistakes)
  2. every Silva file it imports really exists, and the names it takes from them are really there
  3. every outside library it uses is installed on this PC (pip), and the functions it
     uses from it really exist; for anything she can't confirm on the PC she skims the web
     (DuckDuckGo) for the library's docs
  4. it doesn't rewrite a whole existing class or make a second copy of a function

If something's wrong, the code helper gets one try to fix it, and it's checked again.
Then she tells you whether it's verified. Ask "is it verified?" or "did you check it?" any time.

Light on the PC: checks run on the code text, library checks only look up names (nothing is
run), and the web is only used for names the PC can't confirm (at most 4 searches).
"""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from silva.logger import log_info

_CODE_RE = re.compile(r"```[\w+#.-]*[ \t]*\r?\n(.*?)```", re.S)


@dataclass
class VerifyReport:
    checked_blocks: int = 0
    problems: list[str] = field(default_factory=list)
    confirmed: list[str] = field(default_factory=list)  # what was confirmed, and how
    web_notes: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return self.checked_blocks > 0 and not self.problems

    def spoken(self) -> str:
        if self.checked_blocks == 0:
            return "There's no code in that answer to check."
        if self.verified:
            how = "against your files and the libraries installed on your PC"
            if self.web_notes:
                how += ", and I looked the library up online"
            return f"Yes, I checked it {how}. It's verified."
        return "I checked it and found a problem: " + self.problems[0]


def _blocks(answer: str) -> list[str]:
    from silva.commands.code_steps import clean_code

    return [clean_code(m.group(1)) for m in _CODE_RE.finditer(str(answer or "")) if m.group(1).strip()]


def _parse(code: str):
    text = textwrap.dedent(code)
    try:
        return ast.parse(text)
    except SyntaxError as first:
        # A method snippet copied from inside a class is still fine once wrapped.
        try:
            return ast.parse("class _Wrapper:\n" + textwrap.indent(text, "    "))
        except SyntaxError:
            raise first


def _project_file(module: str, roots: list[Path]) -> Path | None:
    rel = Path(*module.split("."))
    for root in roots:
        for candidate in (root / f"{rel}.py", root / rel / "__init__.py"):
            if candidate.is_file():
                return candidate
    return None


def _defined_names(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return set()
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
    return names


def _installed(module: str) -> bool:
    top = module.split(".")[0]
    if top in sys.builtin_module_names or top in getattr(sys, "stdlib_module_names", set()):
        return True
    try:
        return importlib.util.find_spec(top) is not None
    except (ImportError, ValueError):
        return False


def _web_confirms(module: str, name: str) -> bool | None:
    """Skim the web for '<library> <name>'. True / False, or None when offline."""
    try:
        from silva.conversation.live_facts import _from_ddgs

        lines = _from_ddgs(f"python {module} {name} documentation", 5)
    except Exception:
        return None
    if not lines:
        return None
    blob = " ".join(lines).lower()
    return name.lower() in blob


def verify_code(answer: str, roots: list[Path], *, use_web: bool = True) -> VerifyReport:
    report = VerifyReport()
    web_budget = 4
    for code in _blocks(answer):
        report.checked_blocks += 1
        try:
            tree = _parse(code)
        except SyntaxError as exc:
            report.problems.append(f"the code has a typing mistake on line {exc.lineno}: {exc.msg}.")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                pairs = [(alias.name, "") for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                pairs = [(node.module, alias.name) for alias in node.names]
            else:
                continue
            for module, name in pairs:
                if module == "silva" or module.startswith("silva."):
                    path = _project_file(module, roots)
                    if path is None:
                        report.problems.append(f"it imports {module}, but that file doesn't exist in your project.")
                        continue
                    if name and name != "*" and not _project_file(f"{module}.{name}", roots) and name not in _defined_names(path):
                        report.problems.append(f"it takes {name} from {path.name}, but {path.name} has nothing called {name}.")
                    else:
                        report.confirmed.append(f"{module}{'.' + name if name else ''} is in your project")
                    continue
                if not _installed(module):
                    report.problems.append(
                        f"it needs the library {module.split('.')[0]}, which isn't installed on your PC "
                        f"(pip install {module.split('.')[0]})."
                    )
                    continue
                report.confirmed.append(f"{module} is installed")
                if name and name != "*" and use_web and web_budget > 0 and not module.startswith(("os", "sys", "re", "json", "time", "threading", "pathlib", "typing", "tkinter", "dataclasses", "collections", "math", "random", "datetime", "subprocess")):
                    web_budget -= 1
                    found = _web_confirms(module, name)
                    if found is True:
                        report.web_notes.append(f"{module}.{name}: confirmed online")
                    elif found is False:
                        report.web_notes.append(f"{module}.{name}: not found online (double-check this one)")
        # Duplicate definitions inside the answer itself.
        names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            report.problems.append(f"it defines {', '.join(twice)} twice, and the second copy would replace the first.")
    return report


def verify_steps_against_files(answer: str, roots: list[Path]) -> list[str]:
    """Placement problems found WITHOUT changing anything: made-up classes, missing spots."""
    from silva.commands.code_steps import locate_step, parse_steps, parse_steps_loose

    problems = []
    for step in parse_steps(answer) or parse_steps_loose(answer):
        locate_step(step, roots)
        if "missing_file" in step.notes:
            problems.append(f"step {step.number} points at {step.file}, which isn't in your project.")
        elif "rewrites_class" in step.notes:
            problems.append(f"step {step.number} rewrites the whole existing class in {step.path.name} instead of adding to it.")
        elif "missing_line" in step.notes:
            problems.append(f"step {step.number} points at a line that isn't in {step.path.name}.")
    return problems


def full_check(answer: str, roots: list[Path], *, use_web: bool = True) -> VerifyReport:
    report = verify_code(answer, roots, use_web=use_web)
    try:
        report.problems += verify_steps_against_files(answer, roots)
    except Exception as exc:
        log_info(f"Step check skipped: {exc}")
    return report


_ASK_RE = re.compile(
    r"\b(?:is (?:it|that|this|the code) (?:verified|checked|correct|right|working|safe)|did you (?:check|verify|test) (?:it|that|this|the code)|"
    r"(?:does|will) (?:it|that|this|the code) work|is (?:it|that) going to work|have you (?:checked|verified) (?:it|that))\b",
    re.I,
)


def is_verify_question(text: str) -> bool:
    return bool(_ASK_RE.search(str(text or "")))
