"""TLS-Prüfung für Server im eigenen Netz (Exchange, Active Directory).

Viele Firmennetze nutzen Zertifikate einer eigenen Zertifizierungsstelle (CA). Diese kann in den Einstellungen
hinterlegt werden; sie gilt zusätzlich zu den öffentlichen Zertifizierungsstellen.
"""
import hashlib
import ssl
import tempfile
from pathlib import Path

import certifi

PEM_BEGIN = "-----BEGIN CERTIFICATE-----"
_dir: Path | None = None


def _private_dir() -> Path:
    """Eigenes, nur für diesen Prozess lesbares Verzeichnis (nicht direkt im allgemein beschreibbaren /tmp)."""
    global _dir
    if _dir is None:
        _dir = Path(tempfile.mkdtemp(prefix="ees-ca-"))
    return _dir


def valid_pem(pem: str) -> bool:
    """True, wenn der Text mindestens ein lesbares Zertifikat im PEM-Format enthält."""
    pem = (pem or "").strip()
    if not pem:
        return True
    if PEM_BEGIN not in pem:
        return False
    try:
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cadata=pem)
    except (ssl.SSLError, ValueError):
        return False
    return True


def ca_bundle(pem: str) -> str:
    """Pfad zu einer Datei mit den öffentlichen CAs und der eigenen CA (für requests/exchangelib)."""
    pem = (pem or "").strip()
    if not pem:
        return certifi.where()
    digest = hashlib.sha256(pem.encode()).hexdigest()[:16]
    path = _private_dir() / f"ca-{digest}.pem"
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(Path(certifi.where()).read_text() + "\n" + pem + "\n")
        tmp.replace(path)
    return str(path)


def requests_verify(verify: bool, pem: str):
    """Wert für den Parameter verify von requests: False (keine Prüfung) oder Pfad zum CA-Bündel."""
    return ca_bundle(pem) if verify else False
