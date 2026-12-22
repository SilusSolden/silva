"""Home hub window: see everything Silva is connected to, switch it, and add new things.

  - Connected: your devices grouped by kind (lights, plugs, cameras, sensors, PC gear...),
    each with a status dot, On / Off, a brightness slider when it dims, Info and Forget.
    Click a name to rename it (or give it a room).
  - Found on your network: what "Find new devices" turned up, each with Connect.
  - Add Home Assistant: its address and a long-lived token -> everything it controls appears.
  - Add by address: type an IP address for something the search didn't find.

Light on the PC: it's its own small program, draws only when something changes (no
animation), and checks device status every 30 seconds while open. Network only: almost no
processor, no graphics card.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import tkinter as tk
from tkinter import simpledialog, ttk

from silva.home import hub, registry
from silva.home.drivers import DRIVERS

BG = "#16181c"
PANEL = "#1f2228"
CARD = "#262a31"
TEXT = "#e8eaed"
DIM = "#9aa0a6"
GREEN = "#4ade80"
RED = "#f87171"
GREY = "#6b7280"
BLUE = "#2b6cb0"
FONT = "Segoe UI"
GROUPS = [("light", "Lights"), ("plug", "Plugs & switches"), ("camera", "Cameras"), ("sensor", "Sensors"),
          ("hub", "Hubs"), ("pc", "PC gear"), ("device", "Other devices")]


def _go_easy_on_the_pc() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
        else:
            os.nice(5)
    except Exception:
        pass


class HomeHub:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Silva home hub")
        self.root.configure(bg=BG)
        self.root.geometry("900x680")
        self.root.minsize(620, 420)
        self.results: list = []  # (callable) jobs finished in background threads, run on the window thread
        self.states: dict[str, dict] = {}
        self.busy = False
        self.mtime = 0.0
        self._build()
        self._background(hub.sync_built_in, then=lambda _r: self._render())
        self._last_status = time.time()
        self._refresh_status()
        self.root.after(300, self._poll)

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(top, text="Home hub", bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(side="left")
        for text, command in (("Add by address", self._add_address), ("Add Home Assistant", self._add_ha),
                              ("Find new devices", self._find)):
            tk.Button(top, text=text, command=command, bg=BLUE if text.startswith("Find") else PANEL, fg="white" if text.startswith("Find") else TEXT,
                      activebackground="#3a4048", activeforeground=TEXT, relief="flat", font=(FONT, 10), padx=12, pady=5, bd=0
                      ).pack(side="right", padx=4)
        self.status_var = tk.StringVar(value="")
        tk.Label(self.root, textvariable=self.status_var, bg=BG, fg=DIM, font=(FONT, 9), anchor="w").pack(fill="x", padx=16)

        holder = tk.Frame(self.root, bg=BG)
        holder.pack(fill="both", expand=True, padx=10, pady=8)
        self.canvas = tk.Canvas(holder, bg=BG, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=BG)
        self._body_id = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._body_id, width=e.width))
        for widget in (self.canvas, self.body):
            widget.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            widget.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
            widget.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))

    def _render(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        rows = registry.devices()
        try:
            self.mtime = registry.DEVICES_FILE.stat().st_mtime
        except OSError:
            pass
        grouped: dict[str, list[dict]] = {}
        for row in rows:
            key = row.get("kind") if row.get("kind") in dict(GROUPS) else "device"
            grouped.setdefault(key, []).append(row)
        if not rows:
            tk.Label(self.body, text="Nothing connected yet. Press Find new devices.", bg=BG, fg=DIM,
                     font=(FONT, 11)).pack(anchor="w", padx=8, pady=10)
        for key, title in GROUPS:
            items = grouped.get(key) or []
            if not items:
                continue
            tk.Label(self.body, text=f"{title}  ({len(items)})", bg=BG, fg=DIM, font=(FONT, 10, "bold")).pack(anchor="w", padx=8, pady=(12, 4))
            for row in sorted(items, key=lambda r: (str(r.get("room") or ""), str(r.get("name") or "").lower())):
                self._card(row)
        found = registry.found_list()
        if found:
            tk.Label(self.body, text=f"Found on your network  ({len(found)})", bg=BG, fg=DIM,
                     font=(FONT, 10, "bold")).pack(anchor="w", padx=8, pady=(18, 4))
            for row in found:
                self._found_card(row)

    def _dot(self, parent, state: dict) -> None:
        online = state.get("online")
        color = GREEN if online else (RED if online is False else GREY)
        dot = tk.Canvas(parent, width=12, height=12, bg=CARD, highlightthickness=0)
        dot.create_oval(2, 2, 11, 11, fill=color, outline="")
        dot.pack(side="left", padx=(10, 6))

    def _card(self, row: dict) -> None:
        state = self.states.get(row["id"], {})
        card = tk.Frame(self.body, bg=CARD)
        card.pack(fill="x", padx=8, pady=3)
        self._dot(card, state)
        text = tk.Frame(card, bg=CARD)
        text.pack(side="left", fill="x", expand=True, pady=6)
        name = tk.Label(text, text=row.get("name", "Device"), bg=CARD, fg=TEXT, font=(FONT, 11, "bold"), cursor="hand2", anchor="w")
        name.pack(anchor="w")
        name.bind("<Button-1>", lambda _e, r=row: self._rename(r))
        power = {True: "ON", False: "off"}.get(state.get("on"), "") if "power" in row.get("can", []) else ""
        if power and state.get("on") and state.get("brightness"):
            power += f" {state['brightness']}%"
        bits = [power, DRIVERS[row["driver"]].label if row.get("driver") in DRIVERS else "", row.get("room") or "",
                row.get("address") or "", state.get("reading") or ""]
        tk.Label(text, text="  ·  ".join(b for b in bits if b), bg=CARD, fg=DIM, font=(FONT, 9), anchor="w").pack(anchor="w")
        controls = tk.Frame(card, bg=CARD)
        controls.pack(side="right", padx=8)
        if "brightness" in row.get("can", []):
            scale = tk.Scale(controls, from_=1, to=100, orient="horizontal", length=120, showvalue=False, bg=CARD, fg=TEXT,
                             troughcolor="#3a3f47", highlightthickness=0, bd=0, sliderlength=14)
            scale.set(int(state.get("brightness") or 100))
            scale.bind("<ButtonRelease-1>", lambda _e, r=row, s=scale: self._do(r, "brightness", int(s.get())))
            scale.pack(side="left", padx=6)
        if "power" in row.get("can", []):
            on = state.get("on")
            tk.Button(controls, text="Turn off" if on else "Turn on", width=8, command=lambda r=row, o=on: self._do(r, "off" if o else "on"),
                      bg="#4a2c2c" if on else "#234d32", fg=TEXT, relief="flat", font=(FONT, 10), bd=0, pady=3).pack(side="left", padx=4)
        tk.Button(controls, text="Info", command=lambda r=row: self._info(r), bg=PANEL, fg=DIM, relief="flat",
                  font=(FONT, 9), bd=0, padx=8, pady=3).pack(side="left", padx=2)
        if not row.get("built_in"):
            tk.Button(controls, text="Forget", command=lambda r=row: self._forget(r), bg=PANEL, fg=DIM, relief="flat",
                      font=(FONT, 9), bd=0, padx=8, pady=3).pack(side="left", padx=2)

    def _found_card(self, row: dict) -> None:
        card = tk.Frame(self.body, bg=PANEL)
        card.pack(fill="x", padx=8, pady=3)
        text = tk.Frame(card, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, padx=12, pady=6)
        tk.Label(text, text=row.get("name", "Device"), bg=PANEL, fg=TEXT, font=(FONT, 11), anchor="w").pack(anchor="w")
        label = DRIVERS[row["driver"]].label if row.get("driver") in DRIVERS else ""
        info = row.get("info") or {}
        bits = [label, row.get("address", ""), info.get("manufacturer", ""), info.get("modelName", "")]
        tk.Label(text, text="  ·  ".join(b for b in bits if b), bg=PANEL, fg=DIM, font=(FONT, 9), anchor="w").pack(anchor="w")
        if row.get("needs"):
            tk.Label(text, text=row["needs"], bg=PANEL, fg="#fbbf24", font=(FONT, 9), anchor="w").pack(anchor="w")
        tk.Button(card, text="Connect", command=lambda r=row: self._connect(r), bg=BLUE, fg="white", relief="flat",
                  font=(FONT, 10), bd=0, padx=12, pady=4).pack(side="right", padx=10)

    # ------------------------------------------------------------ actions (network work off the window thread)
    def _background(self, work, *, then=None, note: str = "") -> None:
        if note:
            self.status_var.set(note)

        def run() -> None:
            try:
                result = work()
                error = ""
            except Exception as exc:
                result, error = None, str(exc)
            self.results.append(lambda: (then(result) if then and not error else None,
                                         self.status_var.set(error) if error else None))

        threading.Thread(target=run, daemon=True).start()

    def _do(self, row: dict, what: str, value=None) -> None:
        def work():
            problem = hub.act(row, what, value)
            time.sleep(0.4)
            self.states[row["id"]] = hub.status(row)
            return problem

        self._background(work, then=lambda problem: (self.status_var.set(problem or f"{row['name']}: done."), self._render()),
                         note=f"{row['name']}...")

    def _find(self) -> None:
        if self.busy:
            return
        self.busy = True

        def done(found) -> None:
            self.busy = False
            self.status_var.set(f"Found {len(found)} new thing{'s' if len(found) != 1 else ''}." if found
                                else "Nothing new found. For a new device, finish its own app setup first, then search again.")
            self._render()

        self._background(lambda: hub.find_new(), then=done, note="Looking around your network (about 5 seconds)...")

    def _connect(self, row: dict) -> None:
        def done(added) -> None:
            self.status_var.set(f"Connected {row.get('name')}" + (f" and {len(added) - 1} more behind it." if added and len(added) > 1 else "."))
            self._refresh_status()

        self._background(lambda: hub.connect(row), then=done, note=f"Connecting {row.get('name')} and reading what it can do...")

    def _add_ha(self) -> None:
        url = simpledialog.askstring("Home Assistant", "Home Assistant address (for example 192.168.1.20:8123):", parent=self.root)
        if not url:
            return
        token = simpledialog.askstring("Home Assistant", "Long-lived access token\n(Home Assistant > your profile > Security):",
                                       parent=self.root, show="*")
        if not token:
            return
        self._background(lambda: hub.connect_home_assistant(url, token),
                         then=lambda added: (self.status_var.set(f"Home Assistant connected: {max(0, len(added) - 1)} devices."),
                                             self._refresh_status()),
                         note="Connecting to Home Assistant...")

    def _add_address(self) -> None:
        address = simpledialog.askstring("Add by address", "The device's IP address (for example 192.168.1.50):", parent=self.root)
        if address:
            self._background(lambda: hub.connect_address(address),
                             then=lambda added: (self.status_var.set(f"Added {added[0]['name']}." if added else "Nothing answered at that address."),
                                                 self._refresh_status()),
                             note=f"Asking {address} what it is...")

    def _rename(self, row: dict) -> None:
        name = simpledialog.askstring("Rename", f"New name for {row.get('name')}:", initialvalue=row.get("name"), parent=self.root)
        if name is None:
            return
        room = simpledialog.askstring("Room", "Which room is it in? (optional)", initialvalue=row.get("room") or "", parent=self.root)
        registry.update(row["id"], name=" ".join(name.split())[:40] or row.get("name"), room=" ".join((room or "").split())[:30])
        self._render()

    def _forget(self, row: dict) -> None:
        registry.remove(row["id"])
        self.status_var.set(f"Forgot {row.get('name')}. Find new devices brings it back if you want it again.")
        self._render()

    def _info(self, row: dict) -> None:
        info = {k: v for k, v in (row.get("info") or {}).items() if k not in {"token", "user"}}  # never show secrets
        lines = [f"{k}: {v}" for k, v in info.items() if v not in (None, "", [], {})][:30]
        can = ", ".join(row.get("can") or []) or "status only"
        top = tk.Toplevel(self.root, bg=PANEL)
        top.title(row.get("name", "Device"))
        tk.Label(top, text=row.get("name", ""), bg=PANEL, fg=TEXT, font=(FONT, 12, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(top, text=f"Can: {can}", bg=PANEL, fg=DIM, font=(FONT, 9)).pack(anchor="w", padx=14)
        tk.Label(top, text="\n".join(lines) or "Nothing more to show.", bg=PANEL, fg=TEXT, font=(FONT, 9), justify="left",
                 anchor="w").pack(anchor="w", padx=14, pady=10)

    # ------------------------------------------------------------ quiet upkeep
    def _refresh_status(self) -> None:
        self._background(lambda: hub.all_status(), then=lambda states: (self.states.update(states or {}), self._render()))

    def _poll(self) -> None:
        while self.results:
            try:
                self.results.pop(0)()
            except Exception:
                pass
        try:  # Silva changed the hub (by voice): show it
            mtime = registry.DEVICES_FILE.stat().st_mtime
            if mtime != self.mtime:
                self._render()
        except OSError:
            pass
        now = time.time()
        if now - getattr(self, "_last_status", 0) > 30:
            self._last_status = now
            self._refresh_status()
        self.root.after(1000, self._poll)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    _go_easy_on_the_pc()
    HomeHub().run()


if __name__ == "__main__":
    main()
