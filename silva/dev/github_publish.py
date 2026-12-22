"""Sending Silva's newest code to GitHub, for the owner and admins only.

  "update your github" / "push your update to github" / "publish yourself to github"
      1. she refreshes docs/FEATURES.md (every feature she has, from her own code, with what to say)
      2. she checks what changed (git status), and checks every changed file for secrets
         (passwords, API keys, tokens, phone numbers in her secrets files); settings files are never sent
      3. she tells you how many files changed and shows the list, and waits for your OK
  "yes, push it" / "push it"
      4. git add, git commit (with a short message of what changed), git push. Every step is in her task journal.
  "cancel the push"
If a secret is found, nothing is sent yet: she says which file and line first, and shows it on screen (the secret
itself is hidden, only its first few letters show). Then the owner can say:
  "show me the secret" / "what file was it"   the file, the line, and the line with the secret hidden
  "look into it"                              she reads the file herself and tells you if it's a real secret or a fake
                                              one (like a test's made-up key), and why
  "it's fine, send it anyway"                 (owner only) that line is marked safe and the push goes ahead
  "leave that file out"                       that file isn't sent this time; the rest goes ahead
A line that ends with the comment "not-a-secret" is never flagged.
Everything runs hidden (no windows), using the git already set up on this PC (github.com/SilusSolden/silva).
If GitHub asks for a sign-in, open a terminal in the silva folder once and run git push, then try again.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NO_WINDOW = 0x08000000
_PENDING: dict = {"files": [], "until": 0.0, "by": "", "flagged": [], "skip": [], "ahead": 0}
ALLOW_FILE = Path.home() / ".silva" / "github_safe_lines.json"

_LEADIN = r"^(?:(?:ok|okay|so|silva|hey silva|now|please|alright|right)[, ]+)*(?:(?:can|could|would|will) you (?:please )?|go ahead and |please )*"
_START = re.compile(_LEADIN + r"(?:(?:update|push|publish|upload|send|sync)"
                    r" (?:your(?:self)?|the|my|silva'?s?)?(?: (?:update|code|changes|newest update|latest update|files|repo|repository))?"
                    r" ?(?:to|on|onto) (?:the )?github|(?:update|sync) (?:your |the |my )?github(?: repo| repository| page)?)(?: please| now| for me)?$")
_STATUS = re.compile(r"^(?:(?:ok|okay|so|silva|now|and)[, ]+)*(?:is (?:your |the |my )?github (?:updated|up to date|done)|"
                     r"did (?:you|it|the) (?:update|push to|send it to) (?:your |the |my )?github|did (?:the|my|your) github (?:update|push) (?:work|go through|finish)|"
                     r"(?:what happened|what went wrong) (?:with|to) (?:the |your |my )?github(?: update| push)?|"
                     r"why (?:didn'?t|did not|couldn'?t) (?:the |your )?github (?:update|push)(?: work)?)$")
_YES = re.compile(r"^(?:(?:yes|yeah|yep|ok|okay|sure|silva|go ahead)[, ]+)*(?:push it|send it|publish it|upload it|do it|yes,? push(?: it)?)(?: please| now)?$")
_NO = re.compile(r"^(?:(?:no|nope|ok|okay|silva)[, ]+)*(?:cancel|stop|don'?t)(?: the)? (?:push|upload|github update|it)$")

_SHOW = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:show me|tell me|what(?:'s| is| was))(?: the| that)? (?:secret|file|password|key|problem)"
                   r"(?: (?:was|is|it found|you found))?|^(?:which|what) file (?:was it|is it|has (?:the|a) secret)|^where is (?:the|that) secret$")
_LOOK = re.compile(r"^(?:(?:ok|okay|so|silva|yes|you can)[, ]+)*(?:look into (?:it|that|that file|the file)|check (?:it|that|that file|the file)"
                   r"(?: yourself)?|(?:you have|i give you) (?:my )?permission to (?:look|check)(?: into)?(?: it| that| that file| the file)?|"
                   r"is it (?:a )?real(?: secret)?)$")
_SAFE = re.compile(r"^(?:(?:ok|okay|so|silva|no)[, ]+)*(?:it'?s (?:fine|safe|okay|ok|not (?:a )?(?:real )?secret)|that'?s (?:fine|safe|not a secret))"
                   r"(?:,? (?:send|push) it(?: anyway)?)?$|^(?:send|push) it anyway$")
_LEAVE = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:leave (?:that|the|it|those) (?:file|files)? ?out|don'?t send (?:that|the|those) files?|skip (?:that|the) file)$")
_SECRET = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|xox[bap]-[A-Za-z0-9-]{20,}|"
    r"AIza[0-9A-Za-z_-]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"(?:password|passwd|auth_token|api_key|apikey|secret|access_token)\"?\s*[:=]\s*\"(?!your_|xxx|<|\.\.\.|example|changeme)[^\"\s*]{8,}\")", re.I)
_NEVER = re.compile(r"(?:^|/)(?:config\.json|users\.json|owner_secrets\.json|\.env|.*\.(?:pfx|pem|key|db|sqlite3?))$", re.I)


def _git(*args: str, timeout: float = 60.0) -> tuple[int, str]:
    git = shutil.which("git")
    if not git:
        return 127, "git isn't installed"
    try:
        done = subprocess.run([git, *args], cwd=str(ROOT), capture_output=True, text=True, timeout=timeout,
                              creationflags=NO_WINDOW if __import__("os").name == "nt" else 0)
        return done.returncode, (done.stdout + done.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "it took too long (no internet, or GitHub wants a sign-in)"
    except Exception as exc:
        return 1, str(exc)


def changed_files() -> list[str]:
    code, out = _git("status", "--porcelain", "--untracked-files=all")
    if code != 0:
        return []
    files = []
    for line in out.splitlines():
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        files.append(path.replace("\\", "/"))
    return files


def ahead() -> int:
    """Commits this PC made that GitHub doesn't have yet (a push that didn't go through)."""
    code, out = _git("rev-list", "--count", "@{u}..HEAD")
    try:
        return int(out.strip()) if code == 0 else 0
    except ValueError:
        return 0


def _allowed_lines() -> set[str]:
    try:
        import json

        return set(json.loads(ALLOW_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()


def _line_key(rel: str, line: str) -> str:
    import hashlib

    return rel + ":" + hashlib.sha256(line.strip().encode("utf-8", "ignore")).hexdigest()[:16]


def mask(line: str) -> str:
    """The line with the secret hidden: only its first 4 letters show."""
    def hide(m) -> str:
        text = m.group(0)
        if '"' in text:  # the name stays, only the first 4 letters of the value show  # not-a-secret
            return re.sub(r'"([^"]{0,4})[^"]*"$', lambda q: '"' + q.group(1) + '********"', text)
        return text[:4] + "*" * 8
    return _SECRET.sub(hide, line.strip())[:160]


def flagged(files: list[str]) -> list[dict]:
    """Everything that shouldn't go to GitHub: {"file", "line", "text" (hidden), "why", "key"}."""
    found, safe = [], _allowed_lines()
    for rel in files:
        if _NEVER.search(rel):
            found.append({"file": rel, "line": 0, "text": "", "why": "a settings or secrets file", "key": rel})
            continue
        path = ROOT / rel
        try:
            if not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if _SECRET.search(line) and "not-a-secret" not in line and _line_key(rel, line) not in safe:
                found.append({"file": rel, "line": n, "text": mask(line), "why": "looks like a password or key", "key": _line_key(rel, line)})
                break
    return found


def secrets_in(files: list[str]) -> list[str]:
    """'file line N: what it looks like' for anything that shouldn't go to GitHub."""
    return [f"{f['file']}" + (f" line {f['line']}" if f["line"] else "") + f": {f['why']}" for f in flagged(files)]


def investigate(item: dict) -> str:
    """She reads the flagged line herself and says whether it looks real or made up, and why."""
    rel, n = item["file"], item["line"]
    if not n:
        return f"{rel} is a settings or secrets file. Those hold your real passwords and tokens, so it should never go to GitHub."
    try:
        lines = (ROOT / rel).read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return f"I couldn't open {rel}."
    line = lines[n - 1] if 0 < n <= len(lines) else ""
    around = " ".join(lines[max(0, n - 4):n + 2]).lower()
    m = _SECRET.search(line)
    value = m.group(0) if m else ""
    fake = []
    if "/tests/" in "/" + rel or rel.startswith("tests/") or "test_" in rel.rsplit("/", 1)[-1]:
        fake.append("it's in a test file")
    if re.search(r"(abc|xyz|1234|example|fake|dummy|sample|test)", value, re.I):
        fake.append("the value is made up (it has letters like abc or 1234 in order)")
    if re.search(r"\b(?:fake|dummy|example|placeholder|not real|mock)\b", around):
        fake.append("the code around it says it's fake or an example")
    if fake:
        return (f"I looked: {rel} line {n} is a made-up key, not a real one: " + ", and ".join(fake) + ". It's safe to send. "
                "Say it's fine, send it anyway, and I'll mark that line as safe for good.")
    return (f"I looked: {rel} line {n} could be a real password or key ({mask(line)}). I'd leave that file out, or move the secret "
            "into owner_secrets.json, which never goes to GitHub. Say leave that file out, or it's fine, send it anyway if you're sure.")


def features_markdown() -> str:
    """docs/FEATURES.md: every feature, from her own code, with what to say."""
    from silva.memory import self_knowledge

    rows = self_knowledge.catalog()
    out = ["# Everything Silva can do", "", "_Made by Silva from her own code on " + time.strftime("%B %d, %Y") +
           ". New features show up here by themselves._", ""]
    cats: dict[str, list[dict]] = {}
    for f in rows:
        cats.setdefault(f["category"], []).append(f)
    for cat, feats in cats.items():
        out += [f"## {cat}", ""]
        for f in feats:
            out.append(f"### {f['name']}")
            out.append(f["summary"])
            if f["examples"]:
                out.append("")
                out += [f"- \"{e}\"" for e in f["examples"][:8]]
            out.append("")
    return "\n".join(out)


def keep_whole(text: str) -> None:
    """Say this one in full, even if she learned to keep answers short."""
    try:
        from silva.conversation.crosschat_memory import keep_whole as keep

        keep(text)
    except Exception:
        pass


def _say(assistant, text: str) -> None:
    keep_whole(text)
    try:
        assistant.say(text, interruptible=True)
    except TypeError:
        assistant.say(text)


def _allowed() -> bool:
    try:
        from silva.users.manager import get_active_user, is_owner
        from silva.users.tiers import MAX_TIER, normalize_tier

        user = get_active_user()
        return bool(is_owner(user) or normalize_tier(user.get("tier")) >= MAX_TIER - 1)
    except Exception:
        return False


def prepare(assistant) -> None:
    if not (ROOT / ".git").exists():
        _say(assistant, "This copy of me isn't linked to GitHub (there's no .git folder), so I can't update it.")
        return
    try:
        (ROOT / "docs").mkdir(exist_ok=True)
        (ROOT / "docs" / "FEATURES.md").write_text(features_markdown(), encoding="utf-8")
    except Exception:
        pass
    files = changed_files()
    waiting = ahead()
    if not files and waiting:
        _PENDING.update(files=[], ahead=waiting, until=time.time() + 600, flagged=[])
        _say(assistant, f"Nothing new changed, but {waiting} saved update{'s' if waiting != 1 else ''} from last time never reached GitHub. "
             "Say yes, push it, and I'll get GitHub's newest changes first, then send it.")
        return
    if not files:
        _say(assistant, "GitHub already has everything: nothing changed since the last push.")
        return
    files = [f for f in files if f not in _PENDING["skip"]]
    bad = flagged(files)
    if bad:
        first = bad[0]
        where = f"{first['file']}" + (f", line {first['line']}" if first["line"] else "")
        _PENDING.update(flagged=bad, files=files, until=time.time() + 900)
        _show_flagged(bad)
        try:
            from silva.gui import error_banner

            error_banner.alert(assistant, f"Before I send anything: {where} has something that {first['why']}. "
                               + (f"{len(bad) - 1} more on your screen. " if len(bad) > 1 else "It's on your screen, hidden. ")
                               + "Say look into it and I'll check whether it's real, or leave that file out, or it's fine, send it anyway.",
                               "GitHub update paused: possible secret")
        except Exception:
            _say(assistant, f"Before I send anything: {where} has something that {first['why']}.")
        return
    _PENDING.update(files=files, until=time.time() + 600, flagged=[], ahead=waiting)
    try:
        from silva.gui.program_guide_popup import show_program_guide

        show_program_guide([{"title": f"{len(files)} changed files", "slug": "push",
                             "categories": [("What would go to GitHub", files[:200]),
                                            ("Checked", ["No passwords, keys or settings files found.",
                                                         "Settings (config.json, users.json, owner_secrets.json) are never sent."]),
                                            ("To send it", ['Say "yes, push it", or "cancel the push".'])]}],
                           title="Silva GitHub update", header="Ready to update GitHub")
    except Exception:
        pass
    _say(assistant, f"{len(files)} files changed since the last push, and I found no passwords or keys in them. The list is on your screen. "
         "Say yes, push it, and I'll send it to GitHub.")


def _show_flagged(bad: list[dict]) -> None:
    try:
        from silva.gui.program_guide_popup import show_program_guide

        show_program_guide([{"title": f"{b['file']}" + (f" line {b['line']}" if b["line"] else ""), "slug": b["key"],
                             "categories": [("What I found", [b["why"]] + ([f"The line (secret hidden): {b['text']}"] if b["text"] else [])),
                                            ("What you can say", ['"look into it": I check if it\'s real or made up',
                                                                  '"it\'s fine, send it anyway": mark it safe (owner only)',
                                                                  '"leave that file out": send everything else'])]}
                            for b in bad], title="Silva GitHub check", header="Possible secrets: nothing has been sent")
    except Exception:
        pass


def _summary(files: list[str]) -> str:
    names = sorted({Path(f).stem.replace("_", " ") for f in files if f.endswith(".py") and "tests/" not in f})
    return ("Update: " + ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")) if names else "Update: docs and settings examples"


def _reason(args: tuple, out: str) -> str:
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    main = next((ln for ln in lines if ln.lower().startswith(("fatal:", "error:", "remote:", "! [rejected]"))), lines[0] if lines else "")
    reason = re.sub(r"^(?:fatal|error):\s*", "", main)[:200] or f"git {args[0]} failed"
    if re.search(r"auth|credential|denied|403|login|could not read username", out, re.I):
        return "GitHub wants you to sign in. Open a terminal in the silva folder once, run git push, then ask me again"
    if re.search(r"could not resolve host|unable to access|timed out|took too long", out, re.I):
        return "I couldn't reach GitHub. Check the internet, then ask me again"
    if args[0] == "pull" and re.search(r"conflict|could not apply|unmerged", out, re.I):
        return ("GitHub and this PC both changed the same lines of a file, so I put everything back the way it was. "
                "Open the silva folder in GitHub Desktop or VS Code, fix the conflict, then ask me again")
    if args[0] == "push" and re.search(r"rejected|fetch first|non-fast-forward", out, re.I):
        return "GitHub got new changes while I was sending. Just ask me again"
    return reason


def push(assistant) -> None:
    from silva.memory import task_journal

    files = list(_PENDING["files"])
    skip = list(_PENDING["skip"])
    _PENDING.update(files=[], until=0.0, skip=[], flagged=[], ahead=0)
    jid = task_journal.begin("github", "updating GitHub", say=False)
    _say(assistant, "On it: sending my update to GitHub.")

    def work() -> None:
        steps = []
        if files:
            steps += [(("add", "-A"), "Added the changed files.")]
            steps += [(("reset", "-q", "--", f), f"Left {f} out, like you said.") for f in skip]
            steps += [(("commit", "-m", _summary(files) + f" ({time.strftime('%Y-%m-%d')})"), "Wrote the commit.")]
        # GitHub may have changes this PC doesn't (an edit on the website, another PC): get those first.
        steps += [(("pull", "--rebase", "--autostash"), "Got GitHub's newest changes first."),
                  (("push",), "Pushed to GitHub.")]
        for args, step in steps:
            code, out = _git(*args, timeout=180 if args[0] in ("push", "pull") else 60)
            if code != 0 and not (args[0] == "commit" and "nothing to commit" in out):
                if args[0] == "pull":
                    _git("rebase", "--abort")
                reason = _reason(args, out)
                task_journal.stuck(jid, reason)
                keep_whole(f"I can't complete the GitHub update: {reason}.")
                try:
                    from silva.gui import error_banner

                    error_banner.alert(assistant, f"I can't complete the GitHub update: {reason}.", "GitHub update failed")
                except Exception:
                    _say(assistant, f"The GitHub update failed: {reason}.")
                return
            task_journal.step(jid, step)
        what = f"{len(files)} files" if files else "the saved update from last time"
        task_journal.finish(jid, f"GitHub is up to date: {what}.", say=False, show=False)
        _say(assistant, f"Done. GitHub has my newest update now, {what}, with the features list refreshed.")

    threading.Thread(target=work, name="silva-github", daemon=True).start()


def status() -> str:
    """'Is your GitHub updated?': the last try, from the task journal."""
    try:
        from silva.memory import task_journal

        rows = [r for r in task_journal._load() if r.get("kind") == "github"]
    except Exception:
        rows = []
    waiting = ahead()
    if not rows:
        return "I haven't tried to update GitHub yet. Say update your GitHub when you want me to."
    last = rows[-1]
    when = time.strftime("%I:%M %p", time.localtime(float(last.get("ended") or last.get("started") or time.time()))).lstrip("0")
    if last.get("status") == "done" and not waiting:
        return f"Yes. My last GitHub update went through at {when}."
    if last.get("status") == "stuck":
        return (f"No. My last try at {when} stopped: {last.get('stuck') or 'something went wrong'}. "
                + (f"{waiting} saved update{'s are' if waiting != 1 else ' is'} still waiting. " if waiting else "")
                + "Say update your GitHub to try again.")
    if waiting:
        return f"Not yet: {waiting} saved update{'s are' if waiting != 1 else ' is'} still waiting. Say update your GitHub to send it."
    return f"I'm still working on it. I started at {when}."


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if _START.match(t):
        if not _allowed():
            _say(assistant, "Only the owner or an admin can send my code to GitHub.")
            return True
        _say(assistant, "Getting my GitHub update ready: checking what changed, and that there are no passwords or keys in it.")
        threading.Thread(target=prepare, args=(assistant,), name="silva-github-prep", daemon=True).start()
        return True
    if _STATUS.match(t):
        _say(assistant, status())
        return True
    if _PENDING["flagged"] and time.time() < _PENDING["until"]:
        bad = _PENDING["flagged"]
        if _SHOW.match(t):
            _show_flagged(bad)
            first = bad[0]
            _say(assistant, f"It's {first['file']}" + (f", line {first['line']}" if first["line"] else "") + f": {first['why']}."
                 + (f" The line, with the secret hidden, is: {first['text']}." if first["text"] else "") + " It's on your screen too.")
            return True
        if _LOOK.match(t):
            if not _allowed():
                _say(assistant, "Only the owner or an admin can have me look into that file.")
                return True
            _say(assistant, " ".join(investigate(b) for b in bad[:3]))
            return True
        if _SAFE.match(t):
            from silva.users.manager import is_owner

            if not is_owner():
                _say(assistant, "Only the owner can mark something as safe to send.")
                return True
            import json

            keys = sorted(_allowed_lines() | {b["key"] for b in bad if b["line"]})
            ALLOW_FILE.parent.mkdir(parents=True, exist_ok=True)
            ALLOW_FILE.write_text(json.dumps(keys), encoding="utf-8")
            if any(not b["line"] for b in bad):
                _PENDING["skip"] = sorted(set(_PENDING["skip"]) | {b["file"] for b in bad if not b["line"]})
                _say(assistant, "Okay. Settings files still never go, so I'm leaving those out.")
            _PENDING["flagged"] = []
            _say(assistant, "Okay, I marked it as safe. Checking again.")
            threading.Thread(target=prepare, args=(assistant,), name="silva-github-prep", daemon=True).start()
            return True
        if _LEAVE.match(t):
            _PENDING["skip"] = sorted(set(_PENDING["skip"]) | {b["file"] for b in bad})
            _PENDING["flagged"] = []
            _say(assistant, f"Okay, I'll leave {', '.join(b['file'] for b in bad[:3])} out. Checking the rest.")
            threading.Thread(target=prepare, args=(assistant,), name="silva-github-prep", daemon=True).start()
            return True
    if (_PENDING["files"] or _PENDING["ahead"]) and not _PENDING["flagged"] and time.time() < _PENDING["until"]:
        if _YES.match(t):
            if not _allowed():
                _say(assistant, "Only the owner or an admin can send my code to GitHub.")
                return True
            push(assistant)
            return True
        if _NO.match(t):
            _PENDING.update(files=[], until=0.0, ahead=0)
            _say(assistant, "Okay, I won't send anything to GitHub.")
            return True
    return False
