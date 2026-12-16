# Herstellerprofile

PaperHawk liest Drucker über **YAML-Profile** aus. Für neue Hersteller oder Modelle ist keine
Programmierung nötig: Profil in der Weboberfläche anlegen (*System → Profile*, mit Prüfung,
Vorschau und Testabfrage) oder als Datei unter `profiles/custom/` ablegen.

Welche Werte ein Gerät liefert, zeigt der Reiter **SNMP-Rohwerte** auf der Drucker-Detailseite
oder `paperhawk walk <IP>` auf der Kommandozeile (standardmäßig anonymisiert).

## Prinzip

- **Basisprofil `generic-printer-mib`** liest alles, was die Standards hergeben (RFC 1213, Host-Resources-MIB, Printer-MIB RFC 3805, ENTITY-MIB RFC 4133).
- **Herstellerprofile erben** davon und ergänzen/überschreiben nur ihre Besonderheiten; optional **Modellprofile**, die vom Herstellerprofil erben.
- Mitgelieferte Profile liegen in `profiles/`, eigene/hochgeladene in `profiles/custom/` (überschreiben mitgelieferte mit gleicher `id`).

## Profilformat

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

## Standard-OIDs (Basisprofil)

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

## Hersteller-Erkennung

| Hersteller | sysObjectID-Präfix |
|---|---|
| HP | `1.3.6.1.4.1.11` |
| Ricoh | `1.3.6.1.4.1.367` |
| Epson | `1.3.6.1.4.1.1248` |
| Brother | `1.3.6.1.4.1.2435` |
| Kyocera, TA Triumph-Adler, UTAX | `1.3.6.1.4.1.1347` |

Fallback: Schlüsselwörter in `sysDescr` oder vorhandene Werte unter einer Hersteller-OID (`oid_present`, z. B. für Geräte mit sysObjectID `0.0`).

**Herstellerspezifische OIDs niemals raten**, sondern per `paperhawk walk` an einem echten Gerät verifizieren und im Profil mit Kommentar (Modell, Firmware, Datum) dokumentieren.

## Profil-Regeln

- Jedes Profil wird gegen das `pydantic`-Schema geprüft; fehlerhafte Profile werden mit klarer Meldung übersprungen, die Anwendung läuft weiter.
- Profile aus dem Adminmenü durchlaufen dieselbe Prüfung, bevor sie gespeichert werden.

## Profil beisteuern

Ein Profil für ein bisher nicht unterstütztes Gerät ist sehr willkommen – am besten zusammen mit
einer anonymisierten Aufzeichnung (`paperhawk walk <IP>` bzw. Download unter *SNMP-Rohwerte*),
damit es als Test-Fixture geprüft werden kann. Siehe [CONTRIBUTING.md](../CONTRIBUTING.md).
