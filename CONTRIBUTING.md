# Mitmachen

Danke für dein Interesse an PaperHawk! Am meisten helfen derzeit **Rückmeldungen zu Geräten**:
Welche Drucker laufen, welche liefern fehlende oder falsche Werte?

## Fehler melden oder Gerät wünschen

Über [Issues](https://github.com/fuuussiiidiel/PaperHawk/issues/new/choose) – die Vorlagen fragen
die wichtigen Angaben ab (Version, Hersteller, Modell, Firmware).

**Sicherheitslücken bitte nicht öffentlich melden**, sondern wie in [SECURITY.md](SECURITY.md)
beschrieben.

## Aufzeichnung eines Geräts beisteuern

Für ein neues oder fehlerhaftes Gerät ist eine SNMP-Aufzeichnung am wertvollsten:

- in der Weboberfläche: Drucker öffnen → Reiter **SNMP-Rohwerte** → *Aufzeichnung (anonymisiert)*
- oder auf der Kommandozeile: `paperhawk walk <IP>`

Beide Wege liefern die Aufzeichnung anonymisiert. Bitte die Datei vor dem Hochladen
trotzdem kurz durchsehen. GitHub nimmt sie als `.zip` oder mit der Endung `.txt` an.

## Profile und Code

- Eigene Profile beschreibt [docs/PROFILE.md](docs/PROFILE.md). Herstellerspezifische OIDs nur
  aus einer Aufzeichnung eines echten Geräts übernehmen, nie raten.
- Bezeichner im Code auf Englisch, Kommentare, Oberfläche und Doku auf Deutsch.
- Jede Änderung mit Test; Profile mit einer Aufzeichnung als Fixture unter `tests/fixtures/`.
- Vor einem Pull Request: `ruff check paperhawk tests`, `ruff format --check paperhawk tests`
  und `pytest` (PostgreSQL nötig, siehe [README](README.md#entwicklung)); im Frontend
  `npm run build`.
- Neue Abhängigkeiten nur nach Absprache.

Mit dem Einreichen eines Beitrags stimmst du zu, dass er unter der Lizenz des Projekts
([AGPL-3.0](LICENSE) mit Zusatzbestimmung) veröffentlicht wird.
