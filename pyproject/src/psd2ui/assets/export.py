"""Layer to PNG export with fixed encoder settings (contract 4, plan T-01, REQ-1).

The parser describes *what* is in the document but cannot carry the pixels
themselves, so this module turns a layer into the RGBA bitmap a resource is made
of, and writes those bitmaps as PNGs whose bytes never depend on the run.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from psd2ui.assets import nineslice
from psd2ui.parse import pixels, reader

#: Images live in their own subdirectory so records and pictures cannot collide.
IMAGE_DIRNAME = "psd2ui-assets"

#: Fixed encoder settings.  Anything that varies between runs breaks AC-8, and a
#: PNG text chunk is the usual culprit, so none are written at all.
PNG_COMPRESS_LEVEL = 9


@dataclass(frozen=True)
class Source:
    """One pixel node, ready to be identified as a resource.

    Deliberately carries no layer name: the merging decision must be reachable in
    the automatic classification mode, where every name has been replaced
    (design D-3).
    """

    node: str
    bbox: tuple[int, int, int, int]
    image: np.ndarray
    detection: nineslice.Detection

    @property
    def size(self) -> tuple[int, int]:
        """Width and height of the source image in pixels."""
        height, width = self.image.shape[:2]
        return width, height

    @property
    def pixels(self) -> int:
        """Number of pixels in the source image."""
        width, height = self.size
        return width * height


def layer_rgba(node: reader.LayerNode) -> np.ndarray:
    """The node's pixels as uint8 RGBA.

    Delegates to :func:`psd2ui.parse.pixels.layer_rgba`, which owns the one
    conversion from psd-tools' plane set to RGBA.  A second copy here is how the
    two stages drifted apart: both assumed four planes and a non-None array, and
    both crashed on the same documents.
    """
    return pixels.layer_rgba(node)


def write_png(path: str | Path, image: np.ndarray) -> Path:
    """Write *image* as a PNG with fixed, metadata-free encoder settings."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image).save(
        target, format="PNG", compress_level=PNG_COMPRESS_LEVEL, optimize=False
    )
    return target


def write_resource_images(stage_dir: str | Path, images: Mapping[str, np.ndarray]) -> list[str]:
    """Write one PNG per resource and return their names inside the image directory.

    Naming by identity rather than by export order is what keeps the file names
    stable when the traversal changes (contract 4).
    """
    written: list[str] = []
    for resource in sorted(images):
        write_png(Path(stage_dir) / IMAGE_DIRNAME / f"{resource}.png", images[resource])
        written.append(f"{resource}.png")
    return written


def _carries_pixels(image: np.ndarray) -> bool:
    """Whether *image* has an area that a resource could have.

    A layer with no pixel data and no rectangle -- a fresh empty layer in
    Photoshop -- reports a zero-area box, and its bitmap is zero-area too.  There
    is no picture to export and no PNG encoder accepts one, so such a node is not
    a source.  Dropping it here rather than failing later keeps one unusable
    layer from aborting the whole document, which is the same defect the pixel
    boundary just stopped committing.
    """
    return image.size > 0


def collect_sources(
    tree: reader.LayerTree, *, allow_single_axis: bool = False
) -> list[Source]:
    """Every pixel node of *tree* as a source, in document order.

    *allow_single_axis* lets the detector publish a border that is safe for one
    stretch direction only.  Off by default: a border with a zero inset on one
    axis promises "do not resize me that way", which the caller has to know it
    wants (see `nineslice.detect`).
    """
    sources: list[Source] = []
    for node in tree.nodes.values():
        if node.kind != "pixel":
            continue
        image = layer_rgba(node)
        if not _carries_pixels(image):
            continue
        sources.append(
            Source(
                node=node.id,
                bbox=node.bbox,
                image=image,
                detection=nineslice.detect(image, allow_single_axis=allow_single_axis),
            )
        )
    return sources
