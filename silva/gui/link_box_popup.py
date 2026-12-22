"""A small box for a link. Nothing is opened in a browser from here."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from silva.gui.display_manager import register, unregister


def open_link_box(
    on_submit: Callable[[str], None],
    *,
    title: str = "Link for Silva",
    prompt: str = "Paste a link. I'll read it here. I won't open a search page.",
    button: str = "Save link",
    allow_empty: bool = False,
) -> None:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return
    try:
        parent.after(0, lambda: _open(parent, on_submit, title, prompt, button, allow_empty))
    except tk.TclError:
        return


def _open(
    parent: tk.Misc,
    on_submit: Callable[[str], None],
    title: str,
    prompt: str,
    button: str,
    allow_empty: bool,
) -> None:
    window = tk.Toplevel(parent)
    window.title(title)
    window.geometry("560x180")
    window.configure(bg="#101418")
    register(window)
    tk.Label(
        window,
        text=prompt,
        bg="#101418",
        fg="#E8EEF2",
        anchor="w",
        wraplength=520,
        justify="left",
    ).pack(fill="x", padx=12, pady=(12, 6))
    entry = tk.Entry(window, bg="#0B1210", fg="#E8EEF2", insertbackground="#E8EEF2")
    entry.pack(fill="x", padx=12, pady=6)
    entry.focus_set()

    def close() -> None:
        unregister(window)
        try:
            window.destroy()
        except tk.TclError:
            pass

    def submit(_event: object = None) -> None:
        text = entry.get().strip()
        close()
        if text or allow_empty:
            on_submit(text)

    tk.Button(window, text=button, command=submit).pack(anchor="e", padx=12, pady=(4, 12))
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Return>", submit)
