"""Canonical transport-key derivation from the request's random field."""

from __future__ import annotations

from dataclasses import dataclass
from Crypto.Cipher import AES


@dataclass(frozen=True)
class TransportKeyDeriver:
    """Select one random block and encrypt it with the fixed protocol key.

    Source byte392 chooses a four-byte-aligned window within the first416
    field bytes. AES-128-CBC encrypts exactly that sixteen-byte block without
    padding. Preparation tables and address representations cancel completely.
    """

    key: bytes = bytes.fromhex("22a58b8bae56d84fce1aa9618bc93492")
    iv: bytes = bytes.fromhex("9e93ac0599171f851c6d3f8b2e5b1c90")

    def __post_init__(self) -> None:
        if len(self.key) != 16 or len(self.iv) != 16:
            raise ValueError("Transport derivation requires an AES-128 key and CBC IV")

    def selected_block(self, field479: bytes) -> bytes:
        field479 = bytes(field479)
        if len(field479) != 479:
            raise ValueError("Transport field must be 479 bytes")
        offset = (4 * field479[392]) % 400
        return field479[offset : offset + 16]

    def derive(self, field479: bytes) -> bytes:
        block = self.selected_block(field479)
        return AES.new(self.key, AES.MODE_CBC, self.iv).encrypt(block)
