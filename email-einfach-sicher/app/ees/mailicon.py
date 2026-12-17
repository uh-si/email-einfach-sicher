"""Weltkugel-Symbol (wie im Standardlogo) als PNG für Mails.

Viele Mailprogramme – allen voran Outlook unter Windows – zeigen keine SVG-Grafiken an. Das Symbol wird daher
ohne Zusatzbibliothek direkt als PNG gezeichnet (Abstandsfunktionen mit Kantenglättung) und zwischengespeichert.
"""
from __future__ import annotations

import math
import struct
import zlib
from functools import lru_cache


def _rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    if len(h) != 6:
        h = "0b6bcb"
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _ellipse(px: float, py: float, a: float, b: float) -> float:
    """Näherung des Abstands zum Rand einer Ellipse (Mittelpunkt 0,0)."""
    k0 = math.hypot(px / a, py / b)
    k1 = math.hypot(px / (a * a), py / (b * b))
    return k0 * (k0 - 1.0) / k1 if k1 else -min(a, b)


def _rbox(px: float, py: float, cx: float, cy: float, hx: float, hy: float, r: float) -> float:
    qx, qy = abs(px - cx) - hx + r, abs(py - cy) - hy + r
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r


def _png(w: int, h: int, rgba: bytearray) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


@lru_cache(maxsize=8)
def globe_png(color: str, accent: str, size: int = 96) -> bytes:
    """Symbol im 64er-Raster des SVG-Logos, gerendert auf size × size Pixel."""
    c1, c2 = _rgb(color), _rgb(accent)
    white = (1.0, 1.0, 1.0)
    s = size / 64.0
    buf = bytearray(size * size * 4)
    for iy in range(size):
        y = (iy + 0.5) / s
        for ix in range(size):
            x = (ix + 0.5) / s
            r = g = b = a = 0.0

            def over(col, dist, opacity=1.0):
                nonlocal r, g, b, a
                cov = max(0.0, min(1.0, 0.5 - dist * s)) * opacity
                if cov <= 0:
                    return
                r, g, b = (col[0] * cov + r * a * (1 - cov), col[1] * cov + g * a * (1 - cov),
                           col[2] * cov + b * a * (1 - cov))
                a = cov + a * (1 - cov)
                if a > 0:
                    r, g, b = r / a, g / a, b / a
            dc = math.hypot(x - 32, y - 32)
            if dc < 30.5 or (x > 38 and y > 36):
                t = max(0.0, min(1.0, ((x - 4) + (y - 4)) / 112))
                over(tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3)), dc - 28)
                lines = min(abs(_ellipse(x - 32, y - 32, 12, 28)), _seg(x, y, 32, 4, 32, 60),
                            _seg(x, y, 7, 22, 57, 22), _seg(x, y, 7, 42, 57, 42), abs(dc - 28)) - 1.0
                over(white, lines, 0.85)
                # Schloss
                over(white, _rbox(x, y, 50, 54, 10, 8, 3))
                arc = abs(math.hypot(x - 50, y - 43) - 6) if y <= 43 else min(math.hypot(x - 44, y - 43),
                                                                               math.hypot(x - 56, y - 43))
                shackle = min(arc, _seg(x, y, 44, 43, 44, 46), _seg(x, y, 56, 43, 56, 46)) - 1.5
                over(white, shackle)
                over(c1, min(math.hypot(x - 50, y - 53) - 2.5, _rbox(x, y, 50, 55.5, 1, 2.5, 0)))
            o = (iy * size + ix) * 4
            buf[o:o + 4] = bytes((round(r * 255), round(g * 255), round(b * 255), round(a * 255)))
    return _png(size, size, buf)


def image_size(data: bytes) -> tuple[int, int] | None:
    """Breite/Höhe eines PNG oder JPEG (für Größenangaben in Mails, die Outlook braucht)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            i += 2 + length
    return None
