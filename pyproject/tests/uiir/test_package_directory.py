"""A directory under ``screens/`` is one package, with one screen per file.

`art/screens/Shop/ShopMain.psd` and `ShopDetail.psd` are two interfaces of the
package `Shop`: the pages of one module share the package's components and
pictures, which is why the artist groups them in a directory.  A file placed
directly in ``screens/`` stays a package of its own, so `screens/Setting.psd` is
one package holding one screen.

The corpus has no such directory yet, so both documents are copied from
`Popup.psd`: the rule is about paths, and a copy keeps pixels out of this file's
business.

Measured on the copies below: one package named for the directory, two screens
named for their files, each description written at the package root and exported.
"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as element_tree

from psd2ui.commands.uiir import run_uiir
from psd2ui.generate.fgui_ir import generator
from psd2ui.uiir import build, roles

from .conftest import REPO_ROOT

POPUP = REPO_ROOT / "art" / "screens" / "Popup.psd"


def _shop(tmp_path) -> tuple:
    """Two documents of one package, and the project root they live in."""
    root = tmp_path / "project"
    for name in ("ShopMain", "ShopDetail"):
        target = root / "art" / "screens" / "Shop" / f"{name}.psd"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(POPUP, target)
    return root, root / "art" / "screens" / "Shop" / "ShopMain.psd"


def test_the_directory_siblings_are_the_package(tmp_path) -> None:
    """Naming one file builds the package, so the run reads its siblings too."""
    root, one = _shop(tmp_path)

    assert roles.role_of(one.relative_to(root)) == roles.Role(roles.SCREEN, "Shop", "ShopMain")
    assert [path.name for path in roles.package_paths(one, project_root=root)] == [
        "ShopDetail.psd",
        "ShopMain.psd",
    ]


def test_a_file_directly_under_screens_is_a_package_of_its_own(tmp_path) -> None:
    root = tmp_path / "project"
    alone = root / "art" / "screens" / "Setting.psd"
    alone.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(POPUP, alone)

    assert roles.role_of(alone.relative_to(root)) == roles.Role(roles.SCREEN, "Setting", "Setting")
    assert roles.package_paths(alone, project_root=root) == (alone,)


def test_one_build_puts_both_documents_in_one_package(tmp_path) -> None:
    root, one = _shop(tmp_path)

    payload = build.build(one, project_root=root).payload

    assert sorted(payload["packages"]) == ["Shop"]
    assert sorted(payload["screens"]) == ["Shop/ShopDetail", "Shop/ShopMain"]
    roots = {record["root"] for record in payload["screens"].values()}
    for key in sorted(roots):
        assert payload["components"][key]["package"] == "Shop"
        assert payload["components"][key]["kind"] == "screen"


def test_every_screen_is_described_at_the_package_root_and_exported(tmp_path) -> None:
    """Two screens must not share one file, and both have to be openable."""
    root, one = _shop(tmp_path)
    out = tmp_path / "out"
    assert run_uiir(psd_path=one, out_dir=out, project_root=root, assets=True) == 0

    report = generator.generate(out, tmp_path / "fguiproject")

    package_dir = tmp_path / "fguiproject" / "assets" / "Shop"
    assert (package_dir / "ShopMain.xml").is_file()
    assert (package_dir / "ShopDetail.xml").is_file()
    assert not list((package_dir / "components").glob("ShopMain.xml"))

    # Parsed file is the product this stage just wrote into the project
    # directory, not third-party input (same reason as `verify/assembly.py`).
    resources = element_tree.parse(package_dir / "package.xml").getroot().find(  # noqa: S314
        "resources"
    )
    assert resources is not None
    entries = {
        item.get("name"): (item.get("path"), item.get("exported"))
        for item in resources
        if item.tag != "image"
    }
    assert entries["ShopMain.xml"] == ("/", "true")
    assert entries["ShopDetail.xml"] == ("/", "true")

    block = next(item for item in report["packages"] if item["package"] == "Shop")
    assert sorted(screen["component"] for screen in block["screens"]) == [
        "assets/Shop/ShopDetail.xml",
        "assets/Shop/ShopMain.xml",
    ]
    # The run still names one entry: the first screen in package order.
    assert report["screen"]["package"] == "Shop"
