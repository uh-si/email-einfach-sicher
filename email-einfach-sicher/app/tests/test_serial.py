"""Serienbrief: Druck-PDF, ZIP, Versand per E-Mail, Zugriffsschutz und Grenzfälle."""
import io
import json
import time
import zipfile

import pytest

from ees import db, documents, serial

from .test_flow import csrf, last_mail_to, post
from .test_flow_documents import _login_client, pages, pdf_text
from .test_pdfa import pdfa_problems

XSS = '<script>alert(1)</script><img src=x onerror=alert(2)>'


@pytest.fixture(scope="module")
def owner(tmpdir_root):
    return _login_client("serial.owner@example.org", "Svenja Serie", False)


@pytest.fixture(scope="module")
def stranger(tmpdir_root):
    return _login_client("serial.stranger@example.org", "Fremde Person", False)


@pytest.fixture(autouse=True)
def _need_pdf():
    if documents.pdf_problem():
        pytest.skip("WeasyPrint nicht verfügbar")


def subj(m) -> str:
    from email.header import decode_header, make_header
    return str(make_header(decode_header(m["Subject"])))


def uid(email):
    return db.one("SELECT id FROM users WHERE email=?", email)["id"]


def contact(owner_email, **kw) -> int:
    row = {"name": "", "email": None, "company": "", "salutation": "", "title": "", "street": "", "zip": "", "city": "",
           "country": "", "greeting": ""}
    row.update(kw)
    return db.run("INSERT INTO contacts(owner_id, name, email, company, salutation, title, street, zip, city, country, "
                  "greeting) VALUES (?,?,?,?,?,?,?,?,?,?,?)", uid(owner_email), *row.values())


@pytest.fixture(scope="module")
def people(owner):
    o = "serial.owner@example.org"
    return {
        "erika": contact(o, name="Erika Beispiel", email="erika.beispiel@example.net", salutation="Frau", title="Dr.",
                         street="Lindenweg 7", zip="12345", city="Musterstadt"),
        "max": contact(o, name="Max Probe", email="max.probe@example.net", salutation="Herr", company="Probe GmbH",
                       street="Hauptstraße 1", zip="54321", city="Beispielhausen", country="Österreich"),
        "nopost": contact(o, name="Nur Mail", email="nur.mail@example.net"),
        "nomail": contact(o, name="Anna Papier", salutation="Frau", street="Am Markt 3", zip="11111", city="Papierstadt"),
    }


def new_letter(c, html="<p>{Anrede}</p><p>wir laden Sie, {Vorname} {Nachname}, herzlich ein.</p>",
               subject="Einladung für {Name}", layout="letter") -> int:
    r = post(c, "/documents/new", {"layout": layout}, follow_redirects=False)
    did = int(r.headers["location"].rsplit("/", 1)[1])
    r = c.post(f"/api/documents/{did}", content=json.dumps({"title": "Einladung Sommerfest", "layout": layout, "html": html,
                                                            "meta": {"subject": subject, "show_letterhead": True,
                                                                     "address": "Alte Anschrift\nwird ersetzt"}}),
               headers={"X-CSRF-Token": csrf(c), "Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    return did


def start(c, did, ids, mode, **extra):
    data = {"csrf": csrf(c), "mode": mode, "c": [str(i) for i in ids], **extra}
    return c.post(f"/documents/{did}/serial", data=data, follow_redirects=False)


def wait(jid, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        j = serial._jobs.get(jid)
        if j is None or not j.active:
            return j
        time.sleep(0.1)
    raise AssertionError("Serienbrief nicht fertig geworden")


def run(c, did, ids, mode, **extra):
    r = start(c, did, ids, mode, **extra)
    assert r.status_code == 303, r.text
    jid = r.headers["location"].rsplit("/", 1)[1]
    job = wait(jid)
    return jid, job


def test_serial_page_and_editor_button(owner, people):
    did = new_letter(owner)
    assert f'href="/documents/{did}/serial"' in owner.get(f"/documents/{did}").text
    r = owner.get(f"/documents/{did}/serial")
    assert r.status_code == 200
    assert "Erika Beispiel" in r.text and "Lindenweg 7, 12345 Musterstadt" in r.text and "– keine –" in r.text
    assert "noch keine Empfänger-Platzhalter" not in r.text
    did2 = new_letter(owner, html="<p>Sehr geehrte Damen und Herren,</p>", subject="Info")
    assert "noch keine Empfänger-Platzhalter" in owner.get(f"/documents/{did2}/serial").text


def test_serial_print_pdf_duplex(owner, people):
    did = new_letter(owner)
    ids = [people["erika"], people["max"], people["nopost"]]
    jid, job = run(owner, did, ids, "print", duplex="1")
    assert job.status == "done", job.error
    assert job.skipped == ["Nur Mail"]
    page = owner.get(f"/serial/{jid}")
    assert "Fertig: 2 Briefe" in page.text and "1 Empfänger übersprungen" in page.text
    assert 'http-equiv="refresh"' not in page.text
    r = owner.get(f"/serial/{jid}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "Serienbrief.pdf" in r.headers["content-disposition"]
    pdf = r.content
    text = pdf_text(pdf)
    assert "Sehr geehrte Frau Dr. Beispiel," in text and "Sehr geehrter Herr Probe," in text
    assert "Erika Beispiel" in text and "Lindenweg 7" in text and "ÖSTERREICH" in text and "Probe GmbH" in text
    assert "Einladung für Erika Beispiel" in text and "Einladung für Max Probe" in text
    assert "wir laden Sie, Erika Beispiel, herzlich ein" in text.replace("\n", " ")
    assert "Alte Anschrift" not in text and "{" not in text
    assert pages(pdf) == 3  # Brief 1 + Leerseite (Rückseite) + Brief 2
    assert pdfa_problems(pdf) == []
    # ohne Duplex keine Leerseite
    jid, job = run(owner, did, ids, "print")
    assert pages(owner.get(f"/serial/{jid}/download").content) == 2


def test_serial_zip(owner, people):
    did = new_letter(owner)
    jid, job = run(owner, did, [people["max"], people["erika"], people["nomail"]], "zip")
    assert job.status == "done" and not job.skipped
    r = owner.get(f"/serial/{jid}/download")
    assert r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert names == ["001 Anna Papier.pdf", "002 Erika Beispiel.pdf", "003 Max Probe.pdf"]  # Reihenfolge wie im Adressbuch
    t = pdf_text(z.read("001 Anna Papier.pdf"))
    assert "Sehr geehrte Frau Papier," in t and "Am Markt 3" in t and "Erika" not in t
    assert pdfa_problems(z.read("003 Max Probe.pdf")) == []


def test_serial_mail(owner, people):
    did = new_letter(owner)
    ids = [people["erika"], people["max"], people["nomail"]]
    jid, job = run(owner, did, ids, "mail", subject="Einladung für {Vorname}",
                   message="{Anrede}\n\nanbei unsere Einladung.", expiry_days="5", lang="de")
    assert job.status == "done", job.error
    assert job.sent == 2 and job.skipped == ["Anna Papier"] and not job.failed
    m, html = last_mail_to("erika.beispiel@example.net")
    assert subj(m) == "Einladung für Erika"
    assert "Sehr geehrte Frau Dr. Beispiel," in html and "Einladung Sommerfest" in html
    m, html = last_mail_to("max.probe@example.net")
    assert subj(m) == "Einladung für Max" and "Sehr geehrter Herr Probe," in html
    pk = db.all_("SELECT * FROM packages WHERE owner_id=? AND kind='transfer' ORDER BY id DESC LIMIT 2",
                 uid("serial.owner@example.org"))
    assert len(pk) == 2 and all(abs(p["expires_at"] - db.now() - 5 * 86400) < 120 for p in pk)
    assert "2 E-Mails wurden versendet" in owner.get(f"/serial/{jid}").text


def test_serial_plain_document_needs_no_address(owner, people):
    did = new_letter(owner, layout="plain", html="<p>Hallo {Vorname},</p><p>Teilnahmebestätigung.</p>", subject="")
    jid, job = run(owner, did, [people["nopost"]], "print")
    assert job.status == "done" and not job.skipped
    assert "Hallo Nur," in pdf_text(owner.get(f"/serial/{jid}/download").content)


def test_serial_validation(owner, people):
    did = new_letter(owner)
    r = start(owner, did, [], "print")
    assert r.status_code == 400 and "mindestens einen Empfänger" in r.text
    r = start(owner, did, [people["erika"]], "fax")
    assert r.status_code == 400 and "was erstellt werden soll" in r.text
    r = start(owner, did, [people["erika"]], "mail", subject="")
    assert r.status_code == 400 and "Betreff" in r.text
    assert 'value="mail" data-mode checked' in r.text and 'value="{}" id="c{}" checked'.format(people["erika"], people["erika"]) in r.text
    r = start(owner, did, [people["nomail"]], "mail", subject="Hallo")
    assert r.status_code == 400 and "keine E-Mail-Adresse" in r.text.replace("Keiner der ausgewählten Empfänger hat eine", "keine")
    r = start(owner, did, [people["nopost"]], "print")
    assert r.status_code == 400 and "Postanschrift" in r.text
    r = start(owner, did, list(range(1, serial.MAX_RECIPIENTS + 2)), "print")
    assert r.status_code == 400 and f"Höchstens {serial.MAX_RECIPIENTS}" in r.text
    r = start(owner, did, ["abc", "1e9"], "print")
    assert r.status_code == 400
    # ohne CSRF-Token passiert nichts
    r = owner.post(f"/documents/{did}/serial", data={"mode": "print", "c": str(people["erika"])}, follow_redirects=False)
    assert r.status_code == 400 and not any(j.doc_id == did and j.active for j in serial._jobs.values())


def test_serial_one_job_at_a_time_and_cancel(owner, people):
    did = new_letter(owner)
    fake = serial.Job(id="laufend-test", owner_id=uid("serial.owner@example.org"), doc_id=did, title="x", mode="print",
                      total=3, status="running")
    serial._jobs[fake.id] = fake
    try:
        r = start(owner, did, [people["erika"]], "print")
        assert r.status_code == 400 and "läuft bereits" in r.text
        r = owner.get(f"/documents/{did}/serial", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/serial/laufend-test"
        page = owner.get("/serial/laufend-test").text
        assert 'http-equiv="refresh"' in page and "Abbrechen" in page
        r = post(owner, "/serial/laufend-test/cancel", follow_redirects=False)
        assert r.status_code == 303 and fake.cancel
        assert owner.get("/serial/laufend-test/download").status_code == 404
    finally:
        serial._jobs.pop(fake.id, None)
    # Abbruch im laufenden Auftrag: keine Datei, Status „abgebrochen“
    job = serial.Job(id="abbruch-test", owner_id=fake.owner_id, doc_id=did, title="x", mode="print", total=2)
    job.cancel = True
    doc = documents.load(db.one("SELECT * FROM documents WHERE id=?", did))
    serial._run(job, dict(db.one("SELECT * FROM users WHERE id=?", fake.owner_id)), doc,
                serial.contacts_for(fake.owner_id, [people["erika"], people["max"]]), False, "", "", 7, "de")
    assert job.status == "cancelled" and job.result is None


def test_serial_access_control(owner, stranger, people):
    did = new_letter(owner)
    jid, job = run(owner, did, [people["erika"]], "print")
    assert stranger.get(f"/documents/{did}/serial").status_code == 404
    assert stranger.get(f"/documents/{did}/serial/preview?c={people['erika']}").status_code == 404
    assert start(stranger, did, [people["erika"]], "print").status_code == 404
    assert stranger.get(f"/serial/{jid}").status_code == 404
    assert stranger.get(f"/serial/{jid}/download").status_code == 404
    assert post(stranger, f"/serial/{jid}/cancel").status_code == 404
    # fremde Kontakte lassen sich nicht einschmuggeln
    sdid = new_letter(stranger)
    r = start(stranger, sdid, [people["erika"], people["max"]], "print")
    assert r.status_code == 400 and "nicht gefunden" in r.text
    assert stranger.get(f"/documents/{sdid}/serial/preview?c={people['erika']}").status_code == 404
    # Vorschau des Eigentümers
    r = owner.get(f"/documents/{did}/serial/preview?c={people['max']}")
    assert r.status_code == 200 and "Sehr geehrter Herr Probe," in pdf_text(r.content)
    assert owner.get("/serial/gibt-es-nicht").status_code == 404


def test_serial_escapes_contact_data(owner, people):
    o = "serial.owner@example.org"
    cid = contact(o, name=XSS, email="xss.serie@example.net", street="Weg 1", zip="1", city=XSS)
    did = new_letter(owner)
    page = owner.get(f"/documents/{did}/serial").text
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page
    jid, job = run(owner, did, [cid], "zip")
    assert job.status == "done"
    z = zipfile.ZipFile(io.BytesIO(owner.get(f"/serial/{jid}/download").content))
    assert all("/" not in n and "<" not in n for n in z.namelist())
    t = pdf_text(z.read(z.namelist()[0]))
    assert "<script>alert(1)</script>" in t  # als Text gedruckt, nicht ausgeführt
    db.run("DELETE FROM contacts WHERE id=?", cid)


def test_serial_merge_keeps_pdfa_and_metadata(owner, people):
    did = new_letter(owner)
    doc = documents.load(db.one("SELECT * FROM documents WHERE id=?", did))
    u = db.one("SELECT * FROM users WHERE email=?", "serial.owner@example.org")
    a = serial.render_letter(doc, db.one("SELECT * FROM contacts WHERE id=?", people["erika"]), u)
    b = serial.render_letter(doc, db.one("SELECT * FROM contacts WHERE id=?", people["max"]), u)
    merged = serial.merge([a, b, a], duplex=True)
    assert pages(merged) == 5 and pdfa_problems(merged) == []


def test_serial_memory_limit(monkeypatch):
    monkeypatch.setattr(serial, "MAX_KEPT", 25)
    old = {k: v for k, v in serial._jobs.items()}
    serial._jobs.clear()
    try:
        for i in range(3):
            j = serial.Job(id=f"m{i}", owner_id=1000 + i, doc_id=1, title="x", mode="print", total=1, status="done",
                           result=b"x" * 10, finished=time.time() + i)
            serial._jobs[j.id] = j
        serial._cleanup_jobs()
        assert sorted(serial._jobs) == ["m1", "m2"]  # das älteste Ergebnis wird verworfen
    finally:
        serial._jobs.clear()
        serial._jobs.update(old)


def test_mail_unexpected_error_for_one_recipient_continues(owner, people, monkeypatch):
    """Ein unerwarteter Fehler bei einem Empfänger bricht den Versand nicht ab; er wird vermerkt."""
    from ees import services
    real = services.create_package

    def flaky(owner_row, **kw):
        if kw["recipients"] == ["erika.beispiel@example.net"]:
            raise RuntimeError("Simulierter Fehler")
        return real(owner_row, **kw)

    monkeypatch.setattr(services, "create_package", flaky)
    did = new_letter(owner)
    jid, job = run(owner, did, [people["erika"], people["max"]], "mail", subject="Hallo {Name}")
    assert job.status == "done", job.error
    assert job.sent == 1 and len(job.failed) == 1
    assert "Erika Beispiel" in job.failed[0] and "Simulierter" not in job.failed[0]
    assert subj(last_mail_to("max.probe@example.net")[0]) == "Hallo Max Probe"
    page = owner.get(f"/serial/{jid}").text
    assert "Erika Beispiel" in page and "unerwarteter Fehler" in page
