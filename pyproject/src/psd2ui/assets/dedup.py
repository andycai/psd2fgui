"""Resource identity and usage separation (design D-1/D-3/D-4, contract 2/3).

Identity is decided in three widening steps: pixels first, then the nine-slice
fingerprint, then -- only when asked -- perceptual similarity.  The first two are
proofs of equality; the last is an opinion, which is why it is labelled as such.

Nothing here reads a layer name, so the result is identical in both classification
modes (design D-3).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from psd2ui.assets import nineslice, phash
from psd2ui.assets.export import IMAGE_DIRNAME, Source

PIXEL_BASIS = "pixel_identical"
FINGERPRINT_BASIS = "nine_slice_fingerprint"
PHASH_BASIS = "phash"

NINE_SLICE_MODE = "nine_slice"
SIMPLE_MODE = "simple"

#: Resources are named after their *content*, not their position.
#:
#: They used to be numbered by discovery order (``r000001``, ``r000002``, ...).
#: A sequence number is not an identity: inserting one picture at the top of a
#: layer stack renumbers every resource below it -- measured: adding a single new
#: layer changed the id of 3 of 3 existing resources, and 3 of 3 is the general
#: case, not the worst case.  Every consumer keys off these ids (the PNG file
#: names, Unity sprite assets and their GUIDs, FairyGUI resource ids), so the drift
#: rewrites every asset in every product on an edit that touched none of them.
#:
#: The identity is the digest that already decides *what a resource is*: the pixel
#: digest for a picture, and the digest of the group's identity key for everything
#: merged into it.  Same picture, same id, wherever it sits in the tree.
RESOURCE_ID_PREFIX = "r"
RESOURCE_ID_LENGTH = 8

FLOAT_DIGITS = 4


@dataclass(frozen=True)
class Resource:
    """The one source image representing an identity, plus its slice verdict."""

    file: str
    size: tuple[int, int]
    border: tuple[int, int, int, int] | None
    stretchable: bool
    confidence: float | None
    fallback_reason: str | None = None


@dataclass(frozen=True)
class Usage:
    """One node's claim on a resource, at that node's own target size."""

    node: str
    resource: str
    target_bbox: tuple[int, int, int, int]
    stretch_mode: str


@dataclass(frozen=True)
class Group:
    """Why a set of nodes counts as one resource, spelled out for audit."""

    resource: str
    members: tuple[str, ...]
    basis: str
    evidence: dict[str, Any]


@dataclass(frozen=True)
class Plan:
    """The whole decision: what to export, why it merged, and who uses it."""

    resources: dict[str, Resource]
    groups: tuple[Group, ...]
    usages: tuple[Usage, ...]
    images: dict[str, np.ndarray]
    stats: dict[str, int]


def pixel_digest(image: np.ndarray) -> str:
    """Content hash of *image*, with the shape folded in so sizes cannot collide."""
    digest = hashlib.sha256()
    digest.update(f"{image.shape}".encode("ascii"))
    digest.update(np.ascontiguousarray(image).tobytes())
    return digest.hexdigest()


def _hash(*chunks: bytes) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def _framed(blocks: Sequence[np.ndarray]) -> bytes:
    """Concatenate *blocks*, each prefixed by its own shape.

    Without the framing, two different borders could produce the same byte string:
    the blocks are concatenated with nothing between them, so a different split of
    the same total length could alias onto an identical input.  The shape prefix
    also means the border is carried by the framing itself, because the corner
    block shapes are exactly the border widths.
    """
    frames = [f"{block.shape}".encode("ascii") for block in blocks]
    return b"".join(frame + np.ascontiguousarray(block).tobytes() for frame, block in zip(frames, blocks))


def _corner_bytes(image: np.ndarray, border: tuple[int, int, int, int]) -> bytes:
    """The four corner blocks at their absolute pixel sizes."""
    left, bottom, right, top = border
    height, width = image.shape[:2]
    return _framed(
        (
            image[:top, :left],
            image[:top, width - right :],
            image[height - bottom :, :left],
            image[height - bottom :, width - right :],
        )
    )


def _edge_bytes(image: np.ndarray, border: tuple[int, int, int, int]) -> bytes:
    """Each edge band sampled only where it meets the corners.

    The middle of a band is the part that gets repeated, so reading it would make
    the fingerprint depend on how far the asset happened to be stretched.  Only the
    two corner-adjacent slices per band survive stretching, so only those are read.
    """
    left, bottom, right, top = border
    height, width = image.shape[:2]
    return _framed(
        (
            image[:top, left : left + 1],
            image[:top, width - right - 1 : width - right],
            image[height - bottom :, left : left + 1],
            image[height - bottom :, width - right - 1 : width - right],
            image[top : top + 1, :left],
            image[top : top + 1, width - right :],
            image[height - bottom - 1 : height - bottom, :left],
            image[height - bottom - 1 : height - bottom, width - right :],
        )
    )


def fingerprint_evidence(image: np.ndarray, detection: nineslice.Detection) -> dict[str, Any]:
    """The readable form of a fingerprint, for the dedup record (AC-3)."""
    border = detection.border
    if border is None:
        raise ValueError("a resource without a border has no fingerprint evidence")
    left, bottom, right, top = border
    height, width = image.shape[:2]
    return {
        "corner_hash": _hash(_corner_bytes(image, border)),
        "edge_hash": _hash(_edge_bytes(image, border)),
        "border": list(border),
        "border_ratio": [
            round(left / width, FLOAT_DIGITS),
            round(bottom / height, FLOAT_DIGITS),
            round(right / width, FLOAT_DIGITS),
            round(top / height, FLOAT_DIGITS),
        ],
    }


def fingerprint(image: np.ndarray, detection: nineslice.Detection) -> str | None:
    """The stretch-invariant identity of a nine-slice asset, or None.

    Two images share a fingerprint when their corners and their corner-adjacent
    edges are byte-identical and their borders match in absolute pixels.  That is
    equality of structure, not similarity of appearance: a resource differing only
    in colour keeps its own fingerprint and therefore its own PNG.
    """
    if not detection.stretchable or detection.border is None:
        return None
    border = detection.border
    # The border needs no separate term: _framed() prefixes every block with its
    # shape, and the corner shapes are the border widths.
    return _hash(
        b"psd2ui.nineslice/1",
        _corner_bytes(image, border),
        _edge_bytes(image, border),
    )


def stretch(image: np.ndarray, height: int) -> np.ndarray:
    """Rebuild *image* at *height* by repeating its stretchable middle band.

    This is the transformation the fingerprint has to survive, so the tests use it
    to prove the invariance rather than merely assert it.
    """
    detection = nineslice.detect(image)
    if not detection.stretchable or detection.border is None:
        raise ValueError("only a nine-slice asset can be stretched")
    _, bottom, _, top = detection.border
    if height < top + bottom + 1:
        raise ValueError(f"a height of {height} cannot hold borders {top} and {bottom}")
    rows = np.concatenate(
        [
            np.arange(0, top),
            np.repeat(top, height - top - bottom),
            np.arange(image.shape[0] - bottom, image.shape[0]),
        ]
    )
    return image[rows]


def _pixel_evidence(source: Source, digest: str) -> dict[str, Any]:
    return {
        "content_sha256": digest,
        "pixels": source.pixels,
        "size": list(source.size),
    }


@dataclass
class _Index:
    """The identities discovered so far, each keyed the way it was found."""

    pixel: dict[str, str] = field(default_factory=dict)
    fingerprint: dict[str, str] = field(default_factory=dict)
    representatives: dict[str, np.ndarray] = field(default_factory=dict)


def _match(
    source: Source,
    index: _Index,
    digest: str,
    nine_slice: str | None,
    *,
    enable_phash: bool,
    threshold: float,
) -> tuple[str, str, dict[str, Any]] | None:
    """Find an existing identity for *source*, or report that it is a new one.

    The caller has already computed *digest* and *nine_slice* to register this
    source, so they are passed in rather than hashed a second time.
    """
    if digest in index.pixel:
        return index.pixel[digest], PIXEL_BASIS, _pixel_evidence(source, digest)

    if nine_slice is not None and nine_slice in index.fingerprint:
        return (
            index.fingerprint[nine_slice],
            FINGERPRINT_BASIS,
            fingerprint_evidence(source.image, source.detection),
        )

    if enable_phash:
        # The best match wins rather than the first one scanned, so the recorded
        # similarity describes the closest pair and not the luckiest iteration order.
        best: tuple[str, float] | None = None
        for resource, representative in index.representatives.items():
            score = phash.similarity(source.image, representative)
            if score >= threshold and (best is None or score > best[1]):
                best = (resource, score)
        if best is not None:
            resource, score = best
            return resource, PHASH_BASIS, {
                "phash": phash.digest(source.image),
                "reference_phash": phash.digest(index.representatives[resource]),
                "similarity": score,
            }
    return None


#: From the least to the most conclusive evidence, used to label a merged group.
_BASIS_ORDER = (PHASH_BASIS, FINGERPRINT_BASIS, PIXEL_BASIS)


def _weakest_basis(merges: Sequence[tuple[str, dict[str, Any]]]) -> str:
    """The least conclusive evidence that any member of the group relied on.

    A group is only as trustworthy as its weakest link: if one member had to be
    matched by similarity, calling the whole group pixel-identical would overstate
    what was actually proven (AC-3).
    """
    used = {basis for basis, _ in merges}
    return next(basis for basis in _BASIS_ORDER if basis in used)


def _weakest_evidence(merges: Sequence[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """The evidence behind the weakest link in the group."""
    weakest = _weakest_basis(merges)
    return next(evidence for basis, evidence in merges if basis == weakest)


def _identity_digest(basis: str, key: str) -> str:
    """The stable digest a resource's id is derived from.

    The basis is part of the digest so that a pixel-equal image and a
    fingerprint-equal one can never claim the same id, even if a key were ever
    reused between the two schemes.
    """
    return hashlib.sha256(f"{basis}:{key}".encode()).hexdigest()


def _assign_ids(identities: Mapping[str, str]) -> dict[str, str]:
    """Provisional id to content-derived id, deterministically.

    Ordered by digest rather than by discovery, so the answer does not depend on
    the order the sources arrived in.  Two distinct resources whose digests share
    a prefix are separated by taking one more hex digit; because the order is by
    digest, which resource gets the longer id is a property of the content, not of
    the traversal.
    """
    assigned: dict[str, str] = {}
    used: set[str] = set()
    for provisional, digest in sorted(identities.items(), key=lambda item: item[1]):
        width = RESOURCE_ID_LENGTH
        while True:
            candidate = RESOURCE_ID_PREFIX + digest[:width]
            if candidate not in used:
                break
            width += 1
            if width > len(digest):
                raise ValueError(
                    f"resource ids {RESOURCE_ID_PREFIX}{digest[:RESOURCE_ID_LENGTH]} "
                    "cannot be told apart even at full digest width"
                )
        used.add(candidate)
        assigned[provisional] = candidate
    return assigned


def plan(
    sources: Sequence[Source],
    *,
    enable_phash: bool = False,
    phash_threshold: float = phash.PHASH_DEFAULT_THRESHOLD,
) -> Plan:
    """Assign every source to a resource, keeping one image per identity."""
    index = _Index()
    resources: dict[str, Resource] = {}
    images: dict[str, np.ndarray] = {}
    members: dict[str, list[str]] = {}
    canonical: dict[str, Source] = {}
    merged: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    claims: list[tuple[str, str, tuple[int, int, int, int]]] = []
    identities: dict[str, str] = {}

    for source in sources:
        node_digest = pixel_digest(source.image)
        nine_slice = fingerprint(source.image, source.detection)
        matched = _match(
            source, index, node_digest, nine_slice,
            enable_phash=enable_phash, threshold=phash_threshold,
        )
        if matched is None:
            # A provisional name; the real one is derived from content once every
            # group is known (see _assign_ids).
            resource = f"#{len(canonical) + 1}"
            identities[resource] = _identity_digest(PIXEL_BASIS, node_digest)
            members[resource] = []
            canonical[resource] = source
            merged[resource] = [(PIXEL_BASIS, _pixel_evidence(source, node_digest))]
            index.representatives[resource] = source.image
        else:
            resource, group_basis, group_evidence = matched
            merged[resource].append((group_basis, group_evidence))
            if source.pixels < canonical[resource].pixels:
                canonical[resource] = source

        # Every source registers under every key it can be recognised by, so a
        # later twin is matched by the strongest evidence available rather than by
        # whichever key happened to be stored first.
        index.pixel.setdefault(node_digest, resource)
        if nine_slice is not None:
            index.fingerprint.setdefault(nine_slice, resource)
        members[resource].append(source.node)
        claims.append((source.node, resource, source.bbox))

    # Every group is known, so the positions can be replaced by identities.
    renamed = _assign_ids(identities)

    for provisional, source in canonical.items():
        resource = renamed[provisional]
        detection = source.detection
        resources[resource] = Resource(
            file=f"{IMAGE_DIRNAME}/{resource}.png",
            size=source.size,
            border=detection.border,
            stretchable=detection.stretchable,
            confidence=detection.confidence,
            fallback_reason=None if detection.stretchable else detection.reason,
        )
        images[resource] = source.image
        members[resource] = members.pop(provisional)
        merged[resource] = merged.pop(provisional)

    # The stretch mode describes the exported source image rather than the node, so
    # it is only known once the canonical member is chosen.  A merged node must not
    # claim a mode that contradicts the record it points at.
    usages = tuple(
        Usage(
            node=node,
            resource=resource,
            target_bbox=bbox,
            stretch_mode=(
                NINE_SLICE_MODE if resources[resource].stretchable else SIMPLE_MODE
            ),
        )
        for node, provisional, bbox in claims
        for resource in (renamed[provisional],)
    )

    groups = tuple(
        Group(
            resource=resource,
            members=tuple(sorted(members[resource])),
            basis=_weakest_basis(merged[resource]),
            evidence=_weakest_evidence(merged[resource]),
        )
        for resource in sorted(resources)
    )
    return Plan(
        resources=resources,
        groups=groups,
        usages=usages,
        images=images,
        stats={
            "nodes_considered": len(sources),
            "resources_exported": len(resources),
            "merged": len(sources) - len(resources),
        },
    )