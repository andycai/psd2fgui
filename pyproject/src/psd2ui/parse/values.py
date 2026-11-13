"""Coercion of psd-tools descriptor values into JSON-safe Python scalars.

psd-tools wraps descriptor numerics in small objects (engine_data.Integer,
engine_data.Float, descriptor.UnitFloat) that are *not* int or float
subclasses, so they cannot be serialised as they are.  Every extraction site
funnels through here instead of relying on `==` comparisons, which those
wrappers do support and which would therefore hide the problem until write time.
"""

from __future__ import annotations

from typing import Any


def as_number(value: Any, default: float = 0.0) -> int | float:
    """Return *value* as a plain int or float."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value
    return value.value

