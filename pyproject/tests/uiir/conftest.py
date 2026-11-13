"""Fixtures for the FGUI semantic layer.

The real corpus is thin: ``art/screens/ugui-demo.psd`` has layer ids but no smart objects or
artboards, and ``psd2fgui-master/test/test.psd`` has embedded smart objects with
repeated uids.  Everything else is built here with psd-tools' writer, which is
also how the "third-party PSD without ``lyid``" case is produced.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import Tag

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"
SO_PSD = REPO_ROOT / "Tools" / "psd2fgui-master" / "test" / "test.psd"


def _solid(width: int, height: int, color: tuple[int, int, int, int]) -> Image.Image:
    return Image.new("RGBA", (width, height), color)


def make_psd(
    path: Path,
    *,
    size: tuple[int, int] = (64, 64),
    groups: dict[str, list[str]] | None = None,
    layers: Iterable[str] = (),
    layer_ids: dict[str, int] | None = None,
) -> Path:
    """Write a small PSD with named groups and pixel layers.

    ``layer_ids`` assigns a ``lyid`` per name; a name that is absent keeps the
    psd-tools default of ``-1``, which is how a partially-identified document is
    built for the ``LAYER_ID_MISSING`` case.
    """
    psd = PSDImage.frompil(_solid(*size, (0, 0, 0, 0)))
    layer_ids = layer_ids or {}

    def add(parent: Any, name: str) -> Any:
        layer = PixelLayer.frompil(_solid(4, 4, (255, 0, 0, 255)), parent, name)
        if name in layer_ids:
            layer._record.tagged_blocks.set_data(Tag.LAYER_ID, layer_ids[name])
        return layer

    for name in layers:
        add(psd, name)
    for group_name, children in (groups or {}).items():
        group = Group.new(psd, group_name)
        if group_name in layer_ids:
            group._record.tagged_blocks.set_data(Tag.LAYER_ID, layer_ids[group_name])
        for child in children:
            add(group, child)
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


def patch_layer_ids(source: Path, target: Path, replacements: dict[str, int]) -> Path:
    """Copy *source* and overwrite the ``lyid`` of the named layers."""
    psd = PSDImage.open(source)
    for layer in psd.descendants():
        if layer.name in replacements:
            layer._record.tagged_blocks.set_data(Tag.LAYER_ID, replacements[layer.name])
    target.parent.mkdir(parents=True, exist_ok=True)
    psd.save(target)
    return target


@pytest.fixture
def demo_psd() -> Path:
    return DEMO_PSD


@pytest.fixture
def so_psd() -> Path:
    """Embedded smart objects, from the third-party psd2fgui sample.

    The 10 MB sample is not vendored; a checkout without it skips these tests
    instead of failing, and the delivery note records the gap.
    """
    if not SO_PSD.exists():
        pytest.skip("psd2fgui 的 test.psd 不在工作区（未随仓库分发）")
    return SO_PSD


@pytest.fixture
def no_lyid_psd(tmp_path: Path) -> Path:
    """A third-party document: no ``lyid`` blocks at all."""
    return make_psd(tmp_path / "art" / "screens" / "ThirdParty.psd", layers=["bg", "title"])


def drop_layer_id(source: Path, target: Path, name: str) -> Path:
    """Remove one layer's ``lyid`` block, producing a partial-identity document."""
    psd = PSDImage.open(source)
    layer = next(item for item in psd.descendants() if item.name == name)
    del layer._record.tagged_blocks[Tag.LAYER_ID]
    target.parent.mkdir(parents=True, exist_ok=True)
    psd.save(target)
    return target


@pytest.fixture
def partial_lyid_psd(tmp_path: Path) -> Path:
    """One layer identified, one not -- the case that must block."""
    source = make_psd(
        tmp_path / "art" / "screens" / "Partial.psd",
        layers=["with-id", "without-id"],
        layer_ids={"with-id": 7, "without-id": 8},
    )
    return drop_layer_id(source, source, "without-id")


@pytest.fixture
def duplicate_lyid_psd(tmp_path: Path) -> Path:
    """Two layers claiming the same id, built by patching a real document."""
    return patch_layer_ids(DEMO_PSD, tmp_path / "art" / "screens" / "Dup.psd", {"BgColor.fillcolor": 646})


@pytest.fixture
def two_screens_psd(tmp_path: Path) -> Path:
    """A multi-screen document using the ``#screen`` rung of the ladder."""
    return make_psd(
        tmp_path / "art" / "screens" / "Multi.psd",
        groups={"WndShopMain #screen": ["bg"], "WndShopBuy #screen": ["panel"]},
        layer_ids={
            "WndShopMain #screen": 10,
            "WndShopBuy #screen": 11,
            "bg": 12,
            "panel": 13,
        },
    )


@pytest.fixture
def ambiguous_screen_psd(tmp_path: Path) -> Path:
    """A ``#screen`` document with content outside every screen group."""
    return make_psd(
        tmp_path / "art" / "screens" / "Ambiguous.psd",
        groups={"WndA #screen": ["bg"], "WndB #screen": ["panel"]},
        layers=["stray"],
        layer_ids={"WndA #screen": 20, "WndB #screen": 21, "bg": 22, "panel": 23, "stray": 24},
    )


@pytest.fixture
def adjustment_psd(tmp_path: Path) -> Path:
    """A document containing a genuine adjustment layer.

    psd-tools cannot *construct* an adjustment layer (its record needs data the
    writer does not produce), but it can write a tagged block onto an existing
    layer -- and on read that tag makes psd-tools build an ``Invert`` instance,
    which is exactly what Photoshop-saved documents produce. The merged image is
    replaced with a flat one so saving does not try to composite the adjustment.
    """
    from PIL import Image
    from psd_tools.api.adjustments import TYPES

    psd = PSDImage.open(DEMO_PSD)
    psd._record.image_data = PSDImage.frompil(
        Image.new("RGBA", psd.size, (0, 0, 0, 0))
    )._record.image_data
    layer = next(item for item in psd.descendants() if item.kind == "pixel")
    key = next(name for name, cls in TYPES.items() if cls.__name__ == "Invert")
    layer._record.tagged_blocks.set_data(key)
    layer.name = "invert-adjustment"

    target = tmp_path / "art" / "screens" / "Adjust.psd"
    target.parent.mkdir(parents=True, exist_ok=True)
    psd.save(target)
    return target


@pytest.fixture
def marker_conflict_psd(tmp_path: Path) -> Path:
    return make_psd(
        tmp_path / "art" / "screens" / "Marker.psd",
        groups={"BadButton #btn #list": ["base"]},
        layer_ids={"BadButton #btn #list": 30, "base": 31},
    )


@pytest.fixture
def screen_lib_conflict_psd(tmp_path: Path) -> Path:
    """One group claiming to be both an interface and a library package."""
    return make_psd(
        tmp_path / "art" / "screens" / "Both.psd",
        groups={"Thing #screen #lib": ["bg"]},
        layer_ids={"Thing #screen #lib": 40, "bg": 41},
    )
