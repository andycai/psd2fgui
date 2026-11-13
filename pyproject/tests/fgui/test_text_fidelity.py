"""Text display fidelity: alignment, vertical alignment and alpha (benchmark #2).

The parsed text record carries the paragraph justification and the layer's
opacity; the description must keep both instead of defaulting every text to
top-aligned and fully opaque, the way it did before the benchmark.
"""

from __future__ import annotations

from psd2ui.generate.fgui import package


_RECORD = {
    "text": "Hi",
    "font": "Impact",
    "font_size": 33.0,
    "fill_color": "#ffffff",
}


def test_a_centered_semi_transparent_text_keeps_its_style() -> None:
    record = dict(_RECORD, align="center", opacity=77)
    element = package.text_display("n1", "Label", (0, 0), (100, 20), record)
    assert element.get("align") == "center"
    assert element.get("vAlign") == "middle"
    assert element.get("alpha") == "0.30"


def test_a_left_opaque_text_writes_no_align_and_no_alpha() -> None:
    element = package.text_display("n1", "Label", (0, 0), (100, 20), dict(_RECORD))
    assert element.get("align") is None
    assert element.get("vAlign") == "middle"
    assert element.get("alpha") is None


def test_a_right_aligned_text_writes_the_editor_value() -> None:
    record = dict(_RECORD, align="right")
    element = package.text_display("n1", "Label", (0, 0), (100, 20), record)
    assert element.get("align") == "right"


def test_a_justified_text_keeps_the_editor_default_left() -> None:
    # FairyGUI's text alignment is left/center/right; a Photoshop justification
    # has no editor value, so the attribute is omitted rather than invented.
    record = dict(_RECORD, align="justify")
    element = package.text_display("n1", "Label", (0, 0), (100, 20), record)
    assert element.get("align") is None
