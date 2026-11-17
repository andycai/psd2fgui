"""The arithmetic that puts a finished type layer where the design asked for it.

Only the pure helper is tested here -- writing a real product needs PhotoCraft,
and ``test_command.py`` covers that path end to end.  The helper earns its own
test because a branch that never matches leaves no trace in a product:
``TextStyle`` spells both alignments' centre ``"center"`` (the editor's
``vAlign="middle"`` is normalised on the way in), so a placement that only looked
for ``"middle"`` quietly stopped centring type while still reporting it had.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

from psd2ui.fgui_read import photocraft_write, plan, text


def _style(**overrides: object) -> text.TextStyle:
    base = text.TextStyle(
        text="12",
        font=text.FontResolution(
            path=Path("/fonts/arial.ttf"), index=0, family="Arial", requested="Arial"
        ),
        size=34,
    )
    return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]


def test_a_caption_centred_both_ways_is_centred_in_its_box() -> None:
    layer = plan.TextLayer(
        name="num", style=_style(align="center", valign="center"), size=(200, 100), left=10, top=20
    )
    report = photocraft_write.EditorReport(screen="s", size=(300, 300), states={})

    # Ink the editor reported, already laid out from the box's top-left corner.
    left, top = photocraft_write._aligned(layer, [90.0, 30.0, 130.0, 50.0], report)

    assert (left, top) == (90, 60), "a 40x20 caption in a 200x100 box centres on both axes"
    assert report.realigned == {"center/center": 1}


def test_a_caption_pinned_to_a_corner_stays_there() -> None:
    layer = plan.TextLayer(
        name="label", style=_style(align="left", valign="bottom"), size=(200, 100), left=10, top=20
    )
    report = photocraft_write.EditorReport(screen="s", size=(300, 300), states={})

    left, top = photocraft_write._aligned(layer, [10.0, 20.0, 50.0, 40.0], report)

    assert (left, top) == (10, 100)
    assert report.realigned == {"left/bottom": 1}
