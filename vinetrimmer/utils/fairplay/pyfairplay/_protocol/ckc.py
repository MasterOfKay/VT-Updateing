"""Canonical CKC wire cryptography and logical record decoding.

The runtime consumes protocol bytes and explicit request state. SHA-1 and AES
are standard primitives; no executable image, native library, capture table or
input-specific implementation is loaded here.
"""

from dataclasses import dataclass
from hashlib import sha1
from hmac import compare_digest
from struct import iter_unpack, unpack_from

from Crypto.Cipher import AES

KEY_MATERIAL = 0x58B38165AF0E3D5A
KEY_MATERIAL_C548 = 0xC548FE97476B5220
KEY_NO_MEDIA = 0x1C90105F9C07D508
KEY_SHA1 = 0x657F8B8DA628EF83
SESSION_KEY_VERSION_USED = 0x42CA089E8E9FA924
RETURN_REQUEST = 0x19F9D4E5AB7609CB
MESSAGE = 0xEA74C4645D5EFEE9
NONCE = 0x47AA7AD3440577DE
URL = 0x1BF7F53F5D5D5A1F
VALUE = 0xC392EC5891EFA7D0
CONTROL = 0x6375D9727060218C
CONTROL_4160 = 0x416075AA9EEB9BAC
CONTROL_47AC = 0x47ACF6A418CD091A
CONTROL_5DD7 = 0x5DD7DCA2F0B52D19
SELECTOR = 0x2E52F1530D8DDB4A
AUXILIARY_39E8 = 0x39E8AE047D564496
AUXILIARY_644C = 0x644CB1DAC0313250
OPAQUE = 0xA4459E70B3C3689B
E6 = 0xE6D0A3E72C92A4EF
_U64 = (1 << 64) - 1
_SIZES = {SELECTOR: 16, AUXILIARY_644C: 16, CONTROL_47AC: 16, SESSION_KEY_VERSION_USED: 16}
_PRESENCE = {
    KEY_MATERIAL: 0x1,
    KEY_NO_MEDIA: 0x1,
    KEY_MATERIAL_C548: 0x40,
    KEY_SHA1: 0x80,
    MESSAGE: 0x4,
    NONCE: 0x2,
    URL: 0x8,
    VALUE: 0x200,
    CONTROL: 0x100,
    CONTROL_4160: 0x100,
    CONTROL_47AC: 0x100,
    CONTROL_5DD7: 0x100,
    SELECTOR: 0x4000,
    AUXILIARY_39E8: 0x20000,
    AUXILIARY_644C: 0x10000,
    OPAQUE: 0x8000,
    E6: 0x10,
}


class CkcError(ValueError):
    """Malformed CKC data or a failed logical license predicate."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _bytes(value: bytes | bytearray | memoryview, name: str, size: int | None = None) -> bytes:
    try:
        result = memoryview(value).tobytes()
    except TypeError as exc:
        raise TypeError(name + " must be bytes-like") from exc
    if size is not None and len(result) != size:
        raise ValueError("%s must contain exactly %d bytes" % (name, size))
    return result


def body_key(sk: bytes, message44: bytes) -> bytes:
    """AES128_ENCRYPT(key=SHA1(M44)[:16], plaintext=SK)."""
    sk = _bytes(sk, "SK", 16)
    message44 = _bytes(message44, "M44", 44)
    return AES.new(sha1(message44).digest()[:16], AES.MODE_ECB).encrypt(sk)


@dataclass(frozen=True)
class Record:
    identifier: int
    padded_size: int
    data_size: int
    body: bytes

    @property
    def data(self) -> bytes:
        return self.body[: self.data_size]


@dataclass(frozen=True)
class Ckc:
    records: tuple[Record, ...]


def decode_records(plaintext: bytes) -> tuple[Record, ...]:
    """Decode BE64/BE32/BE32 framing, retaining uninterpreted padded bodies."""
    plaintext = _bytes(plaintext, "CKC plaintext")
    records = []
    offset = 0
    while offset < len(plaintext):
        if len(plaintext) - offset < 16:
            raise CkcError("invalid_record", "Truncated CKC record header")
        identifier, padded, size = unpack_from(">QII", plaintext, offset)
        if padded < size or padded & 15 or padded > len(plaintext) - offset - 16:
            raise CkcError("invalid_record", "Invalid CKC record extent")
        records.append(
            Record(
                identifier,
                padded,
                size,
                plaintext[offset + 16 : offset + 16 + padded],
            )
        )
        offset += 16 + padded
    return tuple(records)


@dataclass(frozen=True)
class Auxiliary:
    identifier: int
    word0: int = 0
    word4: int = 0
    word8: int = 0


@dataclass(frozen=True)
class Fields:
    presence: int
    key_identifier: int
    key_type: int
    parent_mode: int
    iv: bytes | None
    material: bytes | None
    url: bytes | None
    value: int
    message: bytes | None
    nonce: bytes | None
    auxiliary: tuple[Auxiliary, ...]


def _prefix(body: bytes, size: int) -> bytes:
    if len(body) < size:
        raise CkcError(
            "unsupported_variant", "CKC body is shorter than its logical fields"
        )
    return body[:size]


def _be32(body: bytes, offset: int = 0) -> int:
    _prefix(body, offset + 4)
    return int.from_bytes(body[offset : offset + 4], "big")


def decode_sha1_record(body: bytes) -> tuple[bytes, bytes]:
    """Check the layout of a 657F record body and return the IV and the wrapped content key that it holds."""
    body = _bytes(body, "SHA-1 record body")
    padded = len(body)
    if padded < 72 or padded > 0xFFFFFFFF or padded & 15:
        raise CkcError("unsupported_variant", "Invalid SHA-1 record padded extent")
    if _be32(body, 40) != 1:
        raise CkcError("unsupported_variant", "Unsupported SHA-1 record version")
    payload = (_be32(body) - 20) & 0xFFFFFFFF
    scalar4, scalar60 = _be32(body, 4), _be32(body, 60)
    if (
        payload > padded - 60
        or scalar60 > padded - 72
        or scalar4 > padded - 72 - scalar60
    ):
        raise CkcError("unsupported_variant", "Invalid SHA-1 record variable fields")
    return body[8:24], body[24:40]


def decode_auxiliary(identifier: int, body: bytes) -> Auxiliary:
    body = _bytes(body, "auxiliary body")
    minimum = (
        8
        if identifier == SELECTOR
        else 12 if identifier in (CONTROL_47AC, CONTROL_5DD7) else 4
    )
    _prefix(body, minimum)
    word0 = _be32(body)
    if identifier == SELECTOR:
        value = int.from_bytes(body[:8], "big")
        if value not in (0xEF72894CA7895B78, 0x40791AC78BD5C571, 0x285A0863BBA8E1D3):
            raise CkcError("unsupported_variant", "Unsupported CKC selector")
        return Auxiliary(identifier, word0=word0)
    if identifier == CONTROL_47AC:
        return Auxiliary(
            identifier, word0=word0, word4=_be32(body, 4), word8=_be32(body, 8)
        )
    if identifier not in (AUXILIARY_39E8, AUXILIARY_644C, CONTROL_5DD7):
        raise CkcError("unsupported_variant", "Unknown auxiliary record")
    if word0 != 1:
        raise CkcError("unsupported_variant", "Unsupported auxiliary version")
    if identifier == CONTROL_5DD7:
        return Auxiliary(
            identifier,
            word0=word0,
            word4=_be32(body, 4),
            word8=_be32(body, 8),
        )
    return Auxiliary(identifier, word0=word0)


def decode_fields(ckc: Ckc, parent_mode: int = 0) -> Fields:
    """Apply protocol tag semantics and the native duplicate-class rules."""
    if not isinstance(ckc, Ckc):
        raise TypeError("ckc must be a parsed Ckc")
    if type(parent_mode) is not int or not 0 <= parent_mode <= 255:
        raise ValueError("parent mode must be an unsigned byte")
    presence = key_identifier = key_type = value = 0
    iv = material = url = message = nonce = None
    auxiliary = []
    for record in ckc.records:
        tag, body = record.identifier, record.body
        bit = _PRESENCE.get(tag, 0)
        if bit & presence or (tag == KEY_MATERIAL_C548 and presence & 0x41):
            raise CkcError("duplicate_record", "Duplicate CKC record class")
        presence |= bit
        if record.data_size != _SIZES.get(tag, record.data_size):
            raise CkcError("unsupported_variant", "Invalid CKC record length")
        if tag in (KEY_MATERIAL, KEY_MATERIAL_C548, KEY_NO_MEDIA):
            if record.data_size != 32:
                raise CkcError("unsupported_variant", "Invalid CKC material length")
            _prefix(body, 32)
            key_identifier, key_type = tag, 1
            iv, material = body[:16], body[16:32]
            if tag == KEY_NO_MEDIA:
                parent_mode = 1
        elif tag == KEY_SHA1:
            if (
                _be32(body) != 0x20
                or record.data_size != 72 + _be32(body, 4)
                or _be32(body, 44) != 0xEEAF6EA4
            ):
                raise CkcError("unsupported_variant", "Invalid extended key record layout")
            key_type = 1
            # the content key here is wrapped with the 657F mask, not SK alone;
            # media.derive applies plain SK only, so CanonicalSession.parse_ckc
            # refuses a CKC whose content key is in this record alone
            extended_iv, extended_material = decode_sha1_record(body)
            if material is None:
                # the 32-byte key record wins when a CKC carries both
                key_identifier, iv, material = tag, extended_iv, extended_material
        elif tag == MESSAGE:
            message = record.data
        elif tag == NONCE:
            nonce = record.data
        elif tag == URL:
            url = record.data
        elif tag == VALUE:
            value = int.from_bytes(_prefix(body, 8), "big")
        elif tag == CONTROL:
            _prefix(body, 32)
            version, word4 = _be32(body), _be32(body, 4)
            if version not in (1, 2):
                raise CkcError("unsupported_variant", "Unsupported CKC control version")
            if record.data_size != (32 if version == 1 else 48) or word4:
                raise CkcError("unsupported_variant", "Invalid CKC control layout")
        elif tag in (
            SELECTOR,
            AUXILIARY_39E8,
            AUXILIARY_644C,
            CONTROL_47AC,
            CONTROL_5DD7,
        ):
            auxiliary.append(decode_auxiliary(tag, body))
        elif tag == OPAQUE:
            _prefix(body, 1)
        elif tag == E6:
            if not 1 <= _be32(body, 4) <= 10:
                raise CkcError("unsupported_variant", "Unsupported CKC E6 selector")
    return Fields(
        presence,
        key_identifier,
        key_type,
        parent_mode,
        iv,
        material,
        url,
        value,
        message,
        nonce,
        tuple(auxiliary),
    )


def validate_binding(
    ckc: Ckc, request_uri: bytes, message44: bytes, nonce8: bytes, *, parent_mode: int = 0
) -> Fields:
    """Check exact URI, M44 echo and nonce before any media construction."""
    request_uri = _bytes(request_uri, "request URI")
    message44 = _bytes(message44, "M44", 44)
    nonce8 = _bytes(nonce8, "session nonce", 8)
    fields = decode_fields(ckc, parent_mode)
    if not fields.presence & 0x20C1:
        raise CkcError("missing_record", "CKC contains no supported key record")
    if fields.url is None or fields.message is None or fields.nonce is None:
        raise CkcError("missing_record", "CKC requires URI, M44 echo and nonce records")
    if not compare_digest(fields.url, request_uri):
        raise CkcError("uri_mismatch", "CKC URI does not match the request")
    if len(fields.message) != 44:
        raise CkcError("binding_unsupported", "CKC M44 body is too short")
    if not compare_digest(fields.message, message44):
        raise CkcError("binding_mismatch", "CKC M44 echo does not match the request")
    if len(fields.nonce) != 8:
        raise CkcError("nonce_unsupported", "CKC nonce body is too short")
    if not compare_digest(fields.nonce, nonce8):
        raise CkcError("nonce_mismatch", "CKC nonce does not match the request")
    return fields


def validate_returns(ckc: Ckc, spc_body: bytes) -> None:
    """Check that the CKC returns each record of the SPC return request with the value the SPC sent."""
    sent = {record.identifier: record.data for record in decode_records(spc_body)}
    returned = {record.identifier: record.data for record in ckc.records}
    for (tag,) in iter_unpack(">Q", sent.get(RETURN_REQUEST, b"")):
        if returned.get(tag) != sent.get(tag):
            raise CkcError("missing_record", "CKC does not return a requested record")


def validate_controls(fields: Fields, request_tick: int, current_tick: int) -> Fields:
    """Validate deferred duration predicates with uint64-wrapped addition."""
    for name, value in (("request tick", request_tick), ("current tick", current_tick)):
        if type(value) is not int or not 0 <= value <= _U64:
            raise ValueError(name + " must be uint64")
    for record in fields.auxiliary:
        if record.identifier not in (CONTROL_47AC, CONTROL_5DD7):
            continue
        if fields.key_type not in (1, 2):
            raise CkcError(
                "unsupported_variant",
                "Control record cannot be used with this key type",
            )
        admits = lambda duration: (request_tick + duration) & _U64 >= current_tick
        if record.identifier == CONTROL_47AC:
            selector = record.word8
            if selector in (0, 0x3DF2D9FB, 0x18F06048):
                accepted = True
            elif selector == 0x1A4BDE7E:
                accepted = admits(record.word0)
            elif selector == 0x3DFE45A0:
                accepted = admits(record.word4)
            elif selector == 0x27B59BDE:
                accepted = admits(record.word0) and admits(record.word4)
            else:
                accepted = False
        else:
            accepted = admits(record.word4) if record.word4 else bool(record.word8)
        if not accepted:
            raise CkcError(
                "unsupported_variant", "CKC control predicate rejected the license"
            )
    return fields
