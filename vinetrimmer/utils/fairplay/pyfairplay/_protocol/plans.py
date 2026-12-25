"""SPC record padding and the SPC form table.

Padding: two deterministic seed steps per real record.

Each record draws one word for its padded extent and a second for its following
cover records. The seed recurrence is xor, multiply and reduction modulo 2**32.
Padded lengths contain at least one padding byte; cover extents use 0 or 2..24
blocks, with the otherwise invalid one-block cover mapped to zero.

Form: ``spc_form`` resolves a profile, a certificate size and a requested
version to one ``SpcForm`` of a row of ``FORMS``, which every build step reads.
"""

from dataclasses import dataclass, replace
from functools import cached_property

from .._protocol import constants as K

_WORD_MASK = 0xFFFFFFFF
_BLOCK_SIZE = 16


@dataclass(frozen=True)
class SeedStep:
    xor_mask: int
    multiplier: int

    def apply(self, word: int) -> int:
        return ((word ^ self.xor_mask) * self.multiplier) & _WORD_MASK


@dataclass(frozen=True)
class PaddingPlan:
    padded_sizes: tuple[int, ...]
    gap_blocks: tuple[int, ...]

    @property
    def body_size(self) -> int:
        return sum(
            _BLOCK_SIZE + padded + _BLOCK_SIZE * gap
            for padded, gap in zip(self.padded_sizes, self.gap_blocks)
        )

    def as_tuple(self) -> tuple[tuple[int, ...], tuple[int, ...], int]:
        return self.padded_sizes, self.gap_blocks, self.body_size


@dataclass(frozen=True)
class PaddingPolicy:
    logical_sizes: tuple[int | None, ...]
    steps: tuple[SeedStep, ...]

    def plan(self, seed: int, content_id_size: int = 0) -> PaddingPlan:
        padded_sizes, gap_blocks = [], []
        for index, logical_size in enumerate(self.logical_sizes):
            width = content_id_size if logical_size is None else logical_size
            seed = self.steps[2 * index].apply(seed)
            padded = (_BLOCK_SIZE * (width // _BLOCK_SIZE + 1 + seed % 12)) & _WORD_MASK
            seed = self.steps[2 * index + 1].apply(seed)
            gap = seed % 25
            padded_sizes.append(padded)
            gap_blocks.append(0 if gap == 1 else gap)
        plan = PaddingPlan(tuple(padded_sizes), tuple(gap_blocks))
        if any(size <= 0 or size & 15 for size in padded_sizes):
            raise ValueError("Invalid SPC padding extent")
        if any(
            logical is None and size < content_id_size
            for logical, size in zip(self.logical_sizes, padded_sizes)
        ):
            raise ValueError("URI exceeds SPC field")
        if any(
            logical is not None and size < logical
            for logical, size in zip(self.logical_sizes, padded_sizes)
        ):
            raise ValueError("SPC field exceeds padding extent")
        if plan.body_size > _WORD_MASK:
            raise ValueError("SPC body exceeds u32 extent")
        return plan


MAIN_PADDING = PaddingPolicy(
    (20, 16, None, 8, 4, 4, 16, 88, 64, 8, 8, 16, 8, 40, 20, 16, 16, 8, 4, 36),
    (
        SeedStep(0xCAC8F84E, 0x19737187),
        SeedStep(0xC13DA05B, 0x7890C2B3),
        SeedStep(0x3C8EC93E, 0x226FDCB1),
        SeedStep(0x0AE91F6C, 0x6A2559B1),
        SeedStep(0xF4AA9BED, 0x354D6001),
        SeedStep(0x8FE561FA, 0x6636F935),
        SeedStep(0x8A365E3A, 0x31AC4F97),
        SeedStep(0xA4CF3401, 0x110E3829),
        SeedStep(0xDB3ABBF7, 0x104E818D),
        SeedStep(0x60403118, 0x7745BE31),
        SeedStep(0x2AD7159F, 0x1A26EF95),
        SeedStep(0x08489620, 0x0EDFD265),
        SeedStep(0x951FD716, 0x01665481),
        SeedStep(0xDC0005FE, 0x6F53EFF9),
        SeedStep(0xDD402047, 0x5F540707),
        SeedStep(0x6A67331E, 0x4C689A27),
        SeedStep(0xE52AC11A, 0x648ACABF),
        SeedStep(0x97FA454C, 0x4C7F5391),
        SeedStep(0x9589FF18, 0x44492123),
        SeedStep(0xECE5326D, 0x13F19E03),
        SeedStep(0xF3300A1F, 0x515FC90F),
        SeedStep(0x065A177C, 0x0BCA2DA9),
        SeedStep(0xA6EDFE49, 0x3698F623),
        SeedStep(0x36E00009, 0x7866E2A3),
        SeedStep(0x7079BD57, 0x0ACC135F),
        SeedStep(0xEAAE3367, 0x4BBC65B1),
        SeedStep(0xD5F71C99, 0x41BD014F),
        SeedStep(0xCC30BACD, 0x358EAF9F),
        SeedStep(0x12F9C08B, 0x427DC18B),
        SeedStep(0x576F905F, 0x39A58F33),
        SeedStep(0x48EC76F8, 0x1AF2C0B5),
        SeedStep(0xC78C6D39, 0x6D613FB7),
        SeedStep(0xF75816CA, 0x76B88937),
        SeedStep(0x5A0B4390, 0x777867DD),
        SeedStep(0xBBABAF9F, 0x436990F7),
        SeedStep(0x3863B999, 0x1E39DB35),
        SeedStep(0x5A748957, 0x2B096889),
        SeedStep(0xB51CCCF9, 0x76AF3497),
        SeedStep(0xC0C74E0A, 0x589BE9CF),
        SeedStep(0xB58C1051, 0x6C67C23B),
    ),
)

# The main records of the android profile: the desktop form's four records are left out.
ANDROID_MAIN = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16)

ANDROID_PADDING = PaddingPolicy(
    tuple(MAIN_PADDING.logical_sizes[index] for index in ANDROID_MAIN),
    MAIN_PADDING.steps[: 2 * len(ANDROID_MAIN)],
)


APPEND_PADDING = PaddingPolicy(
    (16, 112, 21),
    (
        SeedStep(0x6F743FE3, 0x01EC928D),
        SeedStep(0xBDDD1DF7, 0x143BF883),
        SeedStep(0x52358A40, 0x02420F29),
        SeedStep(0xCE4F1A2A, 0x5DF99BE1),
        SeedStep(0x4AC4A3AD, 0x2B933283),
        SeedStep(0xEBBD4039, 0x7C07A4BB),
    ),
)


def main_plan(
    word2: int, uri_size: int, supported_size: int = 4, return_size: int = 64, policy: PaddingPolicy = MAIN_PADDING
) -> tuple[tuple[int, ...], tuple[int, ...], int]:
    """Return the main record extents at the historical tuple boundary."""
    if type(supported_size) is not int or supported_size <= 0 or supported_size % 4:
        raise ValueError("Invalid protocol versions extent")
    sizes = list(policy.logical_sizes)
    sizes[5], sizes[8] = supported_size, return_size
    return replace(policy, logical_sizes=tuple(sizes)).plan(word2, uri_size).as_tuple()


def append_plan(word13: int) -> tuple[tuple[int, ...], tuple[int, ...], int]:
    """Return the appended record extents at the historical tuple boundary."""
    return APPEND_PADDING.plan(word13).as_tuple()


@dataclass(frozen=True)
class MainPlan:
    """The main records of one SPC form: the indices of the macOS records it carries, their padding policy, the
    records that get the normalised filler, and whether decoy cover records fill the gaps between the records.

    A plan without gaps lays out the main and appended records in one run, in the order of a macOS-Intel SPC, and
    is the one layout that carries the video pair of an SPC v3.
    """

    records: tuple
    policy: PaddingPolicy
    normalized: tuple
    gaps: bool = True

    @cached_property
    def identifiers(self) -> tuple:
        return tuple(K.MAIN_IDENTIFIERS[index] for index in self.records)

    @property
    def widths(self) -> tuple:
        return self.policy.logical_sizes


MAIN_PLAN = MainPlan(tuple(range(20)), MAIN_PADDING, (0, 1, 7, 15, 19))
ANDROID_PLAN = MainPlan(ANDROID_MAIN, ANDROID_PADDING, (0, 1, 7, 14))
MAC_INTEL_PLAN = replace(MAIN_PLAN, normalized=(), gaps=False)


@dataclass(frozen=True)
class SpcForm:
    """The values that differ between SPC forms: the container version, the record plan and the claims of the device
    profile. A ``build_capability`` of None sends the record of the session's revocation data. A row of ``FORMS``
    leaves ``version`` at 0; ``spc_form`` sets it.
    """

    plan: MainPlan
    platform: tuple
    security_level: bytes
    capabilities: bytes
    blob_client: bytes
    platform_prefix: bytes
    build_capability: bytes | None
    identity: bool
    version: int = 0


_MACOS = SpcForm(
    plan=MAIN_PLAN,
    platform=(13, 0, 0),
    security_level=K.INITIAL_PAYLOAD,
    capabilities=K.FLAGS_PAYLOAD,
    blob_client=K.BLOB_CLIENT,
    platform_prefix=K.PLATFORM_PREFIX,
    build_capability=None,
    identity=True,
)
_ANDROID = replace(
    _MACOS,
    plan=ANDROID_PLAN,
    blob_client=K.BLOB_CLIENT_ANDROID,
    platform_prefix=K.PLATFORM_PREFIX_ANDROID,
    build_capability=K.EXT_BUILD_CAPABILITY_ANDROID,
    identity=False,
)
# By profile and certificate size.
FORMS = {
    ("macos", 1024): replace(
        _MACOS,
        security_level=K.INITIAL_PAYLOAD_MAIN,
    ),
    ("macos", 2048): replace(
        _MACOS,
        plan=MAC_INTEL_PLAN,
        platform=(15, 0, 0),
        security_level=K.INITIAL_PAYLOAD_RSA2048,
        capabilities=K.FLAGS_PAYLOAD_RSA2048,
        blob_client=K.BLOB_CLIENT_RSA2048,
    ),
    ("android", 1024): _ANDROID,
    ("android", 2048): replace(_ANDROID, platform=(15, 0, 0)),
}
_NEEDS = {1: 1024, 2: 2048, 3: 2048}


def spc_form(profile: str, modulus: bytes | None, spc_version: int = 0, video_pair: bool = False) -> SpcForm:
    """The form of an SPC of ``profile`` on a certificate with ``modulus``, or ValueError for a form that cannot be.

    A ``modulus`` of None (a certificate that does not parse) takes the row of the size that ``spc_version``
    needs, else the first row of the profile, and skips the size check. ``spc_version`` 0 sends the container
    of the certificate size (1 for RSA-1024, 2 for RSA-2048); 3 needs a plan without gaps.
    """
    sizes = [size for name, size in FORMS if name == profile]
    if not sizes:
        raise ValueError(f"Unknown SPC profile {profile!r}")
    if type(spc_version) is not int or spc_version not in (0, 1, 2, 3):
        raise ValueError(f"spc_version {spc_version!r} is not 0, 1, 2 or 3")
    if video_pair and spc_version != 3:
        raise ValueError("video_pair needs spc_version 3")
    need = _NEEDS.get(spc_version)
    if modulus is None:
        bits = need if need in sizes else sizes[0]
    else:
        bits = 8 * len(modulus)
        if need and bits != need:
            raise ValueError(f"SPC v{spc_version} needs an RSA-{need} certificate, not RSA-{bits}")
    form = FORMS.get((profile, bits))
    if form is None:
        raise ValueError(f"The {profile} SPC profile has no form for an RSA-{bits} certificate")
    if spc_version == 3 and form.plan.gaps:
        raise ValueError("SPC v3 needs the macos profile")
    return replace(form, version=spc_version or (1 if bits == 1024 else 2))
