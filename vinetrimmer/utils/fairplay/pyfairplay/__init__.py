"""Private protocol implementation; use pyfairplay public session API."""

from importlib import import_module
from typing import Any

_EXPORTS = {
    "Session": ("session", "CanonicalSession"),
    "CanonicalSession": ("session", "CanonicalSession"),
    "Manager": ("_state.history", "CanonicalManager"),
    "CanonicalManager": ("_state.history", "CanonicalManager"),
    "Entropy": ("_state.random", "Entropy"),
    "CanonicalEntropy": ("_state.random", "Entropy"),
    "Error": ("errors", "CanonicalError"),
    "CanonicalError": ("errors", "CanonicalError"),
    "FairPlayError": ("errors", "FairPlayError"),
    "Key": ("models", "CanonicalKey"),
    "CanonicalKey": ("models", "CanonicalKey"),
    "License": ("models", "CanonicalLicense"),
    "CanonicalLicense": ("models", "CanonicalLicense"),
    "Certificate": ("_protocol.certificate", "ApplicationCertificate"),
}
__all__ = tuple(_EXPORTS)


def __getattr__(name: str) -> Any:
    """Import a public name on first use, so that importing the package reads no file."""
    try:
        module, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(f".{module}", __name__), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
