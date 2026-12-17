"""Serienbrief: ein Brief mit Platzhaltern ({Anrede}, {Name} …) für viele Empfänger aus dem Adressbuch.

Ergebnis wahlweise als ein PDF zum Drucken, als ZIP mit einem PDF je Empfänger oder als Dateisendung per E-Mail
an jeden Empfänger. Die Briefe werden nacheinander in einem Hintergrund-Auftrag erzeugt (ein Auftrag zur Zeit,
damit der Server für alle anderen bedienbar bleibt); der Fortschritt ist auf einer eigenen Seite zu sehen.
"""
from __future__ import annotations

import io
import logging
import re
import secrets
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import db, documents, letterheads, mailer, services, storage

log = logging.getLogger("ees.serial")

MAX_RECIPIENTS = 500
MAX_RESULT = 250 * 1024 * 1024   # größtes Ergebnis (PDF/ZIP), das im Speicher gehalten wird
MAX_KEPT = 600 * 1024 * 1024     # alle aufbewahrten Ergebnisse zusammen; ältere werden dann verworfen
JOB_TTL = 3600                    # fertige Aufträge so lange abrufbar
MODES = ("print", "zip", "mail")


class SerialError(Exception):
    pass


@dataclass
class Job:
    id: str
    owner_id: int
    doc_id: int
    title: str
    mode: str
    total: int
    done: int = 0
    status: str = "waiting"        # waiting | running | done | error | cancelled
    error: str = ""
    result: bytes | None = None
    filename: str = ""
    sent: int = 0
    skipped: list[str] = field(default_factory=list)   # ohne Anschrift/E-Mail übersprungen
    failed: list[str] = field(default_factory=list)    # Fehler beim Erzeugen oder Versand
    created: float = field(default_factory=time.time)
    finished: float = 0.0
    cancel: bool = False

    @property
    def percent(self) -> int:
        return int(100 * self.done / self.total) if self.total else 100

    @property
    def active(self) -> bool:
        return self.status in ("waiting", "running")


_jobs: dict[str, Job] = {}
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="serienbrief")


# ------------------------------------------------------------------ Briefe erzeugen

def has_address(c) -> bool:
    return bool((c["street"] or "").strip() and ((c["zip"] or "").strip() or (c["city"] or "").strip()))


def label(c) -> str:
    return (c["name"] or "").strip() or (c["company"] or "").strip() or (c["email"] or "").strip() or f"Kontakt {c['id']}"


def uses_recipient_fields(doc: dict) -> bool:
    text = doc["html"] + doc["meta"].get("subject", "")
    return any(p in text for p in letterheads.RECIPIENT_PLACEHOLDERS)


def letter_for(doc: dict, contact, lh: dict, owner) -> dict:
    """Der Brief für einen Empfänger: Anschrift aus dem Adressbuch, Platzhalter ausgefüllt."""
    values = letterheads.sender_values(lh, owner)
    values.update(letterheads.recipient_values(contact))
    meta = dict(doc["meta"], subject=letterheads.fill_text(doc["meta"].get("subject", ""), values),
                info=letterheads.fill_text(doc["meta"].get("info", ""), values))
    if doc["layout"] == "letter":
        meta["address"] = letterheads.address_lines(contact)
    return dict(doc, html=letterheads.fill_html(doc["html"], values), meta=meta, is_template=False)


def render_letter(doc: dict, contact, owner) -> bytes:
    lh, bg = letterheads.resolve(doc["meta"].get("letterhead_id"), owner["id"])
    filled = letter_for(doc, contact, lh, owner)
    return documents.render_with(filled, lh if filled["meta"].get("show_letterhead") else None, bg, pdfa=True)


def contacts_for(owner_id: int, ids: list[int]) -> list:
    """Kontakte in der Reihenfolge des Adressbuchs (Name), nur eigene."""
    want = set(ids)
    rows = db.all_("SELECT * FROM contacts WHERE owner_id=? ORDER BY lower(name), lower(company), email", owner_id)
    return [r for r in rows if r["id"] in want]


def _safe_file(name: str) -> str:
    name = re.sub(r"[^\w .,()+-]", "", name.replace("/", "-"), flags=re.UNICODE).strip(" .") or "Brief"
    return name[:80]


def _blank_like(page):
    from pypdf import PageObject
    return PageObject.create_blank_page(width=page.mediabox.width, height=page.mediabox.height)


def merge(pdfs: list[bytes], duplex: bool) -> bytes:
    """Briefe zu einem Druck-PDF zusammenfügen. duplex: jeder Brief beginnt auf einer Vorderseite."""
    from pypdf import PdfReader, PdfWriter
    out = PdfWriter(clone_from=PdfReader(io.BytesIO(pdfs[0])))
    for i, data in enumerate(pdfs):
        if i:
            for p in PdfReader(io.BytesIO(data)).pages:
                out.add_page(p)
        if duplex and i < len(pdfs) - 1 and len(out.pages) % 2:
            out.add_page(_blank_like(out.pages[-1]))
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ Aufträge

def _cleanup_jobs() -> None:
    now = time.time()
    with _lock:
        for k in [k for k, j in _jobs.items() if not j.active and now - (j.finished or j.created) > JOB_TTL]:
            del _jobs[k]
        kept = sorted((j for j in _jobs.values() if j.result is not None), key=lambda j: j.finished)
        total = sum(len(j.result) for j in kept)
        for j in kept:
            if total <= MAX_KEPT:
                break
            total -= len(j.result)
            del _jobs[j.id]


def get(job_id: str, owner_id: int) -> Job | None:
    _cleanup_jobs()
    with _lock:
        j = _jobs.get(job_id or "")
    return j if j and j.owner_id == owner_id else None


def running_for(owner_id: int) -> Job | None:
    with _lock:
        return next((j for j in _jobs.values() if j.owner_id == owner_id and j.active), None)


def start(owner, doc: dict, contact_ids: list[int], mode: str, *, duplex: bool = False, subject: str = "",
          message: str = "", expiry_days: int = 14, lang: str = "de") -> Job:
    if mode not in MODES:
        raise SerialError("Bitte wählen Sie, was erstellt werden soll.")
    if documents.pdf_problem():
        raise SerialError(documents.PDF_UNAVAILABLE)
    ids = list(dict.fromkeys(int(i) for i in contact_ids))
    if not ids:
        raise SerialError("Bitte wählen Sie mindestens einen Empfänger aus.")
    if len(ids) > MAX_RECIPIENTS:
        raise SerialError(f"Höchstens {MAX_RECIPIENTS} Empfänger je Serienbrief.")
    contacts = contacts_for(owner["id"], ids)
    if not contacts:
        raise SerialError("Die ausgewählten Empfänger wurden nicht gefunden.")
    subject = documents.clean_text(subject, 300).replace("\n", " ").strip()
    message = documents.clean_text(message, 5000)
    if mode == "mail":
        if not subject:
            raise SerialError("Bitte geben Sie einen Betreff für die E-Mail ein.")
        if not any(c["email"] for c in contacts):
            raise SerialError("Keiner der ausgewählten Empfänger hat eine E-Mail-Adresse.")
    elif doc["layout"] == "letter" and not any(has_address(c) for c in contacts):
        raise SerialError("Keiner der ausgewählten Empfänger hat eine Postanschrift. Bitte ergänzen Sie die Anschriften "
                          "im Adressbuch.")
    _cleanup_jobs()
    with _lock:
        if any(j.owner_id == owner["id"] and j.active for j in _jobs.values()):
            raise SerialError("Es läuft bereits ein Serienbrief. Bitte warten Sie, bis er fertig ist.")
        # pro Benutzer nur das letzte Ergebnis aufheben (Speicher)
        for k in [k for k, j in _jobs.items() if j.owner_id == owner["id"]]:
            del _jobs[k]
        job = Job(id=secrets.token_urlsafe(16), owner_id=owner["id"], doc_id=doc["id"], title=doc["title"], mode=mode,
                  total=len(contacts))
        _jobs[job.id] = job
    _pool.submit(_run, job, dict(owner), doc, contacts, duplex, subject, message, expiry_days, lang)
    return job


def cancel(job: Job) -> None:
    job.cancel = True


def _run(job: Job, owner: dict, doc: dict, contacts: list, duplex: bool, subject: str, message: str,
         expiry_days: int, lang: str) -> None:
    job.status = "running"
    try:
        if job.mode == "mail":
            _run_mail(job, owner, doc, contacts, subject, message, expiry_days, lang)
        else:
            _run_files(job, owner, doc, contacts, duplex)
        if job.cancel:
            job.status, job.result = "cancelled", None
        elif job.status == "running":
            job.status = "done"
    except SerialError as e:
        job.status, job.error, job.result = "error", str(e), None
    except documents.DocumentError as e:
        job.status, job.error, job.result = "error", str(e), None
    except Exception:
        log.exception("Serienbrief %s fehlgeschlagen", job.id)
        job.status, job.error, job.result = "error", "Der Serienbrief konnte nicht erstellt werden.", None
    finally:
        job.finished = time.time()
        _cleanup_jobs()


def _run_files(job: Job, owner: dict, doc: dict, contacts: list, duplex: bool) -> None:
    pdfs: list[bytes] = []
    names: list[str] = []
    size = 0
    for c in contacts:
        if job.cancel:
            return
        if doc["layout"] == "letter" and not has_address(c):
            job.skipped.append(label(c))
        else:
            pdf = render_letter(doc, c, owner)
            size += len(pdf)
            if size > MAX_RESULT:
                raise SerialError("Das Ergebnis wird zu groß. Bitte wählen Sie weniger Empfänger aus.")
            pdfs.append(pdf)
            names.append(label(c))
        job.done += 1
    if not pdfs:
        raise SerialError("Für keinen der Empfänger konnte ein Brief erstellt werden (Postanschrift fehlt).")
    base = _safe_file(doc["title"])
    if job.mode == "print":
        job.result = merge(pdfs, duplex)
        job.filename = f"{base} - Serienbrief.pdf"
    else:
        buf = io.BytesIO()
        used: set[str] = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i, (pdf, n) in enumerate(zip(pdfs, names), 1):
                fn = f"{i:03d} {_safe_file(n)}.pdf"
                while fn in used:
                    fn = fn[:-4] + "_.pdf"
                used.add(fn)
                z.writestr(fn, pdf)
        job.result = buf.getvalue()
        job.filename = f"{base} - Serienbrief.zip"


def _run_mail(job: Job, owner: dict, doc: dict, contacts: list, subject: str, message: str, expiry_days: int,
              lang: str) -> None:
    owner_row = db.one("SELECT * FROM users WHERE id=?", owner["id"])
    if not owner_row:
        raise SerialError("Benutzer nicht gefunden.")
    lh, _ = letterheads.resolve(doc["meta"].get("letterhead_id"), owner["id"])
    for c in contacts:
        if job.cancel:
            return
        job.done += 1
        email = (c["email"] or "").strip()
        if not email:
            job.skipped.append(label(c))
            continue
        try:
            values = letterheads.sender_values(lh, owner_row)
            values.update(letterheads.recipient_values(c))
            pdf = render_letter(doc, c, owner_row)
            up = storage.upload_from_bytes("user", str(owner["id"]), documents.pdf_filename(doc), pdf)
            pid = services.create_package(owner_row, kind="transfer", recipients=[email],
                                          subject=letterheads.fill_text(subject, values),
                                          body=letterheads.fill_text(message, values), upload_ids=[up],
                                          expiry_days=expiry_days, max_downloads=0, notify_access=False,
                                          allow_reply=False, lang=lang)
            if db.one("SELECT 1 FROM events WHERE package_id=? AND type='mail_failed'", pid):
                job.failed.append(f"{label(c)} <{email}>: E-Mail konnte nicht zugestellt werden")
            else:
                job.sent += 1
        except (services.ServiceError, storage.UploadError, mailer.MailError) as e:
            job.failed.append(f"{label(c)} <{email}>: {e}")
        except documents.DocumentError as e:
            raise SerialError(str(e)) from None
        except Exception:
            # Unerwarteter Fehler bei einem Empfänger: protokollieren, vermerken und mit den übrigen weitermachen,
            # damit sichtbar bleibt, wer seinen Brief bereits erhalten hat.
            log.exception("Serienbrief %s: Versand an Kontakt %s fehlgeschlagen", job.id, c["id"])
            job.failed.append(f"{label(c)} <{email}>: unerwarteter Fehler (Details im Protokoll)")
    if not job.sent and not job.cancel:
        job.status = "error"
        job.error = ("Es wurde keine E-Mail versendet." if not job.failed else
                     "Keine der E-Mails konnte versendet werden. Bitte prüfen Sie die E-Mail-Einstellungen unter System.")
