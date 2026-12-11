"""Signed commands and the armed free shell, on the hub's side."""

import base64
from typing import Any

import pytest
from anpr_core.commands import command_message
from anpr_hub.signing import RsaSigner, SigningKeyError
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from hub_support import World, build_hub

NOW = "2026-12-04T20:00:00Z"
REPORT = {"agent_version": "0.3.0", "sent_at": NOW, "hostname": "jetson"}
BASE = "/api/edge/devices/gate-01"


def _pem(bits: int = 2048) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture(scope="module")
def signer() -> RsaSigner:
    return RsaSigner(_pem())


def _world(signer: RsaSigner | None) -> tuple[World, str]:
    world = build_hub(signer=signer)
    made: Any = world.call("POST", "/api/edge/devices", {"id": "gate-01", "gate": "WB01"}).body
    return world, str(made["token"])


def _report(world: World, token: str) -> Any:
    return world.call("POST", "/api/agent/report", REPORT, token=token).body


def _arm(world: World, **body: object) -> Any:
    return world.call("POST", f"{BASE}/shell", {"confirm": "gate-01", **body})


def test_a_command_is_signed_over_what_the_agent_checks(signer: RsaSigner) -> None:
    world, token = _world(signer)
    queued: Any = world.call("POST", f"{BASE}/commands", {"kind": "run", "text": "df -h"}).body
    assert queued["not_after"] == "2026-12-04T20:10:00Z"
    order = _report(world, token)["command"]
    message = command_message(order["id"], "gate-01", "run", "df -h", order["not_after"])
    public = serialization.load_pem_public_key(signer.public_key_pem().encode())
    assert isinstance(public, rsa.RSAPublicKey)
    public.verify(
        base64.b64decode(order["signature"]), message, padding.PKCS1v15(), hashes.SHA256()
    )


def test_a_changed_text_does_not_verify(signer: RsaSigner) -> None:
    world, token = _world(signer)
    world.call("POST", f"{BASE}/commands", {"kind": "run", "text": "df -h"})
    order = _report(world, token)["command"]
    other = command_message(order["id"], "gate-01", "run", "free -m", order["not_after"])
    public = serialization.load_pem_public_key(signer.public_key_pem().encode())
    assert isinstance(public, rsa.RSAPublicKey)
    with pytest.raises(InvalidSignature):
        public.verify(
            base64.b64decode(order["signature"]), other, padding.PKCS1v15(), hashes.SHA256()
        )


def test_without_a_key_commands_go_unsigned_and_the_key_route_is_not_found() -> None:
    world, token = _world(None)
    queued: Any = world.call("POST", f"{BASE}/commands", {"kind": "run", "text": "df -h"}).body
    assert (queued["signature"], queued["not_after"]) == (None, None)
    assert world.call("GET", "/api/agent/command-key", token=token).status == 404


def test_the_agent_can_fetch_the_public_key_but_not_without_a_login(signer: RsaSigner) -> None:
    world, token = _world(signer)
    reply = world.call("GET", "/api/agent/command-key", token=token)
    assert reply.status == 200
    assert reply.body == {"public_key": signer.public_key_pem()}
    assert world.call("GET", "/api/agent/command-key", token="wrong").status == 401


def test_the_free_shell_cannot_be_used_until_it_is_armed(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    refused = world.call("POST", f"{BASE}/commands", {"kind": "shell", "text": "ls /"})
    assert (refused.status, "not armed" in str(refused.body)) == (409, True)


def test_arming_needs_the_gates_name_and_a_signing_key(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    assert world.call("POST", f"{BASE}/shell", {"confirm": "gate-02"}).status == 422
    assert world.call("POST", f"{BASE}/shell", {"minutes": 5}).status == 422
    plain, plain_token = _world(None)
    _report(plain, plain_token)
    assert _arm(plain).status == 409
    queued = plain.call("POST", f"{BASE}/commands", {"kind": "shell", "text": "ls"})
    assert queued.status == 409


def test_arming_waits_for_the_first_report(signer: RsaSigner) -> None:
    world, _ = _world(signer)
    assert _arm(world).status == 409


def test_an_armed_gate_takes_a_shell_line_signed_for_ten_minutes_at_most(
    signer: RsaSigner,
) -> None:
    world, token = _world(signer)
    _report(world, token)
    assert _arm(world, minutes=60).body == {"shell_until": "2026-12-04T21:00:00Z"}
    queued: Any = world.call("POST", f"{BASE}/commands", {"kind": "shell", "text": "ls /"}).body
    assert (queued["kind"], queued["not_after"]) == ("shell", "2026-12-04T20:10:00Z")
    page: Any = world.call("GET", f"{BASE}/commands").body
    assert (page["shell_available"], page["shell_until"]) == (True, "2026-12-04T21:00:00Z")


def test_a_shell_line_never_outlives_the_arming(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    _arm(world, minutes=3)
    queued: Any = world.call("POST", f"{BASE}/commands", {"kind": "shell", "text": "ls /"}).body
    assert queued["not_after"] == "2026-12-04T20:03:00Z"


def test_the_arming_runs_out_and_can_be_turned_off(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    assert _arm(world).body == {"shell_until": "2026-12-04T20:30:00Z"}  # the default is 30 minutes
    world.now = "2026-12-04T20:30:01Z"
    assert world.call("POST", f"{BASE}/commands", {"kind": "shell", "text": "ls"}).status == 409
    _arm(world, minutes=10)
    assert _arm(world, minutes=0).body == {"shell_until": None}
    page: Any = world.call("GET", f"{BASE}/commands").body
    assert page["shell_until"] is None


def test_the_arming_is_limited_to_two_hours(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    assert _arm(world, minutes=121).status == 422
    assert _arm(world, minutes=120).status == 200


def test_a_report_does_not_disarm_the_shell(signer: RsaSigner) -> None:
    world, token = _world(signer)
    _report(world, token)
    _arm(world)
    _report(world, token)
    stored = world.agents.get("gate-01")
    assert stored is not None
    assert stored.shell_until == "2026-12-04T20:30:00Z"


def test_arming_needs_the_owners_token(signer: RsaSigner) -> None:
    world, _ = _world(signer)
    assert world.call("POST", f"{BASE}/shell", {"confirm": "gate-01"}, token=None).status == 401


def test_a_key_that_is_not_a_key_is_refused_without_showing_it() -> None:
    with pytest.raises(SigningKeyError) as problem:
        RsaSigner("not a pem")
    assert "not a pem" not in str(problem.value)


def test_a_key_that_is_too_small_is_refused() -> None:
    with pytest.raises(SigningKeyError, match="2048"):
        RsaSigner(_pem(1024))
