import copy
import time
from threading import RLock
import requests
import base64
import gzip
import json
import logging
import os
import random
import re
from datetime import datetime, timezone
from enum import Enum
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlsplit
from uuid import UUID
from Cryptodome.Cipher import AES, PKCS1_OAEP
from Cryptodome.Hash import HMAC, SHA256, SHA384
from Cryptodome.PublicKey import RSA
from Cryptodome.PublicKey.RSA import RsaKey
from Cryptodome.Random import get_random_bytes
from Cryptodome.Util.Padding import pad, unpad
from vinetrimmer.utils.widevine.cdm import Cdm as VinetrimmerCdm

class Scheme(Enum):
    def __str__(self) -> str:
        return str(self.value)


class EntityAuthenticationSchemes(Scheme):
    Unauthenticated = "NONE"
    Widevine = "WIDEVINE"
    ModelGroup = "MGK"
    PreShared = "PSK"


class UserAuthenticationSchemes(Scheme):
    EmailPassword = "EMAIL_PASSWORD"
    NetflixIDCookies = "NETFLIXID"
    UserIDToken = "USER_ID_TOKEN"


class KeyExchangeSchemes(Scheme):
    AsymmetricWrapped = "ASYMMETRIC_WRAPPED"
    Widevine = "WIDEVINE"
    AuthenticatedDH = "AUTHENTICATED_DH"


class EntityAuthentication:
    def __init__(self, scheme: EntityAuthenticationSchemes, authdata: Dict[str, Any]) -> None:
        self.scheme = str(scheme)
        self.authdata = authdata

    @classmethod
    def unauthenticated(cls, identity: str) -> "EntityAuthentication":
        return cls(
            EntityAuthenticationSchemes.Unauthenticated,
            {"identity": identity},
        )

    @classmethod
    def widevine(cls, devtype: str, keyrequest: str) -> "EntityAuthentication":
        return cls(
            EntityAuthenticationSchemes.Widevine,
            {
                "devtype": devtype,
                "keyrequest": keyrequest,
            },
        )

    @classmethod
    def model_group(cls, identity: str) -> "EntityAuthentication":
        return cls(
            EntityAuthenticationSchemes.ModelGroup,
            {"identity": identity},
        )

    @classmethod
    def pre_shared(cls, identity: str) -> "EntityAuthentication":
        return cls(EntityAuthenticationSchemes.PreShared, {"identity": identity})

    Unauthenticated = unauthenticated
    Widevine = widevine
    ModelGroup = model_group
    PreShared = pre_shared


class KeyExchangeRequest:
    def __init__(self, scheme: KeyExchangeSchemes, keydata: Dict[str, Any]) -> None:
        self.scheme = str(scheme)
        self.keydata = keydata

    @classmethod
    def asymmetric_wrapped(
        cls,
        keypairid: str,
        mechanism: str,
        publickey: bytes,
    ) -> "KeyExchangeRequest":
        return cls(
            KeyExchangeSchemes.AsymmetricWrapped,
            {
                "keypairid": keypairid,
                "mechanism": mechanism,
                "publickey": base64.b64encode(publickey).decode("utf-8"),
            },
        )

    @classmethod
    def widevine(cls, keyrequest: Union[str, bytes]) -> "KeyExchangeRequest":
        if not isinstance(keyrequest, str):
            keyrequest = base64.b64encode(keyrequest).decode("utf-8")
        return cls(
            KeyExchangeSchemes.Widevine,
            {"keyrequest": keyrequest},
        )

    AsymmetricWrapped = asymmetric_wrapped
    Widevine = widevine


class UserAuthentication:
    def __init__(self, scheme: UserAuthenticationSchemes, authdata: Dict[str, Any]) -> None:
        self.scheme = str(scheme)
        self.authdata = authdata

    @classmethod
    def email_password(cls, email: str, password: str) -> "UserAuthentication":
        return cls(
            UserAuthenticationSchemes.EmailPassword,
            {
                "email": email,
                "password": password,
            },
        )

    @classmethod
    def user_id_token(
        cls,
        token_data: str,
        signature: str,
        master_token: dict,
    ) -> "UserAuthentication":
        return cls(
            UserAuthenticationSchemes.UserIDToken,
            {
                "useridtoken": {
                    "tokendata": token_data,
                    "signature": signature,
                },
                "mastertoken": master_token,
            },
        )

    @classmethod
    def netflix_id_cookies(
        cls,
        netflixid: Optional[str],
        securenetflixid: Optional[str],
    ) -> "UserAuthentication":
        return cls(
            UserAuthenticationSchemes.NetflixIDCookies,
            {
                "netflixid": netflixid,
                "securenetflixid": securenetflixid,
            },
        )

    EmailPassword = email_password
    UserIDToken = user_id_token
    NetflixIDCookies = netflix_id_cookies


class MSLKeys:
    def __init__(
        self,
        encryption: Optional[bytes] = None,
        sign: Optional[bytes] = None,
        rsa: Optional[RsaKey] = None,
        mastertoken: Optional[dict] = None,
        cdm_session: Any = None,
        wrapdata: Optional[bytes] = None,
        derivation_key: Optional[bytes] = None,
        cache_binding: Optional[str] = None,
    ) -> None:
        self.encryption = encryption
        self.sign = sign
        self.rsa = rsa
        self.mastertoken = mastertoken
        self.cdm_session = cdm_session
        self.wrapdata = wrapdata
        self.derivation_key = derivation_key
        self.cache_binding = cache_binding

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} session_keys_present={bool(self.encryption and self.sign)}>"


class MSLTransportError(RuntimeError):
    def __init__(self, status_code: int, endpoint: str, content_type: str = "") -> None:
        self.status_code = status_code
        url = urlsplit(endpoint)
        location = f"{url.hostname}{url.path}"
        media_type = content_type.split(";", 1)[0].lower()
        if media_type not in {"application/json", "text/html", "text/plain", "application/msl"}:
            media_type = "unknown"
        super().__init__(f"Key exchange failed: HTTP {status_code} (endpoint={location}, type={media_type})")

class MSLRenewalDeferred(RuntimeError):
    def __init__(self, header: dict, payloads: list) -> None:
        self.header = header
        self.payloads = payloads
        super().__init__("Server did not issue new session keys during renewal")

class MSLResponseError(RuntimeError):
    def __init__(self, data: Dict[str, Any]) -> None:
        self.data = data
        self.code = data.get("errorcode")
        self.message_id = data.get("messageid")
        super().__init__(f"MSL error {self.code} (internal code {data.get('internalcode', 'unknown')}) {json.dumps(data, ensure_ascii=False)}")

class MSL:
    MAX_MESSAGE_ID = (1 << 53) - 1
    SUPPORTED_COMPRESSION = ("GZIP", "LZW")
    MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
    MAX_MESSAGE_BYTES = 64 * 1024 * 1024
    log = logging.getLogger("NF")

    PSSH = b"\x0a\x7a\x00\x6c\x38\x2b"

    PROFILES: Dict[str, Dict[str, Any]] = {
        "browser": {
            "handshake_endpoint": None,
            "manifest_endpoint": None,
            "manifest_params": {},
        },
        "android": {
            "handshake_endpoint": "https://android.prod.ftl.netflix.com/nq/androidui/pbo_license/~1.0.0/router",
            "manifest_endpoint": "https://android.prod.ftl.netflix.com/msl/playapi/android/manifest",
            "manifest_params": {
                "ab_ui_ver": "android",
                "nrdapp_version": "18.26.0",
            },
            "user_agent": (
                "com.netflix.mediaclient/63988 (Linux; U; Android 15; en_US; SM-F711N; "
                "Build/AP3A.240905.015.A2; Cronet/143.0.7445.0)"
            ),
            "request_context": '{"appState":"foreground","appView":"unknown"}',
            "nrdjs_version": "v3.12.55",
            "netjs_version": "3.0.5",
            "pbo_version": 2,
            "pbo_common": {
                "sdk": "18.26.0",
                "platform": "18.26.0",
                "application": "Netflix Android 18.26.0",
                "uiversion": "18.26.0",
                "uiPlatform": "android",
                "clientVersion": "18.26.0",
                "apkVersion": "18.26.0",
            },
            "pbo_languages": ["en-US", "en"],
            "device_model": "SM-F711N",
        },
        "android_tv": {
            "handshake_endpoint": "https://nrdp25.prod.ftl.netflix.com/nq/nrdjs/pbo_tokens/%5E1.0.0/router",
            "manifest_endpoint": "https://api-global.netflix.com/playapi/nrdjs/manifest/1",
            "manifest_params": {
                "ab_ui_ver": "darwin",
                "nrdapp_version": "2025.2.3.0",
            },
            "user_agent": (
                "Netflix/2025.2.3.0 "
                "(DEVTYPE=NFANDROID2-PRV-NVIDIASHIELDANDROIDTV2019; "
                "Milo=1.0.6315; build_number=6315; build_sha=a1b915de)"
            ),
            "request_context": '{"appstate":"foreground","reason":"unknown"}',
            "nrdjs_version": "v3.12.55",
            "netjs_version": "3.0.5",
            "pbo_version": 2,
            "pbo_common": {
                "sdk": "2025.2.3.0",
                "platform": "2025.2.3.0",
                "application": (
                    "12.1.9-23083 R 2025.2 android-30-JPLAYER2 "
                    "ninja_6==NVIDIA/mdarcy/mdarcy:11/RQ1A.210105.003/7825230_4040.2147:user/release-keys"
                ),
                "uiversion": ("UI-release-20260407_44745-gibbon-r100-darwinql-69067=5,80198=2,80211=3"),
                "uiPlatform": "tv_ui",
                "clientVersion": "v3.12.55",
                "apkVersion": "12.1.9",
            },
            "pbo_languages": ["en-US", "en-PH", "en"],
            "device_model": "NVIDIA_SHIELD%20Android%20TV",
        },
        "playready_tv": {
            "handshake_endpoint": "https://nrdp25.prod.ftl.netflix.com/nq/nrdjs/pbo_tokens/%5E1.0.0/router",
            "manifest_endpoint": "https://api-global.netflix.com/playapi/nrdjs/manifest/1",
            "manifest_params": {
                "ab_ui_ver": "darwin",
                "nrdapp_version": "2025.2.2.0",
            },
            "user_agent": (
                "Netflix/2025.2.2.0 "
                "(DEVTYPE=NFANDROID2-PRV-NVIDIASHIELDANDROIDTV2019; "
                "Milo=1.0.6315; build_number=6315; build_sha=a1b915de)"
            ),
            "request_context": '{"appstate":"foreground","reason":"unknown"}',
            "nrdjs_version": "v3.11.512",
            "netjs_version": "3.0.5",
            "pbo_common": {
                "sdk": "2025.2.2.0",
                "platform": "2025.2.2.0",
                "application": (
                    "12.1.6-23045 R 2025.2 android-30-JPLAYER2 "
                    "ninja_6==NVIDIA/mdarcy/mdarcy:11/RQ1A.210105.003/7825230_4040.2147:user/release-keys"
                ),
                "uiversion": ("UI-release-20260303_43809-gibbon-r100-darwinql-69067=5,78214=2,78929=8,80045=1,80048=2"),
                "uiPlatform": "tv_ui",
                "clientVersion": "v3.11.512",
                "apkVersion": "12.1.6",
            },
            "pbo_languages": ["en-CA", "en-US", "en"],
            "device_model": "NVIDIA_SHIELD%20Android%20TV",
        },
    }

    WRAP_SALT = bytes.fromhex("027617984f6227539a630b897c017d69")
    WRAP_INFO = bytes.fromhex("809f82a7addf548d3ea9dd067ff9bb91")
    DH_PRIME = bytes(
        [
            0x96,
            0x94,
            0xE9,
            0xD8,
            0xD9,
            0x3A,
            0x5A,
            0xC7,
            0x4C,
            0x50,
            0x9B,
            0x4B,
            0xBC,
            0xE8,
            0x5E,
            0x92,
            0x13,
            0x2C,
            0xD1,
            0x9C,
            0xCE,
            0x47,
            0x7D,
            0x1A,
            0x7E,
            0x47,
            0xD5,
            0x27,
            0xD9,
            0xEC,
            0x29,
            0x15,
            0x15,
            0xF0,
            0xB8,
            0xB3,
            0xE1,
            0xEA,
            0xED,
            0x50,
            0x06,
            0xE1,
            0xB1,
            0xB9,
            0x1E,
            0xA2,
            0x5B,
            0x91,
            0xA0,
            0x1B,
            0x10,
            0xE2,
            0xE8,
            0x34,
            0xB8,
            0xD6,
            0x60,
            0xB2,
            0xE3,
            0x21,
            0xAD,
            0x64,
            0x4C,
            0xE1,
            0xA8,
            0x3B,
            0x32,
            0x8D,
            0x90,
            0x14,
            0xEE,
            0x7E,
            0x16,
            0xF1,
            0xE4,
            0x4F,
            0xFE,
            0x89,
            0x57,
            0x9A,
            0xC3,
            0xEE,
            0x47,
            0xD6,
            0x68,
            0xB6,
            0xB7,
            0x66,
            0x87,
            0xC2,
            0xFE,
            0x90,
            0xA3,
            0x5B,
            0x5E,
            0x60,
            0x28,
            0xFD,
            0x04,
            0xEF,
            0xEA,
            0x88,
            0x23,
            0x73,
            0xEC,
            0xF6,
            0x0B,
            0xA2,
            0xF6,
            0x37,
            0xE4,
            0xCD,
            0xAA,
            0x1B,
            0x60,
            0x89,
            0xD6,
            0xC0,
            0xB5,
            0x61,
            0xA8,
            0xE5,
            0x20,
            0xE7,
            0x96,
            0xDE,
            0x27,
            0xDF,
        ]
    )
    DH_P = int.from_bytes(DH_PRIME, "big")
    DH_G = 5

    def __init__(
        self,
        session: requests.Session,
        keys: MSLKeys,
        message_id: int,
        sender: str,
        platform: str,
        drm: str,
        user_auth: Optional[dict] = None,
        cookies: Optional[Dict[str, str]] = None,
        handshake_options: Optional[Dict[str, Any]] = None,
        cache: Any = None,
    ) -> None:
        self.session = session
        self.keys = keys
        self.message_id = message_id
        self.sender = sender
        self.platform = platform.lower()
        self.drm = drm.lower()
        self.user_auth = user_auth
        self.cookies = cookies or {}
        self.handshake_options = dict(handshake_options or {})
        self.cache = cache
        self.lock = RLock()
        self.clock_offset = 0.0
        self.next_renewal_attempt = 0.0
        self.compression = "GZIP"
        self.user_id_token = None
        self.service_tokens = {}
        self.auth_fingerprint = None

    @staticmethod
    def auth_dict(auth):
        return auth.__dict__ if isinstance(auth, UserAuthentication) else auth

    def select_auth_context(self, auth) -> None:
        encoded = json.dumps(self.auth_dict(auth), sort_keys=True, separators=(",", ":"))
        fingerprint = SHA256.new(encoded.encode("utf-8")).digest()
        if fingerprint != self.auth_fingerprint:
            self.clear_user_tokens()
            self.auth_fingerprint = fingerprint

    def clear_user_tokens(self) -> None:
        self.user_id_token = None
        self.service_tokens = {
            key: token for key, token in self.service_tokens.items() if key[2] is None
        }

    @classmethod
    def opaque_token_data(cls, token: dict) -> dict:
        if not isinstance(token, dict) or not isinstance(token.get("signature"), str):
            raise ValueError("Invalid MSL token")
        base64.b64decode(token["signature"], validate=True)
        data = json.loads(base64.b64decode(token["tokendata"], validate=True))
        if not isinstance(data, dict):
            raise ValueError("Invalid MSL token data")
        return data

    @classmethod
    def user_token_data(cls, token: dict, master_serial: int) -> dict:
        data = cls.opaque_token_data(token)
        for field in ("renewalwindow", "expiration", "serialnumber", "mtserialnumber"):
            cls.validate_message_id(data.get(field))
        if data["expiration"] < data["renewalwindow"]:
            raise ValueError("User token expiration precedes renewal window")
        if data["mtserialnumber"] != master_serial:
            raise ValueError("User token is not bound to the session master token")
        if not base64.b64decode(data["userdata"], validate=True):
            raise ValueError("Missing user token data")
        return data

    def active_user_token(self):
        if self.user_id_token is None:
            return None
        serial = self.token_data(self.keys.mastertoken)["serialnumber"]
        data = self.user_token_data(self.user_id_token, serial)
        if data["expiration"] <= time.time() + self.clock_offset:
            self.clear_user_tokens()
            return None
        return self.user_id_token

    def response_tokens(self, header: dict):
        master_serial = self.token_data(self.keys.mastertoken)["serialnumber"]
        user_token = header.get("useridtoken", self.user_id_token)
        user_serial = None
        if user_token is not None:
            user_serial = self.user_token_data(user_token, master_serial)["serialnumber"]
        service_tokens = {key: token for key, token in self.service_tokens.items()
                          if key[2] is None or key[2] == user_serial}
        tokens = header.get("servicetokens", [])
        if not isinstance(tokens, list):
            raise ValueError("Invalid service token list")
        seen = set()
        for token in tokens:
            data = self.opaque_token_data(token)
            if not isinstance(data.get("name"), str) or type(data.get("encrypted")) is not bool:
                raise ValueError("Invalid service token metadata")
            mt, uit = data.get("mtserialnumber"), data.get("uitserialnumber")
            for field in ("mtserialnumber", "uitserialnumber"):
                if field in data:
                    self.validate_message_id(data[field])
            if mt is not None and mt != master_serial:
                raise ValueError("Service token master token binding mismatch")
            if uit is not None and (mt is None or uit != user_serial):
                raise ValueError("Service token user token binding mismatch")
            if "compressionalgo" in data and data["compressionalgo"] not in self.SUPPORTED_COMPRESSION:
                raise ValueError("Unsupported service token compression")
            content = base64.b64decode(data["servicedata"], validate=True)
            key = (data["name"], mt, uit)
            if key in seen:
                raise ValueError("Duplicate service token")
            seen.add(key)
            if content:
                service_tokens[key] = copy.deepcopy(token)
            else:
                service_tokens.pop(key, None)
        return copy.deepcopy(user_token), service_tokens

    @classmethod
    def handshake(
        cls,
        session: requests.Session,
        sender: str,
        *,
        platform: str = "android_tv",
        drm: str = "widevine",
        scheme: Optional[KeyExchangeSchemes] = None,
        cdm: Any = None,
        cdm_device: Any = None,
        new_msl: bool = False,
        cookies: Optional[Dict[str, str]] = None,
        msl_cache_data: Optional[str] = None,
        endpoint: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 30,
        kpekph_path: Optional[Union[str, Path]] = None,
        kpekph_string: Optional[str] = None,
        cache: Any = None,
        renewal_keys: Optional[MSLKeys] = None,
        proxy: Optional[Dict[str, str]] = None,
        request_message_id: Optional[int] = None,
        entity_auth_scheme: str = "MGK",
        wrap_enabled: bool = True,
    ) -> "MSL":
        platform = platform.lower()
        drm = drm.lower()
        if drm == "playready" and platform != "browser":
            platform = "playready_tv"

        if platform not in cls.PROFILES:
            raise ValueError(f"Unsupported MSL platform: {platform}")

        if cookies:
            session.cookies.update(cookies)

        if cache is not None and not msl_cache_data:
            msl_cache_data = getattr(cache, "data", None)

        entity_auth_scheme = str(entity_auth_scheme).upper()
        if platform == "playready_tv":
            if entity_auth_scheme not in {"MGK", "PSK"}:
                raise ValueError("AUTHENTICATED_DH entity authentication must be MGK or PSK")
            if scheme is not None and scheme != KeyExchangeSchemes.AuthenticatedDH:
                raise ValueError("Incompatible key exchange scheme for PlayReady TV")
            if not isinstance(wrap_enabled, bool):
                raise TypeError("wrap_enabled must be a bool")

        entity_keys = None
        cache_binding = None
        requested_exchange = None
        if platform == "browser":
            context = json.dumps([sender, platform, drm], separators=(",", ":")).encode("utf-8")
            cache_binding = SHA256.new(context).hexdigest()
        if platform in {"android", "android_tv"}:
            if drm != "widevine":
                raise ValueError(f"Unsupported DRM mode for {platform}: {drm}")
            if scheme not in (None, KeyExchangeSchemes.Widevine, KeyExchangeSchemes.AsymmetricWrapped):
                raise ValueError(f"Unsupported MSL key exchange scheme for {platform}: {scheme}")
            if scheme == KeyExchangeSchemes.AsymmetricWrapped:
                if platform != "android_tv" or cdm is not None:
                    raise ValueError("Explicit ASYMMETRIC_WRAPPED is supported only for Android TV without a CDM")
                requested_exchange = "ASYMMETRIC_WRAPPED"
            else:
                if cdm is None:
                    raise ValueError("Widevine CDM is required, specify ASYMMETRIC_WRAPPED explicitly for the Android TV RSA exchange")
                requested_exchange = "WIDEVINE"
            cache_binding = cls.widevine_cache_binding(
                sender, platform, drm, requested_exchange, cdm=cdm, cdm_device=cdm_device
            )
        if platform == "playready_tv":
            if not sender:
                raise ValueError("Missing ESN for AUTHENTICATED_DH")
            if kpekph_string is not None:
                values = re.sub(r"\s*,\s*", ",", kpekph_string.strip()).split(",")
                if len(values) != 2:
                    raise ValueError("KpeKph must contain exactly two base64 values")
                enc_key, mac_key = (cls.b64_decode_strict(v) for v in values)
                if len(enc_key) != 16 or len(mac_key) != 32:
                    raise ValueError("Kpe and Kph must decode to 16 and 32 bytes")
                entity_keys = (enc_key, mac_key, cls.derive_wrapping_key(enc_key, mac_key))
            else:
                path = Path(kpekph_path) if kpekph_path else cls.find_sidecar_file("KpeKph", "MSL_KPEKPH_PATH")
                if path is None:
                    raise RuntimeError("KpeKph not found, provide kpekph_path or kpekph_string")
                entity_keys = cls.load_kpe_kph_file(path)
            cache_binding = cls.authenticated_dh_cache_binding(
                sender, platform, drm, entity_auth_scheme, entity_keys[0], entity_keys[1]
            )

        message_id = random.randint(0, cls.MAX_MESSAGE_ID) if request_message_id is None else request_message_id
        cls.validate_message_id(message_id)
        handshake_options = dict(
            scheme=scheme, cdm=cdm, cdm_device=cdm_device, endpoint=endpoint,
            headers=dict(headers) if headers else None, timeout=timeout,
            kpekph_path=kpekph_path, kpekph_string=kpekph_string,
            entity_auth_scheme=entity_auth_scheme, wrap_enabled=wrap_enabled,
        )
        cached_keys = None if new_msl else cls.load_cache_data(
            msl_cache_data, platform=platform, cache_binding=cache_binding
        )
        if renewal_keys is not None and cache_binding is not None:
            if getattr(renewal_keys, "cache_binding", None) != cache_binding:
                raise ValueError("MSL renewal keys do not match the device/authentication context")

        if cached_keys is not None and renewal_keys is None:
            return cls(
                session=session,
                keys=cached_keys,
                message_id=message_id,
                sender=sender,
                platform=platform,
                drm=drm,
                cookies=cookies,
                handshake_options=handshake_options,
                cache=cache,
            )

        cached_keys = renewal_keys
        if renewal_keys is not None:
            platform_name = {"android": "Android Phone", "android_tv": "Android TV", "browser": "Browser", "playready_tv": "PlayReady TV"}.get(platform, platform)
            cls.log.info(" + MSL: Renewing master token for %s", platform_name)
        if platform == "browser":
            if scheme is None:
                scheme = KeyExchangeSchemes.AsymmetricWrapped

            if scheme != KeyExchangeSchemes.AsymmetricWrapped:
                raise ValueError(f"Unsupported Browser key exchange scheme: {scheme}")

            if not endpoint:
                raise ValueError("Browser MSL handshake requires an endpoint")

            if not msl_cache_data and renewal_keys is None:
                cls.log.info(" + MSL: Getting a new MSL for Browser")

            msl_keys = MSLKeys()
            msl_keys.rsa = RSA.generate(2048)

            keyrequestdata = KeyExchangeRequest.asymmetric_wrapped(
                keypairid="superKeyPair",
                mechanism="JWK_RSA",
                publickey=msl_keys.rsa.publickey().export_key(format="DER"),
            )

            request_body = cls.handshake_request(
                message_id, sender, platform, keyrequestdata,
                EntityAuthentication.unauthenticated(sender).__dict__, renewal_keys,
            )
            response = cls.post_handshake(session, endpoint, request_body, headers, timeout, proxy)
            parsed_response, header_json = cls.read_handshake_header(response, message_id, renewal_keys)
            key_response_data = header_json["keyresponsedata"]

            if key_response_data["scheme"] != str(scheme):
                raise RuntimeError("Key exchange scheme mismatch occurred")

            key_data = key_response_data["keydata"]
            if key_data.get("keypairid") != keyrequestdata.keydata["keypairid"]:
                raise ValueError("Key exchange keypair ID mismatch")
            cipher_rsa = PKCS1_OAEP.new(msl_keys.rsa)

            msl_keys.encryption = cls.base64key_decode(
                json.loads(cipher_rsa.decrypt(base64.b64decode(key_data["encryptionkey"])).decode("utf-8"))["k"]
            )
            msl_keys.sign = cls.base64key_decode(
                json.loads(cipher_rsa.decrypt(base64.b64decode(key_data["hmackey"])).decode("utf-8"))["k"]
            )
            msl_keys.mastertoken = key_response_data["mastertoken"]

        elif platform == "playready_tv" or drm == "playready":
            platform = "playready_tv"
            config = cls.PROFILES[platform]
            msl_keys = MSLKeys()

            if not sender:
                raise RuntimeError("Missing sender or ESN for AUTHENTICATED_DH")

            if not msl_cache_data and renewal_keys is None:
                cls.log.info(" + MSL: Getting a new MSL for PlayReady TV")

            entity_encryption_key, entity_hmac_key, entity_wrapping_key = entity_keys
            cached_wrapdata, cached_derivation_key = cls.wrapping_pair(cached_keys) if wrap_enabled else (None, None)
            mechanism = "WRAP" if cached_wrapdata is not None else entity_auth_scheme
            cls.log.info("   + AUTHENTICATED_DH using %s to %s", mechanism, "Renewal" if renewal_keys else "New Session")
            derivation_key = cached_derivation_key if mechanism == "WRAP" else entity_wrapping_key

            dh_private_key, dh_public_key_wire = cls.dh_generate_keypair()
            key_data: Dict[str, Any] = {
                "mechanism": mechanism,
                "publickey": cls.b64_encode_bytes(cls.correct_null_bytes(dh_public_key_wire)),
                "parametersid": "1",
            }

            if mechanism == "WRAP":
                key_data["wrapdata"] = cls.b64_encode_bytes(cached_wrapdata)

            key_request_data = {
                "scheme": "AUTHENTICATED_DH",
                "keydata": key_data,
            }
            entity_auth_data = (
                EntityAuthentication.model_group(sender).__dict__ if entity_auth_scheme == "MGK"
                else EntityAuthentication.pre_shared(sender).__dict__
            )

            request_body = cls.handshake_request(
                message_id, sender, platform, key_request_data, entity_auth_data,
                renewal_keys, entity_encryption_key, entity_hmac_key,
            )
            response = cls.post_handshake(
                session, endpoint or config["handshake_endpoint"], request_body,
                headers or cls.build_request_headers(request_name="mintCookies", platform=platform),
                timeout, proxy,
            )
            parsed_response, header_json = cls.read_handshake_header(
                response, message_id, renewal_keys, entity_encryption_key, entity_hmac_key,
            )
            key_response_data = header_json["keyresponsedata"]
            if key_response_data.get("scheme") != "AUTHENTICATED_DH":
                raise ValueError("Key exchange scheme mismatch")
            response_key_data = key_response_data["keydata"]
            if not isinstance(response_key_data, dict):
                raise ValueError("Invalid AUTHENTICATED_DH key response data")
            if response_key_data.get("parametersid") != key_data["parametersid"]:
                raise ValueError("AUTHENTICATED_DH response parametersid does not match request")
            response_wrapdata = response_key_data.get("wrapdata")
            if not isinstance(response_wrapdata, str) or not response_wrapdata:
                raise ValueError("AUTHENTICATED_DH response is missing wrapdata")
            new_wrapdata = base64.b64decode(response_wrapdata, validate=True)
            if not new_wrapdata:
                raise ValueError("AUTHENTICATED_DH response wrapdata is empty")
            public_key = response_key_data.get("publickey")
            if not isinstance(public_key, str) or not public_key:
                raise ValueError("AUTHENTICATED_DH response is missing publickey")
            server_public_key_wire = cls.correct_null_bytes(base64.b64decode(public_key, validate=True))
            if not server_public_key_wire:
                raise ValueError("AUTHENTICATED_DH response publickey is empty")

            shared_secret = cls.dh_compute_shared_secret_bytes(
                dh_private_key,
                server_public_key_wire,
            )
            encryption_key, sign_key, next_derivation_key = cls.kdf_authenticated_dh(
                derivation_key,
                shared_secret,
            )

            msl_keys.encryption = encryption_key
            msl_keys.sign = sign_key
            msl_keys.derivation_key = next_derivation_key if wrap_enabled else None
            msl_keys.wrapdata = new_wrapdata if wrap_enabled else None
            msl_keys.mastertoken = key_response_data["mastertoken"]

        else:
            config = cls.PROFILES[platform]
            msl_keys = MSLKeys()

            if not msl_cache_data and renewal_keys is None:
                cls.log.info(
                    f" + MSL: Getting a new MSL for {'Android Phone' if platform == 'android' else 'Android TV'}"
                )

            cls.log.info("   + %s key exchange for %s", requested_exchange,
                         "Android Phone" if platform == "android" else "Android TV")

            try:
                if requested_exchange == "WIDEVINE":
                    if isinstance(cdm, VinetrimmerCdm):
                        msl_keys.cdm_session = cdm.open(cls.PSSH, raw=True, offline=True)
                        challenge = cdm.get_license_challenge(msl_keys.cdm_session, "netflix")
                    else:
                        from pywidevine.pssh import PSSH
                        msl_keys.cdm_session = cdm.open()
                        challenge = cdm.get_license_challenge(msl_keys.cdm_session, PSSH(cls.PSSH))
                    wv_request = base64.b64encode(challenge).decode("utf-8")
                    keyrequestdata = {
                        "scheme": "WIDEVINE",
                        "keydata": {
                            "keyrequest": wv_request,
                        },
                    }
                else:
                    msl_keys.rsa = RSA.generate(2048)
                    keyrequestdata = {
                        "scheme": "ASYMMETRIC_WRAPPED",
                        "keydata": {
                            "keypairid": "rsaKeypairId",
                            "mechanism": "JWK_RSA",
                            "publickey": base64.b64encode(msl_keys.rsa.publickey().export_key(format="DER")).decode(
                                "utf-8"
                            ),
                        },
                    }

                request_body = cls.handshake_request(
                    message_id, sender, platform, keyrequestdata,
                    EntityAuthentication.unauthenticated(sender).__dict__, renewal_keys,
                )
                response = cls.post_handshake(
                    session, endpoint or config["handshake_endpoint"], request_body,
                    headers or cls.build_request_headers(request_name="mintCookies", esn=sender, platform=platform),
                    timeout, proxy,
                )
                parsed_response, header_json = cls.read_handshake_header(response, message_id, renewal_keys)
                key_response_data = header_json["keyresponsedata"]
                if key_response_data.get("scheme") != keyrequestdata["scheme"]:
                    raise ValueError("Key exchange scheme mismatch")
                key_data = key_response_data["keydata"]
                if requested_exchange == "ASYMMETRIC_WRAPPED" and key_data.get("keypairid") != keyrequestdata["keydata"]["keypairid"]:
                    raise ValueError("Key exchange keypair ID mismatch")

                if requested_exchange == "WIDEVINE":
                    cdm_response, enc_kid, mac_kid = cls.widevine_response_fields(key_data)
                    remote_device = getattr(cdm, "device", None)
                    if callable(getattr(remote_device, "exchange", None)) and hasattr(cdm, "sessions"):
                        enc_key, sign_key = remote_device.exchange(
                            cdm.sessions[msl_keys.cdm_session],
                            license_res=cdm_response,
                            enc_key_id=enc_kid,
                            hmac_key_id=mac_kid,
                        )
                        msl_keys.encryption = base64.b64decode(enc_key, validate=True) if isinstance(enc_key, str) else enc_key
                        msl_keys.sign = base64.b64decode(sign_key, validate=True) if isinstance(sign_key, str) else sign_key
                        if (not isinstance(msl_keys.encryption, bytes) or len(msl_keys.encryption) != 16
                                or not isinstance(msl_keys.sign, bytes) or len(msl_keys.sign) != 32):
                            raise ValueError("Remote CDM returned invalid MSL operator session keys")
                    else:
                        cdm.parse_license(msl_keys.cdm_session, cdm_response)
                        keys = list(cdm.get_keys(msl_keys.cdm_session))

                        msl_keys.encryption = cls.get_widevine_key(
                            enc_kid,
                            keys, ["allow_encrypt", "allow_decrypt"],
                        )
                        msl_keys.sign = cls.get_widevine_key(
                            mac_kid,
                            keys, ["allow_sign", "allow_signature_verify"],
                        )
                        if len(msl_keys.encryption) != 16 or len(msl_keys.sign) != 32:
                            raise ValueError("CDM returned invalid MSL encryption/HMAC key lengths")
                else:
                    if not msl_keys.rsa:
                        raise RuntimeError("RSA keypair was not initialized")

                    cipher_rsa = PKCS1_OAEP.new(msl_keys.rsa)
                    msl_keys.encryption = cls.base64key_decode(
                        json.loads(
                            cipher_rsa.decrypt(base64.standard_b64decode(key_data["encryptionkey"])).decode("utf-8")
                        )["k"]
                    )
                    msl_keys.sign = cls.base64key_decode(
                        json.loads(cipher_rsa.decrypt(base64.standard_b64decode(key_data["hmackey"])).decode("utf-8"))["k"]
                    )

                msl_keys.mastertoken = key_response_data["mastertoken"]

            finally:
                if requested_exchange == "WIDEVINE" and msl_keys.cdm_session is not None:
                    try:
                        cdm.close(msl_keys.cdm_session)
                    finally:
                        msl_keys.cdm_session = None

        if cache_binding is not None:
            msl_keys.cache_binding = cache_binding

        result = cls(
            session=session,
            keys=msl_keys,
            message_id=message_id,
            sender=sender,
            platform=platform,
            drm=drm,
            cookies=cookies,
            handshake_options=handshake_options,
            cache=cache,
        )
        result.token_data(msl_keys.mastertoken)
        if not isinstance(msl_keys.encryption, bytes) or len(msl_keys.encryption) != 16:
            raise ValueError("MSL encryption key must be 16 bytes")
        if not isinstance(msl_keys.sign, bytes) or len(msl_keys.sign) != 32:
            raise ValueError("MSL HMAC key must be 32 bytes")
        if parsed_response[1:]:
            result.decrypt_payload_chunks(parsed_response[1:], expected_message_id=header_json["messageid"])
        result.update_remote_state(header_json)
        if result.token_expired():
            raise ValueError("Key exchange returned an expired master token")
        result.next_renewal_attempt = time.monotonic() + 60
        cls.log.info("   + Handshake Successful")

        if cache is not None:
            cls.cache_keys(msl_keys, cache)

        return result

    @classmethod
    def validate_message_id(cls, value: int) -> None:
        if type(value) is not int or not 0 <= value <= cls.MAX_MESSAGE_ID:
            raise ValueError("Invalid MSL message ID")

    @classmethod
    def increment_message_id(cls, value: int) -> int:
        cls.validate_message_id(value)
        return 0 if value == cls.MAX_MESSAGE_ID else value + 1

    @classmethod
    def token_data(cls, token: dict) -> dict:
        if not isinstance(token, dict) or not isinstance(token.get("signature"), str):
            raise ValueError("Invalid master token")
        data = json.loads(base64.b64decode(token["tokendata"], validate=True))
        for field in ("renewalwindow", "expiration", "serialnumber", "sequencenumber"):
            cls.validate_message_id(data[field])
        if data["expiration"] < data["renewalwindow"]:
            raise ValueError("Master token expiration precedes renewal window")
        return data

    def token_expired(self) -> bool:
        return self.token_data(self.keys.mastertoken)["expiration"] <= time.time() + self.clock_offset

    def token_renewable(self) -> bool:
        return self.token_data(self.keys.mastertoken)["renewalwindow"] <= time.time() + self.clock_offset

    def update_remote_state(self, header: dict) -> None:
        timestamp = header.get("timestamp")
        if type(timestamp) is int and timestamp >= 0:
            self.clock_offset = timestamp - time.time()
        capabilities = header.get("capabilities")
        algorithms = capabilities.get("compressionalgos", []) if isinstance(capabilities, dict) else []
        self.compression = next((algo for algo in self.SUPPORTED_COMPRESSION if algo in algorithms), None)

    @classmethod
    def check_response_id(cls, header: dict, request_id: int, error: bool = False) -> None:
        if error and header.get("errorcode") in (1, 2, 3, 6):
            return
        cls.validate_message_id(header.get("messageid"))
        if header["messageid"] != cls.increment_message_id(request_id):
            raise ValueError("MSL response message ID does not match request")

    @classmethod
    def decode_header(cls, outer: dict, keys: Optional[MSLKeys] = None,
                       entity_encryption: Optional[bytes] = None,
                       entity_sign: Optional[bytes] = None, *,
                       handshake_https: bool = False) -> dict:
        if "errordata" in outer:
            scheme = outer.get("entityauthdata", {}).get("scheme")
            raw = base64.b64decode(outer["errordata"], validate=True)
            if scheme in {"MGK", "PSK"} and entity_encryption and entity_sign:
                cls.msl_verify_sig(entity_sign, raw, outer["signature"])
                raw = cls.msl_decrypt_v1(entity_encryption, raw)
            elif scheme in {"RSA", "ECC"} and handshake_https:
                cls.validate_signed_entity_envelope(outer)
            elif scheme != "NONE" or outer.get("signature") != "":
                raise ValueError("Unsupported MSL error authentication scheme")
            data = json.loads(raw)
            if not isinstance(data, dict) or type(data.get("errorcode")) is not int or data["errorcode"] < 0:
                raise ValueError("Invalid MSL error header")
            cls.validate_message_id(data.get("messageid"))
            raise MSLResponseError(data)

        raw = base64.b64decode(outer["headerdata"], validate=True)
        if "mastertoken" in outer:
            if keys is None or not keys.encryption or not keys.sign:
                raise ValueError("No crypto context for response master token")
            if outer["mastertoken"] != keys.mastertoken:
                raise ValueError("Response master token does not match session")
            cls.msl_verify_sig(keys.sign, raw, outer["signature"])
            raw = cls.msl_decrypt_v1(keys.encryption, raw)
        else:
            scheme = outer.get("entityauthdata", {}).get("scheme")
            if scheme in {"MGK", "PSK"} and entity_encryption and entity_sign:
                cls.msl_verify_sig(entity_sign, raw, outer["signature"])
                raw = cls.msl_decrypt_v1(entity_encryption, raw)
            elif scheme in {"RSA", "ECC"} and handshake_https:
                cls.validate_signed_entity_envelope(outer)
            elif (keys is not None and not handshake_https) or scheme != "NONE" or outer.get("signature") != "":
                scheme_label = scheme if scheme in {"NONE", "MGK", "PSK", "RSA", "ECC"} else "unknown"
                raise ValueError(
                    "Unsupported or unauthenticated response header "
                    f"(scheme={scheme_label}, session_context={keys is not None}, "
                    f"verified_handshake_https={handshake_https})"
                )
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("Invalid MSL message header")
        cls.validate_message_id(result.get("messageid"))
        if type(result.get("renewable")) is not bool:
            raise ValueError("Invalid MSL renewable flag")
        if "handshake" in result and type(result["handshake"]) is not bool:
            raise ValueError("Invalid MSL handshake flag")
        if "nonreplayableid" in result:
            cls.validate_message_id(result["nonreplayableid"])
        if "timestamp" in result and type(result["timestamp"]) is not int:
            raise ValueError("Invalid MSL timestamp")
        if "capabilities" in result:
            capabilities = result["capabilities"]
            if not isinstance(capabilities, dict):
                raise ValueError("Invalid MSL capabilities")
            for field in ("compressionalgos", "languages", "encoderformats"):
                values = capabilities.get(field, [])
                if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
                    raise ValueError("Invalid MSL capability values")
        return result

    @staticmethod
    def validate_signed_entity_envelope(outer: dict) -> None:
        authdata = outer.get("entityauthdata", {}).get("authdata")
        if not isinstance(authdata, dict) or not all(
            isinstance(authdata.get(field), str) and authdata[field]
            for field in ("identity", "pubkeyid")
        ):
            raise ValueError("Invalid RSA/ECC entity authentication data")
        signature = base64.b64decode(outer.get("signature", ""), validate=True)
        if not signature:
            raise ValueError("Missing RSA/ECC entity signature")


    @classmethod
    def handshake_request(cls, message_id, sender, platform, keyrequestdata,
                           entityauthdata, renewal_keys=None,
                           entity_encryption=None, entity_sign=None) -> str:
        header = cls.generate_msg_header(
            message_id, sender, True, keyrequestdata=keyrequestdata, platform=platform,
            compression_algorithms=cls.SUPPORTED_COMPRESSION,
        ).encode("utf-8")
        if renewal_keys is not None:
            token = cls.token_data(renewal_keys.mastertoken)
            encryption, sign = renewal_keys.encryption, renewal_keys.sign
            key_id = f"{sender}_{token['sequencenumber']}"
            outer = {"mastertoken": renewal_keys.mastertoken}
        else:
            encryption, sign, key_id = entity_encryption, entity_sign, sender
            outer = {"entityauthdata": entityauthdata}
        if encryption is not None:
            header = cls.msl_encrypt_v1(key_id, encryption, header)
        if sign:
            signer = HMAC.new(sign, digestmod=SHA256)
            signer.update(header)
            signature = base64.b64encode(signer.digest()).decode("ascii")
        else:
            signature = ""
        outer.update(headerdata=cls.b64_encode_bytes(header), signature=signature)
        return json.dumps(outer, separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def post_handshake(session, endpoint, body, headers, timeout, proxy):
        verification = getattr(session, "verify", True) or True
        request_headers = requests.structures.CaseInsensitiveDict(headers or {})
        request_headers["Host"] = urlsplit(endpoint).netloc
        kwargs = dict(url=endpoint, data=body, headers=request_headers, timeout=timeout, verify=verification)
        if proxy:
            kwargs["proxies"] = proxy
        response = session.post(**kwargs)
        verified_tls = verification not in (False, None, "")
        if verified_tls:
            expected = urlsplit(endpoint)
            verified_tls = (
                expected.scheme == "https"
                and bool(expected.hostname)
                and isinstance(response, requests.Response)
            )
        if verified_tls:
            for hop in [*response.history, response]:
                actual = urlsplit(hop.url or "")
                if (
                    actual.scheme != "https"
                    or actual.hostname != expected.hostname
                    or (actual.port or 443) != (expected.port or 443)
                ):
                    verified_tls = False
                    break
        response.msl_handshake_https = verified_tls
        if response.status_code != 200:
            try:
                objects = MSL.parse_concatenated_json(response.text)
            except (ValueError, TypeError, AttributeError):
                objects = []
            if len(objects) != 1 or "errordata" not in objects[0]:
                raise MSLTransportError(
                    response.status_code, endpoint,
                    (getattr(response, "headers", None) or {}).get("Content-Type", ""),
                )
        return response

    @classmethod
    def read_handshake_header(cls, response, message_id, renewal_keys=None,
                               entity_encryption=None, entity_sign=None):
        objects = cls.parse_concatenated_json(response.text)
        if not objects:
            raise ValueError("Empty MSL handshake response")
        try:
            header = cls.decode_header(
                objects[0], renewal_keys, entity_encryption, entity_sign,
                handshake_https=getattr(response, "msl_handshake_https", False) is True,
            )
        except MSLResponseError as error:
            if len(objects) != 1:
                raise ValueError("MSL error messages cannot contain payload chunks") from error
            cls.check_response_id(error.data, message_id, error=True)
            raise
        cls.check_response_id(header, message_id)
        if "keyresponsedata" not in header:
            if renewal_keys is not None and objects[0].get("mastertoken") == renewal_keys.mastertoken:
                raise MSLRenewalDeferred(header, objects[1:])
            raise ValueError("Handshake response is missing key response data")
        if not isinstance(header["keyresponsedata"], dict):
            raise ValueError("Invalid handshake key response data")
        return objects, header

    def renew_session(self, *, fresh=False, proxy=None, timeout=30) -> None:
        options = dict(self.handshake_options)
        if self.platform == "browser" and not options.get("endpoint"):
            raise RuntimeError("Browser renewal requires the original handshake endpoint")
        options.update(
            session=self.session, sender=self.sender, platform=self.platform,
            drm=self.drm, new_msl=True, renewal_keys=None if fresh else self.keys,
            cookies=self.cookies, cache=None, proxy=proxy, timeout=timeout,
            request_message_id=self.increment_message_id(self.message_id),
        )
        try:
            renewed = type(self).handshake(**options)
        except MSLRenewalDeferred as deferred:
            if fresh:
                raise
            header = deferred.header
            if not deferred.payloads and not header.get("handshake", False):
                self.log.warning(" + MSL: Deferred renewal response incomplete (platform=%s, token_expired=%s)",
                                 self.platform, self.token_expired())
                raise ValueError("Renewal response has no end-of-message payload") from deferred
            if deferred.payloads:
                payload = self.decrypt_payload_chunks(
                    deferred.payloads, expected_message_id=header["messageid"], decode_application=False,
                )
                if payload != "":
                    raise ValueError("Unexpected application data in deferred renewal response") from deferred
            timestamp = header.get("timestamp")
            remote_now = timestamp if type(timestamp) is int and timestamp >= 0 else time.time() + self.clock_offset
            if self.token_data(self.keys.mastertoken)["expiration"] <= remote_now:
                raise ValueError("Renewal returned no new keys and the current master token is expired") from deferred
            user_token, service_tokens = self.response_tokens(header)
            self.update_remote_state(header)
            self.user_id_token, self.service_tokens = user_token, service_tokens
            self.message_id = header["messageid"]
            self.next_renewal_attempt = time.monotonic() + 60
            self.log.info("   + Renewal deferred, retaining the current valid MSL session")
            return
        old_serial = self.token_data(self.keys.mastertoken)["serialnumber"]
        new_serial = self.token_data(renewed.keys.mastertoken)["serialnumber"]
        if fresh or new_serial != old_serial:
            self.clear_user_tokens()
            self.service_tokens = {key: token for key, token in self.service_tokens.items() if key[1] is None}
        self.keys = renewed.keys
        self.message_id = self.increment_message_id(renewed.message_id)
        self.clock_offset = renewed.clock_offset
        self.compression = renewed.compression
        self.next_renewal_attempt = time.monotonic() + 60
        if self.cache is not None:
            self.cache_keys(self.keys, self.cache)


    @staticmethod
    def build_request_headers(
        request_name: str,
        *,
        platform: str,
        user_agent: Optional[str] = None,
        referer: Optional[str] = None,
        viewable_id: Optional[int] = None,
        profile_guid: Optional[str] = None,
        esn: Optional[str] = None,
        expiry_timeout: Optional[int] = 12750,
        extra_headers: Optional[Dict[str, str]] = None,
        host: Optional[str] = None,
        language: Optional[str] = None,
        device_model: Optional[str] = None,
    ) -> Dict[str, str]:
        platform = platform.lower()
        config = MSL.PROFILES[platform]

        if platform == "android":
            language = language or "en-US"
            host = host or "android15.prod.cloud.netflix.com"
            headers: Dict[str, str] = {
                "Host": host,
                "Accept": "*/*",
                "User-Agent": user_agent or config["user_agent"],
                "Accept-Language": language,
                "Accept-Encoding": "gzip, deflate, br",
                "Content-Type": "application/json",
                "Connection": "keep-alive",
                "Content-Encoding": "msl_v1",
                "X-DeviceModel": device_model or config["device_model"],
                "x-netflix.client.request.name": request_name,
                "x-netflix.request.attempt": "1",
                "x-netflix.request.id": "".join(random.choice("0123456789abcdef") for _ in range(32)),
                "x-netflix.request.client.context": config["request_context"],
                "x-netflix.request.client.languages": "en-US",
                "x-netflix.request.client.timezoneid": "America/New_York",
                "x-netflix.clienttype": "samurai",
                "x-netflix.deviceformfactor": "PHONE",
                "x-netflix.devicememorylevel": "HIGH",
                "x-netflix.androidapi": "35",
                "x-netflix.context.os-version": "35",
                "x-netflix.context.form-factor": "phone",
                "x-netflix.context.ui-flavor": "android",
                "x-netflix.appver": "9.60.0",
                "x-netflix.context.app-version": "9.60.0",
                "x-netflix.esnprefix": "NFANDROID1-PRV-P-",
                "x-netflix.zuul.brotli.allowed": "true",
                "x-netflix.request.client.supportskidstop10": "true",
                "x-netflix.request.client.supportsgames": "true",
                "x-netflix.request.routing": ('{"path":"\\/nq\\/android\\/playback\\/~1.0.0\\/router"}'),
                "x-netflix.context.locales": "en-US",
                "x-netflix.context.android.installer-source": "com.android.vending",
            }
        elif platform == "android_tv":
            language = language or "en-US,en-PH,en"
            host = host or "nrdp25.prod.ftl.netflix.com"
            headers = {
                "Host": host,
                "Language": language,
                "User-Agent": user_agent or config["user_agent"],
                "Accept": "*/*",
                "Connection": "Keep-Alive",
                "Accept-Encoding": "deflate,gzip",
                "Content-Type": "application/json",
                "Content-Encoding": "msl_v1",
                "X-Gibbon-Cache-Control": "no-cache",
                "X-AllowCompression": "true",
                "X-Client-Request-Id": str(random.randint(10**17, 10**18 - 1)),
                "X-DeviceModel": device_model or config["device_model"],
                "x-netflix.client.nrdjs.version": config["nrdjs_version"],
                "X-Netflix.Client.Request.Name": request_name,
                "X-Netflix.request.attempt": "1",
                "X-Netflix.Request.NonJson.Headers": "true",
                "X-Netflix.Request.Client.Context": config["request_context"],
                "x-netflix.client.netjs.version": config["netjs_version"],
                "x-netflix.client.last-interacted-days": "0",
            }
        else:
            headers = {
                "User-Agent": user_agent or config["user_agent"],
                "Accept": "*/*",
                "Content-Type": "application/json",
                "X-Netflix.Client.Request.Name": request_name,
                "X-Netflix.request.attempt": "1",
                "X-Netflix.Request.NonJson.Headers": "true",
                "X-Netflix.Request.Client.Context": config["request_context"],
                "x-netflix.client.nrdjs.version": config["nrdjs_version"],
                "x-netflix.client.netjs.version": config["netjs_version"],
                "x-netflix.client.last-interacted-days": "0",
            }

        if expiry_timeout is not None:
            headers["x-netflix.request.expiry.timeout"] = str(expiry_timeout)
        if referer:
            headers["Referer"] = referer
        if viewable_id is not None:
            headers["x-netflix.playback.main-content-viewable-id"] = str(viewable_id)
        if profile_guid:
            headers["x-netflix.client.current-profile-guid"] = profile_guid
        if esn:
            headers["x-netflix.client.ftl.esn"] = esn
            if platform == "android":
                headers["x-netflix.esn"] = esn
        if extra_headers:
            headers.update(extra_headers)

        return headers

    def manifest_request_defaults(self) -> Tuple[str, Dict[str, str]]:
        config = self.PROFILES[self.platform]
        return config["manifest_endpoint"], dict(config["manifest_params"])

    @staticmethod
    def generate_msg_header(
        message_id: int,
        sender: str,
        is_handshake: bool,
        userauthdata: Optional[dict] = None,
        keyrequestdata: Optional[dict] = None,
        compression: Optional[str] = "GZIP",
        platform: str = "android_tv",
        renewable: Optional[bool] = None,
        useridtoken: Optional[dict] = None,
        servicetokens: Optional[List[dict]] = None,
        compression_algorithms: Optional[Tuple[str, ...]] = None,
    ) -> str:
        MSL.validate_message_id(message_id)
        if is_handshake and (not keyrequestdata or renewable is False):
            raise ValueError("Handshake requires renewable=true and key request data")
        platform = platform.lower()
        languages = {
            "android": ["en-US", "en"],
            "android_tv": ["en-US", "en-PH", "en"],
            "playready_tv": ["en-US"],
            "browser": ["en-US"],
        }.get(platform, ["en-US", "en"])

        header_data: Dict[str, Any] = {
            "messageid": message_id,
            "renewable": is_handshake if renewable is None else renewable,
            "handshake": is_handshake,
            "capabilities": {
                "compressionalgos": list(compression_algorithms) if compression_algorithms is not None else ([compression] if compression else []),
                "languages": languages,
                "encoderformats": ["JSON"],
            },
            "timestamp": int(datetime.now(timezone.utc).timestamp()),
            "sender": sender,
            "nonreplayable": False,
            "recipient": "Netflix",
        }

        if userauthdata:
            header_data["userauthdata"] = MSL.auth_dict(userauthdata)
        if keyrequestdata:
            header_data["keyrequestdata"] = [keyrequestdata.__dict__ if isinstance(keyrequestdata, KeyExchangeRequest) else keyrequestdata]
        if useridtoken is not None:
            header_data["useridtoken"] = useridtoken
        if servicetokens:
            header_data["servicetokens"] = servicetokens

        return json.dumps(header_data, separators=(",", ":"), ensure_ascii=False)


    def ensure_session_ready(self, *, proxy=None, timeout=30) -> None:
        with self.lock:
            if self.token_expired() or (self.token_renewable() and time.monotonic() >= self.next_renewal_attempt):
                try:
                    self.renew_session(proxy=proxy, timeout=timeout)
                except MSLResponseError as error:
                    if error.code not in (3, 5):
                        raise
                    reason = {3: "ENTITY_REAUTH", 5: "KEYX_REQUIRED"}[error.code]
                    self.log.warning("   + Renewal rejected: %s (code=%s, internalcode=%s)",
                                     reason, error.code, error.data.get("internalcode", "unknown"))
                    self.renew_session(fresh=True, proxy=proxy, timeout=timeout)
                except MSLTransportError as error:
                    if self.token_expired() or error.status_code not in {400, 408, 429, 500, 502, 503, 504}:
                        raise
                    self.next_renewal_attempt = time.monotonic() + 60
                    self.log.warning("   + Optional renewal deferred, current token is still valid. %s", error)

    def send_message(
        self,
        endpoint: Optional[str] = None,
        params: Optional[Dict[str, str]] = None,
        application_data: Optional[Dict[str, Any]] = None,
        userauthdata: Optional[dict] = None,
        headers: Optional[Dict[str, str]] = None,
        proxy: Optional[Dict[str, str]] = None,
        timeout: int = 30,
        error_context: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Any]:
        with self.lock:
            request_url = endpoint or self.PROFILES[self.platform]["manifest_endpoint"]
            if not request_url:
                raise ValueError("MSL request endpoint is required")
            application_data = application_data or {}
            if self.platform not in {"playready_tv", "browser"}:
                application_data = self.normalize_application_data(request_url, application_data)
            auth = self.user_auth if userauthdata is None else userauthdata
            self.ensure_session_ready(proxy=proxy, timeout=timeout)

            for attempt in range(2):
                request_kwargs = dict(
                    url=request_url, data=self.create_message(application_data, auth),
                    params=params or {}, headers=headers or {}, timeout=timeout,
                )
                if proxy:
                    request_kwargs["proxies"] = proxy
                if self.platform == "playready_tv" and self.cookies:
                    request_kwargs["cookies"] = self.cookies
                response = self.session.post(**request_kwargs)
                if response.status_code != 200:
                    try:
                        objects = self.parse_concatenated_json(response.text)
                    except (ValueError, TypeError):
                        objects = []
                    if len(objects) != 1 or "errordata" not in objects[0]:
                        content_type = response.headers.get("Content-Type", "unknown")
                        request_name = response.request.headers.get("X-Netflix.Client.Request.Name", "unknown")
                        preview = " ".join(response.text.split())[:240]
                        raise RuntimeError(
                            f"MSL application request failed: HTTP {response.status_code} "
                            f"(operation={request_name}, type={content_type}) {preview}"
                        )
                try:
                    return self.parse_message(response, error_context=error_context)
                except MSLResponseError as error:
                    had_user_token = self.user_id_token is not None
                    if error.code in (4, 7, 10):
                        self.clear_user_tokens()
                    if attempt or error.code not in (3, 4, 5):
                        raise
                    if error.code == 4 and (not had_user_token or not auth):
                        raise
                    if type(error.message_id) is int and 0 <= error.message_id <= self.MAX_MESSAGE_ID:
                        self.message_id = error.message_id
                    if error.code in (3, 5):
                        self.renew_session(fresh=True, proxy=proxy, timeout=timeout)
            raise RuntimeError("MSL recovery attempts exhausted")


    @staticmethod
    def widevine_response_fields(key_data: dict) -> Tuple[str, bytes, bytes]:
        if not isinstance(key_data, dict):
            raise ValueError("Invalid WIDEVINE key exchange response")
        raw = {}
        for name in ("encryptionkeyid", "hmackeyid"):
            value = key_data.get(name)
            if not isinstance(value, str):
                raise ValueError(f"Missing WIDEVINE {name}")
            raw[name] = base64.b64decode(value, validate=True)
        challenge_response = key_data.get("cdmkeyresponse")
        if not isinstance(challenge_response, str) or not challenge_response:
            raise ValueError("Missing WIDEVINE cdmkeyresponse")
        base64.b64decode(challenge_response, validate=True)
        return challenge_response, raw["encryptionkeyid"], raw["hmackeyid"]

    @staticmethod
    def widevine_raw_key_id(kid) -> Optional[bytes]:
        if isinstance(kid, (bytes, bytearray, memoryview)):
            return bytes(kid)
        if hasattr(kid, "bytes"):
            result = getattr(kid, "bytes")
            if isinstance(result, bytes):
                return result
        if isinstance(kid, str):
            try:
                return UUID(kid).bytes
            except (ValueError, AttributeError):
                try:
                    return bytes.fromhex(kid.replace("-", ""))
                except ValueError:
                    pass
        return None

    @staticmethod
    def widevine_kid_bytes(kid) -> Optional[bytes]:
        if hasattr(kid, "bytes"):
            normalized = getattr(kid, "bytes")
            return bytes(normalized) if isinstance(normalized, (bytes, bytearray)) and len(normalized) == 16 else None
        if isinstance(kid, str):
            try:
                return UUID(kid).bytes
            except (ValueError, AttributeError):
                try:
                    kid = bytes.fromhex(kid.replace("-", ""))
                except ValueError:
                    return None
        if not isinstance(kid, (bytes, bytearray, memoryview)):
            return None
        raw = bytes(kid)
        if not raw:
            return bytes(16)
        if raw.isascii() and raw.isdigit():
            value = int(raw)
            return value.to_bytes(16, "big") if value < (1 << 128) else None
        return raw.ljust(16, b"\x00") if len(raw) <= 16 else None

    @staticmethod
    def widevine_permission_name(permission) -> str:
        value = getattr(permission, "name", permission)
        return str(value).rsplit(".", 1)[-1].replace("_", "").lower()

    @classmethod
    def get_widevine_key(cls, kid, keys, permissions):
        raw_kid = cls.widevine_raw_key_id(kid)
        if raw_kid is None:
            raise ValueError("Invalid Widevine operator key ID format")
        normalized_kid = cls.widevine_kid_bytes(raw_kid)
        expected = {cls.widevine_permission_name(permission) for permission in permissions}
        keys = list(keys)
        exact = [key for key in keys if cls.widevine_raw_key_id(getattr(key, "kid", None)) == raw_kid]
        if exact:
            candidates = exact
        else:
            candidates = [] if normalized_kid is None else [
                key for key in keys
                if cls.widevine_kid_bytes(getattr(key, "kid", None)) == normalized_kid
            ]
        for key in candidates:
            key_type = cls.widevine_permission_name(getattr(key, "type", ""))
            if key_type != "operatorsession":
                cls.log.warning("Widevine key exchange: matched KID is not OPERATOR_SESSION")
                continue
            available = {cls.widevine_permission_name(p) for p in (getattr(key, "permissions", None) or [])}
            if not expected.issubset(available):
                cls.log.warning("Widevine key exchange: matched KID lacks required permissions")
                continue
            material = getattr(key, "key", None)
            if isinstance(material, bytearray):
                material = bytes(material)
            if not isinstance(material, bytes) or len(material) not in (16, 32):
                raise ValueError("Invalid Widevine operator session key material")
            return material
        raise ValueError("Required Widevine operator session key was not returned by the CDM")

    @classmethod
    def normalize_application_data(
        cls,
        endpoint: str,
        application_data: Any,
    ) -> Any:
        if not isinstance(application_data, dict):
            return application_data

        if all(key in application_data for key in ("version", "common", "url", "languages", "params")):
            return application_data

        route = None
        for key in ("url", "path", "route", "method", "endpoint"):
            value = application_data.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            value = value.strip()
            route = value if value.startswith("/") else f"/{value}"
            break
        if route is None and "manifest" in endpoint.lower():
            route = "/manifest"
        if route is None:
            return application_data

        platform = "android_tv" if "nrdp25" in endpoint.lower() else "android"
        config = cls.PROFILES[platform]
        common = dict(config["pbo_common"])

        if isinstance(application_data.get("common"), dict):
            common.update(application_data["common"])

        wrapped: Dict[str, Any] = {
            "version": application_data.get("version", config.get("pbo_version", 2)),
            "common": common,
            "url": route,
            "languages": application_data.get(
                "languages",
                list(config["pbo_languages"]),
            ),
            "params": application_data.get("params", {}),
        }

        for key in ("path", "method", "route", "endpoint"):
            wrapped.pop(key, None)

        for key, value in application_data.items():
            if key in wrapped or key in {
                "version",
                "common",
                "languages",
                "params",
                "path",
                "method",
                "route",
                "endpoint",
            }:
                continue
            wrapped[key] = value

        return wrapped


    def create_message(
        self,
        application_data: Dict[str, Any],
        userauthdata: Optional[dict] = None,
    ) -> str:
        if self.token_expired():
            raise RuntimeError("Master token expired, call send_message() to renew it first")
        self.select_auth_context(userauthdata)
        user_token = self.active_user_token()
        user_renewable = bool(userauthdata) and user_token is None
        if user_token is not None:
            token = self.opaque_token_data(user_token)
            user_renewable = token["renewalwindow"] <= time.time() + self.clock_offset
        self.message_id = self.increment_message_id(self.message_id)
        message_id = self.message_id

        headerdata = self.encrypt(
            self.generate_msg_header(
                message_id=message_id,
                sender=self.sender,
                is_handshake=False,
                userauthdata=userauthdata if user_token is None or user_renewable else None,
                platform=self.platform,
                renewable=user_renewable,
                compression=self.compression,
                compression_algorithms=self.SUPPORTED_COMPRESSION,
                useridtoken=user_token,
                servicetokens=list(self.service_tokens.values()),
            )
        )

        message = json.dumps(
            {
                "headerdata": base64.b64encode(headerdata.encode("utf-8")).decode("utf-8"),
                "signature": self.sign(headerdata).decode("utf-8"),
                "mastertoken": self.keys.mastertoken,
            },
            separators=(",", ":"),
        )

        application_bytes = json.dumps(application_data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(application_bytes) > self.MAX_MESSAGE_BYTES:
            raise ValueError("MSL application data exceeds configured message limit")
        payload_dicts = []
        for offset in range(0, len(application_bytes), self.MAX_PAYLOAD_BYTES):
            data = application_bytes[offset:offset + self.MAX_PAYLOAD_BYTES]
            compression, data = self.compress_payload(data, self.compression)
            payload = {"messageid": message_id, "sequencenumber": len(payload_dicts) + 1,
                       "data": base64.b64encode(data).decode("ascii")}
            if compression:
                payload["compressionalgo"] = compression
            payload_dicts.append(payload)
        if self.platform in {"playready_tv", "browser"}:
            payload_dicts[-1]["endofmsg"] = True
        else:
            payload_dicts.append({"messageid": message_id, "sequencenumber": len(payload_dicts) + 1,
                                  "endofmsg": True, "data": ""})

        for payload_dict in payload_dicts:
            payload_chunk = self.encrypt(json.dumps(payload_dict, separators=(",", ":")))
            message += json.dumps(
                {
                    "payload": base64.b64encode(payload_chunk.encode("utf-8")).decode("utf-8"),
                    "signature": self.sign(payload_chunk).decode("utf-8"),
                },
                separators=(",", ":"),
            )

        return message

    def parse_message(
        self, response: Any, error_context: Optional[str] = None
    ) -> Tuple[Dict[str, Any], Any]:
        message = response.text if hasattr(response, "text") else str(response or "")
        parsed_message = self.parse_concatenated_json(message)
        if not parsed_message:
            raise ValueError("Empty MSL response")
        outer = parsed_message[0]
        try:
            header = self.decode_header(outer, self.keys)
        except MSLResponseError as error:
            if len(parsed_message) != 1:
                raise ValueError("MSL error messages cannot contain payload chunks") from error
            self.check_response_id(error.data, self.message_id, error=True)
            raise
        self.check_response_id(header, self.message_id)
        if header.get("keyresponsedata"):
            raise ValueError("Unsolicited key exchange response: no matching key request")
        if header.get("handshake"):
            raise ValueError("Unexpected handshake response to application request")
        if len(parsed_message) < 2:
            raise ValueError("MSL application response has no end-of-message payload")
        user_token, service_tokens = self.response_tokens(header)
        payload = self.decrypt_payload_chunks(
            parsed_message[1:], error_context=error_context, expected_message_id=header["messageid"],
        )
        self.update_remote_state(header)
        self.user_id_token, self.service_tokens = user_token, service_tokens
        return dict(outer, decoded_header=header), payload

    def decrypt_payload_chunks(
        self, payload_chunks: List[Dict[str, str]], error_context: Optional[str] = None,
        expected_message_id: Optional[int] = None,
        decode_application: bool = True,
    ) -> Any:
        if not self.keys.encryption or not self.keys.sign:
            raise ValueError("Session keys are not available")
        chunks: List[bytes] = []
        total_bytes = 0
        ended = False
        for sequence, chunk in enumerate(payload_chunks, start=1):
            if ended:
                raise ValueError("Payload found after end of MSL message")
            envelope = base64.b64decode(chunk["payload"], validate=True)
            self.msl_verify_sig(self.keys.sign, envelope, chunk["signature"])
            data = json.loads(self.msl_decrypt_v1(self.keys.encryption, envelope))
            self.validate_message_id(data.get("messageid"))
            if expected_message_id is None:
                expected_message_id = data["messageid"]
            if data["messageid"] != expected_message_id:
                raise ValueError("Payload message ID does not match response header")
            if type(data.get("sequencenumber")) is not int or data["sequencenumber"] != sequence:
                raise ValueError("MSL payload sequence is missing, duplicated or out of order")
            if "endofmsg" in data and type(data["endofmsg"]) is not bool:
                raise ValueError("Invalid end-of-message flag")
            ended = data.get("endofmsg", False)
            content = base64.b64decode(data["data"], validate=True)
            compression = data.get("compressionalgo")
            if compression is not None and compression not in self.SUPPORTED_COMPRESSION:
                raise ValueError("Unsupported MSL compression")
            if not content and not ended:
                raise ValueError("Non-final MSL payload cannot be empty")
            if content:
                content = self.uncompress_payload(content, compression)
            total_bytes += len(content)
            if total_bytes > self.MAX_MESSAGE_BYTES:
                raise ValueError("MSL response exceeds configured message limit")
            chunks.append(content)
        if not ended:
            raise ValueError("Truncated MSL message: final payload is missing")
        raw_data = b"".join(chunks).decode("utf-8")
        if not decode_application:
            return raw_data
        if not raw_data:
            return None

        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError:
            return raw_data

        if not isinstance(data, dict):
            return data

        error = data.get("error")

        if error:
            if error_context in ("manifest", "license"):
                return {"error": error}

            if isinstance(error, dict):
                error_display = error.get("display")
                error_detail = re.sub(r" \(E3-[^)]+\)", "", error.get("detail", ""))
            else:
                error_display = None
                error_detail = str(error)

            visible_errors = [part for part in (error_display, error_detail) if part] or [str(error)]

            if error_context and any("AUTHENTICATION_SERVICE_ERROR" not in part for part in visible_errors):
                self.log.info(error_context)

            if error_display and "AUTHENTICATION_SERVICE_ERROR" not in error_display:
                self.log.critical(f"- {error_display}")

            if error_detail and "AUTHENTICATION_SERVICE_ERROR" not in error_detail:
                self.log.critical(f"- {error_detail}")

            if not (error_display or error_detail) and "AUTHENTICATION_SERVICE_ERROR" not in str(error):
                self.log.critical(f"- {error}")

            return None

        return data.get("result", data)

    @classmethod
    def compress_payload(cls, data: bytes, algorithm: Optional[str]):
        if algorithm is None:
            return None, data
        if algorithm == "GZIP":
            compressed = gzip.compress(data, mtime=0)
        elif algorithm == "LZW":
            compressed = cls.lzw_compress(data)
        else:
            raise ValueError("Unsupported MSL compression")
        return (algorithm, compressed) if compressed is not None and len(compressed) < len(data) else (None, data)

    @classmethod
    def uncompress_payload(cls, data: bytes, algorithm: Optional[str]) -> bytes:
        if algorithm == "GZIP":
            with gzip.GzipFile(fileobj=BytesIO(data), mode="rb") as stream:
                result = stream.read(cls.MAX_PAYLOAD_BYTES + 1)
        elif algorithm == "LZW":
            result = cls.lzw_uncompress(data, cls.MAX_PAYLOAD_BYTES)
        elif algorithm is None:
            result = data
        else:
            raise ValueError("Unsupported MSL compression")
        if len(result) > cls.MAX_PAYLOAD_BYTES:
            raise ValueError("MSL payload exceeds configured decompression limit")
        return result

    @staticmethod
    def lzw_compress(data: bytes) -> Optional[bytes]:
        dictionary = {bytes([value]): value for value in range(256)}
        width, buffer, buffered = 8, 0, 0
        output = bytearray()

        def emit(code):
            nonlocal buffer, buffered
            buffer = (buffer << width) | code
            buffered += width
            while buffered >= 8:
                buffered -= 8
                output.append((buffer >> buffered) & 255)
            buffer &= (1 << buffered) - 1

        symbols = b""
        for value in data:
            byte = bytes([value])
            candidate = symbols + byte
            if candidate in dictionary:
                symbols = candidate
                continue
            emit(dictionary[symbols])
            if len(output) >= len(data):
                return None
            if len(dictionary) >= 1 << width:
                width += 1
            dictionary[candidate] = len(dictionary)
            symbols = byte
        if symbols:
            emit(dictionary[symbols])
        if buffered:
            output.append(buffer << (8 - buffered))
        return bytes(output) if len(output) <= len(data) else None

    @staticmethod
    def lzw_uncompress(data: bytes, limit: int) -> bytes:
        dictionary = [bytes([value]) for value in range(256)]
        width, buffer, buffered, offset = 8, 0, 0, 0
        previous = b""
        output = bytearray()
        while True:
            while buffered < width and offset < len(data):
                buffer = (buffer << 8) | data[offset]
                buffered += 8
                offset += 1
            if buffered < width:
                break
            buffered -= width
            code = buffer >> buffered
            buffer &= (1 << buffered) - 1
            if code < len(dictionary):
                value = dictionary[code]
            elif code == len(dictionary) and previous:
                value = previous + previous[:1]
            else:
                raise ValueError("Invalid MSL LZW code")
            if len(output) + len(value) > limit:
                raise ValueError("MSL payload exceeds configured decompression limit")
            if previous:
                dictionary.append(previous + value[:1])
                if len(dictionary) == 1 << width:
                    width += 1
            else:
                width += 1
            output.extend(value)
            previous = value
        return bytes(output)

    @staticmethod
    def parse_concatenated_json(message: str) -> List[Dict[str, Any]]:
        decoder = json.JSONDecoder()
        items: List[Dict[str, Any]] = []
        index = 0
        length = len(message)

        while index < length:
            while index < length and message[index].isspace():
                index += 1
            if index >= length:
                break
            item, next_index = decoder.raw_decode(message, index)
            if not isinstance(item, dict):
                raise ValueError("MSL stream entries must be JSON objects")
            items.append(item)
            index = next_index

        return items


    @staticmethod
    def base64key_decode(payload: str) -> bytes:
        length = len(payload) % 4
        if length == 2:
            payload += "=="
        elif length == 3:
            payload += "="
        elif length != 0:
            raise ValueError("Invalid base64 string")
        return base64.urlsafe_b64decode(payload.encode("utf-8"))

    def encrypt(self, plaintext: str) -> str:
        if not self.keys.encryption:
            raise ValueError("Encryption key is not available")
        if not self.keys.mastertoken:
            raise ValueError("Master token is not available")

        iv = get_random_bytes(16)
        token_data = json.loads(base64.b64decode(self.keys.mastertoken["tokendata"]).decode("utf-8"))
        ciphertext = AES.new(self.keys.encryption, AES.MODE_CBC, iv).encrypt(
            pad(plaintext.encode("utf-8"), AES.block_size)
        )

        return json.dumps(
            {
                "ciphertext": base64.b64encode(ciphertext).decode("utf-8"),
                "keyid": f"{self.sender}_{token_data['sequencenumber']}",
                "sha256": "AA==",
                "iv": base64.b64encode(iv).decode("utf-8"),
            },
            separators=(",", ":"),
        )

    def sign(self, text: str) -> bytes:
        if not self.keys.sign:
            raise ValueError("Sign key is not available")

        signer = HMAC.new(self.keys.sign, digestmod=SHA256)
        signer.update(text.encode("utf-8"))
        return base64.b64encode(signer.digest())

    @staticmethod
    def widevine_cache_binding(sender, platform, drm, key_exchange, cdm=None, cdm_device=None) -> str:
        if not isinstance(sender, str) or not sender.strip():
            raise ValueError("Widevine MSL requires a non-empty sender/ESN")
        context = dict(version=2, sender=sender, platform=platform, drm=drm, key_exchange=key_exchange)
        if key_exchange == "WIDEVINE":
            if cdm is None:
                raise ValueError("WIDEVINE key exchange requires a CDM")
            device = cdm_device if cdm_device is not None else getattr(cdm, "device", None)
            for source in (device, cdm):
                if source is None:
                    continue
                client_id = getattr(source, "client_id", None)
                try:
                    if hasattr(client_id, "SerializeToString"):
                        client_id = client_id.SerializeToString()
                    if isinstance(client_id, (bytes, bytearray)) and client_id:
                        context["cdm_client_id_sha256"] = SHA256.new(bytes(client_id)).hexdigest()
                        break
                except (TypeError, ValueError, AttributeError):
                    pass
            for field in ("system_id", "security_level"):
                value = getattr(device, field, None) if device is not None else None
                if value is None:
                    value = getattr(cdm, field, None)
                if isinstance(value, (str, int)) and not isinstance(value, bool):
                    context[field] = str(value)
            context["cdm_class"] = type(cdm).__name__
            if device is not None:
                context["device_class"] = type(device).__name__
        raw = json.dumps(context, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return SHA256.new(raw).hexdigest()

    @staticmethod
    def authenticated_dh_cache_binding(sender, platform, drm, entity_auth_scheme, enc_key, mac_key) -> str:
        identity = json.dumps(
            [sender, platform, drm, entity_auth_scheme], separators=(",", ":")
        ).encode("utf-8")
        fingerprint = SHA256.new(identity + b"\x00" + enc_key + mac_key)
        return fingerprint.hexdigest()

    @staticmethod
    def wrapping_pair(keys) -> Tuple[Optional[bytes], Optional[bytes]]:
        wrapdata = getattr(keys, "wrapdata", None)
        derivation_key = getattr(keys, "derivation_key", None)
        if (isinstance(wrapdata, bytes) and wrapdata
                and isinstance(derivation_key, bytes) and len(derivation_key) == 16):
            return wrapdata, derivation_key
        return None, None

    @staticmethod
    def cache_bytes(value, *, legacy=False):
        if value is None:
            return None
        if legacy:
            if not isinstance(value, dict) or set(value) != {"py/b64"}:
                raise ValueError("Invalid legacy MSL cache byte field")
            value = value["py/b64"]
        if not isinstance(value, str):
            raise ValueError("Invalid MSL cache byte field")
        return base64.b64decode(value, validate=True)

    @classmethod
    def load_cache_data(
        cls,
        raw_data: Optional[str] = None,
        *,
        platform: Optional[str] = None,
        cache_binding: Optional[str] = None,
    ) -> Optional[MSLKeys]:
        if not raw_data:
            return None
        try:
            data = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
            if not isinstance(data, dict):
                return None
            legacy = "py/object" in data
            if legacy:
                if data["py/object"].rsplit(".", 1)[-1] != "MSLKeys":
                    return None
            elif data.get("version") != 2 or data.get("type") != "MSLKeys":
                return None
            decode = lambda field: cls.cache_bytes(data.get(field), legacy=legacy)
            loaded_keys = MSLKeys(
                encryption=decode("encryption"), sign=decode("sign"),
                rsa=None, mastertoken=data.get("mastertoken"),
                wrapdata=decode("wrapdata"), derivation_key=decode("derivation_key"),
                cache_binding=data.get("cache_binding"),
            )
            rsa_data = decode("rsa")
            if rsa_data:
                loaded_keys.rsa = RSA.import_key(rsa_data)
            if cache_binding is not None and loaded_keys.cache_binding != cache_binding:
                cls.log.warning(" + MSL: Ignoring unbound or mismatched device MSL cache")
                return None
            token = cls.token_data(loaded_keys.mastertoken)
            if token["expiration"] <= time.time():
                return None
            if not isinstance(loaded_keys.encryption, bytes) or len(loaded_keys.encryption) != 16:
                return None
            if not isinstance(loaded_keys.sign, bytes) or len(loaded_keys.sign) != 32:
                return None
            loaded_keys.wrapdata, loaded_keys.derivation_key = cls.wrapping_pair(loaded_keys)
        except (TypeError, ValueError, KeyError, AttributeError, UnicodeError):
            return None

        if platform:
            labels = {"android": "Android Phone", "android_tv": "Android TV", "playready_tv": "PlayReady TV", "browser": "Browser"}
            cls.log.info(" + MSL: Using cached MSL data for %s", labels.get(platform.lower(), platform.replace("_", " ").title()))
        return loaded_keys

    @staticmethod
    def cache_keys(msl_keys: MSLKeys, cache: Any) -> None:
        def encode_bytes(value):
            return base64.b64encode(value).decode("ascii") if value is not None else None

        rsa = msl_keys.rsa.export_key() if hasattr(msl_keys.rsa, "export_key") else msl_keys.rsa
        encoded = json.dumps({
            "version": 2, "type": "MSLKeys",
            "encryption": encode_bytes(msl_keys.encryption),
            "sign": encode_bytes(msl_keys.sign),
            "rsa": encode_bytes(rsa),
            "mastertoken": msl_keys.mastertoken,
            "wrapdata": encode_bytes(msl_keys.wrapdata),
            "derivation_key": encode_bytes(msl_keys.derivation_key),
            "cache_binding": msl_keys.cache_binding,
        }, separators=(",", ":"), ensure_ascii=False)
        if hasattr(cache, "set"):
            cache.set(encoded)
            return

        path = Path(cache)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(encoded, encoding="utf-8")
        if os.name == "posix":
            temporary.chmod(0o600)
        temporary.replace(path)

    @staticmethod
    def b64_encode_bytes(value: bytes) -> str:
        return base64.b64encode(value).decode("ascii")

    @staticmethod
    def b64_decode_strict(value: str) -> bytes:
        normalized_value = value.strip().strip('"').strip("'")
        return base64.b64decode(normalized_value.encode("ascii"), validate=True)

    @classmethod
    def find_sidecar_file(cls, filename: str, env_name: str) -> Optional[Path]:
        env_value = os.getenv(env_name)
        candidates: List[Path] = []

        if env_value:
            candidates.append(Path(env_value))

        roots = [Path.cwd(), Path(__file__).resolve().parent]

        for root in roots:
            candidates.append(root / filename)
            candidates.extend(root.glob(f"**/{filename}"))

        seen = set()

        for candidate in candidates:
            key = str(candidate.resolve()) if candidate.exists() else str(candidate)
            if key in seen:
                continue
            seen.add(key)
            if candidate.is_file():
                return candidate

        return None


    @classmethod
    def load_kpe_kph_file(cls, path: Path) -> Tuple[bytes, bytes, bytes]:
        raw = path.read_bytes()

        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]

        text = raw.decode("utf-8", errors="strict").strip()
        text = re.sub(r"\s*,\s*", ",", text)
        left, right = text.split(",", 1)
        enc_key = cls.b64_decode_strict(left)
        hmac_key = cls.b64_decode_strict(right)

        if len(enc_key) != 16:
            raise ValueError(f"Kpe must decode to 16 bytes, got {len(enc_key)}")
        if len(hmac_key) != 32:
            raise ValueError(f"Kph must decode to 32 bytes, got {len(hmac_key)}")

        wrap_key = cls.derive_wrapping_key(enc_key, hmac_key)
        return enc_key, hmac_key, wrap_key

    @classmethod
    def derive_wrapping_key(
        cls,
        encryption_key_16: bytes,
        hmac_key_32: bytes,
    ) -> bytes:
        if len(encryption_key_16) != 16:
            raise ValueError("encryptionKey must be 16 bytes")
        if len(hmac_key_32) != 32:
            raise ValueError("hmacKey must be 32 bytes")

        inner = HMAC.new(cls.WRAP_SALT, digestmod=SHA256)
        inner.update(encryption_key_16 + hmac_key_32)

        outer = HMAC.new(inner.digest(), digestmod=SHA256)
        outer.update(cls.WRAP_INFO)

        return outer.digest()[:16]

    @staticmethod
    def int_to_unsigned_bytes(value: int) -> bytes:
        if value < 0:
            raise ValueError("value must be non-negative")
        if value == 0:
            return b"\x00"
        return value.to_bytes((value.bit_length() + 7) // 8, "big", signed=False)

    @staticmethod
    def correct_null_bytes(value: bytes) -> bytes:
        count = 0
        for byte in value:
            if byte == 0:
                count += 1
            else:
                break

        if count == 1:
            return value

        trimmed = value[count:]
        return b"\x00" + trimmed

    @classmethod
    def dh_generate_keypair(cls) -> Tuple[int, bytes]:
        private_key = int.from_bytes(os.urandom(len(cls.DH_PRIME)), "big") % (cls.DH_P - 3) + 2
        public_key = pow(cls.DH_G, private_key, cls.DH_P)
        public_key_bytes = cls.int_to_unsigned_bytes(public_key)
        return private_key, cls.correct_null_bytes(public_key_bytes)

    @classmethod
    def dh_compute_shared_secret_bytes(
        cls,
        dh_private_key: int,
        server_public_key_wire: bytes,
    ) -> bytes:
        normalized_server_public_key = cls.correct_null_bytes(server_public_key_wire)
        server_public_key_raw = (
            normalized_server_public_key[1:]
            if normalized_server_public_key[:1] == b"\x00"
            else normalized_server_public_key
        )
        server_public_key = int.from_bytes(server_public_key_raw, "big", signed=False)
        if not 2 <= server_public_key <= cls.DH_P - 2:
            raise ValueError("Invalid DH peer public key")
        shared_secret = pow(server_public_key, dh_private_key, cls.DH_P)
        return cls.correct_null_bytes(cls.int_to_unsigned_bytes(shared_secret))

    @classmethod
    def kdf_authenticated_dh(
        cls,
        derivation_key: bytes,
        shared_secret_bytes: bytes,
    ) -> Tuple[bytes, bytes, bytes]:
        if derivation_key is None:
            raise ValueError("Derivation key is required for AUTHENTICATED_DH")

        salt_key = SHA384.new(derivation_key).digest()
        hmac_value = HMAC.new(salt_key, digestmod=SHA384)
        hmac_value.update(shared_secret_bytes)
        raw_key_material = hmac_value.digest()

        encryption_key = raw_key_material[:16]
        hmac_key = raw_key_material[16:48]
        wrapping_key = cls.derive_wrapping_key(encryption_key, hmac_key)

        return encryption_key, hmac_key, wrapping_key

    @staticmethod
    def msl_encrypt_v1(
        key_id: str,
        encryption_key_16: bytes,
        plaintext_bytes: bytes,
    ) -> bytes:
        iv = get_random_bytes(16)
        ciphertext = AES.new(encryption_key_16, AES.MODE_CBC, iv).encrypt(pad(plaintext_bytes, AES.block_size))
        envelope = {
            "keyid": key_id,
            "iv": base64.b64encode(iv).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            "sha256": "AA==",
        }
        return json.dumps(envelope, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def msl_decrypt_v1(
        encryption_key_16: bytes,
        envelope_bytes: bytes,
    ) -> bytes:
        envelope = json.loads(envelope_bytes.decode("utf-8"))
        if not isinstance(envelope, dict) or not isinstance(envelope.get("keyid"), str):
            raise ValueError("Invalid MSL V1 ciphertext envelope")
        base64.b64decode(envelope["sha256"], validate=True)
        iv = base64.b64decode(envelope["iv"], validate=True)
        ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
        if len(iv) != AES.block_size or not ciphertext or len(ciphertext) % AES.block_size:
            raise ValueError("Invalid MSL AES-CBC envelope lengths")
        padded_plaintext = AES.new(
            encryption_key_16,
            AES.MODE_CBC,
            iv,
        ).decrypt(ciphertext)
        return unpad(padded_plaintext, AES.block_size)


    @staticmethod
    def msl_verify_sig(
        hmac_key_32: bytes,
        data_bytes: bytes,
        signature_b64: str,
    ) -> None:
        signer = HMAC.new(hmac_key_32, digestmod=SHA256)
        signer.update(data_bytes)
        received_signature = base64.b64decode(signature_b64, validate=True)
        signer.verify(received_signature)
