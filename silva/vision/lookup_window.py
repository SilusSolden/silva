"""A small window showing what Silva found online next to what she sees, so you can check before she saves.

    python -m silva.vision.lookup_window <picture>

It reloads the picture when she shows another one, and closes when you answer (by voice, or with its buttons),
when Silva writes close.flag, after 3 minutes, or with Esc. It uses no graphics card.
"""

from __future__ import annotations

import json
import sys
import time
import tkinter as tk
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return 1
    picture = Path(args[0])
    folder = picture.parent
    close_flag, answer = folder / "close.flag", folder / "answer.json"
    from PIL import Image, ImageTk

    root = tk.Tk()
    root.title("Silva - is this it?")
    root.configure(bg="#081620")
    root.attributes("-topmost", True)
    label = tk.Label(root, bg="#081620", bd=0)
    label.pack(padx=6, pady=6)
    bar = tk.Frame(root, bg="#081620")
    bar.pack(pady=(0, 8))
    state = {"mtime": 0.0, "photo": None, "start": time.time()}

    def reply(word: str) -> None:
        try:
            answer.write_text(json.dumps({"answer": word, "time": time.time()}), encoding="utf-8")
        except OSError:
            pass
        if word != "next":
            root.destroy()

    for text, word, color in (("Yes, save it", "yes", "#1f8f5f"), ("Next picture", "next", "#1f6f8f"), ("No", "no", "#8f2f2f")):
        tk.Button(bar, text=text, command=lambda w=word: reply(w), bg=color, fg="white", activebackground=color,
                  relief="flat", padx=14, pady=4).pack(side="left", padx=6)

    def tick() -> None:
        if close_flag.exists() or time.time() - state["start"] > 180:
            root.destroy()
            return
        try:
            mtime = picture.stat().st_mtime
            if mtime != state["mtime"]:
                state["mtime"] = mtime
                state["photo"] = ImageTk.PhotoImage(Image.open(picture))
                label.configure(image=state["photo"])
        except Exception:
            pass
        root.after(400, tick)

    root.bind("<Escape>", lambda _e: root.destroy())
    tick()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
