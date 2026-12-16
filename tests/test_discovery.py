"""Druckersuche: Bereiche, Erkennung, Abgleich mit Bestand, Übernehmen/Ignorieren, Rechte."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from paperhawk.discovery.networks import RangeError, targets
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpValue
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def test_targets_parsing():
    assert len(targets("192.168.1.0/24")) == 254
    assert targets("10.0.0.5-7") == ["10.0.0.5", "10.0.0.6", "10.0.0.7"]
    assert targets("10.0.0.0/30, 10.0.1.1", exclude="10.0.0.2") == ["10.0.0.1", "10.0.1.1"]
    for bad in ("10.0.0.0/16", "kein-netz", "10.0.0.9-1", ""):
        with pytest.raises(RangeError):
            targets(bad)


def _range(client, **kw):
    body = {"customer_id": 1, "site_id": 1, "name": "Rathaus", "network": "192.0.2.8-21", **kw}
    r = client.post("/api/discovery/ranges", json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_scan_finds_printers_and_matches_inventory(env):  # noqa: F811
    client, _, sources = env
    # ein Switch antwortet per SNMP, ist aber kein Drucker
    sources["192.0.2.20"] = lambda: RecordedSource(
        {
            "1.3.6.1.2.1.1.1.0": SnmpValue(4, b"Managed Switch"),
            "1.3.6.1.2.1.1.2.0": SnmpValue(6, "1.3.6.1.4.1.9.1"),
        }
    )
    known = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.11"}, headers=H).json()
    rng = _range(client)
    assert rng["addresses"] == 14

    summary = asyncio.run(client.app.state.discovery.run(rng["id"]))
    assert summary["scanned"] == 14 and summary["responded"] == 3 and summary["printers"] == 2
    assert (summary["new"], summary["known"]) == (1, 1)

    findings = {f["host"]: f for f in client.get("/api/discovery/findings").json()}
    assert set(findings) == {"192.0.2.10", "192.0.2.11"}
    new = findings["192.0.2.10"]
    assert new["status"] == "new"
    assert (new["vendor"], new["model"], new["serial"]) == (
        "Brother",
        "Synthetic Color Laser CL-1000",
        "SYNTH0001",
    )
    assert findings["192.0.2.11"]["status"] == "known"
    assert findings["192.0.2.11"]["printer_id"] == known["id"]
    ranges = client.get("/api/discovery/ranges").json()
    assert ranges[0]["last_result"]["new"] == 1 and ranges[0]["findings_new"] == 1

    # übernehmen -> Drucker angelegt und abgefragt; erneute Suche -> bekannt
    r = client.post("/api/discovery/findings/adopt", json={"ids": [new["id"]]}, headers=H)
    assert r.status_code == 200, r.text
    printer_id = r.json()["adopted"][0]["printer_id"]
    printer = client.get(f"/api/printers/{printer_id}").json()
    assert printer["site"]["id"] == 1 and printer["serial"] == "SYNTH0001"
    asyncio.run(client.app.state.discovery.run(rng["id"]))
    findings = {f["host"]: f for f in client.get("/api/discovery/findings").json()}
    assert findings["192.0.2.10"]["status"] == "known"


def test_ignore_survives_rescan(env):  # noqa: F811
    client, _, _ = env
    rng = _range(client, network="192.0.2.10")
    asyncio.run(client.app.state.discovery.run(rng["id"]))
    finding = client.get("/api/discovery/findings").json()[0]
    assert (
        client.post("/api/discovery/findings/ignore", json={"ids": [finding["id"]]}, headers=H).status_code
        == 204
    )
    asyncio.run(client.app.state.discovery.run(rng["id"]))
    assert client.get("/api/discovery/findings").json()[0]["status"] == "ignored"
    client.post("/api/discovery/findings/restore", json={"ids": [finding["id"]]}, headers=H)
    assert client.get("/api/discovery/findings").json()[0]["status"] == "new"


def test_validation_and_permissions(env):  # noqa: F811
    client, _, _ = env
    bad = client.post("/api/discovery/ranges", json={"customer_id": 1, "network": "10.0.0.0/16"}, headers=H)
    assert bad.status_code == 422 and "zu groß" in bad.json()["detail"]
    rng = _range(client)
    b = client.post("/api/customers", json={"name": "Kita B"}, headers=H).json()["id"]
    site_b = client.post(
        "/api/sites", json={"customer_id": b, "city": "B", "building": "Kita"}, headers=H
    ).json()["id"]
    # Standort eines anderen Kunden
    r = client.post(
        "/api/discovery/ranges",
        json={"customer_id": 1, "site_id": site_b, "network": "10.1.0.0/24"},
        headers=H,
    )
    assert r.status_code == 422
    # Kundenadmin von B: eigener Bereich ja, fremder nein
    client.post(
        "/api/users",
        json={"username": "admin-b", "password": "kennwort-b-123", "role": "admin", "customer_ids": [b]},
        headers=H,
    )
    other = TestClient(client.app)
    other.post("/api/auth/login", json={"username": "admin-b", "password": "kennwort-b-123"}, headers=H)
    assert other.get("/api/discovery/ranges").json() == []
    assert other.post(f"/api/discovery/ranges/{rng['id']}/scan", headers=H).status_code == 404
    # Mandantentrennung: über den Server nur in vom Oberadmin freigegebenen Netzen
    body = {"customer_id": b, "site_id": site_b, "network": "10.2.0.0/24"}
    denied = other.post("/api/discovery/ranges", json=body, headers=H)
    assert denied.status_code == 403 and "freigegeben" in denied.json()["detail"]
    assert client.patch(
        f"/api/customers/{b}", json={"name": "Kita B", "allowed_networks": ["10.2.0.0/16"]}, headers=H
    ).json()["allowed_networks"] == ["10.2.0.0/16"]
    own = other.post("/api/discovery/ranges", json=body, headers=H)
    assert own.status_code == 201
    outside = other.post("/api/discovery/ranges", json={**body, "network": "192.168.0.0/24"}, headers=H)
    assert outside.status_code == 403
    # Drucker genauso – über einen Sammler dagegen frei (der fragt im Kundennetz)
    assert (
        other.post("/api/printers", json={"site_id": site_b, "host": "192.168.0.5"}, headers=H).status_code
        == 403
    )
    assert (
        other.post("/api/printers", json={"site_id": site_b, "host": "10.2.3.4"}, headers=H).status_code
        == 201
    )
    assert (
        other.post(
            "/api/discovery/ranges", json={"customer_id": 1, "network": "10.3.0.0/24"}, headers=H
        ).status_code
        == 404
    )
    # Betrachter: kein Zugriff
    client.post(
        "/api/users",
        json={"username": "leser-b", "password": "kennwort-b-123", "customer_ids": [b]},
        headers=H,
    )
    viewer = TestClient(client.app)
    viewer.post("/api/auth/login", json={"username": "leser-b", "password": "kennwort-b-123"}, headers=H)
    assert viewer.get("/api/discovery/ranges").status_code == 403


def test_printer_found_again_under_new_address(env, color_fixture):  # noqa: F811
    """DHCP: Drucker antwortet unter der alten Adresse nicht mehr, taucht mit gleicher Seriennummer
    unter neuer Adresse auf -> Adresse wird übernommen, Meldung, sofort neu abgefragt."""
    from tests.test_printers import _Offline

    client, _, sources = env
    client.app.state.poller.after_commit = None
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    rng = _range(client, network="192.0.2.8-21")
    asyncio.run(client.app.state.discovery.run(rng["id"]))  # Bestand abgleichen

    # neue Adresse per DHCP: alt stumm, neu antwortet mit derselben Seriennummer
    sources["192.0.2.10"] = _Offline
    sources["192.0.2.15"] = lambda: RecordedSource.from_file(color_fixture)
    lost: list[int] = []
    client.app.state.poller.on_lost = lost.append
    for _ in range(3):
        client.post(f"/api/printers/{pid}/poll", headers=H)
    assert lost == [pid]  # nach 3 Fehlversuchen: Suche anstoßen
    with client.app.state.db.transaction() as s:  # „vor über einer Stunde gesucht“
        from paperhawk.db.models import DiscoveryRange

        s.get(DiscoveryRange, rng["id"]).last_run_at = None
    assert client.app.state.discovery.ranges_for_lost(pid) == [rng["id"]]

    summary = asyncio.run(client.app.state.discovery.run(rng["id"]))
    assert summary["moved"] == 1 and "moved_ids" not in summary
    printer = client.get(f"/api/printers/{pid}").json()
    assert printer["host"] == "192.0.2.15" and printer["state"] != "offline"  # gleich neu abgefragt
    events = client.get("/api/notifications/events").json()
    assert any(
        e["title"] == "Drucker unter neuer Adresse wiedergefunden" and "192.0.2.15" in e["detail"]
        for e in events
    )


def test_reachable_printer_is_not_moved(env, color_fixture):  # noqa: F811
    """Antwortet die alte Adresse noch (z. B. WLAN + LAN), bleibt alles, wie es ist."""
    client, _, sources = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    sources["192.0.2.15"] = lambda: RecordedSource.from_file(color_fixture)
    summary = asyncio.run(client.app.state.discovery.run(_range(client, network="192.0.2.8-21")["id"]))
    assert "moved" not in summary
    assert client.get(f"/api/printers/{pid}").json()["host"] == "192.0.2.10"
