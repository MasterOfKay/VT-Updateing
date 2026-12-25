"""SPC version-1, version-2 and version-3 envelopes with hashlib SHA-1/SHA-256 and PyCryptodome RSA/AES.

Certificate parsing follows the native RSA1024/RSA2048 e65537 key-material
contract. It does not validate X.509 signatures. The body arrives already
aligned and is encrypted without adding or removing record padding.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
from typing import TYPE_CHECKING

from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import CMAC, SHA256
from Crypto.PublicKey import RSA

if TYPE_CHECKING:
    from Crypto.Cipher.PKCS1_OAEP import HashLike

_RSA_OID = bytes.fromhex("2a864886f70d010101")
# Where the certificate hash of each SPC version starts; the hash, the body size and the body follow.
_HASH_OFFSET = {1: 152, 2: 280}

# SPC v3 (FPS SDK 26): the protocol UUID replaces the payload IV, the master key is wrapped to the
# client, and the payload key and IV derive from it over the fixed seeds of the SDK's reference server.
V3_PROTOCOL_UUID = bytes.fromhex("6644ff2ba87c99b6ff9655270cd068a6")
V3_ENCRYPTION_KEY_SEED = bytes.fromhex("70d1e6c34f07e849b3a624340f4f176d")
V3_INTEGRITY_KEY_SEED = bytes.fromhex("96d3435f6ef08d7d121fa86b253e4ac9")
V3_ENCRYPTION_IV_SEED = bytes.fromhex("c11b3ed1a3803f4e1322a08803145ac6")


def _v3_payload_keys(master: bytes) -> tuple[bytes, bytes]:
    """The payload key and IV that an SPC v3 master key derives over the fixed seeds."""
    master = _sized(master, 16, "master")
    ecb = AES.new(master, AES.MODE_ECB)
    return ecb.encrypt(V3_ENCRYPTION_KEY_SEED), ecb.encrypt(V3_ENCRYPTION_IV_SEED)


def _v3_integrity_key(master: bytes) -> bytes:
    return AES.new(_sized(master, 16, "master"), AES.MODE_ECB).encrypt(V3_INTEGRITY_KEY_SEED)

def _bytes(value: bytes | bytearray | memoryview, name: str) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError(name + " must be bytes-like")
    return bytes(value)


def _sized(value: bytes | bytearray | memoryview, size: int, name: str) -> bytes:
    value = _bytes(value, name)
    if len(value) != size:
        raise ValueError(name + " must contain exactly %d bytes" % size)
    return value


class _DER:
    def __init__(self, value: bytes):
        self.value = value
        self.offset = 0

    def __bool__(self) -> bool:
        return self.offset != len(self.value)

    def take(self, wanted: int) -> _DER:
        remaining = len(self.value) - self.offset
        if remaining < 2 or self.value[self.offset] != wanted:
            raise ValueError("Invalid RSA certificate DER field")
        length = self.value[self.offset + 1]
        header = 2
        if length & 0x80:
            count = length & 0x7F
            if (
                not count
                or count > 8
                or count > remaining - 2
                or self.value[self.offset + 2] == 0
            ):
                raise ValueError("Invalid RSA certificate DER length")
            length = int.from_bytes(
                self.value[self.offset + 2 : self.offset + 2 + count], "big"
            )
            if length < 128:
                raise ValueError("Nonminimal RSA certificate DER length")
            header += count
        if length > remaining - header:
            raise ValueError("Truncated RSA certificate DER field")
        start = self.offset + header
        self.offset = start + length
        return _DER(self.value[start : self.offset])


def rsa_modulus(certificate: bytes | bytearray | memoryview) -> bytes:
    """Extract the exact 128-byte (RSA-1024) or 256-byte (RSA-2048) BE modulus the native parser accepts."""
    certificate = _bytes(certificate, "certificate")
    source = _DER(certificate)
    outer = source.take(0x30)
    if source:
        raise ValueError("Trailing bytes after RSA certificate")
    tbs = outer.take(0x30)
    if tbs and tbs.value[tbs.offset] == 0xA0:
        tbs.take(0xA0)
    tbs.take(0x02)
    for _ in range(4):
        tbs.take(0x30)
    spki = tbs.take(0x30)
    algorithm = spki.take(0x30)
    if algorithm.take(0x06).value != _RSA_OID:
        raise ValueError("Certificate key algorithm must be rsaEncryption")
    if algorithm:
        if algorithm.take(0x05).value or algorithm:
            raise ValueError("Invalid rsaEncryption parameters")
    bits = spki.take(0x03)
    if spki or len(bits.value) < 2 or bits.value[0] != 0:
        raise ValueError("Invalid RSA SubjectPublicKeyInfo bit string")
    bits = _DER(bits.value[1:])
    key = bits.take(0x30)
    if bits:
        raise ValueError("Trailing RSA key data")
    modulus, exponent = key.take(0x02).value, key.take(0x02).value
    if (
        key
        or len(modulus) not in (129, 257)
        or modulus[0] != 0
        or not modulus[1] & 0x80
        or not modulus[-1] & 1
        or exponent != b"\x01\x00\x01"
    ):
        raise ValueError(
            "Certificate must contain an odd RSA1024 or RSA2048 modulus and exponent 65537"
        )
    return modulus[1:]


def message_version(modulus: bytes | bytearray | memoryview) -> int:
    """The SPC message version of an RSA modulus: 2 for 256 bytes (RSA-2048), 1 for 128 bytes (RSA-1024)."""
    modulus = _bytes(modulus, "modulus")
    if len(modulus) == 256:
        return 2
    if len(modulus) == 128:
        return 1
    raise ValueError("RSA modulus must contain 128 or 256 bytes")


class _HashlibSHA1:
    """The small hash-object interface required by PyCryptodome OAEP/MGF1."""

    digest_size = 20

    @staticmethod
    def new(data: bytes | None = b"") -> hashlib._Hash:
        return hashlib.sha1(data or b"")


def encrypt_spc(
    body: bytes | bytearray | memoryview,
    certificate: bytes | bytearray | memoryview,
    key16: bytes | bytearray | memoryview,
    oaep_seed20: bytes | bytearray | memoryview,
    iv16: bytes | bytearray | memoryview,
    version: int,
) -> bytes:
    """Encrypt and serialise the complete SPC header plus body in the container of ``version`` 1 or 2.

    Version 2 needs an RSA-2048 certificate: OAEP-SHA256 wraps SPCK, the certificate hash is at offset
    280 and the body at offset 304. Version 1 needs an RSA-1024 certificate.
    """
    body = _bytes(body, "body")
    if not body or len(body) % 16 or len(body) > 0xFFFFFFFF:
        raise ValueError(
            "SPC body must be nonempty, 16-byte aligned and at most UINT32_MAX bytes"
        )
    certificate = _bytes(certificate, "certificate")
    key = _sized(key16, 16, "key16")
    seed = _sized(oaep_seed20, 20, "oaep_seed20")
    iv = _sized(iv16, 16, "iv16")
    modulus = rsa_modulus(certificate)
    public_key = RSA.construct((int.from_bytes(modulus, "big"), 65537), consistency_check=False)
    hash_algo: HashLike = _HashlibSHA1
    if version == 2:
        hash_algo, seed = SHA256, hashlib.sha256(seed).digest()

    def fixed_seed(size: int) -> bytes:
        if size != len(seed):
            raise ValueError("OAEP must request exactly %d seed bytes" % len(seed))
        return seed

    wrapped = PKCS1_OAEP.new(
        public_key, hashAlgo=hash_algo, randfunc=fixed_seed
    ).encrypt(key)
    encrypted = AES.new(key, AES.MODE_CBC, iv=iv).encrypt(body)
    return (
        version.to_bytes(4, "big")
        + bytes(4)
        + iv
        + wrapped
        + hashlib.sha1(certificate).digest()
        + len(encrypted).to_bytes(4, "big")
        + encrypted
    )


def encrypt_spc_v3(
    body: bytes | bytearray | memoryview,
    certificate: bytes | bytearray | memoryview,
    master16: bytes | bytearray | memoryview,
    oaep_seed20: bytes | bytearray | memoryview,
) -> bytes:
    """Encrypt and serialise the complete SPC version-3 container.

    OAEP-SHA256 wraps the master key, and the payload key and IV derive from it over the fixed seeds. The container ends with the AES-CMAC over wrapped key, certificate hash, extent and payload,
    under the integrity key that derives the same way. The container holds the wrapped key in a fixed 256-byte
    block, so it needs an RSA-2048 certificate.
    """
    body = _bytes(body, "body")
    if not body or len(body) % 16 or len(body) > 0xFFFFFFFF:
        raise ValueError(
            "SPC body must be nonempty, 16-byte aligned and at most UINT32_MAX bytes"
        )
    certificate = _bytes(certificate, "certificate")
    master = _sized(master16, 16, "master16")
    seed = hashlib.sha256(_bytes(oaep_seed20, "oaep_seed20")).digest()
    key, iv = _v3_payload_keys(master)

    def fixed_seed(size: int) -> bytes:
        if size != 32:
            raise ValueError("OAEP must request exactly 32 seed bytes")
        return seed

    public_key = RSA.construct(
        (int.from_bytes(rsa_modulus(certificate), "big"), 65537), consistency_check=False
    )
    wrapped = PKCS1_OAEP.new(public_key, hashAlgo=SHA256, randfunc=fixed_seed).encrypt(master)
    encrypted = AES.new(key, AES.MODE_CBC, iv=iv).encrypt(body)
    length = len(encrypted).to_bytes(4, "big")
    prefix = (
        (3).to_bytes(4, "big")
        + bytes(4)
        + V3_PROTOCOL_UUID
        + wrapped
        + hashlib.sha256(certificate).digest()
        + bytes(12)
        + length
    )
    mac = CMAC.new(_v3_integrity_key(master), ciphermod=AES)
    mac.update(prefix[24:] + encrypted)
    return prefix + encrypted + mac.digest()


@dataclass(frozen=True)
class SpcEnvelope:
    iv: bytes
    wrapped_key: bytes
    certificate_sha1: bytes
    encrypted_body: bytes
    version: int = 1
    integrity_tag: bytes = b""


def parse_spc(wire: bytes | bytearray | memoryview) -> SpcEnvelope:
    wire = _bytes(wire, "wire")
    version = int.from_bytes(wire[:4], "big")
    if version == 3:
        if len(wire) < 344 or wire[4:8] != b"\x00\x00\x00\x00":
            raise ValueError("Invalid SPC version-3 header")
        if wire[8:24] != V3_PROTOCOL_UUID:
            raise ValueError("Invalid SPC version-3 protocol UUID")
        size = int.from_bytes(wire[324:328], "big")
        if not size or size % 16 or len(wire) != 328 + size + 16:
            raise ValueError("Invalid SPC version-3 encrypted-body extent")
        return SpcEnvelope(b"", wire[24:280], wire[280:312], wire[328 : 328 + size], 3, wire[328 + size :])
    offset = _HASH_OFFSET.get(version)
    if offset is None or len(wire) < offset + 24 or wire[4:8] != b"\x00\x00\x00\x00":
        raise ValueError("Invalid SPC version-1 or version-2 header")
    body_size = int.from_bytes(wire[offset + 20 : offset + 24], "big")
    if not body_size or body_size % 16 or len(wire) != offset + 24 + body_size:
        raise ValueError("Invalid SPC encrypted-body extent")
    return SpcEnvelope(wire[8:24], wire[24:offset], wire[offset : offset + 20], wire[offset + 24 :], version)


def decrypt_spc(
    wire: bytes | bytearray | memoryview, key16: bytes | bytearray | memoryview
) -> bytes:
    """Decrypt the aligned body with an explicit transport key; retain padding.

    For SPC v3 the transport key is the master key and the payload key and IV derive from it. The integrity tag
    of a v3 container must match a CMAC over the wire bytes from the wrapped key to the end of the payload,
    reserved bytes included, or ``decrypt_spc`` refuses the container.
    """
    wire = _bytes(wire, "wire")
    envelope = parse_spc(wire)
    key = _sized(key16, 16, "key16")
    if envelope.version == 3:
        mac = CMAC.new(_v3_integrity_key(key), ciphermod=AES)
        mac.update(wire[24:-16])
        if not hmac.compare_digest(mac.digest(), envelope.integrity_tag):
            raise ValueError("Invalid SPC version-3 integrity tag")
        payload_key, payload_iv = _v3_payload_keys(key)
        return AES.new(payload_key, AES.MODE_CBC, iv=payload_iv).decrypt(envelope.encrypted_body)
    return AES.new(key, AES.MODE_CBC, iv=envelope.iv).decrypt(envelope.encrypted_body)
