"""Assistant-facing measurement command helpers."""

from __future__ import annotations

from silva.commands.measurement import capture_and_measure, format_measurement
from silva.commands.measurement_phrases import match_measurement_speech
from silva.history_store import get_recent_measurements, record_measurement


def _describe_capture(result, *, focus: str, user_id: str, query: str = "") -> str:
    import cv2

    from silva.commands.scene_look import describe_scene, open_reference_picker, save_holding_zoom

    frame = cv2.imread(str(result.image_path or "")) if result.image_path else None
    if frame is None:
        return format_measurement(result)
    try:
        from silva.users.face_id import note_camera_frame

        note_camera_frame(frame)
    except Exception as exc:
        from silva.logger import log_error

        log_error("Face recognition on the camera picture failed", exc=exc)
    description = describe_scene(frame, focus=focus, query=query, user_id=user_id)
    zoom = save_holding_zoom(result.image_path) if focus == "holding" else ""
    if result.image_path:
        open_reference_picker(
            image_path=result.image_path,
            description=description,
            added_by=user_id,
            zoom_path=zoom,
        )
    if focus in {"holding", "looking"}:
        return description
    return (
        f"{description} I saved the picture and opened the whole frame so you can see it. "
        "Click a picture to look at it. "
        "Click a Google picture to bring it into this window. "
        "Type a name or say save the image as the name, then press Save this picture."
    )


def _camera_failure_reply(message: str) -> tuple[str, None]:
    lowered = message.lower()
    if "privacy settings" in lowered or "webcam not available" in lowered:
        from silva.gui.camera_privacy_guide import explain_and_show_camera_privacy

        return explain_and_show_camera_privacy(), None
    return message, None


def handle_measurement_speech(user_id: str, text: str) -> tuple[str | None, dict | None]:
    speech = match_measurement_speech(text)
    if speech is None:
        return None, None
    # "what do you see / what are you looking at": answer from her vision program (live tracking), not the old
    # one-off camera snapshot. The old way is only used if her vision can't look (no camera, not set up yet).
    if speech.action in ("describe", "camera_app") and getattr(speech, "source", "camera") == "camera" \
            and (getattr(speech, "focus", "") or "") != "measure":
        try:
            from silva.vision import eyes

            answer, ok = eyes.describe_now(text)
            if ok and answer:
                return answer, None
        except Exception:
            pass


    if speech.action == "recall":
        items = get_recent_measurements(user_id, limit=1)
        if not items:
            return "You have no saved measurements yet.", None
        last = items[0]
        return last.get("summary") or "I saved a measurement but have no details.", None

    if speech.action == "history":
        items = get_recent_measurements(user_id, limit=5)
        if not items:
            return "You have no measurement history yet.", None
        lines = ["Here are your recent measurements:"]
        for item in items:
            lines.append(f"- {item.get('summary', item.get('query', 'measurement'))}")
        return "\n".join(lines), None

    if speech.action == "locate":
        from silva.commands.scene_look import reveal_saved_image

        return reveal_saved_image(user_id), None

    if speech.action == "name":
        from silva.commands.scene_look import apply_reference_name

        return apply_reference_name(speech.query), None

    if speech.action == "describe_text":
        from silva.commands.scene_look import apply_reference_description

        return apply_reference_description(speech.query), None

    if speech.action == "open_description":
        from silva.commands.scene_look import open_reference_description

        return open_reference_description(), None

    if speech.action == "open_screenshot":
        from silva.commands.scene_look import open_latest_screenshot

        return open_latest_screenshot(), None

    if speech.action == "camera_app":
        try:
            from silva.commands.measurement import capture_for_scene

            result, note = capture_for_scene(query=speech.query)
        except RuntimeError as exc:
            return _camera_failure_reply(str(exc))
        except Exception as exc:
            return f"I could not retake the picture: {exc}", None
        summary = _describe_capture(result, focus="holding", user_id=user_id, query=speech.query)
        if note:
            summary = f"{note} {summary}"
        record_measurement(
            user_id,
            query=text,
            source="screen",
            summary=summary,
            width_px=result.width_px,
            height_px=result.height_px,
            width_mm=result.width_mm,
            height_mm=result.height_mm,
            confidence=result.confidence,
            image_path=result.image_path,
        )
        return summary, None

    if speech.action == "monitor":
        from silva.commands.scene_look import describe_monitors_for

        return describe_monitors_for(text), None

    if speech.action == "describe":
        try:
            if speech.source == "camera" and (speech.focus or "holding") == "holding":
                from silva.commands.measurement import capture_holding_view

                result, note = capture_holding_view(query=speech.query)
            elif speech.source == "camera":
                from silva.commands.measurement import capture_for_scene

                result, note = capture_for_scene(query=speech.query)
            else:
                result = capture_and_measure(source=speech.source, query=speech.query)
                note = ""
        except RuntimeError as exc:
            message = str(exc)
            if "privacy settings" in message.lower() or "webcam not available" in message.lower():
                from silva.gui.camera_privacy_guide import explain_and_show_camera_privacy

                return explain_and_show_camera_privacy(), None
            return message, None
        except Exception as exc:
            return f"I could not capture an image to look at: {exc}", None

        summary = _describe_capture(result, focus=speech.focus or "holding", user_id=user_id, query=speech.query)
        if note and (speech.focus or "holding") not in {"holding", "looking"}:
            summary = f"{note} {summary}"
        record_measurement(
            user_id,
            query=speech.query or text,
            source=speech.source,
            summary=summary,
            width_px=result.width_px,
            height_px=result.height_px,
            width_mm=result.width_mm,
            height_mm=result.height_mm,
            confidence=result.confidence,
            image_path=result.image_path,
        )
        return summary, None

    if speech.action == "measure":
        try:
            result = capture_and_measure(source=speech.source, query=speech.query)
        except RuntimeError as exc:
            message = str(exc)
            if "privacy settings" in message.lower() or "webcam not available" in message.lower():
                from silva.gui.camera_privacy_guide import explain_and_show_camera_privacy

                return explain_and_show_camera_privacy(), None
            return message, None
        except Exception as exc:
            return f"I could not capture an image to measure: {exc}", None

        summary = format_measurement(result)
        record_measurement(
            user_id,
            query=speech.query or text,
            source=speech.source,
            summary=summary,
            width_px=result.width_px,
            height_px=result.height_px,
            width_mm=result.width_mm,
            height_mm=result.height_mm,
            confidence=result.confidence,
            image_path=result.image_path,
        )
        return summary, None

    return None, None


def handle_live_vision_speech(text: str) -> tuple[str | None, dict | None]:
    from silva.commands.measurement_phrases import match_live_vision_speech

    action = match_live_vision_speech(text)
    if not action:
        return None, None
    from silva.media.live_vision import (
        live_vision_status,
        start_live_vision,
        stop_live_vision,
    )

    if action == "open_camera":
        from silva.gui.camera_app import show_camera_app

        if show_camera_app(managed_by_live_vision=False):
            return "Opening Silva's camera.", None
        return "I could not open Silva's camera window.", None
    if action == "close_camera":
        from silva.gui.camera_app import close_camera_app

        close_camera_app()
        return "Closed Silva's camera.", None
    if action == "start":
        started = start_live_vision()
        if started.get("started"):
            return "Live vision started. I'll track people and body landmarks.", None
        return "Live vision did not start.", None
    if action == "stop":
        stop_live_vision()
        return "Live vision stopped.", None
    state = live_vision_status()
    count = int(state.get("person_count") or 0)
    summary = str(state.get("summary") or "").strip()
    if count == 0:
        reply = "Live vision does not see anyone in the webcam."
    elif count == 1:
        reply = "Live vision sees one person."
    else:
        reply = f"Live vision sees {count} people."
    if summary:
        reply += " " + summary
    return reply, None
