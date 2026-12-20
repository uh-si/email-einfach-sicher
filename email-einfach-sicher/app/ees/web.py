"""Gemeinsame Helfer für die Web-Oberfläche: Templates, Login-Prüfung, Flash-Meldungen."""
import datetime
import re
import os
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import __version__, db, settings
from .i18n import LANGS, fmt_date, fmt_size, t
from .security import get_session

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
env = templates.env
env.globals.update(fmt_size=fmt_size, fmt_date=fmt_date, LANGS=LANGS, version=__version__,
                   # "image" = fertiges Docker-Image (z. B. Synology), sonst ZIP-Installation mit install.sh
                   install_image=os.environ.get("EES_INSTALL", "") == "image")
env.filters["date"] = lambda ts, lang="de": fmt_date(ts, lang) if ts else "–"
env.filters["size"] = fmt_size
env.filters["dateinput"] = lambda ts: datetime.date.fromtimestamp(ts).isoformat()

EVENT_LABELS = {
    "created": "Sendung erstellt", "mail_sent": "Mail versendet", "mail_failed": "Mailversand fehlgeschlagen",
    "opened": "Geöffnet", "backup_download": "Sicherung heruntergeladen", "download": "Heruntergeladen", "zip": "Als ZIP heruntergeladen",
    "failed_pw": "Falsches Passwort", "locked": "Gesperrt (zu viele Fehlversuche)", "unlocked": "Sperre aufgehoben",
    "reply": "Antwort erhalten", "reply_received": "Antwort eingegangen", "expired": "Abgelaufen und gelöscht", "deleted": "Manuell gelöscht",
    "extended": "Verlängert", "owner_download": "Vom Absender heruntergeladen", "uploaded": "Dateien hochgeladen",
    "read": "Nachricht gelesen", "login": "Anmeldung", "login_failed": "Anmeldung fehlgeschlagen",
    "user_ad_import": "Benutzer aus Active Directory übernommen",
}
env.globals["EVENT_LABELS"] = EVENT_LABELS


class LoginRequired(Exception):
    def __init__(self, target: str = "/login") -> None:
        self.target = target


class Forbidden(Exception):
    pass


class NotFound(Exception):
    pass


def flash(response, text: str, kind: str = "ok"):
    value = quote(f"{kind}|{text}")
    while len(value) > 3500:  # Browser verwerfen Cookies über ca. 4 KB – dann wäre die Meldung weg
        text = text[: int(len(text) * 0.85)].rstrip() + " …"
        value = quote(f"{kind}|{text}")
    response.set_cookie("cm_flash", value, max_age=60, httponly=True, secure=False, samesite="lax")
    return response


def redirect(url: str, msg: str | None = None, kind: str = "ok") -> RedirectResponse:
    r = RedirectResponse(url, status_code=303)
    if msg:
        flash(r, msg, kind)
    return r


def render(request: Request, template_name: str, status_code: int = 200, **ctx):
    s = settings.get_all()
    msg = request.cookies.get("cm_flash")
    flash_msg = None
    if msg:
        kind, _, text = unquote(msg).partition("|")
        flash_msg = {"kind": kind, "text": text}
    ctx.setdefault("user", getattr(request.state, "user", None))
    ctx.update(request=request, s=s, csrf=request.state.csrf, flash=flash_msg, base_url=settings.base_url(),
               path=request.url.path)
    lang = ctx.get("lang", "de")
    ctx.setdefault("T", lambda key, **kw: t(lang, key, **kw))
    resp = templates.TemplateResponse(request, template_name, ctx, status_code=status_code)
    if msg:
        resp.delete_cookie("cm_flash")
    return resp


def require_user(request: Request, admin: bool = False, allow_missing_2fa: bool = False):
    sess = get_session(request)
    if not sess:
        raise LoginRequired(f"/login?next={quote(request.url.path)}")
    if not sess["mfa_ok"]:
        raise LoginRequired("/login/2fa")
    user = db.one("SELECT * FROM users WHERE id=? AND active=1", sess["user_id"])
    if not user:
        raise LoginRequired("/login")
    request.state.user = user
    request.state.session = sess
    if not allow_missing_2fa and settings.get("enforce_2fa") and not user["totp_enabled"]:
        raise LoginRequired("/profile/2fa?required=1")
    if admin and not user["is_admin"]:
        raise Forbidden()
    return user


def form_bool(v) -> bool:
    return v in ("1", "on", "true", "yes", True)


def disposition(name: str, inline: bool = False) -> str:
    """Content-Disposition mit ASCII-Ersatznamen (für Browser, die filename* nicht übernehmen) und UTF-8-Namen."""
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", name) or "datei"
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
