"""Minimal WebSocket client (RFC 6455, text frames only).

The JustBeamIt API exposes a WebSocket endpoint that pushes JSON text frames
of the form {"data": ...}. We only need the client side of the protocol:
handshake, read text frames, close. No fragmentation, no binary frames, no
extensions, no client->server messages.
"""

from __future__ import annotations

import base64
import os
import socket
import ssl
import struct
import urllib.parse

from .constants import ORIGIN, USER_AGENT, WAIT_TIMEOUT


class WebSocketError(RuntimeError):
    pass


class WebSocket:
    """A tiny blocking WebSocket client for reading JSON text frames."""

    def __init__(self, url: str, *, timeout: float = WAIT_TIMEOUT) -> None:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "wss":
            raise WebSocketError(f"only wss:// is supported, got {parsed.scheme!r}")
        host = parsed.hostname
        port = parsed.port or 443
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        ctx = ssl.create_default_context()
        raw = socket.create_connection((host, port), timeout=timeout)
        self._sock = ctx.wrap_socket(raw, server_hostname=host)
        self._sock.settimeout(timeout)
        self._buf = b""

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"Origin: {ORIGIN}\r\n"
            f"User-Agent: {USER_AGENT}\r\n"
            f"\r\n"
        )
        self._sock.sendall(handshake.encode("ascii"))

        while b"\r\n\r\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise WebSocketError("websocket handshake: connection closed")
            self._buf += chunk
        header_blob, _, self._buf = self._buf.partition(b"\r\n\r\n")
        status_line = header_blob.split(b"\r\n", 1)[0].decode("latin-1")
        if " 101 " not in status_line:
            raise WebSocketError(f"websocket handshake failed: {status_line!r}")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise WebSocketError("websocket: connection closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv_text(self) -> str:
        """Read one text frame and return its payload as a string."""
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._recv_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._recv_exact(8))
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x1:  # text
                return payload.decode("utf-8")
            if opcode == 0x8:  # close
                raise WebSocketError("websocket: server closed the connection")
            if opcode == 0x9:  # ping -> reply with pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def close(self) -> None:
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass

    def __enter__(self) -> "WebSocket":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
