"""Briefköpfe: anlegen, gestalten (mit Live-Vorschau), als Standard festlegen, für alle freigeben."""
import base64
import threading

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from .. import db, documents, letterheads, settings
from ..security import csrf_check
from ..web import NotFound, form_bool, redirect, render, require_user

router = APIRouter(dependencies=[Depends(csrf_check)])

_thumbs: dict[str, bytes] = {}
_thumbs_lock = threading.Lock()


def _row(user, lid: int, write: bool = False):
    row = db.one("SELECT * FROM letterheads WHERE id=?", lid)
    if not row or not letterheads.readable(row, user["id"]):
        raise NotFound()
    if write and not _can_edit(user, row):
        raise NotFound()
    return row


def _can_edit(user, row) -> bool:
    return row["owner_id"] == user["id"] or (bool(row["shared"]) and bool(user["is_admin"]))


def _png_response(png: bytes) -> Response:
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


def _thumb(key: str, make) -> bytes:
    png = _thumbs.get(key)
    if png is None:
        png = make()
        with _thumbs_lock:
            while len(_thumbs) >= 60:
                _thumbs.pop(next(iter(_thumbs)))
            _thumbs[key] = png
    return png


def _sample(design: str) -> dict:
    lh = letterheads.defaults(design)
    private = design == "schlicht"
    lh.update(name="Erika Mustermann" if private else "Beispiel GmbH", name2="" if private else "Planung & Beratung",
              street="Musterstraße 1", city="12345 Musterstadt", phone="01234 56789",
              email="erika@beispiel.de" if private else "info@beispiel.de", web="" if private else "www.beispiel.de",
              logo="none" if private else "brand")
    lh.update(id=0)
    return lh


@router.get("/documents/letterheads")
def lh_list(request: Request):
    user = require_user(request)
    rows = letterheads.list_for(user)
    s = settings.get_all()
    return render(request, "letterheads.html", rows=rows, designs=letterheads.DESIGNS,
                  my_default=letterheads.default_id_for(user), all_default=int(s["letter_default_id"] or 0),
                  pdf_problem=documents.pdf_problem())


@router.get("/documents/letterheads/design/{design}.png")
def lh_design_png(request: Request, design: str):
    require_user(request)
    if design not in letterheads.DESIGNS:
        raise NotFound()
    try:
        s = settings.get_all()
        png = _thumb(f"design:{design}:{s['brand_color']}:{s['brand_accent']}:{s['brand_logo']}:{s['org_name']}:{s['brand_name']}",
                     lambda: documents.pdf_page_png(documents.render_with(_sample_doc(), _sample(design), None), 0.9))
    except documents.DocumentError:
        raise NotFound() from None
    return _png_response(png)


def _sample_doc() -> dict:
    return {"title": "", "layout": "letter", "html": "<p>Sehr geehrte Damen und Herren,</p><p>" + "Text " * 60 + "</p>",
            "owner_id": 0, "meta": documents.clean_meta({"address": "Frau\nErika Muster\nBeispielweg 5\n12345 Musterstadt",
                                                          "info": "Musterstadt, 1. Januar 2027", "subject": "Betreff",
                                                          "show_letterhead": True})}


@router.post("/documents/letterheads/new")
def lh_new(request: Request, design: str = Form("klassisch")):
    user = require_user(request)
    lid = letterheads.create(user, letterheads.DESIGNS.get(design, letterheads.DESIGNS["klassisch"])["label"],
                             letterheads.new_for(user, design))
    return redirect(f"/documents/letterheads/{lid}")


@router.get("/documents/letterheads/{lid}")
def lh_edit(request: Request, lid: int):
    user = require_user(request)
    row = _row(user, lid)
    lh = letterheads.load(row)
    bg = letterheads.background(row) if row["bg_enc"] else None
    return render(request, "letterhead_edit.html", lh=lh, bg_pdfa=bool(bg) and documents.background_is_pdfa(bg), v=letterheads.version(lh, None) + (row["bg_enc"] or b"")[:6].hex(),
                  editable=_can_edit(user, row), designs=letterheads.DESIGNS,
                  fonts=list(documents.FONTS), placeholders=letterheads.SENDER_PLACEHOLDERS,
                  my_default=letterheads.default_id_for(user) == lid,
                  all_default=int(settings.get("letter_default_id") or 0) == lid, pdf_problem=documents.pdf_problem())


@router.get("/documents/letterheads/{lid}/preview.png")
def lh_preview_png(request: Request, lid: int):
    user = require_user(request)
    row = _row(user, lid)
    lh, bg = letterheads.load(row), letterheads.background(row)
    try:
        png = _thumb(f"prev:{user['id']}:{letterheads.version(lh, bg)}",
                     lambda: documents.preview_png(lh, bg, user))
    except documents.DocumentError:
        raise NotFound() from None
    return _png_response(png)


@router.get("/documents/letterheads/{lid}/sheet.png")
def lh_sheet_png(request: Request, lid: int, layout: str = "letter"):
    """Hintergrund des Blatts im Editor: Briefkopf ohne Inhalt. lid 0 = Standard, -1 = ohne Briefkopf."""
    user = require_user(request)
    if lid < 0:
        lh, bg = None, None
    elif lid == 0:
        lh, bg = letterheads.builtin(), None
    else:
        row = db.one("SELECT * FROM letterheads WHERE id=?", lid)
        lh, bg = (letterheads.load(row), letterheads.background(row)) if letterheads.readable(row, user["id"]) \
            else (letterheads.builtin(), None)
    try:
        return _png_response(documents.sheet_png(lh, bg, layout))
    except documents.DocumentError:
        raise NotFound() from None


@router.post("/api/letterheads/{lid}")
async def lh_save(request: Request, lid: int):
    """Speichern (automatisch beim Gestalten) und Vorschau zurückgeben."""
    user = await run_in_threadpool(require_user, request)
    row = await run_in_threadpool(_row, user, lid, True)
    if int(request.headers.get("content-length") or 0) > 4 * 1024 * 1024:
        return JSONResponse({"error": "Das Logo ist zu groß (maximal 2 MB)."}, 413)
    try:
        data = await request.json()
    except ValueError:
        return JSONResponse({"error": "Ungültige Daten"}, 400)
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        return JSONResponse({"error": "Ungültige Daten"}, 400)
    shared = form_bool(data.get("shared")) if user["is_admin"] else None
    await run_in_threadpool(letterheads.save, lid, str(data.get("title", "")), data["data"], shared)
    if shared is False and int(settings.get("letter_default_id") or 0) == lid:
        settings.set_("letter_default_id", 0)
    out = {"ok": True}
    if data.get("preview"):
        row = db.one("SELECT * FROM letterheads WHERE id=?", lid)
        lh, bg = letterheads.load(row), letterheads.background(row)
        try:
            png = await run_in_threadpool(documents.preview_png, lh, bg, user)
            out["png"] = "data:image/png;base64," + base64.b64encode(png).decode()
        except documents.DocumentError as e:
            out["preview_error"] = str(e)
    return out


@router.post("/documents/letterheads/{lid}/background")
async def lh_background(request: Request, lid: int, file: UploadFile | None = File(None), remove: str = Form("")):
    user = await run_in_threadpool(require_user, request)
    await run_in_threadpool(_row, user, lid, True)
    back = f"/documents/letterheads/{lid}"
    if remove:
        await run_in_threadpool(letterheads.set_background, lid, None)
        return redirect(back, "Das eigene Briefpapier wurde entfernt.")
    if file is None or not file.filename:
        return redirect(back, "Bitte eine PDF-Datei auswählen.", "error")
    data = await file.read(letterheads.MAX_BACKGROUND + 1)
    if len(data) > letterheads.MAX_BACKGROUND:
        return redirect(back, "Das Briefpapier ist größer als 10 MB.", "error")
    try:
        await run_in_threadpool(documents.check_background, data)
    except documents.DocumentError as e:
        return redirect(back, str(e), "error")
    await run_in_threadpool(letterheads.set_background, lid, data)
    return redirect(back, "Ihr Briefpapier wurde übernommen. Der Text wird nun darauf gedruckt.")


@router.post("/documents/letterheads/{lid}/default")
def lh_default(request: Request, lid: int, scope: str = Form("me")):
    user = require_user(request)
    row = _row(user, lid)
    if scope == "all":
        if not user["is_admin"] or not row["shared"]:
            return redirect(f"/documents/letterheads/{lid}", "Nur ein für alle freigegebener Briefkopf kann Standard "
                            "für alle sein.", "error")
        settings.set_("letter_default_id", lid)
        return redirect("/documents/letterheads", f"„{row['name']}“ ist jetzt der Standard für alle Benutzer.")
    db.run("UPDATE users SET letterhead_id=? WHERE id=?", lid, user["id"])
    return redirect("/documents/letterheads", f"„{row['name']}“ wird ab jetzt für Ihre neuen Briefe verwendet.")


@router.post("/documents/letterheads/{lid}/duplicate")
def lh_duplicate(request: Request, lid: int):
    user = require_user(request)
    row = _row(user, lid)
    lh = letterheads.load(row)
    new = letterheads.create(user, f"{row['name']} (Kopie)", lh)
    bg = letterheads.background(row)
    if bg:
        letterheads.set_background(new, bg)
    return redirect(f"/documents/letterheads/{new}", "Kopie angelegt – Sie können sie jetzt anpassen.")


@router.post("/documents/letterheads/{lid}/delete")
def lh_delete(request: Request, lid: int):
    user = require_user(request)
    row = _row(user, lid, write=True)
    db.run("DELETE FROM letterheads WHERE id=?", lid)
    db.run("UPDATE users SET letterhead_id=0 WHERE letterhead_id=?", lid)
    if int(settings.get("letter_default_id") or 0) == lid:
        settings.set_("letter_default_id", 0)
    return redirect("/documents/letterheads", f"Der Briefkopf „{row['name']}“ wurde gelöscht. Briefe, die ihn "
                    "verwendet haben, erhalten den Standard-Briefkopf.")
