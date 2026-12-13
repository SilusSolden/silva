"""Small OSC sender for the VMC protocol. No extra package."""

from __future__ import annotations

import socket
import struct


def _pad(data: bytes) -> bytes:
    extra = (4 - (len(data) % 4)) % 4
    if extra:
        return data + (b"\x00" * extra)
    return data


def _string(value: str) -> bytes:
    return _pad(str(value).encode("utf-8") + b"\x00")


def message(address: str, args: tuple | list = ()) -> bytes:
    tags = ","
    body = b""
    for arg in args:
        if isinstance(arg, str):
            tags += "s"
            body += _string(arg)
        elif isinstance(arg, float):
            tags += "f"
            body += struct.pack(">f", float(arg))
        elif isinstance(arg, bool):
            tags += "i"
            body += struct.pack(">i", 1 if arg else 0)
        elif isinstance(arg, int):
            tags += "i"
            body += struct.pack(">i", int(arg))
        else:
            tags += "s"
            body += _string(str(arg))
    return _string(address) + _string(tags) + body


class VmcSender:
    def __init__(self, host: str = "127.0.0.1", port: int = 39539) -> None:
        self.host = host or "127.0.0.1"
        self.port = int(port)
        self._socket: socket.socket | None = None

    def _sock(self) -> socket.socket:
        if self._socket is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
            self._socket = sock
        return self._socket

    def send(self, address: str, args: tuple | list = ()) -> None:
        self._sock().sendto(message(address, args), (self.host, self.port))

    def close(self) -> None:
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
