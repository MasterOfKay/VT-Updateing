"""AES-128 encryption of the identity digest and its address representation."""

from __future__ import annotations

from dataclasses import dataclass
from Crypto.Cipher import AES
from .._arithmetic.representation import AddressEncoding
from .._data.representations import IDENTITY_SELECTOR

_KEY = bytes([0xAA]) * 16


@dataclass(frozen=True)
class IdentityDigestCipher:
    """Encrypt the first sixteen identity-digest bytes with the protocol key.

    The native table cipher is ordinary AES-128 under the fixed public key
    AA...AA. Its final whitening cancels the sixteen lane biases of the
    address representation, leaving just its selector and folded-hash mask.
    """

    output_encoding: AddressEncoding = AddressEncoding(IDENTITY_SELECTOR)

    def encrypt_digest(self, digest16: bytes, output_address: int) -> bytes:
        digest16 = bytes(digest16)
        if len(digest16) != 16:
            raise ValueError("The identity digest prefix must contain sixteen bytes")
        encrypted = AES.new(_KEY, AES.MODE_ECB).encrypt(digest16)
        return self.output_encoding.transform(encrypted, output_address)
