from paperhawk.snmp import snmprec
from paperhawk.snmp.source import SnmpValue


def test_roundtrip_all_types(tmp_path):
    data = {
        "1.3.6.1.2.1.1.1.0": SnmpValue(4, "Drucker äöü".encode()),
        "1.3.6.1.2.1.1.2.0": SnmpValue(6, "1.3.6.1.4.1.367.1"),
        "1.3.6.1.2.1.1.3.0": SnmpValue(67, 12345),
        "1.3.6.1.2.1.2.2.1.6.1": SnmpValue(4, bytes([0, 0x11, 0xFF, 0, 1, 2])),
        "1.3.6.1.2.1.4.20.1.1.10.0.0.1": SnmpValue(64, "10.0.0.1"),
        "1.3.6.1.2.1.43.10.2.1.4.1.1": SnmpValue(65, 4294967295),
        "1.3.6.1.2.1.43.11.1.1.9.1.1": SnmpValue(2, -3),
        "1.3.6.1.4.1.1.1": SnmpValue(70, 2**40),
        "1.3.6.1.4.1.1.2": SnmpValue(4, b"a|b"),  # Trennzeichen im Text -> hex
    }
    path = tmp_path / "rec.snmprec"
    snmprec.dump(data, path, header=["Test"])
    assert snmprec.load(path) == data


def test_dump_sorts_numerically(tmp_path):
    data = {
        "1.3.6.1.10": SnmpValue(2, 1),
        "1.3.6.1.2": SnmpValue(2, 2),
    }
    path = tmp_path / "rec.snmprec"
    snmprec.dump(data, path)
    lines = [line for line in path.read_text().splitlines() if not line.startswith("#")]
    assert lines[0].startswith("1.3.6.1.2|")


def test_parse_ignores_comments_and_blank_lines():
    assert snmprec.parse_line("# Kommentar") is None
    assert snmprec.parse_line("   ") is None


async def test_recorded_source_get_and_walk(color_fixture):
    source = snmprec.RecordedSource.from_file(color_fixture)
    values = await source.get(["1.3.6.1.2.1.1.5.0", "1.3.6.1.2.1.1.99.0"])
    assert values["1.3.6.1.2.1.1.5.0"].value == b"PRN-TEST-01"
    assert values["1.3.6.1.2.1.1.99.0"] is None
    walked = await source.walk("1.3.6.1.2.1.43.12.1.1.4")
    assert list(walked) == [f"1.3.6.1.2.1.43.12.1.1.4.1.{i}" for i in range(1, 5)]
    # walk darf nicht auf benachbarte Zweige übergreifen (…1.1.4 vs …1.1.40)
    assert all(not oid.startswith("1.3.6.1.2.1.43.12.1.1.40") for oid in walked)
