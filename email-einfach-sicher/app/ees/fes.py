"""Fortgeschrittene elektronische Signatur (FES, Art. 26 eIDAS-Verordnung).

Umsetzung auf dem eigenen Server:
- Identifizierung mit zwei Faktoren: persönlicher Link an die Mailadresse der Person (Besitz) und Zugangscode,
  den der Absender auf anderem Weg mitteilt, z. B. telefonisch (Wissen). Nach mehreren Fehlversuchen wird gesperrt.
- Für jede Unterschrift wird erst nach erfolgreicher Identifizierung und auf ausdrückliche Bestätigung der Person
  ein neues Schlüsselpaar erzeugt. Ein Einmal-Zertifikat auf ihren Namen und ihre Mailadresse wird von der
  Zertifizierungsstelle dieser Installation ausgestellt. Der private Schlüssel wird nur für diese eine Signatur
  verwendet und danach verworfen (nie gespeichert).
- Das PDF erhält eine kryptografische Signatur nach PAdES (PDF Advanced Electronic Signatures) mit SHA-256. Jede
  spätere Änderung des Dokuments macht die Signatur ungültig – das zeigt jeder PDF-Betrachter an.
- Optional bestätigt ein unabhängiger Zeitstempeldienst (RFC 3161) den Zeitpunkt der Signatur.
"""
import datetime
import io
import logging
import threading

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from . import settings

log = logging.getLogger("ees")
_ca_lock = threading.Lock()
DOCUMENT_SIGNING = x509.ObjectIdentifier("1.3.6.1.5.5.7.3.36")  # id-kp-documentSigning (RFC 9336)


class FesError(Exception):
    pass


# ------------------------------------------------------------------ Zertifizierungsstelle der Installation

def _ca_name() -> x509.Name:
    s = settings.get_all()
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, f"{settings.brand_full(s)[:40]} Signatur-CA")]
    if s["org_name"]:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, s["org_name"][:64]))
    return x509.Name(attrs)


def ca() -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    """Zertifizierungsstelle dieser Installation; wird beim ersten Gebrauch erzeugt und (verschlüsselt) in der
    Datenbank gespeichert – sie ist damit auch in der Datenbank-Sicherung enthalten."""
    loaded = _ca_load()
    if loaded:
        return loaded
    with _ca_lock:  # gleichzeitige erste Aufrufe dürfen nicht zwei verschiedene CAs erzeugen
        return _ca_load() or _ca_create()


def _ca_load():
    s = settings.get_all()
    if s["fes_ca_key"] and s["fes_ca_cert"]:
        key = serialization.load_pem_private_key(s["fes_ca_key"].encode(), None)
        return key, x509.load_pem_x509_certificate(s["fes_ca_cert"].encode())
    return None


def _ca_create():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = datetime.datetime.now(datetime.timezone.utc)
    name = _ca_name()
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=365 * 25))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    settings.set_many({
        "fes_ca_key": key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()).decode(),
        "fes_ca_cert": cert.public_bytes(serialization.Encoding.PEM).decode()})
    return key, cert


def ca_pem() -> bytes:
    return ca()[1].public_bytes(serialization.Encoding.PEM)


def ca_fingerprint() -> str:
    fp = ca()[1].fingerprint(hashes.SHA256()).hex().upper()
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2))


# ------------------------------------------------------------------ Einmal-Zertifikat der unterzeichnenden Person

class OneTimeKey:
    """Schlüsselpaar + Zertifikat für genau eine Signatur. Der private Schlüssel existiert nur im Arbeitsspeicher."""

    def __init__(self, name: str, email: str, request_id: int):
        ca_key, ca_cert = ca()
        self.field = f"FES_{request_id}"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.datetime.now(datetime.timezone.utc)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name[:64]),
                             x509.NameAttribute(NameOID.EMAIL_ADDRESS, email[:128]),
                             x509.NameAttribute(NameOID.SERIAL_NUMBER, f"EES-{request_id}")])
        self.cert = (
            x509.CertificateBuilder().subject_name(subject).issuer_name(ca_cert.subject)
            .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365 * 5))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([DOCUMENT_SIGNING, ExtendedKeyUsageOID.EMAIL_PROTECTION]),
                           critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.RFC822Name(email)]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(self.key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
        self.ca_cert = ca_cert

    @property
    def serial(self) -> str:
        return format(self.cert.serial_number, "X")

    def discard(self) -> None:
        self.key = None


def sign_pdf(pdf: bytes, otk: OneTimeKey, *, reason: str, location: str) -> tuple[bytes, bool]:
    """Setzt die PAdES-Signatur (als Ergänzung, ohne das Dokument umzuschreiben). -> (PDF, mit Zeitstempel)"""
    from asn1crypto import keys as akeys
    from asn1crypto import x509 as ax509
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko.sign.fields import SigSeedSubFilter
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    if otk.key is None:
        raise FesError("Der Signaturschlüssel wurde bereits verwendet.")
    key = akeys.PrivateKeyInfo.load(otk.key.private_bytes(serialization.Encoding.DER,
                                                         serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()))
    cert = ax509.Certificate.load(otk.cert.public_bytes(serialization.Encoding.DER))
    ca_cert = ax509.Certificate.load(otk.ca_cert.public_bytes(serialization.Encoding.DER))
    signer = signers.SimpleSigner(signing_cert=cert, signing_key=key,
                                  cert_registry=SimpleCertificateStore.from_certs([ca_cert]))
    tsa_url = (settings.get("fes_tsa_url") or "").strip()
    meta = signers.PdfSignatureMetadata(field_name=otk.field, md_algorithm="sha256", subfilter=SigSeedSubFilter.PADES,
                                        reason=reason[:200], location=location[:200], name=otk.cert.subject
                                        .get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)

    def run(timestamper):
        w = IncrementalPdfFileWriter(io.BytesIO(pdf), strict=False)
        # Metadaten (Info/XMP) unverändert lassen: sonst schreibt pyHanko ein eigenes XMP, und die PDF/A-Angaben
        # (Titel, Producer, pdfaid) passen nicht mehr zusammen
        w._update_meta = lambda: None
        out = io.BytesIO()
        signers.PdfSigner(meta, signer=signer, timestamper=timestamper).sign_pdf(w, output=out)
        return out.getvalue()

    try:
        if tsa_url:
            from pyhanko.sign.timestamps import HTTPTimeStamper
            try:
                return run(HTTPTimeStamper(tsa_url, timeout=15)), True
            except Exception as e:  # noqa: BLE001 – Zeitstempeldienst nicht erreichbar: ohne Zeitstempel signieren
                log.warning("Zeitstempeldienst %s nicht erreichbar: %s", tsa_url, e)
        return run(None), False
    finally:
        otk.discard()


def _who(cert) -> str:
    n = cert.subject.native
    name, mail = n.get("common_name", ""), n.get("email_address", "")
    return f"{name} <{mail}>" if mail else name or cert.subject.human_friendly


def verify(pdf: bytes) -> list[dict]:
    """Prüft alle Signaturen im PDF gegen die Zertifizierungsstelle dieser Installation."""
    from asn1crypto import x509 as ax509
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    root = ax509.Certificate.load(ca()[1].public_bytes(serialization.Encoding.DER))
    out = []
    r = PdfFileReader(io.BytesIO(pdf), strict=False)
    for sig in r.embedded_signatures:
        st = validate_pdf_signature(sig, ValidationContext(trust_roots=[root], allow_fetching=False))
        out.append({"field": sig.field_name, "intact": bool(st.intact), "valid": bool(st.valid),
                    "trusted": bool(st.trusted), "signer": _who(st.signing_cert),
                    "timestamp": bool(st.timestamp_validity), "coverage": str(st.coverage),
                    "modified_after": str(st.modification_level)})
    return out
