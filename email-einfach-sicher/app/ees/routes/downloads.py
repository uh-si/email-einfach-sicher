"""Datei-Downloads mit Range-Unterstützung (Downloads können fortgesetzt werden) und ZIP."""
import re

import zipstream
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from .. import storage
from ..web import disposition


def _disposition(name: str) -> str:
    return disposition(name)


def is_first_request(request: Request) -> bool:
    """True, wenn es sich um den Beginn eines Downloads handelt (keine Fortsetzung)."""
    rng = request.headers.get("range", "")
    return not rng or rng.replace(" ", "").startswith("bytes=0-")


def file_response(request: Request, f, package_key: bytes | None) -> Response:
    size = f["size"]
    headers = {"Accept-Ranges": "bytes", "Content-Disposition": _disposition(f["name"]),
               "Cache-Control": "private, no-store"}
    rng = request.headers.get("range")
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (rng or "").replace(" ", ""))
    if m and size > 0 and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else size - 1
        else:
            start, end = max(0, size - int(m.group(2))), size - 1
        end = min(end, size - 1)
        if start > end or start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        headers["Content-Length"] = str(end - start + 1)
        return StreamingResponse(storage.iter_file(f, package_key, start, end), status_code=206,
                                 media_type="application/octet-stream", headers=headers)
    headers["Content-Length"] = str(size)
    return StreamingResponse(storage.iter_file(f, package_key), media_type="application/octet-stream",
                             headers=headers)


def zip_response(files, package_key: bytes | None, zip_name: str) -> Response:
    zs = zipstream.ZipStream(compress_type=zipstream.ZIP_STORED, sized=True)
    used = set()
    for f in files:
        name = f["name"]
        base, dot, ext = name.rpartition(".")
        i = 1
        while name in used:
            name = f"{base} ({i}).{ext}" if dot else f"{f['name']} ({i})"
            i += 1
        used.add(name)
        zs.add(storage.iter_file(f, package_key), name, size=f["size"])
    headers = {"Content-Disposition": _disposition(zip_name), "Content-Length": str(len(zs)),
               "Cache-Control": "private, no-store"}
    return StreamingResponse(iter(zs), media_type="application/zip", headers=headers)
