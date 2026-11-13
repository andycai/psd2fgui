"""Whole-screen truth: the merged picture Photoshop stored, and where a candidate drifts.

A PSD is not only a layer stack.  At save time Photoshop writes the flattened
picture it had on screen into the file, and ``PSDImage.topil()`` decodes it
without Photoshop, without a renderer and without the design's fonts.  That makes
whole-screen truth free: the designer's own merge can serve as the acceptance
reference for a screen.

Per-layer truth is a different question, and the file does not answer it.  It
stores one merge, so asking "what should *this* layer's pixels be" requires a
renderer (Photoshop).  ``layer.numpy()`` is the layer's own plane set and
``layer.composite()`` is psd-tools' attempt at that one layer -- neither is the
merged truth.

What this module can do is attribute a whole-screen difference back to the layer
boxes it falls in.  Attribution is a bbox operation, so it names *where* the
drift is and which styles live there; it does not by itself prove that a
particular style was dropped.  The ranking is a lead, not a verdict.

Two conventions a reader of the reports needs:

* a pixel belongs to the smallest box containing it, ties going to the deeper
  layer -- "group and its only child share one box" is common in a PSD, and the
  child is what paints those pixels;
* every path a report carries is relative to a base, and the base is written down:
  ``bases`` in ``screen/<name>.json`` names one for ``reference`` and one for
  ``diff_map``; the candidate carries its own ``base`` field (it is one record,
  so the fact lives with it).  ``render/render.json`` names paths relative to the
  render directory: ``reference.file`` is the picture next to it, and
  ``layers[].file`` is ``layers/<name>.png``.

The bases mean:

* ``"artifacts"`` -- relative to the artifact directory (``--out``).  ``reference``
  and ``diff_map`` use this, so the report and the pictures it names move together.
* ``"project"`` -- relative to the project root, used by ``candidate.file`` when the
  candidate lies inside the project (the case a committed artifact can reproduce).
* ``"none"`` -- there is no such path to name: the candidate is outside the project
  (``candidate.file`` is then a bare file name, kept for a human to read) or the
  candidate is not a file at all (``psd_tools`` re-render, which carries
  ``renderer_version`` instead).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
from PIL import Image

from psd2ui.manifest import sha256_file

SCREEN_SCHEMA = "psd2ui.screen/1"
REFERENCE_NAME = "reference.png"
REFERENCE_SOURCE = "psd_preview"

#: The one PNG compression level the repository writes with; the render stage
#: imports it rather than keeping a second copy that can drift.
PNG_COMPRESS_LEVEL = 9

#: Per-channel delta above which a pixel counts as different.  A stored merge and
#: a re-render disagree by one or two levels almost everywhere (ICC rounding), so
#: counting "any byte differs" would report ~25% of a screen as broken.  The
#: report carries the whole curve at :data:`DELTAS`, so this number can be judged
#: instead of trusted.
DEFAULT_THRESHOLD = 16
#: Delta curve reported next to the totals, from "any difference" to "obvious".
DELTAS = (0, 4, 8, 16, 32, 64)

#: Colour modes a screenshot may be in for the comparison to mean anything.  PIL
#: converts all of these to sRGB faithfully; 16/32-bit integer and CMYK do not.
SUPPORTED_MODES = frozenset({"RGB", "RGBA", "P", "PA", "L", "LA"})

#: Raw decoder modes that mean "more than 8 bits per channel".  Checking
#: ``Image.mode`` is not enough: Pillow reports a 16-bit RGB PNG as ``RGB`` and
#: only the codec's rawmode says ``RGB;16B``, so the high byte would be dropped
#: and a correctly exported screenshot would read as almost black.
_WIDE_BITS = (";16", ";32")

#: Candidate source name: re-render the canvas with psd-tools instead of a picture.
#: It is the same word the render stage uses for that backend, deliberately: the
#: keyword selects that backend's screen render, and one vocabulary is easier to
#: keep correct than two.
PSD_TOOLS = "psd_tools"


@dataclass(frozen=True)
class Reference:
    """The document's own merged picture, as written to disk.

    ``mode`` is the mode of the written file, which is what a reader opens;
    ``source_mode`` is what the PSD stored.  They differ for a document with real
    transparency: the file is flattened onto white so that its bytes are the
    pixels :func:`compare` measures, and the original mode stays recorded instead
    of being lost.
    """

    file: str
    sha256: str
    size: tuple[int, int]
    mode: str
    source_mode: str
    source: str = REFERENCE_SOURCE

    def payload(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "file": self.file,
            "sha256": self.sha256,
            "size": list(self.size),
            "mode": self.mode,
            "source_mode": self.source_mode,
        }


@dataclass(frozen=True)
class Region:
    """One layer's box, in the coordinates of the screen crop.

    ``depth`` is the layer nesting depth (ancestor count), not the document depth:
    it breaks ties between boxes of equal area, and ``bbox`` is expected to be
    inside the crop already, because the attribution indexes an array with it and
    a negative coordinate would silently wrap instead of being clipped.
    """

    key: str
    name: str
    kind: str
    bbox: tuple[int, int, int, int]
    effects: tuple[str, ...] = ()
    depth: int = 0

    @property
    def area(self) -> int:
        x1, y1, x2, y2 = self.bbox
        return max(0, x2 - x1) * max(0, y2 - y1)

    @property
    def priority(self) -> tuple[int, int, str]:
        """Attribution order: smallest box, then deepest, then a stable name.

        "Group and its single child share one box" is the common case in a PSD,
        and it is exactly the case where area alone decides nothing: without the
        depth term the group wins and the layer that actually paints the pixels
        is reported as owning none of them.
        """
        return (self.area, -self.depth, self.key)


def preview_picture(psd: Any) -> Image.Image | None:
    """The merged picture Photoshop stored, or ``None`` when it stored none.

    ``topil()`` applies the document's ICC profile, so the result is sRGB --
    the same space a browser screenshot is in.  A document without a preview is
    not an error here: it is a fact the caller has to report.
    """
    if psd is None or not psd.has_preview():
        # A duck-typed document has no psd-tools object, so it has no merged
        # picture either; saying that is the same answer as "no preview".
        return None
    image = psd.topil()
    return None if image is None else image


def export_reference(
    psd: Any, directory: str | Path, *, picture: Image.Image | None = None
) -> Reference | None:
    """Write the merged picture into *directory* and describe it.

    The bytes written are :func:`_flatten` of the stored picture -- the same
    pixels :func:`compare` measures.  Exporting ``convert("RGB")`` instead would
    keep the colour of fully transparent pixels, so on a document with
    transparency the file and the comparison would disagree and
    ``Reference.sha256`` would name pixels that were never compared.
    """
    image = picture if picture is not None else preview_picture(psd)
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    path = target / REFERENCE_NAME
    if image is None:
        # A reference from an earlier document must not survive a run that has
        # none: the directory is an artifact, and a stale truth picture is the one
        # file a reader would trust without checking.
        path.unlink(missing_ok=True)
        return None
    # Rebuild from the array before encoding: psd-tools attaches the document's
    # ICC profile to the picture lazily, and saving it directly produces
    # different bytes on the first run (see LESSONS, 2026-10-27).
    pixels = _flatten(image)
    Image.fromarray(pixels).save(path, format="PNG", compress_level=PNG_COMPRESS_LEVEL)
    height, width = pixels.shape[:2]
    return Reference(
        file=REFERENCE_NAME,
        sha256=sha256_file(path),
        size=(width, height),
        mode="RGB",
        source_mode=image.mode,
    )


def psd_tools_screen(psd: Any) -> Image.Image:
    """Re-render the whole canvas with psd-tools, ignoring the stored merge."""
    return psd.composite(ignore_preview=True)


@dataclass(frozen=True)
class Candidate:
    """A picture of a product screen, judged before anyone compares it.

    ``sha256`` comes from the same bytes this record judged, not from a later read
    of the path: the report's numbers and its fingerprint have to describe one
    file, or a candidate swapped mid-run would be measured once and named another
    time.
    """

    size: tuple[int, int]
    mode: str
    problem: str | None
    sha256: str = ""


class CandidateUnreadable(ValueError):
    """The file is not a picture this tool can open, for a reason worth naming."""


def open_candidate(source: str | Path) -> tuple[Candidate, Image.Image]:
    """Judge and decode one candidate picture, in one read.

    One function rather than three because the steps share an ordering
    requirement that an API split makes easy to break:

    * the codec's rawmode (``RGB;16B``), the PPM maximum sample value and the
      *undecoded* header are the only evidence of a bit depth above 8 -- and
      ``load()`` discards them, so a caller that decodes first would silently see
      "no problem";
    * a truncated file only fails *during* ``load()``, which has to happen before
      anything is written;
    * the pixels that get compared must be the pixels that passed the check, so
      the decode result is returned instead of being redone by the caller.

    Raises :class:`CandidateUnreadable` for anything Pillow refuses, including the
    decompression-bomb guard, which is neither an ``OSError`` nor a ``ValueError``
    and would otherwise escape as a traceback.
    """
    try:
        # Read the bytes once, then work from them: the fingerprint the report
        # carries has to describe the pixels it measured, and re-reading the path
        # for a hash is the same bug one layer down.
        data = Path(source).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        opened = Image.open(BytesIO(data))
    except Image.DecompressionBombError as error:
        raise CandidateUnreadable(f"图片尺寸超出安全上限（{error}）") from error
    except Image.UnidentifiedImageError as error:
        # Pillow's message names the object it was handed, which is now a BytesIO
        # whose repr carries a memory address -- useless in a log or a ticket.
        raise CandidateUnreadable("不是可识别的图片格式") from error
    except OSError as error:
        raise CandidateUnreadable(str(error)) from error
    with opened:
        problem = _bit_depth_problem(opened)
        try:
            # Full decode: a PNG with a valid IHDR and a truncated IDAT passes
            # `open()` and fails only here.
            opened.load()
        except OSError as error:
            raise CandidateUnreadable(str(error)) from error
        candidate = Candidate(
            size=opened.size, mode=opened.mode, problem=problem, sha256=digest
        )
        return candidate, opened.copy()


def _carries_maxval(image: Image.Image) -> bool:
    """Whether this codec's numeric tile argument is a maximum sample value.

    Pillow reports every netpbm variant (P1-P6) as ``"PPM"``, so that one name is
    the whole reachable set; listing PGM/PBM/PAM would suggest coverage that does
    not exist.
    """
    return (getattr(image, "format", "") or "") == "PPM"


def _bit_depth_problem(image: Image.Image) -> str | None:
    """Why this picture cannot be compared meaningfully, judged before decoding."""
    if image.mode not in SUPPORTED_MODES:
        return f"颜色模式 {image.mode}"
    rawmode = ""
    wide = False
    for tile in getattr(image, "tile", None) or ():
        args = getattr(tile, "args", None)
        if isinstance(args, str):
            rawmode = rawmode or args
        elif isinstance(args, (tuple, list)):
            for item in args:
                if isinstance(item, str):
                    rawmode = rawmode or item
                elif isinstance(item, int) and item > 255 and _carries_maxval(image):
                    # The maxval position is a PPM/PGM/PBM convention
                    # (`('RGB', 65535)`).  Other codecs put geometry there -- a
                    # tiled TIFF carries the row stride, so 128px wide RGB reads
                    # 384 and an ordinary 8-bit file would be refused.
                    wide = True
    if wide:
        return "每通道超过 8 位（码流声明了大于 255 的最大样值）"
    if any(marker in rawmode for marker in _WIDE_BITS):
        return f"每通道超过 8 位（解码器 {rawmode}）"
    bits = _tiff_bits_per_sample(image)
    if bits is not None and bits > 8:
        # A planar TIFF keeps one plane per channel, so its tile args are
        # `('R', 0, 1)`, `('G', 0, 1)`, `('B', 0, 1)` -- no rawmode with `;16`, and
        # no numeric maxval either.  The bits-per-sample tag is the only evidence
        # left, and it is present exactly there.
        return f"每通道 {bits} 位（TIFF BitsPerSample）"
    return None


def _tiff_bits_per_sample(image: Image.Image) -> int | None:
    """The TIFF BitsPerSample tag, as one number, when the file has it."""
    tags = getattr(image, "tag_v2", None)
    if tags is None:
        return None
    try:
        value = tags.get(258)
    except (KeyError, TypeError, AttributeError):
        return None
    if isinstance(value, (tuple, list)):
        numbers = [item for item in value if isinstance(item, int)]
        return max(numbers) if numbers else None
    return value if isinstance(value, int) else None


def renderer_version() -> str:
    """The psd-tools version, so a re-render candidate can be tied to it.

    Without this the drift number of a ``psd_tools`` candidate is not reproducible:
    a renderer release that starts painting a style would move it.
    """
    from psd_tools import __version__ as version

    return str(version)


def crop_box(document: Any, screen: Any) -> tuple[int, int, int, int]:
    """The part of the canvas one screen occupies, clipped to the canvas."""
    width, height = document.size
    x1, y1, x2, y2 = screen.bbox
    return (max(0, x1), max(0, y1), min(width, x2), min(height, y2))


def screen_regions(document: Any, screen: Any) -> list[Region]:
    """Every painted layer box of *screen*, moved into the crop's coordinates.

    Three things are left out, and each one would otherwise claim pixels it does
    not paint in the merged picture:

    * layers outside this screen -- a box from a neighbouring screen that
      overflows into this crop would win its area;
    * layers hidden by an ancestor -- Photoshop keeps the child's own flag, so a
      layer inside a hidden group still reads ``visible`` while the merge has
      none of it;
    * layer boxes with no area.

    State layers (``@down``) are excluded the same way, by their ancestor's flag:
    Photoshop stores them hidden, so they are not in the merge and must not claim
    pixels.  A state layer that an artist left visible is painted in the merge, and
    then it legitimately owns its pixels -- there is no marker-based exclusion
    here, because the merged picture is the only truth this module consults.
    """
    x1, y1, x2, y2 = crop_box(document, screen)
    name = getattr(screen, "name", "")
    hidden = _hidden_subtrees(document)
    depths = _layer_depths(document)
    # A screen's own group is the one node a screen never tags itself: the walk
    # tags its *children*.  Without this, a dialog group overlapping the base
    # screen wins that whole area and its styled children never appear in the
    # base screen's report.
    foreign = {item.layer_uid for item in getattr(document, "screens", ()) if item.name != name}
    regions: list[Region] = []
    for node in document.nodes.values():
        if node.uid in hidden:
            continue
        if name and getattr(node, "screen", "") not in {"", name}:
            continue
        if node.uid in foreign:
            # Another screen's own group.  `_assign_screens` tags a screen's
            # *members*, never the group that is the screen itself, so that group
            # carries no tag and only its identity as another screen's root can
            # exclude it.  Screens come from the document's top level only
            # (`screens.identify` iterates the PSD's top-level layers), so screens
            # cannot nest and this cannot drop a node that belongs here.
            continue
        bx1, by1, bx2, by2 = (int(value) for value in node.bbox)
        left, top = max(bx1, x1), max(by1, y1)
        right, bottom = min(bx2, x2), min(by2, y2)
        if right <= left or bottom <= top:
            continue
        regions.append(
            Region(
                key=node.uid,
                name=node.name,
                kind=node.kind,
                bbox=(left - x1, top - y1, right - x1, bottom - y1),
                effects=tuple(node.effects),
                depth=depths.get(node.uid, 0),
            )
        )
    return regions


def _layer_depths(document: Any) -> dict[str, int]:
    """How many ancestors each node has.

    ``UiNode.depth`` is the *document* nesting depth (smart-object links), which
    is the same number for every layer of a plain screen; the attribution needs
    the layer nesting, so it is counted here instead of being guessed from that
    field.
    """
    nodes = document.nodes
    depths: dict[str, int] = {}
    for uid in nodes:
        seen: set[str] = set()
        current = getattr(nodes[uid], "parent", None)
        count = 0
        while current is not None and current not in seen and current in nodes:
            seen.add(current)
            count += 1
            current = getattr(nodes[current], "parent", None)
        depths[uid] = count
    return depths


def _hidden_subtrees(document: Any) -> set[str]:
    """Every uid that an ancestor hides, the hidden ancestor included.

    PSD stores the two flags independently: a layer inside a hidden group keeps
    ``visible=True``.  A per-node check therefore cannot answer "is this painted".
    The answer is memoised along the parent chain, so a deep tree stays linear-ish
    without depending on a child list that a caller may not have filled in.
    """
    nodes = document.nodes
    hidden: set[str] = set()

    def concealed(uid: str) -> bool:
        trail: list[str] = []
        current: str | None = uid
        answer = False
        while current is not None and current not in trail:
            # `current not in trail` is the cycle guard: a Document is usually
            # built by the reader and cannot loop, but this is a public helper and
            # a hand-built one that does would hang the process.
            if current in hidden:
                answer = True
                break
            node = nodes.get(current)
            if node is None:
                break
            trail.append(current)
            if not node.visible:
                answer = True
                break
            current = getattr(node, "parent", None)
        if answer:
            hidden.update(trail)
        return answer

    for uid in nodes:
        concealed(uid)
    return hidden


def _flatten(image: Image.Image) -> np.ndarray:
    """RGB pixels, with any alpha composited over white.

    A screenshot is compared as a viewer sees it; the stored merge of a document
    with transparency is compared the same way instead of dropping the channel,
    which would turn transparent pixels into whatever colour happened to sit
    underneath.
    """
    if image.mode in {"RGBA", "LA", "PA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        backdrop = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return np.asarray(Image.alpha_composite(backdrop, rgba).convert("RGB"), dtype=np.uint8)
    return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _delta(reference: Image.Image, candidate: Image.Image) -> np.ndarray:
    first = _flatten(reference)
    second = _flatten(candidate)
    if first.shape != second.shape:
        raise ValueError(
            f"候选图尺寸与界面不一致：界面 {first.shape[1]}x{first.shape[0]}，"
            f"候选 {second.shape[1]}x{second.shape[0]}；请按设计分辨率重新截图，不做缩放比对"
        )
    return np.abs(first.astype(np.int16) - second.astype(np.int16)).max(axis=2)


def _attribution(shape: tuple[int, int], regions: Iterable[Region]) -> tuple[np.ndarray, list[Region]]:
    """Map every pixel to the smallest region box that contains it, as an index.

    Smallest-area-first is what makes the attribution readable: without it the
    full-canvas background claims every difference on the screen.  Pixels outside
    every box keep ``-1``, which the report states instead of hiding.

    One int32 plane for the whole screen, not a boolean plane per region: the
    per-region form cost O(regions x pixels), which a 4K screen with a few hundred
    layers turns into gigabytes.
    """
    height, width = shape
    ordered = sorted(regions, key=lambda item: item.priority)
    index = np.full((height, width), -1, dtype=np.int32)
    for position, item in enumerate(ordered):
        x1, y1, x2, y2 = item.bbox
        if x2 <= x1 or y2 <= y1:
            continue
        window = index[y1:y2, x1:x2]
        window[window < 0] = position
    return index, ordered


def compare(
    reference: Image.Image,
    candidate: Image.Image,
    regions: Iterable[Region],
    *,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Count the differences between two pictures of one screen, by region."""
    if not 0 <= threshold <= 255:
        # The CLI validates its own flag, but this is a public function: a silent
        # out-of-range threshold would turn "compare strictly" into "compare never".
        raise ValueError(f"阈值必须在 0-255 之间：{threshold}")
    regions = list(regions)
    delta = _delta(reference, candidate)
    mask = delta > threshold
    differing = int(mask.sum())
    total = int(mask.size)
    index, ordered = _attribution(mask.shape, regions)
    # Three scatter passes over the label plane, never one plane per region: the
    # per-region form cost O(regions x pixels) in both time and memory, which a 4K
    # screen with a few hundred layers turns into seconds and gigabytes.
    flat = index.ravel()
    owned = flat >= 0
    assigned_counts = np.bincount(flat[owned], minlength=len(ordered))
    differing_counts = np.bincount(flat[mask.ravel() & owned], minlength=len(ordered))
    peaks = np.zeros(len(ordered), dtype=np.int32)
    np.maximum.at(peaks, flat[owned], delta.ravel()[owned])
    rows: list[dict[str, Any]] = []
    for position, item in enumerate(ordered):
        assigned = int(assigned_counts[position])
        count = int(differing_counts[position])
        rows.append(
            {
                "uid": item.key,
                "name": item.name,
                "kind": item.kind,
                "bbox": list(item.bbox),
                "effects": list(item.effects),
                "area": item.area,
                "assigned": assigned,
                "differing": count,
                # Two honest denominators: `ratio` is how much of what this layer
                # owns differs, `ratio_area` is how much of its own box differs.
                # They differ whenever a layer is overlapped by a smaller box.
                "ratio": count / assigned if assigned else 0.0,
                "ratio_area": count / item.area if item.area else 0.0,
                "max_delta": int(peaks[position]),
            }
        )
    rows.sort(key=lambda row: (-row["differing"], row["uid"]))
    return {
        "threshold": threshold,
        "deltas": [
            {"threshold": value, "differing": int((delta > value).sum()), "ratio": float((delta > value).mean())}
            for value in DELTAS
        ],
        "totals": {
            "pixels": total,
            "covered": int(assigned_counts.sum()),
            "differing": differing,
            "ratio": differing / total if total else 0.0,
            "unattributed": differing - int(differing_counts.sum()),
            "max_delta": int(delta.max()) if total else 0,
            "mean_delta": float(delta.mean()) if total else 0.0,
        },
        "regions": rows,
    }


def diff_map(reference: Image.Image, candidate: Image.Image, threshold: int) -> Image.Image:
    """The reference with every counted difference painted red.

    Encoding from the array keeps the PNG free of a source ICC profile and makes
    two runs byte-identical, the same rule the layer pictures follow.
    """
    first = _flatten(reference)
    delta = _delta(reference, candidate)
    marks = first.copy()
    marks[delta > threshold] = (255, 0, 0)
    return Image.fromarray(marks)


def summarize(report: Mapping[str, Any], *, screen: str) -> str:
    """One line for the CLI: how far the screen drifted and who carries it."""
    totals = report["totals"]
    carriers = [row for row in report["regions"] if row["differing"] > 0]
    worst = carriers[0] if carriers else None
    tail = (
        f"；差异最集中在「{worst['name']}」（{worst['ratio']:.1%}"
        + (f"，样式 {'、'.join(worst['effects'])}" if worst["effects"] else "")
        + "）"
        if worst
        else ""
    )
    return (
        f"界面 {screen}：整屏差异 {totals['ratio']:.2%}"
        f"（{totals['differing']}/{totals['pixels']} px，阈值 >{report['threshold']}，"
        f"{len(carriers)} 个节点承载差异{tail}）"
    )
