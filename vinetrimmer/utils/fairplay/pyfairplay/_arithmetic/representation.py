"""Byte representations used at the protocol's address-bound interfaces.

An address selects a byte of a fixed protocol permutation. The same transform
encodes and decodes because its mask is independent of the supplied data.
"""

from __future__ import annotations

from dataclasses import dataclass

_WORD_MASK = 0xFFFFFFFF
_MULTIPLIER = 0xC23064B7


@dataclass(frozen=True)
class AddressEncoding:
    """An XOR representation with a selector permutation and optional lane bias.

    ``clear_sign`` describes the parent representation; the identity-digest
    representation uses every bit of the address. Coordinates are protocol
    integers, never host pointers or memory locations that this object reads.
    """

    selector_map: bytes
    lane_xor: bytes = bytes(16)
    clear_sign: bool = False

    def __post_init__(self) -> None:
        if len(self.selector_map) != 256 or len(set(self.selector_map)) != 256:
            raise ValueError("An address encoding requires a byte permutation")
        if len(self.lane_xor) != 16:
            raise ValueError("An address encoding requires sixteen lane masks")

    def mask(self, address: int, lane: int, representation_word: int = 0) -> int:
        value = (address & _WORD_MASK) ^ representation_word
        if self.clear_sign:
            value &= 0x7FFFFFFF
        product = value * _MULTIPLIER & _WORD_MASK
        folded = product ^ (product >> 16)
        selector = (folded * _MULTIPLIER & _WORD_MASK) >> 24
        return (
            self.selector_map[selector] ^ ((-73 * folded) & 255) ^ self.lane_xor[lane]
        )

    def transform(
        self, block: bytes, address: int, representation_word: int = 0
    ) -> bytes:
        block = bytes(block)
        if len(block) != 16:
            raise ValueError("An address representation requires sixteen bytes")
        return bytes(
            value ^ self.mask(address + lane, lane, representation_word)
            for lane, value in enumerate(block)
        )
