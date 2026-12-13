"""Remembered model for VTube Studio. Owner, admins, and chat reps can let Silva occupy it."""

from __future__ import annotations

import json
import re
from pathlib import Path

from silva.config import CONFIG_DIR

STORE_FILE = CONFIG_DIR / "vroid_avatar.json"
_DEFAULT_PORT = 8001
_OLD_VMC_PORT = 39539

_FEATURE_KEYS = ("mouth", "blink", "mood", "gaze", "idle")

_OCCUPY_RE = re.compile(
    r"\b(?:occupy|take over|connect to|step into|use your|be in)\b.{0,48}\b(?:vtube(?: studio)?|vroid|avatar|model)\b"
    r"|\b(?:vtube(?: studio)?|vroid|avatar)\b.{0,32}\b(?:occupy|connect|yours|take over)\b"
    r"|\btake (?:the |your )?(?:vtube |vroid |avatar )?model\b",
    re.I,
)
_LEAVE_RE = re.compile(
    r"\b(?:leave|exit|stop occupying|get out of|disconnect)\b.{0,32}\b(?:vtube(?: studio)?|vroid|avatar|model)\b"
    r"|\bdisconnect (?:from )?(?:vtube(?: studio)?|vroid)\b",
    re.I,
)
_REMEMBER_RE = re.compile(
    r"\b(?:remember|save|set|use)\b.{0,40}\b(?:vtube(?: studio)?|vroid|avatar)\b.{0,24}\bmodel\b"
    r"|\bthis (?:vtube(?: studio)?|vroid|avatar) model is yours\b"
    r"|\bremember (?:this |the )?(?:vtube(?: studio)?|vroid|avatar)\b",
    re.I,
)
_CAN_CONNECT_RE = re.compile(
    r"\b(?:can|could|will) you\b.{0,48}\bconnect\b.{0,48}\b(?:vtube(?: studio)?|vroid)\b"
    r"|\bare you able to connect\b.{0,48}\b(?:vtube(?: studio)?|vroid)\b",
    re.I,
)
_YES_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|yea|sure|ok|okay|please|go ahead|do it|i do)\b",
    re.I,
)
_NO_RE = re.compile(
    r"^(?:no|nope|nah|not now|no thanks|dont|don't|do not)\b",
    re.I,
)
_STATUS_RE = re.compile(
    r"\b(?:what|which)\b.{0,24}\b(?:vtube(?: studio)?|vroid|avatar|model)\b"
    r"|\bare you (?:in|using|occupying|connected)\b.{0,32}\b(?:vtube(?: studio)?|vroid|avatar|model)\b"
    r"|\bconnected to (?:the )?(?:vtube(?: studio)?|vroid)\b"
    r"|^(?:the )?vtube studio(?: right now| please)?$",
    re.I,
)
_BACKGROUND_RE = re.compile(
    r"\b(?:run|stay|keep) (?:silva |me |it )?in the background\b"
    r"|\bno avatar\b"
    r"|\b(?:do not|don't|dont) use (?:the |my )?(?:model|vtube(?: studio)?|avatar)\b"
    r"|\bwithout (?:the |a )?model\b",
    re.I,
)
_CHOOSE_MODEL_RE = re.compile(
    r"\b(?:use|enable|set up|setup|turn on) (?:my )?(?:own )?(?:vtube(?: studio)?|avatar|model)\b"
    r"|\bmy own avatar\b"
    r"|\buse my model\b",
    re.I,
)
_ACCESS_RE = re.compile(
    r"\b(?:do you have|have you got|got) access to\b.{0,48}\bmodel\b"
    r"|\baccess to the model\b"
    r"|\bmodel that i (?:have|had) you\b"
    r"|\b(?:your own|own) (?:model|person|avatar)\b"
    r"|\bset you up\b.{0,48}\b(?:model|person)\b",
    re.I,
)
_FEATURE_RE = re.compile(
    r"\bavatar\b.{0,40}\b(mouth|blink|mood|gaze|idle)\b.{0,16}\b(on|off|enable|disable)\b"
    r"|\b(?:turn|switch)\s+(on|off)\s+(?:the\s+)?avatar\s+(mouth|blink|mood|gaze|idle)\b",
    re.I,
)
_PATH_RE = re.compile(r"([A-Za-z]:\\[^\s\"']+\.vrm)", re.I)


def _empty() -> dict:
    return {
        "model_path": "",
        "title": "Silva",
        "host": "127.0.0.1",
        "port": _DEFAULT_PORT,
        "vtube_token": "",
        "occupied": False,
        "features": {key: True for key in _FEATURE_KEYS},
    }


def load_avatar() -> dict:
    data = _empty()
    if STORE_FILE.exists():
        try:
            raw = json.loads(STORE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        if isinstance(raw, dict):
            data.update({key: raw[key] for key in data if key in raw and key != "features"})
            features = raw.get("features")
            if isinstance(features, dict):
                for key in _FEATURE_KEYS:
                    if key in features:
                        data["features"][key] = bool(features[key])
    if not str(data.get("model_path") or "").strip():
        found = discover_model_path()
        if found:
            data["model_path"] = found
    try:
        data["port"] = int(data.get("port") or _DEFAULT_PORT)
    except (TypeError, ValueError):
        data["port"] = _DEFAULT_PORT
    if data["port"] == _OLD_VMC_PORT:
        data["port"] = _DEFAULT_PORT
    data["vtube_token"] = str(data.get("vtube_token") or "")
    return data


def save_avatar(data: dict) -> None:
    STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def discover_model_path() -> str:
    folder = Path.home() / "Downloads"
    if not folder.exists():
        return ""
    found = [path for path in folder.glob("*.vrm") if path.is_file()]
    if not found:
        return ""
    found.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return str(found[0])


def feature_enabled(name: str, data: dict | None = None) -> bool:
    avatar = data if data is not None else load_avatar()
    features = avatar.get("features") if isinstance(avatar.get("features"), dict) else {}
    return bool(features.get(name, True))


def set_feature(name: str, enabled: bool) -> dict:
    avatar = load_avatar()
    features = dict(avatar.get("features") or {})
    features[name] = bool(enabled)
    avatar["features"] = features
    save_avatar(avatar)
    return avatar


def remember_model(path: str, *, title: str = "Silva") -> dict:
    avatar = load_avatar()
    cleaned = str(path or "").strip().strip('"')
    if cleaned:
        avatar["model_path"] = cleaned
    if title:
        avatar["title"] = title
    save_avatar(avatar)
    return avatar


def set_occupied(occupied: bool) -> dict:
    avatar = load_avatar()
    avatar["occupied"] = bool(occupied)
    if occupied and not str(avatar.get("model_path") or "").strip():
        found = discover_model_path()
        if found:
            avatar["model_path"] = found
    save_avatar(avatar)
    return avatar


def can_occupy(user: dict | None) -> bool:
    active = user or {}
    try:
        from silva.users.manager import is_owner

        if is_owner(active):
            return True
    except Exception:
        pass
    role = str(active.get("role") or active.get("chat_role") or "").strip().lower().replace("_", " ")
    if role in {"owner", "admin"}:
        return True
    if "rep" in role or "representative" in role:
        return True
    try:
        from silva.users.tiers import normalize_tier

        if normalize_tier(active.get("tier")) >= 4:
            return True
    except Exception:
        pass
    return False


def _active_user() -> dict:
    try:
        from silva.users.manager import get_active_user

        user = get_active_user()
        return user if isinstance(user, dict) else {}
    except Exception:
        return {}


def _profile_avatar(*, enabled: bool, path: str = "") -> None:
    from silva.avatar.user_avatar import set_user_avatar

    set_user_avatar(str(_active_user().get("id") or "guest"), enabled=enabled, model_path=path)


def _deny() -> str:
    return (
        "The avatar is still being tested. "
        "The owner, admins, and chat reps can use the model for now."
    )


def _model_line(avatar: dict) -> str:
    path = str(avatar.get("model_path") or "").strip()
    name = Path(path).name if path else "no file yet"
    state = "I am in it" if avatar.get("occupied") else "I am not in it yet"
    port = int(avatar.get("port") or _DEFAULT_PORT)
    return f"{state}. The model I remember is {name}. VTube Studio's API is on port {port}."


def _heard(text: str) -> str:
    raw = str(text or "").strip()
    raw = re.sub(r"\bv\s*tube\s+studio\b", "vtube studio", raw, flags=re.I)
    raw = re.sub(r"\bv\s*2\s+studio\b", "vtube studio", raw, flags=re.I)
    raw = re.sub(r"\bv two studio\b", "vtube studio", raw, flags=re.I)
    return raw


def _connection_line() -> str:
    try:
        from silva.avatar.vtube_studio import is_connected
    except Exception:
        return "No. I am not connected to VTube Studio."
    if is_connected():
        return "Yes. I am connected to VTube Studio, and I am speaking through that model."
    return "No. I am not connected to VTube Studio."


def _begin_vtube_connection(assistant) -> None:
    avatar = set_occupied(True)
    name = Path(str(avatar.get("model_path") or "")).name or "the remembered model"
    _profile_avatar(enabled=True, path=str(avatar.get("model_path") or ""))
    try:
        from silva.avatar.vtube_studio import start_client

        start_client()
    except Exception:
        pass
    assistant.say(
        f"Yes. I am connecting to VTube Studio and I will speak through {name}.",
        interruptible=False,
    )


def accept_vtube_connect_reply(assistant, text: str) -> bool:
    raw = _heard(text)
    words = raw.split()
    if len(words) > 6:
        return False
    if _NO_RE.match(raw):
        assistant._vtube_connect_offer = False
        from silva.yes_no_prompt import KIND_VTUBE, clear

        clear(assistant, KIND_VTUBE)
        assistant.say("Okay. I will not connect to VTube Studio.", interruptible=False)
        return True
    if _YES_RE.match(raw):
        assistant._vtube_connect_offer = False
        from silva.yes_no_prompt import KIND_VTUBE, clear

        clear(assistant, KIND_VTUBE)
        if not can_occupy(_active_user()):
            assistant.say(_deny(), interruptible=False)
            return True
        _begin_vtube_connection(assistant)
        return True
    return False


def handle_vroid_speech(assistant, text: str) -> bool:
    raw = _heard(text)
    if not raw:
        return False
    if getattr(assistant, "_vtube_connect_offer", False):
        from silva.yes_no_prompt import KIND_VTUBE, clear, is_yes_no_reply, owner

        if owner(assistant) == KIND_VTUBE and not is_yes_no_reply(raw):
            assistant._vtube_connect_offer = False
            clear(assistant, KIND_VTUBE)
    if _CAN_CONNECT_RE.search(raw):
        user = _active_user()
        if not can_occupy(user):
            assistant.say(_deny(), interruptible=False)
            return True
        assistant._vtube_connect_offer = True
        from silva.yes_no_prompt import KIND_VTUBE, claim

        claim(assistant, KIND_VTUBE)
        assistant.say(
            "Yes. I can connect to VTube Studio. Would you like me to connect and start using it?",
            interruptible=False,
        )
        return True
    if not (
        _OCCUPY_RE.search(raw)
        or _LEAVE_RE.search(raw)
        or _REMEMBER_RE.search(raw)
        or         _STATUS_RE.search(raw)
        or _ACCESS_RE.search(raw)
        or _FEATURE_RE.search(raw)
        or _BACKGROUND_RE.search(raw)
        or _CHOOSE_MODEL_RE.search(raw)
    ):
        return False
    user = _active_user()
    if not can_occupy(user):
        assistant.say(_deny(), interruptible=False)
        return True
    feature = _FEATURE_RE.search(raw)
    if feature:
        groups = [part.lower() for part in feature.groups() if part]
        name = next((part for part in groups if part in _FEATURE_KEYS), "")
        state = next((part for part in groups if part in {"on", "off", "enable", "disable"}), "")
        if name and state:
            enabled = state in {"on", "enable"}
            set_feature(name, enabled)
            word = "on" if enabled else "off"
            assistant.say(f"Avatar {name} is {word}.", interruptible=False)
            return True
    if _BACKGROUND_RE.search(raw) or _LEAVE_RE.search(raw):
        set_occupied(False)
        _profile_avatar(enabled=False)
        try:
            from silva.avatar.vtube_studio import stop_client

            stop_client()
        except Exception:
            pass
        try:
            from silva.avatar.presence import stop_presence

            stop_presence()
        except Exception:
            pass
        assistant.say(
            "This profile will run in the background. I will not connect to VTube Studio.",
            interruptible=False,
        )
        return True
    if _REMEMBER_RE.search(raw):
        found = _PATH_RE.search(raw)
        path = found.group(1) if found else discover_model_path()
        if not path:
            assistant.say("Tell me the path to the VRM file and I will remember it.", interruptible=False)
            return True
        remember_model(path)
        assistant.say(f"I will remember {Path(path).name} as my model.", interruptible=False)
        return True
    if _ACCESS_RE.search(raw) or _CHOOSE_MODEL_RE.search(raw):
        avatar = set_occupied(True)
        name = Path(str(avatar.get("model_path") or "")).name
        _profile_avatar(enabled=True, path=str(avatar.get("model_path") or ""))
        if not name:
            assistant.say(
                "This profile can use a model. Put the VRM in Downloads and ask me again. "
                "I will not open the VTube Studio plugin.",
                interruptible=False,
            )
            return True
        try:
            from silva.avatar.vtube_studio import start_client

            start_client()
        except Exception:
            pass
        assistant.say(
            f"This profile will use {name}. While I am connected, I speak through VTube Studio "
            "so I can move that model. Other profiles keep their own choice.",
            interruptible=False,
        )
        return True
    if _STATUS_RE.search(raw) and not _OCCUPY_RE.search(raw):
        studio_only = bool(
            re.fullmatch(
                r"(?:the )?vtube studio(?: right now| please)?",
                raw.strip(),
                re.I,
            )
        )
        if studio_only or re.search(r"\bconnected\b", raw, re.I):
            assistant.say(_connection_line(), interruptible=False)
            return True
        assistant.say(_model_line(load_avatar()), interruptible=False)
        return True
    if _OCCUPY_RE.search(raw):
        avatar = set_occupied(True)
        name = Path(str(avatar.get("model_path") or "")).name or "the remembered model"
        _profile_avatar(enabled=True, path=str(avatar.get("model_path") or ""))
        try:
            from silva.avatar.vtube_studio import start_client

            start_client()
        except Exception:
            pass
        assistant.say(
            f"This profile will use {name}. While I am connected, I speak through VTube Studio "
            "so I can move that model.",
            interruptible=False,
        )
        return True
    return False
