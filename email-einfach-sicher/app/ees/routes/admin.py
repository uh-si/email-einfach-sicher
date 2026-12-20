"""Administration: Benutzer, Einstellungen, Branding, System."""
import io
import os
import re
import sqlite3
import tempfile
import zipfile
from urllib.parse import quote
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import __version__, caddy, updatecheck, clamav, db, directory, documents, mailer, services, settings, storage, tlsconf
from ..config import cfg
from ..security import csrf_check
from ..web import form_bool, redirect, render, require_user
from .auth import send_password_mail

router = APIRouter(dependencies=[Depends(csrf_check)])

LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
              ".webp": "image/webp"}
SANDBOX = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"}


# ------------------------------------------------------------------ Benutzer

@router.get("/admin/users")
def users(request: Request):
    require_user(request, admin=True)
    rows = db.all_("SELECT u.*, (SELECT COUNT(*) FROM packages p WHERE p.owner_id=u.id AND p.status='active' "
                   "AND p.kind IN ('transfer','secure')) "
                   "AS n_active FROM users u ORDER BY name")
    return render(request, "admin_users.html", rows=rows)


@router.post("/admin/users")
def users_create(request: Request, name: str = Form(""), email: str = Form(""), is_admin: str = Form("")):
    require_user(request, admin=True)
    email = email.strip().lower()
    if not name.strip() or not services.EMAIL_RE.match(email):
        return redirect("/admin/users", "Bitte Name und gültige E-Mail-Adresse angeben.", "error")
    if db.one("SELECT id FROM users WHERE email=?", email):
        return redirect("/admin/users", "Diese E-Mail-Adresse ist bereits vorhanden.", "error")
    uid = db.run("INSERT INTO users(email, name, is_admin, created_at) VALUES (?,?,?,?)", email, name.strip(),
                 1 if form_bool(is_admin) else 0, db.now())
    try:
        send_password_mail(db.one("SELECT * FROM users WHERE id=?", uid), "invite")
    except mailer.MailError as e:
        return redirect("/admin/users", f"Benutzer angelegt, aber die Einladung konnte nicht versendet werden: {e}",
                        "error")
    return redirect("/admin/users", f"{name} wurde angelegt und per Mail eingeladen.")


# ------------------------------------------------------------------ Benutzer aus dem Active Directory

def _directory_ready(v: dict) -> bool:
    return bool(v["ldap_url"] and v["ldap_bind_user"] and v["ldap_bind_password"] and v["ldap_base_dn"])


@router.get("/admin/users/ad")
def users_ad(request: Request, q: str = ""):
    require_user(request, admin=True)
    v = settings.get_all()
    if not _directory_ready(v):
        return redirect("/admin/settings?tab=directory", "Bitte zuerst die Verbindung zum Active Directory "
                        "einrichten.", "error")
    error, people = "", []
    try:
        people = directory.search(v, q)
    except directory.DirectoryError as e:
        error = str(e)
    existing = {r["email"].lower(): r for r in db.all_("SELECT id, email, name, ad_guid FROM users")}
    return render(request, "admin_users_ad.html", q=q, people=people, error=error, existing=existing,
                  limit=directory.MAX_RESULTS)


@router.post("/admin/users/ad-import")
async def users_ad_import(request: Request):
    me = await run_in_threadpool(require_user, request, True)
    form = await request.form()
    guids = [str(g) for g in form.getlist("guid")][:500]
    invite = form_bool(form.get("invite"))
    back = "/admin/users/ad" + (f"?q={quote(str(form.get('q')))}" if form.get("q") else "")
    if not guids:
        return redirect(back, "Bitte mindestens einen Benutzer auswählen.", "error")
    try:
        people = await run_in_threadpool(directory.by_guids, settings.get_all(), guids)
    except directory.DirectoryError as e:
        return redirect(back, str(e), "error")

    def store():
        created, skipped, failed = [], [], []
        for p in people:
            if not services.EMAIL_RE.match(p.email):
                skipped.append(p.email)
                continue
            if db.one("SELECT id FROM users WHERE email=?", p.email):
                db.run("UPDATE users SET ad_guid=? WHERE email=? AND ad_guid IS NULL", p.guid, p.email)
                skipped.append(p.email)
                continue
            uid = db.run("INSERT INTO users(email, name, is_admin, created_at, ad_guid) VALUES (?,?,?,?,?)",
                         p.email, p.name[:200], 0, db.now(), p.guid)
            db.log_event("user_ad_import", None, user_id=me["id"], detail=f"{p.name} <{p.email}> ({p.account})")
            created.append(p.name)
            if invite:
                try:
                    send_password_mail(db.one("SELECT * FROM users WHERE id=?", uid), "invite")
                except mailer.MailError:
                    failed.append(p.email)
        return created, skipped, failed

    created, skipped, failed = await run_in_threadpool(store)
    parts = []
    if created:
        n = len(created)
        parts.append(f"{n} Benutzer angelegt" + (" und per Mail eingeladen" if invite and not failed else ""))
    if skipped:
        parts.append(f"{len(skipped)} bereits vorhanden (übersprungen)")
    if failed:
        parts.append(f"Einladung an {', '.join(failed)} fehlgeschlagen – bitte Mailversand prüfen und unter "
                     "„Einladung erneut senden“ wiederholen")
    missing = len(set(guids)) - len(people)
    if missing > 0:
        parts.append(f"{missing} nicht mehr im Verzeichnis gefunden")
    return redirect("/admin/users", ". ".join(parts) + ".", "error" if failed or not created else "ok")


@router.post("/admin/users/{uid}")
def users_action(request: Request, uid: int, action: str = Form("")):
    me = require_user(request, admin=True)
    u = db.one("SELECT * FROM users WHERE id=?", uid)
    if not u:
        return redirect("/admin/users", "Benutzer nicht gefunden.", "error")
    if uid == me["id"] and action in ("deactivate", "demote", "delete"):
        return redirect("/admin/users", "Sie können sich nicht selbst sperren, herabstufen oder löschen.", "error")
    msg = "Gespeichert."
    try:
        if action == "activate":
            db.run("UPDATE users SET active=1 WHERE id=?", uid)
        elif action == "deactivate":
            db.run("UPDATE users SET active=0 WHERE id=?", uid)
            db.run("DELETE FROM sessions WHERE user_id=?", uid)
        elif action == "promote":
            db.run("UPDATE users SET is_admin=1 WHERE id=?", uid)
        elif action == "demote":
            db.run("UPDATE users SET is_admin=0 WHERE id=?", uid)
        elif action == "reset2fa":
            db.run("UPDATE users SET totp_enabled=0, totp_secret=NULL WHERE id=?", uid)
            msg = "Die Zwei-Faktor-Anmeldung wurde zurückgesetzt."
        elif action == "invite":
            send_password_mail(u, "invite" if not u["pw_hash"] else "reset")
            msg = "Mail zum Festlegen des Passworts wurde versendet."
        elif action == "unlock":
            db.run("UPDATE users SET locked_until=0, failed_logins=0 WHERE id=?", uid)
        elif action == "delete":
            for p in db.all_("SELECT id FROM packages WHERE owner_id=? AND status='active'", uid):
                services.expire_package(p["id"], "deleted", user_id=me["id"])
            # Für alle freigegebene Briefköpfe und Vorlagen (z. B. der Firmenbriefkopf) bleiben erhalten
            kept = db.one("SELECT (SELECT count(*) FROM letterheads WHERE owner_id=? AND shared=1) + (SELECT count(*) "
                          "FROM documents WHERE owner_id=? AND is_template=1 AND shared=1) AS n", uid, uid)["n"]
            db.run("UPDATE letterheads SET owner_id=? WHERE owner_id=? AND shared=1", me["id"], uid)
            db.run("UPDATE documents SET owner_id=? WHERE owner_id=? AND is_template=1 AND shared=1", me["id"], uid)
            db.run("DELETE FROM users WHERE id=?", uid)
            msg = "Benutzer und dessen Sendungen wurden gelöscht."
            if kept:
                msg += " Freigegebene Briefköpfe und Vorlagen gehören jetzt Ihnen und bleiben für alle erhalten."
    except mailer.MailError as e:
        return redirect("/admin/users", f"Mailversand fehlgeschlagen: {e}", "error")
    return redirect("/admin/users", msg)


# ------------------------------------------------------------------ Einstellungen

SECTIONS = {
    "mail": ["mail_backend", "graph_tenant_id", "graph_client_id", "graph_client_secret", "graph_secret_expiry",
             "save_to_sent",
             "smtp_host", "smtp_port", "smtp_security", "smtp_user", "smtp_password", "imap_host", "imap_port",
             "imap_sent_folder", "system_sender",
             "ews_url", "ews_user", "ews_password", "ews_auth", "ews_access", "ews_verify_tls", "internal_ca_pem"],
    "directory": ["ldap_url", "ldap_security", "ldap_bind_user", "ldap_bind_password", "ldap_base_dn", "ldap_group_dn",
                  "ldap_verify_tls", "internal_ca_pem"],
    "defaults": ["default_expiry_days", "max_expiry_days", "default_max_downloads", "max_upload_gb",
                 "min_password_length", "max_failed_attempts", "inbound_retention_days", "deleted_retention_days",
                 "notify_access_default"],
    "security": ["session_hours", "clamav_enabled", "clamav_scan_outgoing", "storage_warn_percent", "fes_tsa_url"],
}


# Obergrenzen für Zahlenwerte (verhindert unsinnige Werte, die später zu Fehlern führen würden)
INT_LIMITS = {"smtp_port": 65535, "imap_port": 65535, "default_expiry_days": 3650, "max_expiry_days": 3650,
              "inbound_retention_days": 3650, "deleted_retention_days": 3650, "min_password_length": 128, "max_failed_attempts": 1000,
              "max_upload_gb": 100000, "default_max_downloads": 100000, "session_hours": 720,
              "storage_warn_percent": 100}


@router.get("/admin/settings")
def settings_form(request: Request, tab: str = "mail"):
    require_user(request, admin=True)
    v = settings.get_all()
    return render(request, "admin_settings.html", v=v, tab=tab if tab in (*SECTIONS, "server") else "mail",
                  ews_ok=_module_ok("exchangelib"), ldap_ok=_module_ok("ldap3"),
                  ports={"http": cfg().http_port, "https": cfg().https_port,
                         "public": settings.public_https_port(v)},
                  has_secret={k: bool(v[k]) for k in settings.SECRET_KEYS}, clamav_installed=cfg().clamav_installed)


def _module_ok(name: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(name) is not None


@router.post("/admin/settings/test-directory")
def settings_test_directory(request: Request):
    require_user(request, admin=True)
    try:
        n = directory.test(settings.get_all())
    except directory.DirectoryError as e:
        return redirect("/admin/settings?tab=directory", f"Verbindung fehlgeschlagen: {e}", "error")
    more = " (Anzeige auf die ersten 500 begrenzt)" if n >= directory.MAX_RESULTS else ""
    return redirect("/admin/settings?tab=directory", f"Verbindung erfolgreich: {n} aktive Benutzer mit "
                    f"Mailadresse gefunden{more}.")


@router.post("/admin/settings/test-mail")
def settings_test_mail(request: Request, to: str = Form("")):
    user = require_user(request, admin=True)
    to = to.strip() or user["email"]
    try:
        mailer.send(mailer.Mail(sender_email=user["email"], sender_name=user["name"], to=to,
                                subject=f"Testnachricht von {settings.brand_full()}", title="Es funktioniert!",
                                paragraphs=["Diese Testnachricht bestätigt, dass der Mailversand korrekt "
                                            "eingerichtet ist.", f"Absender: {user['email']}"]))
    except mailer.MailError as e:
        hint = ""
        text = str(e)
        if "AADSTS7000215" in text:
            hint = " – Tipp: Der geheime Clientschlüssel ist falsch (bitte den 'Wert', nicht die 'ID' kopieren)."
        elif "AADSTS700016" in text or "AADSTS90002" in text:
            hint = " – Tipp: Mandanten-ID oder Anwendungs-ID ist falsch."
        settings.set_("mail_test_ok", False)
        return redirect("/admin/settings?tab=mail", f"Test fehlgeschlagen: {text}{hint}", "error")
    settings.set_("mail_test_ok", True)
    return redirect("/admin/settings?tab=mail", f"Testmail an {to} wurde versendet.")


@router.post("/admin/settings/{section}")
async def settings_save(request: Request, section: str):
    await run_in_threadpool(require_user, request, True)
    form = await request.form()
    if section not in SECTIONS:
        return redirect("/admin/settings", "Unbekannter Bereich.", "error")
    values = {}
    for key in SECTIONS[section]:
        default = settings.DEFAULTS[key]
        raw = form.get(key)
        if isinstance(default, bool):
            values[key] = form_bool(raw)
        elif key in settings.SECRET_KEYS:
            if raw:  # leer = unverändert lassen
                values[key] = str(raw).strip()
        elif raw is None:
            continue  # Feld nicht im Formular -> bisherigen Wert behalten
        elif isinstance(default, int):
            try:
                values[key] = max(0, min(int(str(raw)), INT_LIMITS.get(key, 100000)))
            except (TypeError, ValueError):
                return redirect(f"/admin/settings?tab={section}", f"Ungültiger Zahlenwert für {key}.", "error")
        else:
            values[key] = str(raw).strip()
    if section == "defaults" and len(values) >= 7:
        values["max_expiry_days"] = max(1, values["max_expiry_days"])
        values["default_expiry_days"] = max(1, min(values["default_expiry_days"], values["max_expiry_days"]))
        values["inbound_retention_days"] = max(1, values["inbound_retention_days"])
        values["min_password_length"] = max(6, values["min_password_length"])
        values["max_failed_attempts"] = max(1, values["max_failed_attempts"])
        values["max_upload_gb"] = max(1, values["max_upload_gb"])
    if section == "mail":
        if "mail_backend" in values and values["mail_backend"] not in ("graph", "smtp", "exchange"):
            values["mail_backend"] = "graph"
        if "ews_auth" in values and values["ews_auth"] not in ("ntlm", "basic"):
            values["ews_auth"] = "ntlm"
        if "ews_access" in values and values["ews_access"] not in ("impersonation", "delegate"):
            values["ews_access"] = "impersonation"
        from ..exchange import normalize_url
        if "ews_url" in values:
            values["ews_url"] = normalize_url(values["ews_url"])
            if values["ews_url"] and not re.fullmatch(r"https?://[^\s\"'<>]+", values["ews_url"]):
                return redirect("/admin/settings?tab=mail", "Bitte eine gültige Adresse des Exchange Servers angeben.",
                                "error")
        if "smtp_security" in values and values["smtp_security"] not in ("starttls", "ssl", "none"):
            values["smtp_security"] = "starttls"
        sender = values.get("system_sender", "")
        if sender and not caddy.valid_email(sender):
            return redirect("/admin/settings?tab=mail", "Bitte eine gültige Absenderadresse angeben.", "error")
    if section == "directory":
        if "ldap_security" in values and values["ldap_security"] not in ("ldaps", "starttls", "none"):
            values["ldap_security"] = "ldaps"
        if values.get("ldap_url"):
            try:
                directory.parse_url(values["ldap_url"], values.get("ldap_security", "ldaps"))
            except directory.DirectoryError as e:
                return redirect("/admin/settings?tab=directory", str(e), "error")
    # Ein gespeichertes Passwort wird nie an eine geänderte Server-Adresse geschickt: wer Adresse oder Konto ändert,
    # muss das Passwort neu eingeben (sonst könnte eine übernommene Admin-Sitzung das Dienstkonto-Passwort an einen
    # fremden Server umleiten)
    if "internal_ca_pem" in values:
        values["internal_ca_pem"] = values["internal_ca_pem"].replace("\r\n", "\n")[:100000]
    current = await run_in_threadpool(settings.get_all)
    if section == "mail" and "smtp_user" in values and not values["smtp_user"]:
        # SMTP-Server ohne Anmeldung: Es wird kein Passwort gebraucht. Ein bisher gespeichertes Passwort wird
        # gelöscht, damit es nie an den neuen Server gelangen kann.
        values["smtp_password"] = ""
    for pw, deps, label in (("ews_password", ("ews_url", "ews_user", "ews_auth", "ews_verify_tls", "internal_ca_pem"),
                             "Exchange-Dienstkontos"),
                            ("smtp_password", ("smtp_host", "smtp_port", "smtp_security", "smtp_user", "imap_host",
                                               "imap_port"), "SMTP-Postfachs"),
                            ("graph_client_secret", ("graph_tenant_id", "graph_client_id"),
                             "Microsoft-365-Zugangs (geheimer Clientschlüssel)"),
                            ("ldap_bind_password", ("ldap_url", "ldap_security", "ldap_bind_user", "ldap_verify_tls",
                                                    "internal_ca_pem"),
                             "Lesezugriffs auf das Verzeichnis")):
        if pw in SECTIONS[section] and pw not in values and current[pw] and any(
                k in values and str(values[k]) != str(current[k]) for k in deps):
            return redirect(f"/admin/settings?tab={section}", "Sie haben Server, Konto oder Zertifikatsprüfung "
                            f"geändert. Bitte geben Sie zur Sicherheit auch das Passwort des {label} erneut ein.", "error")
    # Zugangsdaten nie unverschlüsselt übertragen
    if section == "mail" and values.get("smtp_security") == "none" and values.get("smtp_user"):
        return redirect("/admin/settings?tab=mail", "Ohne Verschlüsselung würde das SMTP-Passwort im Klartext übertragen. "
                        "Bitte STARTTLS oder SSL/TLS wählen – „ohne Verschlüsselung“ ist nur für Server ohne "
                        "Anmeldung (Benutzername leer) möglich.", "error")
    if section == "directory" and values.get("ldap_security") == "none":
        return redirect("/admin/settings?tab=directory", "Ohne Verschlüsselung würde das Passwort für den Lesezugriff im "
                        "Klartext übertragen. Bitte LDAPS oder STARTTLS wählen.", "error")
    if "internal_ca_pem" in values:
        if not tlsconf.valid_pem(values["internal_ca_pem"]):
            return redirect(f"/admin/settings?tab={section}", "Das Zertifikat der Zertifizierungsstelle ist ungültig. "
                            "Bitte das Stammzertifikat im PEM-Format (beginnt mit -----BEGIN CERTIFICATE-----) "
                            "einfügen.", "error")
    if section == "security" and form.get("twofa_policy") in ("required", "optional", "off"):
        # vorgeschrieben | freiwillig mit Hinweis | nicht benötigt (keine Hinweise)
        values["enforce_2fa"] = form.get("twofa_policy") == "required"
        values["skip_twofa"] = form.get("twofa_policy") == "off"
    if section == "security" and values.get("fes_tsa_url") and not re.fullmatch(r"https?://[^\s\"'<>]+",
                                                                              values["fes_tsa_url"]):
        return redirect("/admin/settings?tab=security", "Bitte eine gültige Adresse des Zeitstempeldienstes angeben.",
                        "error")
    if section == "security" and "session_hours" in values:
        values["session_hours"] = max(1, values["session_hours"])
    await run_in_threadpool(settings.set_many, values)
    return redirect(f"/admin/settings?tab={section}", "Einstellungen gespeichert.")


@router.post("/admin/settings-server")
def settings_server(request: Request, tls_mode: str = Form("auto"), domain: str = Form(""),
                    acme_email: str = Form(""), public_url: str = Form(""), timezone: str = Form(""),
                    public_https_port: int = Form(0)):
    require_user(request, admin=True)
    if timezone and timezone != settings.get("timezone"):
        if not settings.apply_timezone(timezone):
            return redirect("/admin/settings?tab=server", f"Unbekannte Zeitzone: {timezone}", "error")
        settings.set_("timezone", timezone)
    domain = domain.strip().lower()
    if tls_mode == "auto":
        if not caddy.valid_domain(domain):
            return redirect("/admin/settings?tab=server", "Bitte eine gültige Domain angeben.", "error")
        public_url = ""
    elif tls_mode == "proxy":
        if not public_url.startswith(("http://", "https://")):
            return redirect("/admin/settings?tab=server", "Bitte die vollständige öffentliche Adresse angeben.",
                            "error")
        domain = caddy.url_host(public_url)
        if not caddy.valid_domain(domain) and not caddy.is_ip(domain):
            return redirect("/admin/settings?tab=server", "Die öffentliche Adresse enthält keinen gültigen Servernamen.",
                            "error")
    else:
        return redirect("/admin/settings?tab=server", "Unbekannte Auswahl.", "error")
    if not 0 <= public_https_port < 65536:
        return redirect("/admin/settings?tab=server", "Ungültiger Port.", "error")
    if acme_email.strip() and not caddy.valid_email(acme_email.strip()):
        return redirect("/admin/settings?tab=server", "Bitte eine gültige E-Mail-Adresse für Let's Encrypt angeben.",
                        "error")
    settings.set_many({"tls_mode": tls_mode, "domain": domain, "acme_email": acme_email.strip(),
                       "public_url": public_url.strip().rstrip("/"),
                       "public_https_port": public_https_port if tls_mode == "auto" else 0})
    caddy.write()
    return redirect(settings.base_url() + "/admin/settings?tab=server",
                    "Server-Adresse gespeichert. Der Webserver übernimmt die Änderung automatisch.")


# ------------------------------------------------------------------ Branding

@router.get("/admin/branding")
def branding(request: Request):
    require_user(request, admin=True)
    return render(request, "admin_branding.html", v=settings.get_all(), brand=settings.brand_display(),
                  brand_full=settings.brand_full(), fonts=list(documents.FONTS))


@router.get("/admin/branding/letter")
@router.get("/admin/branding/letter-preview")
def branding_letter_moved(request: Request):
    """Bis 1.3.0 lag das Briefpapier hier – jetzt unter Dokumente → Briefköpfe."""
    require_user(request, admin=True)
    return redirect("/documents/letterheads")


@router.get("/admin/branding/mail-preview")
def branding_mail_preview(request: Request):
    """Beispiel-Benachrichtigung mit dem aktuellen Branding – genau so, wie sie verschickt wird."""
    import base64
    from ..i18n import fmt_date, t
    user = require_user(request, admin=True)
    brand = settings.brand_full()
    name = user["name"] or user["email"]
    m = mailer.Mail(sender_email=user["email"], sender_name=name, to="kunde@example.com", subject="Vorschau",
                    title=t("de", "files_from", sender=name),
                    paragraphs=[t("de", "mail_files_intro", sender=name, email=user["email"], brand=brand)],
                    message="Hallo,\n\nanbei die Unterlagen wie besprochen.\n\nViele Grüße\n" + name,
                    message_label=t("de", "mail_message"), files=[("Beispiel.pdf", "1,2 MB")],
                    files_label=t("de", "mail_files"),
                    button=(t("de", "mail_button_files"), settings.base_url() + "/d/BEISPIEL-LINK"),
                    notes=[t("de", "mail_valid_until", date=fmt_date(db.now() + 14 * 86400, "de"))],
                    link_hint=t("de", "mail_link_hint"), footer=t("de", "mail_footer", brand=brand))
    html, _ = mailer.render(m)
    for cid, typ, data in m.images:
        html = html.replace(f"cid:{cid}", f"data:{typ};base64,{base64.b64encode(data).decode()}")
    return Response(html, media_type="text/html", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data: 'self'; "
                                   "frame-ancestors 'self'; sandbox",
        "X-Frame-Options": "SAMEORIGIN", "Cache-Control": "no-store"})


@router.post("/admin/branding")
async def branding_save(request: Request, logo: UploadFile | None = File(None),
                        favicon: UploadFile | None = File(None)):
    await run_in_threadpool(require_user, request, True)
    form = await request.form()
    values = {}
    for key in ("brand_name", "brand_domain", "brand_tagline", "org_name", "footer_text", "imprint_url",
                "privacy_url", "portal_welcome_de", "portal_welcome_en"):
        values[key] = str(form.get(key, "")).strip()[:2000]
    values["brand_name"] = values["brand_name"][:60]
    values["brand_domain"] = values["brand_domain"][:80]
    values["brand_tagline"] = values["brand_tagline"][:120]
    if form.get("ui_theme") in ("modern", "hell", "business", "dunkel"):
        values["ui_theme"] = form.get("ui_theme")
    for key in ("brand_color", "brand_accent"):
        val = str(form.get(key, "")).strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", val):
            values[key] = val
    for key in ("imprint_url", "privacy_url"):
        if values[key] and not re.fullmatch(r"https?://[^\s\"'<>]+", values[key]):
            return redirect("/admin/branding", "Links für Impressum/Datenschutz müssen mit https:// beginnen.",
                            "error")
    if not values["brand_name"]:
        values["brand_name"] = settings.DEFAULT_BRAND
    for upload, key in ((logo, "brand_logo"), (favicon, "brand_favicon")):
        if upload is not None and upload.filename:
            ext = Path(upload.filename).suffix.lower()
            if ext not in LOGO_TYPES:
                return redirect("/admin/branding", "Erlaubt sind PNG, JPG, SVG oder WEBP.", "error")
            data = await upload.read(2 * 1024 * 1024 + 1)
            if len(data) > 2 * 1024 * 1024:
                return redirect("/admin/branding", "Die Datei darf maximal 2 MB groß sein.", "error")
            name = f"{key}{ext}"
            for old in cfg().branding_dir.glob(f"{key}.*"):
                old.unlink()
            (cfg().branding_dir / name).write_bytes(data)
            values[key] = name
    values["skip_legal"] = bool(form.get("skip_legal"))
    if form.get("remove_logo"):
        values["brand_logo"] = ""
    if form.get("remove_favicon"):
        values["brand_favicon"] = ""
    await run_in_threadpool(settings.set_many, values)
    return redirect("/admin/branding", "Branding gespeichert.")


def generated_logo(v: dict, mono: bool = False, icon_only: bool = False) -> str:
    """Erzeugt das Standardlogo: Weltkugel mit Schloss + Name + Domain (frei konfigurierbar)."""
    from html import escape
    name, dom = settings.brand_display(v)
    c1, c2 = v["brand_color"], v["brand_accent"]
    text_col = "#ffffff" if mono else "#0f172a"
    sub_col = "#e2e8f0" if mono else c1
    globe = f"""
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/>
  <stop offset="1" stop-color="{c2}"/></linearGradient></defs>
  <circle cx="32" cy="32" r="28" fill="url(#g)"/>
  <g fill="none" stroke="#ffffff" stroke-opacity=".85" stroke-width="2">
    <ellipse cx="32" cy="32" rx="12" ry="28"/><line x1="32" y1="4" x2="32" y2="60"/>
    <path d="M7 22h50M7 42h50"/><circle cx="32" cy="32" r="28"/></g>
  <g transform="translate(40 38)"><rect x="0" y="8" width="20" height="16" rx="3" fill="#ffffff"/>
    <path d="M4 8V5a6 6 0 0 1 12 0v3" fill="none" stroke="#ffffff" stroke-width="3"/>
    <circle cx="10" cy="15" r="2.5" fill="{c1}"/><rect x="9" y="15" width="2" height="5" fill="{c1}"/></g>"""
    if icon_only:
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{globe}</svg>'
    width = 80 + int(max(len(name) * 17, len(dom) * 9.5)) + 10
    dom_text = (f'<text x="78" y="52" font-family="Segoe UI,Helvetica,Arial,sans-serif" font-size="15" '
                f'font-weight="600" letter-spacing=".5" fill="{sub_col}">{escape(dom)}</text>') if dom else ""
    name_y = 34 if dom else 42
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 68" width="{width}" height="68">{globe}'
            f'<text x="78" y="{name_y}" font-family="Segoe UI,Helvetica,Arial,sans-serif" font-size="28" '
            f'font-weight="700" fill="{text_col}">{escape(name)}</text>{dom_text}</svg>')


@router.get("/brand/logo")
def brand_logo(variant: str = ""):
    v = settings.get_all()
    if v["brand_logo"] and (cfg().branding_dir / v["brand_logo"]).exists():
        p = cfg().branding_dir / v["brand_logo"]
        return FileResponse(p, media_type=LOGO_TYPES.get(p.suffix, "application/octet-stream"),
                            headers={"Cache-Control": "public, max-age=300", **SANDBOX})
    return Response(generated_logo(v, mono=variant == "light"), media_type="image/svg+xml",
                     headers={"Cache-Control": "public, max-age=300"})


@router.get("/brand/favicon")
def brand_favicon():
    v = settings.get_all()
    if v["brand_favicon"] and (cfg().branding_dir / v["brand_favicon"]).exists():
        p = cfg().branding_dir / v["brand_favicon"]
        return FileResponse(p, media_type=LOGO_TYPES.get(p.suffix, "application/octet-stream"),
                            headers={"Cache-Control": "public, max-age=300", **SANDBOX})
    return Response(generated_logo(v, icon_only=True), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300"})


@router.get("/manifest.webmanifest")
def web_manifest():
    """Für „Zum Home-Bildschirm hinzufügen“ auf Smartphone und Tablet: Name, Farbe und Symbol des Portals."""
    import json
    v = settings.get_all()
    name = v["brand_name"] or settings.DEFAULT_BRAND
    fav = v["brand_favicon"] if v["brand_favicon"] and (cfg().branding_dir / v["brand_favicon"]).exists() else ""
    icon_type = LOGO_TYPES.get(Path(fav).suffix, "image/svg+xml") if fav else "image/svg+xml"
    data = {"name": name, "short_name": name[:24], "start_url": "/", "scope": "/", "display": "minimal-ui",
            "background_color": "#ffffff", "theme_color": v["brand_color"], "lang": "de",
            "icons": [{"src": "/brand/favicon", "sizes": "any", "type": icon_type, "purpose": "any"}]}
    return Response(json.dumps(data, ensure_ascii=False), media_type="application/manifest+json",
                    headers={"Cache-Control": "public, max-age=300"})


# ------------------------------------------------------------------ System

CHECK_SKIPPABLE = ("twofa", "branding", "legal", "users")


def checklist(v: dict) -> list[dict]:
    """Einrichtungs-Checkliste. Optionale Punkte lassen sich als „nicht benötigt“ markieren."""
    n_users = db.one("SELECT COUNT(*) AS n FROM users")["n"]
    admins_2fa = db.one("SELECT COUNT(*) AS n FROM users WHERE is_admin=1 AND totp_enabled=1")["n"]
    mail_ok = (v["mail_backend"] == "graph" and v["graph_tenant_id"] and v["graph_client_id"]
               and v["graph_client_secret"]) or (v["mail_backend"] == "smtp" and v["smtp_host"]) or (
        v["mail_backend"] == "exchange" and v["ews_url"] and v["ews_user"] and v["ews_password"])
    items = [
        {"key": "server", "done": bool(v["domain"]), "title": "Server-Adresse festgelegt",
         "url": "/admin/settings?tab=server", "text": f"Aktuell: {settings.base_url()}"},
        {"key": "mail", "done": bool(mail_ok), "title": "Mailversand einrichten (Microsoft 365, Exchange oder SMTP)",
         "url": "/admin/settings?tab=mail", "text": "Zugangsdaten für den Versand von Ihrer Mailadresse."},
        {"key": "mailtest", "done": v["mail_test_ok"], "title": "Testmail erfolgreich versendet",
         "url": "/admin/settings?tab=mail", "text": "Prüft, ob der Versand wirklich funktioniert."},
        {"key": "twofa", "done": admins_2fa > 0, "title": "Zwei-Faktor-Anmeldung für Administratoren aktivieren",
         "url": "/profile/2fa", "text": "Empfohlen – schützt den Zugang mit einer Authenticator-App."},
        {"key": "branding", "done": bool(v["brand_name"] != settings.DEFAULT_BRAND or v["brand_logo"] or v["org_name"]),
         "title": "Branding anpassen (Name, Logo, Farben)", "url": "/admin/branding",
         "text": "Optional – das Standardlogo passt sich automatisch an Name und Domain an."},
        {"key": "legal", "done": bool(v["imprint_url"] or v["privacy_url"]), "title": "Impressum/Datenschutz verlinken",
         "url": "/admin/branding", "text": "Empfohlen, da Empfänger das Portal öffentlich aufrufen."},
        {"key": "users", "done": n_users > 1, "title": "Weitere Benutzer einladen", "url": "/admin/users",
         "text": "Optional."},
    ]
    for it in items:
        it["skippable"] = it["key"] in CHECK_SKIPPABLE
        it["skipped"] = bool(it["skippable"] and not it["done"] and v.get("skip_" + it["key"]))
    return items


@router.post("/admin/checklist/{key}")
def checklist_skip(request: Request, key: str, skip: str = Form("1")):
    require_user(request, admin=True)
    if key not in CHECK_SKIPPABLE:
        return redirect("/admin/system", "Dieser Punkt ist für den Betrieb erforderlich.", "error")
    settings.set_("skip_" + key, skip == "1")
    return redirect("/admin/system", "Als „nicht benötigt“ markiert." if skip == "1" else "Der Punkt ist wieder offen.")


@router.get("/admin/system")
async def system(request: Request):
    await run_in_threadpool(require_user, request, True)
    v = settings.get_all()
    clam_ok, clam_info = None, "deaktiviert"
    if not cfg().clamav_installed:
        clam_info = "nicht installiert"
    elif v["clamav_enabled"]:
        clam_ok, clam_info = await run_in_threadpool(clamav.ping)
    usage = await run_in_threadpool(storage.disk_usage)
    counts = await run_in_threadpool(services.package_stats)
    events = await run_in_threadpool(
        db.all_, "SELECT e.*, u.email AS u_email, r.email AS r_email, p.subject FROM events e "
        "LEFT JOIN users u ON u.id=e.user_id LEFT JOIN recipients r ON r.id=e.recipient_id "
        "LEFT JOIN packages p ON p.id=e.package_id ORDER BY e.id DESC LIMIT 100")
    checks = await run_in_threadpool(checklist, v)
    return render(request, "admin_system.html", v=v, clam_ok=clam_ok, clam_info=clam_info, usage=usage,
                  counts=counts, events=events, checks=checks, version=__version__,
                  expiry_warning=services.secret_expiry_warning(),
                  db_size=cfg().db_path.stat().st_size if cfg().db_path.exists() else 0)


@router.post("/admin/system/cleanup")
def system_cleanup(request: Request):
    require_user(request, admin=True)
    res = services.cleanup()
    return redirect("/admin/system", f"Aufräumen abgeschlossen: {res['expired']} Sendung(en) abgelaufen.")


@router.post("/admin/system/backup")
def system_backup(request: Request, password: str = Form(""), include_files: str = Form("")):
    """Sicherung zum Herunterladen (nur fertiges Docker-Image; sonst übernimmt das das Installationsprogramm)."""
    import datetime
    import shutil
    from starlette.background import BackgroundTask
    from .. import restore
    from ..security import client_ip, limiter, verify_password
    user = require_user(request, admin=True)
    if not cfg().auto_secrets:
        return redirect("/admin/system", "Sicherungen erstellen Sie mit dem Installationsprogramm (Reiter „Sicherung“).", "error")
    if not limiter.hit(f"backup:{client_ip(request)}", 10, 900) or not verify_password(user["pw_hash"], password):
        return redirect("/admin/system", "Das Passwort ist falsch.", "error")
    with_files = form_bool(include_files)
    data = cfg().data_dir
    need = 0
    for root, dirs, files in os.walk(data):
        rel = Path(root).relative_to(data).parts
        if rel and (rel[0] in ("uploads", "maildebug", restore.OLD, restore.STAGING, restore.AUTO_DIR)):
            dirs[:] = []
            continue
        if not with_files and rel and rel[0] == "files":
            dirs[:] = []
            continue
        need += sum((Path(root) / f).stat().st_size for f in files
                    if (Path(root) / f).is_file() and not f.startswith((restore.TMP_PREFIX, restore.UPLOAD_PREFIX)))
    if need + need // 10 + 200 * 1024 * 1024 > shutil.disk_usage(data).free:
        return redirect("/admin/system", "Nicht genug Speicherplatz für die Sicherung. Versuchen Sie es ohne Dateien.", "error")
    out = restore.new_download_path(data)
    restore.create_backup(data, cfg().caddy_dir, out, include_files=with_files, secret_key=cfg().secret_key,
                          setup_code=cfg().setup_code, https_port=settings.public_https_port(), version=__version__)
    db.log_event("backup_download", user_id=user["id"], ip=client_ip(request),
                 detail="mit Dateien" if with_files else "nur Konfiguration")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    name = f"sicherung-{stamp}{'' if with_files else '-config'}.tar.gz"
    return FileResponse(out, media_type="application/gzip", filename=name,
                        background=BackgroundTask(lambda: out.unlink(missing_ok=True)))


@router.post("/admin/system/update-check")
def system_update_check(request: Request):
    require_user(request, admin=True)
    msg, kind = updatecheck.check()
    return redirect("/admin/system", msg, kind)


@router.get("/admin/backup")
def backup(request: Request):
    require_user(request, admin=True)
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    src = db.connect()
    dst = sqlite3.connect(tmp.name)
    src.backup(dst)
    dst.close()
    src.close()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp.name, "ees.db")
        z.writestr("LIESMICH.txt",
                   "Sicherung der Datenbank (Benutzer, Einstellungen, Adressbuch, Vorlagen, Protokolle).\n"
                   "Die hochgeladenen Dateien selbst sind nicht enthalten (siehe backup.sh für eine "
                   "Komplettsicherung).\n\nWICHTIG: Bewahren Sie zusätzlich die Datei .env aus dem "
                   "Installationsverzeichnis sicher auf. Ohne den darin enthaltenen Schlüssel können "
                   "gespeicherte Zugangsdaten nicht wiederhergestellt werden.\n")
    Path(tmp.name).unlink(missing_ok=True)
    buf.seek(0)
    name = f"datenbank-sicherung-{services.fmt_date(db.now()).replace(' ', '_').replace(':', '-')}.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
