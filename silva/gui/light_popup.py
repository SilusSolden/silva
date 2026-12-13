"""Status window, then the strip layout that matches the Monster light screen.

Cards, power, color, and settings show up only for strips the scan actually found.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import colorchooser

from silva.gui.display_manager import register, unregister
from silva.lights.match import area_from_drag, save_screen_area, set_all_power, snapshot, update_strip

_status: tk.Toplevel | None = None
_layout: tk.Toplevel | None = None
_OPEN_MENUS: dict[str, "StripMenu"] = {}
_BG = "#000000"
_CARD = "#2a2a2a"
_INK = "#f2f2f2"
_MUTED = "#9aa0a6"
_GREEN = "#2ee59d"


def show_light_popup() -> None:
    _schedule(_open_status)


def show_strip_layout() -> None:
    _schedule(_open_layout)


def present_on(parent: tk.Misc) -> None:
    """Open the strip window because the user clicked. The sync never calls this."""
    _open_layout(parent)
    if _layout is None:
        return
    try:
        _layout.deiconify()
        _layout.lift()
        _layout.focus_force()
    except tk.TclError:
        pass


def _schedule(op) -> None:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return
    try:
        parent.after(0, lambda: op(parent))
    except tk.TclError:
        return


def _open_status(parent: tk.Misc) -> None:
    global _status
    if _status is not None:
        try:
            if _status.winfo_exists():
                _status.lift()
                return
        except tk.TclError:
            _status = None
    window = tk.Toplevel(parent)
    window.title("Screen lights")
    window.geometry("460x280")
    window.configure(bg="#101418")
    register(window)
    _status = window

    def close() -> None:
        global _status
        unregister(window)
        _status = None
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)
    title = tk.Label(window, text="Light strips", bg="#101418", fg=_INK, font=("Segoe UI", 14))
    title.pack(anchor="w", padx=16, pady=(14, 4))
    body = tk.Label(window, text="", bg="#101418", fg="#C5D0D8", justify="left", wraplength=420)
    body.pack(anchor="w", padx=16)
    tk.Button(
        window,
        text="Show strip layout",
        command=show_strip_layout,
        bg="#1c1c1c",
        fg=_INK,
        activebackground="#2a2a2a",
        activeforeground=_INK,
        relief="flat",
        padx=12,
        pady=6,
    ).pack(anchor="w", padx=16, pady=16)

    def paint() -> None:
        if not window.winfo_exists():
            return
        state = snapshot()
        strips = state.get("strips") or []
        if state.get("scanning") and not strips:
            text = "Looking for the strips."
        elif not strips:
            text = str(state.get("note") or "No strips saved yet. Open the layout and press Refresh to sync them from the Wi-Fi.")
        else:
            lines = [f"Found {len(strips)} strip{'s' if len(strips) != 1 else ''}."]
            for strip in strips:
                lines.append(f"{strip.get('name', 'Light strip')}   {strip.get('ip', '')}")
            text = "\n".join(lines)
        errors = [str(item) for item in (state.get("errors") or []) if item]
        if errors:
            text = text + "\n" + "\n".join(errors[:4])
        body.configure(text=text)
        window.after(400, paint)

    paint()


def _open_layout(parent: tk.Misc) -> None:
    global _layout
    if _layout is not None:
        try:
            if _layout.winfo_exists():
                _layout.lift()
                return
        except tk.TclError:
            _layout = None
    window = tk.Toplevel(parent)
    window.title("Light strips")
    window.geometry("980x460")
    window.configure(bg=_BG)
    register(window)
    _layout = window

    def close() -> None:
        global _layout
        unregister(window)
        _layout = None
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)
    board = build_strip_board(window)
    board.pack(fill="both", expand=True)

    def paint() -> None:
        if not window.winfo_exists():
            return
        board.sync(snapshot())
        window.after(400, paint)

    paint()


class StripBoard(tk.Frame):
    def __init__(self, parent: tk.Misc):
        super().__init__(parent, bg=_BG)
        self.card_count = 0
        self.cards: list[tk.Frame] = []
        self._ids: tuple[str, ...] | None = None
        self._all_on = True
        self._filter = tk.StringVar(value="All Devices")
        self._images: list[object] = []
        header = tk.Frame(self, bg=_BG)
        header.pack(fill="x", padx=18, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)
        header.grid_columnconfigure(1, weight=1)
        header.grid_columnconfigure(2, weight=1)
        left = tk.Frame(header, bg=_BG)
        left.grid(row=0, column=0, sticky="w")
        badge = tk.Canvas(left, width=46, height=46, bg=_BG, highlightthickness=0)
        badge.pack(side="left", padx=(0, 10))
        badge.create_oval(2, 2, 44, 44, fill="#f4f4f4", outline="#f4f4f4")
        badge.create_text(23, 23, text="SMART", fill="#111111", font=("Segoe UI", 7, "bold"))
        self.filter_menu = tk.OptionMenu(left, self._filter, "All Devices")
        self.filter_menu.configure(bg="#1a1a1a", fg=_INK, activebackground="#2a2a2a", highlightthickness=0, relief="flat")
        self.filter_menu.pack(side="left")
        self._menu_names: tuple[str, ...] = ()
        self._filter.trace_add("write", lambda *_args: self.sync(snapshot(), force=True))
        self.refresh_button = tk.Button(
            header,
            text="Refresh",
            command=self._refresh,
            bg="#1a1a1a",
            fg=_INK,
            activebackground="#2a2a2a",
            activeforeground=_INK,
            relief="flat",
            padx=16,
            pady=6,
        )
        self.refresh_button.grid(row=0, column=1)
        right = tk.Frame(header, bg=_BG)
        right.grid(row=0, column=2, sticky="e")
        tk.Label(right, text="Enable All Devices", bg=_BG, fg=_INK, font=("Segoe UI", 10)).pack(side="left", padx=(0, 8))
        self.enable_switch = tk.Canvas(right, width=48, height=28, bg=_BG, highlightthickness=0, cursor="hand2")
        self.enable_switch.pack(side="left")
        self.enable_switch.bind("<Button-1>", lambda _event: self._toggle_all())
        chroma_row = tk.Frame(self, bg=_BG)
        chroma_row.pack(fill="x", padx=18, pady=(0, 4))
        tk.Label(chroma_row, text="Chroma sync", bg=_BG, fg=_INK, font=("Segoe UI", 10)).pack(side="left")
        self.chroma_sync_switch = tk.Canvas(
            chroma_row, width=48, height=28, bg=_BG, highlightthickness=0, cursor="hand2"
        )
        self.chroma_sync_switch.pack(side="left", padx=(8, 0))
        self.chroma_sync_switch.bind("<Button-1>", lambda _event: self._toggle_chroma_sync())
        off_row = tk.Frame(self, bg=_BG)
        off_row.pack(fill="x", padx=18, pady=(0, 4))
        self.lights_off = tk.BooleanVar(value=False)
        self.lights_off_box = tk.Checkbutton(
            off_row,
            text="Turn lights off",
            variable=self.lights_off,
            command=self._toggle_lights_off,
            bg=_BG,
            fg=_INK,
            selectcolor="#1a1a1a",
            activebackground=_BG,
            activeforeground=_INK,
            font=("Segoe UI", 10),
            highlightthickness=0,
        )
        self.lights_off_box.pack(side="left")
        tk.Label(
            off_row,
            text="Leaves the screens on",
            bg=_BG,
            fg=_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(8, 0))
        self.note = tk.Label(self, text="", bg=_BG, fg=_MUTED, font=("Segoe UI", 11))
        self.note.pack(pady=(8, 0))
        self.errors = tk.Label(
            self, text="", bg=_BG, fg="#e0a060", font=("Segoe UI", 10), wraplength=920, justify="left"
        )
        self.errors.pack(fill="x", padx=18)
        self.row = tk.Frame(self, bg=_BG)
        self.row.pack(expand=True)

    def _refresh(self) -> None:
        from silva.lights.match import refresh_lights

        self.refresh_button.configure(text="Syncing…")
        self.note.configure(text="Refreshing the light sync and looking for the strips.")
        refresh_lights()

    def _toggle_all(self) -> None:
        self._all_on = not self._all_on
        set_all_power(self._all_on)
        _draw_switch(self.enable_switch, self._all_on)
        self.sync(snapshot())

    def _toggle_chroma_sync(self) -> None:
        from silva.lights.chroma import set_sync, sync_enabled

        turning_on = not sync_enabled()
        set_sync(turning_on)
        if turning_on:
            self.note.configure(text="Syncing the strips, then matching their saved screens.")
        self.sync(snapshot())

    def _toggle_lights_off(self) -> None:
        from silva.lights.match import hold_lights

        hold_lights(bool(self.lights_off.get()))

    def sync(self, state: dict, force: bool = False) -> None:
        strips = left_to_right(list(state.get("strips") or []))
        if state.get("scanning") and state.get("chroma_sync"):
            self.refresh_button.configure(text="Syncing…")
        else:
            self.refresh_button.configure(text="Looking…" if state.get("scanning") else "Refresh")
        chosen = self._filter.get()
        visible = strips
        if chosen and chosen != "All Devices":
            visible = [item for item in strips if item.get("name") == chosen or item.get("ip") == chosen]
        names = tuple(["All Devices"] + [str(item.get("name") or item.get("ip")) for item in strips])
        if names != self._menu_names:
            self._menu_names = names
            menu = self.filter_menu["menu"]
            menu.delete(0, "end")
            for name in names:
                menu.add_command(label=name, command=lambda value=name: self._filter.set(value))
        _draw_switch(self.chroma_sync_switch, bool(state.get("chroma_sync")))
        self.lights_off.set(bool(state.get("lights_off")))
        note = str(state.get("note") or "")
        if state.get("chroma_sync") and state.get("chroma_note") and not state.get("scanning"):
            note = str(state.get("chroma_note") or note)
        if note:
            self.note.configure(text=note)
        elif not visible:
            if state.get("scanning"):
                self.note.configure(text="Looking for strips on the Wi-Fi…")
            elif state.get("looked"):
                self.note.configure(text="No strips answered on the Wi-Fi.")
            else:
                self.note.configure(text="Press Refresh to look for the strips.")
        else:
            self.note.configure(text="")
        err_lines = [str(item) for item in (state.get("errors") or []) if item]
        self.errors.configure(text=("\n".join(err_lines[:6])) if err_lines else "")
        _draw_switch(self.enable_switch, self._all_on)
        ids = tuple(str(item.get("ip") or "") for item in visible)
        if ids != self._ids or force:
            self._ids = ids
            self._rebuild(visible)
        else:
            for card, strip in zip(self.cards, visible):
                card.apply(strip)

    def _rebuild(self, strips: list[dict]) -> None:
        for child in self.row.winfo_children():
            child.destroy()
        self.cards = []
        self._images = []
        self.card_count = len(strips)
        if not strips:
            return
        for strip in strips:
            card = _StripCard(self.row, strip, self)
            card.pack(side="left", padx=18, pady=12)
            self.cards.append(card)


def left_to_right(strips: list[dict]) -> list[dict]:
    """Put the left monitor's strip on the left of the window, including after an update."""
    from silva.lights.match import left_to_right as saved_order

    return saved_order(strips)


def build_strip_board(parent: tk.Misc) -> StripBoard:
    return StripBoard(parent)


class _StripCard(tk.Frame):
    def __init__(self, parent: tk.Misc, strip: dict, board: StripBoard):
        super().__init__(parent, bg=_CARD, padx=16, pady=14, highlightthickness=1, highlightbackground="#3a3a3a")
        self.strip = strip
        self.board = board
        self._paint_sig = None
        self.held = tk.BooleanVar(value=bool(strip.get("held_off")))
        self.held_box = tk.Checkbutton(
            self,
            text="Turn this light off",
            variable=self.held,
            command=self._toggle_held,
            bg=_CARD,
            fg=_INK,
            selectcolor="#1a1a1a",
            activebackground=_CARD,
            activeforeground=_INK,
            font=("Segoe UI", 9),
            highlightthickness=0,
        )
        self.held_box.pack(anchor="w", pady=(0, 8))
        self.power_button = tk.Button(
            self,
            text="On",
            command=self._power,
            bg=_GREEN,
            fg="#102018",
            activebackground="#1fb87a",
            relief="flat",
            width=4,
            cursor="hand2",
        )
        top = tk.Frame(self, bg=_CARD)
        top.pack()
        self.wheel = tk.Label(top, bg=_CARD)
        self.wheel.pack(side="left", padx=(0, 10))
        words = tk.Frame(top, bg=_CARD)
        words.pack(side="left", anchor="n")
        self.status = tk.Label(words, text="", bg=_CARD, fg=_GREEN, font=("Segoe UI", 9, "bold"))
        self.status.pack(anchor="e")
        self.name = tk.Label(words, text="", bg=_CARD, fg=_INK, font=("Segoe UI", 11), justify="right")
        self.name.pack(anchor="e")
        controls = tk.Frame(self, bg=_CARD)
        controls.pack(pady=(16, 0))
        self.power_button.pack(in_=controls, side="left", padx=8)
        self.color_button = tk.Button(
            controls,
            text="Color",
            command=self._color,
            bg="#3a3a3a",
            fg=_INK,
            activebackground="#4a4a4a",
            relief="flat",
            width=6,
            cursor="hand2",
        )
        self.color_button.pack(side="left", padx=8)
        self.settings_button = tk.Button(
            controls,
            text="≡",
            command=self._settings,
            bg="#3a3a3a",
            fg=_INK,
            activebackground="#4a4a4a",
            relief="flat",
            width=3,
            font=("Segoe UI", 14),
            cursor="hand2",
        )
        self.settings_button.pack(side="left", padx=8)
        self.wheel.bind("<Button-1>", lambda _event: self._color())
        self._paint()

    def _toggle_held(self) -> None:
        from silva.lights.match import hold_one, strip_marker

        hold_one(strip_marker(self.strip), bool(self.held.get()))

    def apply(self, strip: dict) -> None:
        self.strip = strip
        held = bool(strip.get("held_off"))
        if bool(self.held.get()) != held:
            self.held.set(held)
        signature = (
            bool(strip.get("power", True)),
            str(strip.get("color") or ""),
            str(strip.get("name") or ""),
            int(strip.get("brightness", 100) or 100),
            bool(strip.get("online", True)),
            str(strip.get("source") or ""),
            bool(strip.get("area")),
        )
        if signature != self._paint_sig:
            self._paint_sig = signature
            self._paint()

    def _paint(self) -> None:
        power = bool(self.strip.get("power", True))
        online = bool(self.strip.get("online", True))
        if not online:
            self.status.configure(text="Offline", fg=_MUTED)
        elif power:
            self.status.configure(text="Online", fg=_GREEN)
        else:
            self.status.configure(text="Off", fg=_MUTED)
        where = "Bluetooth" if str(self.strip.get("source") or "") == "bluetooth" else "Wi-Fi"
        if self.strip.get("area"):
            where = f"{where} · screen saved"
        self.name.configure(text=f"{self.strip.get('name', 'Light strip')}\n{where}")
        shown = _shown_color(self.strip)
        image = _wheel_photo(self, shown)
        self.board._images.append(image)
        self.wheel.configure(image=image)
        self.power_button.configure(
            text="On" if power else "Off",
            bg=_GREEN if power else "#3a3a3a",
            fg="#102018" if power else _INK,
        )
        self.color_button.configure(bg=shown, fg="#102018" if power else _INK)

    def _power(self) -> None:
        ip = str(self.strip.get("ip") or "")
        update_strip(ip, power=not bool(self.strip.get("power", True)))
        self.board.sync(snapshot())
        menu = _OPEN_MENUS.get(ip)
        if menu is not None:
            menu.refresh()

    def _color(self) -> None:
        ip = str(self.strip.get("ip") or "")
        chosen = colorchooser.askcolor(color=str(self.strip.get("color") or "#ffffff"), parent=self)
        if not chosen or not chosen[1]:
            return
        update_strip(ip, color=str(chosen[1]), match="")
        self.board.sync(snapshot())
        menu = _OPEN_MENUS.get(ip)
        if menu is not None:
            menu.refresh()

    def _settings(self) -> None:
        _open_strip_menu(self, str(self.strip.get("ip") or ""), self.board)


def _shown_color(strip: dict) -> str:
    if not strip.get("power", True):
        return "#242424"
    return _dim(str(strip.get("color") or "#ffffff"), int(strip.get("brightness", 100) or 100))


def _dim(color: str, brightness: int) -> str:
    text = color.lstrip("#")
    if len(text) != 6:
        return "#ffffff"
    try:
        red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return "#ffffff"
    scale = max(0, min(100, brightness)) / 100
    return f"#{int(red * scale):02x}{int(green * scale):02x}{int(blue * scale):02x}"


def _wheel_photo(widget: tk.Widget, fill: str):
    from PIL import Image, ImageDraw, ImageTk

    size = 78
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pixels = image.load()
    center = size / 2
    for y in range(size):
        for x in range(size):
            dx = x - center
            dy = y - center
            dist = math.hypot(dx, dy)
            if 24 <= dist <= 36:
                import colorsys

                hue = (math.degrees(math.atan2(dy, dx)) + 90) % 360
                red, green, blue = colorsys.hsv_to_rgb(hue / 360, 1, 1)
                pixels[x, y] = (int(red * 255), int(green * 255), int(blue * 255), 255)
    draw = ImageDraw.Draw(image)
    draw.ellipse((26, 26, 52, 52), fill=fill)
    return ImageTk.PhotoImage(image, master=widget)


def _draw_power(canvas: tk.Canvas, on: bool) -> None:
    canvas.delete("all")
    fill = _GREEN if on else "#3a3a3a"
    ink = "#102018" if on else "#d7d7d7"
    canvas.create_oval(2, 2, 34, 34, fill=fill, outline=fill)
    canvas.create_arc(11, 11, 25, 27, start=50, extent=260, style="arc", outline=ink, width=2)
    canvas.create_line(18, 8, 18, 16, fill=ink, width=2)


def _draw_color(canvas: tk.Canvas, color: str) -> None:
    canvas.delete("all")
    canvas.create_oval(2, 2, 34, 34, fill="#3a3a3a", outline="#3a3a3a")
    canvas.create_oval(8, 8, 28, 28, fill=color, outline=color)


def _draw_settings(canvas: tk.Canvas) -> None:
    canvas.delete("all")
    canvas.create_oval(2, 2, 34, 34, fill="#3a3a3a", outline="#3a3a3a")
    for offset, knob in ((8, 8), (16, 20), (24, 12)):
        canvas.create_line(8, offset, 28, offset, fill="#d7d7d7", width=2)
        canvas.create_oval(knob, offset - 3, knob + 6, offset + 3, fill="#d7d7d7", outline="#d7d7d7")


def _draw_switch(canvas: tk.Canvas, on: bool) -> None:
    canvas.delete("all")
    color = _GREEN if on else "#555555"
    canvas.create_oval(1, 4, 23, 26, fill=color, outline=color)
    canvas.create_oval(25, 4, 47, 26, fill=color, outline=color)
    canvas.create_rectangle(12, 4, 36, 26, fill=color, outline=color)
    knob = 24 if on else 2
    canvas.create_oval(knob, 3, knob + 22, 25, fill="#f5f5f5", outline="#f5f5f5")


def _open_strip_menu(parent: tk.Widget, ip: str, board: StripBoard) -> None:
    current = _OPEN_MENUS.get(ip)
    if current is not None:
        try:
            if current.window.winfo_exists():
                current.window.lift()
                current.refresh()
                return
        except tk.TclError:
            _OPEN_MENUS.pop(ip, None)
    strip = _strip_by_ip(ip)
    if not strip:
        return
    _OPEN_MENUS[ip] = StripMenu(parent, strip, board)


def _strip_by_ip(ip: str) -> dict | None:
    for strip in snapshot().get("strips") or []:
        if strip.get("ip") == ip:
            return strip
    return None


class StripMenu:
    """The control sheet from the Monster app: power, color, brightness, chroma, and zones."""

    def __init__(self, parent: tk.Widget, strip: dict, board: StripBoard):
        self.ip = str(strip.get("ip") or "")
        self.board = board
        self.window = tk.Toplevel(parent)
        self.window.title(str(strip.get("name") or "Light strip"))
        self.window.configure(bg="#2b2b2b")
        self.window.geometry("560x360")
        register(self.window)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        body = tk.Frame(self.window, bg="#2b2b2b")
        body.pack(fill="both", expand=True, padx=8, pady=8)
        left = tk.Frame(body, bg="#2b2b2b")
        left.pack(side="left", padx=8, anchor="n")
        self.wheel = tk.Label(left, bg="#2b2b2b", cursor="hand2")
        self.wheel.pack()
        self.wheel.bind("<Button-1>", lambda _event: self._pick_color())
        self.title = tk.Label(left, text="", bg="#2b2b2b", fg=_INK, font=("Segoe UI", 10))
        self.title.pack()
        self.online = tk.Label(left, text="Equipment Online", bg="#2b2b2b", fg=_GREEN, font=("Segoe UI", 8))
        self.online.pack()
        right = tk.Frame(body, bg="#2b2b2b")
        right.pack(side="left", fill="both", expand=True, padx=8)
        self.power_switch = self._row_switch(right, "Power On/Off", self._toggle_power)
        self.color_dot = tk.Canvas(right, width=18, height=18, bg="#2b2b2b", highlightthickness=0, cursor="hand2")
        color_row = tk.Frame(right, bg="#2b2b2b")
        color_row.pack(fill="x", pady=4)
        tk.Label(color_row, text="Color", bg="#2b2b2b", fg=_INK, width=22, anchor="w").pack(side="left")
        self.color_dot.pack(in_=color_row, side="right")
        self.color_dot.bind("<Button-1>", lambda _event: self._pick_color())
        tk.Label(right, text="Brightness", bg="#2b2b2b", fg=_INK, anchor="w").pack(fill="x")
        self.brightness = tk.Scale(
            right,
            from_=5,
            to=100,
            orient="horizontal",
            bg="#2b2b2b",
            fg=_GREEN,
            highlightthickness=0,
            troughcolor="#3dff8a",
            command=self._brightness,
        )
        self.brightness.pack(fill="x")
        self.chroma_switch = self._row_switch(right, "Enable Razer Chroma RGB", self._toggle_chroma)
        tk.Button(
            right,
            text="Match a screen",
            command=self._match_screen,
            bg="#3a3a3a",
            fg=_INK,
            activebackground="#4a4a4a",
            relief="flat",
            anchor="w",
            cursor="hand2",
        ).pack(fill="x", pady=(8, 0))
        self.screen_note = tk.Label(right, text="", bg="#2b2b2b", fg=_MUTED, anchor="w", justify="left", wraplength=280)
        self.screen_note.pack(fill="x", pady=(4, 0))
        tk.Button(
            right,
            text="Set Zone",
            command=self._toggle_zones,
            bg="#2b2b2b",
            fg=_INK,
            activebackground="#3a3a3a",
            relief="flat",
            anchor="w",
        ).pack(fill="x", pady=(6, 0))
        self.zones_panel = tk.Frame(body, bg="#1e1e1e", padx=10, pady=8)
        tk.Label(self.zones_panel, text="Basic", bg="#1e1e1e", fg=_INK, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.zone_dots: list[list[tk.Canvas]] = []
        for index in range(4):
            row = tk.Frame(self.zones_panel, bg="#1e1e1e")
            row.pack(anchor="w", pady=3)
            tk.Label(row, text=f"Zone {index + 1}", bg="#1e1e1e", fg=_INK, width=8, anchor="w").pack(side="left")
            dots = []
            for slot in range(4):
                dot = tk.Canvas(row, width=16, height=16, bg="#1e1e1e", highlightthickness=0, cursor="hand2")
                dot.pack(side="left", padx=3)
                dot.bind("<Button-1>", lambda _event, zone=index, place=slot: self._toggle_dot(zone, place))
                dots.append(dot)
            self.zone_dots.append(dots)
        self._zones_shown = False
        self._wheel_image = None
        self.refresh()

    def _row_switch(self, parent: tk.Widget, label: str, command) -> tk.Canvas:
        row = tk.Frame(parent, bg="#2b2b2b")
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, bg="#2b2b2b", fg=_INK, anchor="w").pack(side="left")
        switch = tk.Canvas(row, width=48, height=28, bg="#2b2b2b", highlightthickness=0, cursor="hand2")
        switch.pack(side="right")
        switch.bind("<Button-1>", lambda _event: command())
        return switch

    def refresh(self) -> None:
        strip = _strip_by_ip(self.ip)
        if not strip:
            return
        self.title.configure(text=str(strip.get("name") or "Light strip"))
        power = bool(strip.get("power", True))
        self.online.configure(
            text="Equipment Online" if power and strip.get("online", True) else "Off",
            fg=_GREEN if power else _MUTED,
        )
        shown = _shown_color(strip)
        self._wheel_image = _wheel_photo(self.wheel, shown)
        self.wheel.configure(image=self._wheel_image)
        _draw_switch(self.power_switch, power)
        self.color_dot.delete("all")
        self.color_dot.create_oval(1, 1, 16, 16, fill=str(strip.get("color") or "#ffffff"), outline="")
        if int(self.brightness.get()) != int(strip.get("brightness", 100) or 100):
            self.brightness.set(int(strip.get("brightness", 100) or 100))
        _draw_switch(self.chroma_switch, bool(strip.get("chroma")))
        self.screen_note.configure(text=_screen_note(strip))
        zones = strip.get("zones") or []
        for zone_index, dots in enumerate(self.zone_dots):
            slots = zones[zone_index] if zone_index < len(zones) else []
            for slot, dot in enumerate(dots):
                color = str(slots[slot]) if slot < len(slots) and slots[slot] else "#d7d7d7"
                dot.delete("all")
                dot.create_oval(1, 1, 14, 14, fill=color, outline="")

    def _toggle_power(self) -> None:
        strip = _strip_by_ip(self.ip) or {}
        update_strip(self.ip, power=not bool(strip.get("power", True)))
        self.board.sync(snapshot())
        self.refresh()

    def _toggle_chroma(self) -> None:
        strip = _strip_by_ip(self.ip) or {}
        update_strip(self.ip, chroma=not bool(strip.get("chroma")))
        self.board.sync(snapshot())
        self.refresh()

    def _brightness(self, value: str) -> None:
        update_strip(self.ip, brightness=int(float(value)))
        self.board.sync(snapshot())

    def _pick_color(self) -> None:
        strip = _strip_by_ip(self.ip) or {}
        chosen = colorchooser.askcolor(color=str(strip.get("color") or "#ffffff"), parent=self.window)
        if not chosen or not chosen[1]:
            return
        update_strip(self.ip, color=str(chosen[1]), match="")
        self.board.sync(snapshot())
        self.refresh()

    def _match_screen(self) -> None:
        _open_screen_picker(self.window, self.ip, self.board, self.refresh)

    def _toggle_zones(self) -> None:
        if self._zones_shown:
            self.zones_panel.pack_forget()
            self._zones_shown = False
            return
        self.zones_panel.pack(side="left", anchor="n", padx=6)
        self._zones_shown = True
        self.refresh()

    def _toggle_dot(self, zone: int, slot: int) -> None:
        strip = _strip_by_ip(self.ip) or {}
        zones = [list(row) for row in (strip.get("zones") or [])]
        while len(zones) < 4:
            zones.append(["", "", "", ""])
        current = str(zones[zone][slot] or "")
        zones[zone][slot] = "" if current else str(strip.get("color") or "#3dff8a")
        update_strip(self.ip, zones=zones)
        self.refresh()

    def close(self) -> None:
        _OPEN_MENUS.pop(self.ip, None)
        unregister(self.window)
        try:
            self.window.destroy()
        except tk.TclError:
            pass


def _screen_note(strip: dict) -> str:
    area = strip.get("area") if isinstance(strip.get("area"), dict) else {}
    screen = strip.get("screen") if isinstance(strip.get("screen"), dict) else {}
    if not area:
        return "No screen box saved yet."
    name = "the chosen screen"
    try:
        from silva.gui.monitors import ordered_monitors

        for index, mon in enumerate(ordered_monitors(), start=1):
            if mon.left == int(screen.get("left", -99999)) and mon.top == int(screen.get("top", -99999)):
                name = f"screen {index}"
                break
    except (TypeError, ValueError):
        pass
    return f"Following a saved box on {name}. It stays until you change it."


def _open_screen_picker(parent: tk.Widget, ip: str, board: StripBoard, on_saved) -> None:
    from silva.gui.monitors import ordered_monitors

    window = tk.Toplevel(parent)
    window.title("Match a screen")
    window.configure(bg="#2b2b2b")
    window.geometry("420x220")
    register(window)

    def close() -> None:
        unregister(window)
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)
    tk.Label(
        window,
        text="Which desktop should this light follow?",
        bg="#2b2b2b",
        fg=_INK,
        font=("Segoe UI", 11),
    ).pack(padx=16, pady=(16, 8))
    for index, mon in enumerate(ordered_monitors(), start=1):
        title = f"Screen {index}"
        if mon.is_primary:
            title += " (main)"
        title += f"   {mon.width}×{mon.height}"

        def go(monitor=mon, number=index) -> None:
            close()
            ScreenBox(parent, ip, monitor, number, board, on_saved)

        tk.Button(
            window,
            text=title,
            command=go,
            bg="#3a3a3a",
            fg=_INK,
            activebackground="#4a4a4a",
            relief="flat",
            anchor="w",
            cursor="hand2",
        ).pack(fill="x", padx=16, pady=4)


class ScreenBox:
    """A drag box on one monitor. Releasing the mouse saves that area for this strip."""

    def __init__(self, parent: tk.Widget, ip: str, monitor, number: int, board: StripBoard, on_saved):
        self.ip = ip
        self.monitor = monitor
        self.number = number
        self.board = board
        self.on_saved = on_saved
        self._start: tuple[int, int] | None = None
        self._rect: int | None = None
        self.window = tk.Toplevel(parent)
        self.window.overrideredirect(True)
        self.window.geometry(f"{monitor.width}x{monitor.height}+{monitor.left}+{monitor.top}")
        self.window.attributes("-topmost", True)
        try:
            self.window.attributes("-alpha", 0.35)
        except tk.TclError:
            pass
        self.window.configure(bg="#000000", cursor="crosshair")
        self.canvas = tk.Canvas(
            self.window,
            bg="#000000",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(
            monitor.width // 2,
            48,
            text="Click and drag the area this light should follow.\nLet go to save it. Esc cancels.",
            fill="#f4f4f4",
            font=("Segoe UI", 18),
            justify="center",
        )
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.window.after(50, self.window.focus_force)

    def _press(self, event: tk.Event) -> None:
        self._start = (event.x, event.y)
        if self._rect is not None:
            self.canvas.delete(self._rect)
        self._rect = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#3dff8a", width=3
        )

    def _drag(self, event: tk.Event) -> None:
        if self._start is None or self._rect is None:
            return
        self.canvas.coords(self._rect, self._start[0], self._start[1], event.x, event.y)

    def _release(self, event: tk.Event) -> None:
        if self._start is None:
            return
        area = area_from_drag(
            self._start[0],
            self._start[1],
            event.x,
            event.y,
            self.monitor.left,
            self.monitor.top,
        )
        self._start = None
        if area is None:
            return
        screen = {
            "left": self.monitor.left,
            "top": self.monitor.top,
            "right": self.monitor.right,
            "bottom": self.monitor.bottom,
            "index": self.number,
        }
        save_screen_area(self.ip, screen, area)
        try:
            self.board.sync(snapshot())
        except tk.TclError:
            pass
        saved = self.on_saved
        self.close()
        if saved is not None:
            saved()

    def close(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass
