"""Silent yes/no after startup when more than one monitor is connected."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import (
    geometry_on_monitor,
    list_monitors,
    monitor_choice_copy,
    ordered_monitors,
    place_console_on_preferred_monitor,
    save_monitor_choice,
    should_ask_monitor_choice,
)
from silva.logger import log_error, log_info

BG = "#FAFAFA"
ACCENT = "#1A237E"


def offer_monitor_choice() -> None:
    """Scan displays without speaking. Ask only when there is more than one and no saved choice."""
    monitors = list_monitors()
    if not should_ask_monitor_choice(monitors):
        if len(monitors) > 1:
            log_info("Monitor check: using the saved screen.")
        else:
            log_info("Monitor check: one display.")
        return
    log_info("Monitor check: more than one display. Asking which screen to open on next time.")
    _show_popup(assistant=None)


def reopen_monitor_choice(assistant=None) -> bool:
    """Show the save popup again so a wrong click can be replaced."""
    monitors = list_monitors()
    if len(ordered_monitors(monitors)) < 2:
        if assistant is not None:
            assistant.say("You only have one monitor, so there is nothing else to save.", interruptible=False)
        log_info("Monitor startup: one display.")
        return True
    if assistant is not None:
        assistant.say(
            "Monitor startup is open. Save first monitor keeps the main screen. "
            "Save second monitor keeps the other screen.",
            interruptible=False,
        )
    log_info("Monitor startup: showing the save popup again.")
    _show_popup(assistant=assistant)
    return True


def _show_popup(assistant=None) -> None:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return

    def _open() -> None:
        try:
            _MonitorChoicePopup(parent, assistant=assistant)
        except Exception as exc:
            log_error("Monitor choice popup failed", exc=exc)

    try:
        parent.after(0, _open)
    except Exception:
        _open()


class _MonitorChoicePopup:
    def __init__(self, parent: tk.Misc, assistant=None) -> None:
        self._closed = False
        self._assistant = assistant
        copy = monitor_choice_copy()
        dialog = tk.Toplevel(parent)
        self._dialog = dialog
        register(dialog)
        watch_shutdown(dialog)
        dialog.title("Silva")
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)
        dialog.protocol("WM_DELETE_WINDOW", self._dismiss)
        dialog.geometry(geometry_on_monitor(520, 280, anchor="center"))

        title_font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        body_font = tkfont.Font(family="Segoe UI", size=10)

        tk.Label(dialog, text=copy["title"], font=title_font, fg=ACCENT, bg=BG).pack(
            anchor="w", padx=18, pady=(16, 6)
        )
        for key in ("intro", "first", "second", "saved"):
            tk.Label(
                dialog,
                text=copy[key],
                font=body_font,
                fg="#263238",
                bg=BG,
                wraplength=480,
                justify="left",
            ).pack(anchor="w", padx=18, pady=(0, 4))

        row = tk.Frame(dialog, bg=BG)
        row.pack(anchor="e", padx=18, pady=(10, 16))
        tk.Button(row, text=copy["second_button"], width=20, command=lambda: self._choose("second")).pack(
            side="left", padx=(0, 8)
        )
        tk.Button(row, text=copy["first_button"], width=20, command=lambda: self._choose("primary")).pack(side="left")
        dialog.lift()
        try:
            dialog.focus_force()
        except tk.TclError:
            pass

    def _choose(self, choice: str) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            save_monitor_choice(choice)
            place_console_on_preferred_monitor()
            label = "second monitor" if choice == "second" else "first monitor"
            log_info(f"Monitor choice saved: {choice}. Window set to the {label}.")
            if self._assistant is not None:
                self._assistant.say(f"Saved. I will open on the {label}.", interruptible=False)
        except Exception as exc:
            log_error("Monitor choice save failed", exc=exc)
        self._close()

    def _dismiss(self) -> None:
        if self._closed:
            return
        self._closed = True
        log_info("Monitor choice left unset.")
        self._close()

    def _close(self) -> None:
        dialog = self._dialog
        try:
            if dialog.winfo_exists():
                unregister(dialog)
                dialog.destroy()
        except tk.TclError:
            pass
