"""One VTube Studio socket for the whole session.

The socket is opened when Silva starts. Speech only queues MouthOpen and head
angles. It never opens, closes, or authenticates the socket.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import threading
import time

API_NAME = "VTubeStudioPublicAPI"
API_VERSION = "1.0"
PLUGIN_NAME = "Silva"
PLUGIN_DEVELOPER = "Silva"
DEFAULT_PORT = 8001
OLD_VMC_PORT = 39539
TOKEN_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "vts_token.txt"))
_TOKEN_RETRY_SECONDS = 45.0
_ALLOWED_MESSAGES = frozenset(
    {
        "InjectParameterDataRequest",
        "AuthenticationRequest",
        "AuthenticationTokenRequest",
    }
)

_start_lock = threading.Lock()


def service_port(port: int | None) -> int:
    try:
        number = int(port or DEFAULT_PORT)
    except (TypeError, ValueError):
        number = DEFAULT_PORT
    if number == OLD_VMC_PORT:
        return DEFAULT_PORT
    return number


def read_token(path: str | None = None) -> str:
    try:
        with open(path or TOKEN_PATH, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def write_token(token: str, path: str | None = None) -> None:
    cleaned = str(token or "").strip()
    if not cleaned:
        return
    target = path or TOKEN_PATH
    folder = os.path.dirname(target)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(cleaned)
        handle.flush()
        os.fsync(handle.fileno())


def parameter_request(values: dict[str, float], request_id: str = "silva-params") -> dict:
    return {
        "apiName": API_NAME,
        "apiVersion": API_VERSION,
        "requestID": request_id,
        "messageType": "InjectParameterDataRequest",
        "data": {
            "faceFound": False,
            "mode": "set",
            "parameterValues": [
                {"id": str(key), "value": float(value)} for key, value in values.items()
            ],
        },
    }


def hotkey_request(hotkey_id: str, request_id: str = "silva-hotkey") -> dict:
    return {
        "apiName": API_NAME,
        "apiVersion": API_VERSION,
        "requestID": request_id,
        "messageType": "HotkeyTriggerRequest",
        "data": {"hotkeyID": str(hotkey_id)},
    }


def is_image_permission_block(message: dict | None) -> bool:
    """True when VTube Studio refused a custom-image or item permission."""
    if not isinstance(message, dict):
        return False
    blob = json.dumps(message).lower()
    return any(
        token in blob
        for token in (
            "loadcustomimagesasitems",
            "custom image",
            "customdata",
            "requestrequirespermission",
            "permissionrequest",
            "itemload",
        )
    )


_image_block_logged = False


def _ignore_image_permission(message: dict) -> None:
    global _image_block_logged
    if not is_image_permission_block(message) or _image_block_logged:
        return
    _image_block_logged = True
    try:
        from silva.logger import log_info

        log_info("VTube Studio blocked a custom image. Speech keeps going.")
    except Exception:
        pass


def auth_plan(saved_token: str, auth_response: dict | None) -> list[str]:
    """Saved token uses AuthenticationRequest. A new token is the fallback."""
    token = str(saved_token or "").strip()
    if token:
        if auth_response is None:
            return ["AuthenticationRequest"]
        allowed = bool((auth_response.get("data") or {}).get("authenticated"))
        if allowed:
            return ["AuthenticationRequest"]
        return ["AuthenticationRequest", "AuthenticationTokenRequest", "AuthenticationRequest"]
    return ["AuthenticationTokenRequest", "AuthenticationRequest"]


def _envelope(message_type: str, data: dict, request_id: str) -> dict:
    return {
        "apiName": API_NAME,
        "apiVersion": API_VERSION,
        "requestID": request_id,
        "messageType": message_type,
        "data": data,
    }


def _mask(payload: bytes) -> bytes:
    mask = os.urandom(4)
    return mask + bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))


def encode_text_frame(text: str) -> bytes:
    payload = text.encode("utf-8")
    header = bytearray([0x81])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack(">H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack(">Q", length))
    return bytes(header) + _mask(payload)


def encode_ping() -> bytes:
    return bytes([0x89, 0x80]) + os.urandom(4)


class _BufferedSocket:
    """Keeps bytes that arrived with the websocket handshake."""

    def __init__(self, sock: socket.socket, leftover: bytes = b"") -> None:
        self.sock = sock
        self.buffer = leftover

    def recv(self, count: int) -> bytes:
        if self.buffer:
            piece = self.buffer[:count]
            self.buffer = self.buffer[count:]
            return piece
        return self.sock.recv(count)

    def sendall(self, data: bytes) -> None:
        self.sock.sendall(data)

    def settimeout(self, seconds: float) -> None:
        self.sock.settimeout(seconds)

    def close(self) -> None:
        self.sock.close()


def _read_exact(sock, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        piece = sock.recv(count - len(chunks))
        if not piece:
            raise OSError("VTube Studio closed the connection")
        chunks.extend(piece)
    return bytes(chunks)


def read_frame(sock: socket.socket) -> tuple[int, bytes]:
    first, second = _read_exact(sock, 2)
    opcode = first & 0x0F
    length = second & 0x7F
    if length == 126:
        length = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _read_exact(sock, 8))[0]
    if second & 0x80:
        mask = _read_exact(sock, 4)
        raw = _read_exact(sock, length) if length else b""
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(raw))
    else:
        payload = _read_exact(sock, length) if length else b""
    return opcode, payload


class VTubeSession:
    """Background socket. Callers never touch it from speech."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: dict[str, float] = {}
        self._hotkeys: list[str] = []
        self._thread: threading.Thread | None = None
        self._request = 0
        self._token_requested_at = 0.0
        self._last_fail_log = 0.0
        self.connected = False
        self._stop = threading.Event()

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self) -> None:
        self.connected = False
        self._stop.set()

    def offer(self, values: dict[str, float]) -> None:
        with self._lock:
            self._values.update(values)

    def offer_hotkey(self, hotkey_id: str) -> None:
        cleaned = str(hotkey_id or "").strip()
        if not cleaned:
            return
        with self._lock:
            self._hotkeys.append(cleaned)

    def start(self) -> None:
        if self.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="silva-vtube-socket", daemon=True)
        self._thread.start()

    def _take(self) -> tuple[dict[str, float], list[str]]:
        with self._lock:
            values = dict(self._values)
            hotkeys = list(self._hotkeys)
            self._values.clear()
            self._hotkeys.clear()
        return values, hotkeys

    def _next_id(self) -> str:
        self._request += 1
        return f"silva-{self._request}"

    def _loop(self) -> None:
        while not self._stop.is_set():
            sock = None
            self.connected = False
            try:
                sock = self._connect()
                if self._authenticate(sock):
                    self._pump(sock)
            except Exception as exc:
                self._log_failure(exc)
            finally:
                self.connected = False
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if self._stop.is_set():
                return
            time.sleep(2.0)

    def _log_failure(self, exc: Exception) -> None:
        now = time.time()
        if now - self._last_fail_log < 30:
            return
        self._last_fail_log = now
        try:
            from silva.logger import log_info

            log_info(f"VTube Studio socket paused: {exc}")
        except Exception:
            pass

    def _connect(self) -> socket.socket:
        from silva.avatar.vroid_model import load_avatar

        avatar = load_avatar()
        host = str(avatar.get("host") or "127.0.0.1")
        port = service_port(avatar.get("port"))
        sock = socket.create_connection((host, port), timeout=0.4)
        sock.settimeout(0.4)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(handshake.encode("ascii"))
        banner = b""
        while b"\r\n\r\n" not in banner:
            piece = sock.recv(1024)
            if not piece:
                raise OSError("VTube Studio did not accept the API connection")
            banner += piece
            if len(banner) > 8192:
                break
        head, _, leftover = banner.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise OSError("VTube Studio API is not on this port")
        return _BufferedSocket(sock, leftover)

    def _send(self, sock: socket.socket, payload: dict) -> None:
        kind = str(payload.get("messageType") or "")
        if kind not in _ALLOWED_MESSAGES:
            return
        sock.sendall(encode_text_frame(json.dumps(payload)))

    def _read_json(self, sock: socket.socket, timeout: float) -> dict | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            sock.settimeout(max(0.05, deadline - time.time()))
            try:
                opcode, payload = read_frame(sock)
            except (TimeoutError, socket.timeout):
                return None
            if opcode == 0x9:
                sock.sendall(bytes([0x8A, 0x80]) + _mask(payload))
                continue
            if opcode == 0x8:
                raise OSError("VTube Studio closed the connection")
            if opcode != 0x1 or not payload:
                continue
            try:
                parsed = json.loads(payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            return parsed if isinstance(parsed, dict) else None
        return None

    def _roundtrip(self, sock: socket.socket, message_type: str, data: dict) -> dict | None:
        self._send(sock, _envelope(message_type, data, self._next_id()))
        return self._read_json(sock, 1.2)

    def _plugin(self, token: str = "") -> dict:
        data = {"pluginName": PLUGIN_NAME, "pluginDeveloper": PLUGIN_DEVELOPER}
        if token:
            data["authenticationToken"] = token
        return data

    def _authenticate(self, sock: socket.socket) -> bool:
        token = read_token()
        if token:
            response = self._roundtrip(sock, "AuthenticationRequest", self._plugin(token))
            if response is None:
                raise OSError("VTube Studio did not answer authentication")
            if bool((response.get("data") or {}).get("authenticated")):
                self._note_connected()
                return True
        now = time.time()
        if now - self._token_requested_at < _TOKEN_RETRY_SECONDS:
            return False
        issued = self._roundtrip(
            sock,
            "AuthenticationTokenRequest",
            self._plugin(),
        )
        new_token = str(((issued or {}).get("data") or {}).get("authenticationToken") or "").strip()
        if new_token:
            write_token(new_token)
            token = new_token
        self._token_requested_at = now
        if not token:
            return False
        try:
            from silva.logger import log_info

            log_info("VTube Studio asked for Allow once. The token is saved.")
        except Exception:
            pass
        confirmed = self._roundtrip(sock, "AuthenticationRequest", self._plugin(token))
        if bool(((confirmed or {}).get("data") or {}).get("authenticated")):
            self._note_connected()
            return True
        return False

    def _note_connected(self) -> None:
        self.connected = True
        try:
            from silva.logger import log_info

            log_info("VTube Studio connected. Speech goes through the model.")
        except Exception:
            pass

    def _pump(self, sock: socket.socket) -> None:
        last_ping = 0.0
        while not self._stop.is_set():
            values, _hotkeys = self._take()
            if values:
                self._send(sock, parameter_request(values, self._next_id()))
            now = time.time()
            if now - last_ping >= 2.0:
                sock.sendall(encode_ping())
                last_ping = now
            message = self._read_json(sock, 0.2)
            if isinstance(message, dict):
                _ignore_image_permission(message)


def start_client() -> None:
    """Open the plugin socket only when this profile asked for it. The default is off."""
    try:
        from silva.avatar.user_avatar import plugin_allowed

        if not plugin_allowed():
            return
    except Exception:
        return
    with _start_lock:
        current = getattr(sys, "_silva_vtube_session", None)
        if current is not None and current.is_alive() and not current._stop.is_set():
            return
        session = VTubeSession()
        setattr(sys, "_silva_vtube_session", session)
        session.start()


def is_connected() -> bool:
    session = getattr(sys, "_silva_vtube_session", None)
    return bool(session is not None and getattr(session, "connected", False) and session.is_alive())


def stop_client() -> None:
    session = getattr(sys, "_silva_vtube_session", None)
    if session is not None:
        session.stop()


def inject_parameters(values: dict[str, float]) -> bool:
    """Queue a pose. Returns immediately and does not touch the socket."""
    if not values:
        return True
    session = getattr(sys, "_silva_vtube_session", None)
    if session is None or not session.is_alive():
        return False
    session.offer(values)
    return True


def trigger_hotkey(hotkey_id: str) -> bool:
    """Queue a hotkey. Returns immediately and does not touch the socket."""
    session = getattr(sys, "_silva_vtube_session", None)
    if session is None or not session.is_alive():
        return False
    session.offer_hotkey(hotkey_id)
    return True
