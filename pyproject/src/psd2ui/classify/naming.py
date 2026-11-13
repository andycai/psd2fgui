"""Display-name derivation: a readable, document-unique name per node.

Downstream generators use these names as file, resource and object names, so
the name is derived once here from the parsed layer name and disambiguated for
the whole document -- not per parent and not once per generator (design D-6,
contract 8).  Cleaning deliberately does not consult the classification rules:
a suffix vocabulary would make an annotated run and an automatic run disagree.
"""

from __future__ import annotations

import re
from typing import Mapping

from psd2ui.classify.base import Ir

SCREEN_NAME = "Screen"

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_UNDERSCORE_RUN = re.compile(r"_+")


def clean(name: str) -> str:
    """Reduce a layer name to a safe resource name, possibly empty.

    Every character outside [A-Za-z0-9_-] becomes an underscore; runs of
    underscores are collapsed and the result is stripped, so a name is never
    empty at its edges and never contains a space, dot or path separator.
    """
    return _UNDERSCORE_RUN.sub("_", _UNSAFE.sub("_", name)).strip("_")


def display_names(
    ir: Ir, screen_id: str, types: Mapping[str, str]
) -> dict[str, str]:
    """Return a mapping of node id to display name for the root and every node.

    The traversal order is fixed at (screen_id, then ir.order()) and a conflict
    is resolved by appending _2, _3... until the name is free, so the same
    input always yields the same names (FRD AC-10, AC-12).
    """
    used: set[str] = set()
    names: dict[str, str] = {}
    for node_id in (screen_id, *ir.order()):
        if node_id == screen_id:
            candidate = SCREEN_NAME
        else:
            candidate = clean(ir.name_of(node_id)) or types[node_id]
        unique = _unique(candidate, used)
        used.add(unique)
        names[node_id] = unique
    return names


def _unique(base: str, used: set[str]) -> str:
    """The first free name among base, base_2, base_3..."""
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate
