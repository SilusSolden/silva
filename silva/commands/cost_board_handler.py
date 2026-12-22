"""Voice and typed commands for the cost board (see silva/gui/cost_board.py).

The board window runs as its own small program, so it can't freeze Silva. Silva changes
the board by saving its file; the window notices within about half a second and slides
the ring to the new numbers.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

from silva.commands import cost_board_store as store
from silva.logger import log_info

FEATURE = "cost_board"


def _who() -> tuple[str, bool, dict]:
    """(user id, is owner, user) for the person using Silva right now."""
    try:
        from silva.users.manager import get_active_user, is_owner

        user = get_active_user() or {}
        return str(user.get("id") or ""), bool(is_owner(user)), user
    except Exception:
        return "", True, {}


def allowed(user: dict, owner: bool) -> bool:
    """On for everyone by default; the owner can turn it off for a profile."""
    if owner:
        return True
    overrides = user.get("feature_overrides") or {}
    return overrides.get(FEATURE, True) is not False


def _list_in_panel() -> None:
    """Make sure Cost boards shows up in the profile feature switches (once)."""
    try:
        from silva.config import load_config, save_config

        config = load_config()
        items = config.get("universal_features")
        if isinstance(items, list) and FEATURE not in items:
            config["universal_features"] = items + [FEATURE]
            save_config(config)
    except Exception:
        pass


MAX_WINDOWS = 6  # each graph window is its own small program (~28 MB); this keeps the total light
_PROCS: list = []


def board_open() -> bool:
    """Is any graph window open for the person using Silva?"""
    try:
        return bool(store.open_windows())
    except Exception:
        return False


def launch_window(name: str | None = None, *, sheet: bool = False) -> bool:
    """Show a board in its own window. A board that's already on screen comes to the front;
    other boards' windows stay open (put them on any screen: each remembers its spot)."""
    user_id, owner, _user = _who()
    target = name or store.active_name()
    windows = store.open_windows()
    if any(n.lower() == target.lower() for n in windows):
        store.send_window_command(target, "sheet" if sheet else "front")
        return True
    if len(windows) >= MAX_WINDOWS:
        return False
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    root = Path(__file__).resolve().parents[2]
    try:
        _PROCS[:] = [p for p in _PROCS if p.poll() is None]
        _PROCS.append(subprocess.Popen(
            [exe, "-m", "silva.gui.cost_board", "--board", target] + ([] if owner else ["--user", user_id])
            + (["--sheet"] if sheet else []),
            cwd=str(root),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ))
        # count it as open right away (the window registers itself once it's up)
        store.register_window(f"starting-{int(time.time() * 1000)}", target)
        return True
    except OSError as exc:
        log_info(f"Graph window did not open: {exc}")
        return False


def _close_window(name: str | None = None) -> None:
    store.send_window_command(name or store.active_name(), "close")


_EDIT_START = ("edit", "change", "rename", "fix", "update", "correct", "switch", "make", "set", "call", "name",
               "it ", "that ", "this ", "can you", "could you", "please")


def _read_picture_by_voice(assistant) -> None:
    """ "add the screenshot to the graph": the picture on the clipboard (Win+Shift+S),
    or the newest screenshot from the last 15 minutes. Read in the background."""
    import threading

    from silva.commands import board_pictures

    path = board_pictures.clipboard_picture() or board_pictures.latest_screenshot()
    if not path:
        assistant.say("I don't see a new screenshot. Take one with Windows Shift S, then ask me again, "
                      "or drop the picture on the graph.", interruptible=True)
        return
    assistant.say("Reading the picture.", interruptible=True)
    name = store.active_name()

    def work() -> None:
        try:
            board = store.load_board(name)
            item, message = board_pictures.add_picture_to_board(board, path)
            if item is not None:
                store.save_board(board)
                store.set_active(board["name"])
                launch_window(board["name"])
            assistant.say(message, interruptible=True)
        except Exception as exc:
            log_info(f"Reading a picture for the graph failed: {exc}")
            assistant.say("I couldn't read that picture.", interruptible=True)

    threading.Thread(target=work, name="silva-board-picture-voice", daemon=True).start()


def _board_label(board: dict) -> str:
    name = str(board.get("name") or "board")
    return f"the {name}" if name.lower().endswith(("board", "chart", "graph", "sheet")) else f"the {name} board"


def _edited_recently(text: str, seconds: float = 300.0) -> bool:
    """Was a board item added or changed in the last few minutes? Only checked for edit-like
    sentences, so normal chat never reads the board file."""
    if not str(text or "").strip().lower().startswith(_EDIT_START):
        return False
    try:
        board = store.load_board(store.active_name())
        return bool(board.get("items")) and time.time() - float(board.get("updated") or 0) < seconds
    except Exception:
        return False


def handle_cost_board_speech(assistant, text: str) -> bool:
    """Works the same typed in the console or spoken, for every profile (each with their own boards)."""
    try:
        from silva.commands.board_prices import start_watch

        start_watch()  # quiet market-price checker (does nothing until an item is tracked)
    except Exception:
        pass
    user_id, owner, user = _who()
    store.use_user(user_id, owner=owner)
    is_open = board_open()
    cmd = store.parse_board_command(text, board_open=is_open or _edited_recently(text))
    if not cmd:
        return False
    if cmd.get("pointing") and not _edited_recently(text, 300.0 if is_open else 60.0):
        return False  # "change that to blue" long after the board was touched is about something else
    if not allowed(user, owner):
        assistant.say("Cost boards are turned off for your profile. Ask the owner to turn them on.", interruptible=True)
        return True
    _list_in_panel()
    action = cmd["action"]
    say = lambda line: assistant.say(line, interruptible=True)  # noqa: E731

    if action == "sheet":
        # A board you fill in by typing: the window opens with the typing box ready.
        wanted, unit_in_name = store.split_unit_from_name(cmd["name"])
        existing = {n.lower(): n for n in store.list_boards()}
        if wanted.lower() in existing:
            board = store.load_board(existing[wanted.lower()])
        else:
            board = store.new_board(wanted)
            board["label"] = "Total"
            if cmd.get("show") == "percent":
                board["unit"] = "%"
        if cmd.get("show"):
            board["show"] = cmd["show"]
        if unit_in_name:
            from silva.commands.board_units import switch_board_unit

            switch_board_unit(board, unit_in_name)
        store.save_board(board)
        store.set_active(board["name"])
        if not launch_window(board["name"], sheet=True):
            say(f"You already have {MAX_WINDOWS} graphs open. Close one and I'll open {board['name']}.")
            return True
        say(f"Your {board['name']} is open. Type a name and an amount in the boxes at the bottom and press Enter. "
            "The graph fills in as you go.")
        return True

    if action == "view":
        board = store.load_board(store.active_name())
        board["show"] = cmd["show"]
        store.save_board(board)
        launch_window()
        say("Showing percentages now." if cmd["show"] == "percent" else "Showing the amounts now.")
        return True

    if action in {"open", "new"}:
        wanted, unit_in_name = store.split_unit_from_name((cmd.get("name") or "").strip())
        existing = {n.lower(): n for n in store.list_boards()}
        if not wanted and re.search(r"\b(?:cost|price|budget) (?:board|graph|chart)\b", str(text).lower()) and "cost board" in existing:
            wanted = "Cost board"  # with several graphs, "the cost board" is that one, not just the last used
        if wanted and wanted.lower() in existing:
            board = store.load_board(existing[wanted.lower()])
            fresh = False
        elif wanted or action == "new":
            board = store.new_board(wanted or "New board")
            store.save_board(board)
            fresh = True
        else:
            board = store.load_board(store.active_name())
            store.save_board(board)
            fresh = not board.get("items")
        if cmd.get("show") and board.get("show") != cmd["show"]:
            board["show"] = cmd["show"]
            if fresh:
                board["label"] = "Total"
                board["unit"] = "%" if cmd["show"] == "percent" else board.get("unit", "$")
            store.save_board(board)
        if unit_in_name:  # "make a new graph for water in fluid ounces"
            from silva.commands.board_units import switch_board_unit

            switch_board_unit(board, unit_in_name)
            store.save_board(board)
        store.set_active(board["name"])
        if not launch_window():
            say(f"You already have {MAX_WINDOWS} graphs open. Close one and I'll open {board['name']}.")
            return True
        if fresh and unit_in_name:
            say(f"I made a {board['name']} graph measured in {board['unit']}. Add things by voice or type them in the sheet.")
            return True
        if fresh and cmd.get("show") == "percent":
            say(f"Here's a new percentage graph. Add things by voice, like add rent 40, or type them in the sheet. "
                "Each one shows its share of the whole.")
        elif fresh and action == "new":
            say(f"I made a new board called {board['name']}. Add items by voice, or type them in the sheet.")
        else:
            items = len(board.get("items", []))
            label = board["name"] if board["name"].lower().endswith(("board", "chart", "sheet")) else f"{board['name']} board"
            say(
                f"Here's your {label}"
                + (f": {items} item{'s' if items != 1 else ''}, {store.money(store.total(board), board.get('unit', '$'))} total." if items
                   else ". It's empty: say add, a name and a price, or type it in the sheet.")
            )
        return True

    if action == "list":
        names = store.list_boards()
        say("Your boards: " + ", ".join(names) + "." if names else "You don't have any saved boards yet. Say open the cost board to start one.")
        return True

    if action == "close_all":
        store.send_window_command("*", "close")
        say("Closed all the graphs. Everything's saved.")
        return True

    if action == "close":
        target = cmd.get("name") or ""
        if target:
            names = {n.lower(): n for n in store.open_windows()}
            match = names.get(target.lower()) or next((n for k, n in names.items() if target.lower() in k), None)
            if not match:
                say(f"I don't see a {target} graph open.")
                return True
            target = match
        _close_window(target or None)
        say(f"Closed {target or 'the graph'}. It's saved.")
        return True

    if action == "qty":
        board = store.load_board(store.active_name())
        unit = board.get("unit", "$")
        item = store.last_item(board) if store.is_that(cmd["item"]) else store.find_item(board, cmd["item"])
        if item is None:
            say(f"I don't see {cmd['item']} on {_board_label(board)}.")
            return True
        before = store.item_qty(item)
        wanted = cmd["count"] if "count" in cmd else before + cmd["change"]
        now = store.set_qty(item, wanted)
        board["last"] = item["name"]
        store.save_board(board)
        launch_window(board["name"])
        if wanted < 1:
            say(f"{item['name']} is down to 1, the lowest it goes. Say remove {item['name']} to take it off.")
        else:
            say(f"{item['name']}: {now} at {store.money(store.item_each(item), unit)} each, {store.money(item['value'], unit)}. "
                f"The total is {store.money(store.total(board), unit)}.")
        return True

    if action == "picture":
        _read_picture_by_voice(assistant)
        return True

    if action in {"track", "untrack", "check_prices", "list_tracked"}:
        from silva.commands import board_prices

        board = store.load_board(store.active_name())
        unit = board.get("unit", "$")
        if action == "check_prices":
            board_prices.check_now()
            say("Checking the tracked prices quietly. The graphs will slide when I find new ones.")
            return True
        if action == "list_tracked":
            tracked = [i["name"] for i in board.get("items", []) if i.get("live")]
            say(("On " + board["name"] + " I'm tracking: " + ", ".join(tracked) + ".") if tracked
                else f"I'm not tracking any prices on {board['name']}. Say track the price of, and an item.")
            return True
        item = store.last_item(board) if store.is_that(cmd["item"]) else store.find_item(board, cmd["item"])
        if item is None:
            say(f"I don't see {cmd['item']} on {_board_label(board)}. Add it first, then I can track its price.")
            return True
        if action == "untrack":
            board_prices.stop_tracking(item)
            store.save_board(board)
            say(f"Stopped tracking {item['name']}. It keeps its current amount.")
            return True
        if unit not in {"$", "€", "£", "¥"}:
            say(f"{board['name']} is measured in {unit}, so there's no market price to follow.")
            return True
        board_prices.start_tracking(item, cmd.get("query") or "")
        store.save_board(board)
        board_prices.check_now()
        search = item["live"]["query"]
        say(f"I'll keep {item['name']} at market price, searching for {search}. "
            f"I check quietly every few hours and the graph moves when the price does.")
        return True

    if action == "unit":
        from silva.commands.board_units import switch_board_unit

        board = store.load_board(store.active_name())
        if cmd["unit"] == "%":
            board["show"] = "percent"
            store.save_board(board)
            launch_window(board["name"])
            say("Showing percentages now.")
            return True
        how = switch_board_unit(board, cmd["unit"])
        board["show"] = "amount"
        store.save_board(board)
        launch_window(board["name"])
        if how == "converted":
            say(f"Converted {board['name']} to {board['unit']}. The total is {store.money(store.total(board), board['unit'])}.")
        elif how == "same":
            say(f"{board['name']} is already in {board['unit']}.")
        else:
            say(f"{board['name']} is measured in {board['unit']} now.")
        return True

    board = store.load_board(store.active_name())
    unit = board.get("unit", "$")

    if action == "total":
        items = board.get("items", [])
        say(f"The {board['name']} total is {store.money(store.total(board), unit)}, across {len(items)} item{'s' if len(items) != 1 else ''}.")
        return True

    if action == "rename":
        old_path = store.board_path(board["name"])
        board["name"] = cmd["name"]
        store.save_board(board)
        store.set_active(board["name"])
        if old_path != store.board_path(board["name"]):
            try:
                old_path.unlink()
            except OSError:
                pass
        say(f"Renamed it to {board['name']}.")
        return True

    if action == "transparent":
        board["transparent"] = bool(cmd["on"])
        store.save_board(board)
        launch_window()
        say("The board is see-through now." if cmd["on"] else "The board has its solid background back.")
        return True

    if action == "add":
        value, details = cmd["value"], cmd.get("details", "")
        said_unit = store._exact_unit(details) if details else None
        if said_unit:
            from silva.commands.board_units import convert, kind, switch_board_unit

            if not board.get("items") and kind(said_unit) != kind(unit):
                switch_board_unit(board, said_unit)  # first item on a new graph sets what it measures
                unit = board["unit"]
                details = ""
            else:
                moved = convert(value, said_unit, unit)
                if moved is not None:  # "add milk 2 gallons" on a fluid-ounce graph -> 256 fl oz
                    value, details = round(moved, 2), ""
        item = store.add_item(board, cmd["item"], value, details)
        store.save_board(board)
        store.set_active(board["name"])
        launch_window()
        say(f"Added {item['name']}, {store.money(item['value'], unit)}. The total is now {store.money(store.total(board), unit)}.")
        return True

    if action == "rename_item":
        item = store.last_item(board) if store.is_that(cmd["item"]) else store.find_item(board, cmd["item"])
        if item is None:
            if cmd.get("pointing") or any(w in str(text).lower() for w in ("board", "chart", "graph", "sheet")):
                say(f"I don't see {cmd['item']} on {_board_label(board)}." if not cmd.get("pointing")
                    else "There's nothing on the board to change yet.")
                return True
            return False  # "change the lights to blue" isn't about the board
        old = store.rename_item(board, item, cmd["name"])
        store.save_board(board)
        launch_window()
        say(f"Done, {old} is now called {item['name']}." if old != item["name"] else f"It's already called {old}.")
        return True

    if action in {"set", "remove"}:
        item = store.last_item(board) if store.is_that(cmd["item"]) else store.find_item(board, cmd["item"])
        if item is None:
            if not cmd.get("pointing") and not any(w in str(text).lower() for w in ("board", "chart", "graph", "sheet")):
                return False  # "set brightness to 50": probably meant something else
            say(f"I don't see {cmd['item']} on {_board_label(board)}.")
            return True
        if action == "remove":
            store.remove_item(board, item["name"])
            store.save_board(board)
            say(f"Removed {item['name']}. The total is now {store.money(store.total(board), unit)}.")
        else:
            board["last"] = item["name"]
            if store.item_qty(item) > 1:  # with several, a price means the price of one
                store.set_each(item, float(cmd["value"]))
                store.save_board(board)
                say(f"{item['name']} is now {store.money(store.item_each(item), unit)} each, "
                    f"{store.item_qty(item)} of them is {store.money(item['value'], unit)}. The total is {store.money(store.total(board), unit)}.")
                return True
            item["value"] = float(cmd["value"])
            item["each"] = float(cmd["value"])
            store.save_board(board)
            say(f"{item['name']} is now {store.money(item['value'], unit)}. The total is {store.money(store.total(board), unit)}.")
        return True
    return False
