"""Validated inputs and coordinates at the append compatibility boundary."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import TypedDict


class AppendInputs(TypedDict):
    """The values of an ``AppendMaterial`` by field name."""

    cert_seed16: bytes
    hash20: bytes
    parent64: bytes
    incoming21: bytes
    aux16: bytes
    iv16: bytes
    message44: bytes
    session_words: tuple[int, ...]
    body_key16: bytes


@dataclass(frozen=True)
class AppendMaterial:
    """The inputs consumed by the appended SPC record.

    ``body_key16`` is the secret that seals the record; empty derives it from the certificate seed and the R2 digest.
    """

    cert_seed16: bytes
    hash20: bytes
    parent64: bytes
    incoming21: bytes
    aux16: bytes
    iv16: bytes
    message44: bytes
    session_words: tuple[int, ...]
    body_key16: bytes = b""

    def __post_init__(self) -> None:
        object.__setattr__(self, "body_key16", bytes(self.body_key16))
        if len(self.body_key16) not in (0, 16):
            raise ValueError("Incorrect append material width: body_key16")
        for name, size in (
            ("cert_seed16", 16),
            ("hash20", 20),
            ("parent64", 64),
            ("incoming21", 21),
            ("aux16", 16),
            ("iv16", 16),
            ("message44", 44),
        ):
            value = bytes(getattr(self, name))
            if len(value) != size:
                raise ValueError("Incorrect append material width: " + name)
            object.__setattr__(self, name, value)
        words = tuple(int(word) & 0xFFFFFFFF for word in self.session_words)
        if len(words) != 128:
            raise ValueError("Incorrect append material width: session_words")
        object.__setattr__(self, "session_words", words)

    @classmethod
    def from_value(cls, value: AppendInputs) -> AppendMaterial:
        return cls(**value)


@dataclass(frozen=True)
class AppendLayout:
    """Coordinates retained by the existing address-represented entry point.

    These integers are checked protocol coordinates. They describe the lower
    boundary's storage representations and never address host memory.
    """

    frame_address: int
    context_address: int
    work_address: int
    cert_address: int
    message_address: int
    parent_address: int
    incoming_address: int
    aux16_address: int
    iv_address: int
    output_address: int
    state_address: int

    def __post_init__(self) -> None:
        maximum = (1 << 64) - 1
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(
                    "Append metadata exceeds its word width: " + field.name
                )
        if not 0x30000 <= self.frame_address <= maximum - 0x100:
            raise ValueError("Invalid append frame extent")
        if (
            self.state_address > maximum - 0x48
            or self.aux16_address != self.state_address + 0x38
        ):
            raise ValueError("Invalid append state coordinates")
        regions = (
            (self.cert_address, 16),
            (self.message_address, 20),
            (self.parent_address, 64),
            (self.incoming_address, 21),
            (self.aux16_address, 16),
            (self.iv_address, 16),
            (self.context_address, 41224),
            (self.work_address, 128),
            (self.output_address, 96),
        )
        for index, (address, size) in enumerate(regions):
            if address > maximum - size or (
                address < 0x501648000 and 0x500000000 < address + size
            ):
                raise ValueError("Invalid append address extent")
            if any(
                address < other + extent and other < address + size
                for other, extent in regions[:index]
            ):
                raise ValueError("Overlapping append coordinates")

    @classmethod
    def from_value(cls, value: AppendLayout | Mapping[str, int]) -> AppendLayout:
        if isinstance(value, AppendLayout):
            return value
        return cls(**{field.name: value[field.name] for field in fields(cls)})
