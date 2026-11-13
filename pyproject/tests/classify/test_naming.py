"""Display names derived from layer names (design D-6/contract 8, AC-10/AC-12).

A sibling layer's name is only a hint: the cleaned candidate must be unique for
the whole document because all three generators use it as a resource name.
"""

from __future__ import annotations

from psd2ui.classify import base, naming
from tests.classify.conftest import build_ir, demo_ir


def test_clean_replaces_unsafe_characters_and_collapses_underscores():
    assert naming.clean("ref VbarBG.vbarbg") == "ref_VbarBG_vbarbg"
    assert naming.clean("Mark.img.mark") == "Mark_img_mark"
    assert naming.clean("a  b") == "a_b"
    assert naming.clean("a/b") == "a_b"
    assert naming.clean("__a__") == "a"


def test_clean_keeps_safe_characters_untouched():
    assert naming.clean("keep-dash_under9") == "keep-dash_under9"


def test_clean_returns_an_empty_string_when_nothing_safe_remains():
    assert naming.clean("请输入") == ""
    assert naming.clean("") == ""
    assert naming.clean("///") == ""


def test_an_empty_name_falls_back_to_the_component_type():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="", kind="pixel", bbox=(0, 0, 10, 10))},
        root=["n0"],
    )

    assert naming.display_names(ir, "screen", {"n0": "label"}) == {
        "screen": "Screen",
        "n0": "label",
    }


def test_an_all_unsafe_name_falls_back_to_the_component_type():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="请输入", kind="pixel", bbox=(0, 0, 10, 10))},
        root=["n0"],
    )

    assert naming.display_names(ir, "screen", {"n0": "input"})["n0"] == "input"


def test_siblings_with_the_same_name_get_a_deterministic_suffix():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="group", kind="group", bbox=(0, 0, 50, 50), children=["n1", "n2"]),
            "n1": dict(name="ButtonTxt", kind="pixel", bbox=(0, 0, 10, 10)),
            "n2": dict(name="ButtonTxt", kind="pixel", bbox=(0, 10, 10, 20)),
        },
        root=["n0"],
    )

    names = naming.display_names(ir, "screen", {node_id: "label" for node_id in ir.nodes})

    assert names["n1"] == "ButtonTxt"
    assert names["n2"] == "ButtonTxt_2"


def test_uniqueness_is_document_wide_not_per_parent():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="group", kind="group", bbox=(0, 0, 50, 50), children=["n1"]),
            "n1": dict(name="same", kind="pixel", bbox=(0, 0, 10, 10)),
            "n2": dict(name="group", kind="group", bbox=(50, 0, 100, 50), children=["n3"]),
            "n3": dict(name="same", kind="pixel", bbox=(50, 0, 60, 10)),
        },
        root=["n0", "n2"],
    )

    names = naming.display_names(ir, "screen", {node_id: "label" for node_id in ir.nodes})

    assert names["n1"] == "same"
    assert names["n3"] == "same_2"


def test_the_screen_root_keeps_its_reserved_name():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="Screen", kind="pixel", bbox=(0, 0, 10, 10))},
        root=["n0"],
    )

    names = naming.display_names(ir, "screen", {"n0": "image"})

    assert names["screen"] == "Screen"
    assert names["n0"] == "Screen_2"


def test_display_names_are_pure_and_repeatable(demo_ir):
    types = {node_id: "container" for node_id in demo_ir.order()}

    first = naming.display_names(demo_ir, "screen", types)
    second = naming.display_names(demo_ir, "screen", types)

    assert first == second


def test_the_sample_names_cover_every_node_and_stay_unique(demo_ir):
    types = {node_id: "container" for node_id in demo_ir.order()}

    names = naming.display_names(demo_ir, "screen", types)

    assert set(names) == {"screen", *demo_ir.order()}
    assert len(names) == 51
    assert all(value for value in names.values())
    assert len(set(names.values())) == len(names)

    duplicates = [
        node_id for node_id in demo_ir.order() if demo_ir.name_of(node_id) == "ToggleLabel.label"
    ]
    assert [names[node_id] for node_id in duplicates] == [
        "ToggleLabel_label",
        "ToggleLabel_label_2",
    ]


def test_the_sample_names_are_safe_resource_names(demo_ir):
    import re

    types = {node_id: "container" for node_id in demo_ir.order()}
    names = naming.display_names(demo_ir, "screen", types)

    for node_id, value in names.items():
        assert re.fullmatch(r"[A-Za-z0-9_-]+", value), (node_id, value)
        assert not value.startswith("_") and not value.endswith("_"), node_id
