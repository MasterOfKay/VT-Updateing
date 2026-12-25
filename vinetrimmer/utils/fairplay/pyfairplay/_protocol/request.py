"""The generated request that binds an SPC to its CKC response."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from .._state.history import Issued
from .._state.random import (
    Bootstrap,
    ParentSource,
    RandomMaterial,
    RequestPrefix,
    RequestSuffix,
    RetainedMaterial,
    TransportRandom,
)
from .._protocol.spc import message44


@dataclass(frozen=True)
class RequestContext:
    """Keep process setup, generated material and the issued association together.

    This object owns no native memory. Representation coordinates are fixed
    algorithm parameters; the mutable random stream belongs to the manager.
    """

    setup: Bootstrap = field(repr=False)
    initial_token: int = field(repr=False)
    material: RandomMaterial = field(repr=False)
    transport_key: bytes = field(repr=False)
    message44: bytes = field(repr=False)
    association: Issued = field(repr=False)

    @classmethod
    def prepare(
        cls,
        setup: Bootstrap,
        initial_token: int,
        prefix: RequestPrefix,
        suffix: RequestSuffix,
        transport_key: bytes,
        association: Issued,
    ) -> RequestContext:
        material = RandomMaterial(
            prefix.field587,
            prefix.nonce,
            prefix.iv,
            prefix.intermediate_after587,
            suffix.parent_source,
            suffix.retained_material,
            suffix.transport_random,
        )
        return cls(
            setup,
            initial_token,
            material,
            transport_key,
            message44(prefix.field587),
            association,
        )

    @property
    def representation_words(self) -> tuple[int, ...]:
        return self.setup.representation_words

    @property
    def session_words(self) -> tuple[int, ...]:
        return self.setup.session_words

    @property
    def field587(self) -> bytes:
        return self.material.field587

    @property
    def nonce(self) -> bytes:
        return self.material.nonce

    @property
    def iv(self) -> bytes:
        return self.material.iv

    @property
    def intermediate_after587(self) -> bytes:
        return self.material.intermediate_after587

    @property
    def parent_source(self) -> ParentSource:
        return self.material.parent_source

    @property
    def retained_material(self) -> RetainedMaterial:
        return self.material.retained_material

    @property
    def retained(self) -> bytes:
        return self.material.retained

    @property
    def transport_random(self) -> TransportRandom:
        return self.material.transport_random

    @property
    def registry_index(self) -> int:
        return self.association.index

    @cached_property
    def spc_key(self) -> bytes:
        from .._protocol.spc import spc_sk

        return spc_sk(self.retained)

    @cached_property
    def body_key(self) -> bytes:
        from .._protocol.ckc import body_key

        return body_key(self.spc_key, self.message44)

    def __repr__(self) -> str:
        return f"RequestContext(registry_index={self.registry_index}, registered=True)"
