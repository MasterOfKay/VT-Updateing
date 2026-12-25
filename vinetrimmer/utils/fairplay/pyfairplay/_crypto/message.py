"""The certificate message expansion as closed uint32 word equations.

Sixteen physical LE32 words supply the first sixteen rounds. A causal
prefix expansion and a shared-word mixer supply the remaining rounds.
Every selection map is indexed only by the public round number.
"""

from __future__ import annotations
from dataclasses import dataclass

_INPUT_WORD_ORDER = (8, 12, 14, 10, 1, 14, 14, 4, 1, 8, 11, 7, 2, 0, 14, 9)
_DERIVED_WORD_ORDER = (
    0,
    1,
    2,
    3,
    4,
    1,
    1,
    2,
    5,
    2,
    6,
    7,
    8,
    0,
    9,
    10,
    7,
    2,
    1,
    3,
    10,
    1,
    6,
    3,
    6,
    0,
    10,
    2,
    11,
    12,
    13,
    10,
    14,
    7,
    1,
    14,
    12,
    14,
    9,
    15,
    16,
    1,
    3,
    2,
    1,
    0,
    10,
    17,
)


MASK = 0xFFFFFFFF


@dataclass(frozen=True)
class CertificatePrefixExpansion:
    """Fold each successive physical input word into a natural prefix word."""

    input_words: tuple[int, ...]

    def expand(self) -> tuple[int, ...]:
        w0, w1, w2, w3, w4, w5, w6, w7, w8, w9, w10, w11, w12, w13, w14, w15 = (
            self.input_words
        )
        p1 = (w1 + (w0 & 0xFCC803EB)) & MASK
        p2 = ((w2 ^ w0 ^ 0x4A8F4C7F) + (p1 ^ 0x6E51443A) + 1) & MASK
        input3 = p1 ^ ((w0 ^ 0xFC0D123A) + w3 + 1) & MASK ^ 0xCC0637C3
        p3 = ((p2 ^ 0x0096A472) + input3 + 1) & MASK ^ 0xA0C4EFCE
        p4 = (
            (p3 ^ 0x0B24601C)
            + (p2 & 0x00BE09D6)
            + (p1 ^ 0x6FFEE41D)
            + (w0 ^ 0xA725E08A)
            + w4
            + 2
        ) & MASK ^ 0x5389D651
        input5 = p1 ^ ((w5 - (w0 & 0x6DF1D9ED)) & MASK) ^ 0x20B1EB8B
        p5 = ((p3 ^ 0xC71ABFA4) + input5 - (p2 ^ 0x288AC2A6) + 0x80000000) & MASK
        combined5 = p5 ^ (p4 & 0x7A079A7E)
        complementary5 = p5 ^ (p4 & 0x85F86581)
        input6 = p1 ^ ((w0 ^ 0xC2B5D4EE) + w6 + 1) & MASK ^ 0xBE5E7223
        input6 = ((p2 & 0x7B9A33B4) + input6) & MASK ^ 0x20C4EFCE
        p6 = ((combined5 ^ 0x00A439AD) + (input6 ^ p3 ^ p4 ^ 0x35496B2F) + 1) & MASK
        input7 = ((p2 ^ 0x2834B77A) + (p1 ^ 0x1FA4D42A) + (w7 ^ w0 ^ 0xB39A46C5)) & MASK
        selected3 = ((p3 ^ 0x04408032) & 0x66698632) ^ 0x80167189
        p7 = (
            (p6 ^ 0x5A14EE93)
            + (p5 ^ selected3 ^ input7 ^ (p4 & 0x85F86581) ^ 0x0CFEA8C2)
        ) & MASK
        input8 = (
            (p2 ^ 0x17A9ED78) + (p1 ^ 0xB108AB47) + (w8 ^ w0 ^ 0xF1C3A09B) + 1
        ) & MASK
        input8 ^= p3 ^ p4 ^ 0x5681F72A
        p8 = (
            (combined5 ^ 0x2C8CB33B)
            + input8
            + (p6 ^ 0xEF6DD551)
            + (p7 ^ 0x15AF2DA2)
            + 1
        ) & MASK ^ 0x0AD22D53
        input9 = (
            (p3 ^ 0x1C898368)
            - (p2 ^ 0xDE4B2D72)
            - (w9 ^ w0 ^ p1 ^ 0x6A4343D1)
            + 0x7FFFFFFF
        ) & MASK
        p9 = (
            (input9 ^ (p5 & 0xE73E431E) ^ (p4 & 0x9DF9FDE1) ^ 0xD2739182)
            + (p6 ^ 0xC0EAE719)
            + (p7 ^ 0x51BA18A1)
            + (p8 ^ 0x6668BFFF)
            + 0x80000001
        ) & MASK
        input10 = (
            (combined5 ^ 0xA286158C)
            + (w10 ^ p1 ^ w0 ^ p2 ^ 0x38A41AA8)
            + (p3 ^ 0x291BE76B)
            + (p4 ^ 0x3725411E)
            + 1
        ) & MASK
        input10 ^= p6 ^ p7 ^ 0x9E75DEFD
        p10 = ((p8 ^ 0x7D6FA752) + input10 + 1) & MASK ^ p9 ^ 0x9BB1915B
        input11 = p2 ^ p1 ^ ((w11 + (w0 ^ 0x101BB9B6) + 1) & MASK) ^ 0x86F3E772
        input11 = (
            (combined5 ^ 0xCF5A2B21)
            + input11
            + (p3 ^ 0x3AA34856)
            + (p4 ^ 0x1CC29018)
            + 3
        ) & MASK
        p11 = (
            (p9 ^ 0x5B313437)
            + ((p6 & 0xDF028573) ^ input11)
            + (p8 ^ 0x1C6606C7)
            + (p7 ^ 0xDDD4641E)
            - ((p10 ^ 0xDEDB3359) & 0x353EC385)
            + 0x80000003
        ) & MASK
        selected5 = (p5 & 0xB0613A1B) ^ (p4 & 0x30011A1A) ^ 0x10011210
        selected8 = (p8 & 0xA3D42957) ^ 0x5EFBFFFB
        input12 = (
            (w12 + (w0 & 0x35D1330E) + (p1 ^ 0x4937732A) + (p2 ^ 0x7C02A852) + 2) & MASK
            ^ p3
            ^ 0x9A033252
        )
        input12 = (
            (p4 ^ 0x52C01CD2) + selected5 + input12 + (p6 ^ 0xC30C43BD) + 1
        ) & MASK
        input12 = ((input12 ^ (p7 & 0x5E307613)) + (p8 ^ 0xA9060404) + selected8) & MASK
        p12 = (
            (p11 ^ 0xD7849C71)
            + (p10 ^ 0xE666B044)
            + (((input12 + 1) & MASK) ^ p9 ^ 0x9C64630D)
            + 1
        ) & MASK
        input13 = (
            ((p1 ^ 0xD7A87846) + (w0 ^ 0x9B17D87F) + w13) & MASK
            ^ 0x6B62F646
            ^ p2
            ^ 0x30530129
        )
        input13 = ((p3 ^ 0xC110EB48) + input13) & MASK
        input13 = (
            (p6 ^ 0xFBDFFB6D) + (input13 ^ complementary5 ^ 0xF1975657) + 1
        ) & MASK
        p13 = (
            (p12 ^ 0xAA0C5045)
            + (p11 ^ 0xEF925580)
            + (p10 ^ 0x340DB37A)
            + (p8 ^ 0x62CA27DC)
            + (input13 ^ (p7 & 0x48CBB108))
            + (p9 ^ 0x673DDCFF)
            + 0x80000003
        ) & MASK
        input14 = (
            w14
            + (w0 ^ 0x1340E87F)
            + (p2 ^ 0x79E29503)
            + (p1 ^ 0x66B81EFE)
            + (p3 ^ 0x398B67EB)
            + (p4 ^ 0x0AB1603E)
            + 4
        ) & MASK
        input14 = ((p6 ^ 0x7127B142) + (input14 ^ combined5 ^ 0x3B4BD46F) + 1) & MASK
        input14 ^= p7 ^ p8 ^ 0xEFB2248D
        p14 = (
            (p11 ^ 0xD0F3873F) + (p10 ^ 0x7112D10D) + input14 + (p9 ^ 0xB89FFC06)
        ) & MASK ^ 0x5E804D0A
        input15 = (
            (p1 ^ 0x0912CF17)
            + (p2 & 0x3876C112)
            - ((p3 ^ 0x0000A50E) & 0xC218B53E)
            + (w15 ^ w0 ^ 0x49A7C725)
        ) & MASK
        input15 = (
            ((input15 + ((p4 & 0xFD19D7E5) ^ 0x5109D641)) & MASK)
            ^ combined5
            ^ 0x1F5BD898
        )
        p15 = (input15 + (p7 ^ 0xC26A73B8) + (p6 ^ 0x7F482D52)) & MASK ^ p8 ^ 0xA03578E0
        return (w0, p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11, p12, p13, p14, p15)


@dataclass(frozen=True)
class CertificateDerivedWords:
    """Mix the natural prefix words into the compressor's shared messages."""

    prefixes: tuple[int, ...]

    def derive(self) -> tuple[int, ...]:
        w0, p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11, p12, p13, p14, p15 = (
            self.prefixes
        )
        combined5 = p5 ^ (p4 & 0x7A079A7E)
        complementary5 = p5 ^ (p4 & 0x85F86581)
        branch3 = (
            (p1 ^ 0x37A659A5) + (p3 ^ 0x3AF5CAE7) + w0 - (p2 ^ 0x78143735) + 1
        ) & MASK
        branch3 ^= 0xD389D651
        branch5 = (
            (((p3 ^ 0x748A6D30) + p2 + ((p4 & 0xEA7121A1) ^ 0xBDFEFFFE) + 1) & MASK)
            ^ combined5
            ^ 0x23146181
        )
        alternate5 = ((combined5 ^ 0xF5414115) + (p4 ^ branch3 ^ 0x91A4F8A0) + 1) & MASK
        linear5 = (
            (p3 ^ 0xFD314166)
            + (combined5 ^ 0xE477037D)
            + (p4 ^ 0x7538B4A8)
            + (p1 ^ (p2 & 0x7665D06D))
            + 1
        ) & MASK
        branch7 = (
            (p6 ^ 0x7487682C)
            + (p7 ^ 0x1783D7C9)
            + (p3 ^ 0x20C4EFCE)
            + (combined5 ^ 0x100C82A4)
            + ((p4 ^ 0x03088410) & 0x834EACBC)
        ) & MASK
        branch8 = ((p7 ^ p6 ^ alternate5 ^ 0xB5382841) + (p8 ^ 0x25AFE886)) & MASK
        selected8 = (p8 & 0x833EBF78) ^ 0x7C91F598
        input9 = ((p9 ^ 0x5F198BA7) + (p7 ^ p8 ^ 0x072CF1F6)) & MASK
        branch9a = (
            p9 ^ 0xA06135DB ^ ((branch5 + (p7 & 0x52839BBC) - (p6 & 0x514B989F)) & MASK)
        )
        branch9b = (
            (((p6 ^ combined5 ^ 0x03BB5B20) + (p7 ^ 0x63FDA2ED) + 1) & MASK)
            ^ (p9 & 0xD499D966)
            ^ p8
            ^ 0xC581EB0E
        )
        branch9c = (
            (p9 ^ 0x64B09967) + p6 + (p7 ^ 0x396DDC2D) + (p8 ^ 0x21F4570B) + 0x80000001
        ) & MASK
        alternate7 = ((p6 ^ complementary5 ^ 0x28F7EECF) + (p7 ^ 0x1D80C226) + 1) & MASK
        branch9d = ((p9 ^ 0x4E1D128D) + (alternate7 ^ p8 ^ 0xB26D615B)) & MASK
        selected9 = (p9 & 0xF14B7BD2) ^ 0x80000000
        branch10a = ((p10 ^ 0xBB9905EA) + (branch9a ^ p8 ^ 0xA4008898)) & MASK
        selected10 = (p10 & 0x09179138) ^ 0x61C3558E
        feedback10 = ((input9 + 1) & MASK) ^ p10 ^ 0xA7B9598C
        linear10 = (p9 + (p10 ^ 0x8897486B) + 1) & MASK
        mix10 = (
            (p7 ^ 0x814EA1BC)
            + (p6 ^ linear5 ^ 0x7442B61D)
            + (p8 ^ 0x304F4726)
            + (p10 ^ 0x9C3D7AD4)
            + (p9 ^ 0x4C27CE6E)
            + 3
        ) & MASK ^ 0x5C612562
        feedback11 = mix10 ^ p11 ^ 0xD569AFCF
        selected11 = (p11 & 0xCA71DA1B) ^ (p9 & 0x24E3D917) ^ 0x462C921A
        input11 = p11 & 0x55B05FE1
        feedback12 = (feedback11 + (p12 ^ 0xC3D1FA26) + 1) & MASK
        input12 = feedback10 ^ p11 ^ p12 ^ 0xE7886ABB
        alternate12 = p12 ^ p11 ^ p10 ^ 0x0CECC81B
        branch12 = ((p12 ^ 0x1A53E15D) + (p11 ^ 0x39576A35)) & MASK
        branch13a = (
            p12 ^ (((p10 ^ 0xD65A2B13) + (p11 ^ 0x6CA1496B)) & MASK) ^ 0xDAEA636C
        ) + (p13 ^ 0x2ADE178B) & MASK
        branch13b = ((input11 ^ branch10a) + (p13 ^ 0x16614FCC)) & MASK
        branch13c = (
            (selected8 ^ ((branch7 + 1) & MASK) ^ 0x7E83D8C8)
            + (p13 ^ 0x81F9FCEC)
            + (p9 ^ 0x4DD47C35)
        ) & MASK
        branch13d = (
            (p12 ^ 0xA66A7C06)
            + (p13 ^ 0xA41936B3)
            + (selected10 ^ selected11 ^ p8 ^ 0xAD2FEBD7)
        ) & MASK
        combined14 = p12 ^ p13 ^ p14
        branch14a = ((p12 ^ 0x7B08E70A) + (combined14 ^ 0x52D3B616) + branch13b) & MASK
        branch14b = ((combined14 ^ 0x5EB6DE6C) + (p11 ^ 0xFE0CCD5C) + branch13c) & MASK
        feedback14 = (p13 - (combined14 ^ 0x8360BC47)) & MASK
        selected14 = ((combined14 & 0x47D14AD0) ^ 0x42104050) ^ ((branch13d + 1) & MASK)
        mix14 = (
            (p12 ^ 0x0048931A)
            + (combined14 ^ 0x0F1CDCCE)
            + (p13 ^ 0x4A2C97C6)
            + (linear10 ^ p11 ^ 0x63FDC018)
        ) & MASK
        alternate14 = (
            ~((input12 ^ p13 ^ 0x2C3C0417) + (combined14 ^ 0xCC54AE4F))
        ) & MASK
        branch14g = (
            (((p11 ^ 0xF8677420) + (p10 ^ 0x0351120A) + branch9b + 1) & MASK)
            ^ p14
            ^ 0xAFA227E8
        )
        branch14h = (
            (branch9c ^ alternate12 ^ 0xDCAC2E0A)
            + (p13 ^ 0xDBA548D5)
            - (combined14 ^ 0xF3B38285)
        ) & MASK
        input15 = (
            ((p15 + (p10 ^ 0x3DD6FA20) + (p9 ^ 0xCAC7BD35)) & MASK) ^ p11 ^ 0xDAA9508E
        )
        terminal = (
            (p12 ^ 0x81F31F80)
            + (combined14 ^ 0x409F0C7F)
            + (p13 ^ 0x286BDA7D)
            + input15
            + 0x80000000
        ) & MASK
        first = (
            (terminal ^ 0xBB719D29) + branch13a - (combined14 ^ 0xEC0BA4E2) + 0xEE028757
        ) & MASK
        second = ((terminal ^ 0xBC34B940) + branch14a - 0x6FE2002B) & MASK
        third = (
            (p10 ^ 0xD14A1C65)
            + (terminal ^ 0xB338D231)
            + branch14b
            - (p12 ^ 0xA910ADCC)
            - 0x01893594
        ) & MASK
        fourth = (
            (combined14 ^ 0xF230447C) + (terminal ^ 0x581BCFC8) - 0x72CE4C5C
        ) & MASK
        fifth = ((feedback14 ^ terminal ^ 0xF52B255D) + 0x1C8972E9) & MASK
        sixth = ((terminal ^ 0xA92116C4) + selected14 + 0x319E0AC8) & MASK
        mix15 = ((terminal ^ 0xC9E19F22) + (selected9 ^ branch8)) & MASK
        selected15 = (
            (0x7FFFFFFE - ((p10 & 0x59D414BA) ^ 0x07576FEE)) & MASK
        ) ^ 0x28F89002
        seventh = (
            selected15
            + (p12 & 0x1D15A3D3)
            + (p13 ^ 0x80E6FE24)
            + 2 * (p11 & 0x7DC566FE)
            + (combined14 ^ 0x8805D5FA)
            + mix15
            - ((p11 + 0x2D937A36) & MASK)
            - 0x05C98759
        ) & MASK
        eighth = (terminal + 0xB08A8B2B) & MASK
        tenth = ((mix14 ^ (terminal & 0xC68BAAA9)) + 0xFB60523C) & MASK
        eleventh = (alternate14 + (terminal ^ 0x61CF8FCB) + 0xCFE44AA7) & MASK
        twelfth = (terminal - 0x4F7574D5) & MASK
        thirteenth = (branch14g + (terminal ^ 0x4EC6B7BB) - 0x2BD367FA) & MASK
        fourteenth = (
            (terminal ^ feedback12 ^ p12 ^ p14 ^ 0x3A50764D) - 0x6473FD9C
        ) & MASK
        fifteenth = ((branch14h ^ terminal ^ 0x162A2954) + 0x17561DC2) & MASK
        tail15 = (
            (p13 ^ 0x81CB18C0) + (combined14 ^ 0xF67F1C0D) + (p12 ^ 0x80000000)
        ) & MASK
        sixteenth = ((terminal ^ tail15 ^ 0xD216B31F) - 0x07F92674) & MASK
        last = (
            (combined14 ^ 0xC1686B3A)
            + (terminal & 0x1E11720F)
            + (((branch9d + 1) & MASK) ^ p10 ^ 0x056AB066)
            + (p13 ^ 0x96054A74)
            + branch12
            - 0x16EF8DDD
        ) & MASK
        return (
            first,
            second,
            third,
            fourth,
            fifth,
            sixth,
            seventh,
            eighth,
            fifth,
            tenth,
            eleventh,
            twelfth,
            thirteenth,
            fourteenth,
            fifteenth,
            sixteenth,
            last,
            fourteenth,
        )


@dataclass(frozen=True)
class CertificateMessageSchedule:
    """Expand a certificate block and select the message word for every round.

    A derived word is computed once even when several rounds use it. Both
    selection maps are fixed protocol parameters indexed only by round number.
    """

    words: tuple[int, ...]

    def __post_init__(self) -> None:
        words = tuple(self.words)
        if len(words) != 16 or any(
            (type(word) is not int or not 0 <= word <= 0xFFFFFFFF for word in words)
        ):
            raise ValueError("A certificate message requires sixteen uint32 words")
        object.__setattr__(self, "words", words)

    def expand(self) -> tuple[int, ...]:
        derived = _derive_message_words(self.words)
        return tuple((self.words[index] for index in _INPUT_WORD_ORDER)) + tuple(
            (derived[index] for index in _DERIVED_WORD_ORDER)
        )


def message_schedule(words: tuple[int, ...]) -> tuple[int, ...]:
    """Compatibility entry for callers that already supply physical words."""
    return CertificateMessageSchedule(tuple(words)).expand()


def _derive_message_words(words: tuple[int, ...]) -> tuple[int, ...]:
    """Return the eighteen shared message words, before round selection."""
    prefixes = CertificatePrefixExpansion(tuple(words)).expand()
    return CertificateDerivedWords(prefixes).derive()
