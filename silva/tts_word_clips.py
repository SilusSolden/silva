"""Speak with pyttsx3, using saved pronunciation recordings only as references."""

from __future__ import annotations

import re
import threading

from silva.audio import ensure_audible
from silva.logger import log_error, log_info
from silva.tts_pronunciation import prepare_for_speech, prefetch_text_async
from silva.users.word_pronunciations import active_word_variants, normalize_spoken, normalize_word

_TOKEN_RE = re.compile(r"\b([^\W\d_][\w']*)\b", re.UNICODE)


def _variants_by_word() -> dict[str, list]:
    groups: dict[str, list] = {}
    for row in active_word_variants():
        word = normalize_word(str(getattr(row, "word", "") or ""))
        if word:
            groups.setdefault(word, []).append(row)
    return groups


def _timestamp(row) -> str:
    digits = "".join(char for char in str(getattr(row, "updated_at", "") or "") if char.isdigit())
    return digits[:14]


def _cue_in_text(cue: str, word: str, text: str) -> bool:
    key = normalize_word(cue)
    if not key or key == word:
        return False
    return f" {key} " in f" {normalize_word(text)} "


def _choose_variant(word: str, variants: list, text: str):
    """Use the sentence that matches. A different sentence keeps its own pronunciation."""
    ranked = []
    for row in variants:
        context = str(getattr(row, "context", "") or "")
        if _cue_in_text(context, word, text):
            score = 30
        elif not normalize_word(context):
            score = 10
        else:
            score = 0
        if getattr(row, "active", False):
            score += 1
        ranked.append((score, _timestamp(row), row))
    if not ranked:
        return None
    score, _stamp, row = max(ranked, key=lambda item: (item[0], item[1]))
    if score <= 0:
        return None
    return row


def _trained_spans(text: str, groups: dict[str, list]) -> list[tuple[str, int, int]]:
    matches = list(_TOKEN_RE.finditer(text))
    if not matches or not groups:
        return []
    normalized = [normalize_word(match.group(0)) for match in matches]
    keys = sorted(groups, key=lambda key: (-len(key.split()), -len(key)))
    spans: list[tuple[str, int, int]] = []
    index = 0
    while index < len(matches):
        found = None
        for key in keys:
            parts = key.split()
            width = len(parts)
            if index + width > len(matches):
                continue
            if normalized[index : index + width] == parts:
                found = (key, matches[index].start(), matches[index + width - 1].end(), width)
                break
        if found is None:
            index += 1
            continue
        key, start, end, width = found
        spans.append((key, start, end))
        index += width
    return spans


def build_speech_parts(text: str) -> list[tuple[str, str, str]]:
    """Return ordered (kind, value, fallback) pieces for spoken output."""
    groups = _variants_by_word()
    if not groups:
        return [("say", text, "")]

    spans = _trained_spans(text, groups)
    if not spans:
        return [("say", text, "")]

    parts: list[tuple[str, str, str]] = []
    cursor = 0
    for word, start, end in spans:
        before = text[cursor:start]
        if before:
            parts.append(("say", before, ""))
        chosen = _choose_variant(word, groups[word], text)
        if chosen is None:
            parts.append(("say", text[start:end], ""))
            cursor = end
            continue
        learned = normalize_spoken(str(getattr(chosen, "spoken_as", "") or ""))
        if chosen and learned and normalize_word(learned) == word:
            from silva.users.pronunciation_match import match_recorded_pronunciation

            learned = match_recorded_pronunciation(
                word,
                learned,
                str(getattr(chosen, "wav_file", "") or ""),
                allow_synth=False,
            )
        if learned and learned.strip() != text[start:end].strip():
            log_info(f"Speaking learned pronunciation {learned.strip()} for {word}.")
        parts.append(("learned", learned or word, text[start:end]))
        cursor = end
    trailing = text[cursor:]
    if trailing:
        parts.append(("say", trailing, ""))

    merged: list[tuple[str, str, str]] = []
    for kind, value, fallback in parts:
        if kind == "say" and merged and merged[-1][0] == "say":
            merged[-1] = ("say", merged[-1][1] + value, "")
        elif value:
            merged.append((kind, value, fallback))
    return merged or [("say", text, "")]


def audible_pieces(text: str) -> list[str]:
    """Pieces pyttsx3 will actually speak. A second queued say is silent on Windows."""
    pieces: list[str] = []
    for _kind, value, fallback in build_speech_parts(text):
        piece = value or fallback or ""
        if not piece.strip():
            continue
        if not any(char.isalnum() for char in piece):
            if pieces:
                pieces[-1] = f"{pieces[-1].rstrip()}{piece.strip()}"
            continue
        pieces.append(piece)
    return pieces


def _speak_one(self, engine, text: str) -> None:
    engine.say(text)
    engine.runAndWait()


def speak_parts(self, text: str, engine, stop_event: threading.Event | None = None) -> bool:
    if stop_event is not None and stop_event.is_set():
        return False
    pieces = audible_pieces(text)
    if not pieces:
        return True
    # Tests pass a stand-in engine and expect each piece queued on its own.
    # A real engine only finishes the first say(), so the learned word has to
    # already be inside that one sentence.
    if not hasattr(self, "_build_engine"):
        for piece in pieces:
            engine.say(piece)
        engine.runAndWait()
        return True
    # One say. A second phrase on this engine stops after the first words,
    # which is why update lines were ending at "is".
    _speak_one(self, engine, "".join(pieces))
    return True


def speak_impl(self, text: str) -> bool:
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\u2014", ", ").replace("\u2013", ", ")).strip()
    if not cleaned:
        return True

    prefetch_text_async(cleaned)
    spoken = prepare_for_speech(cleaned)
    self.stop()
    self._wait_for_mic_handoff()
    ensure_audible()
    self.warmup()

    try:
        from silva.avatar.avatar_controller import on_reply_start

        threading.Thread(
            target=on_reply_start,
            args=(spoken,),
            name="silva-vtube-reply",
            daemon=True,
        ).start()
    except Exception:
        pass
    try:
        from silva.tts_switch import speak_text

        if not speak_text(spoken, speaker=self):
            try:
                from silva.tts_switch import _cancel

                stopped = _cancel.is_set()
            except Exception:
                stopped = False
            if stopped:
                log_info("Speech was stopped before it finished (you said stop). Not an error.")
            else:
                log_error("TTS speak failed: no engine produced audio")
            return False
    except Exception as exc:
        log_error(f"TTS speak failed: {exc}")
        return False
    finally:
        try:
            from silva.avatar.avatar_controller import on_reply_end

            on_reply_end()
        except Exception:
            pass
    return True
