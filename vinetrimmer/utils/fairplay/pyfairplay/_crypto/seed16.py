"""Closed four-word, 64-round certificate seed16 algorithm.

The IV and arithmetic are explicit constants. Runtime computation reads no
native image, capture, expression graph or shared library. Round selection
uses only the fixed public index 0..63.
"""

from __future__ import annotations

from collections.abc import Iterable
from struct import pack, unpack

from .._crypto.message import message_schedule as _message

IV = (0xB9F3DCDC, 0xFBDC740B, 0x60F77F86, 0x51907216)

MASK = 0xFFFFFFFF
ROTATIONS = (
    (30, 14, 31, 16),
    (12, 31, 18, 23),
    (11, 8, 22, 23),
    (16, 13, 25, 12),
)
# Constants use the convention M_i(0) = 0.
K = (
    0x0D0E41D6,
    0x8A8D51EE,
    0xBA5123C8,
    0xCA0B2D8C,
    0xAEA87342,
    0x6A4C9A79,
    0x38B0BB7B,
    0x89B8F438,
    0xA27AFD9A,
    0x3661F95F,
    0x828627AA,
    0x5E255AC4,
    0x3581B461,
    0xBD59186F,
    0xDD3B4528,
    0x9DEA09CE,
    0x9F0BBA80,
    0xFA6F521B,
    0x3BDA5960,
    0xBCD979E9,
    0x921F0059,
    0xDA2E9AA8,
    0x2892BBA9,
    0x0B4229D0,
    0xD666307C,
    0x5261F14D,
    0x381DC23C,
    0xAD9ACF98,
    0x98F84178,
    0x4F569119,
    0x61DAF2EB,
    0x4E05BF26,
    0x5C83B6AB,
    0x0C168785,
    0xAA3323F6,
    0x3CD979E9,
    0xDEC4289A,
    0x5A2E9AA8,
    0xEE48560D,
    0xFC874095,
    0x3D9BD5D6,
    0x62D6345F,
    0x32A1DD03,
    0xDFAE905B,
    0x84F72936,
    0x692C806A,
    0xC1AF42C4,
    0xCE05BF27,
    0xF5B82413,
    0x5A02C6C1,
    0x2A3323F6,
    0xB2B50FC9,
    0x5A7BDB3E,
    0x52F67CB8,
    0xBD50693F,
    0x91B21AAC,
    0x9EF3C924,
    0xC0BABBE3,
    0x75547407,
    0xDFAE905C,
    0xA563B48F,
    0xCF569118,
    0x0D56FA82,
    0x025E076A,
)


def _double_mask(b: int) -> int:
    return 2 * (b & 0x5A0752A8)


def _mix(i: int, a: int, b: int, c: int, d: int) -> int:
    match i:
        case 0:
            return a + ((d + ~(b ^ c)) ^ b)
        case 1:
            return a + b + c + (c ^ d)
        case 2 | 46:
            return b + c - d - ((d - 1) ^ a)
        case 3:
            return c + d - a - ((a + 1) ^ b)
        case 4:
            return a + b + ((b + 1) ^ c ^ d)
        case 5 | 49:
            return b - c - (a ^ c ^ d)
        case 6 | 34:
            return b + c + d - ((d - 1) ^ a)
        case 7:
            return d + ((a - 1) ^ (b + _double_mask(b) + 0x65893DAA) ^ a ^ c)
        case 8:
            t = b + _double_mask(b)
            return a + d - t + ((t + 0x65893DAB) ^ c)
        case 9:
            return a + b + _double_mask(b) - c + ((c - 1) ^ d)
        case 10 | 54:
            return c + ((b + (a ^ d) + 1) ^ d)
        case 11 | 59:
            return a + c + d + (a ^ b)
        case 12:
            return a + b + d + ((b - 1) ^ c)
        case 13:
            return b + ((a + ((c - 1) ^ d)) ^ c)
        case 14:
            return c + ((b + (a ^ (-d)) + 1) ^ d)
        case 15:
            return d + ((c + ((a - 1) ^ b)) ^ a)
        case 16:
            return a - b + ((b - 1) ^ c ^ d)
        case 17:
            return b + ((a - ((c - 1) ^ d)) ^ c)
        case 18 | 38 | 42:
            return c - d + ((d - 1) ^ a ^ b)
        case 19:
            return c + d - a + ((a - 1) ^ b)
        case 20 | 60:
            return a + d - b - ((b - 1) ^ c)
        case 21:
            return b + c + ((c - 1) ^ a ^ d)
        case 22:
            return b + c + d + ((d + 1) ^ a)
        case 23 | 39 | 47:
            return c + d - a + ((a + 1) ^ b)
        case 24:
            return a + b + d + ((b + 1) ^ c)
        case 25 | 33 | 57:
            return a + b + c - ((c - 1) ^ d)
        case 26:
            return c + ((b - (a & (d ^ 0x7FFFFFFF))) ^ d)
        case 27:
            return d + ((c - ((a + 1) & b)) ^ a)
        case 28 | 32 | 40:
            return a + ((d - ((b - 1) ^ c)) ^ b)
        case 29 | 53:
            return a + b - c - ((c - 1) ^ d)
        case 30:
            return c - (a ^ b)
        case 31:
            return c + d - a - (a ^ b)
        case 35:
            return d + ((c + (a ^ b) + 1) ^ a)
        case 36:
            return a + b + d - (b ^ c)
        case 37:
            return a + b - c + ((c + 1) ^ d)
        case 41:
            return a + b + c + ((c + 1) ^ d)
        case 43:
            return d + ((((a + 1) & (b ^ 0x80000000)) + c) ^ a)
        case 44:
            return a + ((d - ((b + 1) ^ c)) ^ b)
        case 45:
            return b + ((a + (c ^ d) + 1) ^ c)
        case 48:
            return a - (c ^ d)
        case 50:
            return c + ((d - 1) ^ a ^ b ^ d)
        case 51:
            return a + c + d - (a ^ b)
        case 52:
            return a + b + d + (b ^ c)
        case 55:
            return d + ((c - ((a + 1) & (b ^ 0x80000000))) ^ a)
        case 56:
            return ((b + 0x7FFFFFFF) & c) + a + b + d
        case 58:
            return c + ((((a + 0x80000000) & (d ^ -1)) + b) ^ d)
        case 61:
            return b - (a ^ d)
        case 62:
            return b + c + d + (a ^ (-d))
        case 63:
            return a + c + d + ((a + 1) ^ b)
        case _:
            raise ValueError(f"Invalid certificate round: {i}")


def _state_words(state: Iterable[int]) -> tuple[int, int, int, int]:
    words = tuple(state)
    if len(words) != 4:
        raise ValueError("seed16 state must contain four uint32 words")
    if any(type(word) is not int or not 0 <= word <= MASK for word in words):
        raise ValueError("seed16 state must contain four uint32 words")
    return words


def _bytes(value: bytes | bytearray | memoryview, name: str) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError(name + " must be bytes-like")
    return bytes(value)


def compress(
    state: Iterable[int], block: bytes | bytearray | memoryview
) -> tuple[int, int, int, int]:
    """Compress exactly 64 physical block bytes into four uint32 words.

    Physical block words are little endian. All state updates and the final
    add-back use arithmetic modulo 2**32; this function adds no padding.
    """
    initial = _state_words(state)
    block = _bytes(block, "block")
    if len(block) != 64:
        raise ValueError("seed16 compression requires exactly 64 block bytes")
    words = unpack("<16I", block)
    working = list(initial)
    for i, message in enumerate(_message(words)):
        lane = i % 4
        neighbor = working[(lane + 1) % 4]
        delta = _double_mask(working[1]) + 0xE5893DAA if i == 8 else 0
        value = (_mix(i, *working) + message + K[i]) & MASK
        shift = ROTATIONS[i // 16][lane]
        rotated = ((value << shift) | (value >> (32 - shift))) & MASK
        working[lane] = (neighbor + delta + rotated) & MASK
    working[2] += 0x80000000
    return _state_words((word + value) & MASK for word, value in zip(initial, working))


def serialize(state: Iterable[int]) -> bytes:
    """Serialize BE32 state words, applying XOR 0x75 to every byte."""
    return pack(">4I", *(word ^ 0x75757575 for word in _state_words(state)))


class CertificateSeed:
    """Incremental digest for the protocol's custom certificate-seed hash.

    The logical byte stream is padded like the original certificate hash.
    The compressor receives each logical BE32 word as a physical LE32 word.
    ``digest`` operates on a copy, so callers may continue updating the hash.
    """

    block_size = 64

    def __init__(self, data: bytes = b""):
        self._state = IV
        self._pending = b""
        self._length = 0
        self.update(data)

    def copy(self) -> CertificateSeed:
        result = object.__new__(type(self))
        result._state = self._state
        result._pending = self._pending
        result._length = self._length
        return result

    def update(self, data: bytes | bytearray | memoryview) -> CertificateSeed:
        data = _bytes(data, "data")
        self._length += len(data)
        pending = self._pending + data
        complete = len(pending) & ~63
        for offset in range(0, complete, self.block_size):
            block = pending[offset : offset + self.block_size]
            physical = pack("<16I", *unpack(">16I", block))
            self._state = compress(self._state, physical)
        self._pending = pending[complete:]
        return self

    def digest(self) -> bytes:
        final = self.copy()
        padding = b"\x80" + bytes((-self._length - 9) % self.block_size)
        padding += pack("<Q", (8 * self._length) & 0xFFFFFFFFFFFFFFFF)
        final.update(padding)
        return serialize(final._state)


def seed16(
    modulus: bytes | bytearray | memoryview,
    extension: bytes | bytearray | memoryview = b"",
) -> bytes:
    """Return the 16-byte certificate seed for a 128-byte (RSA-1024) or 256-byte (RSA-2048) RSA modulus.

    The extension is its logical payload (0..60 bytes). Padding appends 0x80,
    zeros and the 64-bit little-endian bit length of modulus + extension.
    Each logical 4-byte word is reversed before physical compression.
    """
    modulus = _bytes(modulus, "modulus")
    extension = _bytes(extension, "extension")
    if len(modulus) not in (128, 256):
        raise ValueError("seed16 modulus must contain exactly 128 or 256 bytes")
    if len(extension) > 60:
        raise ValueError("seed16 extension must contain at most 60 bytes")
    return CertificateSeed(modulus).update(extension).digest()
