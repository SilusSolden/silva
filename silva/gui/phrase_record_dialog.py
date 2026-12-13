"""Phrase recorder popup — camera-style record button (white off, red recording)."""

from __future__ import annotations

import math
import re
import struct
import threading
import tkinter as tk
import tkinter.font as tkfont
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from silva.audio_recorder import VoiceRecorder
from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info
from silva.recordings_library import current_recordings_dir
from silva.users.word_pronunciations import (
    assign_word,
    list_word_maps,
    new_clip_path,
    register_clip,
    remove_variant,
    spoken_form_for_word,
    transcribe_clip,
    trim_wav_to_speech,
)

FEATURE_SUMMARY = (
    "Type what the phrase replaces, type the sentence it belongs in, "
    "then record how to say it. Tap the button again when you are done."
)


@dataclass
class PhraseRecordResult:
    saved_count: int = 0
    cancelled: bool = True


_popup_lock = threading.Lock()
_popup: PhraseRecordDialog | None = None


class _RecordButton(tk.Canvas):
    def __init__(self, master, *, command: Callable[[], None], **kwargs) -> None:
        super().__init__(master, width=88, height=88, bg="#FAFAFA", highlightthickness=0, **kwargs)
        self._command = command
        self._recording = False
        self._outer = self.create_oval(8, 8, 80, 80, fill="#FFFFFF", outline="#CFD8DC", width=3)
        self._inner = self.create_oval(26, 26, 62, 62, fill="#FFFFFF", outline="")
        self.bind("<Button-1>", self._click)

    def set_recording(self, active: bool) -> None:
        self._recording = active
        if active:
            self.itemconfig(self._outer, fill="#FFEBEE", outline="#E53935")
            self.itemconfig(self._inner, fill="#E53935", outline="")
        else:
            self.itemconfig(self._outer, fill="#FFFFFF", outline="#CFD8DC")
            self.itemconfig(self._inner, fill="#FFFFFF", outline="")

    def _click(self, _event) -> None:
        self._command()


class PhraseRecordDialog:
    def __init__(
        self,
        parent: tk.Misc,
        *,
        user_id: str,
        user_name: str,
        on_closed: Callable[[PhraseRecordResult], None] | None = None,
    ) -> None:
        self.user_id = user_id
        self.user_name = user_name
        self._on_closed = on_closed
        self._closed = False
        self._saved_count = 0
        self.recorder = VoiceRecorder()
        try:
            from silva.media.devices import peek_input_device

            _, mic_name = peek_input_device()
        except Exception:
            mic_name = "System default microphone"

        self.dialog = tk.Toplevel(parent)
        register(self.dialog)
        self.dialog.title("Silva - Phrase Recorder")
        self.dialog.resizable(False, False)
        self.dialog.attributes("-topmost", True)
        self.dialog.transient(parent)
        self.dialog.protocol("WM_DELETE_WINDOW", self._close)

        def _report(_exc_type, exc, _tb) -> None:
            log_error("Phrase recorder window error", exc=exc)

        try:
            parent.report_callback_exception = _report
        except Exception:
            pass

        width, height = 460, 560
        self.dialog.geometry(geometry_on_monitor(width, height, anchor="center"))

        body = tkfont.Font(family="Segoe UI", size=10)
        title = tkfont.Font(family="Segoe UI", size=11, weight="bold")

        tk.Label(
            self.dialog,
            text=f"Phrase recorder — {user_name}",
            font=title,
            fg="#1A237E",
        ).pack(pady=(14, 4))
        tk.Label(self.dialog, text=f"Microphone: {mic_name}", font=body, fg="#607D8B").pack()

        form = tk.Frame(self.dialog)
        form.pack(fill="x", padx=16, pady=(10, 4))
        tk.Label(form, text="This replaces", font=body, anchor="w").pack(fill="x")
        self._word_entry = tk.Entry(form, font=body)
        self._word_entry.pack(fill="x", pady=(4, 8))
        tk.Label(form, text="How to say it", font=body, anchor="w").pack(fill="x")
        self._sentence_entry = tk.Entry(form, font=body)
        self._sentence_entry.pack(fill="x", pady=(4, 0))
        tk.Label(
            form,
            text=(
                "Type a sentence such as I want to live, or I just went live. "
                "Leave it blank for the normal way. Then say that sentence."
            ),
            font=body,
            fg="#78909C",
            wraplength=410,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        self._status = tk.Label(self.dialog, text="Tap the button to record. Tap again when you are done.", font=body, fg="#455A64")
        self._status.pack(pady=(10, 4))

        self._level = tk.Canvas(self.dialog, width=360, height=36, bg="#ECEFF1", highlightthickness=0)
        self._level.pack(pady=4)
        self._bars = [self._level.create_rectangle(12 + i * 14, 30, 22 + i * 14, 30, fill="#90A4AE") for i in range(22)]

        btn_row = tk.Frame(self.dialog)
        btn_row.pack(pady=8)
        self._record_btn = _RecordButton(btn_row, command=self._toggle_record)
        self._record_btn.pack()

        tk.Label(
            self.dialog,
            text="A pause or clearing your throat keeps recording until you tap again.",
            font=body,
            fg="#607D8B",
        ).pack()

        list_frame = tk.LabelFrame(self.dialog, text="Saved ways to say it", font=body, padx=8, pady=6)
        list_frame.pack(fill="both", expand=True, padx=16, pady=(8, 10))
        self._listbox = tk.Listbox(list_frame, font=body, height=7, activestyle="none")
        self._listbox.pack(side="left", fill="both", expand=True)
        scroll = tk.Scrollbar(list_frame, command=self._listbox.yview)
        scroll.pack(side="right", fill="y")
        self._listbox.config(yscrollcommand=scroll.set)

        actions = tk.Frame(self.dialog)
        actions.pack(pady=(0, 12))
        tk.Button(actions, text="Delete Selected", font=body, command=self._delete_selected).pack(side="left", padx=4)
        tk.Button(actions, text="Close", font=body, command=self._close, width=10).pack(side="left", padx=4)

        self._refresh_list()

    def _word_text(self) -> str:
        return self._word_entry.get().strip()

    def _sentence_text(self) -> str:
        return self._sentence_entry.get().strip()

    def _refresh_list(self) -> None:
        self._listbox.delete(0, tk.END)
        self._rows = list_word_maps(self.user_id)
        for row in self._rows:
            sentence = (row.context or "").strip() or "normal way"
            self._listbox.insert(tk.END, f"{row.word} — {sentence}")

    def _delete_selected(self) -> None:
        selection = self._listbox.curselection()
        if not selection:
            self._status.config(text="Select a recording to delete.", fg="#C62828")
            return
        row = self._rows[selection[0]]
        remove_variant(self.user_id, row.word, row.variant_id or row.clip_id)
        self._refresh_list()
        self._status.config(text="Recording deleted.", fg="#455A64")

    def _peak_level(self) -> float:
        if not self.recorder._frames:
            return 0.0
        chunk = self.recorder._frames[-1]
        if len(chunk) < 2:
            return 0.0
        count = len(chunk) // 2
        samples = struct.unpack(f"{count}h", chunk[: count * 2])
        if not samples:
            return 0.0
        return min(1.0, max(abs(value) for value in samples) / 32768.0)

    def _animate_level(self) -> None:
        try:
            if self._closed or not self.dialog.winfo_exists():
                return
            if self.recorder.is_recording:
                level = self._peak_level()
                for index, bar_id in enumerate(self._bars):
                    height = 6 + int(22 * level * (0.55 + 0.45 * math.sin(index + level * 8)))
                    self._level.coords(bar_id, 12 + index * 14, 34 - height, 22 + index * 14, 34)
                self.dialog.after(80, self._animate_level)
        except Exception as exc:
            log_error("Phrase recorder meter failed", exc=exc)

    def _toggle_record(self) -> None:
        try:
            self._toggle_record_body()
        except Exception as exc:
            log_error("Phrase recorder button failed", exc=exc)
            try:
                self._status.config(text="The recorder hit an error. It is in the log.", fg="#C62828")
            except tk.TclError:
                pass

    def _toggle_record_body(self) -> None:
        if self.recorder.is_recording:
            self.recorder.stop()
            self._record_btn.set_recording(False)
            if not self.recorder.snapshot_frames():
                self._status.config(text="No audio captured. Tap record and speak again.", fg="#C62828")
                return
            word = self._word_text() or "recording"
            log_info("Phrase recorder stop saved the wav and left Silva running.")
            try:
                self._save_word(word, self._sentence_text())
            except RuntimeError as exc:
                self._status.config(text=str(exc), fg="#C62828")
                return
            self._saved_count += 1
            self._refresh_list()
            sentence = self._sentence_text()
            detail = f" in {sentence}" if sentence else " the normal way"
            self._status.config(text=f"Saved {word}{detail}. I'll say it that way.", fg="#1B5E20")
            return

        word = self._word_text()
        if not word:
            self._status.config(text="Type what this phrase replaces, then say it.", fg="#C62828")
            return
        self.recorder.start()
        if self.recorder.last_error:
            self._status.config(text=self.recorder.last_error, fg="#C62828")
            return
        self._record_btn.set_recording(True)
        sentence = self._sentence_text()
        hint = sentence or word
        self._status.config(text=f"Recording... say {hint!r}. Tap again when you are done.", fg="#C62828")
        self._animate_level()

    def _save_word(self, word: str, sentence: str) -> None:
        folder = current_recordings_dir()
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            clip_id = uuid.uuid4().hex[:12]
            safe = re.sub(r'[<>:"/\\|?*]', "", word).strip()[:40] or "word"
            path = folder / f"{safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"
        else:
            clip_id, path = new_clip_path(self.user_id)
        self.recorder.save_wav(path)
        register_clip(self.user_id, clip_id, path, label=word)
        trim_wav_to_speech(path)
        heard = transcribe_clip(path)
        spoken = spoken_form_for_word(heard, word)
        context = sentence
        if not context and len(heard.split()) > 1:
            context = heard
        mapped = assign_word(
            self.user_id,
            word,
            clip_id,
            spoken_as=spoken,
            context=context,
            replace=False,
        )
        self._learn_later(mapped)

    def _learn_later(self, mapped) -> None:
        import wave
        from pathlib import Path

        wav = Path(mapped.wav_file)
        try:
            with wave.open(str(wav), "rb") as handle:
                rate = handle.getframerate() or 1
                seconds = handle.getnframes() / float(rate)
        except (OSError, wave.Error):
            return
        if seconds > 2.5:
            return
        if spoken_form_for_word(mapped.spoken_as, mapped.word) != mapped.word:
            return

        def _learn() -> None:
            try:
                from silva.users.pronunciation_match import match_recorded_pronunciation

                match_recorded_pronunciation(
                    mapped.word,
                    mapped.spoken_as,
                    mapped.wav_file,
                    allow_synth=True,
                )
            except Exception as exc:
                log_error("Pronunciation learn failed", exc=exc)

        threading.Thread(target=_learn, name="silva-learn-word", daemon=True).start()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.recorder.is_recording:
            self.recorder.stop()
        result = PhraseRecordResult(saved_count=self._saved_count, cancelled=self._saved_count == 0)
        if self._on_closed:
            self._on_closed(result)
        if self.dialog.winfo_exists():
            unregister(self.dialog)
            self.dialog.destroy()


def show_phrase_record_popup(
    user: dict,
    *,
    on_closed: Callable[[PhraseRecordResult], None] | None = None,
) -> bool:
    global _popup

    def _finished(result: PhraseRecordResult) -> None:
        global _popup
        with _popup_lock:
            _popup = None
        log_info(f"Phrase recorder closed with {result.saved_count} saved recording(s).")
        if on_closed is not None:
            on_closed(result)

    def _build(parent: tk.Misc) -> None:
        global _popup
        try:
            dialog = PhraseRecordDialog(
                parent,
                user_id=user["id"],
                user_name=user.get("name", "User"),
                on_closed=_finished,
            )
        except Exception as exc:
            log_error("Phrase recorder popup failed", exc=exc)
            return
        with _popup_lock:
            _popup = dialog
        log_info("Phrase recorder popup opened.")

    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None

    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            log_info("Phrase recorder popup scheduled on display host.")
            return True
        except tk.TclError as exc:
            log_error("Phrase recorder could not use the display host", exc=exc)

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

    threading.Thread(target=_run, name="silva-phrase-recorder", daemon=True).start()
    log_info("Phrase recorder popup started on its own display thread.")
    return True


def run_phrase_record_blocking(user: dict) -> PhraseRecordResult:
    holder: dict = {"value": PhraseRecordResult()}
    done = threading.Event()

    def _closed(result: PhraseRecordResult) -> None:
        holder["value"] = result
        done.set()

    if not show_phrase_record_popup(user, on_closed=_closed):
        return holder["value"]
    done.wait(timeout=600)
    return holder["value"]
