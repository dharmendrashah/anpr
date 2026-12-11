"""Checks the hub's signature on a command with nothing but the standard library.

The hub signs with RSA PKCS#1 v1.5 and SHA-256. Checking is `signature ** e mod n` and a
comparison with the padded hash, so no cryptography package is needed on the gate.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
from dataclasses import dataclass

MIN_KEY_BYTES = 256  # 2048 bits
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
RSA_OID = bytes.fromhex("2a864886f70d010101")
_SEQUENCE, _INTEGER, _BIT_STRING, _OID = 0x30, 0x02, 0x03, 0x06


class PublicKeyError(ValueError):
    """The text is not an RSA public key this agent can use."""


@dataclass(frozen=True)
class PublicKey:
    modulus: int
    exponent: int

    @property
    def size(self) -> int:
        return (self.modulus.bit_length() + 7) // 8


def _read(data: bytes, at: int, tag: int) -> tuple[bytes, int]:
    """The content of the DER element at `at` (which must have `tag`) and where it ends."""
    if at + 2 > len(data) or data[at] != tag:
        raise PublicKeyError("the key is not in the expected format")
    length, at = data[at + 1], at + 2
    if length & 0x80:
        count = length & 0x7F
        if count == 0 or count > 4 or at + count > len(data):
            raise PublicKeyError("the key is not in the expected format")
        length, at = int.from_bytes(data[at : at + count], "big"), at + count
    if at + length > len(data):
        raise PublicKeyError("the key is cut short")
    return data[at : at + length], at + length


def parse_public_key(pem: str) -> PublicKey:
    """The key from a `-----BEGIN PUBLIC KEY-----` block (a SubjectPublicKeyInfo)."""
    match = re.search(
        r"-----BEGIN PUBLIC KEY-----(.+?)-----END PUBLIC KEY-----", pem, flags=re.DOTALL
    )
    if match is None:
        raise PublicKeyError("no public key block found")
    try:
        der = base64.b64decode("".join(match.group(1).split()), validate=True)
    except (binascii.Error, ValueError) as problem:
        raise PublicKeyError("the key is not valid base64") from problem
    info, _ = _read(der, 0, _SEQUENCE)
    algorithm, after = _read(info, 0, _SEQUENCE)
    oid, _ = _read(algorithm, 0, _OID)
    if oid != RSA_OID:
        raise PublicKeyError("the key is not an RSA key")
    bits, _ = _read(info, after, _BIT_STRING)
    pair, _ = _read(bits[1:], 0, _SEQUENCE)  # the first byte of a bit string counts unused bits
    modulus_bytes, after = _read(pair, 0, _INTEGER)
    exponent_bytes, _ = _read(pair, after, _INTEGER)
    key = PublicKey(int.from_bytes(modulus_bytes, "big"), int.from_bytes(exponent_bytes, "big"))
    if key.size < MIN_KEY_BYTES or key.exponent < 3 or key.exponent % 2 == 0:
        raise PublicKeyError("the key is too small or odd")
    return key


def verify(key: PublicKey, message: bytes, signature_b64: str) -> bool:
    """True only if `signature_b64` is the key holder's signature of exactly `message`."""
    try:
        signature = base64.b64decode(signature_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    if len(signature) != key.size:
        return False
    number = int.from_bytes(signature, "big")
    if number >= key.modulus:
        return False
    recovered = pow(number, key.exponent, key.modulus).to_bytes(key.size, "big")
    tail = SHA256_PREFIX + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (key.size - len(tail) - 3) + b"\x00" + tail
    return hmac.compare_digest(recovered, expected)
