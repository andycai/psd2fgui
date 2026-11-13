"""Font probing, availability and fallback mapping (design contract 3, REQ-9).

Resolution tries three tiers in order: the project's own font directory, the
machine's font directories, and finally the documented fallback map.  A font
that only resolves through the fallback tier is reported as missing together
with the substitute, so a silent substitution can never happen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from psd2ui.parse.text import engine_data

ASSET = "asset"
SYSTEM = "system"
FALLBACK = "fallback"

_REPOSITORY_ROOT = Path(__file__).resolve().parents[4]

#: Fonts shipped with the project.  The directory does not exist yet, so this
#: tier is inert for now; it is probed first so that adding project fonts later
#: changes nothing else.
PROJECT_FONT_DIRECTORIES = (_REPOSITORY_ROOT / "assets" / "fonts",)

SYSTEM_FONT_DIRECTORIES = (
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
    Path.home() / "Library" / "Fonts",
)

FONT_SUFFIXES = frozenset({".ttf", ".otf", ".ttc", ".otc", ".dfont"})

#: Documented substitutes for the two fonts the sample design asks for and this
#: machine does not have.
FALLBACK_FONTS = {
    "Myriad Pro": "Helvetica Neue",
    "Microsoft YaHei UI": "PingFang SC",
}

#: Used when a missing font has no documented substitute.
DEFAULT_FALLBACK = "Helvetica"

_STYLE_SUFFIX = re.compile(r"[-_].*$")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_ACRONYM_BOUNDARY = re.compile(r"(?<=[A-Z])(?=[A-Z][a-z])")
_KEY_STRIP = re.compile(r"[^a-z0-9]")


def _key(name: str) -> str:
    return _KEY_STRIP.sub("", name.lower())


#: Family names a mechanical camel-case split would get wrong.  "YaHei" is one
#: word in the real family name, so the splitter would invent a second space.
KNOWN_FAMILIES = {
    _key("MicrosoftYaHeiUI"): "Microsoft YaHei UI",
}


@dataclass(frozen=True)
class FontResolution:
    """What to render with, where it came from, and what was asked for."""

    font: str
    source: str
    requested: str | None = None


def display_name(postscript_name: str) -> str:
    """Turn a PostScript name such as `MicrosoftYaHeiUI` into a family name.

    The document stores PostScript names, but the name a person or a generator
    needs is the family name, so the style suffix is dropped and the camel-case
    boundaries are opened up.  The function is idempotent on names that are
    already family names.
    """
    base = _STYLE_SUFFIX.sub("", postscript_name)
    known = KNOWN_FAMILIES.get(_key(base))
    if known is not None:
        return known
    spaced = _CAMEL_BOUNDARY.sub(" ", base)
    return _ACRONYM_BOUNDARY.sub(" ", spaced).strip()


def _keys_for(path: Path) -> frozenset[str]:
    """Every family key this font file can satisfy.

    Photoshop stores PostScript names, which carry the weight
    (``SourceHanSansCN-Medium``); the family is the part before it.  Keying the
    probe on the raw file stem instead made a font that is present -- in the
    project directory or on the machine -- resolve as *missing*, while the UGUI
    stage, which derives the family name, found the very same file.  Both keys
    are registered so either spelling matches, and so the two stages cannot
    disagree about whether a font exists.
    """
    return frozenset({_key(path.stem), _key(display_name(path.stem))})


@lru_cache(maxsize=1)
def _asset_font_keys() -> frozenset[str]:
    keys: set[str] = set()
    for directory in PROJECT_FONT_DIRECTORIES:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*"), key=str):
            if path.suffix.lower() in FONT_SUFFIXES:
                keys |= _keys_for(path)
    return frozenset(keys)


@lru_cache(maxsize=1)
def _system_font_keys() -> frozenset[str]:
    keys: set[str] = set()
    for directory in sorted(SYSTEM_FONT_DIRECTORIES, key=str):
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if path.suffix.lower() in FONT_SUFFIXES:
                keys |= _keys_for(path)
    return frozenset(keys)


def system_font_directories() -> list[Path]:
    """The machine font directories that actually exist on this host."""
    return [directory for directory in SYSTEM_FONT_DIRECTORIES if directory.is_dir()]


def resolve(name: str) -> FontResolution:
    """Resolve *name* -- a PostScript or family name -- to a usable font."""
    family = display_name(name)
    key = _key(family)
    if key in _asset_font_keys():
        return FontResolution(font=family, source=ASSET)
    if key in _system_font_keys():
        return FontResolution(font=family, source=SYSTEM)
    return FontResolution(
        font=FALLBACK_FONTS.get(family, DEFAULT_FALLBACK),
        source=FALLBACK,
        requested=family,
    )


def document_fonts(psd: Any) -> dict[str, FontResolution]:
    """Every font the document's text engine asks for, by family name.

    This is the union of all text layers' FontSet entries, not just the ones a
    rendered run happens to use: a font the document still references is a font
    the designer has to be told about.
    """
    families: set[str] = set()
    for layer in psd.descendants():
        if layer.kind != "type":
            continue
        engine = engine_data(layer)
        if engine is None:
            continue
        for entry in engine.get("ResourceDict", {}).get("FontSet") or []:
            family = display_name(entry["Name"].value)
            if family:
                families.add(family)
    return {family: resolve(family) for family in sorted(families)}


def missing_fonts(resolved: dict[str, FontResolution]) -> list[dict[str, str]]:
    """The missing subset of *resolved*, each entry carrying its substitute."""
    return sorted(
        (
            {"requested_font": family, "fallback_font": resolution.font}
            for family, resolution in resolved.items()
            if resolution.source == FALLBACK
        ),
        key=lambda entry: entry["requested_font"],
    )
