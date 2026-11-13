"""The pure logic of the component exporter, tested without PhotoCraft.

The exporter itself drives ``photocraft-cli``, which is a desktop tool that may
not be installed here.  Everything that decides *what* to export and *which box*
to crop to is plain data handling, so it is tested against the tool's real
output shape rather than against a mock of the tool.

The shapes below are copied from measured ``info --compact`` output: a group
reports ``bounds: null``, and every box is ``[x, y, width, height]`` -- confirmed
against psd-tools, where a fill placed at (40, 50) sized 120x40 reads
``[40, 50, 120, 40]`` from the tool and ``(40, 50, 160, 90)`` from psd-tools.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_components.py"


@pytest.fixture(scope="module")
def exporter():
    spec = importlib.util.spec_from_file_location("export_components", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before execution so the dataclass definitions can resolve their
    # own string annotations: dataclasses looks the module up by name.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _layer(layer_id: int, name: str, kind: str = "Pixel", bounds=None, children=()):
    return {"id": layer_id, "name": name, "kind": kind, "bounds": bounds, "children": list(children)}


# --- bounds: the tool reports [x, y, w, h], not corners -----------------------


def test_a_box_is_converted_from_xywh_to_corners(exporter):
    layer = _layer(3, "@up", bounds=[40, 50, 120, 40])

    assert exporter._pixel_bounds(layer) == (40, 50, 160, 90)


def test_a_zero_area_box_is_not_a_box(exporter):
    assert exporter._pixel_bounds(_layer(3, "x", bounds=[10, 10, 0, 40])) is None
    assert exporter._pixel_bounds(_layer(3, "x", bounds=[10, 10, 40, 0])) is None


def test_a_group_reports_no_bounds_and_that_is_normal(exporter):
    assert exporter._pixel_bounds(_layer(2, "g", kind="Group", bounds=None)) is None


def test_a_malformed_box_is_refused_rather_than_guessed(exporter):
    with pytest.raises(exporter.ExportError, match="not a number"):
        exporter._pixel_bounds({"id": 1, "kind": "Pixel", "bounds": [1, 2, "3", 4]})


def test_the_union_of_two_layers_is_their_enclosing_box(exporter):
    layers = [
        _layer(1, "@up", bounds=[40, 50, 120, 40]),
        _layer(2, "@down", bounds=[10, 20, 30, 200]),
    ]

    assert exporter.union_bounds(layers) == (10, 20, 160, 220)


def test_a_group_without_pixels_has_no_union(exporter):
    assert exporter.union_bounds([]) is None
    assert exporter.union_bounds([_layer(2, "g", kind="Group")]) is None


# --- what counts as a component ----------------------------------------------


def _document(exporter, layers):
    return {"width": 800, "height": 400, "layers": layers}


def test_each_exportable_group_becomes_one_component(exporter):
    document = _document(
        exporter,
        [
            _layer(2, "Background", bounds=[0, 0, 800, 400]),
            _layer(3, "btn", kind="Group", children=[_layer(4, "@up", bounds=[40, 50, 120, 40])]),
            _layer(5, "chk", kind="Group", children=[_layer(6, "@on", bounds=[0, 0, 30, 30])]),
        ],
    )

    components, skipped = exporter.collect(document)

    assert [component.id for component in components] == ["btn", "chk"]
    assert skipped == []
    assert components[0].size == (120, 40)
    assert components[0].states == ("@up",)


def test_the_background_is_not_a_component(exporter):
    document = _document(exporter, [_layer(2, "Background", bounds=[0, 0, 800, 400])])

    components, _ = exporter.collect(document)

    assert components == []


def test_an_empty_group_is_reported_not_exported(exporter):
    document = _document(exporter, [_layer(3, "empty", kind="Group", children=[])])

    components, skipped = exporter.collect(document)

    assert components == []
    assert any("no pixels" in note for note in skipped)


def test_a_duplicate_component_id_is_reported(exporter):
    """A component id is what screens reference, so it must be unique."""
    document = _document(
        exporter,
        [
            _layer(3, "btn", kind="Group", children=[_layer(4, "@up", bounds=[0, 0, 10, 10])]),
            _layer(5, "btn", kind="Group", children=[_layer(6, "@up", bounds=[0, 0, 10, 10])]),
        ],
    )

    components, skipped = exporter.collect(document)

    assert [component.id for component in components] == ["btn"]
    assert any("duplicate component id" in note for note in skipped)


def test_states_are_taken_from_the_at_prefixed_children(exporter):
    document = _document(
        exporter,
        [
            _layer(
                3,
                "btn",
                kind="Group",
                children=[
                    _layer(4, "@up", bounds=[0, 0, 10, 10]),
                    _layer(5, "@down", bounds=[0, 0, 10, 10]),
                    _layer(6, "caption", bounds=[0, 0, 10, 10]),
                ],
            )
        ],
    )

    components, _ = exporter.collect(document)

    assert components[0].states == ("@up", "@down")


# --- a component id becomes a file name --------------------------------------
#
# The id is a layer name from a PSD this tool does not control, and it ends up
# as a file name under --out.  A separator or a parent reference would write
# outside the directory the caller named.


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "..", "."])
def test_an_id_that_is_not_one_path_segment_is_refused(exporter, bad):
    with pytest.raises(exporter.ExportError, match="file name"):
        exporter.safe_id(bad)


@pytest.mark.parametrize("good", ["btn_small", "btn-common-ck-1", "按钮_1"])
def test_an_ordinary_id_is_accepted(exporter, good):
    assert exporter.safe_id(good) == good


def test_an_unsafe_id_is_skipped_instead_of_written(exporter):
    document = _document(
        exporter,
        [_layer(3, "a/b", kind="Group", children=[_layer(4, "@up", bounds=[0, 0, 10, 10])])],
    )

    components, skipped = exporter.collect(document)

    assert components == []
    assert any("file name" in note for note in skipped)


# --- the index ---------------------------------------------------------------


def test_the_index_names_every_exported_component(tmp_path, exporter):
    component = exporter.Component(
        id="btn", layer=3, bounds=(40, 50, 160, 90), states=("@up", "@down")
    )

    path = exporter.write_index(tmp_path, [component], ["skip me"])

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == exporter.SCHEMA
    assert payload["components"] == [
        {
            "id": "btn",
            "file": "btn.psd",
            "size": [120, 40],
            "bounds": [40, 50, 160, 90],
            "states": ["@up", "@down"],
        }
    ]
    assert payload["skipped"] == ["skip me"]


# --- a kit names its components with #lib ------------------------------------
#
# Measured (2026-11-08) on ``art/library/通用按钮库.psd``: the top-level group is
# ``CommonButtons#lib`` and its children are the six components, each a smart
# object.  The legacy "top-level groups are the components" rule exported the
# whole package as one 804x297 component instead.


def _so(layer_id, name, bounds=(), width=256, height=73):
    x, y = bounds or (0, 0)
    return _layer(layer_id, name, kind="Smart Object", bounds=[x, y, width, height])


def test_a_lib_group_names_its_own_children_as_the_components(exporter):
    document = _document(
        exporter,
        [
            _layer(2, "Background", bounds=[0, 0, 1024, 1024]),
            _layer(
                15,
                "CommonButtons#lib",
                kind="Group",
                children=[
                    _so(12, "btn_common_33#btn", bounds=(316, 149)),
                    _so(10, "btn_common_36#btn", bounds=(28, 149), width=250),
                ],
            ),
        ],
    )

    components, skipped = exporter.collect(document)

    assert [component.id for component in components] == ["btn_common_36", "btn_common_33"] or [
        component.id for component in components
    ] == ["btn_common_33", "btn_common_36"]
    assert skipped == []


def test_a_smart_object_child_is_measured_by_its_own_box(exporter):
    """A smart object reports bounds itself; it has no children to union."""
    document = _document(
        exporter,
        [
            _layer(
                15,
                "Kit#lib",
                kind="Group",
                children=[_so(12, "btn_33#btn", bounds=(316, 149), width=256, height=73)],
            )
        ],
    )

    components, _ = exporter.collect(document)

    assert components[0].size == (256, 73)
    assert components[0].bounds == (316, 149, 572, 222)


def test_the_component_id_drops_the_marker_tokens(exporter):
    """The id is what a screen's link names, so it is the name without markers."""
    document = _document(
        exporter,
        [
            _layer(
                15,
                "Kit#lib",
                kind="Group",
                children=[_so(12, "btn_33#btn", bounds=(0, 0))],
            )
        ],
    )

    components, _ = exporter.collect(document)

    assert components[0].id == "btn_33"


def test_a_kit_without_a_lib_group_keeps_the_top_level_rule(exporter):
    """A marker-less kit is still exported by the rule it always had."""
    document = _document(
        exporter,
        [
            _layer(3, "btn", kind="Group", children=[_layer(4, "@up", bounds=[40, 50, 120, 40])]),
            _layer(2, "Background", bounds=[0, 0, 800, 400]),
        ],
    )

    components, _ = exporter.collect(document)

    assert [component.id for component in components] == ["btn"]
