"""Warnschwelle für Verbrauchsmaterial: Drucker › Kunde › global (Einstellungen des Oberadmins).

Leer auf einer Stufe heißt: Vorgabe der darüberliegenden Stufe gilt.
"""

from __future__ import annotations

from typing import Any

SOURCES = {"printer": "am Drucker", "customer": "beim Kunden", "global": "Vorgabe für alle"}


def low_supply(printer: Any, runtime: Any) -> tuple[int, str]:
    """(Prozent, Herkunft) – Herkunft: printer | customer | global."""
    if getattr(printer, "low_supply_percent", None):
        return printer.low_supply_percent, "printer"
    customer = getattr(printer, "customer", None)
    if customer is not None and customer.low_supply_percent:
        return customer.low_supply_percent, "customer"
    return int(getattr(runtime, "low_supply_percent", 15)), "global"


def probe_options(base: dict, printer: Any, runtime: Any) -> dict:
    """Optionen für die Auswertung eines bestimmten Druckers (mit seiner Warnschwelle)."""
    return {**base, "low_supply_percent": low_supply(printer, runtime)[0]}
