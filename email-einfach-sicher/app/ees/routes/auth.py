"""Anmeldung, Zwei-Faktor, Passwort vergessen, Einladung, Ersteinrichtung."""

from urllib.parse import quote

import pyotp
from fastapi import APIRouter, Depends, Form, Request

from .. import db, mailer, settings
from ..security import (SESSION_COOKIE, check_user_token, client_ip, consume_user_token, create_session,
                        create_user_token, csrf_check, delete_session, get_session, hash_password, limiter,
                        set_cookie, set_session_mfa, totp_once, verify_password)
from ..web import redirect, render

router = APIRouter(dependencies=[Depends(csrf_check)])


def _safe_next(nxt: str | None) -> str:
    """Nur lokale Pfade zulassen (kein //host, /\\host oder Steuerzeichen -> kein Open Redirect)."""
    if (not nxt or not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt
            or any(ord(c) < 32 or ord(c) == 127 for c in nxt)):
        return "/"
    return nxt


def password_problem(pw: str) -> str | None:
    if len(pw) < 10:
        return "Das Passwort muss mindestens 10 Zeichen lang sein."
    if pw.lower() == pw or pw.upper() == pw or not any(c.isdigit() for c in pw):
        return "Das Passwort braucht Groß- und Kleinbuchstaben sowie mindestens eine Ziffer."
    return None


def setup_needed() -> bool:
    return db.one("SELECT COUNT(*) AS n FROM users")["n"] == 0


# ------------------------------------------------------------------ Login

@router.get("/login")
def login_form(request: Request, next: str = "/"):
    if setup_needed():
        return redirect("/setup")
    return render(request, "login.html", next=next)


@router.post("/login")
def login_submit(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/")):
    ip = client_ip(request)
    # Nur Fehlversuche zählen: viele Mitarbeiter hinter derselben Firmen-IP sollen sich normal anmelden können
    if limiter.blocked(f"login:{ip}", 30, 900):
        return render(request, "login.html", error="Zu viele Anmeldeversuche. Bitte warten Sie 15 Minuten.",
                      next=next, status_code=429)
    user = db.one("SELECT * FROM users WHERE email=? COLLATE NOCASE", email.strip())
    if user and user["locked_until"] > db.now():
        return render(request, "login.html", error="Das Konto ist vorübergehend gesperrt. Bitte später erneut "
                      "versuchen.", next=next, email=email)
    if not user or not user["active"] or not verify_password(user["pw_hash"] if user else None, password):
        if user:
            fails = user["failed_logins"] + 1
            locked = db.now() + 900 if fails >= 8 else 0
            db.run("UPDATE users SET failed_logins=?, locked_until=? WHERE id=?", 0 if locked else fails, locked,
                   user["id"])
            db.log_event("login_failed", user_id=user["id"], ip=ip)
        limiter.record(f"login:{ip}")
        return render(request, "login.html", error="E-Mail-Adresse oder Passwort ist falsch.", next=next,
                      email=email)
    db.run("UPDATE users SET failed_logins=0, last_login=? WHERE id=?", db.now(), user["id"])
    db.log_event("login", user_id=user["id"], ip=ip)
    mfa = bool(user["totp_enabled"])
    resp = redirect("/login/2fa?next=" + quote(_safe_next(next)) if mfa else _safe_next(next))
    set_cookie(resp, request, SESSION_COOKIE, create_session(user["id"], request, mfa_ok=not mfa))
    return resp


@router.get("/login/2fa")
def login_2fa_form(request: Request, next: str = "/"):
    sess = get_session(request)
    if not sess:
        return redirect("/login")
    return render(request, "login_2fa.html", next=next)


@router.post("/login/2fa")
def login_2fa_submit(request: Request, code: str = Form(""), next: str = Form("/")):
    sess = get_session(request)
    if not sess:
        return redirect("/login")
    if not limiter.hit(f"2fa:{sess['user_id']}", 8, 900):
        return render(request, "login_2fa.html", error="Zu viele Versuche. Bitte warten.", next=next)
    user = db.one("SELECT * FROM users WHERE id=?", sess["user_id"])
    code = code.replace(" ", "")
    if (user and user["totp_secret"] and pyotp.TOTP(user["totp_secret"]).verify(code, valid_window=1)
            and totp_once(user["id"], code)):
        set_session_mfa(sess["id"])
        return redirect(_safe_next(next))
    return render(request, "login_2fa.html", error="Der Code ist ungültig.", next=next)


@router.post("/logout")
def logout(request: Request):
    delete_session(request)
    resp = redirect("/login", "Sie wurden abgemeldet.")
    resp.delete_cookie(SESSION_COOKIE)
    return resp


# ------------------------------------------------------------------ Passwort vergessen / Einladung

@router.get("/forgot")
def forgot_form(request: Request):
    return render(request, "forgot.html")


@router.post("/forgot")
def forgot_submit(request: Request, email: str = Form("")):
    if limiter.hit(f"forgot:{client_ip(request)}", 5, 3600):
        user = db.one("SELECT * FROM users WHERE email=? COLLATE NOCASE AND active=1", email.strip())
        if user:
            try:
                send_password_mail(user, "reset")
            except mailer.MailError as e:
                # gleiche Antwort wie bei unbekannter Adresse (keine Rückschlüsse auf Konten)
                db.log_event("mail_failed", user_id=user["id"], detail=str(e)[:300])
    return render(request, "forgot.html", done=True)


def send_password_mail(user, purpose: str) -> None:
    hours = 72 if purpose == "invite" else 2
    tok = create_user_token(user["id"], purpose, hours)
    brand = settings.brand_full()
    url = f"{settings.base_url()}/set-password/{tok}"
    if purpose == "invite":
        title = f"Ihr Zugang zu {brand}"
        paras = [f"Hallo {user['name']},", f"für Sie wurde ein Zugang zu {brand} eingerichtet. Damit können Sie "
                 "große Dateien und vertrauliche Nachrichten sicher versenden.",
                 f"Bitte legen Sie innerhalb von {hours} Stunden Ihr Passwort fest."]
        button = "Passwort festlegen"
    else:
        title = "Passwort zurücksetzen"
        paras = [f"Hallo {user['name']},", "für Ihr Konto wurde das Zurücksetzen des Passworts angefordert.",
                 f"Der Link ist {hours} Stunden gültig. Falls Sie das nicht waren, ignorieren Sie diese Mail."]
        button = "Neues Passwort festlegen"
    sender = mailer.system_sender() or user["email"]
    mailer.send(mailer.Mail(sender_email=sender, sender_name=brand, to=user["email"], subject=title, title=title,
                            paragraphs=paras, button=(button, url), link_hint="Link zum Kopieren:"))


@router.get("/set-password/{tok}")
def set_password_form(request: Request, tok: str):
    user = check_user_token(tok, "invite") or check_user_token(tok, "reset")
    if not user:
        return render(request, "message.html", title="Link ungültig",
                      text="Dieser Link ist abgelaufen oder wurde bereits verwendet.", status_code=404)
    return render(request, "set_password.html", tok=tok, target=user)


@router.post("/set-password/{tok}")
def set_password_submit(request: Request, tok: str, password: str = Form(""), password2: str = Form("")):
    user = check_user_token(tok, "invite") or check_user_token(tok, "reset")
    if not user:
        return redirect("/login", "Der Link ist abgelaufen.", "error")
    err = "Die Passwörter stimmen nicht überein." if password != password2 else password_problem(password)
    if err:
        return render(request, "set_password.html", tok=tok, target=user, error=err)
    db.run("UPDATE users SET pw_hash=?, failed_logins=0, locked_until=0 WHERE id=?", hash_password(password),
           user["id"])
    db.run("DELETE FROM sessions WHERE user_id=?", user["id"])
    consume_user_token(tok)
    return redirect("/login", "Ihr Passwort wurde gespeichert. Bitte melden Sie sich an.")
