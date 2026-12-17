"""Fachlogik: Sendungen anlegen, Mails versenden, Schlüssel entsperren, Aufräumen."""
import json
import logging
import re
import sqlite3

from . import clamav, crypto, db, mailer, settings, storage
from .config import cfg
from .i18n import fmt_date, fmt_size, t

log = logging.getLogger("ees")
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


class ServiceError(Exception):
    pass


# ------------------------------------------------------------------ Gültigkeit von Upload-Anfragen

MIN_REQUEST_MINUTES = 5          # kürzeste Gültigkeit eines Upload-Links
UPLOAD_GRACE_SECONDS = 6 * 3600  # vor Ablauf begonnene Uploads dürfen so lange noch fertig werden


def request_minutes(days, minutes, max_days: int) -> int | None:
    """Gültigkeit aus Tagen + Minuten (in Minuten). None, wenn kürzer als MIN_REQUEST_MINUTES."""
    try:
        days, minutes = max(0, int(days or 0)), max(0, int(minutes or 0))
    except (TypeError, ValueError):
        return None
    total = min(days * 1440 + min(minutes, 1439), max(1, max_days) * 1440)
    return total if total >= MIN_REQUEST_MINUTES else None


def validity_note(lang: str, expires: int, minutes: int) -> str:
    """Hinweis in der Einladungsmail; bei kurzen Links mit Dauer, damit sofort klar ist, dass es eilt."""
    if minutes < 1440:
        dur = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 and minutes % 60 else (
            f"{minutes // 60} h" if minutes >= 60 else f"{minutes} min")
        return t(lang, "mail_valid_short", duration=dur, date=fmt_date(expires, lang))
    return t(lang, "mail_valid_until", date=fmt_date(expires, lang))


def parse_recipients(raw: str) -> list[str]:
    parts = [p.strip().strip("<>").lower() for p in re.split(r"[,;\s]+", raw or "") if p.strip()]
    out = []
    for p in parts:
        if not EMAIL_RE.match(p):
            raise ServiceError(f"Ungültige E-Mail-Adresse: {p}")
        if p not in out:
            out.append(p)
    if not out:
        raise ServiceError("Bitte mindestens einen Empfänger angeben.")
    if len(out) > 50:
        raise ServiceError("Maximal 50 Empfänger pro Sendung.")
    return out


def recipient_url(token: str) -> str:
    return f"{settings.base_url()}/d/{token}"


def files_of(package_id: int) -> list[sqlite3.Row]:
    return db.all_("SELECT * FROM files WHERE package_id=? ORDER BY id", package_id)


# ------------------------------------------------------------------ Versand

def create_package(owner: sqlite3.Row, *, kind: str, recipients: list[str], subject: str, body: str,
                   upload_ids: list[str], password: str = "", access_password: str = "", expiry_days: int,
                   max_downloads: int, notify_access: bool, allow_reply: bool, lang: str) -> int:
    s = settings.get_all()
    if kind not in ("transfer", "secure"):
        raise ServiceError("Unbekannte Sendungsart")
    expiry_days = max(1, min(int(expiry_days), int(s["max_expiry_days"])))
    lang = lang if lang in ("de", "en") else "de"
    if kind == "secure":
        if len(password) < s["min_password_length"]:
            raise ServiceError(f"Das Passwort muss mindestens {s['min_password_length']} Zeichen lang sein.")
        if not body.strip() and not upload_ids:
            raise ServiceError("Bitte eine Nachricht eingeben oder Dateien anhängen.")
    else:
        if not upload_ids:
            raise ServiceError("Bitte mindestens eine Datei hochladen.")
        if access_password and len(access_password) < 4:
            raise ServiceError("Das Download-Passwort ist zu kurz.")

    key = salt = wrapped = body_enc = None
    plain_body = body
    if kind == "secure":
        key, salt, wrapped = crypto.protect_new_key(password)
        body_enc = crypto.encrypt_bytes(key, body.encode(), b"body")
        plain_body = ""
    access_hash = None
    if kind == "transfer" and access_password:
        from .security import hash_password
        access_hash = hash_password(access_password)

    pid = db.run(
        "INSERT INTO packages(owner_id, kind, subject, body, body_enc, encrypted, kdf_salt, wrapped_key, "
        "access_pw_hash, lang, expires_at, max_downloads, notify_access, allow_reply, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        owner["id"], kind, subject.strip()[:300], plain_body, body_enc, 1 if key else 0, salt, wrapped,
        access_hash, lang, db.now() + expiry_days * 86400, max(0, min(int(max_downloads), 100000)), 1 if notify_access else 0,
        1 if (allow_reply and kind == "secure") else 0, db.now())
    try:
        storage.attach_uploads(pid, upload_ids, "user", str(owner["id"]), key, scanner("user"))
    except Exception:
        storage.delete_package_files(pid)
        db.run("DELETE FROM packages WHERE id=?", pid)
        raise
    from .security import token
    for addr in recipients:
        db.run("INSERT INTO recipients(package_id, email, token) VALUES (?,?,?)", pid, addr, token(24))
        db.run("INSERT INTO contacts(owner_id, email) VALUES (?,?) ON CONFLICT DO NOTHING", owner["id"], addr)
    db.log_event("created", pid, user_id=owner["id"], detail=f"{len(recipients)} Empfänger")
    for r in db.all_("SELECT * FROM recipients WHERE package_id=?", pid):
        try:
            send_recipient_mail(pid, r["id"])
        except mailer.MailError:
            pass  # wird protokolliert; die Sendungsansicht bietet "erneut senden" an
    return pid


def send_recipient_mail(package_id: int, recipient_id: int) -> None:
    p = db.one("SELECT p.*, u.name AS owner_name, u.email AS owner_email, u.signature FROM packages p "
               "JOIN users u ON u.id=p.owner_id WHERE p.id=?", package_id)
    r = db.one("SELECT * FROM recipients WHERE id=? AND package_id=?", recipient_id, package_id)
    if not p or not r:
        raise ServiceError("Empfänger nicht gefunden.")
    brand = settings.brand_full()
    lang = p["lang"]
    sender = p["owner_name"]
    if p["kind"] == "secure":
        title = t(lang, "secure_from", sender=sender)
        paragraphs = [t(lang, "mail_secure_intro", sender=sender, email=p["owner_email"], brand=brand)]
        notes = [t(lang, "mail_secure_pw"), t(lang, "mail_valid_until", date=fmt_date(p["expires_at"], lang))]
        button = (t(lang, "mail_button_secure"), recipient_url(r["token"]))
        message, files = "", []
        if p["signature"]:
            paragraphs.append(p["signature"])
    else:
        title = t(lang, "files_from", sender=sender)
        paragraphs = [t(lang, "mail_files_intro", sender=sender, email=p["owner_email"], brand=brand)]
        notes = [t(lang, "mail_valid_until", date=fmt_date(p["expires_at"], lang))]
        if p["access_pw_hash"]:
            notes.insert(0, t(lang, "password_needed"))
        button = (t(lang, "mail_button_files"), recipient_url(r["token"]))
        message = p["body"] + (("\n\n-- \n" + p["signature"]) if p["signature"] else "")
        files = [(f["name"], fmt_size(f["size"])) for f in files_of(package_id)]
    mail = mailer.Mail(sender_email=p["owner_email"], sender_name=sender, to=r["email"],
                       subject=p["subject"] or title, title=title, paragraphs=paragraphs, message=message,
                       message_label=t(lang, "mail_message"), files=files, files_label=t(lang, "mail_files"),
                       button=button, notes=notes, link_hint=t(lang, "mail_link_hint"),
                       footer=t(lang, "mail_footer", brand=brand), reply_to=p["owner_email"], save_to_sent=True)
    try:
        mailer.send(mail)
    except mailer.MailError as e:
        db.log_event("mail_failed", package_id, recipient_id=recipient_id, detail=str(e)[:500])
        raise
    db.log_event("mail_sent", package_id, recipient_id=recipient_id)


def notify_owner(owner_id: int, subject: str, title: str, paragraphs: list[str], link_path: str) -> None:
    owner = db.one("SELECT * FROM users WHERE id=?", owner_id)
    if not owner or not owner["active"]:
        return
    sender = settings.get("system_sender") or owner["email"]
    brand = settings.brand_full()
    mail = mailer.Mail(sender_email=sender, sender_name=brand, to=owner["email"], subject=f"[{brand}] {subject}",
                       title=title, paragraphs=paragraphs, button=(f"In {settings.get('brand_name')} ansehen", settings.base_url() + link_path),
                       footer=f"Automatische Benachrichtigung von {brand}.")
    try:
        mailer.send(mail)
    except mailer.MailError as e:
        log.warning("Benachrichtigung an %s fehlgeschlagen: %s", owner["email"], e)


# ------------------------------------------------------------------ Schlüssel

def unlock_package(p: sqlite3.Row, password: str) -> bytes:
    """Liefert den Sendungsschlüssel; wirft InvalidTag bei falschem Passwort."""
    if p["kind"] == "reply":
        parent = db.one("SELECT * FROM packages WHERE id=?", p["parent_id"])
        if not parent:
            raise ServiceError("Die ursprüngliche Nachricht ist nicht mehr vorhanden.")
        return unlock_package(parent, password)
    if p["kind"] == "inbound":
        req = db.one("SELECT * FROM upload_requests WHERE id=?", p["request_id"])
        if not req or not req["pubkey"] or not req["wrapped_priv"] or not p["wrapped_key"]:
            raise ServiceError("Der Schlüssel der zugehörigen Upload-Anfrage ist nicht mehr vorhanden.")
        return crypto.unseal_key(password, req["kdf_salt"], req["wrapped_priv"], req["pubkey"], p["wrapped_key"])
    if not p["encrypted"] or not p["kdf_salt"] or not p["wrapped_key"]:
        raise ServiceError("Diese Sendung ist nicht mit einem Passwort verschlüsselt.")
    return crypto.unlock_key(password, p["kdf_salt"], p["wrapped_key"])


def decrypt_body(p: sqlite3.Row, key: bytes | None) -> str:
    if not p["encrypted"]:
        return p["body"]
    if key is None or p["body_enc"] is None:
        return ""
    return crypto.decrypt_bytes(key, p["body_enc"], b"body").decode()


# ------------------------------------------------------------------ Virenscan

SCAN_LIMIT = 1990 * 1024 * 1024  # ClamAV prüft höchstens 2 GiB (clamd.conf: StreamMaxLength 2000M)


def scan_upload(upload_id: str) -> tuple[str, str]:
    up = db.one("SELECT * FROM uploads WHERE id=?", upload_id)
    if up["size"] > SCAN_LIMIT:
        status, detail = "error", "Datei zu groß für die Virenprüfung (über 2 GB)"
    else:
        status, detail = clamav.scan_stream(storage.iter_upload(up))
    db.run("UPDATE uploads SET scan_status=?, scan_detail=? WHERE id=?", status, detail, upload_id)
    return status, detail


def should_scan(owner_kind: str) -> bool:
    if not settings.get("clamav_enabled") or not cfg().clamav_installed:
        return False
    return owner_kind != "user" or settings.get("clamav_scan_outgoing")


def scanner(owner_kind: str):
    """Prüffunktion für attach_uploads (None, wenn für diese Art nicht geprüft wird)."""
    return scan_upload if should_scan(owner_kind) else None


# ------------------------------------------------------------------ Aufräumen

def expire_package(pid: int, reason: str = "expired", user_id: int | None = None) -> None:
    storage.delete_package_files(pid)
    db.run("UPDATE packages SET status=?, body_enc=NULL, body='', kdf_salt=NULL, wrapped_key=NULL, deleted_at=? "
           "WHERE id=?", reason, db.now(), pid)
    for child in db.all_("SELECT id FROM packages WHERE parent_id=? AND status='active'", pid):
        expire_package(child["id"], reason)
    db.log_event("deleted" if reason == "deleted" else "expired", pid, user_id=user_id)


def purge_package(pid: int) -> bool:
    """Gelöschten/abgelaufenen Eintrag samt Empfängern und Protokoll endgültig entfernen."""
    p = db.one("SELECT status FROM packages WHERE id=?", pid)
    if not p or p["status"] == "active":
        return False
    if db.one("SELECT 1 FROM packages WHERE parent_id=? AND status='active'", pid):
        return False  # noch eine aktive Antwort im Eingang, die auf diese Nachricht verweist
    storage.delete_package_files(pid)
    db.run("DELETE FROM packages WHERE id=?", pid)  # Empfänger, Dateien, Protokoll, Antworten: ON DELETE CASCADE
    return True


def delete_request(owner_id: int, rid: int) -> bool:
    """Upload-Anfrage löschen: der Link wird sofort ungültig, angefangene Uploads werden verworfen.

    Liegen aus der Anfrage noch Dateien im Eingang, bleibt ein ausgeblendeter Rest (Titel und Schlüssel)
    erhalten, damit sie sich weiter öffnen lassen; cleanup() entfernt ihn, sobald nichts mehr darauf verweist.
    """
    req = db.one("SELECT id FROM upload_requests WHERE id=? AND owner_id=? AND status<>'deleted'", rid, owner_id)
    if not req:
        return False
    for up in db.all_("SELECT id FROM uploads WHERE owner_kind='request' AND owner_ref=?", str(rid)):
        storage.delete_upload(up["id"])
    if db.one("SELECT 1 FROM packages WHERE request_id=?", rid):
        db.run("UPDATE upload_requests SET status='deleted', message='', recipient_email=NULL WHERE id=?", rid)
    else:
        db.run("DELETE FROM upload_requests WHERE id=?", rid)
    return True


def delete_finished_requests(owner_id: int) -> int:
    """Alle beendeten Upload-Anfragen löschen: geschlossen, abgelaufen oder (einmalig) schon genutzt."""
    now = db.now()
    rows = db.all_("SELECT id FROM upload_requests WHERE owner_id=? AND (status IN ('closed','expired') "
                   "OR (status='active' AND (expires_at<? OR (multi_use=0 AND used_count>0))))", owner_id, now)
    return sum(delete_request(owner_id, r["id"]) for r in rows)


def purge_inactive(owner_id: int, kinds: tuple[str, ...]) -> int:
    marks = ",".join("?" * len(kinds))
    rows = db.all_(f"SELECT id FROM packages WHERE owner_id=? AND status<>'active' AND kind IN ({marks})",
                   owner_id, *kinds)
    return sum(purge_package(r["id"]) for r in rows)


def cleanup() -> dict:
    now = db.now()
    n_exp = 0
    for p in db.all_("SELECT id FROM packages WHERE status='active' AND expires_at < ?", now):
        expire_package(p["id"])
        n_exp += 1
    db.run("UPDATE upload_requests SET status='expired' WHERE status='active' AND expires_at<?", now)
    # Den privaten Schlüssel erst verwerfen, wenn keine Dateien aus dieser Anfrage mehr im Eingang liegen –
    # sonst ließen sich bereits empfangene Dateien nach Ablauf der Anfrage nicht mehr öffnen
    # (abgelaufene Anfragen erst nach der Nachfrist, in der begonnene Uploads noch fertig werden dürfen)
    db.run("UPDATE upload_requests SET wrapped_priv=NULL WHERE status<>'active' AND wrapped_priv IS NOT NULL "
           "AND (status<>'expired' OR expires_at<?) "
           "AND NOT EXISTS (SELECT 1 FROM packages p WHERE p.request_id=upload_requests.id AND p.status='active')",
           now - UPLOAD_GRACE_SECONDS)
    # gelöschte Anfragen endgültig entfernen, sobald keine Sendung mehr darauf verweist
    db.run("DELETE FROM upload_requests WHERE status='deleted' "
           "AND NOT EXISTS (SELECT 1 FROM packages p WHERE p.request_id=upload_requests.id)")
    for up in db.all_("SELECT id FROM uploads WHERE created_at < ?", now - 2 * 86400):
        storage.delete_upload(up["id"])
    # verwaiste Dateien ohne Datenbankeintrag
    known = {r["id"] for r in db.all_("SELECT id FROM uploads")}
    for f in cfg().uploads_dir.glob("*.part"):
        if f.stem not in known and f.stat().st_mtime < now - 3600:
            f.unlink(missing_ok=True)
    db.run("DELETE FROM user_tokens WHERE expires_at < ?", now)
    db.run("DELETE FROM sessions WHERE last_seen < ?", now - 8 * 86400)
    db.run("DELETE FROM events WHERE ts < ? AND package_id IS NULL", now - 365 * 86400)
    days = settings.get("deleted_retention_days")
    if days and days > 0:
        for p in db.all_("SELECT id FROM packages WHERE status<>'active' AND deleted_at < ?", now - days * 86400):
            purge_package(p["id"])
    from . import signing
    signing.cleanup()
    settings.set_("last_cleanup", now)
    check_storage()
    return {"expired": n_exp}


def check_storage() -> None:
    usage = storage.disk_usage()
    if usage["percent"] < settings.get("storage_warn_percent"):
        return
    if db.now() - settings.get("last_storage_warning") < 86400:
        return
    settings.set_("last_storage_warning", db.now())
    for a in db.all_("SELECT id FROM users WHERE is_admin=1 AND active=1"):
        notify_owner(a["id"], "Speicherplatz wird knapp", "Speicherplatz wird knapp",
                     [f"Der Speicher des Servers ist zu {usage['percent']} % belegt "
                      f"(frei: {fmt_size(usage['free'])}).",
                      "Bitte löschen Sie nicht mehr benötigte Sendungen oder vergrößern Sie den Speicher."],
                     "/admin/system")


def package_stats(owner_id: int | None = None) -> dict:
    where, args = ("WHERE owner_id=?", (owner_id,)) if owner_id else ("", ())
    out = "kind IN ('transfer','secure')"
    inn = "kind IN ('inbound','reply')"
    row = db.one(f"SELECT SUM({out}) AS total, SUM(status='active' AND {out}) AS active, "
                 f"SUM(kind='transfer') AS transfers, SUM(kind='secure') AS secure, "
                 f"SUM(status='active' AND {inn}) AS inbox_active, SUM({inn}) AS inbox_total FROM packages {where}", *args)
    return {k: (row[k] or 0) for k in row.keys()}


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def secret_expiry_warning() -> str | None:
    """Warnung, wenn der Microsoft-365-Clientschlüssel bald abläuft."""
    import datetime
    v = settings.get_all()
    if v["mail_backend"] != "graph" or not v["graph_secret_expiry"]:
        return None
    try:
        exp = datetime.date.fromisoformat(v["graph_secret_expiry"])
    except ValueError:
        return None
    days = (exp - datetime.date.today()).days
    if days > 30:
        return None
    if days < 0:
        return "Der Microsoft-365-Clientschlüssel ist abgelaufen! Mails können nicht mehr versendet werden."
    return f"Der Microsoft-365-Clientschlüssel läuft in {days} Tagen ab. Bitte rechtzeitig erneuern."
