"""The program workshop: watch Silva build a program, step by step, and tell her changes.

Opened by saying "let me watch" (or "show me how you're making it") while she builds one.
  - top: the program's name and 0-100%
  - "What I'm doing": each step (writing, testing, what broke, how she's fixing it, your changes)
  - the code, as she types it
  - the test's output or the error
  - a box to type a change ("make the background blue") and Add it; or just say it
It reads her task files twice a second and does nothing else, so it costs almost nothing.
"""

from __future__ import annotations

import re
import time
import tkinter as tk

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

BG, PANEL, FG, DIM, CYAN, GREEN, ORANGE, RED = "#101418", "#0B1210", "#E8EEF2", "#8A9AA8", "#3FD0E8", "#4FD08A", "#F0A030", "#E05A5A"
_window: tk.Toplevel | None = None


def show_workshop() -> bool:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent))
    except tk.TclError:
        return False
    return True


def _task() -> dict | None:
    from silva.memory import tasks

    task = tasks.current()
    if task is None:
        rows = [t for t in tasks._load() if t.get("status") == "kept"]
        task = rows[-1] if rows else None
    return task


def _code_of(task: dict, live: dict) -> str:
    text = str(live.get("text") or "")
    if task.get("phase") == "writing" and text:
        m = re.search(r"```(?:python)?\n?(.*?)(?:```|$)", text, re.S)
        return m.group(1) if m else text
    return str(task.get("code") or text or "")


class Workshop:
    def __init__(self, window: tk.Misc):
        self.window = window
        self.shown_code = ""
        top = tk.Frame(window, bg=BG)
        top.pack(fill="x", padx=14, pady=(12, 4))
        self.title = tk.Label(top, bg=BG, fg=FG, font=("Segoe UI", 15, "bold"), anchor="w")
        self.title.pack(side="left")
        self.pct = tk.Label(top, bg=BG, fg=CYAN, font=("Segoe UI", 15, "bold"), anchor="e")
        self.pct.pack(side="right")
        self.bar = tk.Canvas(window, height=8, bg=PANEL, highlightthickness=0)
        self.bar.pack(fill="x", padx=14)
        row = tk.Frame(window, bg=BG)
        row.pack(fill="x", padx=14, pady=(4, 6))
        self.phase = tk.Label(row, bg=BG, fg=DIM, font=("Segoe UI", 10), anchor="w")
        self.phase.pack(side="left")
        self.review = tk.Frame(row, bg=BG)  # shown when it's done and waiting for you (also after she built it while asleep)
        for text, cmd, colour in (("Drop it", self.drop, RED), ("Keep it", self.keep, GREEN), ("Try it", self.try_it, CYAN)):
            tk.Button(self.review, text=text, command=cmd, bg=colour, fg="#001018", relief="flat", padx=12).pack(side="right", padx=3)
        body = tk.PanedWindow(window, orient="horizontal", bg=BG, sashwidth=6, borderwidth=0)
        body.pack(fill="both", expand=True, padx=12)
        left = tk.Frame(body, bg=BG)
        right = tk.Frame(body, bg=BG)
        body.add(left, minsize=240)
        body.add(right, minsize=360)
        tk.Label(left, text="What I'm doing", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        self.steps = tk.Text(left, bg=PANEL, fg=FG, font=("Segoe UI", 10), wrap="word", relief="flat", padx=8, pady=6, width=34)
        self.steps.pack(fill="both", expand=True)
        self.steps.tag_configure("bad", foreground=RED)
        self.steps.tag_configure("good", foreground=GREEN)
        self.steps.tag_configure("you", foreground=ORANGE)
        tk.Label(right, text="The code", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        self.code = tk.Text(right, bg=PANEL, fg="#D7E3EA", font=("Consolas", 10), wrap="none", relief="flat", padx=8, pady=6)
        self.code.pack(fill="both", expand=True)
        self.code.tag_configure("kw", foreground=CYAN)
        self.code.tag_configure("cm", foreground=DIM)
        self.code.tag_configure("st", foreground=GREEN)
        tk.Label(right, text="Test result", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x", pady=(6, 0))
        self.out = tk.Text(right, bg=PANEL, fg=FG, font=("Consolas", 9), height=6, wrap="word", relief="flat", padx=8, pady=6)
        self.out.pack(fill="x")
        self.ideas_box = tk.Frame(window, bg=BG)  # her suggested add-ons: each with what it does and how, and Add it / No
        self.ideas_box.pack(fill="x", padx=12)
        self.ideas_key = None
        ask = tk.Frame(window, bg=BG)
        ask.pack(fill="x", padx=12, pady=10)
        tk.Label(ask, text="Change something:", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(side="left")
        self.entry = tk.Entry(ask, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        self.entry.bind("<Return>", lambda _e: self.send())
        tk.Button(ask, text="Add it", command=self.send, bg=CYAN, fg="#001018", relief="flat", padx=12).pack(side="left")
        self.tick()

    def send(self) -> None:
        from silva.memory import tasks

        who = tasks._BRIDGE.get("assistant") or _Quiet()  # Silva herself, so she tells you when it's ready
        text = self.entry.get().strip()
        if not text:
            return
        task = tasks.current()
        if task is not None and task.get("status") == "review":
            task.setdefault("notes", []).append(text)
            task["status"] = "working"
            tasks._put(task)
            import threading

            threading.Thread(target=tasks.work, args=(who, task), name="silva-task", daemon=True).start()
        elif task is not None and task.get("status") == "working":
            tasks.add_change(text)
        else:
            last = max(tasks.programs(), key=lambda r: r["t"], default=None)
            if last is None:
                tasks.start(who, text)
            else:
                tasks.start(who, text, base=last["slug"])
        self.entry.delete(0, "end")

    def _ideas(self) -> None:
        from silva.memory import tasks

        data = tasks._ideas()
        rows = data.get("ideas") or []
        key = (data.get("t"), tuple(r.get("state") for r in rows), tuple(r.get("what") for r in rows))
        if key == self.ideas_key:
            return
        self.ideas_key = key
        for child in self.ideas_box.winfo_children():
            child.destroy()
        if not rows or time.time() - float(data.get("t", 0)) > 6 * 3600:
            return
        tk.Label(self.ideas_box, text=f"Ideas for {data.get('name', 'it')} (each one is built in test mode first)", bg=BG, fg=FG,
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x", pady=(6, 2))
        for i, r in enumerate(rows, 1):
            row = tk.Frame(self.ideas_box, bg=PANEL)
            row.pack(fill="x", pady=2)
            state = {"idea": "", "no": "  (no)", "building": "  (building / in test)"}.get(r.get("state"), "")
            tk.Label(row, text=f"{i}. {r['title']}{state}\n   What it does: {r['what']}\n   How it works: {r['how']}", bg=PANEL,
                     fg=DIM if r.get("state") == "no" else FG, font=("Segoe UI", 9), justify="left", anchor="w",
                     wraplength=760).pack(side="left", fill="x", expand=True, padx=6, pady=3)
            if r.get("state") == "idea":
                tk.Button(row, text="No", bg=RED, fg="#001018", relief="flat",
                          command=lambda n=i: self._idea(f"no to number {n}")).pack(side="right", padx=3)
                tk.Button(row, text="Add it", bg=GREEN, fg="#001018", relief="flat",
                          command=lambda n=i: self._idea(f"add number {n}")).pack(side="right", padx=3)

    def _idea(self, line: str) -> None:
        from silva.memory import tasks

        who = tasks._BRIDGE.get("assistant") or _Quiet()
        try:
            tasks.handle_ideas(who, line)
        except Exception:
            pass
        self.ideas_key = None

    def _review_task(self):
        from silva.memory import tasks

        task = tasks.current()
        return task if task is not None and task.get("status") == "review" else None

    def try_it(self) -> None:
        from silva.memory import tasks

        task = self._review_task()
        if task is not None and not tasks.try_program(task):
            self.phase.config(text="I couldn't start it.")

    def keep(self) -> None:
        from silva.memory import tasks

        task = self._review_task()
        if task is None:
            return
        target = tasks.keep(task)
        who = tasks._BRIDGE.get("assistant")
        line = f"Kept: it's in my_programs, {target.parent.name}. Double-click its Open file, or say open {target.parent.name.replace('_', ' ')}."
        try:
            (who or _Quiet()).say(line)
        except Exception:
            pass

    def drop(self) -> None:
        from silva.memory import tasks

        task = self._review_task()
        if task is not None:
            tasks.drop(task)

    def tick(self) -> None:
        try:
            if not self.window.winfo_exists():
                return
            self.refresh()
        except Exception:
            pass
        try:
            self._ideas()
        except Exception:
            pass
        try:
            self.window.after(500, self.tick)
        except tk.TclError:
            pass

    def refresh(self) -> None:
        from silva.memory import tasks

        task = _task()
        if task is None:
            self.title.config(text="Nothing being built")
            self.pct.config(text="")
            self.phase.config(text='Say "make me a program that ..." or "I\'m building a program".')
            return
        live = tasks._read_live(task)
        pct = tasks.overall_pct(task) if task.get("status") != "kept" else 100
        self.title.config(text=tasks.program_title(task))
        self.pct.config(text=f"{pct}%")
        self.bar.delete("all")
        width = max(1, self.bar.winfo_width())
        self.bar.create_rectangle(0, 0, width * pct / 100, 8, fill=GREEN if pct >= 100 else CYAN, width=0)
        status = task.get("status")
        if status == "review":
            self.review.pack(side="right")
        else:
            self.review.pack_forget()
        phase = {"writing": "Writing the code", "testing": "Testing it", "done": "Done"}.get(str(task.get("phase")), str(task.get("phase") or ""))
        self.phase.config(text={"review": "Done and tested: try it, keep it, drop it, or type a change below (as many as you like).",
                                "kept": "Kept: it's in my_programs. Type a change below for the next version.",
                                "stuck": "Stuck: tell me more about what you want, or say try again."}.get(
            str(status), f"{phase} · try {task.get('attempt', 1)} of up to {task.get('max_tries', 6)}"))
        self.steps.config(state="normal")
        self.steps.delete("1.0", "end")
        for stamp, line in task.get("log") or []:
            tag = "bad" if "broke" in line or "stuck" in line else "good" if "works" in line else "you" if line.startswith("Your change") else ""
            self.steps.insert("end", time.strftime("%H:%M:%S  ", time.localtime(stamp)), ("cm",))
            self.steps.insert("end", line + "\n\n", (tag,))
        self.steps.see("end")
        self.steps.config(state="disabled")
        code = _code_of(task, live)
        if code != self.shown_code:
            self.shown_code = code
            self.code.config(state="normal")
            self.code.delete("1.0", "end")
            self.code.insert("1.0", code)
            for pattern, tag in ((r"#[^\n]*", "cm"), (r"(\"[^\"\n]*\"|'[^'\n]*')", "st"),
                                 (r"\b(?:def|class|import|from|return|if|elif|else|for|while|try|except|with|as|in|not|and|or|"
                                  r"True|False|None|print|lambda)\b", "kw")):
                for mt in re.finditer(pattern, code):
                    self.code.tag_add(tag, f"1.0+{mt.start()}c", f"1.0+{mt.end()}c")
            if task.get("phase") == "writing":
                self.code.see("end")
            self.code.config(state="disabled")
        result = task.get("error") or task.get("last_output") or task.get("test_output") or ""
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.insert("1.0", str(result)[-1500:])
        self.out.config(state="disabled", fg=RED if task.get("error") else FG)


class _Quiet:
    """Changes typed in the window: Silva still speaks through her normal voice when the result is ready."""

    _asleep = False

    def say(self, line, **_k):
        try:
            from silva import screen_link

            screen_link.send("reply", text=str(line))
        except Exception:
            pass


def _open(parent: tk.Misc) -> None:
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
    window.title("Silva program workshop")
    window.configure(bg=BG)
    window.geometry(geometry_on_monitor(980, 640, anchor="center"))
    register(window, persistent=True)
    Workshop(window)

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



