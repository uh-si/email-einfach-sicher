"""Serienbrief: Empfänger wählen, Briefe erzeugen (Druck-PDF, ZIP oder Versand per E-Mail), Fortschritt."""

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from .. import db, documents, letterheads, serial, settings
from ..i18n import LANGS
from ..security import csrf_check
from ..web import NotFound, disposition, redirect, render, require_user

router = APIRouter(dependencies=[Depends(csrf_check)])


def _own_doc(user, did: int) -> dict:
    row = db.one("SELECT * FROM documents WHERE id=? AND owner_id=?", did, user["id"])
    if not row:
        raise NotFound()
    return documents.load(row)


def _contacts(user) -> list[dict]:
    out = []
    for c in db.all_("SELECT * FROM contacts WHERE owner_id=? ORDER BY lower(name), lower(company), email", user["id"]):
        addr = letterheads.address_lines(c)
        out.append({"id": c["id"], "label": serial.label(c), "company": c["company"] if c["name"] else "",
                    "email": c["email"] or "", "address": ", ".join(addr.split("\n")[1 if c["company"] else 0:]),
                    "has_address": serial.has_address(c)})
    return out


def _page(request: Request, user, doc: dict, *, selected=(), form=None, status_code: int = 200):
    s = settings.get_all()
    return render(request, "serial.html", status_code=status_code, doc=doc, contacts=_contacts(user),
                  selected={int(x) for x in selected}, form=form or {}, uses_fields=serial.uses_recipient_fields(doc),
                  max_recipients=serial.MAX_RECIPIENTS, LANGS=LANGS, expiry_default=s["default_expiry_days"],
                  expiry_max=s["max_expiry_days"], pdf_problem=documents.pdf_problem(),
                  placeholders=letterheads.RECIPIENT_PLACEHOLDERS)


@router.get("/documents/{did}/serial")
def serial_form(request: Request, did: int):
    user = require_user(request)
    doc = _own_doc(user, did)
    job = serial.running_for(user["id"])
    if job:
        return redirect(f"/serial/{job.id}", "Es läuft bereits ein Serienbrief.", "info")
    return _page(request, user, doc)


@router.get("/documents/{did}/serial/preview")
def serial_preview(request: Request, did: int, c: int = 0):
    user = require_user(request)
    doc = _own_doc(user, did)
    contact = db.one("SELECT * FROM contacts WHERE id=? AND owner_id=?", c, user["id"])
    if not contact:
        raise NotFound()
    try:
        pdf = serial.render_letter(doc, contact, user)
    except documents.DocumentError as e:
        return render(request, "message.html", title="PDF nicht möglich", text=str(e), status_code=503)
    name = documents.pdf_filename(dict(doc, title=f"{doc['title']} – {serial.label(contact)}"))
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": disposition(name, inline=True), "Cache-Control": "no-store",
        "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'"})


@router.post("/documents/{did}/serial")
async def serial_start(request: Request, did: int):
    user = await run_in_threadpool(require_user, request)
    doc = await run_in_threadpool(_own_doc, user, did)
    form = await request.form()
    ids = []
    for v in form.getlist("c"):
        try:
            ids.append(int(str(v)))
        except ValueError:
            continue
    mode = str(form.get("mode") or "")
    data = {k: str(form.get(k) or "") for k in ("mode", "subject", "message", "expiry_days", "lang", "duplex")}
    try:
        expiry = int(data["expiry_days"] or settings.get("default_expiry_days"))
    except ValueError:
        expiry = settings.get("default_expiry_days")
    try:
        job = await run_in_threadpool(serial.start, user, doc, ids, mode, duplex=data["duplex"] == "1",
                                      subject=data["subject"], message=data["message"], expiry_days=expiry,
                                      lang=data["lang"] if data["lang"] in LANGS else "de")
    except serial.SerialError as e:
        resp = await run_in_threadpool(_page, request, user, doc, selected=ids, form=dict(data, error=str(e)),
                                       status_code=400)
        return resp
    return redirect(f"/serial/{job.id}")


def _job(user, jid: str) -> serial.Job:
    job = serial.get(jid, user["id"])
    if not job:
        raise NotFound()
    return job


@router.get("/serial/{jid}")
def serial_job(request: Request, jid: str):
    user = require_user(request)
    job = serial.get(jid, user["id"])
    if not job:
        return render(request, "message.html", title="Serienbrief nicht mehr vorhanden",
                      text="Dieser Serienbrief ist nicht mehr abrufbar (Ergebnisse werden nach einer Stunde oder bei "
                           "einem Neustart des Servers gelöscht). Bitte erstellen Sie ihn erneut.", status_code=404,
                      back=True)
    return render(request, "serial_job.html", job=job)


@router.get("/serial/{jid}/download")
def serial_download(request: Request, jid: str):
    user = require_user(request)
    job = _job(user, jid)
    if job.status != "done" or job.result is None:
        raise NotFound()
    media = "application/pdf" if job.filename.endswith(".pdf") else "application/zip"
    return Response(job.result, media_type=media, headers={
        "Content-Disposition": disposition(job.filename), "Cache-Control": "no-store"})


@router.post("/serial/{jid}/cancel")
def serial_cancel(request: Request, jid: str):
    user = require_user(request)
    job = _job(user, jid)
    if job.active:
        serial.cancel(job)
    return redirect(f"/serial/{jid}", "Der Serienbrief wird abgebrochen.", "info")
