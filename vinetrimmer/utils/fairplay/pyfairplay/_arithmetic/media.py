"""Canonical content-key derivation at the CKC parent boundary.

The parent block carries the content wrapping key through a byte XOR diffusion
and an address representation. A CKC media record then unwraps one AES block.

For the 32-byte key record (tag 0x58B38165AF0E3D5A) the wrapping key is the
session key SK, which decode_wire returns from the parent. Apple's TV licence
server returns instead an extended video record (tag 0x657F8B8DA628EF83) whose
content key is wrapped with SK XOR mask, where mask = seed_v3_hash(a 17 to 32
byte seed). Known: the composition is AES-ECB-DEC(SK XOR mask, material), the
32-byte record being the mask = 0 case. Unknown: the seed_v3_hash constants and
the seed itself. They live in Apple's production licence server, a native
SDK 27 libfpscrypto, or the device FairPlay engine, not in any libfpscrypto on
hand, so CanonicalSession.parse_ckc refuses a CKC whose content key is only in a
657F record. See MediaKeyDeriver.derive.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from .._crypto.content_key import ContentKeyCipher
from .._crypto.parent_key import ParentKeyCodec
from .._protocol.ckc import _bytes

_U32 = 0xFFFFFFFF
_U64 = (1 << 64) - 1
_CL = 0x500000000


@dataclass(frozen=True)
class MediaLayout:
    """Validated protocol coordinates accepted at the media compatibility entry."""

    source_address: int = 0x2060EDA60
    table_address: int = 0x2060CBED0
    word_address: int = 0x206122F90
    context_address: int = 0x206130260
    parent_address: int = 0x70000039BDE0
    code_rva: int = 0xCFB0


MediaMetadata: TypeAlias = MediaLayout | dict[str, int] | dict[str, int | str] | None


def _layout(value: MediaMetadata) -> MediaLayout:
    if value is None:
        value = MediaLayout()
    if isinstance(value, dict):
        value = MediaLayout(
            **{
                key: int(given, 0) if isinstance(given := value[key], str) else given
                for key in MediaLayout.__dataclass_fields__
            }
        )
    for key in MediaLayout.__dataclass_fields__:
        number = getattr(value, key)
        if type(number) is not int or not 0 <= number <= (
            _U32 if key == "code_rva" else _U64
        ):
            raise ValueError("Invalid media layout coordinate: " + key)
    regions = (
        (value.source_address, 16),
        (value.table_address, 0x1188),
        (value.word_address, 4 * 0x34AF),
        (value.context_address, 4 * 2671),
        (value.parent_address, 67),
        (_CL, 0x1648000),
        (0x700000390CA0, 0x2100),
    )
    if value.code_rva > 0x1648000 - 0x8003 or any(
        start > _U64 - (length - 1) for start, length in regions
    ):
        raise ValueError("Invalid media region extent")
    if any(
        a < b + nb and b < a + na
        for i, (a, na) in enumerate(regions)
        for b, nb in regions[i + 1 :]
    ):
        raise ValueError("Overlapping media regions")
    return value


@dataclass(frozen=True)
class MediaKeyDeriver:
    """Combine the parent wire codec with single-block AES key unwrapping."""

    parent_codec: ParentKeyCodec = ParentKeyCodec()

    def derive(
        self, material: bytes, parent: bytes, session_words: tuple[int, ...], metadata: MediaMetadata = None
    ) -> bytes:
        """Unwrap the content key with the session key SK.

        Correct for the 32-byte record. The 657F extended record needs
        SK XOR seed_v3_hash(seed) as the key; that mask is not yet recovered
        (see the module docstring). Once it is, apply it here, keyed on the
        record type, and remove the 657F refusal of CanonicalSession.parse_ckc.
        """
        material = _bytes(material, "media material", 16)
        parent = _bytes(parent, "parent", 67)
        words = tuple(session_words)
        if len(words) != 128 or any(
            type(word) is not int or not 0 <= word <= _U32 for word in words
        ):
            raise ValueError("Expected 128 uint32 session words")
        layout = _layout(metadata)
        wrapping_key = self.parent_codec.decode_wire(
            parent[:16], layout.parent_address, words[48]
        )
        return ContentKeyCipher(wrapping_key).unwrap(material)


_MEDIA_KEYS = MediaKeyDeriver()


def derive_content_key(
    material: bytes, parent: bytes, session_words: tuple[int, ...], metadata: MediaMetadata = None
) -> bytes:
    """Recover a content key from its media record and request parent block."""
    return _MEDIA_KEYS.derive(material, parent, session_words, metadata)
