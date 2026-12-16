import pytest

from paperhawk.config import load_settings
from paperhawk.snmp.credentials import SnmpV2c, SnmpV3


def test_defaults_without_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={})
    assert settings.snmp.community.get_secret_value() == "public"
    assert settings.data_dir == tmp_path / "data"
    assert settings.builtin_profiles_dir.name == "profiles"


def test_file_env_and_relative_paths(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        "snmp:\n  community: aus-datei\n  timeout: 5\nprofiles:\n  custom_dir: eigene\n", encoding="utf-8"
    )
    settings = load_settings(config, env={"PAPERHAWK_SNMP_COMMUNITY": "aus-env"})
    assert settings.snmp.community.get_secret_value() == "aus-env"
    assert settings.snmp.timeout == 5
    assert settings.profiles.custom_dir == tmp_path / "eigene"
    creds = settings.snmp.credentials("aus-cli")
    assert isinstance(creds, SnmpV2c)
    assert creds.community.get_secret_value() == "aus-cli"
    # Community taucht nicht in Ausgaben auf
    assert "aus-env" not in repr(settings)


def test_snmpv3(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text('snmp:\n  version: "3"\n  v3:\n    user: ph\n', encoding="utf-8")
    settings = load_settings(config, env={"PAPERHAWK_SNMP_AUTH_PASSWORD": "geheim123"})
    creds = settings.snmp.credentials()
    assert isinstance(creds, SnmpV3)
    assert creds.auth_password.get_secret_value() == "geheim123"


def test_missing_explicit_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "fehlt.yaml", env={})
