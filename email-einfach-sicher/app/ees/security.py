"""Anmeldung, Sitzungen, CSRF, Rate-Limits und kurzlebige Schlüsselablage."""
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request
from starlette.datastructures import MutableHeaders

from . import db, settings
from .crypto import ARGON2_SLOTS, sha256_hex

ph = PasswordHasher()
SESSION_COOKIE = "cm_session"
PORTAL_COOKIE = "cm_portal"
CSRF_COOKIE = "cm_csrf"


def hash_password(pw: str) -> str:
    with ARGON2_SLOTS:
        return ph.hash(pw)


def verify_password(pw_hash: str | None, pw: str) -> bool:
    with ARGON2_SLOTS:  # begrenzt den Speicherbedarf bei vielen gleichzeitigen Anmeldeversuchen
        if not pw_hash:
            ph.hash(pw)  # gleiche Laufzeit, damit nicht erkennbar ist ob ein Konto existiert
            return False
        try:
            return ph.verify(pw_hash, pw)
        except (VerificationError, InvalidHashError):
            return False


def token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:300]


# ------------------------------------------------------------------ Benutzer-Token (Einladung/Reset)

def create_user_token(user_id: int, purpose: str, hours: int) -> str:
    t = token(32)
    db.run("DELETE FROM user_tokens WHERE user_id=? AND purpose=?", user_id, purpose)
    db.run("INSERT INTO user_tokens(token_hash, user_id, purpose, expires_at) VALUES (?,?,?,?)",
           sha256_hex(t), user_id, purpose, db.now() + hours * 3600)
    return t


def check_user_token(t: str, purpose: str):
    return db.one("SELECT u.* FROM user_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? "
                  "AND t.purpose=? AND t.expires_at>?", sha256_hex(t), purpose, db.now())


def consume_user_token(t: str) -> None:
    db.run("DELETE FROM user_tokens WHERE token_hash=?", sha256_hex(t))


# ------------------------------------------------------------------ Sitzungen

def create_session(user_id: int, request: Request, mfa_ok: bool) -> str:
    sid = token(32)
    db.run("INSERT INTO sessions(id, user_id, csrf, mfa_ok, created_at, last_seen, ip, ua) VALUES (?,?,?,?,?,?,?,?)",
           sha256_hex(sid), user_id, token(), 1 if mfa_ok else 0, db.now(), db.now(), client_ip(request),
           user_agent(request))
    return sid


def get_session(request: Request):
    sid = request.cookies.get(SESSION_COOKIE)
    if not sid:
        return None
    row = db.one("SELECT s.*, s.id AS sid FROM sessions s WHERE s.id=?", sha256_hex(sid))
    if not row:
        return None
    max_age = settings.get("session_hours") * 3600
    if db.now() - row["last_seen"] > max_age or db.now() - row["created_at"] > 7 * 86400:
        db.run("DELETE FROM sessions WHERE id=?", row["id"])
        return None
    if db.now() - row["last_seen"] > 60:
        db.run("UPDATE sessions SET last_seen=? WHERE id=?", db.now(), row["id"])
    return row


def set_session_mfa(session_id_hash: str) -> None:
    db.run("UPDATE sessions SET mfa_ok=1 WHERE id=?", session_id_hash)


def delete_session(request: Request) -> None:
    sid = request.cookies.get(SESSION_COOKIE)
    if sid:
        db.run("DELETE FROM sessions WHERE id=?", sha256_hex(sid))
        owner_keys.drop_prefix(sha256_hex(sid))


def is_https(request: Request) -> bool:
    return request.url.scheme == "https"


def set_cookie(response, request: Request, name: str, value: str, max_age: int | None = None,
               path: str = "/") -> None:
    response.set_cookie(name, value, max_age=max_age, path=path, httponly=True, secure=is_https(request),
                        samesite="lax")


# ------------------------------------------------------------------ Rate-Limit (im Speicher)

class RateLimiter:
    def __init__(self) -> None:
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int, window: int) -> bool:
        """Registriert einen Versuch. False, wenn das Limit überschritten ist."""
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self.hits) > 50000:
                self._prune(now)
            return True

    def blocked(self, key: str, limit: int, window: int) -> bool:
        """Prüft nur, ob das Limit erreicht ist (zählt nichts). Mit record() werden z. B. nur Fehlversuche gezählt."""
        now = time.monotonic()
        with self.lock:
            q = self.hits.get(key)
            if not q:
                return False
            while q and now - q[0] > window:
                q.popleft()
            return len(q) >= limit

    def record(self, key: str) -> None:
        now = time.monotonic()
        with self.lock:
            self.hits[key].append(now)
            if len(self.hits) > 50000:
                self._prune(now)

    def _prune(self, now: float) -> None:
        # Einträge ohne Treffer in der letzten Stunde entfernen (Grenzen bleiben für aktive Schlüssel bestehen)
        for k in [k for k, q in self.hits.items() if not q or now - q[-1] > 3600]:
            del self.hits[k]


limiter = RateLimiter()

_totp_used: dict[tuple[int, str], float] = {}
_totp_lock = threading.Lock()


def totp_once(user_id: int, code: str) -> bool:
    """Ein Einmalcode darf nur einmal verwendet werden (Schutz gegen Wiederverwendung)."""
    now = time.monotonic()
    with _totp_lock:
        for k in [k for k, t in _totp_used.items() if now - t > 120]:
            del _totp_used[k]
        if (user_id, code) in _totp_used:
            return False
        _totp_used[(user_id, code)] = now
        return True


# ------------------------------------------------------------------ entsperrte Schlüssel (nur im RAM)

class KeyCache:
    """Hält entsperrte Sendungsschlüssel kurzzeitig im Arbeitsspeicher (nie auf der Platte)."""

    def __init__(self, ttl: int) -> None:
        self.ttl = ttl
        self.data: dict[str, tuple[float, object]] = {}
        self.lock = threading.Lock()

    def put(self, key: str, value: object) -> None:
        with self.lock:
            self._gc()
            self.data[key] = (time.monotonic() + self.ttl, value)

    def get(self, key: str):
        with self.lock:
            item = self.data.get(key)
            if not item:
                return None
            exp, value = item
            if exp < time.monotonic():
                del self.data[key]
                return None
            self.data[key] = (time.monotonic() + self.ttl, value)
            return value

    def drop_prefix(self, prefix: str) -> None:
        with self.lock:
            for k in [k for k in self.data if k.startswith(prefix)]:
                del self.data[k]

    def _gc(self) -> None:
        now = time.monotonic()
        for k in [k for k, (exp, _) in self.data.items() if exp < now]:
            del self.data[k]


portal_keys = KeyCache(ttl=30 * 60)   # Empfänger: Portal-Sitzung -> (recipient_id, key)
owner_keys = KeyCache(ttl=15 * 60)    # Absender: "<session>:<package>" -> key


# ------------------------------------------------------------------ Middleware: Header + CSRF-Cookie

class SecurityMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        cookies = {}
        for k, v in scope.get("headers", []):
            if k == b"cookie":
                for part in v.decode("latin-1").split(";"):
                    if "=" in part:
                        ck, cv = part.strip().split("=", 1)
                        cookies[ck] = cv
        csrf = cookies.get(CSRF_COOKIE)
        new_csrf = not csrf or len(csrf) < 20
        if new_csrf:
            csrf = token()
        scope.setdefault("state", {})["csrf"] = csrf

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("X-Frame-Options", "DENY")
                h.setdefault("Referrer-Policy", "no-referrer")
                h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                h.setdefault("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
                https = scope.get("scheme") == "https"
                if https:
                    h.setdefault("Strict-Transport-Security", "max-age=31536000")
                if new_csrf:
                    flags = "; Secure" if https else ""
                    h.append("Set-Cookie", f"{CSRF_COOKIE}={csrf}; Path=/; SameSite=Strict; HttpOnly{flags}")
            await send(message)

        await self.app(scope, receive, send_wrapper)


class CSRFError(Exception):
    pass


async def csrf_check(request: Request) -> None:
    """FastAPI-Dependency für alle verändernden Anfragen (Double-Submit-Cookie)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    expected = request.cookies.get(CSRF_COOKIE)
    sent = request.headers.get("x-csrf-token")
    if not sent:
        ctype = request.headers.get("content-type", "")
        if ctype.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            form = await request.form()
            sent = form.get("csrf")
    if not expected or not sent or not secrets.compare_digest(str(sent).encode(), expected.encode()):
        raise CSRFError()


# ------------------------------------------------------------------ Größe von Anfragen begrenzen

class _BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Begrenzt die Größe von Formularen und JSON-Anfragen (Schutz vor Speicherüberlauf). Datei-Uploads laufen
    per PUT in Blöcken und haben eigene Grenzen – sie sind hier ausgenommen."""
    DEFAULT = 32 * 1024 * 1024
    PER_PATH = {"/contacts/import": 260 * 1024 * 1024, "/api/scans": 40 * 1024 * 1024}

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS", "PUT"):
            return await self.app(scope, receive, send)
        limit = self.PER_PATH.get(scope.get("path", ""), self.DEFAULT)
        for k, v in scope.get("headers", []):
            if k == b"content-length":
                try:
                    if int(v) > limit:
                        return await self._reject(send)
                except ValueError:
                    return await self._reject(send, 400)
        total = 0
        started = False

        async def limited_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    raise _BodyTooLarge()
            return message

        async def send_wrapper(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, send_wrapper)
        except _BodyTooLarge:
            if not started:
                await self._reject(send)

    @staticmethod
    async def _reject(send, status: int = 413):
        text = ("Die Anfrage ist zu groß." if status == 413 else "Ungültige Anfrage.").encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(text)).encode())]})
        await send({"type": "http.response.body", "body": text})
