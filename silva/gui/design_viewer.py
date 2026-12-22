"""The part designer's window: the sketch, the 3D picture, and (for a robot body) the parts list against your budget.

Buttons: Hologram (shows the whole project floating in the glass window / visual), Open folder (the sketches,
STL and DXF files), and Previous / Next to step through the sketches piece by piece.
"""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path

from silva.gui.display_manager import register, unregister
from silva.gui.monitors import geometry_on_monitor

BG, PANEL, FG, DIM, CYAN, GREEN, ORANGE, RED = "#101418", "#0B1210", "#E8EEF2", "#8A9AA8", "#3FD0E8", "#4FD08A", "#F0A030", "#E05A5A"
_window: tk.Toplevel | None = None


def show_design(slug: str, page: str = "") -> bool:
    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return False
    try:
        parent.after(0, lambda: _open(parent, slug, page))
    except tk.TclError:
        return False
    return True


class Viewer:
    def __init__(self, window: tk.Misc, slug: str, page: str = ""):
        self.window, self.slug, self.want_page = window, slug, page
        self.yaw, self.pitch, self.turning = -35.0, 22.0, None
        self.parts: list = []
        self.photo = None
        self.pages: list[tuple[str, Path]] = []
        self.i = 0
        top = tk.Frame(window, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 4))
        self.title = tk.Label(top, bg=BG, fg=FG, font=("Segoe UI", 14, "bold"), anchor="w")
        self.title.pack(side="left")
        for text, cmd in (("Hologram", self.hologram), ("Open folder", self.folder), ("Next ▶", lambda: self.go(1)),
                          ("◀ Back", lambda: self.go(-1))):
            tk.Button(top, text=text, command=cmd, bg=PANEL, fg=FG, relief="flat", padx=10).pack(side="right", padx=3)
        self.caption = tk.Label(window, bg=BG, fg=DIM, font=("Segoe UI", 10), anchor="w")
        self.caption.pack(fill="x", padx=14)
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        self.canvas = tk.Label(body, bg=PANEL, cursor="fleur")
        self.canvas.pack(side="left", fill="both", expand=True)
        # drag the 3D model to turn it all the way round (360 degrees), any way up
        self.canvas.bind("<ButtonPress-1>", self._turn_start)
        self.canvas.bind("<B1-Motion>", self._turn_move)
        self.canvas.bind("<ButtonRelease-1>", self._turn_end)
        self.bom = tk.Text(body, bg=PANEL, fg=FG, font=("Consolas", 9), width=46, relief="flat", padx=8, pady=6, wrap="word")
        self.bom.tag_configure("over", foreground=RED)
        self.bom.tag_configure("ok", foreground=GREEN)
        self.bom.tag_configure("head", foreground=CYAN)
        self.reload()

    def reload(self) -> None:
        from silva.projects import store

        project = store.load(self.slug) or {}
        base = store.folder(self.slug)
        self.pages = []
        self.parts = project.get("parts") or []
        render = base / "sketches" / "model_3d.png"
        if render.is_file():
            self.pages.append(("3D model (drag to turn it)", render))
        sheet = base / "sketches" / "parts_sheet.png"
        if sheet.is_file():
            self.pages.append(("Every piece on its own", sheet))
        self.pages += [(p.stem.replace("_", " ").title() + " (sketch)", p) for p in sorted((base / "sketches").glob("*.png"))
                       if p.name not in ("model_3d.png", "parts_sheet.png")]
        if self.want_page:
            self.i = next((k for k, (_l, p) in enumerate(self.pages) if self.want_page in p.stem), 0)
            self.want_page = ""
        self.title.config(text=project.get("name", "Design"))
        buy = [p for p in project.get("parts") or [] if p.get("kind") == "buy"]
        if buy or project.get("scan") or project.get("wiring"):
            self.bom.pack(side="right", fill="y", padx=(8, 0))
            self.bom.config(state="normal")
            self.bom.delete("1.0", "end")
            budget = float(project.get("budget") or 0)
            self.bom.insert("end", "PARTS TO BUY (first estimates)\n\n", ("head",))
            total = 0.0
            for p in buy:
                cost = float(p.get("price") or 0) * int(p.get("qty", 1))
                total += cost
                self.bom.insert("end", f"{int(p.get('qty', 1)):>2} x {p['name'][:30]:<30} ${cost:>6.2f}\n")
            made = [p for p in project.get("parts") or [] if p.get("kind") != "buy"]
            self.bom.insert("end", f"\n{len(made)} parts you make (sketches, STL, DXF)\n")
            self.bom.insert("end", f"\nEstimate  ${total:.2f}\n", ("head",))
            if budget:
                self.bom.insert("end", f"Budget    ${budget:.2f}\n", ("ok" if total <= budget else "over",))
            self.bom.insert("end", "\nReal prices go on the project's cost board.\n")
            scan = project.get("scan") or {}
            if scan.get("notes"):
                self.bom.insert("end", "\nCOOLING AND AIRFLOW\n", ("head",))
                for n in scan["notes"]:
                    self.bom.insert("end", f"- {n}\n")
            if project.get("wiring"):
                self.bom.insert("end", "\nWHERE EVERYTHING PLUGS IN\n", ("head",))
                for w in project["wiring"]:
                    self.bom.insert("end", f"- {w['from']} ({w['from_port']}) -> {w['to']} ({w['to_port']})  [{w['kind']}]\n")
            self.bom.config(state="disabled")
        self.i = max(0, min(self.i, len(self.pages) - 1))
        self.show()

    def show(self) -> None:
        if not self.pages:
            self.caption.config(text="No drawings yet.")
            return
        label, path = self.pages[self.i]
        self.caption.config(text=f"{label}   ·   {self.i + 1} of {len(self.pages)}")
        try:
            photo = tk.PhotoImage(file=str(path))
            w = photo.width()
            avail = max(300, self.canvas.winfo_width() or 760)
            if w > avail:
                factor = int(w / avail) + 1
                photo = photo.subsample(factor, factor)
            self.photo = photo
            self.canvas.config(image=photo)
        except tk.TclError:
            self.canvas.config(text="(can't show this picture)", image="")

    def _turn_start(self, event) -> None:
        if self.pages and self.pages[self.i][1].name == "model_3d.png":
            self.turning = (event.x, event.y, self.yaw, self.pitch, 0.0)

    def _turn_move(self, event) -> None:
        import time

        if not self.turning:
            return
        x0, y0, yaw0, pitch0, last = self.turning
        self.yaw = (yaw0 + (event.x - x0) * 0.6) % 360
        self.pitch = max(-89.0, min(89.0, pitch0 - (event.y - y0) * 0.4))
        if time.monotonic() - last > 0.08:  # a quick drawing while you turn it
            self.turning = (x0, y0, yaw0, pitch0, time.monotonic())
            self._draw_turn(quick=True)

    def _turn_end(self, _event) -> None:
        if self.turning:
            self.turning = None
            self._draw_turn(quick=False)  # the full drawing, with the hidden lines, when you let go

    def _draw_turn(self, quick: bool) -> None:
        try:
            import cv2

            from silva.projects import designer

            w = max(400, self.canvas.winfo_width() or 760)
            h = max(300, self.canvas.winfo_height() or 520)
            scale = 0.6 if quick else 1.0
            img = designer.render_image([p for p in self.parts if designer.cad.part_bounds(designer.cad.clean_part(p))[0][1] > -300],
                                        (int(w * scale), int(h * scale)), self.yaw, self.pitch, quick=quick)
            if img is None:
                return
            if quick:
                img = cv2.resize(img, (w, h), interpolation=cv2.INTER_LINEAR)
            ok, png = cv2.imencode(".png", img)
            if ok:
                import base64

                self.photo = tk.PhotoImage(data=base64.b64encode(png.tobytes()).decode("ascii"))
                self.canvas.config(image=self.photo)
                self.caption.config(text=f"3D model   ·   turned {self.yaw:.0f}°, tilted {self.pitch:.0f}°   ·   drag to turn it")
        except Exception:
            pass

    def go(self, step: int) -> None:
        if self.pages:
            self.i = (self.i + step) % len(self.pages)
            self.show()

    def hologram(self) -> None:
        try:
            from silva.projects import store
            from silva.vision import holo

            project = store.load(self.slug) or {}
            holo.show({"project": self.slug, "name": project.get("name", "")})
        except Exception:
            pass

    def folder(self) -> None:
        from silva.projects import store

        try:
            os.startfile(str(store.folder(self.slug)))  # type: ignore[attr-defined]
        except Exception:
            pass


def _open(parent: tk.Misc, slug: str, page: str = "") -> None:
    global _window
    current = _window
    if current is not None:
        try:
            if current.winfo_exists():
                current.destroy()
        except tk.TclError:
            pass
    window = tk.Toplevel(parent)
    _window = window
    window.title("Silva part designer")
    window.configure(bg=BG)
    window.geometry(geometry_on_monitor(1180, 720, anchor="center"))
    register(window, persistent=True)
    Viewer(window, slug, page)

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
