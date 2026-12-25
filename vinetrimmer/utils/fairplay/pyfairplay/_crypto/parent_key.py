"""The byte diffusion shared by the SPC parent and content-key boundary."""

from __future__ import annotations

from dataclasses import dataclass

from .._arithmetic.representation import AddressEncoding
from .._data.representations import PARENT_LANE_XOR, PARENT_SELECTOR

_PARENT_ADDRESS_ENCODING = AddressEncoding(
    PARENT_SELECTOR, PARENT_LANE_XOR, clear_sign=True
)


@dataclass(frozen=True)
class ParentKeyCodec:
    """Turn the first parent material block into the content wrapping key.

    The sixteen output bytes are an affine transformation over bytewise XOR.
    Each row specifies the input bytes contributing to one output byte; the
    same binary matrix acts independently on all eight bit positions. The
    address representation belongs to the wire boundary and is undone first.
    """

    rows: tuple[int, ...] = (
        0x3C1C,
        0x5251,
        0x4609,
        0x2040,
        0x761D,
        0x622B,
        0x404F,
        0x0684,
        0xC105,
        0x620B,
        0x810C,
        0x688B,
        0xFD41,
        0xE4C2,
        0x0A4B,
        0xCC4E,
    )
    bias: bytes = bytes.fromhex("7bd763215cc7a6b503d92970928dd48d")

    def __post_init__(self) -> None:
        object.__setattr__(self, "rows", tuple(self.rows))
        object.__setattr__(self, "bias", bytes(self.bias))
        if len(self.rows) != 16 or len(self.bias) != 16:
            raise ValueError("The parent key codec needs sixteen rows and bias bytes")
        if any(type(row) is not int or not 0 <= row <= 0xFFFF for row in self.rows):
            raise ValueError("Parent key diffusion rows must be sixteen-bit masks")

    def decode(self, parent_material16: bytes) -> bytes:
        """Decode the first block before its address representation is applied."""
        source = bytes(parent_material16)
        if len(source) != 16:
            raise ValueError("Parent key material must contain sixteen bytes")
        result = bytearray(self.bias)
        for output, row in enumerate(self.rows):
            for input_index, value in enumerate(source):
                result[output] ^= value * ((row >> input_index) & 1)
        return bytes(result)

    def decode_wire(
        self, encoded_parent16: bytes, address: int, representation_word: int
    ) -> bytes:
        """Decode a parent block read from the protocol's physical boundary."""
        material = _PARENT_ADDRESS_ENCODING.transform(
            bytes(encoded_parent16), address, representation_word
        )
        return self.decode(material)
