"""Cost board: a ring chart that grows and shrinks with the prices you add.

  - the total sits in the middle of the ring
  - every item gets its own color, and a HUD-style line (Iron Man workshop look: thin glowing
    line, hollow node at the ring, 45-degree elbow, a targeting bracket at the label) runs from
    its slice to its name, price and share. New lines draw themselves in from the ring to the
    label, and a small bright pulse runs along each line every few seconds
    (turn the pulses off in config.json: "board_line_pulses": false)
  - the sheet underneath is where you add, change and delete items (mouse or touch):
    type a name, a price and optional details, then Add. Double-click a row to change it.
    Select a row and press Delete (or the Delete button) to remove it.
  - when something is added, changed or removed, the ring slides smoothly to the new sizes
  - lots of items? Scroll the list on the right, or the sheet below, with the mouse wheel.
    Hover an item (or its slice) to see its details; click or tap it to change or delete it.
  - every board is saved on its own: New, Open, rename by clicking the name at the top
  - See-through hides the window background so only the ring, lines and text show
  - also works for anything with numbers: change "$" to "%", "GB", "pts"... and the label
  - percentage view (the "%" button, or say "show percentages"): the list shows each item's
    share of the whole, and the middle shows 100%. Good for percentage graphs.

Light on the PC on purpose: it only draws when something changes (a short 0.45 s slide at
25 frames a second), then sits idle. No graphics card work. It runs as its own small
program at low priority on one CPU core, so it can't slow Silva down or freeze her.

Start:  pythonw -m silva.gui.cost_board        (Silva does this when you say "open the cost board")
"""

from __future__ import annotations

import math
import sys
import time
import tkinter as tk
from tkinter import ttk

from silva.commands import cost_board_store as store

BG = "#1e2024"
PANEL = "#26292e"
TEXT = "#e8eaed"
DIM = "#9aa0a6"
TRACK = "#2f3237"
FONT = "Segoe UI"
FRAME_MS = 40  # 25 frames a second, only while sliding
SLIDE_SECONDS = 0.45
POLL_MS = 600  # checks the board file's date this often (nothing else runs while idle)
ROW_H = 46
HUD = "#5fd8ff"  # Iron Man style cyan for the rings and ticks
PULSE_MS = 66  # the travelling dots update 15 times a second
PULSE_TRAVEL = 1.1  # seconds for a dot to run from the chart to the item
PULSE_EVERY = 3.6  # each line sends a dot about this often
DELIVER_TRAVEL = 0.85  # seconds for an update to travel from the ring to the numbers
FLASH_SECONDS = 0.6  # how long fresh numbers glow after they arrive


def _go_easy_on_the_pc() -> None:
    try:
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.GetCurrentProcess()
        kernel.SetPriorityClass(handle, 0x4000)  # below normal
        kernel.SetProcessAffinityMask(handle, 1)  # one CPU core
    except Exception:
        pass


def _mix(color: str, other: str, amount: float) -> str:
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def slice_angles(values: list[float]) -> list[tuple[float, float]]:
    """(start, extent) in degrees for each value, starting at 12 o'clock, going clockwise."""
    total = sum(max(0.0, v) for v in values)
    out = []
    start = 90.0
    for value in values:
        extent = 360.0 * max(0.0, value) / total if total > 0 else 0.0
        out.append((start, -extent))
        start -= extent
    return out


class CostBoard:
    def __init__(self, board_name: str | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("Silva graph")
        self.root.configure(bg=BG)
        self.root.geometry("980x640")
        self.root.minsize(560, 420)
        self.name = board_name or store.active_name()
        self.board = store.load_board(self.name)
        # this window shows its own board; other windows can show other boards at the same time
        import os

        self.token = f"w{os.getpid()}"
        store.register_window(self.token, self.board.get("name", self.name))
        self._beat = 0.0
        self._place_job = None
        self.root.title(f"Silva graph - {self.board.get('name', self.name)}")
        place = store.window_place(self.board.get("name", self.name))
        if place:
            try:
                self.root.geometry(place)  # back where you left it (other screen too)
            except tk.TclError:
                pass
        else:
            offset = 40 * max(0, len(store.open_windows()) - 1)
            self.root.geometry(f"980x640+{80 + offset}+{60 + offset}")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._on_moved, add="+")
        self.shown: dict[str, float] = {}  # what the ring shows right now (slides toward the real values)
        self.slide_from: dict[str, float] = {}
        self.slide_started = 0.0  # also drives the lines drawing themselves in
        self.slide_job = None
        self.legend_offset = 0
        self.hover: str | None = None
        self.file_mtime = 0.0
        self.active_mtime = 0.0
        self.own_write = 0.0
        self.editing: str | None = None
        self._resize_job = None
        self._pulse_job = None
        self._pulse_ids: dict = {}
        self._paths: dict = {}
        # What the list on the right shows. It only changes when a "delivery" pulse carrying the
        # new numbers arrives from the ring, so the update visibly travels along the line.
        self.label_values: dict[str, tuple[float, int]] = {}
        self.deliveries: dict[str, float] = {}  # item -> when its delivery pulse leaves the ring
        self.flash: dict[str, float] = {}  # item -> until when its numbers glow after arriving
        # Deleting: the item's numbers travel BACK along its line to the ring first,
        # and only then does its slice drain out of the ring.
        self.returns: dict[str, float] = {}  # item -> when its return pulse leaves the list
        self.holding: dict[str, float] = {}  # item -> value kept in the ring until its pulse gets back
        self.holding_color: dict[str, str] = {}
        self._build()
        self._apply_transparency()
        self._start_slide(first=True)
        self.root.after(POLL_MS, self._poll)

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 0))
        self.title_var = tk.StringVar(value=self.board.get("name", "Cost board"))
        self.title = tk.Label(top, textvariable=self.title_var, bg=BG, fg=TEXT, font=(FONT, 15, "bold"), cursor="hand2")
        self.title.pack(side="left")
        self.title.bind("<Button-1>", lambda _e: self._rename())
        for text, command in (("See-through", self._toggle_clear), ("Show %", self._toggle_percent), ("Open", self._open_menu), ("New", self._new_board)):
            button = tk.Button(top, text=text, command=command, bg=PANEL, fg=TEXT, activebackground="#33373d", activeforeground=TEXT,
                               relief="flat", font=(FONT, 10), padx=12, pady=4, bd=0)
            button.pack(side="right", padx=4)
            if text == "Show %":
                self.percent_button = button
        self.unit_var = tk.StringVar(value=self.board.get("unit", "$"))
        self.label_var = tk.StringVar(value=self.board.get("label", "Total cost"))
        # what the board measures: money, fluid ounces, pounds, feet, hours, GB...
        self.unit_button = tk.Menubutton(top, textvariable=self.unit_var, bg=PANEL, fg=TEXT, activebackground="#33373d",
                                         activeforeground=TEXT, relief="flat", font=(FONT, 10), padx=10, pady=4, bd=0,
                                         cursor="hand2", width=6)
        self._unit_menu = tk.Menu(self.unit_button, tearoff=0, bg=PANEL, fg=TEXT, activebackground="#3a4048", font=(FONT, 10))
        from silva.commands.board_units import MENU

        for group, symbols in MENU:
            sub = tk.Menu(self._unit_menu, tearoff=0, bg=PANEL, fg=TEXT, activebackground="#3a4048", font=(FONT, 10))
            for symbol in symbols:
                sub.add_command(label=symbol, command=lambda u=symbol: self._set_unit(u))
            self._unit_menu.add_cascade(label=group, menu=sub)
        self._unit_menu.add_separator()
        self._unit_menu.add_command(label="Type your own...", command=self._custom_unit)
        self.unit_button.config(menu=self._unit_menu)
        self.unit_button.pack(side="right", padx=4)
        entry = tk.Entry(top, textvariable=self.label_var, width=14, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 10))
        entry.pack(side="right", padx=4, ipady=3)
        entry.bind("<Return>", lambda _e: self._save_meta())
        entry.bind("<FocusOut>", lambda _e: self._save_meta())

        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=4)
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._scroll(-1))
        self.canvas.bind("<Button-5>", lambda e: self._scroll(1))
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))

        sheet = tk.Frame(self.root, bg=PANEL)
        sheet.pack(fill="x", padx=14, pady=(0, 12))
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Board.Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=26,
                        bordercolor=PANEL, borderwidth=0, font=(FONT, 10))
        style.configure("Board.Treeview.Heading", background="#30343a", foreground=DIM, relief="flat", font=(FONT, 9, "bold"))
        style.map("Board.Treeview", background=[("selected", "#3a4048")])
        holder = tk.Frame(sheet, bg=PANEL)
        holder.pack(fill="x", padx=8, pady=(8, 4))
        self.table = ttk.Treeview(holder, columns=("price", "qty", "share", "details"), height=5, style="Board.Treeview")
        self.table.bind("<<TreeviewSelect>>", lambda _e: self._select_from_table())
        self.table.heading("#0", text="Item")
        self.table.heading("price", text="Amount")
        self.table.heading("qty", text="How many")
        self.table.heading("share", text="Share")
        self.table.heading("details", text="Details")
        self.table.column("#0", width=220)
        self.table.column("price", width=100, anchor="e")
        self.table.column("qty", width=90, anchor="center")
        self.table.column("share", width=70, anchor="e")
        self.table.column("details", width=300)
        style.configure("Board.Vertical.TScrollbar", background="#30343a", troughcolor=PANEL, bordercolor=PANEL, arrowcolor=DIM)
        bar = ttk.Scrollbar(holder, orient="vertical", command=self.table.yview, style="Board.Vertical.TScrollbar")
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(side="left", fill="x", expand=True)
        bar.pack(side="right", fill="y")
        # scroll wheel over the sheet scrolls the sheet (also with Linux buttons 4/5)
        self.table.bind("<MouseWheel>", lambda e: (self.table.yview_scroll(-1 if e.delta > 0 else 1, "units"), "break")[1])
        self.table.bind("<Button-4>", lambda e: (self.table.yview_scroll(-1, "units"), "break")[1])
        self.table.bind("<Button-5>", lambda e: (self.table.yview_scroll(1, "units"), "break")[1])
        self.table.bind("<Double-1>", lambda _e: self._edit_selected())
        self.table.bind("<Delete>", lambda _e: self._delete_selected())
        row = tk.Frame(sheet, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(0, 8))
        self.new_name = tk.StringVar()
        self.new_value = tk.StringVar()
        self.new_details = tk.StringVar()
        self._boxes: list[tuple[tk.Entry, tk.StringVar, str]] = []
        self.new_qty = tk.StringVar()
        for var, width, hint in ((self.new_name, 22, "Item"), (self.new_value, 11, "Amount each"), (self.new_qty, 5, "Qty"),
                                 (self.new_details, 22, "Details (optional)")):
            box = tk.Entry(row, textvariable=var, width=width, bg="#30343a", fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 11))
            box.pack(side="left", padx=(0, 6), ipady=5)
            box.bind("<Return>", lambda _e: self._add_from_sheet())
            self._placeholder(box, var, hint)
            self._boxes.append((box, var, hint))
        self.add_button = tk.Button(row, text="Add", command=self._add_from_sheet, bg="#2b6cb0", fg="white", relief="flat",
                                    activebackground="#3182ce", font=(FONT, 10, "bold"), padx=16, pady=4, bd=0)
        self.add_button.pack(side="left", padx=4)
        tk.Button(row, text="Delete", command=self._delete_selected, bg="#4a2c2c", fg="#ffb4b4", relief="flat",
                  activebackground="#5a3434", font=(FONT, 10), padx=12, pady=4, bd=0).pack(side="left", padx=4)
        tk.Button(row, text="Add picture", command=self._choose_pictures, bg=PANEL, fg=TEXT, relief="flat",
                  activebackground="#33373d", activeforeground=TEXT, font=(FONT, 10), padx=12, pady=4, bd=0).pack(side="left", padx=4)
        self.picture_status = tk.StringVar(value="")
        tk.Label(sheet, textvariable=self.picture_status, bg=PANEL, fg=DIM, font=(FONT, 9), anchor="w").pack(fill="x", padx=10, pady=(0, 6))
        # pictures: the button, Ctrl+V after a screenshot (Win+Shift+S), or drop files on the window
        self._dropped: list = []
        self._picture_results: list = []
        self._pictures_waiting: list = []
        self._picture_busy = False
        self.root.bind("<Control-v>", self._paste_picture, add="+")
        self.root.bind("<Control-V>", self._paste_picture, add="+")
        try:
            from silva.gui.file_drop import enable as enable_drop

            if enable_drop(self.root, self._dropped):
                self.picture_status.set("Tip: drop a screenshot here, press Ctrl+V after taking one, or use Add picture.")
        except Exception:
            pass
        self._fill_table()

    def _placeholder(self, box: tk.Entry, var: tk.StringVar, hint: str) -> None:
        def show(_e=None):
            if not var.get():
                box.config(fg=DIM)
                var.set(hint)
                box._hint = True  # type: ignore[attr-defined]

        def hide(_e=None):
            if getattr(box, "_hint", False):
                var.set("")
                box.config(fg=TEXT)
                box._hint = False  # type: ignore[attr-defined]

        box.bind("<FocusIn>", hide, add="+")
        box.bind("<FocusOut>", show, add="+")
        box._hint_text = hint  # type: ignore[attr-defined]
        show()

    def _entry_value(self, var: tk.StringVar, hint: str) -> str:
        value = var.get().strip()
        return "" if value == hint else value

    # ------------------------------------------------------------ data
    def _items(self) -> list[dict]:
        return [i for i in self.board.get("items", []) if float(i.get("value") or 0) >= 0]

    def _save(self) -> None:
        path = store.save_board(self.board)
        store.set_active(self.board["name"])
        try:
            self.file_mtime = path.stat().st_mtime
            self.active_mtime = store.ACTIVE_FILE.stat().st_mtime
        except OSError:
            pass

    def _set_unit(self, unit: str) -> None:
        from silva.commands.board_units import switch_board_unit

        switch_board_unit(self.board, unit)  # same kind converts (fl oz -> mL), other kinds relabel
        self.unit_var.set(self.board["unit"])
        self.label_var.set(self.board.get("label", "Total"))
        self._save()
        self._fill_table()
        self.label_values = self._real_labels()
        self._start_slide()

    def _custom_unit(self) -> None:
        from tkinter import simpledialog

        typed = simpledialog.askstring("Unit", "What does this graph measure in? (for example: bags, laps, cups)", parent=self.root)
        if typed and typed.strip():
            self._set_unit(typed.strip()[:10])

    def _on_moved(self, event) -> None:
        if event.widget is not self.root:
            return
        if self._place_job is not None:
            self.root.after_cancel(self._place_job)
        self._place_job = self.root.after(1200, self._remember_place)

    def _remember_place(self) -> None:
        self._place_job = None
        try:
            store.save_window_place(self.board.get("name", "board"), self.root.geometry())
        except Exception:
            pass

    def _on_close(self) -> None:
        self._remember_place()
        store.unregister_window(self.token)
        self.root.destroy()

    def _save_meta(self) -> None:
        self.board["label"] = self.label_var.get().strip()[:24] or "Total"
        self._save()
        self._fill_table()
        self._draw()

    def _fill_table(self) -> None:
        self.table.delete(*self.table.get_children())
        total = store.total(self.board)
        unit = self.board.get("unit", "$")
        for item in self._items():
            value = float(item.get("value") or 0)
            share = f"{value / total * 100:.0f}%" if total else "0%"
            tag = "c" + item.get("color", "#ffffff").lstrip("#")
            qty = store.item_qty(item)
            count = f"{qty} x {store.money(store.item_each(item), unit)}" if qty > 1 else "1"
            self.table.insert("", "end", iid=item["name"], text="  " + item["name"],
                              values=(store.money(value, unit), count, share, item.get("details", "")), tags=(tag,))
            self.table.tag_configure(tag, foreground=item.get("color", TEXT))

    def _add_from_sheet(self) -> None:
        name = self._entry_value(self.new_name, "Item")
        raw = self._entry_value(self.new_value, "Amount").replace("$", "").replace(",", "").replace("%", "").strip()
        details = self._entry_value(self.new_details, "Details (optional)")
        qty_raw = self._entry_value(self.new_qty, "Qty").strip()
        try:
            value = float(raw)
            qty = max(1, int(float(qty_raw))) if qty_raw else 1
        except ValueError:
            self.root.bell()
            return
        if not name:
            self.root.bell()
            return
        if self.editing and self.editing != name:
            old = store.find_item(self.board, self.editing)
            if old is not None:
                before = [dict(i) for i in self._items()]
                old["name"] = name
                self._carry_renames(before, self._items())
        added = store.add_item(self.board, name, value * qty, details)
        added["each"] = round(value, 4)
        added["qty"] = qty
        self.editing = None
        self.add_button.config(text="Add")
        for box, var, hint in self._boxes:  # empty the boxes and show their hints again
            var.set(hint)
            box.config(fg=DIM)
            box._hint = True  # type: ignore[attr-defined]
        self.root.focus_set()
        self._save()
        self._fill_table()
        self._start_slide()

    def _select_from_table(self) -> None:
        chosen = self.table.selection()
        name = chosen[0] if chosen else None
        if name != self.hover:
            self.hover = name
            if self.slide_job is None:
                self._draw()

    def _edit_selected(self) -> None:
        chosen = self.table.selection()
        if not chosen:
            return
        item = store.find_item(self.board, chosen[0])
        if item is None:
            return
        self.editing = item["name"]
        for box, var, _hint in self._boxes:
            box.config(fg=TEXT)
            box._hint = False  # type: ignore[attr-defined]
        self.new_name.set(item["name"])
        self.new_value.set(f"{store.item_each(item):g}")
        self.new_qty.set(str(store.item_qty(item)))
        self.new_details.set(item.get("details", ""))
        self.add_button.config(text="Save")

    def _percent(self) -> bool:
        return self.board.get("show") == "percent"

    def _toggle_percent(self) -> None:
        self.board["show"] = "amount" if self._percent() else "percent"
        self._save()
        self._draw()

    def _percent_button_text(self) -> None:
        try:
            self.percent_button.config(text="Show amounts" if self._percent() else "Show %")
        except Exception:
            pass

    def _focus_sheet(self) -> None:
        """Bring the window forward with the typing box ready (for "make me a graph sheet")."""
        try:
            self.root.deiconify()
            self.root.lift()
            box = self._boxes[0][0]
            box.focus_force()
            box.event_generate("<FocusIn>")
        except Exception:
            pass

    def _reset_boxes(self) -> None:
        self.editing = None
        self.add_button.config(text="Add")
        for box, var, hint in self._boxes:  # empty the boxes and show their hints again
            var.set(hint)
            box.config(fg=DIM)
            box._hint = True  # type: ignore[attr-defined]

    def _delete_selected(self) -> None:
        for name in self.table.selection():
            store.remove_item(self.board, name)
        self.hover = None
        self._reset_boxes()
        self._save()
        self._fill_table()
        self._start_slide()

    def _new_board(self) -> None:
        base = "New board"
        names = set(store.list_boards())
        name, count = base, 2
        while name in names:
            name, count = f"{base} {count}", count + 1
        self._switch(store.new_board(name), save=True)
        self._rename()

    def _open_menu(self) -> None:
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=TEXT, activebackground="#3a4048", font=(FONT, 10))
        for name in store.list_boards() or ["(no saved boards yet)"]:
            menu.add_command(label=name, command=lambda n=name: self._switch(store.load_board(n)))
        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()
        menu.tk_popup(x, y)

    def _switch(self, board: dict, *, save: bool = False) -> None:
        self._remember_place()
        self.board = board
        self.name = board["name"]
        store.register_window(self.token, board["name"])
        self.root.title(f"Silva graph - {board['name']}")
        self.shown = {}
        self.title_var.set(board["name"])
        self.unit_var.set(board.get("unit", "$"))
        self.label_var.set(board.get("label", "Total cost"))
        if save:
            self._save()
        else:
            store.set_active(board["name"])
        self._apply_transparency()
        self._fill_table()
        self._start_slide(first=True)

    def _rename(self) -> None:
        box = tk.Entry(self.root, bg="#30343a", fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 14, "bold"))
        box.insert(0, self.board["name"])
        box.place(x=self.title.winfo_x() + 14, y=self.title.winfo_y() + 10, width=320)
        box.focus_set()
        box.select_range(0, "end")

        def done(_e=None):
            new = box.get().strip()[:60]
            box.destroy()
            if new and new != self.board["name"]:
                old_path = store.board_path(self.board["name"])
                self.board["name"] = new
                self.title_var.set(new)
                self._save()
                if old_path != store.board_path(new):
                    try:
                        old_path.unlink()
                    except OSError:
                        pass

        box.bind("<Return>", done)
        box.bind("<FocusOut>", done)
        box.bind("<Escape>", lambda _e: box.destroy())

    def _toggle_clear(self) -> None:
        self.board["transparent"] = not self.board.get("transparent", False)
        self._save()
        self._apply_transparency()

    def _apply_transparency(self) -> None:
        clear = bool(self.board.get("transparent", False))
        try:
            if sys.platform == "win32":
                # The window background becomes invisible; the ring, lines, text and sheet stay.
                self.root.attributes("-transparentcolor", BG if clear else "")
            else:
                self.root.attributes("-alpha", 0.82 if clear else 1.0)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ watching for voice changes
    def _poll(self) -> None:
        try:
            active_m = store.ACTIVE_FILE.stat().st_mtime if store.ACTIVE_FILE.exists() else 0.0
            if active_m != self.active_mtime:
                self.active_mtime = active_m
                import json

                info = json.loads(store.ACTIVE_FILE.read_text(encoding="utf-8"))
                target = info.get("target", info.get("name"))
                mine = target == "*" or str(target or "").lower() == str(self.board.get("name", "")).lower()
                command = info.get("command")
                if mine and command == "close":
                    self._on_close()
                    return
                if mine and command == "sheet":
                    self._focus_sheet()
                if mine and command == "front":
                    self.root.deiconify()
                    self.root.lift()
            if self._dropped:
                dropped, self._dropped[:] = list(self._dropped), []
                self._queue_pictures(dropped)
            while self._picture_results:
                self._picture_done(*self._picture_results.pop(0))
            now = time.time()
            if now - self._beat > 2.0:  # "this window is still open" for Silva
                self._beat = now
                store.touch_window(self.token)
            path = store.board_path(self.board.get("name", "board"))
            mtime = path.stat().st_mtime if path.exists() else 0.0
            if mtime != self.file_mtime:
                self.file_mtime = mtime
                fresh = store.load_board(self.board.get("name", "board"))
                if fresh.get("items") != self.board.get("items") or fresh.get("transparent") != self.board.get("transparent") \
                        or fresh.get("unit") != self.board.get("unit") or fresh.get("label") != self.board.get("label") \
                        or fresh.get("show") != self.board.get("show"):
                    self._carry_renames(self.board.get("items", []), fresh.get("items", []))
                    self.board = fresh
                    self.unit_var.set(fresh.get("unit", "$"))
                    self.label_var.set(fresh.get("label", "Total cost"))
                    self._apply_transparency()
                    self._fill_table()
                    self._start_slide()
        except Exception:
            pass
        self.root.after(POLL_MS, self._poll)

    # ------------------------------------------------------------ sliding animation
    def _real_labels(self) -> dict[str, tuple[float, int]]:
        items = self._items()
        total = sum(float(i.get("value") or 0) for i in items) or 1.0
        return {i["name"]: (float(i.get("value") or 0), round(float(i.get("value") or 0) / total * 100)) for i in items}

    def _carry_renames(self, old_items: list, new_items: list) -> None:
        """A renamed item keeps its slice and line (matched by color) instead of draining out
        and filling back in under the new name; its new name arrives with a pulse."""
        old_names = {i.get("name") for i in old_items}
        new_names = {i.get("name") for i in new_items}
        by_color = {i.get("color"): i.get("name") for i in old_items if i.get("name") not in new_names}
        for item in new_items:
            name = item.get("name")
            before = by_color.get(item.get("color"))
            if name in old_names or not before:
                continue
            for store_ in (self.shown, self.label_values, self._paths, self.flash):
                if before in store_:
                    store_[name] = store_.pop(before)
            self.deliveries[name] = time.perf_counter()  # the new name travels out along the line

    def _start_slide(self, *, first: bool = False) -> None:
        if not first:
            current = {i["name"] for i in self._items()}
            now = time.perf_counter()
            k = 0
            for name in list(self.label_values):
                if name not in current and name not in self.holding and name in self._paths and self.shown.get(name, 0) > 0:
                    self.holding[name] = self.shown[name]
                    self.holding_color[name] = getattr(self, "_last_colors", {}).get(name, HUD)
                    self.returns[name] = now + k * 0.12
                    k += 1
            if k and self._pulse_job is None:
                self._pulse_job = self.root.after(PULSE_MS, self._tick_pulses)
        self.slide_from = dict(self.shown)
        if first:
            self.slide_from = {i["name"]: 0.0 for i in self._items()}
            self.label_values = self._real_labels()
            self.deliveries = {}
        self.slide_started = time.perf_counter()
        if self.slide_job is None:
            self._slide()

    def _slide(self) -> None:
        self.slide_job = None
        amount = min(1.0, (time.perf_counter() - self.slide_started) / SLIDE_SECONDS)
        eased = 1 - (1 - amount) ** 3
        targets = {i["name"]: float(i.get("value") or 0) for i in self._items()}
        targets.update(self.holding)  # deleted items stay in the ring until their pulse gets back
        names = list(targets) + [n for n in self.slide_from if n not in targets]
        self.shown = {}
        for name in names:
            start = self.slide_from.get(name, 0.0)
            end = targets.get(name, 0.0)
            self.shown[name] = start + (end - start) * eased
        self._draw()
        if amount < 1.0:
            self.slide_job = self.root.after(FRAME_MS, self._slide)
        else:
            self.shown = dict(targets)  # removed items are gone now
            self._send_deliveries()

    def _sliding(self) -> bool:
        return bool(self.slide_started) and time.perf_counter() - self.slide_started < SLIDE_SECONDS

    def _slide_target(self, name: str) -> float:
        if name in self.holding:
            return self.holding[name]
        item = store.find_item(self.board, name)
        return float(item.get("value") or 0) if item is not None and item.get("name") == name else 0.0

    def _send_deliveries(self) -> None:
        """The ring has its new sizes: now send the new numbers down each line that changed.
        Each item's price and share on the right only update when its pulse arrives."""
        real = self._real_labels()
        for name in list(self.label_values):
            if name not in real and name not in self.holding:
                self.label_values.pop(name, None)  # removed items: their row is already gone
        now = time.perf_counter()
        changed = [n for n in real if self.label_values.get(n) != real[n] and n not in self.deliveries]
        # the item you actually touched goes first, then the others whose share moved
        changed.sort(key=lambda n: 0 if n not in self.label_values or abs(self.label_values[n][0] - real[n][0]) > 1e-9 else 1)
        for k, name in enumerate(changed):
            self.deliveries[name] = now + k * 0.12
        if changed and self._pulse_job is None:
            self._pulse_job = self.root.after(PULSE_MS, self._tick_pulses)

    # ------------------------------------------------------------ drawing (only when something changed)
    def _geometry(self) -> tuple[float, float, float, float]:
        width = max(200, self.canvas.winfo_width())
        height = max(200, self.canvas.winfo_height())
        lanes = max(0, len(self.shown) - 1)
        gap = self._lane_gap()
        # leave room around the ring for the HUD lines that travel around it
        radius = max(60.0, min(height * 0.36, width * 0.2, height / 2 - 30 - lanes * gap))
        cx = max(radius + 30, width * 0.26)
        cy = height / 2
        return cx, cy, radius, width

    def _lane_gap(self) -> float:
        count = max(1, len(self.shown) - 1)
        return 6.0 if count <= 6 else max(3.0, 36.0 / count)

    def _colors(self) -> dict[str, str]:
        colors = {i["name"]: i.get("color", "#ffffff") for i in self._items()}
        colors.update({n: c for n, c in self.holding_color.items() if n not in colors})
        for name in self.shown:
            colors.setdefault(name, "#777777")
        return colors

    def _draw(self) -> None:
        self._percent_button_text()
        c = self.canvas
        c.delete("all")
        cx, cy, r, width = self._geometry()
        ring = max(14.0, r * 0.2)
        names = [n for n in self.shown]
        values = [self.shown[n] for n in names]
        colors = self._colors()
        self._last_colors = {**getattr(self, "_last_colors", {}), **{n: v for n, v in colors.items() if v != "#777777"}}
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=TRACK, width=ring)
        self._draw_hud_rings(cx, cy, r, ring)
        angles = slice_angles(values)
        self._slices = []
        for name, (start, extent) in zip(names, angles):
            if abs(extent) < 0.05:
                continue
            thick = ring + (8 if name == self.hover else 0)
            if abs(extent) >= 359.9:
                c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=colors[name], width=thick)
            else:
                c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent, style="arc",
                             outline=colors[name], width=thick)
            self._slices.append((name, start, extent))
            if self.slide_job is not None or self._sliding():
                moving = abs(self.shown.get(name, 0.0) - self._slide_target(name)) > 1e-6
                if moving and abs(extent) > 1.0:
                    # a bright "fill head", like the light on the update progress bar,
                    # riding the end of the slice as it fills in or drains out
                    edge = start + extent
                    head = _mix(colors[name], "#ffffff", 0.6)
                    c.create_arc(cx - r, cy - r, cx + r, cy + r, start=edge, extent=min(8.0, abs(extent)),
                                 style="arc", outline=_mix(colors[name], "#ffffff", 0.3), width=thick)
                    c.create_arc(cx - r, cy - r, cx + r, cy + r, start=edge, extent=min(2.5, abs(extent)),
                                 style="arc", outline=head, width=thick + 4)
        total = sum(values)
        if all(float(i.get("value") or 0).is_integer() for i in self._items()):
            total = round(total)  # no "$1,568.00" while the ring is sliding
        unit = self.board.get("unit", "$")
        c.create_text(cx, cy - 12, text=self.board.get("label", "Total cost"), fill=DIM, font=(FONT, 11))
        if self._percent():
            c.create_text(cx, cy + 12, text="100%" if names else "0%", fill=TEXT, font=(FONT, 18, "bold"))
            if unit != "%":
                c.create_text(cx, cy + 34, text="of " + store.money(total, unit), fill=DIM, font=(FONT, 9))
        else:
            c.create_text(cx, cy + 14, text=store.money(total, unit), fill=TEXT, font=(FONT, 18, "bold"))
        if not names:
            c.create_text(cx, cy + r + ring + 14, text="Add an item below, or say: add concrete 378 to the board", fill=DIM, font=(FONT, 10))
        self._draw_legend(cx, cy, r, ring, width, names, values, angles, colors)

    def _route(self, cx, cy, r, ring, start, extent):
        """Where a slice's line leaves the ring. Lines go straight out from their slice, then
        travel around the ring on their own 'orbit' (HUD style) to the right-hand side,
        so they never cut across the ring."""
        theta = start + extent / 2  # middle of the slice, degrees (0 = right, 90 = top)
        t = math.radians(theta)
        if math.cos(t) >= math.cos(math.radians(50)):
            exit_deg = theta  # already facing the list: straight out
        else:
            # leave over the top (or under the bottom), above/below the slices that go straight out
            exit_deg = 50.0 if math.sin(t) >= 0 else -50.0
        return theta, exit_deg

    def _draw_hud_rings(self, cx, cy, r, ring) -> None:
        """Thin HUD rings and tick marks around the chart (drawn once, no animation cost)."""
        c = self.canvas
        inner = r - ring / 2 - 8
        c.create_oval(cx - inner, cy - inner, cx + inner, cy + inner, outline=_mix(HUD, BG, 0.75), width=1)
        tick_r = r + ring / 2 + 5
        for k in range(72):
            a = math.radians(k * 5)
            long = k % 6 == 0
            r1, r2 = tick_r, tick_r + (6 if long else 3)
            c.create_line(cx + r1 * math.cos(a), cy - r1 * math.sin(a), cx + r2 * math.cos(a), cy - r2 * math.sin(a),
                          fill=_mix(HUD, BG, 0.55 if long else 0.75), width=1)

    def _line_path(self, cx, cy, outer, theta, exit_deg, orbit, ly, lx) -> list[tuple[float, float]]:
        """The HUD line for one item: out from its slice, around its own orbit if it has to,
        then a 45-degree elbow and a straight run into its label."""
        pts: list[tuple[float, float]] = []
        t = math.radians(theta)
        pts.append((cx + outer * math.cos(t), cy - outer * math.sin(t)))
        pts.append((cx + orbit * math.cos(t), cy - orbit * math.sin(t)))
        sweep = exit_deg - theta
        while sweep > 180:
            sweep -= 360
        while sweep <= -180:
            sweep += 360
        steps = max(1, int(abs(sweep) / 4))
        for k in range(1, steps + 1):
            a = math.radians(theta + sweep * k / steps)
            pts.append((cx + orbit * math.cos(a), cy - orbit * math.sin(a)))
        x, y = pts[-1]
        # a short straight push outward, then a clean 45-degree elbow to the label's height
        e = math.radians(exit_deg)
        x, y = x + 14 * math.cos(e), y - 14 * math.sin(e)
        pts.append((x, y))
        rise = ly - y
        elbow_x = x + abs(rise)
        if elbow_x > lx - 30:  # not enough room for 45 degrees: go steeper
            elbow_x = max(x + 6, lx - 30)
        pts.append((elbow_x, ly))
        pts.append((lx - 16, ly))
        return pts

    @staticmethod
    def _cut(points: list[tuple[float, float]], fraction: float) -> list[tuple[float, float]]:
        """The first part of a line (for the draw-on animation)."""
        if fraction >= 1 or len(points) < 2:
            return points
        lengths = [math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
        goal = sum(lengths) * max(0.0, fraction)
        out = [points[0]]
        for (a, b), seg in zip(zip(points, points[1:]), lengths):
            if goal <= seg:
                k = goal / seg if seg else 0
                out.append((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k))
                return out
            out.append(b)
            goal -= seg
        return out

    def _draw_legend(self, cx, cy, r, ring, width, names, values, angles, colors) -> None:
        c = self.canvas
        height = max(200, c.winfo_height())
        lx = max(cx + r + ring + 150, width * 0.58)
        m = self._metrics()
        row_h = m["row"]
        rows = max(1, int((height - 30) // row_h))
        total = sum(values) or 1.0
        unit = self.board.get("unit", "$")
        index = {n: k for k, n in enumerate(names)}
        routes = {n: self._route(cx, cy, r, ring, *angles[index[n]]) for n in names}

        def wrap(a: float) -> float:
            while a > 180:
                a -= 360
            while a <= -180:
                a += 360
            return a

        outer = r + ring / 2 + 2
        gap = self._lane_gap()
        travel = sorted(names, key=lambda n: abs(wrap(routes[n][0] - routes[n][1])))
        lane = {n: i for i, n in enumerate([m for m in travel if abs(wrap(routes[m][0] - routes[m][1])) > 0.5])}

        def orbit_of(n: str) -> float:
            return outer + 14 + lane[n] * gap if n in lane else outer + 14

        def depart_y(n: str) -> float:
            theta, exit_deg = routes[n]
            return cy - orbit_of(n) * math.sin(math.radians(exit_deg if n in lane else theta))

        real = {i["name"]: float(i.get("value") or 0) for i in self._items()}
        real.update(self.holding)
        order = sorted([n for n in names if n in real], key=depart_y)  # removed items keep their row until their pulse is home
        self.legend_offset = max(0, min(self.legend_offset, max(0, len(order) - rows)))
        visible = order[self.legend_offset:self.legend_offset + rows]
        top = cy - (len(visible) * row_h) / 2 + row_h / 2
        self._legend_boxes = []
        self._qty_boxes = []
        self._paths = {}
        reveal = self._reveal_fraction()
        by_name = {i["name"]: i for i in self._items()}
        for row, name in enumerate(visible):
            k = index[name]
            ly = top + row * row_h
            name_y, money_y, half = ly + m["name_dy"], ly + m["money_dy"], m["half"]
            room = max(60, width - lx - 12)  # space for the name before the window edge
            color = colors[name]
            start, extent = angles[k]
            if abs(extent) >= 0.05:
                theta, exit_deg = routes[name]
                path = self._line_path(cx, cy, outer, theta, exit_deg, orbit_of(name), ly, lx)
                self._paths[name] = path
                shown = self._cut(path, reveal.get(name, 1.0))
                flat = [v for point in shown for v in point]
                hot = name == self.hover
                if len(shown) >= 2:
                    c.create_line(*flat, fill=_mix(color, BG, 0.72), width=5 if hot else 4, joinstyle="miter", capstyle="butt")
                    c.create_line(*flat, fill=color, width=2.2 if hot else 1.3, joinstyle="miter", capstyle="butt")
                # hollow node where the line leaves the slice
                x0, y0 = path[0]
                c.create_oval(x0 - 4, y0 - 4, x0 + 4, y0 + 4, outline=color, width=1.5, fill=BG)
                if reveal.get(name, 1.0) >= 1.0 and name in self.label_values:
                    # end bracket in front of the label, like a targeting callout
                    bx = lx - 16
                    c.create_line(bx + 5, ly - half, bx, ly - half, bx, ly + half, bx + 5, ly + half, fill=color, width=1.3)
                    c.create_oval(bx - 2.5, ly - 2.5, bx + 2.5, ly + 2.5, fill=color, outline="")
            label = self.label_values.get(name)
            if name in self.holding and label is not None:
                # being deleted: its numbers fade while they travel back to the ring
                faded = _mix(color, BG, 0.55)
                c.create_text(lx, name_y, text=self._fit(name, room), anchor="w", fill=faded, font=(FONT, 11, "overstrike"))
                c.create_text(lx, money_y, text=f"{label[1]}%" if self._percent() else store.money(label[0], unit), anchor="w", fill=faded, font=(FONT, 13, "bold"))
                self._legend_boxes.append((name, lx - 20, ly - half - 2, width - 10, ly + half + 2))
                continue
            if label is not None:  # a brand-new item's numbers appear when its first pulse arrives
                glowing = self.flash.get(name, 0.0) > time.perf_counter()
                c.create_text(lx, name_y, text=self._fit(name, room), anchor="w", fill=color if (name == self.hover or glowing) else TEXT, font=(FONT, 11))
                big, small = (f"{label[1]}%", store.money(label[0], unit)) if self._percent() else (store.money(label[0], unit), f"{label[1]}%")
                money_id = c.create_text(lx, money_y, text=big, anchor="w",
                                         fill=_mix(color, "#ffffff", 0.35) if glowing else TEXT, font=(FONT, 13, "bold"))
                right = (c.bbox(money_id) or (0, 0, lx + 80, 0))[2]
                if small == big:
                    small = ""  # amounts are already percents: don't say it twice
                small_id = c.create_text(right + 6, money_y + 1, text=f"({small})" if small else "", anchor="w", fill=color if glowing else DIM, font=(FONT, 10))
                if name in by_name:
                    end = (c.bbox(small_id) or (0, 0, right, 0))[2]
                    self._draw_qty(max(end + 16, lx + 150), money_y, name, store.item_qty(by_name[name]), color)
                if glowing:
                    c.create_rectangle(lx - 8, ly - half - 3, max(right + 50, lx + 150), ly + half + 3, outline=_mix(color, BG, 0.35), width=1)
            self._legend_boxes.append((name, lx - 20, ly - half - 2, width - 10, ly + half + 2))
        hidden = len(order) - len(visible)
        if hidden > 0:
            above = self.legend_offset
            below = hidden - above
            note = "  ".join(t for t in (f"{above} above" if above else "", f"{below} more below" if below else "") if t)
            c.create_text(lx, height - 10, text=f"Scroll for {note}", anchor="w", fill=DIM, font=(FONT, 9))
        if self.hover:
            self._draw_details(self.hover, lx, width)
        self._place_pulses()

    def _draw_qty(self, x: float, y: float, name: str, qty: int, color: str) -> None:
        """  [-]  2  [+]  : how many of this item. Click - or + (or say "add 2 more ...")."""
        c = self.canvas
        m = self._metrics()
        size = m["qty_box"] / 2
        number_w = max(m["count_w"](str(qty)), m["count_w"]("00")) + 14  # room for the number, never touching the buttons
        minus_x = x + size
        number_x = minus_x + size + number_w / 2
        plus_x = number_x + number_w / 2 + size
        for delta, cx in ((-1, minus_x), (1, plus_x)):
            box = (cx - size, y - size, cx + size, y + size)
            dim = delta < 0 and qty <= 1
            c.create_rectangle(*box, outline=_mix(color, BG, 0.75 if dim else 0.3), width=1, fill=PANEL)
            c.create_text(cx, y - 1, text="-" if delta < 0 else "+", fill=DIM if dim else TEXT, font=(FONT, 12, "bold"))
            self._qty_boxes.append((name, delta, *box))
        c.create_text(number_x, y, text=str(qty), fill=TEXT, font=(FONT, 11, "bold"))

    def _metrics(self) -> dict:
        """Row spacing from the real size of the text on this screen (Windows display scaling
        of 125% / 150% makes text bigger than the old fixed spacing)."""
        cached = getattr(self, "_metrics_cache", None)
        scaling = float(self.root.tk.call("tk", "scaling"))
        if cached and cached["scaling"] == scaling:
            return cached
        from tkinter import font as tkfont

        name_f = tkfont.Font(root=self.root, family=FONT, size=11)
        money_f = tkfont.Font(root=self.root, family=FONT, size=13, weight="bold")
        count_f = tkfont.Font(root=self.root, family=FONT, size=11, weight="bold")
        name_h = name_f.metrics("linespace")
        money_h = money_f.metrics("linespace")
        block = name_h + money_h
        cached = {
            "scaling": scaling,
            "row": max(46, block + 14),         # each item's block plus a clear gap
            "name_dy": -block / 2 + name_h / 2,  # name centred in its half of the block
            "money_dy": block / 2 - money_h / 2,
            "half": block / 2 + 1,
            "qty_box": max(18, money_h - 4),
            "count_w": count_f.measure,
            "name_w": name_f.measure,
        }
        self._metrics_cache = cached
        return cached

    def _fit(self, text: str, room: float) -> str:
        """Shorten a long name with ... so it ends before the window edge (the full name is
        in the sheet below and in the hover box)."""
        text = " ".join(str(text or "").split())  # always one line
        key = (text, int(room), self._metrics()["scaling"])
        memo = self.__dict__.setdefault("_fit_cache", {})
        if key in memo:
            return memo[key]
        measure = self._metrics()["name_w"]
        if measure(text) <= room:
            fitted = text
        else:
            cut = text
            while cut and measure(cut + "...") > room:
                cut = cut[:-1]
            fitted = cut.rstrip(" ,-") + "..."
        if len(memo) > 500:
            memo.clear()
        memo[key] = fitted
        return fitted

    def _qty_hit(self, x: float, y: float):
        for name, delta, x0, y0, x1, y1 in getattr(self, "_qty_boxes", []):
            if x0 - 3 <= x <= x1 + 3 and y0 - 3 <= y <= y1 + 3:
                return name, delta
        return None

    def _change_qty(self, name: str, delta: int) -> None:
        item = store.find_item(self.board, name)
        if item is None:
            return
        before = store.item_qty(item)
        if store.set_qty(item, before + delta) == before:
            self.root.bell()  # already at 1: delete the item to take it off
            return
        self.board["last"] = item["name"]
        self._save()
        self._fill_table()
        self._start_slide()

    # ------------------------------------------------------------ pictures -> items
    def _choose_pictures(self) -> None:
        from tkinter import filedialog

        paths = filedialog.askopenfilenames(parent=self.root, title="Pictures of what you want to add",
                                            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.webp"), ("All files", "*.*")])
        self._queue_pictures(list(paths or []))

    def _paste_picture(self, _event=None):
        focus = self.root.focus_get()
        if isinstance(focus, tk.Entry):
            return None  # pasting text into a box: leave it alone
        from silva.commands.board_pictures import clipboard_picture

        path = clipboard_picture()
        if path:
            self._queue_pictures([path])
        else:
            self.picture_status.set("No picture on the clipboard. Take one with Win+Shift+S, then press Ctrl+V here.")
        return "break"

    def _queue_pictures(self, paths: list) -> None:
        pictures = [p for p in paths if str(p).lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"))]
        if not pictures:
            if paths:
                self.picture_status.set("That isn't a picture file (png, jpg, bmp, webp).")
            return
        self._pictures_waiting.extend(pictures)
        self._next_picture()

    def _next_picture(self) -> None:
        """Read one picture at a time, off the window's thread, so the graph never freezes."""
        if self._picture_busy or not self._pictures_waiting:
            return
        import threading

        path = self._pictures_waiting.pop(0)
        self._picture_busy = True
        left = len(self._pictures_waiting)
        self.picture_status.set("Reading the picture..." + (f" ({left} more waiting)" if left else ""))

        def work() -> None:
            try:
                from silva.commands.board_pictures import read_product

                found = read_product(path)
            except Exception:
                found = {"name": "", "each": None, "qty": 1, "text": ""}
            self._picture_results.append((path, found))  # picked up by _poll on the window's thread

        threading.Thread(target=work, name="silva-board-picture", daemon=True).start()

    def _picture_done(self, path: str, found: dict) -> None:
        from silva.commands.board_pictures import add_picture_to_board

        self._picture_busy = False
        item, message = add_picture_to_board(self.board, path, found)
        self.picture_status.set(message + ("  Wrong? Double-click its row to fix it." if item else ""))
        if item is not None:
            self._save()
            self._fill_table()
            self._start_slide()
        self._next_picture()

    # ------------------------------------------------------------ line animation (light)
    def _reveal_fraction(self) -> dict[str, float]:
        """New lines draw themselves in from the ring to the label while their slice grows."""
        out = {}
        amount = min(1.0, (time.perf_counter() - self.slide_started) / SLIDE_SECONDS) if self.slide_started else 1.0
        eased = 1 - (1 - amount) ** 3
        for name in self.shown:
            if self.slide_from.get(name, 0.0) <= 0.0 and amount < 1.0:
                out[name] = eased
        return out

    def _place_pulses(self) -> None:
        """A small bright dot that runs along each line now and then, from the chart to the item.
        Only the dots move (no full redraw), at 15 frames a second, so it costs almost nothing."""
        self.canvas.delete("pulse")
        self._pulse_ids = {}
        for name, path in self._paths.items():
            color = self._colors().get(name, HUD)
            dot = self.canvas.create_oval(-10, -10, -4, -4, fill=_mix(color, "#ffffff", 0.55), outline="", tags="pulse", state="hidden")
            halo = self.canvas.create_oval(-14, -14, -2, -2, outline=_mix(color, BG, 0.4), width=1, tags="pulse", state="hidden")
            self._pulse_ids[name] = (dot, halo, path)
        if self._pulse_job is None and (self._pulses_on() or self.deliveries or self.returns):
            self._pulse_job = self.root.after(PULSE_MS, self._tick_pulses)

    def _pulses_on(self) -> bool:
        mode = getattr(self, "_pulse_mode", None)
        if mode is None:
            try:
                from silva.config import load_config

                mode = bool(load_config().get("board_line_pulses", True))
            except Exception:
                mode = True
            self._pulse_mode = mode
        return mode

    def _tick_pulses(self) -> None:
        self._pulse_job = None
        try:
            if not self.root.winfo_exists():
                return
            if self.root.state() == "iconic" or not self._pulse_ids:
                self._pulse_job = self.root.after(1000, self._tick_pulses)  # minimized: check again slowly
                return
        except tk.TclError:
            return
        now = time.perf_counter()
        redraw = False
        real = None
        ambient = self._pulses_on()
        for k, (name, (dot, halo, path)) in enumerate(self._pulse_ids.items()):
            size = 3
            if name in self.returns:
                # deleting: a dot carries the item back from the list to the ring
                phase = (now - self.returns[name]) / DELIVER_TRAVEL
                size = 5
                if phase >= 1.0:
                    self.returns.pop(name, None)
                    self.holding.pop(name, None)
                    self.label_values.pop(name, None)
                    arrived_home = True
                    self._home_now = True
                    phase = 2.0
                else:
                    phase = 1.0 - phase  # run the line backwards
                    if phase <= 0:
                        phase = 0.0
            elif name in self.deliveries:
                # carrying new numbers: a bigger, brighter dot
                phase = (now - self.deliveries[name]) / DELIVER_TRAVEL
                size = 5
                if phase >= 1.0:
                    real = real or self._real_labels()
                    if name in real:
                        self.label_values[name] = real[name]  # it arrived: update the numbers now
                        self.flash[name] = now + FLASH_SECONDS
                    self.deliveries.pop(name, None)
                    redraw = True
                    phase = 2.0
            elif ambient:
                phase = ((now + k * 0.7) % PULSE_EVERY) / PULSE_TRAVEL  # stagger lines so they don't all fire together
            else:
                phase = 2.0
            if phase < 0 or phase >= 1.0 or len(path) < 2:
                self.canvas.itemconfigure(dot, state="hidden")
                self.canvas.itemconfigure(halo, state="hidden")
                continue
            x, y = self._cut(path, phase)[-1]
            self.canvas.coords(dot, x - size, y - size, x + size, y + size)
            self.canvas.coords(halo, x - size * 2, y - size * 2, x + size * 2, y + size * 2)
            self.canvas.itemconfigure(dot, state="normal")
            self.canvas.itemconfigure(halo, state="normal")
        for name, until in list(self.flash.items()):
            if until <= now:
                self.flash.pop(name, None)
                redraw = True
        # deliveries for items not on screen (scrolled away) still arrive
        for name in [n for n in self.deliveries if n not in self._pulse_ids]:
            if now - self.deliveries[name] >= DELIVER_TRAVEL:
                real = real or self._real_labels()
                if name in real:
                    self.label_values[name] = real[name]
                self.deliveries.pop(name, None)
        for name in [n for n in self.returns if n not in self._pulse_ids]:  # scrolled out of view
            if now - self.returns[name] >= DELIVER_TRAVEL:
                self.returns.pop(name, None)
                self.holding.pop(name, None)
                self.label_values.pop(name, None)
                self._home_now = True
        if getattr(self, "_home_now", False) and not self.returns:
            # every deleted item is back at the ring: now drain their slices out of it
            self._home_now = False
            self._start_slide()
        elif redraw and self.slide_job is None:
            self._draw()
        busy = ambient or self.deliveries or self.flash or self.returns
        self._pulse_job = self.root.after(PULSE_MS if busy else 500, self._tick_pulses)

    def _draw_details(self, name: str, lx: float, width: float) -> None:
        item = store.find_item(self.board, name)
        if item is None:
            return
        unit = self.board.get("unit", "$")
        total = store.total(self.board) or 1.0
        lines = [name, f"{store.money(float(item['value']), unit)}  ·  {float(item['value']) / total * 100:.1f}% of the total"]
        if store.item_qty(item) > 1:
            lines.append(f"{store.item_qty(item)} x {store.money(store.item_each(item), unit)} each")
        if item.get("details"):
            lines.append(str(item["details"]))
        text = "\n".join(lines)
        x, y = 16, 12
        box = self.canvas.create_text(x + 10, y + 8, text=text, anchor="nw", fill=TEXT, font=(FONT, 10), width=300)
        x1, y1, x2, y2 = self.canvas.bbox(box)
        rect = self.canvas.create_rectangle(x1 - 10, y1 - 8, x2 + 10, y2 + 8, fill=PANEL, outline=item.get("color", DIM))
        self.canvas.tag_lower(rect, box)

    # ------------------------------------------------------------ mouse / touch
    def _on_resize(self, _event) -> None:
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(60, self._after_resize)

    def _after_resize(self) -> None:
        self._resize_job = None
        self._draw()

    def _set_hover(self, name: str | None) -> None:
        if name != self.hover:
            self.hover = name
            if self.slide_job is None:
                self._draw()

    def _on_motion(self, event) -> None:
        for name, x1, y1, x2, y2 in getattr(self, "_legend_boxes", []):
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                self._set_hover(name)
                return
        cx, cy, r, _w = self._geometry()
        ring = max(14.0, r * 0.2)
        dist = math.hypot(event.x - cx, event.y - cy)
        if abs(dist - r) <= ring / 2 + 4:
            angle = math.degrees(math.atan2(cy - event.y, event.x - cx))
            for name, start, extent in getattr(self, "_slices", []):
                lo, hi = start + extent, start
                a = angle
                while a < lo:
                    a += 360
                while a > hi:
                    a -= 360
                if lo <= a <= hi:
                    self._set_hover(name)
                    return
        self._set_hover(None)

    def _on_click(self, event) -> None:
        """Click or tap an item (on the list or its slice) to change or delete it in the sheet."""
        hit = self._qty_hit(event.x, event.y)
        if hit:
            self._change_qty(*hit)
            return
        self._on_motion(event)
        if self.hover:
            try:
                self.table.selection_set(self.hover)
                self.table.see(self.hover)
                self._edit_selected()
            except tk.TclError:
                pass

    def _on_wheel(self, event) -> None:
        self._scroll(-1 if event.delta > 0 else 1)

    def _scroll(self, step: int) -> None:
        self.legend_offset = max(0, self.legend_offset + step)
        self._draw()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    _go_easy_on_the_pc()
    if "--user" in sys.argv:
        index = sys.argv.index("--user")
        if index + 1 < len(sys.argv):
            store.use_user(sys.argv[index + 1], owner=False)  # this person's own boards
    name = None
    if "--board" in sys.argv:
        index = sys.argv.index("--board")
        if index + 1 < len(sys.argv):
            name = sys.argv[index + 1]
    board = CostBoard(name)
    if "--sheet" in sys.argv:
        board.root.after(400, board._focus_sheet)
    board.run()


if __name__ == "__main__":
    main()
