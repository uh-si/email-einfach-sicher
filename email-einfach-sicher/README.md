# email. einfach. sicher.

Für Privatpersonen, Vereine und Firmen: selbst gehosteter, sicherer Versand großer Dateien und vertraulicher Nachrichten
über die eigene Mailadresse (Microsoft 365, Exchange Server oder SMTP), mit Weboberfläche, Empfängerportal,
Verschlüsselung, Upload-Anfragen, Dokument-/Brief-Editor mit eigenen Briefköpfen, Vorlagen, Adressbuch, Serienbrief und PDF-Erzeugung, elektronischer Unterschrift (einfach oder FES), Benutzerübernahme aus dem Active Directory, Scannen mit dem Smartphone, Benutzerverwaltung, 2FA, Virenscan und frei wählbarem Branding (eigener Name im Logo, Spruch „email. einfach. sicher.“ als Untertitel).

**Installation (Ubuntu Server 22.04/24.04):** am einfachsten mit dem grafischen Installationsprogramm
(`installer-programme/`, für Windows, macOS und Linux): IP-Adresse, Benutzer und Passwort des Servers
eingeben, fertig. Es übernimmt auch Updates, Sicherungen, Ports und Erweiterungen.

Alternativ auf dem Server:

```bash
sudo apt install -y unzip
unzip email-einfach-sicher.zip
sudo bash email-einfach-sicher/install.sh
```

Danach geht es im Browser unter `http://<IP-des-Servers>/setup` weiter.
Die ausführliche Anleitung steht in [ANLEITUNG.md](ANLEITUNG.md).

## Aufbau

| Pfad | Inhalt |
|---|---|
| `install.sh`, `update.sh`, `backup.sh`, `manage.sh` | Installation, Aktualisierung, Sicherung, Verwaltung (Ports, Erweiterungen, Wiederherstellung) |
| `installer/` | Quelltext des grafischen Installationsprogramms (Go); bauen mit `bash installer/build.sh` |
| `docker-compose.yml` | Dienste: `app` (Python/FastAPI), `caddy` (HTTPS, Let's Encrypt), `clamav` (Virenscan) |
| `app/ees/` | Anwendung (Routen in `routes/`, Kryptografie in `crypto.py`, Speicher in `storage.py`) |
| `app/editor-src/` | Quelltext des Editors (TipTap); bauen mit `npm ci && npm run build`, Ergebnis `app/ees/static/js/editor.js` |
| `app/ees/templates/` | Weboberfläche, Empfängerportal, Mailvorlage |
| `app/constraints.txt` | Exakte Versionen aller Python-Abhängigkeiten (verhindert Brüche durch neue Bibliotheksversionen) |
| `app/tests/` | End-to-End-Tests (`pip install -r app/requirements.txt pytest && cd app && pytest`) |

Laufzeitdaten liegen nach der Installation unter `/opt/email-einfach-sicher/data` (Datenbank und verschlüsselte Dateien)
und `/opt/email-einfach-sicher/.env` (Hauptschlüssel, Einrichtungscode).
