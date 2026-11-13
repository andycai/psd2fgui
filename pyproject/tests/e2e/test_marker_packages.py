"""A marker document is one PSD holding several packages.

The user's shape: ``商店.psd`` groups ``ShopList#screen``, ``ShopDetail#screen``
and ``ShopShared#lib``.  That is three FairyGUI packages -- two interfaces with a
``Screen`` component each, one library with components and no ``Screen`` -- and
none of the three is named after the file.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

pytestmark = pytest.mark.slow


def _solid(width: int, height: int, color: tuple[int, int, int, int]) -> Image.Image:
    return Image.new("RGBA", (width, height), color)


def _shop_psd(path: Path) -> Path:
    """``商店.psd``: two interface groups and one library group under a root."""
    psd = PSDImage.frompil(_solid(300, 200, (0, 0, 0, 0)))
    root = Group.new(psd, "RootUI")
    for name in ("ShopList #screen", "ShopDetail #screen"):
        screen = Group.new(root, name)
        PixelLayer.frompil(_solid(300, 200, (10, 10, 10, 255)), screen, "bg")
    kit = Group.new(root, "ShopShared #lib")
    button = Group.new(kit, "BtnBuy")
    PixelLayer.frompil(_solid(80, 30, (200, 0, 0, 255)), button, "plate")
    psd.save(path)
    return path


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Generate the FairyGUI project this module asserts on.

    Only the stages the fgui stage consumes are run.  A full ``run_build`` would
    also drive the Unity editor through ``05-ugui`` -- measured 22.5s of a 22.6s
    build, against 0.1s for these four stages together -- and nothing here reads
    the Unity or HTML products.
    """
    from psd2ui.commands import assets as assets_command
    from psd2ui.commands import classify as classify_command
    from psd2ui.commands import fgui as fgui_command
    from psd2ui.parse.pipeline import run_parse

    root = tmp_path_factory.mktemp("marker-packages")
    psd = _shop_psd(root / "商店.psd")
    out = root / "artifacts"
    run_parse(psd, out)
    classify_command.run_classify(str(out), mode="auto")
    assets_command.run_assets(str(out))
    fgui_command.run_fgui(str(out), str(root / "fguiproject"))
    return root / "fguiproject"


def test_one_package_per_marker_group(built: Path) -> None:
    packages = sorted(path.name for path in (built / "assets").iterdir() if path.is_dir())
    assert packages == ["ShopDetail", "ShopList", "ShopShared"]


def test_an_interface_package_keeps_its_screen_at_the_package_root(built: Path) -> None:
    for name in ("ShopList", "ShopDetail"):
        package = built / "assets" / name
        assert (package / "Screen.xml").is_file(), name
        registered = (package / "package.xml").read_text(encoding="utf-8")
        assert 'name="Screen.xml" path="/"' in registered, name


def test_a_library_package_has_no_screen_component(built: Path) -> None:
    shared = built / "assets" / "ShopShared"

    assert not (shared / "Screen.xml").exists()
    assert "Screen.xml" not in (shared / "package.xml").read_text(encoding="utf-8")


def test_a_library_component_lives_under_components(built: Path) -> None:
    shared = built / "assets" / "ShopShared"

    assert (shared / "components" / "BtnBuy.xml").is_file()
    assert 'name="BtnBuy.xml" path="/components/"' in (shared / "package.xml").read_text(
        encoding="utf-8"
    )
