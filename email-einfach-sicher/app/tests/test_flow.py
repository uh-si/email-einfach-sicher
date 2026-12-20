"""End-to-End-Test aller Ablaeufe ueber die HTTP-Schnittstelle."""
import email
import os
import re

import pytest
from fastapi.testclient import TestClient

from ees import db, services, settings
from ees.config import cfg
from ees.main import app

CHUNK = 8 * 1024 * 1024


def csrf(c: TestClient) -> str:
    if "cm_csrf" not in c.cookies:
        c.get("/login")
    return c.cookies["cm_csrf"]


def post(c, url, data=None, **kw):
    data = dict(data or {})
    data["csrf"] = csrf(c)
    return c.post(url, data=data, **kw)


def mails():
    d = cfg().data_dir / "maildebug"
    out = []
    for p in sorted(d.glob("*.eml")):
        out.append(email.message_from_bytes(p.read_bytes()))
    return out


def last_mail_to(addr: str):
    for m in reversed(mails()):
        if m["To"] == addr:
            html = [part for part in m.walk() if part.get_content_type() == "text/html"][0]
            return m, html.get_payload(decode=True).decode()
    raise AssertionError(f"keine Mail an {addr}")


def upload(c, endpoint, name, data: bytes, interrupt=False):
    r = c.post(endpoint, json={"name": name, "size": len(data)}, headers={"X-CSRF-Token": csrf(c)})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    off = 0
    if interrupt and len(data) > CHUNK:
        # falscher Offset -> 409 mit aktuellem Stand
        r = c.put(f"{endpoint}/{uid}?offset=5", content=b"x", headers={"X-CSRF-Token": csrf(c)})
        assert r.status_code == 409 and r.json()["received"] == 0
    while off < len(data) or (len(data) == 0 and off == 0):
        if len(data) == 0:
            break
        part = data[off:off + CHUNK]
        r = c.put(f"{endpoint}/{uid}?offset={off}", content=part, headers={"X-CSRF-Token": csrf(c)})
        assert r.status_code == 200, r.text
        off = r.json()["received"]
    return uid


@pytest.fixture(scope="module")
def client(tmpdir_root):
    with TestClient(app, base_url="http://192.0.2.10") as c:
        yield c


def test_setup_wizard(client, monkeypatch):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert client.get("/login", follow_redirects=False).headers["location"] == "/setup"
    r = client.get("/setup")
    assert "Schritt 1" in r.text
    # DNS-Prüfung (ohne echte DNS-Abfrage) – in beiden Modi, auch mit leeren Feldern kein Serverfehler
    from ees import caddy
    monkeypatch.setattr(caddy.socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("198.51.100.7", 0))])
    r = post(client, "/setup/dns-check", {"tls_mode": "proxy", "domain": "", "public_url": "https://transfer.example.org"})
    assert r.status_code == 200 and "198.51.100.7" in r.text and "Reverse-Proxy" in r.text
    assert 'value="proxy" checked' in r.text and 'value="https://transfer.example.org"' in r.text
    r = post(client, "/setup/dns-check", {"tls_mode": "proxy", "domain": "", "public_url": "http://192.0.2.10:8080"})
    assert r.status_code == 200 and "DNS-Prüfung ist nicht nötig" in r.text
    r = post(client, "/setup/dns-check", {"tls_mode": "proxy", "domain": "", "public_url": ""})
    assert r.status_code == 200 and "öffentliche Adresse" in r.text
    r = post(client, "/setup/dns-check", {"tls_mode": "auto", "domain": ""})
    assert r.status_code == 200 and "gültige Domain" in r.text
    r = post(client, "/setup/dns-check", {"tls_mode": "auto", "domain": "transfer.example.org"})
    assert r.status_code == 200 and "Bitte DNS-Eintrag prüfen" in r.text
    monkeypatch.undo()
    # falscher Code
    r = post(client, "/setup/server", {"setup_code": "x", "tls_mode": "auto", "domain": "transfer.example.org"})
    assert "Einrichtungscode ist falsch" in r.text
    r = post(client, "/setup/server", {"setup_code": "SETUP-123", "tls_mode": "auto", "domain": "transfer.example.org",
                                       "acme_email": "admin@example.org"})
    assert "Adresse gespeichert" in r.text
    caddyfile = (cfg().caddy_dir / "Caddyfile").read_text()
    assert "transfer.example.org {" in caddyfile and "http://192.0.2.10" in caddyfile and "email admin@example.org" in caddyfile
    assert settings.base_url() == "https://transfer.example.org"
    r = client.get("/setup")
    assert "Schritt 2" in r.text
    r = post(client, "/setup/admin", {"setup_code": "SETUP-123", "name": "Anna Admin", "email": "anna@example.org",
                                      "password": "kurz", "password2": "kurz"})
    assert "mindestens 10" in r.text
    r = post(client, "/setup/admin", {"setup_code": "SETUP-123", "name": "Anna Admin", "email": "anna@example.org",
                                      "password": "GeheimesPasswort1", "password2": "GeheimesPasswort1",
                                      "org_name": "Beispiel GmbH"})
    assert r.status_code == 200 and "Checkliste" in r.text
    # Firmenname wird Name im Logo, der Spruch ist Standard-Untertitel
    assert settings.get("brand_name") == "Beispiel GmbH" and settings.get("brand_tagline") == "email. einfach. sicher."
    assert "http://192.0.2.10" not in (cfg().caddy_dir / "Caddyfile").read_text()
    assert client.get("/setup", follow_redirects=False).status_code == 303


def test_pages_render(client):
    for url in ["/", "/compose", "/compose?mode=secure", "/sent", "/inbox", "/requests", "/contacts", "/templates",
                "/profile", "/profile/2fa", "/admin/users", "/admin/settings", "/admin/settings?tab=server",
                "/admin/settings?tab=defaults", "/admin/settings?tab=security", "/admin/branding", "/admin/system"]:
        r = client.get(url)
        assert r.status_code == 200, (url, r.text[:500])
    r = client.get("/brand/logo")
    assert r.headers["content-type"].startswith("image/svg") and settings.get("brand_name") in r.text and "example.org" in r.text
    assert client.get("/brand/favicon").status_code == 200
    with TestClient(app, base_url="https://transfer.example.org") as anon:  # ohne Anmeldung abrufbar
        man = anon.get("/manifest.webmanifest")
        assert man.status_code == 200 and man.json()["start_url"] == "/" and man.json()["icons"]
    assert 'rel="manifest"' in client.get("/").text
    assert client.get("/admin/backup").headers["content-type"] == "application/zip"
    # 1.7.5: ein Menüpunkt „Neue Nachricht“ statt „Dateien senden“ und „Vertrauliche Nachricht“
    nav = client.get("/compose?mode=secure").text.split('<nav', 1)[1].split('</nav>', 1)[0]
    assert nav.count('href="/compose"') == 1 and "Neue Nachricht" in nav and 'class="active"' in nav
    assert "Vertrauliche Nachricht</a>" not in nav and "Dateien senden</a>" not in nav


def test_csrf_required(client):
    r = client.post("/compose", data={"recipients": "x@example.com"})
    assert r.status_code == 400


def test_transfer_flow(client):
    data = os.urandom(CHUNK + 12345)
    small = b"Hallo Welt"
    u1 = upload(client, "/api/uploads", "grosse datei.bin", data, interrupt=True)
    u2 = upload(client, "/api/uploads", "notiz.txt", small)
    u3 = upload(client, "/api/uploads", "leer.txt", b"")
    r = post(client, "/compose", {"mode": "transfer", "recipients": "bob@example.com, carl@example.com",
                                  "subject": "Projektdaten", "body": "Anbei die Daten.", "upload_ids": f"{u1},{u2},{u3}",
                                  "expiry_days": "7", "max_downloads": "2", "notify_access": "1", "lang": "de"})
    assert "wurden bereitgestellt" in r.text, r.text[:2000]
    m, html = last_mail_to("bob@example.com")
    assert "Projektdaten" == m["Subject"] and "Anbei die Daten." in html and "grosse datei.bin" in html
    link = re.search(r'href="(https://transfer\.example\.org/d/[^"]+)"', html).group(1)
    path = link.replace("https://transfer.example.org", "")
    rc = TestClient(app, base_url="http://192.0.2.10")
    r = rc.get(path)
    assert r.status_code == 200 and "Anbei die Daten." in r.text
    fids = [int(x) for x in re.findall(path + r"/f/(\d+)", r.text)]
    assert len(fids) == 3
    r = rc.get(f"{path}/f/{fids[0]}")
    assert r.content == data and r.headers["content-length"] == str(len(data))
    r = rc.get(f"{path}/f/{fids[0]}", headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and r.content == data[100:200]
    r = rc.get(f"{path}/f/{fids[2]}")
    assert r.content == b""
    # Limit 2 Downloads pro Datei
    assert rc.get(f"{path}/f/{fids[0]}").status_code == 200
    assert rc.get(f"{path}/f/{fids[0]}").status_code == 403
    # ZIP enthaelt nur noch die Dateien unter dem Limit
    import io
    import zipfile
    r = rc.get(f"{path}/zip")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["leer.txt", "notiz.txt"] and z.read("notiz.txt") == small
    # Absender wurde benachrichtigt
    m, html = last_mail_to("anna@example.org")
    assert "bob@example.com" in m["Subject"]
    # Detailansicht
    pid = db.one("SELECT package_id FROM recipients WHERE email='bob@example.com'")["package_id"]
    r = client.get(f"/sent/{pid}")
    assert "Heruntergeladen" in r.text and "bob@example.com" in r.text
    # Kontakt automatisch angelegt
    assert "carl@example.com" in client.get("/contacts").text
    # Dateien liegen verschluesselt auf der Platte
    raw = b"".join(p.read_bytes() for p in (cfg().files_dir / str(pid)).iterdir())
    assert small not in raw and raw.count(b"CMF1") == 3


def test_github_link_only_for_admins(client):
    gh = "https://github.com/uh-si/email-einfach-sicher"
    assert gh in client.get("/").text and gh + "/releases" in client.get("/admin/system").text
    # Empfängerseiten zeigen nur das Branding des Betreibers
    path = "/d/" + db.one("SELECT token FROM recipients WHERE email='bob@example.com'")["token"]
    page = TestClient(app, base_url="http://192.0.2.10").get(path)
    assert page.status_code == 200 and "github.com" not in page.text
    # Benutzer ohne Administratorrechte sehen den Link nicht
    from ees.security import hash_password
    uid = db.run("INSERT INTO users(email, name, pw_hash, is_admin, created_at) VALUES (?,?,?,0,?)",
                 "ohne.admin@example.org", "Ohne Admin", hash_password("Kein-Admin-Passwort9"), db.now())
    with TestClient(app, base_url="https://transfer.example.org") as c2:
        post(c2, "/login", {"email": "ohne.admin@example.org", "password": "Kein-Admin-Passwort9"})
        r = c2.get("/")
        assert r.status_code == 200 and "Ohne Admin" in r.text and "github.com" not in r.text
    db.run("DELETE FROM sessions WHERE user_id=?", uid)
    db.run("DELETE FROM users WHERE id=?", uid)


def test_transfer_with_password(client):
    u = upload(client, "/api/uploads", "a.txt", b"geheim?")
    post(client, "/compose", {"mode": "transfer", "recipients": "dora@example.com", "upload_ids": u,
                              "access_password": "dlpass", "expiry_days": "3"})
    _, html = last_mail_to("dora@example.com")
    path = re.search(r'https://transfer\.example\.org(/d/[^"]+)"', html).group(1)
    rc = TestClient(app, base_url="http://192.0.2.10")
    r = rc.get(path)
    assert "passwortgeschützt" in r.text
    fid = db.one("SELECT f.id FROM files f JOIN recipients r ON r.package_id=f.package_id WHERE r.email='dora@example.com'")["id"]
    assert rc.get(f"{path}/f/{fid}", follow_redirects=False).status_code == 303
    r = post(rc, path, {"password": "dlpass"})
    assert rc.get(f"{path}/f/{fid}").content == b"geheim?"


def test_secure_flow(client):
    att = os.urandom(3000)
    u = upload(client, "/api/uploads", "vertrag.pdf", att)
    r = post(client, "/compose", {"mode": "secure", "recipients": "eva@example.com", "subject": "Vertrag",
                                  "body": "Streng geheimer Inhalt 4711", "upload_ids": u, "password": "Kiwi-Turm-Regen-42",
                                  "allow_reply": "1", "expiry_days": "5", "lang": "en", "notify_access": "1"})
    assert "Passwort auf einem anderen Weg" in r.text
    m, html = last_mail_to("eva@example.com")
    assert "4711" not in html and "Open message" in html and "Kiwi" not in html
    pid = db.one("SELECT package_id FROM recipients WHERE email='eva@example.com'")["package_id"]
    row = db.one("SELECT * FROM packages WHERE id=?", pid)
    assert row["body"] == "" and b"4711" not in row["body_enc"]
    path = re.search(r'https://transfer\.example\.org(/d/[^"]+)"', html).group(1)
    rc = TestClient(app, base_url="http://192.0.2.10")
    r = rc.get(path)
    assert "password protected" in r.text and "4711" not in r.text
    r = post(rc, path, {"password": "falsch"})
    assert "Attempts left: 4" in r.text
    r = post(rc, path, {"password": "Kiwi-Turm-Regen-42"})
    assert "Streng geheimer Inhalt 4711" in r.text and "lock with password again" in r.text
    fid = re.search(path + r"/f/(\d+)", r.text).group(1)
    assert rc.get(f"{path}/f/{fid}").content == att
    # Antwort mit Datei
    up = upload(rc, f"{path}/uploads", "antwort.txt", b"Antwortdatei")
    r = post(rc, f"{path}/reply", {"body": "Danke, hier meine Antwort", "upload_ids": up})
    assert "transmitted encrypted" in r.text and "Danke, hier meine Antwort" in r.text
    m, _ = last_mail_to("anna@example.org")
    assert "Antwort" in m["Subject"]
    reply = db.one("SELECT * FROM packages WHERE parent_id=?", pid)
    assert b"Danke" not in reply["body_enc"]
    # Absender: gesperrt bis Passwort eingegeben
    r = client.get(f"/inbox/{reply['id']}")
    assert "Entsperren" in r.text and "Danke, hier" not in r.text
    r = post(client, f"/inbox/{reply['id']}/unlock", {"password": "Kiwi-Turm-Regen-42"})
    assert "Danke, hier meine Antwort" in r.text
    # Anzeige: Absender ohne Name ohne leere Klammern, Protokoll "Antwort eingegangen"
    assert "<strong>Von:</strong> eva@example.com<br>" in r.text and "&lt;eva@example.com&gt;" not in r.text
    assert "Antwort eingegangen" in r.text and "Sendung erstellt" not in r.text
    assert db.one("SELECT type FROM events WHERE package_id=? ORDER BY id LIMIT 1", reply["id"])["type"] == "reply_received"
    rf = db.one("SELECT id FROM files WHERE package_id=?", reply["id"])["id"]
    assert client.get(f"/inbox/{reply['id']}/file/{rf}").content == b"Antwortdatei"
    r = post(client, f"/sent/{pid}/unlock", {"password": "Kiwi-Turm-Regen-42"})
    assert "Streng geheimer Inhalt 4711" in r.text and "Danke, hier meine Antwort" in r.text
    # Sperre nach Fehlversuchen
    rc2 = TestClient(app, base_url="http://192.0.2.10")
    for _ in range(5):
        r = post(rc2, path, {"password": "nope"})
    assert "locked" in r.text
    m, _ = last_mail_to("anna@example.org")
    assert "gesperrt" in m["Subject"]
    r = post(rc2, path, {"password": "Kiwi-Turm-Regen-42"})
    assert "locked" in r.text
    rid = db.one("SELECT id FROM recipients WHERE package_id=?", pid)["id"]
    post(client, f"/sent/{pid}/unlock-recipient/{rid}")
    r = post(rc2, path, {"password": "Kiwi-Turm-Regen-42"})
    assert "Streng geheimer Inhalt 4711" in r.text


def test_upload_request(client):
    r = post(client, "/requests", {"title": "Steuerunterlagen", "recipient_email": "finn@example.com",
                                   "message": "Bitte hochladen", "expiry_days": "10", "password": "AnfragePasswort9",
                                   "lang": "de"})
    assert "wurde an finn@example.com gesendet" in r.text
    _, html = last_mail_to("finn@example.com")
    path = re.search(r'https://transfer\.example\.org(/u/[^"]+)"', html).group(1)
    rc = TestClient(app, base_url="http://192.0.2.10")
    r = rc.get(path)
    assert "Bitte hochladen" in r.text
    assert "nur von Anna Admin geöffnet werden" in r.text and "vom Empfänger" not in r.text
    content = os.urandom(CHUNK * 2 + 7)
    up = upload(rc, f"{path}/uploads", "scan.pdf", content)
    r = post(rc, path, {"name": "Finn", "email": "finn@example.com", "message": "Hier die Unterlagen",
                        "upload_ids": up})
    assert "Vielen Dank" in r.text
    assert rc.get(path).status_code == 404  # einmalig
    pkg = db.one("SELECT * FROM packages WHERE kind='inbound'")
    assert pkg["encrypted"] == 1 and pkg["body"] == ""
    r = client.get(f"/inbox/{pkg['id']}")
    assert "Entsperren" in r.text
    r = post(client, f"/inbox/{pkg['id']}/unlock", {"password": "falsch"})
    assert "falsch" in r.text
    r = post(client, f"/inbox/{pkg['id']}/unlock", {"password": "AnfragePasswort9"})
    assert "Hier die Unterlagen" in r.text
    fid = db.one("SELECT id FROM files WHERE package_id=?", pkg["id"])["id"]
    assert client.get(f"/inbox/{pkg['id']}/file/{fid}").content == content


def test_users_and_2fa(client):
    import pyotp
    r = post(client, "/admin/users", {"name": "Ben Nutzer", "email": "ben@example.org"})
    assert "eingeladen" in r.text
    _, html = last_mail_to("ben@example.org")
    path = re.search(r'https://transfer\.example\.org(/set-password/[^"]+)"', html).group(1)
    bc = TestClient(app, base_url="http://192.0.2.10")
    r = post(bc, path, {"password": "BenPasswort123", "password2": "BenPasswort123"})
    assert "gespeichert" in r.text
    r = post(bc, "/login", {"email": "ben@example.org", "password": "BenPasswort123"})
    assert "Hallo Ben Nutzer" in r.text
    assert bc.get("/admin/users").status_code == 403
    bc.get("/profile/2fa")
    secret = db.one("SELECT totp_secret FROM users WHERE email='ben@example.org'")["totp_secret"]
    r = post(bc, "/profile/2fa/enable", {"code": pyotp.TOTP(secret).now()})
    assert "jetzt aktiv" in r.text
    bc2 = TestClient(app, base_url="http://192.0.2.10")
    r = post(bc2, "/login", {"email": "ben@example.org", "password": "BenPasswort123"})
    assert "Zwei-Faktor" in r.text
    assert bc2.get("/", follow_redirects=False).status_code == 303
    r = post(bc2, "/login/2fa", {"code": "000000"})
    assert "ungültig" in r.text
    r = post(bc2, "/login/2fa", {"code": pyotp.TOTP(secret).now()})
    assert "Hallo Ben" in r.text
    # Ben sieht Annas Sendungen nicht
    pid = db.one("SELECT package_id FROM recipients WHERE email='eva@example.com'")["package_id"]
    assert bc2.get(f"/sent/{pid}").status_code == 404
    r = post(client, "/login", {"email": "ben@example.org", "password": "falsch"})
    assert "falsch" in r.text


def test_branding_and_settings(client):
    r = post(client, "/admin/branding", {"brand_name": "dateitresor", "brand_domain": "", "brand_color": "#aa0000",
                                         "brand_accent": "#00aa00", "brand_tagline": "Test", "org_name": "X"})
    assert "gespeichert" in r.text
    logo = client.get("/brand/logo").text
    assert "dateitresor" in logo and "#aa0000" in logo
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    r = client.post("/admin/branding", data={"csrf": csrf(client), "brand_name": "dateitresor", "brand_color": "#aa0000",
                                             "brand_accent": "#00aa00"}, files={"logo": ("logo.png", png, "image/png")})
    assert client.get("/brand/logo").content == png
    r = post(client, "/admin/settings/mail", {"mail_backend": "graph", "graph_tenant_id": "t", "graph_client_id": "c",
                                               "graph_client_secret": "geheim", "save_to_sent": "1"})
    assert "gespeichert" in r.text, r.text[:3000]
    assert settings.get("graph_client_secret") == "geheim"
    raw = db.one("SELECT value FROM settings WHERE key='graph_client_secret'")["value"]
    assert raw.startswith("enc:") and "geheim" not in raw
    post(client, "/admin/settings/mail", {"mail_backend": "graph", "graph_tenant_id": "t", "graph_client_id": "c",
                                          "graph_client_secret": ""})
    assert settings.get("graph_client_secret") == "geheim"
    r = post(client, "/admin/settings-server", {"tls_mode": "proxy", "public_url": "https://files.example.net"},
             follow_redirects=False)
    assert r.headers["location"].startswith("https://files.example.net/admin/settings")
    assert settings.base_url() == "https://files.example.net"
    assert ":80 {" in (cfg().caddy_dir / "Caddyfile").read_text()
    post(client, "/admin/settings-server", {"tls_mode": "auto", "domain": "transfer.example.org"},
         follow_redirects=False)
    assert "transfer.example.org {" in (cfg().caddy_dir / "Caddyfile").read_text()


def test_expiry_cleanup(client):
    pid = db.one("SELECT package_id FROM recipients WHERE email='bob@example.com'")["package_id"]
    db.run("UPDATE packages SET expires_at=? WHERE id=?", db.now() - 1, pid)
    services.cleanup()
    assert not (cfg().files_dir / str(pid)).exists()
    path = "/d/" + db.one("SELECT token FROM recipients WHERE email='bob@example.com'")["token"]
    assert TestClient(app).get(path).status_code == 404
    assert "abgelaufen" in client.get(f"/sent/{pid}").text


def test_test_mail(client):
    """„Testmail senden“ darf nicht von /admin/settings/{section} abgefangen werden."""
    r = post(client, "/admin/settings/test-mail", {"to": "pruefung@example.org"})
    assert r.status_code == 200 and "Unbekannter Bereich" not in r.text
    assert "Testmail an pruefung@example.org wurde versendet" in r.text
    m, html = last_mail_to("pruefung@example.org")
    assert "Es funktioniert" in html and settings.get("mail_test_ok") is True


def test_no_shadowed_routes():
    """Keine feste Adresse darf hinter einer früheren Adresse mit Platzhalter verschwinden."""
    from ees.routes import admin, auth, portal, setup, user
    rs = [r for rt in (setup.router, auth.router, user.router, admin.router, portal.router) for r in rt.routes]
    hidden = [(r.path, e.path) for i, r in enumerate(rs) for e in rs[:i]
              if e.methods & r.methods and "{" in e.path and e.path != r.path and e.path_regex.match(r.path)]
    assert not hidden, hidden


# ---------------------------------------------------------------- Regressionstests (Prüfung 1.2.3)

def test_sent_search(client):
    for q in ("Vertrag", "te%st_", "x" * 500):
        r = client.get("/sent", params={"q": q})
        assert r.status_code == 200, q
    assert "Vertrag" in client.get("/sent", params={"q": "Vertrag"}).text
    assert client.get("/sent", params={"q": "x", "all": "1"}).status_code == 200


def test_unlock_unencrypted_and_foreign_ids(client):
    pid = db.one("SELECT package_id FROM recipients WHERE email='dora@example.com'")["package_id"]
    r = post(client, f"/sent/{pid}/unlock", {"password": "egal"})
    assert r.status_code == 200 and "nicht mit einem Passwort" in r.text
    r = post(client, f"/sent/{pid}/resend/999999")
    assert r.status_code == 200 and "nicht gefunden" in r.text
    rc = TestClient(app, base_url="http://192.0.2.10")
    assert post(rc, "/d/%00/logout").status_code == 404
    assert post(rc, "/d/unbekannt/logout").status_code == 404


def test_inbound_readable_after_request_expiry(client):
    post(client, "/requests", {"title": "Ablauf", "recipient_email": "gina@example.com", "expiry_days": "2",
                               "password": "AnfragePasswort9", "lang": "de"})
    _, html = last_mail_to("gina@example.com")
    path = re.search(r'https://transfer\.example\.org(/u/[^"]+)"', html).group(1)
    rc = TestClient(app, base_url="http://192.0.2.10")
    rc.get(path)
    up = upload(rc, f"{path}/uploads", "a.txt", b"Inhalt nach Ablauf")
    post(rc, path, {"name": "Gina", "email": "gina@example.com", "message": "Bitte lesen", "upload_ids": up})
    req = db.one("SELECT * FROM upload_requests WHERE title='Ablauf'")
    db.run("UPDATE upload_requests SET expires_at=?, status='active' WHERE id=?", db.now() - services.UPLOAD_GRACE_SECONDS - 1, req["id"])
    services.cleanup()
    assert db.one("SELECT wrapped_priv FROM upload_requests WHERE id=?", req["id"])["wrapped_priv"]
    pkg = db.one("SELECT id FROM packages WHERE request_id=?", req["id"])
    r = post(client, f"/inbox/{pkg['id']}/unlock", {"password": "AnfragePasswort9"})
    assert "Bitte lesen" in r.text
    # erst wenn keine aktive Sendung mehr dazugehört, wird der Schlüssel gelöscht
    db.run("UPDATE packages SET expires_at=? WHERE id=?", db.now() - 1, pkg["id"])
    services.cleanup()
    assert db.one("SELECT wrapped_priv FROM upload_requests WHERE id=?", req["id"])["wrapped_priv"] is None


def _new_request(c, title, **extra):
    data = {"title": title, "recipient_email": "", "expiry_days": "5", "lang": "de"}
    data.update(extra)
    r = post(c, "/requests", data)
    assert "Upload-Link erstellt" in r.text, r.text[:300]
    return db.one("SELECT * FROM upload_requests WHERE title=? ORDER BY id DESC", title)


def test_delete_upload_request_without_files(client):
    req = _new_request(client, "Löschtest leer")
    rc = TestClient(app, base_url="http://192.0.2.10")
    # angefangener Upload der Gegenseite
    r = rc.post(f"/u/{req['token']}/uploads", json={"name": "halb.bin", "size": 10},
                headers={"X-CSRF-Token": csrf(rc)})
    assert r.status_code == 200
    uid = r.json()["id"]
    from ees import storage
    assert db.one("SELECT 1 FROM uploads WHERE id=?", uid) and storage.upload_path(uid).exists()
    assert "Löschtest leer" in client.get("/requests").text
    r = post(client, f"/requests/{req['id']}/delete")
    assert "wurde gelöscht" in r.text and "Löschtest leer" not in r.text
    assert db.one("SELECT 1 FROM upload_requests WHERE id=?", req["id"]) is None
    assert db.one("SELECT 1 FROM uploads WHERE id=?", uid) is None
    assert not storage.upload_path(uid).exists()
    assert rc.get(f"/u/{req['token']}").status_code == 404
    r = rc.put(f"/u/{req['token']}/uploads/{uid}?offset=0", content=b"x" * 10, headers={"X-CSRF-Token": csrf(rc)})
    assert r.status_code == 404
    # zweites Löschen: freundlicher Hinweis statt Fehler
    r = post(client, f"/requests/{req['id']}/delete")
    assert r.status_code == 200 and "gibt es nicht" in r.text


def test_delete_upload_request_keeps_received_files(client):
    req = _new_request(client, "Löschtest Dateien", password="AnfragePasswort9", multi_use="1")
    path = f"/u/{req['token']}"
    rc = TestClient(app, base_url="http://192.0.2.10")
    rc.get(path)
    up = upload(rc, f"{path}/uploads", "beleg.txt", b"Beleginhalt")
    r = post(rc, path, {"name": "Hans", "email": "hans@example.com", "message": "Beleg anbei", "upload_ids": up})
    assert "Vielen Dank" in r.text
    pkg = db.one("SELECT id FROM packages WHERE request_id=?", req["id"])
    r = post(client, f"/requests/{req['id']}/delete")
    assert "Bereits empfangene Dateien bleiben im Eingang" in r.text and "Löschtest Dateien" not in r.text.split("Bisherige Anfragen")[1]
    row = db.one("SELECT * FROM upload_requests WHERE id=?", req["id"])
    assert row["status"] == "deleted" and row["message"] == "" and row["wrapped_priv"]
    assert rc.get(path).status_code == 404
    # die empfangene Sendung bleibt les- und entschlüsselbar
    assert "Löschtest Dateien" in client.get("/inbox").text
    r = post(client, f"/inbox/{pkg['id']}/unlock", {"password": "AnfragePasswort9"})
    assert "Beleg anbei" in r.text
    fid = db.one("SELECT id FROM files WHERE package_id=?", pkg["id"])["id"]
    assert client.get(f"/inbox/{pkg['id']}/file/{fid}").content == b"Beleginhalt"
    services.cleanup()
    assert db.one("SELECT status FROM upload_requests WHERE id=?", req["id"])["status"] == "deleted"
    # nach endgültigem Entfernen der Sendung verschwindet auch der Rest der Anfrage
    post(client, f"/inbox/{pkg['id']}/delete")
    post(client, f"/inbox/{pkg['id']}/purge")
    assert db.one("SELECT 1 FROM packages WHERE id=?", pkg["id"]) is None
    services.cleanup()
    assert db.one("SELECT 1 FROM upload_requests WHERE id=?", req["id"]) is None


def test_delete_upload_request_only_own(client):
    other = db.run("INSERT INTO users(email, name, created_at) VALUES ('fremd-anfrage@example.org', 'Fremd', ?)",
                   db.now())
    rid = db.run("INSERT INTO upload_requests(owner_id, token, title, expires_at, created_at) VALUES (?,?,?,?,?)",
                 other, "fremdtoken-loeschen-123", "Fremde Anfrage", db.now() + 86400, db.now())
    r = post(client, f"/requests/{rid}/delete")
    assert "gibt es nicht" in r.text
    assert db.one("SELECT status FROM upload_requests WHERE id=?", rid)["status"] == "active"
    post(client, "/requests/delete-finished")
    assert db.one("SELECT status FROM upload_requests WHERE id=?", rid)["status"] == "active"
    # ohne CSRF-Token passiert nichts
    r = client.post(f"/requests/{rid}/delete", data={})
    assert r.status_code == 400
    db.run("DELETE FROM users WHERE id=?", other)
    assert db.one("SELECT 1 FROM upload_requests WHERE id=?", rid) is None


def test_delete_finished_upload_requests(client):
    keep = _new_request(client, "Bleibt aktiv")
    closed = _new_request(client, "Wird geschlossen")
    expired = _new_request(client, "Ist abgelaufen")
    used = _new_request(client, "Einmal genutzt")
    post(client, f"/requests/{closed['id']}/close")
    db.run("UPDATE upload_requests SET expires_at=? WHERE id=?", db.now() - 5, expired["id"])
    db.run("UPDATE upload_requests SET used_count=1 WHERE id=?", used["id"])
    page = client.get("/requests").text
    assert "Beendete Anfragen löschen" in page
    assert "erledigt" in page and "geschlossen" in page and "abgelaufen" in page
    uid = 1
    n_before = sum(1 for r in db.all_("SELECT * FROM upload_requests WHERE owner_id=? AND status<>'deleted'", uid)
                   if r["status"] != "active" or r["expires_at"] < db.now()
                   or (not r["multi_use"] and r["used_count"] > 0))
    r = post(client, "/requests/delete-finished")
    assert f"{n_before} beendete Upload-Anfrage" in r.text
    left = {r["id"] for r in db.all_("SELECT id FROM upload_requests WHERE owner_id=? AND status<>'deleted'", uid)}
    assert keep["id"] in left
    assert not {closed["id"], expired["id"], used["id"]} & left
    page = client.get("/requests").text
    assert "Beendete Anfragen löschen" not in page
    r = post(client, "/requests/delete-finished")
    assert "keine beendeten Anfragen" in r.text
    assert client.get(f"/u/{keep['token']}").status_code == 200


def test_2fa_secret_stable(client):
    if db.one("SELECT totp_enabled FROM users WHERE id=1")["totp_enabled"]:
        pytest.skip("2FA bereits aktiv")
    client.get("/profile/2fa")
    s1 = db.one("SELECT totp_secret FROM users WHERE id=1")["totp_secret"]
    client.get("/profile/2fa")
    assert db.one("SELECT totp_secret FROM users WHERE id=1")["totp_secret"] == s1
    client.get("/profile/2fa", params={"new": "1"})
    assert db.one("SELECT totp_secret FROM users WHERE id=1")["totp_secret"] != s1


def test_flash_cookie_size():
    from starlette.responses import Response
    from ees.web import flash
    r = flash(Response(), "Fehler – " * 2000, "error")
    assert len(r.headers["set-cookie"]) < 4000


def test_graph_token_refresh_and_diagnosis(monkeypatch):
    import base64
    import json
    import httpx
    from ees import mailer

    def jwt(roles):
        return "h." + base64.urlsafe_b64encode(json.dumps({"roles": roles}).encode()).decode().rstrip("=") + ".s"

    def run(token_roles, codes):
        toks, codes, calls = list(token_roles), list(codes), []

        def fake(url, **kw):
            calls.append(url)
            if "oauth2" in url:
                return httpx.Response(200, json={"access_token": jwt(toks.pop(0)), "expires_in": 3600})
            assert url.endswith("/users/max@beispiel-firma.de/sendMail")
            c = codes.pop(0)
            return httpx.Response(c, json={} if c == 202 else {"error": {"code": "ErrorAccessDenied",
                                                                       "message": "Access is denied."}})
        monkeypatch.setattr(mailer.httpx, "post", fake)
        mailer._token.update(value=None, exp=0.0, key=None)
        s = {"graph_tenant_id": "t", "graph_client_id": "c", "graph_client_secret": "x", "save_to_sent": True}
        m = mailer.Mail(sender_email="max@beispiel-firma.de", sender_name="Max", to="k@example.com",
                        subject="S", title="T", paragraphs=["x"])
        try:
            mailer._send_graph(s, m, "<p>x</p>")
            return None, calls
        except mailer.MailError as e:
            return str(e), calls

    err, calls = run([[], ["Mail.Send"]], [403, 202])  # altes Token ohne Berechtigung -> neu anmelden
    assert err is None and sum("oauth2" in u for u in calls) == 2
    err, _ = run([[], []], [403, 403])
    assert "Anwendung" in err and "Delegiert" in err
    err, _ = run([["Mail.Send"], ["Mail.Send"]], [403, 403])
    assert "Application Access Policy" in err and "max@beispiel-firma.de" in err
    mailer._token.update(value=None, exp=0.0, key=None)


def test_settings_bounds(client):
    post(client, "/admin/settings/defaults", {"default_expiry_days": "0", "max_expiry_days": "0",
                                              "default_max_downloads": "0", "max_upload_gb": "1",
                                              "min_password_length": "8", "max_failed_attempts": "5",
                                              "inbound_retention_days": "0"})
    assert settings.get("max_expiry_days") >= 1 and settings.get("inbound_retention_days") >= 1
    post(client, "/admin/settings/defaults", {"default_expiry_days": "14", "max_expiry_days": "30",
                                              "default_max_downloads": "0", "max_upload_gb": "20",
                                              "min_password_length": "10", "max_failed_attempts": "5",
                                              "inbound_retention_days": "30"})


def test_upload_busy_and_scan_before_send(client, monkeypatch):
    from ees import clamav
    from ees.routes import uploads as up_routes
    r = client.post("/api/uploads", json={"name": "v.txt", "size": 3}, headers={"X-CSRF-Token": csrf(client)})
    uid = r.json()["id"]
    up_routes._busy.add(uid)
    try:
        r = client.put(f"/api/uploads/{uid}?offset=0", content=b"abc", headers={"X-CSRF-Token": csrf(client)})
        assert r.status_code == 409 and r.json()["busy"] is True
    finally:
        up_routes._busy.discard(uid)
    assert client.put(f"/api/uploads/{uid}?offset=0", content=b"abc",
                      headers={"X-CSRF-Token": csrf(client)}).status_code == 200
    # Prüfung war nicht abgeschlossen (z. B. Verbindungsabbruch) -> wird vor dem Versand nachgeholt
    monkeypatch.setattr(services, "should_scan", lambda kind: True)
    monkeypatch.setattr(clamav, "scan_stream",
                        lambda chunks: ("infected", "Eicar-Test") if b"".join(chunks) == b"abc" else ("clean", ""))
    ok = upload(client, "/api/uploads", "ok.txt", b"ok")
    r = post(client, "/compose", {"mode": "transfer", "recipients": "hans@example.com",
                                  "upload_ids": f"{ok},{uid}", "expiry_days": "3"})
    assert "Schadsoftware" in r.text
    assert db.one("SELECT 1 FROM uploads WHERE id=?", ok)  # andere Datei bleibt erhalten


def test_scan_size_limit(client, monkeypatch):
    from ees import clamav
    called = []
    monkeypatch.setattr(services, "SCAN_LIMIT", 10)
    monkeypatch.setattr(clamav, "scan_stream", lambda chunks: called.append(1) or ("clean", ""))
    uid = upload(client, "/api/uploads", "gross.bin", b"x" * 11)
    assert services.scan_upload(uid) == ("error", "Datei zu groß für die Virenprüfung (über 2 GB)") and not called


def test_checklist_not_needed(client):
    from ees.routes.admin import checklist

    def item(key):
        return [c for c in checklist(settings.get_all()) if c["key"] == key][0]
    settings.set_many({"imprint_url": "", "privacy_url": ""})
    assert not item("legal")["done"] and not item("legal")["skipped"]
    r = post(client, "/admin/checklist/legal", {"skip": "1"})
    assert "nicht benötigt" in r.text and item("legal")["skipped"]
    post(client, "/admin/checklist/legal", {"skip": "0"})
    assert not item("legal")["skipped"]
    assert "erforderlich" in post(client, "/admin/checklist/mail", {"skip": "1"}).text
    # Auswahlfeld im Branding
    post(client, "/admin/branding", {"brand_name": "dateitresor", "skip_legal": "1"})
    assert settings.get("skip_legal") is True
    # 2FA: nicht benötigt -> kein Hinweis auf der Startseite
    if not db.one("SELECT totp_enabled FROM users WHERE id=1")["totp_enabled"]:
        post(client, "/admin/settings/security", {"twofa_policy": "optional", "session_hours": "12",
                                                  "storage_warn_percent": "85"})
        assert "Zwei-Faktor-Anmeldung</a>" in client.get("/").text
        post(client, "/admin/settings/security", {"twofa_policy": "off", "session_hours": "12",
                                                  "storage_warn_percent": "85"})
        assert "Zwei-Faktor-Anmeldung</a>" not in client.get("/").text and item("twofa")["skipped"]
    post(client, "/admin/settings/security", {"twofa_policy": "required", "session_hours": "12",
                                              "storage_warn_percent": "85"})
    assert settings.get("enforce_2fa") is True and settings.get("skip_twofa") is False
    settings.set_many({"enforce_2fa": False, "skip_legal": False})  # Admin ohne 2FA würde sonst zur Einrichtung geleitet


def test_ui_wording_and_counts(client):
    # Übersicht/System: nur eigene Sendungen zählen, Eingang getrennt
    st = services.package_stats()
    out = db.one("SELECT COUNT(*) AS n FROM packages WHERE status='active' AND kind IN ('transfer','secure')")["n"]
    inn = db.one("SELECT COUNT(*) AS n FROM packages WHERE status='active' AND kind IN ('inbound','reply')")["n"]
    assert inn > 0 and st["active"] == out and st["inbox_active"] == inn
    r = client.get("/admin/system")
    assert f"Versendet, aktiv: {out}" in r.text and f"Im Eingang: {inn}" in r.text
    # Benutzer: einzelne Schaltflächen, keine Selbst-Löschung
    r = client.get("/admin/users")
    assert 'name="action" value="invite"' in r.text and "Ausführen" not in r.text
    assert r.text.count('value="delete"') == db.one("SELECT COUNT(*) AS n FROM users WHERE id<>1")["n"]
    # Virenscanner nicht installiert: Optionen gesperrt, Einstellung bleibt erhalten
    old = cfg().clamav_installed
    try:
        cfg().clamav_installed = False
        settings.set_many({"clamav_enabled": True})
        r = client.get("/admin/settings?tab=security")
        assert "Derzeit werden keine Dateien geprüft" in r.text and 'type="hidden" name="clamav_enabled"' in r.text
    finally:
        cfg().clamav_installed = old
    # Einstellungen: Fehlversuche eindeutig beschriftet
    r = client.get("/admin/settings?tab=defaults")
    assert "Falsche Passworteingaben des Empfängers" in r.text
    # Dateien senden: Download-Passwort kopierbar
    assert 'data-copy="apw"' in client.get("/compose?mode=transfer").text



def test_sent_items_copy(client, monkeypatch):
    """Benachrichtigungen werden im Postfach des Absenders unter „Gesendete Elemente“ abgelegt."""
    import httpx
    from ees import mailer
    sent = []
    real_send = mailer.send
    monkeypatch.setattr(mailer, "send", lambda m: (sent.append(m), real_send(m))[1])
    post(client, "/compose", {"mode": "transfer", "recipients": "ablage@example.com", "subject": "Ablage",
                              "body": "x", "upload_ids": upload(client, "/api/uploads", "a.txt", b"abc"),
                              "expiry_days": "3", "lang": "de"})
    post(client, "/requests", {"title": "Ablage-Anfrage", "recipient_email": "ablage2@example.com",
                               "expiry_days": "3", "password": "AnfragePasswort9", "lang": "de"})
    mine = [m for m in sent if m.to in ("ablage@example.com", "ablage2@example.com")]
    assert len(mine) == 2 and all(m.save_to_sent and m.sender_email == "anna@example.org" for m in mine)
    # Microsoft 365: Graph bekommt saveToSentItems=true im Namen des Absenders
    calls = []

    def fake(url, **kw):
        if "oauth2" in url:
            return httpx.Response(200, json={"access_token": "h.e30.s", "expires_in": 3600})
        calls.append((url, kw["json"]))
        return httpx.Response(202)
    monkeypatch.setattr(mailer.httpx, "post", fake)
    mailer._token.update(value=None, exp=0.0, key=None)
    s = {"graph_tenant_id": "t", "graph_client_id": "c", "graph_client_secret": "x", "save_to_sent": True}
    mailer._send_graph(s, mine[0], "<p>x</p>")
    mailer._send_graph({**s, "save_to_sent": False}, mine[0], "<p>x</p>")
    assert calls[0][0].endswith("/users/anna@example.org/sendMail") and calls[0][1]["saveToSentItems"] is True
    assert calls[1][1]["saveToSentItems"] is False
    mailer._token.update(value=None, exp=0.0, key=None)


def test_contacts_import(client):
    from tests.test_contacts_import import OUTLOOK_DE, VCARD_OUTLOOK
    db.run("INSERT INTO contacts(owner_id, name, email, company) VALUES (1,'','erika@beispiel.de','Alt AG') "
           "ON CONFLICT DO NOTHING")
    files = [("files", ("Kontakte.CSV", OUTLOOK_DE.encode("cp1252"), "text/csv")),
             ("files", ("Jürgen.vcf", VCARD_OUTLOOK.encode("cp1252"), "text/vcard"))]
    r = post(client, "/contacts/import", files=files)
    assert "Import abgeschlossen: 4 neue Kontakte übernommen, 1 vorhandene ergänzt" in r.text
    row = db.one("SELECT * FROM contacts WHERE owner_id=1 AND email='erika@beispiel.de'")
    assert row["name"] == "Erika Maria Beispiel" and row["company"] == "Alt AG"  # nur ergänzt
    assert db.one("SELECT name FROM contacts WHERE owner_id=1 AND email='mueller.privat@example.de'")["name"] == \
        "Jürgen Müller"
    # erneut, jetzt mit Überschreiben
    r = post(client, "/contacts/import", {"overwrite": "1"}, files=files)
    assert "1 aktualisiert" in r.text and "4 waren bereits vorhanden" in r.text
    assert db.one("SELECT company FROM contacts WHERE owner_id=1 AND email='erika@beispiel.de'")["company"] == \
        "Beispiel AG"
    # Fehlerfälle
    r = post(client, "/contacts/import", files=[("files", ("k.xlsx", b"PK\x03\x04abc", "application/octet-stream"))])
    assert "Excel-Datei" in r.text
    r = post(client, "/contacts/import", files=[("files", ("k.csv", b"Name;Telefon\nA;1\n", "text/csv"))])
    assert "keine E-Mail-Adressen gefunden" in r.text
    # ohne CSRF abgewiesen, fremde Benutzer unberührt
    assert client.post("/contacts/import", files=files).status_code in (400, 403)
    assert "Kontakte aus Outlook oder einer Datei importieren" in client.get("/contacts").text


def test_mail_design_outlook(client, monkeypatch):
    """Mail wie die Oberfläche: Logo eingebettet (cid), Outlook-Schaltfläche (VML), feste Breite, Segoe UI."""
    import base64
    import httpx
    from ees import mailer
    from ees.mailicon import globe_png, image_size
    settings.set_many({"brand_logo": ""})
    m = mailer.Mail(sender_email="anna@example.org", sender_name="Anna", to="k@example.com", subject="S",
                    title="Anna hat Ihnen Dateien gesendet", paragraphs=["Intro"], message="Zeile 1\nZeile 2",
                    message_label="Nachricht", button=("Dateien herunterladen", "https://transfer.example.org/d/x"),
                    link_hint="Falls …", footer="Fuß 1\nFuß 2")
    html, text = mailer.render(m)
    assert "Fuß 1<br>Fuß 2" in html
    # Outlook: runde Schaltfläche per VML (Breite nach Textlänge), Zelle ohne eckigen Hintergrund; zentriert
    assert '<v:roundrect' in html and 'height:38px;v-text-anchor:middle;width:212px;' in html and 'arcsize="16%"' in html
    assert '<!--[if !mso]><!-->' in html and '<span style="color:#ffffff;' in html and "mso-padding-alt" not in html
    assert 'class="title" align="center" style="margin:0;text-align:center;' in html
    assert 'class="btn" align="center"' in html
    assert 'href="https://transfer.example.org/d/x"' in html and "font-size:16px;line-height:22px" in html
    assert '<table role="presentation" width="600"' in html and "'Segoe UI'" in html
    assert "src=\"cid:icon@ees\"" in html and [c for c, _, _ in m.images] == ["icon@ees"]
    assert image_size(m.images[0][2]) == (88, 88) and globe_png(settings.get("brand_color"), settings.get("brand_accent"), 88) == m.images[0][2]
    assert "Zeile 1<br>Zeile 2" in html
    assert text.count("https://transfer.example.org/d/x") == 2 and "<" not in text
    mime = mailer._build_mime(m, html, text)
    parts = {p.get_content_type(): p for p in mime.walk()}
    assert "multipart/related" in parts and parts["image/png"]["Content-ID"] == "<icon@ees>"
    # Microsoft 365: Logo als eingebetteter Anhang
    sent = []
    monkeypatch.setattr(mailer.httpx, "post", lambda url, **kw: (
        httpx.Response(200, json={"access_token": "h.e30.s", "expires_in": 3600}) if "oauth2" in url
        else (sent.append(kw["json"]), httpx.Response(202))[1]))
    mailer._token.update(value=None, exp=0.0, key=None)
    mailer._send_graph({"graph_tenant_id": "t", "graph_client_id": "c", "graph_client_secret": "x",
                        "save_to_sent": True}, m, html)
    att = sent[0]["message"]["attachments"][0]
    assert att["isInline"] is True and att["contentId"] == "icon@ees" and base64.b64decode(att["contentBytes"])[:4] == b"\x89PNG"
    mailer._token.update(value=None, exp=0.0, key=None)
    # eigenes PNG-Logo: eingebettet mit Größenangaben (Outlook braucht width/height)
    png = mailer.mailicon._png(400, 100, bytearray(400 * 100 * 4))
    (cfg().branding_dir / "brand_logo.png").write_bytes(png)
    settings.set_many({"brand_logo": "brand_logo.png"})
    html, _ = mailer.render(m)
    assert 'src="cid:logo@ees" alt=' in html and 'width="208" height="52"' in html
    # Vorschau im Branding (nur Admin, in eigener Seite einbettbar)
    r = client.get("/admin/branding/mail-preview")
    assert r.status_code == 200 and "data:image/png;base64," in r.text and "cid:" not in r.text
    assert r.headers["x-frame-options"] == "SAMEORIGIN" and "sandbox" in r.headers["content-security-policy"]
    assert 'src="/admin/branding/mail-preview"' in client.get("/admin/branding").text
    assert TestClient(app, base_url="http://192.0.2.10").get("/admin/branding/mail-preview",
                                                             follow_redirects=False).status_code in (303, 401, 403)
    settings.set_many({"brand_logo": ""})


def test_purge_deleted_entries(client):
    """Gelöschte/abgelaufene Einträge lassen sich einzeln, alle auf einmal oder automatisch entfernen."""
    def make(subject):
        post(client, "/compose", {"mode": "transfer", "recipients": "weg@example.com", "subject": subject, "body": "x",
                                  "upload_ids": upload(client, "/api/uploads", "w.txt", b"abc"),
                                  "expiry_days": "3", "lang": "de"})
        return db.one("SELECT id FROM packages WHERE subject=?", subject)["id"]
    a, b, c = make("Weg-A"), make("Weg-B"), make("Weg-C")
    # aktive Sendung lässt sich nicht entfernen
    post(client, f"/sent/{a}/purge")
    assert db.one("SELECT id FROM packages WHERE id=?", a)
    for pid in (a, b):
        post(client, f"/sent/{pid}/delete")
    r = client.get(f"/sent/{a}")
    assert "Eintrag endgültig entfernen" in r.text and f'action="/sent/{a}/purge"' in r.text
    assert "gelöschte bzw. abgelaufene Einträge" in client.get("/").text
    assert 'action="/sent/purge"' in client.get("/sent").text
    # einzeln
    r = post(client, f"/sent/{a}/purge", follow_redirects=False)
    assert r.status_code in (302, 303) and not db.one("SELECT id FROM packages WHERE id=?", a)
    assert not db.one("SELECT id FROM recipients WHERE package_id=?", a)
    assert not db.one("SELECT id FROM events WHERE package_id=?", a)
    # alle eigenen inaktiven auf einmal (die aktive bleibt)
    post(client, "/sent/purge")
    assert not db.one("SELECT 1 FROM packages WHERE owner_id=1 AND status<>'active' AND kind IN ('transfer','secure')")
    assert db.one("SELECT status FROM packages WHERE id=?", c)["status"] == "active"
    assert 'action="/sent/purge"' not in client.get("/sent").text
    # automatisch nach Ablauf der eingestellten Frist
    post(client, f"/sent/{c}/delete")
    db.run("UPDATE packages SET deleted_at=? WHERE id=?", db.now() - 40 * 86400, c)
    settings.set_many({"deleted_retention_days": 0})
    services.cleanup()
    assert db.one("SELECT id FROM packages WHERE id=?", c)
    settings.set_many({"deleted_retention_days": 30})
    try:
        services.cleanup()
        assert not db.one("SELECT id FROM packages WHERE id=?", c)
    finally:
        settings.set_many({"deleted_retention_days": 0})
    r = client.get("/admin/settings?tab=defaults")
    assert 'name="deleted_retention_days"' in r.text
