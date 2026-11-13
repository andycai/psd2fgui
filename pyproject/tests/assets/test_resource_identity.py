"""Resource identity is derived from content, not from position.

A resource id is not a label: it is the PNG's file name, the Unity sprite asset
name (and so its GUID), and the FairyGUI resource id.  Numbering them by discovery
order meant an edit that touched no picture rewrote every asset in every product.

Measured before the fix: inserting one picture at the top of a four-layer document
changed the id of 3 of 3 existing resources, and 3 of 3 is the general case -- the
number is the position, so everything after the insertion point moves.

What these tests pin is the property that fixes it: the same picture keeps its id
wherever it sits in the tree, and two different pictures never share one.
"""

from __future__ import annotations

import numpy as np

from psd2ui.assets import dedup, export
from psd2ui.assets import nineslice


def _source(node: str, image: np.ndarray) -> export.Source:
    return dedup.Source(
        node=node,
        bbox=(0, 0, image.shape[1], image.shape[0]),
        image=image,
        detection=nineslice.detect(image),
    )


def _solid(width: int, height: int, colour: tuple[int, int, int, int]) -> np.ndarray:
    image = np.zeros((height, width, 4), dtype=np.uint8)
    image[:, :] = colour
    return image


def _id_of(plan, node: str) -> str:
    for usage in plan.usages:
        if usage.node == node:
            return usage.resource
    raise AssertionError(f"{node} is not in the plan")


def test_the_id_does_not_move_when_a_picture_is_inserted_before_it():
    """The defect: one new layer renumbered every resource below it."""
    first = _solid(20, 20, (200, 0, 0, 255))
    second = _solid(20, 20, (0, 200, 0, 255))

    before = dedup.plan([_source("a", first), _source("b", second)])
    after = dedup.plan(
        [_source("new", _solid(10, 10, (255, 0, 255, 255))), _source("a", first), _source("b", second)]
    )

    assert _id_of(after, "a") == _id_of(before, "a")
    assert _id_of(after, "b") == _id_of(before, "b")


def test_the_id_does_not_depend_on_the_order_the_sources_arrive_in():
    first = _solid(20, 20, (200, 0, 0, 255))
    second = _solid(24, 24, (0, 200, 0, 255))

    forward = dedup.plan([_source("a", first), _source("b", second)])
    backward = dedup.plan([_source("b", second), _source("a", first)])

    assert _id_of(forward, "a") == _id_of(backward, "a")
    assert _id_of(forward, "b") == _id_of(backward, "b")


def test_the_same_picture_in_a_different_document_keeps_its_id():
    """Two screens drawn from one library share the asset, not a look-alike."""
    picture = _solid(20, 20, (200, 0, 0, 255))

    one = dedup.plan([_source("n1", picture), _source("n2", _solid(8, 8, (1, 2, 3, 255)))])
    other = dedup.plan([_source("m1", picture)])

    assert _id_of(one, "n1") == _id_of(other, "m1")


def test_two_different_pictures_never_share_an_id():
    plan = dedup.plan(
        [
            _source("a", _solid(20, 20, (200, 0, 0, 255))),
            _source("b", _solid(20, 20, (0, 200, 0, 255))),
            _source("c", _solid(20, 20, (0, 0, 200, 255))),
        ]
    )

    ids = [usage.resource for usage in plan.usages]
    assert len(set(ids)) == len(ids) == len(plan.resources)


def test_a_merged_twin_does_not_get_an_id_of_its_own():
    """Two identical pictures are one resource, so the second reuses the first."""
    picture = _solid(20, 20, (200, 0, 0, 255))

    plan = dedup.plan([_source("a", picture), _source("b", picture.copy())])

    assert len(plan.resources) == 1
    assert _id_of(plan, "a") == _id_of(plan, "b")


def test_every_id_is_a_safe_file_name():
    """The id becomes a PNG name and a Unity asset name."""
    plan = dedup.plan(
        [
            _source("a", _solid(20, 20, (200, 0, 0, 255))),
            _source("b", _solid(24, 24, (0, 200, 0, 255))),
        ]
    )

    for resource_id in plan.resources:
        assert resource_id.startswith(dedup.RESOURCE_ID_PREFIX)
        assert resource_id[len(dedup.RESOURCE_ID_PREFIX) :].isalnum()
        assert resource_id.isascii()


def test_the_id_length_is_the_documented_one():
    """A fixed width keeps file names comparable; collision extends one at a time."""
    plan = dedup.plan([_source("a", _solid(20, 20, (200, 0, 0, 255)))])

    (resource_id,) = plan.resources
    assert len(resource_id) == len(dedup.RESOURCE_ID_PREFIX) + dedup.RESOURCE_ID_LENGTH


def test_a_shared_prefix_is_disambiguated_by_content_not_by_order():
    """Two digests equal at the documented width are told apart stably.

    The two differ at the ninth digit, so at the documented width of eight they
    are the same string -- the case the widening exists for.
    """
    shared = "a" * dedup.RESOURCE_ID_LENGTH
    identities = {
        "first": shared + "a" * (64 - len(shared)),
        "second": shared + "b" + "a" * (64 - len(shared) - 1),
    }
    assert identities["first"][: dedup.RESOURCE_ID_LENGTH] == identities["second"][: dedup.RESOURCE_ID_LENGTH]

    assigned = dedup._assign_ids(identities)

    assert assigned["first"] != assigned["second"]
    # Sorted by digest, so the all-'a' one is assigned first and keeps the
    # documented width; the other gains one digit.  A rerun repeats this.
    assert assigned["first"] == dedup.RESOURCE_ID_PREFIX + shared
    assert assigned["second"] == dedup.RESOURCE_ID_PREFIX + shared + "b"


def test_the_plan_is_deterministic_for_the_same_input():
    sources = [
        _source("a", _solid(20, 20, (200, 0, 0, 255))),
        _source("b", _solid(24, 24, (0, 200, 0, 255))),
    ]

    first = dedup.plan(sources)
    second = dedup.plan(sources)

    assert sorted(first.resources) == sorted(second.resources)
    assert [u.resource for u in first.usages] == [u.resource for u in second.usages]
