"""Canonical four-block AES-CBC transformation of the parent material."""

from __future__ import annotations

from dataclasses import dataclass
from Crypto.Cipher import AES
from .._data.representations import PARENT_LANE_XOR


@dataclass(frozen=True)
class ParentMaterialCipher:
    """Derive the four parent blocks from the request's random source slice.

    This is AES-128-CBC without padding. The public protocol key and initial
    vector are fixed; the returned bytes retain the parent lane representation
    expected at the next protocol boundary.
    """

    key: bytes = bytes.fromhex("cad72268909be213097919fb026c54ca")
    iv: bytes = bytes.fromhex("10047f8559654071e3cfbd1b0b388540")

    def __post_init__(self) -> None:
        if len(self.key) != 16 or len(self.iv) != 16:
            raise ValueError("The parent cipher requires an AES-128 key and CBC IV")

    def encrypt(self, source64: bytes) -> bytes:
        source64 = bytes(source64)
        if len(source64) != 64:
            raise ValueError("Parent source must be 64 bytes")
        encrypted = AES.new(self.key, AES.MODE_CBC, self.iv).encrypt(source64)
        return bytes(
            value ^ PARENT_LANE_XOR[position % 16]
            for position, value in enumerate(encrypted)
        )
