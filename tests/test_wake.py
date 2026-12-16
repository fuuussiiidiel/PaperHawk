"""Energiesparmodus: anklopfen, aufwecken, keine Ausfall-Meldung für schlafende Drucker."""

import asyncio

from paperhawk.poller.wake import knock as real_knock
from tests.test_notifications import _set, _setup
from tests.test_printers import H, _Offline, env  # noqa: F401  (Fixture)


def test_knock_detects_listening_and_refusing_hosts():
    async def run():
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            open_port = await real_knock("127.0.0.1", (port,), timeout=1)
        closed = await real_knock("127.0.0.1", (port,), timeout=1)  # Server zu -> „Verbindung abgelehnt“
        return open_port, closed

    assert asyncio.run(run()) == (True, True)  # in beiden Fällen lebt das Gerät


def _knocker(answer: bool, calls: list):
    async def knock(host: str) -> bool:
        calls.append(host)
        return answer

    return knock


def test_sleeping_printer_is_woken_and_not_reported(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sender, pid, data = _setup(client, sources, color_fixture)
    poller = client.app.state.poller
    calls: list[str] = []
    poller.knocker = _knocker(True, calls)

    # Gerät schläft: SNMP schweigt, auf das Anklopfen reagiert es -> „Energiesparmodus“
    sources["192.0.2.10"] = _Offline
    for _ in range(5):
        client.post(f"/api/printers/{pid}/poll", headers=H)
    p = client.get(f"/api/printers/{pid}").json()
    assert p["state"] == "sleeping"
    assert calls == ["192.0.2.10"] * 5
    assert client.get("/api/notifications/events").json() == []  # keine Mail

    # wacht durch das Anklopfen auf: zweite Abfrage liefert Werte
    woke = {"n": 0}

    def waking():
        woke["n"] += 1
        return _Offline() if woke["n"] == 1 else _set(sources, "x", data) or sources["x"]()

    sources["192.0.2.10"] = waking
    client.post(f"/api/printers/{pid}/poll", headers=H)
    p = client.get(f"/api/printers/{pid}").json()
    assert p["state"] != "sleeping" and p["state"] != "offline"
    assert client.get("/api/notifications/events").json() == []

    # wirklich ausgefallen (auch kein Anklopfen möglich) -> wie bisher nach 3 Abfragen gemeldet
    poller.knocker = _knocker(False, calls)
    sources["192.0.2.10"] = _Offline
    for _ in range(3):
        client.post(f"/api/printers/{pid}/poll", headers=H)
    assert [e["title"] for e in client.get("/api/notifications/events").json()] == [
        "Drucker nicht erreichbar"
    ]


def test_wake_can_be_switched_off(env, color_fixture):  # noqa: F811
    client, _, sources = env
    _, pid, _ = _setup(client, sources, color_fixture)
    poller = client.app.state.poller
    calls: list[str] = []
    poller.knocker = _knocker(True, calls)
    poller.config = poller.config.model_copy(update={"wake_printers": False})
    sources["192.0.2.10"] = _Offline
    client.post(f"/api/printers/{pid}/poll", headers=H)
    assert calls == [] and client.get(f"/api/printers/{pid}").json()["state"] == "offline"


def test_never_answered_snmp_is_offline_with_hint(env):  # noqa: F811
    """Antwortet im Netz, aber noch nie per SNMP: kein „Energiesparmodus“, sondern ein Einrichtungsproblem."""
    client, _, sources = env
    client.app.state.poller.knocker = _knocker(True, [])
    sources["192.0.2.99"] = _Offline
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.99"}, headers=H).json()["id"]
    client.post(f"/api/printers/{pid}/poll", headers=H)
    p = client.get(f"/api/printers/{pid}").json()
    assert p["state"] == "offline"
    assert any("noch nie per SNMP" in m for m in p["poll_messages"])
