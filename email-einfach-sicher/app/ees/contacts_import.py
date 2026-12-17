"""Adressbuch-Import aus Outlook (CSV), vCard (.vcf) und einfachen Listen.

Unterstützt die CSV-Exporte von Outlook (klassisch, neu, im Web) in deutscher und englischer Sprache,
außerdem Exporte aus Google Kontakte, Thunderbird, Apple Kontakte (vCard) und selbst erstellte
Excel-Listen (Komma, Semikolon oder Tabulator).
"""
from __future__ import annotations

import csv
import io
import quopri
import re

from .services import EMAIL_RE

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_CONTACTS = 20000

csv.field_size_limit(MAX_FILE_BYTES)


class ImportError_(Exception):
    """Datei kann nicht gelesen werden (Meldung für den Benutzer)."""


def _norm(h: str) -> str:
    return re.sub(r"[\s\-_:.()/]+", "", h.strip().strip("﻿").lower())


FULL = {"name", "anzeigename", "displayname", "fullname", "vollständigername", "vollername", "kontaktname"}
FIRST = {"vorname", "firstname", "givenname"}
MIDDLE = {"weiterevornamen", "middlename", "additionalname", "zweitervorname"}
LAST = {"nachname", "lastname", "familyname", "surname"}
DISPLAY = {"emailangezeigtername", "emaildisplayname", "email1displayname"}
COMPANY = {"firma", "company", "companyname", "firmenname", "unternehmen", "organisation", "organization",
           "organizationname", "organization1name", "organisationname"}
NOT_EMAIL = ("typ", "type", "label", "anzeig", "angezeigt", "display", "name", "format")
SALUTATION = {"anrede", "title", "salutation", "prefix", "nameprefix", "namensvorsatz", "titel"}
# Postanschrift: Gruppen in der Reihenfolge, in der sie bevorzugt werden (geschäftlich, privat, allgemein)
ADDR_GROUPS = [
    {"street": {"straßegeschäftlich", "strassegeschäftlich", "businessstreet", "workaddress", "workstreet",
                "address1street", "geschäftlichstraße"},
     "zip": {"postleitzahlgeschäftlich", "plzgeschäftlich", "businesspostalcode", "workzipcode", "workpostalcode",
             "address1postalcode"},
     "city": {"ortgeschäftlich", "businesscity", "workcity", "address1city"},
     "country": {"landregiongeschäftlich", "landgeschäftlich", "businesscountryregion", "businesscountry",
                 "workcountry", "address1country"}},
    {"street": {"straßeprivat", "strasseprivat", "homestreet", "homeaddress", "address2street"},
     "zip": {"postleitzahlprivat", "plzprivat", "homepostalcode", "homezipcode", "address2postalcode"},
     "city": {"ortprivat", "homecity", "address2city"},
     "country": {"landregionprivat", "landprivat", "homecountryregion", "homecountry", "address2country"}},
    {"street": {"straße", "strasse", "street", "adresse", "anschrift", "address", "straßeundhausnummer",
                "strasseundhausnummer"},
     "zip": {"plz", "postleitzahl", "zip", "zipcode", "postalcode", "postcode"},
     "city": {"ort", "stadt", "city", "wohnort"},
     "country": {"land", "country", "landregion", "countryregion"}},
]


def salutation_title(raw: str) -> tuple[str, str]:
    """„Herr Dr.“ → („Herr“, „Dr.“); „Mrs.“ → („Frau“, „“)."""
    low = raw.lower()
    sal = "Frau" if re.search(r"\b(frau|mrs|ms|miss)\b", low) else ("Herr" if re.search(r"\b(herrn?|mr)\b", low) else "")
    title = " ".join(t for t in re.findall(r"(?i)\b(?:prof|dr|dipl)\.?(?:[\w.-]*)", raw))
    return sal, _clean(title, 40)


def _addr_fields(cell, col_of) -> dict:
    for grp in ADDR_GROUPS:
        vals = {k: cell(col_of(names)) for k, names in grp.items()}
        if vals["street"] or vals["city"]:
            return {k: _clean(v, 120) for k, v in vals.items()}
    return {"street": "", "zip": "", "city": "", "country": ""}


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # Outlook klassisch speichert „ANSI“


def _clean(s: str, limit: int = 200) -> str:
    return " ".join(s.split())[:limit]


def _split_addr(s: str) -> tuple[str, str]:
    """„Max Muster <max@firma.de>“ → („Max Muster“, „max@firma.de“)."""
    m = re.fullmatch(r"\s*(.*?)\s*<([^<>]+)>\s*", s)
    return (m.group(1).strip('"\' '), m.group(2)) if m else ("", s)


def _email(s: str) -> str | None:
    s = _split_addr(s)[1].strip().strip("<>").strip()
    if s.lower().startswith("mailto:"):
        s = s[7:]
    s = s.lower()
    return s if len(s) <= 254 and EMAIL_RE.match(s) else None


# ------------------------------------------------------------------ CSV

def _sniff_delimiter(text: str) -> str:
    first = text.split("\n", 1)[0]
    plain = re.sub(r'"[^"]*"', "", first)  # Trennzeichen innerhalb von Anführungszeichen ignorieren
    counts = {d: plain.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def parse_csv(text: str) -> list[dict]:
    rows = list(csv.reader(io.StringIO(text), delimiter=_sniff_delimiter(text)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    head = [_norm(h) for h in rows[0]]
    emails = [i for i, h in enumerate(head) if "mail" in h and not any(x in h for x in NOT_EMAIL)]
    if any(_email(c) for c in rows[0]):  # keine Überschriftenzeile, nur Daten
        emails, data = [], rows
    else:
        data = rows[1:]

    def col(names: set) -> int | None:
        return next((i for i, h in enumerate(head) if h in names), None) if emails else None
    full, first, middle, last = col(FULL), col(FIRST), col(MIDDLE), col(LAST)
    display, company, salut = col(DISPLAY), col(COMPANY), col(SALUTATION)

    def cell(r: list, i: int | None) -> str:
        return r[i].strip() if i is not None and i < len(r) else ""

    out = []
    for r in data:
        if emails:
            addrs = [cell(r, i) for i in emails]
            name = cell(r, full) or " ".join(x for x in (cell(r, first), cell(r, middle), cell(r, last)) if x)
            if not name:
                name = re.sub(r"\s*\([^)]*@[^)]*\)\s*$", "", cell(r, display))  # „Max Muster (max@…)“
            comp = cell(r, company)
            extra = _addr_fields(lambda i: cell(r, i), col)
            extra["salutation"], extra["title"] = salutation_title(cell(r, salut))
        else:  # einfache Liste: E-Mail-Spalte selbst erkennen, erste Textspalte als Name
            addrs = [c for c in r if _email(c)]
            others = [c.strip() for c in r if c.strip() and not _email(c)]
            inline = next((_split_addr(c)[0] for c in addrs if _split_addr(c)[0]), "")
            name = inline or (others[0] if others else "")
            comp = others[1] if len(others) > 1 else (others[0] if inline and others else "")
            extra = {}
        for a in addrs:
            e = _email(a)
            if e and e.lower() != _clean(name).lower():
                out.append({"email": e, "name": _clean(name), "company": _clean(comp), **extra})
            elif e:
                out.append({"email": e, "name": "", "company": _clean(comp), **extra})
    return out


# ------------------------------------------------------------------ vCard

def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].split(":", 1)[0].upper():
            lines[-1] = lines[-1][:-1] + raw  # weicher Zeilenumbruch bei vCard 2.1 (Outlook)
        elif lines and raw[:1] in (" ", "\t"):
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _split(value: str, sep: str = ";") -> list[str]:
    parts = re.split(r"(?<!\\)" + re.escape(sep), value)
    return [re.sub(r"\\([,;:\\])", r"\1", p).replace("\\n", " ").replace("\\N", " ").strip() for p in parts]


def parse_vcard(text: str) -> list[dict]:
    out, card = [], None
    for line in _unfold(text):
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parts = key.split(";")
        prop = parts[0].rsplit(".", 1)[-1].upper()  # „item1.EMAIL“ → EMAIL
        params = [p.upper() for p in parts[1:]]
        if prop == "BEGIN" and value.strip().upper() == "VCARD":
            card = {"fn": "", "n": [], "org": "", "emails": [], "adr": None}
            continue
        if card is None:
            continue
        if prop == "END":
            name = card["fn"] or " ".join(x for x in (card["n"][1:2] + card["n"][2:3] + card["n"][:1]) if x)
            extra = {}
            if card["adr"]:
                a = card["adr"] + [""] * 7
                extra = {"street": _clean(a[2], 120), "zip": _clean(a[5], 20), "city": _clean(a[3], 120),
                         "country": _clean(a[6], 60)}
            if len(card["n"]) > 3 and card["n"][3]:
                extra["salutation"], extra["title"] = salutation_title(card["n"][3])
            for e in card["emails"]:
                out.append({"email": e, "name": _clean(name), "company": _clean(card["org"]), **extra})
            card = None
            continue
        if any("QUOTED-PRINTABLE" in p for p in params):
            charset = next((p.split("=", 1)[1] for p in params if p.startswith("CHARSET=")), "UTF-8")
            raw = quopri.decodestring(value.encode("latin-1", errors="replace"))
            try:
                value = raw.decode(charset.strip('"'))
            except (LookupError, UnicodeDecodeError):
                value = raw.decode("cp1252", errors="replace")
        if prop == "FN":
            card["fn"] = _split(value, "\x00")[0]
        elif prop == "N":
            card["n"] = _split(value)
        elif prop == "ORG":
            card["org"] = _split(value)[0]
        elif prop == "ADR":  # geschäftliche Anschrift bevorzugen
            if card["adr"] is None or any("WORK" in x for x in params):
                card["adr"] = _split(value)
        elif prop == "EMAIL":
            e = _email(_split(value, "\x00")[0])
            if e:
                card["emails"].append(e)
    return out


# ------------------------------------------------------------------ gemeinsam

def parse(data: bytes, filename: str = "") -> list[dict]:
    if len(data) > MAX_FILE_BYTES:
        raise ImportError_(f"„{filename}“ ist größer als 5 MB.")
    if data[:4] == b"PK\x03\x04" or filename.lower().endswith((".xlsx", ".xls")):
        raise ImportError_(f"„{filename}“ ist eine Excel-Datei. Bitte in Excel „Speichern unter → CSV (UTF-8)“ wählen.")
    if filename.lower().endswith((".pst", ".olm", ".ost")):
        raise ImportError_(f"„{filename}“ ist eine Outlook-Datendatei. Bitte die Kontakte als CSV exportieren "
                           "(siehe Anleitung unter dem Import-Feld).")
    text = decode(data)
    if "\x00" in text:
        raise ImportError_(f"„{filename}“ ist keine Text-Datei (CSV oder vCard).")
    if re.search(r"^\s*BEGIN:VCARD", text, re.I | re.M):
        return parse_vcard(text)
    return parse_csv(text)


def merge(entries: list[dict]) -> list[dict]:
    """Doppelte Adressen zusammenfassen; fehlende Namen/Firmen aus späteren Zeilen ergänzen."""
    seen: dict[str, dict] = {}
    for e in entries:
        cur = seen.get(e["email"])
        if cur is None:
            if len(seen) >= MAX_CONTACTS:
                break
            seen[e["email"]] = dict(e)
        else:
            for k, v in e.items():
                if v and not cur.get(k):
                    cur[k] = v
    return list(seen.values())
