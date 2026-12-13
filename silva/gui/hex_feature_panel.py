"""One system-panel feature at a time, in the same panel style."""

from __future__ import annotations

import tkinter as tk
from tkinter import scrolledtext, ttk

from silva.gui.hex_features import HexFeature
from silva.users.manager import get_active_user

INK = "#263238"
MUTED = "#546E7A"


def build_feature_body(parent: tk.Misc, app, feature: HexFeature) -> None:
    for child in parent.winfo_children():
        child.destroy()
    body = tk.Frame(parent, bg="#F4F7F8")
    body.pack(fill="both", expand=True)
    action = str(feature.action or "")
    if action.startswith("capability:"):
        _capability(body, action.split(":", 1)[1], feature)
        return
    builder = _BUILDERS.get(action, _about)
    builder(body, app, feature)


def _label(parent: tk.Misc, text: str) -> None:
    tk.Label(parent, text=text, bg="#F4F7F8", fg=INK, font=("Segoe UI", 10), wraplength=460, justify="left").pack(
        anchor="w", padx=12, pady=(8, 4)
    )


def _status_label(parent: tk.Misc) -> tk.StringVar:
    variable = tk.StringVar(value="")
    tk.Label(parent, textvariable=variable, bg="#F4F7F8", fg=MUTED, font=("Segoe UI", 9), wraplength=460, justify="left").pack(
        anchor="w", padx=12, pady=(4, 8)
    )
    return variable


def _button(parent: tk.Misc, text: str, command) -> None:
    tk.Button(
        parent,
        text=text,
        command=command,
        bg="#0C3140",
        fg="#E7F7FF",
        activebackground="#14506A",
        activeforeground="#FFFFFF",
        relief="flat",
        padx=10,
        pady=4,
    ).pack(anchor="w", padx=12, pady=(0, 8))


def _box(parent: tk.Misc, height: int = 8) -> scrolledtext.ScrolledText:
    widget = scrolledtext.ScrolledText(parent, height=height, wrap="word", font=("Segoe UI", 10))
    widget.pack(fill="both", expand=True, padx=12, pady=(0, 8))
    return widget


def _user() -> dict:
    return get_active_user() or {}


def _about(parent: tk.Misc, _app, feature: HexFeature) -> None:
    for line in feature.lines:
        _label(parent, line)


def _needs_app(parent: tk.Misc, app) -> bool:
    if app is None:
        _label(parent, "Open this from the system panel to use it.")
        return False
    return True


def _tests(parent: tk.Misc, app, feature: HexFeature) -> None:
    if not _needs_app(parent, app):
        return
    kind = feature.action.split(":", 1)[1]
    status = _status_label(parent)
    output = _box(parent, 14)

    def refresh() -> None:
        if not output.winfo_exists():
            return
        status.set(app._test_status.cget("text"))
        current = app._test_output.get("1.0", "end-1c")
        shown = output.get("1.0", "end-1c")
        if shown != current:
            output.delete("1.0", tk.END)
            output.insert("1.0", current)
        output.after(500, refresh)

    def run() -> None:
        if kind == "before":
            app._run_tests(before_update=True)
        elif kind == "after":
            app._run_tests(after_update=True)
        elif kind == "all":
            app._run_tests()
        refresh()

    if kind != "log":
        _button(parent, "Run", run)
    refresh()


def _train(parent: tk.Misc, app, feature: HexFeature) -> None:
    if not _needs_app(parent, app):
        return
    source = app._say_box if feature.action.endswith("say") else app._dont_say_box
    _label(parent, feature.lines[0])
    box = _box(parent, 12)
    box.insert("1.0", source.get("1.0", "end-1c"))
    status = _status_label(parent)

    def save() -> None:
        source.delete("1.0", tk.END)
        source.insert("1.0", box.get("1.0", "end-1c"))
        app._save_training()
        status.set(app._train_status.cget("text") or "Saved.")

    _button(parent, "Save training", save)


def _update_features(parent: tk.Misc, app, _feature: HexFeature) -> None:
    if not _needs_app(parent, app):
        return
    _label(parent, "One enabled feature per line.")
    box = _box(parent, 10)
    box.insert("1.0", app._features_box.get("1.0", "end-1c"))
    status = _status_label(parent)

    def save() -> None:
        app._features_box.delete("1.0", tk.END)
        app._features_box.insert("1.0", box.get("1.0", "end-1c"))
        status.set("Feature list updated for the next publish.")

    _button(parent, "Keep this list", save)


def _update_scan(parent: tk.Misc, app, _feature: HexFeature) -> None:
    if not _needs_app(parent, app):
        return
    status = _status_label(parent)
    output = _box(parent, 12)

    def scan() -> None:
        app._scan_changes()
        status.set(app._update_status.cget("text"))
        output.delete("1.0", tk.END)
        output.insert("1.0", app._update_log.get("1.0", "end-1c"))

    _button(parent, "Scan changes", scan)


def _update_publish(parent: tk.Misc, app, _feature: HexFeature) -> None:
    if not _needs_app(parent, app):
        return
    _label(parent, "Publishes the update you already scanned. Nothing else in this panel runs.")
    status = _status_label(parent)
    status.set(app._update_status.cget("text"))
    _button(parent, "Update Silva", app._apply_live_update)


def _requests(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.users.feature_requests import (
        approve_feature_request,
        block_feature_requests,
        list_pending_feature_requests,
    )

    _label(parent, "Select one request, then approve or block it.")
    items: list[dict] = []
    listing = tk.Listbox(parent, height=8, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=(0, 8))
    status = _status_label(parent)

    def selected() -> dict | None:
        picked = listing.curselection()
        if not picked:
            return None
        index = int(picked[0])
        if 0 <= index < len(items):
            return items[index]
        return None

    def refresh() -> None:
        items.clear()
        items.extend(list_pending_feature_requests())
        listing.delete(0, tk.END)
        for item in items:
            listing.insert(tk.END, f"{item.get('user_name') or 'Guest'}: {item.get('feature') or ''}")
        status.set(f"{len(items)} pending.")

    def review(approve: bool) -> None:
        item = selected()
        if not item:
            status.set("Select one request first.")
            return
        user_id = str(item.get("user_id") or "")
        feature_name = str(item.get("feature") or "")
        reviewer = str(_user().get("id") or "owner")
        if approve:
            approve_feature_request(user_id, feature_name, approver_id=reviewer)
            status.set("Approved.")
        else:
            block_feature_requests(user_id, feature_name, by=reviewer)
            status.set("Blocked.")
        refresh()

    bar = tk.Frame(parent, bg="#F4F7F8")
    bar.pack(fill="x", padx=12)
    tk.Button(bar, text="Refresh", command=refresh).pack(side="left", padx=(0, 6))
    tk.Button(bar, text="Approve", command=lambda: review(True)).pack(side="left", padx=(0, 6))
    tk.Button(bar, text="Block", command=lambda: review(False)).pack(side="left")
    refresh()


def _queue_text(parent: tk.Misc, _app, feature: HexFeature) -> None:
    from silva.dev.admin_review_queue import queue_admin_update

    kind = feature.action.split(":", 1)[1]
    prompts = {
        "features": "Features to stage, one per line.",
        "notes": "Changelog lines for this update.",
        "code": "Snippet to check. It is not run.",
    }
    _label(parent, prompts.get(kind, "Stage this part of the update."))
    box = _box(parent, 10)
    status = _status_label(parent)

    def stage() -> None:
        text = box.get("1.0", "end-1c")
        try:
            if kind == "features":
                item = queue_admin_update(_user(), features=text.splitlines())
            elif kind == "notes":
                item = queue_admin_update(_user(), changelog=text.splitlines())
            else:
                from silva.dev.code_lab import check_python_snippet, format_check_result

                result = check_python_snippet(text)
                item = queue_admin_update(_user(), code=text, checks={"summary": result.summary})
                status.set(format_check_result(result))
                return
            status.set(f"Staged {item.get('id', '')}.")
        except PermissionError as exc:
            status.set(str(exc))

    _button(parent, "Stage this", stage)


def _queue_pending(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.admin_review_queue import list_pending_admin_reviews

    listing = tk.Listbox(parent, height=10, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=8)
    for item in list_pending_admin_reviews():
        listing.insert(tk.END, f"{item.get('kind') or 'update'}: {item.get('id') or ''}")
    if listing.size() == 0:
        _label(parent, "Nothing is waiting for review.")


def _code_check(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.code_lab import check_python_snippet, format_check_result

    _label(parent, "Paste one snippet. Silva checks it and does not run it.")
    box = _box(parent, 10)
    result = _box(parent, 6)
    status = _status_label(parent)

    def check() -> None:
        report = format_check_result(check_python_snippet(box.get("1.0", "end-1c")))
        result.delete("1.0", tk.END)
        result.insert("1.0", report)
        status.set("Check finished.")

    _button(parent, "Check code", check)


def _voice_basic(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    _label(
        parent,
        "After enrollment, everyday voice covers conversation, images, math, weather, news, notes, and playback. "
        "System controls stay off until the owner approves them.",
    )


def _voice_request(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.users.voice_access import VOICE_SCOPES, submit_voice_access_request

    _label(parent, "Ask for one control. This does not change the others.")
    scope = ttk.Combobox(parent, values=list(VOICE_SCOPES.values()), state="readonly")
    scope.pack(fill="x", padx=12, pady=(0, 8))
    if VOICE_SCOPES:
        scope.set(next(iter(VOICE_SCOPES.values())))
    reason = tk.Entry(parent, font=("Segoe UI", 10))
    reason.pack(fill="x", padx=12, pady=(0, 8))
    status = _status_label(parent)

    def send() -> None:
        label = scope.get()
        key = next((item for item, name in VOICE_SCOPES.items() if name == label), "")
        ok, _saved, message = submit_voice_access_request(_user(), key, reason.get())
        status.set(message if message else ("Request sent." if ok else "Could not send the request."))

    _button(parent, "Send request", send)


def _voice_pending(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.users.voice_access import list_pending_voice_access_requests, review_voice_access_request

    items: list[dict] = []
    listing = tk.Listbox(parent, height=8, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=(0, 8))
    status = _status_label(parent)

    def refresh() -> None:
        items.clear()
        items.extend(list_pending_voice_access_requests())
        listing.delete(0, tk.END)
        for item in items:
            listing.insert(tk.END, f"{item.get('from_name') or item.get('from_id')}: {item.get('scope')}")
        status.set(f"{len(items)} pending.")

    def review(approve: bool) -> None:
        picked = listing.curselection()
        if not picked:
            status.set("Select one request first.")
            return
        item = items[int(picked[0])]
        ok, _saved, message = review_voice_access_request(
            str(item.get("id") or ""),
            reviewer=_user(),
            approve=approve,
        )
        status.set(message or ("Updated." if ok else "Could not update that request."))
        refresh()

    bar = tk.Frame(parent, bg="#F4F7F8")
    bar.pack(fill="x", padx=12)
    tk.Button(bar, text="Approve", command=lambda: review(True)).pack(side="left", padx=(0, 6))
    tk.Button(bar, text="Deny", command=lambda: review(False)).pack(side="left")
    refresh()


def _capability(parent: tk.Misc, key: str, feature: HexFeature) -> None:
    from silva.users.admin_access import capability_states, set_capability
    from silva.users.manager import list_users

    _label(parent, feature.lines[0] if feature.lines else "One switch for one person.")
    users = list_users()
    labels = [f"{user.get('name') or user.get('id')} ({user.get('id')})" for user in users]
    picker = ttk.Combobox(parent, values=labels, state="readonly")
    picker.pack(fill="x", padx=12, pady=(0, 8))
    if labels:
        picker.set(labels[0])
    enabled = tk.BooleanVar(value=False)
    status = _status_label(parent)

    def current_user() -> dict | None:
        if not labels:
            return None
        try:
            return users[labels.index(picker.get())]
        except ValueError:
            return None

    def load_state(_event=None) -> None:
        user = current_user()
        if not user:
            return
        enabled.set(bool(capability_states(user).get(key)))

    def apply() -> None:
        user = current_user()
        if not user:
            status.set("Pick a person first.")
            return
        ok, message = set_capability(_user(), str(user.get("id") or ""), key, bool(enabled.get()))
        status.set(message or ("Saved." if ok else "Could not change that switch."))

    picker.bind("<<ComboboxSelected>>", load_state)
    tk.Checkbutton(parent, text="Allowed", variable=enabled, bg="#F4F7F8", font=("Segoe UI", 10)).pack(
        anchor="w", padx=12
    )
    _button(parent, "Save this switch", apply)
    load_state()


def _tasks_add(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.future_tasks import add_task

    _label(parent, "Type one future task.")
    entry = tk.Entry(parent, font=("Segoe UI", 10))
    entry.pack(fill="x", padx=12, pady=(0, 8))
    status = _status_label(parent)

    def add() -> None:
        text = entry.get().strip()
        if not text:
            status.set("Type the task first.")
            return
        record = add_task(text, created_by=str(_user().get("id") or ""))
        status.set(f"Saved {record.get('id', '')}.")
        entry.delete(0, tk.END)

    _button(parent, "Add task", add)


def _tasks_list(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.future_tasks import list_tasks

    listing = tk.Listbox(parent, height=12, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=8)
    for item in list_tasks():
        listing.insert(tk.END, f"{item.get('status') or 'open'}: {item.get('text') or ''}")
    if listing.size() == 0:
        _label(parent, "No future tasks yet.")


def _team_submit(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.team_updates import submit_update

    _label(parent, "Submit one update for review.")
    box = _box(parent, 6)
    status = _status_label(parent)

    def send() -> None:
        user = _user()
        record = submit_update(
            box.get("1.0", "end-1c"),
            user_id=str(user.get("id") or ""),
            user_name=str(user.get("name") or ""),
        )
        status.set(f"Submitted {record.get('id', '')}.")

    _button(parent, "Submit", send)


def _team_review(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.team_updates import approve_update, list_updates, reject_update

    items: list[dict] = []
    listing = tk.Listbox(parent, height=8, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=(0, 8))
    status = _status_label(parent)

    def refresh() -> None:
        items.clear()
        items.extend(list_updates(status="pending"))
        listing.delete(0, tk.END)
        for item in items:
            listing.insert(tk.END, f"{item.get('user_name') or 'Someone'}: {item.get('text') or ''}")
        status.set(f"{len(items)} waiting.")

    def review(approve: bool) -> None:
        picked = listing.curselection()
        if not picked:
            status.set("Select one update first.")
            return
        item = items[int(picked[0])]
        if approve:
            ok, message = approve_update(str(item.get("id") or ""), approver_id=str(_user().get("id") or ""))
        else:
            ok, message = reject_update(str(item.get("id") or ""), approver_id=str(_user().get("id") or ""))
        status.set(message or ("Updated." if ok else "Could not update that."))
        refresh()

    bar = tk.Frame(parent, bg="#F4F7F8")
    bar.pack(fill="x", padx=12)
    tk.Button(bar, text="Approve", command=lambda: review(True)).pack(side="left", padx=(0, 6))
    tk.Button(bar, text="Reject", command=lambda: review(False)).pack(side="left")
    refresh()


def _crosschat(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.conversation.crosschat_memory import add_instruction, list_instructions

    user_id = str(_user().get("id") or "guest")
    _label(parent, "Save one custom instruction for this person.")
    entry = tk.Entry(parent, font=("Segoe UI", 10))
    entry.pack(fill="x", padx=12, pady=(0, 8))
    status = _status_label(parent)
    existing = list_instructions(user_id=user_id)
    if existing:
        status.set("Latest: " + "; ".join(existing[-3:]))

    def save() -> None:
        ok = add_instruction(entry.get().strip(), user_id=user_id)
        status.set("Saved." if ok else "Could not save that instruction.")
        if ok:
            entry.delete(0, tk.END)

    _button(parent, "Save instruction", save)


def _deck(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.stream_deck import list_bindings

    user_id = str(_user().get("id") or "guest")
    listing = tk.Listbox(parent, height=12, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=8)
    bindings = list_bindings(user_id=user_id)
    if isinstance(bindings, dict):
        rows = list(bindings.values())
    else:
        rows = list(bindings or [])
    for item in rows:
        if isinstance(item, dict):
            listing.insert(
                tk.END,
                f"Page {item.get('page')} slot {item.get('slot')}: {item.get('label') or item.get('command') or ''}",
            )
    if listing.size() == 0:
        _label(parent, "No deck bindings yet.")


def _votes(parent: tk.Misc, _app, _feature: HexFeature) -> None:
    from silva.dev.feature_votes import list_dev_features

    listing = tk.Listbox(parent, height=12, font=("Segoe UI", 10))
    listing.pack(fill="both", expand=True, padx=12, pady=8)
    for item in list_dev_features():
        listing.insert(tk.END, f"{item.get('status') or ''}: {item.get('title') or item.get('id') or ''}")
    if listing.size() == 0:
        _label(parent, "No feature votes yet.")


_BUILDERS = {
    "about": _about,
    "tests:all": _tests,
    "tests:before": _tests,
    "tests:after": _tests,
    "tests:log": _tests,
    "train:say": _train,
    "train:ignore": _train,
    "update:features": _update_features,
    "update:scan": _update_scan,
    "update:publish": _update_publish,
    "requests:pending": _requests,
    "queue:features": _queue_text,
    "queue:notes": _queue_text,
    "queue:code": _queue_text,
    "queue:pending": _queue_pending,
    "code:check": _code_check,
    "voice:basic": _voice_basic,
    "voice:request": _voice_request,
    "voice:pending": _voice_pending,
    "tasks:add": _tasks_add,
    "tasks:list": _tasks_list,
    "team:submit": _team_submit,
    "team:review": _team_review,
    "crosschat:instruction": _crosschat,
    "deck:bindings": _deck,
    "dev:votes": _votes,
}
