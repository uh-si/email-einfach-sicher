"""Dokumente aus dem Editor: Speicherung, Bereinigung und PDF-Erzeugung.

Briefe werden nach DIN 5008 (Form B) gesetzt: Anschriftfeld für Fensterumschläge, Informationsblock,
Falz- und Lochmarken, Fußzeile mit Firmenangaben. Alternativ kann ein eigenes Briefpapier (PDF) hinterlegt
werden, auf das der Text gedruckt wird.

Sicherheit: Der Inhalt kommt aus dem Browser und wird vor dem Speichern und vor dem Setzen streng bereinigt
(nur Formatierungen, keine Skripte, keine externen Verweise). Beim Erzeugen des PDF werden ausschließlich
eingebettete Bilder (data:) geladen – Netzwerk- und Dateizugriffe sind gesperrt.
"""
from __future__ import annotations

import base64
import io
import json
import re
import threading
from functools import lru_cache
from pathlib import Path

import jinja2
import nh3

from . import crypto, db, letterheads, mailicon, settings
from .config import cfg

MAX_HTML = 20 * 1024 * 1024        # Inhalt inkl. eingebetteter Bilder
MAX_IMAGE = 8 * 1024 * 1024        # einzelnes Bild (Base64)
MAX_DOCX = 20 * 1024 * 1024
LAYOUTS = ("letter", "plain")
FONTS = {  # Anzeige -> CSS-Schriftliste (im Container: Liberation/Carlito/Caladea, metrisch kompatibel)
    "Arial": "Arial, 'Liberation Sans', Helvetica, sans-serif",
    "Calibri": "Calibri, Carlito, 'Liberation Sans', sans-serif",
    "Cambria": "Cambria, Caladea, 'Liberation Serif', serif",
    "Times New Roman": "'Times New Roman', 'Liberation Serif', Times, serif",
    "Courier New": "'Courier New', 'Liberation Mono', monospace",
}


class DocumentError(Exception):
    """Fehler mit Meldung für den Benutzer."""


# ------------------------------------------------------------------ Bereinigung

TAGS = {"p", "br", "strong", "b", "em", "i", "u", "s", "strike", "sub", "sup", "span", "mark", "a", "h1", "h2", "h3",
        "h4", "ul", "ol", "li", "blockquote", "hr", "table", "colgroup", "col", "thead", "tbody", "tr", "th", "td",
        "img", "div", "code", "pre"}
ATTRS = {"*": {"style"}, "a": {"href", "title"}, "img": {"src", "alt", "width", "height", "data-align"},
         "td": {"colspan", "rowspan", "colwidth"}, "th": {"colspan", "rowspan", "colwidth"}, "ol": {"start", "type"},
         "col": {"span"}, "mark": {"data-color"}, "div": {"class"}, "li": {"data-checked"}}
STYLES = {"text-align", "color", "background-color", "font-family", "font-size", "font-weight", "font-style",
          "text-decoration", "line-height", "margin-left", "padding-left", "width", "min-width", "height",
          "vertical-align", "text-indent", "float", "margin-right", "margin-bottom"}
IMG_RE = re.compile(r"data:image/(png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=\s]+")
HREF_RE = re.compile(r"(https?://|mailto:|tel:)[^\s\"'<>]*", re.I)
SIZE_RE = re.compile(r"\d{1,4}")


MAX_PIXELS = 60_000_000    # darüber: abgelehnt („Pixelbombe“ – kleine Datei, riesiges Bild)
SCALE_PIXELS = 12_000_000  # darüber: verkleinert (z. B. Handyfotos aus Word-Dateien) – spart Speicher und PDF-Größe
SCALE_SIDE = 3000

_image_checked: dict[str, str | bool | None] = {}


def _image_fix(data: bytes) -> str | bool | None:
    """True = Bild in Ordnung, None = ablehnen, str = verkleinerte Fassung als data:-URI."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:  # liest zunächst nur den Kopf
            w, h = im.size
            if not (0 < w <= 30000 and 0 < h <= 30000) or w * h > MAX_PIXELS:
                return None
            if w * h <= SCALE_PIXELS and max(w, h) <= 6000:
                return True
            im.draft("RGB", (SCALE_SIDE, SCALE_SIDE))  # JPEG: beim Laden bereits verkleinern
            im.thumbnail((SCALE_SIDE, SCALE_SIDE))
            alpha = im.mode in ("RGBA", "LA", "P") and (im.mode != "P" or "transparency" in im.info)
            out = io.BytesIO()
            if alpha:
                im.convert("RGBA").save(out, "PNG", optimize=True)
                return _data_uri("image/png", out.getvalue())
            im.convert("RGB").save(out, "JPEG", quality=88)
            return _data_uri("image/jpeg", out.getvalue())
    except Exception:
        return None


def image_fix(data_uri: str) -> str | None:
    """Eingebettetes Bild prüfen: unverändert, verkleinert oder None (unlesbar bzw. viel zu groß)."""
    import hashlib
    try:
        data = base64.b64decode(data_uri.split(",", 1)[1])
    except Exception:
        return None
    key = hashlib.sha256(data).hexdigest()
    res = _image_checked.get(key, False)
    if res is False:
        res = _image_fix(data)
        with _png_lock:
            if len(_image_checked) > 500:
                _image_checked.clear()
            _image_checked[key] = res
    return data_uri if res is True else res


def image_ok(data_uri: str) -> bool:
    return image_fix(data_uri) == data_uri


def _attr_filter(tag: str, attr: str, value: str) -> str | None:
    if tag == "img" and attr == "src":
        return image_fix(value) if len(value) <= MAX_IMAGE and IMG_RE.fullmatch(value) else None
    if tag == "a" and attr == "href":
        return value if HREF_RE.fullmatch(value) else None
    if attr in ("width", "height", "colspan", "rowspan", "start", "span"):
        return value if SIZE_RE.fullmatch(value) else None
    if attr == "colwidth":
        return value if re.fullmatch(r"\d{1,4}(,\d{1,4})*", value) else None
    if attr == "class":
        return value if value == "pagebreak" else None
    if attr == "style":  # einzelne gefährliche Angaben entfernen, den Rest (Farbe, Ausrichtung …) behalten
        keep = [d for d in value.split(";") if d.strip() and not re.search(r"url\s*\(|expression|@import|\\|/\*", d, re.I)]
        return ";".join(keep) or None
    return value


def sanitize(html: str) -> str:
    if len(html) > MAX_HTML:
        raise DocumentError("Das Dokument ist zu groß (maximal 20 MB einschließlich Bilder).")
    return nh3.clean(html, tags=TAGS, attributes=ATTRS, attribute_filter=_attr_filter,
                     url_schemes={"http", "https", "mailto", "tel", "data"}, filter_style_properties=STYLES,
                     clean_content_tags={"script", "style", "title", "template", "iframe", "object", "svg", "math"},
                     link_rel="noopener noreferrer")


def clean_text(s, limit: int = 2000) -> str:
    s = str(s or "").replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in s if c == "\n" or c == "\t" or c.isprintable())[:limit]


META_FIELDS = {"address": 600, "info": 1200, "subject": 300, "sender_line": 300, "font": 40, "font_size": 4,
               "show_letterhead": 1, "page_numbers": 1, "letterhead_id": 12}


def clean_meta(meta: dict) -> dict:
    out = {}
    for k, limit in META_FIELDS.items():
        v = meta.get(k, "")
        if k in ("show_letterhead", "page_numbers"):
            out[k] = bool(v) and v not in ("0", "false")
        elif k == "letterhead_id":
            try:
                out[k] = max(0, int(v or 0))
            except (TypeError, ValueError):
                out[k] = 0
        else:
            out[k] = clean_text(v, limit)
    if out["font"] not in FONTS:
        out["font"] = "Arial"
    try:
        v = round(min(16.0, max(8.0, float(str(out["font_size"] or 11).replace(",", ".")))) * 2) / 2
        out["font_size"] = f"{v:g}"
    except ValueError:
        out["font_size"] = "11"
    return out


# ------------------------------------------------------------------ Speicherung (verschlüsselt)

def _key() -> bytes:
    return crypto.server_subkey(cfg().secret_key, "documents")


def load(row) -> dict:
    data = {"html": "", "meta": {}}
    if row["data_enc"]:
        data = json.loads(crypto.decrypt_bytes(_key(), row["data_enc"], f"doc{row['id']}".encode()))
    meta = data.get("meta") or {}
    return {"id": row["id"], "title": row["title"], "layout": row["layout"], "is_template": bool(row["is_template"]),
            "shared": bool(row["shared"]), "owner_id": row["owner_id"], "updated_at": row["updated_at"],
            "html": data.get("html", ""), "meta": clean_meta(meta) if meta else default_meta(None, row["layout"])}


def save(doc_id: int, *, title: str, layout: str, html: str, meta: dict, is_template: bool | None = None,
         shared: bool | None = None) -> None:
    html = sanitize(html)
    meta = clean_meta(meta)
    blob = crypto.encrypt_bytes(_key(), json.dumps({"html": html, "meta": meta}).encode(), f"doc{doc_id}".encode())
    sets = ["title=?", "layout=?", "data_enc=?", "size=?", "updated_at=?"]
    args: list = [clean_text(title, 200).replace("\n", " ").strip() or "Ohne Titel",
                  layout if layout in LAYOUTS else "letter", blob, len(html), db.now()]
    if is_template is not None:
        sets.append("is_template=?")
        args.append(1 if is_template else 0)
    if shared is not None:
        sets.append("shared=?")
        args.append(1 if shared else 0)
    db.run(f"UPDATE documents SET {', '.join(sets)} WHERE id=?", *args, doc_id)


def create(owner, layout: str = "letter", title: str = "", html: str = "", meta: dict | None = None) -> int:
    layout = layout if layout in LAYOUTS else "letter"
    did = db.run("INSERT INTO documents(owner_id, title, layout, created_at, updated_at) VALUES (?,?,?,?,?)",
                 owner["id"], "", layout, db.now(), db.now())
    save(did, title=title or ("Neuer Brief" if layout == "letter" else "Neues Dokument"), layout=layout,
         html=html, meta=meta or default_meta(owner, layout))
    return did


def default_meta(owner, layout: str, letterhead_id: int | None = None) -> dict:
    """Briefangaben eines neuen Dokuments: Briefkopf (eigener Standard des Benutzers), daraus Schrift und
    Informationsblock mit ausgefüllten Platzhaltern (Name, Ort, Datum …)."""
    lid = letterheads.default_id_for(owner) if (owner is not None and letterhead_id is None) else (letterhead_id or 0)
    lh, _ = letterheads.resolve(lid, owner["id"]) if owner is not None else (letterheads.builtin(), None)
    info = letterheads.info_text(lh, owner) if owner is not None else ""
    return clean_meta({"address": "", "info": info, "subject": "", "sender_line": "", "font": lh["font"],
                       "font_size": settings.get_all()["letter_font_size"], "show_letterhead": True,
                       "page_numbers": True, "letterhead_id": lh["id"]})


def readable(doc_row, user) -> bool:
    return doc_row["owner_id"] == user["id"] or (doc_row["is_template"] and doc_row["shared"])


# ------------------------------------------------------------------ Word-Import

def import_docx(data: bytes) -> tuple[str, str]:
    """Word-Datei (.docx) → (Titel, HTML). Formatierungen werden so weit wie möglich übernommen."""
    import mammoth
    if len(data) > MAX_DOCX:
        raise DocumentError("Die Word-Datei ist größer als 20 MB.")
    if data[:4] != b"PK\x03\x04":
        raise DocumentError("Bitte eine Word-Datei im Format .docx wählen (ältere .doc-Dateien vorher in Word "
                            "„Speichern unter → Word-Dokument (.docx)“).")
    style_map = "p[style-name='Title'] => h1:fresh\np[style-name='Titel'] => h1:fresh\n" \
                "p[style-name='Subtitle'] => h2:fresh\np[style-name='Untertitel'] => h2:fresh"
    try:
        res = mammoth.convert_to_html(io.BytesIO(data), style_map=style_map)
    except Exception as e:  # beschädigte oder ungewöhnliche Datei
        raise DocumentError(f"Die Word-Datei konnte nicht gelesen werden ({type(e).__name__}).") from None
    html = sanitize(res.value)
    m = re.search(r"<h1>(.*?)</h1>", html, re.S)
    title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
    return title[:200], html


# ------------------------------------------------------------------ PDF

_env = jinja2.Environment(loader=jinja2.FileSystemLoader(Path(__file__).parent / "templates" / "pdf"),
                          autoescape=True)


def _fetcher():
    """Nur eingebettete Bilder zulassen – kein Netzwerk, keine Dateien."""
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    class DataOnly(URLFetcher):
        def fetch(self, url, headers=None):
            m = re.fullmatch(r"data:(image/[\w+.-]+);base64,(.*)", url, re.S)
            if not m:
                raise ValueError("Externe Inhalte sind im PDF nicht erlaubt")
            return URLFetcherResponse(url, body=base64.b64decode(m.group(2)), headers={"Content-Type": m.group(1)})
    return DataOnly(allowed_protocols=("data",), allow_redirects=False)


def _data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode()


@lru_cache(maxsize=4)
def _logo_cached(path: str, mtime: float) -> str | None:
    if not path:
        return None
    p = Path(path)
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
            ".webp": "image/webp"}.get(p.suffix.lower())
    return _data_uri(mime, p.read_bytes()) if mime else None


def _brand_logo(s: dict) -> dict:
    name, dom = settings.brand_display(s)
    f = s["brand_logo"]
    p = cfg().branding_dir / f if f else None
    if p and p.exists():
        img = _logo_cached(str(p), p.stat().st_mtime)
        if img and not img.startswith("data:image/svg"):  # SVG-Logos setzt das PDF nicht zuverlässig
            return {"img": img, "name": name, "dom": dom}
    return {"img": None, "icon": _data_uri("image/png", mailicon.globe_png(s["brand_color"], s["brand_accent"], 192)),
            "name": name, "dom": dom}


def _logo(lh: dict, s: dict) -> dict | None:
    if lh["logo"] == "custom" and lh["logo_img"]:
        return {"img": lh["logo_img"]}
    if lh["logo"] == "brand":
        return _brand_logo(s)
    return None


def render_html(doc: dict, lh: dict | None = None, has_bg: bool = False, *, bare: bool = False,
                s: dict | None = None) -> str:
    """HTML für das PDF. lh = Briefkopf (None: ohne Briefkopf), has_bg = eigenes Briefpapier wird hinterlegt."""
    s = s or settings.get_all()
    meta = doc["meta"]
    show = bool(meta.get("show_letterhead") and lh)
    head = show and not has_bg
    lhd = lh or letterheads.builtin(s)
    return _env.get_template("document.html").render(
        doc=doc, meta=meta, layout=doc["layout"], lh=lhd, head=head, bare=bare,
        font=FONTS.get(meta["font"], FONTS["Arial"]), head_font=FONTS.get(lhd["font"], FONTS["Arial"]),
        font_size=meta["font_size"], logo=_logo(lhd, s) if head else None,
        footer=letterheads.footer_columns(lhd) if head else [], contact=letterheads.contact_line(lhd),
        marks=doc["layout"] == "letter" and (lhd.get("marks", True) if show else True),
        sender_line=meta.get("sender_line") or (letterheads.sender_line(lhd) if show else ""),
        body="" if bare else sanitize(doc["html"]), css=_doc_css())


@lru_cache(maxsize=1)
def _doc_css() -> str:
    return (Path(__file__).parent / "static" / "css" / "doc.css").read_text(encoding="utf-8")


PDF_UNAVAILABLE = ("Die PDF-Erzeugung ist auf diesem Server noch nicht eingerichtet: Beim letzten Update konnten die "
                   "nötigen Programmteile nicht geladen werden (Paketserver nicht erreichbar). Bitte das Update "
                   "erneut ausführen, sobald der Server Internetzugang hat.")


@lru_cache(maxsize=1)
def pdf_problem() -> str | None:
    """None, wenn PDFs erzeugt werden können – sonst der technische Grund."""
    try:
        from weasyprint import HTML
        HTML(string="<p>Test</p>").write_pdf()
        return None
    except Exception as e:  # z. B. OSError: cannot load library 'pango-1.0'
        return f"{type(e).__name__}: {e}"[:300]


PDFA_VARIANT = "pdf/a-2b"  # Langzeitarchivierung (ISO 19005-2, Stufe B)
_bg_pdfa_cache: dict[str, bool] = {}


def _write_pdf(html: str, pdfa: bool = False) -> bytes:
    from weasyprint import HTML
    return HTML(string=html, url_fetcher=_fetcher(), base_url=None).write_pdf(
        pdf_variant=PDFA_VARIANT if pdfa else None, uncompressed_pdf=False,
        presentational_hints=True)  # Bildbreiten (width="…") aus dem Editor


def _background_pdfa(bg_pdf: bytes) -> bool:
    """Ist das eigene Briefpapier selbst PDF/A (Teil 1–3) mit RGB-Farbprofil? Nur dann bleibt der fertige Brief
    PDF/A-konform – sonst könnte es z. B. CMYK-Farben ohne passendes Profil enthalten."""
    from pypdf import PdfReader
    try:
        root = PdfReader(io.BytesIO(bg_pdf)).trailer["/Root"]
        meta = root.get("/Metadata")
        xmp = meta.get_object().get_data().decode("utf-8", "replace") if meta is not None else ""
        if not re.search(r"pdfaid:part\s*(=\s*[\"']|>)\s*[123]\b", xmp):
            return False
        for oi in root.get("/OutputIntents") or []:
            prof = oi.get_object().get("/DestOutputProfile")
            if prof is not None and int(prof.get_object().get("/N", 3)) != 3:
                return False
        return True
    except Exception:
        return False


def background_is_pdfa(bg_pdf: bytes | None) -> bool:
    if not bg_pdf:
        return False
    import hashlib
    key = hashlib.sha256(bg_pdf).hexdigest()
    if key not in _bg_pdfa_cache:
        ok = _background_pdfa(bg_pdf)
        with _png_lock:
            if len(_bg_pdfa_cache) > 100:
                _bg_pdfa_cache.clear()
            _bg_pdfa_cache[key] = ok
    return _bg_pdfa_cache[key]


def render_with(doc: dict, lh: dict | None, bg: bytes | None, *, bare: bool = False, pdfa: bool = False) -> bytes:
    """PDF erzeugen. pdfa=True: als PDF/A-2b (für versendete und heruntergeladene Dokumente)."""
    if pdf_problem():
        raise DocumentError(PDF_UNAVAILABLE)
    use_bg = bool(bg and lh and doc["meta"].get("show_letterhead"))
    if use_bg and pdfa and not background_is_pdfa(bg):
        pdfa = False  # PDF/A nur zusagen, wenn es auch mit dem eigenen Briefpapier eingehalten wird
    pdf = _write_pdf(render_html(doc, lh, use_bg, bare=bare), pdfa)
    if use_bg:
        try:
            pdf = _apply_background(pdf, bg)
        except DocumentError:
            raise
        except Exception:
            raise DocumentError("Das eigene Briefpapier konnte nicht verwendet werden. Bitte laden Sie es im "
                                "Briefkopf neu hoch.") from None
    return pdf


def render_pdf(doc: dict, viewer=None) -> bytes:
    """PDF eines Dokuments. Öffnet jemand die freigegebene Vorlage eines anderen, gilt ein Briefkopf nur, wenn er
    ihn selbst verwenden darf – private Briefköpfe des Vorlagen-Erstellers werden nicht offengelegt."""
    who = viewer["id"] if viewer is not None else doc["owner_id"]
    lh, bg = letterheads.resolve(doc["meta"].get("letterhead_id"), who)
    if not doc.get("is_template"):  # {Datum}, {Mein Name} … in normalen Dokumenten beim Erzeugen ausfüllen
        owner = db.one("SELECT * FROM users WHERE id=?", who)
        values = letterheads.sender_values(lh, owner)
        doc = dict(doc, html=letterheads.fill_html(doc["html"], values),
                   meta=dict(doc["meta"], subject=letterheads.fill_text(doc["meta"]["subject"], values),
                             info=letterheads.fill_text(doc["meta"]["info"], values)))
    return render_with(doc, lh if doc["meta"].get("show_letterhead") else None, bg, pdfa=True)


# ------------------------------------------------------------------ Bilder (Vorschau, Hintergrund im Editor)

_png_cache: dict[str, bytes] = {}
_png_lock = threading.Lock()


def pdf_page_png(pdf: bytes, scale: float = 2.0, page: int = 0) -> bytes:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    try:
        img = doc[min(page, len(doc) - 1)].render(scale=scale).to_pil()
    finally:
        doc.close()
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def sheet_png(lh: dict | None, bg: bytes | None, layout: str) -> bytes:
    """Briefkopf ohne Inhalt als Bild – Hintergrund des Blatts im Editor (zwischengespeichert)."""
    layout = layout if layout in LAYOUTS else "letter"
    key = f"{layout}:{letterheads.version(lh, bg) if lh else 'none'}"
    png = _png_cache.get(key)
    if png is None:
        doc = {"title": "", "layout": layout, "html": "", "owner_id": 0,
               "meta": clean_meta({"show_letterhead": bool(lh), "page_numbers": False, "font": (lh or {}).get("font")})}
        png = pdf_page_png(render_with(doc, lh, bg, bare=True), scale=2.5)
        with _png_lock:
            while len(_png_cache) >= 40:
                _png_cache.pop(next(iter(_png_cache)))
            _png_cache[key] = png
    return png


SAMPLE_BODY = ("<p>{Anrede}</p><p>mit diesem Musterbrief sehen Sie, wie Ihr Briefkopf wirkt. Der Text beginnt "
               "unter dem Betreff und läuft auf weiteren Seiten automatisch weiter.</p>"
               "<p>Mit freundlichen Grüßen</p><p></p><p>{Mein Name}</p>")


def preview_png(lh: dict, bg: bytes | None, user) -> bytes:
    """Musterbrief mit dem (noch nicht gespeicherten) Briefkopf als Bild der ersten Seite."""
    values = letterheads.sender_values(lh, user)
    values.update({"{Anrede}": "Sehr geehrte Frau Muster,"})
    doc = {"title": "Muster", "layout": "letter", "owner_id": user["id"],
           "html": letterheads.fill_html(SAMPLE_BODY, values),
           "meta": clean_meta({"address": "Frau\nErika Muster\nBeispielweg 5\n12345 Musterstadt",
                               "info": letterheads.info_text(lh, user), "subject": "Betreff des Briefes",
                               "font": lh["font"], "show_letterhead": True, "page_numbers": True})}
    return pdf_page_png(render_with(doc, lh, bg), scale=1.6)


def _clean_template(page):
    """Vom Briefpapier nur das Seitenbild übernehmen: keine Links, Formularfelder, Skripte oder Aktionen."""
    from pypdf.generic import NameObject
    for k in ("/Annots", "/AA", "/B", "/Thumb"):
        if k in page:
            del page[NameObject(k)]
    if page.rotation % 360:
        page.transfer_rotation_to_content()
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    if not (50 <= abs(w) <= 14400 and 50 <= abs(h) <= 14400):
        raise DocumentError("Das Briefpapier-PDF hat kein gültiges Seitenformat.")
    return page


def _apply_background(pdf: bytes, bg_pdf: bytes) -> bytes:
    """Text auf das eigene Briefpapier drucken: Seite 1 des Briefpapiers für die erste Seite,
    Seite 2 (falls vorhanden) für alle Folgeseiten. Das erzeugte PDF bleibt die Grundlage – Metadaten,
    Farbprofil und PDF/A-Kennung bleiben dadurch erhalten; das Briefpapier wird unter den Text gelegt."""
    from pypdf import PdfReader, PdfWriter, Transformation
    bg = PdfReader(io.BytesIO(bg_pdf))
    out = PdfWriter(clone_from=io.BytesIO(pdf))
    out.pdf_header = b"%PDF-1.7"
    for i, page in enumerate(out.pages):
        tpl_idx = 0 if i == 0 else (1 if len(bg.pages) > 1 else None)
        if tpl_idx is None:
            continue
        tpl = _clean_template(bg.pages[tpl_idx])
        sx = float(page.mediabox.width) / float(tpl.mediabox.width)
        sy = float(page.mediabox.height) / float(tpl.mediabox.height)
        page.merge_transformed_page(tpl, Transformation().translate(-float(tpl.mediabox.left), -float(tpl.mediabox.bottom))
                                    .scale(sx, sy), over=False)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


def check_background(data: bytes) -> None:
    from pypdf import PdfReader
    if data[:5] != b"%PDF-":
        raise DocumentError("Das Briefpapier muss eine PDF-Datei sein.")
    try:
        r = PdfReader(io.BytesIO(data))
        if r.is_encrypted or not r.pages:
            raise DocumentError("Das Briefpapier-PDF ist verschlüsselt oder leer.")
        from pypdf import PdfWriter
        w = PdfWriter()
        w.add_blank_page(595.28, 841.89)
        w.add_blank_page(595.28, 841.89)
        buf = io.BytesIO()
        w.write(buf)
        _apply_background(buf.getvalue(), data)  # Probelauf: Fehler schon beim Hochladen melden
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("Das Briefpapier-PDF konnte nicht gelesen werden.") from None


def pdf_filename(doc: dict) -> str:
    from .storage import safe_name
    base = re.sub(r"[^\w\-. äöüÄÖÜß]+", "", doc["title"]).strip() or "Dokument"
    return safe_name(base[:120] + ".pdf")


# ------------------------------------------------------------------ Textbausteine und Unterschrift

MAX_SNIPPET = 2 * 1024 * 1024
SIG_RE = re.compile(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+")


def snippets(user_id: int) -> list[dict]:
    out = []
    for r in db.all_("SELECT * FROM snippets WHERE owner_id=? ORDER BY title", user_id):
        try:
            html = crypto.decrypt_bytes(_key(), r["data_enc"], f"snip{r['id']}".encode()).decode()
        except Exception:
            continue
        out.append({"id": r["id"], "title": r["title"], "html": html})
    return out


def snippet_create(user_id: int, title: str, html: str) -> int:
    if len(html) > MAX_SNIPPET:
        raise DocumentError("Der Textbaustein ist zu groß (maximal 2 MB).")
    html = sanitize(html)
    if not re.sub(r"<[^>]+>", "", html).strip() and "<img" not in html:
        raise DocumentError("Der Textbaustein ist leer.")
    title = clean_text(title, 80).replace("\n", " ").strip() or \
        (re.sub(r"<[^>]+>", " ", html).split() or ["Textbaustein"])[0][:40]
    sid = db.run("INSERT INTO snippets(owner_id, title, created_at) VALUES (?,?,?)", user_id, title, db.now())
    db.run("UPDATE snippets SET data_enc=? WHERE id=?",
           crypto.encrypt_bytes(_key(), html.encode(), f"snip{sid}".encode()), sid)
    return sid


def signature_image(user) -> str:
    blob = user["sig_image_enc"] if "sig_image_enc" in user.keys() else None
    if not blob:
        return ""
    try:
        return crypto.decrypt_bytes(_key(), blob, f"sig{user['id']}".encode()).decode()
    except Exception:
        return ""


def set_signature_image(user_id: int, data_uri: str | None) -> None:
    if data_uri:
        if len(data_uri) > letterheads.MAX_SIGNATURE * 4 // 3 + 100 or not SIG_RE.fullmatch(data_uri) \
                or not image_ok(data_uri):
            raise DocumentError("Bitte ein Bild im Format PNG oder JPG (höchstens 1 MB) verwenden.")
        blob = crypto.encrypt_bytes(_key(), data_uri.encode(), f"sig{user_id}".encode())
    else:
        blob = None
    db.run("UPDATE users SET sig_image_enc=? WHERE id=?", blob, user_id)
