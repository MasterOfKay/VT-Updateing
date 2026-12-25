"""The encrypted appended SPC record and its storage boundary."""

from __future__ import annotations

from dataclasses import dataclass

from .model import AppendInputs, AppendLayout, AppendMaterial
from .payload import AppendPayload


def _remove_storage_mask(value: bytes) -> bytes:
    return bytes(byte ^ 0x75 for byte in value)


@dataclass(frozen=True)
class AppendRecord:
    """The sixteen-byte CBC IV followed by six encrypted payload blocks."""

    initial_vector: bytes
    encrypted_body: bytes

    def __post_init__(self) -> None:
        for name, length in (("initial_vector", 16), ("encrypted_body", 96)):
            value = bytes(getattr(self, name))
            if len(value) != length:
                raise ValueError(f"{name} must contain exactly {length} bytes")
            object.__setattr__(self, name, value)

    @classmethod
    def from_material(cls, material: AppendInputs, layout: AppendLayout) -> AppendRecord:
        """Decode the storage inputs, build the plaintext, and encrypt it once."""
        from Crypto.Cipher import AES
        from .cipher import AppendCipher

        inputs = AppendMaterial.from_value(material)
        layout = AppendLayout.from_value(layout)
        payload = AppendPayload.from_material(inputs, layout)
        initial_vector = _remove_storage_mask(inputs.iv16)
        body_key = inputs.body_key16 or AppendCipher().derive_body_key(
            _remove_storage_mask(inputs.cert_seed16), _remove_storage_mask(inputs.hash20[:16])
        )
        encrypted_body = AES.new(body_key, AES.MODE_CBC, initial_vector).encrypt(payload.serialize())
        return cls(initial_vector, encrypted_body)

    def serialize(self) -> bytes:
        """Serialize the complete logical record in its protocol order."""
        return self.initial_vector + self.encrypted_body
