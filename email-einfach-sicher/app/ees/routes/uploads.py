"""Fortsetzbarer Upload in Teilstücken (wird von Benutzern und Empfängern genutzt).

Ablauf im Browser (static/js/app.js):
  POST  .../uploads            {name, size}        -> {id}
  GET   .../uploads/{id}                           -> {received, size}
  PUT   .../uploads/{id}?offset=N   (Rohdaten)     -> {received, complete, scan_status}
  DELETE .../uploads/{id}
"""
import shutil

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .. import services, settings, storage
from ..config import cfg
from ..security import client_ip, limiter


def _err(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=code)


async def create(request: Request, owner_kind: str, owner_ref: str) -> JSONResponse:
    limit = 2000 if owner_kind == "user" else 200
    if not limiter.hit(f"upload-create:{client_ip(request)}", limit, 3600):
        return _err("Zu viele Uploads in kurzer Zeit. Bitte später erneut versuchen.", 429)
    try:
        data = await request.json()
    except ValueError:
        return _err("Ungültige Anfrage")
    if not isinstance(data, dict):
        return _err("Ungültige Anfrage")
    try:
        size = int(data.get("size", -1))
    except (TypeError, ValueError):
        return _err("Ungültige Größe")
    max_bytes = int(settings.get("max_upload_gb")) * 1024 ** 3
    if size < 0:
        return _err("Ungültige Größe")
    if size > max_bytes:
        return _err(f"Die Datei ist zu groß (maximal {settings.get('max_upload_gb')} GB).", 413)
    free = shutil.disk_usage(cfg().data_dir).free
    if size + 1024 ** 3 > free:
        return _err("Auf dem Server ist nicht genügend Speicherplatz frei. Bitte den Administrator informieren.",
                    507)
    uid = await run_in_threadpool(storage.create_upload, owner_kind, owner_ref, str(data.get("name", "")), size)
    return JSONResponse({"id": uid, "received": 0, "size": size})


def status(upload_id: str, owner_kind: str, owner_ref: str) -> JSONResponse:
    try:
        up = storage.get_upload(upload_id, owner_kind, owner_ref)
    except storage.UploadError as e:
        return _err(str(e), 404)
    return JSONResponse({"id": up["id"], "received": up["received"], "size": up["size"],
                         "complete": storage.upload_complete(up), "scan_status": up["scan_status"]})


_busy: set[str] = set()  # Uploads, an die gerade geschrieben wird (nur ein Schreibvorgang gleichzeitig)


async def put(request: Request, upload_id: str, owner_kind: str, owner_ref: str) -> JSONResponse:
    if upload_id in _busy:
        return JSONResponse({"error": "Dieser Upload wird bereits übertragen.", "received": None, "busy": True}, status_code=409)
    _busy.add(upload_id)
    try:
        return await _put(request, upload_id, owner_kind, owner_ref)
    finally:
        _busy.discard(upload_id)


async def _put(request: Request, upload_id: str, owner_kind: str, owner_ref: str) -> JSONResponse:
    try:
        up = await run_in_threadpool(storage.get_upload, upload_id, owner_kind, owner_ref)
        offset = int(request.query_params.get("offset", "-1"))
        received = await storage.receive(up, offset, request.stream())
    except storage.UploadError as e:
        cur = storage.get_upload(upload_id, owner_kind, owner_ref) if "Offset" in str(e) else None
        return JSONResponse({"error": str(e), "received": cur["received"] if cur else None}, status_code=409)
    except ValueError:
        return _err("Ungültiger Offset")
    complete = received == up["size"]
    scan_status, scan_detail = "unscanned", ""
    if complete and services.should_scan(owner_kind):
        scan_status, scan_detail = await run_in_threadpool(services.scan_upload, upload_id)
        if scan_status == "infected":
            await run_in_threadpool(storage.delete_upload, upload_id)
            return JSONResponse({"error": f"Schadsoftware gefunden ({scan_detail}). Die Datei wurde abgelehnt.",
                                 "infected": True}, status_code=422)
    return JSONResponse({"received": received, "complete": complete, "scan_status": scan_status})


def delete(upload_id: str, owner_kind: str, owner_ref: str) -> JSONResponse:
    try:
        storage.get_upload(upload_id, owner_kind, owner_ref)
    except storage.UploadError as e:
        return _err(str(e), 404)
    storage.delete_upload(upload_id)
    return JSONResponse({"ok": True})
