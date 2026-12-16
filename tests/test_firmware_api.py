import hashlib

from tests.test_printers import H, env  # noqa: F401  (Fixture wiederverwenden)

MODEL = "Synthetic Color Laser CL-1000"  # Firmware 1.07 laut Fixture


def test_firmware_overview_and_status(env):  # noqa: F811
    client, _, _ = env
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H)
    client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.11"}, headers=H)  # Mono, ohne Firmware

    rows = {r["model"]: r for r in client.get("/api/firmware").json()}
    assert rows[MODEL]["printers"] == 1
    assert rows[MODEL]["vendor"] == "Brother"
    assert rows[MODEL]["target"] is None
    assert rows[MODEL]["installed"] == [{"version": "1.07", "count": 1, "status": "no_reference"}]

    body = {"model": MODEL, "version": "1.10", "released_on": "2026-10-01", "notes": "Sicherheitsupdate"}
    r = client.put("/api/firmware/targets", json=body, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["updated_by"] == "admin"

    row = {r["model"]: r for r in client.get("/api/firmware").json()}[MODEL]
    assert row["counts"] == {"outdated": 1}
    printer = [p for p in client.get("/api/printers").json() if p["host"] == "192.0.2.10"][0]
    assert printer["firmware_status"] == "outdated"
    assert printer["firmware_target"] == "1.10"

    # gleiche Version -> aktuell; Ändern über denselben Modellnamen
    client.put("/api/firmware/targets", json={**body, "version": "1.07"}, headers=H)
    assert client.get(f"/api/printers/{printer['id']}").json()["firmware_status"] == "current"

    # Referenz für ein Modell, das (noch) nicht im Bestand ist
    client.put("/api/firmware/targets", json={"model": "Zukunftsdrucker X", "version": "1"}, headers=H)
    assert {r["model"]: r for r in client.get("/api/firmware").json()}["Zukunftsdrucker X"]["printers"] == 0


def test_firmware_file_upload_download_delete(env, tmp_path):  # noqa: F811
    client, _, _ = env
    target = client.put("/api/firmware/targets", json={"model": MODEL, "version": "1.10"}, headers=H).json()
    content = b"MZ" + b"\x00" * 300_000
    r = client.post(
        f"/api/firmware/targets/{target['id']}/file",
        files={"file": ("../../böse name.exe", content, "application/octet-stream")},
        headers=H,
    )
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["file_name"] == "b_se name.exe"  # Pfadanteile entfernt, Sonderzeichen ersetzt
    assert info["file_size"] == len(content)
    assert info["file_sha256"] == hashlib.sha256(content).hexdigest()

    download = client.get(f"/api/firmware/targets/{target['id']}/file")
    assert download.status_code == 200
    assert download.content == content

    assert client.delete(f"/api/firmware/targets/{target['id']}/file", headers=H).json()["file_name"] is None
    assert client.get(f"/api/firmware/targets/{target['id']}/file").status_code == 404
    assert client.delete(f"/api/firmware/targets/{target['id']}", headers=H).status_code == 204


def test_firmware_permissions(env):  # noqa: F811
    client, _, _ = env
    target = client.put("/api/firmware/targets", json={"model": MODEL, "version": "1.10"}, headers=H).json()
    client.post(
        "/api/users",
        json={"username": "leser", "password": "leser-kennwort", "all_customers": True},
        headers=H,
    )
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert client.get("/api/firmware").status_code == 200  # ansehen ja
    assert (
        client.put("/api/firmware/targets", json={"model": MODEL, "version": "2"}, headers=H).status_code
        == 403
    )
    assert client.get(f"/api/firmware/targets/{target['id']}/file").status_code == 403
    files = {"file": ("x.bin", b"x", "application/octet-stream")}
    assert (
        client.post(f"/api/firmware/targets/{target['id']}/file", files=files, headers=H).status_code == 403
    )
