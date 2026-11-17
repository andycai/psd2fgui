"""A placement that names another package's component draws that component.

The editor writes a shared-library instance as ``src`` + ``fileName`` + ``pkg``,
and the forward direction produces exactly that shape for a component used by
more than one screen (``docs/psd-spec.md`` §2.7).  A reverse direction that only
looked in the placing package's own table therefore dropped the whole subtree of
its own forward output -- measured on the committed product: ``Main/Screen.xml``
lost 危险按钮 and 图标按钮引用, with the gap reported as ``missingComponent``.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from psd_tools import PSDImage

from psd2ui.fgui_read import check, flatten, model, plan, psd_write, read_project

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"


def _screen(reading, name: str) -> model.Component:
    for package in reading.project.packages:
        for component in package.components:
            if component.name == name:
                return component
    raise AssertionError(f"no component named {name}")


def _project(root: Path) -> None:
    """A two-package project: Shop places a button that lives in Kit."""
    (root / "p.fairy").write_text(
        '<?xml version="1.0"?><projectDescription id="11111111" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    shop = root / "assets" / "Shop"
    kit = root / "assets" / "Kit"
    (shop / "components").mkdir(parents=True)
    (kit / "components").mkdir(parents=True)
    (kit / "images").mkdir(parents=True)
    Image.new("RGBA", (8, 8), (0, 128, 255, 255)).save(kit / "images" / "plate.png")
    (kit / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="22222222"><resources>'
        '<image id="rplate00" name="plate.png" path="/images/"/>'
        '<component id="btn01" name="btn01.xml" path="/components/" exported="true"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (kit / "components" / "btn01.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="20,20"><displayList>'
        '<image id="i1" name="plate" src="rplate00" xy="0,0" size="20,20"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    (shop / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="11111111"><resources>'
        '<component id="screen1" name="Screen.xml" path="/"/>'
        '<image id="rbg00000" name="bg.png" path="/images/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (shop / "images").mkdir(parents=True)
    Image.new("RGBA", (100, 100), (255, 255, 255, 255)).save(
        shop / "images" / "bg.png"
    )
    (shop / "Screen.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<image id="bg" name="bg" src="rbg00000" xy="0,0" size="100,100"/>'
        '<component id="inst01" name="buy" src="btn01" pkg="22222222" '
        'fileName="components/btn01.xml" xy="40,40" size="20,20"/>'
        "</displayList></component>",
        encoding="utf-8",
    )


def test_a_foreign_component_is_resolved_not_dropped(tmp_path: Path) -> None:
    _project(tmp_path)
    reading = read_project(tmp_path)
    findings = flatten.Findings()

    placed = flatten.flatten(reading, _screen(reading, "Screen.xml"), findings)

    assert findings.missing_component == {}
    buy = placed[-1]
    assert buy.component is not None, "the placement names Kit's button"
    assert [child.tag for child in buy.children] == ["image"]
    # The subtree's own resources belong to Kit, or the writer would look for
    # plate.png inside Shop.
    assert {child.package_id for child in buy.children} == {"22222222"}


def test_a_foreign_subtree_is_written_with_its_picture(tmp_path: Path) -> None:
    _project(tmp_path)
    reading = read_project(tmp_path)
    built = plan.build(reading, _screen(reading, "Screen.xml"), text_findings=None)
    out = tmp_path / "Screen.psd"
    psd_write.write_plan(built, out, screen="Screen.xml")

    assert check.check(built, out) == []
    document = PSDImage.open(out)
    group = next(layer for layer in document if layer.name == "buy")
    plate = list(group)[0]  # type: ignore[arg-type]
    pixels = plate.topil().convert("RGBA")
    assert pixels.size == (20, 20)
    assert pixels.getpixel((10, 10)) == (0, 128, 255, 255)


def test_the_committed_product_has_no_missing_component() -> None:
    """The two cross-package placements the forward direction wrote resolve."""
    reading = read_project(PRODUCT)
    findings = flatten.Findings()
    flatten.flatten(reading, _screen(reading, "Screen.xml"), findings)

    assert findings.missing_component == {}
