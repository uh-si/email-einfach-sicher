"""Briefköpfe: Gestaltung und Absenderangaben für Briefe und Dokumente.

Jeder Benutzer kann beliebig viele Briefköpfe anlegen (z. B. „Privat“, „Firma“, „Verein“). Administratoren können
einen Briefkopf für alle Benutzer freigeben und einen davon als Standard festlegen. Der Briefkopf bestimmt
Design (klassisch, modern, schlicht, elegant), Logo, Farbe, Absender, Rücksendeangabe, Fußzeile und den
Informationsblock neuer Briefe. Alternativ kann ein eigenes Briefpapier (PDF) hinterlegt werden.

Die Angaben werden – wie die Dokumente – mit einem Serverschlüssel verschlüsselt gespeichert.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import html as _html
import json
import re
from pathlib import Path

from . import crypto, db, settings
from .config import cfg

DESIGNS = {
    "klassisch": {"label": "Klassisch", "desc": "Logo oben rechts, Angaben in der Fußzeile – der bewährte Geschäftsbrief."},
    "modern": {"label": "Modern", "desc": "Farbiger Balken, großer Name links, Logo rechts."},
    "schlicht": {"label": "Schlicht", "desc": "Absender oben rechts, ohne Fußzeile – ideal für private Briefe."},
    "elegant": {"label": "Elegant", "desc": "Zentrierter Briefkopf mit feiner Linie, Kontaktzeile darunter."},
}
INFO_BUSINESS = "Kontakt\n{Mein Name}\nTelefon: {Telefon}\nE-Mail: {E-Mail}\n\nDatum: {Datum}"
INFO_PRIVATE = "{Ort}, {Datum}"
DEFAULT_COLOR = "#0b6bcb"
MAX_LOGO = 2 * 1024 * 1024          # Logo als data:-URI
MAX_BACKGROUND = 10 * 1024 * 1024   # eigenes Briefpapier (PDF)
MAX_SIGNATURE = 1024 * 1024
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
LOGO_RE = re.compile(r"data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+")

TEXT_FIELDS = {"name": 120, "name2": 160, "street": 120, "city": 120, "phone": 80, "email": 160, "web": 160,
               "sender_line": 300, "footer": 1500, "info": 1200}

# Platzhalter in Vorlagen, Infoblock und Betreff
SENDER_PLACEHOLDERS = ("{Mein Name}", "{Ort}", "{Telefon}", "{E-Mail}", "{Datum}", "{Datum lang}")
RECIPIENT_PLACEHOLDERS = ("{Anrede}", "{Name}", "{Vorname}", "{Nachname}", "{Firma}")
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]


class LetterheadError(Exception):
    """Fehler mit Meldung für den Benutzer."""


def _key() -> bytes:
    return crypto.server_subkey(cfg().secret_key, "documents")


def _clean_text(s, limit: int) -> str:
    s = str(s or "").replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in s if c == "\n" or c.isprintable())[:limit]


def defaults(design: str = "klassisch") -> dict:
    design = design if design in DESIGNS else "klassisch"
    private = design == "schlicht"
    return {"design": design, "logo": "none" if private else "brand", "logo_img": "", "logo_pos": "right",
            "color": DEFAULT_COLOR, "font": "Arial", "name": "", "name2": "", "street": "", "city": "", "phone": "",
            "email": "", "web": "", "sender_line": "", "footer": "", "show_footer": not private,
            "info": INFO_PRIVATE if private else INFO_BUSINESS, "marks": True}


def clean(data: dict) -> dict:
    from .documents import FONTS
    d = data if isinstance(data, dict) else {}
    out = defaults(str(d.get("design", "")))
    for k, limit in TEXT_FIELDS.items():
        if k in d:
            out[k] = _clean_text(d[k], limit)
    for k in ("name", "name2", "street", "city", "phone", "email", "web", "sender_line"):
        out[k] = out[k].replace("\n", " ").strip()
    if d.get("logo") in ("none", "brand", "custom"):
        out["logo"] = d["logo"]
    if d.get("logo_pos") in ("left", "right", "center"):
        out["logo_pos"] = d["logo_pos"]
    img = str(d.get("logo_img") or "")
    if img and len(img) <= MAX_LOGO * 4 // 3 + 100 and LOGO_RE.fullmatch(img):
        from .documents import image_fix
        out["logo_img"] = image_fix(img) or ""
    else:
        out["logo_img"] = ""
    if out["logo"] == "custom" and not out["logo_img"]:
        out["logo"] = "none"
    if COLOR_RE.fullmatch(str(d.get("color", ""))):
        out["color"] = d["color"].lower()
    if d.get("font") in FONTS:
        out["font"] = d["font"]
    for k in ("show_footer", "marks"):
        if k in d:
            out[k] = bool(d[k]) and d[k] not in ("0", "false", "")
    return out


# ------------------------------------------------------------------ Speicherung

def load(row) -> dict:
    data = {}
    if row["data_enc"]:
        data = json.loads(crypto.decrypt_bytes(_key(), row["data_enc"], f"lh{row['id']}".encode()))
    lh = clean(data)
    lh.update(id=row["id"], title=row["name"], owner_id=row["owner_id"], shared=bool(row["shared"]),
              has_bg=bool(row["bg_enc"]), updated_at=row["updated_at"])
    return lh


def background(row) -> bytes | None:
    if not row["bg_enc"]:
        return None
    return crypto.decrypt_bytes(_key(), row["bg_enc"], f"lhbg{row['id']}".encode())


def save(lid: int, title: str, data: dict, shared: bool | None = None) -> None:
    d = clean(data)
    blob = crypto.encrypt_bytes(_key(), json.dumps(d).encode(), f"lh{lid}".encode())
    title = _clean_text(title, 80).replace("\n", " ").strip() or "Briefkopf"
    if shared is None:
        db.run("UPDATE letterheads SET name=?, data_enc=?, updated_at=? WHERE id=?", title, blob, db.now(), lid)
    else:
        db.run("UPDATE letterheads SET name=?, data_enc=?, shared=?, updated_at=? WHERE id=?", title, blob,
               1 if shared else 0, db.now(), lid)


def set_background(lid: int, data: bytes | None) -> None:
    blob = crypto.encrypt_bytes(_key(), data, f"lhbg{lid}".encode()) if data else None
    db.run("UPDATE letterheads SET bg_enc=?, updated_at=? WHERE id=?", blob, db.now(), lid)


def create(owner, title: str, data: dict, shared: bool = False) -> int:
    lid = db.run("INSERT INTO letterheads(owner_id, name, shared, created_at, updated_at) VALUES (?,?,?,?,?)",
                 owner["id"], "", 1 if shared else 0, db.now(), db.now())
    save(lid, title, data)
    return lid


def new_for(owner, design: str) -> dict:
    """Vorbelegung eines neuen Briefkopfs mit den Angaben des Benutzers bzw. des Brandings."""
    d = defaults(design)
    d["name"] = owner["name"] or ""
    d["email"] = owner["email"] or ""
    s = settings.get_all()
    if design != "schlicht":
        d["color"] = s["brand_color"] if COLOR_RE.fullmatch(s["brand_color"] or "") else DEFAULT_COLOR
    return d


def readable(row, user_id: int) -> bool:
    return bool(row) and (row["owner_id"] == user_id or bool(row["shared"]))


def list_for(user) -> list:
    # v: ändert sich mit jedem Speichern (zufälliger Nonce am Anfang des Chiffrats) – für den Bild-Cache im Browser
    return db.all_("SELECT l.id, l.owner_id, l.name, l.shared, l.updated_at, (l.bg_enc IS NOT NULL) AS has_bg, "
                   "lower(hex(substr(l.data_enc, 1, 6)) || hex(coalesce(substr(l.bg_enc, 1, 3), ''))) AS v, "
                   "u.name AS owner_name FROM letterheads l LEFT JOIN users u ON u.id=l.owner_id "
                   "WHERE l.owner_id=? OR l.shared=1 ORDER BY (l.owner_id=?) DESC, l.name", user["id"], user["id"])


def builtin(s: dict | None = None) -> dict:
    """Briefkopf „Standard“, solange nichts anderes festgelegt ist: Logo und Name aus dem Branding."""
    s = s or settings.get_all()
    d = defaults("klassisch")
    d.update(name=s["org_name"] or settings.brand_display(s)[0], logo="brand",
             color=s["brand_color"] if COLOR_RE.fullmatch(s["brand_color"] or "") else DEFAULT_COLOR,
             show_footer=False)
    d.update(id=0, title="Standard (Logo aus dem Branding)", owner_id=0, shared=True, has_bg=False, updated_at=0)
    return d


def default_id_for(user) -> int:
    """Briefkopf für neue Dokumente: eigener Standard → Standard für alle → eingebauter Standard (0)."""
    for lid in (user["letterhead_id"] if "letterhead_id" in user.keys() else 0,
                int(settings.get_all().get("letter_default_id") or 0)):
        if lid and readable(db.one("SELECT owner_id, shared FROM letterheads WHERE id=?", lid), user["id"]):
            return lid
    return 0


def resolve(lid, owner_id: int) -> tuple[dict, bytes | None]:
    """Briefkopf eines Dokuments (mit Rückfall auf den Standard, falls gelöscht oder nicht mehr freigegeben)."""
    try:
        lid = int(lid or 0)
    except (TypeError, ValueError):
        lid = 0
    if lid:
        row = db.one("SELECT * FROM letterheads WHERE id=?", lid)
        if readable(row, owner_id):
            return load(row), background(row)
    owner = db.one("SELECT * FROM users WHERE id=?", owner_id)
    if owner is not None:
        dlid = default_id_for(owner)
        if dlid and dlid != lid:
            row = db.one("SELECT * FROM letterheads WHERE id=?", dlid)
            return load(row), background(row)
    return builtin(), None


def version(lh: dict, bg: bytes | None) -> str:
    h = hashlib.sha256(json.dumps(lh, sort_keys=True, default=str).encode())
    if bg:
        h.update(hashlib.sha256(bg).digest())
    return h.hexdigest()[:16]


# ------------------------------------------------------------------ abgeleitete Angaben

def _place(lh: dict) -> str:
    return re.sub(r"^\s*(D-)?\d{4,5}\s+", "", lh.get("city", "")).strip()


def sender_line(lh: dict) -> str:
    if lh.get("sender_line"):
        return lh["sender_line"]
    return " · ".join(p for p in (lh.get("name"), lh.get("street"), lh.get("city")) if p)


def footer_columns(lh: dict) -> list[list[str]]:
    if not lh.get("show_footer"):
        return []
    text = (lh.get("footer") or "").strip()
    if not text:  # automatisch aus den Absenderangaben
        cols = [[x for x in (lh.get("name"), lh.get("name2"), lh.get("street"), lh.get("city")) if x],
                [x for x in ("Telefon " + lh["phone"] if lh.get("phone") else "", lh.get("email"), lh.get("web")) if x]]
        return [c for c in cols if c]
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", text) if b.strip()]
    return [b.split("\n") for b in blocks[:4]]


def contact_line(lh: dict) -> str:
    parts = [lh.get("street"), lh.get("city"), ("Tel. " + lh["phone"]) if lh.get("phone") else "", lh.get("email"),
             lh.get("web")]
    return " · ".join(p for p in parts if p)


def sender_values(lh: dict, user) -> dict:
    today = _dt.date.today()
    return {"{Mein Name}": (user["name"] if user is not None else "") or lh.get("name", ""),
            "{Ort}": _place(lh), "{Telefon}": lh.get("phone", ""),
            "{E-Mail}": lh.get("email") or (user["email"] if user is not None else ""),
            "{Datum}": today.strftime("%d.%m.%Y"),
            "{Datum lang}": f"{today.day}. {MONTHS[today.month - 1]} {today.year}"}


def fill_text(text: str, values: dict, drop_empty_lines: bool = False) -> str:
    """Platzhalter in einfachem Text ersetzen. Mit drop_empty_lines entfallen Zeilen, deren Platzhalter
    leer geblieben sind (z. B. „Telefon: “ ohne Telefonnummer)."""
    out = []
    for line in (text or "").split("\n"):
        had = [k for k in values if k in line]
        new = line
        for k in had:
            new = new.replace(k, values[k])
        if drop_empty_lines and had and all(not values[k] for k in had):
            continue
        out.append(new)
    s = "\n".join(out)
    if drop_empty_lines:
        s = re.sub(r"^\n+", "", re.sub(r"\n{3,}", "\n\n", s))
        s = re.sub(r"^(\s*,\s*)", "", s)  # „{Ort}, {Datum}“ ohne Ort
    return s


def fill_html(html: str, values: dict) -> str:
    for k, v in values.items():
        html = html.replace(k, _html.escape(v or "", quote=True))
    return html


def info_text(lh: dict, user) -> str:
    return fill_text(lh.get("info", ""), sender_values(lh, user), drop_empty_lines=True)


# ------------------------------------------------------------------ Empfänger aus dem Adressbuch

def address_lines(c) -> str:
    """Anschrift nach DIN 5008: Firma, Anrede + Name, Straße, PLZ Ort, Land (nicht bei Deutschland)."""
    lines = []
    if c["company"]:
        lines.append(c["company"])
    person = " ".join(x for x in ({"Frau": "Frau", "Herr": "Herrn"}.get(c["salutation"], ""), c["title"], c["name"]) if x)
    if person.strip():
        lines.append(person)
    for k in ("street",):
        if c[k]:
            lines.append(c[k])
    zc = " ".join(x for x in (c["zip"], c["city"]) if x)
    if zc:
        lines.append(zc)
    if c["country"] and c["country"].strip().lower() not in ("deutschland", "germany", "de", "d"):
        lines.append(c["country"].upper())
    return "\n".join(lines)


def split_name(name: str) -> tuple[str, str]:
    parts = (name or "").strip().split()
    if not parts:
        return "", ""
    if "," in name:  # „Becker, Martina“
        last, _, first = name.partition(",")
        return first.strip(), last.strip()
    return " ".join(parts[:-1]), parts[-1]


def greeting(c) -> str:
    if c["greeting"]:
        return c["greeting"]
    first, last = split_name(c["name"])
    title = (c["title"] + " ") if c["title"] else ""
    if c["salutation"] == "Frau" and last:
        return f"Sehr geehrte Frau {title}{last},"
    if c["salutation"] == "Herr" and last:
        return f"Sehr geehrter Herr {title}{last},"
    if c["name"].strip():
        return f"Guten Tag {title}{c['name'].strip()},"
    return "Sehr geehrte Damen und Herren,"


def recipient_values(c) -> dict:
    first, last = split_name(c["name"])
    return {"{Anrede}": greeting(c), "{Name}": c["name"], "{Vorname}": first, "{Nachname}": last,
            "{Firma}": c["company"]}


# ------------------------------------------------------------------ Übernahme des bisherigen Briefpapiers (1.3.0)

def migrate_legacy() -> None:
    """Bis 1.3.0 gab es ein einziges Briefpapier in den Branding-Einstellungen. Wurde es angepasst, wird daraus
    einmalig ein für alle freigegebener Briefkopf „Briefpapier“, der als Standard gilt."""
    s = settings.get_all()
    if s.get("letter_migrated"):
        return
    bg_file = Path(s.get("letter_background") or "").name
    bg_path = cfg().branding_dir / bg_file if bg_file else None
    bg = bg_path.read_bytes() if bg_path and bg_path.is_file() else None
    if bg:
        from .documents import DocumentError, check_background
        try:
            check_background(bg)
        except DocumentError:
            bg = None  # unbrauchbares altes Briefpapier nicht übernehmen (Gestaltung bleibt erhalten)
    if (s.get("letter_footer") or "").strip() or (s.get("letter_sender_line") or "").strip() or bg:
        admin = db.one("SELECT * FROM users WHERE is_admin=1 AND active=1 ORDER BY id LIMIT 1")
        if admin is not None:
            d = builtin(s)
            d.update(sender_line=s.get("letter_sender_line") or "", footer=s.get("letter_footer") or "",
                     show_footer=True, font=s.get("letter_font") or "Arial")
            lid = create(admin, "Briefpapier", d, shared=True)
            if bg:
                set_background(lid, bg)
            settings.set_many({"letter_default_id": str(lid)})
    settings.set_many({"letter_migrated": "1"})

