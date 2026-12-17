"""Active Directory (LDAP): Benutzer suchen und zur Übernahme anbieten.

Gelesen wird nur – die Software ändert nichts im Verzeichnis. Angezeigt werden aktive Benutzerkonten mit
Mailadresse, auf Wunsch nur Mitglieder einer Gruppe (auch verschachtelt).
"""
import ssl
import uuid
from dataclasses import dataclass

from . import tlsconf

ATTRS = ["displayName", "givenName", "sn", "mail", "sAMAccountName", "userPrincipalName", "department", "title",
         "objectGUID", "userAccountControl"]
# aktive Benutzer (Bit 2 von userAccountControl = deaktiviert) mit Mailadresse
BASE_FILTER = ("(objectCategory=person)(objectClass=user)(mail=*)"
               "(!(userAccountControl:1.2.840.113556.1.4.803:=2))")
MAX_RESULTS = 500


class DirectoryError(Exception):
    pass


@dataclass
class Person:
    guid: str
    name: str
    email: str
    account: str
    department: str
    title: str


def _val(entry, attr: str) -> str:
    v = entry.get(attr)
    if isinstance(v, list):
        v = v[0] if v else ""
    return str(v or "").strip()


def parse_url(url: str, security: str) -> tuple[str, int, bool]:
    """ldaps://dc01.firma.local[:636] -> (host, port, use_ssl)"""
    url = (url or "").strip()
    if not url:
        raise DirectoryError("Bitte die Adresse des Domänencontrollers angeben.")
    scheme = "ldaps" if security == "ldaps" else "ldap"
    if "://" in url:
        scheme_given, url = url.split("://", 1)
        if scheme_given.lower() == "ldaps":
            scheme = "ldaps"
    url = url.strip("/")
    host, _, port = url.rpartition(":") if url.count(":") == 1 else (url, "", "")
    if not host:
        host, port = url, ""
    use_ssl = scheme == "ldaps"
    try:
        p = int(port) if port else (636 if use_ssl else 389)
    except ValueError as e:
        raise DirectoryError("Ungültiger Port in der Adresse des Domänencontrollers.") from e
    return host, p, use_ssl


def _explain(e: Exception, host: str, port: int) -> str:
    text = str(e)
    if "doesn't match" in text or "hostname mismatch" in text.lower():
        import re
        cn = re.search(r"'commonName', '([^']+)'", text)
        return ("Das Zertifikat des Domänencontrollers lautet auf einen anderen Namen"
                + (f" ({cn.group(1)})" if cn else "") + ". Bitte den Servernamen genau so angeben, wie er im "
                "Zertifikat steht.")
    if "certificate" in text.lower() or "CERTIFICATE_VERIFY_FAILED" in text:
        return ("Das Zertifikat des Domänencontrollers wird nicht als vertrauenswürdig erkannt. Hinterlegen Sie das "
                "Stammzertifikat Ihrer Firmen-CA.")
    from ldap3.core import exceptions as lx
    if isinstance(e, (lx.LDAPSocketOpenError, lx.LDAPSocketReceiveError, lx.LDAPSessionTerminatedByServerError)):
        return (f"Der Domänencontroller ist nicht erreichbar ({host}:{port}). Bitte Adresse, Port und Firewall "
                "prüfen.")
    return f"Fehler beim Zugriff auf das Verzeichnis: {text[:300]}"


def _connect(s: dict):
    from ldap3 import SIMPLE, Connection, Server, Tls
    from ldap3.core import exceptions as lx
    host, port, use_ssl = parse_url(s["ldap_url"], s["ldap_security"])
    if not use_ssl and s["ldap_security"] != "starttls":
        raise DirectoryError("Bitte LDAPS oder STARTTLS wählen – ohne Verschlüsselung würde das Passwort im Klartext "
                             "übertragen.")
    if not (s["ldap_bind_user"] and s["ldap_bind_password"]):
        raise DirectoryError("Bitte Benutzer und Passwort für den Lesezugriff auf das Verzeichnis angeben.")
    if not s["ldap_base_dn"]:
        raise DirectoryError("Bitte den Suchbereich (Base DN, z. B. DC=firma,DC=local) angeben.")
    tls = Tls(validate=ssl.CERT_REQUIRED if s["ldap_verify_tls"] else ssl.CERT_NONE,
              ca_certs_file=tlsconf.ca_bundle(s["internal_ca_pem"]) if s["ldap_verify_tls"] else None,
              version=ssl.PROTOCOL_TLS_CLIENT)
    server = Server(host, port=port, use_ssl=use_ssl, tls=tls, connect_timeout=10, get_info="NO_INFO")
    conn = Connection(server, user=s["ldap_bind_user"], password=s["ldap_bind_password"], authentication=SIMPLE,
                      receive_timeout=30, read_only=True, raise_exceptions=False)
    try:
        conn.open()
        if not use_ssl and s["ldap_security"] == "starttls":
            if not conn.start_tls():
                raise DirectoryError("STARTTLS wurde vom Domänencontroller abgelehnt.")
        if not conn.bind():
            res = conn.result or {}
            msg = res.get("message") or res.get("description") or "unbekannt"
            if res.get("result") == 49 or "invalidCredentials" in str(res.get("description")):
                raise DirectoryError("Anmeldung am Verzeichnis fehlgeschlagen – Benutzer oder Passwort falsch. "
                                     "Benutzer z. B. als svc-ees@firma.local oder FIRMA\\svc-ees angeben.")
            if res.get("result") == 8 or "strongerAuthRequired" in str(res.get("description")):
                raise DirectoryError("Der Domänencontroller verlangt eine verschlüsselte Verbindung. Bitte LDAPS "
                                     "oder STARTTLS wählen.")
            raise DirectoryError(f"Anmeldung am Verzeichnis fehlgeschlagen: {msg}")
    except DirectoryError:
        conn.unbind()
        raise
    except lx.LDAPException as e:
        raise DirectoryError(_explain(e, host, port)) from e
    return conn


def _person(entry) -> Person | None:
    attrs = entry.get("attributes") or {}
    raw = entry.get("raw_attributes", {}).get("objectGUID") or [b""]
    raw = raw[0] if isinstance(raw, list) else raw
    if len(raw) != 16:
        return None
    email = _val(attrs, "mail").lower()
    if not email:
        return None
    name = _val(attrs, "displayName") or " ".join(x for x in (_val(attrs, "givenName"), _val(attrs, "sn")) if x) \
        or _val(attrs, "sAMAccountName") or email
    return Person(guid=str(uuid.UUID(bytes_le=raw)), name=name, email=email,
                  account=_val(attrs, "userPrincipalName") or _val(attrs, "sAMAccountName"),
                  department=_val(attrs, "department"), title=_val(attrs, "title"))


def _filter(s: dict, extra: str = "") -> str:
    from ldap3.utils.conv import escape_filter_chars
    group = (s["ldap_group_dn"] or "").strip()
    gf = f"(memberOf:1.2.840.113556.1.4.1941:={escape_filter_chars(group)})" if group else ""
    return f"(&{BASE_FILTER}{gf}{extra})"


def _search(s: dict, flt: str, limit: int) -> list[Person]:
    from ldap3 import SUBTREE
    from ldap3.core import exceptions as lx
    conn = _connect(s)
    try:
        out = []
        gen = conn.extend.standard.paged_search(s["ldap_base_dn"], flt, search_scope=SUBTREE, attributes=ATTRS,
                                                paged_size=200, generator=True)
        for entry in gen:
            if entry.get("type") != "searchResEntry":
                continue
            p = _person(entry)
            if p:
                out.append(p)
            if len(out) >= limit:
                break
        res = conn.result or {}
        if res.get("result") == 32:
            raise DirectoryError("Der Suchbereich (Base DN) existiert nicht. Beispiel: DC=firma,DC=local")
        if res.get("result") not in (None, 0, 4):
            raise DirectoryError(f"Suche im Verzeichnis fehlgeschlagen: {res.get('message') or res.get('description')}")
    except lx.LDAPException as e:
        raise DirectoryError(f"Suche im Verzeichnis fehlgeschlagen: {e}") from e
    finally:
        conn.unbind()
    out.sort(key=lambda p: (p.name.lower(), p.email))
    return out


def search(s: dict, query: str = "", limit: int = MAX_RESULTS) -> list[Person]:
    from ldap3.utils.conv import escape_filter_chars
    q = escape_filter_chars(" ".join((query or "").split())[:100])
    extra = ""
    if q:
        extra = "(|" + "".join(f"({a}=*{q}*)" for a in ("displayName", "mail", "sAMAccountName", "department")) + ")"
    return _search(s, _filter(s, extra), limit)


def _guid_filter(guid: str) -> str:
    raw = uuid.UUID(guid).bytes_le
    return "(objectGUID=" + "".join(f"\\{b:02x}" for b in raw) + ")"


def by_guids(s: dict, guids: list[str]) -> list[Person]:
    """Liest die ausgewählten Benutzer erneut aus dem Verzeichnis (Angaben aus dem Formular werden nicht übernommen)."""
    valid = []
    for g in guids:
        try:
            valid.append(str(uuid.UUID(g)))
        except ValueError:
            continue
    out: list[Person] = []
    for i in range(0, len(valid), 50):
        chunk = valid[i:i + 50]
        out += _search(s, _filter(s, "(|" + "".join(_guid_filter(g) for g in chunk) + ")"), len(chunk))
    return out


def test(s: dict) -> int:
    """Verbindung prüfen. -> Anzahl gefundener Benutzer (höchstens MAX_RESULTS)"""
    return len(search(s, "", MAX_RESULTS))
