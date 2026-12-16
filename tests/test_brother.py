"""Brother: Tonerstand aus der Wartungsinformation, Haupt-Firmware (Aufzeichnung HL-L5100DN)."""

import asyncio

from paperhawk.plugins.brother import main_firmware, parse_maintenance, toner_levels
from paperhawk.profiles.engine import probe
from paperhawk.snmp.snmprec import RecordedSource
from tests.conftest import FIXTURES

BROTHER = FIXTURES / "brother-hl-l5100dn.snmprec"


def test_hl_l5100dn_toner_and_firmware(builtin_registry):
    result = asyncio.run(probe(RecordedSource.from_file(BROTHER), builtin_registry, "192.0.2.10"))
    assert result.profile_id == "brother"
    assert result.value("firmware") == "1.85"  # MAIN, nicht SUB1 (1.79)
    supplies = {s["description"]: s for s in result.tables["supplies"]}
    toner, drum = supplies["Black Toner Cartridge"], supplies["Drum Unit"]
    assert (toner["percent"], toner["state"]) == (9, "low")  # vorher nur „vorhanden“
    assert (drum["percent"], drum["state"]) == (4, "low")  # Printer-MIB, unverändert
    assert result.value("overall_state") == "warning"
    assert "Black Toner Cartridge niedrig (9 %)" in result.raw("overall_state")


def test_maintenance_parsing():
    raw = bytes.fromhex("6f0104000003848101040000000a700104000015e0ff")
    values = parse_maintenance(raw)
    assert values == {0x6F: 900, 0x81: 10, 0x70: 5600}
    assert toner_levels(values) == {"black": 9, "cyan": 56}
    assert toner_levels({0x81: 42}) == {"black": 42}  # Rückfall ganzzahlige Prozent
    assert parse_maintenance(bytes.fromhex("6f02")) == {}  # unbekanntes Format -> nichts
    assert parse_maintenance(bytes.fromhex("6f0208000003840000")) == {}


def test_main_firmware():
    lines = ['MODEL="X"', 'FIRMID="SUB1"', 'FIRMVER="1.79"', 'FIRMID="MAIN"', 'FIRMVER="1.85"']
    assert main_firmware(lines) == "1.85"
    assert main_firmware(['FIRMID="SUB1"', 'FIRMVER="2.0"']) == "2.0"
    assert main_firmware(['FIRMVER="?"']) is None
