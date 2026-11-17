"""The marker grammar (plan v2 §4.2) -- boundary cases only.

Every case in §9.4's "名字边界" line is asserted here, because a parser that is
merely *close* to the grammar silently changes what the pipeline believes a
layer is.
"""

from __future__ import annotations

import pytest

from psd2ui.uiir import markers


@pytest.mark.parametrize(
    ("name", "base", "code"),
    [
        ("返回 #btn", "返回", "btn"),
        ("图标 #loader", "图标", "loader"),
        ("遮罩 #keep", "遮罩", "keep"),
    ],
)
def test_a_trailing_marker_is_stripped_from_the_display_name(
    name: str, base: str, code: str
) -> None:
    parsed = markers.parse(name)
    assert parsed.base == base
    assert parsed.has(code)
    assert parsed.unknown == []


@pytest.mark.parametrize(
    ("name", "base"),
    [
        ("icon@2x", "icon@2x"),
        ("价格@100", "价格@100"),
        ("等级#1", "等级#1"),
        ("name@2024", "name@2024"),
    ],
)
def test_a_hash_or_at_inside_a_name_is_plain_text(name: str, base: str) -> None:
    parsed = markers.parse(name)
    assert parsed.base == base
    assert parsed.markers == {}
    assert parsed.states == []
    assert parsed.unknown == []


@pytest.mark.parametrize(
    ("name", "base"),
    [
        ("遮罩 #1", "遮罩 #1"),
        ("描边 #FF00AA", "描边 #FF00AA"),
        ("色 #abcd", "色 #abcd"),
    ],
)
def test_an_ordinal_or_a_colour_is_plain_text(name: str, base: str) -> None:
    """Reporting these would train the artist to ignore UNKNOWN_MARKER."""
    parsed = markers.parse(name)
    assert parsed.base == base
    assert parsed.unknown == []


def test_a_typo_with_a_value_is_still_reported() -> None:
    parsed = markers.parse("返回 #bnt=red")
    assert parsed.base == "返回 #bnt=red"
    assert parsed.unknown == ["#bnt=red"]


def test_uppercase_is_not_a_marker() -> None:
    parsed = markers.parse("返回 #Btn")
    assert parsed.base == "返回 #Btn"
    assert parsed.markers == {}


def test_a_typo_is_reported_instead_of_ignored() -> None:
    """``#bnt`` must not look like a successful button declaration."""
    parsed = markers.parse("返回 #bnt")
    assert parsed.base == "返回 #bnt"
    assert parsed.markers == {}
    assert parsed.unknown == ["#bnt"]


def test_a_repeated_marker_is_reported_once() -> None:
    parsed = markers.parse("返回 #btn #btn")
    assert parsed.base == "返回"
    assert parsed.markers == {"btn": ""}
    assert parsed.duplicates == ["btn"]


def test_two_type_markers_conflict() -> None:
    parsed = markers.parse("返回 #btn #list")
    assert markers.conflicts(parsed) is True


def test_button_and_toggle_are_not_a_conflict() -> None:
    parsed = markers.parse("勾选 #btn #toggle")
    assert markers.conflicts(parsed) is False


def test_a_type_marker_may_carry_states() -> None:
    parsed = markers.parse("底 #btn @down")
    assert parsed.base == "底"
    assert parsed.markers == {"btn": ""}
    assert parsed.states == ["down"]


def test_a_state_may_be_glued_to_the_name() -> None:
    """§7.4 writes button state layers as ``bg@down``."""
    parsed = markers.parse("bg@down")
    assert parsed.base == "bg"
    assert parsed.states == ["down"]


def test_states_are_ordered_not_discovered() -> None:
    parsed = markers.parse("x@down @up @selected")
    assert parsed.states == ["up", "down", "selected"]


def test_a_page_is_a_marker_but_a_bare_at_word_is_not() -> None:
    parsed = markers.parse("面板 @page:pressed")
    assert parsed.pages == ["pressed"]
    assert parsed.base == "面板"


def test_pin_decodes_four_flags() -> None:
    parsed = markers.parse("底 #pin=1,0,1,0")
    assert markers.pin(parsed) == (True, False, True, False)


def test_a_malformed_pin_stays_in_the_name() -> None:
    parsed = markers.parse("底 #pin=1,0,1")
    assert parsed.base == "底 #pin=1,0,1"
    assert parsed.markers == {}


def test_a_value_on_a_valueless_code_is_not_a_marker() -> None:
    parsed = markers.parse("底 #btn=red")
    assert parsed.base == "底 #btn=red"
    assert parsed.markers == {}


def test_emoji_and_chinese_survive() -> None:
    parsed = markers.parse("❤️ 收藏按钮 #btn")
    assert parsed.base == "❤️ 收藏按钮"
    assert parsed.has("btn")


def test_a_255_character_name_is_handled() -> None:
    name = "很长的名字" * 52 + " #btn"
    parsed = markers.parse(name)
    assert parsed.has("btn")
    assert len(parsed.base) > 200


# --- 贴写形态（glued）：旧资产与手写都是这种形状，解析器必须读得出来 ----------


@pytest.mark.parametrize(
    ("name", "base", "code"),
    [
        ("CopyEntry#screen", "CopyEntry", "screen"),
        ("前往#btn", "前往", "btn"),
        ("CommonButtons#lib", "CommonButtons", "lib"),
        ("❤️收藏按钮#btn", "❤️收藏按钮", "btn"),
        ("WndShopMain#screen", "WndShopMain", "screen"),
    ],
)
def test_a_marker_glued_to_the_name_is_still_a_marker(
    name: str, base: str, code: str
) -> None:
    """The PS panel composes ``名字#btn`` without a space; the reader must agree."""
    parsed = markers.parse(name)
    assert parsed.base == base
    assert parsed.has(code)
    assert parsed.unknown == []


def test_a_glued_marker_may_carry_a_value() -> None:
    parsed = markers.parse("文字#slot=title")
    assert parsed.base == "文字"
    assert parsed.markers == {"slot": "title"}


def test_a_glued_pin_still_decodes() -> None:
    assert markers.pin(markers.parse("底#pin=1,0,1,0")) == (True, False, True, False)


def test_a_glued_state_and_a_glued_marker_strip_together() -> None:
    parsed = markers.parse("bg@down#btn")
    assert parsed.base == "bg"
    assert parsed.states == ["down"]
    assert parsed.markers == {"btn": ""}


@pytest.mark.parametrize("name", ["图标#btn", "红色块#list", "底#keep"])
def test_a_glued_letter_code_is_a_marker(name: str) -> None:
    """No code is numeric, so nothing has to be told apart from an ordinal."""
    parsed = markers.parse(name)
    assert parsed.markers != {}


def test_the_comp_code_marks_a_group_and_is_stripped_from_the_name() -> None:
    """`#comp` asks for a component of its own, so it is a marker again.

    It was retired while a group's component-ness was decided by where the
    document sits alone, which left a screen's ``#comp`` group nothing to be.
    A screen is where an interface's own structure lives, and a block the artist
    builds once and places many times is a component -- so the token carries the
    instruction and the name loses it.
    """
    parsed = markers.parse("card #comp")

    assert parsed.markers == {"comp": ""}
    assert parsed.base == "card"
    assert parsed.unknown == []


def test_comp_beside_a_role_marker_is_allowed() -> None:
    """Every role marker already makes the group a component, so `#comp` adds nothing.

    Redundant is not contradictory: the shipping panel offers `#comp` in the same
    grid as the type codes and says a component root may also be a button, so
    rejecting the pair would fail a name the tool itself writes.
    """
    parsed = markers.parse("buy #btn #comp")

    assert markers.type_family(parsed) == {"btn"}
    assert markers.conflicts(parsed) is False
    assert parsed.markers == {"btn": "", "comp": ""}


@pytest.mark.parametrize("name", ["图标#grid", "红色块#9", "等级#9", "面板 #9"])
def test_the_removed_nine_slice_markers_are_inert(name: str) -> None:
    """``#grid`` and ``#9`` were removed with the marker-driven border.

    The border comes from the pixels now, so neither token does anything.  They
    are deliberately *not* reported: the only action they would ask for is
    deleting a token that has no effect, which is noise on every legacy file.
    """
    parsed = markers.parse(name)
    assert parsed.markers == {}
    assert parsed.unknown == []
    assert parsed.base == name


@pytest.mark.parametrize("name", ["副本#1", "价格#100", "遮罩#FF00AA", "色#abcd"])
def test_a_number_or_a_colour_is_never_reported(name: str) -> None:
    parsed = markers.parse(name)
    assert parsed.base == name
    assert parsed.unknown == []


@pytest.mark.parametrize(
    ("name", "unknown"),
    [
        ("返回#bnt", "#bnt"),
        ("返回#bnt=red", "#bnt=red"),
        ("返回#Btn", "#Btn"),
        ("返回#scren", "#scren"),
        ("遮罩#kep", "#kep"),
        # A value on a code that takes none is a mistake, not a marker.
        ("底#keep=0", "#keep=0"),
    ],
)
def test_a_glued_typo_is_reported(name: str, unknown: str) -> None:
    """Glued is where the panel writes, so a typo there must not be silent."""
    parsed = markers.parse(name)
    assert parsed.base == name
    assert parsed.markers == {}
    assert parsed.unknown == [unknown]


@pytest.mark.parametrize(
    "name",
    [
        "tag#done",
        "TODO#later",
        "数量#2",
        "价格#100",
        "遮罩#FF00AA",
        "色#abcd",
    ],
)
def test_a_glued_word_that_is_not_a_near_miss_is_plain_text(name: str) -> None:
    """A distance of two or more is a name, not evidence of a mistyped code."""
    parsed = markers.parse(name)
    assert parsed.base == name
    assert parsed.unknown == []


def test_a_spaced_word_far_from_every_code_is_plain_text() -> None:
    """The near-miss rule does not depend on whether a space was typed."""
    parsed = markers.parse("返回 #done")
    assert parsed.base == "返回 #done"
    assert parsed.unknown == []


@pytest.mark.parametrize("name", ["tag#a", "tag#in", "x#bt", "序号#ab"])
def test_a_short_token_is_not_compared_at_all(name: str) -> None:
    """Two characters are two edits from a different token, so they say nothing."""
    parsed = markers.parse(name)
    assert parsed.base == name
    assert parsed.unknown == []


def test_the_group_code_is_stripped_from_the_name() -> None:
    """`#group` is structure, like `#comp`: the token leaves the name behind."""
    parsed = markers.parse("card #group")

    assert parsed.markers == {"group": ""}
    assert parsed.base == "card"
    assert parsed.unknown == []


def test_group_and_comp_together_are_a_conflict() -> None:
    """One layer cannot both become a component and stay a group in the product."""
    parsed = markers.parse("card #comp #group")

    assert markers.conflicts(parsed) is True


def test_group_beside_a_role_marker_is_a_conflict() -> None:
    """A button component is described on its own; an advanced group is drawn in place."""
    parsed = markers.parse("buy #btn #group")

    assert markers.conflicts(parsed) is True
