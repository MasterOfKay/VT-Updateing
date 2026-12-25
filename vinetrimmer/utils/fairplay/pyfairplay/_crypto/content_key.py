"""AES content-key wrapping used by the CKC media record."""

from __future__ import annotations

from dataclasses import dataclass, field

from Crypto.Cipher import AES


@dataclass(frozen=True)
class ContentKeyCipher:
    """Unwrap one AES-128 content key under the request's wrapping key.

    The CKC media material is exactly one encrypted block. It uses AES-128
    directly, without padding, chaining, or truncation.
    """

    wrapping_key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        value = bytes(self.wrapping_key)
        if len(value) != AES.block_size:
            raise ValueError("The wrapping key must contain exactly 16 bytes")
        object.__setattr__(self, "wrapping_key", value)

    def unwrap(self, material: bytes) -> bytes:
        """Decrypt the CKC record's sixteen media-material bytes."""
        material = bytes(material)
        if len(material) != AES.block_size:
            raise ValueError("Media material must contain exactly 16 bytes")
        return AES.new(self.wrapping_key, AES.MODE_ECB).decrypt(material)
