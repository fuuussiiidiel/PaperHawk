"""Ereignisarten für Benachrichtigungen."""

from __future__ import annotations

KINDS: dict[str, str] = {
    "supply_low": "Verbrauchsmaterial niedrig",
    "supply_empty": "Verbrauchsmaterial leer",
    "error": "Störung (z. B. Papierstau)",
    "offline": "Nicht erreichbar / wieder erreichbar",
    "firmware": "Firmware-Update verfügbar",
    "security": "Sicherheitsverstoß",
    "collector_offline": "Sammler nicht erreichbar / wieder erreichbar",
}

# Ereignisse ohne Bezug zu einem Drucker – am Drucker nicht wählbar
NOT_FOR_PRINTER = {"collector_offline"}

# Vorbelegung neuer Empfänger: am Drucker nur, was den Nutzer vor Ort betrifft
DEFAULT_EVENTS = {
    "global": list(KINDS),
    "customer": list(KINDS),
    "printer": ["supply_low", "supply_empty", "error"],  # nie collector_offline
}
