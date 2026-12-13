"""Movable window so the host can watch Silva inside the one Factorio world."""

from __future__ import annotations

import tkinter as tk

from silva.gui.display_manager import register, unregister
from silva.logger import log_info

_popup: tk.Toplevel | None = None

_COLORS = {
    "self": "#7EE0FF",
    "host": "#F5F5F5",
    "bug": "#E53935",
    "tree": "#2E7D32",
    "rock": "#8D6E63",
    "ride": "#FFB300",
    "obj": "#5C6BC0",
    "ore": "#F9A825",
    "grass": "#1E4A2E",
    "sand": "#6D5A32",
    "water": "#1565C0",
    "cliff": "#4E342E",
    "ground": "#163024",
}


def open_factorio_watch() -> None:
    """Open the watch window on the display thread. The title bar moves it."""
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return
    try:
        parent.after(0, lambda: _open(parent))
    except tk.TclError:
        return


def _open(parent: tk.Misc) -> None:
    global _popup
    for child in parent.winfo_children():
        try:
            if isinstance(child, tk.Toplevel) and child.title() == "Silva in the world":
                child.destroy()
        except tk.TclError:
            pass
    _popup = None
    window = tk.Toplevel(parent)
    window.title("Silva in the world")
    window.geometry("760x480")
    window.minsize(520, 360)
    window.configure(bg="#101418")
    register(window)
    _popup = window
    status = tk.Label(
        window,
        text="Waiting for her position.",
        bg="#101418",
        fg="#E8EEF2",
        anchor="w",
        justify="left",
        font=("Segoe UI", 11),
    )
    status.pack(fill="x", padx=12, pady=(10, 4))
    canvas = tk.Canvas(window, bg="#0B1210", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def close() -> None:
        global _popup
        try:
            from silva.games.factorio_coop import mark_watch_closed

            mark_watch_closed()
        except Exception:
            pass
        if _popup is window:
            _popup = None
        unregister(window)
        try:
            window.destroy()
        except tk.TclError:
            pass

    window.protocol("WM_DELETE_WINDOW", close)

    def poll() -> None:
        if not window.winfo_exists():
            return
        _draw(canvas, status)
        window.after(200, poll)

    poll()
    log_info("Factorio watch window opened.")


def _draw(canvas: tk.Canvas, status: tk.Label) -> None:
    from silva.games.factorio_coop import join_report, view_file

    canvas.delete("all")
    try:
        raw = view_file().read_text(encoding="utf-8", errors="replace")
    except OSError:
        raw = ""
    width = max(canvas.winfo_width(), 200)
    height = max(canvas.winfo_height(), 160)
    self_pos = None
    host_pos = None
    vehicle = ""
    task = "follow"
    gun = ""
    surface = ""
    dots: list[tuple[str, float, float]] = []
    for line in raw.splitlines():
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        if kind == "vehicle" and len(parts) > 1:
            vehicle = parts[1]
        elif kind == "task":
            task = " ".join(parts[1:]) or "follow"
        elif kind == "gun":
            gun = " ".join(parts[1:])
        elif kind == "surface" and len(parts) > 1:
            surface = parts[1]
        elif kind == "tile" and len(parts) >= 4:
            try:
                dots.append((parts[1], float(parts[2]), float(parts[3])))
            except ValueError:
                pass
        elif len(parts) >= 3:
            try:
                x = float(parts[1])
                y = float(parts[2])
            except ValueError:
                continue
            if kind == "self":
                self_pos = (x, y)
            elif kind == "host":
                host_pos = (x, y)
            else:
                dots.append((kind, x, y))
    if self_pos is None:
        try:
            report = join_report()
        except Exception:
            report = "Waiting to step into the world."
        status.configure(text=report)
        canvas.create_text(
            16,
            16,
            anchor="nw",
            width=width - 32,
            text=report,
            fill="#E8EEF2",
            font=("Segoe UI", 12),
        )
        return
    lines = []
    if surface:
        lines.append(f"Surface: {surface}")
    lines.append(f"Silva: {self_pos[0]:.1f}, {self_pos[1]:.1f}")
    lines.append(f"Job: {task}")
    if vehicle:
        lines.append(f"Vehicle: {vehicle}")
    else:
        lines.append("Vehicle: on foot")
    if gun.strip():
        lines.append(f"Weapon: {gun}")
    if any(kind == "bug" for kind, _x, _y in dots):
        lines.append("Bugs are near the base.")
    try:
        from silva.games.factorio_coop import _status

        action = _status()
    except Exception:
        action = ""
    if action:
        lines.append(f"Action: {action}")
    status.configure(text="\n".join(lines))
    span = 24.0
    cx, cy = self_pos
    scale_x = (width * 0.46) / span
    scale_y = (height * 0.46) / span
    canvas.create_rectangle(0, 0, width, height, fill=_COLORS["ground"], outline="")

    def plot(x: float, y: float) -> tuple[float, float]:
        px = width / 2 + (x - cx) * scale_x
        py = height / 2 + (y - cy) * scale_y
        return px, py

    cell = max(6.0, 4.0 * min(scale_x, scale_y))
    for kind, x, y in dots:
        if kind not in {"grass", "sand", "water", "cliff"}:
            continue
        px, py = plot(x, y)
        color = _COLORS.get(kind, _COLORS["grass"])
        canvas.create_rectangle(
            px - cell / 2,
            py - cell / 2,
            px + cell / 2,
            py + cell / 2,
            fill=color,
            outline="",
        )
    for kind, x, y in dots:
        if kind in {"grass", "sand", "water", "cliff", "tile"}:
            continue
        px, py = plot(x, y)
        color = _COLORS.get(kind, _COLORS["obj"])
        radius = 7 if kind in {"bug", "ore", "ride"} else 5
        canvas.create_oval(px - radius, py - radius, px + radius, py + radius, fill=color, outline="#08110C")
    if host_pos is not None:
        px, py = plot(*host_pos)
        sx, sy = plot(*self_pos)
        if abs(px - sx) < 14 and abs(py - sy) < 14:
            px += 22
        canvas.create_oval(px - 11, py - 11, px + 11, py + 11, fill=_COLORS["host"], outline="#08110C", width=2)
        canvas.create_text(px, py - 16, text="you", fill=_COLORS["host"], font=("Segoe UI", 10, "bold"))
    px, py = plot(*self_pos)
    canvas.create_oval(px - 12, py - 12, px + 12, py + 12, fill=_COLORS["self"], outline="#08110C", width=2)
    canvas.create_text(px, py - 18, text="Silva", fill=_COLORS["self"], font=("Segoe UI", 10, "bold"))
    canvas.create_text(
        12,
        height - 12,
        anchor="sw",
        text=f"Silva {self_pos[0]:.0f}, {self_pos[1]:.0f}",
        fill="#E8EEF2",
        font=("Segoe UI", 10),
    )
