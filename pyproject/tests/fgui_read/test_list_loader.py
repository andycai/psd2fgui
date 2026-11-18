"""A list shows its items and a loader shows the picture its url names.

Both elements were recorded as "a later slice" and drawn as nothing, which is the
wrong answer twice over: a ``<loader url=...>`` names a picture the project holds,
and a ``<list defaultItem=...>`` names the template its items are made of, so a
still image of the screen can show both.  Measured on the committed product:
Main/Screen.xml counted one list and two loaders as undrawn, and Common/7tf7bgmv,
Main/3lckok9a, Main/48lliky2 each counted a loader.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from psd2ui.fgui_read import plan, read_project

RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
BLUE = (0, 0, 255, 255)


def _project(root: Path) -> None:
    package = root / "assets" / "pkg"
    (package / "components").mkdir(parents=True)
    (root / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<image id="ricon" name="red.png" path="/"/>'
        '<image id="ricon2" name="green.png" path="/"/>'
        '<image id="rplate" name="blue.png" path="/"/>'
        '<component id="ritem" name="item.xml" path="/components/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    Image.new("RGBA", (10, 10), RED).save(package / "red.png")
    Image.new("RGBA", (10, 10), GREEN).save(package / "green.png")
    Image.new("RGBA", (100, 30), BLUE).save(package / "blue.png")
    (package / "components" / "item.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,30"><displayList>'
        '<image id="bg" name="底板" src="rplate" xy="0,0" size="100,30"/>'
        '<loader id="ic" name="icon" xy="2,2" size="10,10"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<loader id="l1" name="图" xy="0,0" size="20,20" url="ui://pkgpkpkpricon"/>'
        '<loader id="l2" name="空图" xy="30,0" size="20,20"/>'
        '<list id="li" name="列表" xy="0,30" size="100,70" '
        'defaultItem="ui://pkgpkpkpritem">'
        '<item icon="ui://pkgpkpkpricon"/>'
        '<item icon="ui://pkgpkpkpricon2"/>'
        "</list>"
        "</displayList></component>",
        encoding="utf-8",
    )


def _built(root: Path) -> plan.Plan:
    reading = read_project(root)
    screen = next(
        component
        for component in reading.project.packages[0].components
        if component.name == "A.xml"
    )
    return plan.build(reading, screen, text_mode="layers")


def _layer(built: plan.Plan, name: str) -> plan.Layer:
    found = [layer for layer in built.layers if layer.name == name]
    assert len(found) == 1, [layer.name for layer in built.layers]
    return found[0]


def test_a_loader_draws_the_picture_its_url_names(tmp_path: Path) -> None:
    _project(tmp_path)
    built = _built(tmp_path)
    drawn = _layer(built, "图")
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.size == (20, 20)
    assert drawn.image.convert("RGBA").getpixel((10, 10)) == RED


def test_a_loader_url_may_name_a_package_and_a_resource(tmp_path: Path) -> None:
    """The editor writes ``ui://<package name>/<resource name>`` as well as ids.

    Measured on the Plant project: ``<loader url="ui://Items/herotype1">`` names the
    package whose directory is ``Items`` and the resource ``herotype1.png`` -- 13
    such urls, and the component holding one is placed 184 times.  Reading only the
    id form left every one of them reported as a broken reference.
    """
    _project(tmp_path)
    _screen(
        tmp_path,
        '<loader id="l1" name="图" xy="0,0" size="20,20" url="ui://pkg/red"/>',
    )
    built = _built(tmp_path)
    drawn = _layer(built, "图")
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.convert("RGBA").getpixel((10, 10)) == RED
    assert built.undrawn == {}


def test_a_loader_pointing_at_a_component_draws_it(tmp_path: Path) -> None:
    """A loader may hold a component, which is then the picture it shows.

    Measured: 87 loaders in the Plant project name a component rather than an
    image.  Drawing nothing loses the whole template, so the loader takes the
    component's own size and places its display tree at its own origin.
    """
    _project(tmp_path)
    _screen(
        tmp_path,
        '<loader id="lc" name="模板" xy="0,10" size="100,30" '
        'url="ui://pkgpkpkpritem"/>',
    )
    built = _built(tmp_path)
    assert built.undrawn == {}
    drawn = _layer(built, "模板")
    assert isinstance(drawn, plan.Group)
    picture = drawn.children[0]
    assert isinstance(picture, plan.Picture)
    assert (picture.left, picture.top) == (0, 10)
    assert picture.image.convert("RGBA").getpixel((50, 15)) == BLUE


def _screen(root: Path, element: str) -> None:
    """Replace the fixture's screen with one holding a single *element*."""
    (root / "assets" / "pkg" / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100">'
        f"<displayList>{element}</displayList></component>",
        encoding="utf-8",
    )


def test_a_loader_with_no_url_is_counted_as_a_placeholder(tmp_path: Path) -> None:
    """A loader is filled at run time; with no url there is nothing to draw.

    That is not a gap: nothing was lost by drawing nothing, so it is counted
    apart from the elements this walk could not draw -- otherwise every project
    holding a runtime-filled icon would report itself incomplete.
    """
    _project(tmp_path)
    built = _built(tmp_path)
    assert [layer.name for layer in built.layers if layer.name == "空图"] == []
    assert built.placeholders == {"loader": 1}
    assert built.undrawn == {}


def test_an_editor_group_is_a_placeholder_not_a_gap(tmp_path: Path) -> None:
    """A group is a box drawn around siblings; its members place themselves."""
    _project(tmp_path)
    (tmp_path / "assets" / "pkg" / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<group id="g" name="组" xy="0,0" size="100,100"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    built = _built(tmp_path)
    assert built.layers == ()
    assert built.placeholders == {"group": 1}
    assert built.undrawn == {}


def test_a_list_places_one_template_per_item(tmp_path: Path) -> None:
    _project(tmp_path)
    built = _built(tmp_path)
    listed = _layer(built, "列表")
    assert isinstance(listed, plan.Group)
    assert [child.name for child in listed.children] == ["item1", "item2"]
    tops = []
    for child in listed.children:
        assert isinstance(child, plan.Group)
        plate = child.children[0]
        assert isinstance(plate, plan.Picture)
        tops.append(plate.top)
    assert tops == [30, 60]


def test_each_item_draws_the_template_with_its_own_picture(tmp_path: Path) -> None:
    """``<item icon=...>`` fills the template's ``icon`` loader, as the editor does."""
    _project(tmp_path)
    built = _built(tmp_path)
    listed = _layer(built, "列表")
    assert isinstance(listed, plan.Group)
    first, second = listed.children
    assert isinstance(first, plan.Group) and isinstance(second, plan.Group)
    plate, icon = first.children
    assert isinstance(plate, plan.Picture) and isinstance(icon, plan.Picture)
    assert plate.image.convert("RGBA").getpixel((50, 15)) == BLUE
    assert icon.image.convert("RGBA").getpixel((5, 5)) == RED
    other = second.children[1]
    assert isinstance(other, plan.Picture)
    assert other.image.convert("RGBA").getpixel((5, 5)) == GREEN


def test_a_list_with_no_template_is_counted(tmp_path: Path) -> None:
    _project(tmp_path)
    package = tmp_path / "assets" / "pkg"
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<list id="li" name="列表" xy="0,30" size="100,70"><item icon="x"/></list>'
        "</displayList></component>",
        encoding="utf-8",
    )
    built = _built(tmp_path)
    assert built.layers == ()
    assert "list" in built.undrawn, built.undrawn


def test_the_committed_product_draws_its_list_and_loaders() -> None:
    reading = read_project(Path(__file__).resolve().parents[3] / "fguiproject")
    screen = next(
        component
        for package in reading.project.packages
        for component in package.components
        if component.name == "Screen.xml" and package.id == "eb814be3"
    )
    built = plan.build(reading, screen, text_mode="layers")
    assert "list" not in built.undrawn, built.undrawn
    listed = _layer(built, "列表")
    assert isinstance(listed, plan.Group)
    assert len(listed.children) == 2


def _flow(root: Path, attrs: str, items: int) -> plan.Plan:
    """A screen holding one list of *items* empty items, for layout questions."""
    body = "".join("<item/>" for _ in range(items))
    (root / "assets" / "pkg" / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="400,400"><displayList>'
        f'<list id="li" name="列表" {attrs}>{body}</list>'
        "</displayList></component>",
        encoding="utf-8",
    )
    return _built(root)


def _item_origins(built: plan.Plan) -> list[tuple[int, int]]:
    listed = _layer(built, "列表")
    assert isinstance(listed, plan.Group)
    origins = []
    for child in listed.children:
        assert isinstance(child, plan.Group)
        plate = child.children[0]
        assert isinstance(plate, plan.Picture)
        origins.append((plate.left, plate.top))
    return origins


def test_a_flow_list_wraps_onto_the_next_line(tmp_path: Path) -> None:
    """``flow_hz`` puts ``lineItemCount`` items on a line, then starts a new one.

    Measured on the Bag project: BagView.itemList holds 23 items in a 7-per-line
    flow, and ListBag holds 32 -- the grid is the content of the window, so a
    walk that stops at "a later slice" leaves the product empty where the items
    belong.
    """
    _project(tmp_path)
    built = _flow(
        tmp_path,
        'xy="0,0" size="100,90" layout="flow_hz" lineItemCount="2" '
        'defaultItem="ui://pkgpkpkpritem"',
        5,
    )
    assert built.undrawn == {}, built.undrawn
    assert _item_origins(built) == [
        (0, 0),
        (100, 0),
        (0, 30),
        (100, 30),
        (0, 60),
    ]


def test_a_flow_list_wraps_where_the_list_runs_out_room(tmp_path: Path) -> None:
    """With no ``lineItemCount`` the line holds as many items as fit, gaps included."""
    _project(tmp_path)
    built = _flow(
        tmp_path,
        'xy="0,0" size="250,60" layout="flow_hz" defaultItem="ui://pkgpkpkpritem"',
        3,
    )
    assert _item_origins(built) == [(0, 0), (100, 0), (0, 30)]


def test_a_flow_list_measures_inside_its_margin(tmp_path: Path) -> None:
    """The list's margin is its inner padding, in the editor's own order.

    FGUI writes ``margin`` as top,bottom,left,right; ListBag uses "8,0,17,0", so
    reading it any other way would shift every item by the wrong amount.
    """
    _project(tmp_path)
    built = _flow(
        tmp_path,
        'xy="0,0" size="250,60" layout="flow_hz" margin="8,0,17,0" '
        'defaultItem="ui://pkgpkpkpritem"',
        3,
    )
    assert _item_origins(built) == [(17, 8), (117, 8), (17, 38)]


def test_a_vertical_flow_fills_columns(tmp_path: Path) -> None:
    _project(tmp_path)
    built = _flow(
        tmp_path,
        'xy="0,0" size="200,90" layout="flow_vt" lineItemCount="2" '
        'defaultItem="ui://pkgpkpkpritem"',
        3,
    )
    assert _item_origins(built) == [(0, 0), (0, 30), (100, 0)]
