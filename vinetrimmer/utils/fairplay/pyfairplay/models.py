"""License results; their representation never prints the key or IV."""

from dataclasses import dataclass, field
from hashlib import sha256


@dataclass(frozen=True)
class CanonicalKey:
    key: bytes = field(repr=False)
    iv: bytes = field(repr=False)

    @property
    def key_available(self) -> bool:
        return True

    def __repr__(self) -> str:
        return "CanonicalKey(key_sha8=%s, iv_sha8=%s)" % (
            sha256(self.key).hexdigest()[:8],
            sha256(self.iv).hexdigest()[:8],
        )


@dataclass(frozen=True)
class CanonicalLicense:
    key_available: bool = field(default=False, init=False)
    key: None = field(default=None, init=False)
    iv: None = field(default=None, init=False)


Key = CanonicalKey
License = CanonicalLicense
