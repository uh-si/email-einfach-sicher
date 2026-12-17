"""Unterschreiben lassen: Anfragen verwalten (angemeldet) und unterschreiben (Link für die unterzeichnende Person)."""
import hashlib

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from .. import db, documents, mailer, scans, services, settings, signing
from ..i18n import fmt_date, t
from ..security import (PORTAL_COOKIE, client_ip, csrf_check, limiter, portal_keys, set_cookie, token,
                        user_agent, verify_password)
from ..web import NotFound, disposition, redirect, render, require_user

router = APIRouter(dependencies=[Depends(csrf_check)])


def _pdf_response(pdf: bytes, name: str, download: bool) -> Response:
    disp = "attachment" if download else "inline"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": disposition(name, inline=disp == "inline"), "Cache-Control": "private, no-store",
        "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'"})


def _png_response(png: bytes) -> Response:
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


def _own(user, rid: int):
    req = signing.get(rid, user["id"])
    if not req:
        raise NotFound()
    return req


def _contacts(user):
    return db.all_("SELECT name, email FROM contacts WHERE owner_id=? AND email IS NOT NULL ORDER BY name, email",
                   user["id"])


# ------------------------------------------------------------------ Übersicht und neue Anfrage

@router.get("/sign")
def sign_list(request: Request):
    user = require_user(request)
    rows = db.all_("SELECT id, title, signer_name, signer_email, status, pages, expires_at, created_at, signed_at, "
                   "opened_at FROM sign_requests WHERE owner_id=? AND status<>'draft' ORDER BY id DESC", user["id"])
    return render(request, "sign_list.html", rows=rows, now=db.now(), pdf_problem=documents.pdf_problem(),
                  docs=db.all_("SELECT id, title FROM documents WHERE owner_id=? AND is_template=0 "
                               "ORDER BY updated_at DESC LIMIT 100", user["id"]),
                  scans=scans.list_for(user["id"])[:100])


def _draft_redirect(user, pdf: bytes, title: str):
    try:
        rid = signing.create_draft(user, pdf, title)
    except signing.SignError as e:
        return redirect("/sign", str(e), "error")
    return redirect(f"/sign/{rid}")


@router.post("/sign/new")
async def sign_new(request: Request, source: str = Form("file"), doc_id: int = Form(0), scan_id: int = Form(0),
                   file: UploadFile | None = File(None)):
    user = await run_in_threadpool(require_user, request)
    if documents.pdf_problem():
        return redirect("/sign", documents.PDF_UNAVAILABLE, "error")
    if source == "doc":
        row = db.one("SELECT * FROM documents WHERE id=? AND owner_id=?", doc_id, user["id"])
        if not row:
            return redirect("/sign", "Bitte ein Dokument auswählen.", "error")
        doc = documents.load(row)
        try:
            pdf = await run_in_threadpool(documents.render_pdf, doc, user)
        except documents.DocumentError as e:
            return redirect("/sign", str(e), "error")
        return await run_in_threadpool(_draft_redirect, user, pdf, doc["title"])
    if source == "scan":
        row = scans.get(user["id"], scan_id)
        pdf = scans.pdf_of(user["id"], scan_id) if row else None
        if not pdf:
            return redirect("/sign", "Bitte einen Scan auswählen.", "error")
        return await run_in_threadpool(_draft_redirect, user, pdf, row["title"])
    if file is None or not file.filename:
        return redirect("/sign", "Bitte eine PDF-Datei auswählen.", "error")
    data = await file.read(signing.MAX_PDF + 1)
    if len(data) > signing.MAX_PDF:
        return redirect("/sign", "Das PDF ist zu groß (höchstens 20 MB).", "error")
    title = (file.filename or "Dokument").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    title = title[:-4] if title.lower().endswith(".pdf") else title
    return await run_in_threadpool(_draft_redirect, user, data, title)


@router.post("/documents/{did}/sign")
def sign_from_document(request: Request, did: int):
    user = require_user(request)
    row = db.one("SELECT * FROM documents WHERE id=? AND owner_id=?", did, user["id"])
    if not row:
        raise NotFound()
    doc = documents.load(row)
    try:
        pdf = documents.render_pdf(doc, user)
    except documents.DocumentError as e:
        return redirect(f"/documents/{did}", str(e), "error")
    try:
        rid = signing.create_draft(user, pdf, doc["title"])
    except signing.SignError as e:
        return redirect(f"/documents/{did}", str(e), "error")
    return redirect(f"/sign/{rid}")


@router.post("/scans/{sid}/sign")
def sign_from_scan(request: Request, sid: int):
    user = require_user(request)
    row = scans.get(user["id"], sid)
    pdf = scans.pdf_of(user["id"], sid) if row else None
    if not pdf:
        raise NotFound()
    return _draft_redirect(user, pdf, row["title"])


# ------------------------------------------------------------------ Entwurf, Ansicht, Aktionen

@router.get("/sign/{rid}")
def sign_view(request: Request, rid: int):
    user = require_user(request)
    req = _own(user, rid)
    pdf = signing.original_pdf(req)
    sizes = signing.page_sizes(pdf)
    if req["status"] == "draft":
        return render(request, "sign_edit.html", req=req, sizes=sizes, contacts=_contacts(user),
                      s_max=settings.get("max_expiry_days"))
    return render(request, "sign_detail.html", req=req, sizes=sizes, link=signing.link(req), now=db.now(),
                  open=signing.is_open(req), placement=signing.parse_placement(req["placement"]) if req["placement"]
                  else None)


@router.post("/sign/{rid}/send")
def sign_send(request: Request, rid: int, signer_name: str = Form(""), signer_email: str = Form(""),
              message: str = Form(""), lang: str = Form("de"), expiry_days: str = Form("14"), password: str = Form(""),
              placement: str = Form(""), title: str = Form(""), level: str = Form("simple")):
    user = require_user(request)
    req = _own(user, rid)
    if req["status"] != "draft":
        return redirect(f"/sign/{rid}")
    try:
        signing.send(req, user, signer_name=signer_name, signer_email=signer_email, message=message, lang=lang,
                     expiry_days=expiry_days, password=password, placement=placement, title=title, level=level)
    except signing.SignError as e:
        return redirect(f"/sign/{rid}", str(e), "error")
    except mailer.MailError as e:
        req = signing.get(rid, user["id"])
        return redirect(f"/sign/{rid}", f"Die Anfrage ist angelegt, aber die Mail konnte nicht gesendet werden: {e}. "
                        f"Sie können den Link selbst weitergeben: {signing.link(req)}", "error")
    note = " Den Zugangscode teilen Sie bitte auf anderem Weg mit (z. B. telefonisch)." if password else ""
    return redirect(f"/sign/{rid}", f"Die Anfrage wurde an {signer_email.strip().lower()} gesendet.{note}")


@router.get("/sign-ca.pem")
def sign_ca_cert():
    """Öffentliches Zertifikat der Zertifizierungsstelle für die FES (zum Import in Adobe Acrobat o. Ä.)."""
    from .. import fes
    return Response(fes.ca_pem(), media_type="application/x-pem-file", headers={
        "Content-Disposition": 'attachment; filename="signatur-ca.pem"', "Cache-Control": "public, max-age=3600"})


@router.get("/sign/{rid}/verify")
def sign_verify(request: Request, rid: int):
    """Digitale Signaturen des unterschriebenen PDFs prüfen (nur FES)."""
    from .. import fes
    user = require_user(request)
    req = _own(user, rid)
    pdf = signing.signed_pdf(req)
    if not pdf:
        raise NotFound()
    try:
        results = fes.verify(pdf)
    except Exception as e:  # noqa: BLE001
        return redirect(f"/sign/{rid}", f"Die Signatur konnte nicht geprüft werden: {e}", "error")
    if not results:
        return redirect(f"/sign/{rid}", "Das PDF enthält keine digitale Signatur.", "error")
    # alle Signaturen gültig, und die letzte deckt die ganze Datei ab (nichts wurde danach angehängt)
    ok = all(r["intact"] and r["valid"] and r["trusted"] for r in results) and \
        results[-1]["coverage"].endswith("ENTIRE_FILE")
    sha_ok = hashlib.sha256(pdf).hexdigest() == req["signed_sha256"]
    lines = [f"{r['signer']}: {'gültig' if r['intact'] and r['valid'] and r['trusted'] else 'UNGÜLTIG'}"
             f"{', mit Zeitstempel' if r['timestamp'] else ''}" for r in results]
    msg = ("Signaturprüfung erfolgreich – das Dokument ist unverändert. " if ok and sha_ok else
           "Achtung: Signaturprüfung fehlgeschlagen. ") + " · ".join(lines)
    return redirect(f"/sign/{rid}", msg, "ok" if ok and sha_ok else "error")


@router.get("/sign/{rid}/page/{n}.png")
def sign_page(request: Request, rid: int, n: int):
    user = require_user(request)
    req = _own(user, rid)
    if not 0 <= n < req["pages"]:
        raise NotFound()
    return _png_response(signing.page_png(signing.original_pdf(req), n))


@router.get("/sign/{rid}/original.pdf")
def sign_original(request: Request, rid: int, download: str = ""):
    user = require_user(request)
    req = _own(user, rid)
    return _pdf_response(signing.original_pdf(req), signing.filename(req, False), download == "1")


@router.get("/sign/{rid}/signed.pdf")
def sign_signed(request: Request, rid: int, download: str = ""):
    user = require_user(request)
    req = _own(user, rid)
    pdf = signing.signed_pdf(req)
    if not pdf:
        raise NotFound()
    return _pdf_response(pdf, signing.filename(req, True), download == "1")


@router.post("/sign/{rid}/resend")
def sign_resend(request: Request, rid: int):
    user = require_user(request)
    req = _own(user, rid)
    if not signing.is_open(req):
        return redirect(f"/sign/{rid}", "Die Anfrage ist nicht mehr offen.", "error")
    try:
        signing.send_invite(rid)
    except mailer.MailError as e:
        return redirect(f"/sign/{rid}", f"Mailversand fehlgeschlagen: {e}", "error")
    return redirect(f"/sign/{rid}", f"Die Einladung wurde erneut an {req['signer_email']} gesendet.")


@router.post("/sign/{rid}/unlock")
def sign_unlock(request: Request, rid: int):
    user = require_user(request)
    _own(user, rid)
    db.run("UPDATE sign_requests SET locked=0, failed_attempts=0 WHERE id=?", rid)
    return redirect(f"/sign/{rid}", "Die Sperre wurde aufgehoben.")


@router.post("/sign/{rid}/cancel")
def sign_cancel(request: Request, rid: int):
    user = require_user(request)
    _own(user, rid)
    db.run("UPDATE sign_requests SET status='cancelled' WHERE id=? AND status='pending'", rid)
    return redirect(f"/sign/{rid}", "Die Anfrage wurde zurückgezogen; der Link funktioniert nicht mehr.")


@router.post("/sign/{rid}/delete")
def sign_delete(request: Request, rid: int):
    user = require_user(request)
    req = _own(user, rid)
    db.run("DELETE FROM sign_requests WHERE id=?", rid)
    return redirect("/sign", "Die Anfrage wurde gelöscht." if req["status"] != "draft" else "Der Entwurf wurde verworfen.")


@router.post("/sign/{rid}/again")
def sign_again(request: Request, rid: int):
    """Weitere Unterschrift auf dem bereits unterschriebenen Dokument anfordern (z. B. zweite Vertragspartei)."""
    user = require_user(request)
    req = _own(user, rid)
    pdf = signing.signed_pdf(req)
    if not pdf:
        raise NotFound()
    try:
        new = signing.create_draft(user, pdf, req["title"])
    except signing.SignError as e:
        return redirect(f"/sign/{rid}", str(e), "error")
    return redirect(f"/sign/{new}")


# ------------------------------------------------------------------ Seite für die unterzeichnende Person

def _signer(request: Request, tok: str):
    """-> (Anfrage oder None, freigeschaltet)"""
    req = signing.by_token(tok)
    if not req or req["status"] in ("draft", "cancelled"):
        return None, False
    if req["status"] == "pending" and req["expires_at"] < db.now():
        return None, False
    if req["status"] == "signed" and not signing.signer_can_download(req):
        return None, False
    if req["status"] == "expired" or (req["status"] == "declined" and (req["signed_at"] or 0) + 86400 * 30 < db.now()):
        return None, False
    if not req["access_pw_hash"]:
        return req, True
    sid = request.cookies.get(PORTAL_COOKIE)
    item = portal_keys.get(sid) if sid else None
    return req, item == ("sign", req["id"])


def _gone(request: Request, lang: str = "de"):
    return render(request, "portal_message.html", lang=lang, title=t(lang, "not_found_title"),
                  text=t(lang, "sign_not_found"), status_code=404)


@router.get("/s/{tok}")
def signer_view(request: Request, tok: str, error: str = ""):
    req, ok = _signer(request, tok)
    if not req:
        return _gone(request)
    lang = req["lang"]
    if not ok:
        return render(request, "portal_sign_code.html", lang=lang, req=req, tok=tok, locked=bool(req["locked"]))
    if req["status"] == "pending" and req["opened_at"] is None:
        db.run("UPDATE sign_requests SET opened_at=? WHERE id=? AND opened_at IS NULL", db.now(), req["id"])
    pdf = signing.original_pdf(req)
    return render(request, "portal_sign.html", lang=lang, req=req, tok=tok, sizes=signing.page_sizes(pdf),
                  consent=signing.consent_text(req), can_download=signing.signer_can_download(req),
                  error={"name": t(lang, "sign_name_missing"), "sig": t(lang, "sign_missing"),
                         "consent": t(lang, "sign_consent_missing")}.get(error, ""))


@router.post("/s/{tok}/code")
def signer_code(request: Request, tok: str, code: str = Form("")):
    req = signing.by_token(tok)
    # Code auch nach dem Unterschreiben annehmen: die Person darf ihre Kopie 30 Tage lang laden,
    # auch wenn ihre Sitzung inzwischen abgelaufen ist.
    if not req or not req["access_pw_hash"] or not (signing.is_open(req) or signing.signer_can_download(req)):
        return redirect(f"/s/{tok}")
    lang = req["lang"]
    if req["locked"]:
        return render(request, "portal_sign_code.html", lang=lang, req=req, tok=tok, locked=True)
    if limiter.blocked(f"portal:{client_ip(request)}", 30, 900):
        return render(request, "portal_sign_code.html", lang=lang, req=req, tok=tok, error=t(lang, "too_many"))
    if not verify_password(req["access_pw_hash"], code):
        limiter.record(f"portal:{client_ip(request)}")
        max_fail = settings.get("max_failed_attempts")
        fails = req["failed_attempts"] + 1
        locked = fails >= max_fail
        db.run("UPDATE sign_requests SET failed_attempts=?, locked=? WHERE id=?", fails, 1 if locked else 0, req["id"])
        if locked:
            services.notify_owner(req["owner_id"], f"Unterschrift: Zugang für {req['signer_email']} gesperrt",
                                  "Zugang nach Fehlversuchen gesperrt",
                                  [f"Für „{req['title']}“ wurde {max_fail}-mal ein falscher Zugangscode eingegeben.",
                                   "Sie können die Sperre in der Ansicht der Anfrage aufheben."], f"/sign/{req['id']}")
            return render(request, "portal_sign_code.html", lang=lang, req=req, tok=tok, locked=True)
        return render(request, "portal_sign_code.html", lang=lang, req=req, tok=tok,
                      error=t(lang, "wrong_code", left=max_fail - fails))
    db.run("UPDATE sign_requests SET failed_attempts=0 WHERE id=?", req["id"])
    sid = token(32)
    portal_keys.put(sid, ("sign", req["id"]))
    resp = redirect(f"/s/{tok}")
    set_cookie(resp, request, PORTAL_COOKIE, sid, path=f"/s/{tok}")
    return resp


@router.get("/s/{tok}/page/{n}.png")
def signer_page(request: Request, tok: str, n: int):
    req, ok = _signer(request, tok)
    if not req or not ok or req["status"] not in ("pending", "signed") or not 0 <= n < req["pages"]:
        raise NotFound()
    return _png_response(signing.page_png(signing.original_pdf(req), n))


@router.get("/s/{tok}/document.pdf")
def signer_pdf(request: Request, tok: str):
    req, ok = _signer(request, tok)
    if not req or not ok or req["status"] not in ("pending", "signed"):
        raise NotFound()
    if req["status"] == "signed":
        return _pdf_response(signing.signed_pdf(req), signing.filename(req, True), True)
    return _pdf_response(signing.original_pdf(req), signing.filename(req, False), True)


@router.post("/s/{tok}/sign")
def signer_sign(request: Request, tok: str, name: str = Form(""), signature: str = Form(""), consent: str = Form("")):
    req, ok = _signer(request, tok)
    if not req or not ok:
        return redirect(f"/s/{tok}")
    if not signing.is_open(req):
        return redirect(f"/s/{tok}")
    if not limiter.hit(f"sign:{client_ip(request)}", 30, 3600):
        return render(request, "portal_message.html", lang=req["lang"], title="!", text=t(req["lang"], "too_many"))
    if not consent:
        return redirect(f"/s/{tok}?error=consent#unterschreiben")
    if not " ".join(name.split()):
        return redirect(f"/s/{tok}?error=name#unterschreiben")
    if not signature:
        return redirect(f"/s/{tok}?error=sig#unterschreiben")
    try:
        signing.sign(req, name, signature, client_ip(request), user_agent(request))
    except signing.SignError as e:
        return render(request, "portal_message.html", lang=req["lang"], title="!", text=str(e), status_code=400)
    except documents.DocumentError as e:
        return render(request, "portal_message.html", lang=req["lang"], title="!", text=str(e), status_code=503)
    req = signing.by_token(tok)
    lang = req["lang"]
    services.notify_owner(req["owner_id"], f"„{req['title']}“ wurde unterschrieben",
                          f"{req['signed_name']} hat unterschrieben",
                          [f"Dokument: {req['title']}", f"Unterschrieben am {signing.stamp_time(req['signed_at'])} "
                           f"von {req['signed_name']} ({req['signer_email']}).",
                           "Das unterschriebene PDF mit Prüfprotokoll steht für Sie bereit."], f"/sign/{req['id']}")
    try:
        mailer.send(mailer.Mail(
            sender_email=settings.get("system_sender") or req["owner_email"], sender_name=settings.brand_full(),
            to=req["signer_email"], subject=t(lang, "sign_done_subject", title=req["title"]),
            title=t(lang, "sign_done_title"),
            paragraphs=[t(lang, "sign_done_mail", title=req["title"], sender=req["owner_name"],
                          date=fmt_date(req["signed_at"], lang))],
            button=(t(lang, "sign_download"), signing.link(req)),
            notes=[t(lang, "sign_copy_until", date=fmt_date(req["signed_at"] + signing.SIGNED_DAYS * 86400, lang))],
            link_hint=t(lang, "mail_link_hint"), footer=t(lang, "mail_footer", brand=settings.brand_full()),
            reply_to=req["owner_email"]))
    except mailer.MailError:
        pass  # die Kopie bleibt über den Link erreichbar
    return redirect(f"/s/{tok}")


@router.post("/s/{tok}/decline")
def signer_decline(request: Request, tok: str, reason: str = Form("")):
    req, ok = _signer(request, tok)
    if not req or not ok or not signing.is_open(req):
        return redirect(f"/s/{tok}")
    signing.decline(req, reason, client_ip(request), user_agent(request))
    services.notify_owner(req["owner_id"], f"Unterschrift für „{req['title']}“ abgelehnt",
                          f"{req['signer_name'] or req['signer_email']} hat die Unterschrift abgelehnt",
                          [f"Dokument: {req['title']}", "Begründung: " + (" ".join(reason.split())[:500] or "(keine)")],
                          f"/sign/{req['id']}")
    return render(request, "portal_message.html", lang=req["lang"], title="✓", text=t(req["lang"], "sign_declined"))
