"""Ricoh: Firmware (Systemversion) und Seitenzähler Farbe/Schwarzweiß (Aufzeichnung SP C361SFNw)."""

import asyncio

from paperhawk.plugins.ricoh import counters
from paperhawk.profiles.engine import probe
from paperhawk.snmp import snmprec
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpValue
from tests.conftest import FIXTURES

RICOH = FIXTURES / "ricoh-sp-c361sfnw.snmprec"


def test_sp_c361sfnw_firmware_and_counters(builtin_registry):
    result = asyncio.run(probe(RecordedSource.from_file(RICOH), builtin_registry, "192.0.2.10"))
    assert result.profile_id == "ricoh"
    assert result.value("firmware") == "1.14"
    assert result.value("page_count") == 22130
    assert (result.value("page_count_color"), result.value("page_count_mono")) == (15840, 6290)


def test_implausible_counters_are_dropped(builtin_registry):
    data = snmprec.load(RICOH)
    data["1.3.6.1.2.1.43.10.2.1.4.1.1"] = SnmpValue(65, 99999)  # Gesamtzähler passt nicht mehr
    result = asyncio.run(probe(RecordedSource(data), builtin_registry, "192.0.2.10"))
    assert result.value("page_count_color") is None and result.value("page_count_mono") is None
    assert any("passen nicht" in e for e in result.errors)


def test_counter_lookup_by_name():
    names = {"1": "Counter: Machine Total", "13": "Total Prints: Full Color", "12": "Counter: Machine Total"}
    assert counters(names, {"1": 10, "13": 4, "12": 11}) == {
        "Counter: Machine Total": 10,
        "Total Prints: Full Color": 4,
    }


def test_im_c4500_snmpv3_context(builtin_registry):
    """Zweites Gerät (SNMPv3 mit Kontext GWNCS): gleiche OIDs, andere Zeilen in der Zählertabelle."""
    data = FIXTURES / "ricoh-im-c4500.snmprec"
    result = asyncio.run(probe(RecordedSource.from_file(data), builtin_registry, "192.0.2.10"))
    assert result.profile_id == "ricoh" and result.value("firmware") == "9.03.1"
    assert result.value("page_count") == 337888
    assert (result.value("page_count_color"), result.value("page_count_mono")) == (143047, 194841)
