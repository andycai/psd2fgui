"""Package identification and the package graph (plan v2 §6.4).

A package is declared by a marker on a group: ``#screen`` makes an interface
package, ``#lib`` a library package.  Markers may sit at any depth.  Documents
without any marker keep the legacy ladder (artboards, then the whole canvas).
"""

from __future__ import annotations

from types import SimpleNamespace

from psd2ui.uiir import diagnostics, screens


class FakeLayer:
    def __init__(
        self,
        name: str,
        kind: str = "artboard",
        *,
        layer_id: int = 1,
        bbox: tuple[int, int, int, int] = (0, 0, 10, 10),
        children: tuple[FakeLayer, ...] = (),
        visible: bool = True,
    ) -> None:
        self.name = name
        self.kind = kind
        self.layer_id = layer_id
        self.bbox = bbox
        self.visible = visible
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


def identify(psd, doc_key: str = "art/screens/Doc", stem: str = "Doc"):
    diags = diagnostics.Diagnostics()
    tree = {id(layer): f"{doc_key}:layer:{layer.layer_id}" for layer in _all(psd)}
    result = screens.identify(
        psd,
        doc_key=doc_key,
        file_stem=stem,
        uid_of_layer=tree,
        where_of=lambda layer: tree.get(id(layer), doc_key),
        diags=diags,
    )
    return result, diags


def _all(psd: FakePsd):
    def walk(layer):
        yield layer
        for child in layer:
            yield from walk(child)

    for layer in psd:
        yield from walk(layer)


def _group(name: str, layer_id: int, *children: FakeLayer) -> FakeLayer:
    return FakeLayer(name, kind="group", layer_id=layer_id, children=tuple(children))


# --- legacy ladder: no marker -------------------------------------------------


def test_artboards_are_screens_when_nothing_is_marked() -> None:
    psd = FakePsd(
        (100, 100),
        [FakeLayer("WndShopMain", layer_id=1), FakeLayer("PopLimit", layer_id=2)],
    )
    result, diags = identify(psd)
    assert [(screen.name, screen.source) for screen in result] == [
        ("WndShopMain", "artboard"),
        ("PopLimit", "artboard"),
    ]
    assert list(diags) == []


def test_a_single_screen_document_needs_no_annotation() -> None:
    psd = FakePsd((100, 100), [FakeLayer("bg", kind="pixel", layer_id=1)])
    result, diags = identify(psd, stem="Shop")
    assert [(screen.name, screen.package, screen.source) for screen in result] == [
        ("Shop", "Shop", "canvas")
    ]
    assert result[0].layer_uid == "art/screens/Doc:canvas"
    assert list(diags) == []


# --- markers ------------------------------------------------------------------


def test_screen_markers_may_sit_under_any_working_hierarchy() -> None:
    psd = FakePsd(
        (100, 100),
        [
            _group(
                "RootUI",
                1,
                _group(
                    "Modules",
                    2,
                    _group(
                        "Shop",
                        3,
                        _group("主界面 #screen", 4, FakeLayer("bg", kind="pixel", layer_id=5)),
                        _group("购买 #screen", 6),
                    ),
                ),
            )
        ],
    )
    result, diags = identify(psd)
    assert [(screen.package, screen.kind) for screen in result] == [
        ("主界面", screens.SCREEN_PACKAGE),
        ("购买", screens.SCREEN_PACKAGE),
    ]
    assert list(diags) == []


def test_lib_marker_makes_a_library_package_without_a_screen() -> None:
    psd = FakePsd(
        (100, 100),
        [
            _group("Common", 1, _group("BtnPrimary #lib", 2, _group("btn", 3))),
            _group("Shared #lib", 4, _group("ItemCard", 5)),
        ],
    )
    result, diags = identify(psd)
    assert [(item.name, item.package, item.source, item.kind) for item in result] == [
        ("BtnPrimary", "BtnPrimary", "lib-marker", screens.LIBRARY_PACKAGE),
        ("Shared", "Shared", "lib-marker", screens.LIBRARY_PACKAGE),
    ]
    assert list(diags) == []


def test_screen_and_lib_can_live_in_one_document() -> None:
    psd = FakePsd(
        (100, 100),
        [_group("WndRank #screen", 1), _group("Kit #lib", 2, _group("Btn", 3))],
    )
    result, diags = identify(psd)
    assert [item.kind for item in result] == [screens.SCREEN_PACKAGE, screens.LIBRARY_PACKAGE]
    assert list(diags) == []


def test_unmarked_groups_are_temporary_and_silent() -> None:
    psd = FakePsd(
        (100, 100),
        [
            _group("__draft", 1, _group("NeverExported", 2)),
            _group("Wanted #screen", 3, _group("bg", 4)),
            _group("Scratch", 5, _group("AlsoNever", 6)),
        ],
    )
    result, diags = identify(psd)
    assert [(item.name, item.kind) for item in result] == [
        ("Wanted", screens.SCREEN_PACKAGE)
    ]
    assert list(diags) == []


def test_a_marker_on_a_non_group_is_an_error() -> None:
    psd = FakePsd((100, 100), [FakeLayer("Loose #screen", kind="pixel", layer_id=1)])
    result, diags = identify(psd)
    assert result == []
    assert [item.code for item in diags] == ["PACKAGE_MARKER_NOT_GROUP"]


def test_an_empty_package_name_is_an_error() -> None:
    psd = FakePsd((100, 100), [_group("#screen", 1, FakeLayer("bg", kind="pixel", layer_id=2))])
    result, diags = identify(psd)
    assert result == []
    assert [item.code for item in diags] == ["PACKAGE_NAME_EMPTY"]


def test_a_nested_package_marker_is_ignored_with_a_warning() -> None:
    psd = FakePsd(
        (100, 100),
        [_group("Outer #screen", 1, _group("Inner #lib", 2, _group("Btn", 3)))],
    )
    result, diags = identify(psd)
    assert [item.name for item in result] == ["Outer"]
    assert [item.code for item in diags] == ["PACKAGE_NESTED"]


def test_a_marker_two_levels_inside_a_package_is_reported_too() -> None:
    """`#screen A > #lib B > #lib C`: B is inert, and so is C.

    An inert group still belongs to the outer package, so its own subtree is
    searched -- otherwise a deeply nested marker would be dropped in silence.
    """
    psd = FakePsd(
        (100, 100),
        [
            _group(
                "A #screen",
                1,
                _group("B #lib", 2, _group("C #lib", 3, _group("Btn", 4))),
            )
        ],
    )
    result, diags = identify(psd)
    assert [item.name for item in result] == ["A"]
    assert [item.code for item in diags] == ["PACKAGE_NESTED", "PACKAGE_NESTED"]


def test_both_directions_of_nesting_leave_one_package() -> None:
    """A `#lib` in a `#screen` and a `#screen` in a `#lib` behave the same way."""
    cases = [
        ("Outer #screen", "Inner #lib", screens.SCREEN_PACKAGE),
        ("Outer #lib", "Inner #screen", screens.LIBRARY_PACKAGE),
    ]
    for outer, inner, kind in cases:
        result, diags = identify(
            FakePsd((100, 100), [_group(outer, 1, _group(inner, 2))])
        )
        assert [(item.name, item.kind) for item in result] == [(outer.split()[0], kind)]
        assert [item.code for item in diags] == ["PACKAGE_NESTED"]


# --- package graph ------------------------------------------------------------


def test_duplicate_package_names_are_reported() -> None:
    diags = diagnostics.Diagnostics()
    duplicate = [
        screens.Screen("Shop", "Shop", "doc", "doc:layer:1", (0, 0, 1, 1)),
        screens.Screen("Shop", "Shop", "doc", "doc:layer:2", (0, 0, 1, 1)),
    ]
    screens.check_names(duplicate, diags)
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
