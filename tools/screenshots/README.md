# Screenshots für die README

Vorführsystem mit erfundenen Beispieldaten (5 Kunden, 15 simulierte Drucker, 30 Tage Verlauf)
aufbauen, starten und die Bilder unter `docs/screenshots/` neu erzeugen.

```bash
PAPERHAWK_DATABASE_URL=postgresql+psycopg://… python tools/screenshots/showcase.py seed /tmp/paperhawk-vorfuehrung
```

```bash
PAPERHAWK_DATABASE_URL=postgresql+psycopg://… python tools/screenshots/showcase.py serve /tmp/paperhawk-vorfuehrung
```

In einem zweiten Terminal (Playwright mit Chromium nötig):

```bash
node tools/screenshots/shots.js /tmp/paperhawk-bilder
```

Anmeldung im Vorführsystem: `sebastian` / `vorfuehrung-2026` (Oberadmin), Kundenkonten
z. B. `schule.musterstadt` mit demselben Kennwort. Die Bilder werden vor dem Einchecken auf
256 Farben reduziert (Pillow: `quantize(256)`), damit das Repository klein bleibt.
