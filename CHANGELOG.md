# Änderungen

Versionen nach [Semantic Versioning](https://semver.org/lang/de/). Solange die Hauptversion 0 ist,
kommen neue Funktionen in die mittlere Stelle (0.**6**.0), reine Fehlerbehebungen in die letzte.
Datenbank-Änderungen laufen beim Start automatisch – vorher legt PaperHawk eine Sicherung an.

## 1.0.0 – 2026-12-16

Erste stabile Version. Gegenüber 0.9.3 keine Änderungen an Funktion oder Datenbank.

- Screenshots in der README auf den aktuellen Stand gebracht.
- Anleitung für eigene Herstellerprofile als `docs/PROFILE.md`; `CONTRIBUTING.md` und
  Vorlagen für Fehlermeldungen und Gerätewünsche.

## 0.9.3 – 2026-12-16

### Geändert
- Repository öffentlich: Server und Sammler klonen per HTTPS ohne Schlüssel. Bestehende
  Installationen mit Deploy Key laufen unverändert weiter (Umstellung siehe Installationsanleitungen).
- Lizenztext identisch mit CertPilot (AGPLv3 + Zusatzbestimmung 7(b)); `NOTICE` entfällt.
- `SECURITY.md` überarbeitet: Lücken vertraulich über GitHub melden.
- Beispieldaten in Doku und Tests neutralisiert.

## 0.9.2 – 2026-12-16

### Neu
- Sicherheitsregel **„SNMP-Community nur lesend“**: Statt `public` ganz zu sperren, reicht es,
  wenn die Community nur lesen darf (z. B. weil Windows sie für den Druckerstatus braucht). Die
  Prüfung schreibt den Kontakt-Eintrag (sysContact) mit seinem eigenen Wert zurück – am Drucker
  ändert sich nichts. Im Richtlinien-Editor die Regel „SNMP mit Standard-Community gesperrt“
  durch diese ersetzen.

### Verbessert
- Sicherheitsprüfung: Ist ein Port nicht erreichbar, steht jetzt der Grund dabei – *Verbindung
  abgelehnt* (Dienst am Gerät aus) oder *keine Antwort* (Firewall/Netz dazwischen oder Gerät zu
  langsam, dann ggf. *Timeout Portprüfung* erhöhen).

## 0.9.1 – 2026-12-13

### Lizenz
- PaperHawk steht jetzt unter der **GNU Affero General Public License v3** (AGPLv3, bisher
  Apache 2.0) mit einer Zusatzbestimmung nach Abschnitt 7(b): Die Namensnennung
  „© <Jahr> Sebastian Stangneth“ muss in der Oberfläche sichtbar bleiben (Seitenleiste bzw.
  Fußzeile und Seite „Über PaperHawk“). Siehe `LICENSE`.
- Seite „Über PaperHawk“: Lizenz mit Link, Hinweis auf fehlende Gewährleistung und die
  Zusatzbestimmung.

## 0.9.0 – 2026-12-10

**Aktualisieren** wie gewohnt; Migration 0027 läuft beim Start automatisch:

```bash
cd /home/paperhawk/app && git pull && cd .. && docker compose build --pull && docker compose up -d
```

### Neu
- **Drucker-Weboberfläche per HTTPS:** Der Knopf *Weboberfläche* öffnet Drucker jetzt
  standardmäßig per HTTPS (bisher HTTP, das an vielen Druckern abgeschaltet ist). Vorgabe unter
  *System → Einstellungen → Drucker-Weboberflächen*.
- Je Drucker wählbar (*Bearbeiten → Zugang und Weboberfläche*): Automatisch, HTTPS, HTTP oder eine
  eigene Adresse mit Port, z. B. `https://{host}:8443/`.

## 0.8.0 – 2026-12-05

**Aktualisieren** wie gewohnt (keine Datenbank-Änderung):

```bash
cd /home/paperhawk/app && git pull && cd .. && bash app/deploy/setup.sh && docker compose build --pull && docker compose up -d
```

### Neu
- **Nur noch HTTPS – als Schalter je Server** (*System → Zertifikate*):
  - *HTTP auf HTTPS umleiten:* `http://<server>:8089` leitet auf `https://<server>:8444` um.
    Sammler, Gesundheitsprüfung und das CA-Zertifikat bleiben über HTTP erreichbar; läuft HTTPS
    nicht, wird nicht umgeleitet.
  - *HSTS:* Browser merken sich ein Jahr lang, PaperHawk nur verschlüsselt aufzurufen.
  - Notfallbefehl `paperhawk http-allow` schaltet beides auf dem Server aus.

## 0.7.1 – 2026-11-30

**Aktualisieren** wie gewohnt; `setup.sh` trägt den neuen Port in eine vorhandene
`docker-compose.yml` ein:

```bash
cd /home/paperhawk/app && git pull && cd .. && bash app/deploy/setup.sh && docker compose build --pull && docker compose up -d
```

### Behoben
- **Keine Frage mehr nach einem Client-Zertifikat im Browser.** Port 8443 bittet für die Sammler
  (mTLS) um ein Client-Zertifikat – Browser fragten deshalb bei jedem Aufruf, mit welchem
  Zertifikat sie sich anmelden sollen, und nach einer versehentlichen Auswahl half nur ein
  Browser-Neustart. Die Weboberfläche gibt es jetzt zusätzlich auf **Port 8444** ohne diese
  Frage (gleiches Zertifikat, `web.browser_https_port`). Sammler bleiben unverändert auf 8443.

### Doku
- Handbuch: Windows zeigt Drucker als „Offline“, wenn am Drucker SNMP v1/v2 abgeschaltet ist
  (Haken *SNMP-Status aktiviert* am Windows-Anschluss).

## 0.7.0 – 2026-11-29

**Aktualisieren:** einmalig auch die neue `docker-compose.yml` übernehmen (mehr gleichzeitige
Datenbankverbindungen für die Server-Prozesse), danach wie gewohnt:

```bash
cd /home/paperhawk/app && git pull && cd .. && cp app/deploy/docker-compose.yml docker-compose.yml && docker compose build --pull && docker compose up -d
```

Migration 0026.

### Mehrere Server-Prozesse
- PaperHawk nutzt alle Prozessorkerne: `paperhawk serve` startet mehrere Server-Prozesse
  (`web.workers`, Standard: Kerne, höchstens 4). Im Lasttest (2.020 Drucker, 20 Dauer-Benutzer)
  wurden doppelt so viele Anfragen bearbeitet, die Druckerliste antwortete dreimal so schnell und
  Sammler-Lieferungen liefen nicht mehr in Zeitüberschreitungen.
- Genau ein Prozess betreibt die Hintergrunddienste (Abfragen, Benachrichtigungen,
  Sicherheitsprüfung, Netzsuche); fällt er aus, übernimmt ein anderer innerhalb von Sekunden.
- Die Prozesse verständigen sich über PostgreSQL: „Jetzt abfragen“ weckt den Sammler, egal bei
  welchem Prozess er wartet; Profile, Einstellungen und das HTTPS-Zertifikat gelten sofort überall.
- Anmeldesperre, Ratenbegrenzung, 2FA-Zwischenschritt und SNMP-Rohwerte-Aufträge liegen in der
  Datenbank und gelten damit für alle Prozesse. HTTPS (8443) bedienen alle Prozesse gemeinsam.

### Schneller
- Sicherheitsübersicht: 10 statt über 4.000 Datenbankabfragen bei 2.000 Druckern (2,2 s → 0,2 s)
- Seitenbericht: 9 statt über 2.000 Abfragen, Zuwächse mit nur einer Sortierung

## 0.6.2 – 2026-11-29

- Behoben: Änderungen wurden erst **nach** dem Senden der Antwort gespeichert (Verhalten der
  eingesetzten FastAPI-Version). Wer direkt weiterarbeitete – z. B. einen gerade angelegten Sammler
  sofort verwenden –, sah den neuen Eintrag unter Umständen noch nicht. Jetzt wird gespeichert,
  bevor die Antwort rausgeht. Gefunden im Lasttest mit PostgreSQL.

## 0.6.1 – 2026-11-29

- PaperHawk arbeitet ausschließlich mit **PostgreSQL** – auch Entwicklung, Tests, Lasttest und
  die automatische Prüfung (CI). Übergangscode und alte Migrationen entfernt; Ausgangsstand der
  Datenbank ist `0025` (bestehende Installationen stehen bereits darauf).
- Ohne eingestellte Datenbank (`PAPERHAWK_DATABASE_URL`) startet PaperHawk mit klarer Meldung
  nicht.

## 0.6.0 – 2026-11-29

**Aktualisieren (einmalig anders):**

```bash
cd /home/paperhawk/app && git pull && cd .. && bash app/deploy/setup.sh && docker compose up -d --build
```

### Datenbank: PostgreSQL
- Eigener Container `paperhawk-db` (PostgreSQL 17); Daten unter `/home/paperhawk/postgres`, kein
  Port nach außen, zufälliges Kennwort in `.env`
- Bestehende Daten wurden beim ersten Start automatisch übernommen
- Sicherung vor Datenbank-Updates mit `pg_dump` (`backups/paperhawk-vor-update-*.dump`)
- *Über PaperHawk* zeigt die Datenbank
- `setup.sh` ergänzt bestehende Einrichtungen (Ordner, Kennwort, neue `docker-compose.yml`, alte
  Fassung bleibt als `docker-compose.yml.vor-postgres`)

### Behoben
- `setup.sh`: Ordner und Dateien bekommen den Benutzer aus `.env` (PUID/PGID) – vorher den
  Besitzer von `/home/paperhawk`; wichen beide ab, konnte der Datenbank-Container seinen Ordner
  nicht öffnen („mkdir: cannot create directory … Permission denied“); laufen die Container als
  root (`PUID=0`), gehört der Datenbank-Ordner dem PostgreSQL-Benutzer (999)
- `setup.sh` als root: angelegte Ordner und `config.yaml` gehörten root – lief der Container als
  anderer Benutzer, konnte er `config.yaml` nicht lesen und nicht in `backups/` schreiben
- Meldungen von PaperHawk selbst (Abfragezyklen, Fehler) fehlten in `docker compose logs`; die
  Zustandsprüfung von Docker steht dafür nicht mehr alle 30 s im Protokoll

## 0.5.0 – 2026-11-29

**Aktualisieren:** zuerst den Server, dann die Sammler. Migration 0025 legt einen Index über den
Verlauf an (rund 7 s je 1.000 Drucker und Jahr Verlauf). Beim ersten Start nach dem Update dünnt
PaperHawk den Verlauf älter als 90 Tage im Hintergrund aus (siehe unten).

### Verlauf
- **Ausdünnen:** Verlaufseinträge älter als 90 Tage werden auf einen je Tag reduziert
  (*System → Einstellungen → Verlauf im Detail*, `0` = nie). Seitenzähler und Berichte bleiben
  genau. Je 1.000 Drucker bleiben so etwa 1 GB für die letzten 90 Tage plus rund 0,2 GB je
  weiterem Jahr (statt 4 GB je Jahr).

### Lasttest und Leistung
- **Lasttest** `tools/lasttest.py`: echter Server mit simulierten Druckern, Sammlern (Long Polling)
  und Benutzern, Verlauf über ein Jahr; Server, Sammler und Benutzer in getrennten Prozessen
- Behoben: Die Anmeldeprüfung hielt die Schreibsperre der Datenbank bis zum Ende jeder Anfrage –
  ein langer Bericht blockierte so alle anderen („database is locked“)
- Behoben: Ergebnisse der Sammler wurden im Hauptthread des Servers verarbeitet; wartete er auf
  die Datenbank, stand der ganze Server (Selbststau unter Last)
- Verbrauchsmaterial: Die Restlaufzeit berechnet der Poller mit jedem Verlaufseintrag (aus
  höchstens 240 Punkten) – die Seite und der Zähler in der Seitenleiste lesen keinen Verlauf mehr
  (vorher 4–5 s bei 2.000 Druckern)
- Berichte rechnen in der Datenbank (Fensterfunktionen) statt jeden Verlaufseintrag zu laden;
  neuer Index (Drucker, Zeitpunkt). Migration 0025.
- Sammler-Aufträge: Drucker und Zugangsdaten werden zwischengespeichert, solange sich nichts
  ändert; Drucker ohne Sicherheitsrichtlinie werden nicht bei jedem Abruf neu bewertet
- Druckerliste lädt Standort, Kunde und Sammler in einem Zug
- Ein fehlerhafter Drucker bricht den Abfragezyklus der anderen nicht mehr ab
- Größerer Verbindungspool für die Datenbank

## 0.4.0 – 2026-11-29

**Aktualisieren:** zuerst den Server, dann die Sammler (*System → Sammler → Aktualisierung der
Sammler*; beim ersten Mal ggf. noch von Hand, siehe `deploy/collector/README.md`, Abschnitt 9).
Datenbank-Migrationen 0020–0024.

### Anmeldung und Sicherheit
- **Zwei-Faktor-Anmeldung (TOTP)** mit QR-Code (lokal erzeugt), 10 Wiederherstellungscodes,
  Schutz gegen Wiederverwendung; Pflicht steuert nur der Oberadmin je Rolle und je Kunde
  (Voreinstellung: niemand); Zurücksetzen durch Oberadmin bzw. `paperhawk users reset-2fa`.
  Migration 0024.
- **Freigegebene Netze je Kunde:** Administratoren eines Kunden legen Drucker und Netzsuchen
  „über den Server“ nur noch in vom Oberadmin freigegebenen Netzen an (sonst hätten sie mit
  gemeinsamen Zugangsdaten fremde Netze abfragen können). Über Sammler unverändert. Migration 0023.
- **Content-Security-Policy** und Permissions-Policy für die Weboberfläche
- **Anmelde-Cookie über HTTPS automatisch `Secure`**
- **API-Beschreibung** (`/api/docs`, `/api/openapi.json`) nur noch für angemeldete Benutzer
- **Feste, geprüfte Versionen** der Python-Abhängigkeiten (`requirements.lock`),
  `tools/update-lock.sh` zum Aktualisieren mit Schwachstellenprüfung
- **Automatische Prüfung (GitHub Actions):** Tests, Code-Stil, bandit, pip-audit, npm audit –
  bei jeder Änderung und wöchentlich
- Updates mit `docker compose build --pull` (auch für den Update-Dienst der Sammler): das
  Betriebssystem im Container bekommt seine Sicherheitsupdates
- `SECURITY.md`: wie man Sicherheitslücken vertraulich meldet

### Sammler
- **Sammler per Knopf aktualisieren:** Anzeige „aktuell/veraltet“, *Jetzt aktualisieren*, *Alle
  veralteten aktualisieren*, optional nachts automatisch; einmalig einzurichtender Update-Dienst
  auf dem Gerät (nur Stände aus dem offiziellen Repository, kein Downgrade). Migration 0022.
- **Benachrichtigung „Sammler nicht erreichbar / wieder erreichbar“** (nach 10 Minuten ohne
  Meldung; nur für alle Kunden bzw. je Kunde wählbar). Migration 0020.

### Drucker und Überwachung
- **Warnschwelle in drei Stufen:** Vorgabe für alle (Oberadmin) › je Kunde (*Verwaltung →
  Kundeneinstellungen*, auch durch Administratoren des Kunden) › je Drucker. Migration 0021.
- **Drucker mit neuer Adresse (DHCP) wiederfinden:** Netzsuche erkennt sie an Seriennummer/MAC
  und übernimmt die neue Adresse; nach 3 Abfragen ohne Antwort sucht PaperHawk selbst.
- **Klarer Hinweis**, wenn ein Gerät im Netz antwortet, aber nicht per SNMP; Geräte, die noch nie
  per SNMP geantwortet haben, gelten nicht mehr als „Energiesparmodus“.
- **SNMP-Rohwerte:** Läuft das Auslesen ins Zeitlimit, zeigt PaperHawk die bis dahin gelesenen
  Werte statt nichts.

### Geräte
- **Kyocera/TA/UTAX:** Seitenzähler Farbe/Schwarzweiß aus der Kyocera-Zählertabelle (verifiziert:
  TA 5008ci), mit Plausibilitätsprüfung gegen den Gesamtzähler des Geräts.
- Ricoh IM C4500 (SNMPv3 mit Kontext) verifiziert: Firmware und Seitenzähler.

### Dokumentation
- Handbuch mit neuem Einstieg „So funktioniert PaperHawk“ und Begriffsverzeichnis; Sicherung,
  Fehlersuche, Sammler auf Debian, Server-Zugang über Port 8443 mit mTLS überarbeitet.

## 0.3.0 – 2026-11-25

**Aktualisieren:** zuerst den Server, dann die Sammler (siehe `docs/HANDBUCH.md`, Abschnitt 7).
Datenbank-Migrationen 0015–0019.

### Sicherheit
- **Eigene Zertifizierungsstelle (CA)** im Container, verwaltet im Webinterface; HTTPS direkt aus
  PaperHawk (Port 8443) mit automatischer Erneuerung des Serverzertifikats
- **CA-Wechsel ohne Vor-Ort-Termin** in drei Schritten (vorbereiten, umschalten, abschließen);
  Sammler übernehmen die neue CA selbst, Erinnerung im Dashboard 12 Monate vor Ablauf
- **Client-Zertifikate für Sammler (mTLS):** Schlüssel entsteht auf dem Gerät, automatische
  Erneuerung, optional „nur mit Client-Zertifikat“
- **Sperrliste (CRL)** unter `/api/pki/crl.pem`; Sperren eines Sammlers sperrt sein Zertifikat;
  ersetzte HTTPS-Zertifikate sperrbar
- **Ratenbegrenzung** für Fehlversuche, Sammler-Anfragen und Zertifikatsanforderungen

### Sammler
- **Long Polling:** Aufträge erreichen den Sammler in ein bis zwei Sekunden – ohne offenen Port
- **Sicherheitsprüfung vor Ort** über den Sammler (Ports, HTTP/HTTPS, TLS, SNMP „public“)
- **Globale Konfiguration:** Server-Adresse einstellbar; Sammler ziehen bei einer neuen Adresse
  selbst um, sobald sie geprüft funktioniert
- übersichtlicher Kopplungsdialog; Anleitung mit Deploy Key, Port 443 und Abschnitt
  „Sicherheit: was wo liegt“

### Drucker und Profile
- **Energiesparmodus:** schlafende Drucker werden geweckt bzw. als „Energiesparmodus“ statt als
  ausgefallen geführt – keine unnötigen Mails
- **Brother:** Tonerstand in % und Firmware
- **Kyocera / TA Triumph-Adler / UTAX:** neues Profil (Firmware, Grundmodell, Bedienfeld-Anzeige)
  und Erkennung über den Herstellerzweig (`oid_present`) für Geräte mit sysObjectID `0.0`
- **Ricoh:** Firmware und Seitenzähler Farbe/Schwarzweiß
- **SNMP-Rohwerte** als Reiter auf der Drucker-Detailseite (auch über Sammler), mit Download als
  Aufzeichnung – für die Arbeit an Profilen
- Auffangbehälter: „Platz frei“ / „fast voll“ / „voll“ statt Füllstand, volle Behälter werden erkannt
- verständliche Meldungen bei SNMPv3-Fehlern (z. B. unbekannter Kontext)
- genaue Uhrzeit der letzten Abfrage, auch ohne Antwort

## 0.2.0 – 2026-11-23

- Umbenennung in **PaperHawk** (vorher PrintHive) mit Übergangshilfen für bestehende
  Installationen (`docs/UMZUG.md`)

## 0.1.0

- Erste produktive Version: SNMP-Überwachung mit Herstellerprofilen, Verbrauchsmaterial und
  Bestellungen, Berichte, Firmware-Katalog, Sicherheitsrichtlinien, Mandanten (Kunden),
  E-Mail-Benachrichtigungen, Netzsuche und Sammler
