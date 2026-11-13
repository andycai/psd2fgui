"""The design resolution, taken from the document rather than from a default.

Both generators used to carry their own pair of numbers (750x1334 in UGUI and in
FGUI, 1920x1080 in the project configuration).  A screen authored at 720x1440
therefore came out inside a 750x1334 canvas: FGUI wrote a `size="720,1440"` root
into a 750x1334 project, and UGUI's CanvasScaler scaled the whole interface
against the wrong reference so the bottom of the screen fell outside the visible
area.  A 720x1560 screen was off by more than that.

The PSD canvas is the one number the input actually states, so it is the
authority; `ui_project.json` may override it for a document whose canvas is not
the design size, but the default must never be a second guess.  `scale` is the
document's pixel density and deliberately not used: a 760x1334 document at scale
3 is still authored at 760x1334.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _size_entry(canvas: Mapping[str, Any], key: str) -> int:
    """One positive integer dimension, or a refusal naming the canvas."""
    value = canvas.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(
            f"component-tree canvas has no usable {key!r}: {value!r} "
            "(a positive integer is required)"
        )
    return value


def design_resolution(tree: Mapping[str, Any]) -> tuple[int, int]:
    """The design resolution the tree states, as (width, height).

    Raises rather than falling back to a fixed pair: a wrong fallback produces
    an interface that looks built and is scaled wrongly, which is harder to
    notice than a build that stops and names the missing canvas.
    """
    canvas = tree.get("canvas")
    if not isinstance(canvas, Mapping):
        raise ValueError(
            "component tree carries no canvas; run the classify stage first"
        )
    return (_size_entry(canvas, "width"), _size_entry(canvas, "height"))
