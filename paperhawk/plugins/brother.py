"""Brother: Tonerstand und Firmware aus den herstellerspezifischen Werten.

Brother-Laserdrucker melden den Toner in der Printer-MIB nur als „noch etwas vorhanden“ (-3).
Den genauen Stand liefert die Wartungsinformation (brInfoMaintenance), ein Bytefeld aus
Einträgen zu je 7 Bytes: Kennung (1) · 0x01 · 0x04 · Wert (4 Bytes, big endian), Ende 0xFF.
Restlebensdauer-Werte sind Hundertstel-Prozent (900 = 9 %).

Verifiziert: Brother HL-L5100DN, Main-Firmware 1.85 (Aufzeichnung November 2026):
Trommel laut Printer-MIB 1939/50000 Seiten = 4 %, laut Wartungsinformation 0x41 = 400 = 4 %.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from paperhawk.plugins import Plugin, PluginContext, register
from paperhawk.plugins.printer_mib import LOW_PERCENT, PrinterMibPlugin, supply_state
from paperhawk.profiles.result import MetricResult
from paperhawk.snmp.oid import oid_key

if TYPE_CHECKING:
    from paperhawk.profiles.result import ProbeResult

MAINTENANCE_OID = "1.3.6.1.4.1.2435.2.3.9.4.2.1.5.5.8.0"  # brInfoMaintenance
FIRMWARE_TABLE = "1.3.6.1.4.1.2435.2.4.3.99.3.1.6.1.2"  # Schlüssel="Wert"-Zeilen (MODEL, FIRMID, FIRMVER …)

# Kennung -> Farbe des Toners (Restmenge in Hundertstel-Prozent)
TONER_REMAINING = {0x6F: "black", 0x70: "cyan", 0x71: "magenta", 0x72: "yellow"}
# Rückfall: ganzzahlige Prozent (ältere Modelle)
TONER_PERCENT = {0x81: "black", 0x82: "cyan", 0x83: "magenta", 0x84: "yellow"}

_COLOR_WORDS = {
    "black": ("black", "schwarz", "bk", "k"),
    "cyan": ("cyan", "c"),
    "magenta": ("magenta", "m"),
    "yellow": ("yellow", "gelb", "y"),
}
_KEY_VALUE = re.compile(r'^\s*(\w+)\s*=\s*"(.*)"\s*$')


def parse_maintenance(raw: bytes) -> dict[int, int]:
    """Bytefeld -> {Kennung: Wert}. Unvollständige Einträge werden ignoriert."""
    values: dict[int, int] = {}
    i = 0
    while i + 7 <= len(raw) and raw[i] != 0xFF:
        code, size = raw[i], raw[i + 2]
        if raw[i + 1] != 0x01 or size != 4:
            break  # unbekanntes Format – lieber nichts als Falsches
        values[code] = int.from_bytes(raw[i + 3 : i + 7], "big")
        i += 7
    return values


def toner_levels(values: dict[int, int]) -> dict[str, int]:
    """Farbe -> Prozent (0–100)."""
    levels = {color: round(values[code] / 100) for code, color in TONER_REMAINING.items() if code in values}
    for code, color in TONER_PERCENT.items():
        if color not in levels and code in values and 0 <= values[code] <= 100:
            levels[color] = values[code]
    return {color: max(0, min(100, p)) for color, p in levels.items()}


def main_firmware(lines: list[str]) -> str | None:
    """Version der Haupt-Firmware aus den Zeilen FIRMID="MAIN" / FIRMVER="1.85"."""
    current_id, first = None, None
    for line in lines:
        match = _KEY_VALUE.match(line)
        if not match:
            continue
        key, value = match.group(1).upper(), match.group(2).strip()
        if key == "FIRMID":
            current_id = value.upper()
        elif key == "FIRMVER" and value and value != "?":
            if current_id == "MAIN":
                return value
            first = first or value
    return first


def _row_color(row: dict) -> str | None:
    text = f"{row.get('color') or ''} {row.get('description') or ''}".lower()
    words = re.findall(r"[a-zäöü]+", text)
    for color, names in _COLOR_WORDS.items():
        if any(w in names for w in words):
            return color
    return None


def _is_toner(row: dict) -> bool:
    text = f"{row.get('type') or ''} {row.get('description') or ''}".lower()
    return "toner" in text and "rest" not in text and "waste" not in text


@register
class BrotherPlugin(Plugin):
    name = "brother"
    description = "Brother: Tonerstand in % (Wartungsinformation) und Haupt-Firmware"

    async def process(self, result: ProbeResult, context: PluginContext) -> None:
        low = int(context.options.get("low_supply_percent", LOW_PERCENT))
        changed = await self._toner(result, context, low)
        await self._firmware(result, context)
        if changed:
            PrinterMibPlugin._overall_state(result)  # Warnungen neu bewerten

    @staticmethod
    async def _toner(result: ProbeResult, context: PluginContext, low: int) -> bool:
        supplies = result.tables.get("supplies") or []
        open_rows = [r for r in supplies if r.get("percent") is None and _is_toner(r)]
        if not open_rows:
            return False
        value = (await context.source.get([MAINTENANCE_OID])).get(MAINTENANCE_OID)
        if value is None or not isinstance(value.value, bytes):
            return False
        levels = toner_levels(parse_maintenance(value.value))
        if not levels:
            return False
        changed = False
        for row in open_rows:
            # Schwarzweißgerät: einziger Toner = Schwarz, auch ohne Farbangabe
            color = _row_color(row) or ("black" if len(levels) == 1 and "black" in levels else None)
            if color in levels:
                row["percent"] = levels[color]
                row["state"] = supply_state(row.get("level"), levels[color], low)
                row["source"] = "brother"
                changed = True
        return changed

    @staticmethod
    async def _firmware(result: ProbeResult, context: PluginContext) -> None:
        if result.value("firmware"):
            return
        rows = await context.source.walk(FIRMWARE_TABLE)
        lines = [
            v.value.decode("utf-8", "replace")
            for _, v in sorted(rows.items(), key=lambda kv: oid_key(kv[0]))
            if isinstance(v.value, bytes)
        ]
        version = main_firmware(lines)
        if version:
            result.metrics["firmware"] = MetricResult(label="Firmware", value=version, raw=version)
