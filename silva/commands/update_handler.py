"""Handle spoken update questions and live apply — reloadable while Silva runs."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from silva.logger import log_info

_SLEEP_AFTER_RE = re.compile(
    r"\b(?:then|and)\s+(?:go\s+)?(?:back\s+to\s+)?sleep\b|"
    r"\bgo\s+(?:back\s+)?to\s+sleep\b",
    re.I,
)
_UPDATE_CHECK_RE = re.compile(
    r"\b(?:check|scan)\b.{0,24}\bupdates?\b|\bupdate check\b",
    re.I,
)
_YES_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|yea|yah|ya|sure|ok|okay|please|go ahead|do it|check)\b",
    re.I,
)
_NO_RE = re.compile(
    r"^\s*(?:no|nope|nah|negative|cancel|skip|later|not now|no thanks|don't|dont|do not|maybe later)\b",
    re.I,
)


def _speak_update(assistant, text: str) -> None:
    """Speak an update reply. Interruptible so stop works while it is talking."""
    from silva.conversation.conversation_speech import with_priority_speech

    with with_priority_speech(assistant):
        assistant.say(text, interruptible=True)


_CODE_BOX_LABEL_RE = __import__("re").compile(
    r"(?m)^[ \t]*(?:```[\w+#-]*|python3?|javascript|bash|powershell)[ \t]*\r?$"
)


def find_code_mistakes() -> list[tuple[str, int, str, str]]:
    """Check every Silva code file for typing mistakes before an update loads it.

    Returns (file, line, what is wrong, the line itself) for each broken file.
    A broken file used to load halfway, so Silva said the update worked when it hadn't.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    problems: list[tuple[str, int, str, str]] = []
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            rel = str(path.relative_to(root.parent)).replace("\\", "/")
            label = _CODE_BOX_LABEL_RE.search(source)
            if label:
                # "python" or ``` pasted from a chat code box. Valid-looking, but it breaks Silva.
                line_no = source.count("\n", 0, label.start()) + 1
                problems.append((rel, line_no, "a code box label was pasted in", label.group(0).strip()))
                continue
            compile(source, str(path), "exec")
        except SyntaxError as exc:
            line_text = (exc.text or "").strip()
            rel = str(path.relative_to(root.parent)).replace("\\", "/")
            problems.append((rel, int(exc.lineno or 0), str(exc.msg or "syntax error"), line_text))
        except (OSError, ValueError):
            continue
    return problems


def _report_code_mistakes(assistant, problems: list[tuple[str, int, str, str]]) -> None:
    from silva.logger import log_error

    lines = []
    for rel, line, message, text in problems:
        lines.append(f"  {rel}, line {line}: {message}\n      {text}")
        log_error(f"Update stopped: {rel} line {line}: {message}", console=False)
    print("\nUpdate stopped. Fix these lines first:\n" + "\n".join(lines) + "\n", flush=True)
    rel, line, message, text = problems[0]
    name = rel.split("/")[-1]
    hint = ""
    if "code box label" in message or text.strip().lower() in {"python", "py", "javascript", "js", "bash"}:
        hint = f" The line just says {text.strip('`') or 'three backticks'}. It was copied from a code box. Delete that line."
    elif "indent" in message.lower():
        hint = " The spaces at the start of that line don't line up. Make it start in line with the code around it."
    more = f" There are {len(problems)} files with mistakes; they're listed on screen." if len(problems) > 1 else ""
    _speak_update(
        assistant,
        f"I didn't update, because there's a mistake in {name} on line {line}: {message}.{hint}{more} "
        "Fix it and say update again.",
    )


def _sleep_after_update(assistant) -> None:
    sleeper = getattr(assistant, "_enter_sleep", None)
    if callable(sleeper):
        sleeper()


def _is_yes_reply(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    return bool(normalized) and len(normalized.split()) <= 8 and bool(_YES_RE.match(normalized))


def _is_no_reply(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    return bool(normalized) and len(normalized.split()) <= 8 and bool(_NO_RE.match(normalized))


def _status_reason_text(status) -> str:
    if getattr(status, "pending_reload", False):
        return "an applied update is waiting for a reload"
    reasons = {
        "code_changed": "local Silva code files changed since the last applied update",
        "manifest_changed": "a newer release manifest was found",
        "version_only": "a newer version number is present but no file changes were found",
        "current": "the installed copy matches the newest manifest I can find",
    }
    return reasons.get(str(getattr(status, "reason", "") or ""), "the release information did not show a newer applied change")


def _status_help_line(status) -> str:
    current = str(getattr(status, "current_version", "") or "unknown")
    available = str(getattr(status, "available_version", "") or current)
    source = str(getattr(status, "source", "") or "the update manifest")
    if getattr(status, "needs_update", False):
        return (
            f"Version {current} is installed and version {available} is available from {source}; "
            f"{_status_reason_text(status)}."
        )
    return f"Version {current} is installed and that is the newest copy I can find; {_status_reason_text(status)}."


def _handle_update_feature_request(assistant, text: str) -> None:
    from silva.users.feature_requests import submit_feature_request
    from silva.users.manager import get_active_user
    from silva.users.update_help import record_update_help_request

    user = get_active_user() or {}
    allowed, message = record_update_help_request(
        user,
        "missing_from_update",
        f"User asked why this was not in the update: {text}",
        notify=False,
    )
    if not allowed:
        _speak_update(assistant, message)
        return
    submit_feature_request(
        user,
        "include_requested_item_in_update",
        reason=f"User asked why this was not in the update: {text}",
    )
    _speak_update(
        assistant,
        "That wasn't included in the update. I've sent it to the admins and owner as a feature request for review.",
    )


def _handle_update_not_current(assistant, text: str) -> None:
    from silva.dev.update_check import check_update_status
    from silva.users.manager import get_active_user
    from silva.users.update_help import record_update_help_request

    user = get_active_user() or {}
    allowed, message = record_update_help_request(
        user,
        "why_not_updated",
        f"User asked why Silva is not on the right version: {text}",
    )
    status = check_update_status()
    sent = "I've sent an update request to the admins and owner." if allowed else message
    explanation = (
        f"{_status_help_line(status)} I did not apply anything automatically because updates need "
        "owner or admin approval, and I don't want to interrupt you without a clear request."
    )
    setattr(assistant, "_update_help_check_pending", True)
    _speak_update(
        assistant,
        f"{explanation} {sent} Do you want me to check to see if there is an update?",
    )


def _handle_update_help_check(assistant) -> None:
    from silva.dev.update_check import check_update_status
    from silva.dev.update_permissions import can_apply_update, update_permission_message

    status = check_update_status()
    if not status.needs_update:
        version = status.available_version or status.current_version
        _speak_update(assistant, f"Already on the newest update, {version}. No new files were added.")
        return
    setattr(assistant, "_update_offer", {"version": status.available_version, "changes": list(status.changes)})
    changes = [str(item).strip().rstrip(".") for item in status.changes[:3] if str(item).strip()]
    summary = " ".join(changes)
    message = f"Update {status.available_version} is ready. {summary}".strip()
    if can_apply_update():
        setattr(assistant, "_update_help_apply_pending", True)
        message += " Would you like me to update?"
    else:
        message += " " + update_permission_message()
    _speak_update(assistant, message)


def _simple_item(value: object) -> str:
    text = str(value or "").strip().rstrip(".")
    text = re.sub(r"^(?:new feature|feature|patch|bug fix|update)\s*[:\-]\s*", "", text, flags=re.I)
    text = re.sub(r"\s*\([^)]*?\.py[^)]*?\)", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()[:100]


def _number_word(count: int) -> str:
    return {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}.get(count, str(count))


def _ordinal_word(index: int) -> str:
    return {
        0: "first",
        1: "second",
        2: "third",
        3: "fourth",
        4: "fifth",
        5: "sixth",
        6: "seventh",
        7: "eighth",
        8: "ninth",
        9: "tenth",
    }.get(index, f"number {index + 1}")


def _update_summary_spoken(assistant, report, *, technical: bool, detailed: bool = False) -> str:
    """Speak a simple numbered list and remember it for follow-up expansion."""
    items = [_simple_item(item) for item in (getattr(report, "items", None) or [])]
    items = [item for item in items if item]
    version = str(getattr(report, "version", "") or "").strip()
    if technical or len(items) < 2:
        return str(getattr(report, "spoken", "") or "")
    shown = items[:5]
    setattr(assistant, "_update_summary_items", items)
    setattr(assistant, "_update_summary_version", version)
    setattr(assistant, "_update_summary_shown_count", len(shown))
    setattr(assistant, "_update_summary_awaiting_choice", False)
    noun = "thing" if len(shown) == 1 else "things"
    lead = f"Update {version} changed {_number_word(len(shown))} {noun}" if version else f"This update changed {_number_word(len(shown))} {noun}"
    parts = [f"{_ordinal_word(index)}, {item}." for index, item in enumerate(shown)]
    extra = len(items) - len(shown)
    if extra > 0:
        remaining = ", ".join(items[len(shown):])
        parts.append(f"and also {remaining}")
    setattr(assistant, "_update_summary_awaiting_choice", True)
    return f"{lead}: " + " ".join(parts)


def _expansion_detail(topic: str, version: str) -> str:
    from silva.dev.update_scanner import load_bundled_manifest

    details = load_bundled_manifest().get("details", {})
    topic_key = str(topic or "").strip().lower()
    if topic_key and topic_key in details:
        return str(details[topic_key]).strip()

    from silva.users.manager import get_active_user

    try:
        from silva.commands.help_phrases import _WHICH_FEATURE, feature_detail_reply_for_user

        detail = feature_detail_reply_for_user(
            f"tell me in detail what {topic} does", get_active_user()
        )
        if detail and detail != _WHICH_FEATURE:
            return str(detail).strip()
    except Exception:
        pass
    try:
        from silva.dev.code_assist import explain_script

        detail = str(explain_script(topic) or "").strip()
        if detail:
            return detail
    except Exception:
        pass
    if version:
        return f"I only have the name {topic} from this update."
    return f"I only have the name {topic} right now."


def _remaining_update_spoken(assistant) -> str:
    items = [
        str(item)
        for item in (getattr(assistant, "_update_summary_items", None) or [])
        if str(item).strip()
    ]
    if not items:
        return ""
    shown_count = int(getattr(assistant, "_update_summary_shown_count", 0) or 0)
    shown_count = max(0, min(shown_count, len(items)))
    remaining = items[shown_count:]
    if not remaining:
        return ""
    version = str(getattr(assistant, "_update_summary_version", "") or "").strip()
    if len(remaining) == 1:
        lead = "The other one was"
    else:
        lead = f"The {_number_word(len(remaining))} others were"
    parts = [
        f"{_ordinal_word(shown_count + index)}, {item}."
        for index, item in enumerate(remaining)
    ]
    spoken = f"{lead}: " + " ".join(parts)
    return spoken


def handle_update_expansion_speech(assistant, text: str) -> bool:
    """Expand one item from the last simple update list, or ask which one."""
    from silva.commands.update_phrases import (
        is_update_expand_phrase,
        is_update_extra_ask,
        is_update_one_more_ask,
        update_expand_index,
    )

    items = [
        str(item)
        for item in (getattr(assistant, "_update_summary_items", None) or [])
        if str(item).strip()
    ]
    if not items:
        return False
    shown_count = int(getattr(assistant, "_update_summary_shown_count", 0) or 0)
    if is_update_extra_ask(text) or is_update_one_more_ask(text):
        index = update_expand_index(text, items, shown_count=shown_count)
        if index is not None and 0 <= index < len(items):
            topic = items[index]
            version = str(getattr(assistant, "_update_summary_version", "") or "")
            setattr(assistant, "_update_summary_awaiting_choice", False)
            _speak_update(assistant, _expansion_detail(topic, version))
            return True
        spoken = _remaining_update_spoken(assistant)
        if spoken:
            setattr(assistant, "_update_summary_awaiting_choice", True)
            _speak_update(assistant, spoken)
            return True
    expand_ask = is_update_expand_phrase(text)
    awaiting_choice = bool(getattr(assistant, "_update_summary_awaiting_choice", False))
    index = (
        update_expand_index(text, items, shown_count=shown_count)
        if (expand_ask or awaiting_choice)
        else None
    )
    if index is None:
        if not expand_ask:
            return False
        setattr(assistant, "_update_summary_awaiting_choice", True)
        names = ", ".join(items[:3])
        _speak_update(assistant, f"Which one? {names}.")
        return True

    topic = items[index]
    version = str(getattr(assistant, "_update_summary_version", "") or "")
    setattr(assistant, "_update_summary_awaiting_choice", False)
    _speak_update(assistant, _expansion_detail(topic, version))
    return True


def _about_another_subject(text: str) -> bool:
    """A game, studio, or weather question is not a request to update Silva."""
    from silva.commands.update_phrases import _CHAT_EXACT, _fold

    raw = str(text or "")
    if re.search(r"\bsilva\b", raw, re.I):
        return False
    normalized = _fold(raw)
    if normalized in _CHAT_EXACT:
        return True
    if re.search(
        r"\b(?:vtube|v-?tube|youtube|you tube|v2|v 2|game|gta|steam|epic|weather|forecast|studio)\b",
        raw,
        re.I,
    ):
        return True
    try:
        from silva.commands.game_library import mentions_owned_game

        if mentions_owned_game(raw):
            return True
    except Exception:
        return False
    return False


def handle_update_speech(assistant, text: str) -> bool:
    """Answer what's new or apply the waiting update into the running process."""
    if re.search(r"\bupdate\b", str(text or "").lower()) and re.search(
        r"\b(?:anyway|anyways|regardless|force(?:d)?|skip the (?:check|test))\b", str(text or "").lower()
    ):
        assistant._force_update_once = True  # "update anyway": skip the background check once
    from silva.commands.update_phrases import (
        is_ambiguous_update_confirm,
        is_code_detail_ask,
        is_reload_silva_phrase,
        is_update_confirm_phrase,
        is_update_decline_phrase,
        is_update_detail_ask,
        is_update_feature_request_phrase,
        is_update_not_current_phrase,
        is_update_status_phrase,
        is_update_version_ask,
        is_whats_new_update_phrase,
    )

    if is_reload_silva_phrase(text):
        if getattr(assistant, "_asleep", False):
            remind = getattr(assistant, "_remind_asleep", None)
            if callable(remind):
                remind(reason="voice", text=text)
            return True
        _speak_update(assistant, "Say update when you want me to load the new code.")
        return True

    if getattr(assistant, "_update_help_apply_pending", False) is True:
        setattr(assistant, "_update_help_apply_pending", False)
        if _is_yes_reply(text):
            apply_live_now(assistant)
            return True
        if _is_no_reply(text) or is_update_decline_phrase(text):
            _speak_update(assistant, "Okay, I won't apply that update.")
            return True
        return False

    if getattr(assistant, "_update_help_check_pending", False) is True:
        setattr(assistant, "_update_help_check_pending", False)
        if _is_yes_reply(text):
            _handle_update_help_check(assistant)
            return True
        if _is_no_reply(text) or is_update_decline_phrase(text):
            _speak_update(assistant, "Okay, I won't check right now.")
            return True
        return False

    if _about_another_subject(text):
        return False

    if is_update_feature_request_phrase(text):
        _handle_update_feature_request(assistant, text)
        return True

    if is_update_version_ask(text):
        from silva.dev.update_check import check_update_status
        from silva.dev.whats_new_script import load_bundled_manifest, load_installed_manifest

        status = check_update_status()
        installed = str(getattr(status, "current_version", "") or "").strip() or str(load_installed_manifest().get("version") or "").strip()
        bundled = str(getattr(status, "available_version", "") or "").strip() or str(load_bundled_manifest().get("version") or "").strip()
        if installed:
            _speak_update(assistant, f"I am on version {installed}." + (f" The newest available is version {bundled}." if bundled and bundled != installed else ""))
        else:
            _speak_update(assistant, f"I do not know my current version number.")
        return True

    if is_update_not_current_phrase(text):
        _handle_update_not_current(assistant, text)
        return True

    if is_update_status_phrase(text):
        from silva.dev.whats_new_script import verify_update_status

        status = verify_update_status()
        items = [str(item).strip().rstrip(".") for item in status.items[:3]]
        detail = " ".join(item[0].upper() + item[1:] + "." for item in items if item)
        if status.up_to_date:
            message = f"Yes, version {status.current_version} is installed and it is the newest update."
        else:
            message = (
                f"No, version {status.current_version} is installed; "
                f"a newer update is available."
            )
        _speak_update(assistant, f"{message} {detail}".strip())
        return True

    if _UPDATE_CHECK_RE.search(str(text or "")):
        from silva.dev.update_check import check_update_status
        from silva.dev.update_permissions import can_apply_update, update_permission_message

        status = check_update_status()
        if not status.needs_update:
            version = status.available_version or status.current_version
            _speak_update(assistant, f"Already on the newest update, {version}. No new files were added.")
            return True
        assistant._update_offer = {
            "version": status.available_version,
            "changes": list(status.changes),
        }
        if can_apply_update():
            apply_live_now(assistant)  # quiet until it's done
            return True
        summary = " ".join(status.changes[:3])
        message = f"An update is ready. {summary} {update_permission_message()}".strip()
        _speak_update(assistant, message)
        return True

    if is_update_decline_phrase(text):
        if getattr(assistant, "_update_offer", None):
            assistant._update_offer = None
            _speak_update(assistant, "Okay, I'll remind you later.")
            return True
        return False

    if is_whats_new_update_phrase(text):
        from silva.dev.whats_new_script import run_whats_new_script
        from silva.dev.update_check import check_update_status
        from silva.dev.update_permissions import can_apply_update

        detailed = is_update_detail_ask(text)
        technical = is_code_detail_ask(text)
        report = run_whats_new_script(technical=technical, detailed=detailed, mark_told=True)
        spoken = _update_summary_spoken(assistant, report, technical=technical, detailed=detailed)

        # Auto-apply when an update is available — no "yes" confirmation needed.
        status = check_update_status()
        if status.needs_update and can_apply_update():
            setattr(assistant, "_update_offer", {"version": status.available_version, "changes": list(status.changes)})
            setattr(assistant, "_update_help_apply_pending", True)
            # No list or version before the update; she tells you when it's done.
            apply_live_now(assistant)
            return True
        elif status.needs_update:
            spoken += " " + update_permission_message()

        _speak_update(assistant, spoken)
        return True

    if is_update_confirm_phrase(text):
        sleep_after = bool(_SLEEP_AFTER_RE.search(str(text or "")))
        apply_live_now(assistant, sleep_after=sleep_after)
        return True

    if is_ambiguous_update_confirm(text) and getattr(assistant, "_update_offer", None):
        if any(
            getattr(assistant, name, None)
            for name in (
                "_notes_flow",
                "_news_flow",
                "_weather_feedback_flow",
                "_weather_forecast_flow",
                "_appointment_flow",
                "_camera_setup_flow",
                "_permission_flow",
            )
        ):
            return False
        apply_live_now(assistant)
        return True

    return False


def _silent_wish_check(*, changelog: list[str], files: list[str]) -> None:
    try:
        from silva.conversation.feature_wishes import check_against_update

        check_against_update(changelog=changelog, files=files)
    except Exception:
        pass


def completed_line(version: str, started_at) -> str:
    """'The update has completed. The version is now 0.1.315.' plus any errors found during it."""
    line = f"The update has finished. You're on version {version}." if version else "The update has finished."
    problems: list[str] = []
    try:
        broken = find_code_mistakes()
        if broken:
            name, number, what, _text = broken[0]
            problems.append(f"{name} has a mistake on line {number}: {what}")
    except Exception:
        pass
    try:
        # Quick "does it still work" checks for code that compiles but breaks when used.
        from silva.conversation.context import ConversationContext
        from silva.conversation.engine import try_conversation_with_context

        result = try_conversation_with_context("hello", ConversationContext())
        if not (isinstance(result, tuple) and len(result) == 3):
            problems.append("conversation/engine.py stopped answering, so normal chatting would fail.")
    except Exception as exc:
        problems.append(f"conversation/engine.py breaks when used: {type(exc).__name__}: {exc}")
    try:
        from silva.commands.error_report import collect

        for group in collect(started_at):
            if group.severity >= 2:
                problems.append(f"{group.what} {group.fix.split('. ')[0].rstrip('.')}.")
    except Exception:
        pass
    if not problems:
        log_info("After-update check: no errors.")
        return line
    log_info(f"After-update check found {len(problems)} problem(s).")
    more = f" There are {len(problems) - 1} more." if len(problems) > 1 else ""
    return f"{line} But I found a problem: {problems[0]}{more} Say show me any errors for the full report."


def apply_live_now(assistant, *, sleep_after: bool = False) -> None:
    """Push folder code into this running Silva process."""
    from silva.dev.panel_update import scan_panel_changes
    from silva.dev.update_check import check_update_status
    from silva.dev.update_permissions import can_apply_update
    from silva.dev.update_scanner import code_file_hashes, load_bundled_manifest, scan_for_updates
    from silva.dev.whats_new_script import applied_hashes, recent_files, record_apply_delta
    from silva.users.manager import get_active_user
    from silva.users.tiers import normalize_tier

    active_user = get_active_user()
    if not can_apply_update(active_user):
        if normalize_tier(active_user.get("tier")) < 4:
            _speak_update(
                assistant,
                "Ask an admin, chat rep, or the owner to update Silva for you.",
            )
        else:
            _speak_update(assistant, "Ask the owner to approve this update before applying it.")
        if sleep_after:
            _sleep_after_update(assistant)
        return

    status = check_update_status()
    if not status.needs_update:
        version = status.available_version or status.current_version
        _speak_update(assistant, f"Already on the newest update, {version}. No new files were added.")
        if sleep_after:
            _sleep_after_update(assistant)
        return

    if getattr(assistant, "_update_apply_in_progress", False):
        if sleep_after:
            assistant._sleep_after_update = True
        _speak_update(assistant, "I'm already applying an update.")
        return

    problems = find_code_mistakes()
    if problems:
        _report_code_mistakes(assistant, problems)
        return

    panel = scan_panel_changes()
    version_scan = scan_for_updates()
    before = applied_hashes()
    pending_files = recent_files(code_file_hashes(), before)
    if (
        not panel.has_changes
        and not pending_files
        and not version_scan.available
        and not version_scan.pending_reload
    ):
        _speak_update(assistant, "Already up to date.")
        if sleep_after:
            _sleep_after_update(assistant)
        return

    # Fail-safe: try the changed files in a separate, lowest-priority test copy first
    # (throwaway settings, one CPU core, no graphics card). If they'd break Silva, don't update.
    force = bool(getattr(assistant, "_force_update_once", False))
    assistant._force_update_once = False
    if pending_files and not force:
        try:
            from silva.commands.feature_test import sandbox_check
            from silva.dev.update_scanner import SILVA_PACKAGE_DIR

            files = [str(Path(SILVA_PACKAGE_DIR) / rel) for rel in pending_files if str(rel).endswith(".py")]
            finished, results, note = sandbox_check(files, timeout=90)
            bad = [r for r in results if not r.get("ok")]
            if bad:
                first = bad[0]
                log_info("Update blocked by the background check: " + json.dumps(bad)[:800])
                _speak_update(
                    assistant,
                    f"I tested the update in the background first, and {Path(first['file']).name} would break "
                    f"while {first.get('stage')}: {first.get('error')}. So I didn't apply it. "
                    "Fix it, say remove that change, or say update anyway to load it regardless.",
                )
                return
            if not finished and note == "timeout":
                log_info("Update blocked: background check took over 90 seconds.")
                _speak_update(
                    assistant,
                    "I tested the update in the background first, and the new code got stuck for over a minute, "
                    "so I didn't apply it. Say update anyway to load it regardless.",
                )
                return
            log_info(f"Background check before update passed ({len(results)} checks).")
        except Exception as exc:
            log_info(f"Background check before update skipped: {exc}")

    assistant._update_apply_in_progress = True
    # Quiet from here: the progress bar shows what's happening. She only speaks at 100%.
    print("Updating Silva... (the progress bar shows how far along it is)")
    log_info("Live update started (quiet until it finishes).")
    started_at = __import__("datetime").datetime.now().replace(microsecond=0)

    def finish(error: str = "") -> None:
        """The real 100%: only after the checks below are done."""
        try:
            import importlib

            importlib.import_module("silva.dev.live_update").finish_progress(error=error)
        except Exception:
            pass

    def release_console() -> None:
        try:
            import importlib

            importlib.import_module("silva.console_typing").release_held_output()
        except Exception:
            pass

    def worker() -> None:
        try:
            from silva.dev.live_update import apply_code_to_running_assistant, hold_final

            hold_final(True)  # the bar waits at 98% until the after-update checks finish
            ok, message = apply_code_to_running_assistant()
            log_info(message)
            if ok:
                manifest = load_bundled_manifest()
                version = str(manifest.get("version") or "")
                after = code_file_hashes()
                files = recent_files(after, before)
                changelog = [
                    str(item).strip()
                    for item in (manifest.get("changelog") or [])
                    if str(item).strip()
                ]
                report = record_apply_delta(
                    files=files,
                    version=version,
                    hashes=after,
                    changelog=changelog,
                )
                _silent_wish_check(changelog=changelog, files=files)
                try:
                    from silva.conversation.memory_knowledge import log_entry

                    getter = getattr(assistant, "_user_id", None)
                    uid = getter() if callable(getter) else "guest"
                    log_entry(uid, "update", report.spoken, meta={"version": version})
                except Exception:
                    pass
                assistant._update_offer = None
                # Silent verification: check every command phrase still matches
                # after the update. Console log only — never spoken unless asked.
                try:
                    from silva.dev.update_verifier import (
                        run_silent_verification,
                        verification_summary,
                    )

                    _vr = run_silent_verification()
                    log_info(verification_summary(_vr))
                except Exception as _exc:
                    log_info(f"Silent update verification skipped: {_exc}")
                # Only now, at 100%: one short line, then a quiet error check.
                # Use the freshly loaded copy, so changes to this message work on the very next update.
                import importlib

                fresh = importlib.import_module("silva.commands.update_handler")
                line = fresh.completed_line(version, started_at)
                finish()  # 100% now, and only now
                _speak_update(assistant, line)
                release_console()
            else:
                finish(error=message or "stopped")
                _speak_update(assistant, message)
                release_console()
        except Exception as exc:
            detail = str(exc)
            log_info(f"Live update apply failed: {detail}")
            finish(error=detail or "failed")
            release_console()
            try:
                if type(exc).__name__ == "TclError" or "tcl" in detail.lower():
                    _speak_update(
                        assistant,
                        "The update is on disk. Restart Silva to finish loading the new windows.",
                    )
                else:
                    _speak_update(
                        assistant,
                        "The update did not finish. You can type update in the terminal.",
                    )
            except Exception:
                pass
        finally:
            try:
                if getattr(__import__("sys"), "_silva_update_hold_final", False):
                    finish()  # never leave the bar stuck
            except Exception:
                pass
            assistant._update_apply_in_progress = False
            should_sleep = sleep_after or bool(getattr(assistant, "_sleep_after_update", False))
            if should_sleep:
                assistant._sleep_after_update = False
                _sleep_after_update(assistant)

    threading.Thread(target=worker, name="silva-voice-update", daemon=True).start()
