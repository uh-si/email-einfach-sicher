"""Scannen mit dem Smartphone: aufbereitete Seitenfotos zu einem PDF/A zusammenfügen und verschlüsselt ablegen.

Zuschneiden, Entzerren und Filtern geschieht im Browser (static/js/scan.js). Der Server prüft jedes Bild,
entfernt Metadaten (z. B. GPS-Position aus Handyfotos) und erzeugt daraus das PDF."""
import html as _html
import io
import warnings

from . import crypto, db, documents
from .storage import server_key

MAX_PAGES = 50
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_TOTAL = 30 * 1024 * 1024
MAX_SIDE = 3000           # längste Seite eines Scans in Pixel (ca. 250 dpi bei A4)
A4 = 297 / 210


class ScanError(Exception):
    pass


def _key() -> bytes:
    return server_key()


def clean_title(title: str) -> str:
    t = " ".join(documents.clean_text(title or "", 200).split())
    return t or "Scan"


def prepare_image(data: bytes) -> tuple[bytes, int, int]:
    """Bild prüfen, aufrichten, verkleinern und ohne Metadaten neu speichern. -> (JPEG, Breite, Höhe)"""
    from PIL import Image, ImageOps
    if not data or len(data) > MAX_PAGE_BYTES:
        raise ScanError("Eine Seite ist zu groß (höchstens 8 MB je Seite).")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))
            if im.format not in ("JPEG", "PNG", "WEBP"):
                raise ScanError("Bitte Fotos im Format JPG, PNG oder WebP verwenden.")
            w, h = im.size
            if w < 50 or h < 50 or w > 30000 or h > 30000 or w * h > documents.MAX_PIXELS:
                raise ScanError("Ein Foto hat ein ungültiges Format oder ist zu groß.")
            im.draft("RGB", (MAX_SIDE, MAX_SIDE))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            gray = im.mode in ("L", "LA", "1", "I", "I;16")
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, "white")
                bg.paste(im, mask=im.getchannel("A"))
                im = bg
            im = im.convert("L" if gray else "RGB")
            if not gray and _looks_gray(im):  # Schwarzweiß-/Graustufen-Scan aus dem Browser: kleiner speichern
                im = im.convert("L")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85, optimize=True)  # ohne EXIF: keine Ortsangaben im PDF
            return out.getvalue(), im.width, im.height
    except ScanError:
        raise
    except Exception:
        raise ScanError("Ein Foto konnte nicht gelesen werden.") from None


def _looks_gray(im) -> bool:
    small = im.copy()
    small.thumbnail((96, 96))
    px = small.getdata()
    return all(max(r, g, b) - min(r, g, b) <= 8 for r, g, b in px)


A4_TOLERANCE = 0.15


def _page_size(w: int, h: int) -> tuple[float, float]:
    """Seitengröße in mm: nahe am A4-Verhältnis → genau A4 (hoch oder quer), sonst 210 mm breit.

    Die Toleranz ist großzügig, weil schräg fotografierte Seiten nach dem Entzerren nie exakt A4-Verhältnis haben."""
    r = h / w
    if abs(r - A4) / A4 < A4_TOLERANCE:
        return 210.0, 297.0
    if abs(1 / r - A4) / A4 < A4_TOLERANCE:
        return 297.0, 210.0
    width = 210.0 if r >= 1 else 297.0
    return width, max(30.0, min(width * r, 1500.0))


def build_pdf(images: list[bytes], title: str) -> tuple[bytes, int]:
    """Seitenfotos -> PDF/A-2b. -> (PDF, Seitenzahl)"""
    if not images:
        raise ScanError("Bitte mindestens eine Seite aufnehmen.")
    if len(images) > MAX_PAGES:
        raise ScanError(f"Höchstens {MAX_PAGES} Seiten je Scan.")
    if sum(len(x) for x in images) > MAX_TOTAL:
        raise ScanError("Der Scan ist zu groß (höchstens 30 MB).")
    if documents.pdf_problem():
        raise ScanError(documents.PDF_UNAVAILABLE)
    css, body = [], []
    for i, data in enumerate(images):
        jpg, w, h = prepare_image(data)
        pw, ph = _page_size(w, h)
        css.append(f"@page p{i} {{ size: {pw:.1f}mm {ph:.1f}mm; margin: 0 }} .p{i} {{ page: p{i}; "
                   f"width: {pw:.1f}mm; height: {ph:.1f}mm }}")
        body.append(f'<div class="pg p{i}"><img src="{documents._data_uri("image/jpeg", jpg)}" alt=""></div>')
    html = ("<!DOCTYPE html><html lang=\"de\"><head><meta charset=\"utf-8\">"
            f"<title>{_html.escape(clean_title(title))}</title><style>"
            "html, body { margin: 0; padding: 0 } .pg { overflow: hidden; break-after: page }"
            ".pg:last-child { break-after: auto } img { display: block; width: 100%; height: 100%;"
            " image-rendering: crisp-edges }" + "".join(css) + "</style></head><body>" + "".join(body) +
            "</body></html>")
    return documents._write_pdf(html, pdfa=True), len(images)


def create(owner, title: str, pdf: bytes, pages: int) -> int:
    sid = db.run("INSERT INTO scans(owner_id, title, pages, size, created_at) VALUES (?,?,?,?,?)",
                 owner["id"], clean_title(title), pages, len(pdf), db.now())
    db.run("UPDATE scans SET data_enc=? WHERE id=?", crypto.encrypt_bytes(_key(), pdf, f"scan{sid}".encode()), sid)
    return sid


def get(owner_id: int, sid: int):
    return db.one("SELECT id, owner_id, title, pages, size, created_at FROM scans WHERE id=? AND owner_id=?",
                  sid, owner_id)


def pdf_of(owner_id: int, sid: int) -> bytes | None:
    row = db.one("SELECT id, data_enc FROM scans WHERE id=? AND owner_id=?", sid, owner_id)
    if not row or not row["data_enc"]:
        return None
    return crypto.decrypt_bytes(_key(), row["data_enc"], f"scan{row['id']}".encode())


def list_for(owner_id: int):
    return db.all_("SELECT id, title, pages, size, created_at FROM scans WHERE owner_id=? ORDER BY id DESC", owner_id)


def rename(owner_id: int, sid: int, title: str) -> None:
    db.run("UPDATE scans SET title=? WHERE id=? AND owner_id=?", clean_title(title), sid, owner_id)


def delete(owner_id: int, sid: int) -> None:
    db.run("DELETE FROM scans WHERE id=? AND owner_id=?", sid, owner_id)


def filename(title: str) -> str:
    return documents.pdf_filename({"title": clean_title(title)})
