"""Texte für Empfängerportal und Empfänger-Mails (Deutsch/Englisch)."""

STRINGS: dict[str, dict[str, str]] = {
    "de": {
        "files_from": "{sender} hat Ihnen Dateien gesendet",
        "secure_from": "{sender} hat Ihnen eine vertrauliche Nachricht gesendet",
        "upload_invite": "{sender} bittet Sie, Dateien bereitzustellen",
        "mail_files_intro": "{sender} ({email}) hat Ihnen über {brand} Dateien bereitgestellt.",
        "mail_secure_intro": "{sender} ({email}) hat Ihnen über {brand} eine vertrauliche Nachricht gesendet.",
        "mail_secure_pw": "Zum Öffnen benötigen Sie ein Passwort. Dieses erhalten Sie separat vom Absender "
                          "(z. B. telefonisch). Das Passwort wird niemals per E-Mail versendet.",
        "mail_upload_intro": "{sender} ({email}) bittet Sie, über den folgenden Link Dateien sicher hochzuladen.",
        "mail_message": "Nachricht",
        "mail_files": "Dateien",
        "mail_button_files": "Dateien herunterladen",
        "mail_button_secure": "Nachricht öffnen",
        "mail_button_upload": "Dateien hochladen",
        "mail_valid_until": "Der Link ist gültig bis {date}.",
        "mail_valid_short": "Bitte beachten: Der Link ist nur {duration} gültig – bis {date} Uhr.",
        "mail_link_hint": "Falls die Schaltfläche nicht funktioniert, kopieren Sie diesen Link in Ihren Browser:",
        "mail_footer": "Diese Nachricht wurde über {brand} versendet.\nDie Inhalte liegen auf einem Server "
                       "des Absenders und nicht bei einem Cloud-Anbieter.",
        "files": "Dateien",
        "download": "Herunterladen",
        "download_all": "Alle als ZIP herunterladen",
        "valid_until": "Verfügbar bis",
        "from": "Von",
        "subject": "Betreff",
        "message": "Nachricht",
        "password": "Passwort",
        "open": "Öffnen",
        "password_needed": "Diese Sendung ist passwortgeschützt. Das Passwort hat Ihnen der Absender separat mitgeteilt.",
        "wrong_password": "Das Passwort ist falsch. Verbleibende Versuche: {left}",
        "locked": "Der Zugang wurde nach zu vielen Fehlversuchen gesperrt. Bitte wenden Sie sich an den Absender.",
        "too_many": "Zu viele Versuche. Bitte warten Sie einige Minuten.",
        "not_found_title": "Nicht verfügbar",
        "not_found": "Diese Sendung existiert nicht oder ist abgelaufen und wurde gelöscht.",
        "limit_reached": "Die maximale Anzahl an Downloads für diese Datei wurde erreicht.",
        "infected": "Gesperrt (Schadsoftware gefunden)",
        "reply": "Sicher antworten",
        "reply_text": "Ihre Antwort",
        "reply_files": "Dateien anhängen (optional)",
        "send": "Senden",
        "reply_sent": "Ihre Antwort wurde verschlüsselt übermittelt. Der Absender wurde benachrichtigt.",
        "replies": "Bisherige Antworten",
        "your_name": "Ihr Name",
        "your_email": "Ihre E-Mail-Adresse",
        "choose_files": "Dateien auswählen oder hierher ziehen",
        "upload_title": "Dateien bereitstellen",
        "upload_done": "Vielen Dank! Ihre Dateien wurden übermittelt. {owner} wurde benachrichtigt.",
        "upload_encrypted": "Ihre Dateien werden verschlüsselt gespeichert und können nur von {owner} geöffnet werden.",
        "upload_wait": "Bitte warten, bis alle Dateien vollständig hochgeladen sind.",
        "lock_session": "Fertig – wieder mit Passwort sperren",
        "secure_hint": "Diese Nachricht ist verschlüsselt gespeichert und nur mit dem Passwort lesbar.",
        "imprint": "Impressum",
        "privacy": "Datenschutz",
        "size": "Größe",
        "remaining": "noch {n} Downloads",
        "message_optional": "Nachricht (optional)",
        "mail_reply_from": "Antwort von {email}",
        "sign_invite": "{sender} bittet Sie um Ihre Unterschrift",
        "sign_subject": "Bitte unterschreiben: {title}",
        "sign_mail_intro": "{sender} ({email}) bittet Sie, das Dokument „{title}“ elektronisch zu unterschreiben. "
                           "Über den Link sehen Sie das Dokument und unterschreiben mit Finger oder Maus – "
                           "ohne Anmeldung und ohne zusätzliche Software.",
        "sign_button": "Dokument ansehen und unterschreiben",
        "sign_fes_note": "Es handelt sich um eine fortgeschrittene elektronische Signatur (FES): Nach der Eingabe des "
                         "Zugangscodes wird ein Zertifikat auf Ihren Namen ausgestellt und das Dokument digital "
                         "signiert.",
        "sign_fes_reason": "Fortgeschrittene elektronische Signatur – {title}",
        "sign_fes_failed": "Die digitale Signatur konnte nicht erstellt werden. Bitte versuchen Sie es in einigen "
                           "Minuten erneut.",
        "sign_fes_badge": "Fortgeschrittene elektronische Signatur (FES)",
        "sign_fes_info": "Ihre Unterschrift wird mit einem nur für Sie ausgestellten Zertifikat digital signiert. "
                         "Jede spätere Änderung am Dokument wird dadurch sichtbar.",
        "sign_code_needed": "Zum Öffnen benötigen Sie einen Zugangscode. Diesen erhalten Sie separat vom Absender "
                            "(z. B. telefonisch).",
        "sign_heading": "{sender} bittet Sie um Ihre Unterschrift",
        "sign_pages": "Dokument ({n} Seiten)",
        "sign_page": "Seite {n}",
        "sign_download_original": "Dokument als PDF herunterladen",
        "sign_your_name": "Ihr vollständiger Name",
        "sign_draw": "Unterschreiben Sie hier mit dem Finger oder der Maus",
        "sign_clear": "Neu zeichnen",
        "sign_submit": "Verbindlich unterschreiben",
        "sign_decline_toggle": "Unterschrift ablehnen",
        "sign_decline_reason": "Begründung (optional, wird dem Absender mitgeteilt)",
        "sign_decline_submit": "Ablehnen",
        "sign_declined": "Sie haben die Unterschrift abgelehnt. Der Absender wurde benachrichtigt.",
        "sign_was_declined": "Die Unterschrift für dieses Dokument wurde abgelehnt.",
        "sign_done": "Vielen Dank! Sie haben „{title}“ am {date} unterschrieben. Der Absender wurde benachrichtigt.",
        "sign_download": "Unterschriebenes Dokument herunterladen",
        "sign_copy_until": "Ihre Kopie können Sie bis {date} herunterladen.",
        "sign_done_subject": "Unterschrieben: {title}",
        "sign_done_title": "Ihre Unterschrift ist eingegangen",
        "sign_done_mail": "Sie haben das Dokument „{title}“ von {sender} am {date} elektronisch unterschrieben. "
                          "Über den Link laden Sie Ihre Kopie mit Prüfprotokoll herunter.",
        "sign_placed": "Ihre Unterschrift wird an der markierten Stelle eingefügt.",
        "sign_sheet": "Ihre Unterschrift wird auf einem Unterschriftenblatt am Ende des Dokuments angefügt.",
        "sign_legal": "Einfache elektronische Signatur: Name, Zeitpunkt, IP-Adresse und Browser werden im "
                      "Prüfprotokoll des Dokuments festgehalten.",
        "sign_name_missing": "Bitte geben Sie Ihren Namen ein.",
        "sign_missing": "Bitte unterschreiben Sie im Feld.",
        "sign_consent_missing": "Bitte bestätigen Sie, dass Sie das Dokument gelesen haben.",
        "sign_not_pending": "Dieses Dokument kann nicht mehr unterschrieben werden.",
        "sign_not_found": "Diese Anfrage existiert nicht, wurde zurückgezogen oder ist abgelaufen.",
        "sign_code_title": "Zugangscode",
        "sign_code_hint": "Dieses Dokument ist geschützt. Den Zugangscode hat Ihnen der Absender separat mitgeteilt.",
        "wrong_code": "Der Zugangscode ist falsch. Verbleibende Versuche: {left}",
        "sign_until": "Unterschrift möglich bis {date}",
        "sign_here": "Ihre Unterschrift",
    },
    "en": {
        "files_from": "{sender} sent you files",
        "secure_from": "{sender} sent you a confidential message",
        "upload_invite": "{sender} is asking you to provide files",
        "mail_files_intro": "{sender} ({email}) has shared files with you via {brand}.",
        "mail_secure_intro": "{sender} ({email}) has sent you a confidential message via {brand}.",
        "mail_secure_pw": "You need a password to open it. The sender will give it to you separately "
                          "(e.g. by phone). The password is never sent by e-mail.",
        "mail_upload_intro": "{sender} ({email}) is asking you to upload files securely using the link below.",
        "mail_message": "Message",
        "mail_files": "Files",
        "mail_button_files": "Download files",
        "mail_button_secure": "Open message",
        "mail_button_upload": "Upload files",
        "mail_valid_until": "The link is valid until {date}.",
        "mail_valid_short": "Please note: the link is only valid for {duration} – until {date}.",
        "mail_link_hint": "If the button does not work, copy this link into your browser:",
        "mail_footer": "This message was sent via {brand}.\nThe content is stored on the sender's own server, "
                       "not with a cloud provider.",
        "files": "Files",
        "download": "Download",
        "download_all": "Download all as ZIP",
        "valid_until": "Available until",
        "from": "From",
        "subject": "Subject",
        "message": "Message",
        "password": "Password",
        "open": "Open",
        "password_needed": "This delivery is password protected. The sender has given you the password separately.",
        "wrong_password": "Wrong password. Attempts left: {left}",
        "locked": "Access has been locked after too many failed attempts. Please contact the sender.",
        "too_many": "Too many attempts. Please wait a few minutes.",
        "not_found_title": "Not available",
        "not_found": "This delivery does not exist or has expired and was deleted.",
        "limit_reached": "The maximum number of downloads for this file has been reached.",
        "infected": "Blocked (malware detected)",
        "reply": "Reply securely",
        "reply_text": "Your reply",
        "reply_files": "Attach files (optional)",
        "send": "Send",
        "reply_sent": "Your reply has been transmitted encrypted. The sender has been notified.",
        "replies": "Previous replies",
        "your_name": "Your name",
        "your_email": "Your e-mail address",
        "choose_files": "Choose files or drop them here",
        "upload_title": "Provide files",
        "upload_done": "Thank you! Your files have been transmitted. {owner} has been notified.",
        "upload_encrypted": "Your files are stored encrypted and can only be opened by {owner}.",
        "upload_wait": "Please wait until all files have been uploaded completely.",
        "lock_session": "Done – lock with password again",
        "secure_hint": "This message is stored encrypted and can only be read with the password.",
        "imprint": "Imprint",
        "privacy": "Privacy",
        "size": "Size",
        "remaining": "{n} downloads left",
        "message_optional": "Message (optional)",
        "mail_reply_from": "Reply from {email}",
        "sign_invite": "{sender} is asking for your signature",
        "sign_subject": "Please sign: {title}",
        "sign_mail_intro": "{sender} ({email}) is asking you to sign the document “{title}” electronically. "
                           "Use the link to view the document and sign with your finger or mouse – no account "
                           "and no extra software needed.",
        "sign_button": "View and sign the document",
        "sign_fes_note": "This is an advanced electronic signature (AdES): after entering the access code, a "
                         "certificate is issued in your name and the document is digitally signed.",
        "sign_fes_reason": "Advanced electronic signature – {title}",
        "sign_fes_failed": "The digital signature could not be created. Please try again in a few minutes.",
        "sign_fes_badge": "Advanced electronic signature (AdES)",
        "sign_fes_info": "Your signature is digitally signed with a certificate issued only for you. Any later "
                         "change to the document becomes visible.",
        "sign_code_needed": "You need an access code to open it. The sender will give it to you separately "
                            "(e.g. by phone).",
        "sign_heading": "{sender} is asking for your signature",
        "sign_pages": "Document ({n} pages)",
        "sign_page": "Page {n}",
        "sign_download_original": "Download the document as PDF",
        "sign_your_name": "Your full name",
        "sign_draw": "Sign here with your finger or mouse",
        "sign_clear": "Clear",
        "sign_submit": "Sign now",
        "sign_decline_toggle": "Decline to sign",
        "sign_decline_reason": "Reason (optional, will be passed on to the sender)",
        "sign_decline_submit": "Decline",
        "sign_declined": "You have declined to sign. The sender has been notified.",
        "sign_was_declined": "Signing this document was declined.",
        "sign_done": "Thank you! You signed “{title}” on {date}. The sender has been notified.",
        "sign_download": "Download the signed document",
        "sign_copy_until": "You can download your copy until {date}.",
        "sign_done_subject": "Signed: {title}",
        "sign_done_title": "Your signature has been received",
        "sign_done_mail": "You signed the document “{title}” from {sender} electronically on {date}. "
                          "Use the link to download your copy including the audit trail.",
        "sign_placed": "Your signature will be placed at the marked position.",
        "sign_sheet": "Your signature will be added on a signature page at the end of the document.",
        "sign_legal": "Simple electronic signature: name, time, IP address and browser are recorded in the "
                      "document's audit trail.",
        "sign_name_missing": "Please enter your name.",
        "sign_missing": "Please sign in the box.",
        "sign_consent_missing": "Please confirm that you have read the document.",
        "sign_not_pending": "This document can no longer be signed.",
        "sign_not_found": "This request does not exist, has been withdrawn or has expired.",
        "sign_code_title": "Access code",
        "sign_code_hint": "This document is protected. The sender has given you the access code separately.",
        "wrong_code": "Wrong access code. Attempts left: {left}",
        "sign_until": "Can be signed until {date}",
        "sign_here": "Your signature",
    },
}

LANGS = {"de": "Deutsch", "en": "English"}


def t(lang: str, key: str, **kw) -> str:
    table = STRINGS.get(lang) or STRINGS["de"]
    text = table.get(key) or STRINGS["de"].get(key, key)
    return text.format(**kw) if kw else text


def fmt_date(ts: int, lang: str = "de") -> str:
    import datetime
    d = datetime.datetime.fromtimestamp(ts)
    return d.strftime("%d.%m.%Y %H:%M") if lang == "de" else d.strftime("%Y-%m-%d %H:%M")


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)
