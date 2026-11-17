"""The demo corpus is three documents, so each of them is one package.

`art/screens/Main.psd`, `art/screens/Popup.psd` and `art/library/uiir-demo/uiir-demo.psd`
were split out of one whole-canvas document by `scripts/split_uiir_fgui_demo.sh`.  The
split is load-bearing, not tidying: a document is a package, so while the screen and the
library lived in one file the screen's icon button could only ever stay a local group.
Measured after the split, that placement is a cross-file instance carrying the text
override the artist wrote.

The leaf pixels are not re-checked here -- the split script copies layers instead of
redrawing them, and `scripts/split_uiir_fgui_demo.sh` records the receipts.
"""

from __future__ import annotations

from psd2ui import library
from psd2ui.uiir import build, roles

from .conftest import REPO_ROOT

SCREEN = REPO_ROOT / "art" / "screens" / "Main.psd"
POPUP = REPO_ROOT / "art" / "screens" / "Popup.psd"
KIT = REPO_ROOT / "art" / "library" / "uiir-demo" / "uiir-demo.psd"
KIT_PACKAGE = "uiir-demo"


def _kit_index() -> library.LibraryIndex:
    return library.scan(REPO_ROOT / "art" / "library", project_root=REPO_ROOT)


def _built(path) -> build.Built:
    return build.build(path, project_root=REPO_ROOT, library_index=_kit_index())


def test_each_document_is_a_package_named_by_its_path() -> None:
    assert roles.role_of(SCREEN) == roles.Role(roles.SCREEN, "Main", "Main")
    assert roles.role_of(POPUP) == roles.Role(roles.SCREEN, "Popup", "Popup")
    assert roles.role_of(KIT) == roles.Role(roles.LIBRARY, KIT_PACKAGE)


def test_the_kit_holds_the_two_drawn_controls_and_nothing_else() -> None:
    """`纯图` travels with `卡片` but is a plain layer, not a component."""
    entries = [entry.id for entry in _kit_index().components.values() if entry.package == KIT_PACKAGE]
    assert sorted(entries) == ["卡片", "图标按钮"]


def test_the_screen_uses_the_kits_across_files() -> None:
    """`UICommon` always worked -- it was its own file. `uiir-demo` is what the split won."""
    payload = _built(SCREEN).payload
    assert sorted(payload["packages"]) == ["Main", "UICommon", "uiir-demo"]
    copies = {
        reference["component_id"]: reference
        for reference in payload["references"].values()
        if "match" in reference
    }
    assert sorted(copies) == ["危险按钮", "图标按钮"]
    icon = copies["图标按钮"]
    assert payload["components"][icon["component"]]["package"] == KIT_PACKAGE
    assert icon["match"] == library.COPY_IDENTICAL
    assert icon["overrides"] == {"title": "复制"}


def test_the_second_screen_is_a_package_of_its_own() -> None:
    """Cropped to the popup: one screen, one package, and it borrows nothing."""
    built = _built(POPUP)
    assert list(built.payload["screens"]) == ["Popup"]
    assert built.payload["references"] == {}
    assert [screen.bbox for screen in built.documents[0].screens] == [(0, 0, 640, 400)]
