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

AUTO_DIR = "sicherungen"              # Automatische Sicherungen vor Updates (nas-update.sh)
UPLOAD_PREFIX = ".restore-upload-"   # im Browser hochgeladene Sicherungen (im Datenordner)
STAGING = ".restore-staging"
MARKER = ".restore-pending.json"
DONE = ".restore-done.json"
OLD = ".vor-wiederherstellung"
KEEP_IN_DATA = {STAGING, MARKER, OLD, AUTO_DIR, ".secrets.env"}
TMP_PREFIX = ".sicherung-"             # temporäre Dateien beim Erstellen einer Sicherung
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


def upload_path(data_dir: Path) -> Path:
    import secrets
    return data_dir / f"{UPLOAD_PREFIX}{secrets.token_hex(6)}.tar.gz"


def stage(data_dir: Path, path: Path, access_ip: str = "") -> dict:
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
        json.dump({**{k: info[k] for k in ("key", "code", "tz", "version", "old_https_port", "has_files")},
                   "access_ip": access_ip, "phase": 0}, f)
    if path.name.startswith(UPLOAD_PREFIX):
        path.unlink(missing_ok=True)   # enthält den Hauptschlüssel – nicht liegen lassen
    return info


def _save_marker(marker: Path, info: dict) -> None:
    tmp = marker.with_name(marker.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(marker)


def apply_pending(data_dir: Path) -> bool:
    """Beim Start: vorbereitete Wiederherstellung übernehmen. True, wenn etwas übernommen wurde.

    Absturzsicher: Der Fortschritt steht im Marker (phase 1 = alter Stand wird beiseitegelegt, phase 2 = neuer Stand
    wird eingesetzt). Nach einem Abbruch wird an derselben Stelle fortgesetzt; der alte Stand wird nie gelöscht.
    """
    from .config import write_auto_secrets
    marker, st = data_dir / MARKER, data_dir / STAGING / "data"
    if not marker.exists():
        return False
    try:
        info = json.loads(marker.read_text())
        phase = int(info.get("phase", 0))
        if phase == 0 and (not st.is_dir() or not (st / "ees.db").exists()):
            raise ValueError("unvollständig")
    except (ValueError, OSError):
        log.error("Vorbereitete Wiederherstellung ist unvollständig und wird verworfen.")
        marker.unlink(missing_ok=True)
        shutil.rmtree(data_dir / STAGING, ignore_errors=True)
        return False
    old = data_dir / OLD
    if phase == 0:
        shutil.rmtree(old, ignore_errors=True)   # Stand einer früheren Wiederherstellung
        old.mkdir(mode=0o700)
        sec = data_dir / ".secrets.env"
        if sec.exists():
            info["prev_code"] = _parse_env(sec.read_text()).get("EES_SETUP_CODE", "")
            shutil.copy2(sec, old / ".secrets.env")
        info["phase"] = phase = 1
        _save_marker(marker, info)
    if phase == 1:
        for p in list(data_dir.iterdir()):
            if p.name not in KEEP_IN_DATA and not p.name.startswith(MARKER):
                p.rename(old / p.name)
        info["phase"] = phase = 2
        _save_marker(marker, info)
    if st.is_dir():
        for p in list(st.iterdir()):
            if not (data_dir / p.name).exists():
                p.rename(data_dir / p.name)
    if not info.get("has_files") and (old / "files").is_dir() and not (data_dir / "files").exists():
        (old / "files").rename(data_dir / "files")   # Konfigurationssicherung: vorhandene Dateien behalten
    write_auto_secrets(data_dir, info["key"], info.get("code") or info.get("prev_code", ""))
    (data_dir / DONE).write_text(json.dumps({"version": info.get("version", ""),
                                             "old_https_port": info.get("old_https_port", 443),
                                             "access_ip": info.get("access_ip", "")}))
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
    # Webserver-Konfiguration aus den übernommenen Einstellungen neu schreiben. Der Zugang über die IP-Adresse,
    # über die wiederhergestellt wurde, bleibt erhalten (z. B. solange DNS noch auf den alten Server zeigt).
    from . import caddy
    ip = info.get("access_ip") or ""
    (caddy_dir / "Caddyfile").unlink(missing_ok=True)
    caddy.write(setup_ip=ip if caddy.is_ip(ip) else None)
    done.unlink(missing_ok=True)
    return info


def auto_backup(data_dir: Path, caddy_dir: Path, *, keep: int, **kw) -> Path:
    """Sicherung nach data/sicherungen (z. B. vor einem automatischen Update); behält die neuesten `keep`."""
    import datetime
    d = data_dir / AUTO_DIR
    d.mkdir(mode=0o700, exist_ok=True)
    out = d / f"sicherung-{datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.tar.gz"
    tmp = data_dir / f"{TMP_PREFIX}{os.getpid()}-{out.name}"
    create_backup(data_dir, caddy_dir, tmp, include_files=True, **kw)
    tmp.replace(out)
    old = sorted(d.glob("sicherung-*.tar.gz"))[:-keep] if keep > 0 else []
    for p in old:
        p.unlink(missing_ok=True)
    return out


def new_download_path(data_dir: Path) -> Path:
    import tempfile
    fd, name = tempfile.mkstemp(dir=data_dir, prefix=TMP_PREFIX, suffix=".tar.gz")
    os.close(fd)
    return Path(name)


def cleanup_temp(data_dir: Path) -> None:
    """Beim Start: Reste abgebrochener Sicherungen und Uploads entfernen."""
    for pat in (TMP_PREFIX + "*", UPLOAD_PREFIX + "*"):
        for p in data_dir.glob(pat):
            p.unlink(missing_ok=True)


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
    import tempfile
    fd, name = tempfile.mkstemp(dir=data_dir, prefix=TMP_PREFIX, suffix=".db")
    os.close(fd)
    tmpdb = Path(name)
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
        if _SKIP_DATA.match(n) or (not include_files and re.match(r"^data/files(/|$)", n)):
            return None
        if not (ti.isreg() or ti.isdir()):
            return None
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        return ti

    def add_tree(tf, root: Path, arc: str):
        # Einzeln hinzufügen: Dateien, die währenddessen verschwinden (z. B. temporäre Dateien einer
        # parallel laufenden Sicherung), werden übersprungen statt die Sicherung abzubrechen.
        for dirpath, dirs, files in os.walk(root):
            rel = os.path.relpath(dirpath, root)
            base = arc if rel == "." else f"{arc}/{rel}"
            ti = None
            try:
                ti = keep(tf.gettarinfo(dirpath, arcname=base))
            except FileNotFoundError:
                pass
            if ti is None:
                dirs[:] = []
                continue
            tf.addfile(ti)
            dirs.sort()
            for f in sorted(files):
                path = os.path.join(dirpath, f)
                if _SKIP_DATA.match(_norm(f"{base}/{f}")):
                    continue
                try:
                    ti = keep(tf.gettarinfo(path, arcname=f"{base}/{f}"))
                    if ti is None:
                        continue
                    if ti.isreg():
                        with open(path, "rb") as fh:
                            tf.addfile(ti, fh)
                    else:
                        tf.addfile(ti)
                except FileNotFoundError:
                    continue

    old_umask = os.umask(0o077)
    try:
        with tarfile.open(out, "w:gz") as tf:
            add_bytes(tf, ".env", env.encode())
            add_bytes(tf, "VERSION", (version + "\n").encode(), 0o644)
            if caddy_dir.is_dir():
                add_tree(tf, caddy_dir, "caddy")
            add_tree(tf, data_dir, "data")
            tf.add(tmpdb, arcname="data/ees-backup.db", filter=lambda ti: (setattr(ti, "uid", 0), setattr(ti, "gid", 0), ti)[2])
    finally:
        os.umask(old_umask)
        tmpdb.unlink(missing_ok=True)
    return out
