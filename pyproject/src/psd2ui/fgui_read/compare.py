"""Compare a restored PSD with the image it should look like.

A pixel comparison is only useful when its residue is a *claim*: "everything that
differs is inside an area this slice does not draw".  A bare percentage passes
while a picture sits in the wrong place, so this module reports the residue
outside a mask and lets the caller demand zero.

Three measured facts shape it:

* the design's merged image (``PSDImage.topil()``) is the truth, not a
  re-render of the layers: re-rendering the demo design disagrees with its own
  stored composite by 30%.
* an element's ink can reach outside its own box -- a 6px stroke and a drop
  shadow are offsets in pixels -- so the mask is grown before it is trusted.
* text drawn from a substituted face is never pixel-equal to the design's text,
  so text is either masked or counted apart, never averaged into one number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from psd_tools import PSDImage

#: The largest per-channel difference treated as equal.  Compression and the
#: eight-bit rounding of two different rasterisers both land below this.
TOLERANCE = 8

#: How far an element's ink can reach outside its box: the widest stroke in the
#: recorded projects is 6px, and a shadow offset adds a few more.
SPILL = 8


@dataclass(frozen=True)
class Comparison:
    """What two images disagree about, and where the disagreement sits."""

    size: tuple[int, int]
    differing: int
    total: int
    #: Pixels that differ outside the mask -- the residue a caller acts on.
    residue: int
    #: Pixels that differ inside the mask, by the region that explains them.
    explained: dict[str, int] = field(default_factory=dict)

    @property
    def ratio(self) -> float:
        return self.differing / self.total if self.total else 0.0

    def report(self) -> dict[str, object]:
        return {
            "size": list(self.size),
            "differing": self.differing,
            "total": self.total,
            "ratio": round(self.ratio, 6),
            "residue": self.residue,
            "explained": dict(sorted(self.explained.items())),
        }


def composite(path: str | Path) -> np.ndarray:
    """An image's pixels as an RGB array: a PSD's merged image, or a picture."""
    target = Path(path)
    if target.suffix.lower() in (".psd", ".psb"):
        image = PSDImage.open(target).topil()
        if image is None:
            raise ValueError(f"{target} carries no merged image")
        return np.asarray(image.convert("RGB")).astype(int)
    with Image.open(target) as opened:
        return np.asarray(opened.convert("RGB")).astype(int)


def compare(
    left: np.ndarray,
    right: np.ndarray,
    *,
    regions: dict[str, list[tuple[int, int, int, int]]] | None = None,
    tolerance: int = TOLERANCE,
    spill: int = SPILL,
) -> Comparison:
    """Compare two RGB arrays, attributing differences to *regions*.

    *regions* maps a reason to the boxes that explain it -- for a restore run
    that is the elements the plan could not draw.  A difference inside a grown
    box is *explained*; anything else is *residue*.
    """
    if left.shape != right.shape:
        raise ValueError(f"cannot compare {left.shape} with {right.shape}")
    different = np.abs(left - right).max(axis=2) > tolerance
    height, width = different.shape

    explained: dict[str, int] = {}
    covered = np.zeros(different.shape, dtype=bool)
    for reason, boxes in (regions or {}).items():
        mask: np.ndarray = np.zeros(different.shape, dtype=np.uint8)
        for x, y, w, h in boxes:
            y0, x0 = max(0, _px(y)), max(0, _px(x))
            mask[y0 : max(0, _px(y + h)), x0 : max(0, _px(x + w))] = 255
        if spill > 0:
            mask = np.asarray(
                Image.fromarray(mask).filter(ImageFilter.MaxFilter(spill * 2 + 1))
            )
        inside = (mask > 0) & different
        explained[reason] = _px(inside.sum())
        covered = covered | inside

    return Comparison(
        size=(width, height),
        differing=_px(different.sum()),
        total=_px(different.size),
        residue=_px((different & ~covered).sum()),
        explained=explained,
    )


def _px(value: float | int | np.integer | np.floating) -> int:
    """A pixel coordinate or count as a plain integer.

    Values here are already numeric (boxes come from a plan, counts from numpy),
    so rounding is the whole conversion; there is no text to parse and therefore
    nothing for a failed parse to mean.
    """
    return round(value)


def mask_of(plan_regions: list[tuple[int, int, int, int]], reason: str) -> dict[str, list]:
    """The shape :func:`compare` wants, from a plan's undrawn regions."""
    return {reason: list(plan_regions)} if plan_regions else {}
