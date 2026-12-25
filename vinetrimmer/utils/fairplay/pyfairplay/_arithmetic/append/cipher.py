"""Canonical certificate-word compression and appended SPC encryption.

The certificate transform is a custom 64-round, four-word construction.
Its complete message schedule and arithmetic are ordinary Python equations;
AES primitives use PyCryptodome. Inputs and outputs are logical wire bytes.
"""

from __future__ import annotations

from dataclasses import dataclass
from struct import pack

from Crypto.Cipher import AES

from .message import AppendMessageSchedule

MASK = 0xFFFFFFFF
_ROTATIONS = ((5, 1, 2, 20), (9, 25, 19, 28), (22, 25, 11, 18), (26, 22, 31, 2))
# Rounds zero through three initialize the rolling word state directly.
_ROUND_CONSTANTS = (
    0,
    0,
    0,
    0,
    0xF2DA0E88,
    0x0CDB4150,
    0x55A96EF1,
    0x49E5EB17,
    0x75151F20,
    0xB16DF742,
    0x61E22954,
    0x22399584,
    0xEC43B4FB,
    0xBADF0696,
    0x1CBAD94E,
    0x8757A808,
    0xAE415CFD,
    0xA1A480ED,
    0xA0FACD80,
    0x6F7D3EF6,
    0xF2DA0E89,
    0x0CDB4151,
    0x55A96EF0,
    0x49E5EB18,
    0x75151F20,
    0xB16DF740,
    0x61E22955,
    0x6B6B29BB,
    0xEC43B4FA,
    0xBADF0697,
    0x1CBAD94F,
    0x8757A805,
    0xAE415CFE,
    0xA1A480ED,
    0xA0FACD80,
    0x6F7D3EF8,
    0xF2DA0E88,
    0x0CDB414F,
    0x55A96EF3,
    0x49E5EB17,
    0x75151F1F,
    0xB16DF741,
    0xE1E22956,
    0x2E93DA7C,
    0xEC43B4FB,
    0xBADF0697,
    0x9CBAD94D,
    0x8757A807,
    0xAE415CFE,
    0x21A480ED,
    0xA0FACD82,
    0x6F7D3EF8,
    0x72DA0E89,
    0x0CDB4151,
    0x55A96EF2,
    0xC9E5EB18,
    0xF5151F20,
    0xB16DF741,
    0xE1E22957,
    0x22399584,
    0xEC43B4FD,
    0x3ADF0696,
    0x1CBAD94E,
    0x8757A807,
)


def _rotate_left(value: int, count: int) -> int:
    value &= MASK
    return ((value << count) | (value >> (32 - count))) & MASK


def _mix(round_index: int, a: int, b: int, c: int, d: int) -> int:
    """Return the round's exact unsigned word expression before rotation."""
    match round_index:
        case 4:
            return a + (b ^ ((b ^ c) + d))
        case 5:
            return d + a - b - ((c - 1) & (b + 1))
        case 6 | 10 | 36 | 39 | 43 | 53 | 60:
            return a + b + d + (b ^ c)
        case 7:
            return a - b + ((c & (b - 1)) ^ (d - 1))
        case 8:
            return a + d - b - ((b - 1) ^ (c - 1))
        case 9:
            return d + a - b - (c & b)
        case 11:
            return d + a + b - ((c - 1) & (b + 1))
        case 12:
            return a + ((b - 1) ^ ((c & b) + d))
        case 13:
            return a + b + ((c & (b + 1)) ^ (d - 1))
        case 14:
            return d + a - b + ((c - 1) & (b + 1))
        case 15:
            return a + d - b + (b ^ c)
        case 16:
            return d + a + b + (c ^ b)
        case 17:
            return a + ((d + (b ^ (c - 1)) + 1) ^ b)
        case 18:
            return a + b + (b ^ c ^ d)
        case 19:
            return a + d - b + ((b + 1) ^ c)
        case 20:
            return a - b + (d ^ ((~b) & (c - 1)))
        case 21:
            return d + a - b + (c & b)
        case 22:
            return a + b + d - ((b - 1) ^ c)
        case 23:
            return a + (b ^ (c - 1) ^ d ^ (b + 1))
        case 24:
            return a + b + d + ((b - 1) ^ c)
        case 25:
            return a + b + ((b - 1) ^ c ^ (d - 1))
        case 26:
            return a + b + ((b - 1) ^ (c - 1) ^ d)
        case 27:
            filtered = -a + 2 * (a & 0x06026380) - 2 * (a & 0x08201012)
            return filtered + ((d + ((b - 2) ^ c)) ^ (b - 1))
        case 28:
            return a + ((d - 1 - ((b - 1) ^ c)) ^ b)
        case 29:
            return a - b + ((b - 1) ^ (c - 1) ^ d)
        case 30 | 46:
            return a + d - b - (b ^ c)
        case 31 | 51 | 59:
            return a + d - b - ((b + 1) ^ c)
        case 32:
            return a + (b ^ (c - 1) ^ (b + 1) ^ d)
        case 33:
            return a + ((d - (b ^ c)) ^ (b - 1))
        case 34:
            return a + ((d - 1 + ((b - 1) ^ c)) ^ b)
        case 35:
            return a + ((d - ((b - 1) ^ (c - 1))) ^ b)
        case 37:
            return a + (b ^ c ^ (d - 1) ^ (b + 1))
        case 38:
            return a + b + d + (b ^ (c - 1))
        case 40:
            return a + b + ((b + 1) ^ c ^ (d - 1))
        case 41:
            return a + b + (b ^ (-c) ^ d)
        case 42:
            return a - b + (d ^ ((-b) & c))
        case 44:
            return a + (b ^ (d + ((b + 1) ^ c)))
        case 45:
            return a + b + ((b + 1) ^ c ^ d)
        case 47:
            return a + ((d - ((b + 1) ^ c)) ^ b)
        case 48:
            return a + (b ^ d ^ (c & (b - 1)))
        case 49:
            return a + (b ^ (d - ((b + 1) ^ c)))
        case 50:
            return a + b + d + ((-b) ^ c)
        case 52:
            return a + b + d - ((b - 1) ^ c)
        case 54:
            return a + (b ^ (d + ((-b) ^ c) + 1))
        case 55:
            return a + b + ((b + 1) ^ c ^ d)
        case 56:
            return a + b + d + ((b ^ 0x7FFFFFFF) & c)
        case 57:
            return a + (b ^ (d + (b ^ c) + 1))
        case 58:
            return a + d - b + (b ^ c)
        case 61:
            return a - (c ^ d)
        case 62:
            return a + (b ^ (b + 1) ^ c ^ d)
        case 63:
            return a + d - b + ((b - 1) ^ c)
        case _:
            raise ValueError(f"Invalid certificate round: {round_index}")


@dataclass(frozen=True)
class CertificateWordState:
    """Four chronological retained words of the certificate compression."""

    words: tuple[int, int, int, int]

    @classmethod
    def initialize(cls, messages: tuple[int, ...]) -> CertificateWordState:
        """Construct the first four words from the selected certificate bytes."""
        r0 = messages[0] << 5
        r1 = _rotate_left(0xA9A37B3B + r0 + messages[1], 1)
        q0 = (r0 + 0xFA3F3C70) & MASK
        q1 = (r1 + 0x00443348) & MASK
        r2 = _rotate_left(messages[2] + (q1 ^ (q0 - 16) ^ 0xF0D98B33) + 0x4416D5B7, 2)
        q2 = (r2 + 0xF0D98B3B) & MASK
        r3 = _rotate_left(messages[3] + r0 + (q2 ^ q1 ^ (q0 - 2)) + 0x5A9606A2, 20)
        return cls((q0, q1, q2, (r3 + q0) & MASK))

    def absorb(self, round_index: int, message: int) -> CertificateWordState:
        """Rotate the round expression and add its retained predecessor."""
        value = _mix(round_index, *self.words) + message + _ROUND_CONSTANTS[round_index]
        rotation = _ROTATIONS[round_index // 16][round_index % 4]
        retained = (_rotate_left(value, rotation) + self.words[1]) & MASK
        if round_index == 41:
            retained = ((retained + 0x4EA5ADFB) ^ 0x064FF18B) & MASK
        elif round_index == 42:
            retained = (retained + 0x73A5BB07) & MASK
        return type(self)((*self.words[1:], retained))

    def digest(self) -> bytes:
        """Apply the four final word offsets and serialize in big-endian order."""
        offsets = (0x1E4FADE6, 0x04E16999, 0x13F59371, 0xF0D98B3B)
        return pack(
            ">4I",
            *((value + offset) & MASK for value, offset in zip(self.words, offsets)),
        )


class CertificateWordCipher:
    """Compress one sixteen-byte certificate-derived block into four words."""

    def compress(self, block: bytes) -> bytes:
        messages = AppendMessageSchedule(bytes(block)).expand()
        state = CertificateWordState.initialize(messages)
        for round_index in range(4, 64):
            state = state.absorb(round_index, messages[round_index])
        return state.digest()


class AppendCipher:
    """Derive the two secrets of the appended SPC record from the certificate."""

    _CERTIFICATE_KEY = bytes.fromhex("0c71ea5b5541b1fac351125d9f44c7bc")
    _SESSION_KEY = bytes.fromhex("4788a5bf215160ba356d3f6db21efb0a")

    def __init__(self) -> None:
        self._certificate_words = CertificateWordCipher()

    def derive_session_key(self, certificate_seed: bytes) -> bytes:
        """Apply the certificate AES layer, custom word transform, and AES inverse."""
        certificate_seed = bytes(certificate_seed)
        if len(certificate_seed) != 16:
            raise ValueError("certificate_seed must contain exactly 16 bytes")
        encoded = AES.new(self._CERTIFICATE_KEY, AES.MODE_ECB).encrypt(certificate_seed)
        words = self._certificate_words.compress(encoded)
        return AES.new(self._SESSION_KEY, AES.MODE_ECB).decrypt(words)

    def derive_body_key(
        self, certificate_seed: bytes, auxiliary_digest: bytes
    ) -> bytes:
        """Encrypt the first sixteen logical SHA-1 digest bytes with the session key."""
        auxiliary_digest = bytes(auxiliary_digest)
        if len(auxiliary_digest) != 16:
            raise ValueError("auxiliary_digest must contain exactly 16 bytes")
        session_key = self.derive_session_key(certificate_seed)
        return AES.new(session_key, AES.MODE_ECB).encrypt(auxiliary_digest)

