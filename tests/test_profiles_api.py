from pathlib import Path

from tests.test_printers import H, env  # noqa: F401

MODEL_PROFILE = """
id: brother-cl1000
name: Brother CL-1000 (Test)
extends: brother
priority: 60
detect:
  sysObjectID_prefix: ["1.3.6.1.4.1.2435.2.3.9"]
metrics:
  location_extra:
    label: Druckername
    oid: 1.3.6.1.2.1.43.5.1.1.16.1
"""


def _custom_dir(client) -> Path:
    return Path(client.app.state.settings.profiles.custom_dir)


def test_list_and_template(env):  # noqa: F811
    client, _, _ = env
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H)
    data = client.get("/api/profiles").json()
    by_id = {p["id"]: p for p in data["profiles"]}
    assert by_id["brother"]["origin"] == "builtin"
    assert by_id["brother"]["printers"] == 1
    assert by_id["generic-printer-mib"]["fallback"] is True
    assert data["errors"] == []
    assert "id: mein-profil" in client.get("/api/profiles/template").json()["yaml"]


def test_check_errors_and_preview(env):  # noqa: F811
    client, _, _ = env
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H)
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.11"}, headers=H)

    bad = client.post(
        "/api/profiles/check", json={"yaml": "id: x\nname: X\nextends: gibtsnicht"}, headers=H
    ).json()
    assert bad["ok"] is False
    assert "nicht gefunden" in bad["errors"][0]
    bad = client.post("/api/profiles/check", json={"yaml": "id: [kaputt"}, headers=H).json()
    assert bad["ok"] is False and "YAML" in bad["errors"][0]

    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.99"}, headers=H)  # offline, ohne Profil
    ok = client.post("/api/profiles/check", json={"yaml": MODEL_PROFILE}, headers=H).json()
    assert ok["loses"] == []  # Regression: Drucker ohne Profil "verliert" ein neues Profil nicht
    assert ok["ok"] is True
    assert ok["chain"] == ["brother-cl1000", "brother", "generic-printer-mib"]
    assert [m["host"] for m in ok["matches"]] == ["192.0.2.10"]  # nur der Brother, nicht der Mono


def test_test_draft_against_printer(env):  # noqa: F811
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    r = client.post("/api/profiles/test", json={"yaml": MODEL_PROFILE, "printer_id": pid}, headers=H)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["profile_id"] == "brother-cl1000"
    assert result["metrics"]["location_extra"]["value"] == "CL-1000 Rathaus"
    assert not (_custom_dir(client) / "brother-cl1000.yaml").exists()  # Entwurf wird nicht gespeichert


def test_create_edit_delete_custom(env):  # noqa: F811
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    r = client.post("/api/profiles", json={"yaml": MODEL_PROFILE}, headers=H)
    assert r.status_code == 201, r.text
    assert (_custom_dir(client) / "brother-cl1000.yaml").is_file()
    assert client.post("/api/profiles", json={"yaml": MODEL_PROFILE}, headers=H).status_code == 409

    # bei der nächsten Abfrage gilt das neue Profil
    assert client.post(f"/api/printers/{pid}/poll", headers=H).json()["profile_id"] == "brother-cl1000"

    detail = client.get("/api/profiles/brother-cl1000").json()
    assert detail["editable"] is True and detail["origin"] == "custom"
    edited = detail["yaml"].replace("priority: 60", "priority: 70")
    assert client.put("/api/profiles/brother-cl1000", json={"yaml": edited}, headers=H).status_code == 200
    assert client.app.state.registry.get("brother-cl1000").priority == 70

    # ungültige Änderung wird nicht gespeichert
    r = client.put(
        "/api/profiles/brother-cl1000", json={"yaml": "id: brother-cl1000\nname: X\nextends: weg"}, headers=H
    )
    assert r.status_code == 422
    assert client.app.state.registry.get("brother-cl1000").priority == 70

    assert client.delete("/api/profiles/brother-cl1000", headers=H).status_code == 204
    assert client.app.state.registry.get("brother-cl1000") is None


def test_override_builtin_and_restore(env):  # noqa: F811
    client, _, _ = env
    original = client.get("/api/profiles/epson").json()
    assert original["editable"] is False
    changed = original["yaml"].replace("name: Epson", "name: Epson (angepasst)")
    assert client.put("/api/profiles/epson", json={"yaml": changed}, headers=H).status_code == 200
    detail = client.get("/api/profiles/epson").json()
    assert detail["overrides_builtin"] is True
    assert client.app.state.registry.get("epson").name == "Epson (angepasst)"
    assert client.delete("/api/profiles/epson", headers=H).status_code == 204
    assert client.app.state.registry.get("epson").name == "Epson"  # wieder mitgeliefert
    assert client.delete("/api/profiles/epson", headers=H).status_code == 400  # Original nicht löschbar


def test_reload_after_file_change(env):  # noqa: F811
    client, _, _ = env
    custom = _custom_dir(client)
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "per-winscp.yaml").write_text(
        "id: per-winscp\nname: Per WinSCP\nextends: hp\n", encoding="utf-8"
    )
    (custom / "kaputt.yaml").write_text("id: [", encoding="utf-8")
    data = client.post("/api/profiles/reload", headers=H).json()
    assert "per-winscp" in {p["id"] for p in data["profiles"]}
    assert any("kaputt.yaml" in e["source"] for e in data["errors"])


def test_viewer_has_no_access(env):  # noqa: F811
    client, _, _ = env
    client.post(
        "/api/users",
        json={"username": "leser", "password": "leser-kennwort", "all_customers": True},
        headers=H,
    )
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert client.get("/api/profiles").status_code == 403
    assert client.post("/api/profiles", json={"yaml": MODEL_PROFILE}, headers=H).status_code == 403
