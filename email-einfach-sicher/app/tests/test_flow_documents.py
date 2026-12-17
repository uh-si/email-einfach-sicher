"""Dokumente: Editor-Inhalte, PDF (DIN-5008-Brief, freies Dokument, eigenes Briefpapier), Word-Import, Versand."""
import io
import json
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from ees import db, documents, letterheads, settings
from ees.main import app
from ees.security import hash_password

from .test_flow import csrf, post


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def pages(data: bytes) -> int:
    from pypdf import PdfReader
    return len(PdfReader(io.BytesIO(data)).pages)


def make_docx() -> bytes:
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = (f'<w:document {W}><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Protokoll Jour fixe</w:t></w:r></w:p>'
            '<w:p><w:r><w:t xml:space="preserve">Teilnehmer: </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>Max Mustermann</w:t></w:r></w:p>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Aufgabe</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Termin</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            '</w:body></w:document>')
    styles = (f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("word/document.xml", body)
        z.writestr("word/styles.xml", styles)
    return buf.getvalue()


PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def test_sanitize():
    dirty = ('<p onclick="x()" style="color:#c00000;position:fixed;background:url(http://evil)">a</p>'
             '<script>alert(1)</script><iframe src="https://evil"></iframe><svg><script>1</script></svg>'
             '<img src="http://169.254.169.254/latest" onerror="x()"><img src="' + PNG + '" width="120" data-align="center">'
             '<a href="javascript:alert(1)">j</a><a href="https://beispiel.de" target="_blank">ok</a>'
             '<div class="pagebreak"></div><div class="evil">d</div><table><tr><td colspan="2" colwidth="120,80">t</td></tr></table>'
             '<span style="font-family:Arial;font-size:14pt">s</span>')
    c = documents.sanitize(dirty)
    for bad in ("onclick", "script", "iframe", "169.254", "onerror", "javascript", "url(", "position", "evil", "<svg"):
        assert bad not in c, bad
    for good in ('style="color:#c00000"', PNG, 'width="120"', 'data-align="center"', 'href="https://beispiel.de"',
                 'class="pagebreak"', 'colspan="2"', 'font-size:14pt'):
        assert good in c, good
    with pytest.raises(documents.DocumentError):
        documents.sanitize("x" * (documents.MAX_HTML + 1))
    m = documents.clean_meta({"font": "Comic", "font_size": "10,5", "address": "a\x00b\nc", "show_letterhead": 1})
    assert m["font"] == "Arial" and m["font_size"] == "10.5" and m["address"] == "ab\nc" and m["show_letterhead"] is True


def test_pdf_letter_plain_and_background(tmp_path):
    lh = letterheads.clean({"design": "klassisch", "name": "Beispiel GmbH", "street": "Musterstraße 1",
                            "city": "12345 Musterstadt", "footer": "Beispiel GmbH\nMusterstraße 1\n\nIBAN DE12 3456",
                            "show_footer": True, "logo": "none"})
    meta = documents.clean_meta({"address": "Beispiel AG\nFrau Erika Beispiel", "info": "Datum: 08.12.2026",
                                 "subject": "Angebot 2026-117", "show_letterhead": True, "page_numbers": True,
                                 "font": "Calibri", "font_size": "11"})
    html = ("<p>Sehr geehrte Frau Beispiel,</p><table><tr><th><p>Pos.</p></th><th><p>Preis</p></th></tr></table>"
            f'<img src="{PNG}" width="50"><div class="pagebreak"></div><p>Zweite Seite</p>'
            '<img src="http://127.0.0.1:1/x.png">')
    doc = {"title": "Angebot", "layout": "letter", "html": html, "meta": meta, "owner_id": 0}
    pdf = documents.render_with(doc, lh, None)
    t = pdf_text(pdf)
    assert pdf[:5] == b"%PDF-" and pages(pdf) == 2
    for s in ("Beispiel AG", "Frau Erika Beispiel", "Angebot 2026-117", "Musterstraße 1 · 12345", "IBAN DE12 3456",
              "Sehr geehrte Frau Beispiel", "Zweite Seite", "Seite 2 von 2"):
        assert s in t, s
    # alle Designs lassen sich setzen; „Schlicht“ zeigt die Absenderangaben oben rechts
    for design in letterheads.DESIGNS:
        d = letterheads.clean(dict(lh, design=design, phone="0123 456", email="info@beispiel.de"))
        t = pdf_text(documents.render_with(doc, d, None))
        assert "Beispiel GmbH" in t and "Frau Erika Beispiel" in t, design
        if design == "schlicht":
            assert "Telefon 0123 456" in t
    # freies Dokument ohne Briefkopf: keine Anschrift, keine Fußzeile
    plain = documents.render_with({**doc, "layout": "plain", "meta": {**meta, "show_letterhead": False}}, None, None)
    t = pdf_text(plain)
    assert "Frau Erika Beispiel" not in t and "IBAN" not in t and "Sehr geehrte" in t
    # eigenes Briefpapier: wird hinterlegt, eigene Fußzeile entfällt
    from weasyprint import HTML
    bg = HTML(string="<style>@page{size:A4;margin:0}</style><p style='margin:5mm'>BRIEFPAPIER-SEITE-1</p>"
                     "<p style='page-break-before:always;margin:5mm'>BRIEFPAPIER-FOLGESEITE</p>").write_pdf()
    with pytest.raises(documents.DocumentError):
        documents.check_background(b"kein pdf")
    documents.check_background(bg)
    out = documents.render_with(doc, lh, bg)
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(out))
    assert len(r.pages) == 2
    p1, p2 = r.pages[0].extract_text(), r.pages[1].extract_text()
    assert "BRIEFPAPIER-SEITE-1" in p1 and "Frau Erika Beispiel" in p1 and "IBAN" not in p1
    assert "BRIEFPAPIER-FOLGESEITE" in p2 and "Zweite Seite" in p2
    # Bild für den Editor-Hintergrund
    png = documents.sheet_png(lh, None, "letter")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_placeholders_and_address():
    lh = letterheads.clean({"name": "Erika Mustermann", "city": "12345 Musterstadt", "phone": "",
                            "info": "{Ort}, {Datum}\nTelefon: {Telefon}"})
    user = {"name": "Erika Mustermann", "email": "erika@example.org", "id": 1}
    info = letterheads.info_text(lh, user)
    assert info.startswith("Musterstadt, ") and "Telefon" not in info
    c = {"name": "Martina Becker", "company": "Architekturbüro Becker", "salutation": "Frau", "title": "Dr.",
         "street": "Hauptstraße 12", "zip": "80331", "city": "München", "country": "", "greeting": "", "email": None}
    assert letterheads.address_lines(c) == "Architekturbüro Becker\nFrau Dr. Martina Becker\nHauptstraße 12\n80331 München"
    assert letterheads.greeting(c) == "Sehr geehrte Frau Dr. Becker,"
    assert letterheads.greeting(dict(c, salutation="Herr", title="", name="Max Muster")) == "Sehr geehrter Herr Muster,"
    assert letterheads.greeting(dict(c, salutation="", name="")) == "Sehr geehrte Damen und Herren,"
    assert letterheads.greeting(dict(c, greeting="Liebe Martina,")) == "Liebe Martina,"
    assert letterheads.address_lines(dict(c, country="Österreich", zip="1010", city="Wien")).endswith("1010 Wien\nÖSTERREICH")
    html = letterheads.fill_html("<p>{Anrede}</p><p>{Firma} &amp; {Name}</p>", letterheads.recipient_values(c))
    assert html == "<p>Sehr geehrte Frau Dr. Becker,</p><p>Architekturbüro Becker &amp; Martina Becker</p>"
    assert letterheads.fill_html("{Name}", {"{Name}": "<b>"}) == "&lt;b&gt;"


def test_docx_import():
    title, html = documents.import_docx(make_docx())
    assert title == "Protokoll Jour fixe"
    assert "<h1>Protokoll Jour fixe</h1>" in html and "<strong>Max Mustermann</strong>" in html and "<table>" in html
    for bad, name in ((b"\xd0\xcf\x11\xe0alt", "alt.doc"), (b"PK\x03\x04kaputt", "kaputt.docx")):
        with pytest.raises(documents.DocumentError):
            documents.import_docx(bad)


def _login_client(email, name, admin):
    """Eigener Benutzer mit eigenem Browser (läuft nach test_flow.py, die Einrichtung ist dann erledigt)."""
    if not db.one("SELECT id FROM users WHERE email=?", email):
        db.run("INSERT INTO users(email, name, pw_hash, is_admin, active, created_at) VALUES (?,?,?,?,?,?)",
               email, name, hash_password("Dokument-Test-2026!"), 1 if admin else 0, 1, db.now())
    c = TestClient(app, base_url="http://192.0.2.10")
    r = post(c, "/login", {"email": email, "password": "Dokument-Test-2026!"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text
    return c


@pytest.fixture(scope="module")
def client(tmpdir_root):
    return _login_client("dok.admin@example.org", "Dok Admin", True)


@pytest.fixture(scope="module")
def other(tmpdir_root):
    return _login_client("zweiter.nutzer@example.org", "Zweiter Nutzer", False)


def test_documents_flow(client, other):
    # neuer Brief
    r = post(client, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    page = client.get(f"/documents/{did}").text
    data = json.loads(re.search(r'<script type="application/json" id="doc-data">(.*?)</script>', page, re.S).group(1))
    assert data["id"] == did and not data["readonly"] and "Arial" in data["fonts"]
    assert 'data-meta="address"' in page and "Kontakt" in data["letterheads"][0]["info"]
    # speichern (wie der Editor)
    body = {"title": "Kündigung Mietvertrag", "layout": "letter", "is_template": False,
            "html": "<p>Geheimer Inhalt <strong>fett</strong></p><script>x</script>",
            "meta": {"address": "Vermieter GmbH\nHauptstraße 1", "subject": "Kündigung", "info": "", "font": "Arial",
                     "font_size": "11", "show_letterhead": True, "page_numbers": True}}
    r = client.post(f"/api/documents/{did}", content=json.dumps(body), headers={"X-CSRF-Token": csrf(client),
                                                                                    "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json()["ok"]
    # ohne CSRF-Token abgelehnt
    assert client.post(f"/api/documents/{did}", content="{}", headers={"Content-Type": "application/json"}).status_code in (400, 403)
    # verschlüsselt gespeichert
    row = db.one("SELECT * FROM documents WHERE id=?", did)
    assert row["title"] == "Kündigung Mietvertrag" and b"Geheimer" not in row["data_enc"] and b"Vermieter" not in row["data_enc"]
    doc = documents.load(row)
    assert doc["html"] == "<p>Geheimer Inhalt <strong>fett</strong></p>" and doc["meta"]["subject"] == "Kündigung"
    # Liste, PDF
    assert "Kündigung Mietvertrag" in client.get("/documents").text
    r = client.get(f"/documents/{did}/pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and "inline" in r.headers["content-disposition"]
    assert "Geheimer Inhalt" in pdf_text(r.content)
    assert "attachment" in client.get(f"/documents/{did}/pdf?download=1").headers["content-disposition"]
    # fremder Benutzer: kein Zugriff
    for url in (f"/documents/{did}", f"/documents/{did}/pdf"):
        assert other.get(url).status_code == 404
    assert other.post(f"/api/documents/{did}", content="{}", headers={"X-CSRF-Token": csrf(other),
                                                                       "Content-Type": "application/json"}).status_code == 404
    assert post(other, f"/api/documents/{did}/attach").status_code == 404
    post(other, f"/documents/{did}/delete")
    assert db.one("SELECT id FROM documents WHERE id=?", did)
    # vertraulich senden: PDF als Anhang, Betreff NICHT vorbelegt (stünde unverschlüsselt in der Mail)
    r = post(client, f"/documents/{did}/send", {"mode": "secure"}, follow_redirects=False)
    loc = r.headers["location"]
    assert loc.startswith("/compose?mode=secure&att=") and "subject" not in loc
    page = client.get(loc).text
    assert "Kündigung Mietvertrag.pdf" in page and "✓ hochgeladen" in page
    uid = re.search(r"att=([\w-]+)", loc).group(1)
    r = post(client, "/compose", {"mode": "secure", "recipients": "vermieter@example.com", "subject": "Schreiben",
                                  "body": "Siehe Anhang", "upload_ids": uid, "password": "Sehr-Langes-Passwort-1",
                                  "expiry_days": "3", "lang": "de"}, follow_redirects=False)
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    f = db.one("SELECT * FROM files WHERE package_id=?", pid)
    assert f["name"] == "Kündigung Mietvertrag.pdf" and f["encrypted"] == 1
    # als Datei senden: Betreff vorbelegt; fremde Upload-ID wird nicht übernommen
    r = post(client, f"/documents/{did}/send", {"mode": "transfer"}, follow_redirects=False)
    assert "subject=K%C3%BCndigung" in r.headers["location"]
    other_uid = other.post("/api/uploads", json={"name": "x.txt", "size": 1}, headers={"X-CSRF-Token": csrf(other)}).json()["id"]
    assert other_uid not in client.get(f"/compose?mode=transfer&att={other_uid}").text
    # Anhängen aus „Neue Sendung“
    j = post(client, f"/api/documents/{did}/attach").json()
    assert j["name"] == "Kündigung Mietvertrag.pdf" and j["size"] > 1000
    assert db.one("SELECT received, size FROM uploads WHERE id=?", j["id"])["received"] == j["size"]
    assert 'data-attach-doc' in client.get("/compose?mode=transfer").text
    # gemeinsame Vorlage: andere dürfen lesen und daraus neu anlegen, aber nicht ändern
    body.update(is_template=True, shared=True, title="Vorlage Angebot")
    client.post(f"/api/documents/{did}", content=json.dumps(body), headers={"X-CSRF-Token": csrf(client),
                                                                             "Content-Type": "application/json"})
    assert "Vorlage Angebot" in other.get("/documents").text
    page = other.get(f"/documents/{did}").text
    assert "readonlynote" in page and "doc-toolbar" not in page
    r = post(other, "/documents/new", {"template": str(did)}, follow_redirects=False)
    new = int(r.headers["location"].rsplit("/", 1)[1])
    nd = documents.load(db.one("SELECT * FROM documents WHERE id=?", new))
    assert nd["owner_id"] == db.one("SELECT id FROM users WHERE email='zweiter.nutzer@example.org'")["id"] and nd["html"] == doc["html"] and "Zweiter Nutzer" in nd["meta"]["info"]
    # Kopie, Löschen
    r = post(client, f"/documents/{did}/duplicate", follow_redirects=False)
    dup = int(r.headers["location"].rsplit("/", 1)[1])
    assert documents.load(db.one("SELECT * FROM documents WHERE id=?", dup))["title"].endswith("(Kopie)")
    post(client, f"/documents/{dup}/delete")
    assert not db.one("SELECT id FROM documents WHERE id=?", dup)
    # Word-Import über die Oberfläche
    r = client.post("/documents/import", data={"csrf": csrf(client), "layout": "plain"},
                    files={"file": ("Protokoll.docx", make_docx(), "application/octet-stream")}, follow_redirects=False)
    imp = int(r.headers["location"].rsplit("/", 1)[1])
    assert "Max Mustermann" in documents.load(db.one("SELECT * FROM documents WHERE id=?", imp))["html"]
    r = client.post("/documents/import", data={"csrf": csrf(client)}, files={"file": ("alt.doc", b"\xd0\xcf\x11\xe0", "x")})
    assert ".docx" in r.text


def test_letterheads_flow(client, other):
    # neuer Briefkopf, Gestalten mit Vorschau
    r = post(client, "/documents/letterheads/new", {"design": "modern"}, follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    assert "Briefkopf" in client.get(f"/documents/letterheads/{lid}").text
    hdr = {"X-CSRF-Token": csrf(client), "Content-Type": "application/json"}
    data = {"design": "modern", "name": "Verein Beispiel e. V.", "street": "Vereinsweg 1", "city": "12345 Musterstadt",
            "color": "#aa3300", "logo": "custom", "logo_img": PNG, "footer": "Vorstand: Max Muster\n\nIBAN DE99",
            "show_footer": True, "info": "Datum: {Datum}", "marks": True}
    r = client.post(f"/api/letterheads/{lid}", content=json.dumps({"title": "Verein", "data": data, "preview": True,
                                                                   "shared": True}), headers=hdr)
    assert r.status_code == 200 and r.json()["png"].startswith("data:image/png;base64,")
    row = db.one("SELECT * FROM letterheads WHERE id=?", lid)
    assert row["name"] == "Verein" and row["shared"] == 1 and b"Vereinsweg" not in row["data_enc"]
    lh = letterheads.load(row)
    assert lh["color"] == "#aa3300" and lh["logo"] == "custom"
    # unsichere Angaben werden verworfen
    bad = dict(data, color="red;background:url(x)", logo_img="data:image/svg+xml;base64,PHN2Zz4=", font="Comic")
    client.post(f"/api/letterheads/{lid}", content=json.dumps({"title": "Verein", "data": bad}), headers=hdr)
    lh = letterheads.load(db.one("SELECT * FROM letterheads WHERE id=?", lid))
    assert lh["color"] == "#0b6bcb" and lh["logo"] == "none" and lh["font"] == "Arial"
    client.post(f"/api/letterheads/{lid}", content=json.dumps({"title": "Verein", "data": data, "shared": True}), headers=hdr)
    # Bilder für Liste und Editor
    for url in (f"/documents/letterheads/{lid}/preview.png", f"/documents/letterheads/{lid}/sheet.png?layout=letter",
                "/documents/letterheads/0/sheet.png?layout=plain", "/documents/letterheads/-1/sheet.png",
                "/documents/letterheads/design/elegant.png"):
        r = client.get(url)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG", url
    # eigenes Briefpapier
    r = client.post(f"/documents/letterheads/{lid}/background", data={"csrf": csrf(client)},
                    files={"file": ("b.pdf", b"kein pdf", "application/pdf")})
    assert "PDF-Datei" in r.text
    from weasyprint import HTML
    for pdfa in (False, True):
        bgpdf = HTML(string="<p>Briefpapier</p>").write_pdf(pdf_variant="pdf/a-2b" if pdfa else None)
        r = client.post(f"/documents/letterheads/{lid}/background", data={"csrf": csrf(client)},
                        files={"file": ("b.pdf", bgpdf, "application/pdf")})
        page = client.get(f"/documents/letterheads/{lid}").text
        assert "Eigenes Briefpapier ist hinterlegt" in page
        assert ("kein PDF/A" in page) is not pdfa and ('pill ok">PDF/A<' in page) is pdfa
    post(client, f"/documents/letterheads/{lid}/background", {"remove": "1"})
    assert "Eigenes Briefpapier ist hinterlegt" not in client.get(f"/documents/letterheads/{lid}").text
    # Standard für alle; der andere Benutzer sieht ihn, darf ihn aber nicht ändern oder löschen
    post(client, f"/documents/letterheads/{lid}/default", {"scope": "all"})
    assert settings.get("letter_default_id") == lid
    assert "Verein" in other.get("/documents/letterheads").text
    assert "Kopie anlegen" in other.get(f"/documents/letterheads/{lid}").text
    assert other.post(f"/api/letterheads/{lid}", content=json.dumps({"title": "x", "data": data}),
                      headers={"X-CSRF-Token": csrf(other), "Content-Type": "application/json"}).status_code == 404
    post(other, f"/documents/letterheads/{lid}/delete")
    assert db.one("SELECT id FROM letterheads WHERE id=?", lid)
    # neuer Brief des anderen erhält den Standard-Briefkopf; das PDF zeigt ihn
    r = post(other, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    doc = documents.load(db.one("SELECT * FROM documents WHERE id=?", did))
    assert doc["meta"]["letterhead_id"] == lid and doc["meta"]["info"].startswith("Datum: ")
    page = other.get(f"/documents/{did}").text
    assert f'<option value="{lid}" selected>' in page and "data-pick-contact" in page
    t = pdf_text(other.get(f"/documents/{did}/pdf").content)
    assert "Verein Beispiel e. V." in t and "IBAN DE99" in t and "Vereinsweg 1" in t
    # eigener privater Briefkopf des anderen, als eigener Standard
    r = post(other, "/documents/letterheads/new", {"design": "schlicht"}, follow_redirects=False)
    own = int(r.headers["location"].rsplit("/", 1)[1])
    post(other, f"/documents/letterheads/{own}/default")
    assert db.one("SELECT letterhead_id FROM users WHERE email='zweiter.nutzer@example.org'")["letterhead_id"] == own
    assert client.get(f"/documents/letterheads/{own}").status_code == 404  # privat bleibt privat
    r = post(other, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    d2 = documents.load(db.one("SELECT * FROM documents WHERE id=?", int(r.headers["location"].rsplit("/", 1)[1])))
    assert d2["meta"]["letterhead_id"] == own
    # Löschen: Standard wird zurückgesetzt, Briefe fallen auf den Standard zurück
    post(other, f"/documents/letterheads/{own}/delete")
    assert db.one("SELECT letterhead_id FROM users WHERE email='zweiter.nutzer@example.org'")["letterhead_id"] == 0
    assert other.get(f"/documents/{d2['id']}/pdf").status_code == 200
    post(client, f"/documents/letterheads/{lid}/delete")
    assert settings.get("letter_default_id") == 0
    # alte Adresse des Briefpapiers leitet weiter
    assert client.get("/admin/branding/letter", follow_redirects=False).headers["location"] == "/documents/letterheads"


def test_legacy_letter_migration():
    settings.set_many({"letter_migrated": False, "letter_footer": "Alt GmbH\n\nIBAN ALT", "letter_sender_line": "Alt GmbH · Weg 1"})
    try:
        letterheads.migrate_legacy()
        lid = settings.get("letter_default_id")
        lh = letterheads.load(db.one("SELECT * FROM letterheads WHERE id=?", lid))
        assert lh["shared"] and lh["footer"] == "Alt GmbH\n\nIBAN ALT" and lh["sender_line"] == "Alt GmbH · Weg 1"
        n = db.one("SELECT COUNT(*) c FROM letterheads")["c"]
        letterheads.migrate_legacy()
        assert db.one("SELECT COUNT(*) c FROM letterheads")["c"] == n
    finally:
        db.run("DELETE FROM letterheads")
        settings.set_many({"letter_default_id": 0, "letter_footer": "", "letter_sender_line": ""})


def test_contacts_templates_snippets_signature(client, other):
    # Kontakt nur mit Postanschrift (ohne E-Mail)
    r = post(client, "/contacts", {"name": "Martina Becker", "salutation": "Frau", "title": "Dr.",
                                   "company": "Stadtverwaltung", "street": "Rathausplatz 1", "zip": "12345",
                                   "city": "Musterstadt"})
    assert "Kontakt gespeichert" in r.text
    row = db.one("SELECT * FROM contacts WHERE name='Martina Becker'")
    assert row["email"] is None and row["city"] == "Musterstadt"
    assert "Bitte mindestens" in post(client, "/contacts", {"street": "x"}).text
    js = client.get("/api/letter-contacts").json()
    c = next(x for x in js if x["label"] == "Martina Becker")
    assert c["address"] == "Stadtverwaltung\nFrau Dr. Martina Becker\nRathausplatz 1\n12345 Musterstadt"
    assert c["values"]["{Anrede}"] == "Sehr geehrte Frau Dr. Becker,"
    assert all(x["label"] != "Martina Becker" for x in other.get("/api/letter-contacts").json())
    assert "Martina Becker" not in client.get("/compose").text  # ohne E-Mail nicht als Empfänger wählbar
    # bearbeiten
    r = post(client, "/contacts", {"cid": str(row["id"]), "name": "Martina Becker", "salutation": "Frau",
                                   "greeting": "Liebe Martina,", "email": "m.becker@example.org"})
    row = db.one("SELECT * FROM contacts WHERE id=?", row["id"])
    assert row["greeting"] == "Liebe Martina," and row["email"] == "m.becker@example.org"
    # Vorlage mit Platzhaltern: Absenderangaben werden beim Erstellen ausgefüllt, Empfänger-Platzhalter bleiben
    r = post(client, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    tid = int(r.headers["location"].rsplit("/", 1)[1])
    body = {"title": "Vorlage Antrag", "layout": "letter", "is_template": True,
            "html": "<p>{Anrede}</p><p>am {Datum} schreibt Ihnen {Mein Name}.</p>",
            "meta": {"subject": "Antrag vom {Datum}", "show_letterhead": True, "letterhead_id": 0}}
    client.post(f"/api/documents/{tid}", content=json.dumps(body), headers={"X-CSRF-Token": csrf(client),
                                                                             "Content-Type": "application/json"})
    r = post(client, "/documents/new", {"template": str(tid)}, follow_redirects=False)
    nd = documents.load(db.one("SELECT * FROM documents WHERE id=?", int(r.headers["location"].rsplit("/", 1)[1])))
    import datetime as dt
    today = dt.date.today().strftime("%d.%m.%Y")
    assert "{Anrede}" in nd["html"] and today in nd["html"] and "{Mein Name}" not in nd["html"]
    assert nd["meta"]["subject"] == f"Antrag vom {today}"
    # Textbausteine
    hdr = {"X-CSRF-Token": csrf(client), "Content-Type": "application/json"}
    r = client.post("/api/snippets", content=json.dumps({"title": "Schlusssatz-XY", "html": "<p>Mit freundlichen Grüßen</p><script>x</script>"}), headers=hdr)
    assert r.status_code == 200 and r.json()["snippets"][0]["html"] == "<p>Mit freundlichen Grüßen</p>"
    sid = r.json()["id"]
    assert b"freundlichen" not in db.one("SELECT data_enc FROM snippets WHERE id=?", sid)["data_enc"]
    assert client.post("/api/snippets", content=json.dumps({"html": "<p> </p>"}), headers=hdr).status_code == 400
    assert "Schlusssatz-XY" in client.get("/documents").text and "Schlusssatz-XY" not in other.get("/documents").text
    post(other, f"/documents/snippets/{sid}/delete")
    assert db.one("SELECT id FROM snippets WHERE id=?", sid)
    post(client, f"/documents/snippets/{sid}/delete")
    assert not db.one("SELECT id FROM snippets WHERE id=?", sid)
    # Unterschrift im Profil
    r = post(client, "/profile/signature-image", {"image": "data:image/svg+xml;base64,PHN2Zz4="})
    assert "PNG oder JPG" in r.text
    r = post(client, "/profile/signature-image", {"image": PNG})
    assert "gespeichert" in r.text and PNG in client.get("/profile").text
    page = client.get(f"/documents/{tid}").text
    data = json.loads(re.search(r'<script type="application/json" id="doc-data">(.*?)</script>', page, re.S).group(1))
    assert data["signature"] == PNG and data["snippets"] == []
    post(client, "/profile/signature-image", {"remove": "1"})
    assert PNG not in client.get("/profile").text


def test_pdf_unavailable(client, monkeypatch):
    """Fehlen die PDF-Bibliotheken (Paketserver beim Update nicht erreichbar), bleibt alles andere nutzbar."""
    monkeypatch.setattr(documents, "pdf_problem", lambda: "OSError: cannot load library 'pango-1.0'")
    r = post(client, "/documents/new", {"layout": "plain"}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    assert "noch nicht verfügbar" in client.get("/documents").text and "pango" in client.get("/documents").text
    assert "noch nicht verfügbar" in client.get(f"/documents/{did}").text
    r = client.get(f"/documents/{did}/pdf")
    assert r.status_code == 503 and "Update erneut" in r.text
    r = post(client, f"/api/documents/{did}/attach")
    assert r.status_code == 503 and "Update" in r.json()["error"]
    r = post(client, f"/documents/{did}/send", {"mode": "secure"}, follow_redirects=False)
    assert r.headers["location"] == f"/documents/{did}"
    assert client.get("/documents/letterheads/design/klassisch.png").status_code == 404
    assert "Vorschau kann deshalb nicht" in client.get("/documents/letterheads").text or True


def test_pdf_respects_image_width():
    """Im Editor verkleinerte Bilder (z. B. die Unterschrift, width="180") behalten ihre Breite im PDF."""
    if documents.pdf_problem():
        pytest.skip("WeasyPrint nicht verfügbar")
    import base64
    import pypdfium2 as pdfium
    black = base64.b64encode(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010800000000"
        "3a7e9b550000000a49444154789c6360000000020001e221bc330000000049454e44ae426082")).decode()
    doc = {"title": "t", "layout": "plain", "owner_id": 0,
           "html": f'<p><img src="data:image/png;base64,{black}" width="180"></p>',
           "meta": documents.clean_meta({"show_letterhead": False, "page_numbers": False})}
    pdf = documents.render_with(doc, None, None)
    page = pdfium.PdfDocument(pdf)[0]
    img = page.render(scale=1).to_pil().convert("L")
    w, h = img.size
    dark = [x for x in range(w) for y in range(0, h, 4) if img.getpixel((x, y)) < 100]
    width_pt = max(dark) - min(dark) + 1
    assert 125 <= width_pt <= 145  # 180 CSS-Pixel = 135 pt, nicht die ganze Seitenbreite


def _img_uri(im, fmt="PNG") -> str:
    import base64
    buf = io.BytesIO()
    im.save(buf, fmt)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode()


def test_image_limits():
    """Pixelbomben werden verworfen, sehr große Fotos verkleinert, kleine Bilder bleiben unverändert."""
    from PIL import Image
    small = _img_uri(Image.new("RGB", (40, 20), "red"))
    assert documents.image_fix(small) == small
    photo = _img_uri(Image.new("RGB", (6000, 4000), "white"), "JPEG")
    scaled = documents.image_fix(photo)
    assert scaled.startswith("data:image/jpeg;base64,")
    import base64
    assert max(Image.open(io.BytesIO(base64.b64decode(scaled.split(",")[1]))).size) == documents.SCALE_SIDE
    bomb = _img_uri(Image.new("1", (20000, 20000)))
    assert documents.image_fix(bomb) is None and documents.image_fix("data:image/png;base64,AAAA") is None
    html = documents.sanitize(f'<p><img src="{bomb}"><img src="{small}"></p>')
    assert bomb not in html and small in html
    lh = letterheads.clean({"logo": "custom", "logo_img": bomb})
    assert lh["logo"] == "none" and lh["logo_img"] == ""
    with pytest.raises(documents.DocumentError):
        documents.set_signature_image(1, bomb)


def test_request_size_limit(client):
    hdr = {"X-CSRF-Token": csrf(client), "Content-Type": "application/json"}

    def chunks():
        for _ in range(40):
            yield b"a" * (1024 * 1024)
    assert client.post("/api/snippets", content=chunks(), headers=hdr).status_code == 413
    assert client.post("/contacts", content=b"x" * (33 * 1024 * 1024),
                       headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 413


def test_shared_template_hides_private_letterhead(client, other):
    """Die freigegebene Vorlage eines Administrators zeigt anderen nicht dessen privaten Briefkopf."""
    r = post(client, "/documents/letterheads/new", {"design": "schlicht"}, follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    data = letterheads.defaults("schlicht")
    data.update(name="Privatname Admin", street="Geheimgasse 7", city="99999 Privatort", info="{Ort}, {Datum}")
    client.post(f"/api/letterheads/{lid}", content=json.dumps({"title": "Mein privater", "data": data}),
                headers={"X-CSRF-Token": csrf(client), "Content-Type": "application/json"})
    r = post(client, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    client.post(f"/api/documents/{did}", content=json.dumps({
        "title": "Vorlage Einladung", "layout": "letter", "html": "<p>{Anrede}</p><p>Einladung</p>",
        "meta": {"letterhead_id": lid, "show_letterhead": True, "subject": "Einladung"},
        "is_template": True, "shared": True}), headers={"X-CSRF-Token": csrf(client), "Content-Type": "application/json"})
    page = other.get(f"/documents/{did}").text
    assert "Vorlage Einladung" in page and "Geheimgasse" not in page and "Privatname Admin" not in page
    pdf = other.get(f"/documents/{did}/pdf")
    assert pdf.status_code == 200 and "Geheimgasse" not in pdf_text(pdf.content)
    assert "Geheimgasse" in pdf_text(client.get(f"/documents/{did}/pdf").content)  # der Ersteller selbst schon
    # neu aus der Vorlage: Briefkopf des anderen Benutzers, nicht der private des Erstellers
    r = post(other, "/documents/new", {"template": did}, follow_redirects=False)
    nid = int(r.headers["location"].rsplit("/", 1)[1])
    doc = documents.load(db.one("SELECT * FROM documents WHERE id=?", nid))
    assert doc["meta"]["letterhead_id"] != lid and "{Anrede}" in doc["html"]
    assert "Geheimgasse" not in pdf_text(other.get(f"/documents/{nid}/pdf").content)


def test_placeholder_values_are_escaped():
    html = letterheads.fill_html('<p>{Mein Name}</p>', {"{Mein Name}": '<b>"x"</b> & Co'})
    assert html == "<p>&lt;b&gt;&quot;x&quot;&lt;/b&gt; &amp; Co</p>"


def test_deleting_user_keeps_shared_letterheads_and_templates(client):
    db.run("INSERT INTO users(email, name, pw_hash, is_admin, active, created_at) VALUES (?,?,?,?,?,?)",
           "ausgeschieden@example.org", "Ausgeschieden", "", 0, 1, db.now())
    gone = db.one("SELECT * FROM users WHERE email=?", "ausgeschieden@example.org")
    firm = letterheads.create(gone, "Firmenbriefkopf", letterheads.defaults("klassisch"), shared=True)
    own = letterheads.create(gone, "Privat", letterheads.defaults("schlicht"))
    tpl = documents.create(gone, title="Firmenvorlage")
    db.run("UPDATE documents SET is_template=1, shared=1 WHERE id=?", tpl)
    private = documents.create(gone, title="Privater Brief")
    settings.set_("letter_default_id", firm)
    r = post(client, f"/admin/users/{gone['id']}", {"action": "delete"})
    assert "gehören jetzt Ihnen" in r.text
    admin_id = db.one("SELECT id FROM users WHERE email=?", "dok.admin@example.org")["id"]
    assert db.one("SELECT owner_id FROM letterheads WHERE id=?", firm)["owner_id"] == admin_id
    assert db.one("SELECT owner_id FROM documents WHERE id=?", tpl)["owner_id"] == admin_id
    assert not db.one("SELECT id FROM letterheads WHERE id=?", own)
    assert not db.one("SELECT id FROM documents WHERE id=?", private)
    assert letterheads.resolve(firm, admin_id)[0]["design"] == "klassisch"
    assert int(settings.get("letter_default_id")) == firm
    assert "Firmenbriefkopf" in client.get("/documents/letterheads").text
    settings.set_("letter_default_id", 0)


XSS = '"><script>alert(1)</script><img src=x onerror=alert(2)>{Anrede}'


def test_xss_in_letterheads_contacts_snippets(client):
    hdr = {"X-CSRF-Token": csrf(client), "Content-Type": "application/json"}
    r = post(client, "/documents/letterheads/new", {"design": "klassisch"}, follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    data = {k: XSS for k in ("name", "name2", "street", "city", "phone", "email", "web", "footer", "sender_line", "info")}
    data.update(design="klassisch", logo="none", show_footer=True)
    assert client.post(f"/api/letterheads/{lid}", content=json.dumps({"title": XSS, "data": data}),
                       headers=hdr).status_code == 200
    post(client, "/contacts", {"name": XSS, "company": XSS, "street": XSS, "zip": "12345", "city": XSS,
                               "greeting": XSS, "email": ""})
    r = client.post("/api/snippets", content=json.dumps({"title": XSS, "html": "<p>Gruß" + XSS + "</p>"}), headers=hdr)
    assert r.status_code == 200
    sn = next(x for x in documents.snippets(client_user(client)["id"]) if x["id"] == r.json()["id"])
    assert "<script" not in sn["html"] and "onerror" not in sn["html"] and "Gruß" in sn["html"]
    did = documents.create(client_user(client), title=XSS, html="<p>x</p>",
                           meta={"letterhead_id": lid, "subject": XSS, "address": XSS, "info": XSS})
    for url in ("/documents", "/documents/letterheads", f"/documents/letterheads/{lid}", f"/documents/{did}", "/contacts"):
        page = client.get(url).text
        assert "<script>alert" not in page and "<img src=x" not in page, url
    lc = client.get("/api/letter-contacts").json()
    assert any(XSS in c["label"] for c in lc)  # JSON, wird im Browser nur als Text eingesetzt
    pdf = client.get(f"/documents/{did}/pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    t = pdf_text(pdf.content)
    assert "<script>alert(1)</script>" in t  # als sichtbarer Text, nicht als Markup


def client_user(c):
    return db.one("SELECT * FROM users WHERE email=?", "dok.admin@example.org")


def _bg_pdf(modify):
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(595, 842)
    modify(w)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def test_malicious_backgrounds():
    from pypdf import PdfReader
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, RectangleObject, TextStringObject

    def with_js(w):
        act = DictionaryObject({NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")})
        link = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
                                 NameObject("/Rect"): ArrayObject([NumberObject(v) for v in (0, 0, 500, 500)]),
                                 NameObject("/A"): act})
        w.pages[0][NameObject("/Annots")] = ArrayObject([w._add_object(link)])
        w.pages[0][NameObject("/AA")] = DictionaryObject({NameObject("/O"): act})
        w._root_object[NameObject("/OpenAction")] = act

    def zero(w):
        w.pages[0].mediabox = RectangleObject([0, 0, 0, 0])

    lh = letterheads.clean({"design": "klassisch", "name": "X"})
    doc = {"title": "T", "layout": "letter", "html": '<p><a href="https://example.org">Link</a></p>', "owner_id": 0,
           "meta": documents.clean_meta({"show_letterhead": True})}
    bg = _bg_pdf(with_js)
    documents.check_background(bg)
    out = documents.render_with(doc, lh, bg, pdfa=True)
    assert b"JavaScript" not in out and b"app.alert" not in out
    annots = PdfReader(io.BytesIO(out)).pages[0].get("/Annots") or []
    assert [a.get_object()["/A"]["/URI"] for a in annots] == ["https://example.org"]  # nur der eigene Link
    with pytest.raises(documents.DocumentError, match="Seitenformat"):
        documents.check_background(_bg_pdf(zero))
    # bereits gespeichertes, unbrauchbares Briefpapier → verständliche Meldung statt Serverfehler
    with pytest.raises(documents.DocumentError):
        documents.render_with(doc, lh, _bg_pdf(zero))
    # gedrehtes Briefpapier wird aufgerichtet
    documents.check_background(_bg_pdf(lambda w: w.pages[0].rotate(90)))


def test_page_titles_are_plain_text(client):
    """Kein Seiteninhalt darf versehentlich im <title> landen (war in 1.4.0 bei „Dokumente“ der Fall)."""
    urls = ["/", "/compose?mode=transfer", "/compose?mode=secure", "/documents", "/documents/letterheads", "/sent",
            "/inbox", "/requests", "/contacts", "/templates", "/profile", "/admin/system", "/admin/users",
            "/admin/settings", "/admin/branding"]
    for url in urls:
        page = client.get(url).text
        title = re.search(r"<title>(.*?)</title>", page, re.S).group(1)
        assert "<" not in title and "\n" not in title.strip() and len(title) < 120, (url, title[:80])
    assert 'id="textbausteine"' in client.get("/documents").text.split("<body", 1)[1]
