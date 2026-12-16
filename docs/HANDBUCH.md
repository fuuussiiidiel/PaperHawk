# PaperHawk – Administratorhandbuch

Dieses Handbuch beschreibt Betrieb und Verwaltung von PaperHawk auf dem Server.
Die Erstinstallation steht in [deploy/README.md](../deploy/README.md).

Alle Befehle werden auf dem Docker-Server im Ordner `/home/paperhawk` ausgeführt.

**Inhalt:** [0. So funktioniert PaperHawk](#0-so-funktioniert-paperhawk) ·
[1. Aufruf](#1-aufruf) · [2. Drucker](#2-drucker) · [3. Benutzer und Rollen](#3-benutzer-und-rollen) ·
[4. Kennwort vergessen](#4-kennwort-vergessen) · [5. Eigenes Konto](#5-eigenes-konto) ·
[6. Konfiguration](#6-konfiguration) · [7. Aktualisieren](#7-aktualisieren) ·
[8. Sicherung](#8-sicherung-und-wiederherstellung) · [9. Fehlersuche](#9-fehlersuche) ·
[10. Begriffe](#10-begriffe)

---

## 0. So funktioniert PaperHawk

```
                ┌──────────────────── PaperHawk-Server (Docker) ────────────────────┐
  Browser ────► │  Weboberfläche  ◄──►  Datenbank  ◄──►  Abfrage (Poller)           │
  (8089/8444)   │                      (PostgreSQL)     │   Profile (YAML)          │
                │  eigene CA, E-Mail über Smarthost     │                           │
                └───────────────────────────────────────┼───────────────▲───────────┘
                                                        │ SNMP          │ HTTPS (nur ausgehend
                                                        ▼ (UDP 161)     │  vom Sammler, mTLS)
                                              Drucker im eigenen Netz   │
                                                                   Sammler im Kundennetz
                                                                        │ SNMP
                                                                        ▼
                                                                   Drucker beim Kunden
```

**Drucker fragen – SNMP.** Fast jeder Netzwerkdrucker beantwortet Anfragen über *SNMP*
(Simple Network Management Protocol, UDP-Port 161). Jeder Wert hat eine feste Adresse, die
*OID* – etwa „Seitenzähler“ oder „Füllstand Toner Schwarz“. PaperHawk fragt diese Werte ab und
**ändert nie etwas** am Drucker (nur lesende Anfragen, eine Schreibfunktion gibt es im Programm
gar nicht). Zugang:
- **SNMP v1/v2c** mit einer *Community* – im Grunde ein Kennwort, das unverschlüsselt übertragen wird.
- **SNMP v3** mit Benutzer, Kennwörtern, Verschlüsselung und ggf. *Kontext* – sicher, empfohlen.

**Erkennen und auswerten – Profile.** Die meisten Werte sind genormt (Printer-MIB) und bei allen
Herstellern gleich – damit funktionieren Füllstände, Zähler und Störungen ohne weiteres.
Herstellerprofile (YAML-Dateien) ergänzen Besonderheiten, z. B. Firmware oder die Aufteilung in
Schwarzweiß und Farbe. PaperHawk erkennt am Gerät selbst, welches Profil passt (Abschnitt 2.8).

**Regelmäßig abfragen.** Alle 5 Minuten (einstellbar) fragt PaperHawk jeden Drucker ab, bewertet
das Ergebnis (bereit, Warnung, Fehler …) und speichert einen Verlauf. Schläft ein Drucker im
Energiesparmodus, weckt PaperHawk ihn vorher durch kurzes Anklopfen (Abschnitt 2.12).
Ändert sich etwas Wichtiges, gehen E-Mails raus – nur bei Änderungen, nicht bei jeder Abfrage.

**Kundennetze – Sammler.** Erreicht der Server die Drucker eines Kunden nicht direkt, steht dort
ein *Sammler* (Raspberry Pi oder kleiner Linux-Rechner mit Docker). Er fragt die Drucker vor Ort
ab und baut selbst eine HTTPS-Verbindung zum Server auf. Beim Kunden muss deshalb **kein Port
geöffnet** werden. Damit neue Aufträge trotzdem sofort ankommen, hält der Sammler seine Anfrage
offen, bis der Server etwas für ihn hat (*Long Polling*). Er weist sich doppelt aus: mit einem
Zugangsschlüssel und einem eigenen Zertifikat (*mTLS*, Abschnitt 2.14).

**Eigene Zertifizierungsstelle (CA).** Für HTTPS braucht man Zertifikate. PaperHawk bringt dafür
eine eigene CA mit: Sie stellt das Serverzertifikat und die Zertifikate der Sammler aus, erneuert
sie automatisch und kann sie sperren. Es wird kein externer Dienst gebraucht (Abschnitt 2.15).

**Mandanten.** Ein Server kann viele Kunden getrennt verwalten. Jedes Konto sieht nur die Kunden,
denen es zugeordnet ist; Zugangsdaten eines Kunden werden nie bei einem anderen benutzt.

**Mehrere Prozesse.** Der Server läuft in mehreren Prozessen (je Prozessorkern, höchstens 4) und
nutzt so den ganzen Rechner. Nur einer davon fragt die Drucker ab und verschickt Mails; die Prozesse
verständigen sich über die Datenbank. Fällt einer aus, startet er neu bzw. ein anderer übernimmt.

**Daten.** Alles liegt als normale Dateien unter `/home/paperhawk` – die Datenbank
(**PostgreSQL** in einem eigenen Container, ohne Port nach außen) unter `postgres/`, Schlüssel und
Firmware-Dateien unter `data/`. Kennwörter von Benutzern sind nur als Prüfwert (Argon2)
gespeichert, Zugangsdaten für Drucker und der Schlüssel der CA verschlüsselt (Schlüssel:
`data/secret.key`).

---

## 1. Aufruf

Die Weboberfläche ist erreichbar unter **http://\<server\>:8089** – oder, sobald HTTPS
eingeschaltet ist (Abschnitt 2.15), verschlüsselt unter **https://\<server\>:8444**.
Port 8443 gehört den Sammlern – dort fragt der Browser nach einem Client-Zertifikat.

Beim allerersten Aufruf fragt PaperHawk nach dem ersten Konto – es wird **Oberadmin**.
Danach erscheint immer die Anmeldeseite.

**Kunden (Mandanten):** PaperHawk kann die Drucker mehrerer Kunden bzw. Tochterfirmen getrennt
verwalten (Abschnitt 2.0). Wer mehrere Kunden sieht, wählt oben in der Seitenleiste
**Kunde → Alle Kunden** oder einen einzelnen Kunden; die Auswahl gilt für alle Seiten
(Dashboard, Drucker, Verbrauchsmaterial, Berichte, Sicherheit, Verwaltung).

---

## 2. Drucker

### 2.0 Kunden (Mandanten)

**System → Kunden** (nur Oberadmins) legt Kunden an, z. B. Kunden eines IT-Dienstleisters oder
Tochterfirmen einer Holding. Aufbau: **Kunde › Standort (Ort + Gebäude) › Drucker**.

- Bei Installationen von vor Version 0.2 liegen alle bisherigen Standorte und Drucker im Kunden
  **„Standard-Kunde“** – bitte umbenennen (Menü „…“ → *Bearbeiten*).
- Gleiche Standortnamen und gleiche **IP-Adressen** sind bei verschiedenen Kunden erlaubt
  (getrennte Netze); innerhalb eines Kunden muss die Adresse eindeutig sein.
- Ein Kunde lässt sich erst löschen, wenn er keine Standorte mehr hat. Eigene Zugangsdaten
  und Richtlinien des Kunden werden dabei mitgelöscht.
- Am Kunden lässt sich eine **Sicherheitsrichtlinie** festlegen (Abschnitt 2.11).
- **Erreichbarkeit:** PaperHawk fragt die Drucker per SNMP direkt ab. Netze anderer Kunden
  müssen daher vom Server aus erreichbar sein (z. B. per VPN, UDP 161) – das richtet jeder
  Betreiber selbst ein.

- **Freigegebene Netze:** In *Kunde bearbeiten* legt der Oberadmin fest, in welchen Netzen
  Administratoren dieses Kunden Drucker und Netzsuchen **über den Server** anlegen dürfen (z. B.
  `10.20.0.0/16`). Leer = nur über Sammler. So kann kein Kunde mit den gemeinsamen
  Zugangsdaten fremde Netze (z. B. das des Betreibers) abfragen. Für Oberadmins gilt keine
  Einschränkung; bereits angelegte Drucker bleiben unverändert.

Gemeinsam für alle Kunden (pflegt nur der Oberadmin): Herstellerprofile, Firmware-Katalog,
Einstellungen sowie gemeinsame Zugangsdaten, Richtlinien und Bestellnummer-Vorgaben.
Bestellnummern, Zugangsdaten und Richtlinien kann jeder Kunde zusätzlich selbst festlegen.

### 2.0a Warnschwelle für Verbrauchsmaterial

Ab welchem Füllstand Toner, Tinte usw. als **„niedrig“** gelten (Warnung, Bestellliste,
Benachrichtigung), ist in drei Stufen einstellbar – die genaueste eingetragene gewinnt:

| Stufe | Wo | Wer |
|---|---|---|
| **am Drucker** | Drucker → *Bearbeiten* → *Warnschwelle Verbrauchsmaterial* | Administratoren des Kunden |
| **beim Kunden** | *Verwaltung → Kundeneinstellungen* | Administratoren des Kunden |
| **für alle** (Vorgabe, 15 %) | *System → Einstellungen → Warnschwellen* | Oberadmin |

Leer heißt jeweils: Vorgabe der nächsten Stufe gilt. Auf der Detailseite steht unter
*Überwachung*, welche Schwelle für den Drucker gilt und woher sie kommt. Eine Änderung bewertet
die Drucker sofort neu (Drucker hinter Sammlern ebenfalls – der Sammler bekommt die Schwelle je
Drucker mitgeteilt).

### 2.1 Dashboard

Das **Dashboard** zeigt alle Drucker als Kacheln – Drucker mit Problemen stehen oben.
Die vier Zahlen oben (gesamt, bereit, Warnung/Fehler, offline) sind gleichzeitig Filter:
ein Klick zeigt nur diese Drucker. Das Suchfeld findet Name, IP, Modell, Standort,
Seriennummer und Firmware.

| Anzeige | Bedeutung |
|---|---|
| 🟢 **Bereit** | Drucker läuft, keine Meldungen |
| 🟠 **Warnung** | z. B. Toner unter der Warnschwelle (Vorgabe 15 %, Abschnitt 2.0a), Papier fast leer, Resttonerbehälter fast voll, Wartung fällig |
| 🔴 **Fehler** | z. B. Papierstau, Klappe offen, Toner leer, Service nötig |
| 🔵 **Energiesparmodus** | Drucker ist im Netz, schläft aber und antwortet gerade nicht per SNMP – die zuletzt gelesenen Werte bleiben stehen, es gibt **keine** Ausfall-Meldung (Abschnitt 2.12) |
| 🔴 **Offline** | Drucker antwortet nicht (aus, Netzwerk, SNMP gesperrt) |
| 🔴 **Kein Zugriff** | Drucker antwortet, verweigert aber den SNMP-Zugriff (SNMPv3-Benutzer, Kennwort, Kontext oder Leserechte) – Hinweis mit Ursache auf der Detailseite |
| ⚪ **Unbekannt** | Drucker antwortet, liefert aber keine verwertbaren Angaben |
| ⚪ **Pausiert** | Überwachung für diesen Drucker ausgeschaltet |

Bei Füllständen bedeutet **„vorhanden“**, dass der Drucker nur meldet, dass noch etwas da
ist, aber keinen genauen Wert liefert (schraffierter Balken).

Die Anzeige aktualisiert sich alle 30 Sekunden von selbst.

### 2.2 Drucker hinzufügen

Nur Administratoren: **Drucker hinzufügen** (Dashboard oder Seite *Drucker*).

- **IP-Adresse oder Hostname** – Pflicht
- **Anzeigename** – optional; leer = Name aus dem Drucker (sysName)
- **Standort** (Ort, Gebäude) – Pflicht; fehlt er noch, direkt im Dialog mit **Neu** anlegen
- **Etage, Raum, Nutzer** – optional, z. B. „1. OG“, „104“, „Bürgerbüro“
- **Zugangsdaten nur für diesen Drucker** – optional, siehe Abschnitt 2.10

PaperHawk fragt den Drucker sofort ab und erkennt Hersteller und Modell. Antwortet er
nicht, wird er trotzdem gespeichert und als *offline* angezeigt. Dann prüfen:

1. Ist die Adresse richtig und der Drucker eingeschaltet?
2. Ist SNMP am Drucker aktiv und stimmen Version und Community bzw. SNMPv3-Zugang
   (Verwaltung → Zugangsdaten bzw. am Drucker)?
3. Lässt die Firewall UDP-Port 161 vom Docker-Server zum Drucker durch?

Test auf der Kommandozeile:

```bash
cd /home/paperhawk && docker compose run --rm paperhawk probe IP-ADRESSE
```

### 2.3 Abfrage

Alle aktiven Drucker werden im Hintergrund **alle 5 Minuten** abgefragt
(`poller.interval_seconds`). Sofort abfragen: **Jetzt abfragen** auf der Detailseite bzw.
**Alle abfragen** im Dashboard – das dürfen auch Betrachter, es wird nur gelesen.

Antwortet ein Drucker nicht mehr oder verweigert er den Zugriff, bleiben die zuletzt
bekannten Werte (Füllstände, Modell, Seriennummer, Zähler) sichtbar; der Zustand wechselt auf
*offline* bzw. *Kein Zugriff*.

Für den **Verlauf** speichert PaperHawk bei der automatischen Abfrage höchstens einmal pro
Stunde (`poller.history_minutes`) einen Stand – zusätzlich bei jedem Zustandswechsel und
**bei jeder manuellen Abfrage** („Jetzt abfragen“, „Alle abfragen“).

**Ausdünnen:** Einträge, die älter als **90 Tage** sind (*System → Einstellungen → Verlauf im
Detail*), reduziert PaperHawk auf **einen je Tag** (den letzten Stand des Tages). Seitenzähler
und Berichte bleiben dadurch genau; nur der Füllstandsverlauf alter Zeiträume wird gröber. Ohne
Ausdünnen wüchse die Datenbank um rund 4 GB je 1.000 Drucker und Jahr; mit Ausdünnen bleiben
etwa 1 GB für die letzten 90 Tage plus rund 0,2 GB je weiterem Jahr. `0` = nie ausdünnen. Das läuft im Hintergrund höchstens alle 6 Stunden.

### 2.4 Detailseite

Ein Klick auf eine Kachel öffnet die Detailseite. Reiter **Übersicht**:

- alle Verbrauchsmaterialien, Gerätedaten (Modell, Seriennummer, Firmware, MAC …) und **alle
  ausgelesenen Werte**
- **Überwachung:** Abfrageweg (Server oder Sammler), welche Warnschwelle gilt und woher, welcher
  SNMP-Zugang verwendet wird und woher er kommt
- **Hinweise der letzten Abfrage** mit genauer Uhrzeit – auch wenn sie ohne Erfolg war, z. B.
  „keine Antwort“ mit dem Hinweis, ob das Gerät im Netz überhaupt erreichbar ist
- Karten *Sicherheit*, *Benachrichtigungen* und der *Verlauf*

Reiter **SNMP-Rohwerte** (nur Oberadmin): alle Werte, die das Gerät liefert (Abschnitt 2.8).
**Weboberfläche** öffnet die Seite des Druckers selbst – standardmäßig per **HTTPS**
(`https://<drucker>/`; umstellbar unter *System → Einstellungen → Drucker-Weboberflächen*). Für
einzelne Drucker: *Bearbeiten → Zugang und Weboberfläche nur für diesen Drucker → Weboberfläche
öffnen über*: *HTTPS*, *HTTP* oder eine **eigene Adresse**, z. B. für einen anderen Port
`https://{host}:8443/` (`{host}` steht für die Adresse des Druckers). Viele Drucker haben ein
selbst ausgestelltes Zertifikat – die Warnung im Browser einmal bestätigen.

### 2.4a Seitenzähler

PaperHawk zeigt den **Gesamtzähler** jedes Druckers. Melden Farbdrucker ihre Zähler getrennt,
erscheinen zusätzlich **Schwarzweiß** und **Farbe** (Detailseite, Druckerliste, Tooltip auf
der Kachel, Verlauf). Schwarzweißdrucker zeigen nur den Gesamtzähler. Die Aufteilung liefert
das jeweilige Herstellerprofil (bisher verifiziert: HP Color LaserJet MFP M476dw, Ricoh SP C361SFNw
und IM C4500, TA Triumph-Adler 5008ci). PaperHawk prüft die Aufteilung gegen den Gesamtzähler
des Geräts und zeigt sie nur an, wenn beides zusammenpasst.

### 2.5 Verlauf der Füllstände

Auf der Detailseite zeigt **Verlauf der Füllstände** alle Patronen als Linien im gewählten
Zeitraum (24 Stunden, 7/30/90 Tage, 1 Jahr oder **Zeitraum** mit eigenem Von-/Bis-Datum).
Darüber steht, wie viele Seiten im Zeitraum gedruckt wurden – bei Farbdruckern aufgeteilt in
Schwarzweiß und Farbe.

- Maus über das Diagramm: genaue Werte zu diesem Zeitpunkt
- **Tabelle**: alle Werte als Liste (z. B. zum Abschreiben oder für Barrierefreiheit)
- Ein Sprung nach oben ist ein Patronenwechsel.
- Trommel, Resttonerbehälter u. Ä. erscheinen gestrichelt.

### 2.5a Verbrauchsmaterial (Nachbestellen)

**Verbrauchsmaterial** (Menü links, mit Zähler der noch offenen Positionen) listet alles, was
unter der Warnschwelle (siehe unten) liegt oder leer ist – aus allen Druckern,
das Dringendste oben.

- **Bestellnummer:** wird automatisch aus der Bezeichnung gelesen (z. B. HP `CF380A`).
  Fehlt sie oder bestellt ein Kunde anders, mit dem Stift einmal je *Modell und Patrone*
  eintragen (optional mit Notiz, z. B. Lieferant). Die Angabe gilt **je Kunde** – jeder Kunde
  hat eigene Bestände und Lieferanten. Der Oberadmin kann zusätzlich eine **Vorgabe für alle
  Kunden** setzen. Reihenfolge: eigene Angabe des Kunden › gemeinsame Vorgabe › automatisch
  erkannt. Klick auf die Nummer kopiert sie.
- **Reicht noch:** geschätzt aus dem Verbrauch seit dem letzten Patronenwechsel (letzte 60 Tage;
  neu berechnet mit jedem Verlaufseintrag, also etwa stündlich).
- **Bestellt:** markiert eine Position als bestellt (mit Datum und Benutzer). Die Markierung
  verschwindet automatisch, sobald der Füllstand nach dem Wechsel wieder steigt.
- **Bestellliste kopieren:** alle noch nicht bestellten Positionen, zusammengefasst nach
  Bestellnummer (z. B. „2 × CF380A“) mit Druckern und Standorten – zum Einfügen in eine Mail.

### 2.5b Berichte

**Berichte** zeigt, wie viel im gewählten Zeitraum gedruckt wurde (Dieser/Letzter Monat,
30 Tage, Quartal, Dieses/Letztes Jahr oder eigener Zeitraum), **gruppiert nach** Drucker,
Standort, Nutzer, Modell oder Hersteller:

- Seiten gesamt, Schwarzweiß, Farbe, Farbanteil und Seiten pro Tag
- Balkendiagramm (die 15 größten) und Tabelle (alle); Klick auf einen Drucker öffnet ihn
- **CSV (Excel)** lädt die Werte je Drucker herunter

Hinweise: **Gedruckt** sind die Seiten *im Zeitraum* (Differenz der Zählerstände), nicht
der Zählerstand des Geräts – der steht in der Spalte **Zählerstand**. Grundlage ist der
gespeicherte Verlauf – Daten gibt es ab dem Tag, an dem der Drucker hinzugefügt wurde.
Seiten aus der Zeit, bevor ein Drucker getrennt nach Farbe gezählt wurde, erscheinen als
„ohne Aufteilung“. Ein zwischendurch zurückgesetzter Zähler (z. B. nach Tausch der
Elektronik) wird korrekt herausgerechnet. Schwarzweißdrucker zählen komplett als S/W;
Farbdrucker ohne getrennte Zähler erscheinen als „Aufteilung unbekannt“ (schraffiert).

### 2.6 Bearbeiten, pausieren, entfernen

Auf der Detailseite (nur Administratoren):

- **Bearbeiten** – Adresse, Name, Standort, Notiz; **Überwachung aktiv** aus = pausieren
  (z. B. bei Reparatur oder vorübergehender Stilllegung)
- **Entfernen** – Drucker und sein Verlauf werden gelöscht

### 2.7 Firmware

**System → Firmware** listet alle Modelle aus dem Bestand mit den installierten
Firmware-Versionen. Für jedes Modell kann ein Oberadmin die **neueste Version
festlegen**, die ihm vorliegt (z. B. von der Herstellerseite):

- **Neueste Version** – genau so, wie der Drucker sie meldet (HP z. B. `20230115`)
- **Versionsvergleich** – „älter / neuer erkennen“ (Standard; vergleicht Zahlen als Zahlen)
  oder „nur gleich / ungleich“ für Versionsschemata ohne erkennbare Reihenfolge
- **Firmware-Datei** (optional, max. 2 GB) – z. B. der Hersteller-Updater (`.exe`), damit
  er zentral liegt; später wieder herunterladbar. Gespeichert unter `data/firmware/`.

Danach zeigt PaperHawk überall, ob ein Drucker aktuell ist oder ein **Update verfügbar**
ist: auf der Kachel und in der Liste (Pfeil-Symbol neben der Firmware), auf der
Detailseite und im Dashboard über den Filter **Firmware-Update verfügbar**.

Ist die installierte Version *neuer* als die hinterlegte, weist PaperHawk darauf hin –
dann sollte die Referenz aktualisiert werden.

> PaperHawk spielt Firmware **nicht** selbst ein. Die Hersteller haben das auf eigene
> Werkzeuge ausgelagert (z. B. Ricoh Firmware Update Tool, Brother-Update-Tool, bei HP das
> Hersteller-Programm `.exe`). PaperHawk zeigt, welche Geräte ein Update brauchen; die Datei
> zum Werkzeug lässt sich im Katalog zentral ablegen.

### 2.8 Profile (Hersteller und Modelle)

Ein **Profil** legt fest, wie PaperHawk einen Drucker erkennt und welche Werte es ausliest.
Mitgeliefert sind ein Basisprofil für alle Drucker (Standard-MIBs) und Profile für Brother,
HP, Ricoh, Epson und Kyocera (auch TA Triumph-Adler und UTAX). Alles wird in der Weboberfläche
gepflegt: **System → Profile** (nur Oberadmin).

- **Liste:** alle Profile mit Vererbung, Erkennung, Priorität, Anzahl der Drucker und
  Herkunft (*mitgeliefert*, *eigenes*, *angepasst*). Fehlerhafte Profile stehen oben mit Grund.
- **Neues Profil:** startet mit einer kommentierten Vorlage (YAML).
- **Mitgeliefertes Profil anpassen:** „Anpassen“ → ändern → „Speichern“. Es entsteht eine
  eigene Kopie, die das Original ersetzt. **Anpassung verwerfen** stellt das Original wieder her.
- Beim Tippen prüft PaperHawk laufend:
  - **Prüfung** – Fehler mit Zeilenangabe, z. B. falsche OID oder unbekanntes Basisprofil
  - **Passende Drucker** – welche Drucker dieses Profil nach dem Speichern bekommen und
    welche es verlieren würden
  - **Testabfrage** – fragt einen ausgewählten Drucker mit dem *ungespeicherten* Stand ab
    (nur lesend) und zeigt alle Werte
- Nach dem Speichern bieten die Meldungen an, die betroffenen Drucker sofort neu abzufragen.

**Erkennung:** ein Profil passt, wenn die sysObjectID mit einem Präfix beginnt, die
Systembeschreibung ein Wort enthält oder – für Geräte, die beides nicht sinnvoll melden (z. B.
UTAX mit sysObjectID `0.0` und „Linux …“) – das Gerät Werte unter einer OID liefert
(`oid_present`, z. B. dem Herstellerzweig). Letzteres prüft PaperHawk nur, wenn sonst kein
Herstellerprofil passt.

Eigene Profile liegen als Dateien in `/home/paperhawk/profiles/custom/`. Wer dort per WinSCP
etwas ändert, klickt danach auf **Neu laden**.

**SNMP-Rohwerte** (nur Oberadmin): Auf der Detailseite eines Druckers zeigt der Reiter
*SNMP-Rohwerte*, was das Gerät tatsächlich liefert. Zweig wählen (System, Printer-MIB,
Host-Resources, Herstellerzweig, alles) oder eintippen, *Auslesen*. Direkt erreichbare Drucker
liest der Server aus, Drucker hinter einem Sammler der Sammler (Ergebnis nach wenigen Sekunden).
Große Zweige („alles“) können bei SNMPv3 länger als 3 Minuten dauern – dann zeigt PaperHawk die bis
dahin gelesenen Werte mit einem Hinweis; für den Rest einen kleineren Zweig wählen, meist den
Herstellerzweig.
Die Tabelle lässt sich nach OID oder Wert filtern (z. B. „firm“, „toner“); ein Klick auf die OID
kopiert sie fürs Profil. *Aufzeichnung* lädt den Zweig als `.snmprec`-Datei – anonymisiert für
Weitergabe und Test-Fixtures, *roh* nur für den eigenen Gebrauch (Rohwerte können z. B.
Community-Namen enthalten).

Grundsätze: Herstellerspezifische OIDs nie raten, sondern mit
`docker compose run --rm paperhawk walk IP` aufzeichnen und im Profil mit Kommentar
(Modell, Firmware, Datum) belegen. Python-Code kann aus Sicherheitsgründen nicht über die
Weboberfläche hochgeladen werden.

### 2.9 Standorte

**Verwaltung → Standorte**: Ein Standort gehört zu einem **Kunden** und besteht aus **Ort** und
**Gebäude** (beides Pflicht), z. B. *Musterstadt, Rathaus*. Etage, Raum und Nutzer werden am Drucker eingetragen.
Ein Standort lässt sich erst löschen, wenn ihm kein Drucker mehr zugeordnet ist.

Bei Installationen von vor Version 0.2 zeigen alte Drucker ggf. „Standort fehlt“: Der frühere
Freitext steht im Feld **Raum**; bitte über **Bearbeiten** den Standort zuordnen.

### 2.10 Zugangsdaten (SNMP und Drucker-Weboberfläche)

**Verwaltung → Zugangsdaten** verwaltet zwei Arten:

- **SNMP** – Version **v1**, **v2c** (Community) oder **v3** (Benutzer, Authentifizierung,
  Verschlüsselung). Damit fragt PaperHawk die Drucker ab.
- **Drucker-Weboberfläche** – Benutzer und Kennwort (vorgesehen für künftige Prüfungen über die
  Weboberfläche des Druckers; PaperHawk spielt keine Firmware ein).

Jeder Eintrag gilt für einen **Geltungsbereich** aus Kunde, Standort, Hersteller und Modell
(leer = alle). Für einen Drucker gilt der **genaueste** passende Eintrag:

> am Drucker › Standort (+ Modell / + Hersteller) › Kunde (+ Modell / + Hersteller) › Modell › Hersteller › global

Einträge für **alle Kunden** (gemeinsam) pflegt nur der Oberadmin; Administratoren eines Kunden
sehen sie (ohne Kennwörter) und legen eigene Einträge für ihren Kunden an. Zugangsdaten eines
Kunden werden nie an Drucker eines anderen Kunden geschickt – auch nicht beim automatischen
Durchprobieren für neue Drucker.

Beispiele: global SNMPv2c `public`; für alle *RICOH IM 430* SNMPv3; für den Standort
*Pollhagen, Grundschule* eine andere Community; für *Brother* im *Rathaus* ein Web-Kennwort.
Die Spalte **Drucker** zeigt, für wie viele Drucker ein Eintrag gerade gilt; auf der
Detailseite eines Druckers steht, welcher Zugang woher kommt.

Am Drucker selbst (Bearbeiten → *Zugangsdaten nur für diesen Drucker*) eingetragene Werte
überschreiben alle Einträge. Dort lässt sich auch ein eigener **SNMP-Port** angeben (leer =
Standard aus System → Einstellungen, normalerweise 161).

**Beispiel HP (Jetdirect) mit SNMPv3** – Werte aus der Drucker-Weboberfläche übernehmen:

| HP Jetdirect | PaperHawk |
|---|---|
| Benutzername | Benutzer |
| Kontextname (z. B. `Jetdirect`) | Kontext |
| Authentifizierungsprotokoll SHA1 + Passphrase | Authentifizierung *SHA-1* + Auth-Kennwort |
| Datenschutzprotokoll AES-128 + Passphrase | Verschlüsselung *AES-128* + Priv-Kennwort |

Meldet PaperHawk danach **Kein Zugriff (authorizationError)**, stimmen Benutzer und
Kennwörter bereits – nur der **Kontext** passt nicht: Feld leeren bzw. genau wie am Drucker
eintragen. Schneller ausprobieren lässt sich das auf dem Server (Kennwörter werden verdeckt
abgefragt; einmal mit, einmal ohne `--context`):

```bash
cd /home/paperhawk && docker compose run --rm paperhawk probe 192.168.10.20 --v3-user snmp --auth-protocol SHA --priv-protocol AES --context Jetdirect
```

Wird am Drucker SNMPv1/v2 abgeschaltet, gilt für ihn der globale v2c-Eintrag nicht mehr –
dann muss ein v3-Eintrag (z. B. für das Modell) oder ein Zugang am Drucker hinterlegt sein.

**Windows zeigt den Drucker danach als „Offline“:** Der Windows-Druckeranschluss
(*Standard-TCP/IP-Port*) fragt den Druckerstatus selbst per SNMP v1 mit der Community `public`
ab. Bekommt er keine Antwort mehr, meldet Windows den Drucker als offline – gedruckt wird
trotzdem. Abhilfe: in den Druckereigenschaften unter *Anschlüsse → Konfigurieren* den Haken
**SNMP-Status aktiviert** entfernen. Für alle Anschlüsse eines Rechners bzw. Druckservers auf
einmal (PowerShell als Administrator):

```powershell
Get-CimInstance Win32_TCPIPPrinterPort | Where-Object SNMPEnabled | ForEach-Object { Set-CimInstance -InputObject $_ -Property @{SNMPEnabled = $false} }
Restart-Service Spooler
```

Bei per Gruppenrichtlinie verteilten Druckern den Haken in der Richtlinie bzw. auf dem
Druckserver entfernen, sonst kommt er wieder.

**Nach Änderungen am Drucker neu starten:** Manche Geräte (z. B. Epson, einige Kyocera/UTAX)
übernehmen geänderte SNMP-Einstellungen erst nach einem Neustart, obwohl ihre Weboberfläche die
neuen Werte schon anzeigt. Antwortet ein Drucker trotz richtiger Zugangsdaten nicht: Werte am
Gerät noch einmal speichern und den Drucker neu starten.

Hinweise:

- Kennwörter und Communities werden **verschlüsselt** gespeichert und nie wieder angezeigt.
  Beim Bearbeiten ein Kennwortfeld leer lassen = bisheriger Wert bleibt.
- Der Schlüssel liegt in `data/secret.key` – **immer zusammen mit der Datenbank (`postgres/`) sichern**,
  ohne ihn sind die gespeicherten Zugangsdaten nicht mehr lesbar.
- Antwortet ein **neu hinzugefügter** Drucker nicht, probiert PaperHawk automatisch die
  anderen hinterlegten SNMP-Zugänge durch und weist auf der Detailseite darauf hin.
- Beim ersten Start wurden die SNMP-Werte aus `config.yaml` als *global*-Eintrag übernommen;
  danach gilt nur noch, was hier gepflegt wird.

### 2.11 Sicherheitsrichtlinien

**Verwaltung → Sicherheitsrichtlinien** legt fest, wie die Drucker abgesichert sein sollen;
**Übersicht → Sicherheit** zeigt den Umsetzungsstand.

**Richtlinie anlegen:** Am einfachsten über **Vorlage „Basisschutz“** und dann anpassen. Eine
Richtlinie besteht aus Regeln; jede Regel hat eine Prüfart, ggf. einen Port und einen
Schweregrad (hoch/mittel/niedrig). Verfügbare Prüfarten:

| Prüfart | Bedeutung |
|---|---|
| Dienst abgeschaltet | TCP-Port darf nicht erreichbar sein (z. B. FTP 21, Telnet 23, SMB 445, RAW 9100) |
| Dienst verfügbar | TCP-Port muss erreichbar sein (z. B. HTTPS 443) |
| HTTP aus oder Umleitung auf HTTPS | Port 80 geschlossen oder Weiterleitung auf `https://` (wie im Browser: auch über Zwischenschritte oder per Seiteninhalt) |
| Veraltete Verschlüsselung aus | HTTPS nimmt keine Verbindungen mit TLS 1.0/1.1 an |
| SNMP-Community gesperrt | Der Drucker antwortet nicht auf eine Standard-Community (z. B. `public`) |
| SNMP-Community nur lesend | Die Community darf nur lesen, nicht schreiben – die Alternative, wenn `public` für den Windows-Druckerstatus an bleiben muss (Abschnitt 2.10). Geprüft wird, indem der Kontakt-Eintrag des Druckers (sysContact) mit **seinem eigenen Wert** überschrieben wird; am Gerät ändert sich dadurch nichts. Das ist die einzige Stelle, an der PaperHawk überhaupt etwas per SNMP sendet, das kein Lesen ist |
| SNMPv3 | Der Drucker wird mit SNMPv3 abgefragt (Zugangsdaten) |
| Firmware aktuell | installierte Firmware entspricht der Referenz unter *Firmware* |

Alle Prüfungen sind **nur lesend** – am Drucker wird nichts verändert. Ein Ergebnis
„nicht prüfbar“ (z. B. Firmware ohne Referenzversion) zählt nicht als Verstoß.

**Welche Richtlinie gilt?** Die Richtlinie **am Drucker** (Drucker bearbeiten →
*Sicherheitsrichtlinie*) sticht die **des Standorts** (Standort bearbeiten), diese die **des
Kunden** (System → Kunden), diese die **globale** Richtlinie (Menü „…“ → *Als globale
Richtlinie festlegen*, nur Oberadmin). „Übernehmen“ bedeutet: nichts Eigenes, die nächste
Stufe gilt.

**Gemeinsam oder je Kunde:** Richtlinien ohne Kunde („gemeinsam“) pflegt der Oberadmin; alle
Kunden können sie zuordnen. Administratoren eines Kunden können zusätzlich eigene Richtlinien
für ihren Kunden anlegen – diese sind nur bei diesem Kunden verwendbar.

**Auswertung:** Die Seite *Sicherheit* zeigt Erfüllungsgrad, konforme Geräte und Geräte mit
Verstößen, darunter **Verstöße nach Regel** – ein Klick filtert auf die betroffenen Geräte.
Die Detailseite eines Druckers hat eine Karte *Sicherheit* mit allen Einzelergebnissen und
**Jetzt prüfen**. Geprüft wird automatisch im eingestellten Abstand (Standard alle 24 Stunden,
siehe 6.1) oder sofort über **Alle prüfen**. Nach dem Ändern einer Richtlinie erscheinen die
neuen Ergebnisse nach der nächsten Prüfung.

### 2.12 E-Mail-Benachrichtigungen

**Verwaltung → Benachrichtigungen** legt fest, wer per E-Mail erfährt, was an den Druckern
passiert. Empfänger gibt es auf drei Ebenen:

| Ebene | Wer pflegt | Beispiel |
|---|---|---|
| **Alle Kunden** | Oberadmin | IT-Team des Betreibers |
| **Kunde** | Administratoren des Kunden | Einkauf, Hausmeister, Schulsekretariat |
| **Einzelner Drucker** | Administratoren des Kunden (auch direkt auf der Detailseite des Druckers) | die Mitarbeiterin am Gerät |

Je Empfänger wählbar: *Verbrauchsmaterial niedrig*, *Verbrauchsmaterial leer*, *Störung*
(z. B. Papierstau), *nicht erreichbar / wieder erreichbar*, *Firmware-Update verfügbar*,
*Sicherheitsverstoß* und – nur für alle Kunden bzw. je Kunde, nicht am Drucker – *Sammler nicht
erreichbar / wieder erreichbar*: Meldet sich ein Sammler **10 Minuten** nicht (Strom, Netzwerk
oder Internet beim Kunden weg), kommt einmalig eine Mail; sobald er sich wieder meldet,
„wieder erreichbar“.

So verhält sich PaperHawk:

- Gemeldet wird nur ein **Wechsel** – z. B. wenn ein Toner neu unter die Warnschwelle fällt,
  nicht bei jeder Abfrage erneut. Nach einem Patronenwechsel wird der nächste Engpass wieder
  gemeldet.
- „Nicht erreichbar“ erst nach **3 fehlgeschlagenen Abfragen** in Folge (kurze Aussetzer werden
  ignoriert); sobald der Drucker wieder antwortet, kommt „wieder erreichbar“.
- **Energiesparmodus:** Viele Drucker beantworten im Tiefschlaf kein SNMP. Antwortet ein Drucker
  nicht, klopft PaperHawk deshalb kurz an (Verbindungsaufbau zu Port 9100, 80, 443 bzw. 631 –
  es werden keine Daten gesendet), wartet 10 Sekunden und fragt erneut ab. Die meisten Geräte
  wachen davon auf und liefern normal Werte. Reagiert ein Gerät nur auf das Anklopfen, aber
  weiterhin nicht per SNMP, steht es als **„Energiesparmodus“** in der Liste (mit den Werten der
  letzten Abfrage) und es kommt **keine** Ausfall-Meldung. Erst wenn es gar nicht mehr antwortet
  (ausgeschaltet, Kabel ab), gilt es als nicht erreichbar. Abschaltbar unter *Einstellungen →
  Abfrage*; gilt auch für Sammler. Hat ein Gerät **noch nie** per SNMP geantwortet, schläft es
  nicht, sondern SNMP ist am Gerät aus oder die Zugangsdaten passen nicht (bei SNMPv3 oft der
  Kontext) – dann steht es als *offline* mit genau diesem Hinweis.
- Mehrere Meldungen an dieselbe Adresse kommen **gebündelt in einer Mail**, mit Bestellnummer
  und Link zum Drucker.
- Beim ersten Einschalten und für neu hinzugefügte Drucker wird der Ist-Zustand übernommen,
  ohne Mails zu verschicken – es gibt also keine Mailflut.
- Kann der Smarthost nicht zustellen, versucht PaperHawk es erneut (nach 2, 4, 8 … Minuten,
  bis zu 6 Versuche). Das **Protokoll** auf derselben Seite zeigt jede Meldung und ob sie
  versendet wurde; Fehler stehen im Klartext daneben.
- Administratoren eines Kunden sehen nur Empfänger und Meldungen ihres Kunden; Adressen des
  Betreibers erscheinen dort als „(Betreiber)“.

**Versand einrichten (Oberadmin):** *System → Einstellungen → E-Mail-Versand (Smarthost)*.
Versendet wird ausschließlich über diesen Smarthost: Server, Port und Verschlüsselung
(STARTTLS auf 587, SSL/TLS auf 465 oder – nur im eigenen Netz – unverschlüsselt auf 25),
optional Benutzer und Kennwort (verschlüsselt gespeichert), Absender und die Adresse der
Weboberfläche für Links. Mit **Testmail senden** lässt sich die Verbindung sofort prüfen; bei
Fehlern nennt PaperHawk die Ursache (z. B. „Anmeldung am Smarthost abgelehnt“). Der Smarthost
muss Mails von der Absenderadresse an die Empfänger weiterleiten dürfen (Relay).

### 2.13 Netzsuche (Discovery)

**Verwaltung → Netzsuche** findet Drucker in Netzbereichen und übernimmt sie mit einem Klick.
Netzbereiche legen der Oberadmin oder die Administratoren des jeweiligen Kunden an.

**Netzbereich anlegen:** Kunde, optional ein Standard-Standort für übernommene Drucker, und das
Netz – als CIDR (`192.168.10.0/24`), Bereich (`192.168.10.20-192.168.10.80` bzw. kurz
`192.168.10.20-80`) oder mehrere durch Komma, höchstens 4096 Adressen. Unter *Nicht abfragen*
lassen sich Router, Server oder empfindliche Geräte ausnehmen. *Automatisch suchen*: nur
manuell, alle 6 Stunden, täglich oder wöchentlich.

**So sucht PaperHawk:**

- Jede Adresse wird per **SNMP nur lesend** angefragt (UDP 161, kurzer Timeout, begrenzte
  Gleichzeitigkeit). Es werden keine Ports gescannt und nichts verändert.
- Probiert werden nur die gemeinsamen SNMP-Zugänge und die **des eigenen Kunden** – nie die
  eines anderen Kunden.
- Als Drucker zählt, was sich per Host-Resources-MIB als Drucker meldet oder Printer-MIB-Werte
  liefert. Switches, Server usw. werden ignoriert.
- Hersteller, Modell, Seriennummer, MAC und Firmware kommen aus derselben Profil-Erkennung wie
  bei der normalen Abfrage.

**Funde:** Der Reiter *Neu* zeigt Drucker, die noch nicht erfasst sind. Bereits erfasste Geräte
erkennt PaperHawk an Adresse, Seriennummer oder MAC (Reiter *Bereits erfasst*, mit Link zum
Drucker). Auswählen und **Übernehmen** legt die Drucker am gewählten Standort an und fragt sie
sofort ab; Name, Etage, Raum und Nutzer lassen sich danach ergänzen. **Ignorieren** blendet
Geräte dauerhaft aus – auch bei späteren Suchen (rückgängig über *Ignoriert → Wieder anzeigen*).

**Neue Adresse (DHCP):** Antwortet ein erfasster Drucker unter seiner Adresse nicht mehr und
taucht bei einer Suche mit **gleicher Seriennummer oder MAC** unter einer anderen Adresse auf,
übernimmt PaperHawk die neue Adresse, fragt den Drucker sofort ab und meldet „Drucker unter neuer
Adresse wiedergefunden“ (Ereignis *nicht erreichbar / wieder erreichbar*). Nach 3 Abfragen ohne
Antwort startet PaperHawk dafür von selbst eine Suche im passenden Netzbereich (höchstens
stündlich). Antwortet die alte Adresse noch (z. B. WLAN und LAN gleichzeitig), ändert PaperHawk
nichts. Besser bleibt trotzdem eine feste Adresse bzw. DHCP-Reservierung für Drucker.

### 2.14 Sammler (Kundennetze ohne direkte Verbindung)

Ein **Sammler** ist ein kleines Gerät (z. B. Raspberry Pi) im Netz eines Kunden. Er fragt die
Drucker dort ab und durchsucht Netzbereiche – nötig, wenn der Server das Kundennetz nicht
direkt erreicht, insbesondere wenn **mehrere Kunden dasselbe Netz** haben (z. B. dreimal das
Fritzbox-Netz `192.168.178.0/24`). Einrichtung des Geräts: [deploy/collector/README.md](../deploy/collector/README.md).

**Einrichten in Kürze:** Gerät vorbereiten (Docker, Repository, siehe Anleitung) → in PaperHawk
*Sammler anlegen* (Kunde, Standort, Name) → angezeigten Befehl auf dem Gerät ausführen →
`docker compose up -d` → Drucker bzw. Netzbereiche auf „Abfrage über: Sammler“ stellen. Was
dabei technisch passiert und welche Datei wo liegt: Anleitung, Abschnitt „Sicherheit: was wo
liegt“.

- **Verwaltung nur durch den Oberadmin:** *System → Sammler* ist nur für Oberadmins sichtbar.
  Administratoren eines Kunden sehen die Sammler ihres Kunden nur dort, wo sie den Abfrageweg
  wählen – weder andere Kunden noch deren Anzahl. Ein Sammler gehört fest zu einem Kunden (und
  optional einem Standort). Die **Globale Konfiguration** (Server-Adresse, mTLS) gilt für alle
  Kunden und erscheint deshalb nur unter Kundenauswahl „Alle Kunden“.
- **Globale Konfiguration – Server-Adresse:** oben auf der Seite *Sammler*. Hier steht, unter
  welcher Adresse die Sammler PaperHawk erreichen, z. B. `https://paperhawk.firma.de:8443` (der
  von außen auflösbare DNS-Name, ggf. der Reverse-Proxy). Leer = aus den HTTPS-Einstellungen
  (erster Hostname, Port 8443). Die Adresse landet im Kopplungsbefehl. **Ändert sie sich später**
  (Umzug, neuer DNS-Name), prüft jeder gekoppelte Sammler die neue Adresse selbst – nur HTTPS,
  gültiges Zertifikat der PaperHawk-CA, derselbe Sammler – und wechselt erst dann dauerhaft.
  Klappt das nicht, bleibt er bei der bisherigen Adresse, meldet den Fehler und versucht es
  stündlich erneut. In der Liste steht je Sammler, über welche Adresse er sich meldet. Die alte
  Adresse also erst abschalten, wenn alle Sammler umgezogen sind.
- **Kopplung:** *Sammler anlegen* zeigt einen **Einmal-Code** (60 Minuten gültig) und den
  fertigen Befehl für das Gerät. Danach hat der Sammler einen eigenen Schlüssel; PaperHawk
  speichert nur dessen Prüfsumme.
- **Nur ausgehend:** Der Sammler holt sich per HTTPS seinen Auftrag (Drucker, Netzbereiche,
  Profile, Regeln) und liefert die Ergebnisse. Beim Kunden muss kein Port geöffnet werden.
- **Abfrageweg:** Bei jedem Drucker (Drucker bearbeiten) und jedem Netzbereich (Netzsuche)
  wählbar: *PaperHawk-Server (direkt)* oder *Sammler „…“*. Drucker hinter einem Sammler fragt
  der Server **nie** selbst ab – gleiche Adressen bei verschiedenen Kunden werden so nicht
  verwechselt. Über die Netzsuche eines Sammlers übernommene Drucker laufen automatisch über ihn.
- **Prüfung jeder Lieferung:** Der Server nimmt nur Werte für Drucker und Netzbereiche an, die
  diesem Sammler zugeordnet sind und zu seinem Kunden gehören; Zuordnung über die Identität des
  Sammlers, nie über die IP-Adresse.
- **Status:** *online*, *offline seit …*, *wartet auf Kopplung*, *gesperrt* – mit Hostname,
  IP-Adresse, Version und letzter Fehlermeldung des Geräts.
- **Neuer Kopplungscode** (z. B. nach Neuinstallation) macht den bisherigen Schlüssel sofort
  ungültig. **Sperren** bei Verlust oder Diebstahl – das Gerät wird ab sofort abgewiesen.
  Löschen geht erst, wenn ihm keine Drucker mehr zugeordnet sind.
- **Sofortige Aufträge (Long Polling):** Der Sammler hält seine Anfrage beim Server bis zu
  25 Sekunden offen; „Jetzt abfragen“, „Jetzt suchen“, „Jetzt prüfen“ und SNMP-Rohwerte erreichen
  ihn dadurch **innerhalb von ein bis zwei Sekunden** – ohne offenen Port beim Kunden. Je Sammler
  wartet höchstens eine Anfrage.
- **Client-Zertifikat (mTLS):** Beim Koppeln erzeugt der Sammler einen eigenen Schlüssel (er
  verlässt das Gerät nie) und erhält dazu ein Zertifikat der PaperHawk-CA (397 Tage, erneuert
  sich 30 Tage vor Ablauf und nach einem CA-Wechsel selbst). Ältere, bereits gekoppelte Sammler
  holen es sich nach dem Update automatisch. Über das PaperHawk-HTTPS prüft der Server Schlüssel
  **und** Zertifikat; ein fremdes Zertifikat scheitert schon beim Verbindungsaufbau. Unter
  *Globale Konfiguration → Nur mit Client-Zertifikat* lassen sich Verbindungen ohne Zertifikat
  (z. B. über einen Reverse-Proxy) ganz abweisen.
- **Sperren:** *Sperren*, *Neuer Kopplungscode* oder *Löschen* sperren auch das Zertifikat des
  Sammlers; ebenso *Zertifikate → Sperren* beim Client-Zertifikat (der Sammler wird dann sofort
  abgewiesen und muss neu gekoppelt werden). Gesperrte Zertifikate stehen in der öffentlichen
  **Sperrliste** `/api/pki/crl.pem`.
- **Aktualisierung per Knopf:** *Sammler → Aktualisierung der Sammler* zeigt je Sammler
  „aktuell“ oder „veraltet“ (Ziel ist immer genau der Stand des Servers). *⋯ → Jetzt
  aktualisieren*, *Alle veralteten aktualisieren* oder nachts automatisch (2–4 Uhr). Dafür
  einmal je Gerät den **Update-Dienst** einrichten – die zwei Befehle zum Kopieren stehen auf
  der Seite. Er übernimmt nur Stände aus dem offiziellen Repository und nie ältere.
  Den Code holt jedes Gerät direkt aus dem öffentlichen GitHub-Repository; `main` kann nur der
  Betreiber des Repositorys ändern. Ein gestohlener Sammler wird über sein Zertifikat
  gesperrt (siehe oben) – Updates bekäme er zwar weiter, Daten aber keine mehr.
- **Ratenbegrenzung:** falsche Schlüssel oder Kopplungscodes sperren die Absender-Adresse nach
  wenigen Versuchen für einige Minuten; je Sammler sind höchstens 240 Anfragen pro Minute und
  10 Zertifikatsanforderungen pro Stunde erlaubt.
- **Sicherheitsprüfung vor Ort:** Für Drucker hinter einem Sammler prüft der Sammler die
  Richtlinie im Kundennetz (Ports, HTTP→HTTPS, TLS, „public“) – im selben Intervall wie der Server
  (*Einstellungen → Sicherheitsprüfung*) bzw. sofort nach *Jetzt prüfen*; das Ergebnis ist nach
  wenigen Sekunden da. Der Server schickt dazu nur die Regeln der gültigen
  Richtlinie und übernimmt vom Sammler nur den Status je Regel.
- Der Sammler braucht eine HTTPS-Verbindung zum Server – am einfachsten über das eingebaute
  HTTPS mit der eigenen CA (Abschnitt 2.15).

### 2.15 Zertifikate und HTTPS (eigene CA)

PaperHawk bringt eine **eigene Zertifizierungsstelle (CA)** mit. Sie wird beim ersten Start
automatisch erzeugt („PaperHawk Root CA …“, 10 Jahre gültig); ihr Schlüssel liegt
verschlüsselt in der Datenbank und wird mit ihr gesichert. Verwaltung: *System → Zertifikate*
(nur Oberadmin).

**HTTPS einschalten:** Hostnamen und IP-Adressen eintragen, unter denen PaperHawk erreicht wird
(auch die, die Sammler verwenden), *HTTPS aktiv* einschalten, *Speichern*. PaperHawk bietet die
Weboberfläche dann zusätzlich verschlüsselt an – sofort, ohne Neustart. Das
Serverzertifikat (397 Tage) wird automatisch 30 Tage vor Ablauf erneuert, ebenfalls ohne
Neustart; *Neu ausstellen* erneuert es sofort.

**Zwei HTTPS-Ports, ein Zertifikat:**

| Port | für | Besonderheit |
|------|-----|--------------|
| **8444** | Browser | normale verschlüsselte Verbindung |
| **8443** | Sammler | erbittet zusätzlich ein **Client-Zertifikat** (mTLS, Abschnitt 2.14) |

Warum getrennt? Ein Server, der um ein Client-Zertifikat bittet, löst im Browser die Frage
„Mit welchem Zertifikat anmelden?“ aus – Windows bietet dort alle Zertifikate des Rechners an.
Wer versehentlich eins auswählt, kommt bis zum Schließen des Browsers nicht mehr hinein. Am
Browser-Port fragt PaperHawk deshalb gar nicht erst. Port 8443 funktioniert im Browser weiterhin,
dann aber mit dieser Frage (*Abbrechen* wählen).

**Der CA vertrauen:** *CA-Zertifikat herunterladen* (`paperhawk-ca.crt`) und auf den Rechnern
unter „Vertrauenswürdige Stammzertifizierungsstellen“ importieren – im Unternehmen am besten per
Gruppenrichtlinie (*Computerkonfiguration → Richtlinien → Windows-Einstellungen →
Sicherheitseinstellungen → Richtlinien für öffentliche Schlüssel*). Danach zeigen Browser
`https://<server>:8444` ohne Warnung an.

**Nur noch HTTPS – in zwei Schritten**, beide unter *System → Zertifikate*, jeweils mit
*Speichern*:

1. **HTTP auf HTTPS umleiten:** Wer `http://<server>:8089` aufruft, landet automatisch auf
   `https://<server>:8444` (auf einem Namen aus der Hostnamen-Liste, für den das Zertifikat gilt).
   Erst einschalten, wenn die Rechner der CA vertrauen – sonst sehen alle eine Zertifikatswarnung.
   Weiter über HTTP erreichbar bleiben nur: Sammler (`/api/collector/…`), die Gesundheitsprüfung
   des Containers und das CA-Zertifikat (`/api/pki/ca.pem`, zum Herunterladen vor dem Vertrauen).
   Läuft HTTPS nicht (z. B. Port belegt), leitet PaperHawk nicht um. Hinter einem Reverse-Proxy,
   der `X-Forwarded-Proto: https` setzt, wird ebenfalls nicht umgeleitet.
2. **HSTS:** Der Browser merkt sich für ein Jahr, PaperHawk nur noch verschlüsselt aufzurufen –
   auch wenn jemand `http://` eintippt. Danach lassen sich Zertifikatswarnungen **nicht mehr
   wegklicken**, und Lesezeichen auf `http://<server>:8089` funktionieren nicht mehr (der Browser
   versucht dann HTTPS auf Port 8089). Deshalb erst einschalten, wenn die Umleitung eine Weile
   ohne Probleme läuft und alle Lesezeichen auf `https://<server>:8444` zeigen.

Ausschalten geht jederzeit (über HTTPS); HSTS wirkt in Browsern, die die Seite schon besucht
haben, aber bis zum Ablauf nach. **Notfall** (z. B. Zertifikatsproblem, niemand kommt mehr
hinein) – auf dem Server schaltet dieser Befehl Umleitung und HSTS aus, sofort wirksam:

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk http-allow
```

**Sammler** vertrauen beim Koppeln ausschließlich dieser CA: Der Kopplungsbefehl enthält ihren
**Fingerabdruck**; passt das vom Server gelieferte CA-Zertifikat nicht dazu, bricht der Sammler
ab. Bei eingeschaltetem HTTPS nennt der Befehl automatisch die HTTPS-Adresse.

**Weitere Zertifikate** (z. B. für einen Reverse-Proxy): *Zertifikat ausstellen* – Name,
Hostnamen/IP-Adressen, Gültigkeit (bis 825 Tage). Der **private Schlüssel wird nur in diesem
Moment angezeigt** und nicht gespeichert. Ausgestellte Zertifikate lassen sich mit Kette
herunterladen und sperren.

**CA erneuern – ohne Vor-Ort-Termin:** Die CA ist 10 Jahre gültig; ab 12 Monaten vor Ablauf
erinnert das Dashboard (nur Oberadmins). Der Wechsel läuft unter *Zertifikate → CA erneuern* in
drei Schritten, zwischen denen beliebig viel Zeit liegen darf:

1. **Neue CA vorbereiten** (Laufzeit 5 oder 10 Jahre). Die bisherige CA signiert weiter, am
   Betrieb ändert sich nichts. Alle Sammler bekommen bei ihrer nächsten Abfrage beide
   CA-Zertifikate über ihre bestehende, bereits geprüfte Verbindung und übernehmen sie
   automatisch. Die Liste zeigt je Sammler, ob er die neue CA schon hat (✓). Jetzt das **neue
   CA-Zertifikat** herunterladen und zusätzlich per Gruppenrichtlinie verteilen – das alte
   bleibt vorerst drin.
2. **Umschalten**, sobald alle Sammler ✓ zeigen und die Gruppenrichtlinie ausgerollt ist. Die
   neue CA signiert ab jetzt; PaperHawk stellt sofort ein neues HTTPS-Zertifikat aus. Sammler, die
   noch nicht bereit waren (z. B. lange ausgeschaltet), müssen danach neu gekoppelt werden –
   PaperHawk warnt vor dem Umschalten.
3. **Abschließen**: Die alte CA wird aus allen Vertrauenslisten entfernt (auch auf den Sammlern).
   Das alte Zertifikat kann danach aus der Gruppenrichtlinie entfernt werden.

Vor dem Umschalten lässt sich ein vorbereiteter Wechsel mit *Abbrechen* verwerfen. Sammler mit
eigener CA-Datei (`--ca-file`) werden nicht automatisch aktualisiert (Status „unbekannt“).

Hinweis: Die normale Weboberfläche auf Port 8089 (HTTP) bleibt erreichbar. Wer nur HTTPS
zulassen möchte, entfernt in `docker-compose.yml` die Zeile `"8089:8089"`. Anmeldungen über
HTTPS bekommen automatisch ein `Secure`-Cookie; steht ein Reverse-Proxy mit HTTPS davor, der
intern per HTTP weiterleitet, zusätzlich in `config.yaml` `web.secure_cookies: true` setzen.

---

## 3. Benutzer und Rollen

| Rolle | Darf |
|---|---|
| **Oberadmin** | alles, für alle Kunden: Kunden anlegen, Profile, Firmware-Katalog, Einstellungen, gemeinsame Zugangsdaten, Richtlinien und Bestellnummer-Vorgaben, alle Benutzer |
| **Administrator** | seine Kunden verwalten: Standorte, Drucker, Netzsuche, Zugangsdaten, Richtlinien, Benachrichtigungen, Bestellnummern und Kundeneinstellungen (Warnschwelle) des Kunden, Benutzer dieser Kunden |
| **Betrachter** | seine Kunden ansehen und Drucker neu abfragen |

Administratoren und Betrachter werden **Kunden zugeordnet** – einem, mehreren oder **allen
Kunden** (auch künftig angelegten). Sie sehen ausschließlich Daten dieser Kunden.

Benutzer verwalten: **Verwaltung → Benutzer** (für Oberadmins und Administratoren sichtbar).

- **Anlegen:** „Benutzer anlegen“, Kennwort mindestens 10 Zeichen, Rolle und Kunden wählen.
- **Bearbeiten:** Anzeigename, E-Mail, Rolle, Kunden, aktiv/deaktiviert.
- Administratoren eines Kunden sehen und verwalten nur Benutzer ihrer Kunden; Oberadmins und
  „alle Kunden“ vergeben kann nur, wer selbst entsprechende Rechte hat.
- **Deaktivieren** statt löschen, wenn der Zugang nur vorübergehend gesperrt werden soll.
  Deaktivierte Benutzer werden sofort abgemeldet.
- **Löschen** entfernt den Benutzer endgültig.

Schutzregeln:

- Niemand kann die eigene Rolle oder Kundenzuordnung ändern, sich deaktivieren oder löschen.
- Es bleibt immer mindestens ein aktiver Oberadmin.
- Beim Update auf die Mandanten-Version wurden bisherige Administratoren zu Oberadmins,
  bisherige Betrachter sehen weiterhin alle Kunden.

Nach **5 falschen Anmeldeversuchen** wird der Benutzername für **5 Minuten** gesperrt.
Danach geht es normal weiter – ein Eingreifen ist nicht nötig.

---

## 4. Kennwort vergessen

### 4.1 Ein Benutzer hat sein Kennwort vergessen

Ein Administrator setzt ein neues Kennwort in der Weboberfläche:

1. **Verwaltung → Benutzer**
2. beim Benutzer auf **⋯ → Kennwort setzen**
3. neues Kennwort zweimal eingeben, speichern

Alle bestehenden Anmeldungen des Benutzers werden dabei beendet. Der Benutzer sollte das
Kennwort danach unter **Mein Konto → Kennwort ändern** selbst neu vergeben.

### 4.2 Ein Administrator hat sein Kennwort vergessen

Gibt es einen **weiteren Administrator**, setzt dieser das Kennwort wie unter 4.1.

### 4.3 Kein Administrator kommt mehr hinein (Notfallzugang)

Wenn sich kein Administrator mehr anmelden kann, wird das Kennwort direkt auf dem
Server gesetzt. Das ist absichtlich nur mit Zugriff auf den Server möglich, nicht über
die Weboberfläche.

Vorhandene Benutzer anzeigen:

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk users list
```

Kennwort neu setzen (fragt das neue Kennwort zweimal ab; `--admin` macht den Benutzer
zusätzlich zum **aktiven Oberadmin**, falls er deaktiviert oder herabgestuft wurde):

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk users reset-password BENUTZERNAME --admin
```

Gibt es den Benutzernamen noch nicht, wird er als neuer Oberadmin angelegt.
Alle bisherigen Anmeldungen dieses Benutzers werden beendet.

Läuft der Container gerade nicht, funktioniert dasselbe mit `run` statt `exec`:

```bash
cd /home/paperhawk && docker compose run --rm paperhawk users reset-password BENUTZERNAME --admin
```

---

## 5. Eigenes Konto

Unter **Mein Konto** (Menü unten links) sieht jeder Benutzer seine Kontodaten und kann
sein Kennwort ändern. Nach einer Änderung werden alle anderen Sitzungen abgemeldet.
Dort lässt sich auch die **Darstellung** (hell, dunkel, wie das System) umstellen.

Eine Anmeldung bleibt standardmäßig **12 Stunden** gültig (`web.session_hours` in
`config.yaml`).

### 5.1 Zwei-Faktor-Anmeldung

Zusätzlich zum Kennwort ein 6-stelliger Code aus einer Authenticator-App (Microsoft oder
Google Authenticator, Aegis, 1Password, Bitwarden …). **Mein Konto → Zwei-Faktor-Anmeldung →
Einrichten**: QR-Code scannen (oder den Schlüssel von Hand eingeben), einen Code eingeben,
fertig. Danach zeigt PaperHawk **10 Wiederherstellungscodes** – einmalig, bitte ausdrucken
oder im Passwort-Tresor ablegen; jeder gilt genau einmal, falls das Handy fehlt.

Bei der Anmeldung fragt PaperHawk nach dem Kennwort zusätzlich den Code (oder einen
Wiederherstellungscode). Jeder Code wird nur einmal angenommen; Fehlversuche sperren wie beim
Kennwort. Der QR-Code entsteht in PaperHawk selbst – der Schlüssel verlässt den Server nicht und
liegt verschlüsselt in der Datenbank.

**Pflicht** legt nur der **Oberadmin** fest: je Rolle unter *Verwaltung → Benutzer →
Zwei-Faktor-Pflicht* (Oberadmins, Administratoren, Betrachter) und je Kunde unter *System →
Kunden → Bearbeiten* (gilt für alle Benutzer dieses Kunden). Wer betroffen ist und noch keine
2FA hat, landet nach der Anmeldung auf *Mein Konto* und kommt erst nach der Einrichtung weiter.
Voreinstellung: für niemanden Pflicht.

**Handy verloren, kein Wiederherstellungscode:** Ein Oberadmin wählt in *Verwaltung →
Benutzer* beim Benutzer *⋯ → 2FA zurücksetzen*. Notfall auf dem Server:

```bash
cd /home/paperhawk && docker compose exec paperhawk paperhawk users reset-2fa BENUTZERNAME
```

---

## 6. Konfiguration

### 6.1 Einstellungen in der Weboberfläche

**System → Einstellungen** (nur Oberadmin) – Änderungen gelten sofort, ohne Neustart:

| Bereich | Einstellung |
|---|---|
| Abfrage | Abfrageintervall, gleichzeitige Abfragen, wie oft der Verlauf gespeichert wird, wie lange er vollständig bleibt (danach ein Eintrag je Tag), Drucker im Energiesparmodus aufwecken |
| SNMP | Timeout, Wiederholungen, Port (Zugangsdaten: Verwaltung → Zugangsdaten) |
| Warnschwellen | Verbrauchsmaterial „niedrig“ ab … % – **Vorgabe für alle**; Kunden und einzelne Drucker können abweichen |
| Sicherheitsprüfung | Abstand der automatischen Prüfung in Stunden (0 = nur manuell), Timeout der Portprüfung |
| E-Mail-Versand | Smarthost, Absender, Adresse der Weboberfläche, Testmail (Abschnitt 2.12) |

Geänderte Werte sind markiert („geändert · Start: …“). **Startwerte** setzt alles auf die
Werte aus `config.yaml` zurück.

### 6.2 config.yaml

Die Datei `/home/paperhawk/config.yaml` (Vorlage: `app/config.example.yaml`) liefert die
**Startwerte**; was in der Weboberfläche geändert wurde, hat Vorrang. Sie enthält u. a.:

| Einstellung | Bedeutung |
|---|---|
| `snmp.community` | nur beim allerersten Start: wird als globaler SNMP-Zugang übernommen (danach Verwaltung → Zugangsdaten) |
| `snmp.timeout`, `snmp.retries` | Wartezeit und Wiederholungen je Abfrage |
| `web.port` | Port der Weboberfläche (im Container; nach außen über `docker-compose.yml`) |
| `web.session_hours` | Gültigkeit einer Anmeldung |
| `web.workers` | Anzahl Server-Prozesse; `0` = automatisch (Prozessorkerne, höchstens 4). Hintergrunddienste laufen immer nur in einem davon |
| `web.secure_cookies` | `true` nur hinter einem Reverse-Proxy mit HTTPS (beim eingebauten HTTPS automatisch) |
| `poller.interval_seconds` | Abfrageintervall (Standard 300 = 5 Minuten) |
| `poller.concurrency` | wie viele Drucker gleichzeitig abgefragt werden |
| `poller.history_minutes` | wie oft höchstens ein Verlaufseintrag gespeichert wird |
| `poller.wake_printers` | Drucker im Energiesparmodus vor der Abfrage aufwecken (Standard `true`) |
| `poller.history_detail_days` | so viele Tage bleibt der Verlauf vollständig, danach ein Eintrag je Tag (Standard 90, `0` = nie ausdünnen) |

Nach Änderungen neu starten:

```bash
cd /home/paperhawk && docker compose restart
```

---

## 7. Aktualisieren

```bash
cd /home/paperhawk/app && git pull && cd .. && docker compose build --pull && docker compose up -d
```

`--pull` holt dabei auch das aktuelle Basis-Image – so bekommt das Betriebssystem im Container
seine Sicherheitsupdates. Am besten monatlich aktualisieren, auch ohne neue PaperHawk-Version.
Den Datenbank-Container (PostgreSQL 17) aktualisiert `docker compose pull db && docker compose up -d`
innerhalb der Hauptversion 17 (Sicherheitsupdates).

Datenbank-Änderungen werden beim Start automatisch übernommen; vorher legt PaperHawk selbst eine
Sicherung der Datenbank an (Abschnitt 8). Welche Version läuft, steht unter *Über PaperHawk*.

**Sammler** danach unter *System → Sammler → Aktualisierung der Sammler* auf denselben Stand
bringen (Abschnitt 2.14) – mit eingerichtetem Update-Dienst per Knopf, sonst per SSH auf dem Gerät.

---

## 8. Sicherung und Wiederherstellung

**PaperHawk sichert sich nicht selbst** – die Sicherung des Servers ist Sache des Betreibers,
z. B. über die Sicherung der virtuellen Maschine (Snapshot/Backup) oder die Befehle unten.
Einzige Ausnahme: Vor jedem Update mit Datenbankänderungen legt PaperHawk eine Sicherung
der Datenbank in `/home/paperhawk/backups/paperhawk-vor-update-*.dump` an (`pg_dump`, die letzten 5
bleiben).

**Was gesichert werden muss** – alles liegt in `/home/paperhawk`:

| Was | Inhalt | Warum wichtig |
|---|---|---|
| `postgres/` | Datenbank: Drucker, Kunden, Benutzer, Verlauf, Zugangsdaten, Zertifikate und CA | alles Wesentliche |
| `data/secret.key` | Schlüssel für Zugangsdaten und CA | **ohne ihn ist die Datenbank nur halb brauchbar:** Drucker-Zugangsdaten und CA-Schlüssel lassen sich nicht mehr entschlüsseln – alle Sammler müssten neu gekoppelt werden |
| `.env` | Kennwort der Datenbank, Besitzer der Dateien | ohne Kennwort kein Zugriff auf `postgres/` |
| `data/firmware/` | abgelegte Firmware-Dateien | optional |
| `config.yaml`, `docker-compose.yml` | Startwerte und Container-Einstellungen | klein, schnell wiederhergestellt |
| `profiles/custom/` | eigene Profile | falls vorhanden |

Datenbank und `data/secret.key` gehören **immer zusammen** – und die Sicherung gehört gut
geschützt, weil sie beides enthält.

**Vollständige Sicherung** (PaperHawk und Datenbank halten dafür kurz an, damit alles in sich
stimmig ist; Sammler und Abfragen machen danach einfach weiter):

```bash
cd /home/paperhawk && docker compose stop && tar czf backups/paperhawk-$(date +%F).tar.gz config.yaml .env docker-compose.yml data postgres profiles/custom; docker compose start
```

**Nur die Datenbank, im laufenden Betrieb** (z. B. täglich per Cron; zusammen mit `data/secret.key`
aufbewahren):

```bash
cd /home/paperhawk && docker compose exec -T db pg_dump -U paperhawk -Fc paperhawk > backups/paperhawk-$(date +%F).dump
```

Wiederherstellen einer vollständigen Sicherung (Container anhalten, alte Datenbank beiseite legen,
Sicherung zurückspielen, starten):

```bash
cd /home/paperhawk && docker compose down && mv postgres postgres.alt-$(date +%F) && tar xzf backups/paperhawk-DATUM.tar.gz && docker compose up -d
```

Wiederherstellen einer Datenbank-Sicherung (`.dump`, auch die automatische vor einem Update –
DATEI durch den Namen ersetzen):

```bash
cd /home/paperhawk && docker compose stop paperhawk && docker compose exec -T db pg_restore -U paperhawk -d paperhawk --clean --if-exists < backups/DATEI && docker compose start paperhawk
```

Auf einem **neuen Server**: erst PaperHawk wie in [deploy/README.md](../deploy/README.md)
installieren (ohne zu starten), dann die vollständige Sicherung nach `/home/paperhawk` entpacken
und starten. Behält der Server seinen Namen bzw. seine Adresse, merken Sammler und Browser nichts
davon.

**Neue Hauptversion von PostgreSQL** (z. B. später 18): Die Dateien unter `postgres/` passen nur zur
Hauptversion, mit der sie angelegt wurden. Ein Wechsel läuft über eine Datenbank-Sicherung
(`pg_dump`, neuer leerer `postgres/`-Ordner, `pg_restore`) und wird in den Versionshinweisen
beschrieben, sobald er ansteht – bis dahin bleibt PaperHawk bei PostgreSQL 17.

---

## 8a. Wie groß darf es werden? (Lasttest)

Gemessen mit `tools/lasttest.py` (echter Server, simulierte Drucker und Sammler, ein Jahr Verlauf,
PostgreSQL 17) auf einem Server mit 4 Kernen und 16 GB RAM – absichtlich weit über dem üblichen
Betrieb: 2.020 Drucker (1.000 direkt, 30 Sammler mit je 34), **20 Benutzer, die pausenlos klicken**.

- **Abfragen:** alle 2.020 Drucker blieben aktuell (Intervall 5 Minuten).
- **Mehrere Server-Prozesse** (`web.workers`, Standard: Prozessorkerne bis 4): PaperHawk verteilt die
  Anfragen auf alle Kerne. Genau ein Prozess betreibt die Hintergrunddienste (Abfragen,
  Benachrichtigungen, Prüfungen, Netzsuche); fällt er aus, übernimmt ein anderer innerhalb von
  Sekunden. Die Prozesse verständigen sich über PostgreSQL.
- **Datenbank:** ein Jahr stündlicher Verlauf für 1.000 Drucker sind 8,8 Mio. Einträge bzw. 4 GB –
  mit Ausdünnen nach 90 Tagen (Abschnitt 2.3) etwa 1 GB plus 0,2 GB je weiterem Jahr.
- Im üblichen Betrieb (einige Benutzer, einige hundert Drucker) antworten alle Seiten in Bruchteilen
  einer Sekunde; Berichte über ein ganzes Jahr brauchen einige Sekunden.

---

## 9. Fehlersuche

| Problem | Prüfen |
|---|---|
| Weboberfläche nicht erreichbar | `docker compose ps` – beide Container (`paperhawk`, `paperhawk-db`) müssen `healthy` sein; `docker compose logs --tail 50` |
| `paperhawk-db` startet nicht | `docker compose logs db`; „Permission denied“: Ordner `postgres/` gehört nicht dem Benutzer aus `.env` (PUID) → `bash app/deploy/setup.sh` erneut ausführen |
| „POSTGRES_PASSWORD fehlt in .env“ | `bash app/deploy/setup.sh` ausführen – legt das Kennwort an |
| Anmeldung „Zu viele Fehlversuche“ | 5 Minuten warten (Abschnitt 3) |
| Kein Administrator kommt hinein | Notfallzugang (Abschnitt 4.3) |
| Zertifikatswarnung lässt sich nicht wegklicken / HTTPS kaputt | `docker compose exec paperhawk paperhawk http-allow` – schaltet Umleitung und HSTS aus (Abschnitt 2.15) |
| Handy mit Authenticator verloren | Wiederherstellungscode, sonst *2FA zurücksetzen* durch den Oberadmin (Abschnitt 5.1) |
| Drucker *offline* | Abschnitt 2.2; Test mit `docker compose run --rm paperhawk probe IP`; Detailseite → *Hinweise der letzten Abfrage* |
| „Gerät antwortet im Netz, aber nicht per SNMP“ | SNMP am Drucker aus oder Zugangsdaten passen nicht (bei SNMPv3 oft der Kontext); nach Änderungen am Drucker diesen neu starten (Abschnitt 2.10) |
| *Kein Zugriff (authorizationError)* | Benutzer und Kennwörter stimmen, der **Kontext** nicht (Abschnitt 2.10) |
| Drucker ständig im *Energiesparmodus* | normal bei Geräten, die im Tiefschlaf kein SNMP beantworten; Werte sind von der letzten erfolgreichen Abfrage. Lässt sich ein Gerät gar nicht wecken, kürzere Ruhezeit am Drucker oder Aufwecken in *System → Einstellungen* prüfen |
| Firmware „unbekannt“ oder Farbe/SW fehlt | Der Drucker liefert das nicht über die Standard-MIB – Reiter *SNMP-Rohwerte* → Herstellerzweig auslesen, *Aufzeichnung (anonymisiert)* herunterladen und das Profil ergänzen (lassen) |
| Profil wird nicht geladen | Dashboard zeigt „Profilfehler“ mit Grund; `docker compose run --rm paperhawk profiles list` |
| Sammler *offline* | Strom/Netz beim Kunden; auf dem Gerät `docker compose logs --tail 50` (Abschnitt 2.14 und [Sammler-Anleitung](../deploy/collector/README.md)) |
| Sammler-Update fehlgeschlagen | Meldung steht in der Sammlerliste; auf dem Gerät `data/update.log`. Häufig: GitHub vom Gerät aus nicht erreichbar (Firewall/Proxy) oder alter, gelöschter Deploy Key im Remote |

Protokoll ansehen:

```bash
cd /home/paperhawk && docker compose logs --tail 100
```

---

## 10. Begriffe

| Begriff | Bedeutung |
|---|---|
| **SNMP** | Simple Network Management Protocol – Standard, über den Netzwerkgeräte Auskunft geben (UDP-Port 161). PaperHawk nutzt nur lesende Anfragen. |
| **OID** | Object Identifier – die „Adresse“ eines Werts, z. B. `1.3.6.1.2.1.43.10.2.1.4` = Seitenzähler. |
| **MIB** | Verzeichnis zusammengehöriger OIDs. Die *Printer-MIB* ist genormt und bei allen Herstellern gleich; dazu kommt je Hersteller ein eigener *Herstellerzweig* (z. B. `1.3.6.1.4.1.1347` = Kyocera). |
| **Community** | Zugangswort für SNMP v1/v2c, wird unverschlüsselt übertragen. Standard `public` sollte abgeschaltet sein. |
| **SNMPv3, Kontext** | Sichere SNMP-Variante mit Benutzer, Kennwörtern und Verschlüsselung. Der *Kontext* ist ein zusätzlicher Name, den manche Geräte verlangen (HP: `Jetdirect`). |
| **Profil** | YAML-Datei: woran PaperHawk ein Gerät erkennt und welche OIDs es ausliest. |
| **Sammler** | Kleiner Rechner im Kundennetz, der dort die Drucker abfragt und die Ergebnisse an den Server schickt. |
| **Long Polling** | Der Sammler stellt eine Anfrage, die der Server bis zu 25 Sekunden offen hält und sofort beantwortet, sobald es einen Auftrag gibt – schnelle Aufträge ohne offenen Port beim Kunden. |
| **CA** | Zertifizierungsstelle – stellt Zertifikate aus und bestätigt damit, dass ein Server oder Sammler echt ist. PaperHawk hat eine eigene. |
| **Fingerabdruck** | Prüfsumme eines Zertifikats. Der Sammler vergleicht ihn beim Koppeln und erkennt so den richtigen Server. |
| **mTLS** | „Gegenseitiges“ TLS: Nicht nur der Server, auch der Sammler weist sich mit einem Zertifikat aus. |
| **Sperrliste (CRL)** | Liste der gesperrten Zertifikate, veröffentlicht unter `/api/pki/crl.pem`. |
| **PostgreSQL** | Weit verbreitetes, freies Datenbanksystem. PaperHawk speichert darin alle Daten; es läuft als eigener Container `paperhawk-db`, nur für PaperHawk erreichbar. |
| **2FA / TOTP** | Zwei-Faktor-Anmeldung: zusätzlich zum Kennwort ein Code aus einer App, der alle 30 Sekunden wechselt. |
