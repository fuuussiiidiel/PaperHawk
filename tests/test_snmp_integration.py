"""Ende-zu-Ende-Test über echtes UDP gegen den SNMP-Simulator snmpsim.

Wird übersprungen, wenn snmpsim nicht installiert ist (pip install -e ".[dev]").
"""

import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from paperhawk.profiles.engine import probe
from paperhawk.snmp import SnmpTimeout, snmprec
from paperhawk.snmp.client import PysnmpClient
from paperhawk.snmp.credentials import SnmpOptions, SnmpV1, SnmpV2c

SIMULATOR = shutil.which("snmpsim-command-responder")
pytestmark = pytest.mark.skipif(SIMULATOR is None, reason="snmpsim nicht installiert")


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def simulator():
    fixtures = Path(__file__).parent / "fixtures"
    # eigener Ordner unter /tmp, lesbar für den unprivilegierten Simulator-Benutzer
    base = Path(tempfile.mkdtemp(prefix="paperhawk-sim-", dir="/tmp"))
    data, cache = base / "data", base / "cache"
    data.mkdir()
    cache.mkdir()
    shutil.copy(fixtures / "synthetic-color-laser.snmprec", data / "public.snmprec")
    shutil.copy(fixtures / "synthetic-mono.snmprec", data / "mono.snmprec")
    for path in (base, data, cache, *data.iterdir()):
        path.chmod(0o777 if path == cache else 0o755)

    port = _free_udp_port()
    cmd = [
        SIMULATOR,
        f"--data-dir={data}",
        f"--cache-dir={cache}",
        f"--agent-udpv4-endpoint=127.0.0.1:{port}",
    ]
    if os.geteuid() == 0:
        cmd += ["--process-user=nobody", "--process-group=nogroup"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        import asyncio

        async def ready() -> bool:
            client = PysnmpClient("127.0.0.1", options=SnmpOptions(port=port, timeout=0.5, retries=0))
            try:
                await client.get(["1.3.6.1.2.1.1.5.0"])
                return True
            except Exception:
                return False
            finally:
                await client.close()

        for _ in range(40):
            if proc.poll() is not None:
                pytest.skip("snmpsim konnte nicht gestartet werden")
            if asyncio.run(ready()):
                break
            time.sleep(0.5)
        else:
            pytest.skip("snmpsim antwortet nicht")
        yield port
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(base, ignore_errors=True)


def _client(port: int, community: str = "public", timeout: float = 2.0) -> PysnmpClient:
    return PysnmpClient(
        "127.0.0.1",
        SnmpV2c(community=community),
        SnmpOptions(port=port, timeout=timeout, retries=0),
    )


async def test_probe_over_udp(simulator, builtin_registry):
    client = _client(simulator)
    try:
        result = await probe(client, builtin_registry, "127.0.0.1")
    finally:
        await client.close()
    assert result.errors == []
    assert result.profile_id == "brother"
    assert result.sys_object_id == "1.3.6.1.4.1.2435.2.3.9.1"
    assert result.value("firmware") == "1.07"
    assert result.value("error_state") == ["Toner fast leer"]
    assert [r["percent"] for r in result.tables["supplies"]] == [80, 10, None, 0, 90, None]


async def test_walk_matches_recording(simulator, color_fixture):
    client = _client(simulator)
    try:
        data = await client.walk("1.3.6.1")
    finally:
        await client.close()
    assert data == snmprec.load(color_fixture)


async def test_wrong_community_times_out(simulator):
    client = _client(simulator, community="falsch", timeout=0.5)
    try:
        with pytest.raises(SnmpTimeout):
            await client.get(["1.3.6.1.2.1.1.5.0"])
    finally:
        await client.close()


async def test_missing_oid_is_none(simulator):
    client = _client(simulator, community="mono")
    try:
        values = await client.get(["1.3.6.1.2.1.1.5.0", "1.3.6.1.2.1.47.1.1.1.1.9.1"])
    finally:
        await client.close()
    assert values["1.3.6.1.2.1.1.5.0"].value == b"PRN-TEST-02"
    assert values["1.3.6.1.2.1.47.1.1.1.1.9.1"] is None


async def test_snmp_v1_walk(simulator, color_fixture):
    client = PysnmpClient(
        "127.0.0.1", SnmpV1(community="public"), SnmpOptions(port=simulator, timeout=2, retries=0)
    )
    try:
        data = await client.walk("1.3.6.1.2.1.43.11")
        values = await client.get(["1.3.6.1.2.1.1.5.0"])
    finally:
        await client.close()
    assert len(data) == 36
    assert values["1.3.6.1.2.1.1.5.0"].value == b"PRN-TEST-01"


def _v3(port: int, **overrides) -> PysnmpClient:
    from paperhawk.snmp.credentials import SnmpV3

    values = {
        "user": "simulator",
        "auth_protocol": "MD5",
        "auth_password": "auctoritas",
        "priv_protocol": "DES",
        "priv_password": "privatus",
        "context": "public",  # snmpsim wählt die Datendatei über den Kontextnamen
    }
    values.update(overrides)
    return PysnmpClient("127.0.0.1", SnmpV3(**values), SnmpOptions(port=port, timeout=1, retries=0))


async def _v3_get(port: int, **overrides):
    client = _v3(port, **overrides)
    try:
        return await client.get(["1.3.6.1.2.1.1.5.0"])
    finally:
        await client.close()


async def test_snmp_v3_ok(simulator):
    values = await _v3_get(simulator)
    assert values["1.3.6.1.2.1.1.5.0"].value == b"PRN-TEST-01"


@pytest.mark.parametrize(
    ("overrides", "hint"),
    [
        ({"auth_password": "falsch-falsch"}, "Auth-Kennwort"),
        ({"user": "unbekannt"}, "Benutzer unbekannt"),
    ],
)
async def test_snmp_v3_errors_are_access_denied(simulator, overrides, hint):
    from paperhawk.snmp import SnmpAccessDenied

    with pytest.raises((SnmpAccessDenied, SnmpTimeout)) as info:
        await _v3_get(simulator, **overrides)
    print(type(info.value).__name__, info.value)
    if isinstance(info.value, SnmpAccessDenied):
        assert hint in str(info.value)


async def test_snmp_v3_wrong_context(simulator):
    from paperhawk.snmp import SnmpAccessDenied, SnmpError

    with pytest.raises(SnmpError) as info:
        await _v3_get(simulator, context="Jetdirect")
    print(type(info.value).__name__, info.value)
    assert isinstance(info.value, (SnmpAccessDenied, SnmpTimeout))


async def test_security_check_snmp_public_answers(simulator):
    from paperhawk.security.checks import REGISTRY, CheckContext, CommunityParams

    ctx = CheckContext(host="127.0.0.1", timeout=1, snmp_port=simulator)
    r = await REGISTRY["snmp_community_rejected"].run(ctx, CommunityParams(community="public"))
    assert r.status == "fail" and "public" in r.detail
    r = await REGISTRY["snmp_community_rejected"].run(ctx, CommunityParams(community="gibtsnicht"))
    assert r.status == "pass"


def test_community_readonly_check_against_simulator(simulator):
    """snmpsim nimmt SET formal an -> gilt als schreibbar. Zurückgeschrieben wird nur der gelesene
    Wert, sysContact bleibt also gleich."""
    import asyncio

    from paperhawk.security.checks import REGISTRY, CheckContext, CommunityParams, snmp_write_test

    async def contact():
        client = PysnmpClient("127.0.0.1", options=SnmpOptions(port=simulator, timeout=1, retries=0))
        try:
            return (await client.get(["1.3.6.1.2.1.1.4.0"]))["1.3.6.1.2.1.1.4.0"]
        finally:
            await client.close()

    before = asyncio.run(contact())
    assert asyncio.run(snmp_write_test("127.0.0.1", simulator, "public", 1, 1.0)) is True
    assert asyncio.run(contact()) == before and before.value == b"it@example.invalid"
    assert (
        asyncio.run(snmp_write_test("127.0.0.1", simulator, "falsch", 1, 0.5)) is None
    )  # unbekannte Community
    ctx = CheckContext(host="127.0.0.1", timeout=1.0, snmp_port=simulator)
    r = asyncio.run(REGISTRY["snmp_community_readonly"].run(ctx, CommunityParams(community="public")))
    assert r.status == "fail" and "schreiben" in r.detail
