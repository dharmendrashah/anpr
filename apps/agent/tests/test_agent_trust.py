"""When the gate keeps the hub's key, and which commands it then refuses."""

import base64
from pathlib import Path

import pytest
from anpr_agent.hub import CommandOrder
from anpr_agent.trust import KEY_NAME, LOOK_EVERY_S, Trust, command_message
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

HUB_TIME = "2026-12-11T10:00:00Z"
LIMIT = "2026-12-11T10:10:00Z"


class Clock:
    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        return self.at


class Source:
    def __init__(self, pem: str | None) -> None:
        self.pem = pem
        self.asked = 0
        self.broken = False

    def command_key(self) -> str | None:
        self.asked += 1
        if self.broken:
            raise OSError("down")
        return self.pem


@pytest.fixture(scope="module")
def private() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(private: rsa.RSAPrivateKey) -> str:
    return (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


def _order(
    private: rsa.RSAPrivateKey,
    kind: str = "run",
    text: str = "df -h",
    device: str = "gate-01",
    not_after: str = LIMIT,
) -> CommandOrder:
    unsigned = CommandOrder("c1", kind, text, device, not_after, None)
    signature = private.sign(command_message(unsigned), padding.PKCS1v15(), hashes.SHA256())
    return CommandOrder("c1", kind, text, device, not_after, base64.b64encode(signature).decode())


def _trust(tmp_path: Path, source: Source, clock: Clock | None = None) -> Trust:
    return Trust(tmp_path, "gate-01", source, clock or Clock())


def _pinned(tmp_path: Path, private: rsa.RSAPrivateKey) -> Trust:
    trust = _trust(tmp_path, Source(_pem(private)))
    trust.pin_if_absent()
    return trust


def test_the_first_key_the_hub_offers_is_kept(tmp_path: Path, private: rsa.RSAPrivateKey) -> None:
    trust = _trust(tmp_path, Source(_pem(private)))
    trust.pin_if_absent()
    assert (tmp_path / KEY_NAME).read_text() == _pem(private)


def test_a_kept_key_is_never_replaced(tmp_path: Path, private: rsa.RSAPrivateKey) -> None:
    _pinned(tmp_path, private)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    source = Source(_pem(other))
    _trust(tmp_path, source).pin_if_absent()
    assert source.asked == 0
    assert (tmp_path / KEY_NAME).read_text() == _pem(private)


def test_a_hub_that_does_not_sign_leaves_no_key_and_is_asked_again_later(tmp_path: Path) -> None:
    clock, source = Clock(), Source(None)
    trust = _trust(tmp_path, source, clock)
    trust.pin_if_absent()
    trust.pin_if_absent()
    assert source.asked == 1  # not on every report
    clock.at += LOOK_EVERY_S
    trust.pin_if_absent()
    assert source.asked == 2
    assert not (tmp_path / KEY_NAME).exists()


def test_a_hub_that_cannot_be_reached_or_offers_rubbish_leaves_no_key(tmp_path: Path) -> None:
    source = Source("rubbish")
    trust = _trust(tmp_path, source)
    trust.pin_if_absent()
    assert not (tmp_path / KEY_NAME).exists()
    broken = Source("x")
    broken.broken = True
    _trust(tmp_path, broken).pin_if_absent()
    assert not (tmp_path / KEY_NAME).exists()


def test_without_a_key_an_unsigned_command_still_runs_but_the_shell_does_not(
    tmp_path: Path,
) -> None:
    trust = _trust(tmp_path, Source(None))
    assert trust.refusal(CommandOrder("c1", "run", "df -h"), HUB_TIME) is None
    reason = trust.refusal(CommandOrder("c1", "shell", "ls"), HUB_TIME)
    assert reason is not None
    assert "free shell" in reason


def test_a_signed_command_runs(tmp_path: Path, private: rsa.RSAPrivateKey) -> None:
    trust = _pinned(tmp_path, private)
    assert trust.refusal(_order(private), HUB_TIME) is None
    assert trust.refusal(_order(private, kind="shell", text="ls /"), HUB_TIME) is None


def test_once_a_key_is_kept_an_unsigned_command_is_refused(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    trust = _pinned(tmp_path, private)
    assert trust.refusal(CommandOrder("c1", "run", "df -h", "gate-01"), HUB_TIME) == (
        "the command is not signed"
    )


def test_a_changed_command_is_refused(tmp_path: Path, private: rsa.RSAPrivateKey) -> None:
    trust = _pinned(tmp_path, private)
    good = _order(private)
    for changed in (
        CommandOrder(good.id, good.kind, "free -m", good.device_id, good.not_after, good.signature),
        CommandOrder(good.id, "shell", good.text, good.device_id, good.not_after, good.signature),
        CommandOrder("c2", good.kind, good.text, good.device_id, good.not_after, good.signature),
        CommandOrder(
            good.id, good.kind, good.text, "gate-01", "2030-01-01T00:00:00Z", good.signature
        ),
    ):
        assert trust.refusal(changed, HUB_TIME) == "the signature does not match the command"


def test_a_command_signed_for_another_gate_is_refused(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    trust = _pinned(tmp_path, private)
    assert trust.refusal(_order(private, device="gate-02"), HUB_TIME) == (
        "the command is signed for another gate"
    )


def test_a_command_past_its_limit_is_refused_by_the_hubs_clock(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    trust = _pinned(tmp_path, private)
    assert trust.refusal(_order(private), "2026-12-11T10:09:59Z") is None
    assert trust.refusal(_order(private), LIMIT) == "the command is past its time limit"
    assert trust.refusal(_order(private), None) == "the command has no usable time limit"
    assert trust.refusal(_order(private), "yesterday") == "the command has no usable time limit"


def test_a_command_signed_by_a_different_key_is_refused(
    tmp_path: Path, private: rsa.RSAPrivateKey
) -> None:
    trust = _pinned(tmp_path, private)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert trust.refusal(_order(other), HUB_TIME) == "the signature does not match the command"


def test_a_key_file_that_is_damaged_refuses_everything(tmp_path: Path) -> None:
    (tmp_path / KEY_NAME).write_text("damaged")
    trust = _trust(tmp_path, Source(None))
    assert trust.refusal(CommandOrder("c1", "run", "df -h"), HUB_TIME) == (
        "the key kept on this gate cannot be read"
    )


def test_the_message_has_the_fixed_shape() -> None:
    order = CommandOrder("c1", "run", "df -h", "gate-01", LIMIT, "sig")
    assert command_message(order) == (
        b"anpr-command-v1\nc1\ngate-01\nrun\ndf -h\n2026-12-11T10:10:00Z"
    )
    assert command_message(CommandOrder("c1", "run", "df", "g")).endswith(b"\ng\nrun\ndf\n")
