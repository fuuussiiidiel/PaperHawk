from paperhawk.profiles import ProfileRegistry, parse_profile

BASE = """
id: base
name: Basis
detect: {fallback: true}
metrics:
  a: {oid: 1.3.6.1.1.0}
  b: {oid: 1.3.6.1.2.0}
tables:
  t:
    label: Tabelle
    columns:
      x: {oid: 1.3.6.1.3}
      y: {oid: 1.3.6.1.4}
web_ui: {url: "http://{ip}/"}
plugins: [printer_mib]
"""
VENDOR = """
id: vendor
name: Hersteller
extends: base
priority: 50
detect:
  sysObjectID_prefix: ["1.3.6.1.4.1.9999"]
  sysDescr_contains: ["ACME"]
metrics:
  b: null
  c: {oid: 1.3.6.1.5.0}
tables:
  t:
    columns:
      y: null
      z: {oid: 1.3.6.1.6}
"""
MODEL = """
id: vendor-model
name: Modell
extends: vendor
priority: 60
detect:
  sysObjectID_prefix: ["1.3.6.1.4.1.9999.1.5"]
web_ui: {url: "https://{ip}/admin"}
"""


def _registry(*texts, plugins=("printer_mib",)):
    return ProfileRegistry.from_specs([parse_profile(t) for t in texts], known_plugins=plugins)


def test_inheritance_merges_and_removes():
    reg = _registry(BASE, VENDOR, MODEL)
    assert not reg.errors
    vendor = reg.get("vendor")
    assert set(vendor.metrics) == {"a", "c"}
    assert set(vendor.tables["t"].columns) == {"x", "z"}
    assert vendor.tables["t"].label == "Tabelle"
    assert vendor.web_ui.url == "http://{ip}/"
    assert vendor.plugins == ["printer_mib"]
    model = reg.get("vendor-model")
    assert model.chain == ["vendor-model", "vendor", "base"]
    assert model.web_ui.url == "https://{ip}/admin"
    assert set(model.metrics) == {"a", "c"}


def test_detection_ranking():
    reg = _registry(BASE, VENDOR, MODEL)
    assert reg.detect("1.3.6.1.4.1.9999.1.5.3", None).id == "vendor-model"
    assert reg.detect("1.3.6.1.4.1.9999.2", None).id == "vendor"
    assert reg.detect("1.3.6.1.4.1.1", "ACME Laser 9000").id == "vendor"
    assert reg.detect("1.3.6.1.4.1.1", "Irgendwas").id == "base"
    # Präfix darf nicht über Ziffern hinweg greifen (9999 != 99990)
    assert reg.detect("1.3.6.1.4.1.99990.1", None).id == "base"


def test_disabled_profile_is_ignored():
    reg = _registry(BASE, VENDOR + "\nenabled: false\n")
    assert reg.detect("1.3.6.1.4.1.9999.2", None).id == "base"


def test_missing_parent_and_cycles_are_reported_not_fatal():
    reg = _registry(
        BASE,
        "id: orphan\nname: O\nextends: gibtsnicht",
        "id: c1\nname: C1\nextends: c2",
        "id: c2\nname: C2\nextends: c1",
    )
    assert "base" in reg.profiles
    assert {"orphan", "c1", "c2"}.isdisjoint(reg.profiles)
    messages = " ".join(str(e) for e in reg.errors)
    assert "nicht gefunden" in messages
    assert "Zirkuläre Vererbung" in messages


def test_unknown_plugin_is_reported():
    reg = _registry("id: p\nname: P\nplugins: [gibtsnicht]")
    assert "p" not in reg.profiles
    assert "Unbekannte Plugins" in str(reg.errors[0])


def test_custom_overrides_builtin_and_broken_files_are_skipped(tmp_path):
    builtin = tmp_path / "builtin"
    custom = tmp_path / "custom"
    (builtin / "vendors").mkdir(parents=True)
    custom.mkdir()
    (builtin / "base.yaml").write_text(BASE, encoding="utf-8")
    (builtin / "vendors" / "vendor.yaml").write_text(VENDOR, encoding="utf-8")
    (custom / "vendor.yaml").write_text(VENDOR.replace("name: Hersteller", "name: Eigener"), encoding="utf-8")
    (custom / "kaputt.yaml").write_text("id: [", encoding="utf-8")
    (custom / "doppelt.yml").write_text(VENDOR.replace("name: Hersteller", "name: Doppelt"), encoding="utf-8")

    reg = ProfileRegistry.load(builtin, custom, known_plugins=["printer_mib"])
    vendor = reg.get("vendor")
    assert vendor.origin == "custom"
    assert vendor.name in ("Eigener", "Doppelt")
    sources = " ".join(e.source for e in reg.errors)
    assert "kaputt.yaml" in sources
    assert any("doppelt" in e.message for e in reg.errors)


def test_missing_directories_are_fine(tmp_path):
    reg = ProfileRegistry.load(tmp_path / "gibtsnicht", tmp_path / "auchnicht")
    assert reg.profiles == {}
    assert reg.errors == []
