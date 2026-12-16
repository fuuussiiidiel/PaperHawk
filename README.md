<p align="center">
  <img src="frontend/public/favicon.svg" alt="" width="72" height="72">
</p>

<h1 align="center">PaperHawk</h1>

<p align="center">
  <strong>Herstellerunabhängiges Drucker-Monitoring für Verwaltungen, Schulen und IT-Dienstleister.</strong><br>
  Füllstände, Seitenzähler, Firmware und Sicherheit aller Netzwerkdrucker im Blick – für einen oder viele Kunden.
</p>

<p align="center">
  <a href="https://github.com/fuuussiiidiel/PaperHawk/actions/workflows/ci.yml"><img alt="Prüfung" src="https://github.com/fuuussiiidiel/PaperHawk/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Lizenz: AGPL-3.0" src="https://img.shields.io/badge/Lizenz-AGPL--3.0-blue.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB">
  <img alt="Oberfläche: React + Tailwind" src="https://img.shields.io/badge/Oberfl%C3%A4che-React%20%2B%20Tailwind-38BDF8">
  <img alt="Betrieb: Docker" src="https://img.shields.io/badge/Betrieb-Docker-2496ED">
  <img alt="Datenbank: PostgreSQL" src="https://img.shields.io/badge/Datenbank-PostgreSQL-4169E1">
</p>

<p align="center">
  <img src="docs/screenshots/01-dashboard.png" alt="Dashboard mit allen Druckern aller Kunden" width="100%">
</p>

---

## Warum PaperHawk?

In vielen Organisationen stehen Drucker verschiedener Hersteller – HP im Rathaus, Ricoh im
Kopierraum, Brother in der Schule, Epson in der Kita. Jedes Gerät hat eine eigene
Weboberfläche, Tonerstände fallen erst auf, wenn nichts mehr geht, und welche Firmware wo
läuft, weiß niemand so genau.

**PaperHawk fragt alle Drucker per SNMP ab – nur lesend – und zeigt alles an einem Ort:**
was leer wird, was bestellt werden muss, wer wie viel druckt, welche Geräte ein
Firmware-Update brauchen und welche gegen die Sicherheitsvorgaben verstoßen.

## Funktionen

| | |
|---|---|
| **Dashboard** | Alle Drucker als Karten mit Ampel, Füllständen, Fehlern (z. B. Papierstau), Seiten und Firmware. Probleme stehen oben. Filter nach Kunde, Standort und Zustand. |
| **Energiesparmodus** | Schlafende Drucker werden vor der Abfrage kurz „angeklopft“ und geweckt. Wer nur schläft, gilt nicht als ausgefallen – keine unnötigen Ausfall-Mails. |
| **Mandantenfähig** | Kunden bzw. Tochterfirmen mit eigenen Standorten, Druckern, Zugangsdaten, Richtlinien und Bestellnummern. Konten sehen nur ihre Kunden – passend für Holdings, Träger und IT-Dienstleister. |
| **Verbrauchsmaterial** | Alles unter der Warnschwelle (global, je Kunde oder je Drucker einstellbar) mit **Bestellnummer** (automatisch erkannt oder je Kunde hinterlegt), geschätzter **Restlaufzeit** und „bestellt“-Markierung. Bestellliste mit einem Klick in die Zwischenablage. |
| **Verlauf & Berichte** | Füllstandsverlauf je Drucker; gedruckte Seiten je Drucker, Standort, Kunde, Nutzer, Modell oder Hersteller – getrennt nach Schwarzweiß und Farbe, als CSV für Excel. |
| **Netzsuche** | Netzbereiche je Kunde nach Druckern durchsuchen (SNMP, nur lesend), bereits erfasste Geräte werden erkannt, neue mit einem Klick übernommen – manuell oder nach Zeitplan. |
| **Sammler** | Für Kundennetze ohne direkte Verbindung – auch wenn mehrere Kunden dasselbe Netz haben (z. B. Fritzbox `192.168.178.0/24`): ein Raspberry Pi vor Ort fragt ab und meldet sich **nur ausgehend per HTTPS** – Aufträge kommen trotzdem in Sekunden an (Long Polling). Kopplung per Einmal-Code, **Client-Zertifikat (mTLS)**, sperrbar, fest an einen Kunden gebunden, Sicherheitsprüfung vor Ort, **Aktualisierung per Knopf** oder nachts automatisch. |
| **Eigene CA & HTTPS** | Jede Installation hat ihre eigene Zertifizierungsstelle: HTTPS direkt aus dem Container mit automatisch erneuertem Zertifikat, Sammler vertrauen nur dieser CA (Fingerabdruck), weitere Zertifikate z. B. für einen Reverse-Proxy. CA-Wechsel ohne Vor-Ort-Termin, Sperrliste (CRL). |
| **Benachrichtigungen** | E-Mails über den eigenen Smarthost bei Toner niedrig/leer, Störung, Ausfall, Firmware-Update oder Sicherheitsverstoß – für alle Kunden, je Kunde oder direkt an die Mitarbeiterin am Drucker. Nur bei Änderungen, gebündelt, mit Bestellnummer. |
| **Firmware** | Installierte Firmware aller Geräte, Referenzversion je Modell (optional mit Update-Datei) und „Update verfügbar“ auf einen Blick. |
| **Sicherheit** | Richtlinien wie *HTTP aus/HTTPS an*, *FTP/Telnet/SMB aus*, *keine Standard-Community*, *kein TLS 1.0/1.1*, *Firmware aktuell*. Zuordnung Drucker › Standort › Kunde › global. Auswertung, welches Gerät gegen welche Regel verstößt. |
| **Zugangsdaten** | SNMP v1, v2c und **v3** (inkl. Kontext, z. B. HP Jetdirect) sowie Anmeldungen für Drucker-Weboberflächen – verschlüsselt gespeichert, mit Geltungsbereich je Kunde, Standort, Hersteller oder Modell. |
| **Herstellerprofile** | Neue Hersteller und Modelle per **YAML-Profil** direkt in der Weboberfläche – mit Prüfung, Vorschau und Testabfrage, ohne Programmierung. |
| **Rollen & Anmeldung** | Oberadmin, Administrator und Betrachter; **Zwei-Faktor-Anmeldung** (Authenticator-App, QR-Code lokal erzeugt) – Pflicht je Rolle oder Kunde; Anmeldeschutz, Notfallzugang. |
| **Modern** | Hell/Dunkel, mobil nutzbar, deutschsprachig. Docker mit PostgreSQL, alle Daten als Dateien unter einem Ordner. |

## Einblicke

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/03-drucker-detail.png" alt="Detailseite eines Druckers"><br><sub><b>Drucker im Detail</b> – Füllstände, Sicherheitsprüfung, Gerätedaten und 30-Tage-Verlauf</sub></td>
    <td width="50%"><img src="docs/screenshots/05-verbrauchsmaterial.png" alt="Verbrauchsmaterial mit Bestellnummern"><br><sub><b>Verbrauchsmaterial</b> – Bestellnummern je Kunde, Restlaufzeit, „bestellt“-Markierung</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/06-berichte.png" alt="Berichte je Kunde"><br><sub><b>Berichte</b> – gedruckte Seiten je Kunde, Schwarzweiß und Farbe, CSV-Export</sub></td>
    <td><img src="docs/screenshots/07-sicherheit.png" alt="Sicherheitsauswertung"><br><sub><b>Sicherheit</b> – Erfüllungsgrad und Verstöße nach Regel</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/02-kundenwahl.png" alt="Kundenauswahl"><br><sub><b>Mandanten</b> – ein Umschalter für alle Seiten</sub></td>
    <td><img src="docs/screenshots/13-kundenadmin-dashboard.png" alt="Sicht eines Kunden-Administrators"><br><sub><b>Sicht eines Kunden</b> – Administratoren sehen nur ihre eigenen Geräte</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/08-firmware.png" alt="Firmware-Übersicht"><br><sub><b>Firmware</b> – Referenzversion je Modell, veraltete Geräte</sub></td>
    <td><img src="docs/screenshots/10-benutzer.png" alt="Benutzerverwaltung"><br><sub><b>Benutzer</b> – Rollen und Kundenzuordnung</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/11-sicherheitsrichtlinien.png" alt="Sicherheitsrichtlinien"><br><sub><b>Richtlinien</b> – gemeinsam oder je Kunde, mit Vorlage „Basisschutz“</sub></td>
    <td><img src="docs/screenshots/14-dashboard-dunkel.png" alt="Dashboard im dunklen Design"><br><sub><b>Dunkles Design</b></sub></td>
  </tr>
</table>

<details>
<summary>Weitere Ansichten</summary>

| Netzsuche | Druckerliste | Kunden | Zugangsdaten | Zertifikate | Handy |
|---|---|---|---|---|---|
| <img src="docs/screenshots/16-netzsuche.png" alt="Netzsuche mit gefundenen Druckern"> | <img src="docs/screenshots/04-druckerliste.png" alt="Druckerliste"> | <img src="docs/screenshots/09-kunden.png" alt="Kundenverwaltung"> | <img src="docs/screenshots/12-zugangsdaten.png" alt="Zugangsdaten"> | <img src="docs/screenshots/17-zertifikate.png" alt="Eigene Zertifizierungsstelle und HTTPS"> | <img src="docs/screenshots/15-handy.png" alt="Ansicht auf dem Handy"> |

</details>

<sub>Alle Kunden, Personen, Adressen und Geräte in den Screenshots sind Beispieldaten.</sub>

## Unterstützte Geräte

PaperHawk nutzt die Standard-MIBs, die praktisch jeder Netzwerkdrucker liefert
(Printer-MIB RFC 3805, Host-Resources-MIB, Entity-MIB). Damit funktionieren Füllstände,
Zähler, Status und Fehler herstellerübergreifend. Herstellerprofile ergänzen Besonderheiten:

| Hersteller | Profil | Zusätzlich |
|---|---|---|
| HP (Jetdirect) | `hp` | Firmware-Datumscode, Seitenzähler Schwarzweiß/Farbe, SNMPv3 mit Kontext – am Gerät verifiziert (Color LaserJet MFP M476dw) |
| Brother | `brother` | Tonerstand in %, Firmware – verifiziert (HL-L5100DN) |
| Ricoh | `ricoh` | Firmware, Seitenzähler Schwarzweiß/Farbe – verifiziert (SP C361SFNw, IM C4500) |
| Kyocera, TA Triumph-Adler, UTAX | `kyocera` | Firmware, Grundmodell, Bedienfeld-Anzeige, Seitenzähler Schwarzweiß/Farbe; Erkennung auch bei sysObjectID `0.0` – verifiziert (UTAX P-4531i MFP, TA 5008ci) |
| Epson | `epson` | Erkennung und Modell (WF-C5890) |
| alle anderen | `generic-printer-mib` | alles aus den Standard-MIBs |

Eigene Profile lassen sich in der Weboberfläche anlegen (*System → Profile*) oder als
YAML-Datei unter `profiles/custom/` ablegen. Welche Werte ein Gerät liefert, zeigt der Reiter
**SNMP-Rohwerte** auf der Drucker-Detailseite (auch für Drucker hinter einem Sammler) – mit
Download als anonymisierte Aufzeichnung.

## Schnellstart (Docker)

Voraussetzung: ein Linux-Server mit Docker, der die Drucker per SNMP (UDP 161) erreicht.
Alles liegt unter einem Ordner – Datenbank (PostgreSQL, eigener Container), Sicherungen, Profile,
Firmware-Dateien.

Als `root`:

```bash
git clone https://github.com/fuuussiiidiel/PaperHawk.git /home/paperhawk/app
```

```bash
cd /home/paperhawk && bash app/deploy/setup.sh && docker compose up -d --build
```

Danach **http://\<server\>:8089** öffnen und das erste Konto anlegen – es wird Oberadmin.
HTTPS (eigene CA; Browser Port 8444, Sammler Port 8443) lässt sich danach in der Oberfläche einschalten. Ausführlich:
[deploy/README.md](deploy/README.md).

**Aktualisieren:**

```bash
cd /home/paperhawk/app && git pull && cd .. && docker compose build --pull && docker compose up -d
```

Vor jedem Datenbank-Update legt PaperHawk eine Sicherung der Datenbank unter `backups/` an. Die
eigentliche Sicherung des Servers ist Sache des Betreibers – was dazugehört, steht im
[Handbuch, Abschnitt 8](docs/HANDBUCH.md#8-sicherung-und-wiederherstellung).

## Dokumentation

- [Änderungen](CHANGELOG.md) – was in welcher Version neu ist
- [Administratorhandbuch](docs/HANDBUCH.md) – **So funktioniert PaperHawk**, Kunden, Drucker, Zugangsdaten, Sicherheit, Benutzer, **Kennwort vergessen**, Sicherung, Fehlersuche, Begriffe
- [Installation](deploy/README.md) – Server einrichten, Docker
- [Sammler](deploy/collector/README.md) – Raspberry Pi oder Debian im Kundennetz einrichten und härten
- [Herstellerprofile](docs/PROFILE.md) – eigene Profile für weitere Hersteller und Modelle schreiben
- [Mitmachen](CONTRIBUTING.md) – Fehler melden, Geräte und Profile beisteuern
- REST-API: `/api/docs` auf der laufenden Installation (nach Anmeldung)

## Sicherheit

- SNMP ausschließlich **lesend** – PaperHawk verändert an den Druckern nichts. (Einzige
  Ausnahme ist die optionale Prüfregel „SNMP-Community nur lesend“: Sie schreibt den
  Kontakt-Eintrag mit seinem eigenen Wert zurück, am Gerät ändert sich dadurch nichts.)
- Zugangsdaten verschlüsselt, Kennwörter mit Argon2 gehasht, Zwei-Faktor-Anmeldung (TOTP),
  Sitzungs-Cookies `HttpOnly` (über HTTPS `Secure`) mit CSRF-Schutz, Content-Security-Policy,
  Anmeldesperre nach Fehlversuchen.
- Strikte Mandantentrennung: Zugangsdaten eines Kunden werden nie an Geräte eines anderen
  Kunden gesendet; Sammler können nur Daten ihres eigenen Kunden liefern.
- Sammler: nur ausgehende HTTPS-Verbindungen, Einmal-Kopplungscode, eigener sperrbarer
  Schlüssel (serverseitig nur als Prüfsumme) plus Client-Zertifikat (mTLS), dessen Schlüssel
  das Gerät nie verlässt; schreibgeschützter Container ohne Rechte; Ratenbegrenzung.
- Eigene CA: HTTPS ohne fremde Dienste, Sammler prüfen den Server gegen den Fingerabdruck der CA;
  Sperrliste (CRL) für gesperrte Zertifikate.
- Sammler-Updates nur aus dem offiziellen Repository und nie auf eine ältere Version.
- Kein Hochladen von ausführbarem Code über die Weboberfläche.
- Feste, geprüfte Versionen aller Abhängigkeiten; automatische Prüfung auf bekannte
  Schwachstellen (siehe [SECURITY.md](SECURITY.md)).

## Entwicklung

Backend: Python 3.12+, FastAPI, SQLAlchemy/Alembic, PostgreSQL, PySNMP. Oberfläche: React,
TypeScript, Vite, Tailwind CSS, shadcn/ui.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

Für Entwicklung und Tests eine PostgreSQL-Datenbank starten (einmalig):

```bash
docker run -d --name paperhawk-dev-db -e POSTGRES_PASSWORD=dev -p 5432:5432 postgres:17
```

Tests (jeder Test legt sich eine eigene, frische Datenbank an und löscht sie danach):

```bash
PAPERHAWK_TEST_DATABASE_URL=postgresql+psycopg://postgres:dev@localhost:5432/postgres pytest
```

Weboberfläche entwickeln (zwei Terminals; das Frontend leitet `/api` an das Backend weiter):

```bash
PAPERHAWK_DATABASE_URL=postgresql+psycopg://postgres:dev@localhost:5432/postgres paperhawk serve
```

```bash
cd frontend && npm ci && npm run dev
```

Die Tests laufen gegen aufgezeichnete SNMP-Antworten (`tests/fixtures/*.snmprec`) und –
falls `snmpsim` installiert ist – zusätzlich über echtes UDP gegen einen SNMP-Simulator.


### Kommandozeile

| Befehl | Zweck |
|---|---|
| `paperhawk probe <IP>` | Drucker abfragen und alle Werte anzeigen (`--json`, SNMPv3 mit `--v3-user` …) |
| `paperhawk walk <IP>` | alle SNMP-Werte aufzeichnen (standardmäßig anonymisiert) |
| `paperhawk profiles list` / `check <datei>` / `show <id>` | Profile anzeigen und prüfen |
| `paperhawk serve` | Weboberfläche und REST-API starten (Port 8089) |
| `paperhawk users reset-password <name> --admin` | Notfallzugang: Kennwort setzen, Oberadmin |
| `paperhawk collector enroll \| run \| status` | Sammler koppeln, betreiben, Verbindung prüfen |

## Fahrplan

Version 1.0 ist für den produktiven Einsatz gedacht. Als Nächstes geplant:

- weitere am Gerät verifizierte Modelle (Epson, Brother Farbe) – Beiträge willkommen
- Anmeldung über Active Directory/LDAP und Passkeys
- Anbindung an NetBox

## Lizenz

Copyright © 2026 Sebastian Stangneth

PaperHawk ist freie Software unter der [GNU Affero General Public License Version 3](LICENSE) (AGPL-3.0-only).

Zusatzbedingung nach § 7(b) AGPLv3: Der Urhebervermerk „© <Jahr> Sebastian Stangneth“ muss in der Oberfläche erhalten und gut sichtbar bleiben, und zwar (a) im dauerhaft sichtbaren Navigationsbereich (Seitenleiste oder Fußzeile) und (b) auf der Seite „Über PaperHawk“ oder einer entsprechenden Seite. Geänderte Fassungen dürfen weitere Vermerke ergänzen, diesen aber nicht entfernen, verstecken oder verändern. Verbindlich ist der englische Wortlaut am Ende der Datei [LICENSE](LICENSE).
