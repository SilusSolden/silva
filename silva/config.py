import json
import os
import sys
import tempfile
from pathlib import Path


def running_under_tests() -> bool:
    """True when Silva's code is loaded by a test runner (unittest, pytest, VS Code)."""
    if os.environ.get("SILVA_TEST_MODE") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    if "pytest" in sys.modules or "_pytest" in sys.modules:
        return True
    argv0 = (sys.argv[0] if sys.argv else "").replace("\\", "/").lower()
    if "unittest" in argv0 or "pytest" in argv0 or "visualstudio_py_testlauncher" in argv0:
        return True
    main_spec = getattr(sys.modules.get("__main__"), "__spec__", None)
    if main_spec is not None and str(main_spec.name).split(".")[0] in {"unittest", "pytest"}:
        return True
    script = Path(argv0)
    return script.name.startswith("test_") and script.parent.name == "tests"


def _pick_config_dir() -> Path:
    """Where Silva keeps settings, memory and logs.

    Normal runs use ~/.silva. Test runs get a throwaway folder so tests can
    never write fake appointments, pronunciations or blocked phrases into
    your real Silva memory. SILVA_HOME overrides both.
    """
    override = os.environ.get("SILVA_HOME", "").strip()
    if override:
        return Path(override)
    if running_under_tests():
        folder = Path(tempfile.gettempdir()) / f"silva-test-home-{os.getpid()}"
        os.environ["SILVA_HOME"] = str(folder)  # child processes stay isolated too
        os.environ["SILVA_TEST_MODE"] = "1"
        return folder
    return Path.home() / ".silva"


CONFIG_DIR = _pick_config_dir()
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    "city": "",
    "latitude": None,
    "longitude": None,
    "tts_rate": 170,
    "TTS_MODE": "auto",
    "tts_volume": 0.65,
    "voice_index": 1,
    "camera_index": None,
    "live_vision_enabled": False,
    "live_vision_camera_index": None,
    "live_vision_camera_app_enabled": True,
    "live_vision_model": "llava",
    "live_vision_ollama_url": "http://localhost:11434",
    "live_vision_summary_interval_seconds": 5,
    "live_vision_status_delay_seconds": 2,
    "live_vision_max_fps": 8,
    "live_vision_mediapipe_enabled": True,
    "live_vision_tts_enabled": True,
    "auto_unmute": True,
    "auto_boost_system_volume": False,
    "system_volume_cap": 0.65,
    "use_saved_location": True,
    "offline_geolocation_module": "",
    "weather_popup_enabled": True,
    "weather_popup_duration": 12,
    "weather_popup_place": "primary",
    "weather_popup_places": [],
    "weather_popup_nodes": [],
    "weather_popup_callers": [],
    "weather_correction_hours": 6,
    "weather_background_poll_enabled": True,
    "weather_poll_interval_minutes": 10,
    "weather_startup_grace_seconds": 90,
    "daily_routine_wake_grace_seconds": 300,
    "weather_scheduled_display_enabled": True,
    "weather_morning_display_start_hour": 8,
    "weather_morning_display_end_hour": 9,
    "weather_morning_display_interval_minutes": 30,
    "weather_noon_display_hour": 12,
    "weather_evening_display_hour": 21,
    "weather_alert_poll_enabled": True,
    "weather_alert_poll_interval_minutes": 5,
    "weather_alert_popup_duration": 30,
    "weather_forecast_days": 7,
    "weather_forecast_display_minutes": 3,
    "background_task_interval_seconds": 1.0,
    "background_mode_enabled": True,
    "keep_alive_enabled": True,
    "background_hide_console": False,
    "stt_background_poll_timeout": 0.4,
    "news_briefing_enabled": True,
    "news_briefing_manual_only": True,
    "news_briefing_daily_hour": 7,
    "news_briefing_display_minutes": 3,
    "wikipedia_speech_chars": 720,
    "knowledge_data_drive": "",
    "reference_image_path": "",
    "reference_images_auto_scan_downloads": False,
    "image_generator_enabled": True,
    "image_generator_backend": "auto",
    "image_generator_max_size": 640,
    "image_generator_model": "stabilityai/sd-turbo",
    "image_generator_model_cache": "",
    "image_generator_gpu_size": 512,
    "image_generator_test_size": 256,
    "image_generator_steps": 4,
    "image_generator_test_steps": 1,
    "image_generator_guidance": 0.0,
    "image_generator_edit_strength": 0.35,
    "image_generator_min_free_vram_gb": 4.0,
    "image_generator_gpu_queue_limit": 1,
    "image_generator_gpu_timeout_seconds": 180,
    "image_generator_test_timeout_seconds": 600,
    "image_generator_allow_cpu_model": False,
    "image_generator_timeout_seconds": 20,
    "image_generator_queue_limit": 4,
    "image_generator_min_ram_gb": 1.5,
    "image_generator_cpu_max": 80.0,
    "image_generator_auto_open": True,
    "family_safe_mode": False,
    "speaker_safe_mode": False,
    "speaker_self_echo_guard": True,
    "interruption_complete_sentence_enabled": True,
    "unfiltered_replies_enabled": True,
    "age_verification_enabled": True,
    "age_verification_attempts": 3,
    "age_verification_band_years": 10,
    "age_verification_estimator_module": "",
    "age_verification_use_voice": False,
    "future_room_listening_enabled": False,
    "wake_phrases": [],
    "sleep_phrases": [],
    "wake_voice_attempts": 3,
    "wake_confirm_timeout_seconds": 15,
    "interrupt_min_chars": 1,
    "interrupt_bar_enabled": True,
    "interrupt_bar_min_lines": 5,
    "interrupt_bar_min_chars": 550,
    "interrupt_bar_chars_per_line": 52,
    "interrupt_bar_delay_seconds": 4.0,
    "interrupt_bar_width": 300,
    "interrupt_bar_height": 54,
    "interrupt_phrases": [],
    "stt_pause_threshold": 1.8,
    "stt_phrase_threshold": 0.2,
    "stt_non_speaking_duration": 0.6,
    "stt_listen_timeout": 3.0,
    "stt_active_listen_timeout": 2.0,
    "stt_phrase_limit": 28.0,
    "stt_continuation_timeout": 8.0,
    "stt_continuation_phrase_limit": 16.0,
    "stt_profile_continuation_timeout": 6.0,
    "stt_command_pause_threshold": 1.8,
    "stt_command_non_speaking_duration": 0.6,
    "stt_phrase_completion": True,
    "speech_guard_enabled": True,
    "stt_energy_threshold": 50,
    "stt_movement_guard_enabled": True,
    "stt_movement_tail_seconds": 0.8,
    "stt_movement_drop_ratio": 0.35,
    "stt_movement_min_body_rms": 120.0,
    "stt_movement_recovery_enabled": True,
    "stt_movement_recovery_factor": 0.75,
    "stt_movement_recovery_min_energy": 100,
    "stt_quiet_retry_enabled": True,
    "stt_quiet_retry_rms": 700.0,
    "stt_quiet_retry_gain": 3.2,
    "stt_quiet_retry_confidence": 0.55,
    "detailed_web_skim_enabled": True,
    "unknown_information_wikipedia_fallback_enabled": True,
    "stt_dynamic_energy_ratio": 1.35,
    "stt_dynamic_energy_threshold": True,
    "stt_warmup_ambient_seconds": 0.35,
    "stt_quick_ambient_seconds": 0.0,
    "weather_startup_grace_seconds": 90,
    "tts_pronunciation_enabled": True,
    "tts_pronunciation_lookup_enabled": True,
    "stt_active_listen_timeout": 2.0,
    "stt_show_listening_each_cycle": False,
    "tts_post_mic_delay_seconds": 0.05,
    "tts_post_speak_delay_seconds": 0.35,
    "sms_alerts_enabled": True,
    "sms_dormant": False,
    "sms_startup_ping_enabled": True,
    "sms_weather_alerts_enabled": True,
    "sms_min_interval_seconds": 120,
    "protection_protocol_enabled_default": False,
    "protection_session_minutes": 45,
    "protection_face_match_threshold": 0.42,
    "protection_verification_digits": 8,
    "protection_verify_timeout_seconds": 300,
    "protection_sleep_alerts_enabled": True,
    "telegram_alerts_enabled": True,
    "conversation_cache_enabled": True,
    "router_cache_enabled": True,
    "stt_fast_listen": True,
    "stt_always_on_microphone": False,
    "stt_show_listening_prompt": False,
    "stt_reply_pause_threshold": 1.8,
    "stt_reply_non_speaking_duration": 0.6,
    "stt_conversational_pause_threshold": 1.8,
    "stt_conversational_non_speaking_duration": 0.6,
    "voice_match_threshold": 0.72,
    "voice_match_ambiguity_margin": 0.06,
    "permission_requests_per_week": 3,
    "voice_access_request_wait_days": 0,
    "face_scan_min_tier": 4,
    "face_match_threshold": 0.55,
    "max_owner_slots": 1,
    "owner_auto_profile_panel": True,
    "owner_auto_profile_panel_on_main": False,
    "main_owner_system": False,
    "bypass_security_on_main_system": True,
    "main_system_profile_popup_after_failures": 3,
    "universal_features": ["weather", "wikipedia", "bug_report", "cost_board"],
    "feature_request_warn_count": 4,
    "feature_request_block_count": 7,
    "update_help_request_cooldown_minutes": 10,
    "terminal_commands_enabled": True,
    "terminal_commands_show_banner": True,
    "terminal_update_button_enabled": True,
    "terminal_update_backup_enabled": True,
    "wake_listen_timeout_seconds": 2.0,
    "wake_smart_detection_enabled": True,
    "auto_update_enabled": True,
    "auto_update_check_on_startup": True,
    "auto_update_check_interval_minutes": 15,
    "auto_update_notify_desktop": True,
    "auto_update_skip_main_owner": True,
    "system_panel_owner_quick_update": True,
    "auto_update_run_tests_before_apply": False,
    "update_manifest_url": "",
    "update_requires_confirmation": True,
    "show_update_check_errors": False,
    "github_repository": "SilusSolden/silva",
    "github_issues_email": "SilusSolden@gmail.com",
    "phrase_recording_enabled": True,
    "phrase_match_threshold": 0.68,
    "typed_terminal_commands_enabled": True,
    "sleep_wake_only_enabled": True,
    "sleep_reminder_cooldown_seconds": 12,
    "sleep_reminder_speak": True,
    "sleep_idle_reminder_speak": False,
    "sleep_idle_reminder_print": False,
    "sleep_idle_reminder_minutes": 0,
    "sleep_tts_post_mic_delay_seconds": 0.05,
    "sleep_tts_post_speak_delay_seconds": 0.35,
    "wake_silent_when_busy": True,
    "wake_use_camera_peek": False,
    "silent_camera_peek_enabled": False,
    "room_voice_gating_enabled": True,
    "room_voice_gating_requires_camera_check": True,
    "room_voice_energy_threshold": 180.0,
    "room_voice_max_speakers": 5,
    "room_reply_with_others_enabled": False,
    "room_kids_check_wait_seconds": 8.0,
    "planner_enabled": True,
    "visual_guide_enabled": True,
    "visual_capture_video_seconds": 30,
    "visual_capture_fps": 2,
    "visual_guide_track_mouse": True,
    "visual_guide_video_for_games": True,
    "notes_type_fail_limit": 3,
    "device_auto_detect": True,
    "device_poll_seconds": 5.0,
    "allow_webcam_mic": False,
    "camera_wait_seconds": 6.0,
    "preferred_mic_hints": ["fifine", "am8"],
    "saved_camera_name": "",
    "approved_combo_cameras": [],
    "todo_nag_lead_minutes": 15,
    "todo_nag_early_seconds": 180,
    "todo_nag_due_seconds": 90,
    "perf_guard_enabled": True,
    "perf_system_cpu_max": 88.0,
    "perf_camera_process_cpu_max": 20.0,
    "perf_min_ram_gb": 1.0,
    "perf_max_frame_ms": 180.0,
    "crosschat_memory_enabled": True,
    "code_assist_enabled": True,
    "code_assist_admins_enabled": True,
    "screen_monitor_enabled": False,
    "screen_monitor_sleep_enabled": False,
    "screen_monitor_owner_approved": False,
    "screen_monitor_approved_by": "",
    "screen_monitor_capture_interval_seconds": 30,
    "screen_monitor_analyzer_command": "",
    "screen_monitor_video_style_command": "",
    "video_watch_enabled": True,
    "video_watch_capture_interval_seconds": 20,
    "stream_deck_enabled": True,
    "stream_deck_user_setup_enabled": True,
    "stream_deck_weather_tile_enabled": False,
    "video_editor_enabled": True,
    "blur_tool_enabled": True,
    "voice_library_enabled": True,
    "gui_monitor_choice": "",
}


def load_config() -> dict:
    """Read settings. A half-written or empty file must not crash speech or the mic."""
    if not CONFIG_FILE.exists():
        return DEFAULT_CONFIG.copy()
    try:
        raw = CONFIG_FILE.read_text(encoding="utf-8")
        if not raw.strip():
            return DEFAULT_CONFIG.copy()
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return DEFAULT_CONFIG.copy()
    if not isinstance(data, dict):
        return DEFAULT_CONFIG.copy()
    return {**DEFAULT_CONFIG, **data}


def save_config(config: dict) -> None:
    """Write settings to a temp file, then replace, so readers never see an empty file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(config, indent=2), encoding="utf-8")
    temp.replace(CONFIG_FILE)
