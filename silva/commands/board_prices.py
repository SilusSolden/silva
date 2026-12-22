"""Live market prices for board items you choose to track.

Say "track the price of concrete" (or "keep concrete at market price"). From then on Silva
quietly looks the price up on the web every few hours and moves the item on the graph by the
same amount the market moved. If concrete was $378 when you started tracking and the price
she finds goes up 5%, the item becomes $396.90. The graph slides to the new number (the
usual pulse along its line); nothing is said out loud.

Safety, so one odd search result can't wreck your numbers:
  - it needs at least 2 prices in the results and uses the middle one (the median)
  - a single check can move a price by at most 30% (bigger jumps are logged and skipped)
  - only boards measured in money ($ € £ ¥)
Light on the PC: one small web search at a time, at most one every 20 seconds, only for
tracked items, and only when the last check is older than "board_price_check_hours" (default 6).
"""

from __future__ import annotations

import json
import re
import statistics
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

_THREAD: dict = {"t": None}
_NOW = threading.Event()
_MONEY = {"$", "€", "£", "¥"}
_PRICE = re.compile(r"(?:[$€£¥]\s?)(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)")


def _hours() -> float:
    try:
        return max(1.0, float(load_config().get("board_price_check_hours", 6)))
    except (TypeError, ValueError):
        return 6.0


def find_prices(lines: list[str]) -> list[float]:
    found: list[float] = []
    for line in lines:
        for match in _PRICE.finditer(line):
            try:
                value = float(match.group(1).replace(",", ""))
            except ValueError:
                continue
            if value > 0:
                found.append(value)
    return found


def market_price(query: str, near: float | None = None) -> float | None:
    """The middle price found for this search, or None if the results don't agree enough."""
    try:
        from silva.conversation.live_facts import _from_ddgs

        lines = _from_ddgs(f"{query} price", 8)
    except Exception:
        return None
    prices = find_prices(lines)
    if near:
        prices = [p for p in prices if near / 3 <= p <= near * 3]  # drop shipping fees, bulk pallets...
    if len(prices) < 2:
        return None
    return float(statistics.median(prices))


def _count(item: dict) -> int:
    try:
        return max(1, int(item.get("qty") or 1))
    except (TypeError, ValueError):
        return 1


def _each(item: dict) -> float:
    if item.get("each") is not None:
        try:
            return float(item["each"])
        except (TypeError, ValueError):
            pass
    return float(item.get("value") or 0) / _count(item)


def start_tracking(item: dict, query: str = "") -> None:
    item["live"] = {"query": (query or item.get("name") or "").strip(), "base_price": None, "qty": None,
                    "checked": 0.0, "history": []}


def stop_tracking(item: dict) -> bool:
    return item.pop("live", None) is not None


def check_item(item: dict) -> str:
    """Look one item up and adjust it. Returns what happened (for the log)."""
    live = item.get("live") or {}
    query = live.get("query") or item.get("name") or ""
    live["checked"] = time.time()
    item["live"] = live
    price = market_price(query, near=live.get("last_price"))
    if price is None:
        return f"no clear price found for {query}"
    if not live.get("base_price"):
        # first check: remember how many of these the item's amount stands for
        live["base_price"] = price
        live["last_price"] = price
        live["qty"] = _each(item) / price if price else None  # how many market units one of yours is
        live["history"] = [[round(time.time()), price]]
        return f"started tracking {query} at {price:.2f}"
    last = float(live.get("last_price") or price)
    if last and abs(price - last) / last > 0.30:
        return f"skipped {query}: {last:.2f} -> {price:.2f} is too big a jump for one check"
    live["last_price"] = price
    live.setdefault("history", []).append([round(time.time()), price])
    live["history"] = live["history"][-20:]
    qty = live.get("qty")
    if qty and abs(_each(item) - qty * last) > max(0.01, 0.01 * qty * last):
        qty = _each(item) / last  # you changed the price yourself: follow from there
        live["qty"] = qty
    if not qty:
        return f"{query} is {price:.2f} (no amount to scale)"
    count = _count(item)
    new_each = round(qty * price, 4)
    new_value = round(new_each * count, 2)
    old_value = float(item.get("value") or 0)
    if old_value and abs(new_value - old_value) / old_value < 0.005:
        return f"{query} unchanged ({price:.2f})"
    item["each"] = new_each
    item["value"] = new_value
    return f"{item.get('name')} {old_value:.2f} -> {new_value:.2f} (market {last:.2f} -> {price:.2f})"


def _board_files() -> list[Path]:
    root = CONFIG_DIR / "boards"
    if not root.is_dir():
        return []
    return [p for p in root.rglob("*.json") if not p.name.startswith("_") and "_windows" not in p.parts]


def _due(item: dict, *, force: bool) -> bool:
    live = item.get("live")
    if not isinstance(live, dict):
        return False
    return force or time.time() - float(live.get("checked") or 0) >= _hours() * 3600


def run_once(*, force: bool = False, pause: float = 20.0) -> int:
    """Check every tracked item that's due. Returns how many were checked."""
    checked = 0
    for path in _board_files():
        try:
            board = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(board.get("unit") or "$") not in _MONEY:
            continue
        for item in board.get("items", []):
            if not _due(item, force=force):
                continue
            result = check_item(item)
            checked += 1
            log_info(f"Board price check: {result}")
            try:  # save right away so the open graph slides to it
                fresh = json.loads(path.read_text(encoding="utf-8"))
                for other in fresh.get("items", []):
                    if other.get("name") == item.get("name"):
                        other["value"] = item["value"]
                        other["live"] = item["live"]
                        if "each" in item:
                            other["each"] = item["each"]
                fresh["updated"] = time.time()
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(fresh, indent=2), encoding="utf-8")
                tmp.replace(path)
            except (OSError, ValueError):
                pass
            time.sleep(pause)  # one search at a time, spread out
    return checked


def _loop() -> None:
    time.sleep(90)  # let Silva finish starting first
    while True:
        force = _NOW.is_set()
        _NOW.clear()
        try:
            run_once(force=force)
        except Exception as exc:
            log_info(f"Board price check stopped for now: {exc}")
        _NOW.wait(600)  # look again in 10 minutes (only items that are due get searched)


def start_watch() -> None:
    """Start the quiet background checker (once). Does nothing until an item is tracked."""
    if not bool(load_config().get("board_live_prices", True)):
        return
    thread = _THREAD.get("t")
    if thread is not None and thread.is_alive():
        return
    thread = threading.Thread(target=_loop, name="silva-board-prices", daemon=True)
    _THREAD["t"] = thread
    thread.start()


def check_now() -> None:
    start_watch()
    _NOW.set()
