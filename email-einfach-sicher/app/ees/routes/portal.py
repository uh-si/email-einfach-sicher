"""Empfängerportal: Download, vertrauliche Nachrichten lesen, sicher antworten, Upload-Anfragen."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .. import crypto, db, services, settings, storage
from ..crypto import InvalidTag
from ..i18n import fmt_size, t
from ..security import (PORTAL_COOKIE, client_ip, csrf_check, limiter, portal_keys, set_cookie, token,
                        user_agent, verify_password)
from ..web import redirect, render
from . import downloads, uploads

router = APIRouter(dependencies=[Depends(csrf_check)])


def _lookup(tok: str):
    r = db.one("SELECT * FROM recipients WHERE token=?", tok)
    if not r:
        return None, None
    p = db.one("SELECT p.*, u.name AS owner_name, u.email AS owner_email FROM packages p "
               "LEFT JOIN users u ON u.id=p.owner_id WHERE p.id=?", r["package_id"])
    if not p or p["status"] != "active" or p["expires_at"] < db.now():
        return r, None
    return r, p


def _not_found(request: Request, lang: str = "de"):
    return render(request, "portal_message.html", lang=lang, title=t(lang, "not_found_title"),
                  text=t(lang, "not_found"), status_code=404)


def _needs_password(p) -> bool:
    return bool(p["encrypted"] or p["access_pw_hash"])


def _portal_state(request: Request, r):
    """-> (unlocked, key) für diesen Empfänger."""
    sid = request.cookies.get(PORTAL_COOKIE)
    if not sid:
        return False, None
    item = portal_keys.get(sid)
    if not item or item[0] != r["id"]:
        return False, None
    return True, item[1]


def _first_access(request: Request, r, p, what: str) -> None:
    """Protokolliert den ersten Zugriff und benachrichtigt ggf. den Absender."""
    if r["first_access_at"] is None:
        db.run("UPDATE recipients SET first_access_at=?, last_access_at=? WHERE id=?", db.now(), db.now(), r["id"])
        if p["notify_access"] and p["owner_id"]:
            label = "geöffnet" if what == "read" else "heruntergeladen"
            services.notify_owner(
                p["owner_id"], f"{r['email']} hat Ihre Sendung {label}",
                f"{r['email']} hat Ihre Sendung {label}",
                [f"Sendung: {p['subject'] or '(ohne Betreff)'}",
                 f"Zeitpunkt: {services.fmt_date(db.now())} · IP-Adresse: {client_ip(request)}"],
                f"/sent/{p['id']}")
    else:
        db.run("UPDATE recipients SET last_access_at=? WHERE id=?", db.now(), r["id"])


@router.get("/d/{tok}")
def portal_view(request: Request, tok: str, sent: int = 0):
    r, p = _lookup(tok)
    if not p:
        return _not_found(request)
    lang = p["lang"]
    unlocked, key = _portal_state(request, r)
    if _needs_password(p) and not unlocked:
        if r["locked"]:
            return render(request, "portal_password.html", lang=lang, p=p, r=r, locked=True)
        return render(request, "portal_password.html", lang=lang, p=p, r=r)
    body = services.decrypt_body(p, key)
    files = services.files_of(p["id"])
    if p["kind"] == "secure":
        if r["first_access_at"] is None:
            db.log_event("read", p["id"], recipient_id=r["id"], ip=client_ip(request), ua=user_agent(request))
        _first_access(request, r, p, "read")
    elif r["first_access_at"] is None:
        db.log_event("opened", p["id"], recipient_id=r["id"], ip=client_ip(request), ua=user_agent(request))
    counts = {row["file_id"]: row["n"] for row in db.all_(
        "SELECT file_id, COUNT(*) AS n FROM events WHERE recipient_id=? AND type='download' GROUP BY file_id",
        r["id"])}
    replies = []
    if p["allow_reply"]:
        for rp in db.all_("SELECT * FROM packages WHERE parent_id=? AND ext_email=? AND status='active' "
                          "ORDER BY id", p["id"], r["email"]):
            replies.append({"ts": rp["created_at"], "body": services.decrypt_body(rp, key),
                            "files": services.files_of(rp["id"])})
    return render(request, "portal_view.html", lang=lang, p=p, r=r, body=body, files=files, counts=counts,
                  replies=replies, sent=sent, tok=tok)


@router.post("/d/{tok}")
def portal_unlock(request: Request, tok: str, password: str = Form("")):
    r, p = _lookup(tok)
    if not p:
        return _not_found(request)
    lang = p["lang"]
    if r["locked"]:
        return render(request, "portal_password.html", lang=lang, p=p, r=r, locked=True)
    if limiter.blocked(f"portal:{client_ip(request)}", 30, 900):
        return render(request, "portal_password.html", lang=lang, p=p, r=r, error=t(lang, "too_many"))
    key = None
    ok = False
    if p["encrypted"]:
        try:
            key = crypto.unlock_key(password, p["kdf_salt"], p["wrapped_key"])
            ok = True
        except (InvalidTag, ValueError):
            ok = False
    else:
        ok = verify_password(p["access_pw_hash"], password)
    if not ok:
        limiter.record(f"portal:{client_ip(request)}")
        max_fail = settings.get("max_failed_attempts")
        fails = r["failed_attempts"] + 1
        locked = fails >= max_fail
        db.run("UPDATE recipients SET failed_attempts=?, locked=? WHERE id=?", fails, 1 if locked else 0, r["id"])
        db.log_event("failed_pw", p["id"], recipient_id=r["id"], ip=client_ip(request), ua=user_agent(request))
        if locked:
            db.log_event("locked", p["id"], recipient_id=r["id"], ip=client_ip(request))
            if p["owner_id"]:
                services.notify_owner(p["owner_id"], f"Zugang für {r['email']} gesperrt",
                                      "Zugang nach Fehlversuchen gesperrt",
                                      [f"Für {r['email']} wurde {max_fail}-mal ein falsches Passwort eingegeben. "
                                       "Der Zugang ist jetzt gesperrt.",
                                       f"Sendung: {p['subject'] or '(ohne Betreff)'}",
                                       "Sie können die Sperre in der Sendungsansicht aufheben."],
                                      f"/sent/{p['id']}")
            return render(request, "portal_password.html", lang=lang, p=p, r=r, locked=True)
        return render(request, "portal_password.html", lang=lang, p=p, r=r,
                      error=t(lang, "wrong_password", left=max_fail - fails))
    db.run("UPDATE recipients SET failed_attempts=0 WHERE id=?", r["id"])
    sid = token(32)
    portal_keys.put(sid, (r["id"], key))
    resp = redirect(f"/d/{tok}")
    set_cookie(resp, request, PORTAL_COOKIE, sid, path=f"/d/{tok}")
    return resp


@router.post("/d/{tok}/logout")
def portal_logout(request: Request, tok: str):
    r, _ = _lookup(tok)
    if not r:  # nur echte Links (sonst landen beliebige Zeichen im Cookie-Pfad)
        return _not_found(request)
    sid = request.cookies.get(PORTAL_COOKIE)
    if sid:
        portal_keys.drop_prefix(sid)
    resp = redirect(f"/d/{tok}")
    resp.delete_cookie(PORTAL_COOKIE, path=f"/d/{tok}")
    return resp


def _download_allowed(request: Request, tok: str):
    r, p = _lookup(tok)
    if not p:
        return None, None, None
    unlocked, key = _portal_state(request, r)
    if _needs_password(p) and not unlocked:
        return r, None, None
    return r, p, key


@router.get("/d/{tok}/f/{fid}")
def portal_file(request: Request, tok: str, fid: int):
    r, p, key = _download_allowed(request, tok)
    if not p:
        return redirect(f"/d/{tok}") if r else _not_found(request)
    f = db.one("SELECT * FROM files WHERE id=? AND package_id=?", fid, p["id"])
    if not f:
        return _not_found(request, p["lang"])
    if not downloads.is_first_request(request) and p["max_downloads"]:
        # Fortsetzung (Range) nur innerhalb von 24 Stunden nach einem gezählten Download dieser Datei,
        # sonst ließe sich das Download-Limit mit Teil-Anfragen umgehen
        recent = db.one("SELECT 1 FROM events WHERE recipient_id=? AND file_id=? AND type='download' AND ts>?",
                        r["id"], fid, db.now() - 86400)
        if not recent:
            return render(request, "portal_message.html", lang=p["lang"], title=t(p["lang"], "not_found_title"),
                          text=t(p["lang"], "limit_reached"), status_code=403)
    if downloads.is_first_request(request):
        if p["max_downloads"]:
            n = db.one("SELECT COUNT(*) AS n FROM events WHERE recipient_id=? AND file_id=? AND type='download'",
                       r["id"], fid)["n"]
            if n >= p["max_downloads"]:
                return render(request, "portal_message.html", lang=p["lang"], title=t(p["lang"], "not_found_title"),
                              text=t(p["lang"], "limit_reached"), status_code=403)
        db.log_event("download", p["id"], recipient_id=r["id"], file_id=fid, ip=client_ip(request),
                     ua=user_agent(request))
        _first_access(request, r, p, "download")
    return downloads.file_response(request, f, key)


@router.get("/d/{tok}/zip")
def portal_zip(request: Request, tok: str):
    r, p, key = _download_allowed(request, tok)
    if not p:
        return redirect(f"/d/{tok}") if r else _not_found(request)
    files = services.files_of(p["id"])
    if p["max_downloads"]:
        counts = {row["file_id"]: row["n"] for row in db.all_(
            "SELECT file_id, COUNT(*) AS n FROM events WHERE recipient_id=? AND type='download' GROUP BY file_id",
            r["id"])}
        files = [f for f in files if counts.get(f["id"], 0) < p["max_downloads"]]
    if not files:
        return render(request, "portal_message.html", lang=p["lang"], title=t(p["lang"], "not_found_title"),
                      text=t(p["lang"], "limit_reached"), status_code=403)
    for f in files:
        db.log_event("download", p["id"], recipient_id=r["id"], file_id=f["id"], ip=client_ip(request),
                     ua=user_agent(request), detail="zip")
    _first_access(request, r, p, "download")
    name = (p["subject"] or "dateien").strip()[:60] + ".zip"
    return downloads.zip_response(files, key, name)


# ------------------------------------------------------------------ Sichere Antwort

def _reply_ctx(request: Request, tok: str):
    r, p, key = _download_allowed(request, tok)
    if not p or not p["allow_reply"] or not p["encrypted"] or key is None:
        return None, None, None
    return r, p, key


@router.post("/d/{tok}/uploads")
async def reply_upload_create(request: Request, tok: str):
    r, p, key = await run_in_threadpool(_reply_ctx, request, tok)
    if not p:
        return JSONResponse({"error": "Nicht erlaubt"}, status_code=403)
    return await uploads.create(request, "reply", str(r["id"]))


@router.get("/d/{tok}/uploads/{uid}")
def reply_upload_status(request: Request, tok: str, uid: str):
    r, p, key = _reply_ctx(request, tok)
    if not p:
        return JSONResponse({"error": "Nicht erlaubt"}, status_code=403)
    return uploads.status(uid, "reply", str(r["id"]))


@router.put("/d/{tok}/uploads/{uid}")
async def reply_upload_put(request: Request, tok: str, uid: str):
    r, p, key = await run_in_threadpool(_reply_ctx, request, tok)
    if not p:
        return JSONResponse({"error": "Nicht erlaubt"}, status_code=403)
    return await uploads.put(request, uid, "reply", str(r["id"]))


@router.delete("/d/{tok}/uploads/{uid}")
def reply_upload_delete(request: Request, tok: str, uid: str):
    r, p, key = _reply_ctx(request, tok)
    if not p:
        return JSONResponse({"error": "Nicht erlaubt"}, status_code=403)
    return uploads.delete(uid, "reply", str(r["id"]))


@router.post("/d/{tok}/reply")
def reply_submit(request: Request, tok: str, body: str = Form(""), upload_ids: str = Form("")):
    r, p, key = _reply_ctx(request, tok)
    if not p:
        return redirect(f"/d/{tok}")
    ids = [u for u in upload_ids.split(",") if u.strip()]
    if not body.strip() and not ids:
        return redirect(f"/d/{tok}")
    if not limiter.hit(f"reply:{r['id']}", 20, 3600):
        return render(request, "portal_message.html", lang=p["lang"], title="!", text=t(p["lang"], "too_many"))
    retention = settings.get("inbound_retention_days")
    rid = db.run("INSERT INTO packages(owner_id, kind, parent_id, subject, body_enc, encrypted, lang, expires_at, "
                 "ext_email, created_at) VALUES (?,?,?,?,?,1,?,?,?,?)", p["owner_id"], "reply", p["id"],
                 "Re: " + (p["subject"] or ""), crypto.encrypt_bytes(key, body.encode(), b"body"), p["lang"],
                 max(p["expires_at"], db.now() + retention * 86400), r["email"], db.now())
    try:
        storage.attach_uploads(rid, ids, "reply", str(r["id"]), key, services.scanner("reply"))
    except storage.UploadError as e:
        storage.delete_package_files(rid)
        db.run("DELETE FROM packages WHERE id=?", rid)
        return render(request, "portal_message.html", lang=p["lang"], title="!", text=str(e))
    db.log_event("reply", p["id"], recipient_id=r["id"], ip=client_ip(request), ua=user_agent(request))
    db.log_event("reply_received", rid, recipient_id=r["id"], ip=client_ip(request))
    if p["owner_id"]:
        services.notify_owner(p["owner_id"], f"Sichere Antwort von {r['email']}",
                              f"Neue sichere Antwort von {r['email']}",
                              [f"Zu Ihrer Nachricht: {p['subject'] or '(ohne Betreff)'}",
                               f"Anhänge: {len(ids)}",
                               "Zum Lesen benötigen Sie das Passwort der ursprünglichen Nachricht."],
                              f"/inbox/{rid}")
    return redirect(f"/d/{tok}?sent=1")


# ------------------------------------------------------------------ Upload-Anfragen (extern)

def _request(tok: str, grace: bool = False):
    """Gültige Upload-Anfrage zum Link. grace=True: für Uploads, die vor Ablauf begonnen wurden – sie dürfen
    noch fertig laufen (wichtig bei sehr kurzen Links, z. B. 15 Minuten, und großen Dateien)."""
    req = db.one("SELECT ur.*, u.name AS owner_name, u.email AS owner_email FROM upload_requests ur "
                 "JOIN users u ON u.id=ur.owner_id WHERE ur.token=?", tok)
    if not req:
        return None
    now = db.now()
    if grace:
        if req["status"] not in ("active", "expired") or req["expires_at"] + services.UPLOAD_GRACE_SECONDS < now:
            return None
    elif req["status"] != "active" or req["expires_at"] < now:
        return None
    if not req["multi_use"] and req["used_count"] > 0:
        return None
    return req


@router.get("/u/{tok}")
def request_view(request: Request, tok: str, done: int = 0):
    req = _request(tok)
    if done:
        row = db.one("SELECT ur.lang, u.name AS owner_name FROM upload_requests ur JOIN users u ON "
                     "u.id=ur.owner_id WHERE ur.token=?", tok)
        if row:
            return render(request, "portal_message.html", lang=row["lang"], title="✓",
                          text=t(row["lang"], "upload_done", owner=row["owner_name"]))
    if not req:
        return _not_found(request)
    return render(request, "portal_upload.html", lang=req["lang"], req=req, tok=tok,
                  max_gb=settings.get("max_upload_gb"))


@router.post("/u/{tok}/uploads")
async def request_upload_create(request: Request, tok: str):
    req = await run_in_threadpool(_request, tok)
    if not req:
        return JSONResponse({"error": "Nicht verfügbar"}, status_code=404)
    return await uploads.create(request, "request", str(req["id"]))


@router.get("/u/{tok}/uploads/{uid}")
def request_upload_status(tok: str, uid: str):
    req = _request(tok, grace=True)
    if not req:
        return JSONResponse({"error": "Nicht verfügbar"}, status_code=404)
    return uploads.status(uid, "request", str(req["id"]))


@router.put("/u/{tok}/uploads/{uid}")
async def request_upload_put(request: Request, tok: str, uid: str):
    req = await run_in_threadpool(_request, tok, True)
    if not req:
        return JSONResponse({"error": "Nicht verfügbar"}, status_code=404)
    return await uploads.put(request, uid, "request", str(req["id"]))


@router.delete("/u/{tok}/uploads/{uid}")
def request_upload_delete(tok: str, uid: str):
    req = _request(tok, grace=True)
    if not req:
        return JSONResponse({"error": "Nicht verfügbar"}, status_code=404)
    return uploads.delete(uid, "request", str(req["id"]))


@router.post("/u/{tok}")
def request_submit(request: Request, tok: str, name: str = Form(""), email: str = Form(""),
                   message: str = Form(""), upload_ids: str = Form("")):
    req = _request(tok, grace=True)
    if not req:
        return _not_found(request)
    lang = req["lang"]
    ids = [u for u in upload_ids.split(",") if u.strip()]
    email = email.strip().lower()
    if not ids or not services.EMAIL_RE.match(email):
        return render(request, "portal_upload.html", lang=lang, req=req, tok=tok, error=t(lang, "upload_wait"),
                      max_gb=settings.get("max_upload_gb"), form=dict(name=name, email=email, message=message))
    if not limiter.hit(f"inbound:{client_ip(request)}", 30, 3600):
        return render(request, "portal_message.html", lang=lang, title="!", text=t(lang, "too_many"))
    key = sealed = body_enc = None
    plain = message
    if req["pubkey"]:
        key = crypto.new_key()
        sealed = crypto.seal_key(req["pubkey"], key)
        body_enc = crypto.encrypt_bytes(key, message.encode(), b"body")
        plain = ""
    pid = db.run("INSERT INTO packages(owner_id, kind, request_id, subject, body, body_enc, encrypted, wrapped_key, "
                 "lang, expires_at, ext_name, ext_email, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 req["owner_id"], "inbound", req["id"], req["title"] or "Upload", plain, body_enc,
                 1 if key else 0, sealed, lang, db.now() + settings.get("inbound_retention_days") * 86400,
                 name.strip()[:200], email, db.now())
    try:
        storage.attach_uploads(pid, ids, "request", str(req["id"]), key, services.scanner("request"))
    except storage.UploadError as e:
        storage.delete_package_files(pid)
        db.run("DELETE FROM packages WHERE id=?", pid)
        return render(request, "portal_upload.html", lang=lang, req=req, tok=tok, error=str(e),
                      max_gb=settings.get("max_upload_gb"), form=dict(name=name, email=email, message=message))
    db.run("UPDATE upload_requests SET used_count=used_count+1 WHERE id=?", req["id"])
    db.log_event("uploaded", pid, ip=client_ip(request), ua=user_agent(request),
                 detail=f"{name} <{email}>, {len(ids)} Datei(en)")
    files = services.files_of(pid)
    services.notify_owner(req["owner_id"], f"Neue Dateien von {email}", f"{name or email} hat Dateien hochgeladen",
                          [f"Upload-Anfrage: {req['title'] or '(ohne Titel)'}",
                           "Dateien: " + ", ".join(f"{f['name']} ({fmt_size(f['size'])})" for f in files),
                           "Die Dateien sind verschlüsselt; zum Öffnen benötigen Sie das Passwort der Anfrage."
                           if key else "Die Dateien stehen in Ihrem Eingang bereit."],
                          f"/inbox/{pid}")
    return redirect(f"/u/{tok}?done=1")
