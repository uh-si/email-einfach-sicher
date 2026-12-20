<a id="deutsch"></a>

# email. einfach. sicher. – Große Dateien und vertrauliche Nachrichten sicher versenden

**Deutsch · [English](#english)**

[![Lizenz: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/uh-si/email-einfach-sicher)](https://github.com/uh-si/email-einfach-sicher/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/uh-si/email-einfach-sicher/total)](https://github.com/uh-si/email-einfach-sicher/releases)
![Plattform](https://img.shields.io/badge/server-Ubuntu%2022.04%20%7C%2024.04-blue)
![Synology](https://img.shields.io/badge/Synology-Docker--Image%20(Intel%2FAMD)-blue)
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-uhsi-yellow)](https://buymeacoffee.com/uhsi)

![email. einfach. sicher.](assets/promo-overview-de.png)

**Download:** [`email-einfach-sicher-<Version>.zip` unter Releases](https://github.com/uh-si/email-einfach-sicher/releases/latest) – enthält die Installationsprogramme für Windows, macOS (Apple-Chip und Intel) und Linux, die Software und beide Anleitungen. Die Installationsprogramme liegen nicht im Repository, sie lassen sich aus `email-einfach-sicher/installer/` neu bauen.

Version 2.0.0 · © U. Hartung

<p align="center"><a href="https://buymeacoffee.com/uhsi"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="60"></a><br><sub>Gefällt Ihnen die Software? Über einen Kaffee freue ich mich.</sub></p>

**email. einfach. sicher.** ist eine selbst gehostete Software für den **sicheren Versand großer Dateien** und **vertraulicher Nachrichten** – für Privatpersonen und Familien, Vereine sowie Selbstständige und Firmen. Sie läuft auf Ihrem eigenen **Ubuntu-Server** oder als fertiges **Docker-Image auf einem Synology NAS** und versendet Mails über **Ihre bestehende Mailadresse** (Microsoft 365, Exchange Server oder SMTP). Die Inhalte bleiben auf Ihrem Server und liegen bei keinem Cloud-Anbieter.

Installiert wird mit einem **grafischen Installationsprogramm** von Windows, macOS oder Linux aus – Linux-Kenntnisse sind nicht nötig. Danach arbeiten Sie und alle Benutzer im Browser, am PC, auf dem Tablet oder auf dem Smartphone. Eine App ist nicht nötig.

Die Weboberfläche ist auf **Deutsch**. Empfängerportal und Empfänger-Mails gibt es auf **Deutsch und Englisch**, wählbar je Sendung.

![Weboberfläche: Übersicht mit den letzten Sendungen](assets/screenshot-weboberflaeche.png)
*Die Weboberfläche – Übersicht mit den letzten Sendungen (Beispieldaten)*

## Zwei Versionen

| | **Ubuntu-Server** | **Synology NAS (Docker-Image)** |
|---|---|---|
| Für | gemieteten oder eigenen Server mit Ubuntu Server 22.04/24.04 | Synology-NAS mit Intel- oder AMD-Prozessor, DSM 7.2 oder neuer, mindestens 4 GB RAM |
| Installation | grafisches Installationsprogramm (Windows, macOS, Linux) oder `install.sh` | Container Manager mit fertiger Compose-Datei, Image `ghcr.io/uh-si/email-einfach-sicher` |
| HTTPS | automatisch mit Let's Encrypt | Let's Encrypt über Router-Weiterleitung 80/443 oder Reverse-Proxy von DSM |
| Updates | per Klick im Installationsprogramm oder `update.sh` | vollautomatisch mit `nas-update.sh` im DSM-Aufgabenplaner, mit Sicherung und automatischer Rückkehr bei Fehlern |
| Funktionen | alle | alle |

Sicherungen sind zwischen beiden Versionen austauschbar, ein Umzug vom Ubuntu-Server auf das NAS und zurück ist also möglich.

Ausführlich und bebildert: **`Installationsanleitung.pdf`** (Voraussetzungen, Installation, Microsoft 365, Exchange, Active Directory, Sicherung, Updates) und **`Bedienungsanleitung.pdf`** (tägliche Arbeit für Benutzer und Administratoren). Alle Änderungen je Version stehen in **`CHANGELOG.txt`**.

## Inhalt

| Datei / Ordner | Zweck |
|---|---|
| Installationsprogramme | Für Windows, macOS und Linux (nur im Release-ZIP, nicht im Repository). Die Software ist eingebettet, je System also nur eine Datei. |
| `Installationsanleitung.pdf` / `Bedienungsanleitung.pdf` | Bebilderte Anleitungen (Deutsch) |
| `CHANGELOG.txt` | Änderungsprotokoll ab Version 1.7.0 (Deutsch, dann Englisch) |
| `email-einfach-sicher/` | Die Software: Installations-, Update-, Sicherungs- und Verwaltungsskripte, `docker-compose.yml` |
| `email-einfach-sicher/app/` | Anwendung (Python/FastAPI), Weboberfläche, Empfängerportal, Tests |
| `email-einfach-sicher/installer/` | Quellcode des Installationsprogramms (Go). Neu bauen mit `bash installer/build.sh` |
| `email-einfach-sicher/synology/` | Compose-Datei und Update-Skript für das fertige Docker-Image auf einem Synology NAS |
| `email-einfach-sicher/ANLEITUNG.md` | Anleitung als Markdown, auch für die Installation auf der Kommandozeile |
| `assets/` | Bilder für diese Seite |

## Kurzanleitung

1. Das Release-ZIP herunterladen, entpacken und im Ordner `installer-programme` das passende Programm starten:
   - Windows: `email-einfach-sicher-installer-windows.exe`
   - Mac mit Apple-Chip: `email-einfach-sicher-installer-mac-apple-silicon`, Mac mit Intel: `email-einfach-sicher-installer-mac-intel`
   - Linux: `email-einfach-sicher-installer-linux`
   - Warnt Windows mit „Der Computer wurde durch Windows geschützt“, **„Weitere Informationen → Trotzdem ausführen“** wählen, denn das Programm ist nicht digital signiert. Auf dem Mac mit **Rechtsklick → Öffnen** starten.
2. Im Browser **IP-Adresse**, **Benutzername** und **Passwort** des Ubuntu-Servers eingeben und **Verbinden** klicken. Beim ersten Mal wird der Fingerabdruck des Servers angezeigt und bestätigt.
3. Reiter **Installieren & Update**: Das Programm prüft den Server, dann **Installation starten**. Docker wird automatisch eingerichtet; beim ersten Mal dauert das 5–10 Minuten.
4. Den **Einrichtungsassistenten** öffnen (Link in der Übersicht) und Domain, Administratorkonto und Mailversand (Microsoft 365, Exchange Server oder SMTP) einrichten.
5. Danach im Installationsprogramm unter **Sicherung** eine Sicherung erstellen und auf den PC herunterladen. Sie enthält den Hauptschlüssel.

Dasselbe Programm verwenden Sie später für **Updates, Sicherungen, Ports und Erweiterungen**.

Alternativ auf dem Server (Kommandozeile):

```bash
sudo apt install -y unzip
unzip email-einfach-sicher-2.0.0.zip
sudo bash email-einfach-sicher/install.sh
```

Danach geht es im Browser unter `http://<IP-des-Servers>/setup` weiter.

### Synology NAS: fertiges Docker-Image

Ab Version 1.7.2 gibt es zu jedem Release auch ein fertiges Docker-Image für **Synology-NAS mit Intel- oder AMD-Prozessor** (DSM 7.2 oder neuer, beschrieben für DSM 7.4.1, Container Manager, **mindestens 4 GB Arbeitsspeicher** wegen des Virenscanners): `ghcr.io/uh-si/email-einfach-sicher:<Version>`.

1. In der File Station den Ordner `docker/email-einfach-sicher` und darin die Unterordner `data` und `caddy` anlegen (der Container Manager legt sie nicht selbst an).
2. Container Manager → **Projekt → Erstellen**, Pfad `/docker/email-einfach-sicher`, Inhalt von [`email-einfach-sicher/synology/docker-compose.yml`](email-einfach-sicher/synology/docker-compose.yml) einfügen. Ports (Vorgabe 8080/8443) und Netzwerkanschluss lassen sich oben in der Datei unter `x-einstellungen` frei einstellen.
3. Den Einrichtungscode ablesen: Container Manager → **Container** → `email-einfach-sicher-app-1` doppelklicken (oder markieren → **Details**) → Reiter **Protokoll**. Dann `http://<IP-des-NAS>:8080` öffnen. Der Einrichtungsassistent fragt, ob Sie **neu einrichten** oder **aus einer Sicherung wiederherstellen** möchten (auch aus einer Ubuntu-Installation oder einer älteren Version).
4. Für **vollautomatische Updates** [`nas-update.sh`](https://raw.githubusercontent.com/uh-si/email-einfach-sicher/main/email-einfach-sicher/synology/nas-update.sh) (Rohdaten-Link: Rechtsklick → „Speichern unter“, oder aus der ZIP-Datei) in den Projektordner kopieren und im DSM-Aufgabenplaner täglich als `root` ausführen lassen: `sh /volume1/docker/email-einfach-sicher/nas-update.sh` (`volume1` durch das Volume Ihres Ordners `docker` ersetzen). Das Skript findet neue Versionen auf GitHub selbst, holt die wöchentlich neu gebauten Images mit Systemupdates, legt vorher eine Sicherung an und kehrt bei Problemen automatisch zur alten Version zurück.

Sicherungen lädt der Administrator unter **System → Sicherung** herunter; sie lassen sich auch auf einem Ubuntu-Server mit `manage.sh` zurückspielen. Details: Installationsanleitung, Kapitel 10.

## Voraussetzungen

- **Server:** Ubuntu Server 22.04 oder 24.04, mindestens 2 GB Arbeitsspeicher, **empfohlen 4 GB** (der Virenscanner braucht allein ca. 2 GB)
- **Eigene Domain oder Subdomain** (z. B. `transfer.ihre-domain.de`) mit A-Eintrag auf den Server
- **Feste öffentliche IPv4-Adresse**, kein DS-Lite/CGNAT, oder ein gemieteter Server
- **Ports 80 und 443/TCP** dauerhaft aus dem Internet erreichbar (Let's Encrypt). Andere Ports sind einstellbar, z. B. hinter einem Router.
- **SSH-Zugang** mit einem Benutzer mit `sudo`-Rechten
- **Mail:** Microsoft 365 (einmalige App-Registrierung), ein Exchange Server im eigenen Netz (Dienstkonto) oder SMTP-Zugangsdaten

Für eine rein interne Nutzung genügen ein interner DNS-Name und ein vorgeschalteter Reverse-Proxy. Details: Installationsanleitung, Kapitel 2.

## Highlights

- **Läuft auf PC, Tablet und Smartphone** – für Benutzer, Administratoren und Empfänger, direkt im Browser (Safari, Chrome, Edge …). **Keine App nötig.** Breite Tabellen werden auf dem Handy zu Karten, nichts wird abgeschnitten. Auf Wunsch als Symbol auf dem Home-Bildschirm.
- **Scannen mit dem Smartphone:** Briefe und Belege mit der Handykamera fotografieren. Das Blatt wird erkannt, zugeschnitten und gerade gerückt, wahlweise als kontrastreiches Dokument, in Graustufen oder in Farbe. Mehrseitig, gespeichert als PDF/A im A4-Format. Die Bilder werden im Browser bearbeitet, Standortdaten entfernt.
- **Unterschrift mit dem Finger:** Die Person öffnet den Link auf dem Handy und unterschreibt auf dem Bildschirm – ohne Konto, ohne App.
- **Empfänger brauchen nichts:** kein Konto, keine Software. Sie bekommen eine Mail von Ihrer gewohnten Adresse mit ihrem persönlichen Link, auf Deutsch oder Englisch.
- **Große Dateien ohne Ärger:** Dateien einfach hineinziehen oder antippen, bis 5 GB je Datei (einstellbar). Bricht die Verbindung ab, wird der Upload fortgesetzt.
- **Ihre Mailadresse, Ihr Server:** Versand über Microsoft 365, Exchange oder SMTP. Kein Cloud-Anbieter sieht Ihre Dateien.
- **Briefe wie aus dem Büro:** Word-Dateien öffnen, Briefe nach DIN 5008 mit eigenem Briefkopf, Serienbrief, PDFs im Archivstandard PDF/A-2b.
- **Immer im Bild:** Mail, sobald ein Empfänger öffnet oder herunterlädt, und ein lückenloses Protokoll.
- **Passwortgenerator** für gut diktierbare Passwörter wie `Kiwi-Turm-Regen-42` – praktisch, wenn Sie das Passwort am Telefon durchgeben.

![Auf dem Smartphone](assets/promo-mobile-de.png)

## Alle Funktionen

- **Neue Nachricht:** ein Menüpunkt für beides – oben in der Maske wählen Sie *Dateien senden* oder *Vertrauliche Nachricht*
- **Dateien senden:** große Dateien (Standard bis 5 GB je Datei, einstellbar) als Download-Link; abgebrochene Uploads werden fortgesetzt
- **Vertrauliche Nachricht:** Text und Anhänge verschlüsselt; der Empfänger öffnet sie nur mit dem Passwort, das Sie ihm separat mitteilen. Er kann verschlüsselt antworten, auch mit Dateien.
- **Upload-Anfragen:** Externe senden Ihnen Dateien über einen Link, optional verschlüsselt. Gültigkeit in Tagen oder Minuten (z. B. nur 15 Minuten).
- **Abruf und Nachweis:** Benachrichtigung beim Öffnen, lückenloses Protokoll (wer, wann, welche IP-Adresse), Ablaufdatum mit automatischer Löschung, optionales Download-Limit

![Dokumente und Briefe](assets/promo-documents-de.png)

- **Dokumente und Briefe:** Editor wie in Word, Word-Dateien übernehmen, Vorlagen mit Platzhaltern, Ergebnis als PDF an eine Sendung anhängen
  - **eigene Briefköpfe** nach DIN 5008 in vier Designs mit Live-Vorschau, eigenem Logo oder eigenem Briefpapier (PDF)
  - **Adressbuch** mit Anschrift und Anrede, Import aus Outlook (CSV) und vCard, Textbausteine, gezeichnete oder eingescannte Unterschrift
  - **Serienbrief:** als ein PDF zum Drucken, als ZIP mit einem PDF je Empfänger oder per E-Mail an jeden einzeln
- **Scannen mit dem Smartphone:** Briefe und Belege fotografieren; die Seite wird automatisch zugeschnitten, gerade gerückt und als PDF gespeichert

![Unterschreiben lassen](assets/promo-signing-de.png)

- **Unterschreiben lassen:** Verträge, Vollmachten oder Formulare im Browser mit Finger oder Maus unterschreiben lassen, ohne Konto und ohne App. Sie erhalten das unterschriebene PDF mit Prüfprotokoll.
  - wahlweise **einfache** oder **fortgeschrittene elektronische Signatur (FES)** mit Zertifikat, Zugangscode und Zeitstempel
  - mehrere Unterzeichner nacheinander, Signaturprüfung direkt in der Oberfläche
- **Benutzerverwaltung:** mehrere Benutzer mit eigener Absenderadresse, Administratoren, Einladung per Mail, **Übernahme ausgewählter Benutzer aus dem Active Directory**
- **Mailversand:** über **Microsoft 365**, einen **Exchange Server im eigenen Netz** oder **SMTP** – SPF, DKIM und Zustellbarkeit Ihrer Domain bleiben unverändert
- **Zwei-Faktor-Anmeldung** mit Authenticator-App, auf Wunsch für alle vorgeschrieben
- **Virenscan** mit ClamAV für Dateien von außen (optional auch eigene Uploads)
- **Branding:** eigener Name im Logo, Logo, Farben, Texte, Impressum und Datenschutz, vier Designs (Modern, Hell, Business, Dunkel)
- **Updates im Blick:** Unter *System* prüft **Nach Updates suchen** auf Klick, ob auf GitHub eine neuere Version vorliegt – ohne Daten zu übertragen und ohne automatische Installation.
- **Komfort:** Passwortgenerator für gut diktierbare Passwörter (`Kiwi-Turm-Regen-42`), Vorlagen, Signatur, Speicherüberwachung mit Warnmail

![Installationsprogramm](assets/promo-installer-de.png)

- **Installationsprogramm** für Windows, macOS und Linux:
  - Installation, Updates und Wiederherstellung per Klick
  - Sicherungen erstellen, auf den PC herunterladen, tägliche automatische Sicherung
  - Ports ändern, Erweiterungen schalten: Virenscanner, automatische Ubuntu-Sicherheitsupdates, Firewall (ufw)
  - Wartung: Dienste neu starten, Protokoll, Benutzer-Notfälle (2FA zurücksetzen, Passwort-Link, Sperre aufheben), Notfallzugang über die IP-Adresse

## Sicherheit

- **Transport:** HTTPS mit automatisch erneuertem Let's-Encrypt-Zertifikat, HSTS
- **Alle Dateien verschlüsselt gespeichert** (AES-256-GCM, blockweise schon während des Uploads, nie Klartext auf der Festplatte):
  - **Vertrauliche Nachrichten, Antworten, Upload-Anfragen mit Passwort:** Schlüssel aus dem Passwort abgeleitet (Argon2id). Das Passwort wird nicht gespeichert; ohne Passwort kann auch ein Angreifer mit vollem Serverzugriff die gespeicherten Daten nicht entschlüsseln.
  - **Upload-Anfragen mit Passwort** nutzen ein Schlüsselpaar (X25519): Der Absender verschlüsselt, nur Sie entschlüsseln.
  - **Normale Dateisendungen, Dokumente, Briefköpfe, Scans und Unterschriften** mit dem Serverschlüssel – schützt z. B. bei Diebstahl der Festplatte oder einer Sicherung ohne Schlüssel.
- **Anmeldung:** Passwörter als Argon2id-Hash, Sperre bei Fehlversuchen, optionale oder erzwungene 2FA, CSRF-Schutz, strikte Content-Security-Policy
- **Links:** jeder Empfänger erhält einen eigenen, nicht erratbaren Link (192 Bit Zufall)
- **Gespeicherte Zugangsdaten** (SMTP, Microsoft 365, Exchange, Active Directory): verschlüsselt in der Datenbank. Wer Server, Konto oder Zertifikatsprüfung ändert, muss das Passwort neu eingeben – ein gespeichertes Passwort wird nie an einen anderen Server geschickt. SMTP-Anmeldung und Verzeichniszugriff nur verschlüsselt.
- **Exchange / Active Directory:** nur verschlüsselt mit Zertifikatsprüfung (eigene Firmen-CA hinterlegbar), nur lesender Verzeichniszugriff, Schutz gegen LDAP-Injection
- **FES-Signaturen:** Der Signaturschlüssel jeder Unterschrift existiert nur für diesen einen Vorgang im Arbeitsspeicher; der Schlüssel der Signatur-CA liegt verschlüsselt in der Datenbank
- **Installationsprogramm:** nur lokal erreichbar, SSH mit Bestätigung des Server-Fingerabdrucks, das Server-Passwort wird nicht gespeichert

Hinweis: Beim Versenden und Öffnen wird ein Passwort kurz im Arbeitsspeicher des Servers verarbeitet. Gegen gespeicherte Daten (Festplatte, Sicherungen) ist der Schutz vollständig.

## Notfall & Wartung (auf dem Server)

```bash
sudo bash /opt/email-einfach-sicher/manage.sh            # alle Befehle anzeigen
sudo bash /opt/email-einfach-sicher/manage.sh backup     # Sicherung erstellen
sudo bash /opt/email-einfach-sicher/manage.sh restore D  # Sicherung einspielen (auch Umzug)
sudo bash /opt/email-einfach-sicher/manage.sh ports 8080 8443
sudo bash /opt/email-einfach-sicher/manage.sh ip-access 192.168.1.20   # Notfallzugang über IP
cd /opt/email-einfach-sicher
sudo docker compose exec app python -m ees.cli reset-2fa  admin@ihre-domain.de
sudo docker compose exec app python -m ees.cli reset-link admin@ihre-domain.de
sudo docker compose logs --tail 100 app
```

Daten liegen unter `/opt/email-einfach-sicher/data` (Datenbank und verschlüsselte Dateien), der Hauptschlüssel in `/opt/email-einfach-sicher/.env`. **Die Sicherung mit Hauptschlüssel bitte außerhalb des Servers aufbewahren.**

## Bekannte Grenzen

- Die Weboberfläche für Benutzer und Administratoren gibt es nur auf Deutsch (Empfängerportal und Empfänger-Mails: Deutsch und Englisch).
- Unterstützt werden Ubuntu Server 22.04 und 24.04 sowie Synology-NAS mit Intel- oder AMD-Prozessor (fertiges Docker-Image). ARM-Modelle werden nicht unterstützt.
- Für externe Empfänger braucht der Server eine eigene Domain und Erreichbarkeit aus dem Internet.
- Die FES ist eine fortgeschrittene, keine qualifizierte elektronische Signatur.
- Die Installationsprogramme sind nicht digital signiert.

---

<a id="english"></a>

## email. einfach. sicher. – Send large files and confidential messages securely

**[Deutsch](#deutsch) · English**

![email. einfach. sicher.](assets/promo-overview-en.png)

**Download:** [`email-einfach-sicher-<version>.zip` from Releases](https://github.com/uh-si/email-einfach-sicher/releases/latest) – contains the installers for Windows, macOS (Apple silicon and Intel) and Linux, the software and both manuals. The installers are not stored in the repository; they can be rebuilt from `email-einfach-sicher/installer/`.

Version 2.0.0 · © U. Hartung

<p align="center"><a href="https://buymeacoffee.com/uhsi"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="60"></a><br><sub>Like the software? A coffee is always appreciated.</sub></p>

**email. einfach. sicher.** ("e-mail. simple. secure.") is self-hosted software for **sending large files** and **confidential messages securely** – for private users and families, clubs, freelancers and companies. It runs on your own **Ubuntu server** or as a ready-made **Docker image on a Synology NAS** and sends e-mail through **your existing address** (Microsoft 365, Exchange Server or SMTP). Content stays on your server, not with a cloud provider.

It is installed with a **graphical installer** from Windows, macOS or Linux – no Linux skills needed. Afterwards you and all users work in the browser on PC, tablet or smartphone. No app required.

> **Language:** the web interface for users and administrators is **German only**. The recipient portal and recipient e-mails are available in **German and English** (selectable per message). The manuals are in German.

![Web interface: overview with recent transfers](assets/screenshot-weboberflaeche.png)
*The web interface – overview with recent transfers (sample data, German UI)*

### Two editions

| | **Ubuntu server** | **Synology NAS (Docker image)** |
|---|---|---|
| For | rented or own server with Ubuntu Server 22.04/24.04 | Synology NAS with Intel or AMD CPU, DSM 7.2 or later, at least 4 GB RAM |
| Installation | graphical installer (Windows, macOS, Linux) or `install.sh` | Container Manager with the ready-made compose file, image `ghcr.io/uh-si/email-einfach-sicher` |
| HTTPS | automatic with Let's Encrypt | Let's Encrypt via router forwarding of 80/443, or the DSM reverse proxy |
| Updates | one click in the installer or `update.sh` | fully automatic with `nas-update.sh` in the DSM Task Scheduler, with backup and automatic rollback |
| Features | all | all |

Backups are interchangeable between both editions, so you can move from the Ubuntu server to the NAS and back.

### Contents

| File / folder | Purpose |
|---|---|
| Installers | For Windows, macOS and Linux (only in the release ZIP, not in the repository). The software is embedded, so it is one file per system. |
| `Installationsanleitung.pdf` / `Bedienungsanleitung.pdf` | Illustrated installation guide / user manual (German) |
| `CHANGELOG.txt` | Change log since version 1.7.0 (German, then English) |
| `email-einfach-sicher/` | The software: install, update, backup and management scripts, `docker-compose.yml` |
| `email-einfach-sicher/app/` | Application (Python/FastAPI), web interface, recipient portal, tests |
| `email-einfach-sicher/installer/` | Source code of the installer (Go). Rebuild with `bash installer/build.sh` |

### Quick start

1. Download and unpack the release ZIP, then start the matching program in `installer-programme`: Windows `…-windows.exe`, Mac `…-mac-apple-silicon` or `…-mac-intel`, Linux `…-linux`.
   - If Windows shows "Windows protected your PC", choose **"More info → Run anyway"** – the program is not digitally signed. On a Mac, start it with **right-click → Open**.
2. In the browser, enter the **IP address**, **user name** and **password** of the Ubuntu server and click **Verbinden** (connect). Confirm the server fingerprint on the first connection.
3. Tab **Installieren & Update**: the program checks the server, then click **Installation starten**. Docker is set up automatically; the first run takes 5–10 minutes.
4. Open the **setup wizard** (link in the overview) and configure domain, administrator account and mail delivery.
5. Under **Sicherung** (backup), create a backup and download it to your PC. It contains the master key.

Command line alternative on the server: `sudo bash email-einfach-sicher/install.sh`, then continue at `http://<server-IP>/setup`.

**Synology NAS (Intel/AMD, DSM 7.2 or later, described for DSM 7.4.1, at least 4 GB RAM):** from 1.7.2 on, every release also ships a ready-made Docker image `ghcr.io/uh-si/email-einfach-sicher:<version>`. Create the folder `docker/email-einfach-sicher` with the subfolders `data` and `caddy` (Container Manager does not create them), create a project in Container Manager with [`email-einfach-sicher/synology/docker-compose.yml`](email-einfach-sicher/synology/docker-compose.yml) (ports and network interface are configurable at the top of the file), read the setup code in Container Manager → Container → double-click `email-einfach-sicher-app-1` → tab Log (Protokoll) and open `http://<NAS-IP>:8080`. The wizard offers a fresh setup or a restore from a backup (also from an Ubuntu installation or an older version). For fully automatic updates, save [`nas-update.sh`](https://raw.githubusercontent.com/uh-si/email-einfach-sicher/main/email-einfach-sicher/synology/nas-update.sh) (raw link, or take it from the ZIP) to the project folder and run it daily as `root` in the DSM Task Scheduler: it finds new GitHub releases, pulls the weekly rebuilt image with system updates, backs up first and rolls back automatically on failure. Details: installation guide, chapter 10.

### Requirements

- Ubuntu Server 22.04 or 24.04, at least 2 GB RAM, **4 GB recommended** (the virus scanner alone needs about 2 GB)
- your own domain or subdomain with an A record pointing to the server
- a fixed public IPv4 address (no DS-Lite/CGNAT) or a rented server
- ports 80 and 443/TCP permanently reachable from the internet (Let's Encrypt); other ports configurable
- SSH access with a `sudo` user
- Microsoft 365, an on-premises Exchange Server (service account) or SMTP credentials

### Highlights

- **Works on PC, tablet and smartphone** – for users, administrators and recipients, right in the browser. **No app needed.** Wide tables turn into cards on phones; can be added to the home screen.
- **Scan with your smartphone:** photograph letters and receipts; the page is detected, cropped and straightened, as high-contrast document, greyscale or colour. Multi-page, saved as PDF/A (A4). Images are processed in the browser, location data removed.
- **Sign with your finger:** the signer opens the link on the phone and signs on screen – no account, no app.
- **Recipients need nothing:** no account, no software; an e-mail from your usual address with a personal link, in German or English.
- **Large files made easy:** drag and drop or tap, up to 5 GB per file (adjustable); interrupted uploads resume.
- **Your address, your server:** delivery via Microsoft 365, Exchange or SMTP; no cloud provider sees your files.
- **Office-grade letters:** open Word files, DIN 5008 letters with your own letterhead, mail merge, PDF/A-2b output.
- **Always informed:** e-mail when a recipient opens or downloads, plus a complete access log.
- **Password generator** for easy-to-dictate passwords such as `Kiwi-Turm-Regen-42`.

![On the smartphone](assets/promo-mobile-en.png)

### All features

- **New message (Neue Nachricht):** one menu entry for both – choose *send files* or *confidential message* at the top of the form
- **Send files:** large files (up to 5 GB per file by default, adjustable) as download links; interrupted uploads resume
- **Confidential message:** text and attachments encrypted; the recipient opens them only with the password you share separately, and can reply encrypted, files included
- **Upload requests:** external people send you files via a link, optionally encrypted; validity in days or minutes
- **Tracking:** notification when opened, complete access log (who, when, IP), expiry with automatic deletion, optional download limit

![Documents and letters](assets/promo-documents-en.png)

- **Documents and letters:** Word-like editor, import Word files, templates with placeholders, attach the result as PDF
  - **own letterheads** (DIN 5008) in four designs with live preview, own logo or stationery (PDF)
  - **address book** with postal address and salutation, Outlook (CSV) and vCard import, text snippets, drawn or scanned signature
  - **mail merge:** one PDF for printing, a ZIP with one PDF per recipient, or an individual e-mail to each
- **Scan with your smartphone:** pages are cropped, straightened and saved as PDF automatically

![Signing](assets/promo-signing-en.png)

- **Get documents signed** in the browser with finger or mouse – no account, no app. You receive the signed PDF with an audit trail.
  - **simple** or **advanced electronic signature (AdES/FES)** with certificate, access code and timestamp
  - several signers in turn, signature check built in
- **User management:** several users with their own sender address, administrators, invitation by e-mail, **import of selected users from Active Directory**
- **Mail delivery** via **Microsoft 365**, **on-premises Exchange Server** or **SMTP** – SPF, DKIM and deliverability of your domain stay unchanged
- **Two-factor sign-in**, optionally mandatory for everyone; **virus scan** with ClamAV
- **Update check:** under *System*, **Nach Updates suchen** checks GitHub for a newer release on click – no data sent, nothing installed automatically
- **Branding:** own name, logo, colours, texts, imprint and privacy policy, four designs

![Installer](assets/promo-installer-en.png)

- **Installer** for Windows, macOS and Linux: installation, updates, backups (also daily, automatic), restore, ports, extensions (virus scanner, automatic Ubuntu security updates, firewall) and maintenance (restart, logs, user emergencies, emergency access via IP address)

### Security

- HTTPS with automatically renewed Let's Encrypt certificate, HSTS
- **all files stored encrypted** (AES-256-GCM, block by block during upload):
  - confidential messages, replies and password-protected upload requests with a key derived from the password (Argon2id); the password is not stored
  - password-protected upload requests use a key pair (X25519)
  - normal file transfers, documents, letterheads, scans and signatures with the server key
- passwords as Argon2id hashes, lockout after failed attempts, optional or mandatory 2FA, CSRF protection, strict Content Security Policy
- one unguessable link per recipient (192 bits of randomness)
- stored credentials (SMTP, Microsoft 365, Exchange, AD) are encrypted and never sent to a changed server without re-entering the password; SMTP authentication and directory access only encrypted
- AdES signatures: the signing key of each signature exists only in memory for that one operation
- installer reachable locally only, SSH with host fingerprint confirmation, server password not stored

### Known limitations

- The user and admin interface is German only.
- Supported: Ubuntu Server 22.04 and 24.04, and Synology NAS with Intel or AMD CPU (ready-made Docker image). ARM models are not supported.
- External recipients require your own domain and internet reachability.
- The AdES/FES is an advanced, not a qualified electronic signature.
- The installers are not digitally signed.
- The English texts were translated with AI assistance; corrections are welcome.
