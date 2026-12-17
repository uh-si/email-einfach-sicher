"""Dateispeicher.

Jede Datei wird bereits beim Hochladen blockweise mit einem eigenen, zufälligen
Dateischlüssel verschlüsselt. Während des Uploads ist dieser Schlüssel mit dem
Serverschlüssel verpackt; beim Versand einer vertraulichen Nachricht wird er mit
dem (passwortgeschützten) Sendungsschlüssel verpackt und der Serverschlüssel-Weg
verworfen. Klartext liegt damit nie auf der Festplatte.
"""
import os
import secrets
import shutil
import sqlite3
from pathlib import Path
from typing import AsyncIterator, Callable, Iterator

from . import crypto, db
from .config import cfg


class UploadError(Exception):
    pass


def server_key() -> bytes:
    return crypto.server_subkey(cfg().secret_key, "files")


def upload_path(upload_id: str) -> Path:
    if not upload_id.replace("-", "").replace("_", "").isalnum():
        raise UploadError("Ungültige Upload-ID")
    return cfg().uploads_dir / f"{upload_id}.part"


def file_path(package_id: int, file_id: int) -> Path:
    return cfg().files_dir / str(package_id) / f"{file_id}.bin"


def safe_name(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1].strip()
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"|?*')
    return (name or "datei")[:200]


def create_upload(owner_kind: str, owner_ref: str, name: str, size: int) -> str:
    upload_id = secrets.token_urlsafe(18)
    fk = crypto.new_key()
    header, prefix = crypto.new_file_header()
    path = upload_path(upload_id)
    with open(path, "wb") as f:
        f.write(header)
        if size == 0:
            f.write(crypto.encrypt_block(fk, prefix, 0, True, b""))
    db.run("INSERT INTO uploads(id, owner_kind, owner_ref, name, size, received, file_key, prefix, created_at) "
           "VALUES (?,?,?,?,?,?,?,?,?)", upload_id, owner_kind, owner_ref, safe_name(name), size, 0,
           crypto.wrap_key(server_key(), fk), prefix, db.now())
    return upload_id


def upload_from_bytes(owner_kind: str, owner_ref: str, name: str, data: bytes) -> str:
    """Erzeugt einen fertigen Upload aus Daten, die auf dem Server entstanden sind (z. B. ein PDF aus dem Editor)."""
    upload_id = create_upload(owner_kind, owner_ref, name, len(data))
    up = db.one("SELECT * FROM uploads WHERE id=?", upload_id)
    if data:
        fk = crypto.unwrap_key(server_key(), up["file_key"])
        with open(upload_path(upload_id), "ab") as f:
            for i in range(0, len(data), crypto.CHUNK):
                block = data[i:i + crypto.CHUNK]
                f.write(crypto.encrypt_block(fk, up["prefix"], i // crypto.CHUNK, i + len(block) == len(data), block))
    db.run("UPDATE uploads SET received=? WHERE id=?", len(data), upload_id)
    return upload_id


def get_upload(upload_id: str, owner_kind: str, owner_ref: str) -> sqlite3.Row:
    row = db.one("SELECT * FROM uploads WHERE id=? AND owner_kind=? AND owner_ref=?", upload_id, owner_kind,
                 str(owner_ref))
    if not row:
        raise UploadError("Upload nicht gefunden")
    return row


async def receive(upload: sqlite3.Row, offset: int, stream: AsyncIterator[bytes]) -> int:
    """Nimmt einen Teil des Uploads entgegen (Offset muss dem bisher Empfangenen entsprechen)."""
    size, received = upload["size"], upload["received"]
    if offset != received:
        raise UploadError(f"Offset {offset} passt nicht, erwartet {received}")
    if received == size:
        return received
    fk = crypto.unwrap_key(server_key(), upload["file_key"])
    prefix = upload["prefix"]
    path = upload_path(upload["id"])
    buf = bytearray()
    with open(path, "r+b") as f:
        f.truncate(crypto.cipher_offset(received))
        f.seek(0, os.SEEK_END)
        written_since_commit = 0

        def flush_block(block: bytes) -> None:
            nonlocal received, written_since_commit
            counter = received // crypto.CHUNK
            last = received + len(block) == size
            f.write(crypto.encrypt_block(fk, prefix, counter, last, block))
            received += len(block)
            written_since_commit += 1

        try:
            async for data in stream:
                if received + len(buf) + len(data) > size:
                    raise UploadError("Mehr Daten als angekündigt")
                buf += data
                while len(buf) >= crypto.CHUNK:
                    flush_block(bytes(buf[:crypto.CHUNK]))
                    del buf[:crypto.CHUNK]
                    if written_since_commit >= 16:
                        f.flush()
                        db.run("UPDATE uploads SET received=? WHERE id=?", received, upload["id"])
                        written_since_commit = 0
            if buf and received + len(buf) == size:
                flush_block(bytes(buf))
                buf.clear()
        finally:
            f.flush()
            db.run("UPDATE uploads SET received=? WHERE id=?", received, upload["id"])
    return received


def upload_complete(upload: sqlite3.Row) -> bool:
    return upload["received"] == upload["size"]


def iter_upload(upload: sqlite3.Row) -> Iterator[bytes]:
    fk = crypto.unwrap_key(server_key(), upload["file_key"])
    return crypto.decrypt_range(fk, upload_path(upload["id"]), upload["size"])


def delete_upload(upload_id: str) -> None:
    upload_path(upload_id).unlink(missing_ok=True)
    db.run("DELETE FROM uploads WHERE id=?", upload_id)


def attach_uploads(package_id: int, upload_ids: list[str], owner_kind: str, owner_ref: str,
                   package_key: bytes | None, scan: Callable[[str], tuple[str, str]] | None = None) -> list[int]:
    """Verschiebt fertige Uploads in eine Sendung. package_key=None -> Serverschlüssel.

    scan: Virenprüfung für Uploads, deren Prüfung noch nicht abgeschlossen ist (z. B. weil die
    Verbindung während der Prüfung abbrach). Es wird erst alles geprüft und dann verschoben, damit
    bei einem Fehler keine bereits hochgeladene Datei verloren geht."""
    file_ids = []
    skey = server_key()
    ups = []
    for uid in dict.fromkeys(upload_ids):
        up = get_upload(uid, owner_kind, owner_ref)
        if not upload_complete(up):
            raise UploadError(f"Upload von {up['name']} ist noch nicht abgeschlossen")
        if scan and up["scan_status"] == "unscanned":
            scan(uid)
            up = get_upload(uid, owner_kind, owner_ref)
        if up["scan_status"] == "infected":
            raise UploadError(f"{up['name']} enthält Schadsoftware und wurde abgelehnt")
        ups.append(up)
    for up in ups:
        uid = up["id"]
        fk = crypto.unwrap_key(skey, up["file_key"])
        wrapped = crypto.wrap_key(package_key if package_key else skey, fk)
        fid = db.run("INSERT INTO files(package_id, name, size, path, encrypted, file_key, scan_status, scan_detail) "
                     "VALUES (?,?,?,?,?,?,?,?)", package_id, up["name"], up["size"], "",
                     1 if package_key else 0, wrapped, up["scan_status"], up["scan_detail"])
        dst = file_path(package_id, fid)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(upload_path(uid), dst)
        db.run("UPDATE files SET path=? WHERE id=?", str(dst.relative_to(cfg().files_dir)), fid)
        db.run("DELETE FROM uploads WHERE id=?", uid)
        file_ids.append(fid)
    return file_ids


def file_key(file_row: sqlite3.Row, package_key: bytes | None) -> bytes:
    if file_row["encrypted"]:
        if package_key is None:
            raise PermissionError("Schlüssel erforderlich")
        return crypto.unwrap_key(package_key, file_row["file_key"])
    return crypto.unwrap_key(server_key(), file_row["file_key"])


def iter_file(file_row: sqlite3.Row, package_key: bytes | None, start: int = 0,
              end: int | None = None) -> Iterator[bytes]:
    key = file_key(file_row, package_key)
    return crypto.decrypt_range(key, cfg().files_dir / file_row["path"], file_row["size"], start, end)


def delete_package_files(package_id: int) -> None:
    shutil.rmtree(cfg().files_dir / str(package_id), ignore_errors=True)


def disk_usage() -> dict:
    total, used, free = shutil.disk_usage(cfg().data_dir)
    stored = 0
    for root, _dirs, files in os.walk(cfg().data_dir):
        for name in files:
            try:
                stored += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return {"total": total, "used": used, "free": free, "percent": round(used * 100 / total, 1) if total else 0,
            "app": stored}
