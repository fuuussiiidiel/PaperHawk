"""Sammler: Kopplung, Auftrag, Lieferung, Mandantentrennung bei überlappenden Netzen."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from paperhawk.collector.agent import Agent
from paperhawk.collector.client import CollectorError, Revoked, ServerClient, check_server_url, enroll
from paperhawk.snmp.snmprec import RecordedSource
from tests.test_printers import H, _Offline, env  # noqa: F401  (Fixture)

FRITZ = "192.168.178.20"


def _collector(client, customer_id, site_id, name):
    r = client.post(
        "/api/collectors", json={"customer_id": customer_id, "site_id": site_id, "name": name}, headers=H
    )
    assert r.status_code == 201, r.text
    return r.json()


def _agent(app, code, data_file, tmp_path, name):
    http = TestClient(app)  # eigene Verbindung, ohne Sitzung eines Benutzers
    state = enroll(http, code, None, "http://testserver")
    factory = lambda host, credentials=None, port=None: (  # noqa: E731
        RecordedSource.from_file(data_file) if host == FRITZ else _Offline()
    )
    return Agent(ServerClient(http, state.token), tmp_path / name, source_factory=factory), state


def test_overlapping_networks_are_kept_apart(env, color_fixture, mono_fixture, tmp_path):  # noqa: F811
    client, _, sources = env
    app = client.app
    b = client.post("/api/customers", json={"name": "Kita B"}, headers=H).json()["id"]
    site_b = client.post(
        "/api/sites", json={"customer_id": b, "city": "B", "building": "Kita"}, headers=H
    ).json()["id"]
    col_a = _collector(client, 1, 1, "Pi Rathaus")
    col_b = _collector(client, b, site_b, "Pi Kita")
    assert col_a["collector"]["status"] == "pending" and len(col_a["code"]) == 14

    # gleiche Fritzbox-Adresse bei zwei Kunden, jeweils über den eigenen Sammler
    pa = client.post(
        "/api/printers",
        json={"site_id": 1, "host": FRITZ, "collector_id": col_a["collector"]["id"]},
        headers=H,
    ).json()
    pb = client.post(
        "/api/printers",
        json={"site_id": site_b, "host": FRITZ, "collector_id": col_b["collector"]["id"]},
        headers=H,
    ).json()
    assert (
        pa["collector"]["name"] == "Pi Rathaus" and pa["state"] == "unknown"
    )  # Server fragt nicht selbst ab

    agent_a, _ = _agent(app, col_a["code"], color_fixture, tmp_path, "a")
    agent_b, _ = _agent(app, col_b["code"], mono_fixture, tmp_path, "b")
    assert asyncio.run(agent_a.run_once())["polled"] == 1
    assert asyncio.run(agent_b.run_once())["polled"] == 1

    a = client.get(f"/api/printers/{pa['id']}").json()
    bb = client.get(f"/api/printers/{pb['id']}").json()
    assert (a["serial"], a["customer"]["id"]) == ("SYNTH0001", 1)
    assert (bb["serial"], bb["customer"]["id"]) == ("SYNTH0002", b)
    assert a["collector"]["online"] is True

    # der Server fragt Sammler-Drucker nie selbst ab (würde sonst ein anderes Netz treffen)
    asyncio.run(app.state.poller.poll_all())
    assert client.get(f"/api/printers/{pa['id']}").json()["serial"] == "SYNTH0001"
    assert client.get(f"/api/printers/{pa['id']}").json()["state"] != "offline"

    # Sammler B darf keine Werte für den Drucker von Kunde A liefern
    forged = {"printer_id": pa["id"], "result": {"host": FRITZ, "reachable": True}, "manual": False}
    with pytest.raises(CollectorError, match="abgewiesen"):
        agent_b.client.send([forged], [])
    # … und Sammler A keinen Wert mit fremder Adresse
    wrong_host = {"printer_id": pa["id"], "result": {"host": "10.9.9.9", "reachable": True}, "manual": False}
    with pytest.raises(CollectorError):
        agent_a.client.send([wrong_host], [])


def test_enrollment_rules_and_revocation(env, color_fixture, tmp_path):  # noqa: F811
    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    agent, _ = _agent(client.app, col["code"], color_fixture, tmp_path, "a")
    other = TestClient(client.app)
    with pytest.raises(CollectorError, match="ungültig"):
        enroll(other, col["code"], None, "http://testserver")  # Code nur einmal gültig
    with pytest.raises(CollectorError):
        enroll(other, "AAAA-BBBB-CCCC", None, "http://testserver")
    # neuer Kopplungscode macht den bisherigen Schlüssel ungültig
    fresh = client.post(f"/api/collectors/{col['collector']['id']}/pairing", headers=H).json()
    with pytest.raises(Revoked):
        agent.client.config()
    agent2, _ = _agent(client.app, fresh["code"], color_fixture, tmp_path, "b")
    assert agent2.client.config()["collector"]["name"] == "Pi"
    # sperren
    client.post(f"/api/collectors/{col['collector']['id']}/revoke", headers=H)
    with pytest.raises(Revoked):
        agent2.client.config()
    assert check_server_url("https://x.example/") == "https://x.example"
    with pytest.raises(CollectorError):
        check_server_url("http://x.example")


def test_poll_now_and_discovery_via_collector(env, color_fixture, tmp_path):  # noqa: F811
    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    cid = col["collector"]["id"]
    agent, _ = _agent(client.app, col["code"], color_fixture, tmp_path, "a")
    rng = client.post(
        "/api/discovery/ranges",
        json={"customer_id": 1, "site_id": 1, "collector_id": cid, "network": "192.168.178.18-22"},
        headers=H,
    ).json()
    r = client.post(f"/api/discovery/ranges/{rng['id']}/scan", headers=H)
    assert "Sammler" in r.json()["detail"]
    assert asyncio.run(agent.run_once())["scans"] == 1
    found = client.get("/api/discovery/findings").json()
    assert [(f["host"], f["status"], f["serial"]) for f in found] == [(FRITZ, "new", "SYNTH0001")]
    # übernehmen -> Drucker läuft über denselben Sammler
    adopted = client.post("/api/discovery/findings/adopt", json={"ids": [found[0]["id"]]}, headers=H).json()
    pid = adopted["adopted"][0]["printer_id"]
    printer = client.get(f"/api/printers/{pid}").json()
    assert printer["collector"]["id"] == cid
    # „Jetzt abfragen“ geht an den Sammler
    client.post(f"/api/printers/{pid}/poll", headers=H)
    cfg = agent.client.config()
    assert cfg["poll_now"] == [pid] and cfg["printers"][0]["snmp"]["version"] == "2c"
    # Sammler mit Druckern lässt sich nicht löschen
    assert client.delete(f"/api/collectors/{cid}", headers=H).status_code == 409


def test_only_superadmin_manages_collectors(env):  # noqa: F811
    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    client.post(
        "/api/users",
        json={"username": "admin-a", "password": "kennwort-a-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    admin = TestClient(client.app)
    admin.post("/api/auth/login", json={"username": "admin-a", "password": "kennwort-a-123"}, headers=H)
    listed = admin.get("/api/collectors").json()
    assert [c["name"] for c in listed] == ["Pi"] and listed[0]["last_ip"] is None  # nur Grunddaten
    assert admin.post("/api/collectors", json={"customer_id": 1, "name": "X"}, headers=H).status_code == 403
    assert admin.post(f"/api/collectors/{col['collector']['id']}/revoke", headers=H).status_code == 403


def test_global_server_address_moves_collectors_safely(env, color_fixture, tmp_path):  # noqa: F811
    client, _, _ = env
    put = lambda url: client.put("/api/collectors/settings", json={"server_url": url}, headers=H)  # noqa: E731

    # ohne Festlegung: aus HTTPS abgeleitet
    client.put("/api/pki/tls", json={"enabled": True, "hostnames": ["paperhawk.lan"]}, headers=H)
    s = client.get("/api/collectors/settings", headers=H).json()
    assert (s["server_url"], s["suggestion"], s["effective"]) == (
        None,
        "https://paperhawk.lan:8443",
        "https://paperhawk.lan:8443",
    )
    assert s["require_mtls"] is False

    for bad in ("http://paperhawk.example.org", "https://x.example.org/pfad", "ftp://x"):
        assert put(bad).status_code == 422
    assert put("https://drucker.example.org/").json()["effective"] == "https://drucker.example.org"

    col = _collector(client, 1, 1, "Pi")
    assert col["https_url"] == "https://drucker.example.org"  # Kopplungsbefehl nutzt sie

    http = TestClient(client.app)
    state = enroll(http, col["code"], None, "https://paperhawk.lan:8443")
    checked: list[str] = []

    def check(url, works):
        checked.append(url)
        return works

    # neue Adresse nicht erreichbar -> bleibt, meldet es, versucht nicht bei jeder Runde erneut
    agent = Agent(
        ServerClient(http, state.token, server_url=state.server),
        tmp_path / "pi",
        server=state.server,
        server_check=lambda url: check(url, False),
    )
    asyncio.run(agent.run_once())
    asyncio.run(agent.run_once())
    assert checked == ["https://drucker.example.org"] and agent.moved_to is None and not agent.reconnect
    rows = client.get("/api/collectors", headers=H).json()
    assert rows[0]["server_url"] == "https://paperhawk.lan:8443"  # gemeldete Adresse

    # erreichbar -> wechselt
    agent.server_check, agent._move_tried = (lambda url: check(url, True)), {}
    asyncio.run(agent.run_once())
    assert agent.moved_to == "https://drucker.example.org" and agent.reconnect

    # Festlegung entfernen -> wieder abgeleitet, Sammler werden nicht umgezogen
    assert put(None).json()["server_url"] is None
    assert ServerClient(http, state.token).config()["server_url"] is None


def test_security_checks_run_on_collector(env, color_fixture, tmp_path):  # noqa: F811
    """Sicherheitsprüfung vor Ort: Server schickt Regeln, Sammler prüft, Server übernimmt nur Status."""
    client, _, _ = env
    app = client.app
    values = client.get("/api/settings", headers=H).json()["values"]
    client.put("/api/settings", json={**values, "security_timeout": 0.5}, headers=H)
    basis = client.post("/api/security/policies/template", headers=H).json()
    client.put("/api/security/default", json={"policy_id": basis["id"]}, headers=H)

    col = _collector(client, 1, 1, "Pi")
    # Drucker „im Kundennetz“ = localhost des Sammlers: Portprüfungen laufen echt (alles zu)
    pid = client.post(
        "/api/printers",
        json={"site_id": 1, "host": "127.0.0.1", "collector_id": col["collector"]["id"]},
        headers=H,
    ).json()["id"]
    http = TestClient(app)
    state = enroll(http, col["code"], None, "http://testserver")
    agent = Agent(ServerClient(http, state.token), tmp_path / "pi", source_factory=lambda *a, **k: _Offline())

    # noch nie geprüft -> fällig, ohne Anforderung
    cfg = agent.client.config()
    assert [j["printer_id"] for j in cfg["security"]] == [pid]
    assert cfg["security"][0]["context"]["host"] == "127.0.0.1"

    summary = asyncio.run(agent.run_once())
    assert summary["security"] == 1
    sec = client.get(f"/api/security/printers/{pid}").json()
    by_title = {r["title"]: r for r in sec["results"]}
    assert by_title["Telnet (Port 23) aus"]["status"] == "pass"
    assert by_title["HTTPS (Port 443) an"]["status"] == "fail"
    assert sec["checked_at"] and sec["via_collector"] and not sec["requested"]
    assert agent.client.config()["security"] == []  # erledigt, nicht erneut fällig

    # „Jetzt prüfen“: Auftrag an den Sammler statt eigener Prüfung durch den Server
    requested = client.post(f"/api/security/scan/{pid}", headers=H).json()
    assert requested["requested"] is True
    assert [j["printer_id"] for j in agent.client.config()["security"]] == [pid]
    asyncio.run(agent.run_once())
    assert client.get(f"/api/security/printers/{pid}").json()["requested"] is False

    # Status ja, Titel/Prüfart nie vom Sammler; fremde Drucker und alte Richtlinien abgewiesen
    rule_id = basis["rules"][0]["id"]
    forged = {
        "printer_id": pid,
        "policy_id": basis["id"],
        "results": [{"rule_id": rule_id, "status": "pass"}],
    }
    agent.client.send([], [], "", [forged])
    titles = {r["rule_id"]: r["title"] for r in client.get(f"/api/security/printers/{pid}").json()["results"]}
    assert titles[rule_id] == basis["rules"][0]["title"]
    with pytest.raises(CollectorError, match="abgewiesen"):
        agent.client.send([], [], "", [{**forged, "printer_id": pid + 999}])
    stale = {**forged, "policy_id": basis["id"] + 999}
    assert agent.client.send([], [], "", [stale])["accepted"] == 0


def test_update_via_updater_service(env, tmp_path):  # noqa: F811
    """Knopf „Aktualisieren“: Server nennt seinen Stand, Sammler legt nur eine Anforderung ab,
    der Update-Dienst meldet das Ergebnis über version.json."""
    import json

    from paperhawk.buildinfo import RUNNING

    client, _, _ = env
    new, old = "a" * 40, "b" * 40
    RUNNING["commit"] = new
    try:
        col = _collector(client, 1, 1, "Pi")
        http = TestClient(client.app)
        state = enroll(http, col["code"], None, "http://testserver")
        data = tmp_path / "pi"
        data.mkdir()
        agent = Agent(ServerClient(http, state.token), data, source_factory=lambda *a, **k: _Offline())

        # ohne Update-Dienst: nicht aktualisierbar
        asyncio.run(agent.run_once())
        cid = col["collector"]["id"]
        assert client.post(f"/api/collectors/{cid}/update", headers=H).status_code == 409

        # Update-Dienst eingerichtet, alter Stand
        (data / "version.json").write_text(json.dumps({"commit": old, "updater": True, "result": None}))
        asyncio.run(agent.run_once())
        row = client.get("/api/collectors", headers=H).json()[0]
        assert row["updater"] and row["outdated"] is True and row["commit"] == old
        s = client.get("/api/collectors/settings", headers=H).json()
        assert (s["outdated"], s["with_updater"], s["server_commit"]) == (1, 1, new)

        assert client.post(f"/api/collectors/{cid}/update", headers=H).json()["update_pending"] is True
        asyncio.run(agent.run_once())
        assert (data / "update-request").read_text().strip() == new  # nur Anforderung, nichts ausgeführt

        # Update-Dienst hat aktualisiert und meldet das Ergebnis
        result = {"ok": True, "target": new, "message": "aktualisiert", "time": "2026-11-25T12:00:00"}
        (data / "version.json").write_text(json.dumps({"commit": new, "updater": True, "result": result}))
        (data / "update-request").unlink()
        asyncio.run(agent.run_once())
        row = client.get("/api/collectors", headers=H).json()[0]
        assert row["outdated"] is False and row["update_pending"] is False and row["update_result"]["ok"]
        assert not (data / "update-request").exists()  # kein erneuter Auftrag

        # „alle veralteten“: jetzt keiner mehr
        assert client.post("/api/collectors/update-outdated", headers=H).json()["requested"] == 0
    finally:
        RUNNING["commit"] = None


def test_auto_update_only_at_night(env):  # noqa: F811
    from datetime import datetime

    from paperhawk.collector.server import auto_update, save_auto_update
    from paperhawk.db.models import Collector

    client, _, _ = env
    col = _collector(client, 1, 1, "Pi")
    with client.app.state.db.transaction() as s:
        c = s.get(Collector, col["collector"]["id"])
        c.status, c.updater, c.commit = "active", True, "b" * 40
        assert auto_update(s, "a" * 40) == 0  # ausgeschaltet
        save_auto_update(s, True, "admin")
        day = datetime(2026, 11, 25, 14, 0).astimezone()
        night = datetime(2026, 11, 26, 2, 30).astimezone()
        assert auto_update(s, "a" * 40, day) == 0
        assert auto_update(s, "a" * 40, night) == 1 and c.update_target == "a" * 40
        assert auto_update(s, "a" * 40, night) == 0  # nicht gleich wieder
