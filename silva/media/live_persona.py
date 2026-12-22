"""Live-persona bridge: silent camera presence + profile recognition tied to conversation.

All camera access is silent (no camera app window, no UI overlay) so it never
fights Elgato Hub / OBS while streaming.  Replies are spoken through the
assistant's normal TTS path (``assistant.say``), never the fallback.

Profile rules:
  * The enrolled profile picture / face is the primary recognition feature.
  * If another enrolled person is in the frame while the owner (Kevin) is not,
    owner features and the panel stay locked until the owner comes back into
    frame -- even if the assistant hears the owner's voice.
  * The owner can say "the camera is having issues" to switch to voice-only
    detection (must be close to the mic), or "I'm just showing some people what
    it's like to use it" to allow guests to view without taking over the profile.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from silva.config import load_config
from silva.logger import log_error, log_info

try:  # silent background peek -- no camera app window
    from silva.media.silent_observer import peek_user_presence
except Exception:  # pragma: no cover - media unavailable
    def peek_user_presence(*, camera_index: int | None = None) -> str:  # type: ignore
        return "unavailable"

try:
    from silva.media.camera import cameras_connected, capture_single_frame
except Exception:  # pragma: no cover - media unavailable
    def cameras_connected() -> bool:  # type: ignore
        return False

    def capture_single_frame(*, index: int | None = None, wait_for_plugin: bool = True):  # type: ignore
        return None

try:
    from silva.users.face_id import recognize_enrolled_face, has_face_enrolled
    from silva.users.manager import get_active_user, get_owner, identify_and_set_active, is_owner, list_users
    from silva.users.profile_image import has_profile_image
except Exception:  # pragma: no cover - users unavailable
    def get_active_user() -> dict:  # type: ignore
        return {}

    def get_owner() -> dict:  # type: ignore
        return {}

    def identify_and_set_active(user_id: str) -> None:  # type: ignore
        return None

    def is_owner(user: dict) -> bool:  # type: ignore
        return False

    def list_users():  # type: ignore
        return []

    def has_face_enrolled(user_id: str) -> bool:  # type: ignore
        return False

    def has_profile_image(user_id: str) -> bool:  # type: ignore
        return False

    def recognize_enrolled_face(frame):  # type: ignore
        return None

_CONFIG_KEY = "live_persona_enabled"
_VOICE_ONLY_KEY = "camera_voice_only"
_PEEK_INTERVAL = 3.0  # seconds -- keep camera use light on CPU/GPH


class LivePersona:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._presence_cache: tuple[float, str] = (0.0, "unavailable")
        self._frame_cache: tuple[float, object] = (0.0, None)
        # Per-assistant session state.
        self._voice_only: dict[int, bool] = {}
        self._viewing: dict[int, bool] = {}
        self._last_seen_user: dict[int, Optional[str]] = {}

    # ------------------------------------------------------------------ config
    def _enabled(self) -> bool:
        return bool(load_config().get(_CONFIG_KEY, True))

    def _session_id(self, assistant) -> int:
        return id(assistant)

    # ---------------------------------------------------------------- presence
    def presence(self, assistant, *, force: bool = False) -> str:
        """Silent presence: clear / absent / unavailable.  No camera app window."""
        if not self._enabled():
            return "unavailable"
        now = time.time()
        with self._lock:
            ts, value = self._presence_cache
            if not force and now - ts < _PEEK_INTERVAL and value != "unavailable":
                return value
        try:
            value = peek_user_presence()
        except Exception as exc:
            log_error("Silent presence peek failed", exc=exc)
            value = "unavailable"
        with self._lock:
            self._presence_cache = (now, value)
        return value

    def _frame(self, assistant, *, force: bool = False):
        now = time.time()
        with self._lock:
            ts, frame = self._frame_cache
            if not force and now - ts < _PEEK_INTERVAL and frame is not None:
                return frame
        frame = None
        try:
            if cameras_connected():
                frame = capture_single_frame(wait_for_plugin=False)
        except Exception as exc:
            log_error("Camera frame capture failed", exc=exc)
        with self._lock:
            self._frame_cache = (now, frame)
        return frame

    # ------------------------------------------------------------- recognition
    def recognize_present(self, assistant) -> Optional[dict]:
        """Return the enrolled user dict currently in the frame, or None."""
        if not self._enabled():
            return None
        if self.presence(assistant) != "clear":
            return None
        frame = self._frame(assistant)
        if frame is None:
            return None
        try:
            user = recognize_enrolled_face(frame)
        except Exception as exc:
            log_error("Face recognition failed", exc=exc)
            return None
        if user is None:
            return None
        user_id = str(user.get("id") or "")
        if user_id and not has_face_enrolled(user_id) and not has_profile_image(user_id):
            return None
        return user

    def active_user(self, assistant) -> dict:
        try:
            return get_active_user() or {}
        except Exception:
            return {}

    def owner(self, assistant) -> dict:
        try:
            return get_owner() or {}
        except Exception:
            return {}

    def _user_id(self, user: dict) -> str:
        return str((user or {}).get("id") or "")

    # ---------------------------------------------------------- profile switch
    def maybe_switch_profile(self, assistant) -> Optional[str]:
        """If a different enrolled person is in the frame, offer/switch profile.

        Returns a spoken line or None.  Owner switches automatically; guests
        require the owner to confirm.
        """
        if not self._enabled():
            return None
        user = self.recognize_present(assistant)
        if user is None:
            return None
        user_id = self._user_id(user)
        active = self.active_user(assistant)
        active_id = self._user_id(active)
        if user_id and user_id == active_id:
            self._last_seen_user[self._session_id(assistant)] = user_id
            return None
        owner = self.owner(assistant)
        owner_id = self._user_id(owner)
        name = str(user.get("name") or user_id)
        if is_owner(user) or user_id == owner_id:
            # Owner is back in frame: take their profile silently.
            try:
                identify_and_set_active(user_id)
            except Exception:
                pass
            self._last_seen_user[self._session_id(assistant)] = user_id
            return f"Welcome back, {name}. I've switched to your profile."
        # A guest is in frame while someone else is active.  Only the owner can
        # approve a profile switch, and only if the owner is present or speaking
        # up close in voice-only mode.
        if owner_id and owner_id != active_id:
            return (
                f"I see {name} in the camera, but {name} isn't the active profile. "
                f"Say the owner's name to confirm a switch, or I'll keep the current profile."
            )
        self._last_seen_user[self._session_id(assistant)] = user_id
        return None

    # --------------------------------------------------------- owner feature gate
    def owner_features_allowed(self, assistant) -> bool:
        """Owner features stay locked when others are in frame and the owner is not."""
        if not self._enabled():
            return True
        if self._voice_only.get(self._session_id(assistant), False):
            return True
        active = self.active_user(assistant)
        if not is_owner(active):
            return True
        owner = self.owner(assistant)
        owner_id = self._user_id(owner)
        user = self.recognize_present(assistant)
        if user is None:
            return True
        if self._user_id(user) == owner_id:
            self._last_seen_user[self._session_id(assistant)] = owner_id
            return True
        # Someone who isn't the owner is in frame and the owner is not seen.
        return False

    # ---------------------------------------------------------------- voice commands
    def handle_voice_command(self, assistant, text: str) -> bool:
        """Handle camera/privacy voice commands.  Returns True if handled."""
        normalized = " ".join(str(text or "").lower().split())
        sid = self._session_id(assistant)
        if any(k in normalized for k in ("camera is having issues", "camera having issues", "camera issues")):
            self._voice_only[sid] = True
            self._viewing[sid] = False
            try:
                assistant.say(
                    "Camera detection is off. I'm listening by voice only -- stay close to the microphone.",
                    interruptible=False,
                )
            except Exception:
                pass
            return True
        if any(k in normalized for k in ("i'm just showing some people", "im just showing some people", "showing some people")):
            self._viewing[sid] = True
            try:
                assistant.say(
                    "Guests are welcome to watch. I'll keep the current profile active and won't switch anyone over.",
                    interruptible=False,
                )
            except Exception:
                pass
            return True
        if "use the camera" in normalized or "camera back on" in normalized:
            self._voice_only[sid] = False
            try:
                assistant.say("Camera detection is back on.", interruptible=False)
            except Exception:
                pass
            return True
        return False

    # ----------------------------------------------------------- conversation tie
    def comment_on_view(self, assistant) -> bool:
        """Speak (normal TTS) about who is in the live view right now."""
        if not self._enabled():
            return False
        presence = self.presence(assistant)
        active = self.active_user(assistant)
        active_name = str(active.get("name") or "you")
        if presence == "absent":
            msg = "The view is clear -- no one is in the frame right now."
        elif presence == "unavailable":
            msg = "I can't see the camera view right now."
        else:
            user = self.recognize_present(assistant)
            if user is None:
                msg = f"I see someone in the frame, but the active profile is {active_name}."
            else:
                name = str(user.get("name") or "someone")
                same = self._user_id(user) == self._user_id(active)
                if same:
                    msg = f"{active_name} is in the frame, on your profile."
                else:
                    msg = f"I see {name} in the frame; the active profile is still {active_name}."
        try:
            assistant.say(msg, interruptible=False)
        except Exception:
            return False
        return True

    def voice_only(self, assistant) -> bool:
        return bool(self._voice_only.get(self._session_id(assistant), False))

    def viewing(self, assistant) -> bool:
        return bool(self._viewing.get(self._session_id(assistant), False))


live_persona = LivePersona()
