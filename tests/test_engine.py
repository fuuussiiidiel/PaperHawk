from paperhawk.profiles.engine import probe
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpTimeout


async def test_probe_color_fixture(builtin_registry, color_fixture):
    result = await probe(RecordedSource.from_file(color_fixture), builtin_registry, "192.0.2.10")
    assert result.reachable
    assert result.errors == []
    assert result.profile_id == "brother"
    assert result.profile_chain == ["brother", "generic-printer-mib"]
    assert result.value("serial") == "SYNTH0001"
    assert result.value("model") == "Synthetic Color Laser CL-1000"
    assert result.value("firmware") == "1.07"  # erster nicht-leerer Wert
    assert result.value("mac") == "02:00:00:00:00:01"  # leere Loopback-MAC übersprungen
    assert result.value("page_count") == 123456
    assert result.value("uptime") == 90060
    assert result.value("printer_status") == "bereit"
    assert result.raw("printer_status") == 3
    assert result.value("error_state") == ["Toner fast leer"]
    assert result.value("overall_state") == "warning"
    assert result.web_ui_url == "http://192.0.2.10/"

    supplies = {row["description"]: row for row in result.tables["supplies"]}
    assert supplies["Black Toner"]["percent"] == 80
    assert supplies["Black Toner"]["color"] == "black"
    assert supplies["Black Toner"]["type"] == "Toner"
    assert supplies["Cyan Toner"]["state"] == "low"
    assert supplies["Magenta Toner"]["state"] == "some_remaining"
    assert supplies["Yellow Toner"]["state"] == "empty"
    assert supplies["Drum Unit"]["type"] == "Trommel"
    assert supplies["Drum Unit"]["color"] is None
    assert supplies["Waste Toner Box"]["class"] == "Auffangbehälter"
    assert supplies["Waste Toner Box"]["state"] == "unknown"


async def test_probe_mono_falls_back_to_generic(builtin_registry, mono_fixture):
    result = await probe(RecordedSource.from_file(mono_fixture), builtin_registry, "192.0.2.11")
    assert result.profile_id == "generic-printer-mib"
    assert result.value("firmware") is None  # keine ENTITY-MIB -> kein Wert, aber kein Fehler
    assert result.value("overall_state") == "ok"
    assert result.value("error_state") == []
    assert result.tables["supplies"][0]["percent"] == 80
    assert result.errors == []


async def test_forced_and_unknown_profile(builtin_registry, mono_fixture):
    source = RecordedSource.from_file(mono_fixture)
    forced = await probe(source, builtin_registry, "h", profile_id="ricoh")
    assert forced.profile_id == "ricoh"
    unknown = await probe(source, builtin_registry, "h", profile_id="gibtsnicht")
    assert unknown.profile_id is None
    assert "nicht gefunden" in unknown.errors[0]


class _OfflineSource:
    async def get(self, oids):
        raise SnmpTimeout("192.0.2.99: keine Antwort")

    async def walk(self, root):
        raise SnmpTimeout("192.0.2.99: keine Antwort")

    async def close(self):
        pass


async def test_offline_device(builtin_registry):
    result = await probe(_OfflineSource(), builtin_registry, "192.0.2.99")
    assert result.reachable is False
    assert "keine Antwort" in result.errors[0]
    assert result.duration_ms is not None


async def test_empty_agent_reports_no_identity(builtin_registry):
    result = await probe(RecordedSource({}), builtin_registry, "h")
    assert result.reachable
    assert result.profile_id == "generic-printer-mib"
    assert "weder sysObjectID noch sysDescr" in result.errors[0]


async def test_device_down_without_error_bits_is_sleeping(builtin_registry, mono_fixture):
    """HP im Energiesparmodus: hrDeviceStatus=down, aber keine Fehlerbits -> „Energiesparmodus“, keine
    Warnung; andere Warnungen (z. B. Toner) bleiben Warnungen."""
    from paperhawk.snmp import snmprec
    from paperhawk.snmp.source import SnmpValue

    data = snmprec.load(mono_fixture)
    data["1.3.6.1.2.1.25.3.2.1.5.1"] = SnmpValue(2, 5)
    result = await probe(RecordedSource(data), builtin_registry, "h")
    assert result.value("overall_state") == "sleeping" and result.raw("overall_state") == []

    max_cap = data["1.3.6.1.2.1.43.11.1.1.8.1.1"].value
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, max_cap // 20)  # Toner 5 %
    result = await probe(RecordedSource(data), builtin_registry, "h")
    assert result.value("overall_state") == "warning"  # Toner bleibt eine Warnung
    assert all("Energiesparmodus" not in r and "ausgefallen" not in r for r in result.raw("overall_state"))

    data["1.3.6.1.2.1.25.3.5.1.2.1"] = SnmpValue(4, bytes([0x04]))  # Papierstau
    result = await probe(RecordedSource(data), builtin_registry, "h")
    assert result.value("overall_state") == "error"
    assert result.raw("overall_state")[0] == "Papierstau"


async def test_low_supply_reason(builtin_registry, color_fixture):
    result = await probe(RecordedSource.from_file(color_fixture), builtin_registry, "h")
    reasons = result.raw("overall_state")
    assert "Cyan Toner niedrig (10 %)" in reasons
    assert "Yellow Toner leer" in reasons


def test_access_error_messages():
    from paperhawk.snmp.client import describe_access_error

    assert "Benutzer unbekannt" in describe_access_error("h", "Unknown USM user")
    assert "Auth-Kennwort" in describe_access_error("h", "Wrong SNMP PDU digest")
    assert "Priv-Kennwort" in describe_access_error(
        "h", "Ciphering services not available or ciphertext is broken"
    )
    assert "Kontextname unbekannt" in describe_access_error("h", "SNMP context now found")
    assert "Kontextname unbekannt" in describe_access_error("h", "1.3.6.1.6.3.12.1.5.0")  # Report-OID
    assert describe_access_error("h", "irgendwas anderes") is None
