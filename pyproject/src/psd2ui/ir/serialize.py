"""The single deterministic JSON writer used by every artifact (design D-3).

Determinism rules, all enforced here so that no call site can opt out:

* object keys are emitted in sorted order;
* indentation is two spaces and the file ends with a newline;
* non-ASCII text is written as UTF-8 rather than escaped;
* every float is rounded to four decimals, which removes platform-level
  floating point tail differences.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

FLOAT_DIGITS = 4


def stable_order(values: Iterable[str]) -> list[str]:
    """Return *values* in a total, deterministic order.

    Call sites use this instead of relying on set iteration order, which is the
    usual source of jitter between runs.
    """
    return sorted(values)


def normalize(value: Any) -> Any:
    """Recursively coerce *value* into something with a canonical serialisation."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        # "+ 0.0" folds -0.0 into 0.0 so the sign of a zero never leaks out.
        return round(value, FLOAT_DIGITS) + 0.0
    if isinstance(value, dict):
        return {str(key): normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    return value


def dumps_json(value: Any) -> str:
    """Serialise *value* to the canonical JSON text, newline included."""
    return json.dumps(normalize(value), sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def dump_json(value: Any, path: str | Path) -> Path:
    """Write *value* to *path* in the canonical form and return the path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dumps_json(value), encoding="utf-8")
    return target
