"""View the camera picture, then choose a Google or Gyazo image as the reference."""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk
from urllib.parse import quote

from silva.gui.display_manager import register, unregister, watch_shutdown

BG = "#1B2430"
PANEL = "#243044"
TEXT = "#F5F7FA"
MUTED = "#B7C3D0"
ACCENT = "#4FC3F7"


def show_topic_image_window(parent, *, topic: str) -> None:
    """Scrolling picture results for a looked-up topic. Clicking only views one."""
    window = tk.Toplevel(parent)
    window.title(topic)
    window.configure(bg=BG)
    window.geometry("420x640")
    tk.Label(
        window,
        text=f"Click a picture of {topic}. Scrolling shows more. Nothing is saved from this window.",
        bg=BG,
        fg=TEXT,
        wraplength=390,
        justify="left",
        font=("Segoe UI", 11),
    ).pack(anchor="w", padx=10, pady=8)
    canvas = tk.Canvas(window, bg=BG, highlightthickness=0)
    bar = ttk.Scrollbar(window, command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    frame = tk.Frame(canvas, bg=BG)
    canvas.create_window((0, 0), window=frame, anchor="nw")
    photos: list = []

    def _wheel(event) -> None:
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    canvas.bind("<MouseWheel>", _wheel)
    frame.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))

    def _view(path: str) -> None:
        viewer = tk.Toplevel(window)
        viewer.title(topic)
        viewer.configure(bg="#05070A")
        viewer.geometry("720x540")
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as source:
                image = source.convert("RGB")
                image.thumbnail((700, 500), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(image, master=viewer)
        except Exception:
            return
        photos.append(photo)
        tk.Label(viewer, image=photo, bg="#05070A").pack(expand=True)

    def _add(path: str, label: str) -> None:
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as source:
                image = source.convert("RGB")
                image.thumbnail((360, 220), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(image, master=window)
        except Exception:
            return
        photos.append(photo)
        button = tk.Button(
            frame,
            image=photo,
            text=label,
            compound="top",
            bg=PANEL,
            fg=TEXT,
            relief="flat",
            command=lambda chosen=path: _view(chosen),
        )
        button.pack(fill="x", padx=8, pady=4)
        button.bind("<MouseWheel>", _wheel)

    def _load() -> None:
        from silva.commands.scene_look import search_web_images, stage_reference_image

        try:
            found = search_web_images(topic, limit=12)
        except Exception:
            found = []

        def _apply() -> None:
            for item in found:
                path = stage_reference_image(str(item.get("url") or ""))
                if path is not None:
                    _add(str(path), str(item.get("label") or topic)[:60])
            if not found:
                tk.Label(frame, text="I could not load pictures for that.", bg=BG, fg=MUTED).pack()

        window.after(0, _apply)

    threading.Thread(target=_load, name="silva-topic-images", daemon=True).start()


_LIVE: SceneReferencePopup | None = None


def show_scene_reference_popup(
    parent,
    *,
    image_path: str,
    description: str,
    added_by: str = "",
    zoom_path: str = "",
) -> None:
    global _LIVE
    if _LIVE is not None:
        try:
            if _LIVE.dialog.winfo_exists():
                _LIVE.refresh_capture(image_path=image_path, description=description, zoom_path=zoom_path)
                return
        except Exception:
            _LIVE = None
    popup = SceneReferencePopup(
        parent,
        image_path=image_path,
        description=description,
        added_by=added_by,
        zoom_path=zoom_path,
    )
    popup.dialog._silva_scene_popup = popup
    _LIVE = popup


class SceneReferencePopup:
    def __init__(
        self,
        parent,
        *,
        image_path: str,
        description: str,
        added_by: str = "",
        zoom_path: str = "",
    ) -> None:
        self.image_path = image_path
        self.added_by = added_by
        self.zoom_path = zoom_path if zoom_path and Path(zoom_path).is_file() else ""
        self._photo = None
        self._thumbs: list[tk.PhotoImage] = []
        self._view_path = image_path
        self._view_label = "camera picture"
        self._view_is_choice = False
        self._seen_downloads: set[str] = set()
        self._clipboard_token = ""
        self._capture_lock = 0
        self._description_window = None
        self._drop_regs: tuple = ()
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("Camera reference")
        self.dialog.configure(bg=BG)
        self.dialog.geometry("1180x760")
        self.dialog.minsize(980, 640)
        self.dialog.attributes("-topmost", True)
        register(self.dialog)
        self.dialog.bind("<Destroy>", lambda _event: unregister(self.dialog))
        watch_shutdown(self.dialog)

        tk.Label(
            self.dialog,
            text=(
                "The whole camera picture is on the left. Click a picture to look at it. "
                "That click does not save it. Use this picture, Google, or a Gyazo screenshot "
                "when you want that image to be the reference."
            ),
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 11),
            wraplength=1140,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(10, 4))

        body = tk.Frame(self.dialog, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=6)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(
            left,
            text="Drop a picture from Google onto the image.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 10),
        ).pack(anchor="w")
        self.viewer = tk.Canvas(left, bg="#05070A", highlightthickness=0, width=760, height=520)
        self.viewer.pack(fill="both", expand=True)
        self.viewer.bind("<Configure>", lambda _event: self._show_path(self._view_path))

        side = tk.Frame(body, bg=BG, width=360)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)

        tk.Label(side, text="Search", bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.query = tk.Entry(side, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 12))
        self.query.pack(fill="x", ipady=6, pady=(0, 6))
        self.query.insert(0, "")
        tk.Label(side, text="Name", bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.name_entry = tk.Entry(side, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 12))
        self.name_entry.pack(fill="x", ipady=6, pady=(0, 6))
        tk.Label(side, text="Description", bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.description_box = tk.Text(
            side, height=3, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 10)
        )
        self.description_box.pack(fill="x", pady=(0, 6))
        self._button(side, "Open Google", self._open_google).pack(fill="x", pady=3)
        self._button(side, "Screenshot with Gyazo", self._gyazo_screenshot).pack(fill="x", pady=3)
        self._button(side, "Save this picture", self._use_viewed).pack(fill="x", pady=3)
        if self.zoom_path:
            self._button(side, "Show the object", self._show_zoom).pack(fill="x", pady=3)
        self._button(side, "Open description box", self._open_description_window).pack(fill="x", pady=3)
        self._button(side, "Show camera picture", self._show_camera).pack(fill="x", pady=3)
        self.video_drop = tk.Label(
            side,
            text="Drop a video here",
            bg="#102027",
            fg=TEXT,
            font=("Segoe UI", 11, "bold"),
            relief="ridge",
            bd=2,
            pady=12,
        )
        self.video_drop.pack(fill="x", pady=(8, 4))

        tk.Label(
            side,
            text="Click a picture to view it. Scroll to see the rest.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 10, "bold"),
            wraplength=330,
            justify="left",
        ).pack(anchor="w", pady=(10, 4))
        scroller = tk.Frame(side, bg=BG)
        scroller.pack(fill="both", expand=True)
        self.thumb_canvas = tk.Canvas(scroller, bg=BG, highlightthickness=0, height=280)
        self.thumb_scroll = ttk.Scrollbar(scroller, command=self.thumb_canvas.yview)
        self.thumb_canvas.configure(yscrollcommand=self.thumb_scroll.set)
        self.thumb_scroll.pack(side="right", fill="y")
        self.thumb_canvas.pack(side="left", fill="both", expand=True)
        self.thumb_frame = tk.Frame(self.thumb_canvas, bg=BG)
        self._thumb_window = self.thumb_canvas.create_window((0, 0), window=self.thumb_frame, anchor="nw")
        self.thumb_frame.bind("<Configure>", self._resize_thumbs)
        self.thumb_canvas.bind("<Configure>", self._fit_thumb_width)
        self._bind_wheel(self.thumb_canvas)
        self._bind_wheel(self.thumb_frame)

        self.status = tk.Label(
            self.dialog,
            text=description,
            bg=BG,
            fg=MUTED,
            anchor="w",
            justify="left",
            font=("Segoe UI", 10),
            wraplength=1140,
        )
        self.status.pack(fill="x", padx=12, pady=(4, 10))
        shown = self.zoom_path or image_path
        self._view_path = shown
        self._view_label = "object in your hand" if self.zoom_path else "camera picture"
        self._show_path(shown)
        self._load_local()
        self._remember_downloads()
        from silva.commands.scene_look import register_reference_hooks

        register_reference_hooks(
            set_name=self._set_spoken_name,
            set_description=self._set_spoken_description,
            open_description=self._open_description_window,
            show_image=self._show_external_image,
            fill_search=self._fill_search,
        )
        self.dialog.bind("<Destroy>", self._on_destroy, add="+")
        self._clipboard_token = self._current_clipboard_token()
        self._capture_lock = 1
        self.dialog.after(1200, self._watch_incoming)
        self.dialog.after(300, self._arm_drops)
        self.dialog.after(200, lambda: self._show_path(self._view_path))

    def refresh_capture(self, *, image_path: str, description: str, zoom_path: str = "") -> None:
        """Replace the picture on screen with the capture that was just taken."""
        self.image_path = image_path
        self.zoom_path = zoom_path if zoom_path and Path(zoom_path).is_file() else ""
        shown = self.zoom_path or image_path
        self._view_path = shown
        self._view_label = "object in your hand" if self.zoom_path else "camera picture"
        self._view_is_choice = bool(self.zoom_path)
        self.status.configure(text=description)
        self._clipboard_token = self._current_clipboard_token()
        self._capture_lock = 1
        try:
            self.dialog.deiconify()
            self.dialog.lift()
            self.dialog.attributes("-topmost", True)
            self.dialog.update_idletasks()
        except Exception:
            pass
        self._show_path(shown)
        self.dialog.after(200, lambda: self._show_path(self._view_path))

    def _resize_thumbs(self, _event=None) -> None:
        self.thumb_canvas.configure(scrollregion=self.thumb_canvas.bbox("all"))

    def _fit_thumb_width(self, event) -> None:
        self.thumb_canvas.itemconfigure(self._thumb_window, width=event.width)

    def _bind_wheel(self, widget) -> None:
        widget.bind("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, event) -> None:
        self.thumb_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _fill_search(self, topic: str) -> None:
        self.query.delete(0, "end")
        self.query.insert(0, topic)
        self._search_thumbs(topic)
        self.status.configure(text=f"Pictures of {topic} are loading. Scroll and click the one you want.")

    def _button(self, parent, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=ACCENT,
            fg="#102027",
            activebackground="#81D4FA",
            relief="flat",
            font=("Segoe UI", 11, "bold"),
            pady=6,
        )

    def _arm_drops(self) -> None:
        image_drop = _DropRegistration()
        video_drop = _DropRegistration()
        self._drop_regs = (image_drop, video_drop)
        if _prepare_drop_target(image_drop, lambda items, _point: self._queue_drop(items, "image")):
            _register_widget_drop(image_drop, self.viewer)
        if _prepare_drop_target(video_drop, lambda items, _point: self._queue_drop(items, "video")):
            _register_widget_drop(video_drop, self.video_drop)

    def _queue_drop(self, items: list[str], kind: str) -> None:
        try:
            self.dialog.after(0, lambda: self._accept_drop(items, kind))
        except tk.TclError:
            return

    def _accept_drop(self, items: list[str], kind: str) -> None:
        source = next((item for item in items if str(item).strip()), "")
        if not source:
            self.status.configure(text="I could not read what you dropped.")
            return
        self.status.configure(text="I saved the drop and I am looking up what it is.")

        def work() -> None:
            from silva.commands.scene_look import identify_dropped_media, speak_scene, stage_reference_image

            display = source
            saved_source = source
            if kind == "image" and source.lower().startswith("http"):
                staged = stage_reference_image(source)
                if staged is not None:
                    saved_source = str(staged)
            speech = identify_dropped_media(
                saved_source,
                kind=kind,
                camera_path=self.image_path,
                added_by=self.added_by,
                display_name=display,
            )
            speak_scene(speech)

            def _show() -> None:
                self.status.configure(text=speech)
                if kind == "image" and not saved_source.lower().startswith("http"):
                    self._present(saved_source, "dropped picture", choice=True)

            self.dialog.after(0, _show)

        threading.Thread(target=work, name="silva-drop-identify", daemon=True).start()

    def _on_destroy(self, _event) -> None:
        from silva.commands.scene_look import clear_reference_hooks

        if _event.widget is self.dialog:
            for registration in self._drop_regs:
                _revoke_drop_registration(registration)
            clear_reference_hooks()

    def _description_text(self) -> str:
        return self.description_box.get("1.0", "end").strip()

    def _set_description_text(self, text: str) -> None:
        self.description_box.delete("1.0", "end")
        self.description_box.insert("1.0", text)
        window = self._description_window
        if window is not None and window.winfo_exists():
            window.text.delete("1.0", "end")
            window.text.insert("1.0", text)

    def _set_spoken_name(self, name: str) -> None:
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, name)
        self._view_is_choice = True
        self._commit(self._view_path, name)

    def _set_spoken_description(self, text: str) -> None:
        self._set_description_text(text)

    def _open_description_window(self) -> None:
        if self._description_window is not None and self._description_window.winfo_exists():
            self._description_window.lift()
            return
        window = tk.Toplevel(self.dialog)
        window.title("Description")
        window.configure(bg=BG)
        window.geometry("420x280")
        window.attributes("-topmost", False)
        text = tk.Text(window, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT, font=("Segoe UI", 12))
        text.pack(fill="both", expand=True, padx=10, pady=10)
        text.insert("1.0", self._description_text())
        window.text = text

        def _sync(_event=None) -> None:
            self.description_box.delete("1.0", "end")
            self.description_box.insert("1.0", text.get("1.0", "end").strip())

        text.bind("<KeyRelease>", _sync)
        self._description_window = window

    def _show_external_image(self, path: str) -> None:
        self._present(path, self.name_entry.get().strip() or "screenshot", choice=True)

    def _remember_downloads(self) -> None:
        from pathlib import Path

        folder = Path.home() / "Downloads"
        try:
            for path in folder.iterdir():
                if path.is_file():
                    self._seen_downloads.add(str(path.resolve()))
        except OSError:
            return

    def _watch_incoming(self) -> None:
        if not self.dialog.winfo_exists():
            return
        if self._capture_lock:
            self._capture_lock = 0
            self._clipboard_token = self._current_clipboard_token()
            self.dialog.after(1200, self._watch_incoming)
            return
        found = self._new_download() or self._clipboard_image()
        if found:
            self._present(found, self.name_entry.get().strip() or "chosen picture", choice=True)
            self.status.configure(text="The picture you clicked is in the window. Type its name, then press Save this picture.")
        self.dialog.after(1200, self._watch_incoming)

    def _new_download(self) -> str:
        from pathlib import Path

        folder = Path.home() / "Downloads"
        newest = ""
        newest_time = 0.0
        try:
            paths = list(folder.iterdir())
        except OSError:
            return ""
        for path in paths:
            if not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
                continue
            key = str(path.resolve())
            if key in self._seen_downloads:
                continue
            self._seen_downloads.add(key)
            modified = path.stat().st_mtime
            if modified >= newest_time:
                newest_time = modified
                newest = key
        return newest

    def _current_clipboard_token(self) -> str:
        try:
            from PIL import ImageGrab
        except Exception:
            return ""
        try:
            data = ImageGrab.grabclipboard()
        except Exception:
            return ""
        if data is None or not hasattr(data, "save"):
            return ""
        try:
            return str(getattr(data, "size", "")) + str(len(data.tobytes()))
        except Exception:
            return "clipboard"

    def _clipboard_image(self) -> str:
        try:
            from PIL import ImageGrab
        except Exception:
            return ""
        try:
            data = ImageGrab.grabclipboard()
        except Exception:
            return ""
        if data is None or not hasattr(data, "save"):
            return ""
        try:
            token = str(getattr(data, "size", "")) + str(len(data.tobytes()))
        except Exception:
            token = "clipboard"
        if token == self._clipboard_token:
            return ""
        self._clipboard_token = token
        from silva.media.screenshot import SCREENSHOT_DIR

        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "clicked_reference.png"
        try:
            data.convert("RGB").save(path)
        except Exception:
            return ""
        return str(path)

    def _show_camera(self) -> None:
        self._view_path = self.image_path
        self._view_label = "camera picture"
        self._view_is_choice = False
        self._show_path(self.image_path)
        self.status.configure(text="Showing the camera picture. Click another picture if you want to look at a reference.")

    def _show_zoom(self) -> None:
        if not self.zoom_path:
            return
        self._view_path = self.zoom_path
        self._view_label = "object in your hand"
        self._view_is_choice = True
        self._show_path(self.zoom_path)
        self.status.configure(text="Showing the object from your hand.")

    def _show_path(self, path: str) -> None:
        photo = self._fit(path, self.viewer.winfo_width(), self.viewer.winfo_height())
        if photo is None:
            return
        self._photo = photo
        self.viewer.delete("picture")
        width = max(self.viewer.winfo_width(), 1)
        height = max(self.viewer.winfo_height(), 1)
        self.viewer.create_image(width // 2, height // 2, image=photo, anchor="center", tags="picture")

    def _fit(self, path: str, width: int, height: int):
        try:
            from PIL import Image, ImageTk
        except Exception:
            return None
        try:
            with Image.open(path) as source:
                image = source.convert("RGB")
                image.thumbnail((max(width - 16, 80), max(height - 16, 80)), Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(image, master=self.dialog)
        except Exception:
            return None

    def _load_local(self) -> None:
        from silva.commands.scene_look import friendly_reference_name, list_local_images

        for child in self.thumb_frame.winfo_children():
            child.destroy()
        self._thumbs.clear()
        for item in list_local_images(limit=80):
            self._add_thumb(item["path"], friendly_reference_name(item.get("label") or item["path"]), item["path"])

    def _add_thumb(self, image_path: str, label: str, source: str) -> None:
        photo = self._fit(image_path, 150, 110)
        if photo is None:
            return
        self._thumbs.append(photo)
        button = tk.Button(
            self.thumb_frame,
            image=photo,
            text=label,
            compound="top",
            bg=PANEL,
            fg=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
            wraplength=150,
            command=lambda: self._view_choice(source, label),
        )
        button.pack(fill="x", pady=4)
        self._bind_wheel(button)

    def _view_choice(self, source: str, label: str) -> None:
        from silva.commands.scene_look import stage_reference_image

        self.status.configure(text=f"Opening {label} so you can look at it.")

        def work() -> None:
            path = stage_reference_image(source)
            if path is None:
                self.dialog.after(0, lambda: self.status.configure(text=f"I could not open {label}."))
                return
            self.dialog.after(0, lambda: self._present(str(path), label, choice=True))

        threading.Thread(target=work, name="silva-reference-view", daemon=True).start()

    def _present(self, path: str, label: str, *, choice: bool) -> None:
        self._view_path = path
        self._view_label = label
        self._view_is_choice = choice
        self._show_path(path)
        if choice:
            self.status.configure(
                text=f"Viewing {label}. Press Use this picture when you want me to remember it and check the camera."
            )
        else:
            self.status.configure(text=f"Showing {label}.")

    def _use_viewed(self) -> None:
        name = self.name_entry.get().strip() or self.query.get().strip()
        if not name:
            self.status.configure(text="Type a name, or say save the image as the name, before I save this picture.")
            return
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, name)
        self._view_is_choice = True
        self._commit(self._view_path, name)

    def _open_google(self) -> None:
        query = self.query.get().strip()
        url = "https://www.google.com/search?tbm=isch"
        if query:
            url += "&q=" + quote(query)
        webbrowser.open_new_tab(url)
        self.status.configure(
            text=(
                "Google Images is open in a new tab. Click the picture you want, "
                "then press Screenshot with Gyazo. I will use that screenshot as the reference, "
                "remember the search, check it against the camera, and say it."
            )
        )
        if query:
            self._search_thumbs(query)

    def _search_thumbs(self, query: str) -> None:
        def work() -> None:
            from silva.commands.scene_look import search_web_images

            try:
                found = search_web_images(query, limit=6)
            except Exception:
                found = []
            self.dialog.after(0, lambda: self._show_web(found))

        threading.Thread(target=work, name="silva-reference-search", daemon=True).start()

    def _show_web(self, found: list[dict]) -> None:
        from silva.commands.scene_look import friendly_reference_name

        for item in found:
            label = friendly_reference_name(str(item.get("label") or "internet picture"))
            url = str(item.get("url") or "")
            if url:
                self._add_remote_thumb(url, label)

    def _add_remote_thumb(self, url: str, label: str) -> None:
        def work() -> None:
            from silva.commands.scene_look import stage_reference_image

            path = stage_reference_image(url)
            if path is None:
                return
            self.dialog.after(0, lambda: self._add_thumb(str(path), label, str(path)))

        threading.Thread(target=work, name="silva-reference-thumb", daemon=True).start()

    def _gyazo_screenshot(self) -> None:
        self.status.configure(text="Hiding this window so the screenshot can see the picture you clicked.")
        self.dialog.withdraw()
        self.dialog.after(500, self._capture_screen)

    def _capture_screen(self) -> None:
        def work() -> None:
            from pathlib import Path

            from silva.media.gyazo import upload_image
            from silva.media.screenshot import capture_cursor_screen

            try:
                _frame, path = capture_cursor_screen(save=True)
            except Exception as exc:
                self.dialog.after(0, lambda: self._capture_failed(str(exc)))
                return
            gyazo_url = ""
            if path is not None:
                gyazo_url = upload_image(Path(path), title=self.query.get().strip() or "Camera reference") or ""
            self.dialog.after(0, lambda: self._finish_capture(str(path or ""), gyazo_url))

        threading.Thread(target=work, name="silva-gyazo-shot", daemon=True).start()

    def _capture_failed(self, message: str) -> None:
        self.dialog.deiconify()
        self.dialog.lift()
        self.status.configure(text=f"I could not take the screenshot. {message}")

    def _finish_capture(self, path: str, gyazo_url: str) -> None:
        self.dialog.deiconify()
        self.dialog.lift()
        if not path:
            self.status.configure(text="I could not take the screenshot.")
            return
        label = self.name_entry.get().strip() or "screenshot"
        self._present(path, label, choice=True)
        extra = " Gyazo has a copy of this monitor." if gyazo_url else " This is only the monitor under the mouse."
        self.status.configure(
            text=(
                "The screenshot is in the window. "
                "Type the name of what it shows, or say name it, then press Save this picture."
                + extra
            )
        )

    def _commit(self, source: str, label: str, extra: str = "") -> None:
        query = self.query.get().strip()
        description = self._description_text()
        camera_path = self.image_path
        added_by = self.added_by
        self.status.configure(text=f"Checking {label} against the camera picture.")

        def work() -> None:
            from silva.commands.scene_look import adopt_reference, speak_scene
            from silva.logger import log_error

            try:
                speech = adopt_reference(
                    camera_path,
                    source,
                    label=label,
                    query=query,
                    description=description,
                    added_by=added_by,
                )
            except Exception as exc:
                log_error("Could not save the reference picture", exc=exc)
                speech = f"I could not save {label} as the reference."
            speech = f"{speech}{extra}"
            speak_scene(speech)
            self.dialog.after(0, lambda: self.status.configure(text=speech))

        threading.Thread(target=work, name="silva-reference-commit", daemon=True).start()


class _DropRegistration:
    def __init__(self) -> None:
        self.hwnds: set[int] = set()
        self.target = None
        self.wrapped = None
        self.ready = False
        self.failed = False


class _FileDropTarget:
    _public_methods_ = ["DragEnter", "DragOver", "DragLeave", "Drop"]
    _com_interfaces_: list = []

    def __init__(self, callback) -> None:
        self._callback = callback

    def DragEnter(self, data_object, key_state, point, effect):
        del data_object, key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragOver(self, key_state, point, effect):
        del key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragLeave(self):
        return None

    def Drop(self, data_object, key_state, point, effect):
        from win32com.shell import shellcon

        del key_state, point
        try:
            items = _items_from_drop(data_object)
            if items:
                self._callback(items, None)
        except Exception as exc:
            from silva.logger import log_error

            log_error("Reference drop failed", exc=exc)
            return shellcon.DROPEFFECT_NONE
        return effect


def _items_from_drop(data_object) -> list[str]:
    import pythoncom
    import win32con
    from win32com.shell import shell

    try:
        medium = data_object.GetData((win32con.CF_HDROP, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
        handle = getattr(medium, "data_handle", None)
        count = int(shell.DragQueryFile(handle, -1))
        paths = [str(shell.DragQueryFile(handle, index)) for index in range(count)]
        found = [path for path in paths if path]
        if found:
            return found
    except Exception:
        pass
    text = _drop_text(data_object)
    return [text] if text.lower().startswith("http") else []


def _drop_text(data_object) -> str:
    import pythoncom
    import win32con

    formats = [win32con.CF_UNICODETEXT]
    try:
        formats.append(pythoncom.RegisterClipboardFormat("UniformResourceLocatorW"))
    except Exception:
        pass
    for fmt in formats:
        try:
            medium = data_object.GetData((fmt, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
        except Exception:
            continue
        data = getattr(medium, "data", None)
        if isinstance(data, bytes):
            text = data.decode("utf-16-le", errors="ignore")
        else:
            text = str(data or "")
        text = text.replace("\x00", "").strip()
        if text.lower().startswith("http"):
            return text.split()[0]
    return ""


def _prepare_drop_target(registration: _DropRegistration, callback) -> bool:
    import sys

    if registration.ready or registration.failed or sys.platform != "win32":
        return registration.ready
    try:
        import pythoncom
        from win32com.server.util import wrap

        pythoncom.OleInitialize()
        _FileDropTarget._com_interfaces_ = [pythoncom.IID_IDropTarget]
        registration.target = _FileDropTarget(callback)
        registration.wrapped = wrap(registration.target)
        registration.ready = True
        return True
    except Exception as exc:
        registration.failed = True
        from silva.logger import log_error

        log_error("Reference file drop could not attach", exc=exc)
        return False


def _register_widget_drop(registration: _DropRegistration, widget: tk.Misc) -> None:
    if not registration.ready:
        return
    try:
        hwnd = int(widget.winfo_id())
    except (tk.TclError, TypeError, ValueError):
        return
    if not hwnd or hwnd in registration.hwnds:
        return
    try:
        import pythoncom

        pythoncom.RegisterDragDrop(hwnd, registration.wrapped)
    except Exception as exc:
        from silva.logger import log_error

        log_error("Reference file drop could not attach", exc=exc)
        return
    registration.hwnds.add(hwnd)


def _revoke_drop_registration(registration: _DropRegistration) -> None:
    hwnds = list(registration.hwnds)
    registration.hwnds.clear()
    registration.ready = False
    try:
        import pythoncom
    except Exception:
        return
    for hwnd in hwnds:
        try:
            pythoncom.RevokeDragDrop(hwnd)
        except Exception:
            pass
