"""Dokumente: Editor, PDF und Versand als Anhang einer Sendung."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from .. import db, documents, letterheads, scans, storage
from ..security import csrf_check
from ..web import NotFound, disposition, form_bool, redirect, render, require_user

router = APIRouter(dependencies=[Depends(csrf_check)])

DOC_COLS = "id, owner_id, title, layout, is_template, shared, size, created_at, updated_at"


def _doc_row(user, did: int, write: bool = False):
    row = db.one("SELECT * FROM documents WHERE id=?", did)
    if not row or not (row["owner_id"] == user["id"] if write else documents.readable(row, user)):
        raise NotFound()
    return row


def _pdf_upload(user, doc: dict) -> dict:
    pdf = documents.render_pdf(doc, user)
    name = documents.pdf_filename(doc)
    uid = storage.upload_from_bytes("user", str(user["id"]), name, pdf)
    return {"id": uid, "name": name, "size": len(pdf)}


@router.get("/documents")
def documents_list(request: Request):
    user = require_user(request)
    docs = db.all_(f"SELECT {DOC_COLS} FROM documents WHERE owner_id=? AND is_template=0 ORDER BY updated_at DESC",
                   user["id"])
    tpls = db.all_("SELECT d.id, d.owner_id, d.title, d.layout, d.shared, d.updated_at, u.name AS owner_name "
                   "FROM documents d LEFT JOIN users u ON u.id=d.owner_id "
                   "WHERE d.is_template=1 AND (d.owner_id=? OR d.shared=1) ORDER BY d.title", user["id"])
    return render(request, "documents.html", docs=docs, tpls=tpls, pdf_problem=documents.pdf_problem(),
                  snippets=documents.snippets(user["id"]), n_letterheads=len(letterheads.list_for(user)),
                  scans=scans.list_for(user["id"]))


@router.post("/documents/new")
def documents_new(request: Request, layout: str = Form("letter"), template: int = Form(0)):
    user = require_user(request)
    if template:
        src = documents.load(_doc_row(user, template))
        meta = dict(src["meta"])
        # Briefkopf: der der Vorlage, sofern der Benutzer ihn verwenden darf – sonst sein eigener Standard
        lid = meta.get("letterhead_id") or 0
        if lid and not letterheads.readable(db.one("SELECT owner_id, shared FROM letterheads WHERE id=?", lid), user["id"]):
            lid = letterheads.default_id_for(user)
        lh, _ = letterheads.resolve(lid, user["id"])
        meta["letterhead_id"] = lh["id"]
        values = letterheads.sender_values(lh, user)
        html = letterheads.fill_html(src["html"], values)
        meta["subject"] = letterheads.fill_text(meta.get("subject", ""), values)
        if src["layout"] == "letter":  # Absenderangaben und Datum frisch aus dem Briefkopf
            meta["info"] = letterheads.info_text(lh, user)
        title = src["title"]
        did = documents.create(user, src["layout"], title, html, meta)
    else:
        did = documents.create(user, layout)
    return redirect(f"/documents/{did}")


@router.post("/documents/import")
async def documents_import(request: Request, file: UploadFile = File(...), layout: str = Form("plain")):
    user = await run_in_threadpool(require_user, request)
    data = await file.read(documents.MAX_DOCX + 1)
    try:
        title, html = await run_in_threadpool(documents.import_docx, data)
    except documents.DocumentError as e:
        return redirect("/documents", str(e), "error")
    title = title or (file.filename or "Word-Dokument").rsplit(".", 1)[0]
    did = await run_in_threadpool(documents.create, user, layout, title, html, None)
    return redirect(f"/documents/{did}", "Die Word-Datei wurde übernommen. Bitte prüfen Sie Formatierung und Bilder.")


def _letterhead_options(user, doc: dict) -> list[dict]:
    """Briefköpfe zur Auswahl im Editor (mit Rücksendeangabe, Infoblock und Version für das Hintergrundbild)."""
    opts = []
    builtin = letterheads.builtin()
    cands = [(builtin, None)] + [(letterheads.load(r), letterheads.background(r)) for r in
                                 (db.one("SELECT * FROM letterheads WHERE id=?", x["id"]) for x in letterheads.list_for(user))]
    cur = doc["meta"].get("letterhead_id") or 0
    if cur and all(lh["id"] != cur for lh, _ in cands):
        if doc["owner_id"] == user["id"]:  # gelöscht oder nicht mehr freigegeben → Standard
            cands.append(letterheads.resolve(cur, user["id"]))
        else:  # Vorlage eines anderen mit dessen privatem Briefkopf: nicht offenlegen
            cands.append((dict(builtin, id=cur, title="Briefkopf der Vorlage"), None))
    for lh, bg in cands:
        opts.append({"id": lh["id"], "title": lh["title"], "sender_line": letterheads.sender_line(lh),
                     "info": letterheads.info_text(lh, user), "font": lh["font"], "v": letterheads.version(lh, bg),
                     "has_bg": bool(bg), "footer": bool(bg) or bool(letterheads.footer_columns(lh))})
    return opts


@router.get("/documents/{did}")
def documents_edit(request: Request, did: int):
    user = require_user(request)
    row = _doc_row(user, did)
    doc = documents.load(row)
    readonly = row["owner_id"] != user["id"]
    lhs = _letterhead_options(user, doc)
    return render(request, "document_edit.html", doc=doc, readonly=readonly, fonts=list(documents.FONTS),
                  font_css=documents.FONTS, letterheads=lhs, snippets=[] if readonly else documents.snippets(user["id"]),
                  signature="" if readonly else documents.signature_image(user),
                  placeholders={"Absender": letterheads.SENDER_PLACEHOLDERS,
                                "Empfänger": letterheads.RECIPIENT_PLACEHOLDERS},
                  pdf_problem=documents.pdf_problem())


@router.get("/api/letter-contacts")
def letter_contacts(request: Request):
    """Adressbuch für „Empfänger übernehmen“: Anschrift nach DIN 5008 und Werte der Platzhalter."""
    user = require_user(request)
    rows = db.all_("SELECT * FROM contacts WHERE owner_id=? ORDER BY CASE WHEN name='' THEN company ELSE name END, email",
                   user["id"])
    return JSONResponse([{"id": r["id"], "label": r["name"] or r["company"] or r["email"] or "?",
                          "sub": " · ".join(x for x in (r["company"] if r["name"] else "", r["city"], r["email"]) if x),
                          "address": letterheads.address_lines(r), "values": letterheads.recipient_values(r)}
                         for r in rows])


@router.post("/api/snippets")
async def snippet_new(request: Request):
    user = await run_in_threadpool(require_user, request)
    if int(request.headers.get("content-length") or 0) > documents.MAX_SNIPPET + 10_000:
        return JSONResponse({"error": "Der Textbaustein ist zu groß (maximal 2 MB)."}, 413)
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return JSONResponse({"error": "Ungültige Daten"}, 400)
    try:
        sid = await run_in_threadpool(documents.snippet_create, user["id"], str(data.get("title", "")),
                                      str(data.get("html", "")))
    except documents.DocumentError as e:
        return JSONResponse({"error": str(e)}, 400)
    return {"ok": True, "snippets": documents.snippets(user["id"]), "id": sid}


@router.post("/documents/snippets/{sid}/delete")
def snippet_delete(request: Request, sid: int):
    user = require_user(request)
    db.run("DELETE FROM snippets WHERE id=? AND owner_id=?", sid, user["id"])
    return redirect("/documents#textbausteine", "Der Textbaustein wurde gelöscht.")


@router.post("/api/documents/{did}")
async def documents_save(request: Request, did: int):
    user = await run_in_threadpool(require_user, request)
    await run_in_threadpool(_doc_row, user, did, True)  # prüft die Schreibrechte
    if int(request.headers.get("content-length") or 0) > documents.MAX_HTML + 200_000:
        return JSONResponse({"error": "Das Dokument ist zu groß (maximal 20 MB einschließlich Bilder)."}, 413)
    try:
        data = await request.json()
    except ValueError:
        return JSONResponse({"error": "Ungültige Daten"}, 400)
    if not isinstance(data, dict) or not isinstance(data.get("meta", {}), dict):
        return JSONResponse({"error": "Ungültige Daten"}, 400)
    shared = form_bool(data.get("shared")) if user["is_admin"] else None
    try:
        await run_in_threadpool(documents.save, did, title=str(data.get("title", "")), layout=str(data.get("layout", "")),
                                html=str(data.get("html", "")), meta=data.get("meta") or {},
                                is_template=form_bool(data.get("is_template")), shared=shared)
    except documents.DocumentError as e:
        return JSONResponse({"error": str(e)}, 413)
    return {"ok": True, "updated_at": db.now()}


@router.get("/documents/{did}/pdf")
def documents_pdf(request: Request, did: int, download: str = ""):
    user = require_user(request)
    doc = documents.load(_doc_row(user, did))
    try:
        pdf = documents.render_pdf(doc, user)
    except documents.DocumentError as e:
        return render(request, "message.html", title="PDF nicht möglich", text=str(e), status_code=503)
    name = documents.pdf_filename(doc)
    disp = "attachment" if download == "1" else "inline"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": disposition(name, inline=disp == "inline"), "Cache-Control": "no-store",
        "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'"})


@router.post("/api/documents/{did}/attach")
def documents_attach(request: Request, did: int):
    """PDF erzeugen und als fertigen Upload bereitstellen (Formular „Neue Sendung“)."""
    user = require_user(request)
    doc = documents.load(_doc_row(user, did))
    try:
        return _pdf_upload(user, doc)
    except documents.DocumentError as e:
        return JSONResponse({"error": str(e)}, 503)


@router.post("/documents/{did}/send")
def documents_send(request: Request, did: int, mode: str = Form("secure")):
    user = require_user(request)
    doc = documents.load(_doc_row(user, did))
    try:
        up = _pdf_upload(user, doc)
    except documents.DocumentError as e:
        return redirect(f"/documents/{did}", str(e), "error")
    mode = "secure" if mode == "secure" else "transfer"
    # Bei vertraulichen Nachrichten steht der Betreff unverschlüsselt in der Mail – deshalb nicht vorbelegen
    subject = "" if mode == "secure" else (doc["meta"].get("subject") or doc["title"])
    return redirect(f"/compose?mode={mode}&att={up['id']}" + (f"&subject={quote(subject[:300])}" if subject else ""))


@router.post("/documents/{did}/duplicate")
def documents_duplicate(request: Request, did: int):
    user = require_user(request)
    src = documents.load(_doc_row(user, did))
    new = documents.create(user, src["layout"], f"{src['title']} (Kopie)", src["html"], src["meta"])
    return redirect(f"/documents/{new}", "Kopie angelegt.")


@router.post("/documents/{did}/delete")
def documents_delete(request: Request, did: int):
    user = require_user(request)
    row = _doc_row(user, did, write=True)
    db.run("DELETE FROM documents WHERE id=?", did)
    return redirect("/documents", f"„{row['title']}“ wurde gelöscht.")
