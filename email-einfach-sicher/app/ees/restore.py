"""Sicherung und Wiederherstellung im fertigen Docker-Image (z. B. Synology NAS).

Format wie backup.sh / Installationsprogramm (tar.gz mit .env, VERSION, caddy/, data/ inkl. data/ees-backup.db).
Sicherungen lassen sich so in beide Richtungen übertragen: Ubuntu-Server ↔ NAS.

Ablauf Wiederherstellung: Die Sicherung wird geprüft und nach data/.restore-staging entpackt. Danach beendet sich
die Anwendung; Docker startet sie neu und beim Start (vor dem ersten Datenbankzugriff) wird der neue Stand
übernommen. Der vorherige Stand bleibt in data/.vor-wiederherstellung liegen.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import tarfile
import threading
import time
from pathlib import Path

log = logging.getLogger("ees.restore")

DROP_DIR = "wiederherstellung"        # Hier kann man Sicherungen per File Station ablegen
AUTO_DIR = "sicherungen"              # Automatische Sicherungen vor Updates (nas-update.sh)
UPLOAD_PREFIX = ".restore-upload-"   # im Browser hochgeladene Sicherungen (im Datenordner)
STAGING = ".restore-staging"
MARKER = ".restore-pending.json"
DONE = ".restore-done.json"
OLD = ".vor-wiederherstellung"
KEEP_IN_DATA = {STAGING, MARKER, OLD, DROP_DIR, AUTO_DIR, ".secrets.env"}
BACKUP_TMP = ".sicherung-download.tar.gz"
_ALLOWED = re.compile(r"^(\.env|VERSION|caddy(/.*)?|data(/.*)?)$")
_VALUE = re.compile(r"^[A-Za-z0-9+/=_.:-]+$")
_FILENAME = re.compile(r"^[A-Za-z0-9._-]+\.tar\.gz$")
# Nicht übernehmen: temporäre Uploads, Testmails, laufende Datenbank, Schlüsseldatei des Images
_SKIP_DATA = re.compile(r"^data/(uploads|maildebug|ees\.db(-wal|-shm)?|\.secrets\.env|\.restore[^/]*|\.sicherung[^/]*|"
                        r"\.vor-wiederherstellung|wiederherstellung|sicherungen)(/|$)")


class RestoreError(Exception):
    pass


def _norm(name: str) -> str:
    n = name[2:] if name.startswith("./") else name
    return n.rstrip("/")


def _parse_env(text: str) -> dict:
    vals = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


def inspect(path: Path) -> dict:
    """Prüft eine Sicherung, ohne etwas zu verändern. Wirft RestoreError mit verständlicher Meldung."""
    from . import __version__
    from .updatecheck import parse_version
    try:
        tf = tarfile.open(path, "r:gz")
    except (tarfile.TarError, OSError, EOFError):
        raise RestoreError("Die Datei ist keine gültige Sicherung (tar.gz).")
    env_text, version, has_db, has_files = None, "", False, False
    with tf:
        try:
            members = tf.getmembers()
        except (tarfile.TarError, OSError, EOFError):
            raise RestoreError("Die Sicherung ist beschädigt oder unvollständig.")
        for m in members:
            n = _norm(m.name)
            if not n or n == ".":
                continue
            if m.name.startswith("/") or ".." in n.split("/") or not _ALLOWED.match(n):
                raise RestoreError("Die Sicherung enthält unerwartete Dateien – Wiederherstellung abgebrochen.")
            if not (m.isreg() or m.isdir()):
                raise RestoreError("Die Sicherung enthält Verknüpfungen oder Gerätedateien – Wiederherstellung abgebrochen.")
            if n == ".env" and m.isreg() and m.size < 64 * 1024:
                env_text = tf.extractfile(m).read().decode("utf-8", "replace")
            elif n == "VERSION" and m.isreg() and m.size < 1024:
                version = tf.extractfile(m).read().decode("utf-8", "replace").strip()
            elif n == "data/ees-backup.db" and m.isreg():
                has_db = True
            elif n.startswith("data/files/") and m.isreg():
                has_files = True
    if env_text is None:
        raise RestoreError("Die Sicherung enthält keine .env-Datei mit dem Hauptschlüssel – keine gültige Sicherung?")
    if not has_db:
        raise RestoreError("Die Sicherung enthält keine Datenbank.")
    env = _parse_env(env_text)
    key = env.get("EES_SECRET_KEY", "")
    if not key or not _VALUE.match(key):
        raise RestoreError("Kein gültiger Hauptschlüssel in der Sicherung.")
    for k in ("EES_SETUP_CODE", "TZ", "EES_HTTPS_PORT"):
        if env.get(k) and not _VALUE.match(env[k]):
            raise RestoreError(f"Ungültiger Wert für {k} in der Sicherung.")
    if version:
        try:
            if parse_version(version) > parse_version(__version__):
                raise RestoreError(f"Die Sicherung stammt aus Version {version}, dieses Programm ist Version {__version__}. "
                                   f"Bitte zuerst auf Version {version} oder neuer aktualisieren.")
        except ValueError:
            raise RestoreError("Die Versionsangabe in der Sicherung ist ungültig.")
    https = env.get("EES_HTTPS_PORT", "")
    return {"version": version or "älter als 1.7", "key": key, "code": env.get("EES_SETUP_CODE", ""),
            "tz": env.get("TZ", ""), "old_https_port": int(https) if https.isdigit() else 443,
            "has_files": has_files}


def drop_dir() -> Path:
    """Ordner „wiederherstellung“ im Projektordner auf dem NAS (in der Compose-Datei als /restore eingebunden)."""
    return Path(os.environ.get("EES_RESTORE_DIR", "/restore"))


def list_drop() -> list[dict]:
    """Sicherungen, die per File Station in den Ordner „wiederherstellung“ gelegt wurden."""
    d = drop_dir()
    out = []
    try:
        entries = sorted(d.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []
    except OSError:
        entries = []
    for p in entries:
        try:
            if p.is_file() and not p.is_symlink() and _FILENAME.match(p.name):
                out.append({"name": p.name, "size": p.stat().st_size})
        except OSError:
            continue
    return out


def drop_file(name: str) -> Path:
    if not _FILENAME.match(name or ""):
        raise RestoreError("Ungültiger Dateiname.")
    p = drop_dir() / name
    if not p.is_file() or p.is_symlink():
        raise RestoreError("Sicherung nicht gefunden.")
    if not os.access(p, os.R_OK):
        raise RestoreError("Die Datei kann nicht gelesen werden. Bitte das Projekt einmal neu starten und erneut versuchen.")
    return p


def upload_path(data_dir: Path) -> Path:
    import secrets
    return data_dir / f"{UPLOAD_PREFIX}{secrets.token_hex(6)}.tar.gz"


def stage(data_dir: Path, path: Path) -> dict:
    """Prüft und entpackt die Sicherung; übernommen wird sie beim nächsten Start."""
    info = inspect(path)
    st = data_dir / STAGING
    shutil.rmtree(st, ignore_errors=True)
    st.mkdir(mode=0o700)
    try:
        with tarfile.open(path, "r:gz") as tf:
            for m in tf.getmembers():
                n = _norm(m.name)
                if not n.startswith("data/") or _SKIP_DATA.match(n):
                    continue
                m.name = n
                tf.extract(m, st, filter="data")
        (st / "data" / "ees-backup.db").rename(st / "data" / "ees.db")
        con = sqlite3.connect(st / "data" / "ees.db")
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RestoreError("Die Datenbank in der Sicherung ist beschädigt.")
            con.execute("SELECT COUNT(*) FROM users").fetchone()
        except sqlite3.DatabaseError:
            raise RestoreError("Die Datenbank in der Sicherung ist beschädigt.")
        finally:
            con.close()
    except RestoreError:
        shutil.rmtree(st, ignore_errors=True)
        raise
    except (tarfile.TarError, OSError, EOFError) as e:
        shutil.rmtree(st, ignore_errors=True)
        raise RestoreError(f"Entpacken fehlgeschlagen ({e.__class__.__name__}). Ist genug Speicherplatz frei?")
    marker = data_dir / MARKER
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({k: info[k] for k in ("key", "code", "tz", "version", "old_https_port", "has_files")}, f)
    if path.name.startswith(UPLOAD_PREFIX) or path.parent == drop_dir():
        try:
            path.unlink(missing_ok=True)   # enthält den Hauptschlüssel – nicht liegen lassen
        except OSError:
            log.warning("Sicherung %s konnte nicht gelöscht werden – bitte von Hand löschen.", path.name)
    return info


def apply_pending(data_dir: Path) -> bool:
    """Beim Start: vorbereitete Wiederherstellung übernehmen. True, wenn etwas übernommen wurde."""
    from .config import write_auto_secrets
    marker, st = data_dir / MARKER, data_dir / STAGING / "data"
    if not marker.exists():
        return False
    try:
        info = json.loads(marker.read_text())
        if not st.is_dir() or not (st / "ees.db").exists():
            raise ValueError("unvollständig")
    except (ValueError, OSError):
        log.error("Vorbereitete Wiederherstellung ist unvollständig und wird verworfen.")
        marker.unlink(missing_ok=True)
        shutil.rmtree(data_dir / STAGING, ignore_errors=True)
        return False
    old = data_dir / OLD
    shutil.rmtree(old, ignore_errors=True)
    old.mkdir(mode=0o700)
    prev_code = ""
    sec = data_dir / ".secrets.env"
    if sec.exists():
        prev_code = _parse_env(sec.read_text()).get("EES_SETUP_CODE", "")
        shutil.copy2(sec, old / ".secrets.env")
    for p in list(data_dir.iterdir()):
        if p.name not in KEEP_IN_DATA:
            p.rename(old / p.name)
    for p in list(st.iterdir()):
        p.rename(data_dir / p.name)
    if not info.get("has_files") and (old / "files").is_dir() and not (data_dir / "files").exists():
        (old / "files").rename(data_dir / "files")   # Konfigurationssicherung: vorhandene Dateien behalten
    write_auto_secrets(data_dir, info["key"], info.get("code") or prev_code)
    done = data_dir / DONE
    done.write_text(json.dumps({"version": info.get("version", ""), "old_https_port": info.get("old_https_port", 443),
                                "tz": info.get("tz", "")}))
    shutil.rmtree(data_dir / STAGING, ignore_errors=True)
    marker.unlink(missing_ok=True)
    log.warning("Wiederherstellung übernommen (Sicherung aus Version %s). Vorheriger Stand: %s",
                info.get("version", "?"), old)
    return True


def finish_after_start(data_dir: Path, caddy_dir: Path) -> dict | None:
    """Nach dem Start mit wiederhergestellter Datenbank: Einstellungen an diese Umgebung anpassen."""
    from . import settings
    done = data_dir / DONE
    if not done.exists():
        return None
    try:
        info = json.loads(done.read_text())
    except (ValueError, OSError):
        info = {}
    # Links behalten den bisherigen öffentlichen Port (z. B. 443), auch wenn der Container intern 8443 nutzt
    if settings.get("public_https_port") in (0, None) and settings.get("tls_mode") == "auto":
        settings.set_("public_https_port", int(info.get("old_https_port") or 443))
    (caddy_dir / "Caddyfile").unlink(missing_ok=True)   # wird aus den übernommenen Einstellungen neu erzeugt
    done.unlink(missing_ok=True)
    return info


def auto_backup(data_dir: Path, caddy_dir: Path, *, keep: int, **kw) -> Path:
    """Sicherung nach data/sicherungen (z. B. vor einem automatischen Update); behält die neuesten `keep`."""
    import datetime
    d = data_dir / AUTO_DIR
    d.mkdir(mode=0o700, exist_ok=True)
    out = d / f"sicherung-{datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.tar.gz"
    tmp = d / (".tmp-" + out.name)
    create_backup(data_dir, caddy_dir, tmp, include_files=True, **kw)
    tmp.rename(out)
    old = sorted(d.glob("sicherung-*.tar.gz"))[:-keep] if keep > 0 else []
    for p in old:
        p.unlink(missing_ok=True)
    return out


def restart_soon(delay: float = 1.5) -> None:
    """Anwendung beenden; Docker startet sie neu (restart: unless-stopped)."""
    def _go():
        time.sleep(delay)
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Thread(target=_go, daemon=True).start()


# ------------------------------------------------------------------ Sicherung erstellen (fertiges Image)

def create_backup(data_dir: Path, caddy_dir: Path, out: Path, *, include_files: bool, secret_key: str,
                  setup_code: str, https_port: int, version: str) -> Path:
    """Sicherung im Format von backup.sh – lässt sich auch auf einem Ubuntu-Server einspielen."""
    import io
    tmpdb = data_dir / "ees-backup.db"
    tmpdb.unlink(missing_ok=True)
    src = sqlite3.connect(data_dir / "ees.db")
    dst = sqlite3.connect(tmpdb)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    tz = os.environ.get("TZ", "Europe/Berlin")
    env = (f"# email. einfach. sicher. – Sicherung aus dem Docker-Image. Enthält den Hauptschlüssel!\n"
           f"EES_SECRET_KEY={secret_key}\nEES_SETUP_CODE={setup_code}\nTZ={tz}\nEES_HTTPS_PORT={https_port}\n")

    def add_bytes(tf, name, data: bytes, mode=0o600):
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
        tf.addfile(ti, io.BytesIO(data))

    def keep(ti: tarfile.TarInfo):
        n = _norm(ti.name)
        if n == "data/ees-backup.db" or _SKIP_DATA.match(n) or (not include_files and re.match(r"^data/files(/|$)", n)):
            return None
        if not (ti.isreg() or ti.isdir()):
            return None
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        return ti

    old_umask = os.umask(0o077)
    try:
        with tarfile.open(out, "w:gz") as tf:
            add_bytes(tf, ".env", env.encode())
            add_bytes(tf, "VERSION", (version + "\n").encode(), 0o644)
            if caddy_dir.is_dir():
                tf.add(caddy_dir, arcname="caddy", filter=keep)
            tf.add(data_dir, arcname="data", filter=keep)
            tf.add(tmpdb, arcname="data/ees-backup.db", filter=lambda ti: (setattr(ti, "uid", 0), setattr(ti, "gid", 0), ti)[2])
    finally:
        os.umask(old_umask)
        tmpdb.unlink(missing_ok=True)
    return out
