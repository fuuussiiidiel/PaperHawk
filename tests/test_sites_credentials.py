import os
import stat
from pathlib import Path

from paperhawk.snmp.snmprec import RecordedSource
from tests.test_printers import H, _Offline, env  # noqa: F401

COLOR_MODEL = "Synthetic Color Laser CL-1000"


def _cred(client, **body):
    r = client.post("/api/credentials", json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- Standorte
def test_sites_crud_and_rules(env):  # noqa: F811
    client, _, _ = env
    assert client.post("/api/sites", json={"city": " ", "building": "Rathaus"}, headers=H).status_code == 422
    assert (
        client.post("/api/sites", json={"city": "Ort"}, headers=H).status_code == 422
    )  # Gebäude ist Pflicht
    r = client.post("/api/sites", json={"city": "teststadt", "building": "RATHAUS"}, headers=H)
    assert r.status_code == 409  # gibt es schon (Groß-/Kleinschreibung egal)
    site = client.post("/api/sites", json={"city": "Musterstadt", "building": "Bauhof"}, headers=H).json()
    assert site["label"] == "Musterstadt, Bauhof"

    client.post("/api/printers", json={"site_id": site["id"], "host": "192.0.2.10"}, headers=H)
    sites = {s["label"]: s for s in client.get("/api/sites").json()}
    assert sites["Musterstadt, Bauhof"]["printers"] == 1
    assert client.delete(f"/api/sites/{site['id']}", headers=H).status_code == 409  # noch in Verwendung

    r = client.patch(
        f"/api/sites/{site['id']}", json={"city": "Musterstadt", "building": "Bauhof Nord"}, headers=H
    )
    assert r.json()["label"] == "Musterstadt, Bauhof Nord"


def test_printer_requires_site(env):  # noqa: F811
    client, _, _ = env
    assert client.post("/api/printers", json={"host": "192.0.2.10"}, headers=H).status_code == 422
    r = client.post("/api/printers", json={"site_id": 99, "host": "192.0.2.10"}, headers=H)
    assert r.status_code == 422
    assert "Standort" in r.json()["detail"]


# ---------------------------------------------------------------- Zugangsdaten
def test_secrets_are_encrypted_and_never_returned(env):  # noqa: F811
    client, _, _ = env
    rule = _cred(
        client,
        kind="snmp",
        model=COLOR_MODEL,
        snmp={
            "version": "3",
            "user": "paperhawk",
            "auth_protocol": "SHA256",
            "auth_password": "auth-geheim-123",
            "priv_protocol": "AES",
            "priv_password": "priv-geheim-456",
        },
    )
    assert rule["summary"] == "SNMPv3 · paperhawk · authPriv (SHA-256/AES-128)"
    text = client.get("/api/credentials").text
    assert "geheim" not in text
    # in der Datenbank steht das Kennwort nur verschlüsselt (Rohwert der Spalte)
    from sqlalchemy import text

    with client.app.state.db.engine.connect() as conn:
        raw = " ".join(row[0] for row in conn.execute(text("SELECT secret FROM credential_rules")))
    assert "auth-geheim-123" not in raw and "priv-geheim-456" not in raw
    key = Path(client.app.state.settings.data_dir) / "secret.key"
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600

    # leeres Kennwort beim Bearbeiten = bisheriges behalten
    r = client.put(
        f"/api/credentials/{rule['id']}",
        json={
            "kind": "snmp",
            "model": COLOR_MODEL,
            "snmp": {"version": "3", "user": "paperhawk2", "auth_protocol": "SHA256", "priv_protocol": "AES"},
        },
        headers=H,
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == "SNMPv3 · paperhawk2 · authPriv (SHA-256/AES-128)"


def test_validation_and_unique_scope(env):  # noqa: F811
    client, _, _ = env
    r = client.post("/api/credentials", json={"kind": "snmp", "snmp": {"version": "2c"}}, headers=H)
    assert r.status_code == 422 and "Community" in r.json()["detail"]
    r = client.post(
        "/api/credentials",
        json={"kind": "snmp", "snmp": {"version": "3", "user": "x", "auth_password": "kurz"}},
        headers=H,
    )
    assert "8 Zeichen" in r.json()["detail"]
    # globale SNMP-Regel existiert schon (aus config.yaml) -> doppelt
    r = client.post(
        "/api/credentials", json={"kind": "snmp", "snmp": {"version": "2c", "community": "x"}}, headers=H
    )
    assert r.status_code == 409
    r = client.post(
        "/api/credentials", json={"kind": "web", "site_id": 1, "web": {"username": "admin"}}, headers=H
    )
    assert r.status_code == 422  # Kennwort fehlt


def test_precedence_printer_site_model_vendor_global(env):  # noqa: F811
    client, _, _ = env
    factory = client.app.state.test_factory
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]

    def used_community():
        factory.calls.clear()
        client.post(f"/api/printers/{pid}/poll", headers=H)
        return factory.calls[0][1].community.get_secret_value()

    def label():
        return client.get(f"/api/printers/{pid}").json()["snmp_access"]["label"]

    assert used_community() == "public" and label() == "global"
    _cred(client, kind="snmp", vendor="brother", snmp={"version": "2c", "community": "hersteller"})
    assert used_community() == "hersteller" and label() == "Hersteller brother"
    _cred(client, kind="snmp", model=COLOR_MODEL, snmp={"version": "2c", "community": "modell"})
    assert used_community() == "modell" and label() == f"Modell {COLOR_MODEL}"
    _cred(client, kind="snmp", site_id=1, snmp={"version": "1", "community": "standort"})
    assert used_community() == "standort" and label() == "Standort Teststadt, Rathaus"
    assert client.get(f"/api/printers/{pid}").json()["snmp_access"]["summary"] == "SNMPv1"
    _cred(
        client,
        kind="snmp",
        site_id=1,
        model=COLOR_MODEL,
        snmp={"version": "2c", "community": "standort-modell"},
    )
    assert used_community() == "standort-modell"

    # am Drucker überschreibt alles
    r = client.patch(
        f"/api/printers/{pid}", json={"snmp_override": {"version": "2c", "community": "drucker"}}, headers=H
    )
    assert r.json()["snmp_access"]["source"] == "printer"
    assert used_community() == "drucker"
    # Bearbeiten ohne Community behält die bisherige
    client.patch(f"/api/printers/{pid}", json={"snmp_override": {"version": "2c"}}, headers=H)
    assert used_community() == "drucker"
    # entfernen -> wieder Regel
    client.patch(f"/api/printers/{pid}", json={"snmp_override": None}, headers=H)
    assert used_community() == "standort-modell"

    counts = {c["scope"]: c["printers"] for c in client.get("/api/credentials").json()}
    assert counts[f"Standort Teststadt, Rathaus · Modell {COLOR_MODEL}"] == 1
    assert counts["global"] == 0


def test_web_credentials_site_and_printer(env):  # noqa: F811
    client, _, _ = env
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    _cred(
        client, kind="web", site_id=1, vendor="brother", web={"username": "admin", "password": "brother-pw"}
    )
    access = client.get(f"/api/printers/{pid}").json()["web_access"]
    assert access == {**access, "source": "rule", "label": "Standort Teststadt, Rathaus · Hersteller brother"}
    assert access["summary"] == "Benutzer admin"
    r = client.patch(
        f"/api/printers/{pid}", json={"web_override": {"username": "chef", "password": "x"}}, headers=H
    )
    assert r.json()["web_access"]["source"] == "printer"
    assert r.json()["web_access"]["username"] == "chef"
    assert "brother-pw" not in client.get(f"/api/printers/{pid}").text


def test_new_printer_tries_other_snmp_credentials(env, color_fixture):  # noqa: F811
    """Neuer Drucker antwortet nicht mit dem Standardzugang -> andere hinterlegte Zugänge probieren."""
    client, _, sources = env
    factory = client.app.state.test_factory
    original = factory.__wrapped__ if hasattr(factory, "__wrapped__") else None
    assert original is None

    def only_secret(host, credentials=None, port=None):
        community = getattr(credentials, "community", None)
        if community is not None and community.get_secret_value() == "geheim":
            return RecordedSource.from_file(color_fixture)
        return _Offline()

    client.app.state.poller.source_factory = only_secret
    client.post("/api/sites", json={"city": "Andere", "building": "Schule"}, headers=H)
    _cred(client, kind="snmp", site_id=2, snmp={"version": "2c", "community": "geheim"})
    p = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.77"}, headers=H).json()
    assert p["state"] == "warning"  # erreicht
    assert any("anderen SNMP-Zugang" in m for m in p["poll_messages"])


def test_snmpv3_context_for_hp_jetdirect(env):  # noqa: F811
    client, _, _ = env
    factory = client.app.state.test_factory
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    body = {
        "snmp_override": {
            "version": "3",
            "user": "snmp",
            "auth_protocol": "SHA",
            "auth_password": "passphrase-1",
            "priv_protocol": "AES",
            "priv_password": "passphrase-2",
            "context": "Jetdirect",
        }
    }
    detail = client.patch(f"/api/printers/{pid}", json=body, headers=H).json()
    assert detail["snmp_access"]["summary"] == "SNMPv3 · snmp · authPriv (SHA-1/AES-128) · Kontext Jetdirect"
    assert detail["snmp_access"]["context"] == "Jetdirect"
    factory.calls.clear()
    client.post(f"/api/printers/{pid}/poll", headers=H)
    credentials = factory.calls[0][1]
    assert credentials.context == "Jetdirect"
    assert credentials.auth_protocol == "SHA" and credentials.priv_protocol == "AES"


def test_vendor_rule_applies_without_known_profile(env):  # noqa: F811
    """Regression: Drucker ohne (mehr) bekanntes Profil, z. B. nach abgelehntem SNMPv3-Zugriff,
    bekommt Zugangsdaten nach Hersteller über Kennung bzw. Modellnamen – sonst Henne-Ei-Problem."""
    client, db, _ = env
    from paperhawk.db.models import Printer

    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    with db.transaction() as s:
        printer = s.get(Printer, pid)
        printer.profile_id = None  # wie nach dem alten Fehler
        printer.model = "HP Color LaserJet MFP M476dw"
        printer.last_result = {"errors": ["authorizationError"]}  # ohne Kennung
    rule = _cred(client, kind="snmp", vendor="hp", snmp={"version": "2c", "community": "hp-community"})
    assert {c["id"]: c["printers"] for c in client.get("/api/credentials").json()}[rule["id"]] == 1
    detail = client.get(f"/api/printers/{pid}").json()
    assert detail["snmp_access"]["label"] == "Hersteller hp"


def test_failed_poll_does_not_clear_profile(env):  # noqa: F811
    client, _, sources = env
    from paperhawk.snmp.snmprec import RecordedSource

    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    sources["192.0.2.10"] = lambda: RecordedSource({})  # antwortet, liefert aber nichts
    p = client.post(f"/api/printers/{pid}/poll", headers=H).json()
    assert p["profile_id"] == "brother"
    assert p["model"] == COLOR_MODEL


def test_snmp_port_per_printer(env):  # noqa: F811
    client, _, _ = env
    factory = client.app.state.test_factory
    p = client.post(
        "/api/printers", json={"site_id": 1, "host": "192.0.2.10", "snmp_port": 1161}, headers=H
    ).json()
    assert (p["snmp_port"], p["snmp_port_effective"]) == (1161, 1161)
    assert factory.calls[-1][2] == 1161
    factory.calls.clear()
    p = client.patch(f"/api/printers/{p['id']}", json={"snmp_port": None}, headers=H).json()
    assert (p["snmp_port"], p["snmp_port_effective"]) == (None, 161)
    assert factory.calls[-1][2] is None  # Standard
    assert client.patch(f"/api/printers/{p['id']}", json={"snmp_port": 70000}, headers=H).status_code == 422
