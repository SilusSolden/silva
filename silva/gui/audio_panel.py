"""Audio panel: see what Silva hears and set her mic, speakers, mic gain and voice volume.

  INPUT  (left):  the mic Silva listens with. The dots light up as you talk (with your gain
                  applied, so it's what she hears). The green box marks where she starts
                  listening: get your normal speaking voice past it. Gain 0-200%.
  OUTPUT (right): where Silva's voice plays. The dots move when she talks (or press Test).
                  Volume 0-100%.
Every change saves right away, and again when you close it, so it's remembered at every
startup until you change it. The refresh buttons re-check plugged-in devices.

Light on the PC: its own small window, ~20 meter updates a second while open (only the dots
that change are redrawn), nothing at all once closed.
"""

from __future__ import annotations

import math
import os
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from silva import audio_settings
from silva.audio_settings import LEVEL_PORT, PANEL_FLAG

BG = "#050505"
BOX = "#232323"
TEXT = "#ffffff"
DIM = "#8a8a8a"
CYAN = "#16e0e0"
DOT_OFF = "#3a3a3a"
GREEN = "#7cfc00"
FONT = "Segoe UI"
DOTS = 64


def _go_easy_on_the_pc() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
        else:
            os.nice(5)
    except Exception:
        pass


def _device_names() -> tuple[list[str], list[str]]:
    """Input and output names the way Silva's own device picker sees them."""
    try:
        from silva.media.devices import _enumerate_pyaudio

        inputs, outputs = _enumerate_pyaudio()
    except Exception:
        inputs, outputs = [], []

    def unique(rows) -> list[str]:
        seen, out = set(), []
        for row in sorted(rows, key=lambda d: -len(d.name)):  # the full name beats a cut-off copy
            key = row.name.casefold()
            if any(other.startswith(key) for other in seen):
                continue
            seen.add(key)
            out.append(row.name)
        return sorted(out, key=str.casefold)

    return unique(inputs), unique(outputs)


def _to_dots(level: float) -> int:
    """0..1 loudness -> how many dots light (a -60 dB .. 0 dB scale, like Voicemod)."""
    if level <= 0:
        return 0
    db = 20 * math.log10(max(level, 1e-6))
    return max(0, min(DOTS, int((db + 60) / 60 * DOTS)))


class Meter:
    def __init__(self, parent) -> None:
        self.canvas = tk.Canvas(parent, height=26, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="x", pady=(14, 10))
        self.dots: list[int] = []
        self.lit = -1
        self.mark = None
        self.canvas.bind("<Configure>", lambda _e: self._layout())

    def _layout(self) -> None:
        c = self.canvas
        c.delete("all")
        width = max(200, c.winfo_width())
        step = width / DOTS
        self.dots = [c.create_oval(i * step + step / 2 - 2.5, 10.5, i * step + step / 2 + 2.5, 15.5, fill=DOT_OFF, outline="")
                     for i in range(DOTS)]
        self.lit = -1
        if self.mark is not None:
            self.set_mark(self.mark)

    def set_mark(self, dot: int | None) -> None:
        """The dashed green box: where Silva starts listening."""
        self.mark = dot
        c = self.canvas
        c.delete("mark")
        if dot is None or not self.dots:
            return
        step = max(200, c.winfo_width()) / DOTS
        start = max(0, dot - 5)
        end = min(DOTS, dot + 6)
        c.create_rectangle(start * step + 1, 3, end * step - 1, 23, outline=GREEN, dash=(3, 2), width=1, tags="mark")

    def show(self, dots: int) -> None:
        if dots == self.lit or not self.dots:
            return
        low, high = sorted((max(self.lit, 0), dots))
        for index in range(low, min(high + 1, DOTS)):
            self.canvas.itemconfigure(self.dots[index], fill=CYAN if index < dots else DOT_OFF)
        self.lit = dots


class Side:
    """One half of the panel: header, device list, meter, slider + number."""

    def __init__(self, parent, *, title: str, subtitle: str, icon: str, high: int, value: int,
                 on_device, on_level, on_refresh) -> None:
        frame = tk.Frame(parent, bg=BG)
        frame.pack(side="left", fill="both", expand=True, padx=18, pady=12)
        self.frame = frame
        head = tk.Frame(frame, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text=icon, bg=BG, fg=CYAN, font=(FONT, 16)).pack(side="left", padx=(0, 8))
        words = tk.Frame(head, bg=BG)
        words.pack(side="left")
        tk.Label(words, text=title, bg=BG, fg=DIM, font=(FONT, 9, "bold")).pack(anchor="w")
        tk.Label(words, text=subtitle, bg=BG, fg=TEXT, font=(FONT, 11)).pack(anchor="w")
        tk.Button(head, text="\u21bb", command=on_refresh, bg=BOX, fg=TEXT, activebackground="#333", activeforeground=TEXT,
                  relief="flat", bd=0, font=(FONT, 14), width=3).pack(side="right")
        self.device = tk.StringVar()
        style = ttk.Style(parent)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Panel.TCombobox", fieldbackground=BOX, background=BOX, foreground=TEXT, arrowcolor=TEXT,
                        bordercolor=BOX, lightcolor=BOX, darkcolor=BOX, padding=8)
        style.map("Panel.TCombobox", fieldbackground=[("readonly", BOX)], foreground=[("readonly", TEXT)])
        self.combo = ttk.Combobox(frame, textvariable=self.device, state="readonly", style="Panel.TCombobox", font=(FONT, 10))
        self.combo.pack(fill="x", pady=(12, 0))
        self.combo.bind("<<ComboboxSelected>>", lambda _e: on_device(self.device.get()))
        self.meter = Meter(frame)
        row = tk.Frame(frame, bg=BG)
        row.pack(fill="x")
        self.value = tk.IntVar(value=value)
        self.scale = tk.Scale(row, from_=0, to=high, orient="horizontal", variable=self.value, showvalue=False, bg=BG,
                              troughcolor=CYAN, highlightthickness=0, bd=0, sliderlength=16, width=8, activebackground=CYAN)
        self.scale.pack(side="left", fill="x", expand=True)
        self.scale.bind("<ButtonRelease-1>", lambda _e: on_level(self.value.get()))
        self.entry = tk.Entry(row, width=4, bg=BOX, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 11),
                              justify="center", textvariable=self.value)
        self.entry.pack(side="left", padx=(12, 0), ipady=4)
        for key in ("<Return>", "<FocusOut>"):
            self.entry.bind(key, lambda _e: on_level(self._typed(high)))
        self.high = high

    def _typed(self, high: int) -> int:
        try:
            value = max(0, min(high, int(float(self.entry.get()))))
        except ValueError:
            value = self.value.get()
        self.value.set(value)
        return value


class AudioPanel:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Silva audio")
        self.root.configure(bg=BG)
        self.root.geometry("1100x330")
        self.root.minsize(760, 310)
        self.in_level = 0.0
        self.out_level = 0.0
        self.out_seen = 0.0
        self.stop = threading.Event()
        self.capture_name = None
        config_in = audio_settings.input_device()
        config_out = audio_settings.output_device()
        self.pinned = {"in": bool(config_in), "out": bool(config_out)}  # chosen by you (else automatic)
        self._mark_at = 0.0
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        self.left = Side(body, title="INPUT", subtitle="Microphone (what Silva hears)", icon="\U0001F399", high=200,
                         value=int(round(audio_settings.input_gain() * 100)), on_device=self._pick_input,
                         on_level=lambda v: self._save(audio_input_gain=int(v)), on_refresh=self._refresh)
        self.right = Side(body, title="OUTPUT", subtitle="Silva's voice", icon="\U0001F3A7", high=100,
                          value=int(round(audio_settings.output_volume() * 100)), on_device=self._pick_output,
                          on_level=lambda v: self._save(audio_output_volume=int(v)), on_refresh=self._refresh)
        self._extras()
        self.note = tk.StringVar(value="Talk normally from where you sit. Your voice should reach the green box.")
        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(bottom, textvariable=self.note, bg=BG, fg=DIM, font=(FONT, 9), anchor="w").pack(side="left")
        tk.Button(bottom, text="Test Silva's voice", command=self._test, bg=BOX, fg=TEXT, relief="flat", bd=0,
                  activebackground="#333", activeforeground=TEXT, font=(FONT, 9), padx=10, pady=3).pack(side="right")
        tk.Button(bottom, text="Automatic devices", command=self._automatic, bg=BOX, fg=DIM, relief="flat", bd=0,
                  activebackground="#333", activeforeground=TEXT, font=(FONT, 9), padx=10, pady=3).pack(side="right", padx=6)
        self._refresh(select_in=config_in, select_out=config_out)
        try:
            PANEL_FLAG.parent.mkdir(parents=True, exist_ok=True)
            PANEL_FLAG.write_text(str(os.getpid()), encoding="utf-8")  # Silva sends meter levels while this exists
        except OSError:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        threading.Thread(target=self._listen_out, name="audio-panel-out", daemon=True).start()
        self._start_capture()
        self.root.after(50, self._tick)

    # ------------------------------------------------------------ the dB / noise sliders under each side
    def _mini(self, parent, label: str, low: float, high: float, value: float, unit: str, on_set, resolution: float = 1):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(8, 0))
        tk.Label(row, text=label, bg=BG, fg=DIM, font=(FONT, 9), width=15, anchor="w").pack(side="left")
        var = tk.DoubleVar(value=value)
        shown = tk.StringVar(value=f"{value:g} {unit}")
        scale = tk.Scale(row, from_=low, to=high, resolution=resolution, orient="horizontal", variable=var, showvalue=False,
                         bg=BG, troughcolor="#1d5f5f", highlightthickness=0, bd=0, sliderlength=14, width=6,
                         command=lambda _v: shown.set(f"{var.get():g} {unit}"))
        scale.pack(side="left", fill="x", expand=True)
        scale.bind("<ButtonRelease-1>", lambda _e: on_set(var.get()))
        tk.Label(row, textvariable=shown, bg=BG, fg=TEXT, font=(FONT, 9), width=8).pack(side="left", padx=(8, 0))
        return row, scale, var

    def _extras(self) -> None:
        from silva.config import load_config

        config = load_config()
        # INPUT: noise reduction + where she starts listening (dB, or learned automatically)
        self._mini(self.left.frame, "Noise reduction", 0, 100, float(config.get("stt_noise_reduction", 60)), "%",
                   lambda v: self._save_extra(stt_noise_reduction=int(v), note=f"Noise reduction {int(v)}%. Saved. "
                                              "Higher = less fan / background, too high can thin out your voice."))
        manual = config.get("stt_threshold_db", "auto")
        auto = manual in (None, "", "auto")
        start = -45.0 if auto else float(manual)
        row, self.listen_scale, self.listen_var = self._mini(
            self.left.frame, "Listen at", -70, -10, start, "dB",
            lambda v: self._save_extra(stt_threshold_db=float(v), note=f"Silva starts listening at {v:g} dB. Saved. "
                                       "Lower = hears quieter / farther voices; higher = ignores more background."))
        self.listen_auto = tk.BooleanVar(value=auto)
        tk.Checkbutton(row, text="Auto", variable=self.listen_auto, command=self._toggle_auto, bg=BG, fg=TEXT,
                       selectcolor=BOX, activebackground=BG, activeforeground=TEXT, font=(FONT, 9)).pack(side="left", padx=6)
        self._toggle_auto(save=False)
        # OUTPUT: extra loudness in dB
        self._mini(self.right.frame, "Boost", 0, 12, float(config.get("audio_output_boost_db", 0)), "dB",
                   lambda v: self._save_extra(audio_output_boost_db=float(v), note=f"Silva's voice boost {v:g} dB. Saved."),
                   resolution=0.5)

    def _toggle_auto(self, save: bool = True) -> None:
        auto = bool(self.listen_auto.get())
        self.listen_scale.configure(state="disabled" if auto else "normal")
        if save:
            if auto:
                self._save_extra(stt_threshold_db="auto", note="Silva learns where to start listening by herself. Saved.")
            else:
                self._save_extra(stt_threshold_db=float(self.listen_var.get()),
                                 note=f"Silva starts listening at {self.listen_var.get():g} dB. Saved.")

    def _save_extra(self, note: str = "", **values) -> None:
        audio_settings.save(**values)
        if note:
            self.note.set(note)
        self._mark_at = 0.0  # move the green box now

    # ------------------------------------------------------------ devices
    def _current_silva_devices(self) -> tuple[str, str]:
        try:
            from silva.media.devices import current_input_device, current_output_device

            return current_input_device()[1], current_output_device()[1]
        except Exception:
            return "", ""

    def _refresh(self, select_in: str = "", select_out: str = "") -> None:
        inputs, outputs = _device_names()
        self.left.combo.configure(values=inputs)
        self.right.combo.configure(values=outputs)
        auto_in, auto_out = self._current_silva_devices()
        chosen_in = select_in or self.left.device.get() or auto_in
        chosen_out = select_out or self.right.device.get() or auto_out
        self.left.device.set(next((n for n in inputs if n.casefold() == chosen_in.casefold()), chosen_in or (inputs[0] if inputs else "")))
        self.right.device.set(next((n for n in outputs if n.casefold() == chosen_out.casefold()), chosen_out or (outputs[0] if outputs else "")))
        self.note.set(f"Found {len(inputs)} inputs and {len(outputs)} outputs.")
        self._start_capture()

    def _pick_input(self, name: str) -> None:
        self.pinned["in"] = True
        self._save(audio_input_device=name)
        self.note.set(f"Silva will listen with {name}. Saved.")
        self._start_capture()

    def _pick_output(self, name: str) -> None:
        self.pinned["out"] = True
        self._save(audio_output_device=name)
        self.note.set(f"Silva will speak through {name}. Saved. Press Test to hear it.")

    def _automatic(self) -> None:
        self._save(audio_input_device="", audio_output_device="")
        self.pinned = {"in": False, "out": False}
        auto_in, auto_out = self._current_silva_devices()
        self.left.device.set(auto_in)
        self.right.device.set(auto_out)
        self.note.set("Silva picks the mic and speakers automatically again. Saved.")
        self._start_capture()

    def _save(self, **values) -> None:
        audio_settings.save(**values)
        if "audio_input_gain" in values:
            self.note.set(f"Mic gain {values['audio_input_gain']}%. Saved.")
        if "audio_output_volume" in values:
            self.note.set(f"Silva's voice {values['audio_output_volume']}%. Saved.")

    # ------------------------------------------------------------ meters
    def _start_capture(self) -> None:
        """Listen to the chosen mic for the meter (its own light stream, 16 kHz mono)."""
        name = self.left.device.get()
        if not name or name == self.capture_name:
            return
        self.capture_name = name
        threading.Thread(target=self._capture, args=(name,), name="audio-panel-in", daemon=True).start()

    def _capture(self, name: str) -> None:
        try:
            import numpy as np
            import pyaudio
        except Exception:
            return
        pa = pyaudio.PyAudio()
        index = None
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            if info.get("maxInputChannels", 0) > 0 and str(info.get("name", "")).casefold() in {name.casefold(), name.casefold()[:31]}:
                index = i
                break
        if index is None:
            pa.terminate()
            self.note.set(f"Couldn't open {name} for the meter.")
            return
        try:
            stream = pa.open(format=pyaudio.paInt16, channels=1, rate=16000, input=True, input_device_index=index,
                             frames_per_buffer=800)
        except Exception as exc:
            pa.terminate()
            self.note.set(f"Couldn't open {name} for the meter ({exc}).")
            return
        try:
            while not self.stop.is_set() and self.capture_name == name:
                raw = audio_settings.apply_gain(stream.read(800, exception_on_overflow=False))
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                self.in_level = float(np.sqrt(np.mean(samples * samples))) / 32768.0 if samples.size else 0.0
        finally:
            try:
                stream.close()
            finally:
                pa.terminate()

    def _listen_out(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("127.0.0.1", LEVEL_PORT))
        except OSError:
            return
        sock.settimeout(0.5)
        while not self.stop.is_set():
            try:
                data, _addr = sock.recvfrom(64)
            except socket.timeout:
                continue
            except OSError:
                break
            kind, _sep, value = data.decode(errors="ignore").partition(":")
            if kind == "out":
                try:
                    self.out_level, self.out_seen = float(value), time.time()
                except ValueError:
                    pass
        sock.close()

    def _test(self) -> None:
        """A short two-note chime through the chosen output at Silva's voice volume."""
        def play() -> None:
            try:
                import numpy as np
                import sounddevice as sd

                rate = 48000
                t = np.arange(int(rate * 0.35)) / rate
                tone = np.concatenate([np.sin(2 * np.pi * 660 * t), np.sin(2 * np.pi * 880 * t)]) * 0.5
                fade = np.minimum(1.0, np.minimum(np.arange(tone.size), np.arange(tone.size)[::-1]) / 2000)
                tone = (tone * fade * audio_settings.output_volume()).astype(np.float32)
                device = None
                wanted = self.right.device.get().casefold()
                for i, row in enumerate(sd.query_devices()):
                    if row.get("max_output_channels", 0) > 0 and str(row.get("name", "")).casefold() in {wanted, wanted[:31]}:
                        device = i
                        break
                sd.play(tone, rate, device=device)
                block = 2400
                for start in range(0, tone.size, block):
                    piece = tone[start:start + block]
                    self.out_level, self.out_seen = float(np.sqrt(np.mean(piece * piece))), time.time()
                    time.sleep(block / rate)
                self.out_level = 0.0
            except Exception as exc:
                self.note.set(f"Test sound didn't play ({exc}).")

        threading.Thread(target=play, name="audio-panel-test", daemon=True).start()

    def _tick(self) -> None:
        if self.stop.is_set():
            return
        self.left.meter.show(_to_dots(self.in_level))
        if time.time() - self.out_seen > 0.6:
            self.out_level *= 0.5  # fall back to quiet when she stops talking
        self.right.meter.show(_to_dots(self.out_level))
        if time.time() - self._mark_at > 1.0:  # where Silva starts listening (her learned line), same scale
            self._mark_at = time.time()
            try:
                from silva import mic_levels

                self.left.meter.set_mark(_to_dots(mic_levels.threshold() / 32768.0))
            except Exception:
                pass
        self.root.after(50, self._tick)

    def _close(self) -> None:
        self.stop.set()
        values = {"audio_input_gain": int(self.left.value.get()), "audio_output_volume": int(self.right.value.get())}
        if self.pinned["in"]:
            values["audio_input_device"] = self.left.device.get()
        if self.pinned["out"]:
            values["audio_output_device"] = self.right.device.get()
        self._save(**values)  # saved on close too: remembered at every startup
        try:
            PANEL_FLAG.unlink()
        except OSError:
            pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    _go_easy_on_the_pc()
    AudioPanel().run()


if __name__ == "__main__":
    main()
