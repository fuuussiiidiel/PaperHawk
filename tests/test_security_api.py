from pathlib import Path

from paperhawk.snmp.snmprec import RecordedSource
from tests.test_printers import H, env  # noqa: F401

FIX = Path(__file__).parent / "fixtures"


def _setup(client, sources):
    # Drucker auf localhost: Portprüfungen laufen schnell und echt (alles geschlossen)
    sources["127.0.0.1"] = lambda: RecordedSource.from_file(FIX / "synthetic-color-laser.snmprec")
    values = client.get("/api/settings").json()["values"]
    client.put("/api/settings", json={**values, "security_timeout": 0.5}, headers=H)
    return client.post("/api/printers", json={"site_id": 1, "host": "127.0.0.1"}, headers=H).json()["id"]


def test_template_default_and_scan(env):  # noqa: F811
    client, _, sources = env
    pid = _setup(client, sources)
    assert client.get(f"/api/security/printers/{pid}").json()["source"] == "none"

    basis = client.post("/api/security/policies/template", headers=H).json()
    assert basis["name"] == "Basisschutz" and len(basis["rules"]) == 8
    assert client.post("/api/security/policies/template", headers=H).json()["name"] == "Basisschutz (2)"
    assert client.put("/api/security/default", json={"policy_id": basis["id"]}, headers=H).status_code == 204

    before = client.get(f"/api/security/printers/{pid}").json()
    assert before["source"] == "global" and before["policy_name"] == "Basisschutz"
    assert {r["status"] for r in before["results"]} == {"pending"}

    after = client.post(f"/api/security/scan/{pid}", headers=H).json()
    by_title = {r["title"]: r for r in after["results"]}
    assert by_title["FTP (Port 21) aus"]["status"] == "pass"
    assert by_title["Telnet (Port 23) aus"]["status"] == "pass"
    assert by_title["HTTPS (Port 443) an"]["status"] == "fail"  # localhost hat kein HTTPS
    assert by_title["HTTP aus oder Umleitung auf HTTPS"]["status"] == "pass"
    assert by_title["Firmware aktuell"]["status"] == "unknown"  # keine Referenz
    assert after["checked_at"] is not None
    assert after["results"][0]["status"] == "fail"  # Verstöße zuerst

    ov = client.get("/api/security/overview").json()
    assert ov["violating"] == 1 and ov["compliant"] == 0
    https = [r for r in ov["rules"] if r["title"] == "HTTPS (Port 443) an"][0]
    assert https["failing"] == [pid] and https["severity"] == "medium"
    assert 0 < ov["score"] < 100


def test_precedence_printer_site_global(env):  # noqa: F811
    client, _, sources = env
    pid = _setup(client, sources)
    mk = lambda name, rules: client.post(  # noqa: E731
        "/api/security/policies", json={"name": name, "rules": rules}, headers=H
    ).json()
    glob = mk("Global", [{"check": "port_closed", "params": {"port": 21, "service": "FTP"}}])
    site = mk(
        "Rathaus", [{"check": "port_closed", "params": {"port": 23, "service": "Telnet"}, "severity": "high"}]
    )
    own = mk(
        "Sonderfall", [{"check": "port_open", "params": {"port": 9100, "service": "RAW"}, "severity": "low"}]
    )
    client.put("/api/security/default", json={"policy_id": glob["id"]}, headers=H)

    src = lambda: client.get(f"/api/security/printers/{pid}").json()  # noqa: E731
    assert (src()["source"], src()["policy_name"]) == ("global", "Global")
    client.put("/api/security/assign", json={"target": "site", "id": 1, "policy_id": site["id"]}, headers=H)
    assert (src()["source"], src()["policy_name"]) == ("site", "Rathaus")
    client.put(
        "/api/security/assign", json={"target": "printer", "id": pid, "policy_id": own["id"]}, headers=H
    )
    assert (src()["source"], src()["policy_name"]) == ("printer", "Sonderfall")

    policies = {p["name"]: p for p in client.get("/api/security/policies").json()}
    assert (policies["Sonderfall"]["printers"], policies["Sonderfall"]["effective"]) == (1, 1)
    assert (policies["Rathaus"]["sites"], policies["Rathaus"]["effective"]) == (1, 0)
    assert policies["Global"]["is_default"] is True

    # Drucker-Zuordnung entfernen -> wieder Standort; Richtlinie löschen -> wieder global
    client.put("/api/security/assign", json={"target": "printer", "id": pid, "policy_id": None}, headers=H)
    assert src()["source"] == "site"
    assert client.delete(f"/api/security/policies/{site['id']}", headers=H).status_code == 204
    assert src()["source"] == "global"


def test_validation_and_permissions(env):  # noqa: F811
    client, _, _ = env
    bad = {"name": "x", "rules": [{"check": "port_closed", "params": {"port": 0}}]}
    r = client.post("/api/security/policies", json=bad, headers=H)
    assert r.status_code == 422 and "Regel 1" in r.json()["detail"]
    client.post("/api/security/policies", json={"name": "Doppelt"}, headers=H)
    assert client.post("/api/security/policies", json={"name": "doppelt"}, headers=H).status_code == 409
    assert len(client.get("/api/security/checks").json()) >= 7

    client.post(
        "/api/users",
        json={"username": "leser", "password": "leser-kennwort", "all_customers": True},
        headers=H,
    )
    client.post("/api/auth/logout", headers=H)
    client.post("/api/auth/login", json={"username": "leser", "password": "leser-kennwort"}, headers=H)
    assert client.get("/api/security/overview").status_code == 200  # ansehen ja
    assert client.post("/api/security/policies", json={"name": "y"}, headers=H).status_code == 403
    assert client.put("/api/security/default", json={"policy_id": None}, headers=H).status_code == 403
