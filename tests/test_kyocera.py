"""Kyocera/TA/UTAX: Erkennung über den Herstellerzweig (sysObjectID 0.0), Firmware, Grundmodell."""

import asyncio

from paperhawk.profiles.engine import probe
from paperhawk.snmp.snmprec import RecordedSource
from tests.conftest import FIXTURES

UTAX = FIXTURES / "utax-p4531i-mfp.snmprec"


def test_utax_detected_by_vendor_subtree(builtin_registry):
    result = asyncio.run(probe(RecordedSource.from_file(UTAX), builtin_registry, "192.0.2.10"))
    assert result.sys_object_id == "0.0" and result.sys_descr.startswith("Linux")  # nichts Verwertbares
    assert result.profile_id == "kyocera"
    assert result.present == ["1.3.6.1.4.1.1347.43.5.1"]
    assert result.value("firmware") == "2V2_S000.003.105"  # System-Firmware, nicht Engine
    assert result.value("base_model") == "ECOSYS M3145idn"
    assert result.value("panel_message").startswith("Ruhemodus")
    toner = result.tables["supplies"][0]
    assert (toner["description"], toner["percent"]) == ("PK-3013", 98)  # wie in der Oberfläche


def test_presence_is_only_checked_without_vendor_match(builtin_registry):
    calls: list[str] = []

    class Counting(RecordedSource):
        async def walk(self, root):
            calls.append(root)
            return await super().walk(root)

    hp = FIXTURES / "hp-color-laserjet-mfp-m476dw.snmprec"
    result = asyncio.run(probe(Counting.from_file(hp), builtin_registry, "192.0.2.10"))
    assert result.profile_id == "hp" and result.present == []
    assert "1.3.6.1.4.1.1347.43.5.1" not in calls  # bei eindeutigem Treffer keine Extra-Anfrage


def test_detect_with_presence(builtin_registry):
    assert builtin_registry.detect("0.0", "Linux x").id == "generic-printer-mib"
    assert builtin_registry.detect("0.0", "Linux x", {"1.3.6.1.4.1.1347.43.5.1"}).id == "kyocera"
    assert builtin_registry.detect("1.3.6.1.4.1.1347.41.1", None).id == "kyocera"


def test_full_waste_toner_box_without_capacity(builtin_registry):
    """Resttonerbehälter ohne bekannte Kapazität: -3 = „Platz frei“, 0 = voll (auch ohne Prozent)."""
    from paperhawk.snmp import snmprec
    from paperhawk.snmp.source import SnmpValue

    data = snmprec.load(UTAX)
    result = asyncio.run(probe(RecordedSource(data), builtin_registry, "192.0.2.10"))
    box = result.tables["supplies"][1]
    assert (box["description"], box["percent"], box["state"]) == ("Waste Toner Box", None, "some_remaining")

    data["1.3.6.1.2.1.43.11.1.1.9.1.2"] = SnmpValue(2, 0)  # Behälter voll
    result = asyncio.run(probe(RecordedSource(data), builtin_registry, "192.0.2.10"))
    assert result.tables["supplies"][1]["state"] == "empty"
    assert "Waste Toner Box voll" in result.raw("overall_state")
    assert result.value("overall_state") == "warning"


TA_5008CI = FIXTURES / "ta-5008ci.snmprec"


def test_ta_5008ci_color_and_mono_counters(builtin_registry):
    result = asyncio.run(probe(RecordedSource.from_file(TA_5008CI), builtin_registry, "192.0.2.10"))
    assert result.profile_id == "kyocera"
    assert result.value("base_model") == "TASKalfa 5054ci"
    assert result.value("firmware") == "2XC_S000.004.404"
    assert result.value("page_count_mono") == 316095  # Kopie + Druck + Fax + Sonstiges, SW
    assert result.value("page_count_color") == 300227  # Kopie + Druck, Vollfarbe
    assert 316095 + 300227 == 616322  # = Gesamtzähler des Geräts …43.10.1.1.12.1.1


def test_kyocera_counters_rejected_when_not_matching_total(builtin_registry):
    from paperhawk.snmp import snmprec
    from paperhawk.snmp.source import SnmpValue

    data = snmprec.load(TA_5008CI)
    data["1.3.6.1.4.1.1347.43.10.1.1.12.1.1"] = SnmpValue(2, 999)
    result = asyncio.run(probe(RecordedSource(data), builtin_registry, "192.0.2.10"))
    assert result.value("page_count_mono") is None and result.value("page_count_color") is None
    assert any("Kyocera-Zähler" in e for e in result.errors)


def test_kyocera_split_mono_only():
    from paperhawk.plugins.kyocera import split

    assert split({"1.1": 10, "1.3": 0, "2.1": 5, "2.3": 0}) == (15, 0)
    assert split({}) is None
