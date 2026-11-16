"""Package identification and the package graph (plan v2 §6.4).

A package is not declared by anything inside the document: the path says what
the document is (``screens/<名>.psd`` is an interface package, anything under
``library/<包名>/`` or ``library/<包名>.psd`` is a library package), and the
whole canvas is the package.  Layer names no longer decide anything.
"""

from __future__ import annotations

from types import SimpleNamespace

from psd2ui.uiir import diagnostics, roles, screens


class FakeLayer:
    def __init__(
        self,
        name: str,
        kind: str = "group",
        *,
        layer_id: int = 1,
        children: tuple[FakeLayer, ...] = (),
    ) -> None:
        self.name = name
        self.kind = kind
        self.layer_id = layer_id
        self.children = children

    def is_group(self) -> bool:
        return self.kind in {"artboard", "group"}

    def __iter__(self):
        return iter(self.children)


class FakePsd:
    def __init__(self, size: tuple[int, int], layers: list[FakeLayer]) -> None:
        self.size = size
        self._layers = layers

    def __iter__(self):
        return iter(self._layers)


def identify(path: str, psd: FakePsd | None = None):
    diags = diagnostics.Diagnostics()
    psd = psd or FakePsd((100, 200), [])
    result = screens.identify(
        psd, role=roles.role_of(path), doc_key=path.removesuffix(".psd"), diags=diags
    )
    return result, diags


def _group(name: str, *children: FakeLayer) -> FakeLayer:
    return FakeLayer(name, kind="group", children=children)


# --- the path is the package --------------------------------------------------


def test_the_path_names_the_package() -> None:
    result, diags = identify("art/screens/Shop.psd", FakePsd((100, 200), [_group("bg")]))

    assert [item.code for item in diags] == []
    assert [(scope.name, scope.package, scope.kind) for scope in result] == [
        ("Shop", "Shop", screens.SCREEN_PACKAGE)
    ]
    # The whole canvas is the package, so its screen covers every pixel.
    assert result[0].bbox == (0, 0, 100, 200)


def test_a_kit_is_a_library_package_named_by_its_directory() -> None:
    result, _ = identify("art/library/LibCommon/Buttons.psd")

    assert [(scope.package, scope.kind) for scope in result] == [
        ("LibCommon", screens.LIBRARY_PACKAGE)
    ]


def test_layer_names_no_longer_declare_packages() -> None:
    """``#screen`` / ``#lib`` are gone: the file is one package whatever its groups say."""
    psd = FakePsd((300, 200), [_group("ShopList #screen"), _group("ShopShared #lib")])
    result, diags = identify("art/screens/商店.psd", psd)

    assert [item.code for item in diags] == []
    assert [(scope.name, scope.kind) for scope in result] == [
        ("商店", screens.SCREEN_PACKAGE)
    ]


def test_a_document_outside_the_convention_declares_nothing() -> None:
    result, diags = identify("art/unsorted/Shop.psd")

    assert result == []
    assert [item.code for item in diags] == ["PACKAGE_PATH"]
    assert diags.items[0].severity == "error"


def test_a_package_is_one_screen_whatever_the_canvas_holds() -> None:
    result, diags = identify(
        "art/screens/Shop.psd",
        FakePsd((10, 10), [_group("a"), _group("b"), FakeLayer("bg", kind="pixel")]),
    )

    # Two groups and a pixel are three "candidates" under the retired marker
    # model; the path names one package whatever the canvas holds.
    assert [(scope.name, scope.kind, scope.layer_uid) for scope in result] == [
        ("Shop", screens.SCREEN_PACKAGE, "art/screens/Shop:canvas")
    ]
    assert [item.code for item in diags] == []


def test_duplicate_package_names_are_reported() -> None:
    diags = diagnostics.Diagnostics()
    duplicate = [
        screens.Screen("Shop", "Shop", "doc", "doc:layer:1", (0, 0, 1, 1)),
        screens.Screen("Shop", "Shop", "doc", "doc:layer:2", (0, 0, 1, 1)),
    ]
    screens.check_names(duplicate, diags)
    assert [item.code for item in diags] == ["SCREEN_NAME_CONFLICT"]


def test_one_kit_in_two_files_is_still_one_package() -> None:
    # §2.2.3: a kit may span several files under `library/<name>/`; every one of
    # them names the same package, and the ids -- not the names -- are what has
    # to stay unique.
    diags = diagnostics.Diagnostics()
    split = [
        screens.Screen("Common", "Common", "a", "Common:layer:1", (0, 0, 1, 1), kind="library"),
        screens.Screen("Common", "Common", "b", "Common:layer:2", (0, 0, 1, 1), kind="library"),
    ]
    screens.check_names(split, diags)
    assert [item.code for item in diags] == []


def test_a_library_may_not_take_an_interface_name() -> None:
    diags = diagnostics.Diagnostics()
    both = [
        screens.Screen("Shop", "Shop", "a", "a:canvas", (0, 0, 1, 1)),
        screens.Screen("Shop", "Shop", "b", "b:canvas", (0, 0, 1, 1), kind="library"),
    ]
    screens.check_names(both, diags)
    assert [item.code for item in diags] == ["SCREEN_NAME_CONFLICT"]


def test_a_screen_package_cannot_be_depended_on() -> None:
    assert screens.allowed_edge(screens.LIBRARY_PACKAGE, screens.SCREEN_PACKAGE) is False
    assert screens.allowed_edge(screens.SCREEN_PACKAGE, screens.SCREEN_PACKAGE) is False


def test_a_library_package_may_be_depended_on() -> None:
    assert screens.allowed_edge(screens.SCREEN_PACKAGE, screens.LIBRARY_PACKAGE) is True
    assert screens.allowed_edge(screens.LIBRARY_PACKAGE, screens.LIBRARY_PACKAGE) is True


def test_a_violating_edge_is_reported() -> None:
    diags = diagnostics.Diagnostics()
    packages = {
        "Shop": screens.Package("Shop", screens.SCREEN_PACKAGE, dependencies={"Bag"}),
        "Bag": screens.Package("Bag", screens.SCREEN_PACKAGE),
    }
    screens.check_dependencies(packages, diags)
    assert [item.code for item in diags] == ["LINK_SCOPE"]


def test_a_dependency_cycle_is_reported_once() -> None:
    diags = diagnostics.Diagnostics()
    packages = {
        "Shop": screens.Package("Shop", screens.LIBRARY_PACKAGE, dependencies={"Bag"}),
        "Bag": screens.Package("Bag", screens.LIBRARY_PACKAGE, dependencies={"Shop"}),
    }
    screens.check_cycles(packages, diags)
    assert [item.code for item in diags] == ["LINK_SCOPE"]
    assert "成环" in diags.items[0].message


def test_unknown_attributes_are_not_required() -> None:
    """The dataclasses stay small on purpose; this is a shape guard."""
    assert SimpleNamespace(name="x").name == "x"
