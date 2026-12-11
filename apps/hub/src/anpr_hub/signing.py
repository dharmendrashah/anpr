"""Signs commands for the gates. The private key stays on the hub; each gate keeps the public one.

RSA with PKCS#1 v1.5 and SHA-256 is used because a gate's agent has only the Python standard
library, and checking this signature there takes a few lines of integer arithmetic.
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

MIN_KEY_BITS = 2048


class SigningKeyError(ValueError):
    """The configured key cannot be used. The message never holds the key."""


class RsaSigner:
    def __init__(self, private_key_pem: str) -> None:
        try:
            key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
        except (ValueError, TypeError) as problem:
            raise SigningKeyError("the command signing key is not a readable PEM key") from problem
        if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < MIN_KEY_BITS:
            raise SigningKeyError(f"the command signing key must be RSA of {MIN_KEY_BITS}+ bits")
        self._key = key

    def sign(self, message: bytes) -> str:
        signature = self._key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(signature).decode()

    def public_key_pem(self) -> str:
        return (
            self._key.public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            .decode()
        )
