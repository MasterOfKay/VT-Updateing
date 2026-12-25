"""Application-certificate identity."""

from dataclasses import dataclass, field
from functools import cached_property
from hashlib import sha1

from .._protocol.envelope import rsa_modulus


@dataclass(frozen=True)
class ApplicationCertificate:
    """The immutable public certificate retained by the first session request."""

    der: bytes = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "der", bytes(self.der))

    @cached_property
    def modulus(self) -> bytes:
        return rsa_modulus(self.der)

    @cached_property
    def fingerprint(self) -> bytes:
        return sha1(self.der).digest()

    def __repr__(self) -> str:
        return f"ApplicationCertificate(sha1={self.fingerprint.hex()})"
