"""VineTrimmer-native FairPlay CDM.

This wraps the vendored :mod:`pyfairplay` protocol implementation in an API that
mirrors the Widevine :class:`~vinetrimmer.utils.widevine.cdm.Cdm`, so the core
download loop can drive FairPlay the same way it drives Widevine/PlayReady:

    session_id = cdm.open(content_id)
    cdm.set_service_certificate(session_id, app_certificate)   # optional
    spc = cdm.get_license_challenge(session_id, spc_version=0)  # -> SPC bytes
    cdm.parse_license(session_id, ckc)                          # <- CKC bytes
    key = cdm.get_keys(session_id)[0]                           # -> FairPlayKey

Unlike Widevine, a FairPlay CKC does not carry a Key ID; it only yields the raw
content key and its IV. The caller (dl.py) maps that content key onto the
track's KID (taken from the manifest/tenc box). The resulting ``kid:key`` pair
feeds the existing CENC decrypter unchanged, exactly as the upstream unshackle
FairPlay plugin does (it declares ``media="cenc"`` and reuses the key-based
decryptor).
"""

from __future__ import annotations

import base64
from typing import Any, Optional, Union

from Cryptodome.Random import get_random_bytes

from vinetrimmer.utils.fairplay.pyfairplay import (
    Certificate,
    Error as FairPlayError,
    Session as FairPlaySession,
)
from vinetrimmer.utils.widevine.device import BaseDevice

BytesLike = Union[bytes, bytearray, memoryview]


def _raw(value: Any) -> Any:
    """A service answer as bytes: base64 text is decoded, everything else is returned as-is."""
    if isinstance(value, str):
        return base64.b64decode(value)
    return value


def _first_certificate(der: Any) -> Any:
    """The first RSA-2048 certificate of a bundle, else the first certificate of the blob.

    An Apple platform serves a 1024-bit certificate followed by its RSA-2048
    application certificate; the licence server issues the content key of a
    version-2 SPC against the RSA-2048 one. Ported from the upstream plugin.
    """
    if not isinstance(der, (bytes, bytearray)) or len(der) < 2 or der[0] != 0x30:
        return der
    elements = []
    der = bytes(der)
    while der and der[0] == 0x30:
        size, head = der[1], 2
        if size & 0x80:
            head += size & 0x7F
            size = int.from_bytes(der[2:head], "big")
        elements.append(bytes(der[: head + size]))
        der = der[head + size:]
    for element in elements:
        try:
            if len(Certificate(element).modulus) == 256:
                return element
        except ValueError:
            pass
    return elements[0] if elements else der


def parse_certificate(offered: Any) -> Optional[Certificate]:
    """The application certificate a service offers (DER bytes or base64 text), or None.

    ``None`` makes :class:`pyfairplay.Session` fall back to its bundled
    application certificate.
    """
    if offered is None:
        return None
    certificate = Certificate(_first_certificate(_raw(offered)))
    if not certificate.modulus:
        raise ValueError("no RSA modulus in the FairPlay application certificate")
    return certificate


class FairPlayDevice(BaseDevice):
    """A minimal device stand-in so the core loop can introspect the CDM uniformly.

    The core identifies a CDM by ``cdm.device.type`` and ``cdm.device.__class__``;
    FairPlay has no device file, so this object only carries the attributes the
    loop reads.
    """

    def __init__(self, security_level: int = 1):
        self.type = BaseDevice.Types.FAIRPLAY
        self.security_level = security_level
        self.system_id = None

    def get_name(self):
        return "FairPlay"

    # The abstract Widevine operations are not meaningful for FairPlay; the
    # FairPlayCdm below implements the session flow directly instead.
    def set_service_certificate(self, session, certificate):
        raise NotImplementedError("FairPlayCdm handles certificates directly")

    def get_license_challenge(self, session):
        raise NotImplementedError("FairPlayCdm handles the SPC directly")

    def parse_license(self, session, license_res):
        raise NotImplementedError("FairPlayCdm handles the CKC directly")


class FairPlayKey:
    """A resolved FairPlay content key. ``kid`` is always ``None`` (see module docstring)."""

    def __init__(self, key: bytes, iv: bytes):
        self.type = "CONTENT"
        self.kid = None
        self.key = key
        self.iv = iv

    def __repr__(self):
        return "FairPlayKey(kid=None, key=***, iv=***)"


class _FairPlaySessionState:
    def __init__(self, content_id: BytesLike):
        self.content_id = content_id
        self.certificate: Optional[Certificate] = None
        self.session: Optional[FairPlaySession] = None
        self.spc: Optional[bytes] = None
        self.keys: list[FairPlayKey] = []


class Cdm:
    """FairPlay Content Decryption Module, API-compatible with the Widevine CDM wrapper."""

    # Present for parity with the Widevine CDM; FairPlay's certificate is fetched
    # from the service rather than requested with a challenge, so this is unused.
    service_certificate_challenge = None
    common_privacy_cert = None

    def __init__(self, device: Optional[FairPlayDevice] = None):
        self.device = device or FairPlayDevice()
        self.sessions: dict[bytes, _FairPlaySessionState] = {}

    # -- session lifecycle ---------------------------------------------------

    def open(self, content_id: Union[str, BytesLike], raw: bool = False,
             offline: bool = False, service_name: Any = False) -> bytes:
        """Open a FairPlay session for the given content id (the SPC asset-id).

        ``content_id`` is the value an ``skd://`` / ``#EXT-X-KEY`` URI points at,
        or whatever asset identifier the service requires in the SPC. Extra
        parameters mirror the Widevine ``open`` signature and are ignored.
        """
        if content_id is None:
            raise ValueError("FairPlay requires a content id to open a session")
        session_id = get_random_bytes(16)
        self.sessions[session_id] = _FairPlaySessionState(content_id)
        return session_id

    def close(self, session_id: bytes) -> bool:
        state = self.sessions.pop(session_id, None)
        if state is None:
            return False
        if state.session is not None:
            try:
                state.session.close()
            except Exception:
                pass
        return True

    def is_session_open(self, session_id: bytes) -> bool:
        return session_id in self.sessions

    def _state(self, session_id: bytes) -> _FairPlaySessionState:
        if session_id not in self.sessions:
            raise ValueError(f"There's no session with the id [{session_id!r}]...")
        return self.sessions[session_id]

    # -- protocol ------------------------------------------------------------

    def set_service_certificate(self, session_id: bytes, certificate: Any) -> Optional[Certificate]:
        """Set the service's FairPlay application certificate (DER bytes or base64).

        Pass ``None`` to use pyfairplay's bundled application certificate.
        """
        state = self._state(session_id)
        state.certificate = parse_certificate(certificate)
        return state.certificate

    def get_license_challenge(self, session_id: bytes, service_name: Any = None,
                              spc_version: int = 0) -> bytes:
        """Build and return the SPC (Server Playback Context) for this session.

        ``spc_version`` 1/2/3 forces that container; 0 (default) uses the version
        implied by the certificate modulus. ``service_name`` exists only for
        signature parity with the Widevine CDM and is ignored.
        """
        state = self._state(session_id)
        if not isinstance(spc_version, int) or spc_version not in (0, 1, 2, 3):
            raise ValueError(f"spc_version must be 0, 1, 2 or 3, not {spc_version!r}")
        # A fresh pyfairplay session per SPC; it is retained to parse the matching CKC.
        state.session = FairPlaySession(certificate=state.certificate)
        state.spc = state.session.get_spc(state.content_id, spc_version=spc_version)
        return state.spc

    def parse_license(self, session_id: bytes, license_res: Any) -> None:
        """Parse a CKC (bytes or base64 text) and derive the content key + IV.

        A ``(key_bytes, iv_bytes)`` tuple is accepted as a pre-extracted key
        from a combined manifest+license flow that handled CKC parsing
        internally.
        """
        state = self._state(session_id)
        if state.keys:
            return
        if isinstance(license_res, tuple) and len(license_res) == 2:
            key, iv = license_res
            state.keys = [FairPlayKey(key, iv)]
            return
        if state.session is None or state.spc is None:
            raise ValueError("get_license_challenge() must be called before parse_license()")
        ckc = _raw(license_res)
        result = state.session.parse_ckc(ckc)
        if not result.key_available:
            raise FairPlayError("CKC processing", 6, 0)
        state.keys = [FairPlayKey(result.key, result.iv)]

    def get_keys(self, session_id: bytes, content_only: bool = False) -> list[FairPlayKey]:
        return list(self._state(session_id).keys)
