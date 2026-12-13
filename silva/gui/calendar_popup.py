"""Windows-style calendar. Pick a day, type what is happening, and set a reminder."""

from __future__ import annotations

import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from tkinter import ttk

from silva.commands.appointments import (
    calendar_entries,
    check_due_reminders,
    create_appointment,
    reminder_spec,
    reminders_spec,
    remove_appointment,
    update_appointment,
)
from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info

BG = "#F3F3F3"
CARD = "#FFFFFF"
TEXT = "#1A1A1A"
MUTED = "#5C5C5C"
OTHER = "#9A9A9A"
ACCENT = "#0067C0"
HOLIDAY = "#C62828"
ACCENT_SOFT = "#E5F1FB"
LINE = "#E1E1E1"
WHITE = "#FFFFFF"

REMINDER_OPTIONS: tuple[tuple[str, int | None], ...] = (
    ("No reminder", None),
    ("At the time", 0),
    ("15 minutes before", 15),
    ("30 minutes before", 30),
    ("1 hour before", 60),
    ("2 hours before", 120),
    ("1 day before", 1440),
    ("2 days before", 2880),
    ("3 days before", 4320),
    ("1 week before", 10080),
)
DEFAULT_REMINDER = "15 minutes before"
_MAX_REMINDERS = 8
WEEKDAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def touch_screen_available() -> bool:
    """True when Windows reports a touch digitizer, including one plugged in later."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        digitizer = int(user32.GetSystemMetrics(94))
        touches = int(user32.GetSystemMetrics(95))
    except Exception:
        return False
    # NID_INTEGRATED_TOUCH, NID_EXTERNAL_TOUCH, or NID_READY.
    return bool(digitizer & 0x83) or touches > 0

_lock = threading.Lock()
_window: tk.Misc | None = None
_panel: "CalendarPopup | None" = None
_reminders: list["CalendarReminder"] = []


def month_cells(year: int, month: int) -> list[date]:
    """Six weeks of dates, Sunday through Saturday, covering the given month."""
    first = date(year, month, 1)
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return [start + timedelta(days=offset) for offset in range(42)]


def reminder_label(reminder: dict | None) -> str:
    reminder = reminder or {}
    if not reminder.get("enabled"):
        return "No reminder"
    offsets = [int(item) for item in (reminder.get("offsets_minutes") or []) if int(item) > 0]
    if not offsets:
        return "At the time"
    minutes = offsets[0]
    for label, offset in REMINDER_OPTIONS:
        if offset == minutes:
            return label
    if minutes % 10080 == 0:
        weeks = minutes // 10080
        return f"{weeks} week before" if weeks == 1 else f"{weeks} weeks before"
    if minutes % 1440 == 0:
        days = minutes // 1440
        return f"{days} day before" if days == 1 else f"{days} days before"
    if minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour before" if hours == 1 else f"{hours} hours before"
    return f"{minutes} minutes before"


def reminder_from_label(label: str) -> dict:
    for name, offset in REMINDER_OPTIONS:
        if name == label:
            return reminder_spec(offset)
    match = re.search(r"(\d+)\s+minute", label)
    if match:
        return reminder_spec(int(match.group(1)))
    match = re.search(r"(\d+)\s+hour", label)
    if match:
        return reminder_spec(int(match.group(1)) * 60)
    match = re.search(r"(\d+)\s+day", label)
    if match:
        return reminder_spec(int(match.group(1)) * 1440)
    match = re.search(r"(\d+)\s+week", label)
    if match:
        return reminder_spec(int(match.group(1)) * 10080)
    return reminder_spec(15)


def reminder_labels_for(reminder: dict | None) -> list[str]:
    """One label per timer on this event."""
    reminder = reminder or {}
    if not reminder.get("enabled"):
        return ["No reminder"]
    offsets: list[int] = []
    for item in reminder.get("offsets_minutes") or []:
        try:
            minutes = int(item)
        except (TypeError, ValueError):
            continue
        if minutes > 0 and minutes not in offsets:
            offsets.append(minutes)
    if not offsets:
        return ["At the time"]
    return [
        reminder_label({"enabled": True, "offsets_minutes": [minutes]})
        for minutes in sorted(offsets, reverse=True)
    ]


def reminder_summary(reminder: dict | None) -> str:
    labels = [label for label in reminder_labels_for(reminder) if label != "No reminder"]
    return ", ".join(labels)


def _clock(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0")


def _heading(day: date) -> str:
    return day.strftime("%A, %B ") + str(day.day)


class CalendarPopup:
    def __init__(self, parent: tk.Misc, *, user_id: str) -> None:
        self.user_id = user_id
        today = date.today()
        self._view_year = today.year
        self._view_month = today.month
        self.selected = today
        self._editing_id: str | None = None
        self._reminder_vars: list[tk.StringVar] = []
        self._reminder = tk.StringVar(value=DEFAULT_REMINDER)
        self._closed = False
        self._touch = touch_screen_available()
        self._drag_y: int | None = None
        self._dragged = False
        self._drag_item: dict | None = None
        self._reminder_drag_y: int | None = None
        self._reminder_max_height = 188 if self._touch else 112
        self._cell_w = 64 if self._touch else 48
        self._cell_h = 60 if self._touch else 46
        self._button_height = 2 if self._touch else 1
        width, height = (980, 700) if self._touch else (820, 580)
        title_size, month_size, body_size = (20, 16, 13) if self._touch else (16, 14, 10)

        self.dialog = tk.Toplevel(parent)
        register(self.dialog, persistent=True)
        watch_shutdown(self.dialog)
        self.dialog.title("Calendar")
        self.dialog.configure(bg=BG)
        self.dialog.resizable(True, True)
        self.dialog.minsize(720, 520)
        self.dialog.attributes("-topmost", True)
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)
        self.dialog.geometry(geometry_on_monitor(width, height, anchor="center"))

        self._title_font = tkfont.Font(family="Segoe UI", size=title_size, weight="bold")
        self._month_font = tkfont.Font(family="Segoe UI", size=month_size, weight="bold")
        self._body_font = tkfont.Font(family="Segoe UI", size=body_size)
        self._small_font = tkfont.Font(family="Segoe UI", size=body_size - 1)
        self._day_font = tkfont.Font(family="Segoe UI", size=body_size)

        shell = tk.Frame(self.dialog, bg=BG)
        shell.pack(fill="both", expand=True)

        left = tk.Frame(shell, bg=BG)
        left.pack(side="left", fill="y", padx=(16, 8), pady=14)
        right = tk.Frame(shell, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        right.pack(side="left", fill="both", expand=True, padx=(8, 16), pady=14)

        header = tk.Frame(left, bg=BG)
        header.pack(fill="x", pady=(0, 8))
        tk.Label(header, text="Calendar", font=self._title_font, fg=TEXT, bg=BG).pack(side="left")
        tk.Button(
            header, text="Close", font=self._body_font, height=self._button_height, command=self.close
        ).pack(side="right")

        nav = tk.Frame(left, bg=BG)
        nav.pack(fill="x", pady=(0, 8))
        tk.Button(
            nav, text="‹", font=self._month_font, width=3, height=self._button_height, command=self._prev_month
        ).pack(side="left")
        self._month_label = tk.Label(nav, text="", font=self._month_font, fg=TEXT, bg=BG)
        self._month_label.pack(side="left", expand=True)
        tk.Button(
            nav, text="›", font=self._month_font, width=3, height=self._button_height, command=self._next_month
        ).pack(side="left")
        tk.Button(
            nav, text="Today", font=self._body_font, height=self._button_height, command=self._go_today
        ).pack(side="left", padx=(8, 0))

        self._grid = tk.Frame(left, bg=BG)
        self._grid.pack(pady=(4, 0))

        tk.Label(right, text="What's going on", font=self._month_font, fg=TEXT, bg=CARD).pack(
            anchor="w", padx=16, pady=(14, 4)
        )
        self._day_label = tk.Label(right, text="", font=self._body_font, fg=ACCENT, bg=CARD)
        self._day_label.pack(anchor="w", padx=16, pady=(0, 8))

        list_host = tk.Frame(right, bg=CARD)
        list_host.pack(fill="x", padx=16)
        self._events = tk.Canvas(
            list_host, bg=CARD, height=220 if self._touch else 150, highlightthickness=0
        )
        scroll = tk.Scrollbar(list_host, orient="vertical", command=self._events.yview)
        self._events.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self._events.pack(side="left", fill="x", expand=True)
        self._event_list = tk.Frame(self._events, bg=CARD)
        self._event_window = self._events.create_window((0, 0), window=self._event_list, anchor="nw")
        self._event_list.bind("<Configure>", self._on_events_configure)
        self._events.bind("<Configure>", self._on_events_canvas)
        self._events.bind("<MouseWheel>", self._on_mousewheel)
        self._events.bind("<ButtonPress-1>", self._drag_start)
        self._events.bind("<B1-Motion>", self._drag_move)
        self._events.bind("<ButtonRelease-1>", self._drag_end)

        form = tk.Frame(right, bg=CARD)
        form.pack(fill="x", padx=16, pady=(12, 14))
        tk.Label(form, text="On this day", font=self._body_font, fg=TEXT, bg=CARD).pack(anchor="w")
        self._title = tk.StringVar()
        entry = tk.Entry(
            form,
            textvariable=self._title,
            font=self._body_font,
            bg=WHITE,
            fg=TEXT,
            relief="solid",
            borderwidth=1,
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=ACCENT,
        )
        entry.pack(fill="x", ipady=10 if self._touch else 6, pady=(4, 8))
        entry.bind("<Return>", lambda _event: self._save())
        entry.bind("<FocusIn>", self._offer_touch_keyboard)

        time_row = tk.Frame(form, bg=CARD)
        time_row.pack(fill="x", pady=(0, 8))
        tk.Label(time_row, text="Time", font=self._body_font, fg=TEXT, bg=CARD).pack(side="left")
        self._hour = tk.StringVar(value="9")
        self._minute = tk.StringVar(value="00")
        self._ampm = tk.StringVar(value="AM")
        ttk.Combobox(
            time_row, textvariable=self._hour, values=[str(n) for n in range(1, 13)], width=3, state="readonly"
        ).pack(side="left", padx=(8, 2))
        tk.Label(time_row, text=":", font=self._body_font, bg=CARD).pack(side="left")
        ttk.Combobox(
            time_row,
            textvariable=self._minute,
            values=[f"{n:02d}" for n in range(60)],
            width=3,
            state="readonly",
        ).pack(side="left", padx=(2, 6))
        ttk.Combobox(
            time_row, textvariable=self._ampm, values=["AM", "PM"], width=4, state="readonly"
        ).pack(side="left")

        tk.Label(form, text="Reminders", font=self._body_font, fg=TEXT, bg=CARD).pack(anchor="w")
        reminder_host = tk.Frame(form, bg=CARD)
        reminder_host.pack(fill="x", pady=(4, 4))
        self._reminder_canvas = tk.Canvas(
            reminder_host,
            bg=CARD,
            height=self._reminder_max_height,
            highlightthickness=0,
        )
        self._reminder_scroll = tk.Scrollbar(
            reminder_host,
            orient="vertical",
            command=self._reminder_canvas.yview,
            width=22 if self._touch else 14,
        )
        self._reminder_canvas.configure(yscrollcommand=self._on_reminder_scroll)
        self._reminder_canvas.pack(side="left", fill="x", expand=True)
        self._reminder_rows = tk.Frame(self._reminder_canvas, bg=CARD)
        self._reminder_window = self._reminder_canvas.create_window((0, 0), window=self._reminder_rows, anchor="nw")
        self._reminder_rows.bind("<Configure>", self._on_reminder_configure)
        self._reminder_canvas.bind("<Configure>", self._on_reminder_canvas)
        self._bind_reminder_scroll(self._reminder_canvas)
        self._bind_reminder_scroll(self._reminder_rows)
        add_row = tk.Frame(form, bg=CARD)
        add_row.pack(fill="x", pady=(0, 10))
        tk.Button(
            add_row,
            text="+ Add reminder",
            font=self._body_font,
            height=self._button_height,
            command=self._add_reminder_row,
        ).pack(side="left")
        tk.Label(
            add_row,
            text="Each one is removed after its time passes.",
            font=self._small_font,
            fg=MUTED,
            bg=CARD,
        ).pack(side="left", padx=(8, 0))

        buttons = tk.Frame(form, bg=CARD)
        buttons.pack(fill="x")
        self._save_button = tk.Button(
            buttons,
            text="Add to this day",
            font=self._body_font,
            height=self._button_height,
            command=self._save,
        )
        self._save_button.pack(side="left")
        tk.Button(
            buttons,
            text="Clear",
            font=self._body_font,
            height=self._button_height,
            command=self._clear_form,
        ).pack(side="left", padx=(8, 0))
        self._status = tk.StringVar(value="")
        tk.Label(form, textvariable=self._status, font=self._small_font, fg=MUTED, bg=CARD).pack(
            anchor="w", pady=(8, 0)
        )

        self._clear_form()
        self.reload()
        try:
            self.dialog.deiconify()
            self.dialog.lift()
            self.dialog.focus_force()
            entry.focus_set()
        except tk.TclError:
            pass
        log_info("Calendar popup shown.")

    def _bind_reminder_scroll(self, widget: tk.Misc) -> None:
        widget.bind("<MouseWheel>", self._on_reminder_wheel)
        widget.bind("<ButtonPress-1>", self._reminder_drag_start, add="+")
        widget.bind("<B1-Motion>", self._reminder_drag_move, add="+")

    def _on_reminder_configure(self, _event=None) -> None:
        self._fit_reminder_viewport()

    def _on_reminder_canvas(self, event) -> None:
        self._reminder_canvas.itemconfigure(self._reminder_window, width=event.width)

    def _on_reminder_scroll(self, first: str, last: str) -> None:
        self._reminder_scroll.set(first, last)

    def _on_reminder_wheel(self, event) -> str:
        if self._window_alive():
            self._reminder_canvas.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def _reminder_drag_start(self, event) -> None:
        self._reminder_drag_y = event.y_root

    def _reminder_drag_move(self, event) -> None:
        if self._reminder_drag_y is None or not self._window_alive():
            return
        delta = self._reminder_drag_y - event.y_root
        if abs(delta) < 12:
            return
        self._reminder_canvas.yview_scroll(int(delta / 18), "units")
        self._reminder_drag_y = event.y_root

    def _fit_reminder_viewport(self) -> None:
        if not self._window_alive() or getattr(self, "_fitting_reminders", False):
            return
        bbox = self._reminder_canvas.bbox("all")
        if not bbox:
            return
        content_h = max(1, bbox[3] - bbox[1])
        height = min(content_h, self._reminder_max_height)
        self._fitting_reminders = True
        try:
            self._reminder_canvas.configure(height=height, scrollregion=bbox)
        finally:
            self._fitting_reminders = False
        overflows = content_h > self._reminder_max_height + 1
        mapped = bool(self._reminder_scroll.winfo_ismapped())
        if overflows and not mapped:
            self._reminder_scroll.pack(side="right", fill="y")
        elif not overflows and mapped:
            self._reminder_scroll.pack_forget()
            self._reminder_canvas.yview_moveto(0)

    def _on_events_configure(self, _event=None) -> None:
        self._events.configure(scrollregion=self._events.bbox("all"))

    def _on_events_canvas(self, event) -> None:
        self._events.itemconfigure(self._event_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        if self._window_alive():
            self._events.yview_scroll(int(-event.delta / 120), "units")

    def _drag_start(self, event, item: dict | None = None) -> None:
        self._drag_y = event.y_root
        self._dragged = False
        self._drag_item = item

    def _drag_move(self, event) -> None:
        if self._drag_y is None or not self._window_alive():
            return
        delta = self._drag_y - event.y_root
        if abs(delta) < 12:
            return
        self._dragged = True
        self._events.yview_scroll(int(delta / 18), "units")
        self._drag_y = event.y_root

    def _drag_end(self, _event) -> None:
        item = self._drag_item
        dragged = self._dragged
        self._drag_y = None
        self._drag_item = None
        self._dragged = False
        if item is not None and not dragged:
            self._edit(item)

    def _offer_touch_keyboard(self, _event=None) -> None:
        if not self._touch:
            return
        try:
            import os

            keyboard = r"C:\Program Files\Common Files\microsoft shared\ink\TabTip.exe"
            if os.path.isfile(keyboard):
                os.startfile(keyboard)
        except Exception:
            pass

    def _window_alive(self) -> bool:
        try:
            return bool(self.dialog.winfo_exists())
        except tk.TclError:
            return False

    def _prev_month(self) -> None:
        if self._view_month == 1:
            self._view_month = 12
            self._view_year -= 1
        else:
            self._view_month -= 1
        self.reload()

    def _next_month(self) -> None:
        if self._view_month == 12:
            self._view_month = 1
            self._view_year += 1
        else:
            self._view_month += 1
        self.reload()

    def _go_today(self) -> None:
        today = date.today()
        self._view_year = today.year
        self._view_month = today.month
        self.selected = today
        self.reload()

    def _select(self, day: date) -> None:
        self.selected = day
        self._view_year = day.year
        self._view_month = day.month
        self.reload()

    def reload(self) -> None:
        if not self._window_alive():
            return
        try:
            check_due_reminders(self.user_id, deliver=False)
        except Exception:
            pass
        self._month_label.configure(text=date(self._view_year, self._view_month, 1).strftime("%B %Y"))
        self._day_label.configure(text=_heading(self.selected))
        self._paint_days()
        self._paint_events()

    def _range(self) -> tuple[datetime, datetime]:
        cells = month_cells(self._view_year, self._view_month)
        start = datetime(cells[0].year, cells[0].month, cells[0].day)
        end = datetime(cells[-1].year, cells[-1].month, cells[-1].day) + timedelta(days=1)
        return start, end

    def _events_by_day(self) -> dict[date, list[dict]]:
        start, end = self._range()
        grouped: dict[date, list[dict]] = {}
        for item in calendar_entries(self.user_id, start, end):
            try:
                when = datetime.fromisoformat(item["when"])
            except (KeyError, TypeError, ValueError):
                continue
            grouped.setdefault(when.date(), []).append(item)
        return grouped

    def _paint_days(self) -> None:
        for child in self._grid.winfo_children():
            child.destroy()
        today = date.today()
        grouped = self._events_by_day()
        for column, name in enumerate(WEEKDAYS):
            heading = tk.Frame(self._grid, bg=BG, width=self._cell_w, height=22 if self._touch else 18)
            heading.pack_propagate(False)
            heading.grid(row=0, column=column, padx=1)
            tk.Label(heading, text=name, font=self._small_font, fg=MUTED, bg=BG).pack(expand=True)
        for index, day in enumerate(month_cells(self._view_year, self._view_month)):
            selected = day == self.selected
            in_month = day.month == self._view_month
            if selected:
                bg, fg, border = ACCENT, WHITE, ACCENT
            elif day == today:
                bg, fg, border = ACCENT_SOFT, TEXT, ACCENT
            elif in_month:
                bg, fg, border = CARD, TEXT, LINE
            else:
                bg, fg, border = BG, OTHER, BG
            cell = tk.Frame(
                self._grid,
                bg=bg,
                width=self._cell_w,
                height=self._cell_h,
                highlightthickness=1,
                highlightbackground=border,
            )
            cell.pack_propagate(False)
            cell.grid(row=1 + index // 7, column=index % 7, padx=1, pady=1)
            label = tk.Label(cell, text=str(day.day), font=self._day_font, fg=fg, bg=bg)
            label.pack(pady=(4, 0))
            dot_label = None
            day_items = grouped.get(day) or []
            if day_items:
                has_saved = any(not item.get("holiday") for item in day_items)
                dot = WHITE if selected else (ACCENT if has_saved else HOLIDAY)
                dot_label = tk.Label(cell, text="●", font=self._small_font, fg=dot, bg=bg)
                dot_label.pack()
            self._bind_day(cell, day)
            self._bind_day(label, day)
            if dot_label is not None:
                self._bind_day(dot_label, day)

    def _paint_events(self) -> None:
        for child in self._event_list.winfo_children():
            child.destroy()
        start = datetime(self.selected.year, self.selected.month, self.selected.day)
        items = calendar_entries(self.user_id, start, start + timedelta(days=1))
        if not items:
            tk.Label(
                self._event_list,
                text="Nothing on this day yet.",
                font=self._body_font,
                fg=MUTED,
                bg=CARD,
            ).pack(anchor="w", pady=6)
            return
        for item in items:
            self._add_event_row(item)

    def _bind_day(self, widget: tk.Misc, day: date) -> None:
        widget.bind("<Button-1>", lambda _event, chosen=day: self._select(chosen))

    def _add_event_row(self, item: dict) -> None:
        try:
            when = datetime.fromisoformat(item["when"])
        except (KeyError, TypeError, ValueError):
            return
        row = tk.Frame(self._event_list, bg=CARD)
        row.pack(fill="x", pady=3)
        if item.get("holiday"):
            caption = str(item.get("title") or "Holiday")
            fg = HOLIDAY
        else:
            caption = f"{_clock(when)}   {item.get('title') or 'Appointment'}"
            fg = TEXT
        label = tk.Label(row, text=caption, font=self._body_font, fg=fg, bg=CARD, anchor="w")
        label.pack(side="left", fill="x", expand=True)
        if item.get("holiday"):
            label.bind(
                "<Button-1>",
                lambda _event, title=str(item.get("title") or "Holiday"): self._status.set(
                    f"{title} is already on this day."
                ),
            )
            return
        extra = reminder_summary(item.get("reminder"))
        if extra:
            tk.Label(row, text=extra, font=self._small_font, fg=MUTED, bg=CARD).pack(side="left", padx=(6, 6))
        tk.Button(
            row,
            text="Delete",
            font=self._small_font,
            height=self._button_height,
            command=lambda item_id=str(item.get("id") or ""): self._delete(item_id),
        ).pack(side="right")
        label.bind("<ButtonPress-1>", lambda event, current=item: self._drag_start(event, current))
        label.bind("<B1-Motion>", self._drag_move)
        label.bind("<ButtonRelease-1>", self._drag_end)

    def _edit(self, item: dict) -> None:
        if item.get("holiday"):
            self._status.set(f"{item.get('title') or 'Holiday'} is already on this day.")
            return
        try:
            when = datetime.fromisoformat(item["when"])
        except (KeyError, TypeError, ValueError):
            return
        self._editing_id = str(item.get("id") or "") or None
        self._title.set(str(item.get("title") or ""))
        hour = when.hour
        self._ampm.set("AM" if hour < 12 else "PM")
        hour12 = hour % 12 or 12
        self._hour.set(str(hour12))
        self._minute.set(f"{when.minute:02d}")
        self._set_reminder_labels(reminder_labels_for(item.get("reminder")))
        self._save_button.configure(text="Save changes")
        self._status.set("Editing this event. Pick another day if it needs to move.")

    def _reminder_choice_values(self) -> list[str]:
        values = [label for label, _offset in REMINDER_OPTIONS]
        for var in self._reminder_vars:
            if var.get() not in values:
                values.append(var.get())
        return values

    def _set_reminder_labels(self, labels: list[str]) -> None:
        if not labels:
            labels = ["No reminder"]
        for child in self._reminder_rows.winfo_children():
            child.destroy()
        self._reminder_vars = []
        for label in labels[:_MAX_REMINDERS]:
            self._append_reminder_row(label)
        self._reminder_canvas.yview_moveto(0)

    def _append_reminder_row(self, label: str) -> None:
        var = tk.StringVar(value=label)
        self._reminder_vars.append(var)
        if len(self._reminder_vars) == 1:
            self._reminder = var
        row = tk.Frame(self._reminder_rows, bg=CARD)
        row.pack(fill="x", pady=2)
        ttk.Combobox(
            row,
            textvariable=var,
            values=self._reminder_choice_values(),
            state="readonly",
        ).pack(side="left", fill="x", expand=True)
        remove = tk.Button(
            row,
            text="Remove",
            font=self._small_font,
            height=self._button_height,
            command=lambda current=var: self._remove_reminder_var(current),
        )
        remove.pack(side="left", padx=(6, 0))
        for child in row.winfo_children():
            child.bind("<MouseWheel>", self._on_reminder_wheel)
        self._bind_reminder_scroll(row)

    def _add_reminder_row(self, label: str | None = None) -> None:
        if len(self._reminder_vars) >= _MAX_REMINDERS:
            self._status.set("This event already has as many reminders as it can hold.")
            return
        if label is None:
            used = {var.get() for var in self._reminder_vars}
            label = "30 minutes before"
            for candidate, _offset in REMINDER_OPTIONS:
                if candidate in {"No reminder", "At the time"}:
                    continue
                if candidate not in used:
                    label = candidate
                    break
        self._append_reminder_row(label)
        self._reminder_canvas.update_idletasks()
        self._fit_reminder_viewport()
        self._reminder_canvas.yview_moveto(1)

    def _remove_reminder_var(self, var: tk.StringVar) -> None:
        labels = [item.get() for item in self._reminder_vars if item is not var]
        if not labels:
            labels = ["No reminder"]
        self._set_reminder_labels(labels)

    def _collect_reminder(self) -> dict:
        offsets: list[int] = []
        at_time = False
        for var in self._reminder_vars:
            spec = reminder_from_label(var.get())
            if not spec.get("enabled"):
                continue
            if not spec.get("offsets_minutes"):
                at_time = True
                continue
            for offset in spec.get("offsets_minutes") or []:
                minutes = int(offset)
                if minutes > 0 and minutes not in offsets:
                    offsets.append(minutes)
        if not offsets and not at_time:
            return reminders_spec([], enabled=False)
        return reminders_spec(offsets, enabled=True)

    def _clear_form(self) -> None:
        self._editing_id = None
        self._title.set("")
        self._set_reminder_labels([DEFAULT_REMINDER])
        self._apply_default_time()
        if self._window_alive():
            self._save_button.configure(text="Add to this day")
        self._status.set("")

    def _apply_default_time(self) -> None:
        if self.selected == date.today():
            hour = (datetime.now().hour + 1) % 24
        else:
            hour = 9
        self._ampm.set("AM" if hour < 12 else "PM")
        self._hour.set(str(hour % 12 or 12))
        self._minute.set("00")

    def _when_from_form(self) -> datetime | None:
        try:
            hour = int(self._hour.get())
            minute = int(self._minute.get())
        except ValueError:
            return None
        if not 1 <= hour <= 12 or not 0 <= minute <= 59:
            return None
        if self._ampm.get() == "PM" and hour < 12:
            hour += 12
        if self._ampm.get() == "AM" and hour == 12:
            hour = 0
        day = self.selected
        return datetime(day.year, day.month, day.day, hour, minute)

    def _save(self) -> None:
        title = self._title.get().strip()
        if not title:
            self._status.set("Type what is going on, then add it.")
            return
        when = self._when_from_form()
        if when is None:
            self._status.set("Choose a time for this day.")
            return
        reminder = self._collect_reminder()
        if self._editing_id:
            updated = update_appointment(
                self.user_id,
                self._editing_id,
                title=title,
                when=when,
                reminder=reminder,
            )
            if updated is None:
                self._clear_form()
                self._status.set("That event is no longer on the calendar.")
                self.reload()
                return
            message = f"Saved {title} at {_clock(when)}."
        else:
            create_appointment(self.user_id, title=title, when=when, reminder=reminder)
            message = f"Added {title} at {_clock(when)}."
        self._clear_form()
        self._status.set(message)
        self.reload()

    def _delete(self, appointment_id: str) -> None:
        if not appointment_id:
            return
        if remove_appointment(self.user_id, appointment_id):
            if self._editing_id == appointment_id:
                self._clear_form()
            self._status.set("Removed from this day.")
            self.reload()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        global _window, _panel
        if self._window_alive():
            unregister(self.dialog)
            self.dialog.destroy()
        with _lock:
            if _panel is self:
                _panel = None
                _window = None


def _overlay_parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


def selected_calendar_date() -> date | None:
    with _lock:
        panel = _panel
    if panel is None or panel._closed:
        return None
    return panel.selected


def show_calendar_popup(user_id: str) -> bool:
    def _build(parent: tk.Misc) -> None:
        global _window, _panel
        with _lock:
            if _panel is not None:
                try:
                    if _panel.dialog.winfo_exists():
                        _panel.user_id = user_id
                        _panel.reload()
                        _panel.dialog.deiconify()
                        _panel.dialog.lift()
                        _panel.dialog.focus_force()
                        return
                except tk.TclError:
                    pass
        try:
            panel = CalendarPopup(parent, user_id=user_id)
        except Exception as exc:
            log_error("Calendar popup failed", exc=exc)
            return
        with _lock:
            _panel = panel
            _window = panel.dialog

    parent = _overlay_parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return True
        except Exception as exc:
            log_error("Calendar popup schedule failed", exc=exc)
            return False

    def _run() -> None:
        root = tk.Tk()
        root.withdraw()
        register(root, persistent=True)
        _build(root)
        root.mainloop()

    threading.Thread(target=_run, name="silva-calendar", daemon=True).start()
    return True


def refresh_calendar_popup(user_id: str) -> None:
    with _lock:
        panel = _panel
    if panel is None:
        return

    def _reload() -> None:
        try:
            if panel.dialog.winfo_exists():
                panel.user_id = user_id
                panel.reload()
        except tk.TclError:
            pass

    try:
        panel.dialog.after(0, _reload)
    except tk.TclError:
        pass


def close_calendar_popup() -> None:
    with _lock:
        panel = _panel
    if panel is None:
        return
    try:
        panel.dialog.after(0, panel.close)
    except tk.TclError:
        panel.close()


def _reminder_heading(message: str) -> str:
    match = re.search(r"Reminder: (.+?) is in", message)
    if match:
        return match.group(1)
    match = re.search(r"It's time for (.+)\.", message)
    if match:
        return match.group(1)
    match = re.search(r"Scheduled check-in: (.+?) is in", message)
    if match:
        return match.group(1)
    return "Calendar"


class CalendarReminder:
    def __init__(self, parent: tk.Misc, message: str) -> None:
        self._closed = False
        self.dialog = tk.Toplevel(parent)
        register(self.dialog, persistent=True)
        watch_shutdown(self.dialog)
        self.dialog.title("Calendar reminder")
        self.dialog.configure(bg=WHITE)
        self.dialog.resizable(False, False)
        self.dialog.attributes("-topmost", True)
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)
        self.dialog.geometry(geometry_on_monitor(380, 180, anchor="ne"))
        title_font = tkfont.Font(family="Segoe UI", size=13, weight="bold")
        body_font = tkfont.Font(family="Segoe UI", size=10)
        tk.Label(
            self.dialog,
            text=_reminder_heading(message),
            font=title_font,
            fg=ACCENT,
            bg=WHITE,
            wraplength=340,
            justify="left",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Label(
            self.dialog,
            text=message,
            font=body_font,
            fg=TEXT,
            bg=WHITE,
            wraplength=340,
            justify="left",
        ).pack(anchor="w", padx=16)
        tk.Button(self.dialog, text="Dismiss", font=body_font, command=self.close).pack(
            anchor="e", padx=16, pady=(12, 14)
        )
        try:
            self.dialog.deiconify()
            self.dialog.lift()
        except tk.TclError:
            pass
        log_info("Calendar reminder shown.")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.dialog.winfo_exists():
                unregister(self.dialog)
                self.dialog.destroy()
        except tk.TclError:
            pass
        with _lock:
            if self in _reminders:
                _reminders.remove(self)


def show_calendar_reminder(message: str) -> None:
    text = str(message or "").strip()
    if not text:
        return

    def _build(parent: tk.Misc) -> None:
        try:
            popup = CalendarReminder(parent, text)
        except Exception as exc:
            log_error("Calendar reminder failed", exc=exc)
            return
        with _lock:
            _reminders.append(popup)

    parent = _overlay_parent()
    if parent is None:
        log_info("Calendar reminder skipped — display host is not ready.")
        return
    try:
        parent.after(0, lambda: _build(parent))
    except Exception as exc:
        log_error("Calendar reminder schedule failed", exc=exc)
