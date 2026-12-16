"""Warnschwelle Verbrauchsmaterial: global (Oberadmin) › Kunde (Kundenadmin) › Drucker."""

import asyncio

from fastapi.testclient import TestClient

from paperhawk.collector.agent import Agent
from paperhawk.collector.client import ServerClient, enroll
from paperhawk.snmp.snmprec import RecordedSource
from tests.test_collectors import _collector
from tests.test_customers import _login
from tests.test_printers import H, env  # noqa: F401  (Fixture)

CYAN = "Cyan Toner"  # synthetische Aufzeichnung: Cyan 18 %, Gelb leer


def _state(client, pid, name=CYAN):
    p = client.get(f"/api/printers/{pid}").json()
    return next(s["state"] for s in p["supplies"] if s["description"] == name), p


def test_printer_over_customer_over_global(env):  # noqa: F811
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    supplies = client.get(f"/api/printers/{pid}").json()["supplies"]
    cyan = next(s for s in supplies if "Cyan" in (s["description"] or ""))
    name, pct = cyan["description"], cyan["percent"]

    state, p = _state(client, pid, name)
    assert (p["low_supply_effective"], p["low_supply_source"]) == (15, "global")
    assert state == ("low" if pct <= 15 else "ok")

    # Kunde: Schwelle über dem Füllstand -> „niedrig“
    r = client.put("/api/customers/1/settings", json={"low_supply_percent": pct + 5}, headers=H)
    assert r.status_code == 200 and r.json()["low_supply_percent"] == pct + 5
    client.post(f"/api/printers/{pid}/poll", headers=H)
    state, p = _state(client, pid, name)
    assert state == "low" and (p["low_supply_effective"], p["low_supply_source"]) == (pct + 5, "customer")

    # Drucker: eigene, niedrigere Schwelle gewinnt
    client.patch(f"/api/printers/{pid}", json={"low_supply_percent": max(1, pct - 5)}, headers=H)
    state, p = _state(client, pid, name)  # Änderung fragt sofort neu ab
    assert state == "ok" and p["low_supply_source"] == "printer"

    # zurück auf Vorgabe
    client.patch(f"/api/printers/{pid}", json={"low_supply_percent": None}, headers=H)
    client.put("/api/customers/1/settings", json={"low_supply_percent": None}, headers=H)
    assert _state(client, pid, name)[1]["low_supply_source"] == "global"
    assert (
        client.put("/api/customers/1/settings", json={"low_supply_percent": 80}, headers=H).status_code == 422
    )


def test_customer_admin_sets_own_threshold_only(env):  # noqa: F811
    client, _, _ = env
    b = client.post("/api/customers", json={"name": "Kita B"}, headers=H).json()["id"]
    client.post(
        "/api/users",
        json={"username": "admin-a", "password": "kennwort-a-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    admin = _login(client.app, "admin-a", "kennwort-a-123")
    assert (
        admin.put("/api/customers/1/settings", json={"low_supply_percent": 25}, headers=H).status_code == 200
    )
    assert (
        admin.put(f"/api/customers/{b}/settings", json={"low_supply_percent": 25}, headers=H).status_code
        == 404
    )
    assert admin.get("/api/customers/settings/defaults").json() == {"low_supply_percent": 15}


def test_collector_uses_printer_threshold(env, color_fixture, tmp_path):  # noqa: F811
    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    pid = client.post(
        "/api/printers",
        json={
            "site_id": 1,
            "host": "192.168.178.20",
            "collector_id": col["collector"]["id"],
            "low_supply_percent": 50,
        },
        headers=H,
    ).json()["id"]
    http = TestClient(client.app)
    state = enroll(http, col["code"], None, "http://testserver")
    agent = Agent(
        ServerClient(http, state.token),
        tmp_path / "pi",
        source_factory=lambda *a, **k: RecordedSource.from_file(color_fixture),
    )
    cfg = agent.client.config()
    assert cfg["printers"][0]["probe_options"] == {"low_supply_percent": 50}
    asyncio.run(agent.run_once())
    p = client.get(f"/api/printers/{pid}").json()
    low = [s for s in p["supplies"] if s["percent"] is not None and s["percent"] <= 50 and s["percent"] > 0]
    assert low and all(s["state"] == "low" for s in low)  # mit 50 % bewertet, nicht mit 15 %
