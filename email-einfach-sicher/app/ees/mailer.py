"""Mailversand über Microsoft 365 (Graph API), einen Exchange Server im eigenen Netz (EWS) oder SMTP."""
import email.utils
import imaplib
import re
import smtplib
import ssl
import threading
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from html import unescape
from pathlib import Path

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from . import mailicon, settings
from .config import cfg

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates" / "email"),
                   autoescape=select_autoescape(["html"]))
# Zeilenumbrüche (z. B. in der Signatur) als <br> ausgeben – auch Outlook zeigt sie dann korrekt an
_env.filters["nl2br"] = lambda v: escape(v).replace("\n", Markup("<br>"))


class MailError(Exception):
    pass


@dataclass
class Mail:
    sender_email: str
    sender_name: str
    to: str
    subject: str
    title: str
    paragraphs: list[str] = field(default_factory=list)
    message: str = ""
    message_label: str = ""
    files: list[tuple[str, str]] = field(default_factory=list)
    files_label: str = ""
    button: tuple[str, str] | None = None
    notes: list[str] = field(default_factory=list)
    link_hint: str = ""
    footer: str = ""
    reply_to: str | None = None
    save_to_sent: bool = False
    images: list[tuple[str, str, bytes]] = field(default_factory=list, repr=False)  # eingebettet: (cid, typ, daten)


LOGO_EMBED_MAX = 512 * 1024


def _logo(s: dict, mail: Mail) -> dict:
    """Logo für den Mailkopf. Bilder werden eingebettet (cid), damit Outlook sie ohne „Bilder herunterladen“
    anzeigt. SVG/WEBP zeigen viele Mailprogramme nicht an – dann wie in der Oberfläche: Weltkugel + Name + Domain."""
    name, dom = settings.brand_display(s)
    f = s["brand_logo"]
    p = cfg().branding_dir / f if f else None
    if p and p.suffix.lower() in (".png", ".jpg", ".jpeg") and p.exists():
        data = p.read_bytes()
        dims = mailicon.image_size(data)
        if dims and dims[0] > 0 and dims[1] > 0 and len(data) <= LOGO_EMBED_MAX:
            h = min(52, dims[1])
            w = round(dims[0] * h / dims[1])
            if w > 360:
                w, h = 360, max(1, round(dims[1] * 360 / dims[0]))
            mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
            mail.images.append(("logo@ees", mime, data))
            return {"kind": "image", "src": "cid:logo@ees", "w": w, "h": h, "name": name}
        return {"kind": "image", "src": f"{settings.base_url()}/brand/logo", "w": None, "h": 52, "name": name}
    mail.images.append(("icon@ees", "image/png", mailicon.globe_png(s["brand_color"], s["brand_accent"], 88)))
    return {"kind": "generated", "src": "cid:icon@ees", "name": name, "dom": dom}


def render(mail: Mail) -> tuple[str, str]:
    s = settings.get_all()
    mail.images = []
    html = _env.get_template("base.html").render(m=mail, s=s, base_url=settings.base_url(),
                                                  brand=settings.brand_full(s), logo=_logo(s, mail))
    text = re.sub(r"<head.*?</head>|<!--.*?-->", "", html, flags=re.S | re.I)  # Outlook-Sonderteile nicht doppelt
    text = re.sub(r"<(br|/p|/tr|/h1|/div)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>",
                  lambda mo: mo.group(1) if mo.group(2).strip() == mo.group(1) else f"{mo.group(2)}: {mo.group(1)}",
                  text, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = "\n".join(" ".join(line.split()) for line in unescape(text).splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return html, text


# ------------------------------------------------------------------ Microsoft Graph

_token_lock = threading.Lock()
_token: dict = {"value": None, "exp": 0.0, "key": None}


def _graph_token(s: dict) -> str:
    key = (s["graph_tenant_id"], s["graph_client_id"], s["graph_client_secret"])
    with _token_lock:
        if _token["value"] and _token["key"] == key and _token["exp"] > time.time() + 60:
            return _token["value"]
        if not all(key):
            raise MailError("Microsoft-365-Zugangsdaten sind nicht vollständig eingerichtet.")
        r = httpx.post(f"https://login.microsoftonline.com/{s['graph_tenant_id']}/oauth2/v2.0/token",
                       data={"client_id": s["graph_client_id"], "client_secret": s["graph_client_secret"],
                             "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"},
                       timeout=30)
        if r.status_code != 200:
            try:
                detail = r.json().get("error_description", r.text)
            except ValueError:
                detail = r.text
            raise MailError(f"Anmeldung bei Microsoft fehlgeschlagen: {detail[:400]}")
        data = r.json()
        _token.update(value=data["access_token"], exp=time.time() + int(data.get("expires_in", 3600)), key=key)
        return _token["value"]


def _token_claims(tok: str) -> dict:
    """Liest die Angaben im Microsoft-Zugriffstoken (nur zur Fehlerdiagnose, keine Prüfung der Signatur)."""
    import base64
    import json
    try:
        part = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def _graph_diagnosis(tok: str, sender: str) -> str:
    """Erklärt einen 401/403 von Microsoft Graph anhand der tatsächlich erteilten Berechtigungen."""
    roles = _token_claims(tok).get("roles") or []
    if "Mail.Send" not in roles:
        have = ", ".join(roles) if roles else "keine"
        return ("Microsoft hat der App keine Anwendungsberechtigung „Mail.Send“ erteilt (im Zugriffstoken enthalten: "
                f"{have}). Prüfen Sie in Entra unter „API-Berechtigungen“, dass „Mail.Send“ vom Typ "
                "„Anwendung“ ist (nicht „Delegiert“) und die Administratorzustimmung erteilt wurde. Nach dem Erteilen "
                "kann es einige Minuten dauern, bis Microsoft die Berechtigung übernimmt.")
    return ("Die App besitzt die Berechtigung „Mail.Send“, Exchange Online verweigert aber den Versand im Namen von "
            f"{sender}. Mögliche Ursachen: (1) {sender} ist kein Postfach in diesem Microsoft-365-Mandanten "
            "(z. B. nur ein Alias, ein Gast oder eine Adresse eines anderen Anbieters) – als Absender muss ein "
            "Benutzer- oder freigegebenes Postfach angegeben sein; (2) in Exchange Online beschränkt eine "
            "„Application Access Policy“ bzw. eine RBAC-Rolle für Anwendungen die App auf bestimmte Postfächer – "
            "dann muss " + sender + " in diese Gruppe bzw. diesen Bereich aufgenommen werden.")


def _send_graph(s: dict, mail: Mail, html: str) -> None:
    from urllib.parse import quote
    msg = {
        "subject": mail.subject,
        "body": {"contentType": "HTML", "content": html},
        "toRecipients": [{"emailAddress": {"address": mail.to}}],
    }
    if mail.images:
        import base64
        msg["attachments"] = [{"@odata.type": "#microsoft.graph.fileAttachment", "name": cid.split("@")[0] + (
            ".png" if typ == "image/png" else ".jpg"), "contentType": typ, "contentBytes": base64.b64encode(data).decode(),
            "isInline": True, "contentId": cid} for cid, typ, data in mail.images]
    if mail.reply_to:
        msg["replyTo"] = [{"emailAddress": {"address": mail.reply_to}}]
    payload = {"message": msg, "saveToSentItems": bool(mail.save_to_sent and s["save_to_sent"])}
    url = f"https://graph.microsoft.com/v1.0/users/{quote(mail.sender_email, safe='@')}/sendMail"
    for attempt in (1, 2):
        tok = _graph_token(s)
        r = httpx.post(url, headers={"Authorization": f"Bearer {tok}"}, json=payload, timeout=60)
        if r.status_code in (200, 202):
            return
        if r.status_code in (401, 403) and attempt == 1:
            # Token evtl. vor dem Erteilen der Berechtigung geholt -> verwerfen und einmal neu anmelden
            with _token_lock:
                _token.update(value=None, exp=0.0, key=None)
            continue
        break
    try:
        err = r.json().get("error", {})
        detail = f"{err.get('code')}: {err.get('message')}"
    except ValueError:
        detail = r.text[:400]
    hint = f" – {_graph_diagnosis(tok, mail.sender_email)}" if r.status_code in (401, 403) else ""
    raise MailError(f"Versand über Microsoft 365 fehlgeschlagen ({r.status_code}) – {detail}{hint}")


# ------------------------------------------------------------------ SMTP

def _build_mime(mail: Mail, html: str, text: str) -> EmailMessage:
    m = EmailMessage()
    m["From"] = email.utils.formataddr((mail.sender_name, mail.sender_email))
    m["To"] = mail.to
    m["Subject"] = mail.subject
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = email.utils.make_msgid(domain=mail.sender_email.split("@")[-1])
    if mail.reply_to:
        m["Reply-To"] = mail.reply_to
    m.set_content(text)
    m.add_alternative(html, subtype="html")
    if mail.images:
        part = m.get_payload()[1]
        for cid, typ, data in mail.images:
            maintype, subtype = typ.split("/")
            part.add_related(data, maintype, subtype, cid=f"<{cid}>", disposition="inline",
                             filename=cid.split("@")[0] + "." + ("png" if subtype == "png" else "jpg"))
    return m


def _send_smtp(s: dict, mail: Mail, mime: EmailMessage) -> None:
    host, port, sec = s["smtp_host"], int(s["smtp_port"]), s["smtp_security"]
    if not host:
        raise MailError("SMTP-Server ist nicht eingerichtet.")
    ctx = ssl.create_default_context()
    try:
        if sec == "ssl":
            conn = smtplib.SMTP_SSL(host, port, context=ctx, timeout=60)
        else:
            conn = smtplib.SMTP(host, port, timeout=60)
        with conn:
            if sec == "starttls":
                conn.starttls(context=ctx)
            if s["smtp_user"]:
                conn.login(s["smtp_user"], s["smtp_password"])
            conn.send_message(mime)
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"SMTP-Versand fehlgeschlagen: {e}") from e
    if mail.save_to_sent and s["save_to_sent"] and s["imap_host"]:
        try:
            with imaplib.IMAP4_SSL(s["imap_host"], int(s["imap_port"]), ssl_context=ctx) as imap:
                imap.login(s["smtp_user"], s["smtp_password"])
                imap.append(_imap_mailbox(s["imap_sent_folder"]), "\\Seen", imaplib.Time2Internaldate(time.time()),
                            mime.as_bytes())
        except (imaplib.IMAP4.error, OSError):
            pass  # Versand war erfolgreich; Ablage im Gesendet-Ordner ist optional


def _imap_mailbox(name: str) -> str:
    """Ordnername für IMAP: Umlaute in modifiziertem UTF-7, Leerzeichen in Anführungszeichen
    (z. B. „Gesendete Elemente“)."""
    name = (name or "Sent").strip().strip('"')
    out, buf = [], ""

    def flush():
        nonlocal buf
        if buf:
            import base64
            out.append("&" + base64.b64encode(buf.encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-")
            buf = ""
    for ch in name:
        if 0x20 <= ord(ch) <= 0x7e:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf += ch
    flush()
    enc = "".join(out)
    return '"' + enc.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ------------------------------------------------------------------ Oeffentliche Funktion

def _one_line(v: str) -> str:
    """Kopfzeilen dürfen keine Zeilenumbrüche enthalten (Schutz vor Header-Injection)."""
    return " ".join(str(v or "").split())


def send(mail: Mail) -> None:
    mail.subject = _one_line(mail.subject)[:300]
    mail.sender_name = _one_line(mail.sender_name)[:120]
    mail.to = _one_line(mail.to)
    if mail.reply_to:
        mail.reply_to = _one_line(mail.reply_to)
    html, text = render(mail)
    s = settings.get_all()
    if cfg().mail_debug:
        mime = _build_mime(mail, html, text)
        out = cfg().data_dir / "maildebug" / f"{time.time():.6f}-{re.sub(r'[^a-z0-9]', '_', mail.to.lower())}.eml"
        out.write_bytes(mime.as_bytes())
        return
    if s["mail_backend"] == "smtp":
        _send_smtp(s, mail, _build_mime(mail, html, text))
    elif s["mail_backend"] == "exchange":
        from . import exchange
        try:
            exchange.send(s, mail.sender_email, _build_mime(mail, html, text).as_bytes(),
                          bool(mail.save_to_sent and s["save_to_sent"]))
        except exchange.ExchangeError as e:
            raise MailError(f"Versand über Exchange fehlgeschlagen – {e}") from e
    else:
        _send_graph(s, mail, html)


def system_sender() -> str:
    from . import db
    s = settings.get("system_sender")
    if s:
        return s
    row = db.one("SELECT email FROM users WHERE is_admin=1 AND active=1 ORDER BY id LIMIT 1")
    return row["email"] if row else ""
