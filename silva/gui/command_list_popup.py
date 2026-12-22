"""Readable command list. Stop ends the voice and leaves this window up."""

from __future__ import annotations

import tkinter as tk
from tkinter import scrolledtext

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

_window: tk.Toplevel | None = None


def show_command_list() -> bool:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent))
    except tk.TclError:
        return False
    return True


def _open(parent: tk.Misc) -> None:
    global _window
    from silva.commands.help_phrases import command_list_display

    current = _window
    if current is not None:
        try:
            if current.winfo_exists():
                current.lift()
                return
        except tk.TclError:
            current = None
    window = tk.Toplevel(parent)
    _window = window
    window.title("Silva commands")
    window.configure(bg="#101418")
    window.geometry(geometry_on_monitor(560, 640, anchor="center"))
    register(window, persistent=True)

    tk.Label(
        window,
        text="Commands",
        bg="#101418",
        fg="#E8EEF2",
        font=("Segoe UI", 14, "bold"),
        anchor="w",
    ).pack(fill="x", padx=14, pady=(12, 4))

    body = scrolledtext.ScrolledText(
        window,
        wrap="word",
        bg="#0B1210",
        fg="#E8EEF2",
        insertbackground="#E8EEF2",
        font=("Segoe UI", 11),
        relief="flat",
        padx=10,
        pady=8,
    )
    body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
    body.insert("1.0", command_list_display())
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
