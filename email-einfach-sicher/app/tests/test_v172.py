"""1.7.2: fertiges Docker-Image – Schlüssel und Einrichtungscode werden beim ersten Start erzeugt."""
import os
import re
import stat

from ees.config import AUTO_SECRETS_FILE, Config


def _env(monkeypatch, data, **extra):
    monkeypatch.setenv("EES_DATA", str(data))
    monkeypatch.delenv("EES_SECRET_KEY", raising=False)
    monkeypatch.delenv("EES_SETUP_CODE", raising=False)
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def test_auto_secrets_created_once_and_kept(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data", EES_AUTO_SECRETS="1")
    c1 = Config()
    path = tmp_path / "data" / AUTO_SECRETS_FILE
    assert path.exists()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert len(c1.secret_key) >= 40
    assert re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", c1.setup_code)
    c2 = Config()  # Neustart: dieselben Werte
    assert (c2.secret_key, c2.setup_code) == (c1.secret_key, c1.setup_code)


def test_env_wins_over_auto_secrets(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data", EES_AUTO_SECRETS="1", EES_SECRET_KEY="aus-env", EES_SETUP_CODE="AAAA-BBBB")
    c = Config()
    assert (c.secret_key, c.setup_code) == ("aus-env", "AAAA-BBBB")
    assert not (tmp_path / "data" / AUTO_SECRETS_FILE).exists()


def test_without_auto_secrets_key_is_required(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path / "data")
    monkeypatch.delenv("EES_AUTO_SECRETS", raising=False)
    try:
        Config()
    except RuntimeError as e:
        assert "EES_SECRET_KEY" in str(e)
    else:
        raise AssertionError("ohne Schlüssel darf die Anwendung nicht starten")
    assert not (tmp_path / "data" / AUTO_SECRETS_FILE).exists()


# ------------------------------------------------------------------ Sicherung / Wiederherstellung im Image
import io
import tarfile

import pytest

from ees import restore


def _tar(path, entries):
    with tarfile.open(path, "w:gz") as tf:
        for name, data, kind in entries:
            ti = tarfile.TarInfo(name)
            if kind == "dir":
                ti.type = tarfile.DIRTYPE
                tf.addfile(ti)
            elif kind == "link":
                ti.type, ti.linkname = tarfile.SYMTYPE, data
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))


def _db(path):
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT)")
    con.execute("INSERT INTO users(email) VALUES ('a@example.org')")
    con.commit()
    con.close()
    return path.read_bytes()


ENV = b"EES_SECRET_KEY=abcDEF123+/=\nEES_SETUP_CODE=AAAA-BBBB-CCCC\nTZ=Europe/Berlin\nEES_HTTPS_PORT=443\n"


def _good(tmp_path, version=b"1.7.1\n", extra=()):
    db = _db(tmp_path / "x.db")
    p = tmp_path / "s.tar.gz"
    _tar(p, [(".env", ENV, "f"), ("VERSION", version, "f"), ("data", None, "dir"),
             ("data/ees-backup.db", db, "f"), ("data/files/ab", b"verschluesselt", "f"), *extra])
    return p


def test_inspect_accepts_backup_from_older_version(tmp_path):
    info = restore.inspect(_good(tmp_path))
    assert info["key"] == "abcDEF123+/=" and info["version"] == "1.7.1" and info["has_files"]


@pytest.mark.parametrize("extra,msg", [
    ((("../boese", b"x", "f"),), "unerwartete"),
    ((("/etc/passwd", b"x", "f"),), "unerwartete"),
    ((("data/link", "/etc/shadow", "link"),), "Verknüpfungen"),
    ((("anderes/datei", b"x", "f"),), "unerwartete"),
])
def test_inspect_rejects_dangerous_archives(tmp_path, extra, msg):
    with pytest.raises(restore.RestoreError, match=msg):
        restore.inspect(_good(tmp_path, extra=extra))


def test_inspect_rejects_newer_version_and_missing_key(tmp_path):
    with pytest.raises(restore.RestoreError, match="neuer"):
        restore.inspect(_good(tmp_path, version=b"99.0.0\n"))
    p = tmp_path / "k.tar.gz"
    _tar(p, [(".env", b"TZ=Europe/Berlin\n", "f"), ("data/ees-backup.db", b"x", "f")])
    with pytest.raises(restore.RestoreError, match="Hauptschlüssel"):
        restore.inspect(p)
    q = tmp_path / "kaputt.tar.gz"
    q.write_bytes(b"keine sicherung")
    with pytest.raises(restore.RestoreError, match="keine gültige"):
        restore.inspect(q)


def test_stage_and_apply_roundtrip(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "ees.db").write_bytes(b"alt")
    (data / ".secrets.env").write_text("EES_SECRET_KEY=alt\nEES_SETUP_CODE=1111-2222-3333\n")
    restore.stage(data, _good(tmp_path))
    assert (data / restore.MARKER).exists() and (data / "ees.db").read_bytes() == b"alt"
    assert restore.apply_pending(data)
    assert (data / "ees.db").read_bytes() != b"alt"
    assert (data / "files" / "ab").read_bytes() == b"verschluesselt"
    assert "EES_SECRET_KEY=abcDEF123+/=" in (data / ".secrets.env").read_text()
    assert (data / restore.OLD / "ees.db").read_bytes() == b"alt"
    assert not (data / restore.MARKER).exists() and not (data / restore.STAGING).exists()
    assert not restore.apply_pending(data)


def test_create_backup_is_restorable(tmp_path):
    data, caddy = tmp_path / "data", tmp_path / "caddy"
    (data / "files").mkdir(parents=True)
    caddy.mkdir()
    _db(data / "ees.db")
    (data / "files" / "f1").write_bytes(b"inhalt")
    (data / ".secrets.env").write_text("EES_SECRET_KEY=geheim\n")
    (data / "uploads").mkdir()
    (data / "uploads" / "tmp").write_bytes(b"x")
    out = tmp_path / "b.tar.gz"
    restore.create_backup(data, caddy, out, include_files=True, secret_key="KEY123", setup_code="A-B",
                          https_port=443, version="1.7.2")
    names = tarfile.open(out).getnames()
    assert ".env" in names and "data/ees-backup.db" in names and "data/files/f1" in names
    assert "data/.secrets.env" not in names and "data/uploads/tmp" not in names and "data/ees.db" not in names
    assert names.count("data/ees-backup.db") == 1
    assert restore.inspect(out)["key"] == "KEY123"
    restore.create_backup(data, caddy, out, include_files=False, secret_key="KEY123", setup_code="A-B",
                          https_port=443, version="1.7.2")
    assert "data/files/f1" not in tarfile.open(out).getnames()


def test_finish_after_restore_keeps_public_port(tmp_path):
    from ees import settings
    data, caddy = tmp_path / "d", tmp_path / "c"
    data.mkdir(); caddy.mkdir()
    (caddy / "Caddyfile").write_text("alt")
    (data / restore.DONE).write_text('{"old_https_port": 443, "version": "1.7.1"}')
    settings.set_many({"tls_mode": "auto", "public_https_port": 0})
    info = restore.finish_after_start(data, caddy)
    assert info["version"] == "1.7.1"
    assert settings.get("public_https_port") == 443
    assert not (caddy / "Caddyfile").exists() and not (data / restore.DONE).exists()
    assert restore.finish_after_start(data, caddy) is None


def test_apply_pending_resumes_after_crash_without_losing_old_data(tmp_path):
    import json
    data = tmp_path / "data"
    data.mkdir()
    (data / "ees.db").write_bytes(b"alt")
    (data / "files").mkdir()
    (data / "files" / "x").write_bytes(b"alte-datei")
    restore.stage(data, _good(tmp_path))
    # Absturz simulieren: Phase 1 begonnen, nur ein Teil des alten Stands beiseitegelegt
    marker = data / restore.MARKER
    info = json.loads(marker.read_text())
    info["phase"] = 1
    marker.write_text(json.dumps(info))
    (data / restore.OLD).mkdir()
    (data / "ees.db").rename(data / restore.OLD / "ees.db")
    assert restore.apply_pending(data)
    assert (data / restore.OLD / "ees.db").read_bytes() == b"alt"
    assert (data / restore.OLD / "files" / "x").read_bytes() == b"alte-datei"
    assert (data / "files" / "ab").read_bytes() == b"verschluesselt"


def test_parallel_backups_use_separate_temp_files(tmp_path):
    import threading
    data, caddy = tmp_path / "data", tmp_path / "caddy"
    data.mkdir(); caddy.mkdir()
    _db(data / "ees.db")
    errors = []

    def run(i):
        try:
            restore.create_backup(data, caddy, tmp_path / f"b{i}.tar.gz", include_files=True, secret_key="K",
                                  setup_code="C", https_port=443, version="1.7.2")
        except Exception as e:  # pragma: no cover
            errors.append(e)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    for i in range(4):
        assert "data/ees-backup.db" in tarfile.open(tmp_path / f"b{i}.tar.gz").getnames()
    assert not list(data.glob(restore.TMP_PREFIX + "*"))
