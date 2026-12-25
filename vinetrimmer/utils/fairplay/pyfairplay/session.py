"""Python SPC/CKC sessions using closed arithmetic and standard cryptography.

No executable image, native library, emulator or captured-input selection is
used by this backend.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from importlib.resources import files
from threading import RLock
from typing import TypeAlias
import time
import uuid

from enum import IntEnum
from hashlib import sha1

from Crypto.Cipher import AES

from .errors import CanonicalError
from .models import CanonicalKey, CanonicalLicense
from ._state.random import (
    Entropy as CanonicalEntropy,
    MixContext,
    _uint,
    begin_random_material,
    finish_random_material,
    h2_runtime,
    initialize,
)
from ._state.history import (
    CanonicalManager,
    HistoryError,
    encode_token,
    payload_from_tick,
    payload_tick,
)
from ._protocol.envelope import decrypt_spc
from ._protocol.spc import SPCBuilder, _n, protocol_versions, return_list
from ._protocol.plans import append_plan, spc_form
from ._protocol.certificate import ApplicationCertificate
from ._protocol.request import RequestContext
from ._protocol.response import CKCDecoder, license_error
from ._data.parameters import ARENA
from ._protocol.records import KERNELS, parent67
from ._arithmetic.transport import TransportKeyDeriver
from ._protocol import ckc as ckc_crypto


class SessionPhase(IntEnum):
    NEW = 0
    REQUEST = 1
    LICENSE = 2
    CLAIMED = 3


_DEFAULT_LOCK = RLock()
_DEFAULT_MANAGER: CanonicalManager | None = None
BytesLike: TypeAlias = bytes | bytearray | memoryview


def _default_manager() -> CanonicalManager:
    global _DEFAULT_MANAGER
    with _DEFAULT_LOCK:
        if _DEFAULT_MANAGER is None or _DEFAULT_MANAGER.closed:
            _DEFAULT_MANAGER = CanonicalManager()
        return _DEFAULT_MANAGER


def _bytes(value: BytesLike, name: str) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError(name + " must be bytes-like")
    return bytes(value)


def recover_session_key(message44: bytes, body_key: bytes) -> bytes:
    """SK from the echoed M44 and the body key, the inverse of ckc.body_key."""
    digest = sha1(message44).digest()[:16]
    return AES.new(digest, AES.MODE_ECB).decrypt(body_key)


class CanonicalSession:
    """SPC generation and CKC acceptance in Python.

    A manager shares its continuous source of random bytes, clock, association
    registry and public handles across attached sessions.
    """

    def __init__(
        self,
        *,
        platform_version: Iterable[int] | None = None,
        certificate: ApplicationCertificate | BytesLike | None = None,
        revocation: BytesLike | None = None,
        manager: CanonicalManager | None = None,
    ) -> None:
        self._platform = None
        if platform_version is not None:
            platform = tuple(platform_version)
            if len(platform) != 3:
                raise ValueError("platform_version must contain three integers")
            self._platform = tuple(_uint(v, 32, "platform_version") for v in platform)
        bundle = files(__package__).joinpath("_assets")

        def asset(name):
            # Shipped with the Netflix service script instead of the repo.
            try:
                return (bundle / name).read_bytes()
            except OSError:
                from importlib import import_module
                try:
                    mod = import_module("vinetrimmer.services._netflix_fpassets")
                except ImportError:
                    raise FileNotFoundError(
                        f"FairPlay file {name} is missing. Update the Netflix service script "
                        "(Update tab > Service scripts) to get it."
                    ) from None
                return mod.get(name)

        self._certificate = (
            asset("appcert.der")
            if certificate is None
            else (
                certificate.der
                if isinstance(certificate, ApplicationCertificate)
                else _bytes(certificate, "certificate")
            )
        )
        self._revocation = (
            asset("lskd.rl")
            if revocation is None
            else _bytes(revocation, "revocation")
        )
        self.manager = _default_manager() if manager is None else manager
        if not isinstance(self.manager, CanonicalManager):
            raise TypeError("manager must be a CanonicalManager")
        self.manager.attach()
        self._lock = RLock()
        self._closed = False
        self._state = SessionPhase.NEW
        self._decoder = CKCDecoder()
        self._application_certificate: ApplicationCertificate | None = None
        self._parent_mode = 0
        self._initial_h1_token = 0
        self._h1_certificate: bytes | None = None
        self._request: RequestContext | None = None
        self._request_uri = b""
        self._public_handle = 0
        self.spc: bytes | None = None

    def _open(self) -> None:
        if self._closed:
            raise RuntimeError("Canonical session is closed")

    def get_spc(
        self,
        content_id: str | BytesLike,
        *,
        requested_versions: Iterable[int] = (1,),
        entropy: CanonicalEntropy | None = None,
        later_seconds: int | None = None,
        uuid37: BytesLike | None = None,
        profile: str = "macos",
        spc_version: int = 0,
        video_pair: tuple[bytes, bytes] | None = None,
    ) -> bytes:
        """Create a request and retain the state needed for its CKC response.

        Explicit entropy, clock and UUID make the complete request reproducible.
        ``profile`` is a profile of ``plans.FORMS``. ``spc_version`` 1, 2 or 3 sends that container and must
        agree with the certificate modulus; 0 sends the version of the modulus. A ``video_pair`` needs
        ``spc_version`` 3: it adds the two video session-key records that the version-3 container carries.
        ``plans.spc_form`` resolves these into the one form of the SPC. Without a ``platform_version``, the
        SPC claims the platform of its form. The ``asset-id`` record carries ``content_id`` (UTF-8 for a ``str``),
        which the SDK parser takes only at 2 to 200 bytes.
        """
        certificate = self._application_certificate
        cert_error = None
        if certificate is None:
            try:
                certificate = ApplicationCertificate(self._certificate)
                certificate.modulus
            except ValueError as exc:
                certificate, cert_error = None, exc
        form = spc_form(
            profile,
            None if certificate is None else certificate.modulus,
            spc_version,
            video_pair is not None,
        )
        uri = (
            content_id.encode("utf-8")
            if isinstance(content_id, str)
            else _bytes(content_id, "content_id")
        )
        if not 2 <= len(uri) <= 200:
            raise ValueError(f"SPC asset-id record length {len(uri)} is not 2 to 200 bytes")
        requested = tuple(
            _uint(v, 32, "requested_versions") for v in requested_versions
        )
        if not requested:
            raise ValueError("requested_versions must not be empty")
        entropy = CanonicalEntropy.fresh() if entropy is None else entropy
        if not isinstance(entropy, CanonicalEntropy):
            raise TypeError("entropy must be CanonicalEntropy")
        clock = _uint(
            time.time_ns() // 1_000_000_000 if later_seconds is None else later_seconds,
            64,
            "later_seconds",
        )
        origin = entropy.realtime_seconds
        identity = (
            str(uuid.uuid4()).upper().encode("ascii") + b"\0"
            if uuid37 is None
            else _bytes(uuid37, "uuid37")
        )
        if len(identity) != 37 or identity[-1:] != b"\0":
            raise ValueError("uuid37 must contain 36 string bytes followed by NUL")
        with self._lock, self.manager.lock:
            self._open()
            if not self._certificate or not self._revocation:
                raise CanonicalError("SPC generation", 0, 1)
            mix = MixContext(ARENA["fresh_mix_address"], (0, 0, 0))
            protocol_versions(requested, form.version)
            # Planning cannot consume the manager's first initialization.
            setup = self.manager.runtime
            planning = initialize(entropy, mix) if setup is None else setup
            return_list(
                form.plan,
                len(uri),
                planning.representation_words,
                _n(ARENA["main"]["main_body_address"]),
            )
            append_plan(planning.representation_words[13])
            setup = self.manager.ensure_runtime(entropy, mix)
            if not self.manager._history.initialized:
                self.manager.prepare_history(origin, origin)
            if certificate is None:
                raise CanonicalError("SPC generation", 4, 9) from cert_error
            if not self._initial_h1_token:
                self._h1_certificate = bytes(self._certificate)
                self._application_certificate = certificate
                self._initial_h1_token = setup.state.token_next()
            tick = self.manager.prepare_history(origin, clock)
            state = setup.state.clone()
            prefix = begin_random_material(state)
            try:
                issued = self.manager.issue_persistent(state, payload_from_tick(tick))
            except HistoryError as exc:
                raise CanonicalError("SPC generation", 4, 5) from exc
            suffix = finish_random_material(state, issued.token)
            self.manager.runtime = replace(setup, state=state.clone())
            try:
                key = TransportKeyDeriver().derive(suffix.transport_random.field479)
                request = RequestContext.prepare(
                    setup,
                    self._initial_h1_token,
                    prefix,
                    suffix,
                    key,
                    issued,
                )
                builder = SPCBuilder(
                    certificate,
                    self._revocation,
                    form.platform if self._platform is None else self._platform,
                    ARENA,
                    KERNELS,
                    form,
                )
                wire = builder.challenge(
                    request, uri, requested, clock, identity, video_pair
                )
            except (ValueError, TypeError) as exc:
                raise CanonicalError(
                    "SPC generation",
                    4,
                    6 if str(exc).startswith("Malformed revocation") else 7,
                ) from exc
            self.manager.runtime = replace(setup, state=h2_runtime(state))
            self._request = request
            self._request_uri = uri
            self._state = SessionPhase.REQUEST
            self._release_handle()
            self.spc = wire
            return wire

    def _claim_request(self) -> None:
        self._state = SessionPhase.CLAIMED

    def _update_parent_mode(self, mode: int) -> None:
        self._parent_mode = mode

    def _decode_ckc(self, wire: bytes, request: RequestContext) -> ckc_crypto.Ckc:
        return self._decoder.decode(
            wire,
            request.body_key,
            parent_mode=self._parent_mode,
            claim_request=self._claim_request,
            update_parent_mode=self._update_parent_mode,
        )

    _ckc_error = staticmethod(license_error)

    def session_key(self) -> bytes:
        """SK from the echoed M44 and the body key, the inverse of ckc.body_key."""
        request = self._request
        if request is None:
            raise AttributeError("'NoneType' object has no attribute 'message44'")
        return recover_session_key(request.message44, request.body_key)

    def parse_ckc(
        self,
        ckc: BytesLike,
        *,
        now_seconds: int | None = None,
    ) -> CanonicalKey | CanonicalLicense:
        """Accept a response, check its bindings and return the resulting licence.

        Once a material record claims the request, processing failures consume
        it too. Generate a new SPC before retrying such a response.
        """
        wire = _bytes(ckc, "ckc")
        now = _uint(
            time.time_ns() // 1_000_000_000 if now_seconds is None else now_seconds,
            64,
            "now_seconds",
        )
        with self._lock, self.manager.lock:
            self._open()
            request, spc = self._request, self.spc
            if self._state != SessionPhase.REQUEST or request is None or spc is None:
                raise CanonicalError("CKC processing", 0, 5)
            parsed = self._decode_ckc(wire, request)
            if not any(
                record.identifier in CKCDecoder.material_tags
                for record in parsed.records
            ):
                raise CanonicalError("CKC processing", 6, 14)
            try:
                fields = ckc_crypto.validate_binding(
                    parsed,
                    self._request_uri,
                    request.message44,
                    request.nonce,
                    parent_mode=self._parent_mode,
                )
                ckc_crypto.validate_returns(
                    parsed, decrypt_spc(spc, request.transport_key)
                )
            except ckc_crypto.CkcError as exc:
                raise self._ckc_error(exc) from exc
            if fields.key_type != 1 or fields.iv is None or fields.material is None:
                raise CanonicalError("CKC processing", 6, 24)
            if not fields.parent_mode and fields.key_identifier == ckc_crypto.KEY_SHA1:
                refusal = ckc_crypto.CkcError(
                    "key_unavailable",
                    "The CKC holds only a 657F extended key record, which pyfairplay cannot unwrap",
                )
                raise self._ckc_error(refusal) from refusal
            words = request.session_words
            request_tick = 0
            if fields.value:
                combined = words[52] | (words[53] << 32)
                try:
                    payload, _ = self.manager.consume(
                        encode_token(fields.value), combined
                    )
                except HistoryError as exc:
                    raise CanonicalError("CKC processing", 6, 19) from exc
                request_tick = payload_tick(payload, combined)
            timed = any(
                (a.identifier == ckc_crypto.CONTROL_5DD7 and a.word4 != 0)
                or (
                    a.identifier == ckc_crypto.CONTROL_47AC
                    and a.word8 in (0x1A4BDE7E, 0x3DFE45A0, 0x27B59BDE)
                )
                for a in fields.auxiliary
            )
            current_tick = self.manager.current_tick(now) if timed else 0
            try:
                ckc_crypto.validate_controls(fields, request_tick, current_tick)
            except ckc_crypto.CkcError as exc:
                raise self._ckc_error(exc) from exc
            if fields.parent_mode:
                result: CanonicalKey | CanonicalLicense = CanonicalLicense()
            else:
                from ._arithmetic.media import derive_content_key

                try:
                    parent = parent67(request)
                    key = derive_content_key(
                        fields.material, parent, words, ARENA["license"]["media"]
                    )
                except (ValueError, ckc_crypto.CkcError) as exc:
                    raise CanonicalError("CKC processing", 6, 6) from exc
                result = CanonicalKey(key, fields.iv)
            try:
                handle, _ = self.manager.allocate_handle()
            except HistoryError as exc:
                raise CanonicalError("CKC processing", 6, exc.status) from exc
            if not handle:
                raise CanonicalError("CKC processing", 6, 24)
            self._public_handle = handle
            self._state = SessionPhase.LICENSE
            return result

    def _release_handle(self) -> None:
        self.manager.release_handle(self._public_handle)
        self._public_handle = 0

    def close(self) -> None:
        """Release this session's public handle and manager attachment; repeated calls are safe."""
        with self._lock:
            if not self._closed:
                self._closed = True
                self._release_handle()
                self._request = None
                self._h1_certificate = None
                self._application_certificate = None
                self.manager.detach()

    def __enter__(self) -> CanonicalSession:
        self._open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
