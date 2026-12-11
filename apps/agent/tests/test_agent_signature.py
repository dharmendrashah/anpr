"""The standard-library signature check, against keys and signatures made by `cryptography`."""

import base64

import pytest
from anpr_agent.signature import PublicKeyError, parse_public_key, verify
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

MESSAGE = b"anpr-command-v1\nc1\ngate-01\nrun\ndf -h\n2026-12-11T10:10:00Z"


def _public_pem(public: object) -> str:
    assert isinstance(public, (rsa.RSAPublicKey, ec.EllipticCurvePublicKey))
    return public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()


def _sign(key: rsa.RSAPrivateKey, message: bytes = MESSAGE) -> str:
    return base64.b64encode(key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode()


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.mark.parametrize("bits", [2048, 3072])
def test_a_real_signature_verifies(bits: int) -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    public = parse_public_key(_public_pem(private.public_key()))
    assert verify(public, MESSAGE, _sign(private))


def test_a_changed_message_does_not_verify(key: rsa.RSAPrivateKey) -> None:
    public = parse_public_key(_public_pem(key.public_key()))
    assert not verify(public, MESSAGE + b"x", _sign(key))
    assert not verify(public, MESSAGE.replace(b"df -h", b"rm -r"), _sign(key))


def test_a_signature_from_another_key_does_not_verify(key: rsa.RSAPrivateKey) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert not verify(parse_public_key(_public_pem(key.public_key())), MESSAGE, _sign(other))


@pytest.mark.parametrize(
    "signature", ["", "not base64!!", "AAAA", base64.b64encode(b"\xff" * 256).decode()]
)
def test_a_damaged_signature_does_not_verify(key: rsa.RSAPrivateKey, signature: str) -> None:
    assert not verify(parse_public_key(_public_pem(key.public_key())), MESSAGE, signature)


def test_a_flipped_bit_does_not_verify(key: rsa.RSAPrivateKey) -> None:
    raw = bytearray(base64.b64decode(_sign(key)))
    raw[10] ^= 1
    public = parse_public_key(_public_pem(key.public_key()))
    assert not verify(public, MESSAGE, base64.b64encode(bytes(raw)).decode())


def test_a_key_that_is_not_rsa_is_refused() -> None:
    pem = _public_pem(ec.generate_private_key(ec.SECP256R1()).public_key())
    with pytest.raises(PublicKeyError, match="RSA"):
        parse_public_key(pem)


def test_a_key_that_is_too_small_is_refused() -> None:
    pem = _public_pem(rsa.generate_private_key(public_exponent=65537, key_size=1024).public_key())
    with pytest.raises(PublicKeyError, match="small"):
        parse_public_key(pem)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hello",
        "-----BEGIN PUBLIC KEY-----\n!!!\n-----END PUBLIC KEY-----",
        "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----",
        "-----BEGIN PUBLIC KEY-----\nMAA=\n-----END PUBLIC KEY-----",
    ],
)
def test_text_that_is_not_a_key_is_refused(text: str) -> None:
    with pytest.raises(PublicKeyError):
        parse_public_key(text)


def test_a_cut_short_key_is_refused(key: rsa.RSAPrivateKey) -> None:
    lines = _public_pem(key.public_key()).splitlines()
    cut = "\n".join([lines[0], lines[1], lines[2], lines[-1]])
    with pytest.raises(PublicKeyError):
        parse_public_key(cut)
