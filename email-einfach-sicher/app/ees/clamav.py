"""Virenscan über clamd (INSTREAM-Protokoll, TCP)."""
import socket
import struct
from typing import Iterable

from .config import cfg


def _connect(timeout: float = 600) -> socket.socket:
    return socket.create_connection((cfg().clamav_host, cfg().clamav_port), timeout=timeout)


def ping() -> tuple[bool, str]:
    try:
        with _connect(5) as s:
            s.sendall(b"zVERSION\0")
            return True, s.recv(256).rstrip(b"\0").decode(errors="replace")
    except OSError as e:
        return False, str(e)


def scan_stream(chunks: Iterable[bytes]) -> tuple[str, str]:
    """-> ('clean'|'infected'|'error', Detail)"""
    try:
        with _connect() as s:
            s.sendall(b"zINSTREAM\0")
            for chunk in chunks:
                for i in range(0, len(chunk), 1 << 20):
                    part = chunk[i:i + (1 << 20)]
                    s.sendall(struct.pack("!L", len(part)) + part)
            s.sendall(struct.pack("!L", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                data = s.recv(4096)
                if not data:
                    break
                reply += data
    except OSError as e:
        return "error", f"Virenscanner nicht erreichbar: {e}"
    text = reply.rstrip(b"\0").decode(errors="replace")
    if text.endswith("OK"):
        return "clean", ""
    if text.endswith("FOUND"):
        return "infected", text.split(":", 1)[-1].replace("FOUND", "").strip()
    return "error", text
