"""Rebind the running Assistant to freshly reloaded command modules."""

from __future__ import annotations

import gc
import importlib
import sys
import threading
import time

from silva.logger import log_error, log_info

# Startup installs hooks from the cache preload and again from run().
# The second reload frees a Windows COM pointer and the process access-violates.
_HOOK_LOCK = threading.RLock()
_HOOK_INSTALLED = False
_MODULES_RELOADED = False
_LAST_RELOADED: list[str] = []

_ASSISTANT_REBINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("silva.assistant", ("say", "_wake_up", "_monitor_screen_activity")),
    ("silva.commands.registry", ("match_command", "run_command")),
    ("silva.commands.intent", ("is_action_command",)),
    ("silva.commands.notes_handler", ("handle_notes_speech", "continue_notes_flow")),
    ("silva.commands.notes_phrases", ("is_notes_command", "match_notes_speech")),
    ("silva.commands.todo_nags", ("announce_todo_nags",)),
    ("silva.yes_no_prompt", ("dispatch", "check_news_briefing", "handle_news_flow", "offer_plugged_in_camera", "handle_camera_setup_flow", "handle_camera_setup_command")),
    (
        "silva.commands.camera_setup_handler",
        (
            "continue_camera_setup_flow",
            "handle_camera_setup_speech",
            "offer_for_camera",
            "start_camera_test",
            "SKIP_TEST_MESSAGE",
        ),
    ),
    ("silva.commands.camera_setup_phrases", ("is_camera_cancel_speech", "is_camera_setup_command", "parse_test_duration")),
    ("silva.commands.math", ("handle_math_speech",)),
    ("silva.commands.math_phrases", ("is_math_command",)),
    ("silva.commands.knowledge_skim", ("handle_knowledge_speech",)),
    ("silva.commands.knowledge_phrases", ("is_knowledge_command",)),
    ("silva.commands.game_lookup", ("handle_game_lookup_speech",)),
    ("silva.commands.game_lookup_phrases", ("is_game_lookup",)),
    ("silva.users.phrase_speech", ("resolve_text_with_phrase_audio",)),
    ("silva.commands.news_handler", ("handle_news_speech", "continue_news_flow")),
    ("silva.commands.news_phrases", ("is_news_command",)),
    ("silva.commands.audio_handler", ("handle_audio_speech",)),
    ("silva.commands.audio_phrases", ("is_audio_command",)),
    ("silva.commands.playback_handler", ("handle_playback_speech",)),
    ("silva.commands.playback_phrases", ("is_playback_command",)),
    ("silva.commands.weather_feedback", ("handle_weather_feedback", "is_weather_feedback_command")),
    ("silva.commands.weather_forecast_handler", ("handle_forecast_speech", "continue_forecast_flow")),
    ("silva.commands.weather_forecast_phrases", ("is_weather_forecast_command",)),
    ("silva.commands.visual_guide_handler", ("handle_visual_guide_speech",)),
    (
        "silva.commands.help_phrases",
        (
            "is_help_request",
            "is_feature_detail_ask",
            "is_capability_ask",
            "should_yield_to_feature_help",
            "help_reply_for_user",
            "capability_reply_for_user",
            "feature_detail_reply_for_user",
        ),
    ),
    ("silva.commands.help_handler", ("handle_help_speech",)),
    ("silva.commands.crash_report_handler", ("handle_crash_report_speech",)),
    ("silva.commands.crash_report_phrases", ("is_crash_report_ask", "is_command_fail_ask", "wants_crash_file")),
    (
        "silva.commands.system_panel_commands",
        ("match_system_panel_speech", "handle_system_panel_speech"),
    ),
    (
        "silva.media.reference_image_phrases",
        ("is_reference_image_speech", "match_reference_image_speech", "reference_query"),
    ),
    ("silva.media.reference_image_handler", ("handle_reference_image_speech",)),
    (
        "silva.media.image_generator_phrases",
        ("is_image_generation_speech", "match_image_generation_speech", "image_prompt", "edit_prompt"),
    ),
    ("silva.media.image_generator_handler", ("handle_image_generation_speech",)),
    ("silva.media.video_editor_phrases", ("is_video_editor_speech", "match_video_editor_speech")),
    ("silva.media.video_editor_handler", ("handle_video_editor_speech",)),
    ("silva.commands.planner_handler", ("handle_planner_speech",)),
    ("silva.commands.calendar_handler", ("handle_calendar_speech", "rebind_appointment_commands")),
    (
        "silva.commands.appointment_handler",
        ("handle_appointment_speech", "continue_appointment_flow"),
    ),
    ("silva.commands.appointment_phrases", ("is_appointment_command", "match_appointment_speech")),
    ("silva.commands.planner_phrases", ("is_planner_command", "match_planner_view", "is_planner_map_ask", "is_planner_site_ask", "match_planner_draw_tool", "is_planner_close_ask", "is_planner_picture_ask", "is_planner_type_box_ask", "is_planner_picture_count_ask", "planner_screen_watch_action", "personal_bug_message", "screen_watch_label", "catalog_for_label")),
    ("silva.crash_record", ("explain_last_crash", "explain_last_command_fail", "record_command_error", "record_session_start", "record_clean_exit")),
    ("silva.commands.update_handler", ("handle_update_speech",)),
    ("silva.dev.whats_new_script", ("run_whats_new_script", "record_apply_delta")),
    ("silva.commands.pronunciation_handler", ("handle_pronunciation_speech",)),
    ("silva.commands.pronunciation_phrases", ("is_pronunciation_command", "match_pronunciation_speech")),
    ("silva.commands.location_handler", ("handle_location_speech",)),
    ("silva.commands.location_phrases", ("is_location_command",)),
    ("silva.commands.wiki_guide", ("handle_guide_control", "is_guide_control", "is_crafting_query", "start_guide")),
    ("silva.commands.wikipedia", ("search_wikipedia",)),
    ("silva.tts_word_clips", ("build_speech_parts", "speak_parts", "speak_impl")),
    ("silva.tts_pronunciation", ("prepare_for_speech",)),
    (
        "silva.users.word_pronunciations",
        (
            "pick_single_word",
            "pick_spoken_form",
            "remember_word_from_clip",
            "assign_word",
            "set_active_variant",
            "remove_variant",
            "active_word_variants",
            "word_clip_paths",
        ),
    ),
    ("silva.wake", ("is_sleep_command", "is_wake_command")),
    ("silva.close_phrases", ("is_close_command",)),
    ("silva.sleep_prompts", ("maybe_idle_sleep_reminder", "remind_asleep", "looks_like_user_attempt")),
    ("silva.conversation", ("try_conversation_with_context",)),
    ("silva.conversation.attitude", ("handle_attitude_speech", "is_attitude_command", "note_user_text", "style_reply")),
    (
        "silva.conversation.crosschat_memory",
        ("apply_to_reply", "handle_crosschat_speech", "is_crosschat_command", "remember_last_reply"),
    ),
    (
        "silva.conversation.learned_phrases",
        ("handle_learned_speech", "match_learned", "teach", "learn_from_correction"),
    ),
    (
        "silva.conversation.correction_repair",
        (
            "handle_correction_repair",
            "handle_exact_repeat",
            "is_awaiting_exact_repeat",
            "note_feature_detail_clarification",
            "note_pronunciation_question",
            "note_repairable_question",
        ),
    ),
    (
        "silva.dev.code_assist",
        ("handle_code_assist_speech", "parse_code_assist_speech", "scan_codebase", "write_placement_report"),
    ),
    (
        "silva.dev.screen_monitor",
        ("capture_activity", "handle_screen_monitor_speech", "parse_screen_monitor_speech"),
    ),
    (
        "silva.dev.stream_deck",
        ("handle_stream_deck_speech", "parse_stream_deck_speech", "publish_weather_tile", "resolve_slot_action"),
    ),
    ("silva.dev.auto_update", ("is_update_confirm_phrase", "is_update_decline_phrase")),
    ("silva.audio_recorder", ("VoiceRecorder", "pause_live_listen")),
)

_FORCE_RELOAD_PREFIXES: tuple[str, ...] = (
    "silva.commands.",
    "silva.crash_record",
    "silva.planner",
    "silva.conversation",
    "silva.dev.code_assist",
    "silva.dev.screen_monitor",
    "silva.media.image_generator_phrases",
    "silva.media.video_editor_phrases",
    "silva.dev.stream_deck",
    "silva.interrupt",
    "silva.stt_quick_commands",
    "silva.interrupt_listen",
    "silva.stt_fillers",
    "silva.stt_speech_guard",
    "silva.tts_interrupt",
    "silva.wake",
    "silva.close_phrases",
    "silva.sleep_prompts",
    "silva.yes_no_prompt",
    "silva.mic_guard",
    "silva.users.camera_access",
    "silva.users.profile_phrases",
    "silva.users.word_pronunciations",
    "silva.users.phrase_speech",
    "silva.tts_word_clips",
    "silva.tts_switch",
    "silva.tts_pronunciation",
    "silva.dev.whats_new_script",
    "silva.dev.future_tasks",
    "silva.dev.team_updates",
    "silva.users.age_verification",
    "silva.dev.auto_update",
    "silva.dev.panel_update",
    "silva.dev.update_scanner",
    "silva.avatar",
)

_NEVER_RELOAD: frozenset[str] = frozenset(
    {
        "silva.assistant",
        "silva.tts",
        "silva.stt",
        "silva.__main__",
        "silva.dev.live_update",
        "silva.dev.runtime_hooks",
        "silva.interrupt_listen",
        "silva.logger",
        "silva.com_guard",
        "silva.gui.display_host",
        "silva.gui.background_mode",
        "silva.gui.profile_panel",
        "silva.interrupt_monitor",
        "silva.background_runner",
    }
)


def _reload_priority(name: str) -> tuple:
    # Wake/sleep first, then phrase matchers, so intent/handlers import the new functions.
    if name in {"silva.wake", "silva.interrupt"}:
        return (0, name.count("."), name)
    if name.endswith("_phrases") or "help_phrases" in name:
        return (1, name.count("."), name)
    if name.endswith(".intent") or name.endswith(".registry") or "help_handler" in name:
        return (2, name.count("."), name)
    if "handler" in name:
        return (4, name.count("."), name)
    return (3, name.count("."), name)


def _should_force_reload(name: str) -> bool:
    if name in _NEVER_RELOAD:
        return False
    if name == "silva.gui" or name.startswith("silva.gui."):
        return False
    return any(name == prefix.rstrip(".") or name.startswith(prefix) for prefix in _FORCE_RELOAD_PREFIXES)


def _com_release_paused(paused: bool) -> None:
    """Skip COM Release while the collector drops wrappers left by a reload.

    Release from that collector access-violates and closes Silva.
    """
    try:
        from comtypes._post_coinit import unknwn
    except Exception:
        return
    flag = bool(paused)
    meta = getattr(unknwn, "_cominterface_meta", None)
    if meta is not None:
        meta._com_shutting_down = flag
    base = getattr(unknwn, "_compointer_base", None)
    if base is not None:
        base._com_shutting_down = flag


def reload_live_modules() -> list[str]:
    """Reload command/phrase modules from disk so skip-reload cores can rebind them."""
    names = [name for name in list(sys.modules) if _should_force_reload(name)]
    names.sort(key=_reload_priority)
    reloaded: list[str] = []
    failures: list[str] = []
    collect = gc.isenabled()
    if collect:
        gc.disable()
    try:
        for name in names:
            module = sys.modules.get(name)
            if module is None:
                continue
            try:
                importlib.reload(module)
                reloaded.append(name)
            except Exception as exc:
                failures.append(f"{name}: {exc}")
    finally:
        if collect:
            gc.enable()
        if not _HOOK_INSTALLED:
            _com_release_paused(True)
            try:
                gc.collect()
            finally:
                _com_release_paused(False)
    if reloaded:
        log_info("Live command modules refreshed: " + ", ".join(reloaded[:24]))
    if failures:
        log_error(
            "Live command reload failures: "
            + ", ".join(failure.split(":", 1)[0] for failure in failures[:12])
        )
    global _LAST_RELOADED
    _LAST_RELOADED = reloaded
    return reloaded


def _reloaded_names() -> list[str]:
    return list(_LAST_RELOADED)


def _unwrap_handle_input(assistant_cls):
    current = assistant_cls._handle_input
    saved = getattr(assistant_cls, "_silva_unwrapped_handle_input", None)
    if saved is not None and not getattr(saved, "_silva_is_input_wrap", False):
        return saved
    unwrapped = current
    seen: set[int] = set()
    while getattr(unwrapped, "_silva_is_input_wrap", False):
        marker = id(unwrapped)
        if marker in seen:
            break
        seen.add(marker)
        nxt = getattr(unwrapped, "__wrapped__", None)
        if nxt is None or nxt is unwrapped:
            break
        unwrapped = nxt
    base = getattr(assistant_cls, "_silva_base_handle_input", None)
    if getattr(unwrapped, "_silva_is_input_wrap", False) and base is not None:
        unwrapped = base
    assistant_cls._silva_unwrapped_handle_input = unwrapped
    return unwrapped


def _patch_skip_reload_modules() -> int:
    patched = 0
    try:
        from silva.stt_quick_commands import is_complete_command, is_partial_command

        stt_mod = sys.modules.get("silva.stt")
        if stt_mod is not None:
            setattr(stt_mod, "is_complete_command", is_complete_command)
            setattr(stt_mod, "is_partial_command", is_partial_command)
            patched += 2
    except Exception as exc:
        log_error("Could not rebind speech complete-command checks", exc=exc)

    try:
        from silva.commands.intent import is_action_command
        from silva.interrupt import is_interrupt_command
        from silva.stt_quick_commands import is_complete_command
        from silva.wake import is_sleep_command

        monitor_mod = sys.modules.get("silva.interrupt_monitor")
        if monitor_mod is not None:
            setattr(monitor_mod, "is_action_command", is_action_command)
            setattr(monitor_mod, "is_interrupt_command", is_interrupt_command)
            setattr(monitor_mod, "is_complete_command", is_complete_command)
            setattr(monitor_mod, "is_sleep_command", is_sleep_command)
            patched += 4
        listen_mod = sys.modules.get("silva.interrupt_listen")
        if listen_mod is not None:
            setattr(listen_mod, "is_interrupt_command", is_interrupt_command)
            patched += 1
        from silva.interrupt_listen import voice_stop_loop
        from silva.interrupt_monitor import InterruptMonitor

        InterruptMonitor._voice_loop = voice_stop_loop
        patched += 1
        from silva.interrupt_listen import (
            dispatch_overlay_command_impl,
            set_active_monitor,
            submit_typed_terminal_command_impl,
        )

        assistant_mod = sys.modules.get("silva.assistant")
        assistant_cls = getattr(assistant_mod, "SilvaAssistant", None) if assistant_mod else None
        if assistant_cls is not None:
            assistant_cls._submit_typed_terminal_command = submit_typed_terminal_command_impl
            assistant_cls._dispatch_overlay_command = dispatch_overlay_command_impl
            patched += 2

        orig_start = getattr(InterruptMonitor, "_silva_orig_start", None) or InterruptMonitor.start
        orig_stop = getattr(InterruptMonitor, "_silva_orig_stop", None) or InterruptMonitor.stop
        InterruptMonitor._silva_orig_start = orig_start
        InterruptMonitor._silva_orig_stop = orig_stop

        def _start(self, *args, **kwargs):
            set_active_monitor(self)
            return orig_start(self, *args, **kwargs)

        def _stop(self, *args, **kwargs):
            try:
                return orig_stop(self, *args, **kwargs)
            finally:
                from silva.interrupt_listen import active_monitor as _active

                if _active() is self:
                    set_active_monitor(None)

        InterruptMonitor.start = _start
        InterruptMonitor.stop = _stop
        patched += 2
    except Exception as exc:
        log_error("Could not rebind stop-while-talking listen", exc=exc)

    try:
        from silva.tts import TextToSpeech
        from silva.tts_interrupt import speak_interruptible_impl, stop_impl
        from silva.tts_word_clips import speak_impl

        TextToSpeech.speak = speak_impl
        TextToSpeech.speak_interruptible = speak_interruptible_impl
        TextToSpeech.stop = stop_impl
        try:
            from silva.avatar.presence import attach_speech_presence, start_presence

            attach_speech_presence(TextToSpeech)
            start_presence()
        except Exception as exc:
            log_error("Could not attach the VRoid model", exc=exc)
        patched += 3
    except Exception as exc:
        log_error("Could not rebind interruptible speech", exc=exc)

    return patched


def install_runtime_hooks(*, force: bool = False) -> None:
    """Patch the live Assistant class so new commands work without restarting."""
    global _HOOK_INSTALLED, _MODULES_RELOADED
    if not _HOOK_LOCK.acquire(blocking=True, timeout=45):
        log_info("Live runtime hooks skipped; another reload is still running.")
        return
    try:
        if _HOOK_INSTALLED and not force:
            return
        if force or not _MODULES_RELOADED:
            reload_live_modules()
            _MODULES_RELOADED = True
        if _run_runtime_hooks():
            _HOOK_INSTALLED = True
    finally:
        _HOOK_LOCK.release()


def _install_display_shutdown_guard() -> None:
    """Use the on-disk window close without reloading the live Tk host."""
    try:
        import importlib.util
        from types import FunctionType

        import silva.gui.display_manager as display_manager

        path = getattr(display_manager, "__file__", "")
        spec = importlib.util.spec_from_file_location("_silva_display_manager_src", path)
        if spec is None or spec.loader is None:
            return
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        for name in ("_pending", "_draining"):
            if not hasattr(display_manager, name):
                setattr(display_manager, name, getattr(fresh, name))
        for name in (
            "_on_display_thread",
            "_host_running",
            "_drain_pending",
            "_safe_destroy",
            "_window_alive",
            "_wait_display_host",
            "close_all",
            "shutdown",
        ):
            fn = getattr(fresh, name, None)
            if isinstance(fn, FunctionType):
                # Keep default values (like timeout=2.0); without them shutdown crashed.
                copied = FunctionType(
                    fn.__code__, display_manager.__dict__, name, fn.__defaults__, fn.__closure__
                )
                copied.__kwdefaults__ = fn.__kwdefaults__
                setattr(display_manager, name, copied)
        assistant_mod = sys.modules.get("silva.assistant")
        if assistant_mod is not None:
            assistant_mod.shutdown = display_manager.shutdown
            assistant_mod.close_all = display_manager.close_all
    except Exception as exc:
        log_error("Display shutdown guard failed", exc=exc)


def _run_runtime_hooks() -> bool:
    reloaded = _reloaded_names()

    assistant_mod = sys.modules.get("silva.assistant")
    if assistant_mod is None:
        log_info("Live runtime hooks: assistant is not loaded yet.")
        return False
    assistant_cls = getattr(assistant_mod, "SilvaAssistant", None) or getattr(
        assistant_mod, "Assistant", None
    )
    if assistant_cls is None:
        return False

    if not getattr(install_runtime_hooks, "_silva_boot_quiet_marked", False):
        install_runtime_hooks._silva_boot_quiet_marked = True
        try:
            from silva.conversation.conversation_speech import mark_self_start_quiet_period

            mark_self_start_quiet_period()
        except Exception:
            pass

    rebound = 0
    for module_name, names in _ASSISTANT_REBINDS:
        source = sys.modules.get(module_name)
        if source is None:
            try:
                __import__(module_name)
                source = sys.modules.get(module_name)
            except Exception:
                continue
        if source is None:
            continue
        target = assistant_cls if module_name == "silva.assistant" else assistant_mod
        for name in names:
            if hasattr(source, name):
                setattr(target, name, getattr(source, name))
                rebound += 1

    def _handle_update_speech(self, text: str) -> bool:
        from silva.commands.update_handler import handle_update_speech

        return handle_update_speech(self, text)

    assistant_cls._handle_update_speech = _handle_update_speech

    try:
        from silva.sleep_prompts import maybe_idle_sleep_reminder, remind_asleep

        assistant_cls._maybe_idle_sleep_reminder = maybe_idle_sleep_reminder
        assistant_cls._remind_asleep = remind_asleep
        rebound += 2
    except Exception as exc:
        log_error("Could not rebind sleep reminders", exc=exc)

    def _check_todo_nags(self) -> None:
        from silva.commands.todo_nags import announce_todo_nags

        announce_todo_nags(self)

    def _check_news_briefing(self) -> None:
        try:
            grace_until = float(getattr(self, "_daily_routine_grace_until", 0.0))
        except (TypeError, ValueError):
            grace_until = 0.0
        if getattr(self, "_asleep", False) or time.time() < grace_until:
            return
        from silva.yes_no_prompt import check_news_briefing

        check_news_briefing(self)

    def _handle_news_flow(self, text: str) -> bool:
        from silva.yes_no_prompt import handle_news_flow

        return handle_news_flow(self, text)

    def _offer_plugged_in_camera(self) -> None:
        from silva.yes_no_prompt import offer_plugged_in_camera

        offer_plugged_in_camera(self)

    def _handle_camera_setup_flow(self, text: str) -> bool:
        from silva.yes_no_prompt import handle_camera_setup_flow

        return handle_camera_setup_flow(self, text)

    def _handle_camera_setup_command(self, text: str) -> bool:
        from silva.yes_no_prompt import handle_camera_setup_command

        return handle_camera_setup_command(self, text)

    assistant_cls._check_todo_nags = _check_todo_nags
    assistant_cls._check_news_briefing = _check_news_briefing
    assistant_cls._handle_news_flow = _handle_news_flow
    assistant_cls._offer_plugged_in_camera = _offer_plugged_in_camera
    assistant_cls._handle_camera_setup_flow = _handle_camera_setup_flow
    assistant_cls._handle_camera_setup_command = _handle_camera_setup_command
    rebound += 8

    unwrapped = _unwrap_handle_input(assistant_cls)
    assistant_cls._silva_base_handle_input = unwrapped

    def _handle_input(self, text: str, *, _phrase_retry: bool = False) -> bool:
        from silva.conversation.learned_phrases import repair_stt_words
        from silva.stt_fillers import should_ignore_movement_uncertainty

        if getattr(self, "_skip_phrase_audio", False):
            self._skip_phrase_audio = False
            self._last_audio = None
        repaired_text = repair_stt_words(text)
        if repaired_text != text:
            log_info(f"Speech word repair: {text[:120]} -> {repaired_text[:120]}")
            text = repaired_text
        # Hearing coach (same call as in assistant._handle_input): confirmed mishear fixes and "no, I said ..."
        try:
            from silva.conversation import hearing_coach

            done, text = hearing_coach.gate(self, text, _phrase_retry)
            if done:
                return True
        except Exception as exc:
            log_error("Hearing coach failed", exc=exc)
        from silva.commands.say_ways import command_wording

        worded = command_wording(text)
        if worded != text:
            log_info(f"Command wording: {text[:120]} -> {worded[:120]}")
            text = worded

        if should_ignore_movement_uncertainty(
            text,
            receding_audio=bool(getattr(self, "_last_input_receding", False)),
        ):
            log_info(f"Ignored thinking/mic-movement speech: {text[:120]}")
            return True

        # Lines the recognizer was unsure of that would open/close/delete/send something:
        # repeat them back and wait for yes or no before acting.
        try:
            from silva.conversation.voice_confirm import handle as confirm_unsure_voice

            if confirm_unsure_voice(self, text):
                return True
        except Exception as exc:
            log_error("Voice confirm check failed", exc=exc)

        # Coding comes first: "stop coding" always stops (even mid-answer), "stop" cancels an
        # answer still thinking, and "next" / "undo that" reach a walkthrough.
        try:
            from silva.commands.coding_tutor import handle_early_coding_speech

            if handle_early_coding_speech(self, text):
                return True
        except Exception as exc:
            log_error("Coding early check failed", exc=exc)

        from silva.commands.crash_report_handler import handle_crash_report_speech
        from silva.commands.help_handler import handle_help_speech
        from silva.commands.location_handler import handle_location_speech
        from silva.commands.pronunciation_handler import handle_pronunciation_speech
        from silva.commands.system_panel_commands import handle_system_panel_speech
        from silva.commands.update_handler import handle_update_speech
        from silva.yes_no_prompt import dispatch as dispatch_yes_no

        if text:
            from silva.dev.screen_monitor import stop_video_watch
            from silva.gui.display_manager import close_all
            from silva.interrupt import is_interrupt_command
            from silva.interrupt_listen import interrupt_now

            if is_interrupt_command(text):
                queue = getattr(self, "_parallel_queue", None)
                pending = getattr(self, "_pending_readbacks", None)
                active = bool(
                    getattr(self, "_speaking", False)
                    or getattr(self, "_parallel_command_active", False)
                    or pending
                    or (queue is not None and not queue.empty())
                )
                interrupt_now("input", command=text, tts=getattr(self, "_tts", None))
                if active:
                    close_all()
                    lock = getattr(self, "_followup_lock", None)
                    if lock is not None and pending is not None:
                        with lock:
                            pending.clear()
                    if queue is not None:
                        while True:
                            try:
                                queue.get_nowait()
                            except Exception:
                                break
                for _ in range(40):
                    if not getattr(self, "_speaking", False):
                        break
                    time.sleep(0.02)
                if getattr(self, "_speaking", False):
                    tts = getattr(self, "_tts", None)
                    if tts is not None:
                        try:
                            tts.stop()
                        except Exception:
                            pass
                    self._speaking = False
                lock = getattr(self, "_followup_lock", None)
                if lock is not None and pending is not None:
                    with lock:
                        pending.clear()
                user_getter = getattr(self, "_user_id", None)
                user_id = user_getter() if callable(user_getter) else "guest"
                stop_video_watch(user_id)
                try:
                    from silva.planner.screen_refs import stop_screen_watch

                    stop_screen_watch(quiet=True)
                except Exception:
                    pass
                self.say(getattr(self, "STOPPED_MESSAGE", "Stopped."), immediate=True)
                return True
        if text:
            from silva.conversation.correction_repair import (
                handle_correction_repair,
                handle_exact_repeat,
            )

            if handle_exact_repeat(self, text):
                return True
            if handle_correction_repair(self, text):
                return True
        if text:
            from silva.commands.recordings_handler import handle_recordings_speech

            if handle_recordings_speech(self, text):
                return True
            from silva.commands.holiday_handler import handle_holiday_speech

            if handle_holiday_speech(self, text):
                return True
        if text:
            from silva.close_phrases import is_close_command
            from silva.conversation.attitude import handle_attitude_speech, note_user_text
            from silva.conversation.complete_sentence import should_ignore_after_interruption
            from silva.conversation.crosschat_memory import handle_crosschat_speech, observe_speech
            from silva.conversation.echo_guard import evaluate_input
            from silva.conversation.learned_phrases import handle_learned_speech
            from silva.conversation.safety import handle_safety_speech
            from silva.conversation.speech_policy import handle_speech_policy_speech
            from silva.dev.code_assist import handle_code_assist_speech
            from silva.dev.future_tasks import handle_future_task_speech
            from silva.dev.screen_monitor import handle_screen_monitor_speech
            from silva.dev.stream_deck import handle_stream_deck_speech
            from silva.dev.team_updates import handle_team_update_speech

            if not is_close_command(text) and should_ignore_after_interruption(
                text,
                interrupted_at=float(getattr(self, "_last_interruption_at", 0.0) or 0.0),
            ):
                log_info(f"Ignored incomplete speech after interruption: {text[:120]}")
                return True

            echo_decision = evaluate_input(text)

            if echo_decision == "self_echo":
                log_info(f"Ignored Silva's own speaker echo: {text[:120]}")
                return True
            # Learns your style every line; handles "you should have said ..." and the like.
            try:
                from silva.conversation.natural_voice import handle_natural_learning_speech

                if handle_natural_learning_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Natural voice learning failed", exc=exc)
            if handle_safety_speech(self, text):
                return True
            if handle_speech_policy_speech(self, text):
                return True
            if handle_future_task_speech(self, text):
                return True
            if handle_team_update_speech(self, text):
                return True
            if handle_code_assist_speech(self, text):
                return True
            # Coding tutor (local Ollama). Same spot as in assistant._handle_input:
            # this file keeps its own copy of the routing, so both must be updated.
            try:
                from silva.commands.coding_tutor import handle_coding_tutor_speech

                if handle_coding_tutor_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Coding tutor failed", exc=exc)
            if handle_stream_deck_speech(self, text):
                return True
            from silva.avatar.vroid_model import handle_vroid_speech

            if handle_vroid_speech(self, text):
                return True
            if handle_screen_monitor_speech(self, text):
                return True
            if handle_crosschat_speech(self, text):
                return True
            from silva.conversation.thinking import handle_emotion_access_speech

            if handle_emotion_access_speech(self, text):
                return True
            if handle_attitude_speech(self, text):
                return True
            if getattr(self, "_silva_last_tone_text", "") != text:
                getter = getattr(self, "_user_id", None)
                user_id = getter() if callable(getter) else "guest"
                note_user_text(user_id, text, audio=getattr(self, "_last_audio", None))
                observe_speech(text, user_id=user_id)
                try:
                    from silva.conversation.memory_knowledge import observe_user_line

                    observe_user_line(user_id, text)
                    try:
                        from silva.conversation.memory_knowledge import log_entry

                        log_entry(user_id, "conversation", text)
                    except Exception:
                        pass
                except Exception:
                    pass
                try:
                    from silva.commands.intent import is_action_command
                    from silva.conversation import is_conversational_utterance
                    from silva.conversation.conversation_speech import mark_conversation_turn

                    if not is_action_command(text) and is_conversational_utterance(text):
                        mark_conversation_turn(user_id)
                except Exception:
                    pass
                self._silva_last_tone_text = text
        if text:
            from silva.users.guest_demo import handle_guest_demo_speech
            from silva.users.manager import get_active_user

            if handle_guest_demo_speech(self, text, get_active_user()):
                return True
        if text:
            from silva.wake import is_sleep_command, is_wake_command

            if not getattr(self, "_asleep", False) and is_wake_command(text):
                log_info(f"Already awake; acknowledged wake phrase: {text[:120]}")
                from silva.sleep_prompts import speak_wake_line
                from silva.users.greetings import already_awake_line

                speak_wake_line(self, already_awake_line())
                return True
            if is_sleep_command(text):
                self._pending_transition_text = text
                from silva.sleep_prompts import speak_sleep_line

                speak_sleep_line(self, getattr(self, "SLEEP_MESSAGE", "Going to sleep. Say wake up Silva to wake me."))
                # quiet=True so an older _enter_sleep does not speak again on this thread.
                self._enter_sleep(quiet=True)
                return True
            from silva.room_speech import check_turn as check_room_turn

            room_check = check_room_turn(self, text, getattr(self, "_last_audio", None))
            if room_check.decision == "hold":
                log_info("Held reply until the room is clear")
                return True
            if room_check.decision == "reply":
                self.say(room_check.reply, interruptible=False)
                return True
        if text:
            # Audio settings: mic, speakers, gain, voice volume ("open the audio panel", "set mic gain to 150")
            try:
                from silva.commands.audio_panel_handler import handle_audio_panel_speech

                if handle_audio_panel_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Audio settings check failed", exc=exc)
            # Home hub: devices on your network ("open the home hub", "find new devices", "turn on the desk lamp")
            try:
                from silva.commands.home_handler import handle_home_speech

                if handle_home_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Home hub check failed", exc=exc)
            # Projects on Silva's screen ("start a project to build a catapult", "show the design", "make the base wider")
            try:
                from silva.commands.projects_handler import handle_projects_speech

                if handle_projects_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Projects check failed", exc=exc)
            # Live subtitles for whatever is playing ("turn on subtitles", "translate what they're saying")
            try:
                from silva.commands.subtitles_handler import handle_subtitles_speech

                if handle_subtitles_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Subtitles check failed", exc=exc)
            # A plain math problem ("what is 190 - 125") goes to math before any lookup can
            # mistake a number for something else (like the "Fw 190" plane).
            try:
                from silva.commands.math_phrases import is_clear_math
                from silva.users.manager import get_active_user

                if is_clear_math(text) and self._handle_math_command(text, get_active_user() or {}):
                    return True
            except Exception as exc:
                log_error("Math early check failed", exc=exc)
        if text:
            try:
                from silva.commands.cost_board_handler import handle_cost_board_speech

                if handle_cost_board_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Cost board failed", exc=exc)
        if text:
            try:
                from silva.commands.error_report import handle_error_report_speech

                if handle_error_report_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Error report failed", exc=exc)
        if text and handle_crash_report_speech(self, text):

            return True
        if text:
            try:
                from silva.commands.light_handler import handle_light_speech

                if handle_light_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Screen lights failed", exc=exc)
            try:  # "what are you doing right now?" -> what she's really busy with
                from silva.commands.activity import handle_activity_speech

                if handle_activity_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Activity answer failed", exc=exc)
            try:
                from silva.commands.planner_handler import handle_planner_speech

                if handle_planner_speech(self, text):
                    return True
            except Exception as exc:
                log_error("Planner command failed", exc=exc)
            try:
                from silva.commands.recipe_phrases import match_recipe_speech
                from silva.commands.recipe_handler import handle_recipe_speech

                recipe_speech = match_recipe_speech(text)
                if recipe_speech is not None and handle_recipe_speech(self, text, recipe_speech):
                    return True
            except Exception as exc:
                log_error("Recipe organizer failed", exc=exc)
                try:
                    from silva.crash_record import record_command_error

                    record_command_error(exc)
                except Exception:
                    pass
        if text:
            try:
                from silva.users.manager import get_active_user

                if handle_system_panel_speech(self, text, get_active_user()):
                    return True
            except Exception as exc:
                log_error("System Panel voice command failed", exc=exc)
        if text and handle_help_speech(self, text):
            return True
        if text:
            try:
                from silva.commands.live_chat_commands import handle_live_chat_speech
                from silva.users.manager import get_active_user

                if handle_live_chat_speech(self, text, get_active_user()):
                    return True
            except Exception as exc:
                log_error("Live chat speech command failed", exc=exc)
        if text and handle_pronunciation_speech(self, text):
            return True
        if text and handle_location_speech(self, text):
            return True
        if text and handle_update_speech(self, text):
            return True
        if text and dispatch_yes_no(self, text):
            return True
        if text:
            try:
                from silva.commands.live_features import dispatch_live_features

                if dispatch_live_features(self, text):
                    return True
            except Exception as exc:
                log_error("Live feature dispatch failed", exc=exc)
        if text and handle_learned_speech(self, text):
            return True
        if text:
            from silva.commands.wiki_guide import handle_guide_control, is_guide_tell
            from silva.users.manager import get_active_user

            if is_guide_tell(text):
                user = get_active_user()
                guide_line = handle_guide_control(str(user.get("id") or "owner"), text)
                if guide_line:
                    self.say(guide_line, interruptible=True)
                    return True
        return unwrapped(self, text, _phrase_retry=_phrase_retry)

    def _guarded_handle_input(self, text: str, *, _phrase_retry: bool = False) -> bool:
        self._answering_user = True
        try:
            try:  # your own words she learned, and replies you taught her
                from silva.memory import learning

                taught = learning.reply_for(text)
                if taught:
                    self.say(taught, interruptible=True)
                    return True
                text = learning.rewrite(text)
            except Exception:
                pass
            asked_at = time.time()
            result = _handle_input(self, text, _phrase_retry=_phrase_retry)
            try:  # did you just say it another way, or correct her? she asks once if she should learn it
                from silva.memory import learning

                chat = float(getattr(self, "_last_chat_at", 0.0) or 0.0) >= asked_at
                proposal = learning.observe(text, chat=chat)
                # counts toward the skill it used (and notices a "what?" after her last line)
                proposal = learning.note_handled(text, bool(result) and not chat) or proposal
                if chat and proposal is None:  # a question she couldn't answer, a third time: offer a skill
                    from silva.memory import skill_forge

                    proposal = skill_forge.notice_unanswered(text)
                if chat:  # something you asked her to DO that she couldn't: twice -> her wishlist
                    from silva.memory import wishlist

                    wishlist.consider(text)
                if proposal:
                    learning._ask(proposal)
                    self.say(learning.say_proposal(proposal), interruptible=True)
            except Exception:
                pass
            return result
        finally:
            self._answering_user = False

    _guarded_handle_input._silva_is_input_wrap = True
    _guarded_handle_input.__wrapped__ = unwrapped
    assistant_cls._handle_input = _guarded_handle_input
    assistant_cls._silva_live_input_wrap = True
    assistant_cls._silva_live_input_wrap_version = 41

    if not getattr(assistant_cls, "_silva_chat_mark_wrap", False):
        marked_say_conversation = getattr(assistant_cls, "_say_conversation", None)
        if marked_say_conversation is not None:

            def _say_conversation_marked(self, *args, **kwargs):
                self._last_chat_at = time.time()  # this line went to small talk (not understood as a command)
                return marked_say_conversation(self, *args, **kwargs)

            assistant_cls._say_conversation = _say_conversation_marked
            assistant_cls._silva_chat_mark_wrap = True
            rebound += 1

    if not getattr(assistant_cls, "_silva_conversation_tone_wrap", False):
        original_say_conversation = getattr(assistant_cls, "_say_conversation", None)
        if original_say_conversation is not None:

            def _say_conversation(self, text: str, user_text: str, *, category: str | None = None):
                from silva.conversation.attitude import note_user_text

                getter = getattr(self, "_user_id", None)
                user_id = getter() if callable(getter) else "guest"
                note_user_text(user_id, user_text, audio=getattr(self, "_last_audio", None))
                return original_say_conversation(self, text, user_text, category=category)

            assistant_cls._say_conversation = _say_conversation
            assistant_cls._silva_conversation_tone_wrap = True
            rebound += 1

    rebound += _patch_skip_reload_modules()
    try:
        from silva.conversation.talking_head import install_on_class, reschedule_self_talk_after_hooks

        # Rebind on every update so one-line self-talk loads without a restart.
        install_on_class(assistant_cls)
        reschedule_self_talk_after_hooks()
    except Exception as exc:
        log_error("Talking head hook failed", exc=exc)

    rebound += _wrap_game_library_watch(assistant_cls)
    rebound += _wrap_assistant_say(assistant_cls)
    rebound += _wrap_wake_speech(assistant_cls)
    rebound += _wrap_update_scan_speech(assistant_cls)
    rebound += _wrap_silent_update_scan(assistant_cls)
    _install_display_shutdown_guard()
    _start_silva_screen(assistant_cls)
    log_info(
        f"Live runtime hooks installed ({rebound} bindings, {len(reloaded)} command modules refreshed)."
    )
    return True


def _start_silva_screen(assistant_cls) -> None:
    """Open Silva's main screen after an update too (it's new), using the running Silva."""
    try:  # graphics card use is off by default: let go of any model left in graphics memory
        from silva import gpu_policy

        gpu_policy.release_in_background()
    except Exception:
        pass
    try:
        from silva import screen_link

        if screen_link.screen_running() or not screen_link.enabled():
            return
        assistant = None
        try:
            from silva.conversation.talking_head import _registered_assistant

            assistant = _registered_assistant()
        except Exception:
            assistant = None
        if assistant is None:
            import gc

            assistant = next((o for o in gc.get_objects() if isinstance(o, assistant_cls)), None)
        if assistant is not None and not getattr(assistant, "_stop_requested", False):
            screen_link.start(assistant)
    except Exception as exc:
        log_error("Silva screen did not start", exc=exc)


def _wrap_game_library_watch(assistant_cls) -> int:
    """The game script waits until you ask. It does not scan or speak on the timer."""

    def _watch_playing_game(self) -> None:
        return

    assistant_cls._watch_playing_game = _watch_playing_game
    return 1


def _wrap_wake_speech(assistant_cls) -> int:
    """The running wake method stays loaded, so speak the name from here."""
    current = getattr(assistant_cls, "_wake_up", None)
    if current is None or getattr(current, "_silva_wake_speak_wrap", 0) >= 1:
        return 0

    def _wake_up(self, *, source: str, silent: bool = False) -> None:
        current(self, source=source, silent=True)
        self._asleep = False
        from silva.sleep_prompts import speak_wake_line
        from silva.users.greetings import wake_greeting_for_user

        speak_wake_line(self, wake_greeting_for_user())

    _wake_up._silva_wake_speak_wrap = 1
    assistant_cls._wake_up = _wake_up
    return 1


def _wrap_assistant_say(assistant_cls) -> int:
    current = getattr(assistant_cls, "say", None)
    if current is None:
        return 0
    if getattr(assistant_cls, "_silva_say_original", None) is None:
        assistant_cls._silva_say_original = current
    if getattr(current, "_silva_speech_queue_wrap", 0) >= 1:
        return 0
    original = assistant_cls._silva_say_original

    def say(self, text: str, **kwargs):
        from silva.commands.speech_queue import deliver_speech

        return deliver_speech(self, text, _speak=original, **kwargs)

    say._silva_conv_say_wrap = True
    say._silva_speech_queue_wrap = 1
    assistant_cls.say = say
    return 1


def _wrap_update_scan_speech(assistant_cls) -> int:
    current = getattr(assistant_cls, "_handle_update_scan_result", None)
    if current is None or getattr(current, "_silva_conv_update_wrap", False):
        return 0

    def _handle_update_scan_result(self, scan):
        from silva.conversation.conversation_speech import is_in_conversation, should_speak_during_chat
        from silva.dev.auto_update import spoken_change_summary

        user_getter = getattr(self, "_user_id", None)
        uid = user_getter() if callable(user_getter) else "guest"
        if is_in_conversation(uid):
            summary = spoken_change_summary(scan)
            if not should_speak_during_chat(self, summary):
                return
        return current(self, scan)

    _handle_update_scan_result._silva_conv_update_wrap = True
    assistant_cls._handle_update_scan_result = _handle_update_scan_result
    return 1


def _wrap_silent_update_scan(assistant_cls) -> int:
    current = getattr(assistant_cls, "_handle_silent_update_scan", None)
    if current is None or getattr(current, "_silva_silent_wish_wrap", False):
        return 0

    def _handle_silent_update_scan(self, scan):
        current(self, scan)
        try:
            from silva.conversation.feature_wishes import check_against_update

            changes = list(getattr(scan, "changes", None) or [])
            check_against_update(changelog=changes, files=changes)
        except Exception:
            pass

    _handle_silent_update_scan._silva_silent_wish_wrap = True
    assistant_cls._handle_silent_update_scan = _handle_silent_update_scan
    return 1


def safe_install_runtime_hooks(*, force: bool = False) -> None:
    try:
        install_runtime_hooks(force=force)
    except Exception as exc:
        log_error("Live runtime hooks failed", exc=exc)
