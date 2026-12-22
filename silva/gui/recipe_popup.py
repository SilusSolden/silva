"""Recipe organizer. Drop pictures, keep the label, and click where to get the food."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Optional

from silva.commands.recipe_store import (
    Ingredient,
    Recipe,
    compute_recipe_nutrition,
    delete_recipe,
    format_ingredient_line,
    format_nutrition,
    get_recipe,
    get_recipe_by_name,
    list_recipes,
    save_recipe,
)
from silva.gui.display_manager import register, unregister
from silva.logger import log_error

PRIMARY = "#1A237E"
ACCENT = "#E67E22"
BG = "#F5F7FA"
CARD = "#FFFFFF"
TEXT = "#1F2A36"
MUTED = "#6B7A8D"
LINK = "#1565C0"
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
_popup: "RecipePopup | None" = None
_PENDING_PICTURES: queue.Queue[list[str]] = queue.Queue()


class RecipePopup:
    def __init__(self, parent: Optional[tk.Misc] = None, select_id: str = "") -> None:
        self._owns_root = parent is None
        self.root = tk.Tk() if parent is None else tk.Toplevel(parent)
        self.root.title("Silva Recipe Organizer")
        self.root.geometry("1080x760")
        self.root.configure(bg=BG)
        register(self.root)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        self.current_recipe: Optional[Recipe] = None
        self._rows: list[dict] = []
        self._path: list[str] = []
        self._photo_refs: list[Any] = []
        self._selected_picture = ""
        self._drops = _DropRegistration()
        self._select_id = select_id
        self._busy = False
        self._closed = False
        self._refreshing = False
        self.root.minsize(980, 640)

        self._build_ui()
        self._refresh_list()
        self.root.bind("<Control-v>", self._paste_picture)
        self.root.bind("<Control-V>", self._paste_picture)
        self.detail_text.bind("<<Paste>>", self._paste_picture)
        self.root.after(200, self._attach_drop)
        self.root.after(200, self._poll_pictures)
        if select_id:
            self.root.after(50, lambda: self.select_id(select_id))
        try:
            from silva.commands.recipe_audit import start_recipe_audit

            start_recipe_audit()
        except Exception:
            pass

    def _build_ui(self) -> None:
        top = tk.Frame(self.root, bg=PRIMARY, height=56)
        top.pack(fill="x")
        top.pack_propagate(False)
        tk.Label(
            top,
            text="Recipe Organizer",
            bg=PRIMARY,
            fg="white",
            font=tkfont.Font(family="Segoe UI", size=16, weight="bold"),
        ).pack(side="left", padx=16, pady=14)
        tk.Button(
            top,
            text="+ New Recipe",
            bg=ACCENT,
            fg="white",
            font=tkfont.Font(family="Segoe UI", size=10, weight="bold"),
            relief="flat",
            padx=12,
            pady=6,
            command=self._new_recipe,
        ).pack(side="right", padx=14, pady=10)

        search_frame = tk.Frame(self.root, bg=BG)
        search_frame.pack(fill="x", padx=16, pady=8)
        tk.Label(search_frame, text="Search:", bg=BG, fg=TEXT).pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._refresh_list())
        search_entry = tk.Entry(search_frame, textvariable=self.search_var, width=40)
        search_entry.pack(side="left", padx=8, fill="x", expand=True)
        search_entry.bind("<<Paste>>", self._paste_picture)

        bottom = tk.Frame(self.root, bg=BG, height=64)
        bottom.pack(side="bottom", fill="x")
        bottom.pack_propagate(False)
        tk.Button(bottom, text="Edit", bg=PRIMARY, fg="white", relief="flat", padx=14, pady=6, command=self._edit_recipe).pack(
            side="left", padx=16, pady=12
        )
        tk.Button(bottom, text="Delete", bg="#C0392B", fg="white", relief="flat", padx=14, pady=6, command=self._delete_current).pack(
            side="left", padx=8, pady=12
        )
        tk.Button(
            bottom,
            text="Look up this recipe",
            bg=ACCENT,
            fg="white",
            relief="flat",
            padx=14,
            pady=6,
            command=self._lookup_current,
        ).pack(side="left", padx=8, pady=12)
        tk.Button(
            bottom,
            text="Add pictures",
            bg="#27AE60",
            fg="white",
            relief="flat",
            padx=14,
            pady=6,
            command=self._upload_image,
        ).pack(side="right", padx=16, pady=12)
        tk.Button(
            bottom,
            text="Paste picture",
            bg="#1E8449",
            fg="white",
            relief="flat",
            padx=14,
            pady=6,
            command=self._paste_picture,
        ).pack(side="right", padx=8, pady=12)
        self.status = tk.Label(
            bottom,
            text="Right-click a recipe to delete it. Drop or paste a picture to store it.",
            bg=BG,
            fg=MUTED,
            anchor="w",
        )
        self.status.pack(side="left", fill="x", expand=True, padx=8)

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=16, pady=8)

        left = tk.Frame(main, bg=CARD, width=280)
        left.pack(side="left", fill="y", padx=(0, 8))
        left.pack_propagate(False)
        self.list_title = tk.Label(
            left,
            text="Recipes",
            bg=CARD,
            fg=TEXT,
            font=tkfont.Font(family="Segoe UI", size=11, weight="bold"),
        )
        self.list_title.pack(anchor="w", padx=12, pady=(12, 4))
        self.listbox = tk.Listbox(
            left,
            bg="white",
            fg=TEXT,
            selectbackground=PRIMARY,
            selectforeground="white",
            font=tkfont.Font(family="Segoe UI", size=10),
        )
        self.listbox.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.listbox.bind("<<Paste>>", self._paste_picture)
        self.listbox.bind("<<ListboxSelect>>", lambda _e: self._on_select())
        self.listbox.bind("<Button-3>", self._right_click)

        right = tk.Frame(main, bg=CARD)
        right.pack(side="right", fill="both", expand=True)
        self.preview = tk.Label(right, bg=CARD)
        self.preview.pack(anchor="w", padx=12, pady=(12, 0))
        self.preview_caption = tk.Label(
            right,
            text="",
            bg=CARD,
            fg=TEXT,
            font=tkfont.Font(family="Segoe UI", size=10, weight="bold"),
        )
        self.preview_caption.pack(anchor="w", padx=12)
        self.image_row = tk.Frame(right, bg=CARD)
        self.image_row.pack(fill="x", padx=12, pady=(12, 0))
        self.link_row = tk.Frame(right, bg=CARD)
        self.link_row.pack(fill="x", padx=12, pady=(8, 0))
        self.detail_text = tk.Text(
            right,
            bg="white",
            fg=TEXT,
            wrap="word",
            font=tkfont.Font(family="Segoe UI", size=11),
            padx=16,
            pady=16,
            height=16,
        )
        self.detail_text.pack(fill="both", expand=True, padx=12, pady=12)

    def _refresh_list(self) -> None:
        from silva.commands.recipe_panels import organizer_level

        self._refreshing = True
        query = self.search_var.get().strip()
        rows = list_recipes(query=query)
        if query and not self._path:
            found = sorted(rows, key=lambda row: str(row.get("name") or "").lower())
            self._rows = []
            for row in found:
                item = dict(row)
                item["kind"] = "recipe"
                self._rows.append(item)
        else:
            self._rows = organizer_level(rows, self._path)
        self.listbox.delete(0, "end")
        for row in self._rows:
            self.listbox.insert("end", _level_label(row))
        title = " / ".join(self._path) if self._path else "Recipes"
        self.list_title.configure(text=title)
        self._refreshing = False

    def select_id(self, recipe_id: str) -> None:
        from silva.commands.recipe_panels import category_of, season_of

        recipe = get_recipe(recipe_id)
        if recipe is None:
            return
        filed = {
            "season": recipe.season,
            "category": recipe.category,
            "meal_kind": recipe.meal_kind,
        }
        season = season_of(filed)
        category = category_of(filed)
        self._path = [season, category] if season else [category]
        self._refresh_list()
        self.current_recipe = recipe
        self._show_detail(recipe)
        for index, row in enumerate(self._rows):
            if row.get("kind") == "recipe" and (row.get("id") == recipe_id or row.get("name") == recipe.name):
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(index)
                self.listbox.see(index)
                break

    def _on_select(self) -> None:
        if getattr(self, "_refreshing", False):
            return
        sel = self.listbox.curselection()
        if not sel:
            return
        row = self._rows[sel[0]] if sel[0] < len(self._rows) else None
        if not row:
            return
        kind = str(row.get("kind") or "recipe")
        if kind == "back":
            self._path = self._path[:-1]
            self._refresh_list()
            return
        if kind == "folder":
            self._path = self._path + [str(row.get("name") or "")]
            self._refresh_list()
            return
        recipe = get_recipe(str(row.get("id"))) if row.get("id") else get_recipe_by_name(str(row.get("name") or ""))
        if recipe:
            self.current_recipe = recipe
            self._show_detail(recipe)

    def _right_click(self, event) -> None:
        index = self.listbox.nearest(event.y)
        if index < 0 or index >= len(self._rows):
            return
        row = self._rows[index]
        if row.get("kind") != "recipe":
            return
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.activate(index)
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Delete", command=lambda: self._delete_row(row))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _delete_row(self, row: dict) -> None:
        recipe = get_recipe(str(row.get("id") or "")) if row.get("id") else None
        if recipe is None:
            return
        if not messagebox.askyesno("Delete", f"Delete '{recipe.name}'?"):
            return
        delete_recipe(recipe.id)
        if self.current_recipe and self.current_recipe.id == recipe.id:
            self.current_recipe = None
            self.detail_text.configure(state="normal")
            self.detail_text.delete("1.0", "end")
            self.detail_text.configure(state="disabled")
            self._clear_images()
            self._clear_links()
        self._refresh_list()

    def _show_detail(self, recipe: Recipe) -> None:
        self._clear_images()
        self._clear_links()
        self._show_images(recipe)
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        from silva.commands.recipe_panels import canonical_category, recipe_title

        title = recipe_title(recipe.name)
        self.detail_text.insert("end", f"{title}\n")
        self.detail_text.insert("end", "=" * max(8, len(title)) + "\n\n")
        if recipe.meal_kind:
            self.detail_text.insert("end", f"Kind: {canonical_category(recipe.meal_kind) or recipe.meal_kind}\n")
        if recipe.what_it_is and recipe_title(recipe.what_it_is) != title:
            self.detail_text.insert("end", f"This is {recipe_title(recipe.what_it_is)}.\n")
        folder = canonical_category(recipe.category)
        if folder:
            self.detail_text.insert("end", f"Category: {folder}\n")
        if recipe.season:
            self.detail_text.insert("end", f"Season: {recipe.season}\n")
        self.detail_text.insert("end", f"Servings: {recipe.servings}\n\n")
        self.detail_text.insert("end", "Label health:\n")
        if recipe.label_health:
            source = "from the label" if recipe.health_source == "label" else "stored with the item"
            self.detail_text.insert("end", f"  ({source})\n")
            for key, value in recipe.label_health.items():
                self.detail_text.insert("end", f"  {key.replace('_', ' ')}: {value}\n")
        else:
            self.detail_text.insert("end", "  (no label numbers stored)\n")
        if recipe.label_text:
            self.detail_text.insert("end", "\nLabel:\n")
            self.detail_text.insert("end", recipe.label_text.strip()[:2000] + "\n")
        self.detail_text.insert("end", "\nIngredients:\n")
        if recipe.ingredients:
            for ing in recipe.ingredients:
                self.detail_text.insert("end", f"  • {format_ingredient_line(ing)}\n")
        else:
            self.detail_text.insert("end", "  (none)\n")
        self.detail_text.insert("end", "\nRecipe card:\n")
        self.detail_text.insert("end", (recipe.from_scratch or "(none)") + "\n\n")
        self.detail_text.insert("end", "Site-style steps:\n")
        self.detail_text.insert("end", (recipe.instructions or "(none)") + "\n\n")
        if not recipe.label_health:
            _totals, per_serving = compute_recipe_nutrition(recipe)
            if any(float(value or 0) for value in per_serving.values()):
                self.detail_text.insert("end", "Estimated nutrition per serving:\n")
                self.detail_text.insert("end", format_nutrition(per_serving) + "\n")
        self.detail_text.configure(state="disabled")
        self._show_links(recipe)

    def _show_images(self, recipe: Recipe) -> None:
        paths = [path for path in recipe.image_paths if path and Path(path).is_file()]
        if recipe.reference_image and recipe.reference_image not in paths and Path(recipe.reference_image).is_file():
            paths.append(recipe.reference_image)
        finished = ""
        for index, path in enumerate(paths):
            role = recipe.picture_roles[index] if index < len(recipe.picture_roles) else ""
            if role == "finished" or path == recipe.reference_image:
                finished = path
                break
        if self._selected_picture not in paths:
            self._selected_picture = finished or (paths[0] if paths else "")
        if self._selected_picture:
            large = _thumbnail(self._selected_picture, size=(280, 200))
            if large is not None:
                self.preview.configure(image=large)
                self._photo_refs.append(large)
            self.preview_caption.configure(text=_picture_caption(recipe, self._selected_picture))
        else:
            self.preview.configure(image="")
            self.preview_caption.configure(text="")
        row = None
        shown = 0
        for path in paths:
            if shown >= 16:
                break
            photo = _thumbnail(path, size=(88, 64))
            if photo is None:
                continue
            if shown % 6 == 0:
                row = tk.Frame(self.image_row, bg=CARD)
                row.pack(anchor="w", pady=2)
            caption = _picture_caption(recipe, path)
            box = tk.Frame(row, bg=CARD)
            box.pack(side="left", padx=4)
            picture = tk.Label(box, image=photo, bg=CARD, cursor="hand2")
            picture.pack()
            picture.bind("<Button-1>", lambda _event, chosen=path: self._select_picture(chosen))
            tk.Label(box, text=caption, bg=CARD, fg=MUTED, font=tkfont.Font(family="Segoe UI", size=8)).pack()
            self._photo_refs.append(photo)
            shown += 1

    def _select_picture(self, path: str) -> None:
        if not self.current_recipe:
            return
        self._selected_picture = path
        self._show_detail(self.current_recipe)

    def _show_links(self, recipe: Recipe) -> None:
        links = [item for item in recipe.sources if item.get("url") and item.get("kind") != "image"]
        if recipe.source_url and recipe.source_url not in {item.get("url") for item in links}:
            links.insert(0, {"label": "Recipe page", "url": recipe.source_url, "kind": "recipe"})
        if not links:
            return
        tk.Label(
            self.link_row,
            text="Click where to get it or how it is made:",
            bg=CARD,
            fg=TEXT,
            font=tkfont.Font(family="Segoe UI", size=10, weight="bold"),
        ).pack(anchor="w")
        for item in links[:8]:
            kind = "Get it" if item.get("kind") == "buy" else "How to make"
            label = f"{kind}: {item.get('label') or item.get('url')}"
            button = tk.Label(self.link_row, text=label[:110], bg=CARD, fg=LINK, cursor="hand2", anchor="w")
            button.pack(fill="x", pady=1)
            button.bind("<Button-1>", lambda _event, url=item.get("url"): webbrowser.open(url))

    def _clear_images(self) -> None:
        for child in self.image_row.winfo_children():
            child.destroy()
        self._photo_refs.clear()

    def _clear_links(self) -> None:
        for child in self.link_row.winfo_children():
            child.destroy()

    def _new_recipe(self) -> None:
        self.current_recipe = None
        self._open_editor(Recipe(id="", name="", ingredients=[], instructions=""))

    def _edit_recipe(self) -> None:
        if not self.current_recipe:
            messagebox.showinfo("Recipe Organizer", "Select a recipe first.")
            return
        self._open_editor(self.current_recipe)

    def _delete_current(self) -> None:
        if not self.current_recipe:
            messagebox.showinfo("Recipe Organizer", "Select a recipe first.")
            return
        self._delete_row({"id": self.current_recipe.id, "kind": "recipe", "name": self.current_recipe.name})

    def _upload_image(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Choose food or label pictures",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp")],
        )
        if paths:
            _PENDING_PICTURES.put(list(paths))
            self.status.configure(text="Reading the pictures and storing the label.")

    def _lookup_current(self) -> None:
        if not self.current_recipe or not self.current_recipe.name:
            messagebox.showinfo("Recipe Organizer", "Select a recipe first.")
            return
        name = self.current_recipe.name
        self.status.configure(text=f"Looking up how to make {name}.")

        def work() -> None:
            try:
                from silva.commands.recipe_handler import lookup_named

                recipe = lookup_named(name)
            except Exception as exc:
                log_error("Recipe lookup failed", exc=exc)
                recipe = None
            self.root.after(0, lambda: self._finish_lookup(recipe, name))

        threading.Thread(target=work, name="silva-recipe-button", daemon=True).start()

    def _finish_lookup(self, recipe: Recipe | None, name: str) -> None:
        if recipe is None:
            self.status.configure(text=f"I could not find how to make {name}.")
            return
        self.status.configure(text=f"Stored how to make {recipe.name}.")
        self._refresh_list()
        self.select_id(recipe.id)

    def _paste_picture(self, _event=None):
        """Paste a copied picture. The text box must not take the image itself."""
        from silva.commands.recipe_scan import save_clipboard_picture

        path = ""
        try:
            path = save_clipboard_picture()
        except Exception as exc:
            log_error("Recipe picture paste failed", exc=exc)
        if not path:
            if _event is None:
                self.status.configure(text="Copy a picture of the item, then paste it here.")
            return None
        _PENDING_PICTURES.put([path])
        self.status.configure(text="Pasting the picture and reading the label.")
        return "break"

    def _poll_pictures(self) -> None:
        if self._closed:
            return
        if not self._busy:
            try:
                paths = _PENDING_PICTURES.get_nowait()
            except queue.Empty:
                paths = None
            if paths:
                self._busy = True
                self._start_drop(paths)
        try:
            self.root.after(200, self._poll_pictures)
        except tk.TclError:
            self._closed = True

    def _start_drop(self, paths: list[str]) -> None:
        images = [path for path in paths if Path(path).suffix.lower() in _IMAGE_EXTS and Path(path).is_file()]
        if not images:
            self._busy = False
            self.status.configure(text="Copy a picture of the food or the label, then paste it here.")
            return
        self.status.configure(text="Reading the pictures and storing the label.")

        def work() -> None:
            try:
                from silva.commands.recipe_handler import ingest_dropped_images

                recipe = ingest_dropped_images(images)
            except Exception as exc:
                log_error("Dropped recipe pictures failed", exc=exc)
                recipe = None
            self.root.after(0, lambda: self._finish_drop(recipe))

        threading.Thread(target=work, name="silva-recipe-drop", daemon=True).start()

    def _finish_drop(self, recipe: Recipe | None) -> None:
        self._busy = False
        if self._closed:
            return
        if recipe is None:
            self.status.configure(text="I could not store those pictures.")
            return
        self.status.configure(text=f"Stored {recipe.name}.")
        self._refresh_list()
        self.select_id(recipe.id)

    def _attach_drop(self) -> None:
        if _prepare_drop_target(self._drops, self._queue_drop):
            _register_widget_drop(self._drops, self.root)

    def _queue_drop(self, items: list[str], _point) -> None:
        paths = [path for path in items if path]
        if paths:
            _PENDING_PICTURES.put(paths)

    def _open_editor(self, recipe: Recipe) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"Edit {recipe.name or 'New Recipe'}")
        win.geometry("700x750")
        win.configure(bg=BG)
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="Name:", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(14, 0))
        name_var = tk.StringVar(value=recipe.name)
        tk.Entry(win, textvariable=name_var, width=60).pack(fill="x", padx=16)

        tk.Label(win, text="Category:", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(10, 0))
        cat_var = tk.StringVar(value=recipe.category)
        tk.Entry(win, textvariable=cat_var, width=60).pack(fill="x", padx=16)

        tk.Label(win, text="Servings:", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(10, 0))
        serv_var = tk.StringVar(value=str(recipe.servings))
        tk.Entry(win, textvariable=serv_var, width=10).pack(anchor="w", padx=16)

        tk.Label(win, text="Ingredients (one per line, e.g. '2 cups flour'):", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 0))
        ing_text = tk.Text(win, height=8, wrap="word")
        ing_text.pack(fill="x", padx=16)
        ing_text.bind("<<Paste>>", self._paste_picture)
        for ing in recipe.ingredients:
            prepared = f" ({ing.prepared})" if ing.prepared else ""
            ing_text.insert("end", f"{ing.amount} {ing.unit} {ing.name}{prepared}\n")

        tk.Label(win, text="How to make it:", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(10, 0))
        instr_text = tk.Text(win, height=10, wrap="word")
        instr_text.pack(fill="both", expand=True, padx=16)
        instr_text.bind("<<Paste>>", self._paste_picture)
        instr_text.insert("1.0", recipe.from_scratch or recipe.instructions)

        tk.Label(win, text="Source URL (optional):", bg=BG, fg=TEXT).pack(anchor="w", padx=16, pady=(10, 0))
        url_var = tk.StringVar(value=recipe.source_url)
        tk.Entry(win, textvariable=url_var, width=60).pack(fill="x", padx=16)

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=16, pady=16)

        def do_save() -> None:
            try:
                servings = int(serv_var.get() or "1")
            except ValueError:
                servings = 1
            ingredients: list[Ingredient] = []
            for line in ing_text.get("1.0", "end").splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = line.split(None, 2)
                if len(parts) >= 3:
                    try:
                        amount = float(parts[0])
                    except ValueError:
                        amount = 1.0
                    ingredients.append(Ingredient(name=parts[2], amount=amount, unit=parts[1], prepared=""))
                else:
                    ingredients.append(Ingredient(name=line, amount=1.0, unit="", prepared=""))
            new_recipe = Recipe(
                id=recipe.id or __import__("uuid").uuid4().hex,
                name=name_var.get().strip() or "Untitled item",
                what_it_is=recipe.what_it_is or name_var.get().strip(),
                ingredients=ingredients,
                instructions=instr_text.get("1.0", "end").strip(),
                from_scratch=instr_text.get("1.0", "end").strip(),
                category=cat_var.get().strip(),
                source_url=url_var.get().strip(),
                image_path=recipe.image_path,
                image_paths=list(recipe.image_paths),
                reference_image=recipe.reference_image,
                label_text=recipe.label_text,
                label_health=dict(recipe.label_health),
                health_source=recipe.health_source,
                sources=list(recipe.sources),
                servings=servings,
            )
            totals, per_serving = compute_recipe_nutrition(new_recipe)
            new_recipe.total_nutrition = totals
            new_recipe.per_serving_nutrition = per_serving
            try:
                save_recipe(new_recipe)
            except Exception as exc:
                log_error("Recipe save failed", exc=exc)
                messagebox.showerror("Error", f"Could not save recipe: {exc}")
                return
            self.current_recipe = new_recipe
            self._refresh_list()
            self.select_id(new_recipe.id)
            win.destroy()

        tk.Button(btns, text="Save", bg=PRIMARY, fg="white", relief="flat", padx=18, pady=6, command=do_save).pack(side="left", padx=6)
        tk.Button(btns, text="Cancel", bg=MUTED, fg="white", relief="flat", padx=18, pady=6, command=win.destroy).pack(side="left", padx=6)

    def _close(self) -> None:
        global _popup
        self._closed = True
        _revoke_drop_registration(self._drops)
        unregister(self.root)
        if _popup is self:
            _popup = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def show_recipe_organizer(parent: tk.Misc | None = None, select_id: str = "") -> None:
    global _popup
    if _popup is not None:
        try:
            if _popup.root.winfo_exists():
                _popup.root.lift()
                if select_id:
                    _popup.select_id(select_id)
                return
        except tk.TclError:
            _popup = None
    _popup = RecipePopup(parent, select_id=select_id)
    if parent is None:
        _popup.root.mainloop()


def open_recipe_popup(select_id: str = "") -> None:
    """Open the organizer on the shared display thread."""
    try:
        from silva.gui.display_host import host_root, start_display_host

        start_display_host()
        parent = host_root()
    except Exception:
        parent = None
    if parent is not None:
        try:
            parent.after(0, lambda: show_recipe_organizer(parent, select_id))
            return
        except tk.TclError:
            pass
    threading.Thread(
        target=lambda: show_recipe_organizer(None, select_id),
        name="silva-recipe-window",
        daemon=True,
    ).start()


def _level_label(row: dict) -> str:
    from silva.commands.recipe_panels import recipe_title

    kind = str(row.get("kind") or "recipe")
    name = str(row.get("name") or "Untitled")
    if kind == "back":
        return "Back"
    if kind == "folder":
        return name
    return recipe_title(name)


def _row_label(row: dict) -> str:
    """Recipe name only. The folder list is the category."""
    return _level_label({"kind": "recipe", "name": row.get("name") or "Untitled"})


def _picture_caption(recipe: Recipe, path: str) -> str:
    kind = recipe.meal_kind
    role = ""
    for index, stored in enumerate(recipe.image_paths):
        if stored == path and index < len(recipe.picture_roles):
            role = recipe.picture_roles[index]
            break
    if path == recipe.reference_image and not role:
        role = "finished"
    titles = {
        "front": "Front of the package",
        "label": "Label",
        "picture": "Package photo",
        "finished": "Finished dish",
    }
    title = titles.get(role, "Photo")
    for ingredient in recipe.ingredients:
        if ingredient.image == path and ingredient.name:
            title = f"Buy: {ingredient.name}"
    if kind:
        return f"{title} · {kind}"
    return title


def _thumbnail(path: str, size: tuple[int, int] = (140, 100)):
    try:
        from PIL import Image, ImageTk
    except ImportError:
        return None
    try:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
            image.thumbnail(size)
            shown = image.copy()
        return ImageTk.PhotoImage(shown)
    except Exception:
        return None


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
            log_error("Recipe picture drop failed", exc=exc)
            return shellcon.DROPEFFECT_NONE
        return effect


def _items_from_drop(data_object) -> list[str]:
    """File paths, or a picture copied onto the window. Never touches the window itself."""
    from silva.commands.recipe_scan import copy_picture_files, save_picture_file

    files = copy_picture_files(_file_paths_from_drop(data_object))
    if files:
        return files
    image = _image_from_drop(data_object)
    if image is None:
        return []
    try:
        saved = save_picture_file(image)
    except Exception:
        return []
    return [saved] if saved else []


def _file_paths_from_drop(data_object) -> list[str]:
    import pythoncom
    import win32con
    from win32com.shell import shell

    try:
        medium = data_object.GetData((win32con.CF_HDROP, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
    except Exception:
        return []
    handle = getattr(medium, "data_handle", None)
    if not handle:
        return []
    try:
        count = int(shell.DragQueryFile(handle, -1))
    except Exception:
        return []
    paths: list[str] = []
    for index in range(min(max(count, 0), 12)):
        try:
            item = shell.DragQueryFile(handle, index)
        except Exception:
            continue
        if item:
            paths.append(str(item))
    return paths


def _image_from_drop(data_object):
    """A copied picture that arrived as image data instead of a file."""
    import io

    import pythoncom
    from PIL import Image

    formats: list[int] = []
    try:
        formats.append(int(pythoncom.RegisterClipboardFormat("PNG")))
    except Exception:
        pass
    formats.extend((8, 2))  # CF_DIB, CF_BITMAP are handled below; 8 is CF_DIB
    for fmt in formats:
        if fmt == 2:
            continue
        try:
            medium = data_object.GetData((fmt, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
        except Exception:
            continue
        data = getattr(medium, "data", None)
        if not data:
            continue
        blob = bytes(data)
        try:
            if fmt == 8:
                blob = _bmp_from_dib(blob)
                if not blob:
                    continue
            with Image.open(io.BytesIO(blob)) as image:
                return image.convert("RGB")
        except Exception:
            continue
    return None


def _bmp_from_dib(dib: bytes) -> bytes:
    import struct

    if len(dib) < 40:
        return b""
    header_size = struct.unpack_from("<I", dib, 0)[0]
    bit_count = struct.unpack_from("<H", dib, 14)[0]
    compression = struct.unpack_from("<I", dib, 16)[0]
    colors_used = struct.unpack_from("<I", dib, 32)[0]
    palette = 0
    if bit_count <= 8:
        palette = (colors_used or (1 << bit_count)) * 4
    elif compression == 3:
        palette = 12
    offset = 14 + header_size + palette
    return struct.pack("<2sIHHI", b"BM", 14 + len(dib), 0, 0, offset) + dib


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
        log_error("Recipe picture drop could not attach", exc=exc)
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
        log_error("Recipe picture drop could not attach", exc=exc)
        return
    registration.hwnds.add(hwnd)


def _revoke_drop_registration(registration: _DropRegistration) -> None:
    hwnds = list(registration.hwnds)
    registration.hwnds.clear()
    registration.ready = False
    try:
        import pythoncom

        for hwnd in hwnds:
            try:
                pythoncom.RevokeDragDrop(hwnd)
            except Exception:
                pass
    except Exception:
        pass


if __name__ == "__main__":
    open_recipe_popup()
