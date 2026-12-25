"""Shared Python process state: association registry, clock and random stream.

Storage uses the zero-word representation of the native manager. The logical
clock equations preserve unsigned 64-bit distance, the original reference
and initial timestamp. Registry issue compares the candidate only with slot0.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from threading import RLock

from .._state.random import (
    Bootstrap,
    Entropy,
    MixContext,
    RandomState,
    _uint,
    initialize,
)

MASK64 = (1 << 64) - 1
MASK63 = (1 << 63) - 1
EMPTY_TOKEN = 0x77023954E972CE03
EMPTY_PAYLOAD = 0x53B452029145AEAB
CLOCK_MASK = 0x32A9E15F132491C2


class HistoryError(RuntimeError):
    def __init__(self, status: int, operation: str):
        self.status = status
        super().__init__("%s failed (status %d)" % (operation, status))


def encode_token(token: int) -> int:
    return (_uint(token, 64, "token") + EMPTY_TOKEN) & MASK64


def empty_payload(words52_53: int = 0) -> int:
    return (_uint(words52_53, 64, "words52_53") & MASK63) ^ EMPTY_PAYLOAD


def payload_from_tick(tick: int, words52_53: int = 0) -> int:
    return _uint(tick, 64, "tick") ^ empty_payload(words52_53)


def payload_tick(payload: int, words52_53: int = 0) -> int:
    return _uint(payload, 64, "payload") ^ empty_payload(words52_53)


@dataclass
class Clock:
    tick: int
    reference: int
    seconds: int

    def __post_init__(self) -> None:
        for name in ("tick", "reference", "seconds"):
            _uint(getattr(self, name), 64, name)

    @classmethod
    def from_setup(cls, field4: bytes, words8_9: int, seconds: int) -> Clock:
        if len(field4) != 4:
            raise ValueError("clock field4 must contain four bytes")
        _uint(words8_9, 64, "words8_9")
        _uint(seconds, 64, "seconds")
        mask = (words8_9 & MASK63) ^ CLOCK_MASK
        encoded = (mask & 0xFFFFFFFF00000000) | int.from_bytes(field4, "little")
        logical = encoded ^ mask
        return cls(logical, logical, seconds)

    def update(self, seconds: int) -> int:
        _uint(seconds, 64, "seconds")
        previous = self.seconds
        if previous and previous < seconds:
            elapsed = seconds - previous
            if ((self.tick - self.reference) & MASK64) < elapsed:
                self.tick = (self.reference + elapsed) & MASK64
        if previous == 0:
            self.seconds = seconds
        return self.tick


@dataclass
class RegistryEntry:
    encoded_token: int = EMPTY_TOKEN
    encoded_payload: int = EMPTY_PAYLOAD


@dataclass(frozen=True)
class Issued:
    token: int
    index: int


@dataclass
class History:
    entries: list[RegistryEntry] = field(default_factory=list)
    clock: Clock | None = None

    @property
    def initialized(self) -> bool:
        return self.clock is not None

    @property
    def capacity(self) -> int:
        return len(self.entries)

    def prepare(
        self,
        field4: bytes | None,
        session_words: tuple[int, ...] | None,
        initial_seconds: int,
        seconds: int,
    ) -> int:
        _uint(initial_seconds, 64, "initial_seconds")
        _uint(seconds, 64, "seconds")
        if self.clock is None:
            if field4 is None or session_words is None or len(session_words) != 128:
                raise HistoryError(1, "History initialization")
            word8 = session_words[8] | (session_words[9] << 32)
            self.clock = Clock.from_setup(field4, word8, initial_seconds)
            self.entries = [RegistryEntry() for _ in range(100)]
        tick = self.clock.update(seconds)
        if any(entry.encoded_token == EMPTY_TOKEN for entry in self.entries):
            return tick
        if self.capacity < 1000:
            self.entries.extend(RegistryEntry() for _ in range(100))
        else:
            self.sweep()
        return tick

    def sweep(self) -> None:
        if self.clock is None:
            raise HistoryError(1, "Registry maintenance")
        for entry in self.entries:
            if (
                (self.clock.tick - payload_tick(entry.encoded_payload)) & MASK64
            ) <= 1200:
                continue
            entry.encoded_token, entry.encoded_payload = EMPTY_TOKEN, EMPTY_PAYLOAD

    def issue(self, state: RandomState, payload: int) -> Issued:
        _uint(payload, 64, "payload")
        if not 100 <= self.capacity <= 1000 or self.capacity % 100:
            raise HistoryError(1, "Registry issue")
        selected = next(
            (
                index
                for index, entry in enumerate(self.entries)
                if entry.encoded_token == EMPTY_TOKEN
            ),
            self.capacity,
        )
        if selected == self.capacity:
            raise HistoryError(4, "Registry issue")
        while True:
            token = state.token_next()
            encoded = encode_token(token)
            if encoded == self.entries[0].encoded_token:
                continue
            self.entries[selected] = RegistryEntry(encoded, payload)
            return Issued(token, selected)

    def consume(self, encoded_token: int, words52_53: int = 0) -> tuple[int, int]:
        _uint(encoded_token, 64, "encoded_token")
        _uint(words52_53, 64, "words52_53")
        if (
            not 100 <= self.capacity <= 1000
            or self.capacity % 100
            or encoded_token == EMPTY_TOKEN
        ):
            raise HistoryError(1, "Association consume")
        for index, entry in enumerate(self.entries):
            if entry.encoded_token != encoded_token:
                continue
            value = payload_from_tick(payload_tick(entry.encoded_payload), words52_53)
            self.entries[index] = RegistryEntry()
            return value, index
        raise HistoryError(2, "Association consume")


class CanonicalManager:
    """One Python process state shared by attached canonical sessions.

    Entropy initializes its stream once. Closing the owner prevents new
    attachments, while existing sessions retain their manager reference.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self.lock = self._lock
        self.runtime: Bootstrap | None = None
        self._history = History()
        self.public_handles = [0] * 1024
        self._references = 1
        self._closed = False
        self._destroyed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _alive(self) -> None:
        if self._destroyed:
            raise RuntimeError("Canonical manager has no remaining references")

    def attach(self) -> CanonicalManager:
        with self._lock:
            if self._closed:
                raise RuntimeError("Canonical manager is closed")
            self._alive()
            self._references += 1
        return self

    def detach(self) -> None:
        with self._lock:
            if self._references == 0:
                return
            self._references -= 1
            if self._references == 0:
                self._destroyed = True
                self.runtime = None
                self._history = History()
                self.public_handles = [0] * 1024

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self.detach()

    def __enter__(self) -> CanonicalManager:
        if self._closed:
            raise RuntimeError("Canonical manager is closed")
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def ensure_runtime(self, entropy: Entropy, mix: MixContext) -> Bootstrap:
        with self._lock:
            self._alive()
            if self.runtime is None:
                self.runtime = initialize(entropy, mix)
            return self.runtime

    def prepare_history(self, initial_seconds: int, seconds: int) -> int:
        with self._lock:
            self._alive()
            if self.runtime is None:
                raise HistoryError(1, "History initialization")
            return self._history.prepare(
                self.runtime.field4,
                self.runtime.session_words,
                initial_seconds,
                seconds,
            )

    def issue_persistent(self, state: RandomState, encoded_payload: int) -> Issued:
        with self._lock:
            self._alive()
            if self.runtime is None:
                raise HistoryError(1, "Registry issue")
            self.runtime = replace(self.runtime, state=state.clone())
            try:
                return self._history.issue(state, encoded_payload)
            finally:
                self.runtime = replace(self.runtime, state=state.clone())

    def consume(self, encoded_token: int, words52_53: int = 0) -> tuple[int, int]:
        with self._lock:
            self._alive()
            return self._history.consume(encoded_token, words52_53)

    def current_tick(self, seconds: int) -> int:
        with self._lock:
            self._alive()
            if self._history.clock is None:
                raise HistoryError(1, "Policy clock")
            return self._history.clock.update(seconds)

    def register_handle(self, candidate: int) -> int:
        with self._lock:
            self._alive()
            _uint(candidate, 32, "candidate")
            if not candidate:
                raise HistoryError(1, "Public handle registration")
            for _ in range(1024):
                index = candidate & 1023
                if self.public_handles[index] == 0:
                    self.public_handles[index] = candidate
                    return candidate
                candidate = (candidate + 1) & 0xFFFFFFFF
            raise HistoryError(0x7044835A, "Public handle registration")

    def release_handle(self, handle: int) -> None:
        """Free the slot of a registered handle; registration keeps each handle in slot handle & 1023."""
        with self._lock:
            index = handle & 1023
            if self.public_handles[index] == handle:
                self.public_handles[index] = 0

    def allocate_handle(self) -> tuple[int, bytes]:
        with self._lock:
            self._alive()
            if self.runtime is None:
                raise HistoryError(1, "Public handle generation")
            field4 = self.runtime.state.fill_nonzero(4)
            return self.register_handle(int.from_bytes(field4, "little")), field4


Manager = CanonicalManager
