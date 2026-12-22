"""Pick library wavs, a style, and Edge, pyttsx3, or Coqui for this user."""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk

from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error
from silva.media.voice_library import (
    add_voice_samples,
    add_wav_file,
    choice_for,
    describe_user,
    list_voices,
    record_sentence,
    remove_voice,
    save_choice,
    save_style,
    style_names,
    style_values,
)
from silva.media.voice_library_phrases import match_voice_library_speech

_popup: "VoiceLibraryTool | None" = None
_lock = threading.Lock()
_pending: list[str] = []
_DROP_QUEUE: queue.Queue[list[str]] = queue.Queue()


def _overlay_parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


def _active_user() -> dict:
    try:
        from silva.users.manager import get_active_user

        return get_active_user()
    except Exception:
        return {"id": "guest", "name": "guest", "role": "guest"}


class _WavDrop:
    _public_methods_ = ["DragEnter", "DragOver", "DragLeave", "Drop"]
    _com_interfaces_: list = []

    def DragEnter(self, data_object, key_state, point, effect):
        del data_object, key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragOver(self, key_state, point, effect):
        del key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragLeave(self):
        return None

    def Drop(self, data_object, key_state, point, effect):
        from win32com.shell import shellcon

        del key_state, point
        try:
            wavs = [path for path in _paths_from_drop(data_object) if path.lower().endswith(".wav")]
            if wavs:
                _DROP_QUEUE.put(wavs)
        except Exception as exc:
            log_error("Voice library drop failed", exc=exc)
            return shellcon.DROPEFFECT_NONE
        return shellcon.DROPEFFECT_COPY


def _paths_from_drop(data_object) -> list[str]:
    import pythoncom
    import win32con
    from win32com.shell import shell

    medium = data_object.GetData((win32con.CF_HDROP, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
    handle = getattr(medium, "data_handle", None)
    count = int(shell.DragQueryFile(handle, -1))
    paths = []
    for index in range(count):
        found = shell.DragQueryFile(handle, index)
        if found:
            paths.append(str(found))
    return paths


class VoiceLibraryTool:
    def __init__(self, parent: tk.Misc) -> None:
        self.user = _active_user()
        self.user_id = str(self.user.get("id") or "guest")
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("Silva voice library")
        self.dialog.geometry(geometry_on_monitor(860, 640, anchor="center", margin=24))
        self.dialog.minsize(720, 520)
        self.dialog.configure(bg="#12141a")
        register(self.dialog)
        watch_shutdown(self.dialog)
        self.dialog.bind("<Destroy>", self._on_destroy, add="+")

        who = describe_user(self.user)
        tk.Label(
            self.dialog,
            text=f"Voice library for {who}",
            bg="#12141a",
            fg="#d7dbe7",
            anchor="w",
            font=("Segoe UI", 12),
        ).pack(fill=tk.X, padx=12, pady=(10, 0))
        tk.Label(
            self.dialog,
            text="Wavs are references for Coqui. Silva does not play the recording as her voice. Edge and pyttsx3 stay one click away.",
            bg="#12141a",
            fg="#9aa3b5",
            anchor="w",
            wraplength=820,
            justify="left",
        ).pack(fill=tk.X, padx=12, pady=(2, 8))

        engines = tk.Frame(self.dialog, bg="#12141a")
        engines.pack(fill=tk.X, padx=12)
        self.engine = tk.StringVar(value="edge")
        for label, value in (("Edge TTS", "edge"), ("pyttsx3", "pyttsx3"), ("Coqui library", "coqui")):
            tk.Radiobutton(
                engines,
                text=label,
                value=value,
                variable=self.engine,
                bg="#12141a",
                fg="#d7dbe7",
                selectcolor="#1c2030",
                activebackground="#12141a",
                activeforeground="#d7dbe7",
                command=self._save_from_form,
            ).pack(side=tk.LEFT, padx=(0, 12))

        body = tk.Frame(self.dialog, bg="#12141a")
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)
        self.voices = tk.Listbox(body, selectmode=tk.EXTENDED, bg="#1c2030", fg="#d7dbe7", height=12)
        self.voices.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        buttons = tk.Frame(body, bg="#12141a")
        buttons.pack(side=tk.LEFT, fill=tk.Y, padx=(8, 0))
        ttk.Button(buttons, text="Add wav", command=self._add_file).pack(fill=tk.X, pady=2)
        ttk.Button(buttons, text="Record", command=self._record).pack(fill=tk.X, pady=2)
        ttk.Button(buttons, text="Remove", command=self._remove).pack(fill=tk.X, pady=2)
        ttk.Button(buttons, text="Use together", command=self._use_together).pack(fill=tk.X, pady=(12, 2))

        sound = tk.Frame(self.dialog, bg="#12141a")
        sound.pack(fill=tk.X, padx=12, pady=4)
        tk.Label(sound, text="Style", bg="#12141a", fg="#d7dbe7").pack(side=tk.LEFT)
        self.style = ttk.Combobox(sound, values=style_names(), state="readonly", width=16)
        self.style.pack(side=tk.LEFT, padx=8)
        self.style.bind("<<ComboboxSelected>>", self._apply_style)
        ttk.Button(sound, text="Save style", command=self._save_style).pack(side=tk.LEFT)

        self.speed = tk.DoubleVar(value=1.0)
        self.temperature = tk.DoubleVar(value=0.65)
        self.pitch = tk.DoubleVar(value=0.0)
        self._slider(sound, "Speed", self.speed, 0.7, 1.4)
        self._slider(sound, "Variation", self.temperature, 0.2, 1.0)
        self._slider(sound, "Pitch", self.pitch, -6.0, 6.0)

        hear = tk.Frame(self.dialog, bg="#12141a")
        hear.pack(fill=tk.X, padx=12, pady=8)
        self.preview = ttk.Entry(hear)
        self.preview.insert(0, "This is my voice library.")
        self.preview.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(hear, text="Hear this line", command=self._hear).pack(side=tk.LEFT, padx=(8, 0))

        self.status = tk.Label(
            self.dialog,
            text="Drop wav files here, or record one. Each user keeps their own voice.",
            bg="#12141a",
            fg="#d7dbe7",
            anchor="w",
        )
        self.status.pack(fill=tk.X, padx=12, pady=(0, 10))
        self._rows: list[dict] = []
        self._drop_ready = False
        self._load_form()
        self.dialog.after(200, self._poll_drops)
        self.dialog.after(300, self._arm_drop)

    def _slider(self, parent, label: str, variable: tk.DoubleVar, low: float, high: float) -> None:
        tk.Label(parent, text=label, bg="#12141a", fg="#9aa3b5").pack(side=tk.LEFT, padx=(12, 4))
        tk.Scale(
            parent,
            from_=low,
            to=high,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=variable,
            length=110,
            bg="#12141a",
            fg="#d7dbe7",
            highlightthickness=0,
            troughcolor="#1c2030",
        ).pack(side=tk.LEFT)

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _on_destroy(self, event) -> None:
        global _popup
        if event.widget is not self.dialog:
            return
        unregister(self.dialog)
        with _lock:
            if _popup is self:
                _popup = None

    def _arm_drop(self) -> None:
        if self._drop_ready or sys.platform != "win32":
            return
        try:
            import pythoncom
            from win32com.server.util import wrap

            pythoncom.OleInitialize()
            _WavDrop._com_interfaces_ = [pythoncom.IID_IDropTarget]
            pythoncom.RegisterDragDrop(int(self.voices.winfo_id()), wrap(_WavDrop()))
            self._drop_ready = True
        except Exception as exc:
            log_error("Voice library drop target failed", exc=exc)

    def _poll_drops(self) -> None:
        try:
            while True:
                paths = _DROP_QUEUE.get_nowait()
                for path in paths:
                    self._store_file(Path(path))
        except queue.Empty:
            pass
        try:
            self.dialog.after(200, self._poll_drops)
        except tk.TclError:
            return

    def _load_form(self) -> None:
        choice = choice_for(self.user_id)
        self.engine.set(choice["engine"])
        self.style.configure(values=style_names())
        self.style.set(choice["style"])
        self.speed.set(choice["speed"])
        self.temperature.set(choice["temperature"])
        self.pitch.set(choice["pitch"])
        self.voices.delete(0, tk.END)
        self._rows = list_voices()
        picked = set(choice["voice_ids"])
        for index, row in enumerate(self._rows):
            self.voices.insert(tk.END, row.get("name") or row.get("id"))
            if row.get("id") in picked:
                self.voices.selection_set(index)

    def _selected_ids(self) -> list[str]:
        ids = []
        for index in self.voices.curselection():
            if 0 <= index < len(self._rows):
                ids.append(str(self._rows[index]["id"]))
        return ids

    def _form_choice(self, engine: str | None = None) -> dict:
        return {
            "engine": engine or self.engine.get(),
            "voice_ids": self._selected_ids(),
            "style": self.style.get() or "natural",
            "speed": float(self.speed.get()),
            "temperature": float(self.temperature.get()),
            "pitch": float(self.pitch.get()),
        }

    def _save_from_form(self) -> None:
        choice = self._form_choice()
        if choice["engine"] == "coqui" and not choice["voice_ids"]:
            choice["engine"] = "edge"
            self.engine.set("edge")
            save_choice(self.user_id, choice)
            self._set_status("Select a wav before Coqui. Staying on Edge.")
            return
        saved = save_choice(self.user_id, choice)
        if saved["engine"] == "coqui":
            from silva.media.voice_coqui import coqui_installed

            if not coqui_installed():
                self._set_status("Coqui is saved. Install Coqui TTS to render it. Until then Silva stays on Edge.")
                return
            self._set_status("Coqui will render new speech from the selected wavs. The recording is not played.")
            return
        label = "Edge" if saved["engine"] == "edge" else "pyttsx3"
        self._set_status(f"Saved for {describe_user(self.user)}. Voice is {label}.")

    def _apply_style(self, _event=None) -> None:
        values = style_values(self.style.get())
        self.speed.set(values["speed"])
        self.temperature.set(values["temperature"])
        self.pitch.set(values["pitch"])
        self._save_from_form()

    def _save_style(self) -> None:
        name = simpledialog.askstring("Style name", "Name this style", parent=self.dialog)
        if not name:
            return
        try:
            saved = save_style(name, float(self.speed.get()), float(self.temperature.get()), float(self.pitch.get()))
        except Exception as exc:
            self._set_status(str(exc))
            return
        self.style.configure(values=style_names())
        self.style.set(saved)
        self._save_from_form()

    def _store_file(self, path: Path) -> None:
        try:
            add_wav_file(path, path.stem, self.user_id)
        except Exception as exc:
            self._set_status(str(exc))
            return
        self._load_form()
        self._set_status(f"Stored {path.name}. Select it, then choose Coqui or keep Edge.")

    def _add_file(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Add a wav",
            filetypes=[("Wav audio", "*.wav")],
        )
        if chosen:
            self._store_file(Path(chosen))

    def _record(self) -> None:
        name = simpledialog.askstring("Voice name", "Name this voice", parent=self.dialog)
        if not name:
            return
        self._set_status("Recording for 6 seconds. Speak a normal sentence. This is stored, not played back.")

        def work() -> None:
            try:
                samples, rate = record_sentence()
                add_voice_samples(name, samples, rate, self.user_id)
            except Exception as exc:
                log_error("Voice library record failed", exc=exc)
                self.dialog.after(0, lambda: self._set_status("The recording did not save."))
                return
            self.dialog.after(0, self._recorded)

        threading.Thread(target=work, name="silva-voice-record", daemon=True).start()

    def _recorded(self) -> None:
        self._load_form()
        self._set_status("Recording stored. Select it to render with Coqui, or stay on Edge.")

    def _remove(self) -> None:
        ids = self._selected_ids()
        if not ids:
            self._set_status("Select a voice to remove.")
            return
        for voice_id in ids:
            remove_voice(voice_id)
        self._load_form()
        self._set_status("Removed that voice from the library.")

    def _use_together(self) -> None:
        ids = self._selected_ids()
        if len(ids) < 2:
            self._set_status("Select two or more wavs to render them together.")
            return
        self.engine.set("coqui")
        save_choice(self.user_id, self._form_choice("coqui"))
        self._set_status("Those wavs render together as one Coqui voice. Edge is still in the list above.")

    def _hear(self) -> None:
        self._save_from_form()
        text = self.preview.get().strip() or "This is my voice library."

        def work() -> None:
            from silva.tts_switch import speak_text

            speak_text(text)

        threading.Thread(target=work, name="silva-voice-preview", daemon=True).start()
        self._set_status("Speaking that line through the voice you saved.")

    def apply_command(self, text: str) -> None:
        speech = match_voice_library_speech(text)
        self.user = _active_user()
        self.user_id = str(self.user.get("id") or "guest")
        self._load_form()
        if speech is None:
            return
        if speech.action == "coqui" and not self._selected_ids():
            self.engine.set(choice_for(self.user_id)["engine"])
            self._set_status("Add and select a wav before Coqui. Edge and pyttsx3 stay available.")
            return
        if speech.action in {"edge", "pyttsx3", "coqui"}:
            self.engine.set(speech.action)
            self._save_from_form()


def show_voice_library_popup(command: str = "") -> bool:
    if command:
        with _lock:
            _pending.append(command)

    def _build(parent: tk.Misc) -> None:
        global _popup
        with _lock:
            current = _popup
        if current is not None:
            try:
                current.dialog.lift()
                current.dialog.focus_force()
            except tk.TclError:
                current = None
        if current is None:
            try:
                current = VoiceLibraryTool(parent)
            except Exception as exc:
                log_error("Voice library failed to open", exc=exc)
                return
            with _lock:
                _popup = current
        with _lock:
            queued = list(_pending)
            _pending.clear()
        for line in queued:
            try:
                current.apply_command(line)
            except Exception as exc:
                log_error("Voice library command failed", exc=exc)

    parent = _overlay_parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return True
        except Exception as exc:
            log_error("Voice library could not be scheduled", exc=exc)
    return False
