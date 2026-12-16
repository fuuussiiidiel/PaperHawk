import json

from typer.testing import CliRunner

from paperhawk.cli import app

runner = CliRunner()


def test_probe_from_file(color_fixture):
    result = runner.invoke(app, ["probe", "192.0.2.10", "--from-file", str(color_fixture)])
    assert result.exit_code == 0, result.output
    assert "Brother" in result.output
    assert "SYNTH0001" in result.output
    assert "Black Toner" in result.output


def test_probe_json(color_fixture):
    result = runner.invoke(app, ["probe", "192.0.2.10", "-f", str(color_fixture), "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["profile_id"] == "brother"
    assert data["metrics"]["firmware"]["value"] == "1.07"


def test_profiles_list():
    result = runner.invoke(app, ["profiles", "list"])
    assert result.exit_code == 0, result.output
    for vendor in ("brother", "hp", "ricoh", "epson"):
        assert vendor in result.output


def test_profiles_check(tmp_path):
    good = tmp_path / "gut.yaml"
    good.write_text("id: gut\nname: Gut\nextends: generic-printer-mib\n", encoding="utf-8")
    bad = tmp_path / "schlecht.yaml"
    bad.write_text("id: schlecht\nname: S\nextends: gibtsnicht\n", encoding="utf-8")
    assert runner.invoke(app, ["profiles", "check", str(good)]).exit_code == 0
    result = runner.invoke(app, ["profiles", "check", str(good), str(bad)])
    assert result.exit_code == 1
    assert "gibtsnicht" in result.output


def test_profiles_show():
    result = runner.invoke(app, ["profiles", "show", "ricoh"])
    assert result.exit_code == 0
    assert "generic-printer-mib" in result.output


def test_walk_filename_and_header_contain_no_secrets(tmp_path, monkeypatch, color_fixture):
    """Regression: Seriennummer aus sysDescr darf weder im Dateinamen noch im Kopf stehen."""
    from paperhawk import cli
    from paperhawk.snmp import snmprec
    from paperhawk.snmp.source import SnmpValue

    data = snmprec.load(color_fixture)
    data["1.3.6.1.2.1.1.1.0"] = SnmpValue(4, b"HP ETHERNET MULTI-ENVIRONMENT,SN:SYNTH0001,PID:Test")

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.source = snmprec.RecordedSource(data)

        async def get(self, oids):
            return await self.source.get(oids)

        async def walk(self, root):
            return await self.source.walk(root)

        async def close(self):
            pass

    monkeypatch.setattr(cli, "PysnmpClient", FakeClient)
    monkeypatch.setenv("PAPERHAWK_RECORDINGS_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["walk", "192.0.2.10"])
    assert result.exit_code == 0, result.output
    files = list(tmp_path.glob("*.snmprec"))
    assert len(files) == 1
    assert "synth0001" not in files[0].name.lower()
    assert "SYNTH0001" not in files[0].read_text()
    assert files[0].name.startswith("synthetic-color-laser-cl-1000-")
