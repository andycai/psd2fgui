"""5: the readable name the generated project writes.

The item id is a hash and stays one; the name is the other half of the pair and
has to be ASCII whatever the artist typed, because the editor refuses the rest.
These tests pin the two things that cannot be re-derived by reading the code: the
word order of a mixed Chinese/latin name, and what happens when a character has
two readings.
"""

from __future__ import annotations

from psd2ui.generate.fgui_ir import naming


def test_a_role_names_the_prefix():
    named = naming.resource_name({"kind": "component", "role": "btn"}, "确认")

    assert named.name == "btn_que_ren"
    assert named.code == ""


def test_an_element_kind_names_the_prefix():
    assert naming.resource_name({"kind": "text"}, "标题").name == "txt_biao_ti"
    assert naming.resource_name({"kind": "image"}, "背景").name == "img_bei_jing"
    assert naming.resource_name({"kind": "group"}, "容器").name == "group_rong_qi"


def test_a_prefix_the_artist_already_typed_is_not_repeated():
    assert naming.resource_name({"kind": "component", "role": "btn"}, "Btn确认").name == "btn_que_ren"


def test_latin_and_numbers_keep_their_document_order():
    # camel-case is split, so `Btn确认_2` reads as four words in the order typed.
    assert naming.resource_name({"kind": "group"}, "Btn确认_2").name == "group_btn_que_ren_2"
    assert naming.instance_name("确认_2Btn").name == "que_ren_2_btn"


def test_a_multi_reading_character_reports_its_candidates():
    named = naming.resource_name({"kind": "image"}, "风系养成")

    assert named.code == "NAME_AMBIGUOUS"
    # The character and every reading it has, so a reader can correct the PSD.
    assert named.detail.startswith("系：")
    assert "/" in named.detail


def test_two_names_that_fold_alike_do_not_share_one_name():
    registry = naming.Names()

    first = registry.assign({"kind": "image"}, "确认", "e_first")
    second = registry.assign({"kind": "image"}, "確認", "e_second")

    assert first.code == "" and second.code == "NAME_CONFLICT"
    assert second.name == "img_que_ren_e_second"
    assert "img_que_ren" in second.detail


def test_the_same_layer_name_twice_keeps_the_name():
    """Copy-paste leaves two layers named alike; that is repetition, not a clash."""
    registry = naming.Names()

    first = registry.assign_instance("确定", "r_first")
    second = registry.assign_instance("确定", "r_second")

    assert (first.name, first.code) == (second.name, second.code) == ("que_ding", "")


def test_an_instance_carries_no_prefix():
    """A placement is a label; the reader knows its kind from what it names."""
    assert naming.instance_name("确认按钮").name == "que_ren_an_niu"


def test_the_ids_file_names_one_constant_per_resource():
    source = naming.csharp("WndRank", [("btn_confirm", "abc123"), ("Screen", "root")])

    assert f"namespace {naming.CSHARP_NAMESPACE}" in source
    assert "public static class WndRankIds" in source
    assert 'public const string BtnConfirm = "abc123";' in source
    assert 'public const string Screen = "root";' in source


def test_a_resource_name_becomes_a_legal_csharp_identifier():
    """A screen's description is named after its file, so it can hold a hyphen.

    `public const string Ugui-demo = ...` is a compile error; the demo package is
    called `ugui-demo`, which is why this is measured on a real name rather than a
    made-up one.
    """
    source = naming.csharp(
        "ugui-demo", [("ugui-demo", "abc123"), ("价格@100", "def456")]
    )

    assert 'public const string UguiDemo = "abc123";' in source
    assert 'public const string N100 = "def456";' in source
    body = source.split("public static class", 1)[1]
    assert "public const string " + "Ugui-demo" not in body


def test_a_package_with_no_ascii_still_gets_a_class_name():
    """Two Chinese packages must not both become `PackageIds`."""
    first = naming.class_name("通用按钮库")
    second = naming.class_name("通用图标库")

    assert first.startswith("Package") and second.startswith("Package")
    assert first != second
