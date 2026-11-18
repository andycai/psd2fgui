"""What a bitmap layer is, and what "there is nothing here" means.

Two things a plan decides before either writer runs:

* a bitmap layer **is its ink**.  The declared rect of a picture can include a
  transparent margin -- a shape whose fill is missing, an icon with padding, a
  picture clipped down to a sliver -- and a product that kept the margin would
  put the visible pixels somewhere else than the design does.  PhotoCraft
  rasterises a placed picture and trims the margin anyway, so the two writers
  could otherwise disagree about the same box.
* an element whose artwork is blank is a *placeholder*, not a gap.  The editor
  shows nothing there either, so writing nothing is faithful and reporting it
  would make a correct restore look incomplete.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from psd2ui.fgui_read import flatten, plan, read_project

RED = (255, 0, 0, 255)
CLEAR = (0, 0, 0, 0)


def _project(root: Path, element: str, image: Image.Image | None = None) -> None:
    package = root / "assets" / "pkg"
    package.mkdir(parents=True)
    (root / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<image id="rpic" name="art.png" path="/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (image if image is not None else Image.new("RGBA", (10, 10), RED)).save(
        package / "art.png"
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        f"{element}"
        "</displayList></component>",
        encoding="utf-8",
    )


def _plan(root: Path) -> plan.Plan:
    reading = read_project(root)
    component = next(
        c for c in reading.project.packages[0].components if c.name == "A.xml"
    )
    return plan.build(
        reading, component, text_mode="layers", findings=flatten.Findings()
    )


def _right_half() -> Image.Image:
    """20x20 with ink only in its right half -- a picture with a margin."""
    image = Image.new("RGBA", (20, 20), CLEAR)
    image.paste(RED, (10, 0, 20, 20))
    return image


def test_a_picture_an_enclosing_clip_hides_is_a_placeholder(tmp_path: Path) -> None:
    """A list scrolled past its last visible row still places every item.

    Those items are outside the box that shows them, so the product has nothing
    to show -- the same as the editor, which clips them too.  Counting them as
    gaps made a screen report twelve missing loaders that are simply scrolled
    out of view.
    """
    package = tmp_path / "assets" / "pkg"
    package.mkdir(parents=True)
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<image id="rpic" name="art.png" path="/"/>'
        '<component id="rclip" name="B.xml" path="/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    Image.new("RGBA", (10, 10), RED).save(package / "art.png")
    (package / "B.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<component size="20,20" overflow="hidden"><displayList>'
        '<image id="i" name="远" src="rpic" xy="100,100" size="10,10"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<component size="100,100"><displayList>'
        '<component id="c" name="裁" src="rclip" xy="0,0" size="20,20"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    built = _plan(tmp_path)
    assert built.layers == ()
    assert built.undrawn == {}
    assert built.placeholders == {"image": 1}


def test_a_picture_lands_where_its_ink_sits(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<image id="i" name="图" src="rpic" xy="5,5" size="20,20"/>',
        image=_right_half(),
    )
    built = _plan(tmp_path)
    drawn = built.layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.left == 15, "the ink starts 10 into the picture, not at its edge"
    assert drawn.top == 5
    assert drawn.image.size == (10, 20)


def test_a_picture_with_nothing_to_show_is_a_placeholder(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<image id="i" name="图" src="rpic" xy="5,5" size="10,10"/>',
        image=Image.new("RGBA", (10, 10), CLEAR),
    )
    built = _plan(tmp_path)
    assert built.layers == ()
    assert built.placeholders == {"image": 1}
    assert built.undrawn == {}, "the source is blank here too, so nothing is lost"


def test_a_shape_the_editor_left_empty_is_a_placeholder(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<graph id="g" name="底" xy="5,5" size="0,0" type="rect" fillColor="#ff0000"/>',
    )
    built = _plan(tmp_path)
    assert built.layers == ()
    assert built.placeholders == {"graph": 1}
    assert built.undrawn == {}


def test_an_eclipse_is_drawn(tmp_path: Path) -> None:
    """The editor spells it ``eclipse``; a renderer that only knows ``ellipse``
    silently drops every rounded plate in the project."""
    _project(
        tmp_path,
        '<graph id="g" name="圆" xy="0,0" size="14,28" type="eclipse" fillColor="#ff0000"/>',
    )
    built = _plan(tmp_path)
    assert built.undrawn == {}
    drawn = built.layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.getpixel((7, 14)) == RED


def test_a_regular_polygon_is_drawn(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<graph id="g" name="三角" xy="0,0" size="100,100" type="regular_polygon" '
        'sides="3" fillColor="#ff0000"/>',
    )
    built = _plan(tmp_path)
    assert built.undrawn == {}
    drawn = built.layers[0]
    assert isinstance(drawn, plan.Picture)
    middle = (drawn.image.width // 2, drawn.image.height * 3 // 4)
    assert drawn.image.getpixel(middle) == RED


def test_a_text_url_uses_the_face_the_project_ships(tmp_path: Path) -> None:
    """A ``ui://`` font url names a resource inside the project, not a system face.

    The project ships the TTFs its texts ask for (``assets/Font/TTF/*.ttf`` in the
    Plant project, and the font url is placed hundreds of times), so resolving the
    url through the package table is what stands between the product and the real
    face.
    """
    package = tmp_path / "assets" / "pkg"
    (package / "TTF").mkdir(parents=True)
    (package / "TTF" / "Face.ttf").write_bytes(b"")
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<font id="rfnt" name="Face.ttf" path="/TTF/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="100,100"><displayList>'
        '<text id="t" name="标题" xy="0,0" size="100,40" text="你好" '
        'font="ui://pkgpkpkprfnt" fontSize="20"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    built = _plan(tmp_path)
    drawn = built.layers[0]
    assert isinstance(drawn, plan.TextLayer)
    assert drawn.style.font.path == package / "TTF" / "Face.ttf"
    assert drawn.style.font.family == "Face"


def test_a_bitmap_font_draws_the_glyphs_its_descriptor_names(tmp_path: Path) -> None:
    """A ``.fnt`` font has no outlines; its glyph pictures are the type.

    Measured on the Plant project: ``ui://krlr3b2cuo9eeuw`` is
    ``SevenSignFont.fnt``, each character pointing at an image resource in the
    same package.  The product drew a substituted face there instead -- the wrong
    shapes for a stylised counter -- so the raster path draws the glyphs.
    """
    package = tmp_path / "assets" / "pkg"
    (package / "F").mkdir(parents=True)
    Image.new("RGBA", (10, 20), RED).save(package / "F" / "zero.png")
    Image.new("RGBA", (6, 20), RED).save(package / "F" / "one.png")
    (package / "F" / "Seven.fnt").write_text(
        "info size=20 resizable=true colored=true\n"
        "char id=48 img=g0 xoffset=0 yoffset=0 xadvance=0\n"
        "char id=49 img=g1 xoffset=0 yoffset=0 xadvance=0\n",
        encoding="utf-8",
    )
    (tmp_path / "p.fairy").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<projectDescription id="12345678" type="Unity" version="3.0"/>',
        encoding="utf-8",
    )
    (package / "package.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<packageDescription id="pkgpkpkp"><resources>'
        '<image id="g0" name="zero.png" path="/F/"/>'
        '<image id="g1" name="one.png" path="/F/"/>'
        '<font id="rfnt" name="Seven.fnt" path="/F/"/>'
        '<component id="rscreen" name="A.xml" path="/"/>'
        "</resources></packageDescription>",
        encoding="utf-8",
    )
    (package / "A.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?><component size="60,40"><displayList>'
        '<text id="t" name="分数" xy="0,0" size="60,20" text="01" '
        'font="ui://pkgpkpkprfnt" fontSize="20"/>'
        "</displayList></component>",
        encoding="utf-8",
    )
    reading = read_project(tmp_path)
    component = next(
        c for c in reading.project.packages[0].components if c.name == "A.xml"
    )
    built = plan.build(reading, component, text_mode="raster")
    drawn = built.layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.getpixel((5, 10)) == RED
    assert drawn.image.getpixel((12, 10)) == RED


def test_a_tinted_picture_is_multiplied_by_its_colour(tmp_path: Path) -> None:
    """``color`` on an image tints the art; ignoring it draws the wrong picture.

    Measured on the Plant project: 4094 elements carry ``color`` and 4138 carry
    ``grayed`` -- a disabled icon, a rarity-tinted frame -- so a reader that
    drops them restores a screenshot of the wrong state.
    """
    _project(
        tmp_path,
        '<image name="tint" xy="0,0" size="10,10" src="rpic" color="#00ff00"/>',
        Image.new("RGBA", (10, 10), (255, 255, 255, 255)),
    )
    drawn = _plan(tmp_path).layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.getpixel((5, 5)) == (0, 255, 0, 255)


def test_a_grayed_picture_loses_its_colour(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '<image name="off" xy="0,0" size="10,10" src="rpic" grayed="true"/>',
        Image.new("RGBA", (10, 10), RED),
    )
    drawn = _plan(tmp_path).layers[0]
    assert isinstance(drawn, plan.Picture)
    pixel = drawn.image.getpixel((5, 5))
    assert isinstance(pixel, tuple)
    red, green, blue, alpha = pixel
    assert red == green == blue and alpha == 255


def test_a_rotated_picture_turns_about_its_pivot(tmp_path: Path) -> None:
    """``rotation`` is the only attribute that changes an element's orientation.

    Measured on the Plant project: 3888 elements carry ``rotation`` -- ribbons,
    arrows, the tilted plates behind a reward -- so a reader that ignores it
    restores every one of them flat, in the wrong place.
    """
    art = Image.new("RGBA", (20, 10), (0, 0, 255, 255))
    art.paste(RED, (0, 0, 10, 10))
    _project(
        tmp_path,
        '<image name="tilted" xy="0,0" size="20,10" src="rpic" '
        'rotation="90" pivot="0,0"/>',
        art,
    )
    drawn = _plan(tmp_path).layers[0]
    assert isinstance(drawn, plan.Picture)
    # A clockwise quarter turn lays the left half on top, so the red half is up.
    width, height = drawn.image.size
    assert (width, height) == (10, 20)
    assert drawn.image.getpixel((5, 5)) == RED
    assert drawn.image.getpixel((5, 15)) == (0, 0, 255, 255)


def test_a_flipped_picture_is_mirrored(tmp_path: Path) -> None:
    """``flip`` mirrors the art; the editor writes it on 205 images here.

    Measured on the Plant project: ``flip="hz"`` 144 times, ``"vt"`` 42,
    ``"both"`` 19 -- arrows and speech bubbles drawn once and turned around.
    """
    art = Image.new("RGBA", (20, 10), (0, 0, 255, 255))
    art.paste(RED, (0, 0, 10, 10))
    _project(
        tmp_path,
        '<image name="mirror" xy="0,0" size="20,10" src="rpic" flip="hz"/>',
        art,
    )
    drawn = _plan(tmp_path).layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.getpixel((5, 5)) == (0, 0, 255, 255)
    assert drawn.image.getpixel((15, 5)) == RED


def test_a_picture_that_keeps_its_aspect_is_not_stretched(tmp_path: Path) -> None:
    """``aspect="true"`` fits the art inside the box instead of filling it.

    Measured on the Plant project: 1493 elements ask for it -- a 20x10 logo in a
    square button sits letterboxed in the editor and must not be squashed.
    """
    art = Image.new("RGBA", (20, 10), RED)
    _project(
        tmp_path,
        '<image name="logo" xy="0,0" size="20,20" src="rpic" aspect="true" '
        'align="center" vAlign="middle"/>',
        art,
    )
    drawn = _plan(tmp_path).layers[0]
    assert isinstance(drawn, plan.Picture)
    assert drawn.image.size == (20, 10)
    assert (drawn.left, drawn.top) == (0, 5)
