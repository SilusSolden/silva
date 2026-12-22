"""Silva's main screen: the glowing sphere with your project around it (instead of the console).

Pages along the top: Overview, Plan, Design, Parts, Files, Ideas.
  Overview  sphere in the middle, project cards around it (click a card to open that page)
  Plan      the step list (click to tick, double-click to edit) and the three phases
  Design    parts list, a 3D view you can turn (drag) and zoom (wheel), fit checks, and a box to
            tell Silva what to change ("make the base wider"); export STL files for a printer
  Parts     what to print and what to buy, sizes, rough filament weight
  Files     everything in the project folder (double-click opens it)
  Ideas     your ideas and reference pictures (with credit to who took them)
Bottom: what Silva said, and a box to type to her. Top: what she heard and what she's doing.

Easy on the PC: nothing moves while Silva is idle. The sphere turns only while you or she are
talking (about 10 pictures a second, pictures drawn once at start), and stops by itself.
The X button only minimises the screen; "Exit" closes Silva.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

from silva.config import CONFIG_DIR
from silva.projects import cad, store

cad.SEGMENTS = 32  # smoother round shapes on screen (STL files from the screen get them too)

BG = "#050b14"
PANEL = "#0a1727"
PANEL_HI = "#0e2238"
EDGE = "#1f5c78"
CYAN = "#38e8ff"
CYAN_DIM = "#1f8fb0"
TEXT = "#dff7ff"
MUTED = "#7ea3b5"
GOOD = "#3ee6a0"
BAD = "#ff7070"
AMBER = "#ffb84d"
# the voice bars' colour for the mood of the line she's saying (silva/speech_gestures.py)
GESTURE_COLORS = {"neutral": "#38e8ff", "agree": "#4ff0d0", "think": "#ffb84d", "excited": "#e8fbff",
                  "sorry": "#7f9cff", "question": "#b48cff", "calm": "#1f8fb0"}
FONT = "Segoe UI"
VIEWS = ("overview", "plan", "design", "parts", "review", "files", "ideas")
LABELS = {"overview": "Overview", "plan": "Plan", "design": "Design", "parts": "Parts", "review": "Review", "files": "Files",
          "ideas": "Ideas"}
PLACE_FILE = CONFIG_DIR / "silva_screen_place.json"
SCREEN_FILE = CONFIG_DIR / "silva_screen.json"
LINK_FILE = CONFIG_DIR / "silva_screen.link"
STATE_TEXT = {"listening": "Listening", "speaking": "Speaking", "thinking": "Thinking", "asleep": "Asleep", "idle": "Ready"}
STATE_COLOR = {"listening": GOOD, "speaking": CYAN, "thinking": AMBER, "asleep": MUTED, "idle": CYAN_DIM}


def _go_easy_on_the_pc() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
        else:
            os.nice(5)
    except Exception:
        pass


def _alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong(0)
        try:
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        finally:
            kernel32.CloseHandle(handle)
        return code.value == 259  # still running
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _cpu_times() -> tuple[float, float]:
    """(busy, total) processor time for the whole PC, to tell when it's very busy."""
    if sys.platform == "win32":
        import ctypes

        idle, kernel, user = (ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong())
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        total = kernel.value + user.value  # kernel time includes idle time
        return float(total - idle.value), float(total)
    with open("/proc/stat", encoding="ascii") as handle:
        values = [float(v) for v in handle.readline().split()[1:]]
    return sum(values) - values[3] - values[4], sum(values)


def _round_rect(canvas: tk.Canvas, x0, y0, x1, y1, r=12, **kw):
    r = max(2, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, **kw)


def _clip_line(a, b, box):
    """Cut a line to the box (Liang-Barsky). None if it's all outside."""
    x0, y0, x1, y1 = a[0], a[1], b[0], b[1]
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - box[0]), (dx, box[2] - x0), (-dy, y0 - box[1]), (dy, box[3] - y0)):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    return x0 + dx * t0, y0 + dy * t0, x0 + dx * t1, y0 + dy * t1


def _clip(text: str, chars: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= chars else text[: max(1, chars - 1)].rstrip() + "…"


class Link:
    """Messages with Silva over 127.0.0.1 (see silva/screen_link.py)."""

    def __init__(self) -> None:
        self.inbox: queue.Queue = queue.Queue()
        self.taken = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SCREEN_FILE.write_text(json.dumps({"pid": os.getpid(), "port": self.port}), encoding="utf-8")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                raw, addr = self.sock.recvfrom(65536)
            except OSError:
                return
            if addr[0] == "127.0.0.1":
                try:
                    self.inbox.put(json.loads(raw.decode("utf-8")))
                except ValueError:
                    pass

    def tell(self, kind: str, **data) -> bool:
        try:
            info = json.loads(LINK_FILE.read_text(encoding="utf-8"))
            payload = json.dumps({"kind": kind, "token": info["token"], **data}).encode("utf-8")
            self.out.sendto(payload, ("127.0.0.1", int(info["port"])))
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def close(self) -> None:
        try:
            info = json.loads(SCREEN_FILE.read_text(encoding="utf-8"))
            if int(info.get("pid", 0)) == os.getpid():
                SCREEN_FILE.unlink()
        except (OSError, ValueError, TypeError):
            pass
        self.sock.close()


class Screen:
    def __init__(self, silva_pid: int = 0, starting: bool = False) -> None:
        self.silva_pid = silva_pid
        self.opened_at = time.time()
        self.link = Link()
        self.root = tk.Tk()
        self.root.title("Silva")
        try:  # Silva's own icon in the taskbar (made once by silva/desktop_shortcut.py)
            icon = CONFIG_DIR / "silva.ico"
            if icon.is_file() and sys.platform == "win32":
                self.root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass
        self.root.configure(bg=BG)
        self.root.minsize(1000, 640)
        self.view = "home"  # the main screen: just the sphere; projects open when you ask
        self.flows: list = []
        self.reveal_queue: list = []   # page parts waiting to appear, each with its line
        self.reveal_next = True
        self.revealing = False
        self.reveal_gen = 0
        self.fullscreen = False
        self.starting = starting
        self.project: dict | None = store.current()
        self.state = "idle"
        self.heard = ""
        self.reply = "Hi. Talk to me, or type below."
        self.note = ""
        self.levels = {"in": 0.0, "out": 0.0}
        self.level_until = 0.0
        self.frame = 0
        self.ring_phase = 0.0
        self._shown_frame, self._shown_level = -1, 0
        self.level_time = {"in": 0.0, "out": 0.0}
        self._amp = {"in": 0.0, "out": 0.0}
        self._bars_who = ""
        self.gesture = {"mood": "neutral", "at": 0.0, "until": 0.0}  # the mood of the line she's saying
        self._bars_fill = ""
        self.sphere: dict = {}
        self.sphere_radius = 0
        self.images: list = []
        self.thumbs: dict = {}
        self.redraw_job = None
        self.anim_job = None
        self.mtime = 0.0
        # design view
        self.sel_part = ""
        self.only_part = ""
        self.explode = 0.0
        self.explode_goal = 0.0
        self.orbit = False
        self.auto_orbit = True  # the design turns by itself until you grab it
        self.cam = {"yaw": 0.75, "pitch": 0.5, "dist": 1.0, "fit": True, "pan_x": 0.0, "pan_y": 0.0}
        self.frame_ms = 66
        self.sim = None        # a running "test it" / "build it" (silva/projects/simulate.py)
        self.xray = False      # see-through view
        self.peel = 0.0        # 0..1: cut away the front of the design to see inside
        self.cut = 1.0         # 0..1: cut the design off from the top down (like looking into a house)
        self.sim_t0 = 0.0
        self.last_step = time.perf_counter()
        self.draw_cost = 0.0
        self.drag = None
        self.design_box: tk.Entry | None = None
        self.widgets: list = []
        self._place()
        self.root.bind("<Map>", lambda _e: self._animate(), add="+")  # shown again: keep the sphere moving
        self.root.bind("<FocusIn>", lambda _e: self._animate(), add="+")
        self.root.bind("<F11>", lambda _e: self.set_fullscreen(not self.fullscreen))
        self.root.bind("<Escape>", lambda _e: self.fullscreen and not isinstance(self.root.focus_get(), tk.Entry)
                       and self.set_fullscreen(False))
        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._bottom_bar()
        self.canvas.bind("<Configure>", lambda _e: self.schedule_redraw())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda e: self._wheel(e, 120))
        self.canvas.bind("<Button-5>", lambda e: self._wheel(e, -120))
        self.canvas.bind("<ButtonPress-2>", self._pan_start)  # middle button or Shift+drag slides the design around
        self.canvas.bind("<B2-Motion>", self._panning)
        self.canvas.bind("<Shift-ButtonPress-1>", self._pan_start)
        self.canvas.bind("<Shift-B1-Motion>", self._panning)
        self.canvas.bind("<B3-Motion>", self._panning)
        self.canvas.bind("<ButtonPress-3>", self._pan_start, add="+")
        self.root.bind("<Key>", self._key)
        self.root.protocol("WM_DELETE_WINDOW", self._minimise)
        self.root.bind("<Configure>", self._moved, add="+")
        self.root.after(200, lambda: self.link.tell("ready"))
        self.root.after(30, self._poll)  # her words and state show up within 0.03 s
        self.root.after(2000, self._watch_silva)
        self.root.after(1500, self._watch_files)
        self.pc_busy = False
        self._cpu_last = None
        self.root.after(2000, self._watch_load)

    # ------------------------------------------------------------ window place

    def _place(self) -> None:
        try:
            place = json.loads(PLACE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            place = {}
        geometry = str(place.get("geometry") or "")
        if geometry:
            self.root.geometry(geometry)
        else:
            w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            self.root.geometry(f"{int(w * 0.8)}x{int(h * 0.8)}+{int(w * 0.1)}+{int(h * 0.08)}")
        if place.get("fullscreen"):
            self.root.after(150, lambda: self.set_fullscreen(True))
        if place.get("zoomed", True):
            try:
                self.root.state("zoomed")
            except tk.TclError:
                self.root.attributes("-zoomed", True) if sys.platform.startswith("linux") else None

    def _moved(self, event) -> None:
        if event.widget is self.root:
            if getattr(self, "_save_job", None):
                self.root.after_cancel(self._save_job)
            self._save_job = self.root.after(1200, self._save_place)

    def _save_place(self) -> None:
        try:
            zoomed = self.root.state() == "zoomed" or (self.fullscreen and bool(getattr(self, "_was_zoomed", True)))
            data = {"zoomed": zoomed, "fullscreen": self.fullscreen}
            if not zoomed and self.root.state() == "normal":
                data["geometry"] = self.root.geometry()
            else:
                old = json.loads(PLACE_FILE.read_text(encoding="utf-8")) if PLACE_FILE.exists() else {}
                data["geometry"] = old.get("geometry", "")
                if zoomed:  # remember which screen it was maximised on
                    x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
                    w, h = data["geometry"].split("+")[0].split("x") if data["geometry"] else (1200, 760)
                    data["geometry"] = f"{w}x{h}+{x + 40}+{y + 40}"
            PLACE_FILE.write_text(json.dumps(data), encoding="utf-8")
        except (OSError, ValueError, tk.TclError):
            pass

    def set_fullscreen(self, on: bool) -> bool:
        """Fill the whole screen (no window edges or taskbar). F11 or Esc, or ask her."""
        on = bool(on)
        if on == self.fullscreen:
            return True
        if on:
            self._was_zoomed = self.root.state() == "zoomed"
        self.fullscreen = on
        try:
            self.root.attributes("-fullscreen", on)
        except tk.TclError:
            pass
        if not on and getattr(self, "_was_zoomed", False):
            try:
                self.root.state("zoomed")
            except tk.TclError:
                pass
        self.root.after(300, self._save_place)
        self.schedule_redraw()
        return True

    def _minimise(self) -> None:
        self._save_place()
        self.root.iconify()

    # ------------------------------------------------------------ bottom bar

    def _bottom_bar(self) -> None:
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", side="bottom", padx=24, pady=(0, 16))
        self.entry = tk.Entry(bar, bg=PANEL, fg=TEXT, insertbackground=CYAN, relief="flat", font=(FONT, 13),
                              highlightthickness=1, highlightbackground=EDGE, highlightcolor=CYAN)
        self.entry.pack(side="left", fill="x", expand=True, ipady=8)
        self.entry.insert(0, "")
        self.entry.bind("<Return>", self._send_typed)
        self._hint(self.entry, "Type to Silva…  (Enter to send)")
        for text, command in (("Send", self._send_typed), ("Console", lambda: self.link.tell("console")),
                              ("Update", lambda: self._type("update")), ("Exit", self._exit)):
            tk.Button(bar, text=text, command=command, bg=PANEL_HI, fg=TEXT if text != "Exit" else BAD,
                      activebackground=EDGE, activeforeground=TEXT, relief="flat", font=(FONT, 11), padx=14, pady=6,
                      cursor="hand2").pack(side="left", padx=(8, 0))

    def _hint(self, entry: tk.Entry, text: str) -> None:
        def show(_e=None):
            if not entry.get():
                entry.insert(0, text)
                entry.configure(fg=MUTED)

        def hide(_e=None):
            if entry.cget("fg") == MUTED:
                entry.delete(0, "end")
                entry.configure(fg=TEXT)

        entry.bind("<FocusIn>", hide, add="+")
        entry.bind("<FocusOut>", show, add="+")
        show()

    def _value(self, entry: tk.Entry) -> str:
        return "" if entry.cget("fg") == MUTED else entry.get().strip()

    def _send_typed(self, _event=None) -> None:
        text = self._value(self.entry)
        if not text:
            return
        self.entry.delete(0, "end")
        self._type(text)

    def _type(self, text: str) -> None:
        if self.link.tell("typed", text=text):
            self.heard = text
            self.note = ""
        else:
            self.note = "Silva isn't answering right now."
        self.schedule_redraw(header_only=True)

    def _exit(self) -> None:
        if messagebox.askyesno("Silva", "Close Silva?", parent=self.root):
            self.link.tell("exit")

    # ------------------------------------------------------------ messages from Silva

    def _poll(self) -> None:
        changed = full = False
        while True:
            try:
                msg = self.link.inbox.get_nowait()
            except queue.Empty:
                break
            kind = msg.get("kind")
            if self.starting and kind in ("state", "reply", "heard", "hello", "level", "project", "note"):
                self.starting = False  # Silva is up and talking to this screen
                self.reply = self.reply if self.reply != "Starting up…" else "Hi. Talk to me, or type below."
                self.link.tell("ready")
                changed = True
            if kind == "gesture":
                now_g = time.time()
                self.gesture = {"mood": str(msg.get("mood") or "neutral"), "at": now_g,
                                "until": now_g + min(20.0, float(msg.get("seconds") or 2.0)) + 0.4}
                self.level_until = max(self.level_until, self.gesture["until"])
                self._animate()
                continue
            if kind == "level":
                self.levels[msg.get("which", "in")] = float(msg.get("value") or 0)
                if float(msg.get("value") or 0) > 0.0:
                    self.level_time[msg.get("which", "in")] = time.time()
                    self.level_until = time.time() + 0.8
                    self._animate()
                continue
            changed = True
            if kind == "state":
                self.state = str(msg.get("state") or "idle")
                self._animate()
            elif kind == "heard":
                self.heard = str(msg.get("text") or "")
            elif kind == "reply":
                self.reply = str(msg.get("text") or "")
            elif kind == "note":
                self.note = str(msg.get("text") or "") if msg.get("bad") else self.note
            elif kind == "project":
                slug = str(msg.get("slug") or "")
                self.project = (store.load(slug) if slug else store.current()) or self.project
                view = str(msg.get("view") or "overview")
                self.show(view if view in VIEWS or view == "home" else "overview", keep_project=True)
                self._raise()
                full = True
            elif kind == "reload":
                self._reload()
                full = True
            elif kind == "raise":
                self._raise()
            elif kind == "learning":
                self.show("learning", keep_project=True)
                full = True
            elif kind == "vision_training":
                self.show("vision", keep_project=True)
                full = True
            elif kind == "simulate":
                slug = str(msg.get("slug") or "")
                if slug:
                    self.project = store.load(slug) or self.project
                self.start_sim(str(msg.get("mode") or "test"))
            elif kind == "fullscreen":
                on = msg.get("on")
                self.set_fullscreen(not self.fullscreen if on is None else bool(on))
            elif kind == "folder":
                slug = str(msg.get("slug") or "")
                if slug:
                    self.project = store.load(slug) or self.project
                self.folder_slug, self.folder_path = slug, str(msg.get("path") or "")
                self.show("files", keep_project=True)
                full = True
            elif kind == "hello":  # Silva has started (this screen opened first, while she was loading)
                self.starting = False
                self.link.tell("ready")
        if changed:
            self.schedule_redraw(header_only=not full)
        self.root.after(30, self._poll)  # her words and state show up within 0.03 s

    def _raise(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(300, lambda: self.root.attributes("-topmost", False))
        except tk.TclError:
            pass

    def _reload(self) -> None:
        slug = (self.project or {}).get("slug")
        fresh = store.load(slug) if slug else store.current()
        if fresh is None:
            fresh = store.current()
        self.project = fresh
        self.thumbs.clear()
        self.schedule_redraw()

    def _watch_files(self) -> None:
        """Pick up changes Silva saved (a new plan, a revised design)."""
        slug = (self.project or {}).get("slug")
        path = store.folder(slug) / "project.json" if slug else store.CURRENT_FILE
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        try:
            mtime = max(mtime, store.CURRENT_FILE.stat().st_mtime)
        except OSError:
            pass
        if mtime and mtime != self.mtime:
            first = not self.mtime
            self.mtime = mtime
            if not first:
                current = store.current()
                if current and (not self.project or current.get("slug") != self.project.get("slug")):
                    self.project = current
                else:
                    self._reload()
                self.schedule_redraw()
        self.root.after(1500, self._watch_files)

    def _watch_load(self) -> None:
        """If the whole PC is over 85% busy, stop turning and moving until it drops under 70%."""
        try:
            now = _cpu_times()
            if self._cpu_last:
                busy = (now[0] - self._cpu_last[0]) / max(1.0, now[1] - self._cpu_last[1])
                was = self.pc_busy
                self.pc_busy = busy > 0.85 or (was and busy > 0.70)
                if not self.pc_busy:
                    from silva.gpu_policy import game_in_front

                    # a real fullscreen game: hold still. Clicking another window (even a maximised
                    # one) keeps her moving.
                    self.pc_busy = game_in_front()
                if was and not self.pc_busy:
                    self._animate()
            self._cpu_last = now
        except Exception:
            pass
        self.root.after(2000, self._watch_load)

    def _watch_silva(self) -> None:
        if self.starting:
            self.link.tell("ready", pid=os.getpid())  # tell Silva this screen is here, until she answers
        if self.starting and not self.silva_pid:
            # opened by the starter before Silva was up: find her, give up after 2 minutes
            try:
                from silva.instance import _read_lock_pid

                pid = _read_lock_pid()
            except Exception:
                pid = 0
            if pid and _alive(pid):
                self.silva_pid = pid
            elif time.time() - self.opened_at > 120:
                self.close()
                return
            self.root.after(1000, self._watch_silva)
            return
        if not _alive(self.silva_pid):
            self.close()
            return
        self.root.after(2000, self._watch_silva)

    def close(self) -> None:
        self._save_place()
        self.link.close()
        self.root.destroy()

    # ------------------------------------------------------------ project edits

    def change(self, edit) -> None:
        if not self.project:
            return
        fresh = store.change(self.project["slug"], edit)
        if fresh:
            self.project = fresh
            try:
                self.mtime = (store.folder(fresh["slug"]) / "project.json").stat().st_mtime
            except OSError:
                pass
        self.schedule_redraw()

    def show(self, view: str, keep_project: bool = False) -> None:
        before = (self.view, (self.project or {}).get("slug"))
        if not keep_project:
            self._reload()
        if (view, (self.project or {}).get("slug")) != before:
            self.reveal_next = True  # lines draw out to each part of the page, one at a time
        self.view = view
        self.orbit = view == "design" and self.auto_orbit
        if self.orbit:
            self.last_step = time.perf_counter()
            self.root.after(300, self._animate)
        self.schedule_redraw()

    # ------------------------------------------------------------ drawing

    def schedule_redraw(self, header_only: bool = False) -> None:
        """header_only: just the status, what you said and her reply (keeps a box you're typing in)."""
        self.full_redraw = getattr(self, "full_redraw", False) or not header_only
        if self.redraw_job is not None:
            return
        self.redraw_job = self.root.after(30, lambda: self.redraw(not self.full_redraw))

    def _clear_widgets(self) -> None:
        for widget in self.widgets:
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self.widgets = []
        self.design_box = None

    def redraw(self, header_only: bool = False) -> None:
        self.redraw_job = None
        self.full_redraw = False
        c = self.canvas
        self.W, self.H = max(c.winfo_width(), 400), max(c.winfo_height(), 300)
        if header_only:
            c.delete("hud")
            self._draw_status()
            self._draw_reply()
            return
        c.delete("all")
        self._clear_widgets()
        self.images = []
        self.reveal_gen += 1
        self.reveal_queue = []
        self.revealing, self.reveal_next = self.reveal_next, False
        self.flows = []
        if self.view not in ("home", "learning", "vision"):
            self._draw_header()
        self._corner_button()
        getattr(self, f"_draw_{self.view}")()
        self._animate()
        if self.reveal_queue:
            self._run_reveal(self.reveal_gen)
        self._draw_status()
        self._draw_reply()

    def _draw_status(self) -> None:
        c = self.canvas
        color = STATE_COLOR.get(self.state, CYAN_DIM)
        _round_rect(c, 20, 16, 170, 46, r=15, fill=PANEL, outline=EDGE, tags="hud")
        c.create_oval(34, 26, 44, 36, fill=color, outline="", tags="hud")
        c.create_text(54, 31, text="Starting…" if self.starting else STATE_TEXT.get(self.state, self.state.title()), fill=TEXT, anchor="w", font=(FONT, 11), tags="hud")
        if self.heard:
            c.create_text(22, 62, text=_clip("You: " + self.heard, 70), fill=MUTED, anchor="w", font=(FONT, 11), tags="hud")
        if self.note:
            c.create_text(22, 84, text=_clip(self.note, 80), fill=BAD, anchor="w", font=(FONT, 10), tags="hud")

    def _draw_reply(self) -> None:
        if self.reply:
            self.canvas.create_text(self.W / 2, self.H - 22, text=_clip(self.reply, 160), fill=TEXT, font=(FONT, 13),
                                    width=self.W * 0.8, tags="hud")

    def _draw_header(self) -> None:
        c = self.canvas
        mid = self.W / 2
        name = (self.project or {}).get("name") or "No project yet"
        c.create_text(mid - 6, 34, text="Projects /", fill=MUTED, anchor="e", font=(FONT, 20))
        title = c.create_text(mid, 34, text=f"{_clip(name, 40)}  ▾", fill=TEXT, anchor="w", font=(FONT, 20, "bold"))
        c.tag_bind(title, "<Button-1>", self._project_menu)
        if (self.project or {}).get("category"):
            c.create_text(mid, 57, text=self.project["category"].upper(), fill=CYAN_DIM, font=(FONT, 8, "bold"))
        c.tag_bind(title, "<Enter>", lambda _e: c.configure(cursor="hand2"))
        c.tag_bind(title, "<Leave>", lambda _e: c.configure(cursor=""))
        if not self.project:
            return
        x0, x1, y = mid - 340, mid + 340, 78
        c.create_line(x0, y, x1, y, fill=EDGE, width=2)
        here = VIEWS.index(self.view)
        for i, view in enumerate(VIEWS):
            x = x0 + (x1 - x0) * i / (len(VIEWS) - 1)
            lit = i == here
            if i < here:
                c.create_line(x0, y, x, y, fill=CYAN_DIM, width=2)
            r = 7 if lit else 5
            dot = c.create_oval(x - r, y - r, x + r, y + r, fill=CYAN if lit else BG, outline=CYAN if i <= here else EDGE, width=2)
            label = c.create_text(x, y + 20, text=LABELS[view], fill=TEXT if lit else MUTED, font=(FONT, 11, "bold" if lit else "normal"))
            for item in (dot, label):
                c.tag_bind(item, "<Button-1>", lambda _e, v=view: self.show(v))
                c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
                c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))

    def _project_menu(self, event) -> None:
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=TEXT, activebackground=EDGE, activeforeground=TEXT, font=(FONT, 11))
        for data in store.all_projects()[:15]:
            menu.add_command(label=data["name"], command=lambda s=data["slug"]: self._open_project(s))
        menu.add_separator()
        menu.add_command(label="New project…", command=self._new_project)
        if self.project:
            menu.add_command(label=f"Delete {self.project['name']}…", command=self._delete_project)
        menu.tk_popup(event.x_root, event.y_root)

    def _open_project(self, slug: str) -> None:
        store.set_current(slug)
        self.project = store.load(slug)
        self.show("overview", keep_project=True)

    def _delete_project(self) -> None:
        if not self.project:
            return
        name = self.project["name"]
        if messagebox.askyesno("Delete project", f"Delete {name}?\n\nIt's moved to the deleted projects folder, so it can be brought back "
                                                 f"(say \"restore the {name} project\").", parent=self.root):
            store.delete(self.project["slug"])
            self.project = store.current()
            self.reply = f"Deleted {name}. Say \"restore the {name} project\" to bring it back."
            self.show("home" if not self.project else "overview", keep_project=True)

    def _new_project(self) -> None:
        from tkinter import simpledialog

        text = simpledialog.askstring("New project", "What do you want to build?", parent=self.root)
        if text and text.strip():
            self._type(f"start a project to build {text.strip()}")

    # ------------------------------------------------------------ overview

    def _sphere_images(self, radius: int) -> dict:
        radius = max(60, int(round(radius / 10.0) * 10))
        if radius != self.sphere_radius:
            from silva.gui import screen_sphere

            paths = screen_sphere.build(radius, BG)
            self.sphere = {
                "background": tk.PhotoImage(file=str(paths["background"])),
                "frames": [tk.PhotoImage(file=str(p)) for p in paths["frames"]],
                "core": [tk.PhotoImage(file=str(p)) for p in paths["core"]],
                "frame_offset": paths["frame_offset"], "core_offset": paths["core_offset"],
            }
            self.sphere_radius = radius
        return self.sphere

    def _draw_sphere(self, cx: float, cy: float, radius: float) -> None:
        pics = self._sphere_images(int(radius))
        c = self.canvas
        big = pics["background"].width()
        x0, y0 = int(cx) - big // 2, int(cy) - big // 2  # whole pixels, so the layers line up exactly
        c.create_image(x0, y0, image=pics["background"], anchor="nw")
        off, coff = pics["frame_offset"], pics["core_offset"]
        frames = pics["frames"]
        c.create_image(x0 + off, y0 + off, image=frames[int(self.ring_phase) % len(frames)], anchor="nw", tags="sphere_rings")
        c.create_image(x0 + coff, y0 + coff, image=pics["core"][1], anchor="nw", tags="sphere_core", state="hidden")
        self._shown_frame, self._shown_level = -1, 0
        # voice bars around the sphere (hidden until someone talks)
        self._sphere_geom = (int(cx), int(cy), radius)
        for i in range(72):
            c.create_line(0, 0, 0, 0, fill=CYAN, width=3, capstyle="round", tags=("vbar", f"vbar{i}"), state="hidden")
        self._bars_who = ""

    def _voice_bars(self, now: float) -> str:
        """Bars around the sphere that move with the voice: green ripples for you, cyan pulses for her."""
        heard = self.levels.get("in", 0.0) if now - self.level_time.get("in", 0.0) < 0.35 else 0.0
        said = self.levels.get("out", 0.0) if now - self.level_time.get("out", 0.0) < 0.35 else 0.0
        if self.state == "speaking":
            said = max(said, 0.18 + 0.12 * math.sin(now * 7))
        for key, value in (("in", heard), ("out", said)):
            self._amp[key] += (value - self._amp[key]) * (0.5 if value > self._amp[key] else 0.2)  # quick up, soft down
        who = "silva" if self._amp["out"] > max(0.04, self._amp["in"]) else ("you" if self._amp["in"] > 0.04 else "")
        c = self.canvas
        if not who:
            if self._bars_who:
                c.itemconfigure("vbar", state="hidden")
                self._bars_who = ""
            return ""
        mood = self.gesture["mood"] if who == "silva" and now < self.gesture["until"] else "neutral"
        fill = GOOD if who == "you" else GESTURE_COLORS.get(mood, CYAN)
        if who != self._bars_who or fill != self._bars_fill:
            c.itemconfigure("vbar", state="normal", fill=fill)
            self._bars_who, self._bars_fill = who, fill
        cx, cy, radius = getattr(self, "_sphere_geom", (0, 0, 0))
        amp = min(1.0, self._amp["in" if who == "you" else "out"] * 1.6)
        since = now - self.gesture["at"]
        if mood == "agree":  # two quick nods at the start of the line
            amp = min(1.0, amp * (1.0 + 0.9 * (math.exp(-((since - 0.12) / 0.07) ** 2) + math.exp(-((since - 0.42) / 0.07) ** 2))))
        elif mood == "excited":
            amp = min(1.0, amp * 1.35 + 0.08)
        elif mood in ("sorry", "calm"):
            amp *= 0.65
        r0 = radius * 1.28
        for i in range(72):
            a = i * math.pi / 36
            if who == "you":  # a wave travelling round the ring
                shape = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(a * 3 - now * 6)) * (0.6 + 0.4 * math.sin(a * 7 + now * 11))
            elif mood == "think":  # a slow sweep going round, like she's searching
                shape = 0.2 + 0.8 * max(0.0, math.cos(a - now * 2.2)) ** 6
            elif mood == "excited":  # quick, lively bars
                shape = 0.5 + 0.5 * abs(math.sin(a * 6 + now * 15) * math.cos(a * 3 - now * 8))
            elif mood == "sorry":  # low, drooping toward the bottom
                shape = 0.25 + 0.6 * max(0.0, math.sin(a)) * (0.7 + 0.3 * math.sin(now * 4))
            elif mood == "question":  # rising toward the top
                shape = 0.25 + 0.75 * max(0.0, -math.sin(a)) * (0.6 + 0.4 * abs(math.sin(a * 5 - now * 7)))
            elif mood == "calm":  # slow breathing all the way round
                shape = 0.45 + 0.35 * (0.5 + 0.5 * math.sin(now * 2.0)) + 0.1 * math.sin(a * 2)
            else:  # pulses from the middle, like a voice meter
                shape = 0.45 + 0.55 * abs(math.sin(a * 4 + now * 9) * math.cos(a * 2 - now * 5))
            length = radius * (0.03 + 0.32 * amp * shape)
            ca, sa = math.cos(a), math.sin(a)
            c.coords(f"vbar{i}", cx + ca * r0, cy + sa * r0, cx + ca * (r0 + length), cy + sa * (r0 + length))
        return who

    def _core_level(self) -> int:
        loud = max(self.levels.get("in", 0.0), self.levels.get("out", 0.0)) if time.time() < self.level_until else 0.0
        if self.state == "speaking":
            loud = max(loud, 0.25 + 0.15 * math.sin(time.time() * 6))
        return max(0, min(3, int(loud * 8)))

    def _active(self) -> bool:
        return self.view in ("home", "overview") or self.state in ("speaking", "thinking") or bool(self.sim) \
            or time.time() < self.level_until or self.orbit or abs(self.explode - self.explode_goal) > 0.01

    def _animate(self) -> None:
        if self.anim_job is None and self._active():
            self.last_step = time.perf_counter()
            self.anim_job = self.root.after(100, self._step)

    def _step(self) -> None:
        self.anim_job = None
        if self.root.state() == "iconic":
            # minimised: nothing to draw, but look again in a second so she starts moving the
            # moment you bring her back
            self.anim_job = self.root.after(1000, self._step)
            return
        if self.pc_busy:
            self.last_step = time.perf_counter()
            self.anim_job = self.root.after(1000, self._step)  # PC is very busy: hold still, check again
            return
        c = self.canvas
        now = time.perf_counter()
        gap, self.last_step = min(0.3, now - self.last_step), now
        now = time.time()
        talking = self.state in ("speaking", "thinking") or now < self.level_until
        if self.view in ("home", "overview") and self.sphere:
            who = self._voice_bars(now)
            # steady speed by the clock (a late step catches up instead of stuttering); faster while
            # someone talks: forwards for her, backwards while you talk
            self.ring_speed = 30.0 if talking else 20.0  # pictures a second
            if who == "silva" and now < self.gesture["until"]:  # the rings follow her mood too
                self.ring_speed = {"think": 12.0, "excited": 42.0, "calm": 14.0, "sorry": 16.0}.get(self.gesture["mood"], 30.0)
            self.ring_dir = -1.0 if who == "you" else 1.0
            self.ring_phase += gap * self.ring_speed * self.ring_dir
            frames = self.sphere["frames"]
            index = int(self.ring_phase) % len(frames)
            if index != self._shown_frame:
                self._shown_frame = index
                c.itemconfigure("sphere_rings", image=frames[index])
            self._move_pulses()
            level = self._core_level()
            if level != self._shown_level:
                self._shown_level = level
                if level:
                    c.itemconfigure("sphere_core", image=self.sphere["core"][level], state="normal")
                else:
                    c.itemconfigure("sphere_core", state="hidden")
        if self.view == "design" and self.sim:
            self._sim_step()
        elif self.view == "design":
            moved = False
            if self.orbit:
                self.cam["yaw"] += 0.4 * gap  # one full turn about every 16 seconds
                moved = True
            if abs(self.explode - self.explode_goal) > 0.01:
                self.explode += (self.explode_goal - self.explode) * 0.25
                moved = True
            if moved:
                self._draw_model()
        if self._active():
            delay = 100
            if self.view in ("home", "overview"):
                # wake up exactly when the next picture is due, so every step moves the rings by one
                # (checking on a fixed beat sometimes found nothing new and the sphere held still)
                frac = self.ring_phase - math.floor(self.ring_phase)
                left = (1 - frac) if getattr(self, "ring_dir", 1.0) > 0 else (frac or 1.0)
                due = left / max(1.0, getattr(self, "ring_speed", 20.0))
                if self._bars_who:
                    due = min(due, 1 / 30)  # the voice bars move about 30 times a second while someone talks
                delay = max(8, int(due * 1000) + 1)
            if self.view == "design" and self.sim:
                delay = int(max(33, min(120, self.draw_cost * 1000 * 6)))  # smooth test playback, lighter if heavy
            elif self.view == "design" and self.orbit:
                # smooth, but never more than about a tenth of one processor thread: a heavy design
                # simply turns with fewer pictures a second
                delay = int(max(66, min(250, self.draw_cost * 1000 * 10)))
            self.anim_job = self.root.after(delay, self._step)
        elif self.view in ("home", "overview") and self.sphere:
            self._shown_level = 0
            c.itemconfigure("sphere_core", state="hidden")

    # ------------------------------------------------------------ home (main screen)

    def _sphere_place(self) -> tuple[float, float, float]:
        """Same size and place on the main screen and the project overview: no reloading when switching."""
        return self.W / 2, self.H * 0.5, min(self.W * 0.15, self.H * 0.26)

    def _draw_home(self) -> None:
        W, H = self.W, self.H
        cx, cy, radius = self._sphere_place()
        self._draw_sphere(cx, cy, radius)
        self.canvas.create_text(cx, cy + radius * 1.5, text="S I L V A", fill=CYAN_DIM, font=(FONT, 14, "bold"))

    def _draw_home_lines_unused(self) -> None:
        W, H = self.W, self.H
        cx, cy, radius = self._sphere_place()
        # circuit lines from the sphere, with light pulses running along them
        for i, deg in enumerate((200, 160, 340, 20, 235, 305, 125, 55)):
            a = math.radians(deg)
            sx, sy = cx + math.cos(a) * radius * 1.2, cy - math.sin(a) * radius * 1.2
            bx, by = cx + math.cos(a) * radius * 1.55, cy - math.sin(a) * radius * 1.55
            side = 1 if math.cos(a) > 0 else -1
            ex = bx + side * radius * (0.55 + 0.25 * (i % 3))
            self._flow_line([(sx, sy), (bx, by), (ex, by)], pulses=2, speed=0.12 + 0.03 * (i % 3), phase=i * 0.13)
            self.canvas.create_oval(ex - 4, by - 4, ex + 4, by + 4, outline=CYAN, width=1.5)

    def _flow_line(self, pts, *, pulses: int = 2, speed: float = 0.15, phase: float = 0.0, color=EDGE) -> None:
        """A line with small lights travelling along it (moved by _move_pulses, no redrawing)."""
        c = self.canvas
        c.create_line(*[v for p in pts for v in p], fill=color, width=1.5)
        lengths = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        total = sum(lengths) or 1.0
        for k in range(pulses):
            item = c.create_oval(0, 0, 0, 0, fill=CYAN, outline="", tags="pulse")
            self.flows.append((pts, lengths, total, item, phase + k / pulses, speed))
        self._move_pulses()

    def _move_pulses(self) -> None:
        now = time.time()
        c = self.canvas
        for pts, lengths, total, item, offset, speed in self.flows:
            along = ((now * speed + offset) % 1.0) * total
            for i, seg in enumerate(lengths):
                if along <= seg or i == len(lengths) - 1:
                    t = min(1.0, along / seg) if seg else 0.0
                    x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
                    y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
                    c.coords(item, x - 3, y - 3, x + 3, y + 3)
                    break
                along -= seg

    def _corner_button(self) -> None:
        x = self.W - 20
        buttons = [("⌂  Home", lambda: self.show("home"), 100)] if self.view != "home" else []
        if self.view in ("home", "learning", "vision"):
            buttons.append(("▣  Projects", lambda: self.show("overview"), 120))
        if self.view != "learning":
            buttons.append(("✦  Learning", lambda: self.show("learning"), 120))
        if self.view == "learning":
            buttons.append(("◉  Vision training", lambda: self.show("vision"), 160))
        buttons.append(("⛶" if not self.fullscreen else "▭", lambda: self.set_fullscreen(not self.fullscreen), 46))
        for text, command, width in buttons:
            x -= width
            self._button(x, 16, text, command, w=width)
            x -= 8

    def _card(self, x, y, w, h, title, icon, lines, view, *, accent=CYAN) -> tuple[float, float, float, float]:
        c = self.canvas
        box = _round_rect(c, x, y, x + w, y + h, r=14, fill=PANEL, outline=accent, width=1.5)
        c.create_line(x + 14, y + 38, x + w - 14, y + 38, fill=EDGE)
        c.create_text(x + 16, y + 20, text=f"{icon}  {title}", fill=TEXT, anchor="w", font=(FONT, 13, "bold"))
        line_h = 22
        for i, line in enumerate(lines[: max(1, int((h - 50) / line_h))]):
            mark = line.startswith("✓")
            c.create_text(x + 18, y + 54 + i * line_h, text=_clip(line, int(w / 8.4)), fill=GOOD if mark else TEXT if i == 0 else MUTED,
                          anchor="w", font=(FONT, 11))
        hit = c.create_rectangle(x, y, x + w, y + h, outline="", fill="")
        for item in (box, hit):
            c.tag_bind(item, "<Button-1>", lambda _e, v=view: self.show(v))
            c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))
        return x, y, x + w, y + h

    def _connector(self, box, cx, cy, radius) -> list[tuple[float, float]]:
        """Path from the sphere's edge to a card (sphere end first)."""
        x0, y0, x1, y1 = box
        bx = x1 if x1 < cx else x0 if x0 > cx else (x0 + x1) / 2
        by = (y0 + y1) / 2 if (x1 < cx or x0 > cx) else (y0 if y0 > cy else y1)
        angle = math.atan2(by - cy, bx - cx)
        sx, sy = cx + math.cos(angle) * radius * 1.16, cy + math.sin(angle) * radius * 1.16
        mx = (sx + bx) / 2
        return [(sx, sy), (mx, sy), (mx, by), (bx, by)]

    def _draw_connector(self, path) -> None:
        c = self.canvas
        c.create_line(*[v for p in path for v in p], fill=EDGE, width=1.5)
        for px, py in (path[0], path[-1]):
            c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=CYAN, outline="")

    # ------------------------------------------------------------ lines that draw out to each part of a page

    def _mark(self) -> int:
        items = self.canvas.find_all()
        return max(items) if items else 0

    def _group(self, mark: int, anchor, *, path=None, keep_line: bool = False, first: bool = False) -> None:
        """Everything drawn since mark stays hidden until a line has drawn out to it (only when a page opens)."""
        if not self.revealing:
            return
        c = self.canvas
        items = [i for i in c.find_all() if i > mark]
        if not items:
            return
        tag = f"rv{self.reveal_gen}_{len(self.reveal_queue)}"
        for item in items:
            c.addtag_withtag(tag, item)
        c.itemconfigure(tag, state="hidden")
        if path is None:
            sx, sy = self._stage_point()
            ax, ay = anchor
            mid = min(ay - 16, 104)
            path = [(sx, sy), (sx, mid), (ax, mid), (ax, ay)]
        entry = (tag, path, keep_line)
        if first:
            self.reveal_queue.insert(0, entry)
        else:
            self.reveal_queue.append(entry)

    def _stage_point(self) -> tuple[float, float]:
        if self.view in VIEWS and self.project:
            mid = self.W / 2
            x0, x1 = mid - 340, mid + 340
            return x0 + (x1 - x0) * VIEWS.index(self.view) / (len(VIEWS) - 1), 86
        return self.W / 2, 60

    def _run_reveal(self, gen: int) -> None:
        """One line at a time: it draws out (about a tenth of a second), then that part appears."""
        if gen != self.reveal_gen or not self.reveal_queue:
            if gen == self.reveal_gen:
                self.root.after(260, lambda: gen == self.reveal_gen and self.canvas.delete("beam_fade"))
            return
        tag, path, keep = self.reveal_queue.pop(0)
        c = self.canvas
        lengths = [math.dist(path[i], path[i + 1]) for i in range(len(path) - 1)]
        total = sum(lengths) or 1.0
        steps = 6

        def point_at(dist):
            for i, seg in enumerate(lengths):
                if dist <= seg or i == len(lengths) - 1:
                    t = min(1.0, dist / seg) if seg else 1.0
                    return (path[i][0] + (path[i + 1][0] - path[i][0]) * t, path[i][1] + (path[i + 1][1] - path[i][1]) * t), i
                dist -= seg
            return path[-1], len(lengths) - 1

        def grow(k=1):
            if gen != self.reveal_gen:
                return
            c.delete("beam_live")
            (hx, hy), seg = point_at(total * k / steps)
            pts = path[: seg + 1] + [(hx, hy)]
            flat = [v for p in pts for v in p]
            if len(flat) >= 4:
                c.create_line(*flat, fill=CYAN_DIM, width=4, tags="beam_live")
                c.create_line(*flat, fill=CYAN, width=1.5, tags="beam_live")
            c.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, fill="white", outline=CYAN, tags="beam_live")
            if k < steps:
                self.root.after(16, lambda: grow(k + 1))
                return
            c.delete("beam_live")
            if keep:
                self._draw_connector(path)
            else:
                c.create_line(*[v for p in path for v in p], fill=EDGE, width=1.5, tags="beam_fade")
            c.itemconfigure(tag, state="normal")
            self.root.after(15, lambda: self._run_reveal(gen))

        grow()

    def _draw_overview(self) -> None:
        W, H = self.W, self.H
        cx, cy, radius = self._sphere_place()
        self._draw_sphere(cx, cy, radius)
        p = self.project
        if not p:
            self.canvas.create_text(cx, cy + radius * 1.55, fill=MUTED, font=(FONT, 14),
                                    text='Say "start a project to build a tiny propeller motor" to begin.')
            self._animate()
            return
        side = min(330, W * 0.24)
        lx, rx = cx - radius * 1.35 - side, cx + radius * 1.35
        files = [f.name for f in store.files(p["slug"])][:4] or ["Plan.md"]
        plan = p.get("plan") or []
        done = sum(1 for s in plan if s.get("done"))
        plan_lines = [f"{done} of {len(plan)} steps done"] + [("✓ " if s.get("done") else "• ") + s.get("text", "") for s in plan[:5]]
        ideas = p.get("ideas") or ["No ideas yet"]
        nxt = p.get("next") or [s["text"] for s in plan if not s.get("done")][:2] or ["Say \"design it\" for 3D parts"]
        cards = [
            (lambda: self._card(lx, cy - radius * 1.25, side, 150, "Files", "▤", files, "files")),
            (lambda: self._card(rx, cy - radius * 1.35, side, 120, "Project brief", "▣", self._wrap(p.get("brief") or "No brief yet.", side), "plan")),
            (lambda: self._card(rx + 20, cy - radius * 0.25, side, 230, "Project plan", "☰", plan_lines, "plan")),
            (lambda: self._card(lx - 10, cy + radius * 0.15, side + 10, 160, "Ideas", "✦", ["• " + i for i in ideas], "ideas", accent="#a98bff")),
            (lambda: self._card(cx - side / 2, cy + radius * 1.3, side, 96, "Next steps", "➜", nxt, "plan", accent=GOOD)),
        ]
        for make in cards:
            mark = self._mark()
            box = make()
            path = self._connector(box, cx, cy, radius)
            if self.revealing:
                self._group(mark, None, path=path, keep_line=True)
            else:
                self._draw_connector(path)
        self._animate()

    def _wrap(self, text: str, width: float) -> list[str]:
        chars = max(10, int(width / 8.6))
        words, lines, line = str(text).split(), [], ""
        for word in words:
            if len(line) + len(word) + 1 > chars:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            lines.append(line)
        return lines

    def _wheel(self, event, delta=None) -> None:
        """Zoom toward wherever the mouse points (so you can zoom into any corner of the design).
        On the Learning page it scrolls the line of things waiting for your OK."""
        if self.view == "learning":
            step = (delta if delta is not None else event.delta)
            if event is not None and getattr(event, "x", 0) >= getattr(self, "learned_x", 10 ** 6):  # the learned list
                self.learned_scroll = max(0, getattr(self, "learned_scroll", 0) + (-1 if step > 0 else 1))
            else:
                self.learn_scroll = max(0, getattr(self, "learn_scroll", 0) + (-1 if step > 0 else 1))
            self.schedule_redraw()
            return
        if self.view != "design" or not self._in_model(event):
            return
        step = (delta if delta is not None else event.delta)
        factor = 0.88 if step > 0 else 1.0 / 0.88
        new = max(0.06, min(5.0, self.cam["dist"] * factor))
        factor = new / self.cam["dist"]
        mx0, my0, mx1, my1 = self.model_box
        cx, cy = (mx0 + mx1) / 2 + self.cam["pan_x"], (my0 + my1) / 2 + 10 + self.cam["pan_y"]
        keep = 1.0 - 1.0 / factor  # move the picture so the point under the mouse stays under it
        self.cam["pan_x"] -= (event.x - cx) * keep
        self.cam["pan_y"] -= (event.y - cy) * keep
        self.cam["dist"] = new
        self._draw_model()

    # ------------------------------------------------------------ shared bits

    def _hover(self, *items) -> None:
        c = self.canvas
        for item in items:
            c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))

    def _button(self, x, y, text, command, *, w=None, color=CYAN, filled=False) -> float:
        c = self.canvas
        w = w or (len(text) * 8 + 28)
        box = _round_rect(c, x, y, x + w, y + 30, r=14, fill=EDGE if filled else PANEL, outline=color)
        label = c.create_text(x + w / 2, y + 15, text=text, fill=TEXT, font=(FONT, 10, "bold"))
        for item in (box, label):
            c.tag_bind(item, "<Button-1>", lambda _e: command())
        self._hover(box, label)
        return x + w

    def _panel(self, x0, y0, x1, y1, title, icon="", *, accent=CYAN) -> None:
        c = self.canvas
        _round_rect(c, x0, y0, x1, y1, r=16, fill=PANEL, outline=accent, width=1.2)
        c.create_text(x0 + 18, y0 + 22, text=f"{icon}  {title}".strip(), fill=TEXT, anchor="w", font=(FONT, 13, "bold"))
        c.create_line(x0 + 14, y0 + 42, x1 - 14, y0 + 42, fill=EDGE)

    def _edit_text(self, x, y, w, initial: str, on_done) -> None:
        box = tk.Entry(self.canvas, bg=PANEL_HI, fg=TEXT, insertbackground=CYAN, relief="flat", font=(FONT, 11),
                       highlightthickness=1, highlightcolor=CYAN, highlightbackground=EDGE)
        box.insert(0, initial)
        self.widgets.append(box)
        self.canvas.create_window(x, y, window=box, anchor="w", width=w, height=28)
        box.focus_set()
        box.select_range(0, "end")

        state = {"done": False}

        def finish(_e=None, keep=True):
            if state["done"]:
                return
            state["done"] = True
            text = box.get().strip()
            box.destroy()
            if keep:
                on_done(text)
            else:
                self.schedule_redraw()

        box.bind("<Return>", finish)
        box.bind("<Escape>", lambda _e: finish(keep=False))
        box.bind("<FocusOut>", finish)

    def _check(self, x, y, done: bool) -> None:
        c = self.canvas
        c.create_rectangle(x, y - 8, x + 16, y + 8, outline=GOOD if done else EDGE, width=2)
        if done:
            c.create_line(x + 3, y, x + 7, y + 5, x + 14, y - 5, fill=GOOD, width=2)

    def _thumb(self, path: Path, w: int, h: int):
        key = (str(path), w, h)
        if key not in self.thumbs:
            try:
                from PIL import Image, ImageTk

                img = Image.open(path)
                img.thumbnail((w, h))
                self.thumbs[key] = ImageTk.PhotoImage(img)
            except Exception:
                self.thumbs[key] = None
        return self.thumbs[key]

    def _no_project(self) -> bool:
        if self.project:
            return False
        self.canvas.create_text(self.W / 2, self.H / 2, fill=MUTED, font=(FONT, 14),
                                text='No project yet. Say "start a project to build …" or use the ▾ menu.')
        return True

    # ------------------------------------------------------------ plan

    def _draw_plan(self) -> None:
        if self._no_project():
            return
        p, c, W, H = self.project, self.canvas, self.W, self.H
        top = 120
        x0, x1 = 40, max(380, W * 0.4)
        mark = self._mark()
        self._panel(x0, top, x1, H - 60, "Project plan", "☰")
        if p.get("brief"):
            for i, line in enumerate(self._wrap(p["brief"], x1 - x0 - 40)[:3]):
                c.create_text(x0 + 20, top + 62 + i * 20, text=line, fill=MUTED, anchor="w", font=(FONT, 11))
        y = top + 62 + min(3, len(self._wrap(p.get("brief") or "", x1 - x0 - 40))) * 20 + 14
        row_h = 32
        for index, step in enumerate(p.get("plan") or []):
            if y > H - 110:
                c.create_text(x0 + 20, y, text="…more in Plan.md", fill=MUTED, anchor="w", font=(FONT, 10))
                break
            done = bool(step.get("done"))
            band = _round_rect(c, x0 + 12, y - 13, x1 - 12, y + 13, r=8, fill=PANEL_HI if index % 2 == 0 else PANEL, outline="")
            self._check(x0 + 22, y, done)
            label = c.create_text(x0 + 50, y, text=_clip(step.get("text", ""), int((x1 - x0 - 80) / 8)), fill=MUTED if done else TEXT,
                                  anchor="w", font=(FONT, 11, "overstrike" if done else "normal"))
            for item in (band, label):
                c.tag_bind(item, "<Button-1>", lambda _e, i=index: self.change(lambda d: d["plan"][i].update(done=not d["plan"][i].get("done"))))
                c.tag_bind(item, "<Double-Button-1>", lambda _e, i=index, yy=y: self._edit_step(i, yy, x0 + 48, x1 - x0 - 70))
            self._hover(band, label)
            y += row_h
        add = c.create_text(x0 + 22, min(y + 4, H - 84), text="+  Add a step", fill=CYAN, anchor="w", font=(FONT, 11, "bold"))
        c.tag_bind(add, "<Button-1>", lambda _e, yy=min(y + 4, H - 84): self._edit_text(
            x0 + 48, yy, x1 - x0 - 70, "", lambda t: t and self.change(lambda d: d["plan"].append({"text": t, "done": False}))))
        self._hover(add)
        self._group(mark, ((x0 + x1) / 2, top))
        mark = self._mark()
        # phases
        px0, px1 = x1 + 40, W - 40
        c.create_text(px0, top + 10, text="PHASES", fill=TEXT, anchor="w", font=(FONT, 22, "bold"))
        phases = p.get("phases") or []
        col_w = (px1 - px0 - 30) / max(1, len(phases))
        for pi, phase in enumerate(phases):
            cx0 = px0 + pi * (col_w + 15)
            cy0 = top + 50
            tasks = phase.get("tasks") or []
            all_done = bool(tasks) and all(t.get("done") for t in tasks)
            _round_rect(c, cx0, cy0, cx0 + col_w, cy0 + 60 + len(tasks) * 44 + 20, r=14, fill=PANEL, outline=GOOD if all_done else EDGE, width=1.4)
            _round_rect(c, cx0 + 16, cy0 + 16, cx0 + 120, cy0 + 42, r=12, fill=CYAN_DIM, outline="")
            c.create_text(cx0 + 68, cy0 + 29, text=phase.get("name", f"Phase {pi + 1}").upper(), fill="white", font=(FONT, 10, "bold"))
            c.create_oval(cx0 + col_w - 40, cy0 + 16, cx0 + col_w - 14, cy0 + 42, outline=GOOD if all_done else EDGE, width=2,
                          fill="#0f3b30" if all_done else PANEL)
            if all_done:
                c.create_line(cx0 + col_w - 33, cy0 + 29, cx0 + col_w - 28, cy0 + 35, cx0 + col_w - 20, cy0 + 23, fill=GOOD, width=2)
            for ti, task in enumerate(tasks):
                ty = cy0 + 62 + ti * 44
                done = bool(task.get("done"))
                box = _round_rect(c, cx0 + 14, ty, cx0 + col_w - 14, ty + 34, r=8, fill=PANEL_HI, outline=GOOD if done else EDGE)
                text = c.create_text(cx0 + 30, ty + 17, text=("✓  " if done else "•  ") + _clip(task.get("text", ""), int(col_w / 9)),
                                     fill=GOOD if done else TEXT, anchor="w", font=(FONT, 10, "bold"))
                for item in (box, text):
                    c.tag_bind(item, "<Button-1>", lambda _e, a=pi, b=ti: self.change(
                        lambda d: d["phases"][a]["tasks"][b].update(done=not d["phases"][a]["tasks"][b].get("done"))))
                self._hover(box, text)
        # inspiration strip
        refs = self._refs()
        iy = top + 50 + 60 + max([len(ph.get("tasks") or []) for ph in phases] or [3]) * 44 + 60
        if iy < H - 150:
            c.create_text(px0, iy, text="INSPIRATION", fill=TEXT, anchor="w", font=(FONT, 16, "bold"))
            self._button(px0 + 170, iy - 15, "Find pictures", lambda: self._type("find pictures for this project"))
            x = px0
            th = min(150, H - iy - 110)
            for path, _ref in refs[:4]:
                img = self._thumb(path, int(th * 1.4), int(th))
                if img is None:
                    continue
                item = c.create_image(x, iy + 24, image=img, anchor="nw")
                c.tag_bind(item, "<Button-1>", lambda _e: self.show("ideas"))
                self._hover(item)
                x += img.width() + 12
                if x > px1 - 100:
                    break
            if not refs:
                c.create_text(px0, iy + 40, text="No reference pictures yet.", fill=MUTED, anchor="w", font=(FONT, 11))

        self._group(mark, (px0 + 60, top - 8))

    def _edit_step(self, index: int, y: float, x: float, w: float) -> None:
        old = (self.project.get("plan") or [])[index].get("text", "")

        def done(text: str) -> None:
            if not text:
                self.change(lambda d: d["plan"].pop(index))  # emptied = remove the step
            elif text != old:
                self.change(lambda d: d["plan"][index].update(text=text))
            else:
                self.schedule_redraw()

        self._edit_text(x, y, w, old, done)

    def _refs(self):
        if not self.project:
            return []
        from silva.projects import refs

        return refs.files_for(self.project)

    # ------------------------------------------------------------ parts

    def _draw_parts(self) -> None:
        if self._no_project():
            return
        c, W, H = self.canvas, self.W, self.H
        parts = [cad.clean_part(p, i) for i, p in enumerate(self.project.get("parts") or [])]
        x0, x1, top = 40, W - 40, 120
        mark = self._mark()
        self._panel(x0, top, x1, H - 60, "Parts", "⚙")
        if not parts:
            c.create_text(x0 + 20, top + 70, text='No parts yet. Say "design it" and Silva will work out the parts, or '
                          '"add a part called lid 60 by 40 by 5".', fill=MUTED, anchor="w", font=(FONT, 11))
            return
        cols = [("#", 0.0), ("Part", 0.05), ("Print / buy", 0.36), ("Qty", 0.48), ("Size", 0.58), ("Material", 0.74), ("Filament", 0.86)]
        span = x1 - x0 - 40
        y = top + 64
        for title, at in cols:
            c.create_text(x0 + 20 + at * span, y, text=title.upper(), fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
        total = 0.0
        for index, part in enumerate(parts):
            y += 34
            if y > H - 110:
                break
            _round_rect(c, x0 + 12, y - 14, x1 - 12, y + 14, r=8, fill=PANEL_HI if index % 2 == 0 else PANEL, outline="")
            grams = cad.filament_grams(part) * part["qty"] if part["kind"] == "print" else 0.0
            total += grams
            values = [f"{index + 1:02d}", part["name"], "", "", cad.size_text(part), part["material"] or "—",
                      f"{grams:.0f} g" if grams else "—"]
            for (title, at), value in zip(cols, values):
                if value:
                    c.create_text(x0 + 20 + at * span, y, text=_clip(value, 34), fill=TEXT, anchor="w", font=(FONT, 11))
            kx = x0 + 20 + 0.36 * span
            tag = _round_rect(c, kx, y - 11, kx + 64, y + 11, r=10, fill=PANEL, outline=CYAN if part["kind"] == "print" else AMBER)
            label = c.create_text(kx + 32, y, text=part["kind"].upper(), fill=CYAN if part["kind"] == "print" else AMBER, font=(FONT, 9, "bold"))
            for item in (tag, label):
                c.tag_bind(item, "<Button-1>", lambda _e, i=index: self._part_edit(i, kind=True))
            self._hover(tag, label)
            qx = x0 + 20 + 0.48 * span
            minus = c.create_text(qx, y, text="−", fill=CYAN, font=(FONT, 14, "bold"))
            c.create_text(qx + 26, y, text=str(part["qty"]), fill=TEXT, font=(FONT, 11))
            plus = c.create_text(qx + 52, y, text="+", fill=CYAN, font=(FONT, 14, "bold"))
            c.tag_bind(minus, "<Button-1>", lambda _e, i=index: self._part_edit(i, qty=-1))
            c.tag_bind(plus, "<Button-1>", lambda _e, i=index: self._part_edit(i, qty=1))
            self._hover(minus, plus)
        c.create_text(x1 - 24, H - 84, text=f"About {total:.0f} g of filament for the printed parts (25% infill)", fill=MUTED,
                      anchor="e", font=(FONT, 10))

        self._group(mark, (self.W / 2, 120))

    def _part_edit(self, index: int, *, kind: bool = False, qty: int = 0) -> None:
        def edit(d):
            part = d["parts"][index]
            if kind:
                part["kind"] = "buy" if part.get("kind", "print") == "print" else "print"
            if qty:
                part["qty"] = max(1, min(99, int(part.get("qty", 1)) + qty))
        self.change(edit)

    # ------------------------------------------------------------ files

    def _draw_files(self) -> None:
        """The project folder: folders first (double-click to go in), then files (double-click to open)."""
        if self._no_project():
            return
        c, W, H = self.canvas, self.W, self.H
        slug = self.project["slug"]
        here = getattr(self, "folder_path", "") if getattr(self, "folder_slug", "") == slug else ""
        if here and not store.safe_sub(slug, here).is_dir():
            here = ""
        self.folder_slug, self.folder_path = slug, here
        x0, x1, top = 40, W - 40, 120
        mark = self._mark()
        self._panel(x0, top, x1, H - 60, "Files", "▤")
        bx = x1 - 20
        for text, command in (("Export for printing", self._export), ("Add file…", self._add_file), ("New folder", self._new_folder),
                              ("Open in Windows", lambda: self._open(store.safe_sub(slug, self.folder_path)))):
            bx -= len(text) * 8 + 28 + 10
            self._button(bx, top + 8, text, command)
        # where we are: Project / wiring / photos  (click a name to go back up)
        crumbs = [("Project", "")] + [(part, "/".join(here.split("/")[: i + 1])) for i, part in enumerate(here.split("/")) if part]
        x = x0 + 20
        for i, (label, path) in enumerate(crumbs):
            item = c.create_text(x, top + 62, text=label, fill=CYAN if i < len(crumbs) - 1 else TEXT, anchor="w", font=(FONT, 11, "bold"))
            if i < len(crumbs) - 1:
                c.tag_bind(item, "<Button-1>", lambda _e, p=path: self._go_folder(p))
                self._hover(item)
            x = c.bbox(item)[2] + 6
            if i < len(crumbs) - 1:
                x = c.bbox(c.create_text(x, top + 62, text="/", fill=MUTED, anchor="w", font=(FONT, 11)))[2] + 6
        folders, files = store.list_folder(slug, here)
        y = top + 96
        if not folders and not files:
            c.create_text(x0 + 24, y, text='Empty. Add files, or make a folder ("make a folder called wiring").', fill=MUTED, anchor="w", font=(FONT, 11))
        for path in folders + files:
            if y > H - 100:
                c.create_text(x0 + 24, y, text="…more", fill=MUTED, anchor="w", font=(FONT, 10))
                break
            is_dir = path.is_dir()
            icon = "▸ ▣" if is_dir else {"stl": "◆", "md": "▤", "png": "▧", "jpg": "▧", "jpeg": "▧"}.get(path.suffix.lower().lstrip("."), "▫")
            row = _round_rect(c, x0 + 12, y - 13, x1 - 12, y + 13, r=8, fill=PANEL_HI, outline=EDGE if is_dir else "")
            label = c.create_text(x0 + 26, y, text=f"{icon}   {path.name}", fill=CYAN if is_dir else TEXT, anchor="w",
                                  font=(FONT, 11, "bold" if is_dir else "normal"))
            if is_dir:
                inner = sum(1 for _ in path.iterdir())
                c.create_text(x1 - 26, y, text=f"{inner} item{'s' if inner != 1 else ''}", fill=MUTED, anchor="e", font=(FONT, 10))
                rel = path.relative_to(store.folder(slug)).as_posix()
                for item in (row, label):
                    c.tag_bind(item, "<Double-Button-1>", lambda _e, r=rel: self._go_folder(r))
            else:
                size = path.stat().st_size
                c.create_text(x1 - 26, y, text=f"{size / 1024:.0f} KB" if size > 1024 else f"{size} B", fill=MUTED, anchor="e", font=(FONT, 10))
                for item in (row, label):
                    c.tag_bind(item, "<Double-Button-1>", lambda _e, p=path: self._open(p))
            self._hover(row, label)
            y += 32
        c.create_text(x0 + 20, H - 80, text="Double-click a folder to go in, or a file to open it.", fill=MUTED, anchor="w", font=(FONT, 10))
        self._group(mark, (x0 + 120, top))

    def _go_folder(self, rel: str) -> None:
        self.folder_path = rel
        self.schedule_redraw()

    def _new_folder(self) -> None:
        from tkinter import simpledialog

        name = simpledialog.askstring("New folder", "Folder name:", parent=self.root)
        if name and self.project:
            path = store.make_folder(self.project["slug"], name, self.folder_path)
            if path is not None:
                self.change(lambda d: store.note(d, f"New folder: {path.relative_to(store.folder(d['slug'])).as_posix()}"))

    # ------------------------------------------------------------ learning (skills, proposals, what she learned)

    def _draw_learning(self) -> None:
        from silva.memory import learning

        c, W, H = self.canvas, self.W, self.H
        c.create_text(W / 2, 34, text="Learning", fill=TEXT, font=(FONT, 20, "bold"))
        c.create_text(W / 2, 62, text="Code and behaviour changes wait for your OK. Skills go 500, 1,000, then every 500 more (★ = goals reached).",
                      fill=MUTED, font=(FONT, 10))
        top = 96
        x1 = W * 0.22
        mark = self._mark()
        self._panel(30, top, x1, H - 60, "Skills", "✦")
        y = top + 66
        rows = sorted(learning.skills(), key=lambda r: -r["solves"])
        step = max(34, min(50, int((H - 60 - top - 70) / max(1, len(rows)))))
        for row in rows:
            c.create_text(48, y, text=row["key"].replace("-", " ").title(), fill=TEXT, anchor="w", font=(FONT, 10, "bold"))
            tier = row.get("tier", 0)
            c.create_text(x1 - 20, y, text=(f"★{tier}  " if tier else "") + f"{row['solves']:,} / {row['goal']:,}",
                          fill=GOOD if tier else CYAN, anchor="e", font=(FONT, 9, "bold"))
            bar_w = x1 - 70
            c.create_rectangle(48, y + 10, 48 + bar_w, y + 14, fill=PANEL_HI, outline="")
            c.create_rectangle(48, y + 10, 48 + bar_w * min(1.0, row.get("progress", row["solves"] / row["goal"])), y + 14,
                               fill=GOOD if tier else CYAN_DIM, outline="")
            if step >= 42:
                c.create_text(48, y + 25, text=_clip(f"with you {row['with_you']} · on my own {row['alone']}"
                                                     + (f" · missed {row['missed']}" if row["missed"] else ""), int(bar_w / 6.3)),
                              fill=MUTED, anchor="w", font=(FONT, 8))
            y += step
            if y > H - 80:
                break
        self._group(mark, ((30 + x1) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((30 + x1) / 2, top - 14), ((30 + x1) / 2, top)])
        mark = self._mark()
        x0, x2 = x1 + 20, W * 0.56
        waiting = learning.pending()
        try:
            from silva.memory import self_heal

            fixes_waiting = self_heal.ready()
        except Exception:
            fixes_waiting = []
        try:
            from silva.memory import tasks as _tasks

            task_rows = [t for t in _tasks._load() if t.get("status") in ("review", "working")]
        except Exception:
            _tasks, task_rows = None, []
        reviews = [t for t in task_rows if t["status"] == "review"]
        self._panel(x0, top, x2, H - 60, f"Waiting for your OK ({len(waiting) + len(fixes_waiting) + len(reviews)})", "?", accent=AMBER)
        y = top + 62
        width = x2 - x0 - 40
        for task in task_rows[-2:]:  # programs she's making for you: progress, or the finished test
            c.create_text(x0 + 20, y, text=f"[program]  {_clip(task['goal'], int(width / 8) - 14)}", fill=TEXT, anchor="w",
                          font=(FONT, 11, "bold"))
            y += 20
            if task["status"] == "working":
                for line in self._wrap(_tasks.progress_line(task), width)[:3]:
                    c.create_text(x0 + 20, y, text=line, fill=CYAN, anchor="w", font=(FONT, 10))
                    y += 15
                y += 10
                continue
            c.create_text(x0 + 20, y, text=f"THE TEST (try {task.get('tries', 1)})" + ("  ·  finished while I slept" if task.get("while_asleep") else ""),
                          fill=AMBER, anchor="w", font=(FONT, 8, "bold"))
            y += 14
            out = [ln for ln in str(task.get("test_output") or "").splitlines() if ln.strip()][:4] or ["(it ran)"]
            _round_rect(c, x0 + 18, y, x2 - 20, y + 8 + 15 * len(out), r=6, fill="#06101c", outline=EDGE)
            for i, ln in enumerate(out):
                c.create_text(x0 + 28, y + 12 + 15 * i, text=_clip(ln, int(width / 7.2)), anchor="w", font=("Consolas", 9), fill=GOOD)
            y += 16 + 15 * len(out)
            bx = self._button(x0 + 18, y, "Keep it", lambda i=task["id"]: self._decide_program(i, True), w=100, filled=True)
            self._button(bx + 8, y, "Drop it", lambda i=task["id"]: self._decide_program(i, False), w=90)
            y += 50
        for fix in reversed(fixes_waiting[-2:]):  # self-healing fixes first: they were tested on a copy of her
            c.create_text(x0 + 20, y, text=f"[self-healing]  Fix for {_clip(fix['where'], int(width / 8) - 20)}", fill=TEXT,
                          anchor="w", font=(FONT, 11, "bold"))
            y += 22
            for label, body in (("Root cause", fix["root_cause"]), ("The fix", fix.get("what", "")),
                                ("Tested on a copy of me", "; ".join(fix.get("checks") or []))):
                c.create_text(x0 + 20, y, text=label.upper(), fill=AMBER, anchor="w", font=(FONT, 8, "bold"))
                y += 15
                for line in self._wrap(body, width)[:2]:
                    c.create_text(x0 + 20, y, text=line, fill=MUTED, anchor="w", font=(FONT, 10))
                    y += 15
                y += 3
            diff = [ln for ln in (fix.get("diff") or "").splitlines()[1:4]]
            if diff:
                _round_rect(c, x0 + 18, y, x2 - 20, y + 8 + 15 * len(diff), r=6, fill="#06101c", outline=EDGE)
                for i, ln in enumerate(diff):
                    c.create_text(x0 + 28, y + 12 + 15 * i, text=_clip(ln, int(width / 7.2)), anchor="w", font=("Consolas", 9),
                                  fill=GOOD if ln.startswith("+") else BAD)
                y += 16 + 15 * len(diff)
            bx = self._button(x0 + 18, y, "Put it in", lambda i=fix["id"]: self._decide_fix(i, True), w=110, filled=True)
            self._button(bx + 8, y, "Leave it", lambda i=fix["id"]: self._decide_fix(i, False), w=90)
            y += 50
        if not waiting and not fixes_waiting:
            for line in self._wrap('Nothing waiting. Teach me with "when I say lights out, I mean turn off the lights", or "learn this: '
                                   'PETG prints at 240 degrees". When you correct me ("I said …"), I\'ll offer to learn it here.', width):
                c.create_text(x0 + 20, y, text=line, fill=MUTED, anchor="w", font=(FONT, 10))
                y += 16
        # the line: oldest first, each new one joins at the bottom. Scroll with the mouse wheel.
        start = max(0, min(getattr(self, "learn_scroll", 0), max(0, len(waiting) - 1)))
        if start:
            c.create_text(x2 - 24, top + 46, text=f"↑ {start} above", fill=MUTED, anchor="e", font=(FONT, 9))
        for n, item in enumerate(waiting[start:]):
            if y > H - 180:
                c.create_text(x0 + 20, y, text=f"↓ {len(waiting) - start - n} more in line (scroll)", fill=MUTED, anchor="w",
                              font=(FONT, 10))
                break
            head = item["title"] if item["kind"] == "skill" else f"[{item['skill']}]  {item['title']}"
            c.create_text(x0 + 20, y, text=f"{start + n + 1}. {_clip(head, int(width / 9.5))}", fill=TEXT,
                          anchor="w", font=(FONT, 11, "bold"))
            y += 22
            if item["kind"] == "skill":  # a finished skill: what it is, how it works, and if it makes her better
                for line in (self._wrap(item["improves"], width)[:2] + self._wrap(item["how"], width)[:3]):
                    c.create_text(x0 + 20, y, text=line, fill=MUTED, anchor="w", font=(FONT, 10))
                    y += 15
                y += 4
                bx = self._button(x0 + 18, y, "Approve", lambda i=item["id"]: self._decide(i, True), w=100, filled=True)
                self._button(bx + 8, y, "Reject", lambda i=item["id"]: self._decide(i, False), w=90)
                y += 46
                continue
            for label, body in (("What it improves", item["improves"]), ("How it works", item["how"])):
                c.create_text(x0 + 20, y, text=label.upper(), fill=AMBER, anchor="w", font=(FONT, 8, "bold"))
                y += 15
                for line in self._wrap(body, width)[:3]:
                    c.create_text(x0 + 20, y, text=line, fill=MUTED, anchor="w", font=(FONT, 10))
                    y += 15
                y += 4
            c.create_text(x0 + 20, y, text="THE CODE IT ADDS (silva/memory/learned_commands.py)", fill=AMBER, anchor="w", font=(FONT, 8, "bold"))
            y += 14
            _round_rect(c, x0 + 18, y, x2 - 20, y + 26, r=6, fill="#06101c", outline=EDGE)
            c.create_text(x0 + 28, y + 13, text=_clip(item["code"], int(width / 7.2)), fill=GOOD, anchor="w", font=("Consolas", 10))
            y += 34
            bx = self._button(x0 + 18, y, "Approve", lambda i=item["id"]: self._decide(i, True), w=100, filled=True)
            self._button(bx + 8, y, "Reject", lambda i=item["id"]: self._decide(i, False), w=90)
            y += 50
        self._group(mark, ((x0 + x2) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((x0 + x2) / 2, top - 14), ((x0 + x2) / 2, top)])
        mark = self._mark()
        x3 = W - 30
        from silva.memory import learned_list

        learned = learned_list.everything(learned_list.current_user())
        self.learned_x = x2 + 20  # the mouse wheel scrolls this list when the mouse is over it
        self._panel(x2 + 20, top, x3, H - 60, f"What I've learned ({len(learned)})", "✓", accent=GOOD)
        c.create_text(x2 + 38, top + 56, text="Scroll with the mouse wheel. Delete anything I got wrong.", fill=MUTED, anchor="w",
                      font=(FONT, 9))
        y = top + 82
        start = max(0, min(getattr(self, "learned_scroll", 0), max(0, len(learned) - 1)))
        self.learned_scroll = start
        if start:
            c.create_text(x3 - 18, top + 56, text=f"↑ {start} above", fill=MUTED, anchor="e", font=(FONT, 9))
        colors = {"code": CYAN, "hearing": AMBER, "phrase": GOOD, "thing": "#a98bff", "wording": BAD, "skill": CYAN, "circuit": AMBER,
                  "program": GOOD}
        labels = {"code": "LEARNED", "hearing": "HEARING", "phrase": "REPLY", "thing": "SEEING", "wording": "WORDING", "skill": "SKILL",
                  "circuit": "WIRING", "program": "PROGRAM"}
        sure = getattr(self, "learned_sure", "")
        for n, row in enumerate(learned[start:]):
            if y > H - 150:
                c.create_text(x2 + 38, y + 4, text=f"↓ {len(learned) - start - n} more (scroll down)", fill=MUTED, anchor="w", font=(FONT, 10))
                break
            c.create_text(x2 + 38, y, text=labels.get(row["kind"], "LEARNED") + (f"  ·  {learned_list.stamp(row['t'])}" if row["t"] else ""),
                          fill=colors.get(row["kind"], CYAN), anchor="w", font=(FONT, 8, "bold"))
            lines = self._wrap(row["title"], x3 - x2 - 150)[:3]
            for i, line in enumerate(lines):
                c.create_text(x2 + 38, y + 16 + i * 16, text=line, fill=TEXT, anchor="w", font=(FONT, 10))
            if row.get("detail"):
                c.create_text(x2 + 38, y + 16 + len(lines) * 16, text=_clip(row["detail"], int((x3 - x2 - 130) / 6.5)),
                              fill=MUTED, anchor="w", font=(FONT, 8))
            if sure == row["id"]:  # asked once: are you sure?
                yes = c.create_text(x3 - 18, y + 8, text="Yes, delete", fill=BAD, anchor="e", font=(FONT, 9, "bold underline"))
                no = c.create_text(x3 - 18, y + 28, text="Keep it", fill=MUTED, anchor="e", font=(FONT, 9, "underline"))
                c.tag_bind(yes, "<Button-1>", lambda _e, i=row["id"]: self._forget_learned(i))
                c.tag_bind(no, "<Button-1>", lambda _e: self._ask_forget(""))
                self._hover(yes, no)
            else:
                gone = c.create_text(x3 - 18, y + 8, text="Delete", fill=MUTED, anchor="e", font=(FONT, 9, "underline"))
                c.tag_bind(gone, "<Button-1>", lambda _e, i=row["id"]: self._ask_forget(i))
                self._hover(gone)
            y += 16 * (len(lines) + 1) + (14 if row.get("detail") else 0) + 12
            c.create_line(x2 + 38, y - 7, x3 - 18, y - 7, fill=EDGE)
        if not learned:
            c.create_text(x2 + 38, y, text="Nothing yet.", fill=MUTED, anchor="w", font=(FONT, 10))
        self._group(mark, ((x2 + x3) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((x2 + x3) / 2, top - 14), ((x2 + x3) / 2, top)])

    def _ask_forget(self, row_id: str) -> None:
        self.learned_sure = row_id
        self.schedule_redraw()

    def _forget_learned(self, row_id: str) -> None:
        from silva.memory import learned_list

        self.learned_sure = ""
        gone = learned_list.forget(row_id, learned_list.current_user())
        self.reply = f"Deleted: {gone}. I won't use it anymore." if gone else "That one was already gone."
        self.schedule_redraw()

    def _decide(self, item_id: str, yes: bool) -> None:
        from silva.memory import learning

        item = learning.approve(item_id) if yes else learning.reject(item_id)
        if item:
            self.reply = (f"Added to my learned code: {item['title']}. It starts working after you say \"update\"." if yes
                          else f"Okay, I won't learn that: {item['title']}.")
        self.schedule_redraw()

    # ------------------------------------------------------------ vision training (what you taught her to see)

    def _draw_vision(self) -> None:
        """Things you taught her to see, the moves she knows, and her latest looks."""
        from silva.config import CONFIG_DIR

        c, W, H = self.canvas, self.W, self.H
        train = CONFIG_DIR / "vision" / "training"
        c.create_text(W / 2, 34, text="Vision training", fill=TEXT, font=(FONT, 20, "bold"))
        c.create_text(W / 2, 62, text='Ask "what\'s behind me?" or "what am I doing?", then tell her what it is. She checks with you before keeping it.',
                      fill=MUTED, font=(FONT, 10))
        top, x1, x2, x3 = 96, W * 0.36, W * 0.66, W - 30
        # things
        things = {}
        for meta in sorted((train / "things").glob("*/*.json")) if (train / "things").exists() else []:
            try:
                name = json.loads(meta.read_text(encoding="utf-8")).get("name") or meta.parent.name
            except Exception:
                name = meta.parent.name
            things.setdefault(name, []).append(meta.with_suffix(".jpg"))
        mark = self._mark()
        self._panel(30, top, x1, H - 60, f"Things I can see ({len(things)})", "◉")
        x, y = 48, top + 60
        if not things:
            c.create_text(48, y, text="Nothing taught yet.", fill=MUTED, anchor="nw", font=(FONT, 10))
        for name, pics in sorted(things.items(), key=lambda kv: -len(kv[1])):
            if y > H - 140:
                break
            pic = self._thumb(pics[-1], 64, 64)
            if pic is not None:
                c.create_image(x, y, image=pic, anchor="nw")
            c.create_text(x + 76, y + 14, text=name, fill=TEXT, anchor="w", font=(FONT, 11, "bold"))
            c.create_text(x + 76, y + 36, text=f"{len(pics)} look{'s' if len(pics) != 1 else ''} to learn from", fill=MUTED,
                          anchor="w", font=(FONT, 9))
            y += 76
        self._group(mark, ((30 + x1) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((30 + x1) / 2, top - 14), ((30 + x1) / 2, top)])
        # moves
        moves = {}
        for path in (train / "motions").glob("*/*.json") if (train / "motions").exists() else []:
            try:
                name = json.loads(path.read_text(encoding="utf-8")).get("name") or path.parent.name
            except Exception:
                name = path.parent.name
            moves[name] = moves.get(name, 0) + 1
        clips = len(list((CONFIG_DIR / "vision" / "motion" / "clips").glob("*.json"))) if (CONFIG_DIR / "vision" / "motion" / "clips").exists() else 0
        mark = self._mark()
        self._panel(x1 + 20, top, x2, H - 60, f"Moves I know ({len(moves) + 7})", "✋", accent=GOOD)
        y = top + 60
        c.create_text(x1 + 38, y, text="TAUGHT BY YOU", fill=GOOD, anchor="w", font=(FONT, 8, "bold"))
        y += 18
        for name, count in sorted(moves.items()):
            c.create_text(x1 + 38, y, text=f"{name}  ·  {count} example{'s' if count != 1 else ''}", fill=TEXT, anchor="w", font=(FONT, 10))
            y += 20
        if not moves:
            c.create_text(x1 + 38, y, text='Do a move, ask "what am I doing?", then say "I\'m doing …"', fill=MUTED, anchor="w", font=(FONT, 9))
            y += 20
        y += 10
        c.create_text(x1 + 38, y, text="BUILT IN", fill=CYAN, anchor="w", font=(FONT, 8, "bold"))
        y += 18
        for name in ("waving (each hand)", "raising a hand", "both hands up", "clapping", "jumping", "squatting", "walking"):
            c.create_text(x1 + 38, y, text=name, fill=MUTED, anchor="w", font=(FONT, 10))
            y += 19
        y += 10
        c.create_text(x1 + 38, y, text=f"MOTION CAPTURE: {clips} recording{'s' if clips != 1 else ''} of you moving", fill=CYAN,
                      anchor="w", font=(FONT, 8, "bold"))
        self._group(mark, ((x1 + 20 + x2) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((x1 + 20 + x2) / 2, top - 14), ((x1 + 20 + x2) / 2, top)])
        # latest looks
        mark = self._mark()
        self._panel(x2 + 20, top, x3, H - 60, "Latest looks", "?", accent=AMBER)
        looks = sorted((train / "pending").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:6] if (train / "pending").exists() else []
        y = top + 60
        for path in looks:
            if y > H - 130:
                break
            try:
                look = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            pic = self._thumb(path.with_suffix(".jpg"), 56, 56)
            if pic is not None:
                c.create_image(x2 + 38, y, image=pic, anchor="nw")
            guess = (look.get("guesses") or [["?", 0]])[0]
            best = look.get("taught") or (guess[0] if guess[1] >= 0.3 else f"not sure ({guess[0]}?)")
            c.create_text(x2 + 104, y + 12, text=_clip(look.get("where", ""), 30), fill=MUTED, anchor="w", font=(FONT, 9))
            c.create_text(x2 + 104, y + 32, text=_clip(str(best), 28), fill=TEXT, anchor="w", font=(FONT, 10, "bold"))
            y += 68
        if not looks:
            c.create_text(x2 + 38, y, text="No looks yet.", fill=MUTED, anchor="nw", font=(FONT, 10))
        self._group(mark, ((x2 + 20 + x3) / 2, top), path=[(W / 2, 74), (W / 2, top - 14), ((x2 + 20 + x3) / 2, top - 14), ((x2 + 20 + x3) / 2, top)])

    def _decide_program(self, task_id: str, yes: bool) -> None:
        from silva.memory import tasks

        task = tasks.get(task_id)
        if not task or task.get("status") != "review":
            return
        if yes:
            main = tasks.keep(task)
            self.reply = (f"Kept: {main.parent.name} is a real program now (my_programs). Double-click \"Open {tasks._title(main.parent.name)}\", "
                          f"or say open {main.parent.name.replace('_', ' ')} program.")
        else:
            tasks.drop(task)
            self.reply = "Dropped it."
        self.schedule_redraw()

    def _decide_fix(self, fix_id: str, yes: bool) -> None:
        from silva.memory import self_heal

        if yes:
            self.reply = "Putting the fix in (backup first), then updating myself…"
            self._type(f"apply the fix {fix_id}")  # Silva does it, so the live update runs in her, not in this window
        else:
            self_heal.reject(fix_id)
            self.reply = "Okay, I left my code as it is."
        self.schedule_redraw()

    def _forget(self, item_id: str) -> None:
        from silva.memory import learning

        item = learning.forget(item_id)
        if item:
            self.reply = f"Taken out of my learned code: {item['title']}. That takes effect after \"update\"."
        self.schedule_redraw()

    # ------------------------------------------------------------ review (engineering check)

    def _draw_review(self) -> None:
        """Structure, mechanics, printing and electrical findings with numbers, fixes, and the wiring plan."""
        if self._no_project():
            return
        from silva.knowledge import review

        c, W, H = self.canvas, self.W, self.H
        result = review.review(self.project)
        findings = result["findings"]
        wiring = result["wiring"]
        top = 120
        split = W * 0.55 if wiring["steps"] else W - 40
        mark = self._mark()
        self._panel(40, top, split - 10, H - 60, "Engineering check", "⚙")
        bad = sum(1 for f in findings if f["level"] == "fix")
        warn = sum(1 for f in findings if f["level"] == "warn")
        bx = self._button(split - 10 - 250, top + 8, "Check again", lambda: self._type("check the design"), w=110)
        if any(f.get("fix") and f["level"] != "good" for f in findings):
            self._button(bx + 10, top + 8, "Fix the problems", self._fix_all, w=130, filled=True)
        c.create_text(58, top + 62, text=(f"{bad} to fix · {warn} to watch · loads: {result['load_note']}" if findings else
                                          'Nothing to check yet. Say "design it" first.'), fill=MUTED, anchor="w", font=(FONT, 10))
        colors = {"fix": BAD, "warn": AMBER, "good": GOOD}
        marks = {"fix": "✕", "warn": "!", "good": "✓"}
        order = {"fix": 0, "warn": 1, "good": 2}
        y = top + 90
        width = split - 140
        for f in sorted(findings, key=lambda f: (order[f["level"]], f["area"])):
            lines = self._wrap(f["detail"], width)[:3]
            if y + 22 + 16 * len(lines) > H - 70:
                c.create_text(58, y, text="…more (fix these first)", fill=MUTED, anchor="w", font=(FONT, 10))
                break
            c.create_text(58, y, text=marks[f["level"]], fill=colors[f["level"]], anchor="w", font=(FONT, 12, "bold"))
            c.create_text(80, y, text=f"{f['area'].upper()}  ·  {f['title']}", fill=TEXT, anchor="w", font=(FONT, 11, "bold"))
            for i, line in enumerate(lines):
                c.create_text(80, y + 19 + i * 16, text=line, fill=MUTED, anchor="w", font=(FONT, 10))
            if f.get("fix") and f["level"] != "good":
                self._button(split - 90, y - 10, "Fix", lambda fx=f["fix"]: self._fix_one(fx), w=60)
            y += 30 + 16 * len(lines)
        self._group(mark, (200, top))
        if wiring["steps"]:
            mark = self._mark()
            x0, x1 = split + 10, W - 40
            self._panel(x0, top, x1, H - 60, "Wiring plan", "⚡", accent=AMBER)
            if wiring.get("code"):
                self._button(x1 - 130, top + 8, "Copy the code", lambda: self._copy(wiring["code"]), w=115)
            y = top + 62
            width = x1 - x0 - 40
            sections = [("YOU'LL NEED", ["• " + p for p in wiring["parts"]]), ("CONNECT", wiring["steps"]),
                        ("CHECKS", [("✓ " if ok else "✕ ") + t for ok, t in wiring["checks"]]), ("FIRST POWER-ON", ["• " + t for t in wiring["test"]])]
            for title, rows in sections:
                if y > H - 100:
                    break
                c.create_text(x0 + 18, y, text=title, fill=AMBER, anchor="w", font=(FONT, 9, "bold"))
                y += 20
                for row in rows:
                    for i, line in enumerate(self._wrap(row, width)[:3]):
                        if y > H - 80:
                            break
                        bad_row = row.startswith("✕")
                        c.create_text(x0 + 18 + (0 if i == 0 else 14), y, text=line, fill=BAD if bad_row else TEXT, anchor="w", font=(FONT, 10))
                        y += 16
                    y += 3
                y += 8
            self._group(mark, ((x0 + x1) / 2, top))

    def _copy(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.reply = "Copied the example code. Paste it into the Arduino app."
        self.schedule_redraw(header_only=True)

    def _fix_one(self, fix: dict) -> None:
        self._apply_fixes([fix])

    def _fix_all(self) -> None:
        from silva.knowledge import review

        self._apply_fixes([f["fix"] for f in review.review(self.project)["findings"] if f.get("fix") and f["level"] != "good"])

    def _apply_fixes(self, fixes: list[dict]) -> None:
        from silva.knowledge import review
        from silva.memory import engineering

        said = {}

        def edit(d):
            parts = [cad.clean_part(p, i) for i, p in enumerate(d.get("parts") or [])]
            done = [w for w in (review.apply_fix(parts, f) for f in fixes) if w]
            if done:
                store.keep_version(d)
                d["parts"] = parts
                d["version"] = int(d.get("version", 0)) + 1
                for what in done:
                    store.note(d, f"Version {d['version']}: {what}")
            said["done"] = done

        self.change(edit)
        for what in said.get("done") or []:
            try:
                engineering.log_fix(self.project["name"], what)
            except Exception:
                pass
        self.reply = ("Fixed: " + "; ".join(said["done"][:3]) + ". Undo is on the Design page.") if said.get("done") else "Nothing changed."
        self.schedule_redraw()

    def _open(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # noqa: S606 - the user's own project file
            else:
                webbrowser.open(path.as_uri())
        except OSError as exc:
            self.note = f"Couldn't open {path.name}: {exc}"
            self.schedule_redraw()

    def _add_file(self) -> None:
        chosen = filedialog.askopenfilenames(parent=self.root, title="Add files to the project")
        for name in chosen or ():
            store.add_file(self.project["slug"], name)
        if chosen:
            self.change(lambda d: store.note(d, f"Added {len(chosen)} file(s)"))

    def _export(self) -> None:
        parts = [cad.clean_part(p, i) for i, p in enumerate(self.project.get("parts") or [])]
        if not parts:
            self.note = "No parts to export yet."
            self.schedule_redraw()
            return
        out = cad.export_parts(parts, store.folder(self.project["slug"]) / "exports")
        self.reply = f"Saved {len(out)} STL file(s) in the project's exports folder, ready for a slicer."
        self.change(lambda d: store.note(d, f"Exported {len(out)} STL files"))

    # ------------------------------------------------------------ ideas

    def _draw_ideas(self) -> None:
        if self._no_project():
            return
        c, W, H = self.canvas, self.W, self.H
        x0, x1, top = 40, max(360, W * 0.36), 120
        mark = self._mark()
        self._panel(x0, top, x1, H - 60, "Ideas", "✦", accent="#a98bff")
        y = top + 66
        for index, idea in enumerate(self.project.get("ideas") or []):
            if y > H - 130:
                break
            lines = self._wrap(idea, x1 - x0 - 80)[:2]
            c.create_text(x0 + 22, y, text="•", fill="#a98bff", anchor="w", font=(FONT, 12, "bold"))
            for li, line in enumerate(lines):
                c.create_text(x0 + 38, y + li * 18, text=line, fill=TEXT, anchor="w", font=(FONT, 11))
            gone = c.create_text(x1 - 24, y, text="✕", fill=MUTED, font=(FONT, 11))
            c.tag_bind(gone, "<Button-1>", lambda _e, i=index: self.change(lambda d: d["ideas"].pop(i)))
            self._hover(gone)
            y += 18 * len(lines) + 14
        add = c.create_text(x0 + 22, min(y + 6, H - 92), text="+  Add an idea", fill="#a98bff", anchor="w", font=(FONT, 11, "bold"))
        c.tag_bind(add, "<Button-1>", lambda _e, yy=min(y + 6, H - 92): self._edit_text(
            x0 + 48, yy, x1 - x0 - 70, "", lambda t: t and self.change(lambda d: d["ideas"].append(t))))
        self._hover(add)
        self._group(mark, ((x0 + x1) / 2, top))
        mark = self._mark()
        # reference pictures
        rx0 = x1 + 40
        c.create_text(rx0, top + 10, text="INSPIRATION", fill=TEXT, anchor="w", font=(FONT, 22, "bold"))
        self._button(rx0 + 230, top - 4, "Find pictures", lambda: self._type("find pictures for this project"))
        refs = self._refs()
        if not refs:
            c.create_text(rx0, top + 70, text='No reference pictures yet. Press "Find pictures" or say "find pictures for this project".',
                          fill=MUTED, anchor="w", font=(FONT, 11))
            return
        cell_w, cell_h = 250, 210
        per_row = max(1, int((W - 40 - rx0) / (cell_w + 16)))
        for i, (path, ref) in enumerate(refs[: per_row * max(1, int((H - top - 120) / (cell_h + 10)))]):
            gx = rx0 + (i % per_row) * (cell_w + 16)
            gy = top + 50 + (i // per_row) * (cell_h + 10)
            _round_rect(c, gx, gy, gx + cell_w, gy + cell_h, r=12, fill=PANEL, outline=EDGE)
            img = self._thumb(path, cell_w - 20, cell_h - 64)
            if img is not None:
                pic = c.create_image(gx + cell_w / 2, gy + 10, image=img, anchor="n")
                if ref.get("source"):
                    c.tag_bind(pic, "<Button-1>", lambda _e, u=ref["source"]: webbrowser.open(u))
                    self._hover(pic)
            c.create_text(gx + 12, gy + cell_h - 40, text=_clip(ref.get("title", ""), 32), fill=TEXT, anchor="w", font=(FONT, 10, "bold"))
            c.create_text(gx + 12, gy + cell_h - 20, text=_clip(ref.get("credit") or "Wikimedia Commons", 38), fill=MUTED, anchor="w", font=(FONT, 9))

    # ------------------------------------------------------------ design

        self._group(mark, (rx0 + 100, top - 8))

    def _parts(self) -> list[dict]:
        key = id(self.project), (self.project or {}).get("version"), (self.project or {}).get("updated")
        if getattr(self, "_parts_key", None) != key:
            self._parts_key = key
            self._parts_list = [cad.clean_part(p, i) for i, p in enumerate((self.project or {}).get("parts") or [])]
        return self._parts_list

    def _draw_design(self) -> None:
        if self._no_project():
            return
        c, W, H = self.canvas, self.W, self.H
        parts = self._parts()
        top = 112
        mark = self._mark()
        c.create_text(30, top + 4, text="DESIGN STUDIO", fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
        c.create_text(30, top + 28, text="From idea to assembly", fill=TEXT, anchor="w", font=(FONT, 15, "bold"))
        # components (left)
        lx0, lx1, ly0 = 24, 310, top + 60
        self._panel(lx0, ly0, lx1, H - 40, "Components")
        c.create_text(lx1 - 20, ly0 + 22, text=str(len(parts)), fill=CYAN, anchor="e", font=(FONT, 11, "bold"))
        if parts and self.sel_part not in {p["id"] for p in parts}:
            self.sel_part = parts[0]["id"]
        y = ly0 + 66
        list_bottom = H - 405
        for index, part in enumerate(parts):
            if y > list_bottom:
                c.create_text(lx0 + 20, y, text=f"+{len(parts) - index} more", fill=MUTED, anchor="w", font=(FONT, 10))
                break
            chosen = part["id"] == self.sel_part
            row = _round_rect(c, lx0 + 10, y - 15, lx1 - 10, y + 15, r=6, fill=PANEL_HI if chosen else PANEL,
                              outline=CYAN if chosen else "")
            label = c.create_text(lx0 + 22, y, text=f"{index + 1:02d}   {_clip(part['name'], 22)}", fill=TEXT, anchor="w",
                                  font=(FONT, 11, "bold" if chosen else "normal"))
            c.create_text(lx1 - 22, y, text=part["kind"].upper(), fill=CYAN_DIM if part["kind"] == "print" else AMBER, anchor="e",
                          font=(FONT, 8, "bold"))
            for item in (row, label):
                c.tag_bind(item, "<Button-1>", lambda _e, pid=part["id"]: self._select(pid))
                c.tag_bind(item, "<Double-Button-1>", lambda _e, pid=part["id"]: self._isolate(pid))
            self._hover(row, label)
            y += 34
        sel = next((p for p in parts if p["id"] == self.sel_part), None)
        if sel:
            sy = H - 362
            c.create_line(lx0 + 14, sy - 10, lx1 - 14, sy - 10, fill=EDGE)
            c.create_text(lx0 + 20, sy + 6, text="SELECTED COMPONENT", fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
            c.create_text(lx0 + 20, sy + 30, text=_clip(sel["name"], 26), fill=TEXT, anchor="w", font=(FONT, 14, "bold"))
            info = [f"{cad.size_text(sel)} · {sel['qty']} needed"]
            if sel["kind"] == "print":
                info[0] += f" · ~{cad.filament_grams(sel):.0f} g"
            info += self._wrap(sel.get("desc") or "", lx1 - lx0 - 40)[:4]
            for i, line in enumerate(info[:3]):
                c.create_text(lx0 + 20, sy + 56 + i * 18, text=line, fill=MUTED if i else CYAN, anchor="w", font=(FONT, 10))
            self._part_editor(sel, lx0 + 16, H - 214, lx1 - lx0 - 32)
        self._group(mark, ((lx0 + lx1) / 2, ly0))
        mark = self._mark()
        # checks and activity (right)
        rx0, rx1 = W - 320, W - 24
        self._panel(rx0, top, rx1, H - 40, f"Checks · version {self.project.get('version', 0)}")
        rows = cad.fit_checks(parts)
        y = top + 66
        room = max(2, int((H - top - 330) / 40))
        for n, (ok, text) in enumerate(rows):
            if n >= room and len(rows) > room + 1:
                c.create_text(rx0 + 40, y, text=f"+{len(rows) - n} more", fill=MUTED, anchor="w", font=(FONT, 10))
                y += 22
                break
            c.create_text(rx0 + 20, y, text="✓" if ok else "✕", fill=GOOD if ok else BAD, anchor="w", font=(FONT, 11, "bold"))
            lines = self._wrap(text, rx1 - rx0 - 70)[:2]
            for i, line in enumerate(lines):
                c.create_text(rx0 + 40, y + i * 17, text=line, fill=TEXT, anchor="w", font=(FONT, 10))
            y += 22 + 17 * (len(lines) - 1)
        y += 6
        bx = self._button(rx0 + 18, y, "Export for printing", self._export, filled=True, w=150)
        self._button(bx + 8, y, "Regenerate", lambda: self._type("redesign this project"), w=110)
        y += 52
        c.create_text(rx0 + 20, y, text="DESIGN ACTIVITY", fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
        y += 22
        for entry in reversed((self.project.get("activity") or [])[-12:]):
            if y > H - 70:
                break
            stamp = time.strftime("%H:%M", time.localtime(entry.get("t", 0)))
            c.create_text(rx0 + 20, y, text=stamp, fill=CYAN_DIM, anchor="w", font=(FONT, 9))
            lines = self._wrap(entry.get("text", ""), rx1 - rx0 - 90)[:2]
            for i, line in enumerate(lines):
                c.create_text(rx0 + 64, y + i * 16, text=line, fill=TEXT, anchor="w", font=(FONT, 10))
            y += 20 + 16 * (len(lines) - 1)
        self._group(mark, ((rx0 + rx1) / 2, top))
        mark = self._mark()
        # 3D view (middle)
        self.model_box = (lx1 + 18, top + 4, rx0 - 18, H - 140)
        mx0, my0, mx1, my1 = self.model_box
        _round_rect(c, mx0, my0, mx1, my1, r=16, fill="#06101c", outline=EDGE, tags="modelbg")
        big = 5000  # a frame around the 3D box: anything zoomed past its edge is hidden
        for x0, y0, x1, y1 in ((-big, -big, big, my0), (-big, my1, big, big), (-big, my0, mx0, my1), (mx1, my0, big, my1)):
            c.create_rectangle(x0, y0, x1, y1, fill=BG, outline="", tags="modelmask")
        c.create_text(mx0 + 18, my0 + 18, text=_clip(self.project["name"].upper(), 40), fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
        status = "Geometry checks passed. Review the design before printing." if cad.checks_passed(rows) else "Some checks need a look (see the right)."
        c.create_text(mx0 + 18, my1 - 16, text=status if parts else "", fill=GOOD if cad.checks_passed(rows) else AMBER, anchor="w",
                      font=(FONT, 10))
        self._draw_model()
        # toolbar + revise box
        ty = my1 + 10
        tools = (("Fit view", self._fit), ("Front", lambda: self._look(0.0, 0.12)), ("Side", lambda: self._look(math.pi / 2, 0.12)),
                 ("Top", lambda: self._look(0.0, 1.45)),
                 ("Assemble" if self.explode_goal > 0.5 else "Explode", lambda: self._set_explode(0.0 if self.explode_goal > 0.5 else 1.0)),
                 ("Stop turning" if self.orbit else "Turn", self._toggle_orbit), ("Show all", lambda: self._isolate("")),
                 ("Undo", self._undo), ("X-ray" if not self.xray else "Solid", self._toggle_xray),
                 ("▶ Test it", lambda: self.start_sim("test")), ("Build it", lambda: self.start_sim("build")))
        width = min(96, (mx1 - mx0 - (len(tools) - 1) * 6) / len(tools))
        x = (mx0 + mx1) / 2 - (width * len(tools) + 6 * (len(tools) - 1)) / 2
        for text, command in tools:
            x = self._button(x, ty, text, command, w=width) + 6
        c.create_text(mx0 + 18, my0 + 36, text="Drag to turn · Shift+drag to move · wheel to zoom at the mouse · right-click a part to paint it",
                      fill=CYAN_DIM, anchor="w", font=(FONT, 9))
        self._inside_controls(mx1 - 150, my0 + 60)
        box = tk.Entry(self.canvas, bg=PANEL, fg=TEXT, insertbackground=CYAN, relief="flat", font=(FONT, 11),
                       highlightthickness=1, highlightbackground=EDGE, highlightcolor=CYAN)
        self.widgets.append(box)
        self.design_box = box
        c.create_window(mx0, ty + 40, window=box, anchor="nw", width=mx1 - mx0 - 140, height=32)
        self._hint(box, "Make the base wider, increase the clearance…")
        box.bind("<Return>", lambda _e: self._revise())
        self._button(mx1 - 130, ty + 41, "Revise design ↗", self._revise, w=130, filled=True)
        c.bind("<ButtonPress-1>", self._press, add="")
        c.bind("<B1-Motion>", self._dragging, add="")
        c.bind("<ButtonRelease-1>", lambda _e: setattr(self, "drag", None), add="")

        self._group(mark, ((mx0 + mx1) / 2, my0), first=True)  # the 3D view comes first

    def _revise(self) -> None:
        if self.design_box is None:
            return
        text = self._value(self.design_box)
        if text:
            self.design_box.delete(0, "end")
            self._type(f"revise the design: {text}")

    def _select(self, pid: str) -> None:
        self.sel_part = pid
        self.schedule_redraw()

    def _isolate(self, pid: str) -> None:
        self.only_part = pid
        if pid:
            self.sel_part = pid
        self.cam["fit"] = True
        self.schedule_redraw()

    def _fit(self) -> None:
        self.cam.update(yaw=0.75, pitch=0.5, dist=1.0, fit=True, pan_x=0.0, pan_y=0.0)
        self._draw_model()

    def _set_explode(self, goal: float) -> None:
        self.explode_goal = goal
        self._animate()

    def _toggle_xray(self) -> None:
        self.xray = not self.xray
        self.schedule_redraw()

    def _inside_controls(self, x: float, y: float) -> None:
        """Two sliders to see inside: peel the front away, and cut from the top down."""
        c = self.canvas
        for label, attr, invert in (("See inside (peel front)", "peel", False), ("Cut from the top", "cut", True)):
            c.create_text(x, y, text=label, fill=MUTED, anchor="w", font=(FONT, 8))
            scale = tk.Scale(self.canvas, from_=0, to=100, orient="horizontal", showvalue=False, length=130, width=10,
                             bg=PANEL, troughcolor=PANEL_HI, highlightthickness=0, bd=0, sliderrelief="flat", activebackground=CYAN,
                             command=lambda v, a=attr, inv=invert: self._set_inside(a, float(v) / 100.0, inv))
            scale.set(int(((1 - getattr(self, attr)) if invert else getattr(self, attr)) * 100))
            self.widgets.append(scale)
            c.create_window(x, y + 10, window=scale, anchor="nw")
            y += 40

    def _set_inside(self, attr: str, value: float, invert: bool) -> None:
        setattr(self, attr, (1 - value) if invert else value)
        self._draw_model()

    def _paint_menu(self, event, pid: str) -> None:
        """Right-click a part: pick a colour (or your own), or back to the normal colour."""
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=TEXT, activebackground=EDGE, activeforeground=TEXT, font=(FONT, 10))
        for name in ("red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "white", "silver", "black", "wood"):
            menu.add_command(label=f"■  {name.title()}", foreground=cad.COLOURS[name],
                             command=lambda n=name: self._paint(pid, cad.COLOURS[n]))
        menu.add_separator()
        menu.add_command(label="Pick any colour…", command=lambda: self._paint_custom(pid))
        menu.add_command(label="Normal colour", command=lambda: self._paint(pid, ""))
        menu.add_command(label="Paint everything this colour…", command=lambda: self._paint_custom("*"))
        self._select(pid) if pid != "*" else None
        menu.tk_popup(event.x_root, event.y_root)

    def _paint_custom(self, pid: str) -> None:
        from tkinter import colorchooser

        chosen = colorchooser.askcolor(parent=self.root, title="Paint colour")
        if chosen and chosen[1]:
            self._paint(pid, chosen[1].lower())

    def _paint(self, pid: str, colour: str) -> None:
        def edit(d):
            for part in d.get("parts") or []:
                if pid == "*" or part.get("id") == pid:
                    part["color"] = colour
        self.change(edit)

    def _toggle_orbit(self) -> None:
        self.auto_orbit = self.orbit = not self.orbit
        self._animate()
        self.schedule_redraw()

    def _stop_turning(self) -> None:
        if self.orbit:
            self.orbit = self.auto_orbit = False
            self.schedule_redraw()  # the button now says "Turn"

    def _look(self, yaw: float, pitch: float) -> None:
        self._stop_turning()
        self.cam.update(yaw=yaw, pitch=pitch)
        self._draw_model()

    def _in_model(self, event) -> bool:
        box = getattr(self, "model_box", None)
        return self.view == "design" and box is not None and box[0] < event.x < box[2] and box[1] < event.y < box[3]

    def _press(self, event) -> None:
        self.drag = (event.x, event.y, self.cam["yaw"], self.cam["pitch"]) if self._in_model(event) else None

    def _dragging(self, event) -> None:
        if not self.drag:
            return
        x, y, yaw, pitch = self.drag
        if abs(event.x - x) + abs(event.y - y) > 4:
            self._stop_turning()  # you're steering now; press "Turn" to let it spin again
        self.cam["yaw"] = yaw - (event.x - x) * 0.01
        self.cam["pitch"] = max(-1.45, min(1.5, pitch + (event.y - y) * 0.01))  # below the floor too
        self._draw_model()

    def _pan_start(self, event) -> None:
        self.pan_from = (event.x, event.y, self.cam["pan_x"], self.cam["pan_y"]) if self._in_model(event) else None

    def _panning(self, event) -> None:
        start = getattr(self, "pan_from", None)
        if not start:
            return
        x, y, px, py = start
        self.cam["pan_x"], self.cam["pan_y"] = px + event.x - x, py + event.y - y
        self._draw_model()

    def _key(self, event) -> None:
        if self.view != "design" or isinstance(self.root.focus_get(), tk.Entry):
            return
        keys = {"Left": ("yaw", 0.12), "Right": ("yaw", -0.12), "Up": ("pitch", 0.08), "Down": ("pitch", -0.08)}
        if event.keysym in keys:
            name, step = keys[event.keysym]
            self._stop_turning()
            self.cam[name] = max(-1.45, min(1.5, self.cam[name] + step)) if name == "pitch" else self.cam[name] + step
        elif event.keysym in ("plus", "equal", "KP_Add"):
            self.cam["dist"] = max(0.06, self.cam["dist"] * 0.9)
        elif event.keysym in ("minus", "KP_Subtract"):
            self.cam["dist"] = min(5.0, self.cam["dist"] * 1.1)
        elif event.keysym == "Home":
            self._fit()
            return
        else:
            return
        self._draw_model()

    def _undo(self) -> None:
        if not self.project:
            return
        result = {}
        self.change(lambda d: result.__setitem__("ok", store.undo(d)))
        self.reply = "Design put back the way it was." if result.get("ok") else "There's no earlier design to go back to."
        self.schedule_redraw()

    def _part_editor(self, part: dict, x: float, y: float, width: float) -> None:
        """Change the selected part yourself: size and position in mm, then Apply."""
        c = self.canvas
        size = cad.part_size(part)
        place = cad.part_place(part)
        c.create_text(x + 4, y, text="CHANGE IT YOURSELF (mm)", fill=MUTED, anchor="w", font=(FONT, 9, "bold"))
        cell = (width - 8) / 3
        boxes = {}
        rows = ((("Width", size[0]), ("Depth", size[2]), ("Height", size[1])),
                (("Left/right", place[0]), ("Front/back", place[2]), ("Up", place[1])))
        for r, row in enumerate(rows):
            for i, (label, value) in enumerate(row):
                bx, by = x + i * (cell + 4), y + 22 + r * 50
                c.create_text(bx + 2, by, text=label, fill=MUTED, anchor="w", font=(FONT, 8))
                entry = tk.Entry(self.canvas, bg=PANEL_HI, fg=TEXT, insertbackground=CYAN, relief="flat", font=(FONT, 10),
                                 highlightthickness=1, highlightbackground=EDGE, highlightcolor=CYAN, justify="center")
                entry.insert(0, f"{value:.1f}".rstrip("0").rstrip("."))
                entry.bind("<Return>", lambda _e: self._apply_part(boxes))
                self.widgets.append(entry)
                c.create_window(bx, by + 10, window=entry, anchor="nw", width=cell, height=24)
                boxes[label] = entry
        self._button(x, y + 124, "Apply", lambda: self._apply_part(boxes), w=(width - 8) / 3, filled=True)
        third = (width - 8) / 3
        self._button(x + third + 4, y + 124, "Print/buy", lambda: self._toggle_kind(part["id"]), w=third)
        self._button(x + 2 * third + 8, y + 124, "Paint", lambda: self._paint_custom(part["id"]), w=third)

    def _apply_part(self, boxes: dict) -> None:
        def number(label):
            try:
                return float(boxes[label].get().replace(",", "."))
            except (ValueError, tk.TclError):
                return None

        size = (number("Width"), number("Height"), number("Depth"))
        place = (number("Left/right"), number("Up"), number("Front/back"))
        pid = self.sel_part
        said = {}

        def edit(d):
            parts = [cad.clean_part(p, i) for i, p in enumerate(d.get("parts") or [])]
            part = next((p for p in parts if p["id"] == pid), None)
            if part is None:
                return
            before = [dict(p) for p in d.get("parts") or []]
            done = cad.set_part(part, size=size, place=place)
            if done:
                d["parts"] = before
                store.keep_version(d)
                d["parts"] = parts
                d["version"] = int(d.get("version", 0)) + 1
                store.note(d, f"You changed {part['name']}: " + ", ".join(done))
            said["text"] = f"{part['name']}: " + ", ".join(done) if done else "Nothing changed."

        self.change(edit)
        self.reply = said.get("text", "")
        self.schedule_redraw()

    def _toggle_kind(self, pid: str) -> None:
        def edit(d):
            for part in d.get("parts") or []:
                if part.get("id") == pid:
                    part["kind"] = "buy" if part.get("kind", "print") == "print" else "print"
        self.change(edit)

    def _draw_model(self) -> None:
        """Flat-shaded parts on a grid. Plain polygons on the canvas, no graphics card."""
        c = self.canvas
        c.delete("model")
        box = getattr(self, "model_box", None)
        if self.view != "design" or box is None or not self.project:
            return
        parts = self._parts()
        shown = [p for p in parts if not self.only_part or p["id"] == self.only_part]
        started = time.perf_counter()
        mx0, my0, mx1, my1 = box
        cx, cy = (mx0 + mx1) / 2 + self.cam["pan_x"], (my0 + my1) / 2 + 10 + self.cam["pan_y"]
        low, high = cad.design_bounds(shown)
        sim = self.sim
        pose = None
        if sim:
            from silva.projects import simulate

            pose = simulate.pose(sim, min(1.0, (time.time() - self.sim_t0) / sim["duration"]))
            extra = list(sim.get("path") or [])
            if sim.get("kind") == "drive":
                extra = [(high[0] + sim["travel"], low[1], low[2])]
            if extra:  # keep the flight / drive in view
                low = tuple(min([low[k]] + [p[k] for p in extra]) for k in range(3))
                high = tuple(max([high[k]] + [p[k] for p in extra]) for k in range(3))
        offsets = cad.explode_offsets(shown, self.explode)
        if offsets:
            span = max(high[k] - low[k] for k in range(3))
            low = (low[0] - span * 0.45, low[1], low[2] - span * 0.45)
            high = (high[0] + span * 0.45, high[1] + span * 0.6, high[2] + span * 0.45)
        target = ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2)
        radius = max(10.0, math.dist(low, high) / 2)
        fov = math.radians(38)
        dist = radius / math.sin(fov / 2) * 1.05 * self.cam["dist"]
        yaw, pitch = self.cam["yaw"], self.cam["pitch"]
        eye = (target[0] + dist * math.cos(pitch) * math.sin(yaw), target[1] + dist * math.sin(pitch),
               target[2] + dist * math.cos(pitch) * math.cos(yaw))
        fwd = [target[k] - eye[k] for k in range(3)]
        n = math.sqrt(sum(v * v for v in fwd))
        fwd = [v / n for v in fwd]
        right = [fwd[1] * 0 - fwd[2] * 1, fwd[2] * 0 - fwd[0] * 0, fwd[0] * 1 - fwd[1] * 0]
        n = math.sqrt(sum(v * v for v in right)) or 1.0
        right = [v / n for v in right]
        up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0]]
        focal = min(mx1 - mx0, my1 - my0) / 2 / math.tan(fov / 2)

        def project(p):
            rel = (p[0] - eye[0], p[1] - eye[1], p[2] - eye[2])
            z = rel[0] * fwd[0] + rel[1] * fwd[1] + rel[2] * fwd[2]
            if z < 0.5:
                return None
            x = rel[0] * right[0] + rel[1] * right[1] + rel[2] * right[2]
            y = rel[0] * up[0] + rel[1] * up[1] + rel[2] * up[2]
            return cx + x / z * focal, cy - y / z * focal, z

        # floor grid (printer-bed sized, 20 mm squares)
        floor = low[1]
        size = max(cad.DEFAULT_BED[0], (high[0] - low[0]) * 1.3, (high[2] - low[2]) * 1.3) / 2
        step = 20.0 if size < 300 else 50.0
        k = -size
        while k <= size + 0.1:
            for a, b in (((target[0] + k, floor, target[2] - size), (target[0] + k, floor, target[2] + size)),
                         ((target[0] - size, floor, target[2] + k), (target[0] + size, floor, target[2] + k))):
                pa, pb = project(a), project(b)
                seg = _clip_line(pa, pb, (mx0 + 2, my0 + 2, mx1 - 2, my1 - 2)) if pa and pb else None
                if seg:
                    c.create_line(*seg, fill="#0f2c3e", tags="model")
            k += step
        ring = [project((target[0] + size * 0.8 * math.cos(t / 24 * 2 * math.pi), floor, target[2] + size * 0.8 * math.sin(t / 24 * 2 * math.pi)))
                for t in range(25)]
        if all(ring) and all(mx0 < p[0] < mx1 and my0 < p[1] < my1 for p in ring):
            c.create_line(*[v for p in ring for v in p[:2]], fill="#16465e", tags="model", smooth=True)
        light = (0.35, 0.85, 0.4)
        lnorm = math.sqrt(sum(v * v for v in light))
        light = tuple(v / lnorm for v in light)
        faces = []
        cut_y = low[1] + (high[1] - low[1]) * self.cut + 0.01 if self.cut < 0.999 else None
        sim_colours = {"red": (255, 95, 95), "amber": (255, 184, 77), "green": (62, 230, 160)}
        for part in shown:
            if pose and part["id"] in pose["hidden"]:
                continue
            move = (pose["transform"].get(part["id"]) or pose["transform"].get("*")) if pose else None
            off = offsets.get(part["id"], (0.0, 0.0, 0.0))
            selected = part["id"] == self.sel_part and not pose
            paint = part.get("color") or ""
            if paint:
                base = tuple(int(paint[i:i + 2], 16) for i in (1, 3, 5))
            else:
                base = (232, 106, 78) if part["kind"] == "buy" else (226, 228, 238)  # warm for bought, porcelain for printed

            if pose and part["id"] in pose["colours"]:
                base = sim_colours.get(pose["colours"][part["id"]], base)
            for shape in part["shapes"]:
                shape_faces = cad.shape_faces(shape, off)
                if move:
                    shape_faces = [[move(p) for p in face] for face in shape_faces]
                curved = shape["type"] not in ("box", "wedge")
                for face in shape_faces:
                    if cut_y is not None and min(p[1] for p in face) > cut_y:
                        continue  # above the cut line
                    a, b, cc = face[0], face[1], face[2]
                    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                    v = (cc[0] - a[0], cc[1] - a[1], cc[2] - a[2])
                    nrm = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
                    facing = sum(nrm[i] * (eye[i] - a[i]) for i in range(3))
                    if facing <= 0 and not self.xray:
                        continue  # facing away (in X-ray the back faces show too)
                    pts = [project(p) for p in face]
                    if not all(pts):
                        continue
                    length = math.sqrt(sum(x * x for x in nrm)) or 1.0
                    n = [x / length for x in nrm]
                    diffuse = max(0.0, sum(n[i] * light[i] for i in range(3)))
                    # warm light on the lit side, cool blue in the shade (like a render), plus a soft rim
                    view = [eye[i] - a[i] for i in range(3)]
                    vl = math.sqrt(sum(x * x for x in view)) or 1.0
                    rim = (1.0 - abs(sum(n[i] * view[i] / vl for i in range(3)))) ** 3
                    shade = 0.42 + 0.58 * diffuse
                    warm, cool = (255, 246, 228), (96, 92, 196)
                    rgb = []
                    for k in range(3):
                        ch = base[k] * shade
                        ch = ch * (1 - 0.24 * diffuse) + warm[k] * 0.24 * diffuse
                        ch = ch * (1 - 0.42 * (1 - diffuse)) + cool[k] * 0.42 * (1 - diffuse) * shade
                        ch += 40 * rim
                        rgb.append(max(0, min(255, int(ch))))
                    fill = "#%02x%02x%02x" % tuple(rgb)
                    edge = fill if curved else "#%02x%02x%02x" % tuple(max(0, int(ch * 0.78)) for ch in rgb)
                    if selected:
                        edge = "#7fe9ff"  # the selected part gets a thin cyan outline
                    depth = sum(p[2] for p in pts) / len(pts)
                    faces.append((depth, [x for p in pts for x in p[:2]], fill, edge, part["id"]))
        faces.sort(key=lambda f: -f[0])
        if self.peel > 0.001 and faces:  # peel away the nearest layers to look inside
            near, far = min(f[0] for f in faces), max(f[0] for f in faces)
            limit = near + (far - near) * self.peel
            faces = [f for f in faces if f[0] >= limit]
        for _depth, coords, fill, edge, pid in faces:
            if self.xray:
                item = c.create_polygon(coords, fill=fill, outline=edge, width=1, stipple="gray25", tags=("model", f"part_{pid}"))
            else:
                item = c.create_polygon(coords, fill=fill, outline=edge, width=1, tags=("model", f"part_{pid}"))
            c.tag_bind(item, "<Double-Button-1>", lambda _e, p=pid: self._isolate(p))
            c.tag_bind(item, "<Button-3>", lambda e, p=pid: self._paint_menu(e, p))
        for part in shown:
            c.tag_bind(f"part_{part['id']}", "<ButtonRelease-1>", lambda e, p=part["id"]: self._click_part(e, p))
        if pose:
            self._draw_sim_extras(pose, project, shown)
        if not shown:
            c.create_text(cx, cy - 20, text="An empty grid, ready for your idea.", fill=TEXT, font=(FONT, 14, "bold"), tags="model")
            c.create_text(cx, cy + 12, text='Tell me or type it: "add a base 120 by 80 by 6", "put a 40 mm ball on top of the base",\n'
                                            '"draw a line from the base to the ball", "add four wheels 60 across", or "design it".',
                          fill=MUTED, font=(FONT, 11), justify="center", tags="model")
        low2, high2 = cad.design_bounds(shown)
        # anything zoomed past the box edge goes under the panels around it
        c.tag_lower("modelmask")
        c.tag_lower("model")
        c.tag_lower("modelbg")
        self.draw_cost = time.perf_counter() - started
        c.create_text(mx1 - 16, my1 - 16, text=" x ".join(f"{high2[i] - low2[i]:.0f}" for i in (0, 2, 1)) + " mm" if shown else "",
                      fill=MUTED, anchor="e", font=(FONT, 9), tags="model")

    def _draw_sim_extras(self, pose: dict, project, shown) -> None:
        """The ball and its flight path, wheel spokes turning, and what's happening."""
        c = self.canvas
        raw = pose.get("trail") or []
        if raw and self.sim and self.sim.get("path"):
            floor_y = min(p[1] for p in self.sim["path"])
            shadow = [project((p[0], floor_y, p[2])) for p in raw]
            shadow = [p for p in shadow if p]
            if len(shadow) > 1:  # the ball's shadow on the floor shows where it really goes
                c.create_line(*[v for p in shadow for v in p[:2]], fill="#3a4a58", width=2, tags="model")
            end = self.sim["path"][-1]
            if len(raw) >= len(self.sim["path"]) - 1:
                ring = [project((end[0] + 18 * math.cos(a / 12 * 2 * math.pi), floor_y, end[2] + 18 * math.sin(a / 12 * 2 * math.pi)))
                        for a in range(13)]
                if all(ring):
                    c.create_line(*[v for p in ring for v in p[:2]], fill=AMBER, width=2, tags="model")
        trail = [project(p) for p in raw]
        trail = [p for p in trail if p]
        if len(trail) > 1:
            c.create_line(*[v for p in trail for v in p[:2]], fill=AMBER, width=2, dash=(6, 4), tags="model")
        if pose.get("ball"):
            centre, r = pose["ball"]
            pc = project(centre)
            if pc:
                fov = math.radians(38)
                mx0, my0, mx1, my1 = self.model_box
                focal = min(mx1 - mx0, my1 - my0) / 2 / math.tan(fov / 2)
                pr = max(3.0, r * focal / pc[2])
                c.create_oval(pc[0] - pr, pc[1] - pr, pc[0] + pr, pc[1] + pr, fill="#fff4dc", outline=AMBER, width=2, tags="model")
        spin = pose.get("spin")
        if spin:
            move = pose["transform"].get("*")
            for part in shown:
                if part["id"] not in spin["wheels"]:
                    continue
                lo, hi = cad.part_bounds(part)
                cx, cy, cz = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (hi[2] if hi[2] > 0 else lo[2])
                r = (hi[1] - lo[1]) / 2 * 0.85
                for k in range(3):
                    a = spin["angle"] + k * 2 * math.pi / 3
                    p0 = move((cx, cy, cz)) if move else (cx, cy, cz)
                    p1 = (cx + r * math.cos(a), cy + r * math.sin(a), cz)
                    p1 = move(p1) if move else p1
                    a0, a1 = project(p0), project(p1)
                    if a0 and a1:
                        c.create_line(a0[0], a0[1], a1[0], a1[1], fill="white", width=2, tags="model")
        if pose.get("label"):
            mx0, my0, mx1, _ = self.model_box
            c.create_text((mx0 + mx1) / 2, my0 + 46, text=pose["label"], fill=CYAN, font=(FONT, 13, "bold"), tags="model")

    def start_sim(self, mode: str = "test") -> None:
        """Play the test (or the build) on the Design page."""
        from silva.projects import simulate

        parts = self._parts()
        words = (self.project or {}).get("brief", "") + " " + (self.project or {}).get("name", "")
        sim = simulate.plan_build(parts, words) if mode == "build" else simulate.plan(parts, words)
        if sim.get("kind") == "none":
            self.reply = sim["text"]
            self.schedule_redraw(header_only=True)
            return
        if self.view != "design":
            self.show("design", keep_project=True)
            self.redraw()
        self.explode = self.explode_goal = 0.0
        self.orbit = False
        self.cam["dist"] = max(self.cam["dist"], 1.0)
        self.sim, self.sim_t0 = sim, time.time()
        self.reply = sim["text"]
        self.schedule_redraw(header_only=True)
        self._animate()

    def _sim_step(self) -> None:
        if not self.sim:
            return
        t = (time.time() - self.sim_t0) / self.sim["duration"]
        if t > 1.0 + 2.5 / self.sim["duration"]:  # hold the end for a moment, then back to normal
            self.sim = None
            self.schedule_redraw()
            return
        self._draw_model()

    def _click_part(self, event, pid: str) -> None:
        if self.drag and abs(event.x - self.drag[0]) + abs(event.y - self.drag[1]) > 4:
            return  # that was a turn, not a click
        self._select(pid)


def _other_screen_open() -> bool:
    """Another Silva screen is already running: bring it forward and don't open a second one."""
    try:
        info = json.loads(SCREEN_FILE.read_text(encoding="utf-8"))
        pid = int(info.get("pid") or 0)
        if not pid or pid == os.getpid() or not _alive(pid):
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(json.dumps({"kind": "raise"}).encode(), ("127.0.0.1", int(info["port"])))
        sock.close()
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--silva-pid", type=int, default=0)
    parser.add_argument("--starting", action="store_true", help="opened by the starter while Silva loads")
    args = parser.parse_args()
    _go_easy_on_the_pc()
    if _other_screen_open():
        return  # one screen at a time: the one already open was brought to the front
    screen = Screen(silva_pid=args.silva_pid, starting=args.starting)
    if args.starting:
        screen.reply = "Starting up…"
    try:
        screen.root.mainloop()
    finally:
        try:
            screen.link.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
