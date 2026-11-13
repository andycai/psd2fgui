"""Nine-slice detection: which border can be published, and on which axes.

A published border that is wrong is worse than no border: the three back ends
would stretch the asset into visible distortion, and nothing downstream can tell
that the numbers were invented (AC-6).  So the detector answers one question --
*is this image unchanged by the stretch the editor will perform?* -- and refuses
when it cannot prove the answer.

The geometry, stated once, because every rule below follows from it:

* a nine-slice stretch repeats the **middle** row band (vertical stretch) and the
  **middle** column band (horizontal stretch);
* therefore, for the middle column strip ``[left, width-right)``, **every row**
  must be one colour, or a horizontal stretch smears it;
* symmetrically, for the middle row strip ``[top, height-bottom)``, **every
  column** must be one colour;
* the four corner blocks are never stretched, so they may carry anything at all;
* a band that is uniform *along* its own stretch direction is safe, and a colour
  change *across* it is harmless -- that is why a vertical gradient in a
  vertically-stretched side band is fine while the same gradient in a
  horizontally-stretched top band is not.

Two consequences drove a rewrite of this module (measured 2026-11-09):

* the previous rule asked whether a whole *row* is a single colour.  A framed
  plate's rows never are -- the two corner columns differ from the middle -- so
  ``面板 #9``, a real nine-slice plate with solid bands, was rejected as
  ``degenerate_band``.  Rows are now tested only inside the middle strip.
* the previous rule rejected a plate whose corners were flat.  A square-cornered
  plate is a perfectly good nine-slice asset, and rejecting it cost real assets.
  What actually disqualifies an image is having *nothing* but the middle colour
  anywhere around it, which is the check that replaced it.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

#: Per-channel tolerance, in 0-255 levels.  A re-export or a sub-pixel placement
#: moves a channel by one or two levels without changing the design, and the
#: images this runs on are screenshots of that process.  Exact equality was
#: measured to be too strict: `Shared.psb`'s button differs from its own
#: composite by one level on 489 pixels.
TOLERANCE = 2

#: Minimum confidence for a published border.  Confidence is one minus the widest
#: border share, so this lets a border claim at most 40% of its dimension.
NINESLICE_CONFIDENCE_THRESHOLD = 0.6

#: The stretchable middle must be at least this many pixels along each axis.
MINIMUM_MIDDLE = 2

#: How many candidate borders to weigh per axis.  Candidates are the distinct
#: runs a row (or column) exposes; a real asset exposes a handful, and the cap
#: keeps an adversarial image from turning the search quadratic.
CANDIDATE_LIMIT = 6

REASON_NO_CONSTANT_BAND = "no_constant_band"
REASON_DEGENERATE_BAND = "degenerate_band"
REASON_BORDER_TOO_WIDE = "border_too_wide"
REASON_EDGE_NOT_UNIFORM = "edge_not_uniform"
REASON_LOW_CONFIDENCE = "low_confidence"

#: Every reason a resource may be refused a border, for audit and for tests.
REASONS = (
    REASON_NO_CONSTANT_BAND,
    REASON_DEGENERATE_BAND,
    REASON_BORDER_TOO_WIDE,
    REASON_EDGE_NOT_UNIFORM,
    REASON_LOW_CONFIDENCE,
)

FLOAT_DIGITS = 4

HORIZONTAL = "horizontal"
VERTICAL = "vertical"


@dataclass(frozen=True)
class Detection:
    """The verdict for one image, whether or not a border was published.

    Confidence is None when the image was refused before any score was computed,
    so "never measured" cannot be mistaken for "measured as zero" in the record.

    *axes* names the stretch directions the border is safe for.  A two-axis
    verdict has both; a single-axis verdict has one and a zero inset on the other
    axis, which is how the border says "do not resize me along that axis".
    """

    stretchable: bool
    border: tuple[int, int, int, int] | None
    confidence: float | None
    reason: str | None
    axes: tuple[str, ...] = ()


def _uniform(value: float) -> float:
    """Round to the precision the writer keeps, so memory matches the artifact."""
    return round(float(value), FLOAT_DIGITS) + 0.0


def _rejected(reason: str, confidence: float | None = None) -> Detection:
    return Detection(
        stretchable=False, border=None, confidence=confidence, reason=reason, axes=()
    )


def _mask(image: np.ndarray) -> np.ndarray:
    """The image as int32, with fully transparent pixels collapsed to one value.

    Two fully transparent pixels are interchangeable whatever their colour
    channels happen to hold -- Photoshop keeps stale colour under zero alpha --
    so treating them as different would refuse assets over information no
    renderer can see.
    """
    values = image.astype(np.int32)
    transparent = values[..., 3] == 0
    values[transparent] = -1
    return values


def _strip_uniform(values: np.ndarray, axis: int) -> bool:
    """Whether every line perpendicular to *axis* in *values* is one colour."""
    if values.size == 0:
        return False
    return bool((values.max(axis=axis) - values.min(axis=axis) <= TOLERANCE).all())


def _whole_lines(values: np.ndarray) -> tuple[set[tuple[int, int]], int]:
    """Borders implied by the longest run of *entirely uniform* lines.

    This is the signal the previous detector used, and it is still the right one
    for a "cross" plate: a plate whose middle band spans the full width exposes
    rows that are uniform from edge to edge.  It is kept alongside the interior
    signal because each one is blind to what the other sees.
    """
    height, width = values.shape[:2]
    if height == 0 or width == 0:
        return {(0, 0)}, 0
    flat = (values.max(axis=1) - values.min(axis=1) <= TOLERANCE).all(axis=-1)
    best_start = best_length = current_start = 0
    current_length = 0
    for index, flag in enumerate([*flat.tolist(), False]):
        if flag:
            if current_length == 0:
                current_start = index
            current_length += 1
        else:
            if current_length > best_length:
                best_start, best_length = current_start, current_length
            current_length = 0
    if best_length == 0:
        return set(), 0
    return {(best_start, height - 1 - (best_start + best_length - 1))}, best_length


def _interior_runs(values: np.ndarray) -> tuple[Counter[tuple[int, int]], int]:
    """Borders implied by the longest uniform run *inside* each line.

    A framed plate's rows are never uniform from edge to edge -- the two corner
    columns differ from the middle -- so the whole-line signal cannot see them.
    Vectorised: a line-by-line Python scan over a 1920x1080 document measured 15 s
    for 43 images, and this runs on every pixel layer of every build.
    """
    height, width = values.shape[:2]
    if width < 2 or height == 0:
        return set(), 0
    adjacent = np.abs(values[:, 1:] - values[:, :-1]).max(axis=-1) <= TOLERANCE
    breaks = ~adjacent
    index = np.arange(width - 1)[None, :]
    # The last break at or before j; a run ending at pixel j+1 starts after it.
    last_break = np.maximum.accumulate(np.where(breaks, index, -1), axis=1)
    lengths = np.where(adjacent, index - last_break + 1, 1)
    best = lengths.argmax(axis=1)
    span = lengths[np.arange(height), best]
    ends = best + 1
    starts = ends - span + 1
    found: Counter[tuple[int, int]] = Counter()
    for start, end, length in zip(
        starts.tolist(), ends.tolist(), span.tolist(), strict=True
    ):
        if length >= MINIMUM_MIDDLE:
            found[(int(start), int(width - 1 - end))] += 1
    longest = int(span.max()) if span.size else 0
    return found, longest


def _candidates(values: np.ndarray) -> tuple[list[tuple[int, int]], int]:
    """Every (leading, trailing) hypothesis for one axis, plus its longest run.

    Both signals are needed and neither is authoritative: the whole-line one
    names a cross-shaped plate's border, the interior one names a framed plate's.
    Validation decides which hypothesis is real, so collecting more of them costs
    nothing but a few comparisons.
    """
    interior, interior_run = _interior_runs(values)
    counts: Counter[tuple[int, int]] = Counter(interior)
    counts[(0, 0)] += 1
    whole_run = 0
    # Ordered by how many lines agree, then narrowest: the real border is the run
    # every middle line repeats, while a wrong hypothesis appears on one or two
    # lines only.  Ordering by narrowness alone dropped the true border of a
    # 450x341 plate -- its inset is 10, and six narrower wrong hypotheses filled
    # the candidate list before it (measured 2026-11-09).
    merged = sorted(counts, key=lambda pair: (-counts[pair], pair[0] + pair[1], pair))
    # Support alone is not enough to rank the *widest* frame: on a rounded button
    # filled with a gradient only the two lines that touch the corner circle are
    # narrower than the shape, so the corner radius is proposed twice while six
    # inner frames are proposed more often, and the cap cut the true border off.
    # Whatever is cut, the widest pair stays: the search validates every
    # candidate, so keeping one more costs two reductions and nothing else.
    widest = max(counts, key=lambda pair: (pair[0] + pair[1], pair[0]))
    if widest not in merged[:CANDIDATE_LIMIT]:
        merged = merged[: CANDIDATE_LIMIT - 1] + [widest]
    return merged[:CANDIDATE_LIMIT], max(whole_run, interior_run)


def _band_candidates(values: np.ndarray) -> tuple[list[tuple[int, int]], int]:
    """The (top, bottom) hypotheses, from the lines that are uniform end to end.

    This is a *different axis* from :func:`_candidates` and must not be merged
    with it: a row that is uniform from edge to edge is telling us where the
    horizontal *band* starts and ends, which is the vertical border.  Merging the
    two lists put a cross-shaped plate's `(top, bottom)` into its `(left, right)`
    and made every such plate look like it had a 45% frame.
    """
    flat = (
        (values.max(axis=1) - values.min(axis=1) <= TOLERANCE).all(axis=-1)
        if values.size
        else np.zeros(0, dtype=bool)
    )
    height = values.shape[0]
    best_start = best_length = current_start = current_length = 0
    for index, flag in enumerate([*flat.tolist(), False]):
        if flag:
            if current_length == 0:
                current_start = index
            current_length += 1
        else:
            if current_length > best_length:
                best_start, best_length = current_start, current_length
            current_length = 0
    found: list[tuple[int, int]] = [(0, 0)]
    if best_length > 0:
        # Proposed even when shorter than MINIMUM_MIDDLE: the search refuses it as
        # `degenerate_band`, and that refusal is the honest name for a plate whose
        # band is one row tall.  Dropping it here let a spurious candidate win the
        # attribution and report `low_confidence` instead (measured).
        found.append((best_start, height - 1 - (best_start + best_length - 1)))
    return found, best_length


def _merge(
    primary: list[tuple[int, int]], extra: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Union of both lists, keeping every *extra* pair.

    The cap is applied to *primary* before merging, never after: appending and
    then truncating dropped the end-to-end band hypothesis exactly when the
    interior list was already full, which silently removed the real border of a
    450x341 plate (measured -- the plate has six narrower spurious runs, so
    `(10, 10)` was the seventh entry and got cut).
    """
    merged = list(primary)[:CANDIDATE_LIMIT]
    seen = set(merged)
    for pair in extra:
        if pair not in seen:
            seen.add(pair)
            merged.append(pair)
    return merged[: CANDIDATE_LIMIT + len(extra)]


def _middle_colour(values: np.ndarray, border: tuple[int, int, int, int]) -> int | None:
    """One representative value of the middle block, or None when it is empty."""
    left, bottom, right, top = border
    height, width = values.shape[:2]
    middle = values[top : height - bottom, left : width - right]
    if middle.size == 0:
        return None
    flat = middle.reshape(-1)
    counts = np.bincount(flat - flat.min())
    return int(flat.min() + counts.argmax())


def _has_detail(values: np.ndarray, border: tuple[int, int, int, int], centre: int | None) -> bool:
    """Whether any block around the middle differs from it.

    This replaces the old "flat corner means not a slice" rule.  A flat corner is
    a shape worth keeping, so it cannot be a refusal; what disqualifies an image
    is having nothing but the middle colour anywhere around it -- a solid field
    with a border drawn around it is not a slice, it is a coloured rectangle.
    """
    left, bottom, right, top = border
    height, width = values.shape[:2]
    blocks = [
        values[top : height - bottom, :left],
        values[top : height - bottom, width - right :],
        values[:top, left : width - right],
        values[height - bottom :, left : width - right],
        values[:top, :left],
        values[:top, width - right :],
        values[height - bottom :, :left],
        values[height - bottom :, width - right :],
    ]
    for block in blocks:
        if block.size == 0:
            continue
        if centre is None:
            return True
        if int(np.abs(block - centre).max()) > TOLERANCE:
            return True
    return False


def _fits(values: np.ndarray, border: tuple[int, int, int, int]) -> tuple[bool, bool]:
    """Whether *border* is safe for a horizontal and for a vertical stretch.

    Horizontal is safe when every row of the middle column strip is one colour;
    vertical when every column of the middle row strip is one.  Together they
    imply the middle block itself is uniform.  Bands carry gradient *across*
    their own direction without any effect on these tests, which is the whole
    point: a vertical gradient in a side band survives a vertical stretch.
    """
    left, bottom, right, top = border
    height, width = values.shape[:2]
    middle_columns = values[:, left : width - right]
    middle_rows = values[top : height - bottom, :]
    horizontal = _strip_uniform(middle_columns, 1)
    vertical = _strip_uniform(middle_rows, 0)
    return horizontal, vertical


def _score(values: np.ndarray, border: tuple[int, int, int, int]) -> float:
    """One minus the widest border share, as the record keeps it."""
    left, bottom, right, top = border
    height, width = values.shape[:2]
    return _uniform(1.0 - max(left / width, right / width, top / height, bottom / height))


def _too_wide(values: np.ndarray, border: tuple[int, int, int, int]) -> bool:
    left, bottom, right, top = border
    height, width = values.shape[:2]
    return (
        left > width // 2
        or right > width // 2
        or top > height // 2
        or bottom > height // 2
    )


def _remember(closest: dict[str, tuple[int, int]], reason: str, total: int) -> bool:
    """Keep the widest candidate seen for *reason*, not the last one seen.

    Last-wins was a defect: the candidate order is by frequency then width, so
    the final candidate for a reason was arbitrary and a 29-pixel frame could be
    reported from a 19-pixel one (measured on a plate whose middle is one row
    tall).
    """
    current = closest.get(reason)
    if current is None or total > current[0]:
        closest[reason] = (total, 0)
        return True
    return False


def _search_two_axis(
    values: np.ndarray,
    horizontal_pairs: list[tuple[int, int]],
    vertical_pairs: list[tuple[int, int]],
    *,
    horizontal_only: bool = False,
    vertical_only: bool = False,
) -> tuple[
    tuple[int, int, int, int] | None, set[str], dict[str, tuple[int, int]], dict[str, float]
]:
    """The narrowest safe border plus every reason a candidate was turned down.

    The reasons are collected rather than short-circuited so the caller can name
    the *most specific* thing wrong with the image.  "No constant band" and "a
    band changes along the stretch" both end in a refusal, but they ask the
    artist to do different things, so they cannot share one message.
    """
    height, width = values.shape[:2]
    best: tuple[int, int, int, int] | None = None
    best_width = 0
    reasons: set[str] = set()
    # Reasons are attributed to the *widest* candidate that was otherwise sound,
    # and the key is that candidate's total border width.  Widest, not narrowest:
    # a narrow hypothesis can be spurious in a way the tests cannot see (a 20px
    # plate offers `(1, 11)` and `(9, 9)`, both uniform), while the widest sound
    # frame is the conservative reading of where the artwork stops.  Measured:
    # this reports `low_confidence` for a 45%-wide plate and `border_too_wide` for
    # one whose only flat band starts past halfway -- the two answers the artist
    # needs to tell apart.
    closest: dict[str, tuple[int, int]] = {}
    weak: dict[str, float] = {}
    for left, right in horizontal_pairs:
        for top, bottom in vertical_pairs:
            if horizontal_only:
                top = bottom = 0
            elif vertical_only:
                left = right = 0
            border = (left, bottom, right, top)
            if border == (0, 0, 0, 0):
                reasons.add(REASON_DEGENERATE_BAND)
                continue
            if width - left - right < MINIMUM_MIDDLE or height - top - bottom < MINIMUM_MIDDLE:
                # Deeper than a width refusal on purpose: "your frame leaves no
                # room to stretch" describes the frame itself, so it outranks both
                # "too wide" and "not confident" as the thing to fix first.
                reasons.add(REASON_DEGENERATE_BAND)
                total = left + right + top + bottom
                _remember(closest, REASON_DEGENERATE_BAND, total)
                continue
            # Reported before the uniformity tests: a frame wider than half its
            # dimension breaks the promise independently of whether its bands
            # happen to be uniform, and folding it into "edge not uniform" would
            # send the artist looking at the wrong thing.
            horizontal, vertical = _fits(values, border)
            if _too_wide(values, border):
                reasons.add(REASON_BORDER_TOO_WIDE)
                # A frame that is geometrically sound and merely too wide is the
                # most actionable finding of all: the asset *would* slice if the
                # frame were narrower.  It therefore outranks every other reason,
                # including a narrower hypothesis rejected for confidence.
                if horizontal_only or vertical_only:
                    sound = horizontal or vertical
                else:
                    sound = horizontal and vertical
                total = left + right + top + bottom
                if sound and _has_detail(values, border, _middle_colour(values, border)):
                    _remember(closest, REASON_BORDER_TOO_WIDE, total)
                continue
            if horizontal_only and not horizontal:
                reasons.add(REASON_EDGE_NOT_UNIFORM)
                continue
            if vertical_only and not vertical:
                reasons.add(REASON_EDGE_NOT_UNIFORM)
                continue
            if not horizontal_only and not vertical_only and not (horizontal and vertical):
                reasons.add(REASON_EDGE_NOT_UNIFORM)
                continue
            if _score(values, border) < NINESLICE_CONFIDENCE_THRESHOLD:
                # Judged here rather than after the search so the reason this
                # candidate was refused is weighed with the others.
                reasons.add(REASON_LOW_CONFIDENCE)
                total = left + right + top + bottom
                if _remember(closest, REASON_LOW_CONFIDENCE, total):
                    weak[REASON_LOW_CONFIDENCE] = _score(values, border)
                continue
            centre = _middle_colour(values, border)
            if not _has_detail(values, border, centre):
                reasons.add(REASON_DEGENERATE_BAND)
                continue
            total = left + right + top + bottom
            if best is None or total < best_width:
                best, best_width = border, total
    return best, reasons, closest, weak


#: Which refusal to report when several applied.  Most specific first: a border
#: that was *found* but is too wide is a different instruction to the artist than
#: "nothing here is uniform enough to be a band".
_REASON_PRIORITY = (
    REASON_BORDER_TOO_WIDE,
    REASON_LOW_CONFIDENCE,
    REASON_DEGENERATE_BAND,
    REASON_EDGE_NOT_UNIFORM,
    REASON_NO_CONSTANT_BAND,
)


def _worst(reasons: set[str], closest: dict[str, tuple[int, int]] | None = None) -> str:
    """The refusal that explains the most plausible rejected candidate.

    Ties fall back to :data:`_REASON_PRIORITY`, which puts the most specific
    instruction first: a frame that is too wide tells the artist something
    different from "nothing here is uniform enough to be a band".
    """
    if closest:
        ranked = sorted(
            closest.items(),
            key=lambda item: (-item[1][0], _REASON_PRIORITY.index(item[0])),
        )
        if ranked:
            return ranked[0][0]
    for reason in _REASON_PRIORITY:
        if reason in reasons:
            return reason
    return REASON_NO_CONSTANT_BAND


def detect(image: np.ndarray, *, allow_single_axis: bool = False) -> Detection:
    """Decide whether *image* is a nine-slice asset and where its borders are.

    *allow_single_axis* permits publishing a border that is safe for one stretch
    direction only, with a zero inset on the other.  That is a smaller promise
    than "resize me freely" and it is opt-in, because the caller has to know the
    asset will not be resized along the axis it gave up.
    """
    height, width = image.shape[:2]
    if 0 in (height, width):
        # A zero-area image has no lines to be constant, and numpy's reductions
        # have no identity to fall back on, so the first reduction raises rather
        # than returning.  An empty layer contributes such a bitmap.
        return _rejected(REASON_DEGENERATE_BAND)
    values = _mask(image)
    transposed = values.transpose(1, 0, 2)
    horizontal_pairs, horizontal_run = _candidates(values)
    vertical_pairs, vertical_run = _candidates(transposed)
    # The end-to-end uniform lines answer the *other* axis, so each list is
    # merged with the one computed from the transposed image.
    horizontal_pairs = _merge(horizontal_pairs, _band_candidates(transposed)[0])
    vertical_pairs = _merge(vertical_pairs, _band_candidates(values)[0])
    if max(horizontal_run, vertical_run) < MINIMUM_MIDDLE:
        # Not one row or column repeats a value: there is no band at all.
        return _rejected(REASON_NO_CONSTANT_BAND)

    border, reasons, closest, weak = _search_two_axis(
        values, horizontal_pairs, vertical_pairs
    )
    if border is not None:
        confidence = _score(values, border)
        return Detection(
            stretchable=True,
            border=border,
            confidence=confidence,
            reason=None,
            axes=(HORIZONTAL, VERTICAL),
        )

    if allow_single_axis:
        for axes, horizontal_only, vertical_only in (
            ((HORIZONTAL,), True, False),
            ((VERTICAL,), False, True),
        ):
            rail, rail_reasons, rail_closest, rail_weak = _search_two_axis(
                values,
                horizontal_pairs,
                vertical_pairs,
                horizontal_only=horizontal_only,
                vertical_only=vertical_only,
            )
            if rail is None:
                reasons |= rail_reasons
                for reason, scored in rail_closest.items():
                    current = closest.get(reason)
                    if current is None or scored[0] > current[0]:
                        closest[reason] = scored
                weak.update(rail_weak)
                continue
            confidence = _score(values, rail)
            return Detection(
                stretchable=True,
                border=rail,
                confidence=confidence,
                reason=None,
                axes=axes,
            )
    chosen = _worst(reasons, closest)
    return _rejected(chosen, weak.get(chosen))
