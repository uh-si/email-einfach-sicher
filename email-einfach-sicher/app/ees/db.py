"""SQLite-Datenbank: Schema und kleine Hilfsfunktionen."""
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

from .config import cfg

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    pw_hash TEXT,
    is_admin INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    totp_secret TEXT,
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    signature TEXT NOT NULL DEFAULT '',
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_login INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf TEXT NOT NULL,
    mfa_ok INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    ip TEXT, ua TEXT
);
CREATE TABLE IF NOT EXISTS user_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS packages (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    kind TEXT NOT NULL,                 -- transfer | secure | inbound | reply
    parent_id INTEGER REFERENCES packages(id) ON DELETE CASCADE,
    request_id INTEGER REFERENCES upload_requests(id) ON DELETE SET NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',      -- Klartext (nur bei unverschlüsselten Sendungen)
    body_enc BLOB,                      -- verschlüsselter Text
    encrypted INTEGER NOT NULL DEFAULT 0,
    kdf_salt BLOB,
    wrapped_key BLOB,
    access_pw_hash TEXT,                -- optionales Download-Passwort (Dateitransfer)
    lang TEXT NOT NULL DEFAULT 'de',
    expires_at INTEGER NOT NULL,
    max_downloads INTEGER NOT NULL DEFAULT 0,
    notify_access INTEGER NOT NULL DEFAULT 1,
    allow_reply INTEGER NOT NULL DEFAULT 0,
    ext_name TEXT, ext_email TEXT,      -- externer Absender (inbound / reply)
    status TEXT NOT NULL DEFAULT 'active',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    deleted_at INTEGER
);
CREATE INDEX IF NOT EXISTS ix_packages_owner ON packages(owner_id, kind, status);
CREATE TABLE IF NOT EXISTS recipients (
    id INTEGER PRIMARY KEY,
    package_id INTEGER NOT NULL REFERENCES packages(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked INTEGER NOT NULL DEFAULT 0,
    first_access_at INTEGER,
    last_access_at INTEGER
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    package_id INTEGER NOT NULL REFERENCES packages(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    path TEXT NOT NULL,
    encrypted INTEGER NOT NULL DEFAULT 0,  -- 1 = Dateischlüssel mit Sendungsschlüssel (Passwort) geschützt
    file_key BLOB NOT NULL,                -- verpackter Dateischlüssel
    scan_status TEXT NOT NULL DEFAULT 'unscanned',
    scan_detail TEXT
);
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    owner_kind TEXT NOT NULL,           -- user | request | reply
    owner_ref TEXT NOT NULL,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    received INTEGER NOT NULL DEFAULT 0,
    file_key BLOB NOT NULL,             -- Dateischlüssel, mit Serverschlüssel verpackt
    prefix BLOB NOT NULL,
    scan_status TEXT NOT NULL DEFAULT 'unscanned',
    scan_detail TEXT,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    package_id INTEGER REFERENCES packages(id) ON DELETE CASCADE,
    recipient_id INTEGER,
    file_id INTEGER,
    user_id INTEGER,
    ts INTEGER NOT NULL,
    type TEXT NOT NULL,
    ip TEXT, ua TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_pkg ON events(package_id);
CREATE TABLE IF NOT EXISTS upload_requests (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    recipient_email TEXT,
    message TEXT NOT NULL DEFAULT '',
    lang TEXT NOT NULL DEFAULT 'de',
    expires_at INTEGER NOT NULL,
    multi_use INTEGER NOT NULL DEFAULT 0,
    used_count INTEGER NOT NULL DEFAULT 0,
    pubkey BLOB, kdf_salt BLOB, wrapped_priv BLOB,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    layout TEXT NOT NULL DEFAULT 'letter',   -- letter (Brief nach DIN 5008) | plain (freies Dokument)
    is_template INTEGER NOT NULL DEFAULT 0,
    shared INTEGER NOT NULL DEFAULT 0,       -- Vorlage für alle Benutzer
    data_enc BLOB,                           -- Inhalt + Briefangaben, mit Serverschlüssel verschlüsselt
    size INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_documents_owner ON documents(owner_id, is_template);
CREATE TABLE IF NOT EXISTS letterheads (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    shared INTEGER NOT NULL DEFAULT 0,       -- von einem Administrator für alle Benutzer freigegeben
    data_enc BLOB,                           -- Gestaltung und Absenderangaben (verschlüsselt)
    bg_enc BLOB,                             -- eigenes Briefpapier als PDF (verschlüsselt, optional)
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS snippets (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    data_enc BLOB,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    email TEXT,                              -- leer erlaubt (z. B. Behörde nur mit Postanschrift)
    company TEXT NOT NULL DEFAULT '',
    salutation TEXT NOT NULL DEFAULT '',     -- Frau | Herr | '' (neutral)
    title TEXT NOT NULL DEFAULT '',          -- z. B. Dr.
    street TEXT NOT NULL DEFAULT '',
    zip TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    greeting TEXT NOT NULL DEFAULT '',       -- eigene Briefanrede, z. B. „Liebe Anna,“
    UNIQUE(owner_id, email)
);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    pages INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0,
    data_enc BLOB,                           -- PDF (PDF/A), mit Serverschlüssel verschlüsselt
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_scans_owner ON scans(owner_id);
CREATE TABLE IF NOT EXISTS sign_requests (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    signer_name TEXT NOT NULL DEFAULT '',
    signer_email TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'de',
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | signed | declined | cancelled | expired
    access_pw_hash TEXT,                     -- optionaler Zugangscode (separat mitgeteilt)
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked INTEGER NOT NULL DEFAULT 0,
    placement TEXT NOT NULL DEFAULT '',      -- JSON {page, x, y, w} (Anteile der Seite) oder leer = eigenes Blatt
    pages INTEGER NOT NULL DEFAULT 0,
    pdf_enc BLOB,                            -- Originaldokument (verschlüsselt)
    pdf_sha256 TEXT NOT NULL DEFAULT '',
    signed_enc BLOB,                         -- unterschriebenes Dokument mit Prüfprotokoll (verschlüsselt)
    signed_sha256 TEXT NOT NULL DEFAULT '',
    signed_name TEXT NOT NULL DEFAULT '',
    signer_ip TEXT, signer_ua TEXT,
    decline_reason TEXT NOT NULL DEFAULT '',
    opened_at INTEGER,
    signed_at INTEGER,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sign_owner ON sign_requests(owner_id, status);
CREATE TABLE IF NOT EXISTS mail_templates (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT ''
);
"""


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(cfg().db_path, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=30000")
    return con


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """Transaktion: commit bei Erfolg, rollback bei Fehler."""
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


# Spalten, die nach der ersten Version hinzugekommen sind: (Tabelle, Spalte, Definition)
_ADD_COLUMNS = [
    ("users", "letterhead_id", "INTEGER NOT NULL DEFAULT 0"),   # bevorzugter Briefkopf (0 = Standard)
    ("users", "sig_image_enc", "BLOB"),                         # Unterschrift als Bild (verschlüsselt)
    ("users", "ad_guid", "TEXT"),
    ("sign_requests", "sign_level", "TEXT NOT NULL DEFAULT 'simple'"),  # simple | fes
    ("sign_requests", "fes_serial", "TEXT NOT NULL DEFAULT ''"),        # Seriennummer des Einmal-Zertifikats
    ("sign_requests", "fes_timestamp", "INTEGER NOT NULL DEFAULT 0"),   # 1 = mit Zeitstempel eines Dienstes                               # aus dem Active Directory übernommen (objectGUID)
    ("contacts", "salutation", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "title", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "street", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "zip", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "city", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "country", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "greeting", "TEXT NOT NULL DEFAULT ''"),
]


def _migrate(con: sqlite3.Connection) -> None:
    # Adressbuch: E-Mail-Adresse darf ab 1.4.0 leer sein (Kontakte nur mit Postanschrift)
    cols = {r["name"]: r for r in con.execute("PRAGMA table_info(contacts)")}
    if cols and cols["email"]["notnull"]:
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("ALTER TABLE contacts RENAME TO contacts_old")
            ddl = "CREATE TABLE contacts" + SCHEMA.split("CREATE TABLE IF NOT EXISTS contacts", 1)[1].split(");", 1)[0] + ")"
            con.execute(ddl)
            con.execute("INSERT INTO contacts(id, owner_id, name, email, company) "
                        "SELECT id, owner_id, name, email, company FROM contacts_old")
            con.execute("DROP TABLE contacts_old")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    for table, col, ddl in _ADD_COLUMNS:
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        if col not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db() -> None:
    con = connect()
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        _migrate(con)
    finally:
        con.close()


_INT_MAX = 2 ** 63 - 1


def _safe(args: tuple) -> tuple:
    """SQLite kennt nur 64-Bit-Zahlen. Unsinnig große Zahlen (z. B. /sent/99999999999999999999)
    werden zu einer nicht vorhandenen ID statt zu einem Serverfehler."""
    return tuple(-1 if type(a) is int and not -_INT_MAX <= a <= _INT_MAX else a for a in args)


def one(sql: str, *args: Any) -> sqlite3.Row | None:
    con = connect()
    try:
        return con.execute(sql, _safe(args)).fetchone()
    finally:
        con.close()


def all_(sql: str, *args: Any) -> list[sqlite3.Row]:
    con = connect()
    try:
        return con.execute(sql, _safe(args)).fetchall()
    finally:
        con.close()


def run(sql: str, *args: Any) -> int:
    """Führt ein Statement aus und liefert lastrowid."""
    con = connect()
    try:
        cur = con.execute(sql, _safe(args))
        return cur.lastrowid or 0
    finally:
        con.close()


def now() -> int:
    return int(time.time())


def log_event(type_: str, package_id: int | None = None, *, recipient_id: int | None = None,
              file_id: int | None = None, user_id: int | None = None, ip: str | None = None,
              ua: str | None = None, detail: str | None = None) -> None:
    run("INSERT INTO events(package_id, recipient_id, file_id, user_id, ts, type, ip, ua, detail) "
        "VALUES (?,?,?,?,?,?,?,?,?)", package_id, recipient_id, file_id, user_id, now(), type_, ip,
        (ua or "")[:300], detail)
