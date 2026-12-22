"""Item list for a saved video. Stop ends the voice and leaves this window up."""

from __future__ import annotations

import tkinter as tk
from tkinter import scrolledtext

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

_window: tk.Toplevel | None = None


def show_checklist(title: str, items: list[str], steps: list[str] | None = None) -> bool:
    rows = [str(item).strip() for item in items if str(item).strip()]
    stages = [str(step).strip() for step in (steps or []) if str(step).strip()]
    if not rows and not stages:
        return False
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent, str(title or "Saved video"), rows, stages))
    except tk.TclError:
        return False
    return True


def _body(items: list[str], steps: list[str]) -> str:
    lines: list[str] = []
    if items:
        lines.append("Items")
        lines.append("")
        lines.extend(f"{index}. {item}" for index, item in enumerate(items, start=1))
    if steps:
        if lines:
            lines.extend(["", ""])
        lines.append("How to assemble it")
        lines.append("")
        lines.extend(f"{index}. {step}" for index, step in enumerate(steps, start=1))
    return "\n".join(lines)


def _open(parent: tk.Misc, title: str, items: list[str], steps: list[str] | None = None) -> None:
    global _window
    current = _window
    if current is not None:
        try:
            if current.winfo_exists():
                current.destroy()
        except tk.TclError:
            pass
        _window = None
    window = tk.Toplevel(parent)
    _window = window
    window.title("Silva items")
    window.configure(bg="#101418")
    height = 680 if steps else 520
    window.geometry(geometry_on_monitor(520, height, anchor="center"))
    register(window, persistent=True)

    tk.Label(
        window,
        text=title,
        bg="#101418",
        fg="#E8EEF2",
        font=("Segoe UI", 13, "bold"),
        anchor="w",
        wraplength=440,
        justify="left",
    ).pack(fill="x", padx=14, pady=(12, 4))

    body = scrolledtext.ScrolledText(
        window,
        wrap="word",
        bg="#0B1210",
        fg="#E8EEF2",
        insertbackground="#E8EEF2",
        font=("Segoe UI", 12),
        relief="flat",
        padx=10,
        pady=8,
    )
    body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
    body.insert("1.0", _body(items, list(steps or [])))
    body.configure(state="disabled")

    def close() -> None:
        global _window
        unregister(window)
        if _window is window:
            _window = None
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)
