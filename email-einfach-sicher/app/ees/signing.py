"""Unterschreiben lassen: ein PDF wird per Link zur Unterschrift geschickt – als einfache elektronische Signatur
oder als fortgeschrittene elektronische Signatur (FES, siehe fes.py).

Ablauf: Entwurf anlegen (PDF aus Dokument, Scan oder Datei) → Unterzeichner und Position festlegen → Mail mit Link →
Unterzeichner sieht das Dokument, zeichnet seine Unterschrift und bestätigt → der Server setzt die Unterschrift
in das PDF, hängt ein Prüfprotokoll an und benachrichtigt beide Seiten."""
import hashlib
import html as _html
import io
import json
import re
import threading
import time

from . import crypto, db, documents, mailer, settings
from .i18n import fmt_date, t
from .storage import server_key

MAX_PDF = 20 * 1024 * 1024
MAX_PAGES = 60
SIGNED_DAYS = 30           # so lange kann der Unterzeichner seine Kopie noch herunterladen
DRAFT_HOURS = 48           # nicht abgeschickte Entwürfe werden danach gelöscht
SIG_RE = re.compile(r"data:image/png;base64,[A-Za-z0-9+/=]+")
MAX_SIG = 600 * 1024
CONSENT = {"de": "Ich habe das Dokument gelesen und unterschreibe es elektronisch.",
           "en": "I have read the document and sign it electronically."}
CONSENT_FES = {"de": "Ich habe das Dokument gelesen und unterschreibe es mit einer fortgeschrittenen elektronischen "
                     "Signatur. Dafür wird ein Zertifikat auf meinen Namen und meine Mailadresse ausgestellt.",
               "en": "I have read the document and sign it with an advanced electronic signature. A certificate "
                     "will be issued in my name and for my e-mail address."}
LEVELS = ("simple", "fes")
FES_MIN_CODE = 6


def consent_text(req) -> str:
    table = CONSENT_FES if req["sign_level"] == "fes" else CONSENT
    return table.get(req["lang"], table["de"])


class SignError(Exception):
    pass


def _key() -> bytes:
    return server_key()


def _aad(rid: int, what: str) -> bytes:
    return f"sreq{rid}:{what}".encode()


def stamp_time(ts: int) -> str:
    return time.strftime("%d.%m.%Y %H:%M:%S %Z", time.localtime(ts))


# ------------------------------------------------------------------ PDF prüfen

def check_pdf(data: bytes) -> int:
    """Prüft ein PDF für die Unterschrift. -> Seitenzahl"""
    from pypdf import PdfReader
    if not data or data[:5] != b"%PDF-":
        raise SignError("Bitte eine PDF-Datei wählen.")
    if len(data) > MAX_PDF:
        raise SignError("Das PDF ist zu groß (höchstens 20 MB).")
    try:
        r = PdfReader(io.BytesIO(data))
        if r.is_encrypted:
            raise SignError("Das PDF ist mit einem Kennwort geschützt. Bitte ein ungeschütztes PDF verwenden.")
        n = len(r.pages)
        if not 1 <= n <= MAX_PAGES:
            raise SignError(f"Das PDF muss 1 bis {MAX_PAGES} Seiten haben.")
        for p in r.pages:
            box = p.cropbox
            w, h = float(box.width), float(box.height)
            if not (50 <= abs(w) <= 14400 and 50 <= abs(h) <= 14400):
                raise SignError("Das PDF hat ein ungültiges Seitenformat.")
    except SignError:
        raise
    except Exception:
        raise SignError("Das PDF konnte nicht gelesen werden.") from None
    try:
        page_png(data, 0, 0.3)
    except Exception:
        raise SignError("Das PDF lässt sich nicht anzeigen.") from None
    return n


# ------------------------------------------------------------------ Anlegen und Laden

def create_draft(owner, pdf: bytes, title: str) -> int:
    pages = check_pdf(pdf)
    from .security import token
    rid = db.run("INSERT INTO sign_requests(owner_id, token, title, signer_email, status, pages, pdf_sha256, "
                 "expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?)", owner["id"], token(24),
                 clean_title(title), "", "draft", pages, hashlib.sha256(pdf).hexdigest(),
                 db.now() + DRAFT_HOURS * 3600, db.now())
    db.run("UPDATE sign_requests SET pdf_enc=? WHERE id=?", crypto.encrypt_bytes(_key(), pdf, _aad(rid, "pdf")), rid)
    return rid


def clean_title(title: str) -> str:
    return " ".join(documents.clean_text(title or "", 200).split()) or "Dokument"


def get(rid: int, owner_id: int):
    return db.one("SELECT * FROM sign_requests WHERE id=? AND owner_id=?", rid, owner_id)


def by_token(tok: str):
    if not tok or len(tok) > 100:
        return None
    return db.one("SELECT r.*, u.name AS owner_name, u.email AS owner_email FROM sign_requests r "
                  "JOIN users u ON u.id=r.owner_id WHERE r.token=?", tok)


def original_pdf(req) -> bytes:
    return crypto.decrypt_bytes(_key(), req["pdf_enc"], _aad(req["id"], "pdf"))


def signed_pdf(req) -> bytes | None:
    if not req["signed_enc"]:
        return None
    return crypto.decrypt_bytes(_key(), req["signed_enc"], _aad(req["id"], "signed"))


def parse_placement(raw) -> dict | None:
    """{page, x, y, w} als Anteile der Seite (oben links). Ungültig oder leer → None (eigenes Blatt)."""
    try:
        p = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(p, dict):
            return None
        page, x, y, w = int(p["page"]), float(p["x"]), float(p["y"]), float(p["w"])
    except (ValueError, TypeError, KeyError):
        return None
    if not (0 <= page < MAX_PAGES and 0.05 <= w <= 0.9 and 0 <= x <= 1 - w + 1e-6 and 0 <= y <= 0.97):
        return None
    return {"page": page, "x": round(x, 4), "y": round(y, 4), "w": round(w, 4)}


def send(req, owner, *, signer_name: str, signer_email: str, message: str, lang: str, expiry_days,
         password: str, placement, title: str = "", level: str = "simple") -> None:
    """Entwurf abschicken: Angaben speichern und Einladung per Mail versenden."""
    from .security import hash_password
    from .services import EMAIL_RE
    s = settings.get_all()
    email = (signer_email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise SignError("Bitte eine gültige E-Mail-Adresse für die unterzeichnende Person angeben.")
    name = " ".join((signer_name or "").split())[:200]
    if not name:
        raise SignError("Bitte den Namen der unterzeichnenden Person angeben.")
    level = level if level in LEVELS else "simple"
    password = (password or "").strip()
    if level == "fes" and len(password) < FES_MIN_CODE:
        raise SignError(f"Für die fortgeschrittene elektronische Signatur ist ein Zugangscode mit mindestens "
                        f"{FES_MIN_CODE} Zeichen Pflicht. Teilen Sie ihn der Person auf anderem Weg mit, z. B. "
                        "telefonisch.")
    if password and len(password) < 4:
        raise SignError("Der Zugangscode muss mindestens 4 Zeichen haben.")
    pl = parse_placement(placement)
    if pl and pl["page"] >= req["pages"]:
        pl = None
    try:
        days = int(str(expiry_days or "").strip() or s["default_expiry_days"])
    except ValueError:
        raise SignError("Bitte eine gültige Anzahl Tage angeben.") from None
    days = max(1, min(days, int(s["max_expiry_days"])))
    lang = lang if lang in ("de", "en") else "de"
    db.run("UPDATE sign_requests SET title=?, signer_name=?, signer_email=?, message=?, lang=?, access_pw_hash=?, "
           "placement=?, sign_level=?, status='pending', expires_at=?, created_at=? WHERE id=? AND status='draft'",
           clean_title(title or req["title"]), name, email, documents.clean_text(message or "", 4000).strip(), lang,
           hash_password(password) if password else None, json.dumps(pl) if pl else "", level,
           db.now() + days * 86400, db.now(), req["id"])
    db.run("INSERT INTO contacts(owner_id, name, email) VALUES (?,?,?) ON CONFLICT DO NOTHING", owner["id"], name, email)
    send_invite(req["id"])


def link(req) -> str:
    return f"{settings.base_url()}/s/{req['token']}"


def send_invite(rid: int) -> None:
    req = db.one("SELECT r.*, u.name AS owner_name, u.email AS owner_email FROM sign_requests r "
                 "JOIN users u ON u.id=r.owner_id WHERE r.id=?", rid)
    lang = req["lang"]
    brand = settings.brand_full()
    notes = [t(lang, "mail_valid_until", date=fmt_date(req["expires_at"], lang))]
    if req["access_pw_hash"]:
        notes.insert(0, t(lang, "sign_code_needed"))
    if req["sign_level"] == "fes":
        notes.insert(0, t(lang, "sign_fes_note"))
    mailer.send(mailer.Mail(
        sender_email=req["owner_email"], sender_name=req["owner_name"], to=req["signer_email"],
        subject=t(lang, "sign_subject", title=req["title"]), title=t(lang, "sign_invite", sender=req["owner_name"]),
        paragraphs=[t(lang, "sign_mail_intro", sender=req["owner_name"], email=req["owner_email"], title=req["title"])],
        message=req["message"], message_label=t(lang, "mail_message"), button=(t(lang, "sign_button"), link(req)),
        notes=notes, link_hint=t(lang, "mail_link_hint"), footer=t(lang, "mail_footer", brand=brand),
        reply_to=req["owner_email"], save_to_sent=True))


# ------------------------------------------------------------------ Seitenbilder

_png: dict[str, bytes] = {}
_png_lock = threading.Lock()


def page_png(pdf: bytes, page: int, scale: float = 1.4) -> bytes:
    key = f"{hashlib.sha256(pdf).hexdigest()}:{page}:{scale}"
    png = _png.get(key)
    if png is None:
        png = documents.pdf_page_png(pdf, scale=scale, page=page)
        with _png_lock:
            while len(_png) >= 120:
                _png.pop(next(iter(_png)))
            _png[key] = png
    return png


def page_sizes(pdf: bytes) -> list[tuple[float, float]]:
    """Angezeigte Seitengrößen (Breite, Höhe) in pt – für das Seitenverhältnis in der Ansicht."""
    from pypdf import PdfReader
    out = []
    for p in PdfReader(io.BytesIO(pdf)).pages:
        w, h = abs(float(p.cropbox.width)), abs(float(p.cropbox.height))
        out.append((h, w) if p.rotation % 180 else (w, h))
    return out


# ------------------------------------------------------------------ Unterschreiben

def _html_page(width_pt: float, height_pt: float, body: str, css: str = "") -> str:
    return ("<!DOCTYPE html><html lang=\"de\"><head><meta charset=\"utf-8\"><style>"
            f"@page {{ size: {width_pt:.2f}pt {height_pt:.2f}pt; margin: 0 }} html, body {{ margin: 0 }}"
            "body { font-family: 'Liberation Sans', Arial, sans-serif; color: #111 }"
            "img { image-rendering: crisp-edges }" + css + "</style></head><body>" + body + "</body></html>")


def _overlay_box(w: float, h: float, pl: dict, caption_lines: list[str]) -> tuple[float, float, float, float]:
    """Lage des Unterschriftskastens in pt: (links, oben, Breite, Schriftgröße). Der Kasten wird bei Bedarf nach oben
    bzw. links verschoben, damit Unterschrift und Beschriftung vollständig auf der Seite stehen."""
    box_w = pl["w"] * w
    fs = max(5.5, min(7.5, box_w / 28))
    per_line = max(1, int(box_w / (fs * 0.62)))  # Zeichen je Zeile (großzügig geschätzt)
    lines = sum(max(1, -(-len(t) // per_line)) for t in caption_lines)
    box_h = box_w * 0.34 + 0.6 + 1.5 + lines * fs * 1.25
    left = max(0.0, min(pl["x"] * w, w - box_w))
    top = max(0.0, min(pl["y"] * h, h - box_h - 6))
    return left, top, box_w, fs


def _overlay(w: float, h: float, pl: dict, sig: str, caption_lines: list[str]) -> bytes:
    left, top, box_w, fs = _overlay_box(w, h, pl, caption_lines)
    caption = "<br>".join(_html.escape(t) for t in caption_lines)
    body = (f'<div style="position:absolute; left:{left:.2f}pt; top:{top:.2f}pt; width:{box_w:.2f}pt">'
            f'<img src="{sig}" alt="" style="display:block; max-width:100%; max-height:{box_w * 0.34:.2f}pt">'
            f'<div style="border-top:0.6pt solid #333; font-size:{fs:.1f}pt; '
            f'line-height:1.25; padding-top:1.5pt; color:#333">{caption}</div></div>')
    return documents._write_pdf(_html_page(w, h, body), pdfa=True)


def _extra_pages(req, signed_name: str, sig: str | None, ts: int, ip: str, ua: str, placed: bool,
                 consent: str, otk=None) -> bytes:
    """Unterschriftenblatt (falls keine Position gewählt) und Prüfprotokoll als A4-Seiten."""
    e = _html.escape
    rows = [("Dokument", e(req["title"])), ("Seiten", str(req["pages"])),
            ("Prüfsumme des Originals (SHA-256)", f'<span class="mono">{e(req["pdf_sha256"])}</span>'),
            ("Angefordert von", f'{e(req["owner_name"])} &lt;{e(req["owner_email"])}&gt;'),
            ("Angefordert am", e(stamp_time(req["created_at"]))),
            ("Einladung gesendet an", e(req["signer_email"])),
            ("Zugangscode", "ja (separat mitgeteilt)" if req["access_pw_hash"] else "nein"),
            ("Geöffnet am", e(stamp_time(req["opened_at"] or ts))),
            ("Unterschrieben von", e(signed_name)), ("Unterschrieben am", e(stamp_time(ts))),
            ("IP-Adresse", e(ip or "–")), ("Browser", e((ua or "–")[:300])),
            ("Bestätigung", e(consent)),
            ("Unterschrift", "auf diesem Dokument eingefügt" if placed else "auf dem Unterschriftenblatt"),
            ("Anfrage-Nr.", f'{req["id"]}')]
    if otk is not None:
        from . import fes
        rows[0:0] = [("Signaturniveau", "<strong>Fortgeschrittene elektronische Signatur (FES)</strong>")]
        rows += [("Identifizierung", "zwei Faktoren: persönlicher Link an " + e(req["signer_email"]) +
                  " und Zugangscode, separat übermittelt (z. B. telefonisch)"),
                 ("Zertifikat ausgestellt für", f'{e(req["signer_name"])} &lt;{e(req["signer_email"])}&gt;'),
                 ("Seriennummer des Zertifikats", f'<span class="mono">{e(otk.serial)}</span>'),
                 ("Ausgestellt von", e(otk.ca_cert.subject.rfc4514_string())),
                 ("Fingerabdruck der Zertifizierungsstelle (SHA-256)",
                  f'<span class="mono">{e(fes.ca_fingerprint())}</span>'),
                 ("Signaturschlüssel", "nur für diese Unterschrift erzeugt, nach dem Signieren vernichtet")]
    table = "".join(f"<tr><th>{a}</th><td>{b}</td></tr>" for a, b in rows)
    css = ("section { padding: 22mm 20mm 18mm 22mm; break-after: page } section:last-child { break-after: auto }"
           "h1 { font-size: 15pt; margin: 0 0 4mm } p { font-size: 9.5pt; line-height: 1.45 }"
           "table { border-collapse: collapse; width: 100%; font-size: 9pt } th, td { text-align: left;"
           " vertical-align: top; padding: 2.2mm 2mm; border-bottom: 0.5pt solid #ccc } th { width: 52mm;"
           " color: #444; font-weight: bold } .mono { font-family: 'Liberation Mono', monospace; font-size: 7.6pt;"
           " word-break: break-all } .sig { margin: 14mm 0 2mm; height: 32mm } .sig img { max-height: 32mm;"
           " max-width: 90mm } .line { border-top: 0.6pt solid #333; width: 90mm; font-size: 8.5pt; padding-top:"
           " 1.5mm } .small { font-size: 8pt; color: #555 }")
    parts = []
    if not placed:
        parts.append(f'<section><h1>Unterschrift</h1><p>zum Dokument „{e(req["title"])}“ ({req["pages"]} Seiten)'
                     f'</p><div class="sig"><img src="{sig}" alt=""></div><div class="line">{e(signed_name)} · '
                     f'{e(stamp_time(ts))}</div><p class="small">Elektronisch unterschrieben über '
                     f'{e(settings.brand_full())}.</p></section>')
    if otk is not None:
        note = ('Fortgeschrittene elektronische Signatur nach Art. 26 eIDAS-Verordnung. Das Dokument einschließlich '
                'dieses Protokolls ist mit einer kryptografischen Signatur (PAdES, SHA-256) versehen, die eindeutig '
                'der unterzeichnenden Person zugeordnet ist. Jede nachträgliche Änderung macht die Signatur ungültig; '
                'das zeigt jeder PDF-Betrachter (z. B. Adobe Acrobat Reader) in der Signaturleiste an. Damit der '
                'Betrachter die Signatur als vertrauenswürdig anzeigt, kann das Zertifikat der ausstellenden '
                'Zertifizierungsstelle beim Absender angefordert werden.')
    else:
        note = ('Einfache elektronische Signatur (Art. 3 Nr. 10 eIDAS-Verordnung). Die Prüfsumme des '
                'unterschriebenen Dokuments ist beim Absender gespeichert; damit lässt sich jederzeit feststellen, '
                'ob diese Datei nachträglich verändert wurde.')
    parts.append(f'<section><h1>Prüfprotokoll der elektronischen Unterschrift</h1><table>{table}</table>'
                 f'<p class="small">{note}</p></section>')
    return documents._write_pdf(_html_page(595.28, 841.89, "".join(parts), css), pdfa=True)


def has_signatures(pdf: bytes) -> bool:
    return b"/ByteRange" in pdf


def stamp(req, signed_name: str, sig: str, ts: int, ip: str, ua: str, consent: str, otk=None) -> bytes:
    from pypdf import PdfReader, PdfWriter, Transformation
    pdf = original_pdf(req)
    # Enthält das PDF schon digitale Signaturen (z. B. die erste FES bei einer zweiten Unterschrift), wird nur
    # angehängt – so bleiben die bisherigen Signaturen für ihre Fassung des Dokuments prüfbar.
    out = PdfWriter(io.BytesIO(pdf), incremental=True) if has_signatures(pdf) else PdfWriter(clone_from=io.BytesIO(pdf))
    pl = parse_placement(req["placement"]) if req["placement"] else None
    if pl and pl["page"] < len(out.pages):
        page = out.pages[pl["page"]]
        if page.rotation % 360:
            page.transfer_rotation_to_content()
        box = page.cropbox
        w, h = abs(float(box.width)), abs(float(box.height))
        caption = [signed_name, f"elektronisch unterschrieben am {stamp_time(ts)}"]
        ov = PdfReader(io.BytesIO(_overlay(w, h, pl, sig, caption))).pages[0]
        page.merge_transformed_page(ov, Transformation().translate(min(float(box.left), float(box.right)),
                                                                   min(float(box.bottom), float(box.top))), over=True)
    else:
        pl = None
    for p in PdfReader(io.BytesIO(_extra_pages(req, signed_name, sig, ts, ip, ua, bool(pl), consent, otk))).pages:
        out.add_page(p)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


def sign(req, signed_name: str, sig: str, ip: str, ua: str) -> None:
    signed_name = " ".join((signed_name or "").split())[:200]
    if not signed_name:
        raise SignError(t(req["lang"], "sign_name_missing"))
    if not sig or len(sig) > MAX_SIG or not SIG_RE.fullmatch(sig) or not documents.image_ok(sig):
        raise SignError(t(req["lang"], "sign_missing"))
    ts = db.now()
    consent = consent_text(req)
    otk, serial, with_ts = None, "", 0
    if req["sign_level"] == "fes":
        from . import fes
        if not req["access_pw_hash"]:
            raise SignError(t(req["lang"], "sign_not_pending"))
        otk = fes.OneTimeKey(req["signer_name"] or signed_name, req["signer_email"], req["id"])
        serial = otk.serial
    pdf = stamp(req, signed_name, sig, ts, ip, ua, consent, otk)
    if otk is not None:
        try:
            pdf, with_ts = fes.sign_pdf(pdf, otk, reason=t(req["lang"], "sign_fes_reason", title=req["title"]),
                                        location=settings.brand_full())
        except Exception as e:  # noqa: BLE001
            raise SignError(t(req["lang"], "sign_fes_failed")) from e
    with db.tx() as con:
        cur = con.execute("UPDATE sign_requests SET status='signed', signed_enc=?, signed_sha256=?, signed_name=?, "
                          "signer_ip=?, signer_ua=?, signed_at=?, fes_serial=?, fes_timestamp=? "
                          "WHERE id=? AND status='pending'",
                          (crypto.encrypt_bytes(_key(), pdf, _aad(req["id"], "signed")),
                           hashlib.sha256(pdf).hexdigest(), signed_name, ip, (ua or "")[:300], ts, serial,
                           1 if with_ts else 0, req["id"]))
        if cur.rowcount != 1:
            raise SignError(t(req["lang"], "sign_not_pending"))


def decline(req, reason: str, ip: str, ua: str) -> None:
    db.run("UPDATE sign_requests SET status='declined', decline_reason=?, signer_ip=?, signer_ua=?, signed_at=? "
           "WHERE id=? AND status='pending'", documents.clean_text(reason or "", 2000).strip(), ip, (ua or "")[:300],
           db.now(), req["id"])


def signer_can_download(req) -> bool:
    return req["status"] == "signed" and (req["signed_at"] or 0) + SIGNED_DAYS * 86400 > db.now()


def is_open(req) -> bool:
    return req["status"] == "pending" and req["expires_at"] > db.now()


def cleanup() -> None:
    now = db.now()
    db.run("DELETE FROM sign_requests WHERE status='draft' AND expires_at < ?", now)
    db.run("UPDATE sign_requests SET status='expired' WHERE status='pending' AND expires_at < ?", now)


def filename(req, signed: bool) -> str:
    base = documents.pdf_filename({"title": req["title"]})
    return base[:-4] + " – unterschrieben.pdf" if signed else base
