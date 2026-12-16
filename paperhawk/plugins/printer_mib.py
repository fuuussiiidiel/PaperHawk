"""Auswertung nach Printer-MIB (RFC 3805) und Host-Resources-MIB.

- Verbrauchsmaterial: Prozent aus Füllstand/Max. Kapazität inkl. Sonderwerte, Farbe zuordnen
- Gesamtstatus des Druckers (ok / warning / error / unknown) aus Gerätestatus und Fehlerbits
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from paperhawk.plugins import Plugin, PluginContext, register
from paperhawk.profiles.result import MetricResult

if TYPE_CHECKING:
    from paperhawk.profiles.result import ProbeResult

# Schwelle für "niedrig" in Prozent (später konfigurierbar)
LOW_PERCENT = 15

# Sonderwerte prtMarkerSuppliesLevel / MaxCapacity
LEVEL_OTHER = -1
LEVEL_UNKNOWN = -2
LEVEL_SOME_REMAINING = -3

# hrPrinterDetectedErrorState – Bitnummern (RFC 3805 / RFC 2790)
ERROR_BITS = {
    0: "lowPaper",
    1: "noPaper",
    2: "lowToner",
    3: "noToner",
    4: "doorOpen",
    5: "jammed",
    6: "offline",
    7: "serviceRequested",
    8: "inputTrayMissing",
    9: "outputTrayMissing",
    10: "markerSupplyMissing",
    11: "outputNearFull",
    12: "outputFull",
    13: "inputTrayEmpty",
    14: "overduePreventMaint",
}
WARNING_BITS = {0, 2, 11, 14}  # alles andere gilt als Fehler

# hrDeviceStatus: 1 unknown, 2 running, 3 warning, 4 testing, 5 down
DEVICE_STATUS_STATE = {1: "unknown", 2: "ok", 3: "warning", 4: "ok", 5: "error"}


def supply_percent(level: object, max_capacity: object) -> int | None:
    """Prozent nur, wenn Füllstand >= 0 und Max. Kapazität > 0."""
    if not isinstance(level, int) or not isinstance(max_capacity, int):
        return None
    if level < 0 or max_capacity <= 0:
        return None
    return max(0, min(100, round(level / max_capacity * 100)))


def is_receptacle(row: dict) -> bool:
    """Auffangbehälter (prtMarkerSuppliesClass 4), z. B. Resttonerbehälter."""
    return row.get("class") == "Auffangbehälter" or row.get("class_raw") == 4


def supply_state(level: object, percent: int | None, low_percent: int = LOW_PERCENT) -> str:
    if percent is not None:
        if percent == 0:
            return "empty"
        if percent <= low_percent:
            return "low"
        return "ok"
    if level == 0:
        return "empty"  # auch ohne bekannte Kapazität: nichts mehr da (Behälter: kein Platz mehr)
    if level == LEVEL_SOME_REMAINING:
        return "some_remaining"
    return "unknown"


@register
class PrinterMibPlugin(Plugin):
    name = "printer_mib"
    description = "Verbrauchsmaterial in % und Gesamtstatus nach Printer-MIB (RFC 3805)"

    async def process(self, result: ProbeResult, context: PluginContext) -> None:
        self._supplies(result, int(context.options.get("low_supply_percent", LOW_PERCENT)))
        self._overall_state(result)

    @staticmethod
    def _supplies(result: ProbeResult, low_percent: int = LOW_PERCENT) -> None:
        supplies = result.tables.get("supplies")
        if not supplies:
            return
        colorants = {row["index"]: row.get("value") for row in result.tables.get("colorants", [])}
        for row in supplies:
            level = row.get("level")
            percent = supply_percent(level, row.get("max_capacity"))
            row["percent"] = percent
            row["state"] = supply_state(level, percent, low_percent)
            # Farbe: Index = hrDeviceIndex.prtMarkerColorantIndex
            colorant_index = row.get("colorant_index")
            if isinstance(colorant_index, int) and colorant_index > 0:
                device_index = row["index"].split(".")[0]
                row["color"] = colorants.get(f"{device_index}.{colorant_index}")
            else:
                row.setdefault("color", None)

    @staticmethod
    def _overall_state(result: ProbeResult) -> None:
        """Gesamtzustand + Begründung (für Anzeige und spätere Benachrichtigungen)."""
        states: list[str] = []
        reasons: list[str] = []
        sleeping = False

        error_bits = result.raw("error_state")
        error_bits = error_bits if isinstance(error_bits, list) else []
        labels = result.value("error_state") or []
        for bit, label in zip(error_bits, labels, strict=False):
            states.append("warning" if bit in WARNING_BITS else "error")
            reasons.append(str(label))

        device_status = result.raw("device_status")
        if isinstance(device_status, int):
            device_state = DEVICE_STATUS_STATE.get(device_status, "unknown")
            if device_state == "error" and not error_bits:
                # „down“ ohne Fehlerbit: so melden sich viele Drucker im Energiesparmodus (z. B. HP).
                # Die Werte sind trotzdem aktuell – kein Grund für eine Warnung.
                sleeping = True
            elif device_state == "warning" and not error_bits:
                states.append("warning")
                reasons.append("Gerät meldet eine Warnung")
            else:
                states.append(device_state)

        for row in result.tables.get("supplies", []):
            name = row.get("description") or row.get("type") or "Verbrauchsmaterial"
            # Auffangbehälter (Resttoner): Füllstand = freier Platz -> „voll“ statt „leer“
            receptacle = is_receptacle(row)
            if row.get("state") == "empty":
                states.append("warning")
                reasons.append(f"{name} voll" if receptacle else f"{name} leer")
            elif row.get("state") == "low":
                states.append("warning")
                reasons.append(
                    f"{name} fast voll" if receptacle else f"{name} niedrig ({row.get('percent')} %)"
                )

        if "error" in states:
            state = "error"
        elif "warning" in states:
            state = "warning"
        elif "ok" in states:
            state = "ok"
        else:
            state = "unknown"
        if sleeping and state in ("ok", "unknown"):
            state = "sleeping"  # nichts zu tun, Gerät schläft nur
        # Doppelte Gründe entfernen, Reihenfolge erhalten
        reasons = list(dict.fromkeys(reasons))
        result.metrics["overall_state"] = MetricResult(label="Gesamtstatus", value=state, raw=reasons)
