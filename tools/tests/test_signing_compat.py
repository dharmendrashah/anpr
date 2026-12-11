"""The hub signs and a gate's agent verifies: both sides must agree on the bytes and the maths."""

from typing import Any

from anpr_agent.hub import CommandOrder
from anpr_agent.signature import parse_public_key, verify
from anpr_agent.trust import Trust
from anpr_agent.trust import command_message as agent_message
from anpr_core.commands import command_message as hub_message
from anpr_hub.signing import RsaSigner
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

NOW = "2026-12-04T20:00:00Z"


def _pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def test_both_sides_build_the_same_bytes() -> None:
    order = CommandOrder("c1", "shell", "ls /", "gate-01", NOW, None)
    assert agent_message(order) == hub_message("c1", "gate-01", "shell", "ls /", NOW)
    assert agent_message(CommandOrder("c1", "run", "df", "g")) == hub_message(
        "c1", "g", "run", "df", None
    )


def test_what_the_hub_signs_the_agent_accepts(tmp_path: Any) -> None:
    signer = RsaSigner(_pem())
    message = hub_message("c1", "gate-01", "run", "df -h", "2026-12-04T20:10:00Z")
    signature = signer.sign(message)
    public = parse_public_key(signer.public_key_pem())
    assert verify(public, message, signature)
    assert not verify(public, message + b" ", signature)

    class Source:
        def command_key(self) -> str | None:
            return signer.public_key_pem()

    trust = Trust(tmp_path, "gate-01", Source(), lambda: 0.0)
    trust.pin_if_absent()
    order = CommandOrder("c1", "run", "df -h", "gate-01", "2026-12-04T20:10:00Z", signature)
    assert trust.refusal(order, NOW) is None
