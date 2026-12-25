"""FairPlay DRM support for VineTrimmer.

Exposes :class:`~vinetrimmer.utils.fairplay.cdm.Cdm`, a FairPlay Content
Decryption Module whose session API mirrors the Widevine CDM, built on the
vendored :mod:`vinetrimmer.utils.fairplay.pyfairplay` protocol implementation.
"""

from vinetrimmer.utils.fairplay.cdm import (
    Cdm,
    FairPlayDevice,
    FairPlayKey,
    parse_certificate,
)

__all__ = ["Cdm", "FairPlayDevice", "FairPlayKey", "parse_certificate"]
