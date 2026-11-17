"""The asset slice of the UI IR: one PNG per distinct picture, plus the fonts.

The IR described screens, components and references but carried no pictures --
``assets`` was an empty object -- so nothing downstream could have drawn it.  This
module fills that in with one merge rule, applied once: identity is proven by
pixels, then by the nine-slice fingerprint, never by a colour tolerance or a
shape similarity.  Two merge rules for the same pictures would let two products
disagree about what a resource *is*.

Two decisions worth stating:

* **Hidden state artwork is a source.**  A component's ``@down``/``@over``
  artwork is normally hidden -- that is how a state is expressed -- so a slicer
  that skipped every hidden layer would export each button with one state and
  silently drop the rest.  The IR's tree keeps a hidden layer that carries
  ``@state``, ``@page`` or ``#keep`` (and any group containing one), so slicing
  that tree gets the state artwork.
* **Only screen content is sliced.**  The IR covers what belongs to a screen;
  anything outside one is already reported, and exporting its pixels would put
  unnamed pictures in the product.

Fonts travel with the assets for the same reason the pictures do: a text element
names a family, and a generator cannot know whether this machine has it.  The
resolution and its fallback are recorded here so the answer is in the artifact
rather than in whichever machine ran the build.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np

from psd2ui.assets import dedup, export, nineslice
from psd2ui.ir import serialize
from psd2ui.parse import fonts as font_engine
from psd2ui.parse import pixels, reader
from psd2ui.uiir import flatten

SCHEMA = "psd2ui.uiir-assets/1"

#: Where the PNGs live inside the run directory.  Taken from the exporter rather
#: than restated: the resource records already carry this prefix, and a second
#: name here would let the artifact point at files the writer did not create.
ASSET_DIRNAME = export.IMAGE_DIRNAME

#: Layer kinds that own pixels.  Everything else is text, a shape or a group,
#: and a picture of a group would flatten the structure the IR just described.
#: Layer kinds that can become a picture.  A vector shape belongs here: it stores
#: geometry rather than pixels, so its own raster is empty, but it renders through
#: the composite like any other layer -- measured on the real corpus, 29 of 38
#: shapes in psd/风系养成排行榜.psd produce a picture that way, and the 9 that do
#: not are clipping layers whose appearance belongs to their base.
#: A smart object belongs here too: ``numpy()`` hands back the raster Photoshop
#: stored for the placed object (measured: identical to ``topil()`` on the first
#: layers of psd/new/按钮合集.psd), which is the picture the design shows.  Whether
#: a given object is drawn as that picture or as a component reference is the
#: IR's decision (``build.smart_object_is_component``); both need the picture.
PICTURE_KINDS = frozenset({"pixel", "shape", "smartobject"})


def _pixel_node(node: Any, color_mode: str) -> reader.LayerNode:
    """The UI IR's node as the tree node the pixel boundary reads.

    :func:`psd2ui.parse.pixels.layer_rgba` takes a ``LayerNode`` and reads its
    colour mode, so it can tell four RGBA planes from four CMYK ones.  Building
    the real type rather than a look-alike keeps one contract: a duck-typed stand
    in would compile today and drift the moment the parser adds a field it reads.
    """
    return reader.LayerNode(
        id=node.uid,
        layer=node.layer,
        name=node.name,
        kind=node.kind,
        parent=node.parent,
        color_mode=color_mode,
    )


def color_mode_of(document: Any) -> str:
    """The document's colour mode, as psd-tools names it.

    Required by the pixel boundary: the layer's own planes are only readable
    against the mode that wrote them.
    """
    psd = getattr(document, "psd", None)
    if psd is None:
        raise ValueError(
            f"{document.doc_key}: the parsed document carries no psd-tools handle, "
            "so its pixels cannot be read"
        )
    return str(psd.color_mode.name)


def rasterise_group(document: Any, node: Any) -> np.ndarray:
    """A group's own raster, with every adjustment and clipping layer applied.

    ``composite(force=True)`` is what makes this faithful: without ``force`` a
    group whose subtree has no cached image returns the merged preview, and a
    plain ``composite()`` lets an adjustment layer contribute nothing.  Measured
    on ``psd/风系养成排行榜.psd``: turning the group's 13 adjustment layers off
    changes 54.7% of its pixels (max ΔRGB 81), so the difference is real and not a
    rounding artefact.  Measured the other way: the result equals "render the
    document with only this subtree visible, then crop" with ΔRGB = 0 on every
    top-level group of both real documents.
    """
    layer = node.layer
    image = layer.composite(force=True)
    if image is None:
        raise ValueError(
            f"group {node.uid} ({node.name!r}) produced no picture; "
            "its subtree has nothing to draw"
        )
    raster = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    left, top, right, bottom = _flatten_box(document, node)
    want = (max(bottom - top, 0), max(right - left, 0))
    if raster.shape[:2] == want:
        return raster
    # A group with no rectangle of its own -- a hidden group, measured on
    # psd/副本入口1.psd where one reports bbox (0,0,0,0) -- composites to the whole
    # canvas.  Cropping at the box's offset keeps the picture where it belongs.
    canvas = document.size
    if raster.shape[:2] == (canvas[1], canvas[0]):
        x0, y0 = max(left, 0), max(top, 0)
        x1, y1 = min(right, canvas[0]), min(bottom, canvas[1])
        if x1 <= x0 or y1 <= y0:
            raise ValueError(
                f"group {node.uid} ({node.name!r}) lies outside the canvas {canvas}"
            )
        return raster[y0:y1, x0:x1]
    raise ValueError(
        f"group {node.uid} ({node.name!r}) rasterised to {raster.shape[:2]} "
        f"but its box is {want}; the group's picture would be misplaced"
    )


def _flatten_box(document: Any, node: Any) -> tuple[int, int, int, int]:
    """The rectangle a flattened subtree's picture covers.

    A group's own ``bbox`` is used when it has one.  When it does not -- a hidden
    group reports ``(0, 0, 0, 0)`` even though its children draw something -- the
    box is the union of its descendants' boxes, because that is what its picture
    contains.
    """
    left, top, right, bottom = node.bbox
    if right > left and bottom > top:
        return (left, top, right, bottom)
    boxes: list[tuple[int, int, int, int]] = []
    for uid in node.children:
        child = document.nodes.get(uid)
        if child is None:
            continue
        sub = tuple(child.bbox)
        if sub[2] > sub[0] and sub[3] > sub[1]:
            boxes.append(sub)  # type: ignore[arg-type]
    if not boxes:
        # Fall back to the canvas: a group of only adjustment layers draws nothing
        # of its own, and the effect it carries applies to the whole screen.
        width, height = document.size
        return (0, 0, width, height)
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def collect_sources(document: Any, *, allow_single_axis: bool = False) -> list[export.Source]:
    """Every picture-bearing node of *document*, in document order.

    A node inside a flattened subtree is **not** a source of its own: its
    appearance is already in that subtree's picture, and exporting it as well
    would draw it twice -- once correctly, once without the adjustment applied.

    A node whose pixels cannot be read is reported by raising, not skipped: a
    missing picture is a hole in the product, and a silent hole is discovered by
    a player rather than by a build.
    """
    mode = color_mode_of(document)
    records = tuple(getattr(document, "flatten", ()) or ())
    excluded = flatten.excluded_nodes(document, records)
    roots = {record.node_id for record in records if record.allowed}

    sources: list[export.Source] = []
    for node in document.nodes.values():
        if not node.screen or node.layer is None:
            continue
        if node.uid in excluded:
            continue
        if node.uid in roots:
            # A flattened subtree: one picture, adjustment applied.
            if not node.visible:
                # A hidden group hides everything inside it, so its raster is
                # empty by definition -- measured: the 5 blank resources left in
                # the two real documents were all hidden flatten roots.  Skipping
                # it keeps a transparent file out of the package.
                continue
            image = rasterise_group(document, node)
            if image.size:
                sources.append(
                    export.Source(
                        node=node.uid,
                        bbox=node.bbox,
                        image=image,
                        detection=nineslice.detect(image, allow_single_axis=allow_single_axis),
                    )
                )
            continue
        if node.kind not in PICTURE_KINDS:
            continue
        image = pixels.layer_rgba(_pixel_node(node, mode))
        if image.size == 0:
            # An empty layer stores no channel data, so there is no picture to
            # export and no encoder accepts a zero-area one.
            continue
        sources.append(
            export.Source(
                node=node.uid,
                bbox=node.bbox,
                image=image,
                detection=nineslice.detect(image, allow_single_axis=allow_single_axis),
            )
        )
    return sources


def _font_payload(document: Any) -> dict[str, dict[str, Any]]:
    """Every family the document's text asks for, with what will be used instead.

    Recorded per family rather than per layer: the answer is a property of the
    machine, not of the layer, and repeating it on every text element would make
    the artifact say the same thing hundreds of times.
    """
    families: set[str] = set()
    for node in document.nodes.values():
        if node.kind != "type" or not node.text:
            continue
        family = node.text.get("font")
        if isinstance(family, str) and family:
            families.add(font_engine.display_name(family))
    payload: dict[str, dict[str, Any]] = {}
    for family in sorted(families):
        resolution = font_engine.resolve(family)
        record: dict[str, Any] = {
            "font": resolution.font,
            "source": resolution.source,
        }
        if resolution.requested is not None:
            record["requested"] = resolution.requested
        payload[family] = record
    return payload


def slice_document(
    document: Any, target_dir: str | Path, *, allow_single_axis: bool = False
) -> dict[str, Any]:
    """Export the pictures of *document* and return the IR's ``assets`` block.

    Writes the PNGs under ``<target_dir>/assets`` and describes them; the caller
    folds the result into the IR so the artifact and the files agree by
    construction.  The directory is emptied first: a resource that no longer
    exists must not survive from an earlier run and be referenced by nothing.
    """
    return slice_documents([document], target_dir, allow_single_axis=allow_single_axis)


def slice_documents(
    documents: Iterable[Any], target_dir: str | Path, *, allow_single_axis: bool = False
) -> dict[str, Any]:
    """Export the pictures of every document a run read, as one ``assets`` block.

    A run may read a kit as well as the screen -- that is how a screen's copied
    component resolves to the library that defines it -- and the kit's components
    need their pictures too.  Slicing only the root document left every library
    component as structure with no picture: measured, a Shop build wrote two
    packages and zero images, so the product drew nothing.

    Planning happens once over the union: two documents holding the same artwork
    then share one resource, which is the dedup rule the packages already rely on.
    """
    documents = list(documents)
    target = Path(target_dir)
    sources = [
        source
        for document in documents
        for source in collect_sources(document, allow_single_axis=allow_single_axis)
    ]
    decision = dedup.plan(sources)

    directory = target / ASSET_DIRNAME
    if directory.is_dir():
        # A resource that no longer exists must not survive from an earlier run
        # and be referenced by nothing.
        for stale in sorted(directory.iterdir()):
            if stale.is_file():
                stale.unlink()
    export.write_resource_images(target, decision.images)

    resources: dict[str, Any] = {}
    for resource_id, resource in sorted(decision.resources.items()):
        record: dict[str, Any] = {
            "file": resource.file,
            "size": list(resource.size),
            "stretchable": resource.stretchable,
            "confidence": resource.confidence,
        }
        if resource.border is not None:
            record["border"] = list(resource.border)
        if resource.fallback_reason is not None:
            record["stretch_fallback_reason"] = resource.fallback_reason
        resources[resource_id] = record

    usages = [
        {
            "node": usage.node,
            "resource": usage.resource,
            "target_bbox": list(usage.target_bbox),
            "stretch_mode": usage.stretch_mode,
        }
        for usage in sorted(decision.usages, key=lambda item: item.node)
    ]
    return {
        "schema": SCHEMA,
        "directory": ASSET_DIRNAME,
        "resources": resources,
        "usages": usages,
        "groups": [
            {
                "resource": group.resource,
                "members": list(group.members),
                "basis": group.basis,
                "evidence": group.evidence,
            }
            for group in decision.groups
        ],
        "fonts": _fonts_payload(documents),
        "stats": dict(sorted(decision.stats.items())),
    }


def _fonts_payload(documents: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """The font families every document in the run asks for, merged."""
    fonts: dict[str, dict[str, Any]] = {}
    for document in documents:
        for family, record in _font_payload(document).items():
            fonts.setdefault(family, record)
    return dict(sorted(fonts.items()))


def write(payload: Mapping[str, Any], target_dir: str | Path) -> Path:
    """Write the slice as its own artifact, for a caller that wants it separate."""
    return serialize.dump_json(dict(payload), Path(target_dir) / "assets.json")


def resources_by_node(payload: Mapping[str, Any]) -> dict[str, str]:
    """The element uid to resource id join a generator needs.

    Kept here so the join is one rule: a generator that re-derived it from the
    usages list could pick a different entry when a node appears twice.
    """
    return {usage["node"]: usage["resource"] for usage in payload.get("usages", ())}


def missing_pictures(payload: Mapping[str, Any], uids: Iterable[str]) -> list[str]:
    """Nodes among *uids* that carry no picture, so a caller can report them.

    An image element without a resource is a hole the generator cannot draw; it
    is reported rather than skipped, because a silently missing picture is
    discovered by a player instead of by a build.
    """
    joined = resources_by_node(payload)
    return sorted(uid for uid in uids if uid not in joined)
