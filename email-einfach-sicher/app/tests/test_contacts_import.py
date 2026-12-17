"""Adressbuch-Import: typische Exporte aus Outlook und anderen Programmen."""
import pytest

from ees.contacts_import import ImportError_, merge, parse

# Outlook klassisch (deutsch): ANSI/cp1252, Komma, alle Felder in Anführungszeichen, mehrzeilige Notizen
OUTLOOK_DE_HEAD = ('"Anrede","Vorname","Weitere Vornamen","Nachname","Suffix","Firma","Abteilung","Position",'
                   '"Straße geschäftlich","Ort geschäftlich","Postleitzahl geschäftlich","Telefon geschäftlich",'
                   '"E-Mail-Adresse","E-Mail-Typ","E-Mail: Angezeigter Name","E-Mail 2: Adresse","E-Mail 2: Typ",'
                   '"E-Mail 2: Angezeigter Name","E-Mail 3: Adresse","E-Mail 3: Typ","E-Mail 3: Angezeigter Name",'
                   '"Notizen","Priorität","Privat","Vertraulichkeit"')
OUTLOOK_DE = "\r\n".join([
    OUTLOOK_DE_HEAD,
    '"Herr","Jürgen","","Müller","","Bäckerei Müller GmbH","","Inhaber","Hauptstraße 1","München","80331",'
    '"089 123","j.mueller@baeckerei-mueller.de","SMTP","Jürgen Müller (j.mueller@baeckerei-mueller.de)",'
    '"juergen@privat.de","SMTP","Jürgen privat","","","","Kunde seit 2019,\r\nbevorzugt Anruf; vormittags","Normal",'
    '"Aus","Normal"',
    '"Frau","Erika","Maria","Beispiel","","Beispiel AG","","","","","","","ERIKA@Beispiel.DE","SMTP","","","","",'
    '"","","","","Normal","Aus","Normal"',
    # Kollege aus dem eigenen Exchange: keine echte Mailadresse -> überspringen
    '"","Max","","Kollege","","","","","","","","","/o=ExchangeLabs/ou=Exchange Administrative Group '
    '(FYDIBOHF23SPDLT)/cn=Recipients/cn=abc-max","EX","Max Kollege","","","","","","","","Normal","Aus","Normal"',
    # nur Anzeigename, sonst kein Name
    '"","","","","","","","","","","","","info@firma-ohne-name.de","SMTP","Firma Info (info@firma-ohne-name.de)",'
    '"","","","","","","","Normal","Aus","Normal"',
]) + "\r\n"

OUTLOOK_WEB = ("﻿First Name,Middle Name,Last Name,Title,Suffix,Nickname,Given Yomi,Surname Yomi,E-mail Address,"
               "E-mail 2 Address,E-mail 3 Address,Home Phone,Company,Job Title,Notes\n"
               "Anna,,Smith,,,,,,anna.smith@example.com,,,,Example Ltd,CEO,\n"
               "Bob,,Jones,,,,,,,bob@jones.example,,,\"Jones, Bob & Co\",,\"multi\nline\"\n")

EXCEL_SEMI = "Name;E-Mail;Firma\r\nStefan Groß;s.gross@beispiel.de;Groß & Söhne KG\r\n;ohne.name@beispiel.de;\r\n"

GOOGLE = ("First Name,Middle Name,Last Name,Phonetic First Name,Organization Name,Organization Title,"
          "E-mail 1 - Label,E-mail 1 - Value,E-mail 2 - Label,E-mail 2 - Value\n"
          "Lisa,,Lang,,Lang Consulting,,* Work,lisa@lang-consulting.de,Home,lisa.lang@gmail.example\n")

THUNDERBIRD = ("Vorname,Nachname,Anzeigename,Spitzname,Primäre E-Mail-Adresse,Sekundäre E-Mail-Adresse,"
               "Tel. dienstlich,Firma\nTom,Taler,Tom Taler (Büro),,tom@taler.de,,,Taler GmbH\n")

LIST_ONLY = "kunde1@example.org\nkunde2@example.org\n\nKunde Drei <kunde3@example.org>\n"

VCARD_OUTLOOK = ("BEGIN:VCARD\r\nVERSION:2.1\r\n"
                 "N;LANGUAGE=de;CHARSET=Windows-1252;ENCODING=QUOTED-PRINTABLE:M=FCller;J=FCrgen\r\n"
                 "FN;CHARSET=Windows-1252;ENCODING=QUOTED-PRINTABLE:J=FCrgen M=FCller\r\n"
                 "ORG;CHARSET=Windows-1252;ENCODING=QUOTED-PRINTABLE:B=E4ckerei M=FCller GmbH mit einem sehr langen=\r\n"
                 " Namen\r\n"
                 "EMAIL;PREF;INTERNET:j.mueller@baeckerei-mueller.de\r\n"
                 "EMAIL;INTERNET:mueller.privat@example.de\r\nEND:VCARD\r\n")

VCARD_APPLE = ("BEGIN:VCARD\nVERSION:3.0\nN:Weber;Jonas;;;\nFN:Jonas Weber\nORG:Partner GmbH\\, Berlin;Einkauf\n"
               "item1.EMAIL;type=INTERNET;type=pref:j.weber@partner-gmbh.de\nitem1.X-ABLabel:_$!<Work>!$_\n"
               "END:VCARD\nBEGIN:VCARD\nVERSION:4.0\nN:Becker;Martina;;;\nEMAIL;TYPE=work:m.becker@architektur-\n"
               " becker.de\nEND:VCARD\nBEGIN:VCARD\nVERSION:3.0\nFN:Ohne Mail\nTEL:123\nEND:VCARD\n")


def by_mail(entries):
    """Nur E-Mail, Name und Firma vergleichen (Anschrift wird in eigenen Tests geprüft)."""
    return {e["email"]: {k: e[k] for k in ("email", "name", "company")} for e in entries}


def test_addresses_and_salutation():
    r = {e["email"]: e for e in parse(OUTLOOK_DE.encode("cp1252"), "Kontakte.CSV")}
    e = r["j.mueller@baeckerei-mueller.de"]
    assert (e["salutation"], e["street"], e["city"]) == ("Herr", "Hauptstraße 1", "München")
    v = parse(b"BEGIN:VCARD\nVERSION:3.0\nN:Muster;Erika;;Frau Dr.;\nFN:Erika Muster\nEMAIL:e@m.de\n"
              b"ADR;TYPE=HOME:;;Weg 5;Musterstadt;;12345;Deutschland\nADR;TYPE=WORK:;;Amtsplatz 1;Amtsstadt;;54321;\n"
              b"END:VCARD\n", "x.vcf")[0]
    assert (v["salutation"], v["title"], v["street"], v["zip"], v["city"]) == ("Frau", "Dr.", "Amtsplatz 1", "54321", "Amtsstadt")


def test_outlook_classic_german_ansi():
    r = by_mail(parse(OUTLOOK_DE.encode("cp1252"), "Kontakte.CSV"))
    assert set(r) == {"j.mueller@baeckerei-mueller.de", "juergen@privat.de", "erika@beispiel.de",
                      "info@firma-ohne-name.de"}
    assert r["j.mueller@baeckerei-mueller.de"] == {"email": "j.mueller@baeckerei-mueller.de", "name": "Jürgen Müller",
                                                   "company": "Bäckerei Müller GmbH"}
    assert r["juergen@privat.de"]["name"] == "Jürgen Müller"
    assert r["erika@beispiel.de"]["name"] == "Erika Maria Beispiel"
    assert r["info@firma-ohne-name.de"]["name"] == "Firma Info"
    # dieselbe Datei als UTF-8 bzw. UTF-16
    assert by_mail(parse(OUTLOOK_DE.encode("utf-8-sig"), "k.csv")) == r
    assert by_mail(parse(OUTLOOK_DE.encode("utf-16"), "k.csv")) == r


def test_outlook_web_google_thunderbird_excel():
    r = by_mail(parse(OUTLOOK_WEB.encode(), "contacts.csv"))
    assert r["anna.smith@example.com"] == {"email": "anna.smith@example.com", "name": "Anna Smith",
                                           "company": "Example Ltd"}
    assert r["bob@jones.example"]["company"] == "Jones, Bob & Co"
    r = by_mail(parse(EXCEL_SEMI.encode("cp1252"), "liste.csv"))
    assert r["s.gross@beispiel.de"] == {"email": "s.gross@beispiel.de", "name": "Stefan Groß",
                                        "company": "Groß & Söhne KG"}
    assert r["ohne.name@beispiel.de"]["name"] == ""
    r = by_mail(parse(GOOGLE.encode(), "google.csv"))
    assert set(r) == {"lisa@lang-consulting.de", "lisa.lang@gmail.example"}
    assert r["lisa@lang-consulting.de"]["name"] == "Lisa Lang" and r["lisa@lang-consulting.de"]["company"] == "Lang Consulting"
    r = by_mail(parse(THUNDERBIRD.encode(), "tb.csv"))
    assert r["tom@taler.de"] == {"email": "tom@taler.de", "name": "Tom Taler (Büro)", "company": "Taler GmbH"}
    r = by_mail(parse(LIST_ONLY.encode(), "liste.txt"))
    assert set(r) == {"kunde1@example.org", "kunde2@example.org", "kunde3@example.org"}


def test_vcards():
    r = by_mail(parse(VCARD_OUTLOOK.encode("cp1252"), "Jürgen Müller.vcf"))
    assert r["j.mueller@baeckerei-mueller.de"] == {"email": "j.mueller@baeckerei-mueller.de", "name": "Jürgen Müller",
                                                   "company": "Bäckerei Müller GmbH mit einem sehr langen Namen"}
    assert "mueller.privat@example.de" in r
    r = by_mail(parse(VCARD_APPLE.encode(), "alle.vcf"))
    assert r == {"j.weber@partner-gmbh.de": {"email": "j.weber@partner-gmbh.de", "name": "Jonas Weber",
                                             "company": "Partner GmbH, Berlin"},
                 "m.becker@architektur-becker.de": {"email": "m.becker@architektur-becker.de", "name": "Martina Becker",
                                                    "company": ""}}


def test_rejects_and_merge():
    for data, name in ((b"PK\x03\x04xxxx", "kontakte.xlsx"), (b"!BDN" + b"\x00" * 50, "outlook.pst"),
                       (b"\x00\x01\x02", "bild.csv"), (b"x" * (5 * 1024 * 1024 + 1), "riesig.csv")):
        with pytest.raises(ImportError_):
            parse(data, name)
    assert parse(b"", "leer.csv") == [] and parse(b"Name;Telefon\nA;1\n", "x.csv") == []
    m = merge([{"email": "a@b.de", "name": "", "company": "X"}, {"email": "a@b.de", "name": "Anna", "company": "Y"}])
    assert [{k: x[k] for k in ("email", "name", "company")} for x in m] == [{"email": "a@b.de", "name": "Anna", "company": "X"}]
