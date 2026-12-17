"""PDF/A-2b: versendete und heruntergeladene Dokumente sind archivtauglich.

Die vollständige Prüfung übernimmt der Referenzprüfer veraPDF. Dieser Test prüft die wesentlichen Pflichtregeln
von ISO 19005-2 (Stufe B) selbst, damit ein Rückschritt sofort auffällt: Dateikopf, Kennung und Metadaten (XMP),
Farbprofil (OutputIntent), eingebettete Schriften, keine Verschlüsselung, kein JavaScript, keine verbotenen
Kompressionsverfahren, druckbare Anmerkungen und übereinstimmende Dokumentinformationen.
"""
import base64
import io
import re
import xml.dom.minidom
import xml.sax.saxutils

import pytest

from ees import documents, letterheads

pypdf = pytest.importorskip("pypdf")


def pdfa_problems(pdf: bytes) -> list[str]:
    from pypdf import PdfReader
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject
    out = []
    if not re.match(rb"%PDF-1\.[0-7]\r?\n%[\x80-\xff]{4}", pdf):
        out.append("Dateikopf: %PDF-1.x und Binärkommentar fehlen")
    r = PdfReader(io.BytesIO(pdf))
    if r.is_encrypted:
        out.append("verschlüsselt")
    if not r.trailer.get("/ID"):
        out.append("Trailer ohne /ID")
    root = r.trailer["/Root"]
    meta = root.get("/Metadata")
    if meta is None:
        return out + ["keine XMP-Metadaten"]
    xmp = meta.get_object().get_data().decode("utf-8")
    try:
        xml.dom.minidom.parseString(xmp.split("?>", 1)[1].rsplit("<?xpacket", 1)[0])
    except Exception as e:  # noqa: BLE001
        out.append(f"XMP nicht wohlgeformt: {e}")
    if not re.search(r'pdfaid:part(="|>)2', xmp) or not re.search(r'pdfaid:conformance(="|>)B', xmp):
        out.append("XMP ohne pdfaid part=2 / conformance=B")
    ois = root.get("/OutputIntents")
    if not ois or not any(o.get_object().get("/S") == "/GTS_PDFA1" and
                          int(o.get_object()["/DestOutputProfile"].get_object().get("/N", 0)) == 3 for o in ois):
        out.append("kein OutputIntent GTS_PDFA1 mit RGB-Profil")
    info = r.trailer.get("/Info")
    if info is not None:
        info = info.get_object()
        if info.get("/Title") and "<dc:title>" not in xmp:
            out.append("Titel in /Info, aber nicht im XMP")
        dom = xml.dom.minidom.parseString(xmp.split("?>", 1)[1].rsplit("<?xpacket", 1)[0])
        titles = ["".join(n.data for n in li.childNodes if n.nodeType == n.TEXT_NODE)
                  for t in dom.getElementsByTagName("dc:title") for li in t.getElementsByTagName("rdf:li")]
        if info.get("/Title") and str(info["/Title"]) not in titles:
            out.append("Titel in /Info und XMP verschieden")
        prod = info.get("/Producer")
        esc = xml.sax.saxutils.escape(str(prod or ""))
        if prod and f"<pdf:Producer>{esc}</pdf:Producer>" not in xmp and f'pdf:Producer="{esc}"' not in xmp:
            out.append("Producer in /Info und XMP verschieden")
    if "/Names" in root and "/EmbeddedFiles" in root["/Names"]:
        out.append("eingebettete Dateien")
    if "/AA" in root or "/OpenAction" in root and "/JavaScript" in str(root["/OpenAction"]):
        out.append("Aktionen im Katalog")

    seen = set()

    def walk(obj, depth=0):
        if depth > 60:
            return
        if isinstance(obj, IndirectObject):
            if obj.idnum in seen:
                return
            seen.add(obj.idnum)
            obj = obj.get_object()
        if isinstance(obj, DictionaryObject):
            t = obj.get("/Type")
            s = obj.get("/S")
            if s in ("/JavaScript", "/Launch", "/ImportData", "/ResetForm", "/Movie", "/Sound") or "/JS" in obj:
                out.append(f"verbotene Aktion {s}")
            if t == "/Annot":
                if obj.get("/Subtype") not in ("/Popup", "/Link") or "/F" in obj:
                    if not (int(obj.get("/F", 0)) & 4) or int(obj.get("/F", 0)) & (1 | 2 | 32):
                        out.append("Anmerkung nicht druckbar oder versteckt")
            if t == "/Font" and obj.get("/Subtype") not in ("/Type3", "/Type0"):
                fd = obj.get("/FontDescriptor")
                fd = fd.get_object() if fd is not None else {}
                if not any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                    out.append(f"Schrift nicht eingebettet: {obj.get('/BaseFont')}")
            if isinstance(obj, StreamObject):
                f = obj.get("/Filter")
                filters = [f] if not isinstance(f, ArrayObject) else list(f)
                if "/LZWDecode" in filters:
                    out.append("LZW-Kompression")
                if obj.get("/Subtype") == "/Image" and (str(obj.get("/Interpolate")).lower() == "true" or "/Alternates" in obj or "/OPI" in obj):
                    out.append("Bild mit Interpolate/Alternates/OPI")
                if obj.get("/Subtype") == "/PS" or "/PS" in obj:
                    out.append("PostScript")
            for k, v in obj.items():
                if k not in ("/Parent", "/P"):
                    walk(v, depth + 1)
        elif isinstance(obj, ArrayObject):
            for v in obj:
                walk(v, depth + 1)
    walk(root)
    return out


def _png(color, alpha: bool = False) -> str:
    from PIL import Image
    im = Image.new("RGBA" if alpha else "RGB", (60, 30), color)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


BODY = ('<h1>Überschrift</h1><p>Text mit <strong>Fett</strong>, <em>Kursiv</em>, <a href="https://beispiel.de">Link</a> '
        'und Umlauten äöüß €.</p><table><tr><th><p>A</p></th><th><p>B</p></th></tr><tr><td><p>1</p></td>'
        '<td><p>2</p></td></tr></table><p><img src="{img}" width="120"><img src="{alpha}" width="80"></p>'
        '<p style="font-family: \'Times New Roman\'">Times</p><p style="font-family: Courier New">Courier</p>'
        '<p style="font-family: Calibri">Calibri</p><p style="font-family: Cambria">Cambria</p>')


def _doc(layout="letter", lid=0, title="Brief Ä"):
    return {"title": title, "layout": layout, "owner_id": 0, "is_template": False,
            "html": BODY.format(img=_png("red"), alpha=_png((0, 0, 255, 120), True)),
            "meta": documents.clean_meta({"address": "Frau\nErika Muster\nBeispielweg 5\n12345 Musterstadt",
                                          "info": "Musterstadt, 08.12.2026", "subject": "Betreff Ü",
                                          "show_letterhead": True, "page_numbers": True, "letterhead_id": lid})}


@pytest.fixture(autouse=True)
def _need_pdf():
    if documents.pdf_problem():
        pytest.skip("WeasyPrint nicht verfügbar")


@pytest.mark.parametrize("design", list(letterheads.DESIGNS))
def test_letters_are_pdfa(design):
    lh = letterheads.clean({"design": design, "name": "Beispiel GmbH", "street": "Musterstraße 1", "city": "12345 Musterstadt",
                            "phone": "01234 5678", "email": "info@beispiel.de", "logo": "custom", "logo_img": _png("green"),
                            "footer": "A\n\nB\n\nC", "show_footer": True})
    pdf = documents.render_with(_doc(), lh, None, pdfa=True)
    assert pdfa_problems(pdf) == []


def test_plain_document_and_brand_logo_are_pdfa():
    pdf = documents.render_with(_doc("plain"), None, None, pdfa=True)
    assert pdfa_problems(pdf) == []
    pdf = documents.render_with(_doc(), letterheads.builtin(), None, pdfa=True)
    assert pdfa_problems(pdf) == []


def test_background_pdfa_kept_only_for_pdfa_background():
    lh = letterheads.clean({"design": "klassisch", "name": "X"})
    # Briefpapier selbst PDF/A → Ergebnis PDF/A
    bg_a = documents.render_with({"title": "Briefpapier", "layout": "plain", "owner_id": 0, "html": "<p>Briefpapier</p>",
                                  "meta": documents.clean_meta({"show_letterhead": False})}, None, None, pdfa=True)
    assert documents.background_is_pdfa(bg_a)
    out = documents.render_with(_doc(), lh, bg_a, pdfa=True)
    assert pdfa_problems(out) == [] and "Briefpapier" in "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(out)).pages)
    # gewöhnliches PDF als Briefpapier → keine (falsche) PDF/A-Kennung
    bg = documents.render_with({"title": "", "layout": "plain", "owner_id": 0, "html": "<p>Briefpapier</p>",
                                "meta": documents.clean_meta({"show_letterhead": False})}, None, None)
    assert not documents.background_is_pdfa(bg)
    out = documents.render_with(_doc(), lh, bg, pdfa=True)
    meta = pypdf.PdfReader(io.BytesIO(out)).trailer["/Root"].get("/Metadata")
    assert meta is None or b"pdfaid" not in meta.get_object().get_data()
    assert pdfa_problems(out)


def test_checker_finds_problems():
    """Der Prüfer selbst: ein gewöhnliches PDF fällt durch."""
    pdf = documents.render_with(_doc(), None, None)
    probs = pdfa_problems(pdf)
    assert probs and any("XMP" in p or "Metadaten" in p for p in probs)
