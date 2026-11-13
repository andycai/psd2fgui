"""Layer to PNG export with fixed encoder settings (contract 4, plan T-01, REQ-1).

The 01-parse artifacts describe *what* is in the document but cannot carry the
pixels themselves, so this module pairs the recorded layer tree with the source
document named by the stage report and checks the two agree before exporting.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from psd_tools import PSDImage

from psd2ui.assets import nineslice
from psd2ui.parse import pixels, reader

#: Images live in their own subdirectory so records and pictures cannot collide.
IMAGE_DIRNAME = "psd2ui-assets"

PARSE_STAGE = "01-parse"

#: The one applied variant that has to be named to be believed.  A clone is
#: authorised by its own recorded pair rather than by the variant list, but a
#: node the IR dropped is authorised by nothing, so it needs hide-layers itself
#: to be on the record before its absence may be explained by skipped_hidden.
HIDE_LAYERS_VARIANT = "hide-layers"

#: Provenance fields of the 01-parse stage report.  A report without them predates
#: the variant harness, so it is read as "no transform was applied".
VARIANTS_KEY = "variants"
DUPLICATE_SOURCES_KEY = "duplicate_sources"

#: Fixed encoder settings.  Anything that varies between runs breaks AC-8, and a
#: PNG text chunk is the usual culprit, so none are written at all.
PNG_COMPRESS_LEVEL = 9

RGBA_CHANNELS = 4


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


def _read_json(path: Path) -> dict[str, Any]:
    """Read one artifact, naming it if it cannot be read.

    The stage reads five of these, and ``json``'s own message says only what went
    wrong, never where: a corrupt artifact reported as "Expecting property name
    enclosed in double quotes: line 1 column 2" leaves a reader with no idea
    which file to look at.  The error stays fatal -- a broken artifact is not
    something to work around -- but it now says which artifact.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error


def load_stage(out_dir: str | Path, *, allow_single_axis: bool = False) -> list[Source]:
    """Read the 01-parse artifacts, check them against the document, and load pixels.

    The artifacts are the input contract for this stage, so a stale or foreign
    parse is refused instead of silently exporting the wrong pictures.  A variant
    run is a *deliberate* transform of the IR rather than a stale one, so the check
    follows the transform the stage report records (_check_variants) instead of
    demanding set equality everywhere.
    """
    parse_dir = Path(out_dir) / PARSE_STAGE
    report_path = parse_dir / "stage.json"
    layers_path = parse_dir / "layers.json"
    if not report_path.is_file() or not layers_path.is_file():
        raise ValueError(f"{PARSE_STAGE} artifacts are missing under {out_dir}")

    report = _read_json(report_path)
    recorded = _read_json(layers_path)["nodes"]
    source_path = _document_path(report)
    if not source_path.is_file():
        raise ValueError(f"source document recorded by {PARSE_STAGE} is gone: {source_path}")

    tree = reader.read_layers(PSDImage.open(source_path))
    _check_variants(tree, recorded, report)
    duplicate_sources = report.get(DUPLICATE_SOURCES_KEY) or {}

    # The recorded IR decides what is exported, not the document: a recorded
    # clone exists only in the IR, and a recorded removal must not come back.
    sources: list[Source] = []
    for node_id, record in recorded.items():
        if record["kind"] != "pixel":
            continue
        node = _pixel_node(node_id, tree, duplicate_sources)
        bbox = record["bbox"]
        image = layer_rgba(node)
        if not _carries_pixels(image):
            continue
        _check_shape(node_id, image, bbox)
        sources.append(
            Source(
                node=node_id,
                bbox=tuple(bbox),
                image=image,
                detection=nineslice.detect(image, allow_single_axis=allow_single_axis),
            )
        )
    return sources


def _pixel_node(
    node_id: str, tree: reader.LayerTree, duplicate_sources: dict[str, str]
) -> reader.LayerNode:
    """The layer of *node_id*, following a recorded clone to the node it copies.

    A clone has no layer of its own -- it is a copy of one -- so its pixels come
    from its source.  ``_check_clones`` has already established that the two
    records agree on kind and bounding box, which is what makes this sound; the
    dedup step then proves the pixels agree as well.
    """
    source_id = duplicate_sources.get(node_id, node_id)
    if source_id not in tree.nodes:
        # Already refused by _check_clones; kept so the failure is never a KeyError.
        raise ValueError(f"{PARSE_STAGE} node {source_id} is not a node of the document")
    return tree.nodes[source_id]


def _check_variants(
    tree: reader.LayerTree, recorded: dict[str, Any], report: dict[str, Any]
) -> None:
    """Check the artifact IR against the document according to what was transformed.

    The report decides which rule applies, and a report that records nothing
    keeps the strict equality this check has always enforced:

    * no transform: the two node sets must be equal, exactly as before;
    * ``hide-layers``: the IR may only *lose* nodes, and only ones the report
      lists in ``skipped_hidden``;
    * ``inject-duplicates``: the IR may only *add* the clones that
      ``duplicate_sources`` names, each one still identical to its source.

    Both structural variants may run together, and each rule is checked on its
    own terms.  Anything they do not explain is refused, so an unrecorded loss,
    an unplaceable extra node, a drifted clone and provenance naming a node that
    no longer exists are all still caught.
    """
    variants = set(report.get(VARIANTS_KEY) or ())
    duplicate_sources = report.get(DUPLICATE_SOURCES_KEY) or {}
    live = set(tree.nodes)
    recorded_ids = set(recorded)

    # `tree` is the document as it is now; `recorded` is the IR derived from it.
    # A live node the IR lost belongs to no variant unless hide-layers ran, and
    # an IR node that is not live belongs to none unless inject-duplicates
    # recorded it.  With neither recorded both sides are empty, and this is the
    # set equality it has always been.
    missing = live - recorded_ids
    extra = recorded_ids - live
    if missing and HIDE_LAYERS_VARIANT not in variants:
        raise ValueError(
            f"{PARSE_STAGE} artifacts do not match the source document; re-run parse"
        )
    _check_removals_are_recorded(sorted(missing), tree, report)
    _check_clones(extra, recorded, live, duplicate_sources)
    _check_recorded_pairs(duplicate_sources, recorded_ids, live)

    # What is left is exactly the nodes both sides have, and for those the record
    # is the only thing that can disagree with the layer the document holds.
    for node_id in sorted(recorded_ids & live):
        node, record = tree.nodes[node_id], recorded[node_id]
        if node.kind != record["kind"] or list(node.bbox) != record["bbox"]:
            raise ValueError(f"{PARSE_STAGE} record for {node_id} disagrees with the document")


def _check_removals_are_recorded(
    missing: list[str], tree: reader.LayerTree, report: dict[str, Any]
) -> None:
    """Every node the IR lost must be named by the report's skipped_hidden list.

    That list holds names in traversal order, so it is compared as a multiset: an
    entry the document itself skips is spent once, and a live node the report never
    mentions is an unrecorded loss rather than a variant.  Names are not unique in
    a document, so the multiset is the strongest statement a name list supports.
    """
    if not missing:
        return
    names = {node_id: tree.nodes[node_id].name for node_id in missing}
    skipped: Counter[str] = Counter(report.get("skipped_hidden") or ())
    skipped.subtract(names.values())
    unrecorded = [node_id for node_id in missing if skipped[names[node_id]] < 0]
    if unrecorded:
        raise ValueError(
            f"{PARSE_STAGE} node {unrecorded[0]} is missing from the IR but is not "
            f"listed in skipped_hidden; re-run parse"
        )


def _check_recorded_pairs(
    duplicate_sources: dict[str, str], recorded_ids: set[str], live: set[str]
) -> None:
    """Every recorded pair must still describe both the IR and the document.

    A pair whose clone the IR no longer holds, or whose source the document no
    longer has, is provenance that no longer describes anything -- and it is
    exactly what a clone that outlived its source leaves behind.  Checking the
    map itself, rather than only the extra nodes it happens to cover, is what
    keeps a stale pair from being ignored (AC-4).
    """
    for clone_id, source_id in sorted(duplicate_sources.items()):
        if clone_id not in recorded_ids:
            raise ValueError(
                f"{PARSE_STAGE} duplicate_sources records {clone_id} as a clone of "
                f"{source_id}, but {clone_id} is not in the IR; re-run parse"
            )
        if source_id not in live:
            raise ValueError(
                f"{PARSE_STAGE} duplicate_sources records {clone_id} as a clone of "
                f"{source_id}, which is not a node of the document; re-run parse"
            )


def _check_clones(
    extra: set[str],
    recorded: dict[str, Any],
    live: set[str],
    duplicate_sources: dict[str, str],
) -> None:
    """Every IR node the document does not have must be a recorded, faithful clone.

    An unclaimed extra node is refused, which is what keeps this honest:
    ``inject-duplicates`` licenses exactly the nodes the map names, and only while
    each of them still points at a node the document really has and its recorded
    kind and bounding box still equal that node's.  Two layers with the same
    picture but different boxes are two pictures, so the box is part of identity.
    """
    for clone_id in sorted(extra):
        source_id = duplicate_sources.get(clone_id)
        if source_id is None:
            raise ValueError(
                f"{PARSE_STAGE} node {clone_id} is not in the document and is not "
                f"listed in duplicate_sources; re-run parse"
            )
        if source_id not in live:
            raise ValueError(f"{PARSE_STAGE} node {source_id} is not a node of the document")

        clone = recorded[clone_id]
        source = recorded.get(source_id)
        if source is None:
            # The document has the layer the clone was copied from, but the IR
            # lost its record; the clone's contract cannot be checked at all.
            raise ValueError(
                f"{PARSE_STAGE} node {clone_id} is a clone of {source_id}, which has no "
                f"record in the IR; re-run parse"
            )
        if clone["kind"] != source["kind"] or clone["bbox"] != source["bbox"]:
            raise ValueError(
                f"{PARSE_STAGE} node {clone_id} is a clone of {source_id} but disagrees "
                f"with it; re-run parse"
            )


def _document_path(report: dict[str, Any]) -> Path:
    """The source document named by a stage report, or a clear refusal.

    A report that has lost its input is a broken artifact rather than a crash, so
    it is refused with the same ValueError the rest of the stage uses for input
    it cannot trust.
    """
    document = (report.get("input") or {}).get("path")
    if not document:
        raise ValueError(f"{PARSE_STAGE} report does not name its source document")
    return Path(document)


def _check_shape(node_id: str, image: np.ndarray, bbox: list[int]) -> None:
    """A layer whose pixels do not fill its box would export a lying PNG (AC-1)."""
    left, top, right, bottom = bbox
    if image.shape != (bottom - top, right - left, RGBA_CHANNELS):
        raise ValueError(
            f"layer {node_id} has pixels {image.shape} but a bbox of {right - left}x{bottom - top}"
        )
