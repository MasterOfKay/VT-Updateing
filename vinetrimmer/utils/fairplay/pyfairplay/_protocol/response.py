"""CKC decoding and its explicit effects on a pending session request."""

from collections.abc import Callable

from Crypto.Cipher import AES

from ..errors import CanonicalError
from .._protocol import ckc


def license_error(error: ckc.CkcError) -> CanonicalError:
    status = {
        "invalid_record": 15,
        "duplicate_record": 15,
        "unsupported_variant": 16,
        "missing_record": 21,
        "uri_mismatch": 23,
        "binding_mismatch": 8,
        "nonce_mismatch": 11,
        "binding_unsupported": 9,
        "nonce_unsupported": 12,
        "key_unavailable": 6,
    }.get(error.code, 15)
    if error.code == "unsupported_variant" and str(error) in (
        "Invalid CKC material length",
        "CKC body is shorter than its logical fields",
    ):
        status = 15
    return CanonicalError("CKC processing", 6, status)


class CKCDecoder:
    """Decrypt one wire chain and decode records in their protocol order.

    Claiming the pending request and changing its parent mode are observable
    effects. Their callbacks run at the exact record boundary, including when
    decoding a later record fails. Framing rejection has neither effect.
    """

    material_tags = (
        ckc.KEY_MATERIAL,
        ckc.KEY_MATERIAL_C548,
        ckc.KEY_NO_MEDIA,
        ckc.KEY_SHA1,
    )

    def decode(
        self,
        wire: bytes,
        body_key: bytes,
        *,
        parent_mode: int,
        claim_request: Callable[[], None],
        update_parent_mode: Callable[[int], None],
    ) -> ckc.Ckc:
        if (
            len(wire) < 44
            or wire[:4] != b"\0\0\0\1"
            or int.from_bytes(wire[24:28], "big") != len(wire) - 28
        ):
            raise CanonicalError("CKC processing", 5, 2)
        encrypted, iv = wire[28:], wire[8:24]
        plaintext = AES.new(body_key, AES.MODE_CBC, iv).decrypt(
            encrypted[: len(encrypted) & ~15]
        )
        records, offset, presence = [], 0, 0
        while offset < len(encrypted):
            if offset + 16 > len(plaintext):
                raise CanonicalError("CKC processing", 6, 15)
            tag = int.from_bytes(plaintext[offset : offset + 8], "big")
            padded = int.from_bytes(plaintext[offset + 8 : offset + 12], "big")
            size = int.from_bytes(plaintext[offset + 12 : offset + 16], "big")
            if padded < size or padded > len(encrypted) - offset - 16:
                raise CanonicalError("CKC processing", 6, 15)
            bit = ckc._PRESENCE.get(tag, 0)
            if bit & presence or (tag == ckc.KEY_MATERIAL_C548 and presence & 0x41):
                raise CanonicalError("CKC processing", 6, 15)
            presence |= bit
            if tag in self.material_tags:
                claim_request()
            if tag == ckc.KEY_SHA1 and padded < 80:
                raise CanonicalError("CKC processing", 6, 15)
            if padded & 15:
                raise CanonicalError("CKC processing", 6, 15)
            body = plaintext[offset + 16 : offset + 16 + padded]
            records.append(ckc.Record(tag, padded, size, body))
            try:
                prefix = ckc.Ckc(tuple(records))
                fields = ckc.decode_fields(prefix, parent_mode)
                parent_mode = fields.parent_mode
                update_parent_mode(parent_mode)
            except ckc.CkcError as error:
                raise license_error(error) from error
            offset += 16 + padded
        return ckc.Ckc(tuple(records))
