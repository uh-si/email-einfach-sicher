"""Erzeugt die Konfiguration für den Webserver Caddy.

Caddy beobachtet die Datei (--watch) und lädt Änderungen automatisch,
inklusive Beantragung des Let's-Encrypt-Zertifikats für die gewählte Domain.
"""
import ipaddress
import re
import socket

from . import settings
from .config import cfg

DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

COMMON = """    encode gzip
    reverse_proxy app:8000 {
        flush_interval -1
    }"""


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$")


def valid_email(e: str) -> bool:
    return bool(EMAIL_RE.match(e))


def valid_domain(d: str) -> bool:
    return bool(DOMAIN_RE.match(d))


def url_host(url: str) -> str:
    """Hostname aus einer Adresse wie https://transfer.firma.de:8443/pfad."""
    rest = url.strip().split("://", 1)[1] if "://" in url else url.strip()
    hostport = rest.split("/")[0].split("@")[-1]
    if hostport.startswith("["):  # IPv6: [2001:db8::1]:8443
        return hostport[1:].split("]")[0].lower()
    return hostport.split(":")[0].lower()


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def render(setup_ip: str | None = None) -> str:
    v = settings.get_all()
    port = settings.public_https_port(v)
    glob = []
    if v["tls_mode"] == "auto" and port != 443:
        # Weiterleitung http -> https muss den abweichenden Port enthalten
        glob.append("    auto_https disable_redirects")
    if v["acme_email"] and valid_email(v["acme_email"]):
        glob.append(f"    email {v['acme_email']}")
    if v["tls_mode"] == "proxy":
        glob.append("    servers {\n        trusted_proxies static private_ranges\n    }")
    out = ["# Automatisch erzeugt von email. einfach. sicher. – Änderungen bitte in der Weboberflaeche vornehmen."]
    if glob:
        out.append("{\n" + "\n".join(glob) + "\n}")
    if setup_ip and not is_ip(setup_ip):
        setup_ip = None
    if v["tls_mode"] == "auto" and v["domain"] and valid_domain(v["domain"]):
        out.append(f"{v['domain']} {{\n{COMMON}\n}}")
        if port != 443:
            out.append(f"http://{v['domain']} {{\n    redir https://{v['domain']}:{port}{{uri}} permanent\n}}")
        if setup_ip:
            # Während der Ersteinrichtung bleibt der Zugriff über die IP-Adresse erhalten
            host = f"[{setup_ip}]" if ":" in setup_ip else setup_ip
            out.append(f"http://{host} {{\n{COMMON}\n}}")
    else:
        out.append(f":80 {{\n{COMMON}\n}}")
    return "\n\n".join(out) + "\n"


def write(setup_ip: str | None = None) -> bool:
    """Schreibt das Caddyfile. False, wenn das Verzeichnis nicht vorhanden ist (z. B. Entwicklung)."""
    d = cfg().caddy_dir
    if not d.is_dir():
        return False
    content = render(setup_ip)
    path = d / "Caddyfile"
    if path.exists() and path.read_text() == content:
        return True
    tmp = d / "Caddyfile.tmp"
    tmp.write_text(content)
    tmp.replace(path)
    return True


def dns_check(domain: str, expected_host: str | None) -> dict:
    """Prüft, ob die Domain auf diesen Server zeigt (Vergleich mit der IP im Browser)."""
    try:
        ips = sorted({ai[4][0] for ai in socket.getaddrinfo(domain, None)})
    except OSError:
        return {"ok": False, "ips": [], "text": f"Die Domain {domain} ist (noch) nicht im DNS eingetragen."}
    if expected_host and is_ip(expected_host):
        if expected_host in ips:
            return {"ok": True, "ips": ips, "text": f"{domain} zeigt korrekt auf {expected_host}."}
        return {"ok": False, "ips": ips, "text": f"{domain} zeigt auf {', '.join(ips)}, dieser Server wurde aber "
                                                 f"über {expected_host} aufgerufen. Bitte DNS-Eintrag prüfen."}
    return {"ok": True, "ips": ips, "text": f"{domain} zeigt auf {', '.join(ips)}."}
