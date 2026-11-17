"""S6: the closed loop -- project, PSD, project again.

A restore can only be called faithful if the forward pipeline, reading its product
with no knowledge of how it was made, rebuilds the screen it came from.  That is
what these tests assert, and the fixture is the real thing: one screen of the
committed demo project, restored through the command, then rebuilt through parse,
classify, assets and fgui.

The tolerances are the point of the module and are each pinned here by a case that
would fail without them, so a future change cannot widen one silently.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from psd2ui.commands import reverse
from psd2ui.fgui_read import flatten, plan, read_project, roundtrip

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"


@pytest.fixture(scope="module")
def loop(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The demo screen restored, rebuilt, and compared, once for the module."""
    out = tmp_path_factory.mktemp("loop")
    code = reverse.run_reverse(
        project=PRODUCT,
        out_dir=out,
        screens=("ugui-demo/ugui-demo.xml",),
        text_layers=True,
        roundtrip=True,
    )
    assert code == 0
    payload = json.loads((out / reverse.STAGE / "report.json").read_text("utf-8"))
    rebuilt = read_project(
        out / reverse.STAGE / ".roundtrip" / "ugui-demo" / "fguiproject"
    )
    return {
        "out": out,
        "payload": payload,
        "original": read_project(PRODUCT),
        "rebuilt": rebuilt,
        "fallbacks": payload["components"][0]["text"]["fontFallbacks"],
    }


def test_the_loop_rebuilds_every_element(loop) -> None:
    differences = roundtrip.compare(
        loop["original"],
        loop["rebuilt"],
        ("ugui-demo/ugui-demo.xml",),
        font_fallbacks=loop["fallbacks"],
    )
    kinds = roundtrip.summary(differences)
    assert "tree" not in kinds, [str(d) for d in differences]
    assert "position" not in kinds, [str(d) for d in differences]
    assert "picture" not in kinds, [str(d) for d in differences]


def test_only_the_reported_font_substitution_remains(loop) -> None:
    """The demo screen's single gap is a face this machine does not have.

    Reporting it as its own kind is deliberate: it is a fact about the machine,
    not a defect in the restore, and a comparison that hid it would let a real
    missing font pass as a clean loop.
    """
    differences = roundtrip.compare(
        loop["original"],
        loop["rebuilt"],
        ("ugui-demo/ugui-demo.xml",),
        font_fallbacks=loop["fallbacks"],
    )
    assert {difference.kind for difference in differences} == {"font-substituted"}
    assert "PingFang SC" in str(differences[0])


def test_without_the_reported_fallbacks_a_substitution_is_a_difference(loop) -> None:
    """The negative control: nothing is tolerated unless the restore said so."""
    differences = roundtrip.compare(
        loop["original"], loop["rebuilt"], ("ugui-demo/ugui-demo.xml",), font_fallbacks={}
    )
    assert any(difference.kind == "text" for difference in differences)


def test_a_moved_element_is_reported() -> None:
    """Position is exact, or the loop proves nothing about layout."""
    reading = read_project(PRODUCT)
    original = roundtrip.component(reading, "ugui-demo/ugui-demo.xml")
    placed = flatten.flatten(reading, original, flatten.Findings())
    shifted = tuple(
        _with_rect(node, node.rect.x + 1) if index == 0 else node
        for index, node in enumerate(placed)
    )
    differences: list[roundtrip.Difference] = []
    roundtrip._walk(  # pyright: ignore[reportPrivateUsage]
        placed,
        shifted,
        "case",
        reading,
        reading,
        roundtrip._Slack(anchor=0, fallbacks={}),  # pyright: ignore[reportPrivateUsage]
        differences,
    )
    assert any(difference.kind == "position" for difference in differences)


def test_a_text_that_moved_within_the_slack_is_accepted() -> None:
    """Vertical centring rounds to the pixel grid, on both sides."""
    left = _text_node("center", "middle", flatten.Rect(10, 10, 100, 40))
    right = _text_node("center", "middle", flatten.Rect(10, 12, 100, 40))
    differences: list[roundtrip.Difference] = []
    slack = roundtrip._Slack(  # pyright: ignore[reportPrivateUsage]
        anchor=roundtrip.ANCHOR_SLACK, fallbacks={}
    )
    roundtrip._anchor(  # pyright: ignore[reportPrivateUsage]
        "case", left, right, slack, differences
    )
    assert differences == []


def test_a_text_beyond_the_slack_is_reported() -> None:
    left = _text_node("center", "middle", flatten.Rect(10, 10, 100, 40))
    right = _text_node("center", "middle", flatten.Rect(10, 20, 100, 40))
    differences: list[roundtrip.Difference] = []
    slack = roundtrip._Slack(  # pyright: ignore[reportPrivateUsage]
        anchor=roundtrip.ANCHOR_SLACK, fallbacks={}
    )
    roundtrip._anchor(  # pyright: ignore[reportPrivateUsage]
        "case", left, right, slack, differences
    )
    assert [difference.kind for difference in differences] == ["anchor"]


def test_the_colour_behind_a_transparent_pixel_is_not_a_difference() -> None:
    """A PSD writer stores zero behind transparent pixels; a PNG export does not.

    Measured on the demo screen: every picture matches under this rule and none
    matches by digest, so comparing stored bytes would report 17 differences no
    viewer can see.
    """
    first = _rgba([(255, 255, 255, 0), (10, 20, 30, 255)])
    second = _rgba([(0, 0, 0, 0), (10, 20, 30, 255)])
    assert _pictures_equal(first, second)


def test_a_recoloured_visible_pixel_is_a_difference() -> None:
    first = _rgba([(10, 20, 30, 255)])
    second = _rgba([(40, 20, 30, 255)])
    assert not _pictures_equal(first, second)


def test_a_transparent_pixel_that_became_visible_is_a_difference() -> None:
    first = _rgba([(10, 20, 30, 0)])
    second = _rgba([(10, 20, 30, 255)])
    assert not _pictures_equal(first, second)


def test_an_ambiguous_name_is_refused() -> None:
    """Several Screen.xml of different sizes: picking one silently certifies a guess."""
    reading = read_project(PRODUCT)
    with pytest.raises(KeyError, match="ambiguous"):
        roundtrip.component(reading, "Screen.xml")
    assert roundtrip.component(reading, "ugui-demo/ugui-demo.xml").size == (750, 1334)
    assert roundtrip.component(reading, "Popup/Screen.xml").size == (640, 400)


def test_a_renamed_element_still_gets_its_geometry_compared() -> None:
    """A name the loop cannot restore must not switch the comparison off.

    The forward direction rewrites a Chinese name as pinyin, so the two sides
    rarely agree on names; an early return on that mismatch reported one ``tree``
    difference -- measured on Main/Screen.xml -- and compared no position, size,
    text or pixel at all.
    """
    reading = read_project(PRODUCT)
    original = roundtrip.component(reading, "ugui-demo/ugui-demo.xml")
    placed = flatten.flatten(reading, original, flatten.Findings())
    renamed = tuple(_renamed(node, f"n{index}") for index, node in enumerate(placed))
    moved = tuple(
        _with_rect(node, node.rect.x + 3) if index == 0 else node
        for index, node in enumerate(renamed)
    )
    differences: list[roundtrip.Difference] = []
    roundtrip._walk(  # pyright: ignore[reportPrivateUsage]
        placed,
        moved,
        "case",
        reading,
        reading,
        roundtrip._Slack(anchor=0, fallbacks={}),  # pyright: ignore[reportPrivateUsage]
        differences,
    )
    kinds = {difference.kind for difference in differences}
    assert "name" in kinds
    assert "position" in kinds


def test_a_different_number_of_elements_is_still_a_tree_difference() -> None:
    """Pairing by position is only sound while both sides have a partner."""
    reading = read_project(PRODUCT)
    original = roundtrip.component(reading, "ugui-demo/ugui-demo.xml")
    placed = flatten.flatten(reading, original, flatten.Findings())
    differences: list[roundtrip.Difference] = []
    roundtrip._walk(  # pyright: ignore[reportPrivateUsage]
        placed,
        placed[1:],
        "case",
        reading,
        reading,
        roundtrip._Slack(anchor=0, fallbacks={}),  # pyright: ignore[reportPrivateUsage]
        differences,
    )
    assert [difference.kind for difference in differences] == ["tree"]


def _renamed(node: flatten.Placed, name: str) -> flatten.Placed:
    import dataclasses

    return dataclasses.replace(node, node=dataclasses.replace(node.node, name=name))


def _with_rect(node: flatten.Placed, x: int) -> flatten.Placed:
    import dataclasses

    return dataclasses.replace(
        node, rect=flatten.Rect(x, node.rect.y, node.rect.width, node.rect.height)
    )


def _text_node(align: str, valign: str, rect: flatten.Rect) -> flatten.Placed:
    from psd2ui.fgui_read import model

    node = model.DisplayObject(tag="text", id="n", name="t", attrs={"align": align, "vAlign": valign})
    return flatten.Placed(node=node, rect=rect)


def _rgba(pixels: list[tuple[int, int, int, int]]):
    from PIL import Image

    image = Image.new("RGBA", (len(pixels), 1))
    for index, pixel in enumerate(pixels):
        image.putpixel((index, 0), pixel)
    return image


def _pictures_equal(first: Image.Image, second: Image.Image) -> bool:
    """Compare two drawn images under the loop's own rule.

    The rule lives in :func:`roundtrip._drawn` (alpha exact, colour masked where
    invisible, :data:`roundtrip.COLOUR_SLACK` of slack); this repeats it for a
    pair of images so the rule can be asserted without a project on disk.
    """
    a = _as_drawn(first)
    b = _as_drawn(second)
    if a.shape != b.shape:
        return False
    alpha = int(np.abs(a[..., 3] - b[..., 3]).max())
    colour = int(np.abs(a[..., :3] - b[..., :3]).max())
    return alpha == 0 and colour <= roundtrip.COLOUR_SLACK


def _as_drawn(image: Image.Image):
    pixels = np.asarray(image.convert("RGBA")).astype(int)
    visible = pixels[..., 3] > 0
    return np.where(visible[..., None], pixels, 0)


def test_the_loop_flag_is_reported_on_the_command(loop) -> None:
    """The command's own report carries the loop's findings, not only the tests."""
    component = loop["payload"]["components"][0]
    assert component["roundtrip"], "a --roundtrip run must record what it found"


def test_the_raster_path_writes_pictures_where_the_text_was(tmp_path: Path) -> None:
    """The cheaper path is a stated trade, not a silent one.

    Without `--text-layers` the text is drawn into the product as pixels, so a
    forward run sees an image where the design had a text object.  Asserted here
    because a caller choosing the cheap path should be able to read what it costs.
    """
    reading = read_project(PRODUCT)
    component = roundtrip.component(reading, "ugui-demo/ugui-demo.xml")
    built = plan.build(reading, component)
    kinds = {type(layer).__name__ for layer in _walk(built.layers)}
    assert "TextLayer" not in kinds
    assert "Picture" in kinds


def _walk(layers):
    for layer in layers:
        yield layer
        if isinstance(layer, plan.Group):
            yield from _walk(layer.children)
