"""A small text box for planner requests when the microphone is not being used."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from silva.logger import log_error, log_info


def show_planner_type_box(on_submit: Callable[[str], None]) -> bool:
    try:
        from silva.gui.display_host import host_root
    except Exception:
        return False
    parent = host_root()
    if parent is None:
        log_info("Planner text box skipped — display host is not ready.")
        return False

    def build() -> None:
        try:
            window = tk.Toplevel(parent)
            window.title("Planner")
            window.geometry("460x220")
            tk.Label(
                window,
                text="Type the pictures to look up, or a bug to save.",
                anchor="w",
            ).pack(fill="x", padx=12, pady=(12, 4))
            box = tk.Text(window, height=6, wrap="word", font=("Segoe UI", 11))
            box.pack(fill="both", expand=True, padx=12, pady=4)
            box.focus_set()

            def submit() -> None:
                value = box.get("1.0", "end").strip()
                window.destroy()
                if value:
                    on_submit(value)

            tk.Button(window, text="Look up", command=submit).pack(pady=(0, 12))
            window.bind("<Control-Return>", lambda _event: submit())
        except Exception as exc:
            log_error("Planner text box failed", exc=exc)

    try:
        parent.after(0, build)
    except Exception as exc:
        log_error("Planner text box schedule failed", exc=exc)
        return False
    return True
