"""Profile gegen anonymisierte Aufzeichnungen echter Geräte (Paket 2)."""

from pathlib import Path

from paperhawk.profiles.engine import probe
from paperhawk.snmp.snmprec import RecordedSource

FIXTURES = Path(__file__).parent / "fixtures"


async def test_hp_color_laserjet_mfp_m476dw(builtin_registry):
    source = RecordedSource.from_file(FIXTURES / "hp-color-laserjet-mfp-m476dw.snmprec")
    result = await probe(source, builtin_registry, "192.0.2.50")
    assert result.errors == []
    assert result.profile_id == "hp"
    assert result.value("model") == "HP Color LaserJet MFP M476dw"
    assert result.value("firmware") == "20210408"  # HP-Präfix 0x01 0x15 entfernt
    assert result.value("product_number") == "CF387A"
    assert result.value("serial") == "ANONSERIAL0001"
    assert result.value("page_count") == 4999
    assert result.value("page_count_mono") == 2090
    assert result.value("page_count_color") == 2909
    assert result.value("page_count_mono") + result.value("page_count_color") == result.value("page_count")
    supplies = {row["description"]: row["percent"] for row in result.tables["supplies"]}
    assert supplies == {
        "Black Cartridge HP CF380A": 27,
        "Cyan Cartridge HP CF381A": 73,
        "Magenta Cartridge HP CF383A": 70,
        "Yellow Cartridge HP CF382A": 73,
    }
    assert {row["color"] for row in result.tables["supplies"]} == {"black", "cyan", "magenta", "yellow"}
