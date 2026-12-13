"""Hex panels for the system-panel field.

Main sections break into their own features. A feature can break down again.
A leaf is one feature, opened by itself.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def display_name(title: str) -> str:
    name = str(title or "").strip()
    if ". " in name[:5]:
        name = name.split(". ", 1)[1]
    return name


@dataclass(frozen=True)
class HexFeature:
    id: str
    title: str
    lines: tuple[str, ...]
    action: str = ""
    children: tuple[HexFeature, ...] = ()
    tab_title: str = ""


def _leaf(feature_id: str, title: str, line: str, action: str) -> HexFeature:
    return HexFeature(feature_id, title, (line,), action=action)


FEATURE_CHILDREN: dict[str, tuple[HexFeature, ...]] = {
    "TEST": (
        HexFeature(
            "test-run",
            "Run tests",
            ("Choose which test pass to run",),
            children=(
                _leaf("test-all", "All tests", "Run the full Silva suite", "tests:all"),
                _leaf("test-before", "Before update", "Run tests before a publish", "tests:before"),
                _leaf("test-after", "After update", "Run tests after a publish", "tests:after"),
            ),
        ),
        _leaf("test-log", "Test log", "Read the latest test output", "tests:log"),
    ),
    "TRAIN": (
        _leaf("train-say", "Phrases to hear", "Phrases Silva should recognize", "train:say"),
        _leaf("train-ignore", "Phrases to ignore", "Phrases Silva should skip", "train:ignore"),
    ),
    "LIVE UPDATE": (
        _leaf("update-features", "Enabled features", "Features applied on a live update", "update:features"),
        _leaf("update-scan", "Scan changes", "Look for manual edits before publishing", "update:scan"),
        _leaf("update-publish", "Publish", "Push the scanned update to Silva", "update:publish"),
    ),
    "REQUESTS": (
        _leaf("requests-pending", "Pending requests", "Approve or block one request", "requests:pending"),
    ),
    "UPDATE QUEUE": (
        HexFeature(
            "queue-stage",
            "Stage an update",
            ("Prepare one update for review",),
            children=(
                _leaf("queue-features", "Features", "List the features in this update", "queue:features"),
                _leaf("queue-notes", "Changelog", "Write why this update exists", "queue:notes"),
                _leaf("queue-code", "Snippet check", "Check code without running it", "queue:code"),
            ),
        ),
        _leaf("queue-pending", "Waiting review", "Updates waiting for the owner", "queue:pending"),
    ),
    "CODE LAB": (
        _leaf("code-check", "Check code", "Static check only. Nothing runs.", "code:check"),
    ),
    "VOICE ACCESS": (
        _leaf("voice-basic", "Everyday voice", "What works after enrollment", "voice:basic"),
        _leaf("voice-request", "Request control", "Ask for one system control", "voice:request"),
        _leaf("voice-pending", "Pending requests", "Approve or deny one request", "voice:pending"),
    ),
    "ADMIN ACCESS": (
        HexFeature(
            "admin-panel",
            "Panel access",
            ("Who can open the system panel",),
            children=(
                _leaf("cap-panel", "Open panel", "Allow or block the system panel", "capability:open_control_panel"),
            ),
        ),
        HexFeature(
            "admin-updates",
            "Update access",
            ("Who can stage or publish",),
            children=(
                _leaf("cap-stage", "Stage updates", "Allow staging an update", "capability:stage_updates"),
                _leaf("cap-publish", "Publish updates", "Allow publishing an update", "capability:publish_updates"),
                _leaf(
                    "cap-emergency",
                    "Emergency push",
                    "Allow an emergency publish",
                    "capability:emergency_publish_updates",
                ),
            ),
        ),
        HexFeature(
            "admin-security",
            "Security access",
            ("Security panel and logs",),
            children=(
                _leaf("cap-security", "Security panel", "Allow the security panel", "capability:open_security_panel"),
                _leaf("cap-logs", "View logs", "Allow reading logs", "capability:view_logs"),
            ),
        ),
    ),
    "FUTURE TASKS": (
        _leaf("tasks-add", "Add a task", "Save work for a later update", "tasks:add"),
        _leaf("tasks-list", "Open tasks", "Review tasks that are still open", "tasks:list"),
    ),
    "TEAM UPDATES": (
        _leaf("team-submit", "Submit an update", "Send an update for review", "team:submit"),
        _leaf("team-review", "Review updates", "Approve or reject one update", "team:review"),
    ),
    "CROSSCHAT & DECK": (
        _leaf("crosschat-instruction", "CrossChat instruction", "Save a custom instruction", "crosschat:instruction"),
        _leaf("deck-bindings", "Deck bindings", "See Stream Deck slots", "deck:bindings"),
    ),
    "DEV BRANCH & VOTES": (
        _leaf("dev-votes", "Feature votes", "See what is up for a vote", "dev:votes"),
    ),
}


def children_for(title: str) -> tuple[HexFeature, ...]:
    found = FEATURE_CHILDREN.get(display_name(title).upper())
    if found:
        return found
    name = display_name(title) or "Section"
    from silva.gui.hex_hud_preview import readout_lines

    return (
        HexFeature(
            f"{name}-notes",
            "Notes",
            readout_lines(title),
            action="about",
        ),
    )


def root_features(sections: list[tuple[str, str]]) -> tuple[HexFeature, ...]:
    items: list[HexFeature] = []
    for tab, title in sections:
        name = display_name(title) or "Section"
        from silva.gui.hex_hud_preview import readout_lines

        items.append(
            HexFeature(
                id=str(tab),
                title=name,
                lines=readout_lines(title),
                children=children_for(title),
                tab_title=title,
            )
        )
    return tuple(items)


def layout_hex_rows(
    count: int,
    width: int,
    height: int,
    *,
    top: int,
    bottom: int,
    side: int = 28,
    max_across: int = 6,
) -> list[tuple[float, float, float]]:
    """Place hexes left to right, then on the next row.

    Returns canvas points (center_x, center_y, radius).
    """
    if count <= 0 or width < 80 or height < 80:
        return []
    available_w = max(40, width - side * 2)
    available_h = max(40, height - top - bottom)
    per_row = min(max_across, count)
    while per_row > 1:
        rows = math.ceil(count / per_row)
        radius = min(available_w / per_row / 2.35, available_h / rows / 2.9, 52)
        if radius >= 30:
            break
        per_row -= 1
    rows = math.ceil(count / per_row)
    radius = min(available_w / per_row / 2.35, available_h / rows / 2.9, 52)
    radius = max(24.0, radius)
    cell_w = available_w / per_row
    cell_h = available_h / rows
    slots: list[tuple[float, float, float]] = []
    for index in range(count):
        row, column = divmod(index, per_row)
        center_x = side + (column + 0.5) * cell_w
        center_y = top + (row + 0.5) * cell_h
        slots.append((center_x, center_y, radius))
    return slots
