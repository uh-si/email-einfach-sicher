"""Version 1.7.0: Exchange Server (EWS), Active Directory, Upload-Links mit Minuten, fortgeschrittene Signatur (FES)."""
import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ees import db, directory, documents, exchange, fes, mailer, services, settings, signing
from ees.config import cfg
from ees.main import app

from .test_flow import csrf, last_mail_to, mails, post, upload
from .test_flow_documents import _login_client, pdf_text
from .test_sign_scan import _draft_from_doc, _new_doc, _send, _sig_png, _token

MOCK = Path(__file__).parent / "ews_mock"


@pytest.fixture(scope="module")
def admin(tmpdir_root):
    return _login_client("v17.admin@example.org", "Vera Admin", True)


@pytest.fixture(scope="module")
def owner(tmpdir_root):
    return _login_client("v17.owner@example.org", "Otto Owner", False)


# ------------------------------------------------------------------ Upload-Anfrage: Gültigkeit in Minuten

def test_request_minutes_validation():
    assert services.request_minutes(0, 15, 90) == 15
    assert services.request_minutes(1, 30, 90) == 1470
    assert services.request_minutes(0, 0, 90) is None
    assert services.request_minutes(0, 4, 90) is None
    assert services.request_minutes(0, 5, 90) == 5
    assert services.request_minutes(500, 0, 90) == 90 * 1440          # Obergrenze aus den Einstellungen
    assert services.request_minutes(0, 99999, 90) == 1439              # Minutenfeld höchstens 23:59
    assert services.request_minutes("x", 5, 90) is None
    assert services.request_minutes(-3, 10, 90) == 10


def test_request_15_minutes(owner):
    page = owner.get("/requests").text
    assert 'name="expiry_minutes"' in page and "data-validity" in page
    t0 = db.now()
    r = post(owner, "/requests", {"title": "Kurzlink", "recipient_email": "kurz@example.com", "expiry_days": "0",
                                  "expiry_minutes": "15", "lang": "de"})
    assert "wurde an kurz@example.com gesendet" in r.text and "Der Link gilt bis" in r.text
    req = db.one("SELECT * FROM upload_requests WHERE title='Kurzlink'")
    assert t0 + 15 * 60 - 2 <= req["expires_at"] <= db.now() + 15 * 60
    _, html = last_mail_to("kurz@example.com")
    assert "nur 15 min gültig" in html
    assert "15 Min." in owner.get("/requests").text
    # englische Mail
    post(owner, "/requests", {"title": "Short", "recipient_email": "short@example.com", "expiry_days": "0",
                              "expiry_minutes": "90", "lang": "en"})
    _, html = last_mail_to("short@example.com")
    assert "only valid for 1 h 30 min" in html


def test_request_minutes_rejected(owner):
    for d, m in (("0", "0"), ("0", "3"), ("0", "-20")):
        r = post(owner, "/requests", {"title": "Zu kurz", "expiry_days": d, "expiry_minutes": m, "lang": "de"})
        assert "mindestens 5 Minuten" in r.text
    assert not db.one("SELECT id FROM upload_requests WHERE title='Zu kurz'")
    # Tage wie bisher (ohne Minutenfeld, z. B. aus alten Formularen)
    r = post(owner, "/requests", {"title": "Tage wie bisher", "expiry_days": "3", "lang": "de"})
    assert "Upload-Link erstellt" in r.text
    req = db.one("SELECT * FROM upload_requests WHERE title='Tage wie bisher'")
    assert abs(req["expires_at"] - (db.now() + 3 * 86400)) < 5


def test_short_link_upload_started_before_expiry_may_finish(owner):
    post(owner, "/requests", {"title": "Nachfrist", "expiry_days": "0", "expiry_minutes": "15", "lang": "de",
                              "password": "NachfristPasswort1"})
    req = db.one("SELECT * FROM upload_requests WHERE title='Nachfrist'")
    path = f"/u/{req['token']}"
    rc = TestClient(app, base_url="http://192.0.2.10")
    assert rc.get(path).status_code == 200
    # Upload beginnt vor Ablauf ...
    r = rc.post(f"{path}/uploads", json={"name": "gross.bin", "size": 20}, headers={"X-CSRF-Token": csrf(rc)})
    uid = r.json()["id"]
    assert rc.put(f"{path}/uploads/{uid}?offset=0", content=b"0123456789",
                  headers={"X-CSRF-Token": csrf(rc)}).status_code == 200
    # ... der Link läuft ab (auch das Aufräumen setzt den Status auf abgelaufen)
    db.run("UPDATE upload_requests SET expires_at=? WHERE id=?", db.now() - 60, req["id"])
    services.cleanup()
    assert db.one("SELECT status FROM upload_requests WHERE id=?", req["id"])["status"] == "expired"
    # neue Besucher und neue Uploads: nicht mehr möglich
    assert rc.get(path).status_code == 404
    assert rc.post(f"{path}/uploads", json={"name": "neu.bin", "size": 5},
                   headers={"X-CSRF-Token": csrf(rc)}).status_code == 404
    # der begonnene Upload läuft zu Ende und kann abgeschickt werden
    data = b"0123456789abcdefghij"
    st = rc.get(f"{path}/uploads/{uid}")
    assert st.status_code == 200
    off = st.json()["received"]
    r = rc.put(f"{path}/uploads/{uid}?offset={off}", content=data[off:], headers={"X-CSRF-Token": csrf(rc)})
    assert r.status_code == 200 and r.json()["received"] == 20
    r = post(rc, path, {"name": "Gast", "email": "gast@example.com", "message": "geschafft", "upload_ids": uid})
    assert "?done=1" in str(r.url)
    pkg = db.one("SELECT * FROM packages WHERE request_id=?", req["id"])
    assert pkg and pkg["encrypted"] == 1
    # Schlüssel der Anfrage bleibt erhalten: die Dateien lassen sich öffnen
    services.cleanup()
    assert db.one("SELECT wrapped_priv FROM upload_requests WHERE id=?", req["id"])["wrapped_priv"]
    r = post(owner, f"/inbox/{pkg['id']}/unlock", {"password": "NachfristPasswort1"})
    assert "geschafft" in r.text
    # nach der Nachfrist ist auch der begonnene Upload nicht mehr möglich
    db.run("UPDATE upload_requests SET expires_at=? WHERE id=?", db.now() - services.UPLOAD_GRACE_SECONDS - 1,
           req["id"])
    assert rc.get(f"{path}/uploads/{uid}").status_code == 404


def test_closed_short_link_has_no_grace(owner):
    post(owner, "/requests", {"title": "Geschlossen", "expiry_days": "0", "expiry_minutes": "30", "lang": "de"})
    req = db.one("SELECT * FROM upload_requests WHERE title='Geschlossen'")
    path = f"/u/{req['token']}"
    rc = TestClient(app, base_url="http://192.0.2.10")
    uid = upload(rc, f"{path}/uploads", "a.txt", b"hallo")
    post(owner, f"/requests/{req['id']}/close")
    r = post(rc, path, {"name": "X", "email": "x@example.com", "upload_ids": uid})
    assert r.status_code == 404


# ------------------------------------------------------------------ Exchange Server (EWS)

def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture(scope="module")
def ews(tmpdir_root):
    """Nachgebauter Exchange Server (HTTPS mit eigener CA, Basic-Anmeldung, Identitätswechsel)."""
    port = _free_port()
    out = Path(tmpdir_root) / "ews-out"
    env = dict(os.environ, OUT_DIR=str(out))
    proc = subprocess.Popen([sys.executable, str(MOCK / "ews_mock.py"), str(port)], env=env)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    for k in ("NO_PROXY", "no_proxy"):
        os.environ[k] = ",".join(x for x in (os.environ.get(k, ""), "127.0.0.1", "localhost") if x)
    yield {"url": f"https://localhost:{port}/EWS/Exchange.asmx", "out": out, "ca": (MOCK / "ca.pem").read_text()}
    proc.terminate()


def _ews_settings(ews, **kw):
    s = dict(settings.get_all(), mail_backend="exchange", ews_url=ews["url"], ews_user="FIRMA\\svc-ees",
             ews_password="Svc!Pass2026", ews_auth="basic", ews_access="impersonation", ews_verify_tls=True,
             internal_ca_pem=ews["ca"])
    s.update(kw)
    return s


def _sent(ews):
    files = sorted(ews["out"].glob("*.eml"))
    return [(f.read_bytes(), json.loads(Path(str(f) + ".json").read_text())) for f in files]


def test_ews_url_normalize():
    assert exchange.normalize_url("mail.firma.local") == "https://mail.firma.local/EWS/Exchange.asmx"
    assert exchange.normalize_url("https://mail.firma.local/") == "https://mail.firma.local/EWS/Exchange.asmx"
    assert exchange.normalize_url("https://mail.firma.local/EWS/Exchange.asmx") == \
        "https://mail.firma.local/EWS/Exchange.asmx"
    assert exchange.normalize_url("") == ""


def test_ews_send_and_errors(ews):
    mime = (b"From: Anna <anna.schmidt@firma.test>\r\nTo: kunde@example.com\r\nSubject: Test\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n\r\nHallo\r\n")
    exchange.send(_ews_settings(ews), "anna.schmidt@firma.test", mime, True)
    exchange.send(_ews_settings(ews, ews_user="svc-ees@firma.test"), "anna.schmidt@firma.test", mime, False)
    sent = _sent(ews)
    assert sent[-2][1] == {"impersonated": "anna.schmidt@firma.test", "disposition": "SendAndSaveCopy",
                           "saved_folder": True}
    assert sent[-1][1]["disposition"] == "SendOnly" and b"Subject: Test" in sent[-1][0]
    cases = [
        (dict(internal_ca_pem=""), "anna.schmidt@firma.test", "nicht als vertrauenswürdig"),
        (dict(ews_password="falsch"), "anna.schmidt@firma.test", "Anmeldung am Exchange Server fehlgeschlagen"),
        ({}, "fremd@firma.test", "ApplicationImpersonation"),
        ({}, "nobox@firma.test", "kein Postfach"),
        (dict(ews_url="https://localhost:1/EWS/Exchange.asmx"), "anna.schmidt@firma.test", "nicht erreichbar"),
        (dict(ews_password=""), "anna.schmidt@firma.test", "nicht vollständig eingerichtet"),
    ]
    for over, sender, text in cases:
        with pytest.raises(exchange.ExchangeError, match=text):
            exchange.send(_ews_settings(ews, **over), sender, mime, True)
    # ohne Zertifikatsprüfung geht es auch ohne CA
    exchange.send(_ews_settings(ews, internal_ca_pem="", ews_verify_tls=False), "anna.schmidt@firma.test", mime,
                  True)


def test_ews_via_mailer_and_admin_settings(admin, ews, monkeypatch):
    # Einstellungen über die Oberfläche speichern
    page = admin.get("/admin/settings?tab=mail").text
    assert 'value="exchange"' in page and "Exchange Server verbinden" in page
    r = post(admin, "/admin/settings/mail", {"mail_backend": "exchange", "ews_url": ews["url"].split("/EWS")[0],
                                            "ews_user": "FIRMA\\svc-ees", "ews_password": "Svc!Pass2026",
                                            "ews_auth": "basic", "ews_access": "impersonation",
                                            "ews_verify_tls": "1", "internal_ca_pem": "kein Zertifikat"})
    assert "Zertifikat der Zertifizierungsstelle ist ungültig" in r.text
    r = post(admin, "/admin/settings/mail", {"mail_backend": "exchange", "ews_url": ews["url"].split("/EWS")[0],
                                            "ews_user": "FIRMA\\svc-ees", "ews_password": "Svc!Pass2026",
                                            "ews_auth": "basic", "ews_access": "impersonation",
                                            "ews_verify_tls": "1", "internal_ca_pem": ews["ca"].replace("\n", "\r\n"),
                                            "save_to_sent": "1"})
    assert "Einstellungen gespeichert" in r.text
    v = settings.get_all()
    assert v["mail_backend"] == "exchange" and v["ews_url"] == ews["url"]
    assert v["ews_password"] == "Svc!Pass2026"
    raw = db.one("SELECT value FROM settings WHERE key='ews_password'")["value"]
    assert "Svc!Pass2026" not in raw  # verschlüsselt gespeichert
    # leeres Passwortfeld = unverändert
    before = settings.get_all()
    post(admin, "/admin/settings/mail", {"mail_backend": "exchange", "ews_url": ews["url"], "ews_user": before["ews_user"],
                                        "ews_auth": before["ews_auth"], "ews_access": "delegate", "ews_verify_tls": "1",
                                        "internal_ca_pem": ews["ca"].replace("\n", "\r\n"), "save_to_sent": "1"})
    v = settings.get_all()
    assert v["ews_password"] == "Svc!Pass2026" and v["ews_access"] == "delegate"
    # Server, Konto, Anmeldeart oder Zertifikatsprüfung geändert, ohne das Passwort neu einzugeben: abgelehnt –
    # das gespeicherte Passwort darf nie an einen anderen Server gehen
    for change in ({"ews_url": "https://evil.example/EWS/Exchange.asmx"}, {"ews_user": "FIRMA\\anderer"},
                   {"ews_verify_tls": ""}, {"internal_ca_pem": ""},
                   {"ews_auth": "basic" if before["ews_auth"] == "ntlm" else "ntlm"}):
        data = {"mail_backend": "exchange", "ews_url": ews["url"], "ews_user": before["ews_user"],
                "ews_auth": before["ews_auth"], "ews_access": "delegate", "ews_verify_tls": "1",
                "internal_ca_pem": ews["ca"], "save_to_sent": "1"} | change
        r = post(admin, "/admin/settings/mail", data)
        assert "Passwort des Exchange-Dienstkontos erneut ein" in r.text, change
        assert settings.get("ews_url") == ews["url"] and settings.get("ews_user") == before["ews_user"]
    post(admin, "/admin/settings/mail", {"mail_backend": "exchange", "ews_url": ews["url"], "ews_user": "FIRMA\\svc-ees",
                                        "ews_password": "Svc!Pass2026",
                                        "ews_auth": "ntlm", "ews_access": "quatsch", "ews_verify_tls": "1",
                                        "internal_ca_pem": ews["ca"], "save_to_sent": "1"})
    assert settings.get("ews_auth") == "ntlm"
    assert settings.get("ews_access") == "impersonation"
    # echte Mail über den Mailer (ohne Testmodus), Absender mit Berechtigung
    monkeypatch.setattr(cfg(), "mail_debug", False)
    n = len(_sent(ews))
    mailer.send(mailer.Mail(sender_email="anna.schmidt@firma.test", sender_name="Anna Schmidt", to="kunde@example.com",
                            subject="Über Exchange", title="Hallo", paragraphs=["Test über EWS"], save_to_sent=True))
    raw, meta = _sent(ews)[n]
    assert meta["disposition"] == "SendAndSaveCopy" and meta["impersonated"] == "anna.schmidt@firma.test"
    assert b"Content-Type: multipart/alternative" in raw or b"multipart/" in raw
    with pytest.raises(mailer.MailError, match="Versand über Exchange fehlgeschlagen"):
        mailer.send(mailer.Mail(sender_email="fremd@firma.test", sender_name="F", to="k@example.com", subject="x",
                                title="x"))
    # Testmail aus der Administration: Absender ist der Admin (kein erlaubtes Postfach) -> verständlicher Fehler
    r = post(admin, "/admin/settings/test-mail", {"to": "x@example.com"})
    assert "Test fehlgeschlagen" in r.text and "ApplicationImpersonation" in r.text
    # Checkliste: Mailversand gilt als eingerichtet
    assert "Microsoft 365, Exchange oder SMTP" in admin.get("/admin/system").text
    from ees.routes.admin import checklist
    assert next(i for i in checklist(settings.get_all()) if i["key"] == "mail")["done"]
    # zurück auf den Testbetrieb der übrigen Tests
    settings.set_("mail_backend", "graph")


# ------------------------------------------------------------------ Active Directory

PEOPLE = [directory.Person("11111111-1111-1111-1111-111111111111", "Anna Schmidt", "anna.schmidt@firma.test",
                           "anna.schmidt@firma.test", "Buchhaltung", "Sachbearbeitung"),
          directory.Person("22222222-2222-2222-2222-222222222222", "Bernd Müller", "bernd.mueller@firma.test",
                           "bernd.mueller@firma.test", "Vertrieb", ""),
          directory.Person("33333333-3333-3333-3333-333333333333", "<b>Eva</b> Becker", "eva.becker@firma.test",
                           "eva", "Vertrieb", "")]


def test_ldap_url_and_filters():
    assert directory.parse_url("dc01.firma.local", "ldaps") == ("dc01.firma.local", 636, True)
    assert directory.parse_url("dc01.firma.local", "starttls") == ("dc01.firma.local", 389, False)
    assert directory.parse_url("ldaps://dc01:3269", "none") == ("dc01", 3269, True)
    assert directory.parse_url("ldap://10.0.0.5:1389/", "starttls") == ("10.0.0.5", 1389, False)
    with pytest.raises(directory.DirectoryError):
        directory.parse_url("", "ldaps")
    with pytest.raises(directory.DirectoryError):
        directory.parse_url("dc01:abc", "ldaps")
    s = dict(settings.get_all(), ldap_group_dn="CN=EES (alle),OU=Gruppen,DC=firma,DC=local")
    f = directory._filter(s, "")
    assert "memberOf:1.2.840.113556.1.4.1941:=CN=EES \\28alle\\29" in f and "userAccountControl" in f
    g = directory._guid_filter("ebebaff9-16e0-4992-936a-c6d0b3b5b417")
    assert g == "(objectGUID=\\f9\\af\\eb\\eb\\e0\\16\\92\\49\\93\\6a\\c6\\d0\\b3\\b5\\b4\\17)"


def test_ad_import_flow(admin, monkeypatch):
    # ohne Einrichtung -> Hinweis auf die Einstellungen
    page = admin.get("/admin/users").text
    assert "Aus Active Directory übernehmen" in page and "Verbindung zum Active Directory einrichten" in page
    r = admin.get("/admin/users/ad", follow_redirects=False)
    assert r.headers["location"].startswith("/admin/settings?tab=directory")
    page = admin.get("/admin/settings?tab=directory").text
    assert "Domänencontroller" in page and "Base DN" in page
    r = post(admin, "/admin/settings/directory", {"ldap_url": "dc01:xx", "ldap_security": "ldaps"})
    assert "Ungültiger Port" in r.text
    r = post(admin, "/admin/settings/directory", {"ldap_url": "dc01.firma.test", "ldap_security": "ldaps",
                                                 "ldap_bind_user": "svc-ees@firma.test", "ldap_bind_password": "Geheim1!",
                                                 "ldap_base_dn": "DC=firma,DC=test", "ldap_verify_tls": "1"})
    assert "Einstellungen gespeichert" in r.text
    assert settings.get("ldap_bind_password") == "Geheim1!"
    base = {"ldap_url": "dc01.firma.test", "ldap_security": "ldaps", "ldap_bind_user": "svc-ees@firma.test",
            "ldap_base_dn": "DC=firma,DC=test", "ldap_verify_tls": "1"}
    r = post(admin, "/admin/settings/directory", base | {"ldap_group_dn": "CN=G,DC=firma,DC=test"})
    assert "Einstellungen gespeichert" in r.text  # Base DN/Gruppe ohne Passwort änderbar
    for change in ({"ldap_url": "evil.example"}, {"ldap_security": "none"}, {"ldap_verify_tls": ""},
                   {"ldap_bind_user": "x@firma.test"}):
        r = post(admin, "/admin/settings/directory", base | change)
        assert "Passwort des Lesezugriffs auf das Verzeichnis erneut ein" in r.text, change
    assert settings.get("ldap_url") == "dc01.firma.test"
    post(admin, "/admin/settings/directory", base | {"ldap_group_dn": ""})
    # vorhandener Benutzer mit gleicher Adresse
    db.run("INSERT INTO users(email, name, created_at) VALUES (?,?,?)", "bernd.mueller@firma.test", "Bernd", db.now())
    seen = {}

    def fake_search(s, q="", limit=500):
        seen["q"] = q
        return [p for p in PEOPLE if q.lower() in (p.name + p.email + p.department).lower()]

    def fake_by_guids(s, guids):
        seen["guids"] = list(guids)
        return [p for p in PEOPLE if p.guid in guids]

    monkeypatch.setattr(directory, "search", fake_search)
    monkeypatch.setattr(directory, "by_guids", fake_by_guids)
    page = admin.get("/admin/users/ad").text
    assert "Anna Schmidt" in page and "bereits angelegt" in page and "&lt;b&gt;Eva&lt;/b&gt;" in page
    assert page.count('name="guid"') == 2  # Bernd ist schon vorhanden und nicht auswählbar
    page = admin.get("/admin/users/ad?q=vertrieb").text
    assert "Anna Schmidt" not in page and seen["q"] == "vertrieb"
    # nichts gewählt
    r = post(admin, "/admin/users/ad-import", {"q": "x y"})
    assert "mindestens einen Benutzer" in r.text
    n_mails = len(mails())
    r = admin.post("/admin/users/ad-import", data={"csrf": csrf(admin), "invite": "1", "guid": [
        PEOPLE[0].guid, PEOPLE[1].guid, PEOPLE[2].guid, "99999999-9999-9999-9999-999999999999"]})
    assert "2 Benutzer angelegt und per Mail eingeladen" in r.text
    assert "1 bereits vorhanden" in r.text and "1 nicht mehr im Verzeichnis gefunden" in r.text
    anna = db.one("SELECT * FROM users WHERE email='anna.schmidt@firma.test'")
    assert anna["ad_guid"] == PEOPLE[0].guid and anna["is_admin"] == 0 and anna["pw_hash"] is None
    assert db.one("SELECT ad_guid FROM users WHERE email='bernd.mueller@firma.test'")["ad_guid"] == PEOPLE[1].guid
    assert len(mails()) == n_mails + 2
    m, html = last_mail_to("eva.becker@firma.test")
    assert "<b>Eva</b>" not in html
    page = admin.get("/admin/users").text
    assert ">AD</span>" in page
    assert "Benutzer aus Active Directory übernommen" in admin.get("/admin/system").text
    # erneut: nichts doppelt
    r = admin.post("/admin/users/ad-import", data={"csrf": csrf(admin), "guid": [PEOPLE[0].guid]})
    assert "1 bereits vorhanden" in r.text
    assert db.one("SELECT count(*) AS n FROM users WHERE email='anna.schmidt@firma.test'")["n"] == 1
    # Verbindungsfehler wird angezeigt
    monkeypatch.setattr(directory, "search", lambda s, q="", limit=500: (_ for _ in ()).throw(
        directory.DirectoryError("Der Domänencontroller ist nicht erreichbar")))
    assert "nicht erreichbar" in admin.get("/admin/users/ad").text


def test_ad_pages_admin_only(owner):
    for url in ("/admin/users/ad", "/admin/settings?tab=directory"):
        assert owner.get(url, follow_redirects=False).status_code in (303, 403, 404)
    r = owner.post("/admin/users/ad-import", data={"csrf": csrf(owner), "guid": PEOPLE[0].guid},
                   follow_redirects=False)
    assert r.status_code in (303, 403, 404)
    r = owner.post("/admin/settings/test-directory", data={"csrf": csrf(owner)}, follow_redirects=False)
    assert r.status_code in (303, 403, 404)


@pytest.mark.skipif(not os.environ.get("EES_TEST_LDAP"), reason="kein Test-Domänencontroller (EES_TEST_LDAP)")
def test_real_active_directory():
    """Gegen einen echten Domänencontroller (z. B. Samba AD): EES_TEST_LDAP=host|bind|pw|base|ca.pem"""
    host, bind, pw, base, ca = os.environ["EES_TEST_LDAP"].split("|")
    s = dict(settings.get_all(), ldap_url=host, ldap_security="ldaps", ldap_bind_user=bind, ldap_bind_password=pw,
             ldap_base_dn=base, ldap_group_dn="", ldap_verify_tls=True, internal_ca_pem=Path(ca).read_text())
    people = directory.search(s)
    assert people and all(p.email and len(p.guid) == 36 for p in people)
    again = directory.by_guids(s, [people[0].guid])
    assert [p.email for p in again] == [people[0].email]
    assert directory.search(s, "*)(mail=*") == []
    with pytest.raises(directory.DirectoryError, match="Passwort falsch"):
        directory.search(dict(s, ldap_bind_password="falsch"))
    with pytest.raises(directory.DirectoryError, match="vertrauenswürdig"):
        directory.search(dict(s, internal_ca_pem=""))


# ------------------------------------------------------------------ Fortgeschrittene elektronische Signatur

@pytest.fixture(autouse=False)
def _no_tsa():
    old = settings.get("fes_tsa_url")
    settings.set_("fes_tsa_url", "")
    yield
    settings.set_("fes_tsa_url", old)


def _need_pdf():
    if documents.pdf_problem():
        pytest.skip("WeasyPrint nicht verfügbar")


def _signer_unlock(tok, code):
    c = TestClient(app, base_url="http://192.0.2.10")
    assert "Zugangscode" in c.get(f"/s/{tok}").text
    post(c, f"/s/{tok}/code", {"code": code})
    return c


def test_fes_requires_code(owner, _no_tsa):
    _need_pdf()
    rid = _draft_from_doc(owner, _new_doc(owner, "FES ohne Code"))
    page = owner.get(f"/sign/{rid}").text
    assert 'value="fes"' in page and "Fortgeschrittene elektronische Signatur (FES)" in page
    for code in ("", "12345"):
        r = _send(owner, rid, level="fes", password=code)
        assert "mindestens 6 Zeichen Pflicht" in r.text
    assert db.one("SELECT status FROM sign_requests WHERE id=?", rid)["status"] == "draft"
    # unbekannte Stufe -> einfache Signatur
    r = _send(owner, rid, level="qes")
    assert db.one("SELECT sign_level FROM sign_requests WHERE id=?", rid)["sign_level"] == "simple"


def test_fes_full_flow(owner, _no_tsa):
    _need_pdf()
    rid = _draft_from_doc(owner, _new_doc(owner, "Kaufvertrag FES"))
    r = _send(owner, rid, level="fes", password="481516", title="Kaufvertrag FES",
              placement=json.dumps({"page": 0, "x": 0.55, "y": 0.75, "w": 0.32}))
    assert "gesendet" in r.text and "telefonisch" in r.text
    _, html = last_mail_to("max.beispiel@example.net")
    assert "fortgeschrittene elektronische Signatur (FES)" in html and "Zugangscode" in html
    tok = _token(rid)
    signer = _signer_unlock(tok, "481516")
    page = signer.get(f"/s/{tok}").text
    assert "Fortgeschrittene elektronische Signatur (FES)" in page and "Zertifikat auf meinen Namen" in page
    r = post(signer, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
    req = db.one("SELECT * FROM sign_requests WHERE id=?", rid)
    assert req["status"] == "signed" and req["fes_serial"] and req["fes_timestamp"] == 0
    pdf = signing.signed_pdf(req)
    # kryptografisch signiert, unverändert, vertrauenswürdig (eigene CA), deckt das ganze Dokument ab
    res = fes.verify(pdf)
    assert len(res) == 1 and res[0]["intact"] and res[0]["valid"] and res[0]["trusted"]
    assert "Max Beispiel" in res[0]["signer"] and "max.beispiel@example.net" in res[0]["signer"]
    assert "ENTIRE_FILE" in res[0]["coverage"]
    from .test_pdfa import pdfa_problems
    assert pdfa_problems(pdf) == []
    text = pdf_text(pdf)
    assert "Fortgeschrittene elektronische Signatur (FES)" in text and "Art. 26" in text
    assert req["fes_serial"] in text.replace(" ", "").replace("\n", "")
    assert "nach dem Signieren vernichtet" in text
    # Einmal-Zertifikat: Name, Mail, Schlüsselverwendung
    from pyhanko.pdf_utils.reader import PdfFileReader
    import io
    sig = PdfFileReader(io.BytesIO(pdf)).embedded_signatures[0]
    cert = sig.signer_cert
    assert cert.subject.native["common_name"] == "Max Beispiel"
    assert cert.subject.native["email_address"] == "max.beispiel@example.net"
    assert "non_repudiation" in cert.key_usage_value.native and not cert.ca
    # kein privater Schlüssel des Unterzeichners gespeichert (nur der CA, verschlüsselt)
    raw = db.one("SELECT value FROM settings WHERE key='fes_ca_key'")["value"]
    assert "PRIVATE KEY" not in raw
    # Manipulation wird erkannt
    bad = pdf.replace(b"Kaufvertrag", b"Kaufvertraq", 1)
    if bad != pdf:
        res = fes.verify(bad)
        assert not (res and res[0]["intact"])
    # Ansicht des Absenders: Prüfen und CA-Zertifikat
    page = owner.get(f"/sign/{rid}").text
    assert "Digitale Signatur prüfen" in page and "FES" in page and req["fes_serial"] in page
    r = owner.get(f"/sign/{rid}/verify")
    assert "Signaturprüfung erfolgreich" in r.text
    ca = owner.get("/sign-ca.pem")
    assert ca.status_code == 200 and b"BEGIN CERTIFICATE" in ca.content and b"PRIVATE" not in ca.content
    assert "FES" in owner.get("/sign").text
    # die Person lädt ihre signierte Kopie
    assert signer.get(f"/s/{tok}/document.pdf").content == pdf


def test_fes_second_signature_keeps_first(owner, _no_tsa):
    _need_pdf()
    rid = _draft_from_doc(owner, _new_doc(owner, "Zwei Parteien"))
    _send(owner, rid, level="fes", password="111111", title="Zwei Parteien")
    tok = _token(rid)
    s1 = _signer_unlock(tok, "111111")
    post(s1, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
    r = post(owner, f"/sign/{rid}/again", follow_redirects=False)
    rid2 = int(r.headers["location"].rsplit("/", 1)[1])
    _send(owner, rid2, level="fes", password="222222", title="Zwei Parteien", signer_name="Erika Muster",
          signer_email="erika@example.net")
    tok2 = _token(rid2)
    s2 = _signer_unlock(tok2, "222222")
    post(s2, f"/s/{tok2}/sign", {"name": "Erika Muster", "signature": _sig_png(), "consent": "1"})
    pdf = signing.signed_pdf(db.one("SELECT * FROM sign_requests WHERE id=?", rid2))
    res = fes.verify(pdf)
    assert len(res) == 2
    assert all(r["intact"] and r["valid"] and r["trusted"] for r in res)
    assert "Max Beispiel" in res[0]["signer"] and "Erika Muster" in res[1]["signer"]


def test_simple_signature_unchanged(owner):
    _need_pdf()
    rid = _draft_from_doc(owner, _new_doc(owner, "Einfach wie bisher"))
    _send(owner, rid, title="Einfach wie bisher")
    tok = _token(rid)
    c = TestClient(app, base_url="http://192.0.2.10")
    page = c.get(f"/s/{tok}").text
    assert "FES" not in page and signing.CONSENT["de"] in page
    post(c, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
    req = db.one("SELECT * FROM sign_requests WHERE id=?", rid)
    pdf = signing.signed_pdf(req)
    assert req["sign_level"] == "simple" and not signing.has_signatures(pdf) and req["fes_serial"] == ""
    assert "Einfache elektronische Signatur" in pdf_text(pdf)
    r = owner.get(f"/sign/{rid}/verify")
    assert "keine digitale Signatur" in r.text


def test_fes_unreachable_tsa_falls_back(owner):
    _need_pdf()
    old = settings.get("fes_tsa_url")
    settings.set_("fes_tsa_url", "http://127.0.0.1:1/tsa")
    try:
        rid = _draft_from_doc(owner, _new_doc(owner, "Ohne TSA"))
        _send(owner, rid, level="fes", password="999999", title="Ohne TSA")
        tok = _token(rid)
        c = _signer_unlock(tok, "999999")
        post(c, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
        req = db.one("SELECT * FROM sign_requests WHERE id=?", rid)
        assert req["status"] == "signed" and req["fes_timestamp"] == 0
        assert "ohne Zeitstempeldienst" in owner.get(f"/sign/{rid}").text
    finally:
        settings.set_("fes_tsa_url", old)


def test_fes_tsa_setting(admin):
    r = post(admin, "/admin/settings/security", {"session_hours": "12", "twofa_policy": "optional",
                                                "fes_tsa_url": "javascript:alert(1)", "storage_warn_percent": "85"})
    assert "Zeitstempeldienstes" in r.text
    r = post(admin, "/admin/settings/security", {"session_hours": "12", "twofa_policy": "optional",
                                                "fes_tsa_url": "http://timestamp.digicert.com",
                                                "storage_warn_percent": "85", "clamav_enabled": "1"})
    assert "Einstellungen gespeichert" in r.text and settings.get("fes_tsa_url") == "http://timestamp.digicert.com"


@pytest.fixture(scope="module")
def local_tsa():
    """Zeitstempeldienst (RFC 3161) im Testsystem, wie ihn z. B. DigiCert betreibt."""
    import asyncio
    import datetime
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from asn1crypto import keys as akeys
    from asn1crypto import tsp
    from asn1crypto import x509 as ax509
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    from pyhanko.sign.timestamps import DummyTimeStamper

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test-TSA")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]), critical=True)
            .sign(key, hashes.SHA256()))
    stamper = DummyTimeStamper(
        tsa_cert=ax509.Certificate.load(cert.public_bytes(serialization.Encoding.DER)),
        tsa_key=akeys.PrivateKeyInfo.load(key.private_bytes(serialization.Encoding.DER,
                                                            serialization.PrivateFormat.PKCS8,
                                                            serialization.NoEncryption())))
    hits = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            assert self.headers["Content-Type"] == "application/timestamp-query"
            resp = asyncio.run(stamper.async_request_tsa_response(tsp.TimeStampReq.load(body)))
            data = resp.dump()
            hits.append(1)
            self.send_response(200)
            self.send_header("Content-Type", "application/timestamp-reply")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k in ("NO_PROXY", "no_proxy"):
        os.environ[k] = ",".join(x for x in (os.environ.get(k, ""), "127.0.0.1", "localhost") if x)
    yield {"url": f"http://127.0.0.1:{srv.server_address[1]}/tsa", "hits": hits}
    srv.shutdown()


def test_fes_with_timestamp(owner, local_tsa):
    _need_pdf()
    old = settings.get("fes_tsa_url")
    settings.set_("fes_tsa_url", local_tsa["url"])
    try:
        rid = _draft_from_doc(owner, _new_doc(owner, "Mit Zeitstempel"))
        _send(owner, rid, level="fes", password="777777", title="Mit Zeitstempel")
        tok = _token(rid)
        c = _signer_unlock(tok, "777777")
        post(c, f"/s/{tok}/sign", {"name": "Max Beispiel", "signature": _sig_png(), "consent": "1"})
        req = db.one("SELECT * FROM sign_requests WHERE id=?", rid)
        assert req["status"] == "signed" and req["fes_timestamp"] == 1 and local_tsa["hits"]
        res = fes.verify(signing.signed_pdf(req))
        assert res[0]["intact"] and res[0]["valid"] and res[0]["timestamp"]
        assert "mit Zeitstempel" in owner.get(f"/sign/{rid}").text
    finally:
        settings.set_("fes_tsa_url", old)


def test_stored_passwords_never_go_to_changed_server(admin):
    """SMTP und Microsoft 365: Server/Konto ändern nur mit erneuter Eingabe des Passworts; SMTP-Anmeldung nur
    verschlüsselt; Verzeichnis nur verschlüsselt."""
    base = {"mail_backend": "smtp", "smtp_host": "smtp.firma.test", "smtp_port": "587", "smtp_security": "starttls",
            "smtp_user": "postfach@firma.test", "imap_host": "imap.firma.test", "imap_port": "993",
            "ews_verify_tls": "1"}  # Kontrollkästchen steht immer im Formular
    r = post(admin, "/admin/settings/mail", base | {"smtp_password": "SmtpGeheim!1"})
    assert "Einstellungen gespeichert" in r.text and settings.get("smtp_password") == "SmtpGeheim!1", re.findall(r"flash [a-z]+\">([^<]*)", r.text)
    r = post(admin, "/admin/settings/mail", base | {"save_to_sent": "1"})
    assert "Einstellungen gespeichert" in r.text  # unveränderter Server: Passwort bleibt
    for change in ({"smtp_host": "evil.example"}, {"smtp_port": "25"}, {"smtp_security": "ssl"},
                   {"smtp_user": "anderer@firma.test"}, {"imap_host": "evil.example"}, {"imap_port": "143"}):
        r = post(admin, "/admin/settings/mail", base | change)
        assert "Passwort des SMTP-Postfachs erneut ein" in r.text, change
    assert settings.get("smtp_host") == "smtp.firma.test"
    r = post(admin, "/admin/settings/mail", base | {"smtp_host": "smtp2.firma.test", "smtp_password": "SmtpGeheim!1"})
    assert "Einstellungen gespeichert" in r.text and settings.get("smtp_host") == "smtp2.firma.test"
    # Anmeldung ohne Verschlüsselung abgelehnt, Relais ohne Anmeldung erlaubt
    r = post(admin, "/admin/settings/mail", base | {"smtp_host": "smtp2.firma.test", "smtp_security": "none",
                                                   "smtp_password": "SmtpGeheim!1"})
    assert "im Klartext" in r.text and settings.get("smtp_security") == "starttls"
    r = post(admin, "/admin/settings/mail", base | {"smtp_host": "relay.firma.test", "smtp_port": "25",
                                                   "smtp_security": "none", "smtp_user": ""})
    # 1.7.1: Server ohne Anmeldung braucht kein Passwort; das alte Passwort wird gelöscht
    assert "Einstellungen gespeichert" in r.text and settings.get("smtp_security") == "none", \
        re.findall(r'flash [a-z]+">([^<]*)', r.text)
    assert settings.get("smtp_host") == "relay.firma.test" and not settings.get("smtp_password")
    # Zurück zu einem Postfach mit Anmeldung: mit neuem Passwort, verschlüsselt
    r = post(admin, "/admin/settings/mail", base | {"smtp_password": "SmtpGeheim!3"})
    assert "Einstellungen gespeichert" in r.text and settings.get("smtp_password") == "SmtpGeheim!3"
    # Microsoft 365
    g = {"mail_backend": "graph", "graph_tenant_id": "tenant-a", "graph_client_id": "client-a", "ews_verify_tls": "1"}
    r = post(admin, "/admin/settings/mail", g | {"graph_client_secret": "GraphGeheim"})
    assert "Einstellungen gespeichert" in r.text, re.findall(r'flash [a-z]+">([^<]*)', r.text)
    for change in ({"graph_tenant_id": "tenant-b"}, {"graph_client_id": "client-b"}):
        r = post(admin, "/admin/settings/mail", g | change)
        assert "Microsoft-365-Zugangs" in r.text, change
    r = post(admin, "/admin/settings/mail", g | {"graph_tenant_id": "tenant-b", "graph_client_secret": "GraphGeheim2"})
    assert "Einstellungen gespeichert" in r.text and settings.get("graph_client_secret") == "GraphGeheim2"
    # Verzeichnis: unverschlüsselt weder speicherbar noch nutzbar
    r = post(admin, "/admin/settings/directory", {"ldap_url": "dc01.firma.test", "ldap_security": "none",
                                                 "ldap_bind_user": "a@firma.test", "ldap_bind_password": "x",
                                                 "ldap_base_dn": "DC=firma,DC=test"})
    assert "im Klartext" in r.text
    with pytest.raises(directory.DirectoryError, match="Klartext"):
        directory.test({"ldap_url": "dc01", "ldap_security": "none", "ldap_bind_user": "a", "ldap_bind_password": "b",
                        "ldap_base_dn": "DC=x", "ldap_group_dn": "", "ldap_verify_tls": True, "internal_ca_pem": ""})


def test_update_check(admin, owner, monkeypatch):
    """Nach Updates suchen: fragt nur auf Klick die GitHub-Releases ab und meldet das Ergebnis."""
    import httpx
    from ees import __version__, updatecheck
    assert updatecheck.newer("1.10.0", "1.9.9") and updatecheck.newer("v2.0", "1.7.0")
    assert not updatecheck.newer("1.7.0", "1.7.0") and not updatecheck.newer("1.6.9", "1.7.0")
    calls = []

    def fake(status, body):
        def get(url, **kw):
            calls.append((url, kw))
            return httpx.Response(status, json=body, request=httpx.Request("GET", url))
        return get
    assert "Nach Updates suchen" in admin.get("/admin/system").text
    assert post(owner, "/admin/system/update-check").status_code in (303, 403, 404) and not calls
    monkeypatch.setattr(updatecheck.httpx, "get", fake(200, {"tag_name": "v99.0.0"}))
    r = post(admin, "/admin/system/update-check")
    assert "Neue Version 99.0.0 verfügbar" in r.text and updatecheck.RELEASES_URL in r.text
    url, kw = calls[-1]
    assert url == "https://api.github.com/repos/uh-si/email-einfach-sicher/releases/latest"
    assert "params" not in kw and "json" not in kw and __version__ not in kw["headers"]["User-Agent"]
    monkeypatch.setattr(updatecheck.httpx, "get", fake(200, {"tag_name": __version__}))
    assert f"aktuelle Version {__version__}" in post(admin, "/admin/system/update-check").text
    monkeypatch.setattr(updatecheck.httpx, "get", fake(404, {}))
    assert "noch keine Version" in post(admin, "/admin/system/update-check").text

    def offline(url, **kw):
        raise httpx.ConnectError("keine Verbindung")
    monkeypatch.setattr(updatecheck.httpx, "get", offline)
    r = post(admin, "/admin/system/update-check")
    assert r.status_code == 200 and "GitHub ist nicht erreichbar" in r.text
    assert post(admin, "/admin/system/update-check", follow_redirects=False).status_code == 303
