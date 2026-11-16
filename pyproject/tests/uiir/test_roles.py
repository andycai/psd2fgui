"""The document's role comes from its path and from nothing else (2026-11-16 §1).

Three rules: ``library/<X>/`` is one library package ``X``, ``library/<X>.psd`` is
a library package ``X``, ``screens/**/<X>.psd`` is a screen package ``X``.
Anything else declares nothing, and a caller reports that instead of guessing.
"""

from __future__ import annotations

import pytest

from psd2ui.uiir import roles


@pytest.mark.parametrize(
    ("path", "kind", "package"),
    [
        # A file in a library directory: the directory names the package.
        ("art/library/LibCommon/Buttons.psd", roles.LIBRARY, "LibCommon"),
        # The same document as a key, which carries no suffix.
        ("art/library/LibCommon/Buttons", roles.LIBRARY, "LibCommon"),
        # A kit saved as one file: the file names the package.
        ("art/library/LibBackgrounds.psd", roles.LIBRARY, "LibBackgrounds"),
        # Screens are named by their file; directories are organisational.
        ("art/screens/Setting.psd", roles.SCREEN, "Setting"),
        ("art/screens/Shop/ShopMain.psd", roles.SCREEN, "ShopMain"),
        ("art/screens/Shop/Setting", roles.SCREEN, "Setting"),
        # A Chinese name is a legal package name; it is a naming problem, not a
        # placement one, and the naming rules report it separately.
        ("art/screens/仓库.psd", roles.SCREEN, "仓库"),
        # The nearer convention wins: this file is a screen inside a kit folder.
        ("art/library/kit/screens/Shop.psd", roles.SCREEN, "Shop"),
    ],
)
def test_a_path_declares_one_package(path: str, kind: str, package: str) -> None:
    assert roles.role_of(path) == roles.Role(kind, package)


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
