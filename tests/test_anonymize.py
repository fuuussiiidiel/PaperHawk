from paperhawk.snmp import snmprec
from paperhawk.snmp.anonymize import anonymize
from paperhawk.snmp.source import SnmpValue


def test_anonymize_fixture(color_fixture):
    data = snmprec.load(color_fixture)
    data["1.3.6.1.4.1.2435.9.9.0"] = SnmpValue(4, b"Serial: SYNTH0001 / Host PRN-TEST-01")
    data["1.3.6.1.4.1.2435.9.10.0"] = SnmpValue(4, b"MAC 02-00-00-00-00-01")
    data["1.3.6.1.4.1.2435.9.11.0"] = SnmpValue(64, "10.1.2.3")
    result = anonymize(data, host="10.1.2.3")

    assert result["1.3.6.1.2.1.1.5.0"].value == b"PRINTER-ANON"
    assert result["1.3.6.1.2.1.1.6.0"].value == b"Standort anonymisiert"
    assert result["1.3.6.1.2.1.43.5.1.1.17.1"].value == b"ANONSERIAL0001"
    assert result["1.3.6.1.2.1.47.1.1.1.1.11.1"].value == b"ANONSERIAL0001"
    assert result["1.3.6.1.2.1.2.2.1.6.2"].value == bytes([2, 0, 0, 0, 0, 1])
    # Wiederholungen in Hersteller-OIDs
    assert result["1.3.6.1.4.1.2435.9.9.0"].value == b"Serial: ANONSERIAL0001 / Host PRINTER-ANON"
    assert result["1.3.6.1.4.1.2435.9.11.0"].value.startswith("192.0.2.")
    # Tabellen mit IP-Adressen in der OID werden entfernt
    assert not any(oid.startswith("1.3.6.1.2.1.4.20.") for oid in result)
    # Messwerte bleiben unverändert
    assert result["1.3.6.1.2.1.43.11.1.1.9.1.1"] == data["1.3.6.1.2.1.43.11.1.1.9.1.1"]
    # Original unverändert
    assert data["1.3.6.1.2.1.1.5.0"].value == b"PRN-TEST-01"


def test_anonymize_real_mac():
    data = {
        "1.3.6.1.2.1.2.2.1.6.1": SnmpValue(4, bytes([0x00, 0x80, 0x77, 0xAA, 0xBB, 0xCC])),
        "1.3.6.1.4.1.1.1.0": SnmpValue(4, b"mac=00:80:77:aa:bb:cc"),
    }
    result = anonymize(data)
    assert result["1.3.6.1.2.1.2.2.1.6.1"].value == bytes([2, 0, 0, 0, 0, 1])
    assert result["1.3.6.1.4.1.1.1.0"].value == b"mac=02:00:00:00:00:01"


def test_anonymize_contact_words_eui64_and_phone():
    mac = bytes([0x58, 0x20, 0xB1, 0x4E, 0x81, 0x32])
    data = {
        "1.3.6.1.2.1.1.4.0": SnmpValue(4, b"Erika Musterfrau"),
        "1.3.6.1.2.1.2.2.1.6.2": SnmpValue(4, mac),
        # HP-eigenes Feld mit Präfix 0x01 0x15 und nur dem Nachnamen
        "1.3.6.1.4.1.11.2.3.9.4.2.1.1.3.9.0": SnmpValue(4, b"\x01\x15Musterfrau"),
        "1.3.6.1.4.1.11.2.3.9.4.2.1.1.3.8.0": SnmpValue(4, b"\x01\x1505721999999"),
        "1.3.6.1.4.1.1.1.0": SnmpValue(4, bytes.fromhex("5a20b1fffe4e8132")),
        "1.3.6.1.2.1.4.30.1.3.2": SnmpValue(4, bytes.fromhex("5a20b1fffe4e8132")),
        "1.3.6.1.2.1.43.10.2.1.4.1.1": SnmpValue(65, 5004),
        "1.3.6.1.4.1.11.2.3.9.4.2.1.1.20.7.1.0": SnmpValue(4, b"\x01\x1520210408"),
    }
    result = anonymize(data)
    blob = b"".join(v.value for v in result.values() if isinstance(v.value, bytes))
    assert b"Musterfrau" not in blob
    assert b"57219" not in blob
    assert bytes.fromhex("5a20b1fffe4e8132") not in blob
    assert not any(oid.startswith("1.3.6.1.2.1.4.30.") for oid in result)
    # Firmware-Datumscode (8 Ziffern, ohne führende 0) bleibt erhalten
    assert result["1.3.6.1.4.1.11.2.3.9.4.2.1.1.20.7.1.0"].value == b"\x01\x1520210408"
    assert result["1.3.6.1.2.1.43.10.2.1.4.1.1"].value == 5004
