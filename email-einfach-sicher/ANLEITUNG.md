# email. einfach. sicher. – Anleitung

**email. einfach. sicher.** ist eine selbst gehostete Software für den **sicheren Versand großer Dateien** und
**vertraulicher Nachrichten**. Sie läuft auf Ihrem eigenen Ubuntu-Server oder als fertiges Docker-Image auf einem
Synology NAS und versendet Mails über
**Ihre bestehende Mailadresse** (Microsoft 365, Exchange Server oder SMTP). Die Inhalte bleiben auf Ihrem Server und
liegen bei keinem Cloud-Anbieter. Die Software eignet sich gleichermaßen für **Privatpersonen und Familien**,
**Vereine** sowie **Selbstständige und Firmen** – der Funktionsumfang ist für alle gleich, die Unterschiede ergeben
sich allein aus Ihren Angaben (z. B. privater oder geschäftlicher Briefkopf).

Jede Installation erhält ihren **eigenen Namen** (z. B. den Familien-, Vereins- oder Firmennamen), der im Logo, auf den
Empfängerseiten und in den Mails erscheint. Darunter steht standardmäßig der Spruch
„email. einfach. sicher.“ – beides ist unter *Branding* frei änderbar.

Alle Einstellungen (Domain, Zertifikat, Mailanbindung, Name, Logo, Farben, Design, Texte) werden in der
**Weboberfläche** vorgenommen. Installation, Updates, Sicherungen, Ports und Erweiterungen erledigt das
**grafische Installationsprogramm** auf Ihrem PC – Linux-Kenntnisse sind nicht nötig.

---

## Inhalt

1. [Funktionen](#1-funktionen)
2. [Voraussetzungen](#2-voraussetzungen)
3. [Installation](#3-installation-schritt-für-schritt)
4. [Einrichtungsassistent im Browser](#4-einrichtungsassistent-im-browser)
5. [Microsoft 365 anbinden](#5-microsoft-365-anbinden)
   * [Exchange Server und Active Directory](#5a-exchange-server-im-eigenen-netz-und-active-directory-ab-17)
6. [Bedienung](#6-bedienung)
7. [Sicherheitskonzept](#7-sicherheitskonzept)
8. [Datensicherung und Wiederherstellung](#8-datensicherung-und-wiederherstellung)
9. [Updates](#9-updates)
10. [Ports und Erweiterungen](#10-ports-und-erweiterungen)
11. [Fehlerbehebung und Notfälle](#11-fehlerbehebung-und-notfälle)

---

## 1. Funktionen

| Funktion | Beschreibung |
|---|---|
| **Dateien senden** | Große Dateien (Standard bis 5 GB pro Datei, einstellbar) als Download-Link. Der Upload wird nach einem Abbruch fortgesetzt. |
| **Vertrauliche Nachricht** | Text und Anhänge werden verschlüsselt gespeichert. Der Empfänger öffnet sie nur mit dem Passwort, das Sie ihm separat mitteilen. |
| **Dokumente und Briefe** | Private und geschäftliche Briefe (DIN 5008) und andere Dokumente mit Formatierungen wie in Word schreiben, Word-Dateien übernehmen, Vorlagen mit Platzhaltern anlegen und das Ergebnis als PDF einer Sendung anhängen. |
| **Eigene Briefköpfe** | Beliebig viele Briefköpfe je Benutzer (z. B. privat, Firma, Verein) in vier Designs mit Live-Vorschau, eigenem Logo oder eigenem Briefpapier (PDF); Administratoren geben Briefköpfe für alle frei. |
| **Adressbuch mit Anschrift, Textbausteine, Unterschrift** | Empfänger samt Postanschrift und Anrede mit einem Klick in den Brief übernehmen, wiederkehrende Absätze als Textbausteine, gezeichnete oder eingescannte Unterschrift. |
| **Serienbrief** | Denselben Brief mit Anrede und Anschrift aus dem Adressbuch an viele Empfänger – als ein PDF zum Drucken, als ZIP mit einem PDF je Empfänger oder per E-Mail an jeden einzeln. |
| **Unterschreiben lassen** | Verträge, Vollmachten oder Formulare elektronisch unterschreiben lassen: Die Person unterschreibt im Browser mit Finger oder Maus, Sie erhalten das unterschriebene PDF mit Prüfprotokoll. Wahlweise als einfache oder **fortgeschrittene elektronische Signatur (FES)** mit Zertifikat, Zeitstempel und Zugangscode. |
| **Scannen mit dem Smartphone** | Briefe und Belege mit der Handykamera fotografieren; die Seite wird automatisch zugeschnitten, gerade gerückt und als PDF gespeichert. |
| **Sichere Antwort** | Empfänger können verschlüsselt antworten, auch mit Dateien. |
| **Upload-Anfragen** | Externe senden Ihnen über einen Link Dateien, optional verschlüsselt. Gültigkeit in Tagen oder Minuten (z. B. nur 15 Minuten). |
| **Abrufbenachrichtigung** | Sie erhalten eine Mail, sobald ein Empfänger die Sendung öffnet oder herunterlädt. |
| **Protokoll** | Lückenloser Nachweis: wer hat wann (mit IP-Adresse) was abgerufen. |
| **Ablauf und Löschung** | Pro Sendung einstellbar. Danach werden die Dateien automatisch gelöscht. |
| **Download-Limit** | Optional: maximale Anzahl Downloads pro Datei und Empfänger. |
| **Benutzerverwaltung** | Mehrere Benutzer mit eigener Absenderadresse, Administratoren, Einladung per Mail, Übernahme ausgewählter Benutzer aus dem **Active Directory**. |
| **Zwei-Faktor-Anmeldung** | Mit einer Authenticator-App, auf Wunsch für alle vorgeschrieben. |
| **Virenscan** | ClamAV prüft hochgeladene Dateien von außen (optional auch eigene Uploads). |
| **Passwortgenerator** | Erzeugt gut diktierbare Passwörter (z. B. `Kiwi-Turm-Regen-42`). |
| **Adressbuch, Vorlagen, Signatur** | Komfortfunktionen für den Alltag; Kontakte (mit Anrede und Postanschrift) lassen sich aus Outlook (CSV) oder als vCard importieren. |
| **Branding** | Name, Logo, Farben, Texte, Impressum und Datenschutz frei einstellbar. Vier Designs: Modern, Hell, Business, Dunkel. |
| **Installationsprogramm** | Grafisches Programm für Windows, macOS und Linux: Installation, Updates, Sicherung/Wiederherstellung, Ports, Erweiterungen. |
| **Deutsch und Englisch** | Empfängerportal und Mails pro Sendung wählbar. |
| **Speicherüberwachung** | Anzeige der Belegung und Warnmail an Administratoren. |
| **PC, Tablet und Smartphone** | Die Oberfläche passt sich jeder Bildschirmgröße an – für Benutzer, Administratoren und Empfänger. Keine App nötig. |

---

## 2. Voraussetzungen

* **Server:** Ubuntu Server 22.04 oder 24.04 (frisch installiert genügt)
  * Arbeitsspeicher: mindestens 2 GB, **empfohlen 4 GB** (der Virenscanner braucht allein ca. 2 GB;
    bei weniger als 3 GB wird er automatisch weggelassen)
  * Festplatte: genug Platz für Ihre Dateien. Dateien werden nach Ablauf automatisch gelöscht.
* **Domain:** eine (Sub-)Domain, z. B. `transfer.ihre-domain.de`, mit einem **A-Eintrag** auf die
  öffentliche IP-Adresse des Servers
* **Netzwerk:** Standardmäßig nutzt die Anwendung die Ports **80** und **443** (TCP). Sind diese auf dem
  Server schon belegt, wählen Sie bei der Installation andere (z. B. 8080 und 8443) – das
  Installationsprogramm prüft das automatisch. Für das automatische Let's-Encrypt-Zertifikat muss die
  Domain aus dem Internet über Port 80 oder 443 erreichbar sein; steht der Server hinter einem Router,
  richten Sie dort eine Portweiterleitung ein (z. B. extern 443 → Server 8443).
* **Zugang:** SSH-Zugang zum Server mit einem Benutzer, der Administratorrechte (`sudo`) hat –
  das ist bei einer Ubuntu-Standardinstallation der bei der Installation angelegte Benutzer.
* **Mail:** Microsoft 365 (Administratorzugang für eine einmalige App-Registrierung), ein
  **Exchange Server** im eigenen Netz (Dienstkonto, siehe Kapitel 5a) **oder** SMTP-Zugangsdaten Ihres Mailanbieters

**Grundvoraussetzungen für den dauerhaften Betrieb**

| Voraussetzung | Hinweis |
|---|---|
| Eigene Internet-Domain oder Subdomain | z. B. `transfer.ihre-firma.de`, mit Zugriff auf die DNS-Verwaltung (A-Eintrag). Kostenlose DynDNS-Namen funktionieren, wirken auf Empfänger aber wenig vertrauenswürdig. |
| Feste öffentliche IPv4-Adresse | am Anschluss (Geschäftskundentarif) bzw. beim VPS. Bei wechselnder IP ist DynDNS nötig; nach einem Wechsel sind Links kurz nicht erreichbar. |
| Echte IPv4 – kein DS-Lite/CGNAT | Bei geteilter IPv4-Adresse sind Portweiterleitungen aus dem Internet nicht möglich. |
| Ports 80/443 dauerhaft erreichbar | Port 80 wird auch für die automatische Verlängerung des Let's-Encrypt-Zertifikats gebraucht. |
| Server läuft rund um die Uhr | Empfänger öffnen Links zu jeder Zeit; bei eigener Hardware USV empfohlen. |
| Ausreichende Upload-Bandbreite | 1 GB dauert bei 40 Mbit/s Upload ca. 3½ Minuten, bei 10 Mbit/s ca. 14 Minuten. |
| Ausgehende Verbindungen | 443 (Updates, Microsoft 365, Exchange), 587/465 (SMTP), 80 (Zeitstempeldienst FES, Paketquellen), 636/389 zum Domänencontroller bei Active Directory. |
| Richtige Uhrzeit (NTP) | sonst schlagen Zwei-Faktor-Codes fehl und Signaturzeiten stimmen nicht. |
| Datensicherung außerhalb des Servers | Sicherungen regelmäßig herunterladen oder die VM zusätzlich sichern. |

Nur interne Nutzung (keine externen Empfänger): Dann genügen ein interner DNS-Name und ein vorgeschalteter
Reverse-Proxy mit Zertifikat der Firmen-CA; feste öffentliche IP und Portweiterleitung entfallen.

---

## 3. Installation Schritt für Schritt

### 3.1 Mit dem Installationsprogramm (empfohlen)

Das Installationsprogramm läuft auf **Ihrem PC** und verbindet sich verschlüsselt (SSH) mit dem Server.
Sie brauchen nur die **IP-Adresse**, den **Benutzernamen** und das **Passwort** des Servers.

1. Die passende Datei aus dem Ordner `installer-programme` starten:

   | System | Datei |
   |---|---|
   | Windows | `email-einfach-sicher-installer-windows.exe` (Doppelklick) |
   | Mac mit Apple-Chip (M1–M4) | `email-einfach-sicher-installer-mac-apple-silicon` |
   | Mac mit Intel-Prozessor | `email-einfach-sicher-installer-mac-intel` |
   | Linux | `email-einfach-sicher-installer-linux` |

   *Windows:* Erscheint „Der Computer wurde durch Windows geschützt“, auf **Weitere Informationen →
   Trotzdem ausführen** klicken (das Programm ist nicht bei Microsoft registriert).
   *Mac:* Datei mit **Rechtsklick → Öffnen** starten und die Rückfrage bestätigen. Falls macOS das
   Öffnen verweigert: *Systemeinstellungen → Datenschutz & Sicherheit → Trotzdem öffnen*.

2. Es öffnet sich ein schwarzes Fenster (bitte offen lassen) und der **Webbrowser** mit der
   Bedienoberfläche. Das Programm ist nur auf Ihrem eigenen PC erreichbar.
3. **IP-Adresse**, **Benutzername** und **Passwort** des Servers eingeben → **Verbinden**.
   Beim ersten Mal wird der *Fingerabdruck* des Servers angezeigt → **Vertrauen & verbinden**.
4. Reiter **Installieren & Update**: Das Programm prüft den Server (Arbeitsspeicher, Festplatte,
   freie Ports). Ports bei Bedarf ändern, **Ports prüfen**, dann **Installation starten**.
   Beim ersten Mal dauert das 5–10 Minuten (Docker wird automatisch installiert).
5. Danach zeigt die **Übersicht** den **Einrichtungscode** und den Link zum Einrichtungsassistenten
   (weiter mit Abschnitt 4).

Bricht die Verbindung während eines Vorgangs ab (z. B. WLAN, PC im Ruhezustand), läuft der Vorgang auf
dem Server weiter. Einfach neu verbinden – die Übersicht zeigt dann **Fortschritt anzeigen**.

Das Programm merkt sich IP-Adresse und Benutzername, **nicht** das Passwort.

### 3.2 Alternativ: auf der Kommandozeile

ZIP-Datei auf den Server kopieren (z. B. mit [WinSCP](https://winscp.net), Protokoll SFTP, oder
`scp email-einfach-sicher.zip benutzer@IP-DES-SERVERS:~`), per `ssh benutzer@IP-DES-SERVERS` anmelden und:
```bash
sudo apt install -y unzip
unzip email-einfach-sicher.zip
sudo bash email-einfach-sicher/install.sh
```
Mit anderen Ports: `sudo bash email-einfach-sicher/install.sh --http-port 8080 --https-port 8443`.
Am Ende erscheint z. B.:

```
  Öffnen Sie jetzt im Browser den Einrichtungsassistenten:
      http://203.0.113.10/setup

  Einrichtungscode:   6B63-0BBD-9640
```

**Der Einrichtungscode** schützt den Assistenten davor, dass jemand anderes ihn vor Ihnen aufruft.
Sie finden ihn auch später im Installationsprogramm (Übersicht) oder in `/opt/email-einfach-sicher/.env`.

> **Wichtig:** Die Datei `/opt/email-einfach-sicher/.env` enthält den Hauptschlüssel des Systems. Sie ist in
> jeder Sicherung enthalten. Laden Sie nach der Einrichtung mindestens eine Sicherung auf Ihren PC
> herunter (Abschnitt 8) und bewahren Sie sie sicher auf.

### 3.3 Synology NAS mit fertigem Docker-Image

Für Synology-NAS mit **Intel- oder AMD-Prozessor** (DSM 7.2 oder neuer, beschrieben für DSM 7.4.1, Paket **Container Manager**) gibt es zu
jedem Release ein fertiges Image: `ghcr.io/uh-si/email-einfach-sicher:<Version>`. ARM-Modelle werden nicht unterstützt.
Das NAS braucht **mindestens 4 GB Arbeitsspeicher**, weil der Virenscanner (ClamAV) allein etwa 1,5–2 GB belegt.
Geben Sie dem NAS eine **feste IP-Adresse** im Netz.

1. File Station: im freigegebenen Ordner `docker` den Ordner `email-einfach-sicher` und darin die Unterordner `data`
   und `caddy` anlegen. Der Container Manager legt sie nicht selbst an („Bind mount failed … does not exist“).
2. Container Manager → **Projekt** → **Erstellen**: Name `email-einfach-sicher`, Pfad `/docker/email-einfach-sicher`,
   „docker-compose.yml erstellen“ und den Inhalt von [`synology/docker-compose.yml`](synology/docker-compose.yml) einfügen.
3. Container Manager → **Container** → `email-einfach-sicher-app-1` doppelklicken (oder markieren → **Details**) →
   Reiter **Protokoll**: Dort steht der **Einrichtungscode**
   (`ERSTEINRICHTUNG: … Einrichtungscode: XXXX-XXXX-XXXX`).
4. Im Browser `http://<IP-des-NAS>:8080` öffnen. Der Assistent fragt zuerst: **Neu einrichten** (weiter mit
   Abschnitt 4) oder **Aus Sicherung wiederherstellen**. Wiederherstellen lassen sich Sicherungen von `backup.sh`,
   `manage.sh`, dem Installationsprogramm und aus dem Image selbst, auch aus älteren Versionen.

**Ports und Netzwerkanschluss:** Oben in der Compose-Datei stehen unter `x-einstellungen` der HTTP-Port (Vorgabe
`8080`), der HTTPS-Port (Vorgabe `8443`) und `netzwerk` (Vorgabe `0.0.0.0` = alle Anschlüsse). Für eine bestimmte
LAN-Schnittstelle dort deren feste IP-Adresse eintragen. DSM belegt 80/443 selbst. Im Router extern 80 → NAS-HTTP-Port
und extern 443 → NAS-HTTPS-Port weiterleiten und im Assistenten als öffentlichen HTTPS-Port 443 eintragen. Alternativ
den Reverse-Proxy von DSM nutzen und im Assistenten „Eigener Reverse-Proxy“ wählen.

**Automatische Updates:** `nas-update.sh` aus der ZIP-Datei (Ordner `email-einfach-sicher/synology`) oder über den
Rohdaten-Link https://raw.githubusercontent.com/uh-si/email-einfach-sicher/main/email-einfach-sicher/synology/nas-update.sh (Rechtsklick → „Speichern unter“, nicht die normale GitHub-Ansicht) in den Projektordner kopieren und in
DSM → Systemsteuerung → **Aufgabenplaner** → Erstellen → Geplante Aufgabe → Benutzerdefiniertes Script als Benutzer
`root` täglich (z. B. 03:30) ausführen: `sh /volume1/docker/email-einfach-sicher/nas-update.sh` (`volume1` durch das
Volume ersetzen, auf dem Ihr Ordner `docker` liegt, z. B. `volume2`; steht in der File Station unter Eigenschaften). Das Skript findet neue
Versionen auf GitHub, holt das wöchentlich mit Systemupdates neu gebaute Image, legt vorher eine Sicherung in
`data/sicherungen` an und stellt bei einem Fehler automatisch die alte Version samt Datenstand wieder her. Protokoll:
`update.log` im Projektordner. Ohne Skript: Projekt stoppen, Versionsnummer in der Zeile `image:` ändern, Projekt neu
erstellen.

**Sicherung und Umzug:** Administration → **System** → **Sicherung** lädt eine Sicherung mit Hauptschlüssel herunter.
Sie lässt sich auf einem anderen NAS im Assistenten oder auf einem Ubuntu-Server mit `sudo bash manage.sh restore <Datei>`
zurückspielen. Umgekehrt nimmt der Assistent auf dem NAS Sicherungen eines Ubuntu-Servers an.

**Noch einmal von vorn:** Projekt im Container Manager stoppen und löschen, in der File Station `data` und `caddy`
löschen und leer neu anlegen. Sonst übernimmt das Image den alten Hauptschlüssel, Einrichtungscode und die alte Datenbank.

**Wenn etwas nicht klappt:** siehe Installationsanleitung, Abschnitt 10.7 (u. a. „Bind mount failed“, „Keine Protokolle
verfügbar“, Caddy startet ständig neu).

> **Wichtig:** Hauptschlüssel und Einrichtungscode stehen in `data/.secrets.env`. Sichern Sie den ganzen Ordner
> `/docker/email-einfach-sicher` zusätzlich regelmäßig, z. B. mit Hyper Backup.

---

## 4. Einrichtungsassistent im Browser

Öffnen Sie die angezeigte Adresse `http://IP-DES-SERVERS/setup` (bei geändertem HTTP-Port z. B. `http://IP-DES-SERVERS:8080/setup`).

**Schritt 1: Server-Adresse**
* Einrichtungscode eingeben
* **Automatisch (empfohlen):** Domain eintragen (z. B. `transfer.ihre-domain.de`), optional eine
  E-Mail-Adresse für Let's Encrypt. Mit **DNS-Eintrag prüfen** sehen Sie, ob die Domain schon auf
  den Server zeigt.
* **Eigener Reverse-Proxy:** Nur wenn HTTPS bereits von einem anderen System übernommen wird.
* Nach dem Speichern beantragt der Server automatisch ein kostenloses Zertifikat (meist unter einer Minute).

**Schritt 2: Administrator anlegen**: über die neue, verschlüsselte Adresse
`https://ihre-domain/setup`: Einrichtungscode, Name, E-Mail-Adresse und Passwort.

**Schritt 3: Checkliste**: Nach dem Anlegen landen Sie unter **System** bei der „Checkliste zur Einrichtung“:
1. Mailversand einrichten (Microsoft 365, siehe unten, Exchange Server oder SMTP)
2. Testmail senden
3. Zwei-Faktor-Anmeldung aktivieren
4. Branding anpassen (Name, Logo, Farben, Design)
5. Impressum und Datenschutz verlinken
6. Weitere Benutzer einladen

Freiwillige Punkte (3–6) lassen sich mit **Nicht benötigt** abhaken. Die Zwei-Faktor-Anmeldung kann unter
**Einstellungen → Sicherheit & Speicher** vorgeschrieben, freiwillig (mit Hinweis) oder „nicht benötigt“ (ohne Hinweise) sein.

---

## 5. Microsoft 365 anbinden

Die genaue Klick-Anleitung finden Sie auch direkt in der Weboberfläche unter
**Einstellungen → Mailversand**.

1. [entra.microsoft.com](https://entra.microsoft.com) → **Identität → Anwendungen → App-Registrierungen → Neue Registrierung**
2. Name z. B. „Sicherer Versand“, Kontotyp „Nur Konten in diesem Organisationsverzeichnis“, keine Umleitungs-URI → **Registrieren**
3. **Anwendungs-ID (Client)** und **Verzeichnis-ID (Mandant)** kopieren
4. **API-Berechtigungen → Berechtigung hinzufügen → Microsoft Graph → Anwendungsberechtigungen → `Mail.Send`**,
   danach **Administratorzustimmung erteilen**. In der Spalte „Typ“ muss **Anwendung** stehen – „Delegiert“ wird zwar
   ebenfalls grün angezeigt, funktioniert aber nicht
5. **Zertifikate & Geheimnisse → Neuer geheimer Clientschlüssel**, den **Wert** kopieren
6. In der Weboberfläche eintragen, Ablaufdatum des Schlüssels hinterlegen (Sie werden 30 Tage vorher erinnert), **Testmail senden**

Die Option „Versendete Mails im Ordner *Gesendete Elemente* ablegen“ legt jede Mail zusätzlich in
Ihrem Outlook-Gesendet-Ordner ab.

**Empfehlung:** Beschränken Sie die App in Exchange Online auf die Postfächer der Benutzer dieser Anwendung
(Application Access Policy). Die Befehle stehen in der Weboberfläche.

---

## 5a. Exchange Server im eigenen Netz und Active Directory (ab 1.7)

**Exchange Server (2016, 2019, SE):** **Einstellungen → Mailversand → Exchange Server**. Die Software sendet über die
Exchange Web Services (EWS, HTTPS Port 443) mit einem Dienstkonto im Namen der Benutzer.
1. Dienstkonto im AD anlegen (z. B. `svc-ees`, Kennwort läuft nicht ab).
2. Berechtigung in der Exchange-Verwaltungsshell erteilen – empfohlen per Identitätswechsel:
   `New-ManagementRoleAssignment -Name "EES-Identitaetswechsel" -Role ApplicationImpersonation -User svc-ees`
   (optional mit `-CustomRecipientWriteScope` auf bestimmte Postfächer beschränkt). Alternativ je Postfach
   *Vollzugriff* + *Senden als*.
3. Adresse (z. B. `mail.firma.local`), Dienstkonto, Passwort, Anmeldeart (meist NTLM) eintragen. Bei einem Zertifikat
   der Firmen-CA deren Stammzertifikat (PEM) einfügen. **Testmail senden.**

Hinweis: Microsoft schaltet *ApplicationImpersonation* nur in **Exchange Online** ab; im lokalen Exchange Server bleibt
die Rolle verfügbar.

**Active Directory (optional):** **Einstellungen → Active Directory**: Domänencontroller, LDAPS (636, empfohlen) oder
STARTTLS (389), Lesekonto, Suchbereich (Base DN), optional eine Gruppe. **Verbindung testen.** Unter
**Benutzer → Aus Active Directory übernehmen** suchen, gewünschte Personen anhaken und anlegen (optional mit
Einladungsmail). Deaktivierte Konten und Konten ohne Mailadresse werden nicht angezeigt; bereits vorhandene Benutzer
werden übersprungen. Die Software liest nur – sie ändert nichts im Verzeichnis.

---

## 6. Bedienung

### Dateien senden
**Neue Nachricht** → oben **Dateien senden** wählen → Empfänger, Betreff und Nachricht eingeben → Dateien hineinziehen → Optionen
(Verfügbarkeit in Tagen, Download-Limit, optional Download-Passwort, Sprache) → **Senden**.
Jeder Empfänger erhält eine Mail mit seinem **persönlichen** Link.

### Vertrauliche Nachricht
**Neue Nachricht** → oben **Vertrauliche Nachricht** wählen → Text und optional Dateien → Passwort eingeben oder **Generieren** →
**Senden**. Teilen Sie das Passwort dem Empfänger **auf einem anderen Weg** mit (Telefon, SMS,
Messenger). Die Mail an den Empfänger enthält nur einen Hinweis und den Link, aber keinen Inhalt.

* Nach zu vielen Fehlversuchen (Standard 5) wird der Zugang gesperrt, und Sie werden benachrichtigt.
  In der Sendungsansicht können Sie die Sperre aufheben.
* Um die Nachricht oder Antworten später selbst zu lesen, benötigen Sie ebenfalls das Passwort.
  Es wird nirgends gespeichert.

### Dokumente und Briefe
**Dokumente** → **Neuer Brief** (DIN 5008 mit Anschriftfeld für Fensterumschläge) oder **Neues Dokument**,
alternativ **Neu aus Vorlage** oder **Word-Datei öffnen** (.docx). Oben über dem Blatt steht die Symbolleiste zum
Formatieren (Schriftarten, Größen, Farben, Listen, Tabellen, Bilder, Seitenumbrüche usw.), rechts daneben die
**Seitenleiste** mit *Briefkopf*, *Empfänger*, *Einfügen* (Platzhalter, Textbausteine, Meine Unterschrift) und
*Dokument* (Seite, Schrift und Vorlage, Kopie, Löschen). Auf schmalen Bildschirmen steht die Seitenleiste über dem
Blatt. Gespeichert wird automatisch. **PDF-Vorschau** zeigt das Ergebnis;
**Vertraulich senden** bzw. **Als Datei senden** öffnet eine neue Sendung mit dem PDF als (verschlüsseltem) Anhang.
Rechtschreibfehler unterstreicht der Browser rot. Die PDFs entsprechen dem Archivstandard **PDF/A-2b**
(bei eigenem Briefpapier nur, wenn dieses selbst als PDF/A gespeichert ist – in Word: *Speichern unter → PDF →
Optionen → „PDF/A-kompatibel“*).

**Briefköpfe:** Unter **Dokumente → Briefköpfe** legt jeder Benutzer beliebig viele Briefköpfe an – z. B. „Privat“
(Design *Schlicht*, nur Anschrift, Informationsblock „{Ort}, {Datum}“) und „Firma“ (Design *Klassisch*, Logo und
Fußzeile mit Bankverbindung). Der Gestalter zeigt sofort einen Musterbrief; Design, Farbe, Schrift, Logo (aus dem
Branding oder eigenes Bild), Rücksendeangabe, Informationsblock und Fußzeile sind frei einstellbar, ein eigenes
Briefpapier lässt sich als PDF hochladen. Im Brief wählen Sie den Briefkopf in der Seitenleiste aus. Administratoren können einen
Briefkopf **für alle Benutzer freigeben** und als **Standard für alle** festlegen. (Das frühere „Briefpapier“ aus
dem Branding wird beim Update auf 1.4.0 automatisch als freigegebener Briefkopf übernommen.)

**Empfänger und Platzhalter:** **Empfänger → Aus dem Adressbuch wählen** übernimmt die Anschrift und füllt Platzhalter wie
`{Anrede}` („Sehr geehrte Frau Dr. Muster,“ oder eine eigene Briefanrede), `{Name}`, `{Vorname}`, `{Nachname}` und
`{Firma}` aus. Für Ihre eigenen Angaben gibt es `{Mein Name}`, `{Ort}`, `{Telefon}`, `{E-Mail}`, `{Datum}` und
`{Datum lang}`. Eingefügt werden Platzhalter über **Einfügen → Platzhalter**. Ideal für Vorlagen.

**Textbausteine und Unterschrift:** Markierten Text über **Einfügen → Textbausteine → Markierten Text
speichern …** ablegen und später mit einem Klick einfügen. Die Unterschrift zeichnen oder laden Sie unter
**Profil → Unterschrift für Briefe** hoch; **Einfügen → Meine Unterschrift** setzt sie in den Brief.

### Serienbrief
Schreiben Sie den Brief einmal und verwenden Sie statt Name und Anrede die Platzhalter – z. B. `{Anrede}` als erste
Zeile und `{Vorname}` oder `{Firma}` im Text (im Editor über **Einfügen → Platzhalter**). Klicken Sie dann oben auf
**📬 Serienbrief**:
1. **Empfänger auswählen:** Alle Kontakte des Adressbuchs werden mit Postanschrift und E-Mail-Adresse angezeigt.
   Über das Suchfeld und **Alle angezeigten auswählen** wählen Sie z. B. alle Mitglieder einer Firma oder eines Orts.
   **Vorschau** zeigt den fertigen Brief für einen einzelnen Empfänger.
2. **Was soll erstellt werden?**
   * **Ein PDF zum Drucken** – alle Briefe hintereinander. Mit *Für beidseitigen Druck* beginnt jeder Brief auf
     einer neuen Vorderseite.
   * **ZIP-Datei mit einem PDF je Empfänger** – z. B. zum Ablegen.
   * **Jedem Empfänger seinen Brief per E-Mail senden** – jeder erhält eine eigene Dateisendung mit seinem PDF;
     Betreff und Nachricht dürfen ebenfalls Platzhalter enthalten. Die Sendungen erscheinen danach unter **Gesendet**.
3. **📬 Serienbrief erstellen:** Eine Fortschrittsanzeige erscheint; danach laden Sie das Ergebnis herunter (eine Stunde
   lang verfügbar). Empfänger ohne Postanschrift (bzw. ohne E-Mail-Adresse beim E-Mail-Versand) werden übersprungen
   und aufgelistet. Höchstens 500 Empfänger je Serienbrief.

Postanschrift, Anrede („Frau“/„Herr“, Titel) und eine eigene Briefanrede pflegen Sie im **Adressbuch**; Kontakte
aus Outlook oder als vCard lassen sich dort importieren.

### Unterschreiben lassen
**Unterschriften** → Dokument wählen (PDF-Datei vom Gerät, eines Ihrer Dokumente oder einen Scan) → **Weiter: Empfänger und Position festlegen**.
Im Editor und in der Ansicht eines Scans geht es direkt über **✍ Unterschreiben lassen**.
1. Name und E-Mail-Adresse der Person eintragen (oder aus dem Adressbuch wählen), optional eine Nachricht,
   die Gültigkeit und einen **Zugangscode**. Den Code teilen Sie auf anderem Weg mit (z. B. telefonisch) – so kann
   niemand unterschreiben, der nur die Mail abfängt.
2. Festlegen, wo die Unterschrift hin soll: **auf einem Unterschriftenblatt am Ende** oder **an einer bestimmten
   Stelle im Dokument** – dafür auf die Seitenvorschau tippen, am besten auf eine freie Fläche, z. B. über die
   Unterschriftslinie.
3. **Anfrage senden.** Die Person erhält eine Mail mit Link, sieht das Dokument, gibt ihren Namen ein, unterschreibt
   mit Finger oder Maus und bestätigt. Sie kann die Unterschrift auch ablehnen (mit Begründung).

Sie werden per Mail benachrichtigt. Unter **Unterschriften** laden Sie das **unterschriebene PDF** herunter. Es enthält
am Ende ein **Prüfprotokoll** (Dokument, Prüfsumme des Originals, wer, wann, IP-Adresse, Browser, Zugangscode ja/nein).
Die Person kann ihre Kopie 30 Tage lang über den Link herunterladen. Mit **Weitere Unterschrift anfordern** lässt
sich dasselbe Dokument anschließend z. B. von der zweiten Vertragspartei unterschreiben.

**Art der Unterschrift (ab 1.7):** Beim Anfordern wählen Sie
* **Einfache elektronische Signatur** – wie bisher, Zugangscode optional, oder
* **Fortgeschrittene elektronische Signatur (FES)** – der **Zugangscode ist Pflicht** (mindestens 6 Zeichen) und wird
  auf anderem Weg (z. B. telefonisch) mitgeteilt. Beim Unterschreiben erzeugt der Server einen einmaligen Schlüssel,
  lässt ihn von der Signatur-CA Ihrer Installation auf Name und Mailadresse der Person ausstellen, versiegelt das PDF
  (PAdES, mit qualifiziertem Zeitstempel, sofern der Zeitstempeldienst erreichbar ist) und vernichtet den Schlüssel
  sofort. Jede spätere Änderung macht die Signatur ungültig. **Signatur prüfen** in der Detailansicht kontrolliert das;
  das CA-Zertifikat steht unter `/sign-ca.pem` zum Import in Adobe Acrobat bereit. Der Zeitstempeldienst ist unter
  **Einstellungen → Sicherheit & Speicher** einstellbar.

Rechtlich ist die einfache Variante eine **einfache elektronische Signatur** (eIDAS-Verordnung), die zweite eine
**fortgeschrittene elektronische Signatur** (Art. 26 eIDAS: eindeutig zugeordnet, Identifizierung über den
Zugangscode, Änderungen erkennbar). Beide genügen für die meisten
Vereinbarungen, Bestätigungen und Formulare. Wo das Gesetz die Schriftform verlangt (z. B. Kündigung eines
Arbeitsvertrags, Bürgschaft), ist weiterhin eine Unterschrift auf Papier nötig.

### Scannen mit dem Smartphone
Öffnen Sie die Anwendung im Browser des Smartphones und tippen Sie auf **📷 Scannen** → **Seite fotografieren**
(am PC: **Bilder auswählen** für vorhandene Fotos).
* Die Anwendung erkennt das Blatt und setzt vier Eckpunkte. Passen sie nicht genau, ziehen Sie die Punkte auf die
  Ecken. **Drehen** dreht die Seite, **Ganzes Bild** verwendet das ganze Foto.
* **Darstellung:** *Dokument* (kontrastreich, weißer Hintergrund – ideal für Briefe), *Graustufen* oder *Farbe*.
* **Seite übernehmen**, dann **Weitere Seite** für mehrseitige Dokumente. Seiten lassen sich antippen und neu
  zuschneiden, verschieben oder entfernen.
* Namen eingeben → **PDF erstellen**. Die Seiten werden im A4-Format (PDF/A) gespeichert.

Tipp: Legen Sie das Blatt auf einen dunklen, ruhigen Untergrund und sorgen Sie für gleichmäßiges Licht.
Ihre Scans finden Sie unter **Dokumente → Scans**; von dort aus können Sie sie herunterladen, vertraulich oder als
Datei senden, umbenennen, löschen oder unterschreiben lassen. Die Bilder werden direkt im Browser bearbeitet; auf dem
Server liegen die Scans verschlüsselt. Standortdaten der Fotos werden entfernt.

### Upload-Anfragen
**Upload-Anfragen** → unter „Anfrage senden an“ die Mailadresse der Person, die Ihnen Dateien schicken soll
(leer = nur Link erzeugen und selbst weitergeben), Titel, Nachricht, optional ein Passwort.
Die **Gültigkeit** geben Sie in Tagen **und/oder Minuten** an (ab 1.7) – z. B. 0 Tage und 15 Minuten für einen Link,
der nur eine Viertelstunde gilt (mindestens 5 Minuten). Ein Upload, der vor Ablauf begonnen wurde, darf noch zu Ende
laufen.
Mit Passwort werden die hochgeladenen Dateien so verschlüsselt, dass **nur Sie** sie öffnen können.
Die Person, die hochlädt, braucht das Passwort nicht.
Eingegangene Dateien finden Sie im **Eingang**.
Unter „Bisherige Anfragen“ kopieren Sie den Link erneut, **Schließen** eine Anfrage vorzeitig oder **Löschen** sie
(der Link wird sofort ungültig). **Beendete Anfragen löschen** räumt alle geschlossenen, abgelaufenen und bereits
genutzten Einmal-Anfragen auf einmal auf. Bereits empfangene Dateien bleiben dabei im Eingang und lassen sich
weiterhin öffnen.

### Sendungsübersicht
Unter **Gesendet** sehen Sie alle Sendungen mit Status. In der Detailansicht finden Sie das Protokoll,
Links zum Kopieren, „Mail erneut senden“, Verlängern und Löschen.

### Auf Smartphone und Tablet
Die Anwendung funktioniert im Browser jedes Geräts (Safari, Chrome, Edge …), eine App ist nicht nötig.
- Auf schmalen Bildschirmen öffnen Sie das Menü oben rechts über **☰ Menü**.
- Passt eine Tabelle nicht auf den Bildschirm, wird jede Zeile als Karte angezeigt – nichts wird abgeschnitten.
- Dateien senden: **Dateien auswählen** antippen und Fotos, Videos oder Dateien wählen. Bricht die Verbindung ab, wird der Upload fortgesetzt.
- Symbol auf dem Home-Bildschirm: iPhone/iPad in Safari **Teilen → Zum Home-Bildschirm**, Android im Chrome-Menü **⋮ → Zum Startbildschirm hinzufügen**.
  Als Symbol wird das Favicon verwendet (empfohlen: quadratisches PNG, 512 × 512 Pixel).
- Empfänger können Benachrichtigungsmails, Download-Seiten und vertrauliche Nachrichten ebenso bequem auf dem Smartphone öffnen.

---

## 7. Sicherheitskonzept

* **Transportverschlüsselung:** HTTPS mit automatisch erneuertem Let's-Encrypt-Zertifikat, HSTS.
* **Alle Dateien werden verschlüsselt gespeichert** (AES-256-GCM, blockweise bereits während des
  Uploads, sodass nie Klartext auf der Festplatte liegt):
  * **Vertrauliche Nachrichten, Antworten, Upload-Anfragen mit Passwort:** Der Schlüssel wird aus dem
    Passwort abgeleitet (Argon2id). **Das Passwort wird nicht gespeichert.** Ohne Passwort können die
    Daten auch von einem Angreifer mit vollem Serverzugriff nicht entschlüsselt werden.
  * **Normale Dateisendungen:** Sie werden mit dem Serverschlüssel aus `.env` verschlüsselt. Das schützt
    z. B. bei Diebstahl der Festplatte oder einer Datensicherung ohne `.env`.
  * **Dokumente, Briefköpfe, Scans und Unterschriftsanfragen** (samt unterschriebenen PDFs) liegen ebenfalls mit
    dem Serverschlüssel verschlüsselt in der Datenbank.
* **Upload-Anfragen mit Passwort:** Sie nutzen ein Schlüsselpaar (X25519). Der Absender verschlüsselt,
  nur Sie können mit Ihrem Passwort entschlüsseln.
* **Hinweis zur Server-Verschlüsselung:** Beim Versenden und Öffnen wird das Passwort kurz im
  Arbeitsspeicher des Servers verarbeitet. Wer den laufenden Server vollständig kontrolliert, könnte es
  in diesem Moment abgreifen. Gegen gespeicherte Daten (Festplatte, Backups) ist der Schutz vollständig.
* **Anmeldung:** Passwörter als Argon2id-Hash, Sperre bei Fehlversuchen, optionale bzw. erzwingbare
  Zwei-Faktor-Anmeldung, Schutz gegen CSRF, strenge Content-Security-Policy.
* **Links:** Jeder Empfänger erhält einen eigenen, nicht erratbaren Link (192 Bit Zufall).
* **Mailversand:** über Ihren eigenen Mailserver. SPF, DKIM und Zustellbarkeit bleiben unverändert.
* **Gespeicherte Zugangsdaten** (SMTP, Microsoft 365, Exchange, Active Directory): Ändert jemand Server, Konto oder
  Zertifikatsprüfung, muss das Passwort neu eingegeben werden – ein gespeichertes Passwort wird nie an einen anderen
  Server geschickt. SMTP-Anmeldung und Verzeichniszugriff sind nur verschlüsselt möglich. Für einen SMTP-Server
  ohne Anmeldung (Benutzername leer) ist kein Passwort nötig; ein zuvor gespeichertes Passwort wird dabei gelöscht.
* **Exchange / Active Directory:** Verbindungen nur verschlüsselt mit Zertifikatsprüfung (eigene Firmen-CA
  hinterlegbar), Kennwörter der Dienstkonten verschlüsselt in der Datenbank, nur lesender Verzeichniszugriff,
  Suchbegriffe werden gegen LDAP-Injection maskiert.
* **FES-Signaturen:** Der Signaturschlüssel jeder Unterschrift existiert nur für diesen einen Vorgang im
  Arbeitsspeicher und wird danach vernichtet. Der Schlüssel der Signatur-CA liegt verschlüsselt in der Datenbank.

---

## 8. Datensicherung und Wiederherstellung

### Was muss gesichert werden?

| Inhalt | Wo | Konfig.-Sicherung | Vollsicherung |
|---|---|:-:|:-:|
| **Hauptschlüssel** – ohne ihn sind alle verschlüsselten Daten unlesbar | `.env` | ✔ | ✔ |
| Datenbank: Benutzer, Einstellungen, Mailanbindung, Adressbuch, Vorlagen, Dokumente, Briefköpfe, Scans, Unterschriften, Sendungen, Protokoll | `data/ees.db` | ✔ | ✔ |
| Eigenes Logo / Favicon | `data/branding` | ✔ | ✔ |
| Webserver-Konfiguration (Domain) | `caddy/` | ✔ | ✔ |
| Bereitgestellte Dateien (verschlüsselt) | `data/files` | – | ✔ |

Die **Konfigurationssicherung** ist vergleichsweise klein und enthält alles Unverzichtbare – auch Ihre Dokumente,
Scans und unterschriebenen PDFs. Die bereitgestellten Dateien
sind ohnehin nur befristet verfügbar; wer sie mitsichern will, wählt die **Vollsicherung**.
Zertifikate werden nicht gesichert – Let's Encrypt stellt sie bei Bedarf automatisch neu aus.

### Mit dem Installationsprogramm

Reiter **Sicherung**:
* **Konfiguration sichern** bzw. **Vollsicherung erstellen** – danach **Auf diesen PC herunterladen**.
* **Tägliche Sicherung**: Uhrzeit und Umfang (Vollsicherung oder nur Konfiguration) wählen →
  **Einschalten**. Die Sicherungen liegen auf dem Server und werden 7 Tage aufbewahrt.
* Die Liste zeigt alle Sicherungen auf dem Server: **Herunterladen**, **Wiederherstellen**, Löschen.
* **Wiederherstellen vom PC**: eine heruntergeladene Sicherung auswählen → **Hochladen & wiederherstellen**.

Bei einer Wiederherstellung wird vorher automatisch eine Sicherheitskopie des aktuellen Stands angelegt;
der alte Datenordner bleibt als `data.vor-wiederherstellung-…` erhalten. Die Ports und der
Virenscanner-Status des Servers bleiben unverändert.

**Umzug auf einen neuen Server:** Auf dem alten Server eine Sicherung herunterladen, auf dem neuen
Server die Anwendung installieren (Einrichtungsassistent **nicht** durchlaufen), Sicherung über
**Wiederherstellen vom PC** einspielen, DNS-Eintrag der Domain auf die neue IP-Adresse ändern.

### Auf der Kommandozeile

```bash
sudo bash /opt/email-einfach-sicher/backup.sh                  # Vollsicherung
sudo bash /opt/email-einfach-sicher/backup.sh --config-only    # Konfigurationssicherung
sudo bash /opt/email-einfach-sicher/manage.sh autobackup on 02:30 full     # oder: config
sudo bash /opt/email-einfach-sicher/manage.sh list-backups
sudo bash /opt/email-einfach-sicher/manage.sh restore sicherung-DATUM.tar.gz   # Datei muss in /opt/email-einfach-sicher/backups liegen
```

Kopieren Sie Sicherungen regelmäßig auf ein anderes System (PC, NAS).

---

## 9. Updates

**Mit dem Installationsprogramm:** Neue Version des Installationsprogramms starten, verbinden,
Reiter **Installieren & Update** → **Auf Version … aktualisieren**. Alternativ unter *Andere Version
einspielen* eine heruntergeladene `email-einfach-sicher.zip` auswählen.

**Auf der Kommandozeile:** Neue ZIP-Datei auf den Server kopieren, entpacken und
`sudo bash email-einfach-sicher/update.sh` ausführen.

Vor jedem Update wird automatisch eine Konfigurationssicherung erstellt. Daten und Einstellungen
bleiben erhalten.

Neue Versionen, die Anleitungen und das Änderungsprotokoll finden Sie auf GitHub:
<https://github.com/uh-si/email-einfach-sicher/releases>. Administratoren erreichen die Projektseite auch
über den Link unten im Menü der Weboberfläche. Unter *System → Dienste* prüft **Nach Updates suchen** auf Klick,
ob auf GitHub eine neuere Version veröffentlicht ist. Dabei werden keine Daten Ihrer Installation übertragen,
und es wird nichts automatisch installiert.

Ab Version 1.3.0 lädt das Update zusätzlich Schriften und PDF-Bausteine von `deb.debian.org`. Ist dieser
Server (z. B. durch eine Firewall) nicht erreichbar, läuft die Anwendung trotzdem; nur PDFs aus dem Menü
„Dokumente“ können dann nicht erzeugt werden. Nach Freigabe genügt ein erneutes Update.

**Ubuntu selbst** hält sich aktuell, wenn Sie im Installationsprogramm unter **Erweiterungen** die
*Automatischen Sicherheitsupdates* einschalten (empfohlen).

---

## 10. Ports und Erweiterungen

Im Installationsprogramm:
* **Ports**: HTTP- und HTTPS-Port ändern (z. B. wenn 443 von einem anderen Programm benötigt wird).
  Das Programm prüft, ob die Ports frei sind, startet die Anwendung neu und passt eine aktive Firewall an.
  Steht ein Router mit anderer Weiterleitung davor, tragen Sie den von außen sichtbaren Port in
  der Weboberfläche unter *Einstellungen → Server & Domain* als öffentlichen HTTPS-Port ein.
* **Erweiterungen**: Virenscanner (ClamAV), automatische Ubuntu-Sicherheitsupdates, Firewall (ufw;
  SSH und die Weboberfläche bleiben erreichbar).
* **Wartung**: Dienste neu starten, Protokoll ansehen, Benutzer-Notfälle (siehe unten).

Auf der Kommandozeile: `sudo bash /opt/email-einfach-sicher/manage.sh` zeigt alle Befehle
(z. B. `ports 8080 8443`, `clamav on`, `firewall on`).

---

## 11. Fehlerbehebung und Notfälle

| Problem | Lösung |
|---|---|
| Installationsprogramm: „Server nicht erreichbar“ | IP-Adresse und SSH-Port prüfen. Läuft SSH? (`sudo apt install openssh-server`) |
| Installationsprogramm: „sudo fehlgeschlagen“ | Der Benutzer braucht Administratorrechte: `sudo usermod -aG sudo BENUTZER` (als Administrator ausführen). |
| „Der Server-Schlüssel hat sich geändert“ | Normal nach einer Neuinstallation des Servers. Sonst abbrechen und prüfen. |
| Seite nach Schritt 1 nicht erreichbar | DNS-Eintrag prüfen, Ports 80/443 freigeben, 2 Minuten warten. Zurück zu Schritt 1 über `http://IP/setup?step=server`. Bei belegten Ports: Installationsprogramm → Ports. |
| Testmail schlägt fehl | Die Fehlermeldung enthält einen Tipp. Häufig fehlt die Administratorzustimmung für `Mail.Send`, oder es wurde die Geheimnis-ID statt des Werts kopiert. |
| Virenscanner „nicht erreichbar“ | Nach dem ersten Start lädt ClamAV einige Minuten Signaturen. Bei wenig RAM ist er nicht installiert (siehe Einstellungen → Sicherheit). |
| Passwort vergessen | Anmeldeseite → „Passwort vergessen?“ |

**Notfälle** (z. B. wenn der einzige Administrator sein Smartphone verloren hat): Installationsprogramm →
**Wartung** → E-Mail-Adresse eingeben → *2FA zurücksetzen* oder *Link zum Passwort setzen*.
Oder auf dem Server:
```bash
cd /opt/email-einfach-sicher
sudo docker compose exec app python -m ees.cli list-users
sudo docker compose exec app python -m ees.cli reset-2fa  admin@ihre-domain.de
sudo docker compose exec app python -m ees.cli reset-link admin@ihre-domain.de
sudo docker compose exec app python -m ees.cli unlock     admin@ihre-domain.de
```

**Weboberfläche nach falscher Domain-Eingabe nicht mehr erreichbar:** Installationsprogramm →
**Wartung** → *Notfallzugang über IP-Adresse* → **Notfallzugang freischalten**. Dann im eigenen Netz
`http://IP-DES-SERVERS` öffnen, anmelden und unter *Einstellungen → Server & Domain* die Adresse
korrigieren. Beim Speichern wird der Notfallzugang automatisch wieder entfernt.
(Kommandozeile: `sudo bash /opt/email-einfach-sicher/manage.sh ip-access 192.168.1.20`)

**Protokolle ansehen:**
```bash
cd /opt/email-einfach-sicher && sudo docker compose logs --tail 100 app
sudo docker compose logs --tail 100 caddy
```

**Dienste neu starten:**
```bash
cd /opt/email-einfach-sicher && sudo docker compose restart
```
