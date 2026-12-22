"""The program guide window: your programs on the left, and for the one you pick, every way to bring it up,
how to start it, its controls and the phrases that control it, in categories (styled like the command list)."""

from __future__ import annotations

import tkinter as tk
from tkinter import scrolledtext

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

BG, PANEL, FG, DIM, HEAD, ACCENT = "#101418", "#0B1210", "#E8EEF2", "#9AA8B2", "#7FD8FF", "#24323C"
_windows: dict = {}   # one window per kind (programs, tasks)


def show_program_guide(guides: list[dict], title: str = "Silva program guide",
                       header: str = "Your programs: how to bring them up and control them") -> bool:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent, guides, title, header))
    except tk.TclError:
        return False
    return True


def _fill(body: scrolledtext.ScrolledText, g: dict) -> None:
    body.configure(state="normal")
    body.delete("1.0", "end")
    body.insert("end", g["title"] + "\n", "title")
    for heading, lines in g["categories"]:
        body.insert("end", "\n" + heading + "\n", "head")
        for line in lines:
            body.insert("end", "  •  " + line + "\n", "line")
    body.configure(state="disabled")
    body.yview_moveto(0)


def build(parent: tk.Misc, guides: list[dict], title: str = "Silva program guide",
          header: str = "Your programs: how to bring them up and control them") -> tk.Toplevel:
    window = tk.Toplevel(parent)
    window.title(title)
    window.configure(bg=BG)
    window.geometry(geometry_on_monitor(860, 660, anchor="center"))
    tk.Label(window, text=header, bg=BG, fg=FG,
             font=("Segoe UI", 14, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
    row = tk.Frame(window, bg=BG)
    row.pack(fill="both", expand=True, padx=12, pady=(0, 12))
    names = tk.Listbox(row, bg=PANEL, fg=FG, selectbackground=ACCENT, selectforeground=FG, activestyle="none",
                       font=("Segoe UI", 11), relief="flat", highlightthickness=0, width=24, exportselection=False)
    names.pack(side="left", fill="y", padx=(0, 10))
    body = scrolledtext.ScrolledText(row, wrap="word", bg=PANEL, fg=FG, insertbackground=FG, font=("Segoe UI", 11),
                                     relief="flat", padx=12, pady=8)
    body.pack(side="left", fill="both", expand=True)
    body.tag_configure("title", font=("Segoe UI", 15, "bold"), foreground=FG)
    body.tag_configure("head", font=("Segoe UI", 12, "bold"), foreground=HEAD, spacing1=6)
    body.tag_configure("line", font=("Segoe UI", 11), foreground=FG, lmargin1=8, lmargin2=30, spacing1=2)
    for g in guides:
        names.insert("end", g["title"])

    def pick(_event=None) -> None:
        sel = names.curselection()
        if sel:
            _fill(body, guides[sel[0]])

    names.bind("<<ListboxSelect>>", pick)
    if guides:
        names.selection_set(0)
        _fill(body, guides[0])
    window.names, window.body = names, body
    return window


def _open(parent: tk.Misc, guides: list[dict], title: str = "Silva program guide",
          header: str = "Your programs: how to bring them up and control them") -> None:
    current = _windows.get(title)
    if current is not None:
        try:
            if current.winfo_exists():
                unregister(current)
                current.destroy()
        except tk.TclError:
            pass
    window = build(parent, guides, title, header)
    _windows[title] = window
    register(window, persistent=True)

    def close() -> None:
        unregister(window)
        if _windows.get(title) is window:
            _windows.pop(title, None)
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)
    window.lift()
