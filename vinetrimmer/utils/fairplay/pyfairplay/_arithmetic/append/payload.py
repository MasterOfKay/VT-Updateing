"""The six plaintext blocks carried by the appended SPC record."""

from __future__ import annotations

from dataclasses import dataclass

from ..._arithmetic.representation import AddressEncoding
from ..._crypto.parent_key import ParentKeyCodec
from ..._data.representations import IDENTITY_SELECTOR
from .model import AppendLayout, AppendMaterial

_IDENTITY_ENCODING = AddressEncoding(IDENTITY_SELECTOR)
_PARENT_KEY_CODEC = ParentKeyCodec()


@dataclass(frozen=True)
class AppendPayload:
    """The content wrapping key, identity binding, message and auxiliary block.

    These four fields occupy exactly ninety-six bytes. The identity binding
    contains its encrypted sixteen-byte digest prefix followed by four digest
    bytes. The message and auxiliary block have already been encrypted by
    their respective producers.
    """

    content_wrapping_key: bytes
    identity_binding: bytes
    request_message: bytes
    auxiliary_cipher: bytes

    def __post_init__(self) -> None:
        for name, length in (
            ("content_wrapping_key", 16),
            ("identity_binding", 20),
            ("request_message", 44),
            ("auxiliary_cipher", 16),
        ):
            value = bytes(getattr(self, name))
            if len(value) != length:
                raise ValueError(f"{name} must contain exactly {length} bytes")
            object.__setattr__(self, name, value)

    @classmethod
    def from_material(cls, material: AppendMaterial, layout: AppendLayout) -> AppendPayload:
        """Remove the parent and identity storage representations once."""
        wrapping_key = _PARENT_KEY_CODEC.decode_wire(
            bytes(material.parent64[:16]),
            layout.parent_address,
            material.session_words[48],
        )
        identity = bytes(
            value ^ _IDENTITY_ENCODING.mask(layout.incoming_address + index, index % 16)
            for index, value in enumerate(material.incoming21[:20])
        )
        return cls(wrapping_key, identity, material.message44, material.aux16)

    def serialize(self) -> bytes:
        return (
            self.content_wrapping_key
            + self.identity_binding
            + self.request_message
            + self.auxiliary_cipher
        )
