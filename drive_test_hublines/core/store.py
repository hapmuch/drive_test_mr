"""Backward-compatible exports for the old store module.

The GeoPackage-backed ``ResultsStore`` has been removed.  Results are now
session-only memory layers created by :mod:`core.scratch_store`.
"""

from .schema import COMMON_FIELDS, SCHEMAS, make_date_group

__all__ = ["COMMON_FIELDS", "SCHEMAS", "make_date_group"]
