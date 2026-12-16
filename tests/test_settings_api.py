from fastapi.testclient import TestClient

from paperhawk.web.app import create_app
from tests.test_printers import H, env  # noqa: F401


def test_defaults_change_apply_and_reset(env):  # noqa: F811
    client, db, _ = env
    data = client.get("/api/settings").json()
    assert data["values"] == data["defaults"]
    assert data["values"]["poll_interval_minutes"] == 5
    assert data["values"]["low_supply_percent"] == 15
    assert data["changed"] == []

    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    cyan = lambda p: {s["description"]: s for s in p["supplies"]}["Cyan Toner"]  # noqa: E731
    assert cyan(client.get(f"/api/printers/{pid}").json())["state"] == "low"  # 10 % <= 15 %

    new = {**data["values"], "poll_interval_minutes": 10, "low_supply_percent": 5, "snmp_timeout": 4.5}
    r = client.put("/api/settings", json=new, headers=H)
    assert r.status_code == 200, r.text
    assert set(r.json()["changed"]) == {"poll_interval_minutes", "low_supply_percent", "snmp_timeout"}

    poller = client.app.state.poller
    assert poller.config.interval_seconds == 600
    assert poller.probe_options == {"low_supply_percent": 5}
    assert client.app.state.runtime.snmp_options().timeout == 4.5
    assert client.get("/api/system").json()["poll_interval_seconds"] == 600  # aktiver Wert
    p = client.post(f"/api/printers/{pid}/poll", headers=H).json()
    assert cyan(p)["state"] == "ok"  # 10 % > 5 %
    assert "Cyan Toner niedrig (10 %)" not in p["state_reasons"]

    # bleibt nach Neustart erhalten
    app2 = create_app(client.app.state.settings, db, source_factory=client.app.state.test_factory)
    with TestClient(app2) as c2:
        assert c2.app.state.runtime.poll_interval_minutes == 10
        assert c2.app.state.poller.config.interval_seconds == 600

    assert client.delete("/api/settings", headers=H).status_code == 204
    assert client.get("/api/settings").json()["changed"] == []
    assert poller.config.interval_seconds == 300


def test_validation_and_permissions(env):  # noqa: F811
    client, _, _ = env
    values = client.get("/api/settings").json()["values"]
    assert (
        client.put("/api/settings", json={**values, "poll_interval_minutes": 0}, headers=H).status_code == 422
    )
    assert (
        client.put("/api/settings", json={**values, "low_supply_percent": 90}, headers=H).status_code == 422
    )
    assert client.put("/api/settings", json={**values, "unbekannt": 1}, headers=H).status_code == 422
    client.post(
        "/api/users",
        json={"username": "leser", "password": "leser-kennwort", "all_customers": True},
        headers=H,
    )
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert client.get("/api/settings").status_code == 403
