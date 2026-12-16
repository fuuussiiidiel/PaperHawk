"""Eigene CA: Erzeugung, Serverzertifikat für HTTPS, weitere Zertifikate, Rechte."""

from cryptography.x509.verification import DNSName, PolicyBuilder, Store
from fastapi.testclient import TestClient

from paperhawk.pki import ca as pki
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def test_ca_is_created_and_downloadable(env):  # noqa: F811
    client, _, _ = env
    state = client.get("/api/pki").json()
    assert state["ca"]["kind"] == "ca" and state["ca"]["days_left"] >= 3640
    assert state["ca"]["common_name"].startswith("PaperHawk Root CA")
    pem = client.get("/api/pki/ca.pem").text
    assert pki.fingerprint(pki.load_cert(pem)) == state["ca"]["fingerprint"]
    # derselbe Fingerabdruck auch über die öffentliche Sammler-Adresse
    assert (
        pki.fingerprint(pki.load_cert(TestClient(client.app).get("/api/collector/ca").text))
        == state["ca"]["fingerprint"]
    )


def test_https_certificate_lifecycle(env):  # noqa: F811
    client, _, _ = env
    r = client.put(
        "/api/pki/tls", json={"enabled": True, "hostnames": ["paperhawk.local", "192.168.1.5"]}, headers=H
    )
    assert r.status_code == 200, r.text
    first = r.json()["tls"]["certificate"]
    assert sorted(first["sans"]) == ["192.168.1.5", "paperhawk.local"] and first["days_left"] >= 390
    # gleiche Namen -> gleiches Zertifikat; andere Namen -> neues, altes ersetzt
    same = client.put(
        "/api/pki/tls", json={"enabled": True, "hostnames": ["192.168.1.5", "paperhawk.local"]}, headers=H
    ).json()
    assert same["tls"]["certificate"]["id"] == first["id"]
    changed = client.put(
        "/api/pki/tls", json={"enabled": True, "hostnames": ["printer-monitor.local"]}, headers=H
    ).json()
    assert changed["tls"]["certificate"]["id"] != first["id"]
    statuses = {c["id"]: c["status"] for c in changed["certificates"]}
    assert statuses[first["id"]] == "superseded"
    renewed = client.post("/api/pki/tls/renew", headers=H).json()
    assert renewed["tls"]["certificate"]["id"] != changed["tls"]["certificate"]["id"]
    # Kette gegen die eigene CA gültig
    ca = pki.load_cert(client.get("/api/pki/ca.pem").text)
    chain = client.get(f"/api/pki/certificates/{renewed['tls']['certificate']['id']}/cert.pem").text
    leaf = pki.load_cert(chain.split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n")
    verifier = PolicyBuilder().store(Store([ca])).build_server_verifier(DNSName("printer-monitor.local"))
    assert verifier.verify(leaf, [])
    # aktives HTTPS-Zertifikat lässt sich nicht einfach sperren
    assert (
        client.post(
            f"/api/pki/certificates/{renewed['tls']['certificate']['id']}/revoke", headers=H
        ).status_code
        == 409
    )


def test_issue_custom_certificate_key_only_once(env):  # noqa: F811
    client, _, _ = env
    r = client.post(
        "/api/pki/certificates",
        json={"common_name": "proxy", "names": ["proxy.example.lan"], "days": 365},
        headers=H,
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert "PRIVATE KEY" in data["key_pem"] and data["chain_pem"].count("BEGIN CERTIFICATE") == 2
    cert_id = data["certificate"]["id"]
    overview = client.get("/api/pki").text
    assert "PRIVATE KEY" not in overview  # Schlüssel wird nie wieder ausgegeben
    assert client.post(f"/api/pki/certificates/{cert_id}/revoke", headers=H).status_code == 200
    bad = client.post("/api/pki/certificates", json={"common_name": "x", "names": ["kein host!"]}, headers=H)
    assert bad.status_code == 422
    assert (
        client.post(
            "/api/pki/certificates", json={"common_name": "x", "names": ["a.lan"], "days": 9999}, headers=H
        ).status_code
        == 422
    )


def test_only_superadmin(env):  # noqa: F811
    client, _, _ = env
    client.post(
        "/api/users",
        json={"username": "admin-a", "password": "kennwort-a-123", "role": "admin", "customer_ids": [1]},
        headers=H,
    )
    other = TestClient(client.app)
    other.post("/api/auth/login", json={"username": "admin-a", "password": "kennwort-a-123"}, headers=H)
    assert other.get("/api/pki").status_code == 403
    assert other.put("/api/pki/tls", json={"enabled": False, "hostnames": []}, headers=H).status_code == 403
    assert other.get("/api/pki/ca.pem").status_code == 200  # CA-Zertifikat ist öffentlich unbedenklich


def test_ca_rotation_reaches_collectors_without_visit(env, color_fixture, tmp_path):  # noqa: F811
    import asyncio

    from paperhawk.collector.agent import Agent
    from paperhawk.collector.client import ServerClient, enroll

    client, _, _ = env
    client.put("/api/pki/tls", json={"enabled": True, "hostnames": ["paperhawk.lan"]}, headers=H)
    col = client.post("/api/collectors", json={"customer_id": 1, "name": "Pi"}, headers=H).json()
    http = TestClient(client.app)
    state = enroll(http, col["code"], None, "http://testserver")
    data = tmp_path / "pi"
    data.mkdir()
    (data / "ca.pem").write_text(http.get("/api/collector/ca").text)  # wie nach dem Koppeln mit Fingerabdruck
    agent = Agent(ServerClient(http, state.token), data, ca_file=data / "ca.pem")
    old_ca = client.get("/api/pki").json()["ca"]

    asyncio.run(agent.run_once())
    assert agent.reconnect is False  # Liste unverändert
    assert client.get("/api/pki").json()["rotation"]["collectors"][0]["ready"] is True

    # 1. neue CA (5 Jahre) – Sammler übernimmt beide automatisch
    rot = client.post("/api/pki/ca/rotate", json={"years": 5}, headers=H).json()["rotation"]
    assert rot["state"] == "prepared" and 1820 <= rot["pending"]["days_left"] <= 1830
    assert rot["collectors"][0]["ready"] is False
    asyncio.run(agent.run_once())
    assert agent.reconnect is True and (data / "ca.pem").read_text().count("BEGIN CERTIFICATE") == 2
    agent.client.config()  # nächster Abruf meldet den neuen Stand
    assert client.get("/api/pki").json()["rotation"]["collectors"][0]["ready"] is True
    assert client.post("/api/pki/ca/rotate", json={"years": 10}, headers=H).status_code == 409  # läuft schon

    # 2. umschalten: neue CA signiert, HTTPS-Zertifikat neu, alte CA noch vertraut
    switched = client.post("/api/pki/ca/switch", headers=H).json()
    assert switched["rotation"]["state"] == "switched"
    assert switched["ca"]["fingerprint"] == rot["pending"]["fingerprint"]
    assert switched["rotation"]["previous"]["fingerprint"] == old_ca["fingerprint"]
    new_ca = pki.load_cert(client.get("/api/pki/ca.pem").text)
    leaf = client.get(f"/api/pki/certificates/{switched['tls']['certificate']['id']}/cert.pem").text
    leaf_cert = pki.load_cert(leaf.split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n")
    PolicyBuilder().store(Store([new_ca])).build_server_verifier(DNSName("paperhawk.lan")).verify(
        leaf_cert, []
    )

    # 3. abschließen: nur noch die neue CA
    done = client.post("/api/pki/ca/finish", headers=H).json()
    assert done["rotation"]["state"] == "none"
    agent.reconnect = False
    asyncio.run(agent.run_once())
    assert (data / "ca.pem").read_text() == client.get("/api/pki/ca.pem").text

    # Abbrechen vor dem Umschalten
    client.post("/api/pki/ca/rotate", json={"years": 10}, headers=H)
    aborted = client.post("/api/pki/ca/abort", headers=H).json()
    assert (
        aborted["rotation"]["state"] == "none"
        and aborted["ca"]["fingerprint"] == switched["ca"]["fingerprint"]
    )
    assert client.post("/api/pki/ca/finish", headers=H).status_code == 409
    # Verlauf: ausgemusterte und verworfene CAs bleiben nachvollziehbar
    kinds = {(c["kind"], c["status"]) for c in aborted["certificates"]}
    assert {("ca", "retired"), ("ca", "discarded")} <= kinds


def test_system_reports_ca_lifetime_to_superadmin(env):  # noqa: F811
    client, _, _ = env
    info = client.get("/api/system").json()
    assert info["ca_rotation"] == "none" and info["ca_days_left"] > 3000  # 10 Jahre


def test_superseded_server_certificate_can_be_revoked(env):  # noqa: F811
    client, _, _ = env
    client.put("/api/pki/tls", json={"enabled": True, "hostnames": ["a.lan"]}, headers=H)
    client.post("/api/pki/tls/renew", headers=H)
    certs = client.get("/api/pki").json()["certificates"]
    old = next(c for c in certs if c["kind"] == "server" and c["status"] == "superseded")
    active = next(c for c in certs if c["kind"] == "server" and c["status"] == "active")
    assert client.post(f"/api/pki/certificates/{old['id']}/revoke", headers=H).status_code == 200
    assert client.post(f"/api/pki/certificates/{active['id']}/revoke", headers=H).status_code == 409
