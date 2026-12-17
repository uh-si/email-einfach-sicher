"""Scannen mit dem Smartphone: Aufnahme-Seite, PDF erzeugen, Scans ansehen, senden, umbenennen, löschen."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import UploadFile

from .. import documents, scans, storage
from ..security import csrf_check
from ..web import NotFound, disposition, redirect, render, require_user

router = APIRouter(dependencies=[Depends(csrf_check)])


@router.get("/scan")
def scan_page(request: Request):
    user = require_user(request)
    resp = render(request, "scan.html", pdf_problem=documents.pdf_problem(), max_pages=scans.MAX_PAGES,
                  recent=scans.list_for(user["id"])[:5])
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    return resp


@router.post("/api/scans")
async def scan_create(request: Request):
    user = await run_in_threadpool(require_user, request)
    try:
        form = await request.form(max_files=scans.MAX_PAGES + 1, max_fields=10)
    except Exception:
        return JSONResponse({"error": f"Höchstens {scans.MAX_PAGES} Seiten je Scan."}, 400)
    pages = []
    total = 0
    for f in form.getlist("pages"):
        if not isinstance(f, UploadFile):
            continue
        data = await f.read(scans.MAX_PAGE_BYTES + 1)
        total += len(data)
        if len(data) > scans.MAX_PAGE_BYTES or total > scans.MAX_TOTAL:
            return JSONResponse({"error": "Der Scan ist zu groß (höchstens 8 MB je Seite und 30 MB insgesamt)."}, 413)
        pages.append(data)
    title = str(form.get("title") or "")
    try:
        pdf, n = await run_in_threadpool(scans.build_pdf, pages, title)
    except scans.ScanError as e:
        return JSONResponse({"error": str(e)}, 400)
    except documents.DocumentError as e:
        return JSONResponse({"error": str(e)}, 503)
    sid = await run_in_threadpool(scans.create, user, title, pdf, n)
    return {"ok": True, "id": sid, "url": f"/scans/{sid}"}


def _own(user, sid: int):
    row = scans.get(user["id"], sid)
    if not row:
        raise NotFound()
    return row


@router.get("/scans/{sid}")
def scan_view(request: Request, sid: int):
    user = require_user(request)
    return render(request, "scan_detail.html", scan=_own(user, sid))


@router.get("/scans/{sid}/preview.png")
def scan_preview(request: Request, sid: int):
    user = require_user(request)
    _own(user, sid)
    png = documents.pdf_page_png(scans.pdf_of(user["id"], sid), scale=0.8)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/scans/{sid}/pdf")
def scan_pdf(request: Request, sid: int, download: str = ""):
    user = require_user(request)
    row = _own(user, sid)
    disp = "attachment" if download == "1" else "inline"
    return Response(scans.pdf_of(user["id"], sid), media_type="application/pdf", headers={
        "Content-Disposition": disposition(scans.filename(row["title"]), inline=disp == "inline"),
        "Cache-Control": "private, no-store", "X-Frame-Options": "SAMEORIGIN",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'"})


@router.post("/scans/{sid}/send")
def scan_send(request: Request, sid: int, mode: str = Form("secure")):
    user = require_user(request)
    row = _own(user, sid)
    uid = storage.upload_from_bytes("user", str(user["id"]), scans.filename(row["title"]), scans.pdf_of(user["id"], sid))
    mode = "secure" if mode == "secure" else "transfer"
    subject = "" if mode == "secure" else row["title"]
    return redirect(f"/compose?mode={mode}&att={uid}" + (f"&subject={quote(subject[:300])}" if subject else ""))


@router.post("/scans/{sid}/rename")
def scan_rename(request: Request, sid: int, title: str = Form("")):
    user = require_user(request)
    _own(user, sid)
    scans.rename(user["id"], sid, title)
    return redirect(f"/scans/{sid}", "Gespeichert.")


@router.post("/scans/{sid}/delete")
def scan_delete(request: Request, sid: int):
    user = require_user(request)
    row = _own(user, sid)
    scans.delete(user["id"], sid)
    return redirect("/documents#scans", f"Der Scan „{row['title']}“ wurde gelöscht.")
