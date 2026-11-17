"""Layer to PNG export (design contract 4, plan T-01, AC-1).

Exports must match the layer bounding box exactly, and two runs over the same
input must produce the same bytes. PNG text chunks are what usually breaks the
latter, so their absence is asserted rather than assumed.
"""

from __future__ import annotations

import json
import shutil

import numpy as np
import pytest
from PIL import Image

from psd2ui.assets import export
from tests.assets.conftest import bbox_size, node_of_size, png_chunk_types

TEXT_CHUNKS = {"tEXt", "zTXt", "iTXt"}


@pytest.fixture(scope="module")
def exported(tmp_path_factory, demo_tree):
    """Every pixel node of the sample document written to its own PNG."""
    out = tmp_path_factory.mktemp("export")
    written = {}
    for node_id, node in demo_tree.nodes.items():
        if node.kind != "pixel":
            continue
        written[node_id] = export.write_png(
            out / f"{node_id}.png", export.layer_rgba(node)
        )
    return written


def test_logo_exports_at_the_size_its_bbox_declares(exported, nodes, demo_tree):
    node_id = node_of_size(nodes, "Logo.img", 491, 82)
    with Image.open(exported[node_id]) as image:
        assert image.size == (491, 82)
    assert bbox_size(nodes[node_id]["bbox"]) == (491, 82)


def test_mark_exports_at_the_size_its_bbox_declares(exported, nodes):
    node_id = node_of_size(nodes, "Mark.img.mark", 41, 61)
    with Image.open(exported[node_id]) as image:
        assert image.size == (41, 61)


def test_every_pixel_node_exports_at_its_bbox_size(exported, nodes):
    assert len(exported) == 22
    for node_id, path in exported.items():
        with Image.open(path) as image:
            assert image.size == bbox_size(nodes[node_id]["bbox"]), node_id


def test_exported_pngs_carry_no_text_chunks(exported):
    for path in exported.values():
        assert TEXT_CHUNKS.isdisjoint(png_chunk_types(path)), path


def test_pixels_survive_the_export_unchanged(exported, demo_tree):
    for node_id, path in exported.items():
        expected = export.layer_rgba(demo_tree.nodes[node_id])
        with Image.open(path) as image:
            assert np.array_equal(np.asarray(image.convert("RGBA")), expected), node_id


def test_every_resource_is_the_size_of_a_node_that_uses_it(slice_payload, nodes):
    """AC-1: no exported image may be bigger or smaller than the box it came from.

    A merged resource is the size of its source member rather than of every node
    pointing at it, so the check is against the set of its users.
    """
    for resource, record in slice_payload["resources"].items():
        users = [usage for usage in slice_payload["usages"] if usage["resource"] == resource]
        assert users, resource
        sizes = {bbox_size(nodes[usage["node"]]["bbox"]) for usage in users}
        assert tuple(record["size"]) in sizes, resource


def test_exporting_twice_produces_identical_bytes(tmp_path, demo_tree, nodes):
    node = demo_tree.nodes[node_of_size(nodes, "Logo.img", 491, 82)]
    image = export.layer_rgba(node)
    first = export.write_png(tmp_path / "first.png", image)
    second = export.write_png(tmp_path / "second.png", image)

    assert first.read_bytes() == second.read_bytes()


def test_an_empty_layer_with_no_rectangle_does_not_abort_the_export(tmp_path):
    """One layer with no pixels must not stop the document from exporting.

    An empty layer keeps no pixel data and no rectangle, so its bitmap is
    zero-area.  Nine-slice detection has no identity for a zero-length axis and
    the PNG encoder refuses an empty image, so handing such a layer to either
    surfaced as a numpy or PIL message naming no layer at all -- the worst
    possible report for a document that is otherwise fine.
    """
    from psd_tools import PSDImage
    from psd_tools.api.layers import PixelLayer

    from psd2ui.parse import reader

    target = tmp_path / "empty.psd"
    psd = PSDImage.frompil(Image.new("RGBA", (16, 16), (0, 0, 0, 0)))
    PixelLayer.frompil(Image.new("RGBA", (16, 16), (255, 0, 0, 255)), psd, "keep")
    empty = PixelLayer.frompil(Image.new("RGBA", (16, 16), (0, 0, 0, 0)), psd, "empty")
    empty._record.mask_data = None
    for channel in empty._channels:
        channel.data = b""
    psd.save(target)

    # Collapse the empty layer's rectangle to nothing, which is what a freshly
    # created empty layer records.
    reopened = PSDImage.open(target)
    target_layer = next(item for item in reopened.descendants() if item.name == "empty")
    for edge in ("top", "left", "bottom", "right"):
        setattr(target_layer._record, edge, 0)
    target_layer._bbox = None
    reopened.save(target)

    tree = reader.read_layers(PSDImage.open(target))
    zero_area = [node.name for node in tree.nodes.values() if node.bbox == (0, 0, 0, 0)]
    assert zero_area, "fixture must contain a layer with a zero-area box"

    sources = export.collect_sources(tree)

    assert [node.name for node in tree.nodes.values() if node.name == "keep"] != []
    assert sources, "the document's real layer must still be exported"
    for source in sources:
        assert source.image.size > 0, "a source that cannot be written is not a source"
        assert source.node not in {node.id for node in tree.nodes.values() if node.bbox == (0, 0, 0, 0)}
