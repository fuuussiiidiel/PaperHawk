"""Kyocera/TA/UTAX: Seitenzähler nach Farbe/Schwarzweiß.

Zählertabelle …1347.42.3.1.2.1.1.<Funktion>.<Farbmodus>:
  Funktion 1 = Kopie, 2 = Druck, 3 = Fax, 4 = Sonstiges (Berichte/Listen)
  Farbmodus 1 = Schwarzweiß, 2 = Einfarbig (z. B. Rot), 3 = Vollfarbe
Gesamtzähler des Geräts: …1347.43.10.1.1.12.1.1.

Verifiziert: TA Triumph-Adler 5008ci (= TASKalfa 5054ci), Firmware 2XC_S000.004.404, November 2026:
SW 111334 + 200563 + 0 + 4198 = 316095, Farbe 200298 + 99929 = 300227,
Summe 616322 = Gesamtzähler …43.10.1.1.12.1.1.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from paperhawk.plugins import Plugin, PluginContext, register
from paperhawk.profiles.result import MetricResult
from paperhawk.snmp.oid import suffix

if TYPE_CHECKING:
    from paperhawk.profiles.result import ProbeResult

COUNTERS_OID = "1.3.6.1.4.1.1347.42.3.1.2.1.1"
TOTAL_OID = "1.3.6.1.4.1.1347.43.10.1.1.12"
MONO, SINGLE_COLOR, FULL_COLOR = 1, 2, 3


def split(counters: dict[str, int]) -> tuple[int, int] | None:
    """Suffix „<Funktion>.<Farbmodus>“ -> (Schwarzweiß, Farbe) summiert über alle Funktionen."""
    mono = color = 0
    seen = False
    for index, value in counters.items():
        parts = index.split(".")
        if len(parts) != 2 or not parts[1].isdigit() or value < 0:
            continue
        seen = True
        mode = int(parts[1])
        if mode == MONO:
            mono += value
        elif mode in (SINGLE_COLOR, FULL_COLOR):
            color += value
    return (mono, color) if seen else None


@register
class KyoceraPlugin(Plugin):
    name = "kyocera"
    description = "Kyocera/TA/UTAX: Seitenzähler Farbe/Schwarzweiß"

    async def process(self, result: ProbeResult, context: PluginContext) -> None:
        if result.value("page_count_mono") is not None or result.value("page_count_color") is not None:
            return
        raw = await context.source.walk(COUNTERS_OID)
        found = split(
            {suffix(oid, COUNTERS_OID): v.value for oid, v in raw.items() if isinstance(v.value, int)}
        )
        if found is None:
            return
        mono, color = found
        totals = [
            v.value for v in (await context.source.walk(TOTAL_OID)).values() if isinstance(v.value, int)
        ]
        if totals and mono + color != totals[0]:
            # Plausibilitätsprüfung gegen den eigenen Gesamtzähler: lieber keine als falsche Aufteilung
            result.errors.append(
                f"Kyocera-Zähler passen nicht zur Gesamtzahl ({mono} + {color} ≠ {totals[0]})"
            )
            return
        result.metrics["page_count_mono"] = MetricResult(
            label="Seitenzähler Schwarzweiß", value=mono, raw=mono
        )
        if color:  # reine SW-Geräte: kein Farbzähler „0“ anzeigen
            result.metrics["page_count_color"] = MetricResult(
                label="Seitenzähler Farbe", value=color, raw=color
            )
