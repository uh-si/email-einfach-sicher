"""Mailversand über einen Exchange Server im eigenen Netz (Exchange Web Services, EWS).

Ein Dienstkonto meldet sich am Exchange Server an (NTLM oder Basic) und sendet im Namen des jeweiligen Benutzers:
- „impersonation“: das Dienstkonto hat die Rolle ApplicationImpersonation (empfohlen, wie bei Microsoft 365)
- „delegate“: das Dienstkonto hat auf die Postfächer „Senden als“ und Vollzugriff

Die Mail wird als fertige MIME-Nachricht übergeben – sie sieht also genauso aus wie beim Versand über SMTP.
Auf Wunsch legt Exchange eine Kopie in „Gesendete Elemente“ des Absenders ab.
"""
import threading

import requests

from . import tlsconf


class ExchangeError(Exception):
    pass


_lock = threading.Lock()
_verify = {"value": True}


class _Adapter(requests.adapters.HTTPAdapter):
    """Setzt die TLS-Prüfung (eigene CA oder abgeschaltet) für alle EWS-Anfragen."""

    def send(self, request, **kwargs):
        kwargs["verify"] = _verify["value"]
        return super().send(request, **kwargs)


def _setup(s: dict):
    from exchangelib.protocol import BaseProtocol
    BaseProtocol.HTTP_ADAPTER_CLS = _Adapter
    BaseProtocol.TIMEOUT = 60
    _verify["value"] = tlsconf.requests_verify(s["ews_verify_tls"], s["internal_ca_pem"])


def normalize_url(url: str) -> str:
    """Erlaubt auch nur den Servernamen (mail.firma.local) – ergänzt dann https:// und /EWS/Exchange.asmx."""
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    scheme, rest = url.split("://", 1)
    if "/" not in rest.strip("/"):
        url = f"{scheme}://{rest.strip('/')}/EWS/Exchange.asmx"
    return url


def _account(s: dict, sender: str):
    from exchangelib import BASIC, DELEGATE, IMPERSONATION, NTLM, Account, Configuration, Credentials
    if not (s["ews_url"] and s["ews_user"] and s["ews_password"]):
        raise ExchangeError("Der Exchange Server ist nicht vollständig eingerichtet (Adresse, Dienstkonto, Passwort).")
    _setup(s)
    config = Configuration(service_endpoint=normalize_url(s["ews_url"]),
                           credentials=Credentials(s["ews_user"], s["ews_password"]),
                           auth_type=BASIC if s["ews_auth"] == "basic" else NTLM, max_connections=4)
    return Account(primary_smtp_address=sender, config=config, autodiscover=False,
                   access_type=DELEGATE if s["ews_access"] == "delegate" else IMPERSONATION)


def explain(e: Exception, s: dict, sender: str) -> str:
    """Verständliche Fehlermeldung mit Hinweis auf die wahrscheinliche Ursache."""
    from exchangelib import errors as x
    text = str(e) or e.__class__.__name__
    if isinstance(e, x.UnauthorizedError):
        return ("Anmeldung am Exchange Server fehlgeschlagen. Bitte Benutzername (z. B. FIRMA\\svc-ees oder "
                "svc-ees@firma.local) und Passwort des Dienstkontos prüfen und ob die Anmeldeart "
                f"({s['ews_auth'].upper()}) im IIS für das EWS-Verzeichnis aktiviert ist.")
    if isinstance(e, (x.ErrorImpersonateUserDenied, x.ErrorImpersonationFailed)):
        return ("Das Dienstkonto darf nicht im Namen von " + sender + " senden. Bitte in der Exchange-Verwaltungsshell "
                "die Rolle ApplicationImpersonation zuweisen (siehe Anleitung neben den Einstellungen).")
    if isinstance(e, (x.ErrorSendAsDenied, x.ErrorAccessDenied)):
        return ("Exchange verweigert den Versand im Namen von " + sender + ". Bei der Zugriffsart „Senden als“ benötigt "
                "das Dienstkonto auf dieses Postfach die Rechte „Senden als“ und „Vollzugriff“.")
    if isinstance(e, (x.ErrorNonExistentMailbox, x.ErrorInvalidUserPrincipalName)):
        return f"Für {sender} gibt es auf dem Exchange Server kein Postfach."
    if "CERTIFICATE_VERIFY_FAILED" in text or "SSLError" in text or "certificate" in text.lower():
        return ("Das Zertifikat des Exchange Servers wird nicht als vertrauenswürdig erkannt. Hinterlegen Sie unter "
                "„Zertifikat der eigenen Zertifizierungsstelle“ das Stammzertifikat Ihrer Firmen-CA.")
    if isinstance(e, (x.TransportError, requests.exceptions.ConnectionError, OSError)):
        return (f"Der Exchange Server ist nicht erreichbar ({text[:200]}). Bitte Adresse prüfen und ob der Server vom "
                "Docker-Host aus erreichbar ist (DNS, Firewall).")
    return f"Exchange meldet: {text[:400]}"


def send(s: dict, sender: str, mime_bytes: bytes, save_copy: bool) -> None:
    from exchangelib import Message
    with _lock:
        try:
            acc = _account(s, sender)
            m = Message(account=acc, mime_content=mime_bytes)
            # mit Kopie: Exchange legt sie in „Gesendete Elemente“ des Absenders ab
            m.send(save_copy=save_copy)
        except ExchangeError:
            raise
        except Exception as e:  # noqa: BLE001 – exchangelib wirft sehr unterschiedliche Fehlerklassen
            raise ExchangeError(explain(e, s, sender)) from e
