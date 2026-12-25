"""Complete custom SPC arithmetic, composed with the standard hash primitives."""

from dataclasses import dataclass
from hashlib import sha1
import hmac

from .._data.parameters import ARENA, PLATFORM_HMAC_KEY, AppendedLayout
from .._arithmetic.parent import ParentMaterialCipher
from .._arithmetic.overwrite import IdentityDigestCipher
from .._arithmetic.representation import AddressEncoding
from .._data.representations import (
    PARENT_SELECTOR,
    PARENT_LANE_XOR,
    IDENTITY_SELECTOR,
)
from .._protocol.request import RequestContext
from .._protocol.spc import (
    RecordProducers,
    auxiliary_fields,
    certificate_extension,
    gestalt_word,
)
from .._crypto.seed16 import seed16
from .._crypto.session_seal import seal_of

MASK32 = 0xFFFFFFFF
MASK64 = (1 << 64) - 1
OID03 = bytes.fromhex("2a864886f76364060d0103")
OID04 = bytes.fromhex("2a864886f76364060d0104")


_PARENT_ENCODING = AddressEncoding(PARENT_SELECTOR, PARENT_LANE_XOR, clear_sign=True)
_PARENT_CIPHER = ParentMaterialCipher()
_IDENTITY_CIPHER = IdentityDigestCipher()
_IDENTITY_ENCODING = AddressEncoding(IDENTITY_SELECTOR)


def address_xor16(data: bytes, address: int, word: int) -> bytes:
    return _PARENT_ENCODING.transform(data, address, word)


@dataclass(frozen=True)
class ParentTrailer:
    """The parent's reversed 23-byte padding stream in its wire representation."""

    counter_address: int

    def serialize(self) -> bytes:
        seed = ((self.counter_address ^ 7) + 0x7C) & 255
        result = bytearray()
        for offset in range(22, -1, -1):
            value = (seed + offset) & 255
            factor = ((value + 0x7D) & 255) ^ 0xBA
            result.append(((value + 0x8E) * factor) & 255)
        return bytes(result)


def parent_wipe23(counter_address: int) -> bytes:
    return ParentTrailer(counter_address).serialize()


def parent67(request: RequestContext) -> bytes:
    layout = ARENA["license"]["parent"]
    source = request.parent_source
    raw = _PARENT_CIPHER.encrypt(source.bytes)
    encoded = b"".join(
        address_xor16(
            raw[i : i + 16], layout["parent_address"] + i, request.session_words[48]
        )
        for i in range(0, 64, 16)
    )
    return encoded + parent_wipe23(layout["wipe_counter_address"])[:3]


def platform36(certificate: bytes, gestalt: tuple[int, ...]) -> bytes:
    source = certificate_extension(certificate, OID03)
    if not 1 <= len(source) <= 60:
        raise ValueError("Unsupported platform extension extent")
    inner = hmac.digest(PLATFORM_HMAC_KEY, source, "sha256")
    digest = hmac.digest(PLATFORM_HMAC_KEY, b"\0\0\0\1" + inner, "sha256")
    return (
        b"\0\0\0\1\0\0\0\3"
        + digest[:16]
        + bytes(8)
        + gestalt_word(gestalt).to_bytes(4, "big")
    )


def append_block64(auxiliary21: bytes) -> bytes:
    auxiliary21 = bytes(auxiliary21)
    if len(auxiliary21) != 21:
        raise ValueError("Auxiliary hash input must contain 21 bytes")
    block = bytearray(auxiliary21 + b"\x80" + bytes(42))
    for group in range(2):
        value = (
            sum(
                int.from_bytes(block[4 * i : 4 * i + 4], "big")
                for i in range(7 * group, 7 * group + 7)
            )
            & MASK32
        )
        for _ in range(16):
            value = value >> 1 if value & 1 else ((value * 3 + 1) & MASK32) % 0x307BBFF5
        block[56 + 4 * group : 60 + 4 * group] = value.to_bytes(4, "little")
    return bytes(block)


def append_hash21(auxiliary21: bytes) -> bytes:
    return bytes(v ^ 0x75 for v in sha1(append_block64(auxiliary21)).digest())


def incoming21(request: RequestContext, uuid37: bytes, certificate: bytes, address: int) -> bytes:
    extension = certificate_extension(certificate, OID03)
    if len(extension) < 20:
        raise ValueError("Certificate identity extension is too short")
    digest = sha1(
        bytes(uuid37) + request.retained_material.variable_field[37:40] + extension[:20]
    ).digest()
    prefix = _IDENTITY_CIPHER.encrypt_digest(digest[:16], address)
    suffix = bytes(
        digest[index] ^ _IDENTITY_ENCODING.mask(address + index, index & 15)
        for index in range(16, 20)
    )
    return prefix + suffix + bytes((request.field587[132],))


def append112(request: RequestContext, uuid37: bytes, certificate: bytes, layout: AppendedLayout) -> bytes:
    """The [SK...R1] record: the secret of its D function for a certificate with a seal, else the derived secret."""
    from .._protocol.envelope import rsa_modulus
    from .._arithmetic.append import AppendInputs, append112 as construct

    aux16, aux21, _ = auxiliary_fields(request.field587)
    seal = seal_of(certificate)
    parent_address = layout["constructor"]["parent_address"]
    raw_parent = _PARENT_CIPHER.encrypt(request.parent_source.bytes)
    encoded_parent = b"".join(
        address_xor16(
            raw_parent[i : i + 16],
            parent_address + i,
            request.session_words[48],
        )
        for i in range(0, 64, 16)
    )
    c = layout["constructor"]
    address = layout["field587_address"] + 112
    material: AppendInputs = dict(
        cert_seed16=seed16(
            rsa_modulus(certificate), certificate_extension(certificate, OID04)
        ),
        hash20=append_hash21(aux21),
        parent64=encoded_parent,
        aux16=aux16,
        incoming21=incoming21(request, uuid37, certificate, address),
        iv16=request.retained_material.intermediate,
        message44=request.message44,
        session_words=request.session_words,
        body_key16=seal.key(aux21) if seal is not None else b"",
    )
    metadata = dict(
        frame_address=c["frame_address"],
        context_address=c["context_address"],
        work_address=c["work_address"],
        cert_address=layout["certificate"]["output_address"],
        message_address=layout["hash"]["output_address"],
        parent_address=c["parent_address"],
        incoming_address=address,
        aux16_address=layout["aux16"]["output_address"],
        iv_address=c["iv_address"],
        output_address=c["output_address"],
        state_address=layout["aux16"]["output_address"] - 0x38,
    )
    return construct(material, metadata)


KERNELS: RecordProducers = {"platform36": platform36, "append112": append112}
