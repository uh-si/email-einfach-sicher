"""Prüft auf Klick eines Administrators, ob auf GitHub eine neuere Version veröffentlicht ist.

Es wird nur die öffentliche Release-Information des Projekts abgefragt. Dabei werden keine Daten
der Installation übermittelt, und es wird nichts automatisch heruntergeladen oder installiert.
"""
import re

import httpx

from . import __version__

REPO = "uh-si/email-einfach-sicher"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"


class UpdateCheckError(Exception):
    pass


def parse_version(v: str) -> tuple[int, ...]:
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", v or "")
    if not m:
        raise ValueError(v)
    return tuple(int(x) for x in m.group(1).split("."))


def newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def latest_release() -> str:
    """Gibt die Versionsnummer der neuesten Veröffentlichung zurück."""
    try:
        r = httpx.get(API_URL, timeout=10, follow_redirects=True,
                      headers={"Accept": "application/vnd.github+json", "User-Agent": "email-einfach-sicher"})
    except httpx.HTTPError:
        raise UpdateCheckError("GitHub ist nicht erreichbar. Bitte prüfen Sie die Internetverbindung des Servers "
                               "(ausgehend Port 443) und versuchen Sie es später erneut.")
    if r.status_code == 404:
        raise UpdateCheckError("Auf GitHub wurde noch keine Version gefunden.")
    if r.status_code in (403, 429):
        raise UpdateCheckError("GitHub hat zu viele Anfragen von dieser Adresse erhalten. "
                               "Bitte versuchen Sie es in einer Stunde erneut.")
    if r.status_code != 200:
        raise UpdateCheckError(f"GitHub hat unerwartet geantwortet (HTTP {r.status_code}). Bitte später erneut versuchen.")
    try:
        tag = str(r.json().get("tag_name") or "")
        parse_version(tag)
    except ValueError:
        raise UpdateCheckError("Die Antwort von GitHub enthielt keine gültige Versionsnummer.")
    return tag.strip().lstrip("v")


def check() -> tuple[str, str]:
    """Liefert (Meldung, Art) für die Anzeige im Admin-Bereich."""
    try:
        latest = latest_release()
    except UpdateCheckError as e:
        return f"Suche nach Updates fehlgeschlagen: {e}", "error"
    if newer(latest):
        return (f"Neue Version {latest} verfügbar (installiert: {__version__}). Download und Änderungen: "
                f"{RELEASES_URL} – aktualisieren Sie mit dem neuen Installationsprogramm "
                f"(Reiter „Installieren & Update“)."), "warn"
    return f"Sie verwenden die aktuelle Version {__version__}.", "ok"
