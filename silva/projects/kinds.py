"""What kind of project this is, and (for things you mostly buy) the shopping list and cost board.

Labels: "Computer build", "Electronics", "Smart home", "Woodwork & home", "3D-printed build".
For a computer build (a gaming PC, a home server, "a new brain for the AI to run on") Silva makes a
parts list, then fills a cost board with it: each part's price is searched online first, then the part
is added, one at a time, so you watch the board fill up. Prices that can't be found are added at $0
with a note, and the board keeps checking them (the cost board's live prices).
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from silva.logger import log_info

LABELS = [
    ("Computer build", r"\b(pc|computer|server|workstation|rig|home ?lab|nas|mini pc|brain for (?:the |my )?ai|ai brain|"
                       r"(?:new|another) (?:system|brain)|gaming (?:pc|setup|rig)|render (?:box|machine)|cluster)\b"),
    ("Smart home", r"\b(smart home|home assistant|security camera|camera system|smart (?:plug|light|lock|switch)|zigbee|doorbell)\b"),
    ("Electronics", r"\b(arduino|esp32|raspberry|pico|circuit|pcb|sensor|led strip|solder|battery pack|charger|solar|motor driver|"
                    r"robot|drone|rc )\b"),
    ("Woodwork & home", r"\b(shed|deck|patio|table|desk|cabinet|bookshelf|shelves|fence|garden bed|workbench|wood)\b"),
]

# Shopping lists for computer builds. Names are written the way shops list them, so the price search finds them.
COMPUTER_LISTS = {
    "ai": [("Graphics card", "NVIDIA GeForce RTX 5090 32GB"), ("Processor", "AMD Ryzen 9 9950X"),
           ("Motherboard", "X870E ATX motherboard"), ("Memory", "128GB DDR5 6000 RAM kit (4x32GB)"),
           ("Fast storage", "4TB NVMe Gen4 SSD"), ("Power supply", "1300W 80 Plus Gold ATX 3.1 power supply"),
           ("Cooler", "360mm AIO liquid CPU cooler"), ("Case", "full tower airflow PC case")],
    "gaming": [("Graphics card", "NVIDIA GeForce RTX 5070 Ti 16GB"), ("Processor", "AMD Ryzen 7 9800X3D"),
               ("Motherboard", "B850 ATX motherboard"), ("Memory", "32GB DDR5 6000 RAM kit (2x16GB)"),
               ("Storage", "2TB NVMe Gen4 SSD"), ("Power supply", "850W 80 Plus Gold ATX 3.1 power supply"),
               ("Cooler", "tower air CPU cooler"), ("Case", "mid tower airflow PC case")],
    "server": [("Computer", "Intel N100 mini PC 16GB"), ("Storage", "4TB NAS hard drive"), ("Storage (second)", "4TB NAS hard drive"),
               ("Drive enclosure", "2 bay USB 3 drive enclosure"), ("Backup power", "600VA UPS battery backup"),
               ("Network", "Cat6 ethernet cable 10ft")],
}


def label(name: str, brief: str = "") -> str:
    text = f" {name} {brief} ".lower()
    for title, pattern in LABELS:
        if re.search(pattern, text):
            return title
    return "3D-printed build"


def computer_flavour(text: str) -> str:
    text = text.lower()
    if re.search(r"\b(ai|brain|llm|model|machine learning|neural|silva|assistant|local ai|ollama|training)\b", text):
        return "ai"
    if re.search(r"\b(server|nas|home ?lab|media|plex|backup|files?)\b", text):
        return "server"
    return "gaming"


def shopping_list(data: dict) -> list[dict[str, Any]]:
    """Things to buy for this project: computer parts for a computer build, plus any part marked 'buy'."""
    rows: list[dict[str, Any]] = []
    if data.get("category") == "Computer build":
        flavour = computer_flavour(data.get("name", "") + " " + data.get("brief", ""))
        rows = [{"role": role, "name": item, "qty": 1} for role, item in COMPUTER_LISTS[flavour]]
    for part in data.get("parts") or []:
        if part.get("kind") == "buy":
            rows.append({"role": "Part", "name": part.get("name", "part"), "qty": int(part.get("qty", 1) or 1)})
    for part in data.get("wanted_parts") or []:
        if str(part.get("kind", "")).startswith("buy") and not any(r["name"].lower() == str(part.get("name", "")).lower() for r in rows):
            rows.append({"role": "Part", "name": str(part.get("name")), "qty": int(part.get("qty", 1) or 1)})
    return rows


def fill_cost_board(data: dict, items: list[dict[str, Any]], *, on_item: Callable[[str, float | None], None] | None = None,
                    pause: float = 0.6) -> tuple[str, float, int]:
    """Search each price, then add it to the project's cost board, one at a time. Returns (board name, total, found)."""
    from silva.commands import cost_board_store as boards
    from silva.commands.board_prices import market_price, start_tracking

    name = data.get("name") or "Project"
    board = boards.load_board(name)
    board["name"] = name
    boards.save_board(board)
    boards.set_active(name)
    try:
        from silva.commands.cost_board_handler import launch_window

        launch_window(name)
    except Exception as exc:
        log_info(f"Cost board window not opened: {exc}")
    found = 0
    for row in items:
        query = row["name"]
        try:
            price = market_price(query)
        except Exception:
            price = None
        board = boards.load_board(name)
        label_text = f"{row['role']}: {query}" if row.get("role") and row["role"] != "Part" else query
        item = boards.add_item(board, label_text, float(price or 0.0),
                               details=("price from a web search, check before buying" if price else "price not found yet; still checking"))
        if row.get("qty", 1) > 1:
            try:
                boards.set_qty(item, int(row["qty"]))
            except Exception:
                pass
        try:
            start_tracking(item, query)  # the board keeps prices up to date
        except Exception:
            pass
        boards.save_board(board)
        found += 1 if price else 0
        if on_item:
            on_item(label_text, price)
        time.sleep(pause)  # one by one, so you see each one land
    board = boards.load_board(name)
    return name, boards.total(board), found
