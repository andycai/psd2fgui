"""S2/S3: an editor screen becomes a PSD whose layers say what the screen draws.

Two kinds of assertion, kept apart on purpose:

* **structure** -- names, nesting and boxes against the tree the reader resolved,
  which is the claim a designer acts on when they open the file;
* **pixels** -- every pixel that differs from the source design has to be
  explained by an element this slice does not draw (text, graph, list, loader).
  A comparison that merely reports a number would pass while a picture sat in the
  wrong place, so the pixel test names the unexplained residue and demands zero.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import Tag

from psd2ui.fgui_read import (
    Reading,
    ReadingError,
    compare,
    flatten,
    model,
    plan,
    psd_write,
    read_project,
    roundtrip,
)
from psd2ui.generate.fgui import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"
SOURCE_DESIGN = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"

#: How far an undrawn element's ink can reach outside its own box.  A stroke and
#: a drop shadow are offsets measured in pixels, and the widest in this project
#: is the 6px stroke on the effect labels; 8 covers it with two to spare.
INK_SPILL = 8


def _composite(path: Path) -> np.ndarray:
    """A document's stored merged image as an RGB array.

    The design's own merged image is the truth: it is what Photoshop saved, not
    something re-rendered from the layers (a re-render disagrees with it by 30%
    on this project).
    """
    image = PSDImage.open(path).topil()
    assert image is not None, f"{path} carries no merged image"
    return np.asarray(image.convert("RGB")).astype(int)


@pytest.fixture(scope="module")
def demo() -> tuple[Reading, model.Component]:
    reading = read_project(PRODUCT)
    screen = roundtrip.component(reading, "ugui-demo/ugui-demo.xml")
    return reading, screen


@pytest.fixture(scope="module")
def recorded():
    return read_project(schema.SAMPLE_PROJECT_ROOT)


def _walk(layers):
    for layer in layers:
        yield layer
        if layer.is_group():
            yield from _walk(layer)


def _names(layers, depth: int = 0) -> list[str]:
    out: list[str] = []
    for layer in layers:
        out.append("  " * depth + layer.name)
        if layer.is_group():
            out.extend(_names(layer, depth + 1))
    return out


def test_layers_follow_the_display_tree(demo, tmp_path: Path) -> None:
    """Every drawn element appears, in the order the editor nests it."""
    reading, screen = demo
    out = tmp_path / "screen.psd"
    psd_write.write_screen(reading, screen, out)

    document = PSDImage.open(out)
    assert document.size == screen.size
    drawn = [layer.name for layer in _walk(document)]
    # This screen reuses nothing, so its display list is flat and the written
    # document is flat too: one layer per drawn element, in declaration order.
    assert drawn == [element.name for element in screen.display]
    assert drawn[0] == "img_bg_color_fillcolor"
    assert "img_ref_vbar_bg_vbarbg" in drawn


def _plan_pictures(layers):
    for layer in layers:
        if isinstance(layer, plan.Group):
            yield from _plan_pictures(layer.children)
        elif not isinstance(layer, plan.TextLayer):
            yield layer


def test_every_written_box_matches_the_resolved_rect(demo, tmp_path: Path) -> None:
    reading, screen = demo
    out = tmp_path / "screen.psd"
    psd_write.write_screen(reading, screen, out)

    built = plan.build(reading, screen)
    expected = {
        (
            layer.name,
            layer.left,
            layer.top,
            layer.left + layer.image.width,
            layer.top + layer.image.height,
        )
        for layer in _plan_pictures(built.layers)
    }
    actual = {
        (layer.name, *layer.bbox)
        for layer in _walk(PSDImage.open(out))
        if not layer.is_group()
    }
    assert expected == actual


def test_only_the_text_differs_from_the_source_design(demo, tmp_path: Path) -> None:
    """Every pixel outside a text box equals the design's own merged image.

    Text is drawn from a substituted face whenever the design's font is not
    installed, so its ink can never be expected to match; it is masked and
    counted.  Everything else -- pictures, nine-slices, shapes, boxes, alpha --
    must be equal, so the residue is demanded to be zero rather than small.
    """
    reading, screen = demo
    out = tmp_path / "screen.psd"
    psd_write.write_screen(reading, screen, out)

    built = plan.build(reading, screen)
    assert built.text_regions, "the fixture is only meaningful with text in it"

    source = _composite(SOURCE_DESIGN)
    written = _composite(out)
    boxes = [(rect.x, rect.y, rect.width, rect.height) for rect in built.text_regions]
    result = compare.compare(source, written, regions={"text": boxes})
    assert result.residue == 0, f"{result.residue} pixels differ outside every text box"
    assert result.differing > 0, "the comparison proves nothing when both sides agree"


def test_writing_twice_gives_the_same_bytes(demo, tmp_path: Path) -> None:
    """The product has to be reproducible, or a diff of two runs is noise."""
    reading, screen = demo
    first, second = tmp_path / "a.psd", tmp_path / "b.psd"
    psd_write.write_screen(reading, screen, first)
    psd_write.write_screen(reading, screen, second)
    assert (
        hashlib.sha256(first.read_bytes()).digest()
        == hashlib.sha256(second.read_bytes()).digest()
    )


def test_an_element_on_another_page_is_written_hidden(recorded, tmp_path: Path) -> None:
    """``Basics/Main.xml`` places a container on page 1 while page 0 is selected.

    The element belongs to the file, so it is written; a still image shows the
    selected page, so it is hidden.  Dropping it would lose it for the next slice,
    and showing it would misrepresent the screen.
    """
    package = next(p for p in recorded.project.packages if p.name == "Basics")
    screen = next(c for c in package.components if c.name == "Main.xml")
    report = psd_write.write_screen(recorded, screen, tmp_path / "main.psd")

    assert report.hidden > 0
    hidden = [
        layer.name
        for layer in _walk(PSDImage.open(tmp_path / "main.psd"))
        if not layer.visible
    ]
    assert hidden, "a gear that excludes the selected page must hide its element"


def test_an_alpha_attribute_becomes_layer_opacity(tmp_path: Path) -> None:
    """``alpha`` is the editor's layer transparency, and a PSD layer has one."""
    reading = _project_with(
        tmp_path,
        display=(
            '<image id="n0" name="faded" src="rpic" xy="0,0" '
            'size="4,4" alpha="0.5"/>'
        ),
        resources='<image id="rpic" name="pic.png" path="/"/>',
        picture=True,
    )
    psd_write.write_screen(
        reading, reading.project.packages[0].components[0], tmp_path / "a.psd"
    )
    layer = next(
        layer
        for layer in _walk(PSDImage.open(tmp_path / "a.psd"))
        if layer.name == "faded"
    )
    assert 120 <= layer.opacity <= 135


def test_a_nine_slice_keeps_its_corners_while_stretching_the_middle() -> None:
    """Corners are copied pixel for pixel; the middle is resampled."""
    source = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    for y in range(10):
        for x in range(10):
            source.putpixel((x, y), (x * 20, y * 20, 0, 255))
    stretched = plan._nine_slice(source, flatten.Rect(0, 0, 30, 30), 2, 2, 2, 2)
    assert stretched.size == (30, 30)
    assert stretched.getpixel((0, 0)) == source.getpixel((0, 0))
    assert stretched.getpixel((29, 29)) == source.getpixel((9, 9))
    assert stretched.getpixel((29, 0)) == source.getpixel((9, 0))


def test_a_resource_may_not_escape_its_package(tmp_path: Path) -> None:
    """A resource name comes from the project being read, so it is checked."""
    reading = _project_with(
        tmp_path,
        display='<image id="n0" name="x" src="rpic" xy="0,0"/>',
        resources='<image id="rpic" name="../../escape.png" path="/"/>',
        picture=False,
    )
    package = reading.project.packages[0]
    resource = package.resources[0]
    with pytest.raises(ReadingError, match="outside the package directory"):
        reading.resource_file(package, resource)


@pytest.mark.slow  # writes the whole recorded project: 19s of PSD writing
def test_the_whole_recorded_project_writes(recorded, tmp_path: Path) -> None:
    """205 screens: each writes, reopens, and keeps its declared size."""
    written = 0
    for package in recorded.project.packages:
        for component in package.components:
            out = (
                tmp_path / package.name / (component.name.removesuffix(".xml") + ".psd")
            )
            psd_write.write_screen(recorded, component, out)
            assert PSDImage.open(out).size == component.size
            written += 1
    assert written == 205


def _project_with(
    root: Path,
    *,
    display: str,
    resources: str,
    picture: bool,
) -> Reading:
    """A one-package project on disk, for the behaviours a fixture cannot show."""
    package = root / "assets" / "pkg"
    package.mkdir(parents=True, exist_ok=True)
    (root / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>\n',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<packageDescription id="pkgpkpkp"><resources>'
        f'{resources}<component id="rcmp" name="A.xml" path="/"/>'
        "</resources>"
        '<publish name="p"/></packageDescription>\n',
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<component size="20,20"><displayList>{display}</displayList></component>\n',
        encoding="utf-8",
    )
    if picture:
        Image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(package / "pic.png")
    return read_project(root)


def test_a_chinese_name_reaches_the_place_photoshop_reads(tmp_path: Path) -> None:
    """A name lives in two fields; only the ``luni`` one survives as text.

    Measured before the fix: a product of 卡底/卡标题 opened as
    ``['Âç°Â∫ï', 'Âç°Ê†áÈ¢ò']``, because ``create_pixel_layer`` and
    ``create_group`` write the legacy Pascal name and nothing else -- the same
    defect that made 16 of the 18 committed products fail ``--check`` on names.
    """
    reading = _project_with(
        tmp_path,
        display=(
            '<image id="i1" name="卡底" src="rimg" xy="0,0" size="20,20"/>'
            '<image id="i2" name="卡标题" src="rimg" xy="0,0" size="4,4"/>'
        ),
        resources='<image id="rimg" name="pic.png" path="/"/>',
        picture=True,
    )
    out = tmp_path / "A.psd"
    psd_write.write_screen(reading, reading.project.packages[0].components[0], out)

    document = PSDImage.open(out)
    assert [layer.name for layer in document] == ["卡底", "卡标题"]
    for layer in _walk(document):
        assert (
            layer._record.tagged_blocks.get_data(Tag.UNICODE_LAYER_NAME) == layer.name
        )
