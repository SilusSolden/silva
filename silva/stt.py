import re
import threading
import time

import speech_recognition as sr

from silva.config import load_config
from silva.conversation import is_conversational_utterance
from silva.conversation.matching import dedupe_repeated_phrase
from silva.stt_quick_commands import is_complete_command, is_partial_command
from silva.stt_speech_guard import _audio_samples, _frame_rms, detect_receding_audio

_LAST_CONFIDENCE = 1.0
_ACTIVE_STT = None


def last_listen_confidence() -> float:
    return _LAST_CONFIDENCE


def release_active_microphone() -> None:
    """Drop any live SpeechToText capture so Record Voice can open the mic."""
    stt = _ACTIVE_STT
    if stt is None:
        import gc

        for obj in gc.get_objects():
            if type(obj).__name__ == "SpeechToText" and hasattr(obj, "release_microphone"):
                stt = obj
                break
            if type(obj).__name__ == "SpeechToText":
                stt = obj
                break
    if stt is None:
        return
    release = getattr(stt, "release_microphone", None)
    if callable(release):
        release()
        return
    try:
        from silva.media.devices import set_capture_active

        set_capture_active(False)
    except Exception:
        pass
    try:
        stt._mic_primed = False
        stt._mic_ready = False
        stt._microphone = None
    except Exception:
        pass

# If recognition ends on these, Silva listens once more for the rest of the phrase.
INCOMPLETE_PHRASES: tuple[str, ...] = (
    "who",
    "who am",
    "what",
    "what is",
    "whats",
    "look",
        "look up",
        "look up how",
        "tell me",
        "note",
        "note this",
        "note that",
        "add to my",
        "add this to",
        "to do",
        "todo",
    "search",
    "search for",
    "how",
    "how is",
    "hows",
    "enroll",
    "enroll my",
    "set",
    "set my",
    "set voice",
    "save my",
    "record my",
    "register",
    "register my",
    "wake",
    "wake up",
    "show",
    "add user",
    "remove user",
    "go",
    "go to",
    "tell",
    "check",
    "check the",
    "get",
    "get the",
    "open",
    "launch",
    "take me to",
    "silva",
    "my",
    "the",
)

TRAILING_FRAGMENT_WORDS = {
    "who",
    "what",
    "how",
    "my",
    "the",
    "a",
    "up",
    "for",
    "is",
    "am",
    "to",
    "on",
    "in",
    "at",
    "and",
    "or",
    "open",
    "show",
    "go",
    "pro",
    "prof",
    "profile",
    "silva",
    "manage",
    "user",
    "control",
    "admin",
    "launch",
}

# Short words that are complete on their own — never ask user to keep speaking.
SHORT_COMPLETE_WORDS = frozenset(
    {
        "hello",
        "hi",
        "hey",
        "howdy",
        "yo",
        "hiya",
        "heya",
        "sup",
        "thanks",
        "thank",
        "yes",
        "yeah",
        "yep",
        "yup",
        "yea",
        "yah",
        "ya",
        "sure",
        "no",
        "nope",
        "nah",
        "ok",
        "okay",
        "good",
        "fine",
        "great",
        "bye",
        "goodbye",
        "morning",
        "evening",
        "stop",
    }
)
def _dedupe_repeated_phrase(text: str) -> str:
    return dedupe_repeated_phrase(text)


_UNFINISHED_TAILS = (
    "how to",
    "how to make",
    "how do i",
    "how do i make",
    "look up",
    "look up how",
    "look up how to",
    "look up how to make",
    "open the",
    "find how to",
    "search for",
)


def _ends_unfinished(text: str) -> bool:
    """True when the line stopped before the food or the rest of the request."""
    normalized = _normalize(text)
    if not normalized or normalized in SHORT_COMPLETE_WORDS:
        return False
    if normalized in _UNFINISHED_TAILS:
        return True
    return any(normalized.endswith(" " + tail) for tail in _UNFINISHED_TAILS)


def _continues_held(held: str, heard: str) -> bool:
    """True when the next words belong to the cut-off line, not a new request."""
    fresh = heard.strip().lower()
    if fresh.startswith(("look up", "open ", "search ", "find how")):
        return False
    if fresh.startswith(("what time", "what's the time", "whats the time", "what is the time", "weather")):
        return False
    if fresh in {"update", "reload", "sleep", "wake", "close", "stop", "play", "pause"} or fresh.startswith(
        ("update ", "reload ", "go to sleep", "wake up", "close ", "stop ")
    ):
        return False
    try:
        from silva.conversation.engine import is_conversational_utterance

        if is_conversational_utterance(heard):
            return False
    except Exception:
        pass
    return True


def join_unfinished(
    pending: str,
    pending_at: float,
    text: str,
    now: float,
    *,
    window: float = 12.0,
) -> tuple[str, str, float]:
    """Join a cut-off line to the next one. A ready line is empty while she should stay quiet."""
    held = " ".join(str(pending or "").split())
    heard = " ".join(str(text or "").split())
    if held and now - float(pending_at or 0.0) < window and _continues_held(held, heard):
        heard = f"{held} {heard}".strip()
    if _ends_unfinished(heard):
        return "", heard, now
    return heard, "", 0.0


def _needs_more_speech(text: str) -> bool:
    if _ends_unfinished(text):
        return True
    if is_complete_command(text):
        return False
    if is_conversational_utterance(text):
        return False
    normalized = _normalize(text)
    if normalized in SHORT_COMPLETE_WORDS:
        return False
    words = normalized.split()
    if is_partial_command(text) or _profile_command_partial(text):
        return True
    if len(words) >= 3:
        return False
    return _looks_incomplete(text)


def _profile_command_partial(text: str) -> bool:
    """True when the user is likely still saying a profile command."""
    if is_complete_command(text):
        return False
    normalized = _normalize(text)
    if not normalized:
        return False
    if normalized in {"pro", "prof", "profile", "profiles", "panel", "panels"}:
        return True
    for starter in ("open", "show", "go to", "launch", "take me to", "silva", "manage"):
        if normalized == starter or normalized.startswith(starter + " "):
            return True
    return False


def _sounds_alike(first: str, other: str) -> bool:
    """Only swap between guesses that are nearly the same words ("sister panel" / "system panel")."""
    from difflib import SequenceMatcher

    a, b = _normalize(first), _normalize(other)
    return bool(a and b) and SequenceMatcher(None, a, b).ratio() >= 0.75


def _known_command(text: str) -> bool:
    """Something one of Silva's own features would act on. Only Silva's existing command
    checks are asked; nothing is added to them."""
    if is_complete_command(text):
        return True
    checks = (
        ("silva.commands.system_panel_commands", lambda m: m.match_system_panel_speech(text) is not None),
        ("silva.commands.cost_board_store", lambda m: m.parse_board_command(text) is not None),
        ("silva.commands.math_phrases", lambda m: m.is_clear_math(text)),
        ("silva.commands.weather_forecast_phrases", lambda m: m.is_weather_forecast_command(text)),
        ("silva.commands.news_phrases", lambda m: m.is_news_command(text)),
        ("silva.commands.recipe_phrases", lambda m: m.is_recipe_command(text)),
        ("silva.commands.planner_phrases", lambda m: m.is_planner_command(text)),
        ("silva.commands.notes_phrases", lambda m: m.is_notes_command(text)),
    )
    import importlib

    for module_name, check in checks:
        try:
            if check(importlib.import_module(module_name)):
                return True
        except Exception:
            continue
    return False


def _pick_alternative(alternatives: list) -> dict:
    """Google sends its best guess plus other guesses for the same audio. When it isn't sure of
    the first one and a lower guess is a whole command Silva knows ("open the system panel")
    while the first isn't, take that one. This only chooses between things the recognizer
    itself heard; no new phrases are invented or added."""
    best = alternatives[0]
    try:
        top_conf = float(best.get("confidence") or 0.0)
    except (TypeError, ValueError):
        top_conf = 0.0
    if len(alternatives) < 2 or top_conf >= float(load_config().get("stt_alternative_switch_below", 0.8)):
        return best
    first = str(best.get("transcript") or "")
    if _known_command(first):
        return best
    for other in alternatives[1:4]:
        said = str(other.get("transcript") or "")
        if said and _sounds_alike(first, said) and _known_command(said):
            try:
                from silva.logger import log_info

                log_info(f"Heard '{first}' (unsure), used the other guess '{said}' (a known command)")
            except Exception:
                pass
            return {**other, "confidence": max(top_conf, 0.55)}
    return best


def _boost_stream(source) -> None:
    """Apply your mic gain (audio panel slider) to everything read from the mic, and send the
    level to the audio panel's meter while it's open. Costs nothing at 100% with the panel shut."""
    stream = getattr(source, "stream", None)
    if stream is None or getattr(stream, "_silva_boosted", False):
        return
    original = stream.read

    def read(size, *args, **kwargs):
        raw = original(size, *args, **kwargs)
        try:
            from silva import audio_settings

            raw = audio_settings.apply_gain(raw, getattr(source, "SAMPLE_WIDTH", 2))
            if audio_settings._panel_open():
                import numpy as np

                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                audio_settings.send_level("in", float(np.sqrt(np.mean(samples * samples))) / 32768.0 if samples.size else 0.0)
        except Exception:
            pass
        return raw

    try:
        stream.read = read
        stream._silva_boosted = True
    except AttributeError:
        pass


def _concat_audio(first: sr.AudioData, second: sr.AudioData) -> sr.AudioData:
    raw = first.get_raw_data() + second.get_raw_data()
    return sr.AudioData(raw, first.sample_rate, first.sample_width)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    return re.sub(r"\s+", " ", text)


def _looks_incomplete(text: str) -> bool:
    if is_complete_command(text):
        return False
    normalized = _normalize(text)
    if not normalized:
        return False
    if normalized in SHORT_COMPLETE_WORDS:
        return False
    if normalized in INCOMPLETE_PHRASES:
        return True
    for phrase in INCOMPLETE_PHRASES:
        if normalized.endswith(" " + phrase) or normalized == phrase:
            return True
    words = normalized.split()
    if len(words) == 1 and words[-1] in TRAILING_FRAGMENT_WORDS:
        return True
    if len(words) == 2 and words[-1] in TRAILING_FRAGMENT_WORDS:
        return True
    if len(words) <= 3 and words[-1] in {"pro", "prof", "panel", "panels"}:
        return True
    return False


def _audio_median_rms(audio: sr.AudioData | None) -> float:
    if audio is None:
        return 0.0
    samples = _audio_samples(audio)
    if len(samples) < 400:
        return 0.0
    frame_size = max(1, int(audio.sample_rate * 0.05))
    rms = _frame_rms(samples, frame_size=frame_size)
    if not rms:
        return 0.0
    ordered = sorted(float(item) for item in rms)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _boost_quiet_audio(audio: sr.AudioData, gain: float) -> sr.AudioData:
    if audio.sample_width != 2:
        return audio
    samples = _audio_samples(audio)
    if len(samples) == 0:
        return audio
    import numpy as np

    scaled = np.clip(samples * float(gain), -32768, 32767).astype(np.int16).tobytes()
    return sr.AudioData(scaled, audio.sample_rate, audio.sample_width)


def _is_quiet_audio(audio: sr.AudioData | None) -> bool:
    config = load_config()
    if not bool(config.get("stt_quiet_retry_enabled", True)):
        return False
    median = _audio_median_rms(audio)
    return 0 < median < float(config.get("stt_quiet_retry_rms", 700.0))


def _should_retry_quiet_audio(audio: sr.AudioData, text: str | None) -> bool:
    if not _is_quiet_audio(audio):
        return False
    confidence = last_listen_confidence()
    low_confidence = confidence <= float(load_config().get("stt_quiet_retry_confidence", 0.55))
    weak_text = not text or _needs_more_speech(text) or len(text.split()) <= 2
    return low_confidence or weak_text


class SpeechToText:
    def __init__(self):
        config = load_config()
        self._recognizer = sr.Recognizer()
        self._base_energy = int(config.get("stt_energy_threshold", 250))
        self._recognizer.dynamic_energy_threshold = bool(config.get("stt_dynamic_energy_threshold", True))
        self._recognizer.dynamic_energy_ratio = float(config.get("stt_dynamic_energy_ratio", 1.35))
        self._recognizer.energy_threshold = self._base_energy
        from silva import mic_levels

        if mic_levels.enabled():
            # Silva sets the threshold itself from your measured noise and voice levels. The
            # library's own auto-adjust sinks toward zero when the BEACN gate sends pure silence,
            # and then a keyboard click starts a recording.
            self._recognizer.dynamic_energy_threshold = False
            self._recognizer.energy_threshold = mic_levels.threshold()
        self._recognizer.pause_threshold = float(config.get("stt_pause_threshold", 2.0))
        self._recognizer.phrase_threshold = float(config.get("stt_phrase_threshold", 0.2))
        self._recognizer.non_speaking_duration = float(config.get("stt_non_speaking_duration", 0.75))
        self._default_timeout = float(config.get("stt_listen_timeout", 12.0))
        self._active_listen_timeout = float(
            config.get("stt_active_listen_timeout", config.get("stt_listen_timeout", 12.0))
        )
        self._default_phrase_limit = float(config.get("stt_phrase_limit", 28.0))
        self._continuation_timeout = float(config.get("stt_continuation_timeout", 5.0))
        self._continuation_phrase_limit = float(config.get("stt_continuation_phrase_limit", 16.0))
        self._command_pause_threshold = float(config.get("stt_command_pause_threshold", 2.4))
        self._command_non_speaking_duration = float(config.get("stt_command_non_speaking_duration", 0.9))
        self._reply_pause_threshold = float(config.get("stt_reply_pause_threshold", 2.0))
        self._reply_non_speaking_duration = float(
            config.get("stt_reply_non_speaking_duration", 0.8)
        )
        self._conversational_pause_threshold = float(
            config.get("stt_conversational_pause_threshold", self._reply_pause_threshold)
        )
        self._conversational_non_speaking_duration = float(
            config.get(
                "stt_conversational_non_speaking_duration",
                self._reply_non_speaking_duration,
            )
        )
        self._show_listening_prompt = bool(config.get("stt_show_listening_prompt", True))
        self._show_listening_each_cycle = bool(config.get("stt_show_listening_each_cycle", True))
        self._default_pause_threshold = float(config.get("stt_pause_threshold", 2.6))
        self._default_non_speaking_duration = float(config.get("stt_non_speaking_duration", 1.0))
        self._profile_continuation_timeout = float(config.get("stt_profile_continuation_timeout", 6.0))
        self._warmup_ambient_seconds = float(config.get("stt_warmup_ambient_seconds", 0.2))
        self._quick_ambient_seconds = float(config.get("stt_quick_ambient_seconds", 0.0))
        self._phrase_completion = bool(config.get("stt_phrase_completion", True))
        self._device_index: int | None = None
        self._device_name = ""
        self.last_confidence = 1.0
        self.last_receding_audio = False
        self._movement_recovery_enabled = bool(config.get("stt_movement_recovery_enabled", True))
        self._movement_recovery_factor = min(
            0.95, max(0.5, float(config.get("stt_movement_recovery_factor", 0.75)))
        )
        self._movement_recovery_min_energy = int(config.get("stt_movement_recovery_min_energy", 100))
        self._microphone = sr.Microphone()
        self._mic_lock = threading.Lock()
        self._mic_ready = False
        self._listening_prompt_shown = False
        self._mic_primed = False
        self.last_device_error = False
        self._listen_busy = False
        self._listen_started = 0.0
        self._user_phrase_active = False
        global _ACTIVE_STT
        _ACTIVE_STT = self
        self._sync_microphone(force=True)
        try:
            from silva.stt_offline import warm_up_in_background

            warm_up_in_background()
        except Exception:
            pass

    def signal_listening(self) -> None:
        if not self._show_listening_prompt:
            return
        from silva.console_view import is_clean_console
        from silva.logger import log_info

        log_info("Listening...")
        if is_clean_console():
            return
        print("Listening...")

    def _sync_microphone(self, *, force: bool = False) -> None:
        """Point SpeechRecognition at the currently detected input. Silent."""
        try:
            from silva.media.devices import current_input_device

            index, name = current_input_device()
        except Exception:
            return
        if not force and index == self._device_index and self._microphone is not None:
            return
        with self._mic_lock:
            try:
                self._microphone = (
                    sr.Microphone(device_index=index) if index is not None else sr.Microphone()
                )
                self._device_index = index
                self._device_name = name
                self._mic_ready = False
                self._mic_primed = False
            except OSError:
                pass

    def release_microphone(self) -> None:
        """Drop the capture device so another Silva window can record voice."""
        from silva.media.devices import set_capture_active

        set_capture_active(False)
        try:
            from silva import live_mic

            live_mic.stop()
        except Exception:
            pass
        with self._mic_lock:
            self._microphone = None
            self._mic_ready = False
            self._mic_primed = False
            self._device_index = None

    def recover_microphone(self) -> bool:
        """Rebuild the capture device after unplug/replug without leaving voice mode."""
        from silva.logger import log_info
        from silva.media.devices import poll_audio_devices

        self.last_device_error = False
        self._mic_ready = False
        self._mic_primed = False
        try:
            from silva import live_mic

            live_mic.stop()  # reopened fresh on the next listen
        except Exception:
            pass
        try:
            poll_audio_devices(force=True)
        except Exception:
            pass
        self._sync_microphone(force=True)
        try:
            self.prime_microphone()
        except OSError:
            return False
        if not self._mic_primed:
            return False
        log_info(f"Microphone recovered: {self._device_name or 'default'}")
        return True

    def arm_microphone(self) -> None:
        """Reopen the mic with no calibration wait so the next words are heard at once."""
        self.last_device_error = False
        self._mic_ready = False
        self._mic_primed = False
        self._sync_microphone(force=True)
        self.prime_microphone()
        if self._mic_primed:
            self._mic_ready = True

    def _wait_through_mute(self) -> None:
        """A muted Fifine stays silent on the open stream. Reopen it the moment mute clears."""
        try:
            from silva.media.devices import capture_is_muted
        except Exception:
            return
        if not capture_is_muted():
            return
        while capture_is_muted():
            time.sleep(0.1)
        self.arm_microphone()

    def prime_microphone(self) -> None:
        """Open the mic once at startup so the first listen starts immediately."""
        self._sync_microphone()
        if self._mic_primed:
            return
        if self._microphone is None:
            return
        try:
            from silva.media.devices import portaudio_lock, set_capture_active

            with self._mic_lock:
                with portaudio_lock():
                    set_capture_active(True)
                    try:
                        with self._microphone as _source:
                            pass
                    finally:
                        set_capture_active(False)
            self._mic_primed = True
            self._mic_ready = True
        except (OSError, IOError, RuntimeError):
            pass

    def warmup(self) -> None:
        """Calibrate the mic once at startup so listening starts immediately later."""
        if self._mic_ready:
            return
        try:
            with self._microphone as source:
                self._recognizer.adjust_for_ambient_noise(
                    source, duration=self._warmup_ambient_seconds
                )
            self._mic_ready = True
        except OSError:
            pass

    def _recognize_offline(self, audio: sr.AudioData) -> str | None:
        """Whisper on this PC. Used when there is no internet or stt_engine is offline."""
        global _LAST_CONFIDENCE
        from silva.stt_offline import transcribe

        try:
            text, confidence = transcribe(audio)
        except Exception as exc:
            from silva.logger import log_error

            log_error("Offline speech recognition failed", exc=exc)
            try:
                from silva import mic_doctor

                mic_doctor.note_recognition(audio, None, error=f"{type(exc).__name__}: {exc}")
            except Exception:
                pass
            return None
        _LAST_CONFIDENCE = confidence if text else 0.0
        self.last_confidence = _LAST_CONFIDENCE
        return text

    def _recognize_audio(self, audio: sr.AudioData) -> str | None:
        global _LAST_CONFIDENCE
        _LAST_CONFIDENCE = 1.0
        from silva import mic_levels

        cleaned = mic_levels.clean_for_recognition(audio, self._recognizer.energy_threshold)
        if cleaned is None:  # only clicks or taps
            _LAST_CONFIDENCE = 0.0
            return None
        audio = cleaned
        from silva.stt_offline import engine_mode, offline_available

        mode = engine_mode()
        can_offline = mode != "online" and offline_available()
        if can_offline and mode == "offline":
            return self._recognize_offline(audio)
        if can_offline:
            try:
                from silva.tts_network_guard import network_is_up

                if not network_is_up():
                    return self._recognize_offline(audio)
            except Exception:
                pass
        try:
            from silva.commands.translate import listen_languages

            languages = listen_languages()
        except Exception:
            languages = ["en-US"]
        saw_request_error = False
        for index, language in enumerate(languages):
            try:
                result = self._recognizer.recognize_google(audio, language=language, show_all=True)
            except sr.UnknownValueError:
                continue
            except sr.RequestError as exc:
                saw_request_error = True
                if index == 0 and can_offline:
                    return self._recognize_offline(audio)
                if index == 0:
                    raise RuntimeError(
                        "Could not recognize speech. Check your internet connection "
                        "or use --type mode."
                    ) from exc
                break
            text = self._transcript(result)
            if text:
                return text
        if saw_request_error:
            return None
        _LAST_CONFIDENCE = 0.0
        return None

    def _transcript(self, result) -> str | None:
        global _LAST_CONFIDENCE
        if not result:
            return None
        if isinstance(result, str):
            _LAST_CONFIDENCE = 1.0
            self.last_confidence = 1.0
            return result
        alternatives = result.get("alternative") or []
        if not alternatives:
            return None
        best = _pick_alternative(alternatives)
        text = str(best.get("transcript") or "").strip()
        try:
            _LAST_CONFIDENCE = float(best.get("confidence") or 0.0)
        except (TypeError, ValueError):
            _LAST_CONFIDENCE = 0.0
        if _LAST_CONFIDENCE <= 0 and len(alternatives) > 1:
            _LAST_CONFIDENCE = 0.52
        self.last_confidence = _LAST_CONFIDENCE
        return text or None

    def _capture_once(
        self,
        source: sr.AudioSource,
        *,
        timeout: float,
        phrase_limit: float,
    ) -> sr.AudioData | None:
        self._user_phrase_active = False
        # Silero voice detection on the always-open mic: speech is told apart from the fan and other noise
        if getattr(source, "keep_recent", None) is not None:
            try:
                from silva import silero_vad

                if silero_vad.enabled():
                    def _began() -> None:
                        self._user_phrase_active = True
                        try:
                            from silva.conversation.talk_lane import user_started

                            user_started()
                        except Exception:
                            pass

                    try:
                        got = silero_vad.capture(source, timeout=timeout, phrase_limit=phrase_limit,
                                                 pause=float(self._recognizer.pause_threshold or 0.8), on_start=_began)
                    finally:
                        if self._user_phrase_active:
                            self._user_phrase_active = False
                            try:
                                from silva.conversation.talk_lane import user_phrase_ended

                                user_phrase_ended()
                            except Exception:
                                pass
                    if got is None:
                        return None
                    raw, rate, width = got
                    return sr.AudioData(raw, rate, width)
            except Exception as exc:  # anything wrong with Silero: back to the loudness method, never deaf
                try:
                    from silva import silero_vad

                    silero_vad.disable_for_now(f"{type(exc).__name__}: {exc}")
                except Exception:
                    pass
        try:
            chunks: list[sr.AudioData] = []
            try:
                stream = self._recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_limit,
                    stream=True,
                )
            except sr.WaitTimeoutError:
                return None
            for chunk in stream:
                if not self._user_phrase_active:
                    self._user_phrase_active = True
                    try:
                        from silva.conversation.talk_lane import user_started

                        user_started()
                    except Exception:
                        pass
                chunks.append(chunk)
            if not chunks:
                return None
            raw = b"".join(part.get_raw_data() for part in chunks)
            sample = chunks[0]
            return sr.AudioData(raw, sample.sample_rate, sample.sample_width)
        except sr.WaitTimeoutError:
            return None
        finally:
            was_speaking = bool(self._user_phrase_active)
            self._user_phrase_active = False
            if was_speaking:
                try:
                    from silva.conversation.talk_lane import user_phrase_ended

                    user_phrase_ended()
                except Exception:
                    pass

    def _use_fast_end_of_speech(self) -> None:
        """End capture soon after the user stops talking (command mode)."""
        self._recognizer.pause_threshold = self._command_pause_threshold
        self._recognizer.non_speaking_duration = self._command_non_speaking_duration

    def _use_reply_end_of_speech(self) -> None:
        """End capture soon after the user stops talking (normal chat)."""
        self._recognizer.pause_threshold = self._conversational_pause_threshold
        self._recognizer.non_speaking_duration = self._conversational_non_speaking_duration

    def _restore_end_of_speech(self) -> None:
        self._recognizer.pause_threshold = self._default_pause_threshold
        self._recognizer.non_speaking_duration = self._default_non_speaking_duration

    def _recover_from_receding_audio(self) -> None:
        if not self._movement_recovery_enabled:
            return
        from silva import mic_levels

        if mic_levels.enabled():
            return  # the measured levels decide; this used to lower the line after almost every sentence
        old = self._base_energy
        new = max(self._movement_recovery_min_energy, int(old * self._movement_recovery_factor))
        if new >= old:
            return
        self._base_energy = new
        self._recognizer.energy_threshold = new
        from silva.logger import log_info

        log_info(f"Lowered mic energy threshold to {new} after moving-away audio")

    def _listen_raw(
        self,
        *,
        timeout: float | None = None,
        phrase_limit: float | None = None,
        ambient_seconds: float | None = None,
        fast_end: bool = True,
        announce: bool | None = None,
        reply_mode: bool = False,
    ) -> sr.AudioData | None:
        self._wait_through_mute()
        from silva.media.devices import set_capture_active

        set_capture_active(True)
        self._sync_microphone()
        if self._microphone is None:
            self.last_device_error = True
            return None
        timeout = self._default_timeout if timeout is None else timeout
        phrase_limit = self._default_phrase_limit if phrase_limit is None else phrase_limit
        from silva import mic_levels

        self._recognizer.energy_threshold = mic_levels.threshold() if mic_levels.enabled() else self._base_energy

        if ambient_seconds is None:
            if self._mic_ready:
                ambient_seconds = self._quick_ambient_seconds
            else:
                ambient_seconds = self._warmup_ambient_seconds

        if fast_end:
            if reply_mode:
                self._use_reply_end_of_speech()
            else:
                self._use_fast_end_of_speech()

        if announce is None:
            if self._show_listening_each_cycle:
                announce = True
            elif not self._show_listening_prompt:
                announce = False
            else:
                announce = not self._listening_prompt_shown

        from silva.media.devices import portaudio_lock, set_capture_active

        live = None
        try:  # the always-open mic: nothing is lost while Silva is thinking (see silva/live_mic.py)
            from silva import live_mic

            if live_mic.enabled():
                live = live_mic.get(self._device_index)
                if live_mic.take_stall():  # the mic froze: find it again (it may have a new number) and reopen
                    live_mic.stop()
                    self.recover_microphone()
                    live = live_mic.get(self._device_index)
        except Exception:
            live = None
        if live is not None:
            try:
                with self._mic_lock:
                    live.keep_recent()
                    from silva.audio_recorder import serve_pending_recording

                    if serve_pending_recording(live):
                        return None
                    if ambient_seconds > 0:
                        self._recognizer.adjust_for_ambient_noise(live, duration=ambient_seconds)
                    self._mic_ready = True
                    if announce:
                        self.signal_listening()
                        self._listening_prompt_shown = True
                    return self._capture_once(live, timeout=timeout, phrase_limit=phrase_limit)
            except (OSError, IOError, RuntimeError):
                self.last_device_error = True
                self._mic_ready = False
                self._mic_primed = False
                try:
                    live_mic.stop()
                except Exception:
                    pass
                return None
            finally:
                set_capture_active(False)  # lets Silva notice a new mic (audio panel) between phrases
                if fast_end:
                    self._restore_end_of_speech()

        try:
            with self._mic_lock:
                with portaudio_lock():
                    set_capture_active(True)
                    try:
                        with self._microphone as source:
                            _boost_stream(source)
                            from silva.audio_recorder import serve_pending_recording

                            if serve_pending_recording(source):
                                return None
                            if ambient_seconds > 0:
                                self._recognizer.adjust_for_ambient_noise(
                                    source, duration=ambient_seconds
                                )
                            self._mic_ready = True
                            if announce:
                                self.signal_listening()
                                self._listening_prompt_shown = True
                            return self._capture_once(source, timeout=timeout, phrase_limit=phrase_limit)
                    except (OSError, IOError, RuntimeError):
                        self.last_device_error = True
                        self._mic_ready = False
                        self._mic_primed = False
                        return None
                    finally:
                        set_capture_active(False)
        finally:
            if fast_end:
                self._restore_end_of_speech()

    def _merge_phrase(self, first: str, second: str) -> str:
        a = _normalize(first)
        b = _normalize(second)
        if not a:
            return second.strip()
        if not b:
            return first.strip()
        if b.startswith(a):
            return second.strip()
        if a.startswith(b):
            return first.strip()
        return f"{first.strip()} {second.strip()}"

    def listen(self, timeout: float | None = None, phrase_limit: float | None = None) -> str | None:
        text, _audio = self.listen_with_audio(timeout=timeout, phrase_limit=phrase_limit)
        return text

    def listen_with_audio(
        self,
        timeout: float | None = None,
        phrase_limit: float | None = None,
        *,
        announce: bool | None = None,
        fast_end: bool | None = None,
        skip_continuation: bool = False,
    ) -> tuple[str | None, sr.AudioData | None]:
        if fast_end is None:
            fast_end = bool(load_config().get("stt_fast_listen", True))
        timeout = self._active_listen_timeout if timeout is None else timeout
        phrase_limit = self._default_phrase_limit if phrase_limit is None else phrase_limit
        self.last_device_error = False
        self._listen_busy = True
        self._listen_started = time.time()
        try:
            result = self._listen_with_audio_inner(
                timeout=timeout,
                phrase_limit=phrase_limit,
                announce=announce,
                fast_end=fast_end,
                skip_continuation=skip_continuation,
            )
            self.last_receding_audio = detect_receding_audio(result[1])
            if self.last_receding_audio:
                self._recover_from_receding_audio()
            return result
        finally:
            self._listen_busy = False

    def listen_deadline(self, timeout: float | None = None, phrase_limit: float | None = None) -> float:
        wait = self._active_listen_timeout if timeout is None else timeout
        limit = self._default_phrase_limit if phrase_limit is None else phrase_limit
        return max(8.0, float(wait) + float(limit) + 6.0)

    def _listen_with_audio_inner(
        self,
        *,
        timeout: float,
        phrase_limit: float,
        announce: bool | None,
        fast_end: bool,
        skip_continuation: bool,
    ) -> tuple[str | None, sr.AudioData | None]:
        try:
            audio = self._listen_raw(
                timeout=timeout,
                phrase_limit=phrase_limit,
                ambient_seconds=0.0 if self._mic_ready else None,
                fast_end=fast_end,
                announce=announce,
                reply_mode=True,
            )
            if audio is None:
                return None, None
        except (OSError, IOError, RuntimeError) as exc:
            from silva.logger import log_error

            log_error("Microphone stream dropped", exc=exc)
            self.last_device_error = True
            self._mic_ready = False
            self._mic_primed = False
            return None, None

        try:
            from silva import mic_levels

            mic_levels.observe(audio)
        except Exception:
            pass
        try:
            text = self._recognize_audio(audio)
        except RuntimeError:
            return None, None
        try:  # the mic doctor: did loud speech turn into words?
            from silva import mic_doctor

            mic_doctor.note_recognition(audio, text)
        except Exception:
            pass
        confidence = last_listen_confidence()
        if text:
            text = _dedupe_repeated_phrase(text)

        quiet_audio = _is_quiet_audio(audio)
        cleaned = bool(load_config().get("stt_clean_audio", True))
        if quiet_audio and not cleaned:  # the cleaned audio is already brought up to level
            gain = float(load_config().get("stt_quiet_retry_gain", 3.2))
            boosted_audio = _boost_quiet_audio(audio, gain)
            try:
                boosted_text = self._recognize_audio(boosted_audio)
            except RuntimeError:
                boosted_text = None
            boosted_confidence = last_listen_confidence()
            if boosted_text:
                boosted_text = _dedupe_repeated_phrase(boosted_text)
            improved = bool(
                boosted_text
                and (
                    not text
                    or boosted_confidence > confidence + 0.02
                    or len(boosted_text.split()) > len(text.split())
                )
            )
            if improved:
                text = boosted_text
                confidence = boosted_confidence
            else:
                confidence = min(confidence, boosted_confidence)

        threshold = float(load_config().get("stt_quiet_retry_confidence", 0.55))
        silent_wait = quiet_audio and confidence <= threshold and (
            not text or _needs_more_speech(text) or len(text.split()) <= 2
        )
        if (
            text
            and not silent_wait
            and not _ends_unfinished(text)
            and (is_complete_command(text) or is_conversational_utterance(text))
        ):
            return text, audio

        if skip_continuation:
            return (None if silent_wait else text), audio

        if text and self._phrase_completion and (_needs_more_speech(text) or silent_wait):
            merged_audio = audio
            profile_partial = _profile_command_partial(text)
            max_attempts = 2 if profile_partial else 1
            cont_timeout = (
                self._profile_continuation_timeout
                if profile_partial
                else self._continuation_timeout
            )

            for _attempt in range(max_attempts):
                from silva.console_view import is_clean_console

                if not is_clean_console() and not silent_wait:
                    print("(Heard part of your command — keep speaking...)")
                extra = self._listen_raw(
                    timeout=cont_timeout,
                    phrase_limit=self._continuation_phrase_limit,
                    ambient_seconds=0.0,
                    fast_end=fast_end,
                    announce=False,
                    reply_mode=False,
                )
                if extra is None:
                    break
                merged_audio = _concat_audio(merged_audio, extra)
                combined_text = self._recognize_audio(merged_audio)
                if combined_text:
                    text = _dedupe_repeated_phrase(combined_text)
                else:
                    extra_text = self._recognize_audio(extra)
                    if extra_text:
                        text = _dedupe_repeated_phrase(self._merge_phrase(text, extra_text))
                if text and is_complete_command(text):
                    return text, merged_audio
                if text and not _needs_more_speech(text):
                    break

            if silent_wait:
                return None, merged_audio
            return text, merged_audio

        if silent_wait:
            return None, audio

        return text, audio

    def capture_phrase_audio_chunk(self) -> None:
        """One mic cycle for phrase capture while another thread may be blocked."""
        self._listen_raw(
            timeout=0.35,
            phrase_limit=90.0,
            ambient_seconds=0.0,
            fast_end=False,
            announce=False,
            reply_mode=False,
        )

    def capture_audio(
        self, timeout: float | None = None, phrase_limit: float | None = None
    ) -> sr.AudioData | None:
        timeout = 10.0 if timeout is None else timeout
        phrase_limit = 20.0 if phrase_limit is None else phrase_limit
        try:
            print("Listening for voice enrollment...")
            return self._listen_raw(
                timeout=timeout,
                phrase_limit=phrase_limit,
                ambient_seconds=None,
                fast_end=False,
                announce=True,
            )
        except OSError as exc:
            raise RuntimeError(
                f"Microphone unavailable: {exc}. Check your mic or use --type mode."
            ) from exc


def active_speech_to_text() -> SpeechToText | None:
    return _ACTIVE_STT


def user_is_mid_utterance() -> bool:
    """True only while the user is actively speaking a phrase (not idle listening)."""
    stt = _ACTIVE_STT
    if stt is not None and bool(getattr(stt, "_user_phrase_active", False)):
        return True
    return False
