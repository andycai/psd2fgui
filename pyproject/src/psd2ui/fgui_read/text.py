"""Turn a text display object into a style, and draw it without the editor.

Two consumers need this module and must agree:

* the raster path draws the text into the PSD as a picture, which is what a PSD
  without an editor installed can carry;
* the layer path hands the same style to PhotoCraft, which makes a real type
  layer.  Both read one :class:`TextStyle`, so a size or colour cannot drift
  between the two products.

The measured facts that shape it, all from the recorded project and this machine:

* ``font`` may name a *family* (``Impact``, ``PingFang SC``) or a ``ui://`` url
  that points at a bitmap-font resource.  A bitmap font has no outlines to draw,
  so it is reported and replaced by a family, never silently rendered as boxes.
* ``fontSize`` is the design's pixel size: the editor authors at 1:1, so the
  number is used as pixels rather than converted from points.
* there is no font registry that answers for every family on this machine --
  ``fc-list`` knows 2779 faces and does not know ``PingFang SC``, which is
  installed as a system asset rather than a file in a font directory.  A missing
  family therefore falls back to a CJK-capable face and the fallback is reported;
  a silent substitution would look like a rendering bug in the product.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from psd2ui.fgui_read import model

#: ``autoSize`` values that leave the width free.  Everything else the editor
#: writes (``none``, ``shrink``, ``height``) is a declared-width box whose type
#: wraps inside it; ``true`` is the older spelling of ``both``.
POINT_TEXT_AUTO_SIZES = frozenset({"both", "true", "ellipsis"})

#: Where this machine keeps fonts.  Scanned once per process.
FONT_DIRS = (
    "/System/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
    "/Library/Fonts",
    "/usr/share/fonts",
    "~/Library/Fonts",
)

#: Families whose available face this project has already had to choose.  A
#: family listed here is absent from the font directories on this machine
#: (measured), so naming a substitute is a fact, not a guess.
CJK_SUBSTITUTES: Mapping[str, str] = {
    "pingfangsc": "Hiragino Sans GB",
    "pingfang": "Hiragino Sans GB",
    "微软雅黑": "Hiragino Sans GB",
    "microsoftyahei": "Hiragino Sans GB",
    "simsun": "Songti SC",
    "宋体": "Songti SC",
    "simhei": "STHeiti",
    "黑体": "STHeiti",
}

#: Last resort when neither the family nor a CJK substitute exists.
DEFAULT_FAMILY = "Helvetica"

#: Faces that carry CJK coverage, tried in order when a substitute is needed.
CJK_FAMILIES = ("Hiragino Sans GB", "STHeiti Medium", "STHeiti", "Songti SC", "Arial Unicode MS")

#: FairyGUI's own markup for rich text (``[color=...]``, ``[img]ui://...``).  An
#: ``[img]`` tag carries a picture url as its *body*, so the whole block goes --
#: stripping only the brackets would leave the url in the text as literal words.
_UBB_IMAGE = re.compile(r"\[img\].*?\[/img\]", re.DOTALL | re.IGNORECASE)
_UBB = re.compile(r"\[/?[a-zA-Z]+(?:=[^\]]*)?\]")
_TAGS = re.compile(r"<[^>]+>")

#: A line's height as a multiple of the font size.  The editor's default leading
#: is 1.2 em, which is what a line of text occupies in its own box.
LINE_HEIGHT = 1.2


@dataclass(frozen=True)
class FontResolution:
    """The face a family resolved to, and whether it is the family asked for."""

    path: Path
    index: int
    family: str
    requested: str

    @property
    def exact(self) -> bool:
        return _key(self.family) == _key(self.requested)


@dataclass(frozen=True)
class TextStyle:
    """Everything needed to draw one text object."""

    text: str
    font: FontResolution
    size: int
    color: tuple[int, int, int, int] = (0, 0, 0, 255)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    align: str = "left"
    valign: str = "top"
    single_line: bool = False
    leading: float = LINE_HEIGHT
    letter_spacing: float = 0.0
    stroke_color: tuple[int, int, int, int] | None = None
    stroke_size: float = 0.0
    shadow_color: tuple[int, int, int, int] | None = None
    shadow_offset: tuple[int, int] = (0, 0)
    #: True when the box is a paragraph that wraps.  The editor writes
    #: ``autoSize`` as one of ``none``/``shrink``/``height`` (all fixed width, so
    #: the type wraps inside it) or ``both``/``true``/``ellipsis`` (a free width,
    #: so it stays on one line).
    wraps: bool = True

    @property
    def line_height(self) -> float:
        return self.size * self.leading


@dataclass
class TextFindings:
    """Substitutions and unsupported markup, so a report can state them."""

    fallbacks: dict[str, str] = field(default_factory=dict)
    bitmap_fonts: dict[str, int] = field(default_factory=dict)
    stripped_markup: int = 0

    def report(self) -> dict[str, object]:
        return {
            "fontFallbacks": dict(sorted(self.fallbacks.items())),
            "bitmapFonts": dict(sorted(self.bitmap_fonts.items())),
            "strippedMarkup": self.stripped_markup,
        }


def style_for(
    node: model.DisplayObject,
    settings: Mapping[str, object],
    findings: TextFindings,
    *,
    override: str | None = None,
) -> TextStyle | None:
    """The style of *node*, or ``None`` when it carries no text to draw.

    Precedence follows the editor: the node's own attributes win, then the
    component's extension (a placed button's title), then the project's default
    font and size, then this machine's default face.
    """
    attrs = node.attrs
    text = attrs.get("text")
    # A button's own title text object is empty in the component; the caption
    # lives on each placement.  An empty local text therefore yields to the
    # override, while a non-empty one wins -- the placement cannot restyle text
    # the component wrote.
    if not text and override:
        text = override
    if text is None:
        return None
    text, stripped = _plain(text)
    if stripped:
        findings.stripped_markup += 1
    if not text.strip():
        return None

    defaults = settings.get("Common")
    default_font = ""
    default_size = 12
    if isinstance(defaults, Mapping):
        candidate = defaults.get("font")
        if isinstance(candidate, str) and candidate:
            # The project's default is a fallback chain: "Heiti SC Medium,SimSun".
            default_font = candidate.split(",")[0].strip()
        size = defaults.get("fontSize")
        if isinstance(size, int) and size > 0:
            default_size = size

    requested = attrs.get("font") or default_font or DEFAULT_FAMILY
    font = resolve_font(requested, findings)
    size = _int(attrs.get("fontSize"), default_size)

    return TextStyle(
        text=text,
        font=font,
        size=size,
        color=_colour(attrs.get("color"), (0, 0, 0, 255)) or (0, 0, 0, 255),
        bold=_flag(attrs.get("bold")),
        italic=_flag(attrs.get("italic")),
        underline=_flag(attrs.get("underline")),
        align=_align(attrs.get("align")),
        valign=_align(attrs.get("vAlign")),
        single_line=_flag(attrs.get("singleLine")),
        leading=_leading(attrs.get("leading"), size),
        letter_spacing=_float(attrs.get("letterSpacing"), 0.0),
        stroke_color=(
            _colour(attrs.get("strokeColor"), None) if attrs.get("strokeColor") else None
        ),
        stroke_size=_float(attrs.get("strokeSize"), 1.0),
        shadow_color=(
            _colour(attrs.get("shadowColor"), None) if attrs.get("shadowColor") else None
        ),
        shadow_offset=_offset(attrs.get("shadowOffset")),
        wraps=attrs.get("autoSize", "none") not in POINT_TEXT_AUTO_SIZES,
    )


def resolve_font(family: str, findings: TextFindings | None = None) -> FontResolution:
    """Find a face for *family*, substituting and reporting when it is absent."""
    requested = family
    bitmap = family.startswith("ui://")
    if bitmap:
        if findings is not None:
            findings.bitmap_fonts[family] = findings.bitmap_fonts.get(family, 0) + 1
        requested = DEFAULT_FAMILY

    catalogue = _catalogue()
    for candidate in _candidates(requested):
        hit = catalogue.get(_key(candidate))
        if hit is not None:
            resolved = FontResolution(
                path=hit[0], index=hit[1], family=candidate, requested=family
            )
            if not bitmap and findings is not None and not resolved.exact:
                findings.fallbacks[family] = resolved.family
            return resolved

    fallback = catalogue.get(_key(DEFAULT_FAMILY)) or next(iter(catalogue.values()))
    resolved = FontResolution(
        path=fallback[0], index=fallback[1], family=DEFAULT_FAMILY, requested=family
    )
    if findings is not None:
        findings.fallbacks[family] = DEFAULT_FAMILY
    return resolved


def _candidates(family: str) -> list[str]:
    """The family, then its known substitute, then a CJK-capable face."""
    out = [family]
    substitute = CJK_SUBSTITUTES.get(_key(family))
    if substitute:
        out.append(substitute)
    if _looks_cjk(family) or substitute:
        out.extend(CJK_FAMILIES)
    out.append(DEFAULT_FAMILY)
    return out


def _looks_cjk(family: str) -> bool:
    return any("\u3000" <= character <= "\u9fff" for character in family)


_CATALOGUE: dict[str, tuple[Path, int]] | None = None


def _catalogue() -> dict[str, tuple[Path, int]]:
    """Family name -> face file, built from the font directories once."""
    global _CATALOGUE
    if _CATALOGUE is not None:
        return _CATALOGUE
    catalogue: dict[str, tuple[Path, int]] = {}
    for directory in FONT_DIRS:
        base = Path(directory).expanduser()
        if not base.is_dir():
            continue
        for path in sorted(base.iterdir()):
            if path.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
                continue
            stem = path.stem
            catalogue.setdefault(_key(stem), (path, 0))
            # "STHeiti Medium" is the family of "STHeiti Medium.ttc" with a style
            # suffix; the plain stem is also worth registering as a last resort.
            head = stem.split(" ")[0]
            catalogue.setdefault(_key(head), (path, 0))
    if not catalogue:
        raise RuntimeError("no font file found; the raster text path cannot run")
    _CATALOGUE = catalogue
    return catalogue


def face_for(style: TextStyle) -> ImageFont.FreeTypeFont:
    """A PIL face for *style*; the caller keeps it if it draws several lines."""
    return ImageFont.truetype(str(style.font.path), style.size, index=style.font.index)


def measure(style: TextStyle) -> tuple[int, int]:
    """The size the text wants when it sizes itself.

    Single-line text is as wide as its ink; wrapping text is as wide as the box
    the caller gave, which is why the height is what this returns for it.
    """
    face = face_for(style)
    lines = style.text.split("\n")
    width = max(_line_width(face, line, style.letter_spacing) for line in lines)
    return int(round(width)), int(round(len(lines) * style.line_height))


def render(style: TextStyle, size: tuple[int, int]) -> Image.Image:
    """Draw *style* into a transparent image of *size*.

    Layout follows the editor's own two rules: horizontal alignment places each
    line inside the box, vertical alignment places the block of lines inside it.
    """
    width, height = size
    image = Image.new("RGBA", (max(1, width), max(1, height)), (0, 0, 0, 0))
    face = face_for(style)
    lines = _layout(style, face, width)

    line_height = style.line_height
    block = line_height * len(lines)
    if style.valign == "middle":
        top = (height - block) / 2
    elif style.valign == "bottom":
        top = height - block
    else:
        top = 0.0

    if style.shadow_color is not None:
        _paint(image, style, face, lines, top, offset=style.shadow_offset, shadow=True)
    _paint(image, style, face, lines, top, offset=(0, 0), shadow=False)
    return image


def _paint(
    image: Image.Image,
    style: TextStyle,
    face: ImageFont.FreeTypeFont,
    lines: list[str],
    top: float,
    *,
    offset: tuple[int, int],
    shadow: bool,
) -> None:
    colour = style.shadow_color if shadow else style.color
    if colour is None:
        return
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for index, line in enumerate(lines):
        x = _line_x(style, face, line, image.width)
        y = top + index * style.line_height + (style.line_height - style.size) / 2
        draw.text(
            (x + offset[0], y + offset[1]),
            line,
            font=face,
            fill=colour,
            anchor="la",
            stroke_width=0 if shadow else round(style.stroke_size) if style.stroke_color else 0,
            stroke_fill=None if shadow else style.stroke_color,
        )
        if style.underline and not shadow:
            baseline = y + style.size
            draw.line(
                (x, baseline, x + _line_width(face, line, style.letter_spacing), baseline),
                fill=colour,
            )
    if shadow:
        # The editor's shadow is soft by default; a hard copy reads as a stroke.
        layer = layer.filter(ImageFilter.GaussianBlur(style.size * 0.08))
    image.alpha_composite(layer)


def _layout(style: TextStyle, face: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines = style.text.split("\n")
    if not style.wraps or style.single_line:
        return lines
    wrapped: list[str] = []
    for line in lines:
        wrapped.extend(_wrap(line, face, width, style.letter_spacing))
    return wrapped or [""]


def _wrap(
    line: str, face: ImageFont.FreeTypeFont, width: int, spacing: float
) -> list[str]:
    """Greedy wrap that breaks between any two characters.

    Breaking per character rather than per word is what a CJK design needs; a
    Latin word that would be split is left long instead of hyphenated, which is
    what the editor does with ``autoSize="none"``.
    """
    if width <= 0 or not line:
        return [line]
    out: list[str] = []
    current = ""
    for character in line:
        candidate = current + character
        if current and _line_width(face, candidate, spacing) > width:
            out.append(current)
            current = character
        else:
            current = candidate
    out.append(current)
    return out


def _line_width(face: ImageFont.FreeTypeFont, line: str, spacing: float) -> int:
    if not line:
        return 0
    width = face.getlength(line)
    return int(round(width + spacing * max(0, len(line) - 1)))


def _line_x(
    style: TextStyle, face: ImageFont.FreeTypeFont, line: str, width: int
) -> float:
    text_width = _line_width(face, line, style.letter_spacing)
    if style.align == "center":
        return (width - text_width) / 2
    if style.align == "right":
        return width - text_width
    return 0.0


def _plain(text: str) -> tuple[str, bool]:
    """The text without FairyGUI markup, and whether anything was removed."""
    cleaned = _UBB.sub("", _TAGS.sub("", _UBB_IMAGE.sub("", text)))
    return cleaned, cleaned != text


def _key(name: str) -> str:
    return re.sub(r"[^0-9a-z\u3000-\u9fff]+", "", name.lower())


def _align(value: str | None) -> str:
    if value in ("center", "middle"):
        return "center"
    if value == "right":
        return "right"
    if value == "bottom":
        return "bottom"
    return value if value in ("left", "top") else ("left" if value is None else value)


def _colour(value: str | None, default: tuple[int, int, int, int] | None):
    if not value:
        return default
    text = value.strip().lstrip("#")
    try:
        if len(text) == 6:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), 255)
        if len(text) == 8:
            return (
                int(text[2:4], 16),
                int(text[4:6], 16),
                int(text[6:8], 16),
                int(text[0:2], 16),
            )
    except ValueError:
        return default
    return default


def _flag(value: str | None) -> bool:
    return value in ("true", "1")


def _int(value: str | None, default: int) -> int:
    if not value:
        return default
    try:
        return int(round(float(value)))
    except ValueError:
        return default


def _float(value: str | None, default: float) -> float:
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _leading(value: str | None, size: int) -> float:
    """``leading`` is extra pixels between lines; the ratio is what a box uses."""
    if not value:
        return LINE_HEIGHT
    extra = _float(value, 0.0)
    return LINE_HEIGHT + extra / size if size else LINE_HEIGHT


def _offset(value: str | None) -> tuple[int, int]:
    if not value:
        return (0, 0)
    parts = value.split(",")
    if len(parts) != 2:
        return (0, 0)
    return (_int(parts[0], 0), _int(parts[1], 0))
