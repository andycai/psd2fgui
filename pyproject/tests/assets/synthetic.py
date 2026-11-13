"""Synthetic image builders shared by the nine-slice tests.

The detector has to be pinned on inputs whose correct answer is known by
construction, because the sample document only contains a handful of real
nine-slice assets and none of them exercises the rejection paths.
"""

from __future__ import annotations

import numpy as np

BASE = (20, 30, 40, 255)
EDGE = (90, 80, 70, 255)
DETAIL = (200, 10, 10, 255)


def banded_plate(
    width: int,
    height: int,
    *,
    top: int,
    bottom: int,
    left: int,
    right: int,
    corner_detail: bool = True,
) -> np.ndarray:
    """A plate whose only constant band sits exactly at the requested borders.

    With *corner_detail* every corner block carries one deviating pixel, which is
    what a real nine-slice asset looks like; without it the corners stay flat and
    the image is rejected as a slice.
    """
    image = np.full((height, width, 4), EDGE, dtype=np.uint8)
    image[top : height - bottom, :] = BASE
    image[:, left : width - right] = BASE
    if corner_detail:
        image[0, 0] = DETAIL
        image[0, width - 1] = DETAIL
        image[height - 1, 0] = DETAIL
        image[height - 1, width - 1] = DETAIL
    return image


def rounded_rect(width: int = 20, height: int = 20, radius: int = 5) -> np.ndarray:
    """A hard-edged rounded rectangle: constant middle bands, detailed corners."""
    image = np.zeros((height, width, 4), dtype=np.uint8)
    for y in range(height):
        for x in range(width):
            centre_x = min(max(x, radius), width - 1 - radius)
            centre_y = min(max(y, radius), height - 1 - radius)
            inside = (x - centre_x) ** 2 + (y - centre_y) ** 2 <= radius * radius
            if inside:
                image[y, x] = BASE
    return image

def vertical_gradient_button(width: int, height: int, *, radius: int) -> np.ndarray:
    """The button every kit draws: a fill that changes down a rounded shape.

    Each row is one colour, so stretching it horizontally is safe; each column is
    a gradient, so stretching it vertically is not.  The round corner is what
    makes the case hard: only the rows that touch the corner circle are narrower
    than the button, so the correct frame is proposed by two lines while six
    spurious inner frames are proposed by more.
    """
    image = np.zeros((height, width, 4), dtype=np.uint8)
    for y in range(height):
        shade = 40 + 160 * y // max(height - 1, 1)
        colour = (shade, shade // 2, 255 - shade, 255)
        for x in range(width):
            centre_x = min(max(x, radius), width - 1 - radius)
            centre_y = min(max(y, radius), height - 1 - radius)
            if (x - centre_x) ** 2 + (y - centre_y) ** 2 <= radius * radius:
                image[y, x] = colour
    return image


def dithered(image: np.ndarray, seed: int = 20260910, strength: int = 1) -> np.ndarray:
    """The same picture with ``+-strength`` noise on every pixel.

    *strength* matters since the detector gained a tolerance: a one-level ripple
    is what a re-export produces and is absorbed on purpose, so a test that wants
    "genuinely not sliceable" has to ask for more than ``TOLERANCE``. The four
    corner pixels are left alone so the shape survives.
    """
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 2 * strength + 1, size=image.shape[:2]) - strength
    result = image.copy()
    result[..., 3] = np.clip(image[..., 3].astype(int) + noise, 0, 255).astype(np.uint8)
    for corner in ((0, 0), (0, -1), (-1, 0), (-1, -1)):
        result[corner] = image[corner]
    return result


def overwide_plate(size: int = 20, band: int = 12) -> np.ndarray:
    """A plate whose only flat band starts past the halfway mark.

    Rows ``band``..``band + 3`` are flat and columns 5..7 are flat, which puts the
    candidate vertical border at 12 on a 20 pixel plate -- wider than half the
    image, so it can never be stretched.
    """
    image = np.zeros((size, size, 4), dtype=np.uint8)
    image[..., 3] = 200
    image[..., 0] = np.arange(size)
    image[band : band + 4, :, 0] = 7
    image[:, 5:7, 0] = 7
    return image


def rippled_corners(size: int = 20, band: int = 9, base: int = 200, ripple: int = 201) -> np.ndarray:
    """A plate whose corners vary by a single level, leaving only the centre exact.

    Nothing in the image is flat apart from a two-by-two centre, so a detector that
    publishes the nine-pixel border it finds would stretch the asset into mush.
    """
    image = np.zeros((size, size, 4), dtype=np.uint8)
    image[..., 3] = base
    image[0:band, 0:band, 3] = ripple
    image[0:band, size - band :, 3] = ripple
    image[size - band :, 0:band, 3] = ripple
    image[size - band :, size - band :, 3] = ripple
    return image


def gradient_plate(
    width: int,
    height: int,
    *,
    inset: int,
    side_along_y: bool = False,
    top_along_x: bool = False,
    base: tuple[int, int, int, int] = BASE,
    middle=None,
) -> np.ndarray:
    """A framed plate whose bands carry a gradient in a chosen direction.

    The geometry that decides safety, stated once:

    * the **left and right** bands are stretched vertically, so each of their
      *columns* must be one colour -- a change across ``y`` is unsafe there;
    * the **top and bottom** bands are stretched horizontally, so each of their
      *rows* must be one colour -- a change across ``x`` is unsafe there;
    * the **middle** is stretched both ways, so it must be one colour outright.

    ``side_along_y`` and ``top_along_x`` break exactly those cases, and
    ``middle`` overrides the centre when a test needs one that cannot stretch at
    all.
    """
    image = np.full((height, width, 4), EDGE, dtype=np.uint8)
    for y in range(height):
        for x in range(width):
            in_side = x < inset or x >= width - inset
            in_top = y < inset or y >= height - inset
            r, g, b, a = EDGE
            if in_side and side_along_y:
                g = int(255 * y / max(height - 1, 1))
            if in_top and top_along_x:
                b = int(255 * x / max(width - 1, 1))
            image[y, x] = (r, g, b, a)
    image[inset : height - inset, inset : width - inset] = base
    if middle is not None:
        image[inset : height - inset, inset : width - inset] = middle
    return image


def framed_plate(
    width: int,
    height: int,
    *,
    inset: int,
    base: tuple[int, int, int, int] = BASE,
    edge: tuple[int, int, int, int] = EDGE,
    corner_detail: bool = True,
) -> np.ndarray:
    """A plate whose bands are solid and whose corners may be flat or detailed.

    A flat corner block is what a *square-cornered* plate looks like, and it is a
    perfectly good nine-slice asset; only a plate with nothing in it at all cannot
    be sliced.  The two shapes are separated here so the detector stops rejecting
    the square-cornered one.
    """
    image = np.full((height, width, 4), edge, dtype=np.uint8)
    image[inset : height - inset, inset : width - inset] = base
    if corner_detail:
        image[0, 0] = DETAIL
        image[0, width - 1] = DETAIL
        image[height - 1, 0] = DETAIL
        image[height - 1, width - 1] = DETAIL
    return image
