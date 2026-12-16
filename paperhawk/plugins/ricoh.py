"""Ricoh: Seitenzähler nach Farbe/Schwarzweiß aus der Zählertabelle.

Die Zählertabelle (…367.3.2.1.2.19.5.1) beschreibt jeden Zähler selbst (Spalte 5 = Name,
Spalte 9 = Wert). Die Zeilennummern unterscheiden sich je Modell – deshalb Zuordnung über den
Namen, nicht über feste OIDs.

Verifiziert: RICOH SP C361SFNw, Firmware 1.14 (Aufzeichnung November 2026):
„Total Prints: Full Color“ 15840 + „Total Prints: Monocolor“ 6290 = „Counter: Machine Total“ 22130
= prtMarkerLifeCount.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from paperhawk.plugins import Plugin, PluginContext, register
from paperhawk.profiles.result import MetricResult
from paperhawk.snmp.oid import suffix

if TYPE_CHECKING:
    from paperhawk.profiles.result import ProbeResult

NAMES_OID = "1.3.6.1.4.1.367.3.2.1.2.19.5.1.5"
VALUES_OID = "1.3.6.1.4.1.367.3.2.1.2.19.5.1.9"
COLOR_NAMES = ("Total Prints: Full Color",)
MONO_NAMES = ("Total Prints: Monocolor", "Total Prints: Black & White")


def counters(names: dict[str, str], values: dict[str, int]) -> dict[str, int]:
    """Name -> Wert (erster Eintrag je Name gewinnt)."""
    out: dict[str, int] = {}
    for index, name in names.items():
        if name not in out and isinstance(values.get(index), int) and values[index] >= 0:
            out[name] = values[index]
    return out


@register
class RicohPlugin(Plugin):
    name = "ricoh"
    description = "Ricoh: Seitenzähler Farbe/Schwarzweiß aus der Zählertabelle"

    async def process(self, result: ProbeResult, context: PluginContext) -> None:
        if result.value("page_count_mono") is not None or result.value("page_count_color") is not None:
            return
        raw_names = await context.source.walk(NAMES_OID)
        if not raw_names:
            return
        raw_values = await context.source.walk(VALUES_OID)
        names = {
            suffix(oid, NAMES_OID): v.value.decode("utf-8", "replace").strip()
            for oid, v in raw_names.items()
            if isinstance(v.value, bytes)
        }
        values = {
            suffix(oid, VALUES_OID): v.value for oid, v in raw_values.items() if isinstance(v.value, int)
        }
        found = counters(names, values)
        color = next((found[n] for n in COLOR_NAMES if n in found), None)
        mono = next((found[n] for n in MONO_NAMES if n in found), None)
        if color is None and mono is None:
            return
        total = result.value("page_count")
        if isinstance(total, int) and color is not None and mono is not None and color + mono != total:
            # Plausibilitätsprüfung: lieber keine als falsche Aufteilung
            result.errors.append(f"Ricoh-Zähler passen nicht zur Gesamtzahl ({color} + {mono} ≠ {total})")
            return
        if mono is not None:
            result.metrics["page_count_mono"] = MetricResult(
                label="Seitenzähler Schwarzweiß", value=mono, raw=mono
            )
        if color is not None:
            result.metrics["page_count_color"] = MetricResult(
                label="Seitenzähler Farbe", value=color, raw=color
            )
