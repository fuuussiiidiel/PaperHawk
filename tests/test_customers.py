"""Mandantenfähigkeit: Kunden, Rollen, Sichtbarkeit und Rangfolge."""

from fastapi.testclient import TestClient

from paperhawk.credentials import resolve, snmp_candidates
from paperhawk.db.models import CredentialKind, Printer
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def _login(app, username, password):
    other = TestClient(app)
    r = other.post("/api/auth/login", json={"username": username, "password": password}, headers=H)
    assert r.status_code == 200, r.text
    return other


def _setup_two_customers(client):
    """Kunde 1 (Standard-Kunde, Standort 1 aus der Fixture) und Kunde 2 mit eigenem Standort."""
    b = client.post("/api/customers", json={"name": "Tochter B"}, headers=H)
    assert b.status_code == 201, b.text
    site_b = client.post(
        "/api/sites",
        json={"customer_id": b.json()["id"], "city": "Teststadt", "building": "Rathaus"},
        headers=H,
    )
    assert site_b.status_code == 201, site_b.text  # gleicher Standortname bei anderem Kunden erlaubt
    pa = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()
    pb = client.post("/api/printers", json={"site_id": site_b.json()["id"], "host": "192.0.2.10"}, headers=H)
    assert pb.status_code == 201, pb.text  # gleiche IP bei anderem Kunden erlaubt
    return b.json()["id"], site_b.json()["id"], pa["id"], pb.json()["id"]


def test_superadmin_sees_all_and_selection_narrows(env):  # noqa: F811
    client, _, _ = env
    cust_b, _, pa, pb = _setup_two_customers(client)
    assert {p["id"] for p in client.get("/api/printers").json()} == {pa, pb}
    narrowed = client.get("/api/printers", headers={"X-PaperHawk-Customer": str(cust_b)}).json()
    assert [p["id"] for p in narrowed] == [pb]
    assert narrowed[0]["customer"]["name"] == "Tochter B"
    # doppelte IP beim selben Kunden bleibt verboten
    r = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H)
    assert r.status_code == 409
    customers = client.get("/api/customers").json()
    assert [(c["name"], c["printers"]) for c in customers] == [("Standard-Kunde", 1), ("Tochter B", 1)]


def test_customer_admin_is_confined(env):  # noqa: F811
    client, _, _ = env
    cust_b, site_b, pa, pb = _setup_two_customers(client)
    r = client.post(
        "/api/users",
        json={"username": "admin-b", "password": "kennwort-b-123", "role": "admin", "customer_ids": [cust_b]},
        headers=H,
    )
    assert r.status_code == 201, r.text
    b = _login(client.app, "admin-b", "kennwort-b-123")

    # sieht nur Kunde B
    assert [c["id"] for c in b.get("/api/customers").json()] == [cust_b]
    assert [p["id"] for p in b.get("/api/printers").json()] == [pb]
    assert [s["id"] for s in b.get("/api/sites").json()] == [site_b]
    assert b.get(f"/api/printers/{pa}").status_code == 404
    assert b.get(f"/api/printers/{pa}/history").status_code == 404
    assert b.post(f"/api/printers/{pa}/poll", headers=H).status_code == 404
    assert b.get(f"/api/security/printers/{pa}").status_code == 404
    assert b.get("/api/customers", headers={"X-PaperHawk-Customer": "1"}).status_code == 200
    assert (
        b.get("/api/printers", headers={"X-PaperHawk-Customer": "1"}).json() == []
    )  # Auswahl erweitert nichts
    assert all(r["customer_id"] == cust_b for r in b.get("/api/supplies?all=true").json())
    assert {p["printer_id"] for p in b.get("/api/reports/pages").json()["printers"]} <= {pb}

    # verwaltet Kunde B ...
    assert b.patch(f"/api/printers/{pb}", json={"name": "B-Drucker"}, headers=H).status_code == 200
    site = b.post("/api/sites", json={"city": "Bdorf", "building": "Halle"}, headers=H)
    assert site.status_code == 201 and site.json()["customer_id"] == cust_b  # einziger Kunde -> automatisch
    # ... aber nicht Kunde A und keine gemeinsamen Daten
    assert b.patch(f"/api/printers/{pa}", json={"name": "x"}, headers=H).status_code == 404
    assert (
        b.post("/api/sites", json={"customer_id": 1, "city": "X", "building": "Y"}, headers=H).status_code
        == 404
    )
    assert b.post("/api/printers", json={"site_id": 1, "host": "192.0.2.99"}, headers=H).status_code == 422
    assert b.post("/api/customers", json={"name": "Neu"}, headers=H).status_code == 403
    assert b.get("/api/settings").status_code == 403
    assert b.get("/api/profiles").status_code == 403
    assert b.put("/api/firmware/targets", json={"model": "M", "version": "1"}, headers=H).status_code == 403
    assert b.put("/api/security/default", json={"policy_id": None}, headers=H).status_code == 403

    # Zugangsdaten: eigene ja, gemeinsame nur lesen (ohne Geheimnisse)
    snmp = {"version": "2c", "community": "kunde-b"}
    own = b.post("/api/credentials", json={"kind": "snmp", "customer_id": cust_b, "snmp": snmp}, headers=H)
    assert own.status_code == 201, own.text
    assert own.json()["scope"] == "Kunde Tochter B"
    assert (
        b.post("/api/credentials", json={"kind": "snmp", "vendor": "hp", "snmp": snmp}, headers=H).status_code
        == 403
    )
    rules = b.get("/api/credentials").json()
    shared = [r for r in rules if r["customer_id"] is None]
    assert shared and not shared[0]["editable"]
    assert b.delete(f"/api/credentials/{shared[0]['id']}", headers=H).status_code == 403
    assert all("community" not in str(r).lower() or "kunde-b" not in str(r) for r in rules)

    # Benutzer: nur eigene Kunden, keine Oberadmins
    users = [u["username"] for u in b.get("/api/users").json()]
    assert users == ["admin-b"]
    ok = {"username": "leser-b", "password": "kennwort-b-123", "customer_ids": [cust_b]}
    assert b.post("/api/users", json=ok, headers=H).status_code == 201
    assert (
        b.post("/api/users", json={**ok, "username": "x1", "customer_ids": [1]}, headers=H).status_code == 403
    )
    assert (
        b.post("/api/users", json={**ok, "username": "x2", "role": "superadmin"}, headers=H).status_code
        == 403
    )
    assert (
        b.post("/api/users", json={**ok, "username": "x3", "all_customers": True}, headers=H).status_code
        == 403
    )
    superadmin_id = client.get("/api/auth/me").json()["id"]
    assert b.patch(f"/api/users/{superadmin_id}", json={"display_name": "x"}, headers=H).status_code == 404


def test_viewer_of_customer_reads_only(env):  # noqa: F811
    client, _, _ = env
    cust_b, _, pa, pb = _setup_two_customers(client)
    client.post(
        "/api/users",
        json={"username": "leser-b", "password": "kennwort-b-123", "customer_ids": [cust_b]},
        headers=H,
    )
    v = _login(client.app, "leser-b", "kennwort-b-123")
    assert [p["id"] for p in v.get("/api/printers").json()] == [pb]
    assert v.post(f"/api/printers/{pb}/poll", headers=H).status_code == 200  # abfragen darf er
    assert v.patch(f"/api/printers/{pb}", json={"name": "x"}, headers=H).status_code == 403
    assert v.get("/api/users").status_code == 403
    assert v.get("/api/credentials").status_code == 403


def test_credential_precedence_with_customers(env):  # noqa: F811
    client, db, _ = env
    cust_b, site_b, pa, pb = _setup_two_customers(client)
    post = lambda **kw: client.post("/api/credentials", json={"kind": "snmp", **kw}, headers=H)  # noqa: E731
    assert post(customer_id=cust_b, snmp={"version": "2c", "community": "nur-b"}).status_code == 201
    assert (
        post(customer_id=1, vendor="brother", snmp={"version": "2c", "community": "a-brother"}).status_code
        == 201
    )
    app = client.app
    with db.session() as session:
        printer_a, printer_b = session.get(Printer, pa), session.get(Printer, pb)
        res = lambda p: resolve(  # noqa: E731
            session, app.state.secrets, p, CredentialKind.SNMP, app.state.registry, app.state.settings
        )
        assert res(printer_b).label == "Kunde Tochter B"
        assert res(printer_b).secret.community == "nur-b"
        assert res(printer_a).label == "Kunde Standard-Kunde · Hersteller brother"
        # Standort schlägt Kunde
        assert post(site_id=site_b, snmp={"version": "2c", "community": "standort-b"}).status_code == 201
        session.expire_all()
        assert res(session.get(Printer, pb)).secret.community == "standort-b"
        # Zugangsdaten von B werden nie bei Kunde A durchprobiert
        communities = {
            c.community for c in snmp_candidates(session, app.state.secrets, app.state.settings, 1)
        }
        assert "nur-b" not in communities and "standort-b" not in communities
        assert "a-brother" in communities


def test_security_policy_customer_level(env):  # noqa: F811
    client, _, _ = env
    cust_b, site_b, pa, pb = _setup_two_customers(client)
    shared = client.post("/api/security/policies/template", headers=H).json()
    client.put("/api/security/default", json={"policy_id": shared["id"]}, headers=H)
    own = client.post(
        "/api/security/policies", json={"customer_id": cust_b, "name": "Streng B", "rules": []}, headers=H
    )
    assert own.status_code == 201, own.text
    r = client.put(
        "/api/security/assign",
        json={"target": "customer", "id": cust_b, "policy_id": own.json()["id"]},
        headers=H,
    )
    assert r.status_code == 204
    assert client.get(f"/api/security/printers/{pb}").json()["source"] == "customer"
    assert client.get(f"/api/security/printers/{pa}").json()["source"] == "global"
    # Richtlinie von B darf nicht bei Kunde A verwendet werden
    r = client.put(
        "/api/security/assign", json={"target": "site", "id": 1, "policy_id": own.json()["id"]}, headers=H
    )
    assert r.status_code == 422
    # eigene Richtlinie darf nicht global werden
    assert (
        client.put("/api/security/default", json={"policy_id": own.json()["id"]}, headers=H).status_code
        == 422
    )


def test_customer_delete_rules(env):  # noqa: F811
    client, _, _ = env
    cust_b, site_b, _, pb = _setup_two_customers(client)
    assert client.delete(f"/api/customers/{cust_b}", headers=H).status_code == 409  # hat noch Standorte
    client.delete(f"/api/printers/{pb}", headers=H)
    client.delete(f"/api/sites/{site_b}", headers=H)
    assert client.delete(f"/api/customers/{cust_b}", headers=H).status_code == 204
    assert client.post("/api/customers", json={"name": "standard-kunde"}, headers=H).status_code == 409


def test_part_numbers_per_customer(env):  # noqa: F811
    """Kunden haben eigene Bestände: Bestellnummern je Kunde, gemeinsame Vorgabe als Rückfall."""
    client, _, _ = env
    cust_b, _, pa, pb = _setup_two_customers(client)
    model = client.get(f"/api/printers/{pa}").json()["model"]
    part = {"model": model, "supply": "Cyan Toner", "notes": ""}
    put = lambda c, body: c.put("/api/supplies/parts", json=body, headers=H)  # noqa: E731
    assert put(client, {**part, "part_number": "GEMEINSAM"}).status_code == 204
    assert put(client, {**part, "customer_id": 1, "part_number": "NUR-A"}).status_code == 204

    def cyan(c, printer_id):
        rows = c.get("/api/supplies?all=true").json()
        return next(
            (r["part_number"], r["part_source"])
            for r in rows
            if r["printer_id"] == printer_id and r["description"] == "Cyan Toner"
        )

    assert cyan(client, pa) == ("NUR-A", "customer")
    assert cyan(client, pb) == ("GEMEINSAM", "shared")

    client.post(
        "/api/users",
        json={"username": "admin-b", "password": "kennwort-b-123", "role": "admin", "customer_ids": [cust_b]},
        headers=H,
    )
    b = _login(client.app, "admin-b", "kennwort-b-123")
    assert put(b, {**part, "customer_id": cust_b, "part_number": "NUR-B"}).status_code == 204
    assert cyan(b, pb) == ("NUR-B", "customer")
    assert cyan(client, pa) == ("NUR-A", "customer")  # A unverändert
    assert put(b, {**part, "customer_id": 1, "part_number": "X"}).status_code == 404  # fremder Kunde
    assert put(b, {**part, "part_number": "X"}).status_code == 403  # gemeinsame Vorgabe
