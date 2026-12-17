"""Scannen und Unterschreiben lassen: kompletter Ablauf über die HTTP-Schnittstelle, Angriffe und Grenzfälle."""
import io
import json
import re

import pytest
from fastapi.testclient import TestClient

from ees import db, documents, scans, settings, signing
from ees.main import app

from .test_flow import csrf, last_mail_to, mails, post
from .test_flow_documents import _login_client, pages, pdf_text
from .test_pdfa import pdfa_problems

XSS = '"><script>alert(1)</script><img src=x onerror=alert(2)>'


@pytest.fixture(scope="module")
def owner(tmpdir_root):
    return _login_client("sign.owner@example.org", "Paula Prüfer", False)


@pytest.fixture(scope="module")
def stranger(tmpdir_root):
    return _login_client("sign.stranger@example.org", "Fremde Person", False)


@pytest.fixture(autouse=True)
def _need_pdf():
    if documents.pdf_problem():
        pytest.skip("WeasyPrint nicht verfügbar")


def jpeg(w=1240, h=1754, color=(250, 250, 250), exif_gps=False) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), color)
    ImageDraw.Draw(im).text((100, 100), "RECHNUNG 4711", fill=(0, 0, 0))
    b = io.BytesIO()
    kw = {}
    if exif_gps:
        ex = Image.Exif()
        ex[0x8825] = {1: "N", 2: (52.0, 31.0, 12.0)}  # GPS-Position
        ex[0x010F] = "Handyhersteller"
        kw["exif"] = ex
    im.save(b, "JPEG", **kw)
    return b.getvalue()


def make_scan(c, n=2, title="Rechnung Stadtwerke") -> int:
    files = [("pages", (f"s{i}.jpg", jpeg(exif_gps=True), "image/jpeg")) for i in range(n)]
    r = c.post("/api/scans", data={"title": title}, files=files, headers={"X-CSRF-Token": csrf(c)})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def user_id(email):
    return db.one("SELECT id FROM users WHERE email=?", email)["id"]


# ------------------------------------------------------------------ Scannen

def test_scan_flow(owner, stranger):
    assert "Seite fotografieren" in owner.get("/scan").text
    assert "camera=(self)" in owner.get("/scan").headers["permissions-policy"]
    sid = make_scan(owner)
    page = owner.get(f"/scans/{sid}").text
    assert "Rechnung Stadtwerke" in page and "2 Seiten" in page
    assert owner.get(f"/scans/{sid}/preview.png").content[:4] == b"\x89PNG"
    pdf = owner.get(f"/scans/{sid}/pdf").content
    assert pages(pdf) == 2 and pdfa_problems(pdf) == []
    assert b"Handyhersteller" not in pdf and b"GPS" not in pdf  # keine Metadaten aus dem Foto
    assert "attachment" in owner.get(f"/scans/{sid}/pdf?download=1").headers["content-disposition"]
    # in der Dokumentübersicht
    assert f"/scans/{sid}" in owner.get("/documents").text
    # senden: PDF wird als Anhang der neuen Sendung bereitgestellt
    r = post(owner, f"/scans/{sid}/send", {"mode": "transfer"}, follow_redirects=False)
    assert r.headers["location"].startswith("/compose?mode=transfer&att=")
    assert "Rechnung Stadtwerke.pdf" in owner.get(r.headers["location"]).text
    # umbenennen (mit Schadcode im Namen)
    post(owner, f"/scans/{sid}/rename", {"title": XSS})
    page = owner.get(f"/scans/{sid}").text
    assert "<script>alert" not in page and "&lt;script&gt;" in page
    # fremder Benutzer sieht nichts
    for url in (f"/scans/{sid}", f"/scans/{sid}/pdf", f"/scans/{sid}/preview.png"):
        assert stranger.get(url).status_code == 404
    assert post(stranger, f"/scans/{sid}/delete").status_code == 404
    assert post(stranger, f"/scans/{sid}/sign").status_code == 404
    assert scans.get(user_id("sign.owner@example.org"), sid)
    # löschen
    post(owner, f"/scans/{sid}/delete")
    assert owner.get(f"/scans/{sid}").status_code == 404


def test_scan_limits(owner):
    hdr = {"X-CSRF-Token": csrf(owner)}
    bad = owner.post("/api/scans", data={"title": "x"}, files=[("pages", ("a.jpg", b"kein bild", "image/jpeg"))], headers=hdr)
    assert bad.status_code == 400 and "Foto" in bad.json()["error"]
    assert owner.post("/api/scans", data={"title": "x"}, headers=hdr).status_code == 400  # keine Seite
    many = [("pages", (f"{i}.jpg", jpeg(60, 60), "image/jpeg")) for i in range(scans.MAX_PAGES + 1)]
    r = owner.post("/api/scans", data={"title": "x"}, files=many, headers=hdr)
    assert r.status_code == 400 and "Seiten" in r.json()["error"]
    # Pixelbombe: kleine Datei, riesiges Bild
    from PIL import Image
    b = io.BytesIO()
    Image.new("1", (20000, 20000)).save(b, "PNG")
    r = owner.post("/api/scans", data={"title": "x"}, files=[("pages", ("bomb.png", b.getvalue(), "image/png"))], headers=hdr)
    assert r.status_code == 400
    # ohne CSRF-Schutz kein Scan
    assert owner.post("/api/scans", data={"title": "x"}, files=[("pages", ("a.jpg", jpeg(), "image/jpeg"))]).status_code == 400
    assert scans.list_for(1) == [] or all(x["title"] != "x" for x in scans.list_for(1))


def test_scan_page_sizes():
    from pypdf import PdfReader
    pdf, n = scans.build_pdf([jpeg(1240, 1754), jpeg(1754, 1240), jpeg(800, 2400), jpeg(1240, 1520), jpeg(1000, 1000)],
                             "Größen")
    mm = [(round(float(p.mediabox.width) / 72 * 25.4), round(float(p.mediabox.height) / 72 * 25.4))
          for p in PdfReader(io.BytesIO(pdf)).pages]
    assert mm == [(210, 297), (297, 210), (210, 630), (210, 297), (210, 210)] and n == 5


# ------------------------------------------------------------------ Unterschreiben lassen

def _new_doc(c, title="Mietvertrag Garage"):
    r = post(c, "/documents/new", {"layout": "letter"}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    c.post(f"/api/documents/{did}", content=json.dumps({"title": title, "layout": "letter", "html": "<p>Vertragstext</p>",
                                                         "meta": {"address": "Herrn\nMax Beispiel", "show_letterhead": True}}),
           headers={"X-CSRF-Token": csrf(c), "Content-Type": "application/json"})
    return did


def _draft_from_doc(c, did) -> int:
    r = post(c, f"/documents/{did}/sign", follow_redirects=False)
    assert r.status_code in (302, 303), r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def _send(c, rid, **kw):
    data = {"signer_name": "Max Beispiel", "signer_email": "max.beispiel@example.net", "message": "Bitte bis Freitag.",
            "expiry_days": "7", "lang": "de", "placement": "", "title": "Mietvertrag Garage"}
    data.update(kw)
    return post(c, f"/sign/{rid}/send", data)


def _token(rid):
    return db.one("SELECT token FROM sign_requests WHERE id=?", rid)["token"]


def _sig_png() -> str:
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    ImageDraw.Draw(im).line([(10, 80), (90, 20), (160, 70), (290, 30)], fill=(20, 30, 110, 255), width=5)
    b = io.BytesIO()
    im.save(b, "PNG")
    import base64
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_sign_flow_with_placement(owner, stranger):
    did = _new_doc(owner)
    rid = _draft_from_doc(owner, did)
    page = owner.get(f"/sign/{rid}").text
    assert "Wer soll unterschreiben" in page and f"/sign/{rid}/page/0.png" in page
    assert owner.get(f"/sign/{rid}/page/0.png").content[:4] == b"\x89PNG"
    assert owner.get(f"/sign/{rid}/page/5.png").status_code == 404
    # Entwurf ist für Fremde unsichtbar und taucht nicht in der Liste auf
    assert stranger.get(f"/sign/{rid}").status_code == 404
    assert f"/sign/{rid}\"" not in owner.get("/sign").text
    n_mails = len(mails())
    r = _send(owner, rid, placement=json.dumps({"page": 0, "x": 0.55, "y": 0.75, "w": 0.32}))
    assert "wurde an max.beispiel@example.net gesendet" in r.text
    assert len(mails()) == n_mails + 1
    m, html = last_mail_to("max.beispiel@example.net")
    tok = _token(rid)
    assert f"/s/{tok}" in html and "Mietvertrag Garage" in m["Subject"] and "Bitte bis Freitag." in html
    # Unterzeichner (ohne Konto)
    signer = TestClient(app, base_url="http://192.0.2.10")
    page = signer.get(f"/s/{tok}").text
    assert "Paula Prüfer bittet Sie um Ihre Unterschrift" in page and "Mietvertrag Garage" in page
    assert signer.get(f"/s/{tok}/page/0.png").content[:4] == b"\x89PNG"
    assert signer.get(f"/s/{tok}/document.pdf").content[:5] == b"%PDF-"
    assert db.one("SELECT opened_at FROM sign_requests WHERE id=?", rid)["opened_at"]
    assert "geöffnet" in owner.get("/sign").text
    # fehlende Angaben werden abgelehnt
    for data, err in (({"name": "Max Beispiel", "signature": _sig_png()}, "consent"),
                      ({"name": " ", "signature": _sig_png(), "consent": "1"}, "name"),
                      ({"name": "Max Beispiel", "signature": "", "consent": "1"}, "sig"),
                      ({"name": "Max Beispiel", "signature": "data:image/png;base64,AAAA", "consent": "1"}, None)):
        r = post(signer, f"/s/{tok}/sign", data, follow_redirects=False)
        if err:
            assert f"error={err}" in r.headers["location"]
        else:
            assert r.status_code == 400
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "pending"
    # unterschreiben
    r = post(signer, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
    assert "Vielen Dank" in r.text and "Unterschriebenes Dokument herunterladen" in r.text
    req = db.one("SELECT * FROM sign_requests WHERE id=?", rid)
    assert req["status"] == "signed" and req["signed_name"] == "Max Beispiel" and req["signer_ip"]
    # Kopie für den Unterzeichner, Benachrichtigung für den Absender
    _, html = last_mail_to("max.beispiel@example.net")
    assert "elektronisch unterschrieben" in html
    _, html = last_mail_to("sign.owner@example.org")
    assert "hat unterschrieben" in html
    signed = signer.get(f"/s/{tok}/document.pdf").content
    import hashlib
    assert hashlib.sha256(signed).hexdigest() == req["signed_sha256"]
    original = signing.original_pdf(req)
    assert pages(signed) == pages(original) + 1  # Prüfprotokoll
    t = pdf_text(signed)
    for s in ("Vertragstext", "Max Beispiel", "elektronisch unterschrieben am", "Prüfprotokoll", req["pdf_sha256"][:20],
              "max.beispiel@example.net", "Ich habe das Dokument gelesen"):
        assert s in t, s
    assert pdfa_problems(signed) == []  # das Original (aus dem Editor) war PDF/A – bleibt es
    # zweites Unterschreiben nicht möglich
    r = post(signer, f"/s/{tok}/sign", {"name": "Jemand", "signature": _sig_png(), "consent": "1"}, follow_redirects=False)
    assert db.one("SELECT signed_name FROM sign_requests WHERE id=?", rid)["signed_name"] == "Max Beispiel"
    # Absender: Ansicht und Download
    page = owner.get(f"/sign/{rid}").text
    assert "unterschrieben" in page and req["signed_sha256"] in page
    assert owner.get(f"/sign/{rid}/signed.pdf").content == signed
    assert stranger.get(f"/sign/{rid}/signed.pdf").status_code == 404
    # weitere Unterschrift auf dem unterschriebenen Dokument
    r = post(owner, f"/sign/{rid}/again", follow_redirects=False)
    rid2 = int(r.headers["location"].rsplit("/", 1)[1])
    assert signing.original_pdf(signing.get(rid2, req["owner_id"])) == signed


def test_sign_sheet_code_lock_decline_cancel(owner):
    did = _new_doc(owner, "Vollmacht")
    rid = _draft_from_doc(owner, did)
    _send(owner, rid, password="7319", title=XSS)
    tok = _token(rid)
    signer = TestClient(app, base_url="http://192.0.2.10")
    page = signer.get(f"/s/{tok}").text
    assert "Zugangscode" in page and "<script>alert" not in page
    assert signer.get(f"/s/{tok}/page/0.png").status_code == 404 and signer.get(f"/s/{tok}/document.pdf").status_code == 404
    assert post(signer, f"/s/{tok}/sign", {"name": "x", "signature": _sig_png(), "consent": "1"},
                follow_redirects=False).status_code in (302, 303)
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "pending"
    # falscher Code bis zur Sperre
    settings.set_("max_failed_attempts", 3)
    for i in range(3):
        r = post(signer, f"/s/{tok}/code", {"code": "0000"})
    assert "gesperrt" in r.text
    assert "gesperrt" in post(signer, f"/s/{tok}/code", {"code": "7319"}).text  # auch der richtige Code hilft nicht mehr
    post(owner, f"/sign/{rid}/unlock")
    r = post(signer, f"/s/{tok}/code", {"code": "7319"})
    assert "Verbindlich unterschreiben" in r.text and "<script>alert" not in r.text
    # Unterschriftenblatt am Ende (keine Position)
    r = post(signer, f"/s/{tok}/sign", {"name": "Erika Muster", "signature": _sig_png(), "consent": "1"})
    signed = signing.signed_pdf(db.one("SELECT * FROM sign_requests WHERE id=?", rid))
    t = pdf_text(signed)
    assert "Unterschrift" in t and "Erika Muster" in t and "Zugangscode ja" in t.replace("\n", " ").replace(":", "")
    assert pages(signed) == pages(signing.original_pdf(db.one("SELECT * FROM sign_requests WHERE id=?", rid))) + 2
    # anderer Browser ohne Code sieht nach dem Unterschreiben weiterhin nur die Code-Abfrage
    other = TestClient(app, base_url="http://192.0.2.10")
    assert "Zugangscode" in other.get(f"/s/{tok}").text and other.get(f"/s/{tok}/document.pdf").status_code == 404
    # … kann aber mit dem Code die unterschriebene Kopie laden (z. B. nach abgelaufener Sitzung)
    r = post(other, f"/s/{tok}/code", {"code": "7319"})
    assert r.status_code == 200 and "/document.pdf" in r.text and "herunterladen" in r.text
    d = other.get(f"/s/{tok}/document.pdf")
    assert d.status_code == 200 and d.content == signed
    # nach 30 Tagen ist die Kopie nicht mehr abrufbar, auch nicht mit Code
    db.run("UPDATE sign_requests SET signed_at=? WHERE id=?", db.now() - 31 * 86400, rid)
    late = TestClient(app, base_url="http://192.0.2.10")
    assert late.get(f"/s/{tok}").status_code == 404
    post(late, f"/s/{tok}/code", {"code": "7319"})
    assert late.get(f"/s/{tok}/document.pdf").status_code == 404
    settings.set_("max_failed_attempts", 5)
    # Ablehnen
    rid = _draft_from_doc(owner, did)
    _send(owner, rid)
    tok = _token(rid)
    r = post(signer, f"/s/{tok}/decline", {"reason": "Betrag stimmt nicht"})
    assert "abgelehnt" in r.text
    assert db.one("SELECT status, decline_reason FROM sign_requests WHERE id=?", rid)["decline_reason"] == "Betrag stimmt nicht"
    _, html = last_mail_to("sign.owner@example.org")
    assert "Betrag stimmt nicht" in html
    assert signer.get(f"/s/{tok}/page/0.png").status_code == 404
    # Zurückziehen
    rid = _draft_from_doc(owner, did)
    _send(owner, rid)
    tok = _token(rid)
    post(owner, f"/sign/{rid}/cancel")
    assert signer.get(f"/s/{tok}").status_code == 404
    assert post(signer, f"/s/{tok}/sign", {"name": "x", "signature": _sig_png(), "consent": "1"},
                follow_redirects=False).status_code in (302, 303)
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "cancelled"
    # Ablauf
    rid = _draft_from_doc(owner, did)
    _send(owner, rid)
    tok = _token(rid)
    db.run("UPDATE sign_requests SET expires_at=? WHERE id=?", db.now() - 1, rid)
    assert signer.get(f"/s/{tok}").status_code == 404
    signing.cleanup()
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "expired"
    # alte Entwürfe werden aufgeräumt
    rid = _draft_from_doc(owner, did)
    db.run("UPDATE sign_requests SET expires_at=? WHERE id=?", db.now() - 1, rid)
    signing.cleanup()
    assert not db.one("SELECT id FROM sign_requests WHERE id=?", rid)
    # unbekannte Links
    assert signer.get("/s/gibtesnicht").status_code == 404 and signer.get("/s/" + "x" * 500).status_code == 404


def test_sign_sources_and_bad_pdfs(owner):
    from weasyprint import HTML
    pdf = HTML(string="<p>Formular</p>").write_pdf()
    r = owner.post("/sign/new", data={"csrf": csrf(owner), "source": "file"},
                   files={"file": ("Formular.pdf", pdf, "application/pdf")}, follow_redirects=False)
    rid = int(r.headers["location"].rsplit("/", 1)[1])
    assert db.one("SELECT title FROM sign_requests WHERE id=?", rid)["title"] == "Formular"
    # ungeeignete Dateien
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject
    w = PdfWriter()
    w.add_blank_page(595, 842)
    w.encrypt("geheim")
    enc = io.BytesIO()
    w.write(enc)
    w = PdfWriter()
    w.add_blank_page(595, 842)
    w.pages[0].mediabox = RectangleObject([0, 0, 0, 0])
    zero = io.BytesIO()
    w.write(zero)
    for data, msg in ((b"kein pdf", "PDF-Datei"), (enc.getvalue(), "Kennwort"), (zero.getvalue(), "Seitenformat"),
                      (pdf[:300], "nicht gelesen")):
        r = owner.post("/sign/new", data={"csrf": csrf(owner), "source": "file"},
                       files={"file": ("x.pdf", data, "application/pdf")})
        assert msg in r.text, msg
    # fremdes Dokument oder fremder Scan als Quelle
    r = post(owner, "/sign/new", {"source": "doc", "doc_id": "999999"})
    assert "Dokument auswählen" in r.text
    r = post(owner, "/sign/new", {"source": "scan", "scan_id": "999999"})
    assert "Scan auswählen" in r.text
    # Scan als Quelle
    sid = make_scan(owner, 1, "Antrag")
    r = post(owner, f"/scans/{sid}/sign", follow_redirects=False)
    rid = int(r.headers["location"].rsplit("/", 1)[1])
    assert db.one("SELECT title, pages FROM sign_requests WHERE id=?", rid)["pages"] == 1
    # ungültige Eingaben beim Absenden
    for kw, msg in (({"signer_email": "kein-mail"}, "gültige E-Mail"), ({"signer_name": ""}, "Namen"),
                    ({"password": "12"}, "Zugangscode")):
        assert msg in _send(owner, rid, **kw).text, msg
    # ungültige Position → Unterschriftenblatt
    _send(owner, rid, placement='{"page": 99, "x": 5, "y": -1, "w": 3}')
    assert db.one("SELECT placement FROM sign_requests WHERE id=?", rid)["placement"] == ""
    # nochmaliges Absenden ändert nichts mehr
    _send(owner, rid, signer_email="ander@example.net")
    assert db.one("SELECT signer_email FROM sign_requests WHERE id=?", rid)["signer_email"] == "max.beispiel@example.net"


def test_parse_placement():
    assert signing.parse_placement('{"page": 1, "x": 0.5, "y": 0.8, "w": 0.3}') == {"page": 1, "x": 0.5, "y": 0.8, "w": 0.3}
    for bad in ("", "x", "[]", '{"page": -1, "x": 0, "y": 0, "w": 0.3}', '{"page": 0, "x": 0.9, "y": 0, "w": 0.3}',
                '{"page": 0, "x": 0, "y": 0, "w": 0.01}', '{"page": "a", "x": 0, "y": 0, "w": 0.3}', None):
        assert signing.parse_placement(bad) is None, bad


def test_user_deletion_removes_scans_and_requests(owner):
    uid = db.run("INSERT INTO users(email, name, pw_hash, is_admin, active, created_at) VALUES (?,?,?,?,?,?)",
                 "weg@example.org", "Weg", "", 0, 1, db.now())
    u = db.one("SELECT * FROM users WHERE id=?", uid)
    pdf, n = scans.build_pdf([jpeg(300, 400)], "x")
    scans.create(u, "x", pdf, n)
    signing.create_draft(u, pdf, "x")
    db.run("DELETE FROM users WHERE id=?", uid)
    assert not db.one("SELECT id FROM scans WHERE owner_id=?", uid)
    assert not db.one("SELECT id FROM sign_requests WHERE owner_id=?", uid)


def test_pages_have_no_script_injection(owner):
    for url in ("/scan", "/sign", "/documents"):
        page = owner.get(url).text
        assert "<script>alert" not in page, url
        assert re.search(r"<title>[^<]*</title>", page), url


def test_sign_send_invalid_days(owner):
    """Ungültige Tagesangabe: verständliche Meldung statt Fehlerseite, Entwurf bleibt erhalten; leer = Standard."""
    did = _new_doc(owner, "Tage-Test")
    rid = _draft_from_doc(owner, did)
    r = _send(owner, rid, expiry_days="abc")
    assert r.status_code == 200 and "gültige Anzahl Tage" in r.text
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "draft"
    r = _send(owner, rid, expiry_days="")
    row = db.one("SELECT status, expires_at, created_at FROM sign_requests WHERE id=?", rid)
    assert row["status"] == "pending"
    assert abs((row["expires_at"] - row["created_at"]) - int(settings.get("default_expiry_days")) * 86400) < 5


@pytest.mark.parametrize("w", [0.15, 0.3, 0.45])
def test_signature_at_bottom_edge_stays_on_page(w):
    """Auch ganz unten bzw. rechts platziert stehen Unterschrift und Beschriftung vollständig auf der Seite."""
    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (600, 200), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle([0, 0, 599, 199], fill=(0, 0, 0, 255))  # vollflächig: jeder Pixel zählt
    b = io.BytesIO(); im.save(b, "PNG")
    import base64
    sig = "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
    pw, ph = 595.28, 841.89
    lines = ["Prof. Dr. Maximiliane Beispiel-Mustermann-Langname", "elektronisch unterschrieben am 09.12.2026, 10:15 Uhr"]
    pl = {"page": 0, "x": 1.0, "y": 0.97, "w": w}
    left, top, box_w, fs = signing._overlay_box(pw, ph, pl, lines)
    assert left + box_w <= pw + 0.01
    pdf = signing._overlay(pw, ph, pl, sig, lines)
    assert pages(pdf) == 1
    bmp = pdfium.PdfDocument(pdf)[0].render(scale=1).to_pil().convert("L")
    W, H = bmp.size
    px = bmp.load()
    dark_rows = [y for y in range(H) if any(px[x, y] < 128 for x in range(0, W, 2))]
    assert dark_rows, "Unterschrift fehlt"
    assert max(dark_rows) < H - 3, f"Unterschrift reicht bis an den unteren Rand ({max(dark_rows)} von {H})"
    # Beschriftung vollständig gerendert (zwei bzw. mehr Zeilen Text unter der Unterschrift)
    t = pdf_text(pdf).replace("\n", " ")
    assert "Langname" in t and "10:15" in t


def test_deleting_user_removes_scans_and_sign_requests(tmpdir_root):
    """Löscht der Administrator einen Benutzer, verschwinden auch dessen Scans und Unterschriftsanfragen
    (verschlüsselte Inhalte inklusive); der Unterschriftslink funktioniert danach nicht mehr."""
    admin = _login_client("sign.admin@example.org", "Admin Prüfer", True)
    gone = _login_client("sign.gone@example.org", "Wird Gelöscht", False)
    uid = db.one("SELECT id FROM users WHERE email='sign.gone@example.org'")["id"]
    did = _new_doc(gone, "Vertrag zum Löschen")
    rid = _draft_from_doc(gone, did)
    _send(gone, rid)
    tok = _token(rid)
    pdf = signing.original_pdf(db.one("SELECT * FROM sign_requests WHERE id=?", rid))
    sid = scans.create(db.one("SELECT * FROM users WHERE id=?", uid), "Scan zum Löschen", pdf, 1)
    assert db.one("SELECT count(*) AS n FROM scans WHERE owner_id=?", uid)["n"] == 1
    r = post(admin, f"/admin/users/{uid}", {"action": "delete"})
    assert "gelöscht" in r.text
    assert not db.one("SELECT id FROM users WHERE id=?", uid)
    assert db.one("SELECT count(*) AS n FROM scans WHERE owner_id=?", uid)["n"] == 0
    assert db.one("SELECT count(*) AS n FROM sign_requests WHERE owner_id=?", uid)["n"] == 0
    assert not db.one("SELECT id FROM scans WHERE id=?", sid)
    assert TestClient(app, base_url="http://192.0.2.10").get(f"/s/{tok}").status_code == 404
