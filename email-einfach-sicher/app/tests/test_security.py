"""Angriffstests: jede Prüfung entspricht einer bekannten Schwachstellenklasse."""
import re

import pytest
from fastapi.testclient import TestClient

from ees import caddy, db, settings
from ees.config import cfg
from ees.main import app
from ees.security import hash_password

from .test_flow import last_mail_to, post, upload

PW = "SicheresPasswort9"


@pytest.fixture(scope="module")
def sec(tmpdir_root):
    with TestClient(app, base_url="https://transfer.example.org") as c:
        if not db.one("SELECT id FROM users WHERE email='sec@example.org'"):
            db.run("INSERT INTO users(email, name, pw_hash, is_admin, created_at) VALUES (?,?,?,1,?)",
                   "sec@example.org", "Sec Admin", hash_password(PW), db.now())
        r = post(c, "/login", {"email": "sec@example.org", "password": PW, "next": "/"}, follow_redirects=False)
        assert r.status_code == 303
        yield c


@pytest.mark.parametrize("nxt", ["//evil.example", "/\\evil.example", "https://evil.example", "/\t/evil.example",
                                 "javascript:alert(1)"])
def test_no_open_redirect(sec, nxt):
    with TestClient(app, base_url="https://transfer.example.org") as c:
        r = post(c, "/login", {"email": "sec@example.org", "password": PW, "next": nxt}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"


def test_security_headers(sec):
    r = sec.get("/")
    h = r.headers
    assert "script-src 'self'" in h["content-security-policy"] and h["x-frame-options"] == "DENY"
    assert h["x-content-type-options"] == "nosniff" and "max-age" in h["strict-transport-security"]
    sess = sec.cookies.get("cm_session")
    assert sess


def test_login_cookie_flags(sec):
    with TestClient(app, base_url="https://transfer.example.org") as c:
        r = post(c, "/login", {"email": "sec@example.org", "password": PW}, follow_redirects=False)
        sc = [v for k, v in r.headers.multi_items() if k == "set-cookie" and v.startswith("cm_session=")][0]
        assert "HttpOnly" in sc and "Secure" in sc and "SameSite=lax" in sc


def test_csrf_unicode_does_not_crash(sec):
    r = sec.post("/profile", data={"name": "x", "csrf": "äöü-ungültig"})
    assert r.status_code == 400


def test_setup_closed_after_install(tmpdir_root):
    with TestClient(app, base_url="http://192.0.2.10") as c:
        r = post(c, "/setup/admin", {"setup_code": "SETUP-123", "name": "X", "email": "x@evil.example",
                                     "password": "GeheimesPasswort1", "password2": "GeheimesPasswort1"},
                 follow_redirects=False)
        assert r.status_code == 303 and not db.one("SELECT id FROM users WHERE email='x@evil.example'")


def test_admin_pages_forbidden_for_users(tmpdir_root):
    db.run("INSERT OR IGNORE INTO users(email, name, pw_hash, is_admin, created_at) VALUES (?,?,?,0,?)",
           "user@example.org", "Normal", hash_password(PW), db.now())
    with TestClient(app, base_url="https://transfer.example.org") as c:
        post(c, "/login", {"email": "user@example.org", "password": PW})
        for url in ["/admin/users", "/admin/settings", "/admin/branding", "/admin/system", "/admin/backup"]:
            assert c.get(url, follow_redirects=False).status_code in (403, 404), url
        # fremde Sendungen sind nicht sichtbar
        other = db.one("SELECT id FROM packages WHERE owner_id<>(SELECT id FROM users WHERE email='user@example.org')")
        assert c.get(f"/sent/{other['id']}", follow_redirects=False).status_code == 404


def test_branding_rejects_injection(sec):
    before = settings.get("brand_color")
    post(sec, "/admin/branding", {"brand_name": "X", "brand_color": '#"/><sc', "brand_accent": "#14b8a6"})
    assert settings.get("brand_color") == before
    r = post(sec, "/admin/branding", {"brand_name": "X", "imprint_url": "javascript:alert(1)"})
    assert "https://" in r.text and settings.get("imprint_url") == ""
    post(sec, "/admin/branding", {"brand_name": "Testfirma", "brand_color": "#0b6bcb", "brand_accent": "#14b8a6"})


def test_svg_logo_is_sandboxed(sec):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    post(sec, "/admin/branding", {"brand_name": "Testfirma"}, files={"logo": ("logo.svg", svg, "image/svg+xml")})
    r = sec.get("/brand/logo")
    assert r.content == svg and "sandbox" in r.headers["content-security-policy"]
    post(sec, "/admin/branding", {"brand_name": "Testfirma", "remove_logo": "1"})


def test_acme_email_cannot_inject_caddyfile(sec):
    post(sec, "/admin/settings-server", {"tls_mode": "auto", "domain": "transfer.example.org",
                                            "acme_email": "a@b.de\n}\n:9999 {\n respond hi", "public_https_port": "443"})
    assert ":9999" not in (cfg().caddy_dir / "Caddyfile").read_text()
    assert not caddy.valid_email("a@b.de\n}") and caddy.valid_email("admin@example.org")


def test_mail_subject_header_injection(sec):
    u = upload(sec, "/api/uploads", "x.txt", b"x")
    post(sec, "/compose", {"mode": "transfer", "recipients": "hdr@example.com", "upload_ids": u,
                           "subject": "Hallo\r\nBcc: opfer@example.com", "expiry_days": "3"})
    m, _ = last_mail_to("hdr@example.com")
    assert m["Bcc"] is None and "\n" not in m["Subject"]


def test_download_limit_not_bypassed_with_range(sec):
    data = b"A" * 5000
    u = upload(sec, "/api/uploads", "limit.bin", data)
    post(sec, "/compose", {"mode": "transfer", "recipients": "lim@example.com", "upload_ids": u,
                           "max_downloads": "1", "expiry_days": "3"})
    _, html = last_mail_to("lim@example.com")
    path = re.search(r'https://transfer\.example\.org(/d/[^"]+)"', html).group(1)
    rc = TestClient(app, base_url="https://transfer.example.org")
    fid = int(re.search(path + r"/f/(\d+)", rc.get(path).text).group(1))
    # ohne vorherigen Download keine Teil-Anfrage
    assert rc.get(f"{path}/f/{fid}", headers={"Range": "bytes=1-"}).status_code == 403
    assert rc.get(f"{path}/f/{fid}").content == data
    # Fortsetzung kurz danach ist erlaubt (abgebrochener Download)
    assert rc.get(f"{path}/f/{fid}", headers={"Range": "bytes=10-19"}).status_code == 206
    # neuer vollständiger Download ist gesperrt
    assert rc.get(f"{path}/f/{fid}").status_code == 403
    # Fortsetzung, deren gezählter Download älter als 24 h ist, ist gesperrt
    db.run("UPDATE events SET ts=ts-90000 WHERE file_id=? AND type='download'", fid)
    assert rc.get(f"{path}/f/{fid}", headers={"Range": "bytes=1-"}).status_code == 403


def test_portal_token_guessing(tmpdir_root):
    with TestClient(app, base_url="https://transfer.example.org") as c:
        assert c.get("/d/abc").status_code == 404
        assert c.get("/d/../../etc/passwd").status_code == 404
        assert c.get("/u/nichtvorhanden").status_code == 404


def test_upload_api_robust(sec):
    from .test_flow import csrf
    h = {"X-CSRF-Token": csrf(sec)}
    assert sec.post("/api/uploads", content=b"kein json", headers=h).status_code == 400
    assert sec.post("/api/uploads", json=[1, 2], headers=h).status_code == 400
    assert sec.post("/api/uploads", json={"name": "x", "size": -5}, headers=h).status_code == 400
    assert sec.post("/api/uploads", json={"name": "x", "size": 10 ** 15}, headers=h).status_code == 413
    r = sec.post("/api/uploads", json={"name": "../../x", "size": 3}, headers=h)
    uid = r.json()["id"]
    assert sec.put(f"/api/uploads/{uid}?offset=0", content=b"zu viele daten", headers=h).status_code == 409
    assert sec.put("/api/uploads/..%2F..%2Fetc?offset=0", content=b"x", headers=h).status_code in (404, 409)
    assert db.one("SELECT name FROM uploads WHERE id=?", uid)["name"] == "x"


def test_totp_code_not_reusable(tmpdir_root):
    import pyotp
    secret = pyotp.random_base32()
    db.run("INSERT OR IGNORE INTO users(email, name, pw_hash, is_admin, created_at, totp_enabled, totp_secret) "
           "VALUES (?,?,?,0,?,1,?)", "otp@example.org", "Otp", hash_password(PW), db.now(), secret)
    code = pyotp.TOTP(secret).now()
    with TestClient(app, base_url="https://transfer.example.org") as a:
        post(a, "/login", {"email": "otp@example.org", "password": PW})
        r = post(a, "/login/2fa", {"code": code}, follow_redirects=False)
        assert r.status_code == 303
    with TestClient(app, base_url="https://transfer.example.org") as b:
        post(b, "/login", {"email": "otp@example.org", "password": PW})
        r = post(b, "/login/2fa", {"code": code}, follow_redirects=False)
        assert r.status_code == 200 and "ungültig" in r.text


def test_forgot_password_mail_error_hidden(sec, monkeypatch):
    from ees import mailer

    def boom(_m):
        raise mailer.MailError("kaputt")
    monkeypatch.setattr(mailer, "send", boom)
    with TestClient(app, base_url="https://transfer.example.org") as c:
        r = post(c, "/forgot", {"email": "sec@example.org"})
        assert r.status_code == 200


def test_login_limit_counts_only_failures(sec):
    """Viele Mitarbeiter hinter einer Firmen-IP dürfen sich anmelden; Fehlversuche werden gebremst."""
    from ees.security import limiter
    limiter.hits.clear()
    try:
        with TestClient(app, base_url="https://transfer.example.org") as c:
            for _ in range(35):
                r = post(c, "/login", {"email": "sec@example.org", "password": PW}, follow_redirects=False)
                assert r.status_code == 303
            for _ in range(30):
                r = post(c, "/login", {"email": "niemand@example.org", "password": "falsch"})
                assert r.status_code == 200
            r = post(c, "/login", {"email": "sec@example.org", "password": PW}, follow_redirects=False)
            assert r.status_code == 429
    finally:
        limiter.hits.clear()
