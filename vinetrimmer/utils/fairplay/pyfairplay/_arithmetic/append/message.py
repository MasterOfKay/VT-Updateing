"""The private append compression message schedule.

The first forty-eight rounds select bytes from the certificate cipher block.
The last sixteen rounds mix a shared bank of prefix words. All arithmetic
belongs to the unsigned32-bit ring; the schedule has no mutable cipher state.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_WORD_MASK = 0xFFFFFFFF
_BYTE_ORDER = (
    8,
    15,
    11,
    11,
    13,
    2,
    10,
    6,
    8,
    9,
    15,
    9,
    4,
    15,
    13,
    3,
    14,
    11,
    15,
    13,
    12,
    5,
    2,
    6,
    0,
    6,
    12,
    12,
    14,
    3,
    7,
    2,
    1,
    13,
    0,
    4,
    3,
    13,
    0,
    4,
    15,
    10,
    3,
    6,
    11,
    8,
    13,
    2,
)


@dataclass(frozen=True, slots=True)
class AppendMessageSchedule:
    """Expand one certificate cipher block into sixty-four round messages.

    This object owns an immutable sixteen-byte block. Prefix expansion and
    feedback mixing are separate from the compressor's four-word recurrence,
    so the message dependency is explicit and independent of cipher state.
    """

    ciphertext: bytes = field(repr=False)

    def __post_init__(self) -> None:
        ciphertext = bytes(self.ciphertext)
        if len(ciphertext) != 16:
            raise ValueError("An append message schedule requires sixteen bytes")
        object.__setattr__(self, "ciphertext", ciphertext)

    def expand(self) -> tuple[int, ...]:
        """Return the complete round message sequence as unsigned words."""
        phases = self._prefix_words()
        first_pair = self.ciphertext[0] ^ self.ciphertext[1]
        lower = self._lower_feedback(phases, first_pair)
        upper = self._upper_feedback(phases, lower)
        selected = tuple(self.ciphertext[index] for index in _BYTE_ORDER)
        return selected + lower + upper

    def _prefix_words(self) -> tuple[int, ...]:
        """Expand sixteen independent cipher bytes into sixteen word phases."""
        x0, x1, x2, x3, x4, x5, x6, x7, x8, x9, x10, x11, x12, x13, x14, x15 = (
            self.ciphertext
        )
        first_pair = x0 ^ x1
        phase0 = x0
        phase1 = (0xF8D236A4 ^ x0) + (x1 ^ x0 ^ 0x5BAAC867) & _WORD_MASK
        phase2 = phase1 + x2 + 1 & _WORD_MASK
        phase3 = (
            (first_pair ^ 0x3804DD92) + (x0 ^ 0xF173A289) + x3 ^ phase2 & 0x104C69A3
        ) & _WORD_MASK
        phase4 = (
            1
            + (x1 ^ x0 ^ 0x184CA931)
            + ((0xB2E670C7 ^ phase3) + (x4 ^ 0xB14110B6 ^ x0))
            + (phase2 ^ 0x21404A75)
            & _WORD_MASK
        )
        phase5 = (
            0x5FCB8103
            + (0x6616A50F ^ x1 ^ x0)
            + (x5 + (0xA9 ^ x0))
            + ((0x1E1AFEA8 ^ phase4) + (0xF2D22458 ^ phase2) + (0xF68860BB ^ phase3))
            & _WORD_MASK
        )
        phase6 = (
            0x23287D03
            + (0xA2091943 ^ phase5)
            + ((0xF7FFE374 ^ phase4) + (x0 ^ 0x15))
            + (
                x6
                + (x1 ^ 0x31A14C8A ^ x0)
                + ((0xCA926C97 & phase3) + (0x69C735D1 ^ phase2))
            )
            & _WORD_MASK
        )
        phase7 = (
            3
            + (
                0x0145593B & phase3
                ^ 0x500A6001
                + (0xCEC0C3F1 ^ phase2)
                + (1 + (x0 ^ 0x0000065F ^ x7) + (x1 ^ 0x0000041A ^ x0) & 0x000007FF)
            )
            + ((0x3408A095 ^ phase4) + (0x7D33745C ^ phase5))
            + (0xDBDDE0E4 ^ phase6)
            & _WORD_MASK
        )
        phase8 = (
            0x1EE97C50
            ^ 1
            + (0x8DA0D8EC ^ phase5)
            + (
                (phase2 & 0x10481C9B)
                + ((0xF4E2185E ^ x0) + x8 ^ (x1 ^ 0xC7E2529A ^ x0) & 0xC34242CB)
                ^ phase3
                ^ (0x49E33E07 ^ phase4)
            )
            ^ phase6
        ) + (0x5B6534CF ^ phase7) & _WORD_MASK
        phase9 = (
            1
            + (0xFFAAFD53 ^ phase8)
            + (
                (0xD7FC9DCE ^ phase4)
                + (0x84AC68E2 ^ phase5)
                + (
                    0x14555DF1 & phase2
                    ^ 1 + (x1 ^ 0x2CF118E9 ^ x0) + (0x7858AE98 ^ x0 ^ x9)
                    ^ (0xBBD76824 ^ phase3)
                )
                ^ phase7
                ^ (0x0FBDC489 ^ phase6)
            )
            & _WORD_MASK
        )
        phase10 = (
            0x63572B06
            + (0xA200898D ^ phase6)
            + ((0x37EE6778 ^ phase4) + (0x4ADE96F1 ^ phase2))
            + ((0xEEA78405 ^ phase3) + (0x64 ^ x0) + ((phase7 ^ 0xA352D632) + x10))
            + ((x1 ^ 0xBA37517F ^ x0) + (0x1E8C0F11 ^ phase5))
            ^ 0xBC073ADD & phase8
        ) + (0x929D30CC ^ phase9) & _WORD_MASK
        phase11 = (
            1
            + (0x1757A305 ^ phase7)
            + (0 - (0x5FC185B4 & phase6) + (0x69691645 & phase8))
            + (
                (
                    1
                    + (0x7FD3929B & phase3)
                    + ((0x6AB55532 ^ phase2) + (0x7C27E8DF ^ phase4))
                    + (x1 ^ 0x63F43B6D ^ x11)
                    ^ 0xB8E1E2A8 & phase5
                )
                + (phase9 ^ 0x98B413FC)
                + (0x1F82C4D2 ^ phase10)
            )
            & _WORD_MASK
        )
        injected12 = (
            (phase2 ^ 0x49A19E9D)
            + (first_pair ^ 0xE0A838D5)
            + (x0 ^ 0x1381A03A)
            + x12
            + 3
            ^ phase3
            ^ 0x2C6CA6C6
        )
        injected12 += (phase4 ^ 0x06366A12) + (phase5 & 0x4AE24E04) + 1
        mixed12 = phase6 ^ injected12
        phase12 = (phase11 ^ 0xDA255442) + (
            phase9
            ^ 0x13B1D037
            ^ phase8 & 0x447D1583
            ^ (mixed12 ^ 0x0986BDA1) + (phase7 ^ 0xDCC4CB4D) + 1
        ) - (phase10 & 0x89F2FA88) + 1 & _WORD_MASK
        phase13 = (0x6F6A3371 ^ phase11) + (
            1
            + (
                0xA141DF02
                ^ phase5
                ^ 3
                + (phase2 ^ 0xD9380F3A)
                + (0 - (0x908CA370 & phase4) + (x13 ^ 0xAABABDF9 ^ x0))
                + ((0x991467A6 ^ phase3) + (x1 ^ 0x74B9F8FE ^ x0))
            )
            + ((0x82A68928 ^ phase6) + (phase7 ^ 0xBEE8C1CB))
            ^ phase10
            ^ (phase9 & 0xB55F9BDD ^ 0xC4FF92B1)
            ^ phase8
        ) & _WORD_MASK
        phase15 = (
            1
            + (
                0x54442201
                ^ phase12 & 0x5CB956E3
                ^ (
                    phase10
                    ^ (0x62EDEA0F ^ phase5)
                    + (0x6B3D7526 ^ phase6)
                    + (
                        (
                            0x269A73E5 & phase4
                            ^ (0x2E93070B ^ phase3)
                            + (x1 ^ x0 ^ 0x7BDCE58E)
                            + ((0xE457ADDB ^ x15 ^ x0) + (phase2 ^ 0xDEED1C0D))
                        )
                        + (phase9 ^ 0x455FEC95)
                    )
                    + ((0xA45E3BA8 ^ phase7) + (0xC18C96EC ^ phase8))
                )
                ^ phase11
            )
            + (phase12 ^ 0x414E8DAF ^ phase13)
            & _WORD_MASK
        )
        phase14 = (
            phase10
            ^ phase11
            ^ (
                0x2C56121B
                ^ 1
                + (0x97A0AF1A ^ phase8)
                + (
                    (phase9 ^ 0x6E555196)
                    + (
                        0xAD10CDDC
                        ^ phase7
                        ^ (
                            2
                            + (x1 ^ 0x31783E5F ^ x0)
                            + ((0x8738DB96 ^ phase4) + (0xB7CE8F5B & phase3))
                            + (
                                (x0 ^ 0xDDA63753)
                                + x14
                                + ((0xCBEA0DB8 ^ phase2) + (0 - (0x9675CC6B & phase5)))
                            )
                            ^ phase6
                        )
                    )
                )
            )
        ) + (0 - ((phase12 ^ 0x7651FB2B ^ phase13) & 0x16FE038A)) + (
            0 - (phase12 & 0x9AF1D670)
        ) & _WORD_MASK
        return (
            phase0,
            phase1,
            phase2,
            phase3,
            phase4,
            phase5,
            phase6,
            phase7,
            phase8,
            phase9,
            phase10,
            phase11,
            phase12,
            phase13,
            phase14,
            phase15,
        )

    @staticmethod
    def _lower_feedback(phases: tuple[int, ...], first_pair: int) -> tuple[int, ...]:
        last_pair = phases[14] ^ phases[15]
        w48 = last_pair ^ 0x7A108CE5
        w49 = ((phases[13] ^ phases[12] ^ 0xF65A78A2) + phases[12]) ^ (
            phases[14] & 0x05A7FA98
        )
        w49 = (w49 + (last_pair ^ 0xB2E359FB)) & _WORD_MASK
        total = (
            phases[6]
            + 4
            + (phases[11] ^ 0x51F46CAA)
            + (phases[12] ^ 0x559BB9F3)
            + (phases[9] ^ 0x6B430394)
            + (phases[8] ^ 0x67DC77A4)
            + (phases[10] ^ 0xEFAB614E)
            + (phases[7] ^ 0x97BF4160)
        )
        w50 = phases[15] ^ phases[12] ^ phases[13] ^ 0x8E0C7F6A ^ (total & _WORD_MASK)
        h = ((phases[5] - (phases[6] & 0x1633DB76)) ^ phases[7] ^ 0x149C6095) + (
            phases[8] ^ 0x8358AF01
        )
        a = (
            (h ^ phases[9] ^ phases[10] ^ 0x31C06258)
            + (phases[12] ^ 0x0C859EF1)
            + (phases[11] ^ 0x05ACC447)
        )
        w51 = (
            (a ^ phases[12] ^ phases[13] ^ phases[14] ^ 0xD8B5FD60)
            + (last_pair ^ 0x86A9AF29)
        ) & _WORD_MASK
        w52 = (
            (
                (phases[11] + (phases[12] ^ 0xA460FDC4))
                ^ phases[12]
                ^ phases[13]
                ^ 0x8E081636
            )
            + (phases[14] & 0x25470EFC)
            + (last_pair ^ 0x51EF4D9D)
        ) & _WORD_MASK
        a = (
            (
                (
                    (phases[2] ^ first_pair ^ (phases[3] & 0x79ABE7BD) ^ 0xF8E61688)
                    + (phases[4] ^ 0xC05AE9D6)
                )
                ^ phases[5]
                ^ 0x407055EF
            )
            + (phases[6] ^ 0x85BA52D7)
            + 1
        )
        b = (
            (a ^ phases[7] ^ phases[8] ^ 0x4A48B475)
            + (phases[10] ^ 0x13D6BB53)
            + (phases[11] ^ 0x7BA5236F)
            + 1
            - (phases[9] & 0x8888E242)
        )
        c = (b ^ phases[12] ^ 0x956CEA9F) + (phases[12] ^ phases[13] ^ 0xEE605D07) + 1
        w53 = (c ^ phases[15] ^ 0xDF3C7A5F) & _WORD_MASK
        return tuple(
            value & _WORD_MASK for value in (w48, w49, w50, w51, w52, w53, w50, w51)
        )

    @staticmethod
    def _upper_feedback(phases: tuple[int, ...], lower: tuple[int, ...]) -> tuple[int, ...]:
        """Return W56 through W63 from the natural word phases and W48..55."""
        pair15 = phases[14] ^ phases[15]
        w58 = (
            (phases[12] ^ phases[13] ^ 0x94FD830A)
            + (phases[10] ^ phases[12] ^ phases[11] ^ 0x0A93FAE6)
            + (phases[14] ^ 0x2B291812)
            + ((pair15 ^ 0x7A108CE5) & 0x7AE3579C)
        ) & _WORD_MASK
        branch4 = (phases[3] + (phases[4] ^ 0xA2EB4694) + 1) & _WORD_MASK
        branch6 = (
            (branch4 ^ phases[5] ^ (phases[6] & 0xA559940E) ^ 0xFCE7579F) + 1
        ) & _WORD_MASK
        branch9 = (
            (phases[8] ^ 0xA340FA31) - (phases[7] & 0xFA6AB4E7) + branch6
        ) & _WORD_MASK
        branch10 = (
            (phases[9] ^ branch9 ^ 0xD4855940) + (phases[10] ^ 0x705CB650) + 1
        ) & _WORD_MASK
        selected11 = (phases[11] & 0xFFDFFA30) ^ 0x175F9A44
        w60 = (
            (phases[14] ^ 0x9D942E0A)
            + (branch10 ^ phases[13] ^ selected11)
            + (pair15 ^ 0xB528247B)
        ) & _WORD_MASK
        total = (
            phases[2]
            + 3
            + (phases[8] ^ 0xA72DF4FA)
            + (phases[7] ^ 0x8D8ACFE3)
            + (phases[5] ^ 0xA8123175)
            + (phases[10] ^ 0x32437A02)
            + (phases[3] ^ 0x8C0BE191)
            - (phases[6] & 0x6FAFD84F)
            + (phases[9] ^ 0xA83BB177)
            + (phases[4] ^ 0x361CF6CD)
            + (phases[11] ^ 0xC92DB40B)
        ) & _WORD_MASK
        mixed13 = (
            (phases[12] ^ total ^ 0x4ABC98FE)
            + (phases[12] ^ phases[13] ^ 0xDB243DBC)
            + 1
        ) & _WORD_MASK
        w61 = ((mixed13 ^ phases[14] ^ 0x8D6B11A6) + (pair15 ^ 0x482C1333)) & _WORD_MASK
        return (
            lower[2],
            phases[15] ^ 0xE56DE7F1,
            w58,
            lower[5],
            w60,
            w61,
            lower[0],
            lower[2],
        )
