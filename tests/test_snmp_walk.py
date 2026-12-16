"""SNMP-Rohwerte: Zweig auslesen – direkt durch den Server und über den Sammler, nur Oberadmin."""

import asyncio
import time

from fastapi.testclient import TestClient

from paperhawk.collector.agent import Agent
from paperhawk.collector.client import ServerClient, enroll
from paperhawk.snmp.snmprec import RecordedSource
from tests.test_collectors import _collector
from tests.test_customers import _login
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def _wait(client, job_id):
    for _ in range(50):
        job = client.get(f"/api/snmp-walks/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError(job)


def test_direct_walk_and_download(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sources["192.0.2.10"] = lambda: RecordedSource.from_file(color_fixture)
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]

    roots = [r["root"] for r in client.get(f"/api/printers/{pid}/snmp-roots").json()]
    assert "1.3.6.1.2.1.43" in roots and roots[-1] == "1.3.6.1"

    assert client.post(f"/api/printers/{pid}/snmp-walk", json={"root": "abc"}, headers=H).status_code == 422
    job = client.post(f"/api/printers/{pid}/snmp-walk", json={"root": ".1.3.6.1.2.1.43.11"}, headers=H).json()
    assert job["root"] == "1.3.6.1.2.1.43.11" and not job["via_collector"]
    done = _wait(client, job["id"])
    assert done["status"] == "done" and done["count"] > 10
    assert all(v[0].startswith("1.3.6.1.2.1.43.11.") for v in done["values"])
    oid, kind, text = next(v for v in done["values"] if v[0] == "1.3.6.1.2.1.43.11.1.1.6.1.1")
    assert kind == "Text" and text

    rec = client.get(f"/api/snmp-walks/{job['id']}/download").text
    assert "anonymisiert: ja" in rec and "1.3.6.1.2.1.43.11.1.1.6.1.1|4|" in rec


def test_walk_via_collector_and_permissions(env, color_fixture, tmp_path):  # noqa: F811
    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    pid = client.post(
        "/api/printers",
        json={"site_id": 1, "host": "192.168.178.20", "collector_id": col["collector"]["id"]},
        headers=H,
    ).json()["id"]
    job = client.post(f"/api/printers/{pid}/snmp-walk", json={"root": "1.3.6.1.2.1.1"}, headers=H).json()
    assert job["via_collector"] and job["status"] == "pending"

    http = TestClient(client.app)
    state = enroll(http, col["code"], None, "http://testserver")
    agent = Agent(
        ServerClient(http, state.token),
        tmp_path / "pi",
        source_factory=lambda *a, **k: RecordedSource.from_file(color_fixture),
    )
    asyncio.run(agent.run_once())
    done = client.get(f"/api/snmp-walks/{job['id']}").json()
    assert done["status"] == "done" and done["count"] >= 5
    assert {v[0] for v in done["values"]} >= {"1.3.6.1.2.1.1.1.0", "1.3.6.1.2.1.1.2.0"}
    assert agent.client.config()["walks"] == []  # nur einmal übergeben

    # nur Oberadmins (Rohwerte können Community-Namen u. Ä. enthalten)
    r = client.post(
        "/api/users",
        json={"username": "admin-k", "password": "kennwort-k-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    assert r.status_code == 201, r.text
    kunde = _login(client.app, "admin-k", "kennwort-k-123")  # Administrator des Kunden, kein Oberadmin
    assert kunde.get(f"/api/snmp-walks/{job['id']}").status_code == 403
    assert (
        kunde.post(f"/api/printers/{pid}/snmp-walk", json={"root": "1.3.6.1"}, headers=H).status_code == 403
    )


def test_timeout_keeps_partial_values():
    """Zeitlimit: die bis dahin gelesenen Werte bleiben erhalten (statt alles zu verwerfen)."""
    from paperhawk.snmp.client import walk_partial
    from paperhawk.snmp.source import SnmpValue

    class Slow:
        async def walk_into(self, root, into):
            for i in range(1000):
                into[f"{root}.{i}"] = SnmpValue(2, i)
                await asyncio.sleep(0.01)
            return into

    data, complete = asyncio.run(walk_partial(Slow(), "1.3.6.1", 0.2))
    assert not complete and 5 < len(data) < 1000
