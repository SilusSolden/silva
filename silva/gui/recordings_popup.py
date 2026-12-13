"""List every recording Silva has saved, from every folder she has used."""

from __future__ import annotations

import os
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info
from silva.recordings_library import current_recordings_dir, format_saved_time

_popup_lock = threading.Lock()
_popup: tk.Toplevel | None = None


def show_recordings_popup(files: list[Path]) -> bool:
    global _popup

    def _build(parent: tk.Misc) -> None:
        global _popup
        try:
            window = _RecordingsWindow(parent, files)
        except Exception as exc:
            log_error("Recordings list failed", exc=exc)
            return
        with _popup_lock:
            _popup = window.dialog
        log_info(f"Recordings list opened with {len(files)} file(s).")

    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None

    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return True
        except tk.TclError as exc:
            log_error("Recordings list could not use the display host", exc=exc)

    def _run() -> None:
        root = tk.Tk()
        root.withdraw()
        register(root)
        try:
            _build(root)
            root.mainloop()
        finally:
            unregister(root)
            try:
                root.destroy()
            except tk.TclError:
                pass

    threading.Thread(target=_run, name="silva-recordings-list", daemon=True).start()
    return True


class _RecordingsWindow:
    def __init__(self, parent: tk.Misc, files: list[Path]) -> None:
        self._files = list(files)
        self.dialog = tk.Toplevel(parent)
        register(self.dialog)
        self.dialog.title("Silva recordings")
        self.dialog.attributes("-topmost", True)
        self.dialog.protocol("WM_DELETE_WINDOW", self._close)
        self.dialog.geometry(geometry_on_monitor(640, 460, anchor="center"))

        body = tkfont.Font(family="Segoe UI", size=10)
        title = tkfont.Font(family="Segoe UI", size=11, weight="bold")
        folder = current_recordings_dir()
        where = str(folder) if folder else "Not chosen yet"
        tk.Label(self.dialog, text="Recordings Silva has saved", font=title, fg="#1A237E").pack(pady=(12, 2))
        tk.Label(
            self.dialog,
            text=f"Current save folder: {where}",
            font=body,
            fg="#455A64",
            wraplength=600,
        ).pack(pady=(0, 8))

        frame = tk.Frame(self.dialog)
        frame.pack(fill="both", expand=True, padx=12)
        self._list = tk.Listbox(frame, font=body, activestyle="none")
        self._list.pack(side="left", fill="both", expand=True)
        scroll = tk.Scrollbar(frame, command=self._list.yview)
        scroll.pack(side="right", fill="y")
        self._list.config(yscrollcommand=scroll.set)
        for path in self._files:
            self._list.insert(tk.END, f"{format_saved_time(path)}  {path}")

        actions = tk.Frame(self.dialog)
        actions.pack(pady=12)
        tk.Button(actions, text="Open", font=body, command=self._open_file, width=12).pack(side="left", padx=4)
        tk.Button(actions, text="Open Folder", font=body, command=self._open_folder, width=12).pack(side="left", padx=4)
        tk.Button(actions, text="Close", font=body, command=self._close, width=10).pack(side="left", padx=4)

    def _selected(self) -> Path | None:
        selection = self._list.curselection()
        if not selection:
            return None
        return self._files[selection[0]]

    def _open_file(self) -> None:
        path = self._selected()
        if path is None or not path.is_file():
            return
        os.startfile(path)  # noqa: S606 — the owner asked to open their own recording

    def _open_folder(self) -> None:
        path = self._selected()
        folder = path.parent if path is not None else current_recordings_dir()
        if folder is None or not folder.is_dir():
            return
        os.startfile(folder)  # noqa: S606 — the owner asked to open their recordings folder

    def _close(self) -> None:
        global _popup
        with _popup_lock:
            if _popup is self.dialog:
                _popup = None
        if self.dialog.winfo_exists():
            unregister(self.dialog)
            self.dialog.destroy()
