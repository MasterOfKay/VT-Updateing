"""The seal of the [SK...R1] record for a certificate whose licence server has a D function of its own.

A licence server of the SDK opens the record with the secret that ``AppendCipher`` derives from the certificate.
The first-party licence server of a certificate derives the secret from R2 alone:

    DASk = AES-128-ECB(K3, SHA-1(R2 || TAIL27)[:16]) XOR S3

S3 is a 47-round state machine over R2 || TAIL27: each of the first 47 bytes of the buffer sends the 16 state
bytes through the S-box, then XORs the last byte of the buffer into the result. The values fit one certificate.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1

from Crypto.Cipher import AES


@dataclass(frozen=True)
class Seal:
    """The constants of one D function."""

    tail27: bytes
    init16: bytes
    sbox: bytes
    k3: bytes

    def key(self, r2: bytes) -> bytes:
        """The 16-byte secret of the [SK...R1] record that goes with the 21-byte R2 record."""
        r2 = bytes(r2)
        if len(r2) != 21:
            raise ValueError("R2 must contain exactly 21 bytes")
        buffer = r2 + self.tail27
        state = self.init16
        for byte in buffer[:47]:
            state = bytes(self.sbox[value ^ byte] for value in state)
        hashed = sha1(buffer).digest()[:16]
        return bytes(a ^ b ^ buffer[47] for a, b in zip(AES.new(self.k3, AES.MODE_ECB).encrypt(hashed), state))


SEALS = {
    bytes.fromhex("ff9fd86d95d8e7bd2c78f5a3f224ed27e3c489cd"): Seal(
        tail27=bytes.fromhex("80d35ce97a0fa845e68b34e1924700bd7e430cd9aa7f583516fbe4"),
        init16=bytes.fromhex("0506899edfbe481c974f0add1b1872a5"),
        sbox=bytes.fromhex(
            "fd64210eba8cbfd7ee798663162bcd7af525c014a580520bdcd8b7137ec12f2a"
            "56041b4cf8542ece3ba8e8f1036bedfe583787da93b6c9500fa1356066726adf"
            "329442e378e55fb019d9f01517b1eaa971730d773192cc44e2f97c059e979dc8"
            "c3065d435c856fbc3df3d2ab09005b511cb85ae48338c2d3a7268e70c718cbbd"
            "742dbe7fef57d199e66de9d09b40a3ddcf9069ca48d4a6b9118fb4ac7bd559b2"
            "84556765911e3f821f1d079f458d34ebe7c6886836755346ae89f702f4413398"
            "c512a4a2ad0a4d10b5fb08e00195223caf3e962923ff49f6bbfaec249a0ce120"
            "6c61289c2c76fcd64ec48bf24f47db4b274ade308aaa6eb35e3aa08139627d1a"
        ),
        k3=bytes.fromhex("2c272cab2d8c32fcacb3a4aa37534563"),
    )
}
"""The D function of each application certificate that has one, by the SHA-1 of its DER.

The origin of the values is in the README of the plugin. The table holds no account and no content key.
"""


def seal_of(certificate: bytes | bytearray | memoryview) -> Seal | None:
    """The seal of ``certificate``, or None when its licence server takes the secret derived from the certificate."""
    return SEALS.get(sha1(bytes(certificate)).digest())
