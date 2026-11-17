"""The document's role comes from its path and from nothing else (2026-11-16 §1).

Four rules: ``library/<X>/`` is one library package ``X``, ``library/<X>.psd`` is
a library package ``X``, ``screens/<X>.psd`` is a screen package ``X`` holding the
screen ``X``, and ``screens/<X>/<Y>.psd`` is the screen ``Y`` of the screen
package ``X``.  Anything else declares nothing, and a caller reports that instead
of guessing.
"""

from __future__ import annotations

import pytest

from psd2ui.uiir import roles


@pytest.mark.parametrize(
    ("path", "kind", "package", "screen"),
    [
        # A file in a library directory: the directory names the package, and a
        # library draws components rather than a screen.
        ("art/library/LibCommon/Buttons.psd", roles.LIBRARY, "LibCommon", None),
        # The same document as a key, which carries no suffix.
        ("art/library/LibCommon/Buttons", roles.LIBRARY, "LibCommon", None),
        # A kit saved as one file: the file names the package.
        ("art/library/LibBackgrounds.psd", roles.LIBRARY, "LibBackgrounds", None),
        # A screen beside no directory: one file, one package, one screen, and
        # the screen borrows the package's name.
        ("art/screens/Setting.psd", roles.SCREEN, "Setting", "Setting"),
        # A screen in a directory: the directory is the package and the file is
        # the screen, so one package holds two screens.
        ("art/screens/Shop/ShopMain.psd", roles.SCREEN, "Shop", "ShopMain"),
        ("art/screens/Shop/ShopDetail.psd", roles.SCREEN, "Shop", "ShopDetail"),
        ("art/screens/Shop/Setting", roles.SCREEN, "Shop", "Setting"),
        # A Chinese name is a legal package name; it is a naming problem, not a
        # placement one, and the naming rules report it separately.
        ("art/screens/仓库.psd", roles.SCREEN, "仓库", "仓库"),
        ("art/screens/商店/详情.psd", roles.SCREEN, "商店", "详情"),
        # The nearer convention wins: this file is a screen inside a kit folder.
        ("art/library/kit/screens/Shop.psd", roles.SCREEN, "Shop", "Shop"),
    ],
)
def test_a_path_declares_one_package(
    path: str, kind: str, package: str, screen: str | None
) -> None:
    assert roles.role_of(path) == roles.Role(kind, package, screen)


@pytest.mark.parametrize(
    "path",
    [
        "art/unsorted/Shop.psd",
        "Shop.psd",
        "art/library.psd",
        "art/library",
        "library",
    ],
)
def test_a_path_outside_both_conventions_declares_nothing(path: str) -> None:
    assert roles.role_of(path) is None
