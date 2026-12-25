"""Pure Python session entropy, random-state and consecutive field arithmetic.

Each next() twists all 624 words in place, then tempers the indexed word.
That rule differs from the batched MT19937 API. Byte fills read each returned
word little endian, XOR bytes by their fixed mask, reject zero and store in
reverse order. The same mutable state continues across requests and sessions.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable
import secrets
import time

MASK = 0xFFFFFFFF
STATE_WORDS = 624


def _uint(value: int, width: int, name: str) -> int:
    if type(value) is not int or not 0 <= value < 1 << width:
        raise ValueError(name + " must be an unsigned %d-bit integer" % width)
    return value


def _words(values: Iterable[int], count: int, name: str) -> tuple[int, ...]:
    values = tuple(values)
    if len(values) != count:
        raise ValueError(name + " must contain %d uint32 words" % count)
    for value in values:
        _uint(value, 32, name)
    return values


@dataclass(frozen=True)
class Entropy:
    seed: int
    random_first: int
    random_second: int
    realtime_seconds: int
    realtime_nanoseconds: int

    def __post_init__(self) -> None:
        for name in ("seed", "random_first", "random_second"):
            _uint(getattr(self, name), 32, name)
        _uint(self.realtime_seconds, 64, "realtime_seconds")
        _uint(self.realtime_nanoseconds, 32, "realtime_nanoseconds")
        if self.realtime_nanoseconds >= 1_000_000_000:
            raise ValueError("realtime_nanoseconds must be below 1000000000")

    @classmethod
    def fresh(cls) -> Entropy:
        now = time.time_ns()
        return cls(
            secrets.randbits(32),
            secrets.randbits(32),
            secrets.randbits(32),
            now // 1_000_000_000,
            now % 1_000_000_000,
        )

    @property
    def encoded_mix_key(self) -> tuple[int, int, int, int]:
        return (
            self.random_second ^ 0x2FDEE634,
            (self.realtime_nanoseconds // 1000) ^ 0x2FDEE634,
            (self.realtime_seconds & MASK) ^ 0x2FDEE634,
            self.random_first ^ 0x2FDEE634,
        )


@dataclass(frozen=True)
class MixContext:
    native_address: int
    words1_to3: tuple[int, int, int]

    def __post_init__(self) -> None:
        _uint(self.native_address, 64, "native_address")
        object.__setattr__(self, "words1_to3", _words(self.words1_to3, 3, "words1_to3"))


def _first_mix(previous: int, current: int, encoded_key: int, j: int) -> int:
    """The MT19937 array-seed recurrence with its four encoded seed words."""
    previous_mix = (previous ^ (previous >> 30)) * 1664525
    seed_word = encoded_key ^ 0x2FDEE634
    return ((current ^ previous_mix) + seed_word + j) & MASK


@dataclass
class RandomState:
    words: list[int]
    index: int = 0

    def __post_init__(self) -> None:
        self.words = list(_words(self.words, STATE_WORDS, "random state"))
        if type(self.index) is not int or not 0 <= self.index <= STATE_WORDS:
            raise ValueError("random state index must be between 0 and 624")

    @classmethod
    def init(
        cls, seed: int, encoded_mix_key: Iterable[int], context: MixContext
    ) -> RandomState:
        _uint(seed, 32, "seed")
        key = list(_words(encoded_mix_key, 4, "encoded_mix_key"))
        if not isinstance(context, MixContext):
            raise TypeError("context must be MixContext")
        words = [seed] + [0] * (STATE_WORDS - 1)
        for i in range(1, STATE_WORDS):
            previous = words[i - 1]
            words[i] = (1812433253 * (previous ^ (previous >> 30)) + i) & MASK
        i, j = 1, 0
        for _ in range(STATE_WORDS):
            words[i] = _first_mix(words[i - 1], words[i], key[j], j)
            i += 1
            j += 1
            if i == STATE_WORDS:
                words[0] = words[-1]
                i = 1
            if j == 4:
                j = 0
                key[0] ^= context.native_address & MASK
            else:
                key[j] ^= context.words1_to3[j - 1] ^ 0x4BD63A50
        for _ in range(STATE_WORDS - 1):
            previous = words[i - 1]
            words[i] = (
                (words[i] ^ ((previous ^ (previous >> 30)) * 1566083941)) - i
            ) & MASK
            i += 1
            if i == STATE_WORDS:
                words[0] = words[-1]
                i = 1
        words[0] = 0x80000000
        return cls(words, 0)

    @classmethod
    def from_entropy(cls, entropy: Entropy, context: MixContext) -> RandomState:
        if not isinstance(entropy, Entropy):
            raise TypeError("entropy must be Entropy")
        return cls.init(entropy.seed, entropy.encoded_mix_key, context)

    def clone(self) -> RandomState:
        return RandomState(self.words.copy(), self.index)

    def next(self) -> int:
        if type(self.index) is not int or not 0 <= self.index <= STATE_WORDS:
            raise ValueError("random state index must be between 0 and 624")
        words = self.words
        for i in range(STATE_WORDS):
            value = (words[i] & 0x80000000) | (
                words[(i + 1) % STATE_WORDS] & 0x7FFFFFFF
            )
            words[i] = (
                words[(i + 397) % STATE_WORDS]
                ^ (value >> 1)
                ^ ((value & 1) * 0x9908B0DF)
            ) & MASK
        if self.index == STATE_WORDS:
            self.index = 0
        value = words[self.index]
        self.index += 1
        value ^= value >> 11
        value ^= (value << 7) & 0x9D2C5680
        value ^= (value << 15) & 0xEFC60000
        value ^= value >> 18
        return value & MASK

    def fill_nonzero(self, size: int, xor_mask: int = 0x59) -> bytes:
        """Consume a complete reverse-order fill and return its generated bytes.

        An invalid argument leaves this state intact.
        """
        if type(size) is not int or size < 0:
            raise ValueError("fill size must be a nonnegative integer")
        _uint(xor_mask, 8, "xor_mask")
        temporary = self.clone()
        output = bytearray(size)
        remaining = size
        while remaining:
            word = temporary.next()
            for shift in range(0, 32, 8):
                byte = ((word >> shift) ^ xor_mask) & 255
                if byte:
                    remaining -= 1
                    output[remaining] = byte
                    if not remaining:
                        break
        self.words, self.index = temporary.words, temporary.index
        return bytes(output)

    def token_next(self) -> int:
        return int.from_bytes(self.fill_nonzero(8, 0x53), "big")


def finalize_representation(representation_words: Iterable[int]) -> tuple[int, ...]:
    words = list(_words(representation_words, 128, "representation_words"))
    for i in range(0, 64, 4):
        operand = words[words[i] & 0x3E]
        words[i] = (words[i] | ((~operand) << 16)) & MASK
    return tuple(words)


@dataclass(frozen=True)
class Bootstrap:
    state: RandomState
    representation_words: tuple[int, ...]
    field4: bytes
    session_words: tuple[int, ...]


def initialize(entropy: Entropy, mix: MixContext) -> Bootstrap:
    """Run the process setup prefix; the initial H1 token is drawn separately.

    The setup draws two words and 37 bytes before the field4 bytes, and four 16-byte fields after them, that
    nothing reads; they stay for the random stream that follows.
    """
    state = RandomState.from_entropy(entropy, mix)
    representation = tuple(state.next() for _ in range(128))
    state.next()
    state.next()
    state.fill_nonzero(37)
    field4 = state.fill_nonzero(4)
    for _ in range(4):
        state.fill_nonzero(16)
    return Bootstrap(state, representation, field4, finalize_representation(representation))


@dataclass(frozen=True)
class RequestPrefix:
    field587: bytes
    nonce: bytes
    iv: bytes
    intermediate_after587: bytes


def nonce_from_field587(field587: bytes) -> bytes:
    if len(field587) != 587:
        raise ValueError("field587 must contain 587 bytes")
    offset = (field587[403] * 4) % 450
    return bytes(field587[offset : offset + 8][::-1])


def iv_from_field587(field587: bytes) -> bytes:
    if len(field587) != 587:
        raise ValueError("field587 must contain 587 bytes")
    offset = (field587[532] * 4) % 444
    return bytes(field587[offset : offset + 16])


def begin_random_material(state: RandomState) -> RequestPrefix:
    field587 = state.fill_nonzero(587)
    return RequestPrefix(
        field587,
        nonce_from_field587(field587),
        iv_from_field587(field587),
        state.fill_nonzero(16),
    )


@dataclass(frozen=True)
class ParentSource:
    bytes: bytes
    token: int


def parent_source(state: RandomState, token: int) -> ParentSource:
    _uint(token, 64, "token")
    field = state.fill_nonzero(187)
    offset = field[99] % 120
    return ParentSource(field[offset : offset + 64], token)


@dataclass(frozen=True)
class RetainedMaterial:
    variable_field: bytes
    intermediate: bytes
    retained: bytes


def retained_material(state: RandomState) -> RetainedMaterial:
    selector = state.fill_nonzero(2)
    variable_size = 146 + selector[0]
    variable_field = state.fill_nonzero(variable_size)
    intermediate = state.fill_nonzero(16)
    field = state.fill_nonzero(53)
    offset = field[5] % 23
    return RetainedMaterial(
        variable_field + bytes(401 - variable_size),
        intermediate,
        field[offset : offset + 16],
    )


@dataclass(frozen=True)
class TransportRandom:
    field8: bytes
    field40: bytes
    field64_xor53: bytes
    field8_xor53: bytes
    field479: bytes
    oaep_seed: bytes


def transport_random(state: RandomState) -> TransportRandom:
    return TransportRandom(
        state.fill_nonzero(8),
        state.fill_nonzero(40),
        state.fill_nonzero(64, 0x53),
        state.fill_nonzero(8, 0x53),
        state.fill_nonzero(479),
        state.fill_nonzero(20),
    )


@dataclass(frozen=True)
class RandomMaterial:
    field587: bytes
    nonce: bytes
    iv: bytes
    intermediate_after587: bytes
    parent_source: ParentSource
    retained_material: RetainedMaterial
    transport_random: TransportRandom

    @property
    def retained(self) -> bytes:
        return self.retained_material.retained


@dataclass(frozen=True)
class RequestSuffix:
    parent_source: ParentSource
    retained_material: RetainedMaterial
    transport_random: TransportRandom


def finish_random_material(state: RandomState, token: int) -> RequestSuffix:
    parent = parent_source(state, token)
    retained = retained_material(state)
    transport = transport_random(state)
    return RequestSuffix(parent, retained, transport)


def h2_runtime(state: RandomState) -> RandomState:
    """A copy of ``state`` after the draws of the H2 runtime, whose values nothing reads."""
    temporary = state.clone()
    temporary.fill_nonzero(128)
    temporary.fill_nonzero(4)
    temporary.token_next()
    temporary.fill_nonzero(2, 0x53)
    return temporary
