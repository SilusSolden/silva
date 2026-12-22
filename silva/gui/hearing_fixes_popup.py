"""Your hearing fixes, one at a time: go through them and delete the ones you don't want.

Opened by saying "list all the ways I told you how to issue commands if you mishear me".
Built-in sound-alikes (like "break up" waking her) can be switched off here too, and back on.
"""

from __future__ import annotations

import tkinter as tk

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

BG, CARD, FG, DIM, CYAN, RED, GREEN = "#101418", "#16202A", "#E8EEF2", "#8A9AA8", "#3FD0E8", "#E05A5A", "#4FD08A"
_window: tk.Toplevel | None = None


def show_hearing_fixes(user: str) -> bool:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent, user))
    except tk.TclError:
        return False
    return True


class HearingFixes:
    """One card at a time (Back / Next), and the whole list underneath to jump around."""

    def __init__(self, window: tk.Misc, user: str):
        self.window, self.user, self.i = window, user, 0
        self.rows: list[dict] = []
        tk.Label(window, text="Hearing fixes", bg=BG, fg=FG, font=("Segoe UI", 14, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(window, text="When I hear the left side, I take it as the right side. Delete any you don't want.",
                 bg=BG, fg=DIM, font=("Segoe UI", 10), anchor="w", justify="left", wraplength=520).pack(fill="x", padx=14, pady=(0, 8))
        card = tk.Frame(window, bg=CARD, highlightbackground=CYAN, highlightthickness=1)
        card.pack(fill="x", padx=12)
        self.count = tk.Label(card, bg=CARD, fg=DIM, font=("Segoe UI", 10), anchor="w")
        self.count.pack(fill="x", padx=12, pady=(8, 0))
        self.heard = tk.Label(card, bg=CARD, fg=FG, font=("Segoe UI", 13, "bold"), anchor="w", justify="left", wraplength=500)
        self.heard.pack(fill="x", padx=12, pady=(4, 0))
        self.meant = tk.Label(card, bg=CARD, fg=CYAN, font=("Segoe UI", 12), anchor="w", justify="left", wraplength=500)
        self.meant.pack(fill="x", padx=12)
        self.how = tk.Label(card, bg=CARD, fg=DIM, font=("Segoe UI", 10), anchor="w", justify="left", wraplength=500)
        self.how.pack(fill="x", padx=12, pady=(2, 8))
        bar = tk.Frame(card, bg=CARD)
        bar.pack(fill="x", padx=12, pady=(0, 10))
        self.back = tk.Button(bar, text="◀ Back", command=lambda: self.go(-1), bg=BG, fg=FG, relief="flat", padx=10)
        self.back.pack(side="left")
        self.next = tk.Button(bar, text="Next ▶", command=lambda: self.go(1), bg=BG, fg=FG, relief="flat", padx=10)
        self.next.pack(side="left", padx=6)
        self.delete = tk.Button(bar, text="Delete", command=self.ask_delete, bg=RED, fg="white", relief="flat", padx=12)
        self.delete.pack(side="right")
        self.confirm = tk.Frame(card, bg=CARD)
        tk.Label(self.confirm, text="Delete this one for good?", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
        tk.Button(self.confirm, text="Yes, delete", command=self.do_delete, bg=RED, fg="white", relief="flat", padx=10).pack(side="left", padx=6)
        tk.Button(self.confirm, text="Keep it", command=self.hide_confirm, bg=BG, fg=FG, relief="flat", padx=10).pack(side="left")
        tk.Label(window, text="All of them (click one to jump to it)", bg=BG, fg=DIM, font=("Segoe UI", 10), anchor="w").pack(fill="x", padx=14, pady=(10, 2))
        frame = tk.Frame(window, bg=BG)
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        scroll = tk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        self.listbox = tk.Listbox(frame, bg="#0B1210", fg=FG, font=("Segoe UI", 10), relief="flat", selectbackground="#24435A",
                                  activestyle="none", yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.listbox.yview)
        self.listbox.bind("<<ListboxSelect>>", self.jump)
        self.reload()

    def reload(self) -> None:
        from silva.conversation import hearing_fixes

        self.rows = hearing_fixes.entries(self.user)
        self.listbox.delete(0, "end")
        for r in self.rows:
            mark = "" if r["on"] else "  (off)"
            self.listbox.insert("end", f"[{r['group']}]  {r['heard']}  →  {r['meant']}{mark}")
            if not r["on"]:
                self.listbox.itemconfig("end", fg=DIM)
        self.i = max(0, min(self.i, len(self.rows) - 1))
        self.show()

    def show(self) -> None:
        self.hide_confirm()
        if not self.rows:
            self.count.config(text="Nothing here")
            self.heard.config(text="No hearing fixes yet.")
            self.meant.config(text="")
            self.how.config(text="")
            self.delete.config(state="disabled")
            return
        r = self.rows[self.i]
        self.count.config(text=f"{self.i + 1} of {len(self.rows)}  ·  {r['group']}" + ("" if r["on"] else "  ·  switched off"))
        self.heard.config(text=f"I hear:  “{r['heard']}”")
        self.meant.config(text=f"I take it as:  “{r['meant']}”")
        self.how.config(text=r["how"])
        self.delete.config(text="Delete", bg=RED, state="normal", command=self.ask_delete)
        self.back.config(state="normal" if self.i > 0 else "disabled")
        self.next.config(state="normal" if self.i < len(self.rows) - 1 else "disabled")
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(self.i)
        self.listbox.see(self.i)

    def go(self, step: int) -> None:
        self.i = max(0, min(len(self.rows) - 1, self.i + step))
        self.show()

    def jump(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if sel and sel[0] != self.i:
            self.i = sel[0]
            self.show()

    def ask_delete(self) -> None:
        if self.rows:
            self.confirm.pack(fill="x", padx=12, pady=(0, 10))

    def hide_confirm(self) -> None:
        self.confirm.pack_forget()

    def do_delete(self) -> None:
        from silva.conversation import hearing_fixes

        if self.rows:
            hearing_fixes.delete(self.user, self.rows[self.i]["id"])
        self.reload()

    def turn_on(self) -> None:
        from silva.conversation import hearing_fixes

        if self.rows:
            hearing_fixes.turn_back_on(self.rows[self.i]["id"])
        self.reload()


def _open(parent: tk.Misc, user: str) -> None:
    global _window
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
    window.title("Silva hearing fixes")
    window.configure(bg=BG)
    window.geometry(geometry_on_monitor(580, 600, anchor="center"))
    register(window, persistent=True)
    HearingFixes(window, user)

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
