"""The appended SPC record, composed from its logical protocol objects."""

from __future__ import annotations

from collections.abc import Mapping

from .model import AppendInputs, AppendLayout
from .record import AppendRecord


def append112(material: AppendInputs, metadata: AppendLayout | Mapping[str, int]) -> bytes:
    """Return the logical IV and six encrypted blocks in wire order."""
    layout = AppendLayout.from_value(metadata)
    return AppendRecord.from_material(material, layout).serialize()
