"""Readable resource names: one ASCII word per node (§5).

The item id is a hash and stays one: it is what every reference, transition and
saved editor state points at, so it may not move when a layer is renamed.  The
*name* is the other half -- the string a person types into a script, reads in the
editor's outline, and sees in a file list.  It is derived here, once, from the
layer name:

* ``<prefix>_<english>``, e.g. ``btn_confirm``.  The prefix says what the node
  is (a button, a picture, a component instance), so a reader can tell two
  similarly named things apart without opening either.
* ASCII only.  The editor's identifiers are ASCII and this repository's layers
  are named in Chinese, so the Chinese part is transliterated rather than
  dropped: a dropped name leaves ``btn_1``, ``btn_2``, ``btn_3`` and no way to
  tell which is which.

Two things are *not* silently decided, because both are the artist's call:

* A character with several readings (``长`` is chang or zhang) yields
  ``NAME_AMBIGUOUS`` naming the candidates and the one taken, so a wrong reading
  is visible rather than wrong-and-quiet.
* Two different layer names folding to one spelling (``确认`` and ``確認``) yield
  ``NAME_CONFLICT``; the later one keeps the readable name only after the item
  id is appended, so neither is renamed behind the reader's back.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from pypinyin import lazy_pinyin, pinyin

#: The prefix each role contributes.  This is the marker vocabulary the artist
#: already writes (``#btn``, ``#scroll``) plus the kinds that need no marker, so
#: the word on the resource and the word in the PSD are the same word.
PREFIX_BY_ROLE: Mapping[str, str] = {
    "btn": "btn",
    "toggle": "toggle",
    "slider": "slider",
    "combo": "combo",
    "input": "input",
    "scroll": "scroll",
    "list": "list",
    "loader": "loader",
    "movie": "movie",
}

#: The prefix a kind contributes when no role was written.  `screen` and
#: `artboard` are groups to the editor, and a `shape` that reaches here was
#: sliced into a picture, so both borrow the picture-ish word.
PREFIX_BY_KIND: Mapping[str, str] = {
    "image": "img",
    "text": "txt",
    "shape": "img",
    "group": "group",
    "artboard": "group",
    "screen": "group",
    "component": "comp",
}

#: What a node whose record says nothing recognisable is called.  `item` and not
#: an empty string: ``_confirm`` is not a name.
FALLBACK_PREFIX = "item"

#: The code a name that was transliterated under doubt carries.
AMBIGUOUS = "NAME_AMBIGUOUS"

#: The code a name that collides with an earlier one carries.
CONFLICT = "NAME_CONFLICT"

_LATIN = re.compile(r"[a-z0-9]+")
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_CJK_RUN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")

#: One run of Latin or one run of Chinese, in the order they appear.  Order
#: matters: `Btn确认` must read `btn_que_ren`, and collecting the runs by script
#: would put a trailing `2` before the Chinese in `确认_2Btn`.
_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u3400-\u9fff\uf900-\ufaff]+")


@dataclass(frozen=True)
class Named:
    """One resource name, and what had to be decided to reach it."""

    name: str
    code: str = ""
    detail: str = ""


def prefix_for(record: Mapping[str, object]) -> str:
    """The word that says what *record* is."""
    if record.get("list_item") is True:
        # A list's item template is a button to the editor and `item` in the
        # document: the artist wrote `#item` on it, and that is the word the
        # template is known by.
        return "item"
    role = record.get("role")
    if isinstance(role, str) and role in PREFIX_BY_ROLE:
        return PREFIX_BY_ROLE[role]
    return PREFIX_BY_KIND.get(str(record.get("kind") or ""), FALLBACK_PREFIX)


def readings(text: str) -> str:
    """The readings of every character in *text* that has more than one.

    Empty when nothing is in doubt -- which is the common case, and the reason
    this is reported per node rather than as a project-wide note: a reader needs
    to know *which* name to check.
    """
    doubts: list[str] = []
    # One character at a time, and cached: asked about a whole name, ``pinyin``
    # resolves each character through its phrase dictionary and reports the one
    # reading the phrase implies -- ``长城`` answered ``cháng`` alone, so the
    # doubt about ``长`` was invisible.  A lone character has no phrase to be
    # resolved by, which is exactly the question here.
    for char in _CJK_RUN.findall(text):
        for character in char:
            distinct = _readings_of(character)
            if len(distinct) > 1:
                doubts.append(f"{character}：{'/'.join(distinct)}")
    return "；".join(doubts)


@lru_cache(maxsize=4096)
def _readings_of(character: str) -> tuple[str, ...]:
    """Every reading of one character, in pypinyin's order."""
    options = pinyin(character, heteronym=True)
    return tuple(sorted({reading for reading in options[0] if reading})) if options else ()


def english(text: str) -> str:
    """*text* with its Chinese transliterated and everything else lowercased.

    Latin runs are kept as they are so ``BtnConfirm`` stays readable as
    ``btnconfirm``-free ``btn_confirm``: the case boundary is turned into an
    underscore rather than being lost.
    """
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)
    words: list[str] = []
    for match in _TOKEN.finditer(spaced):
        token = match.group(0)
        if _CJK.match(token):
            words.extend(part.lower() for part in lazy_pinyin(token) if part)
        else:
            words.extend(_LATIN.findall(token.lower()))
    return "_".join(word for word in words if word)


def _words(text: str) -> list[str]:
    """The ASCII words of *text*, in order, prefix deduplicated."""
    return [word for word in english(text).split("_") if word]


def resource_name(record: Mapping[str, object], display: str) -> Named:
    """The readable name of one node, prefix included."""
    return _named(prefix_for(record), display)


def instance_name(display: str) -> Named:
    """The name of one *placement*, which carries no prefix.

    An instance is a label on a child of somebody else's displayList, and a reader
    already knows what it is from the component it names.  Adding ``comp_`` to
    every placement is noise in the outline the artist reads.
    """
    return _named("", display)


def _named(prefix: str, display: str) -> Named:
    """*display* transliterated, with *prefix* (possibly empty) in front."""
    words = _words(display)
    # A layer already called `btn` or `Btn确认` must not read `btn_btn`: the
    # prefix is a statement of kind, not a word the artist has to avoid.
    while prefix and words and words[0] == prefix:
        words.pop(0)
    name = "_".join([prefix, *words]) if prefix and words else prefix or "_".join(words)
    detail = readings(display)
    return Named(name, AMBIGUOUS if detail else "", detail)


#: The namespace the generated id constants live in.  One namespace for every
#: package: a caller adds one `using` and reaches all of them.
CSHARP_NAMESPACE = "Psd2Ui.Generated"


def class_name(package: str) -> str:
    """A C# class name for one package.

    The file name is derived from this too, so two Chinese packages cannot both
    become ``PackageIds``: a name with no ASCII letters at all is disambiguated by
    a digest of the name, which is stable across runs.
    """
    words = [word for word in re.split(r"[^A-Za-z0-9]+", package) if word]
    if not words:
        return "Package" + hashlib.sha256(package.encode("utf-8")).hexdigest()[:8]
    return "".join(word[:1].upper() + word[1:] for word in words)


def _constant(name: str) -> str:
    """A C# identifier for one resource name.

    C# identifiers hold letters, digits and underscores; a resource name holds
    whatever the artist typed, so `ugui-demo` and `价格` are both legal layer
    names.  Splitting on everything else keeps `btn_confirm` -> `BtnConfirm` and
    turns `ugui-demo` into `UguiDemo` rather than the `Ugui-demo` a compiler
    rejects -- measured on the demo, whose screen component is named after its
    file.
    """
    words = [word for word in re.split(r"[^A-Za-z0-9]+", name) if word]
    joined = "".join(word[:1].upper() + word[1:] for word in words) or "Item"
    # A C# identifier may not start with a digit; `btn_2col` is fine because the
    # prefix leads, but `item_2col` after a prefixless kind would not be.
    return joined if not joined[0].isdigit() else "N" + joined


def csharp(package: str, entries: Sequence[tuple[str, str]]) -> str:
    """The ``<Package>Ids.cs`` source: item id per name, as constants.

    The id is what a caller must store -- a saved reference, a transition, a
    tutorial step all keep pointing at the item, and a name is free to change the
    day the artist retypes a layer.  Writing it down once here is what lets code
    use a name and still be stable.
    """
    kind = class_name(package)
    lines = [
        "// <auto-generated>",
        "//     由 psd2ui 生成：下一导出会覆盖本文件。",
        "//     item id 是稳定的引用目标，常量名只是给人看的。",
        "// </auto-generated>",
        f"namespace {CSHARP_NAMESPACE}",
        "{",
        f"    /// <summary>包 {package!r} 的 item id。</summary>",
        f"    public static class {kind}Ids",
        "    {",
    ]
    used: set[str] = set()
    for naming_name, item_id in entries:
        constant = _constant(naming_name)
        if constant in used:
            # Two layers may carry one name -- the editor allows it inside a
            # displayList -- but C# does not allow two constants of one name, and
            # dropping the second would leave a real resource unreachable.
            constant = f"{constant}_{_constant(item_id)}"
        used.add(constant)
        lines.append(f"        public const string {constant} = {json.dumps(item_id)};")
    lines += ["    }", "}", ""]
    return "\n".join(lines)


class Names:
    """Every name one package assigned, so a clash is seen rather than written.

    Scoped to a package because that is the editor's namespace: two packages may
    each hold a ``btn_confirm``, and a caller reaches them by package.
    """

    def __init__(self) -> None:
        self._owner: dict[str, str] = {}

    def assign(self, record: Mapping[str, object], display: str, node_id: str) -> Named:
        """Name one node, disambiguating against everything named before it."""
        return self._assign(resource_name(record, display), display, node_id)

    def assign_instance(self, display: str, node_id: str) -> Named:
        """Name one placement, disambiguating against everything named before it."""
        return self._assign(instance_name(display), display, node_id)

    def _assign(self, named: Named, display: str, node_id: str) -> Named:
        owner = self._owner.get(named.name)
        if owner is None:
            self._owner[named.name] = display
            return named
        if owner == display:
            # The same layer name twice is the artist's own repetition, not a
            # transliteration accident; the editor allows it and so does this.
            return named
        unique = f"{named.name}_{node_id}"
        detail = (
            f"{display!r} 与 {owner!r} 折出同一个英文名 {named.name!r}，"
            f"后者改用 {unique!r}"
        )
        self._owner[unique] = display
        return Named(unique, CONFLICT, detail)
