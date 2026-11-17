"""S3: text becomes a style, and a style becomes ink.

Three claims are asserted here, each of which a wrong implementation could break
silently:

* the style comes from the editor's own precedence -- node, then the placing
  instance's caption, then the project default;
* a family this machine does not have is *reported*, not quietly replaced;
* the drawing respects the box: centred text is centred, wrapped text wraps, and
  text without a drawable string produces nothing at all.
"""

from __future__ import annotations

import pytest
from psd2ui.fgui_read import model, text


def node(**attrs: str) -> model.DisplayObject:
    return model.DisplayObject(tag="text", id="n0", name="label", attrs=dict(attrs))


def test_a_node_without_text_draws_nothing() -> None:
    findings = text.TextFindings()
    assert text.style_for(node(text="", fontSize="20"), {}, findings) is None
    assert text.style_for(node(fontSize="20"), {}, findings) is None


def test_an_empty_local_text_yields_to_the_placement_caption() -> None:
    """A button's title object is empty; the caption lives on each placement."""
    findings = text.TextFindings()
    style = text.style_for(node(text="", fontSize="20"), {}, findings, override="确定")
    assert style is not None and style.text == "确定"


def test_a_local_text_wins_over_the_placement_caption() -> None:
    findings = text.TextFindings()
    style = text.style_for(node(text="本地"), {}, findings, override="外部")
    assert style is not None and style.text == "本地"


def test_the_project_default_fills_in_a_missing_font_and_size() -> None:
    settings = {"Common": {"font": "Heiti SC Medium,SimSun", "fontSize": 30}}
    findings = text.TextFindings()
    style = text.style_for(node(text="字"), settings, findings)
    assert style is not None
    assert style.font.requested == "Heiti SC Medium"
    assert style.size == 30


def test_an_absent_family_is_reported_with_what_replaced_it() -> None:
    findings = text.TextFindings()
    style = text.style_for(node(text="字", font="PingFang SC"), {}, findings)
    assert style is not None
    assert findings.fallbacks == {"PingFang SC": style.font.family}
    assert style.font.family != "PingFang SC"


def test_a_present_family_is_not_reported() -> None:
    findings = text.TextFindings()
    style = text.style_for(node(text="A", font="Impact"), {}, findings)
    assert style is not None
    assert style.font.exact
    assert findings.fallbacks == {}


def test_a_bitmap_font_is_counted_rather_than_drawn_as_boxes() -> None:
    findings = text.TextFindings()
    style = text.style_for(node(text="A", font="ui://9leh0eyfwa8u2r"), {}, findings)
    assert style is not None
    assert findings.bitmap_fonts == {"ui://9leh0eyfwa8u2r": 1}


def test_markup_is_stripped_and_counted() -> None:
    findings = text.TextFindings()
    style = text.style_for(
        node(text="[color=#FF0000]红色[/color][img]ui://x[/img]"), {}, findings
    )
    assert style is not None
    assert style.text == "红色"
    assert findings.stripped_markup == 1


def test_alignment_places_the_ink_inside_the_box() -> None:
    centre = text.style_for(node(text="MMM", fontSize="20", align="center"), {}, text.TextFindings())
    left = text.style_for(node(text="MMM", fontSize="20"), {}, text.TextFindings())
    assert centre is not None and left is not None
    box = (120, 40)
    centre_ink = text.render(centre, box).getbbox()
    left_ink = text.render(left, box).getbbox()
    assert centre_ink is not None and left_ink is not None
    assert centre_ink[0] > left_ink[0]
    assert abs((centre_ink[0] + centre_ink[2]) / 2 - box[0] / 2) < 3


def test_wrapping_keeps_the_ink_inside_the_box_width() -> None:
    style = text.style_for(
        node(text="这是一段会被自动换行的很长文本" * 3, fontSize="20"), {}, text.TextFindings()
    )
    assert style is not None and style.wraps
    image = text.render(style, (120, 200))
    ink = image.getbbox()
    assert ink is not None
    assert ink[2] <= 120


@pytest.mark.parametrize("auto_size", ["none", "shrink", "height"])
def test_a_fixed_width_box_wraps(auto_size: str) -> None:
    """The editor's three fixed-width modes all keep the declared width.

    ``shrink`` is the common one in a real project (it is what a button caption
    uses): the type shrinks to fit the box, which only means anything if the
    width is the box's.  Reading it as point text put a whole caption on one
    line, three times wider than the button.
    """
    style = text.style_for(
        node(text="字" * 40, fontSize="20", autoSize=auto_size), {}, text.TextFindings()
    )
    assert style is not None and style.wraps
    ink = text.render(style, (120, 200)).getbbox()
    assert ink is not None and ink[2] <= 120


@pytest.mark.parametrize("auto_size", ["both", "true"])
def test_a_free_width_box_stays_on_one_line(auto_size: str) -> None:
    """``both`` is the editor's "grow to fit", and ``true`` is its older spelling.

    Wrapping those would shrink a box the designer sized to its content.
    """
    style = text.style_for(
        node(text="字" * 40, fontSize="20", autoSize=auto_size), {}, text.TextFindings()
    )
    assert style is not None and not style.wraps


def test_a_colour_attribute_is_read_in_both_spellings() -> None:
    rgb = text.style_for(node(text="A", color="#ff8800"), {}, text.TextFindings())
    argb = text.style_for(node(text="A", color="#80ff8800"), {}, text.TextFindings())
    assert rgb is not None and argb is not None
    assert rgb.color == (255, 136, 0, 255)
    assert argb.color == (255, 136, 0, 128)


def test_stroke_and_shadow_are_read_from_the_editor_attributes() -> None:
    style = text.style_for(
        node(
            text="A",
            strokeColor="#000000",
            strokeSize="3",
            shadowColor="#333333",
            shadowOffset="2,2",
        ),
        {},
        text.TextFindings(),
    )
    assert style is not None
    assert style.stroke_color == (0, 0, 0, 255)
    assert style.stroke_size == 3.0
    assert style.shadow_color == (51, 51, 51, 255)
    assert style.shadow_offset == (2, 2)


def test_the_font_catalogue_is_scanned_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The catalogue is a process-wide cache; a second call must not rescan."""
    text._CATALOGUE = None
    first = text._catalogue()
    monkeypatch.setattr(text, "FONT_DIRS", ("/nonexistent",))
    assert text._catalogue() is first
