"""Canonical logical SPC construction with standard Python cryptography.

All random material is supplied by the single request generator. Fixed integer
coordinates describe the native representation and filler; they never select
an input-specific implementation. No image, C library, emulator or capture is
read by this module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import hashlib
import struct
from typing import TYPE_CHECKING, TypedDict

from Crypto.Cipher import AES

from .._protocol import constants as K
from .._protocol.plans import MAIN_PLAN, MainPlan, SpcForm, append_plan, main_plan
from .._arithmetic.representation import AddressEncoding

if TYPE_CHECKING:
    from .._data.parameters import AppendedLayout, Arena
    from .._protocol.certificate import ApplicationCertificate
    from .._protocol.request import RequestContext

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF
SOURCE_AES_KEY = bytes.fromhex("17237788d164083e2289fa183d37e8f5")
BLOB_AES_KEY = bytes.fromhex("f715c8febb21243c64c45613cf9242d5")
D8_AES_KEY = bytes.fromhex("cfa9e335802e3f7215af0fa0f72e2afb")
D8_INPUT_XOR = bytes.fromhex("4047524932ff695dd897970b145f3ab7")
MAIN_DECOY_MASK = bytes.fromhex("176ac8ed3fd8c4ebb366e828dba9491b")
APPEND_FIELD_MASK = bytes.fromhex("fcb62dfa4645b4964e499bc86273983e")
APPEND_GAP_MASK = bytes.fromhex("9f3bea3866f33594179bf980031f2a62")
RETURN_TAGS = b"".join(struct.pack(">Q", K.MAIN_IDENTIFIERS[i]) for i in (2, 3, 12))
_MAIN_FILL = AddressEncoding(K.MAIN_FILL_SELECTOR, clear_sign=True)
_APPEND_FILL = AddressEncoding(K.APPEND_FILL_SELECTOR, clear_sign=True)
_PADDING_ENCODING = AddressEncoding(K.PADDING_SELECTOR, clear_sign=True)


def _n(value: int | str) -> int:
    return int(value, 0) if isinstance(value, str) else int(value)


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def source_cipher(source: bytes, output_size: int | None = None) -> bytes:
    source = bytes(source)
    if not source or len(source) % 16 or len(source) > 48:
        raise ValueError("The source cipher needs one to three complete blocks")
    if output_size is None:
        output_size = len(source)
    if not 0 <= output_size <= len(source):
        raise ValueError("Invalid source cipher prefix")
    return AES.new(SOURCE_AES_KEY, AES.MODE_CBC, K.SOURCE_AES_IV).encrypt(source)[
        :output_size
    ]


def message44(field587: bytes) -> bytes:
    field587 = bytes(field587)
    if len(field587) != 587:
        raise ValueError("Expected the complete 587-byte field")
    offset = (4 * field587[0]) % 503
    return source_cipher(field587[offset : offset + 48], 44)


def auxiliary_fields(field587: bytes) -> tuple[bytes, bytes, bytes]:
    field587 = bytes(field587)
    if len(field587) != 587:
        raise ValueError("Expected the complete 587-byte field")
    a = (4 * field587[55]) % 496
    b = (4 * field587[359]) % 499
    c = (4 * field587[98]) % 500
    return (
        source_cipher(field587[a : a + 16]),
        source_cipher(field587[b : b + 32], 21),
        source_cipher(field587[c : c + 32]),
    )


def spc_sk(retained: bytes) -> bytes:
    retained = bytes(retained)
    if len(retained) != 16:
        raise ValueError("Expected 16 retained bytes")
    return AES.new(D8_AES_KEY, AES.MODE_ECB).encrypt(_xor(retained, D8_INPUT_XOR))


def blob88(intermediate16: bytes, certificate: bytes, source32: bytes, client8: bytes = K.BLOB_CLIENT) -> bytes:
    intermediate16, certificate, source32 = (
        bytes(intermediate16),
        bytes(certificate),
        bytes(source32),
    )
    if len(intermediate16) != 16 or len(source32) != 32 or not certificate:
        raise ValueError("Invalid blob80 inputs")
    plain = (
        intermediate16
        + client8
        + hashlib.sha1(certificate).digest()
        + struct.pack(">I", 32)
        + source32
    )
    return struct.pack(">II", 2, 80) + AES.new(
        BLOB_AES_KEY, AES.MODE_CBC, K.BLOB_AES_IV
    ).encrypt(plain)


def _der_take(data: bytes, offset: int, wanted: int) -> tuple[bytes, int]:
    if offset < 0 or offset + 2 > len(data) or data[offset] != wanted:
        raise ValueError("Malformed DER container")
    count = data[offset + 1]
    head = offset + 2
    if count & 128:
        octets = count & 127
        if not octets or octets > 8 or head + octets > len(data) or data[head] == 0:
            raise ValueError("Malformed DER length")
        count = int.from_bytes(data[head : head + octets], "big")
        head += octets
        if count < 128:
            raise ValueError("Nonminimal DER length")
    end = head + count
    if end > len(data):
        raise ValueError("Truncated DER value")
    return data[head:end], end


def certificate_extension(certificate: bytes, oid: bytes) -> bytes:
    """Version-one Apple extension payload, with its version byte removed."""
    certificate, oid = bytes(certificate), bytes(oid)
    outer, end = _der_take(certificate, 0, 0x30)
    if end != len(certificate):
        raise ValueError("Trailing certificate bytes")
    tbs, offset = _der_take(outer, 0, 0x30)
    _, offset = _der_take(outer, offset, 0x30)
    signature, offset = _der_take(outer, offset, 3)
    if offset != len(outer) or not signature or signature[0] > 7:
        raise ValueError("Malformed certificate signature container")
    version, offset = _der_take(tbs, 0, 0xA0)
    value, end = _der_take(version, 0, 2)
    if end != len(version) or value != b"\x02":
        raise ValueError("Expected a v3 certificate")
    serial, offset = _der_take(tbs, offset, 2)
    if not serial:
        raise ValueError("Empty certificate serial")
    for _ in range(5):
        _, offset = _der_take(tbs, offset, 0x30)
    for tag in (0x81, 0x82):
        if offset < len(tbs) and tbs[offset] == tag:
            _, offset = _der_take(tbs, offset, tag)
    container, offset = _der_take(tbs, offset, 0xA3)
    if offset != len(tbs):
        raise ValueError("Trailing certificate fields")
    extensions, end = _der_take(container, 0, 0x30)
    if end != len(container):
        raise ValueError("Trailing extension container")
    offset = 0
    found = None
    while offset < len(extensions):
        extension, offset = _der_take(extensions, offset, 0x30)
        ext_oid, j = _der_take(extension, 0, 6)
        if j < len(extension) and extension[j] == 1:
            critical, j = _der_take(extension, j, 1)
            if critical != b"\xff":
                raise ValueError("Invalid critical extension")
        content, j = _der_take(extension, j, 4)
        if j != len(extension):
            raise ValueError("Trailing extension bytes")
        if ext_oid == oid:
            if found is not None:
                raise ValueError("Duplicate requested extension")
            found = content
    if found is None or not found or found[0] != 1 or len(found) > 61:
        raise ValueError("Missing or unsupported version-one extension")
    return found[1:]


def gestalt_word(replies: tuple[int, ...]) -> int:
    if len(replies) != 3 or any(
        type(x) is not int or not 0 <= x <= MASK32 for x in replies
    ):
        raise ValueError("Expected three uint32 platform replies")
    return ((replies[0] << 16) | (replies[1] << 8) | replies[2]) & MASK32


def select_version(requested: Iterable[int]) -> bytes:
    requested = tuple(requested)
    if not requested or any(
        type(x) is not int or not 0 <= x <= MASK32 for x in requested
    ):
        raise ValueError("Expected at least one requested uint32 version")
    selected = next(
        (version for version in K.VERSION_PREFERENCES if version in requested),
        K.VERSION_FALLBACK,
    )
    return struct.pack(">I", selected)


def protocol_versions(requested: Iterable[int], version: int) -> tuple[bytes, bytes]:
    """Version used and supported bytes for an SPC of container version 1, or of version 2 or 3."""
    if version == 1:
        return select_version(requested), struct.pack(">I", K.LOCAL_VERSION)
    requested = tuple(requested)
    if not requested or any(
        type(x) is not int or not 1 <= x <= MASK32 for x in requested
    ):
        raise ValueError("Expected at least one positive uint32 protocol version")
    unique = dict.fromkeys(requested)
    if len(unique) >= 100:
        raise ValueError("Protocol versions list exceeds 99 entries")
    return struct.pack(">I", max(unique)), struct.pack(f">{len(unique)}I", *unique)


def revocation_field(revocation: bytes) -> bytes:
    revocation = bytes(revocation)
    if len(revocation) < 12 or len(revocation) - 8 > MASK32:
        raise ValueError("Malformed revocation container")
    version, size = struct.unpack_from(">II", revocation)
    if version != 1 or size != len(revocation) - 8:
        raise ValueError("Malformed revocation container")
    return revocation[8:12] + K.REVOCATION_SUFFIX


def time_field(seconds: int, initial_token: int) -> bytes:
    for value in (seconds, initial_token):
        if type(value) is not int or not 0 <= value <= MASK64:
            raise ValueError("Time field exceeds its word width")
    return struct.pack(">IIQ", seconds & MASK32, K.TIME_MODE_SELECTED, initial_token)


def _fill(size: int, address: int, word: int, append: bool = False) -> bytearray:
    if size < 0 or address < 0 or address + size > MASK64:
        raise ValueError("Filler address extent overflows")
    encoding = _APPEND_FILL if append else _MAIN_FILL
    return bytearray(encoding.mask(address + i, i & 15, word) for i in range(size))


def _normalize_padding(data: bytearray, start: int, address: int, word39: int) -> None:
    for i in range(start, len(data)):
        data[i] ^= _PADDING_ENCODING.mask(address + i, i & 15, word39)


def _reserve_tail(used: bytearray, candidate: int, append: bool) -> int:
    for i in range(255 if append else 256):
        value = (candidate + i) & 255
        bit = 1 << (value & 7)
        if not used[value >> 3] & bit:
            used[value >> 3] |= bit
            return value
    if append:
        return (candidate - 1) & 255
    raise ValueError("SPC decoy identifier tails are exhausted")


def decoy_gap(
    size: int, address: int, word: int, used: bytearray, *, append: bool = False
) -> bytes:
    if size < 32 or size & 15 or size > MASK32 or address & 15:
        raise ValueError("Invalid decoy gap")
    physical = _fill(size, address, word, append)
    mask = APPEND_GAP_MASK if append else MAIN_DECOY_MASK
    first = physical[0] ^ mask[0] if append else physical[0]
    selector = first if append else first ^ 0x17
    output = bytearray(b ^ mask[i & 15] for i, b in enumerate(physical))
    offset = 0
    while offset < size:
        remaining = (size - offset) // 16
        consumed = 2 + selector % (remaining - 1)
        if remaining - consumed == 1:
            consumed = remaining
        padded = (consumed - 1) * 16
        candidate = _fill(8, address + offset, word, append)[7] ^ mask[7]
        output[offset + 7] = _reserve_tail(used, candidate, append)
        struct.pack_into(">II", output, offset + 8, padded, selector % padded)
        offset += consumed * 16
    return bytes(output)


def taglist64(uri_size: int, words: tuple[int, ...], address: int, plan: MainPlan = MAIN_PLAN) -> bytes:
    padded, gaps, total = main_plan(words[2], uri_size, policy=plan.policy)
    if address & 15 or address + total > MASK64:
        raise ValueError("Invalid main SPC address")
    out = bytearray(RETURN_TAGS)
    used = bytearray(K.MAIN_USED_TAILS)
    offset = count = 0
    for i in range(len(padded)):
        if count >= 5:
            break
        offset += 16 + padded[i]
        gap = gaps[i] * 16
        if gap:
            data = decoy_gap(gap, address + offset, words[47], used)
            cursor = 0
            while cursor < gap and count < 5:
                extent = int.from_bytes(data[cursor + 8 : cursor + 12], "big")
                if data[cursor + 7] & 1:
                    out.extend(data[cursor : cursor + 8])
                    count += 1
                cursor += 16 + extent
        offset += gap
    if count < 5:
        raise ValueError(f"SPC return-request list holds {count} of 5 decoy tags")
    return bytes(out)


def return_list(plan: MainPlan, uri_size: int, words: tuple[int, ...], address: int) -> bytes:
    """The return-request list of a plan: the three tags and five decoy tags of its gaps, or the three tags alone."""
    return taglist64(uri_size, words, address, plan) if plan.gaps else RETURN_TAGS


def serialize_main(
    fields: tuple[bytes, ...], words: tuple[int, ...], address: int, plan: MainPlan = MAIN_PLAN
) -> bytes:
    fields = tuple(bytes(v) for v in fields)
    if len(fields) != len(plan.identifiers) or len(words) != 128:
        raise ValueError("Invalid main SPC field set")
    if any(n is not None and len(f) != n for n, f in zip(plan.widths, fields)):
        raise ValueError("Incorrect main SPC field width")
    padded, gaps, total = main_plan(words[2], len(fields[2]), policy=plan.policy)
    if address & 15 or address + total > MASK64:
        raise ValueError("Invalid main SPC address")
    out = bytearray()
    used = bytearray(K.MAIN_USED_TAILS)
    for i, (field, n, gap) in enumerate(zip(fields, padded, gaps)):
        if len(field) > n:
            raise ValueError("SPC field exceeds padding extent")
        payload_address = address + len(out) + 16
        data = _fill(n, payload_address, words[47])
        if i in plan.normalized:
            _normalize_padding(data, len(field), payload_address, words[39])
        data[: len(field)] = field
        out.extend(struct.pack(">QII", plan.identifiers[i], n, len(field)) + data)
        if gap:
            out.extend(decoy_gap(16 * gap, address + len(out), words[47], used))
    if len(out) != total:
        raise AssertionError("SPC main plan extent mismatch")
    return bytes(out)


def serialize_append(fields: tuple[bytes, ...], words: tuple[int, ...], address: int) -> bytes:
    fields = tuple(bytes(v) for v in fields)
    if (
        len(fields) != 3
        or tuple(map(len, fields)) != (16, 112, 21)
        or len(words) != 128
    ):
        raise ValueError("Invalid appended SPC field set")
    padded, gaps, total = append_plan(words[13])
    if address & 15 or address + total > MASK64:
        raise ValueError("Invalid appended SPC address")
    out = _fill(total, address, words[27], True)
    used = bytearray(K.APPEND_USED_TAILS)
    offset = 0
    for i, (field, n, gap) in enumerate(zip(fields, padded, gaps)):
        if len(field) > n:
            raise ValueError("Appended SPC field exceeds padding extent")
        struct.pack_into(">QII", out, offset, K.APPEND_IDENTIFIERS[i], n, len(field))
        data = out[offset + 16 : offset + 16 + n]
        if i == 1:
            for j in range(len(field), n):
                data[j] ^= APPEND_FIELD_MASK[j & 15]
        else:
            _normalize_padding(data, len(field), address + offset + 16, words[39])
        data[: len(field)] = field
        out[offset + 16 : offset + 16 + n] = data
        offset += 16 + n
        if gap:
            size = gap * 16
            out[offset : offset + size] = decoy_gap(
                size, address + offset, words[27], used, append=True
            )
            offset += size
    if offset != total:
        raise AssertionError("Appended SPC plan extent mismatch")
    return bytes(out)


def rsa2048_records(
    main: tuple[bytes, ...], appended: tuple[bytes, ...], words: tuple[int, ...], plan: MainPlan
) -> list[tuple[int, int, bytes]]:
    """Tag, padded extent and value of each record of an SPC body of a plan without gaps, in the order of a
    macOS-Intel SPC.

    The plans give the extents of the real records and their decoy gaps stay empty. The supported key formats
    follow the Security Level Report, and two or three short decoy records sit between two later records.
    """
    padded = main_plan(words[2], len(main[2]), len(main[5]), len(main[8]), plan.policy)[0] + append_plan(words[13])[0]
    identifiers = plan.identifiers + K.APPEND_IDENTIFIERS
    records = [(tag, n, bytes(v)) for tag, n, v in zip(identifiers, padded, (*main, *appended), strict=True)]
    draw = hashlib.shake_256(struct.pack(">II", words[2], words[13])).digest(160)
    formats = K.KEY_FORMATS_PAYLOAD_RSA2048
    records.insert(1, (K.KEY_FORMATS_IDENTIFIER, 16 * (len(formats) // 16 + 1 + draw[0] % 2), formats))
    offset = 2
    for _ in range(2 + draw[1] % 2):
        size = 5 + draw[offset] % 32
        tag = int.from_bytes(draw[offset + 1 : offset + 9], "big")
        decoy = (tag, -(-size // 16) * 16, draw[offset + 10 : offset + 10 + size])
        records.insert(2 + draw[offset + 9] % (len(records) - 2), decoy)
        offset += 10 + size
    return records


V3_R2_TAG = 0xDB30B89DCB5834B3
V3_SKR1_TAG = 0x697AF6213858562F


def video_pair_records(pair: tuple[bytes, bytes]) -> list[tuple[int, int, bytes]]:
    """The two SPC v3 records that carry the video session keys a KSM may use for cbcs video."""
    sk_r1_v3, r2_v3 = bytes(pair[0]), bytes(pair[1])
    if not sk_r1_v3 or len(sk_r1_v3) > 256 or not r2_v3 or len(r2_v3) > 64:
        raise ValueError("Video pair must hold 1-256 and 1-64 bytes")
    return [
        (V3_R2_TAG, 48, r2_v3),
        (V3_SKR1_TAG, 112, sk_r1_v3),
    ]


def serialize_records(records: list[tuple[int, int, bytes]], words: tuple[int, ...], address: int) -> bytes:
    """Records with the main filler in their padding, from ``address``."""
    out = bytearray()
    for tag, n, value in records:
        if len(value) > n:
            raise ValueError("SPC field exceeds padding extent")
        data = _fill(n, address + len(out) + 16, words[47])
        data[: len(value)] = value
        out.extend(struct.pack(">QII", tag, n, len(value)) + data)
    return bytes(out)


class RecordProducers(TypedDict):
    """The producers of the two custom certificate fields."""

    platform36: Callable[[bytes, tuple[int, ...]], bytes]
    append112: Callable[[RequestContext, bytes, bytes, AppendedLayout], bytes]


class SPCBuilder:
    """Assemble the main records, the three appended records and the envelope of one SPC form.

    Certificate, revocation data, platform replies and the form belong to the builder;
    fresh request material belongs to RequestContext. Record producers provide
    the protocol's two custom certificate fields through one fixed interface.
    The form (``plans.spc_form``) sets every value that differs between
    profiles, certificate sizes and container versions.
    """

    def __init__(
        self,
        certificate: ApplicationCertificate | bytes,
        revocation: bytes,
        platform: tuple[int, ...],
        layout: Arena,
        record_producers: RecordProducers,
        form: SpcForm,
    ) -> None:
        from .._protocol.certificate import ApplicationCertificate

        self.certificate = (
            certificate
            if isinstance(certificate, ApplicationCertificate)
            else ApplicationCertificate(bytes(certificate))
        )
        self.revocation = bytes(revocation)
        self.platform = tuple(platform)
        self.layout = layout
        self.record_producers = record_producers
        self.form = form

    def main_fields(
        self, request: RequestContext, content_id: bytes, versions: tuple[int, ...], later_seconds: int
    ) -> tuple[bytes, ...]:
        words = request.representation_words
        main = self.layout["main"]
        form = self.form
        _, _, source32 = auxiliary_fields(request.field587)
        transport = request.transport_random
        field40 = bytes(4) + bytes(transport.field40)[4:]
        used, supported = protocol_versions(versions, form.version)
        identity = (
            bytes(
                self.record_producers["platform36"](self.certificate.der, self.platform)
            )
            if form.identity
            else b""
        )
        fields = (
            form.security_level,
            spc_sk(request.retained),
            content_id,
            bytes(request.nonce),
            used,
            supported,
            K.VERSIONS_PAYLOAD,
            blob88(
                request.intermediate_after587,
                self.certificate.der,
                source32,
                form.blob_client,
            ),
            return_list(form.plan, len(content_id), words, _n(main["main_body_address"])),
            bytes(transport.field8),
            revocation_field(self.revocation) if form.build_capability is None else form.build_capability,
            time_field(later_seconds, request.initial_token),
            struct.pack(">Q", request.parent_source.token),
            field40,
            bytes(transport.field64_xor53)[:20],
            form.capabilities,
            form.platform_prefix
            + struct.pack(">I", gestalt_word(self.platform))
            + K.PLATFORM_SUFFIX,
            bytes(transport.field8_xor53),
            form.security_level[16:20],
            identity,
        )
        return tuple(fields[index] for index in form.plan.records)

    def appended_fields(self, request: RequestContext, identity: bytes) -> tuple[bytes, bytes, bytes]:
        auxiliary16, auxiliary21, _ = auxiliary_fields(request.field587)
        certificate_payload = bytes(
            self.record_producers["append112"](
                request, identity, self.certificate.der, self.layout["appended"]
            )
        )
        return auxiliary16, certificate_payload, auxiliary21

    def build(
        self,
        request: RequestContext,
        content_id: bytes,
        versions: tuple[int, ...],
        later_seconds: int,
        identity: bytes,
        video_pair: tuple[bytes, bytes] | None = None,
    ) -> bytes:
        content_id, identity = bytes(content_id), bytes(identity)
        if len(content_id) > MASK32 or len(identity) != 37:
            raise ValueError("Invalid SPC caller byte extent")
        words = request.representation_words
        if len(words) != 128:
            raise ValueError("Expected 128 representation words")
        fields = self.main_fields(request, content_id, versions, later_seconds)
        appended = self.appended_fields(request, identity)
        address = _n(self.layout["main"]["main_body_address"])
        plan = self.form.plan
        if not plan.gaps:
            records = rsa2048_records(fields, appended, words, plan)
            if video_pair is not None:
                records += video_pair_records(video_pair)
            return serialize_records(records, words, address)
        return serialize_main(fields, words, address, plan) + serialize_append(
            appended, words, _n(self.layout["appended"]["append_body_address"])
        )

    def challenge(
        self,
        request: RequestContext,
        content_id: bytes,
        versions: tuple[int, ...],
        later_seconds: int,
        identity: bytes,
        video_pair: tuple[bytes, bytes] | None = None,
    ) -> bytes:
        from .._protocol.envelope import encrypt_spc, encrypt_spc_v3

        body = self.build(request, content_id, versions, later_seconds, identity, video_pair)
        if self.form.version == 3:
            return encrypt_spc_v3(
                body,
                self.certificate.der,
                request.transport_key,
                request.transport_random.oaep_seed,
            )
        return encrypt_spc(
            body,
            self.certificate.der,
            request.transport_key,
            request.transport_random.oaep_seed,
            request.iv,
            self.form.version,
        )
