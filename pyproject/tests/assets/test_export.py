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
from tests.assets.conftest import DEMO_OUT, bbox_size, node_of_size, png_chunk_types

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


def test_a_parse_report_without_its_input_is_refused_clearly(tmp_path):
    """A broken 01-parse report must not surface as a KeyError traceback."""
    parse_dir = tmp_path / "01-parse"
    parse_dir.mkdir()
    report = json.loads((DEMO_OUT / "01-parse" / "stage.json").read_text(encoding="utf-8"))
    report.pop("input")
    (parse_dir / "stage.json").write_text(json.dumps(report), encoding="utf-8")
    shutil.copy(DEMO_OUT / "01-parse" / "layers.json", parse_dir / "layers.json")

    with pytest.raises(ValueError, match="does not name its source document"):
        export.load_stage(tmp_path)


def test_a_stale_parse_is_refused_instead_of_exporting_the_wrong_pictures(tmp_path):
    """The artifacts are the input contract, so a mismatch has to stop the stage."""
    parse_dir = tmp_path / "01-parse"
    shutil.copytree(DEMO_OUT / "01-parse", parse_dir)
    layers = json.loads((parse_dir / "layers.json").read_text(encoding="utf-8"))
    layers["nodes"]["n000049"]["bbox"] = [0, 0, 5, 5]
    (parse_dir / "layers.json").write_text(json.dumps(layers), encoding="utf-8")

    with pytest.raises(ValueError, match="disagrees with the document"):
        export.load_stage(tmp_path)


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


def _photoshop_shaped_document(tmp_path):
    """A document whose adjustment layer is shaped the way Photoshop writes it.

    An adjustment layer has no record rectangle and no pixel channels, while the
    bitmap the parser degrades it into covers the whole canvas.  The mismatch
    between those two rectangles is what made this stage reject the node, so the
    fixture has to reproduce both halves of it.
    """
    from psd_tools import PSDImage
    from psd_tools.api.adjustments import TYPES
    from psd_tools.api.layers import PixelLayer
    from psd_tools.constants import Tag

    target = tmp_path / "Wnd.psd"
    psd = PSDImage.frompil(Image.new("RGBA", (32, 32), (0, 0, 0, 0)))
    for layer_id, name, tag in (
        (5, "bg", None),
        (6, "invert", next(key for key, cls in TYPES.items() if cls.__name__ == "Invert")),
    ):
        layer = PixelLayer.frompil(
            Image.new("RGBA", (32, 32), (255, 0, 0, 255)), psd, name
        )
        layer.tagged_blocks.set_data(Tag.LAYER_ID, layer_id)
        if tag is not None:
            layer.tagged_blocks.set_data(tag)
    psd.save(target)

    reopened = PSDImage.open(target)
    adjustment = next(item for item in reopened.descendants() if item.kind == "invert")
    adjustment._record.top = adjustment._record.left = 0
    adjustment._record.bottom = adjustment._record.right = 0
    for channel in adjustment._channels:
        if hasattr(channel, "data"):
            channel.data = b""
    adjustment._bbox = None
    reopened.save(target)
    return target


def test_a_degraded_layer_reaches_the_export_stage(tmp_path):
    """The cross-stage contract: what the parser records is what this stage reads.

    The parser used to record the layer's own rectangle (0x0) while handing over
    a full-canvas bitmap, so this stage rejected the node with "has pixels ...
    but a bbox of 0x0".  Nothing but a manual run covered that contract, which is
    why the crash was able to move from parsing into exporting.
    """
    from psd2ui.parse.pipeline import run_parse

    source = _photoshop_shaped_document(tmp_path)
    out = tmp_path / "out"
    # The stage records the document by a project-relative path, so it has to be
    # parsed from the directory that path is relative to.
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        assert run_parse(psd_path=source.name, out_dir=str(out), variant_spec=None) == 0
        sources = export.load_stage(out)

    degraded = json.loads((out / "01-parse" / "stage.json").read_text(encoding="utf-8"))[
        "degraded_nodes"
    ]
    assert [entry["reason"] for entry in degraded] == ["adjustment_layer"]
    exported = {item.node for item in sources}
    # Name the node, not just "the list is non-empty": if the fixture ever stops
    # producing a real adjustment layer, a non-empty list would still pass while
    # the contract this test exists for went uncovered.
    assert degraded[0]["node"] in exported
    for item in sources:
        left, top, right, bottom = item.bbox
        assert item.image.shape == (bottom - top, right - left, 4)


def test_an_empty_layer_with_no_rectangle_does_not_abort_the_stage(tmp_path):
    """One layer with no pixels must not stop the document from exporting.

    An empty layer keeps no pixel data and no rectangle, so its bitmap is
    zero-area.  The parser accepting that node was only half the fix: this stage
    then handed the zero-area array to nine-slice detection, whose reductions have
    no identity for a zero-length axis, and to the PNG encoder, which refuses an
    empty image.  Both surfaced as a numpy or PIL message naming no layer at all,
    which is the worst possible report for a document that is otherwise fine.
    """
    from psd_tools import PSDImage
    from psd_tools.api.layers import PixelLayer

    from psd2ui.parse.pipeline import run_parse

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

    out = tmp_path / "out"
    # The stage records the document by a project-relative path, so it has to be
    # parsed and re-read from the directory that path is relative to.
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        assert run_parse(psd_path=target.name, out_dir=str(out), variant_spec=None) == 0
        recorded = json.loads(
            (out / "01-parse" / "layers.json").read_text(encoding="utf-8")
        )["nodes"]
        sources = export.load_stage(out)

    zero_box = [node_id for node_id, rec in recorded.items() if rec["bbox"] == [0, 0, 0, 0]]
    assert zero_box, "fixture must record a node with a zero-area box"

    assert sources, "the document's real layer must still be exported"
    for source in sources:
        assert source.image.size > 0, "a source that cannot be written is not a source"
        assert source.node not in zero_box
