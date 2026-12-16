"""E-Mail-Benachrichtigungen: nur Zustandswechsel, Empfängerebenen, gebündelter Versand, Rechte."""

import smtplib

from fastapi.testclient import TestClient

from paperhawk.notifications.mailer import MailConfig, MailItem, build_message
from paperhawk.snmp import snmprec
from paperhawk.snmp.snmprec import RecordedSource
from paperhawk.snmp.source import SnmpValue
from tests.test_printers import H, _Offline, env  # noqa: F401  (Fixture)

MAIL = {
    "enabled": True,
    "host": "smtp.example.org",
    "port": 587,
    "security": "starttls",
    "username": "paperhawk",
    "password": "geheim-123",
    "from_address": "paperhawk@example.org",
    "base_url": "https://paperhawk.example.org",
}


class FakeSender:
    def __init__(self):
        self.messages = []
        self.fail = None

    def __call__(self, config, password, messages):
        if self.fail:
            raise self.fail
        assert password == "geheim-123"
        self.messages.extend(messages)


def _setup(client, sources, color_fixture):
    sender = FakeSender()
    client.app.state.notifier.sender = sender
    client.app.state.poller.after_commit = None  # Versand im Test schrittweise per dispatch()
    assert client.put("/api/notifications/mail", json=MAIL, headers=H).status_code == 200
    pid = client.post(
        "/api/printers", json={"site_id": 1, "host": "192.0.2.10", "name": "Büro"}, headers=H
    ).json()["id"]
    add = lambda **kw: client.post("/api/notifications/recipients", json=kw, headers=H)  # noqa: E731
    assert add(scope="global", email="it@example.org", events=["supply_low", "offline"]).status_code == 201
    assert (
        add(scope="customer", customer_id=1, email="einkauf@example.org", events=["supply_low"]).status_code
        == 201
    )
    r = add(scope="printer", printer_id=pid, email="Mitarbeiter@example.org", events=["supply_low", "error"])
    assert r.status_code == 201, r.text
    assert (
        add(
            scope="customer", customer_id=1, email="nur-firmware@example.org", events=["firmware"]
        ).status_code
        == 201
    )
    data = snmprec.load(color_fixture)
    return sender, pid, data


def _set(sources, host, data):
    sources[host] = lambda: RecordedSource(data)


def test_only_state_changes_are_notified_and_bundled(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sender, pid, data = _setup(client, sources, color_fixture)
    poll = lambda: client.post(f"/api/printers/{pid}/poll", headers=H)  # noqa: E731

    # erste Abfrage beim Anlegen = Ist-Zustand (Cyan niedrig, Gelb leer) -> keine Meldung
    assert client.get("/api/notifications/events").json() == []

    # Schwarz fällt unter die Schwelle -> genau ein neues Ereignis
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, 150)  # 5 %
    _set(sources, "192.0.2.10", data)
    poll()
    poll()  # unverändert -> nichts Neues
    events = client.get("/api/notifications/events").json()
    assert [e["title"] for e in events] == ["Black Toner niedrig (5 %)"]
    assert sorted((d["email"] for d in events[0]["deliveries"]), key=str.lower) == [
        "einkauf@example.org",
        "it@example.org",
        "Mitarbeiter@example.org",
    ]
    assert {d["status"] for d in events[0]["deliveries"]} == {"pending"}

    # Versand: eine Mail je Adresse, mit Link
    assert client.app.state.notifier.dispatch() == 3
    assert len(sender.messages) == 3
    msg = sender.messages[0]
    assert msg["Subject"].startswith("PaperHawk: Black Toner niedrig (5 %) – Büro")
    assert f"https://paperhawk.example.org/drucker/{pid}" in msg.get_body(("plain",)).get_content()
    assert msg["Auto-Submitted"] == "auto-generated"
    assert client.app.state.notifier.dispatch() == 0  # nichts doppelt
    assert {d["status"] for d in client.get("/api/notifications/events").json()[0]["deliveries"]} == {"sent"}

    # Patrone gewechselt, später wieder niedrig -> erneute Meldung
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, 3000)
    poll()
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, 150)
    poll()
    assert [e["title"] for e in client.get("/api/notifications/events").json()].count(
        "Black Toner niedrig (5 %)"
    ) == 2


def test_offline_after_three_failures_and_recovery(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sender, pid, data = _setup(client, sources, color_fixture)
    sources["192.0.2.10"] = _Offline
    for _ in range(2):
        client.post(f"/api/printers/{pid}/poll", headers=H)
    assert client.get("/api/notifications/events").json() == []  # kurze Aussetzer werden nicht gemeldet
    client.post(f"/api/printers/{pid}/poll", headers=H)
    events = client.get("/api/notifications/events").json()
    assert [e["title"] for e in events] == ["Drucker nicht erreichbar"]
    assert [d["email"] for d in events[0]["deliveries"]] == [
        "it@example.org"
    ]  # nur wer „offline“ gewählt hat
    _set(sources, "192.0.2.10", data)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    assert client.get("/api/notifications/events").json()[0]["title"] == "Drucker wieder erreichbar"


def test_send_errors_are_retried_and_reported(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sender, pid, data = _setup(client, sources, color_fixture)
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, 150)
    _set(sources, "192.0.2.10", data)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    sender.fail = smtplib.SMTPAuthenticationError(535, b"auth failed")
    assert client.app.state.notifier.dispatch() == 0
    delivery = client.get("/api/notifications/events").json()[0]["deliveries"][0]
    assert delivery["status"] == "pending" and delivery["attempts"] == 1
    assert "Anmeldung am Smarthost abgelehnt" in delivery["error"]
    # Testmail meldet die Ursache im Klartext
    r = client.post("/api/notifications/mail/test", json={"to": "it@example.org"}, headers=H)
    assert r.status_code == 502 and "Anmeldung" in r.json()["detail"]
    sender.fail = None
    assert (
        client.post("/api/notifications/mail/test", json={"to": "it@example.org"}, headers=H).status_code
        == 200
    )


def test_mail_disabled_marks_skipped(env, color_fixture):  # noqa: F811
    client, _, sources = env
    sender, pid, data = _setup(client, sources, color_fixture)
    client.put("/api/notifications/mail", json={**MAIL, "enabled": False}, headers=H)
    data["1.3.6.1.2.1.43.11.1.1.9.1.1"] = SnmpValue(2, 150)
    _set(sources, "192.0.2.10", data)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    assert {d["status"] for d in client.get("/api/notifications/events").json()[0]["deliveries"]} == {
        "skipped"
    }
    assert sender.messages == []


def test_mail_settings_never_return_password(env):  # noqa: F811
    client, _, _ = env
    client.put("/api/notifications/mail", json=MAIL, headers=H)
    out = client.get("/api/notifications/mail").json()
    assert out["has_password"] is True and "password" not in out and "password_enc" not in out
    # leeres Kennwort behält das bisherige
    client.put("/api/notifications/mail", json={**MAIL, "password": None}, headers=H)
    assert client.get("/api/notifications/mail").json()["has_password"] is True


def test_permissions(env, color_fixture):  # noqa: F811
    client, _, sources = env
    _setup(client, sources, color_fixture)
    b = client.post("/api/customers", json={"name": "Kita B"}, headers=H).json()["id"]
    client.post(
        "/api/users",
        json={"username": "admin-b", "password": "kennwort-b-123", "role": "admin", "customer_ids": [b]},
        headers=H,
    )
    other = TestClient(client.app)
    other.post("/api/auth/login", json={"username": "admin-b", "password": "kennwort-b-123"}, headers=H)
    add = lambda **kw: other.post("/api/notifications/recipients", json=kw, headers=H)  # noqa: E731
    assert add(scope="global", email="x@example.org", events=["error"]).status_code == 403
    assert add(scope="customer", customer_id=1, email="x@example.org", events=["error"]).status_code == 404
    assert (
        add(scope="customer", customer_id=b, email="leitung@example.org", events=["error"]).status_code == 201
    )
    assert [r["email"] for r in other.get("/api/notifications/recipients").json()] == ["leitung@example.org"]
    assert other.get("/api/notifications/mail").status_code == 403
    assert other.put("/api/notifications/mail", json=MAIL, headers=H).status_code == 403
    assert other.get("/api/notifications/events").json() == []
    assert (
        add(scope="customer", customer_id=b, email="Leitung@example.org", events=["supply_low"]).status_code
        == 409
    )
    assert add(scope="customer", customer_id=b, email="kein-mail", events=["error"]).status_code == 422
    assert (
        add(scope="customer", customer_id=b, email="a@example.org", events=["gibtsnicht"]).status_code == 422
    )


def test_header_injection_is_neutralised():
    config = MailConfig(enabled=True, host="h", from_address="p@example.org")
    item = MailItem(
        title="Toner\r\nBcc: boese@example.org",
        detail="",
        printer="P",
        customer="",
        kind="x",
        link=None,
        when="jetzt",
    )
    msg = build_message(config, "a@example.org", [item])
    assert msg["Bcc"] is None
    assert "\n" not in msg["Subject"]


def test_firmware_update_notification(env, color_fixture):  # noqa: F811
    client, _, sources = env
    _setup(client, sources, color_fixture)
    pid = client.get("/api/printers").json()[0]["id"]
    model = client.get(f"/api/printers/{pid}").json()["model"]
    client.put("/api/firmware/targets", json={"model": model, "version": "9.99"}, headers=H)
    client.post(f"/api/printers/{pid}/poll", headers=H)
    events = client.get("/api/notifications/events").json()
    assert [(e["title"], e["detail"]) for e in events] == [
        ("Firmware-Update verfügbar", "Installiert 1.07, neueste Version 9.99.")
    ]
    assert [d["email"] for d in events[0]["deliveries"]] == ["nur-firmware@example.org"]


def test_collector_offline_and_back(env, tmp_path):  # noqa: F811
    from datetime import timedelta

    from paperhawk.collector.client import ServerClient, enroll
    from paperhawk.db.models import Collector, utcnow
    from tests.test_collectors import _collector

    client, _, _ = env
    client.app.state.notifier.sender = FakeSender()
    assert client.put("/api/notifications/mail", json=MAIL, headers=H).status_code == 200
    add = lambda **kw: client.post("/api/notifications/recipients", json=kw, headers=H)  # noqa: E731
    assert add(scope="global", email="it@example.org", events=["collector_offline"]).status_code == 201
    # am Drucker nicht wählbar (betrifft keinen Drucker)
    pid = client.post("/api/printers", json={"site_id": 1, "host": "192.0.2.10"}, headers=H).json()["id"]
    r = add(scope="printer", printer_id=pid, email="vorort@example.org", events=["collector_offline"])
    assert r.status_code == 422

    col = _collector(client, 1, 1, "Pi Kita")
    state = enroll(TestClient(client.app), col["code"], None, "http://testserver")
    notifier = client.app.state.notifier
    assert notifier.check_collectors() == 0  # gerade gemeldet
    with client.app.state.db.transaction() as s:
        s.get(Collector, col["collector"]["id"]).last_seen_at = utcnow() - timedelta(minutes=11)
    assert notifier.check_collectors() == 1
    assert notifier.check_collectors() == 0  # nur einmal je Ausfall
    events = client.get("/api/notifications/events").json()
    assert events[0]["title"] == "Sammler nicht erreichbar" and "Pi Kita" in events[0]["printer_label"]
    assert [d["email"] for d in events[0]["deliveries"]] == ["it@example.org"]

    ServerClient(TestClient(client.app), state.token).config()  # meldet sich wieder
    assert client.get("/api/notifications/events").json()[0]["title"] == "Sammler wieder erreichbar"
