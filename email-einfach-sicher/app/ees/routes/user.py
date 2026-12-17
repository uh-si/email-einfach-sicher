"""Oberfläche für angemeldete Benutzer."""
import io
import sqlite3
from pathlib import Path

import pyotp
import segno
from fastapi import APIRouter, Depends, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .. import contacts_import as contacts_import_mod
from .. import crypto, db, mailer, services, settings, storage
from ..crypto import InvalidTag
from ..security import (client_ip, csrf_check, hash_password, owner_keys, token, verify_password)
from ..web import NotFound, form_bool, redirect, render, require_user
from . import downloads, uploads
from .auth import password_problem

router = APIRouter(dependencies=[Depends(csrf_check)])


def _own_package(user, pid: int):
    p = db.one("SELECT * FROM packages WHERE id=?", pid)
    if not p:
        raise NotFound()
    if p["owner_id"] != user["id"] and not user["is_admin"]:
        raise NotFound()
    return p


def _key_slot(request: Request, pid: int) -> str:
    return f"{request.state.session['id']}:{pid}"


def _cached_key(request: Request, p) -> bytes | None:
    if not p["encrypted"]:
        return None
    return owner_keys.get(_key_slot(request, p["id"]))


# ------------------------------------------------------------------ Start

@router.get("/")
def dashboard(request: Request):
    user = require_user(request)
    recent = db.all_("SELECT p.*, (SELECT COUNT(*) FROM recipients r WHERE r.package_id=p.id) AS n_rcpt, "
                     "(SELECT COUNT(*) FROM recipients r WHERE r.package_id=p.id AND r.first_access_at IS NOT NULL)"
                     " AS n_opened FROM packages p WHERE owner_id=? AND kind IN ('transfer','secure') "
                     "ORDER BY id DESC LIMIT 8", user["id"])
    unread = db.one("SELECT COUNT(*) AS n FROM packages WHERE owner_id=? AND kind IN ('inbound','reply') "
                    "AND is_read=0 AND status='active'", user["id"])["n"]
    n_inactive = db.one("SELECT COUNT(*) AS n FROM packages WHERE owner_id=? AND status<>'active' "
                        "AND kind IN ('transfer','secure')", user["id"])["n"]
    return render(request, "dashboard.html", recent=recent, unread=unread, n_inactive=n_inactive,
                  expiry_warning=services.secret_expiry_warning() if user["is_admin"] else None,
                  stats=services.package_stats(user["id"]), usage=storage.disk_usage() if user["is_admin"] else None)


# ------------------------------------------------------------------ Uploads (API)

@router.post("/api/uploads")
async def api_upload_create(request: Request):
    user = await run_in_threadpool(require_user, request)
    return await uploads.create(request, "user", str(user["id"]))


@router.get("/api/uploads/{uid}")
def api_upload_status(request: Request, uid: str):
    user = require_user(request)
    return uploads.status(uid, "user", str(user["id"]))


@router.put("/api/uploads/{uid}")
async def api_upload_put(request: Request, uid: str):
    user = await run_in_threadpool(require_user, request)
    return await uploads.put(request, uid, "user", str(user["id"]))


@router.delete("/api/uploads/{uid}")
def api_upload_delete(request: Request, uid: str):
    user = require_user(request)
    return uploads.delete(uid, "user", str(user["id"]))


@router.get("/api/contacts")
def api_contacts(request: Request):
    user = require_user(request)
    rows = db.all_("SELECT name, email, company FROM contacts WHERE owner_id=? AND email IS NOT NULL ORDER BY name, email", user["id"])
    return JSONResponse([dict(r) for r in rows])


# ------------------------------------------------------------------ Neue Sendung

@router.get("/compose")
def compose_form(request: Request, mode: str = "transfer", tpl: int = 0, to: str = "", att: str = "",
                 subject: str = ""):
    user = require_user(request)
    keep = []
    for uid in [u for u in att.split(",") if u.strip()][:20]:  # z. B. PDF aus dem Dokument-Editor
        row = db.one("SELECT id, name, size, received FROM uploads WHERE id=? AND owner_kind='user' AND owner_ref=?",
                     uid, str(user["id"]))
        if row and row["received"] == row["size"]:
            keep.append(dict(row))
    tpl_row = db.one("SELECT * FROM mail_templates WHERE id=? AND owner_id=?", tpl, user["id"]) if tpl else None
    tpls = db.all_("SELECT id, name FROM mail_templates WHERE owner_id=? ORDER BY name", user["id"])
    contacts = db.all_("SELECT name, email FROM contacts WHERE owner_id=? AND email IS NOT NULL ORDER BY name, email", user["id"])
    return render(request, "compose.html", mode="secure" if mode == "secure" else "transfer", tpl=tpl_row,
                  tpls=tpls, contacts=contacts, form={"recipients": to, "subject": subject[:300]}, kept_uploads=keep,
                  docs=db.all_("SELECT id, title FROM documents WHERE owner_id=? AND is_template=0 "
                               "ORDER BY updated_at DESC LIMIT 50", user["id"]))


@router.post("/compose")
def compose_submit(request: Request, mode: str = Form("transfer"), recipients: str = Form(""),
                   subject: str = Form(""), body: str = Form(""), upload_ids: str = Form(""),
                   password: str = Form(""), access_password: str = Form(""), expiry_days: int = Form(14),
                   max_downloads: int = Form(0), notify_access: str = Form(""), allow_reply: str = Form(""),
                   lang: str = Form("de")):
    user = require_user(request)
    ids = [u for u in upload_ids.split(",") if u.strip()]
    try:
        rcpts = services.parse_recipients(recipients)
        pid = services.create_package(user, kind=mode, recipients=rcpts, subject=subject, body=body,
                                      upload_ids=ids, password=password, access_password=access_password,
                                      expiry_days=expiry_days, max_downloads=max_downloads,
                                      notify_access=form_bool(notify_access), allow_reply=form_bool(allow_reply),
                                      lang=lang)
    except (services.ServiceError, storage.UploadError) as e:
        tpls = db.all_("SELECT id, name FROM mail_templates WHERE owner_id=? ORDER BY name", user["id"])
        contacts = db.all_("SELECT name, email FROM contacts WHERE owner_id=? AND email IS NOT NULL ORDER BY name, email", user["id"])
        keep = []
        for uid in ids:
            row = db.one("SELECT id, name, size, received FROM uploads WHERE id=? AND owner_kind='user' AND "
                         "owner_ref=?", uid, str(user["id"]))
            if row and row["received"] == row["size"]:
                keep.append(dict(row))
        return render(request, "compose.html", mode=mode, tpls=tpls, contacts=contacts, error=str(e), tpl=None,
                      form=dict(recipients=recipients, subject=subject, body=body, expiry_days=expiry_days,
                                max_downloads=max_downloads, notify_access=form_bool(notify_access),
                                allow_reply=form_bool(allow_reply), lang=lang), kept_uploads=keep)
    p = db.one("SELECT * FROM packages WHERE id=?", pid)
    failed = db.one("SELECT COUNT(*) AS n FROM events WHERE package_id=? AND type='mail_failed'", pid)["n"]
    if p["kind"] == "secure":
        msg = ("Die vertrauliche Nachricht wurde versendet. Denken Sie daran, dem Empfänger das Passwort "
               "auf einem anderen Weg mitzuteilen (z. B. telefonisch).")
    else:
        msg = "Die Dateien wurden bereitgestellt und die Empfänger benachrichtigt."
    if failed:
        err = db.one("SELECT detail FROM events WHERE package_id=? AND type='mail_failed' ORDER BY id DESC LIMIT 1",
                     pid)["detail"]
        return redirect(f"/sent/{pid}", f"Die Sendung wurde gespeichert, aber mindestens eine Mail konnte nicht "
                        f"versendet werden ({err}). Prüfen Sie die Mail-Einstellungen und nutzen Sie danach "
                        "\"Mail erneut senden\".", "error")
    return redirect(f"/sent/{pid}", msg)


# ------------------------------------------------------------------ Gesendete Sendungen

@router.get("/sent")
def sent_list(request: Request, q: str = "", status: str = "active", all: str = ""):
    user = require_user(request)
    all = 1 if all == "1" else 0
    q = q.strip()[:200]
    where = ["p.kind IN ('transfer','secure')"]
    args: list = []
    if not (all and user["is_admin"]):
        where.append("p.owner_id=?")
        args.append(user["id"])
    if status in ("active", "expired", "deleted"):
        where.append("p.status=?" if status != "expired" else "p.status IN ('expired','deleted')")
        if status != "expired":
            args.append(status)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(p.subject LIKE ? ESCAPE '\\' OR p.id IN (SELECT package_id FROM recipients WHERE email LIKE ? ESCAPE '\\') "
                     "OR p.id IN (SELECT package_id FROM files WHERE name LIKE ? ESCAPE '\\'))")
        args += [like] * 3
    rows = db.all_(
        "SELECT p.*, u.name AS owner_name, "
        "(SELECT GROUP_CONCAT(email, ', ') FROM recipients r WHERE r.package_id=p.id) AS rcpts, "
        "(SELECT COUNT(*) FROM recipients r WHERE r.package_id=p.id AND r.first_access_at IS NOT NULL) AS n_opened, "
        "(SELECT COUNT(*) FROM recipients r WHERE r.package_id=p.id) AS n_rcpt, "
        "(SELECT COUNT(*) FROM files f WHERE f.package_id=p.id) AS n_files, "
        "(SELECT COALESCE(SUM(size),0) FROM files f WHERE f.package_id=p.id) AS total_size "
        f"FROM packages p LEFT JOIN users u ON u.id=p.owner_id WHERE {' AND '.join(where)} "
        "ORDER BY p.id DESC LIMIT 500", *args)
    n_inactive = db.one("SELECT COUNT(*) AS n FROM packages WHERE owner_id=? AND status<>'active' "
                        "AND kind IN ('transfer','secure')", user["id"])["n"]
    return render(request, "sent_list.html", rows=rows, q=q, status=status, all=all, n_inactive=n_inactive)


def _package_view(request: Request, user, p, template: str):
    key = _cached_key(request, p)
    body = None
    if not p["encrypted"]:
        body = p["body"]
    elif key:
        body = services.decrypt_body(p, key)
    recipients = db.all_("SELECT * FROM recipients WHERE package_id=? ORDER BY id", p["id"])
    files = services.files_of(p["id"])
    events = db.all_("SELECT e.*, r.email AS r_email, f.name AS f_name FROM events e "
                     "LEFT JOIN recipients r ON r.id=e.recipient_id LEFT JOIN files f ON f.id=e.file_id "
                     "WHERE e.package_id=? ORDER BY e.id DESC LIMIT 500", p["id"])
    dl_counts = {(r["recipient_id"], r["file_id"]): r["n"] for r in db.all_(
        "SELECT recipient_id, file_id, COUNT(*) AS n FROM events WHERE package_id=? AND type='download' "
        "GROUP BY recipient_id, file_id", p["id"])}
    replies = db.all_("SELECT p.*, (SELECT COUNT(*) FROM files f WHERE f.package_id=p.id) AS n_files "
                      "FROM packages p WHERE parent_id=? ORDER BY id DESC", p["id"])
    reply_bodies = {}
    if key:
        for rp in replies:
            if rp["status"] == "active":
                reply_bodies[rp["id"]] = services.decrypt_body(rp, key)
    owner = db.one("SELECT name, email FROM users WHERE id=?", p["owner_id"])
    request_row = db.one("SELECT * FROM upload_requests WHERE id=?", p["request_id"]) if p["request_id"] else None
    return render(request, template, p=p, body=body, unlocked=bool(key) or not p["encrypted"],
                  recipients=recipients, files=files, events=events, replies=replies, reply_bodies=reply_bodies,
                  dl_counts=dl_counts, owner=owner, req=request_row,
                  max_days=settings.get("max_expiry_days"))


@router.get("/sent/{pid}")
def sent_detail(request: Request, pid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    if p["kind"] in ("inbound", "reply"):
        return redirect(f"/inbox/{pid}")
    return _package_view(request, user, p, "sent_detail.html")


@router.post("/sent/{pid}/unlock")
@router.post("/inbox/{pid}/unlock")
def package_unlock(request: Request, pid: int, password: str = Form("")):
    user = require_user(request)
    p = _own_package(user, pid)
    back = f"/inbox/{pid}" if p["kind"] in ("inbound", "reply") else f"/sent/{pid}"
    if not limiter_ok(request, user):
        return redirect(back, "Zu viele Versuche. Bitte warten.", "error")
    try:
        key = services.unlock_package(p, password)
    except (InvalidTag, ValueError):
        return redirect(back, "Das Passwort ist falsch.", "error")
    except services.ServiceError as e:
        return redirect(back, str(e), "error")
    owner_keys.put(_key_slot(request, pid), key)
    return redirect(back, "Entsperrt – die Inhalte bleiben 15 Minuten lang sichtbar.")


def limiter_ok(request: Request, user) -> bool:
    from ..security import limiter
    return limiter.hit(f"unlock:{user['id']}:{client_ip(request)}", 20, 900)


@router.get("/sent/{pid}/file/{fid}")
@router.get("/inbox/{pid}/file/{fid}")
def package_file(request: Request, pid: int, fid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    f = db.one("SELECT * FROM files WHERE id=? AND package_id=?", fid, pid)
    if not f or p["status"] != "active":
        raise NotFound()
    key = _cached_key(request, p)
    if f["encrypted"] and not key:
        return redirect(f"/sent/{pid}", "Bitte zuerst mit dem Passwort entsperren.", "error")
    if downloads.is_first_request(request):
        db.log_event("owner_download", pid, file_id=fid, user_id=user["id"], ip=client_ip(request))
    return downloads.file_response(request, f, key)


@router.get("/inbox/{pid}/zip")
@router.get("/sent/{pid}/zip")
def package_zip(request: Request, pid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    files = services.files_of(pid)
    key = _cached_key(request, p)
    if p["status"] != "active" or not files:
        raise NotFound()
    if any(f["encrypted"] for f in files) and not key:
        back = f"/inbox/{pid}" if p["kind"] in ("inbound", "reply") else f"/sent/{pid}"
        return redirect(back, "Bitte zuerst mit dem Passwort entsperren.", "error")
    return downloads.zip_response(files, key, f"sendung-{pid}.zip")


@router.post("/sent/purge")
@router.post("/inbox/purge")
def packages_purge_all(request: Request):
    user = require_user(request)
    inbox = request.url.path.startswith("/inbox")
    n = services.purge_inactive(user["id"], ("inbound", "reply") if inbox else ("transfer", "secure"))
    msg = "Es gab keine gelöschten oder abgelaufenen Einträge." if not n else (
        "1 gelöschter Eintrag wurde endgültig entfernt." if n == 1 else f"{n} gelöschte Einträge wurden endgültig entfernt.")
    return redirect("/inbox" if inbox else "/sent?status=all", msg)


@router.post("/sent/{pid}/purge")
@router.post("/inbox/{pid}/purge")
def package_purge(request: Request, pid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    back = "/inbox" if p["kind"] in ("inbound", "reply") else "/sent"
    base = f"{back}/{pid}"
    if p["status"] == "active":
        return redirect(base, "Aktive Sendungen zuerst löschen.", "error")
    if not services.purge_package(pid):
        return redirect(base, "Der Eintrag kann erst entfernt werden, wenn die Antworten dazu gelöscht sind.", "error")
    return redirect(back, "Der Eintrag wurde endgültig entfernt.")


@router.post("/sent/{pid}/delete")
@router.post("/inbox/{pid}/delete")
def package_delete(request: Request, pid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    if p["status"] == "active":
        services.expire_package(pid, "deleted", user_id=user["id"])
    back = "/inbox" if p["kind"] in ("inbound", "reply") else "/sent"
    return redirect(back, "Die Sendung und alle Dateien wurden gelöscht.")


@router.post("/sent/{pid}/extend")
def package_extend(request: Request, pid: int, days: int = Form(7)):
    user = require_user(request)
    p = _own_package(user, pid)
    if p["status"] != "active":
        return redirect(f"/sent/{pid}", "Abgelaufene Sendungen können nicht verlängert werden.", "error")
    max_days = settings.get("max_expiry_days")
    new_exp = min(p["expires_at"] + max(1, days) * 86400, p["created_at"] + max_days * 86400 * 2)
    db.run("UPDATE packages SET expires_at=? WHERE id=?", new_exp, pid)
    db.log_event("extended", pid, user_id=user["id"], detail=f"{days} Tage")
    return redirect(f"/sent/{pid}", "Die Sendung wurde verlängert.")


@router.post("/sent/{pid}/resend/{rid}")
def package_resend(request: Request, pid: int, rid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    if p["status"] != "active":
        return redirect(f"/sent/{pid}", "Die Sendung ist nicht mehr aktiv.", "error")
    try:
        services.send_recipient_mail(pid, rid)
    except services.ServiceError as e:
        return redirect(f"/sent/{pid}", str(e), "error")
    except mailer.MailError as e:
        return redirect(f"/sent/{pid}", f"Versand fehlgeschlagen: {e}", "error")
    return redirect(f"/sent/{pid}", "Die Benachrichtigung wurde erneut versendet.")


@router.post("/sent/{pid}/unlock-recipient/{rid}")
def package_unlock_recipient(request: Request, pid: int, rid: int):
    user = require_user(request)
    _own_package(user, pid)
    db.run("UPDATE recipients SET locked=0, failed_attempts=0 WHERE id=? AND package_id=?", rid, pid)
    db.log_event("unlocked", pid, recipient_id=rid, user_id=user["id"])
    return redirect(f"/sent/{pid}", "Die Sperre für diesen Empfänger wurde aufgehoben.")


# ------------------------------------------------------------------ Eingang (Antworten + Upload-Anfragen)

@router.get("/inbox")
def inbox(request: Request):
    user = require_user(request)
    rows = db.all_(
        "SELECT p.*, (SELECT COUNT(*) FROM files f WHERE f.package_id=p.id) AS n_files, "
        "(SELECT COALESCE(SUM(size),0) FROM files f WHERE f.package_id=p.id) AS total_size, "
        "pp.subject AS parent_subject, ur.title AS request_title FROM packages p "
        "LEFT JOIN packages pp ON pp.id=p.parent_id LEFT JOIN upload_requests ur ON ur.id=p.request_id "
        "WHERE p.owner_id=? AND p.kind IN ('inbound','reply') ORDER BY p.id DESC LIMIT 500", user["id"])
    return render(request, "inbox.html", rows=rows, n_inactive=sum(1 for r in rows if r["status"] != "active"))


@router.get("/inbox/{pid}")
def inbox_detail(request: Request, pid: int):
    user = require_user(request)
    p = _own_package(user, pid)
    if p["kind"] not in ("inbound", "reply"):
        return redirect(f"/sent/{pid}")
    if not p["is_read"] and p["owner_id"] == user["id"]:
        db.run("UPDATE packages SET is_read=1 WHERE id=?", pid)
    return _package_view(request, user, p, "inbox_detail.html")


# ------------------------------------------------------------------ Upload-Anfragen

@router.get("/requests")
def requests_list(request: Request):
    user = require_user(request)
    rows = db.all_("SELECT * FROM upload_requests WHERE owner_id=? AND status<>'deleted' ORDER BY id DESC",
                   user["id"])
    now = db.now()
    n_done = sum(1 for r in rows if r["status"] != "active" or r["expires_at"] < now
                 or (not r["multi_use"] and r["used_count"] > 0))
    return render(request, "requests.html", rows=rows, n_done=n_done, now=now,
                  min_minutes=services.MIN_REQUEST_MINUTES, contacts=db.all_(
        "SELECT name, email FROM contacts WHERE owner_id=? AND email IS NOT NULL ORDER BY name, email", user["id"]))


@router.post("/requests")
def requests_create(request: Request, title: str = Form(""), recipient_email: str = Form(""),
                    message: str = Form(""), expiry_days: int = Form(14), expiry_minutes: int = Form(0),
                    multi_use: str = Form(""), password: str = Form(""), lang: str = Form("de")):
    user = require_user(request)
    s = settings.get_all()
    rcpt = recipient_email.strip().lower()
    if rcpt and not services.EMAIL_RE.match(rcpt):
        return redirect("/requests", "Ungültige E-Mail-Adresse.", "error")
    if password and len(password) < s["min_password_length"]:
        return redirect("/requests", f"Das Passwort muss mindestens {s['min_password_length']} Zeichen haben.",
                        "error")
    pub = salt = wpriv = None
    if password:
        pub, salt, wpriv = crypto.new_keypair(password)
    minutes = services.request_minutes(expiry_days, expiry_minutes, s["max_expiry_days"])
    if minutes is None:
        return redirect("/requests", f"Der Link muss mindestens {services.MIN_REQUEST_MINUTES} Minuten gültig sein.",
                        "error")
    expires = db.now() + minutes * 60
    tok = token(24)
    db.run("INSERT INTO upload_requests(owner_id, token, title, recipient_email, message, lang, expires_at, "
                 "multi_use, pubkey, kdf_salt, wrapped_priv, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 user["id"], tok, title.strip()[:200], rcpt or None, message, lang if lang in ("de", "en") else "de",
                 expires, 1 if form_bool(multi_use) else 0, pub, salt, wpriv, db.now())
    url = f"{settings.base_url()}/u/{tok}"
    if rcpt:
        from ..i18n import fmt_date, t
        lng = lang if lang in ("de", "en") else "de"
        brand = settings.brand_full()
        try:
            mailer.send(mailer.Mail(
                sender_email=user["email"], sender_name=user["name"], to=rcpt,
                subject=title or t(lng, "upload_invite", sender=user["name"]),
                title=t(lng, "upload_invite", sender=user["name"]),
                paragraphs=[t(lng, "mail_upload_intro", sender=user["name"], email=user["email"])],
                message=message, message_label=t(lng, "mail_message"),
                button=(t(lng, "mail_button_upload"), url),
                notes=[services.validity_note(lng, expires, minutes)],
                link_hint=t(lng, "mail_link_hint"), footer=t(lng, "mail_footer", brand=brand),
                reply_to=user["email"], save_to_sent=True))
            db.run("INSERT INTO contacts(owner_id, email) VALUES (?,?) ON CONFLICT DO NOTHING", user["id"], rcpt)
        except mailer.MailError as e:
            return redirect("/requests", f"Anfrage erstellt, aber Mail fehlgeschlagen: {e}. Link: {url}", "error")
        return redirect("/requests", f"Die Upload-Anfrage wurde an {rcpt} gesendet. Der Link gilt bis "
                        f"{fmt_date(expires)} Uhr.")
    return redirect("/requests", f"Upload-Link erstellt (gültig bis {services.fmt_date(expires)} Uhr): {url}")


@router.post("/requests/{rid}/close")
def requests_close(request: Request, rid: int):
    user = require_user(request)
    db.run("UPDATE upload_requests SET status='closed' WHERE id=? AND owner_id=? AND status='active'",
           rid, user["id"])
    return redirect("/requests", "Die Upload-Anfrage wurde geschlossen.")


@router.post("/requests/{rid}/delete")
def requests_delete(request: Request, rid: int):
    user = require_user(request)
    if not services.delete_request(user["id"], rid):
        return redirect("/requests", "Diese Upload-Anfrage gibt es nicht (mehr).", "error")
    return redirect("/requests", "Die Upload-Anfrage wurde gelöscht. Bereits empfangene Dateien bleiben im Eingang.")


@router.post("/requests/delete-finished")
def requests_delete_finished(request: Request):
    user = require_user(request)
    n = services.delete_finished_requests(user["id"])
    if not n:
        return redirect("/requests", "Es gibt keine beendeten Anfragen.")
    return redirect("/requests", f"{n} beendete Upload-Anfrage{'' if n == 1 else 'n'} gelöscht. "
                    "Bereits empfangene Dateien bleiben im Eingang.")


# ------------------------------------------------------------------ Adressbuch

CONTACT_FIELDS = {"name": 200, "company": 200, "salutation": 10, "title": 40, "street": 120, "zip": 20,
                  "city": 120, "country": 60, "greeting": 200}


@router.get("/contacts")
def contacts(request: Request, q: str = "", edit: int = 0):
    user = require_user(request)
    like = f"%{q}%"
    rows = db.all_("SELECT * FROM contacts WHERE owner_id=? AND (email LIKE ? OR name LIKE ? OR company LIKE ? OR city LIKE ?) "
                   "ORDER BY CASE WHEN name='' THEN company ELSE name END COLLATE NOCASE, email",
                   user["id"], like, like, like, like)
    cur = db.one("SELECT * FROM contacts WHERE id=? AND owner_id=?", edit, user["id"]) if edit else None
    return render(request, "contacts.html", rows=rows, q=q, cur=cur)


@router.post("/contacts")
async def contacts_save(request: Request):
    user = await run_in_threadpool(require_user, request)
    form = await request.form()
    try:
        cid = int(form.get("cid") or 0)
    except ValueError:
        cid = 0
    vals = {k: " ".join(str(form.get(k, "")).split())[:n] for k, n in CONTACT_FIELDS.items()}
    if vals["salutation"] not in ("Frau", "Herr"):
        vals["salutation"] = ""
    email = str(form.get("email", "")).strip().lower() or None
    back = "/contacts" + (f"?edit={cid}" if cid else "")
    if email and not services.EMAIL_RE.match(email):
        return redirect(back, "Ungültige E-Mail-Adresse.", "error")
    if not email and not (vals["name"] or vals["company"]):
        return redirect(back, "Bitte mindestens einen Namen, eine Firma/Organisation oder eine E-Mail-Adresse angeben.", "error")
    cols = ", ".join(f"{k}=?" for k in vals)
    try:
        if cid:
            db.run(f"UPDATE contacts SET email=?, {cols} WHERE id=? AND owner_id=?", email, *vals.values(), cid, user["id"])
        elif email:
            db.run(f"INSERT INTO contacts(owner_id, email, {', '.join(vals)}) VALUES (?,?{',?' * len(vals)}) "
                   f"ON CONFLICT(owner_id, email) DO UPDATE SET {', '.join(f'{k}=excluded.{k}' for k in vals)}",
                   user["id"], email, *vals.values())
        else:
            db.run(f"INSERT INTO contacts(owner_id, email, {', '.join(vals)}) VALUES (?,?{',?' * len(vals)})",
                   user["id"], None, *vals.values())
    except sqlite3.IntegrityError:
        return redirect(back, "Diese E-Mail-Adresse ist bereits bei einem anderen Kontakt eingetragen.", "error")
    return redirect("/contacts", "Kontakt gespeichert.")


IMPORT_FIELDS = ("name", "company", "salutation", "title", "street", "zip", "city", "country")


def _store_contacts(uid: int, entries: list[dict], overwrite: bool) -> tuple[int, int, int]:
    added = updated = same = 0
    with db.tx() as con:
        existing = {r["email"].lower(): r for r in
                    con.execute("SELECT * FROM contacts WHERE owner_id=? AND email IS NOT NULL", (uid,))}
        for e in entries:
            vals = {k: e.get(k, "") or "" for k in IMPORT_FIELDS}
            cur = existing.get(e["email"])
            if cur is None:
                con.execute(f"INSERT INTO contacts(owner_id, email, {', '.join(vals)}) VALUES (?,?{',?' * len(vals)}) "
                            "ON CONFLICT(owner_id, email) DO NOTHING", (uid, e["email"], *vals.values()))
                added += 1
                continue
            new = {k: (v or cur[k]) if overwrite else (cur[k] or v) for k, v in vals.items()}
            if any(new[k] != cur[k] for k in new):
                con.execute(f"UPDATE contacts SET {', '.join(f'{k}=?' for k in new)} WHERE id=?",
                            (*new.values(), cur["id"]))
                updated += 1
            else:
                same += 1
    return added, updated, same


@router.post("/contacts/import")
async def contacts_import(request: Request):
    user = await run_in_threadpool(require_user, request)
    form = await request.form()
    files = [f for f in form.getlist("files") if hasattr(f, "read") and getattr(f, "filename", "")]
    if not files:
        return redirect("/contacts", "Bitte wählen Sie eine Datei aus.", "error")
    if len(files) > 50:
        return redirect("/contacts", "Bitte höchstens 50 Dateien auf einmal importieren.", "error")
    entries: list[dict] = []
    try:
        for f in files:
            data = await f.read(contacts_import_mod.MAX_FILE_BYTES + 1)
            entries += await run_in_threadpool(contacts_import_mod.parse, data, Path(f.filename).name[:100])
    except contacts_import_mod.ImportError_ as e:
        return redirect("/contacts", str(e), "error")
    entries = contacts_import_mod.merge(entries)
    if not entries:
        return redirect("/contacts", "In der Datei wurden keine E-Mail-Adressen gefunden. Bitte prüfen Sie, ob es "
                        "sich um einen Kontakte-Export als CSV- oder vCard-Datei handelt.", "error")
    added, updated, same = await run_in_threadpool(_store_contacts, user["id"], entries,
                                                   bool(form.get("overwrite")))
    parts = [f"{added} neue Kontakte übernommen" if added != 1 else "1 neuer Kontakt übernommen"]
    if updated:
        parts.append(f"{updated} vorhandene ergänzt" if not form.get("overwrite") else f"{updated} aktualisiert")
    if same:
        parts.append(f"{same} waren bereits vorhanden")
    if len(entries) >= contacts_import_mod.MAX_CONTACTS:
        parts.append(f"es wurden nur die ersten {contacts_import_mod.MAX_CONTACTS} Adressen verarbeitet")
    return redirect("/contacts", "Import abgeschlossen: " + ", ".join(parts) + ".")


@router.post("/contacts/{cid}/delete")
def contacts_delete(request: Request, cid: int):
    user = require_user(request)
    db.run("DELETE FROM contacts WHERE id=? AND owner_id=?", cid, user["id"])
    return redirect("/contacts", "Kontakt gelöscht.")


# ------------------------------------------------------------------ Vorlagen

@router.get("/templates")
def tpl_list(request: Request, edit: int = 0):
    user = require_user(request)
    rows = db.all_("SELECT * FROM mail_templates WHERE owner_id=? ORDER BY name", user["id"])
    cur = db.one("SELECT * FROM mail_templates WHERE id=? AND owner_id=?", edit, user["id"]) if edit else None
    return render(request, "mail_templates.html", rows=rows, cur=cur)


@router.post("/templates")
def tpl_save(request: Request, tid: int = Form(0), name: str = Form(""), subject: str = Form(""),
             body: str = Form("")):
    user = require_user(request)
    if not name.strip():
        return redirect("/templates", "Bitte einen Namen angeben.", "error")
    if tid:
        db.run("UPDATE mail_templates SET name=?, subject=?, body=? WHERE id=? AND owner_id=?", name.strip(),
               subject, body, tid, user["id"])
    else:
        db.run("INSERT INTO mail_templates(owner_id, name, subject, body) VALUES (?,?,?,?)", user["id"],
               name.strip(), subject, body)
    return redirect("/templates", "Vorlage gespeichert.")


@router.post("/templates/{tid}/delete")
def tpl_delete(request: Request, tid: int):
    user = require_user(request)
    db.run("DELETE FROM mail_templates WHERE id=? AND owner_id=?", tid, user["id"])
    return redirect("/templates", "Vorlage gelöscht.")


# ------------------------------------------------------------------ Profil + 2FA

@router.get("/profile")
def profile(request: Request):
    require_user(request, allow_missing_2fa=True)
    from .. import documents
    user = request.state.user
    return render(request, "profile.html", sig_image=documents.signature_image(user))


@router.post("/profile/signature-image")
def profile_signature_image(request: Request, image: str = Form(""), remove: str = Form("")):
    from .. import documents
    user = require_user(request, allow_missing_2fa=True)
    if remove:
        documents.set_signature_image(user["id"], None)
        return redirect("/profile#unterschrift", "Die Unterschrift wurde entfernt.")
    if not image:
        return redirect("/profile#unterschrift", "Bitte zuerst unterschreiben oder ein Bild hochladen.", "error")
    try:
        documents.set_signature_image(user["id"], image)
    except documents.DocumentError as e:
        return redirect("/profile#unterschrift", str(e), "error")
    return redirect("/profile#unterschrift", "Ihre Unterschrift wurde gespeichert. Im Editor fügen Sie sie mit „Einfügen → Meine Unterschrift“ ein.")


@router.post("/profile")
def profile_save(request: Request, name: str = Form(""), signature: str = Form("")):
    user = require_user(request, allow_missing_2fa=True)
    if name.strip():
        db.run("UPDATE users SET name=?, signature=? WHERE id=?", name.strip(), signature.strip(), user["id"])
    return redirect("/profile", "Profil gespeichert.")


@router.post("/profile/password")
def profile_password(request: Request, current: str = Form(""), password: str = Form(""),
                     password2: str = Form("")):
    user = require_user(request, allow_missing_2fa=True)
    if not verify_password(user["pw_hash"], current):
        return redirect("/profile", "Das aktuelle Passwort ist falsch.", "error")
    err = "Die neuen Passwörter stimmen nicht überein." if password != password2 else password_problem(password)
    if err:
        return redirect("/profile", err, "error")
    db.run("UPDATE users SET pw_hash=? WHERE id=?", hash_password(password), user["id"])
    db.run("DELETE FROM sessions WHERE user_id=? AND id<>?", user["id"], request.state.session["id"])
    return redirect("/profile", "Das Passwort wurde geändert.")


@router.get("/profile/2fa")
def twofa_form(request: Request, required: str = "", new: str = ""):
    user = require_user(request, allow_missing_2fa=True)
    secret = user["totp_secret"]
    if not user["totp_enabled"] and (not secret or new):
        # Nur einmal erzeugen: sonst passt nach einem Tippfehler der bereits gescannte QR-Code nicht mehr
        secret = pyotp.random_base32()
        db.run("UPDATE users SET totp_secret=? WHERE id=?", secret, user["id"])
    uri = pyotp.TOTP(secret).provisioning_uri(name=user["email"], issuer_name=settings.brand_full())
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, border=2, xmldecl=False, svgns=True)
    return render(request, "twofa.html", qr_svg=buf.getvalue().decode(), secret=secret, required=required == "1")


@router.post("/profile/2fa/enable")
def twofa_enable(request: Request, code: str = Form("")):
    user = require_user(request, allow_missing_2fa=True)
    if not user["totp_secret"] or not pyotp.TOTP(user["totp_secret"]).verify(code.replace(" ", ""),
                                                                               valid_window=1):
        return redirect("/profile/2fa", "Der Code ist ungültig. Bitte erneut versuchen.", "error")
    db.run("UPDATE users SET totp_enabled=1 WHERE id=?", user["id"])
    return redirect("/profile", "Die Zwei-Faktor-Anmeldung ist jetzt aktiv.")


@router.post("/profile/2fa/disable")
def twofa_disable(request: Request, current: str = Form("")):
    user = require_user(request, allow_missing_2fa=True)
    if not verify_password(user["pw_hash"], current):
        return redirect("/profile", "Das Passwort ist falsch.", "error")
    if settings.get("enforce_2fa"):
        return redirect("/profile", "Die Zwei-Faktor-Anmeldung ist vom Administrator vorgeschrieben.", "error")
    db.run("UPDATE users SET totp_enabled=0, totp_secret=NULL WHERE id=?", user["id"])
    return redirect("/profile", "Die Zwei-Faktor-Anmeldung wurde deaktiviert.")
