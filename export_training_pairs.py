"""Turn Silva logs into preference pairs for DPO or other fine-tuning.

Each JSONL row is {"prompt", "chosen", "rejected"}.
A logged generic or off-topic reply is rejected. Chosen is a later non-generic
reply on the same subject when the log has one. Rows without a real chosen
reply are counted and skipped so the file does not invent answers.

Example:
    python export_training_pairs.py --output training_pairs.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

_LOG_LINE = re.compile(
    r"^\[(?P<ts>[^\]]+)\] (?P<kind>INPUT|RESPONSE): (?P<body>.*)$"
)
_SOURCE = re.compile(r"^\([^)]*\)\s*")
_GENERIC = (
    "which piece sounds off",
    "thanks for asking",
    "i am still here",
    "i'm still here",
    "anything interesting happen",
    "what is on your mind",
    "while you are around",
    "i hear you",
    "talking it out",
    "more than people admit",
    "as an ai",
    "we do not have to fill every second",
    "i can pick this back up",
    "say more when you want",
)
_STOP = frozenset(
    {
        "a", "an", "the", "i", "you", "your", "me", "my", "to", "of", "and",
        "is", "are", "was", "it", "that", "this", "what", "why", "how", "do",
        "did", "can", "should", "just", "for", "with", "about",
    }
)


def _words(text: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9']+", str(text or "").lower())
        if word not in _STOP and len(word) > 2
    }


def is_generic_reply(text: str, prompt: str = "") -> bool:
    lowered = " ".join(str(text or "").lower().split())
    if not lowered:
        return True
    if any(phrase in lowered for phrase in _GENERIC):
        return True
    prompt_words = _words(prompt)
    if len(prompt_words) >= 2 and not (prompt_words & _words(lowered)):
        return True
    return False


def _user_text(body: str) -> str:
    return _SOURCE.sub("", str(body or "")).strip()


def read_turns(path: Path) -> list[tuple[str, str]]:
    """Ordered (user, assistant) speech. Wake lines and info rows are skipped."""
    turns: list[tuple[str, str]] = []
    pending = ""
    if not path.is_file():
        return turns
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _LOG_LINE.match(raw.strip())
        if not match:
            continue
        kind = match.group("kind")
        body = match.group("body").strip()
        if kind == "INPUT":
            text = _user_text(body)
            if not text or text.lower() in {"wake up", "update", "go to sleep"}:
                pending = ""
                continue
            pending = text
            continue
        if kind == "RESPONSE" and pending:
            turns.append((pending, body))
            pending = ""
    return turns


def build_pairs(turns: list[tuple[str, str]]) -> tuple[list[dict[str, str]], int]:
    """Return complete pairs and the count of generic replies that had no chosen line."""
    pairs: list[dict[str, str]] = []
    skipped = 0
    for index, (prompt, reply) in enumerate(turns):
        if not is_generic_reply(reply, prompt):
            continue
        chosen = ""
        prompt_words = _words(prompt)
        for later_prompt, later_reply in turns[index + 1 : index + 8]:
            if is_generic_reply(later_reply, later_prompt):
                continue
            later_words = _words(later_prompt) | _words(later_reply)
            if prompt_words and later_words and (prompt_words & later_words):
                chosen = later_reply.strip()
                break
        if not chosen:
            skipped += 1
            continue
        pairs.append(
            {
                "prompt": prompt,
                "chosen": chosen,
                "rejected": reply.strip(),
            }
        )
    return pairs, skipped


def export_pairs(log_path: Path, output_path: Path) -> tuple[int, int]:
    pairs, skipped = build_pairs(read_turns(log_path))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for row in pairs:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(pairs), skipped


def main() -> None:
    home_log = Path.home() / ".silva" / "logs" / "silva.log"
    parser = argparse.ArgumentParser(description="Export Silva log turns as DPO JSONL pairs.")
    parser.add_argument("--log", type=Path, default=home_log, help="Path to silva.log")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("training_pairs.jsonl"),
        help="JSONL file to write",
    )
    args = parser.parse_args()
    written, skipped = export_pairs(args.log, args.output)
    print(f"Wrote {written} pairs to {args.output}. Skipped {skipped} generic replies with no better logged answer.")


if __name__ == "__main__":
    main()
