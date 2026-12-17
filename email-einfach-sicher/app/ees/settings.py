"""Einstellungen, die in der Admin-Oberfläche gepflegt werden (Tabelle settings)."""
from typing import Any

from . import db
from .config import cfg
from .crypto import open_setting, seal_setting

# Name, der ohne eigene Angabe im Logo steht. Der Einrichtungsassistent übernimmt
# stattdessen den Firmennamen; unter "Branding" ist er jederzeit änderbar.
DEFAULT_BRAND = "Sicherer Versand"

DEFAULTS: dict[str, Any] = {
    # Mailversand
    "mail_backend": "graph",          # graph | smtp | exchange
    "graph_tenant_id": "",
    "graph_client_id": "",
    "graph_client_secret": "",
    "graph_secret_expiry": "",        # JJJJ-MM-TT, für Erinnerung vor Ablauf
    "save_to_sent": True,             # Kopie in "Gesendete Elemente"
    "smtp_host": "", "smtp_port": 587, "smtp_security": "starttls", "smtp_user": "", "smtp_password": "",
    "imap_host": "", "imap_port": 993, "imap_sent_folder": "Sent",
    # Exchange Server im eigenen Netz (Exchange Web Services)
    "ews_url": "",                    # z. B. https://mail.firma.local/EWS/Exchange.asmx
    "ews_user": "",                   # Dienstkonto, z. B. FIRMA\\svc-ees oder svc-ees@firma.local
    "ews_password": "",
    "ews_auth": "ntlm",               # ntlm | basic
    "ews_access": "impersonation",    # impersonation (ApplicationImpersonation) | delegate (Senden als)
    "ews_verify_tls": True,
    # Active Directory (LDAP) – Benutzer übernehmen
    "ldap_url": "",                   # z. B. ldaps://dc01.firma.local
    "ldap_security": "ldaps",         # ldaps | starttls | none
    "ldap_bind_user": "",             # z. B. svc-ees@firma.local
    "ldap_bind_password": "",
    "ldap_base_dn": "",               # z. B. DC=firma,DC=local
    "ldap_group_dn": "",              # optional: nur Mitglieder dieser Gruppe anzeigen
    "ldap_verify_tls": True,
    "internal_ca_pem": "",            # eigene Zertifizierungsstelle (für Exchange und AD), PEM
    # Fortgeschrittene elektronische Signatur (FES)
    "fes_tsa_url": "http://timestamp.digicert.com",  # Zeitstempeldienst (RFC 3161), leer = ohne Zeitstempel
    "fes_ca_key": "",                 # Zertifizierungsstelle dieser Installation (wird automatisch erzeugt)
    "fes_ca_cert": "",
    "system_sender": "",              # Absender für Systemmails (leer = eigene Adresse des Benutzers)
    # Sendungen
    "default_expiry_days": 14,
    "max_expiry_days": 90,
    "default_max_downloads": 0,       # 0 = unbegrenzt
    "max_upload_gb": 5,
    "min_password_length": 8,
    "max_failed_attempts": 5,
    "inbound_retention_days": 30,
    "deleted_retention_days": 0,
    "notify_access_default": True,
    # Sicherheit
    "enforce_2fa": False,
    "session_hours": 12,
    # Virenscan
    "clamav_enabled": True,
    "clamav_scan_outgoing": False,
    # Speicher
    "storage_warn_percent": 85,
    # Server / Domain (im Installationsassistenten gewählt)
    "domain": "",                     # z. B. transfer.example.com
    "tls_mode": "auto",               # auto = Let's Encrypt via Caddy | proxy = eigener Reverse-Proxy
    "acme_email": "",
    "public_url": "",                 # nur bei tls_mode=proxy: öffentliche Adresse
    "public_https_port": 0,           # 0 = wie EES_HTTPS_PORT (Standard 443)
    "timezone": "Europe/Berlin",
    # Branding (alles frei wählbar)
    "brand_name": DEFAULT_BRAND,      # Name im Logo (frei wählbar)
    "brand_domain": "",               # Zusatz im Logo (leer = Domain)
    "brand_tagline": "email. einfach. sicher.",
    "org_name": "",                   # Name der Familie, des Vereins oder der Firma
    "ui_theme": "modern",             # modern | hell | business | dunkel
    "brand_color": "#0b6bcb",
    "brand_accent": "#14b8a6",
    "brand_logo": "",                 # hochgeladenes Logo (Dateiname im branding-Ordner), leer = erzeugtes Logo
    "brand_favicon": "",
    "portal_welcome_de": "",
    "portal_welcome_en": "",
    "footer_text": "",
    # Briefpapier für Dokumente aus dem Editor
    "letter_sender_line": "",         # Rücksendeangabe über der Anschrift
    "letter_footer": "",              # Fußzeile, Spalten durch Leerzeile getrennt
    "letter_background": "",          # eigenes Briefpapier als PDF (Dateiname im branding-Ordner)
    "letter_font": "Arial",
    "letter_font_size": 11,
    "letter_default_id": 0,           # Briefkopf, der für alle Benutzer als Standard gilt (0 = Logo aus dem Branding)
    "letter_migrated": False,         # bisheriges Briefpapier (bis 1.3.0) in einen Briefkopf übernommen
    "imprint_url": "",
    "privacy_url": "",
    # intern
    "last_cleanup": 0,
    "last_storage_warning": 0,
    "mail_test_ok": False,
    # Punkte der Einrichtungs-Checkliste, die bewusst nicht genutzt werden ("nicht benötigt")
    "skip_twofa": False,              # zugleich: keine Hinweise auf die Zwei-Faktor-Anmeldung
    "skip_branding": False,
    "skip_legal": False,
    "skip_users": False,
}

SECRET_KEYS = {"graph_client_secret", "smtp_password", "ews_password", "ldap_bind_password", "fes_ca_key"}


def _decode(key: str, raw: str | None) -> Any:
    default = DEFAULTS.get(key)
    if raw is None:
        return default
    if key in SECRET_KEYS:
        try:
            return open_setting(cfg().secret_key, raw)
        except Exception:
            return ""
    if isinstance(default, bool):
        return raw == "1"
    if isinstance(default, int):
        try:
            return int(raw)
        except ValueError:
            return default
    return raw


def get(key: str) -> Any:
    row = db.one("SELECT value FROM settings WHERE key=?", key)
    return _decode(key, row["value"] if row else None)


def get_all() -> dict[str, Any]:
    values = dict(DEFAULTS)
    for row in db.all_("SELECT key, value FROM settings"):
        values[row["key"]] = _decode(row["key"], row["value"])
    return values


def set_(key: str, value: Any) -> None:
    if isinstance(value, bool):
        raw = "1" if value else "0"
    else:
        raw = str(value)
    if key in SECRET_KEYS and raw:
        raw = seal_setting(cfg().secret_key, raw)
    db.run("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
           key, raw)


def set_many(values: dict[str, Any]) -> None:
    for k, v in values.items():
        set_(k, v)


def base_url() -> str:
    """Oeffentliche Adresse des Servers, wie im Installationsassistenten festgelegt."""
    from .config import cfg as _cfg
    v = get_all()
    if v["tls_mode"] == "proxy" and v["public_url"]:
        return v["public_url"].rstrip("/")
    if v["domain"]:
        port = public_https_port(v)
        return f"https://{v['domain']}" + (f":{port}" if port != 443 else "")
    return _cfg().base_url


def public_https_port(v: dict | None = None) -> int:
    """Port, unter dem HTTPS aus dem Internet erreichbar ist (steht in den Links)."""
    from .config import cfg as _cfg
    v = v or get_all()
    return int(v["public_https_port"]) or _cfg().https_port


def brand_display(v: dict | None = None) -> tuple[str, str]:
    """(Name, Zusatzzeile) fuer das Logo.

    Ohne eigenen Zusatz wird die Domain verwendet; beginnt sie mit dem Namen
    (z. B. Name "transfer", Domain "transfer.example.com"), wird nur der Rest
    angezeigt, so dass das Logo "transfer" + "example.com" ergibt.
    """
    v = v or get_all()
    name = v["brand_name"] or DEFAULT_BRAND
    if v["brand_domain"]:
        return name, v["brand_domain"]
    dom = v["domain"] or ""
    if dom.lower().startswith(name.lower() + "."):
        dom = dom[len(name) + 1:]
    return name, dom


def brand_full(v: dict | None = None) -> str:
    """Anzeigename fuer Mails, z. B. "transfer.example.com" oder nur "Beispiel GmbH"."""
    v = v or get_all()
    name, sub = brand_display(v)
    if sub and " " not in sub and "." in sub and (v["brand_domain"] or (v["domain"] or "").lower()
                                                  == f"{name}.{sub}".lower()):
        return f"{name}.{sub}"
    return name


def apply_timezone(tz: str | None = None) -> bool:
    """Setzt die Zeitzone für Datumsangaben. False bei unbekannter Zeitzone."""
    import os
    import time
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    tz = tz or get("timezone")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    os.environ["TZ"] = tz
    time.tzset()
    return True
