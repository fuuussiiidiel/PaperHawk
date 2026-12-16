# PaperHawk – Entwicklungsleitfaden

> Modulares, herstellerübergreifendes Drucker-Monitoring per SNMP mit zentraler Weboberfläche.
> Dieses Dokument ist das Leitdokument für die Entwicklung. Vor jeder Arbeit lesen und aktuell halten.

---

## 1. Ziel des Projekts

PaperHawk überwacht **alle Netzwerkdrucker einer Umgebung zentral**, unabhängig vom Hersteller.
Auf einer modernen Weboberfläche sieht man auf einen Blick:

- Tonerstände/Tintenstände, Trommeln, Resttonerbehälter (in %)
- Modell, Seriennummer, Hostname, IP-Adresse, MAC
- **Firmware-Version und ob ein Update nötig ist** (hohe Priorität)
- Seitenzähler (gesamt, s/w, Farbe)
- Status und Fehler (Papierstau, Papier leer, Klappe offen, offline …)
- Direktlink zur Weboberfläche des jeweiligen Druckers

Langfristig: Benachrichtigungen, Verlauf und Statistiken, automatische Erkennung neuer Drucker, Firmware-Abgleich, ggf. Konfiguration.

**Oberstes Designprinzip: Modularität und Wartbarkeit.**
Neue Hersteller, Modelle und OIDs werden **per YAML-Profil** hinzugefügt – auch **direkt über das Adminmenü der Weboberfläche** (Upload, Prüfung, Aktivierung). Nur für Sonderfälle gibt es Python-Plugins.

---

## 2. Ausgangslage

- Einsatzumgebung: Verwaltungsnetze (z. B. Kommunalverwaltung), mehrere Standorte möglich
- Aktuelle Hersteller: **Brother, HP, Ricoh, Epson**, weitere folgen
- SNMP: **v2c aktiv**, Community derzeit `public` (nur lesend)
- Betrieb: bevorzugt Docker, aber nicht zwingend (läuft auch ohne Container)
- **Testserver:** Debian 13 mit Docker, direkter Internetzugang. **Alles liegt unter `/home/paperhawk`** (keine Docker-Volumes, nur Bind-Mounts), damit Dateien auch per WinSCP bearbeitet und durchsucht werden können.
- Entwicklung über GitHub auf mehreren Geräten, eine verantwortliche Person (IT-Leiter + ISB)

---

## 3. Technologie-Stack

| Bereich | Wahl | Begründung |
|---|---|---|
| Sprache (Backend) | Python 3.12+ | gut lesbar, starke SNMP-Bibliotheken |
| SNMP | `pysnmp` 7.x (asyncio) | v1/v2c/v3, async, rein Python |
| API | FastAPI | schnell, async, automatische API-Doku |
| Datenbank | PostgreSQL 17 über SQLAlchemy (+ Alembic-Migrationen), eigener Container | verbreitet, robust, mehrere Prozesse/Server möglich |
| Konfiguration | YAML + Validierung mit `pydantic` | menschenlesbar, prüfbar |
| Frontend | **React + TypeScript + Vite, Tailwind CSS, shadcn/ui**, TanStack Query/Table | moderne Oberfläche mit fertigen Komponenten, Dark Mode |
| CLI | `typer` + `rich` | Testabfragen, Aufzeichnung, Admin-Aufgaben |
| Tests | `pytest` | inkl. Tests gegen aufgezeichnete SNMP-Antworten |
| Betrieb | Docker + docker compose (Bind-Mounts unter `/home/paperhawk`) | Frontend wird im Docker-Build gebaut, auf dem Server kein Node nötig |

---

## 4. Architektur

```
┌─────────────────────────────────────────────────────────┐
│         Web-UI (React/shadcn)  ──►  REST-API (FastAPI)   │
└───────────────┬─────────────────────────┬───────────────┘
                │                         │
        ┌───────▼───────┐         ┌───────▼────────┐
        │   Datenbank   │◄────────┤     Poller     │  (zyklisch, parallel)
        │ (PostgreSQL)  │         └───────┬────────┘
        └───▲───────▲───┘                 │
            │       │             ┌───────▼────────┐
  ┌─────────┴──┐ ┌──┴─────────┐   │ Profil-Engine  │◄── profiles/*.yaml
  │  Notifier  │ │  Firmware  │   │ (Erkennung +   │◄── profiles/custom/ (Admin-Upload)
  │ (Mail …)   │ │  (Soll-Ver-│   │  Auswertung)   │◄── plugins
  └────────────┘ │  sion, On- │   └───────┬────────┘
                 │  line-Quel-│           │
                 │  len)      │   ┌───────▼────────┐
                 └────────────┘   │  SNMP-Schicht  │ ── Drucker im Netz
                                  └────────────────┘
```

### Bausteine

1. **SNMP-Schicht** (`paperhawk/snmp/`) – kapselt alle SNMP-Zugriffe (get, bulkwalk), v2c und v3, Timeouts/Retries. **Nur lesend.** Über eine gemeinsame Schnittstelle (`SnmpSource`) austauschbar gegen aufgezeichnete Daten (`.snmprec`-Dateien) für Tests.
2. **Profil-Engine** (`paperhawk/profiles/`) – lädt YAML-Profile, validiert sie, löst `extends` auf, erkennt das passende Profil und wertet Werte aus.
3. **Plugins** (`paperhawk/plugins/`) – Python-Hooks für Sonderfälle (z. B. Verbrauchsmaterial-Auswertung der Printer-MIB). Aus Sicherheitsgründen nur mitgelieferte bzw. installierte Plugins, **kein Hochladen von Python-Code** über die Weboberfläche.
4. **Poller** (`paperhawk/poller/`) – fragt alle Drucker zyklisch und parallel ab (asyncio, begrenzte Gleichzeitigkeit), schreibt aktuellen Stand in `printers` und höchstens stündlich bzw. bei Zustandswechsel einen Verlaufseintrag in `printer_snapshots`. Die SNMP-Quelle ist austauschbar (`source_factory`) – Tests laufen mit Aufzeichnungen.
5. **Firmware** (`paperhawk/firmware/`) – vergleicht die installierte Firmware mit einer Referenz:
   - **Primär: Soll-Version je Modell, vom Admin in der Weboberfläche festgelegt** (optional mit hochgeladener Firmware-Datei/Release-Notes als Referenz).
   - Optional später: Online-Quellen je Hersteller als austauschbare Module (gleiche Schnittstelle: Modell → neueste Version + Link).
   - Versionsvergleich herstellerspezifisch (Formate sind unterschiedlich).
6. **Discovery** (`paperhawk/discovery/`) – Subnetz-Scan, automatische Profilzuordnung.
7. **Notifier** (`paperhawk/notify/`) – Mail, Teams, Webhook … mit Regeln.
8. **Web-UI + API** (`paperhawk/web/`, `frontend/`) – Dashboard, Detailseiten, Verlauf, Adminmenü (Drucker, Profile, Firmware-Referenzen, Einstellungen).

---

## 5. Hersteller-Profile (Kernstück)

### Prinzip

- **Basisprofil `generic-printer-mib`** liest alles, was die Standards hergeben (RFC 1213, Host-Resources-MIB, Printer-MIB RFC 3805, ENTITY-MIB RFC 4133).
- **Herstellerprofile erben** davon und ergänzen/überschreiben nur ihre Besonderheiten; optional **Modellprofile**, die vom Herstellerprofil erben.
- Mitgelieferte Profile liegen in `profiles/`, eigene/hochgeladene in `profiles/custom/` (überschreiben mitgelieferte mit gleicher `id`).

### Profilformat

```yaml
id: ricoh
name: Ricoh
extends: generic-printer-mib
priority: 50                  # höher = wird bei Mehrfachtreffern bevorzugt

detect:                       # Treffer, wenn EINE Bedingung zutrifft
  sysObjectID_prefix: ["1.3.6.1.4.1.367"]
  sysDescr_contains: ["RICOH"]
  oid_present: []             # optional: Gerät hat Werte unter dieser OID (für Geräte mit sysObjectID 0.0)

metrics:                      # Einzelwerte
  firmware:
    label: Firmware
    oid: "1.3.6.1.4.1.367.x.y"   # verifiziert: Modell, Firmware, Datum
    method: get               # get | walk
    type: string              # string | int | float | bool | hex | mac | bitmask | oid
    aggregate: first          # nur bei walk: first | first_nonempty | sum | list | dict
    map: {1: "an", 2: "aus"}  # optional: Wertezuordnung
    regex: "V(\\d+\\.\\d+)"   # optional: erste Gruppe wird übernommen
    scale: 0.1                # optional: Faktor für Zahlen
    bits: {0: "Papier fast leer"}  # nur bei bitmask

tables:                       # Tabellen: Spalten werden über den OID-Index zusammengeführt
  supplies:
    label: Verbrauchsmaterial
    columns:
      description: {oid: "1.3.6.1.2.1.43.11.1.1.6", type: string}
      level:       {oid: "1.3.6.1.2.1.43.11.1.1.9", type: int}

web_ui:
  url: "http://{ip}/"

plugins: [printer_mib]        # Nachbearbeitung durch Python-Plugins
```

Vererbung: `metrics`, `tables` (spaltenweise) und `web_ui` werden zusammengeführt, das Kind gewinnt. Ein Wert `null` entfernt einen geerbten Eintrag. `plugins` werden ergänzt. `detect` wird **nicht** vererbt.

### Standard-OIDs (Basisprofil)

| Wert | OID | Art |
|---|---|---|
| sysDescr | `1.3.6.1.2.1.1.1.0` | get |
| sysObjectID | `1.3.6.1.2.1.1.2.0` | get |
| sysUpTime | `1.3.6.1.2.1.1.3.0` | get |
| sysName | `1.3.6.1.2.1.1.5.0` | get |
| Modell (hrDeviceDescr) | `1.3.6.1.2.1.25.3.2.1.3` | walk |
| Seriennummer (prtGeneralSerialNumber) | `1.3.6.1.2.1.43.5.1.1.17` | walk |
| Seitenzähler (prtMarkerLifeCount) | `1.3.6.1.2.1.43.10.2.1.4` | walk |
| Verbrauchsmaterial Farb-Index / Typ / Beschreibung / Max / Füllstand | `1.3.6.1.2.1.43.11.1.1.{3,5,6,8,9}` | walk |
| Farbe (prtMarkerColorantValue) | `1.3.6.1.2.1.43.12.1.1.4` | walk |
| Gerätestatus (hrDeviceStatus) | `1.3.6.1.2.1.25.3.2.1.5` | walk |
| Druckerstatus (hrPrinterStatus) | `1.3.6.1.2.1.25.3.5.1.1` | walk |
| Fehlerzustand (hrPrinterDetectedErrorState) | `1.3.6.1.2.1.25.3.5.1.2` | walk (Bitmaske) |
| MAC (ifPhysAddress) | `1.3.6.1.2.1.2.2.1.6` | walk |
| Firmware (entPhysicalFirmwareRev / SoftwareRev) | `1.3.6.1.2.1.47.1.1.1.1.{9,10}` | walk – Unterstützung je Gerät unterschiedlich |

**Sonderwerte beim Füllstand:** `-1` = sonstiges, `-2` = unbekannt, `-3` = „noch etwas vorhanden“. Prozent = Füllstand / Max × 100, nur wenn beide > 0.

### Hersteller-Erkennung

| Hersteller | sysObjectID-Präfix |
|---|---|
| HP | `1.3.6.1.4.1.11` |
| Ricoh | `1.3.6.1.4.1.367` |
| Epson | `1.3.6.1.4.1.1248` |
| Brother | `1.3.6.1.4.1.2435` |

Fallback: Schlüsselwörter in `sysDescr`.

**Herstellerspezifische OIDs niemals raten**, sondern per `paperhawk walk` an einem echten Gerät verifizieren und im Profil mit Kommentar (Modell, Firmware, Datum) dokumentieren.

### Profil-Regeln

- Jedes Profil wird gegen das `pydantic`-Schema geprüft; fehlerhafte Profile werden mit klarer Meldung übersprungen, die Anwendung läuft weiter.
- Profile aus dem Adminmenü durchlaufen dieselbe Prüfung, bevor sie gespeichert werden.

---

## 6. Verzeichnisstruktur

### Repository

```
paperhawk/
├── README.md
├── pyproject.toml
├── Dockerfile
├── config.example.yaml
├── .dockerignore
├── deploy/                   # docker-compose.yml, setup.sh + Anleitung für den Server
├── docs/ENTWICKLUNG.md       # dieses Dokument
├── profiles/
│   ├── generic-printer-mib.yaml
│   └── vendors/{brother,hp,ricoh,epson}.yaml
├── paperhawk/                # Backend (Python)
│   ├── cli.py, config.py
│   ├── snmp/  profiles/  plugins/  poller/  firmware/
│   ├── discovery/  notify/  db/  web/
├── frontend/                 # React-App (Vite, TypeScript, Tailwind, shadcn/ui)
└── tests/
    └── fixtures/             # aufgezeichnete SNMP-Antworten (.snmprec, anonymisiert)
```

### Server (`/home/paperhawk`)

```
/home/paperhawk/
├── app/                # Git-Klon des Repositories (daraus baut docker compose)
├── docker-compose.yml  # Kopie aus app/deploy/
├── config.yaml         # Communities etc. – nie ins Repository
├── postgres/           # Datenbank (Container paperhawk-db)
├── data/               # secret.key, Firmware-Referenzdateien
├── profiles/custom/    # eigene/hochgeladene Profile
├── recordings/         # SNMP-Aufzeichnungen (paperhawk walk)
├── logs/
└── backups/
```

Der Container läuft mit der Benutzer-ID des Besitzers von `/home/paperhawk` (`PUID`/`PGID` in `.env`), damit alle Dateien per WinSCP bearbeitbar bleiben. `/home/paperhawk` wird komplett als `/paperhawk` in den Container eingebunden; relative Pfade in `config.yaml` beziehen sich auf diesen Ordner. Einrichtung: `bash app/deploy/setup.sh`, Details in `deploy/README.md`.

### Dokumentation

- `docs/HANDBUCH.md` – Administratorhandbuch für den Betrieb (Benutzer, Kennwort vergessen, Sicherung, Fehlersuche). **Bei jeder neuen Funktion mit Bedienung oder Betrieb mitpflegen.**
- `deploy/README.md` – Erstinstallation auf dem Server.

### Weboberfläche

- Backend: `paperhawk/web/` (FastAPI). API unter `/api`, Dokumentation unter `/api/docs`. Alle ändernden Aufrufe brauchen den Header `X-PaperHawk-Request: 1`.
- Datenbank: `paperhawk/db/` (SQLAlchemy, PostgreSQL). Neue Datenbanken entstehen direkt aus dem Modell (`migrate.py: create_schema`) und tragen den Ausgangsstand `0025`. Schemaänderungen immer als Alembic-Migration: Modell ändern, dann `PAPERHAWK_DATABASE_URL=… python -m paperhawk.db.revision "Beschreibung"`, erzeugte Datei prüfen und einchecken. Migrationen laufen beim Start automatisch, vorher sichert PaperHawk die Datenbank mit `pg_dump` (`backups/paperhawk-vor-update-*.dump`). Neue Pflichtspalten brauchen `server_default`. `tests/test_migrations.py` prüft, dass Modell und angelegte Datenbank übereinstimmen.
- Frontend: `frontend/`. UI-Bausteine aus shadcn/ui liegen als Quellcode in `frontend/src/components/ui/` (Stand: Release `shadcn@4.23.0`). npm-Abhängigkeiten werden exakt gepinnt (`.npmrc: save-exact`), nur Versionen, die mindestens zwei Wochen alt sind.

### Tests

- Tests brauchen PostgreSQL: `PAPERHAWK_TEST_DATABASE_URL` (Verbindung mit Rechten zum Anlegen von Datenbanken); jeder Test bekommt eine eigene, frische Datenbank (`tests/conftest.py: new_database`). Die CI startet dafür einen PostgreSQL-Dienst.
- `tests/fixtures/*.snmprec` – Aufzeichnungen im snmprec-Format (kompatibel zum Simulator `snmpsim`). Synthetische Dateien sind als solche gekennzeichnet.
- `tests/test_snmp_integration.py` startet `snmpsim` mit diesen Dateien und testet den echten UDP-Weg (wird übersprungen, wenn `snmpsim` fehlt).

---

## 7. Fahrplan

Jedes Paket ist für sich lauffähig und wird einzeln abgeschlossen.

- [x] **Paket 1 – Grundgerüst & Profilsystem**
  Projektstruktur, Profil-Schema + Lader + Vererbung + Erkennung, SNMP-Schicht (v2c, v3 vorbereitet), CLI `paperhawk probe` / `walk` / `profiles`, minimaler Docker-Aufbau für den Testserver.
- [ ] **Paket 2 – Herstellerprofile verifizieren** (läuft parallel)
  Echte Geräte (Brother, HP, Ricoh, Epson) aufzeichnen, OIDs prüfen (insb. **Firmware**), Profile ergänzen, Aufzeichnungen als Test-Fixtures.
  - [x] HP Color LaserJet MFP M476dw: Erkennung, Toner, Zähler, **Firmware** (`…1.1.20.7.1.0`, Datumscode) verifiziert, Fixture `tests/fixtures/hp-color-laserjet-mfp-m476dw.snmprec`
  - [x] Brother HL-L5100DN, Ricoh SP C361SFNw, UTAX P-4531i MFP (Kyocera) – siehe jeweilige Einträge unten
  - [x] Ricoh IM C4500 (SNMPv3 mit Kontext GWNCS): Firmware 9.03.1 und Zähler mit dem bestehenden Ricoh-Profil verifiziert, Fixture `tests/fixtures/ricoh-im-c4500.snmprec`
  - [ ] Epson; Brother-Farbgerät
- [x] **Paket 3 – Weboberfläche** (vorgezogen, Port 8089)
  - [x] Schritt 1: Grundgerüst, Ersteinrichtung, Anmeldung, Benutzerverwaltung (Admin/Betrachter), Konto, Hell/Dunkel
  - [x] Schritt 2: Datenbank für Drucker + Verlauf, Poller, Dashboard mit Kacheln und Filtern, Druckerliste, Detailseite, Drucker hinzufügen/bearbeiten/pausieren/entfernen
  - [x] Verlaufsdiagramm der Füllstände mit wählbarem Zeitraum (eigenes SVG, Farben mit Paletten-Validator geprüft)
  - [x] Schritt 3: Standorte (Ort + Gebäude Pflicht; Etage, Raum, Nutzer am Drucker) und Zugangsdaten für SNMP (v1/v2c/v3) und Drucker-Weboberflächen, verschlüsselt (`paperhawk/credentials.py`, `paperhawk/secrets.py`); Rangfolge Drucker > Standort+Modell > Standort+Hersteller > Standort > Modell > Hersteller > global
  - [x] Profilverwaltung im Web: Liste, Editor mit laufender Prüfung, Vorschau der Treffer, Testabfrage mit Entwurf, Anpassen/Verwerfen mitgelieferter Profile, Neu laden (`paperhawk/web/routes/profiles.py`)
  - [x] Schritt 4: Einstellungen im Web (Abfrageintervall, Gleichzeitigkeit, Verlauf, SNMP-Timeout/Wiederholungen/Port, Warnschwelle) – `paperhawk/runtime.py`, Tabelle `app_settings`, ohne Neustart wirksam
- [x] **Paket 4 – Firmware-Verwaltung**
  - [x] Firmware-Katalog: neueste Version + optionale Datei je Modell (Verwaltung → Firmware); Status überall, Dashboard-Filter „Firmware-Update verfügbar“; Vergleich „natürlich“ oder „exakt“ (`paperhawk/firmware/compare.py`)
  - **Entschieden: keine Firmware-Updates aus PaperHawk.** Die Hersteller haben das auf eigene Werkzeuge ausgelagert (z. B. Ricoh Firmware Update Tool, Brother-Update-Tool, HP per Hersteller-Programm); PaperHawk zeigt nur an, welche Geräte ein Update brauchen – eingespielt wird mit dem Werkzeug des Herstellers
- [x] **Paket 5 – Verlauf & Statistiken**
  - [x] Verbrauchsmaterial-Übersicht: unter Warnschwelle, Bestellnummer (automatisch/je Modell), Restlaufzeit, Bestellt-Markierung, Bestellliste (`paperhawk/supplies.py`)
  - [x] Berichte: Seiten gesamt/S/W/Farbe je Drucker, Standort, Nutzer, Modell, Hersteller; CSV-Export (`paperhawk/reports.py`)
  - [x] SNMP-Port je Drucker
- [x] **Paket 5a – Sicherheitsrichtlinien**
  - [x] Richtlinien mit Regeln (Port zu/offen, HTTP→HTTPS, TLS 1.0/1.1 aus, Standard-Community gesperrt, SNMPv3, Firmware aktuell), Vorlage „Basisschutz“ (`paperhawk/security/`)
  - [x] Zuordnung Drucker > Standort > global, regelmäßige und manuelle Prüfung (nur lesend), Auswertung „welches Gerät verstößt gegen Regel X“ (Seite *Sicherheit*, Karte auf der Detailseite)
  - [ ] Später: Prüfungen über die Drucker-Weboberfläche bzw. herstellerspezifische SNMP-Werte (z. B. Admin-Kennwort gesetzt), Bericht/CSV
- [x] **Paket 5b – Mandanten (Kunden)**
  - [x] Kunde › Standort › Drucker; gleiche IP bei verschiedenen Kunden möglich (Migration 0010 übernimmt Bestand in „Standard-Kunde“)
  - [x] Rollen Oberadmin / Administrator / Betrachter, Zuordnung Benutzer ↔ Kunden (einzeln oder „alle Kunden“); Zugriffstrennung zentral in `paperhawk/web/access.py` (Kunden-Auswahl per Kopfzeile `X-PaperHawk-Customer` schränkt nur ein)
  - [x] Zugangsdaten und Sicherheitsrichtlinien je Kunde (Rangfolge mit Stufe Kunde), gemeinsame Daten nur Oberadmin; Zugangsdaten eines Kunden nie bei anderen Kunden durchprobiert
  - [x] Oberfläche: Kundenumschalter, Seite Kunden, Kundenspalten/-gruppen, Berichte je Kunde
  - [x] Bestellnummern je Kunde (eigene Bestände), gemeinsame Vorgabe als Rückfall (Migration 0011)
  - [x] Sammler je Kunde → Paket 8
- [x] **Paket 6 – E-Mail-Benachrichtigungen** (`paperhawk/notifications/`, Migration 0012)
  - Versand ausschließlich über einen **Smarthost** (SMTP mit STARTTLS/SSL, Anmeldung, Absender), den nur der **Oberadmin** einrichtet; Testmail
  - Empfänger auf drei Ebenen: **global** (Oberadmin), **je Kunde** (Administratoren des Kunden), **je Drucker** (z. B. der Mitarbeiter am Gerät)
  - Ereignisse je Empfänger wählbar: Verbrauchsmaterial niedrig/leer, Störung (z. B. Papierstau), nicht erreichbar/wieder erreichbar, Firmware-Update verfügbar, Sicherheitsverstoß
  - Nur bei **Zustandswechsel** (kein Dauerfeuer), mehrere Meldungen je Empfänger in **einer** Mail gebündelt, Wiederholung bei Versandfehlern, Protokoll
- [x] **Paket 7 – Discovery (Netzbereiche)** (`paperhawk/discovery/`, Migration 0013)
  - Netzbereiche je Kunde und Standort anlegen – durch den **Oberadmin oder den Administrator des Kunden**
  - Suche per SNMP (nur lesend, gedrosselt), Funde mit Hersteller/Modell/Seriennummer vorschlagen, mit einem Klick übernehmen; bekannte Geräte erkennen (Seriennummer/MAC), Ausschlussliste
  - Manuell und nach Zeitplan; später auch über den Sammler (Paket 8)
- [x] **Paket 8 – Sammler (Collector) für Kundennetze** (`paperhawk/collector/`, `deploy/collector/`, Migration 0014)
  - Kleines Gerät (z. B. Raspberry Pi) oder Container im Kundennetz; **kein Webinterface**, Verwaltung über SSH und PaperHawk, **nur durch den Oberadmin**
  - Ablauf: Oberadmin richtet den Pi vor und koppelt ihn per Einmal-Code an **Kunde + Standort**, versendet ihn; Kunde steckt ihn nur ans Netz
  - Sammler baut **nur ausgehend** HTTPS zum PaperHawk-Server auf (keine offenen Ports beim Kunden), holt Aufträge (Drucker, Netzbereiche für Discovery, Profile) und liefert Ergebnisse
  - Sicherheit: eigene Identität je Sammler (mTLS/Token, sperrbar), feste Bindung an einen Kunden (Server prüft jede Lieferung), nur lesend, SNMP-Zugänge nur des eigenen Kunden und nur zur Laufzeit, verschlüsselt auf dem Gerät, gehärtetes System, signierte Updates, Protokoll je Sammler, Meldung bei Ausfall
  - Gleiches Repository (gemeinsamer SNMP-/Profil-Code), eigenes schlankes Image unter `deploy/collector/`; Befehl `paperhawk collector …`
  - **Überlappende Kundennetze** (z. B. dreimal Fritzbox `192.168.178.0/24`): jeder Drucker und jeder Netzbereich hat einen **Abfrageweg** – „direkt vom Server“ oder „über Sammler X“. Drucker hinter einem Sammler fragt der Server nie selbst ab; Zuordnung einer Lieferung über die Identität des Sammlers, nie über die IP-Adresse
  - [x] Sicherheitsprüfung über den Sammler (Migration 0018): fällige bzw. angeforderte Prüfungen im Auftrag, Ausführung mit denselben Prüfarten (`run_rules`), Server übernimmt nur Status/Text je Regel-id der aktuellen Richtlinie
  - [x] Aktualisierung per Knopf (Migration 0022): Server nennt seinen Commit (`paperhawk/buildinfo.py`), Sammler legt `data/update-request` ab, Update-Dienst auf dem Gerät (`deploy/collector/updater/`, systemd-Path-Unit) prüft „liegt auf origin/main“ und „nicht älter als HEAD“, baut neu, meldet über `data/version.json`; optional nachts automatisch
  - [x] Benachrichtigung „Sammler nicht erreichbar / wieder erreichbar“ (10 Minuten, Migration 0020)
  - [x] Wiedererkennung per Seriennummer/MAC bei Adresswechsel (DHCP): Netzsuche übernimmt die neue Adresse, nach 3 Fehlversuchen Suche im passenden Bereich
- [x] **Umbenennung in PaperHawk** (Version 0.2.0): Paket, Befehl, Oberfläche, Logo, Docker, Pfade; Übergangshilfen für bestehende Installationen in `paperhawk/legacy.py`
- [x] **Paket 9 – Eigene Zertifizierungsstelle (CA)** (`paperhawk/pki/`, `paperhawk/web/tls.py`, Migration 0015)
  - [x] Root-CA je Installation (RSA 3072, 10 Jahre), Schlüssel verschlüsselt in der Datenbank
  - [x] HTTPS direkt aus dem Container (Port 8443), Serverzertifikat mit Hostnamen/IPs, automatische Erneuerung ohne Neustart
  - [x] Sammler: Kopplung mit Fingerabdruck der CA (Pinning), danach nur geprüfte Verbindungen
  - [x] Weitere Zertifikate ausstellen (Schlüssel nur einmal ausgegeben), herunterladen, sperren
  - [x] CA-Wechsel in drei Schritten (vorbereiten, umschalten, abschließen; Migration 0016): Sammler erhalten die CA-Liste automatisch und melden ihren Stand (`X-PaperHawk-CA-Hash`), Erinnerung im Dashboard ab 12 Monaten vor Ablauf
  - [x] Globale Sammler-Konfiguration: Server-Adresse (Migration 0017); Sammler prüfen eine neue Adresse selbst und wechseln erst dann, melden ihre aktuelle Adresse (`X-PaperHawk-Server-Url`)
  - [x] Drucker im Energiesparmodus: anklopfen (TCP), kurz warten, erneut abfragen; Zustand „Energiesparmodus“ ohne Ausfall-Meldung
  - [x] Client-Zertifikate für Sammler (mTLS, Migration 0019): Schlüssel/CSR auf dem Sammler, Prüfung von Schlüssel + Zertifikat-Fingerabdruck (mit Übergang beim Erneuern), optional „nur mit Zertifikat“; HTTPS-Listener fordert Client-Zertifikate optional an (`ClientCertH11Protocol` reicht sie als `scope["extensions"]["paperhawk_tls"]` weiter)
  - [x] Sperrliste `/api/pki/crl.pem` je vertrauter CA; Sperren eines Sammlers sperrt sein Zertifikat
  - [x] Ratenbegrenzung: Fehlversuche je IP (Schlüssel, Kopplung), Anfragen je Sammler, Zertifikatsanforderungen
  - [x] Long Polling (`/api/collector/config?wait=`): sofortige Aufträge ohne eingehenden Port
  - [ ] Später: eigene/externe Zertifikate importieren
- [x] **Zwei-Faktor-Anmeldung (TOTP, RFC 6238)** (`paperhawk/web/twofactor.py`, Migration 0024): pyotp + segno (QR lokal als SVG), Schlüssel verschlüsselt, Zeitschritt gegen Wiederverwendung, ±1 Schritt Toleranz, 10 Wiederherstellungscodes (Argon2), Zwischenschritt 5 min/5 Versuche; Pflicht je Rolle (AppSetting `two_factor`) und je Kunde (`customers.require_2fa`), Durchsetzung in `current_user`; später: Passkeys (WebAuthn)
- [ ] **Paket 10 – Ausbau** (Anmeldung über Active Directory/LDAP, NetBox-Anbindung, weitere Sicherheitsprüfungen)
- [x] **Brother:** Tonerstand in % aus der Wartungsinformation (brInfoMaintenance) und Haupt-Firmware (Plugin `paperhawk/plugins/brother.py`, verifiziert am HL-L5100DN, Fixture `tests/fixtures/brother-hl-l5100dn.snmprec`); Anonymisierung ersetzt jetzt auch interne Domänennamen (`.local`, `.lan`, `.intern` …)
- [x] **Kyocera / TA Triumph-Adler / UTAX:** mitgeliefertes Profil (Firmware, Grundmodell, Bedienfeld-Anzeige), verifiziert am UTAX P-4531i MFP; neue Erkennung `oid_present` für Geräte mit sysObjectID `0.0` (eine GETNEXT-Anfrage, nur wenn sonst kein Herstellerprofil passt)
- [x] **Kyocera / TA:** Seitenzähler Farbe/Schwarzweiß aus der Zählertabelle `…1347.42.3.1.2.1.1.<Funktion>.<Farbmodus>`, geprüft gegen den Gesamtzähler `…1347.43.10.1.1.12` (Plugin `paperhawk/plugins/kyocera.py`, verifiziert am TA 5008ci, Fixture `tests/fixtures/ta-5008ci.snmprec`)
- [x] **SNMP-Rohwerte** (Reiter auf der Drucker-Detailseite, nur Oberadmin): OID-Zweig einmalig auslesen, direkt oder über den Sammler (`walks` im Auftrag), filtern, als `.snmprec` laden (`paperhawk/web/snmp_browser.py`, Aufträge nur im Arbeitsspeicher)
- [x] **Ricoh:** Firmware (Systemversion `…367.3.2.1.1.1.2.0`) und Seitenzähler Farbe/Schwarzweiß aus der Zählertabelle, Zuordnung über den Zählernamen mit Plausibilitätsprüfung (Plugin `paperhawk/plugins/ricoh.py`, verifiziert am SP C361SFNw)
- [ ] **Kleinere Verbesserungen**
  - [x] Kopplungsdialog (System → Sammler): langer Befehl sprengt die Dialogbreite – Codefeld und Kopierknopf ragen rechts heraus; Befehl umbrechen (`min-w-0`, `break-all`) und Kopierknopf im Block halten
  - [x] Detailansicht: bei „keine Antwort“ unterscheiden, ob das Gerät im Netz erreichbar ist (Anklopfen) – Hinweis „SNMP am Gerät aktiviert / Zugangsdaten?“; nie per SNMP erreichte Geräte gelten nicht als „Energiesparmodus“


---

## 8. Sicherheit (Behördennetz)

- **SNMP grundsätzlich nur lesend.** Die SNMP-Schicht bietet keine SET-Funktion an.
- **Keine Zugangsdaten im Repository**: nur in `config.yaml` bzw. Umgebungsvariablen; `config.yaml` steht in `.gitignore`.
- Keine echten IP-Adressen/Seriennummern/MACs in Test-Fixtures (`paperhawk walk --anonymize`, danach trotzdem prüfen).
- Mittelfristig **SNMPv3 (authPriv)**; die Architektur sieht das vor.
- Weboberfläche nur mit Anmeldung: Kennwörter mit Argon2, Sitzungs-Cookie (HttpOnly, SameSite=Lax), CSRF-Schutz über eigenen Header + Origin-Prüfung, Sperre nach Fehlversuchen. Rollen: Administrator, Betrachter. Notfallzugang nur über die Kommandozeile auf dem Server.
- HTTPS über einen Reverse-Proxy vorsehen, dann `web.secure_cookies: true`.
- Kein Hochladen von ausführbarem Code über die Weboberfläche (nur YAML-Profile und Referenzdateien).
- Abhängigkeiten schlank halten und versionieren.

---

## 9. Arbeitsweise

- **Kleine Arbeitspakete, Schritt für Schritt.**
- Vor größeren Änderungen kurz den Plan nennen und Rückfragen stellen, wenn etwas unklar ist.
- **Befehle immer als Einzeiler**, damit sie direkt kopiert werden können.
- Bezeichner auf Englisch, Kommentare und Doku auf Deutsch.
- Jede neue Funktion mit Test; Profile mit Fixture-Test.
- Kleine Commits mit aussagekräftiger Nachricht, direkt auf `main` bzw. neutral benannten Feature-Branches. Commits laufen ausschließlich unter dem Konto des Betreibers, ohne Zusätze oder Trailer.
- Fahrplan-Checkboxen in diesem Dokument pflegen.
- Herstellerspezifische OIDs nur aus verifizierten Quellen – nie raten.

### Weg zu 1.0

- [x] Lasttest `tools/lasttest.py` (Server, Sammler, Benutzer in getrennten Prozessen; Vorlage mit einem Jahr Verlauf): Sperren-/Stau-Fehler behoben, Verbrauchsmaterial, Sammler-Aufträge und Jahresbericht beschleunigt, Verlauf wird nach 90 Tagen ausgedünnt
  - [x] Stresstest wiederholt, PostgreSQL gegen SQLite verglichen; mehrere Server-Prozesse eingeführt
- [x] **Mehrere Server-Prozesse** (`paperhawk serve` → uvicorn `--workers`, `web.workers`): `paperhawk/web/cluster.py` – Leitung per `pg_try_advisory_lock` (nur ein Prozess betreibt Poller, Notifier, Sicherheitsprüfung, Netzsuche; Übernahme bei Ausfall), Nachrichten per `LISTEN/NOTIFY` (Sammler wecken, Profile/Einstellungen/TLS neu laden, Abfrage/Prüfung/Versand anstoßen), `exclusive()` für Startaufgaben (Migration, CA, Server-Zertifikat). Geteilter Zustand in der Datenbank (Migration 0026, `paperhawk/web/shared.py`): Anmeldesperre, Ratenbegrenzung, 2FA-Zwischenschritt, SNMP-Rohwerte-Aufträge, Status der Hintergrunddienste (`cluster_status`). HTTPS 8443 in allen Prozessen per `SO_REUSEPORT`. **Regeln:** nichts Anfrage-übergreifendes im Arbeitsspeicher halten; Nachrichten erst nach dem Commit senden; Tests mit zwei Anwendungen auf einer Datenbank (`tests/test_cluster.py`)
- [x] **Entschieden (0.6): PostgreSQL als einzige Datenbank.** Container `paperhawk-db` (postgres:17, Daten unter `/home/paperhawk/postgres`, kein Port nach außen), Adresse über `PAPERHAWK_DATABASE_URL`. Neue Datenbanken entstehen aus dem Modell, Migrationen ab Ausgangsstand `0025`. Sicherung vor Migrationen per `pg_dump` (im Image). Entwicklung, Tests, Lasttest und CI laufen ebenfalls gegen PostgreSQL
- [x] HTTPS: eigener Browser-Port 8444 ohne Frage nach Client-Zertifikat (8443 bleibt Sammler-Port mit mTLS); Umleitung HTTP → HTTPS und HSTS als Schalter je Server (`TlsSettings.redirect_http`/`hsts`, Middleware `https_redirect` in `paperhawk/web/app.py`; Ausnahmen Sammler, Gesundheitsprüfung, CA-Zertifikat), Notfallbefehl `paperhawk http-allow`
- **Entschieden: weitere Geräte nach 1.0** schrittweise, sobald Mitschnitte vorliegen (Epson WF-C5890, Brother Farbe)
- [x] Doku-Durchgang: Handbuch mit „So funktioniert PaperHawk“ und Begriffen, Installation, Sammler (Debian, Port 8443/mTLS), Sicherung
- **Entschieden: keine automatische Sicherung.** Jeder Betreiber sichert seinen Server selbst (VM-Sicherung oder `tar`, Handbuch Abschnitt 8); PaperHawk legt nur vor Datenbank-Updates eine Kopie an
- **Entschieden: Sammler-Updates aus dem öffentlichen Repository** (HTTPS-Klon, kein Schlüssel); der Update-Dienst nimmt nur Stände von `main` und nie ältere. Signierte Versionen als mögliche spätere Härtung
- Nach 1.0: externer Pentest, Passkeys, LDAP/AD, NetBox

### Nice to have

- [ ] **Firmware-Vorschläge per KI (Ollama, z. B. `qwen3.5:27b`) – Entwurf, noch nicht entschieden**
  - Ziel: Hilfsfeature statt manueller Suche – **keine** Herstellerseiten pflegen; nur Vorschläge, eingetragen wird erst nach Klick im Firmware-Katalog
  - Ablauf: PaperHawk sucht je Modell im Bestand (wöchentlich oder per Knopf, z. B. „Brother HL-L5100DN firmware“) → ruft die besten Treffer ab, Herstellerseiten bevorzugt (brother.*, ricoh.*, hp.com, kyocera…) → Qwen liefert strukturiert Version, Datum, Quelle, kurze Hinweise (z. B. behobene Sicherheitslücken)
  - Prüfungen vor der Anzeige: Version muss **wörtlich** auf der Seite stehen (sonst verwerfen); Herstellerseite vs. Drittquelle kennzeichnen; Vorschlag unter der installierten Version markieren (Beispiel: Webseite 1.08, Gerät 1.14 beim Ricoh SP C361SFNw – unterschiedliche Zählweise)
  - Ollama kann selbst nicht suchen → Suchmaschine nötig, wählbar: **SearXNG** als eigener Container (Empfehlung: kostenlos, ohne Konto), Ollama-Websuche (Schlüssel von ollama.com) oder Brave Search API
  - Einstellungen: Ollama-URL, Modell, Suchmaschine, Testknopf; Server braucht Internetzugang (nur Modellnamen gehen hinaus)
  - Grenzen: per JavaScript aufgebaute Herstellerseiten (v. a. HP, Ricoh) liefern ggf. nichts; Auswertung dauert je Seite einige Sekunden (im Hintergrund unkritisch)
  - Aufwand etwa wie mTLS mit Sperrliste
- [ ] **Drucker-Weboberfläche über den Sammler (Fernzugriff) – Entwurf, zurückgestellt (zu aufwendig)**
  - Ziel: Einstellungen am Drucker hinter einem Sammler ändern, ohne hinzufahren (z. B. Außenstelle mit Sammler)
  - Ablauf: Knopf „Weboberfläche über Sammler öffnen“ → Sammler erfährt es per Long Polling → öffnet nur für diese Sitzung einen Tunnel (WebSocket, ausgehend, mTLS) → Browser bedient die Original-Oberfläche des Druckers über PaperHawk; Ende nach Leerlauf (z. B. 30 min) oder per Knopf
  - Problem: Drucker-Oberflächen nutzen feste Pfade, Weiterleitungen, Cookies, eigene Zertifikate → Unterpfad-Weiterleitung bricht oft; sauber nur mit eigener Adresse je Sitzung (Platzhalter-DNS `*.paperhawk.firma.de` + Zertifikat der eigenen CA) oder eigenem Port je Sitzung
  - Sicherheit: nur zur IP des Druckers und nur Ports 80/443 (kein Zugang ins übrige Kundennetz), nur auf Anforderung und befristet, geheime Sitzungsadresse an die Anmeldung gebunden, standardmäßig nur Oberadmin, je Sammler abschaltbar, Protokoll (wer/wann/welcher Drucker), optional Mail an den Kunden
  - Aufwand: einige Tage (Tunnel, Weiterleitung je Sitzung, Freigaben, Protokoll, Oberfläche, Tests mit Ricoh/HP/Brother/Kyocera); Sammler-Update nötig
  - Bis dahin: SSH-Tunnel über den Sammler (`ssh -L 8081:DRUCKER-IP:80 benutzer@SAMMLER`, dann `http://localhost:8081`), sofern der Sammler per SSH erreichbar ist
