#!/usr/bin/env python3
"""Export each component of a library PSD to its own PSD file.

The library is one PSD per module (``UICommon.psd``), holding one group per
component, each group carrying that component's state layers.  Screens link
those component files, which is why the files have to exist as files -- a linked
smart object points at a file, and Photoshop cannot link to a layer.

Driven by ``photocraft-cli`` because psd-tools cannot produce one: it can read a
PSD but has no way to add a layer to one (measured on 1.19.0 -- ``PSDImage.new``
and ``save`` exist, ``add_layer`` does not).  PhotoCraft is a real PSD editor and
does the whole job with commands whose ids come from its own registry.

Two limits of the tool shape what this script can promise, both measured:

* ``file.export.layersToFiles`` exists and writes PSDs, but it flattens each
  exported layer ("layers, masks and blend modes are not kept") and keeps the
  full canvas size.  A component's state layers would collapse into one picture,
  so this script does not use it.
* ``file.placeLinked`` creates a link in memory, but the PSD writer stores it as
  embedded data (``liFD``) rather than an external link (``liFE``), and says so:
  "PSD export keeps no external links".  So this script never saves a *screen*;
  screens are saved by Photoshop, which preserves the link.

Usage (from the repository root)::

    uv run --project pyproject python pyproject/scripts/export_components.py \
        art/library/Common/UICommon.psd --out art/library/Common/components

Exit codes: 0 every component was written, 1 something failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The marker language (``#lib``, ``#btn``, ...) has one reader.  Importing it
# beats re-deriving it here: two readers of one language drift, and this script's
# component ids are the keys screens link by.
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "pyproject" / "src"))

from psd2ui.uiir import markers  # noqa: E402 - after the path bootstrap above

PHOTOCRAFT = "photocraft-cli"

SCHEMA = "psd2ui.component-export/1"

#: A component group's name is its component id; that is what screens reference.
#: Anything under this prefix is bookkeeping rather than a component.
RESERVED_PREFIXES = ("_", ".", "Background")

#: What a component can be inside a ``#lib`` group.  ``Smart Object`` is the
#: spelling PhotoCraft's ``info`` reports, and it is what the kits in this
#: repository hold: measured, six of six in ``art/library/通用按钮库.psd``.
COMPONENT_KINDS = ("Group", "Smart Object")


class ExportError(Exception):
    """A step the script cannot continue past."""


#: A component id becomes a file name under --out, and the id is a layer name
#: from a PSD this tool does not control.  A name carrying a separator or a
#: parent reference would write outside the directory the caller named, so only
#: one visible path segment is accepted.
_SAFE_ID = re.compile(r"[^/\\\x00]+")


def safe_id(value: str) -> str:
    """Assert *value* can be used as a single file name."""
    if value in {".", ".."} or not _SAFE_ID.fullmatch(value):
        raise ExportError(
            f"component id {value!r} cannot be used as a file name "
            "(a component id is a layer name, and it must be a single path segment)"
        )
    return value


@dataclass(frozen=True)
class Component:
    """One component: its id, the layer it came from and the box it occupies."""

    id: str
    layer: int
    bounds: tuple[int, int, int, int]
    states: tuple[str, ...]
    kind: str = "Group"

    @property
    def size(self) -> tuple[int, int]:
        left, top, right, bottom = self.bounds
        return (right - left, bottom - top)


def _run(*args: str) -> str:
    """Run photocraft-cli and return its stdout; raise with its stderr on failure."""
    result = subprocess.run([PHOTOCRAFT, *args], capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ExportError(f"{PHOTOCRAFT} {' '.join(args)} failed: {detail}")
    return result.stdout


def read_document(path: Path) -> Mapping[str, Any]:
    """The document tree as PhotoCraft reports it."""
    out = _run("info", str(path), "--compact")
    try:
        payload = json.loads(out)
    except ValueError as error:
        raise ExportError(f"{path}: info did not return JSON: {error}") from error
    if not isinstance(payload, Mapping):
        raise ExportError(f"{path}: info did not return an object")
    return payload


def _integer(value: Any, what: str) -> int:
    """One integer out of the tool's JSON, or a refusal naming the field.

    The value comes from another program's report, so it is checked rather than
    coerced: a missing or malformed id would otherwise surface as a KeyError or
    a wrong layer being exported, which is worse than stopping.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExportError(f"{what} is not a number: {value!r}")
    try:
        return int(value)
    except (ValueError, OverflowError) as error:
        # A NaN or an infinity reaches here: JSON allows both, and neither is a
        # layer id.  Stopping with the field named beats exporting layer 0.
        raise ExportError(f"{what} is not a whole number: {value!r}") from error


def _walk(layers: Iterable[Mapping[str, Any]]) -> Iterator[Mapping[str, Any]]:
    for layer in layers:
        yield layer
        yield from _walk(layer.get("children") or ())


def _pixel_bounds(layer: Mapping[str, Any]) -> tuple[int, int, int, int] | None:
    """A layer's box as (left, top, right, bottom), from the tool's [x,y,w,h].

    PhotoCraft reports ``bounds`` as ``[x, y, width, height]``, not as corners.
    Measured against psd-tools on the same file: a fill placed at (40, 50) sized
    120x40 reads ``[40, 50, 120, 40]`` from ``info`` and ``(40, 50, 160, 90)``
    from psd-tools, which is the same rectangle written the other way.  Reading
    the tool's four numbers as corners would crop every component to a wrong box,
    so the conversion happens here, once.
    """
    bounds = layer.get("bounds")
    if not isinstance(bounds, list) or len(bounds) != 4:
        return None
    left = _integer(bounds[0], "layer bounds x")
    top = _integer(bounds[1], "layer bounds y")
    width = _integer(bounds[2], "layer bounds width")
    height = _integer(bounds[3], "layer bounds height")
    if width <= 0 or height <= 0:
        return None
    return (left, top, left + width, top + height)


def union_bounds(layers: Iterable[Mapping[str, Any]]) -> tuple[int, int, int, int] | None:
    """The box a group's own pixels occupy.

    PhotoCraft reports ``bounds: null`` for a group, so the box is the union of
    the pixel layers inside it.  A group whose layers are all empty has no box,
    and a component without pixels is not something to export -- the caller
    reports it instead of writing a zero-area file.
    """
    boxes = [
        box
        for layer in _walk(layers)
        if layer.get("kind") != "Group"
        for box in [_pixel_bounds(layer)]
        if box is not None
    ]
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def component_groups(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The layers that name a component, in document order.

    Two shapes, decided by the document rather than by a flag:

    * **a kit that declares packages** -- a ``#lib`` group holds its components
      as direct children, each a group or a smart object.  Measured on
      ``art/library/通用按钮库.psd``: the top-level group is ``CommonButtons#lib`` and
      its six children are smart objects, so the top-level rule exported the
      whole package as one 804x297 component.
    * **a marker-less kit** -- the top-level groups are the components, which is
      the shape every existing kit had.

    ``markers`` is imported from the package rather than re-implemented here:
    the marker language has one reader, and a second copy would drift from it.
    """
    layers = list(document.get("layers") or ())
    in_packages, declares = _package_children(layers)
    candidates = in_packages if declares else layers
    return sorted(
        (
            layer
            for layer in candidates
            if layer.get("kind") in COMPONENT_KINDS
            and isinstance(layer.get("name"), str)
            and not layer["name"].startswith(RESERVED_PREFIXES)
        ),
        key=lambda layer: _integer(layer.get("id", 0), "group id"),
    )


def _package_children(
    layers: Iterable[Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], bool]:
    """The children of every ``#lib`` group, and whether the document has one.

    A marked group is not searched further for another marker: two packages
    cannot own one subtree, which is the rule the exporter applies too.
    """
    children: list[Mapping[str, Any]] = []
    declares = False
    for layer in layers:
        if layer.get("kind") != "Group":
            continue
        raw = layer.get("name")
        name = raw if isinstance(raw, str) else ""
        if markers.parse(name).has("lib"):
            declares = True
            children.extend(layer.get("children") or ())
            continue
        nested, nested_declares = _package_children(layer.get("children") or ())
        children.extend(nested)
        declares = declares or nested_declares
    return children, declares


def collect(document: Mapping[str, Any]) -> tuple[list[Component], list[str]]:
    """Every exportable component, plus the names skipped and why."""
    found: list[Component] = []
    skipped: list[str] = []
    seen: dict[str, int] = {}
    for group in component_groups(document):
        # The id is what a screen's link names, and the link names the file the
        # exporter writes -- so a marker left in it could never be found.
        name = markers.parse(str(group["name"])).base or group["name"]
        # A smart object carries its own box; a group has none of its own, so
        # its box is the union of the pixels inside it.
        bounds = _pixel_bounds(group) or union_bounds(group.get("children") or ())
        if bounds is None:
            skipped.append(f"{name}: no pixels (empty group)")
            continue
        if name in seen:
            skipped.append(
                f"{name}: duplicate component id (ids {seen[name]} and {group.get('id')}); "
                "a component id is what screens reference, so it has to be unique"
            )
            seen[name] += 1
            continue
        seen[name] = _integer(group.get("id", 0), "group id")
        states = tuple(
            str(child.get("name"))
            for child in group.get("children") or ()
            if isinstance(child.get("name"), str) and child["name"].startswith("@")
        )
        try:
            safe_id(name)
        except ExportError as error:
            skipped.append(f"{name}: {error}")
            continue
        found.append(
            Component(
                id=name,
                layer=_integer(group.get("id", 0), "group id"),
                bounds=bounds,
                states=states,
                kind=str(group.get("kind") or "Group"),
            )
        )
    return found, skipped


def _states_note(component: Component) -> str:
    """What this component declares about states, without claiming more than known.

    A smart object's states live *inside* it, and this script reads only the
    layout document, so saying "no @state layers" about one of its components
    would be a false statement rather than a report.
    """
    if component.states:
        return ", ".join(component.states)
    if component.kind == "Smart Object":
        return "states live inside the smart object"
    return "no @state layers"


def export_one(library: Path, component: Component, target: Path) -> None:
    """Write *component* as its own PSD, cropped to its own pixels.

    Duplicating into a new document is what keeps the internal structure: the
    group arrives with its state layers intact, which
    ``file.export.layersToFiles`` would flatten away.  Hiding the Background
    first keeps the canvas colour out of the component.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    left, top, right, bottom = component.bounds
    commands: list[str] = []
    for background_layer in _background_ids(library):
        commands += ["--cmd", "layer.setProps", "--params", json.dumps(
            {"layer": background_layer, "visible": False}
        )]
    commands += ["--cmd", "layer.select", "--params", json.dumps({"layer": component.layer})]
    commands += [
        "--cmd",
        "layer.duplicate",
        "--params",
        json.dumps({"document": "new", "documentName": component.id}),
    ]
    commands += [
        "--cmd",
        "image.crop",
        "--params",
        json.dumps(
            {
                "x": left,
                "y": top,
                "width": right - left,
                "height": bottom - top,
                "deleteCroppedPixels": True,
            }
        ),
    ]
    _run("run", str(library), *commands, "--out", str(target))


def _background_ids(library: Path) -> list[int]:
    """The ids of the library's opaque backdrop layers, hidden before export."""
    document = read_document(library)
    return [
        _integer(layer.get("id"), "background layer id")
        for layer in document.get("layers") or ()
        if str(layer.get("name", "")).startswith("Background")
        and layer.get("kind") != "Group"
    ]


def write_index(target_dir: Path, components: Sequence[Component], skipped: Sequence[str]) -> Path:
    """Record what was exported, so a screen's reference can be checked by id."""
    payload = {
        "schema": SCHEMA,
        "components": [
            {
                "id": component.id,
                "file": f"{component.id}.psd",
                "size": list(component.size),
                "bounds": list(component.bounds),
                "states": list(component.states),
            }
            for component in sorted(components, key=lambda item: item.id)
        ],
        "skipped": list(skipped),
    }
    path = target_dir / "index.json"
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="export_components.py",
        description=(
            "Export every component group of a library PSD to its own PSD, so "
            "screens can place it as a linked smart object."
        ),
    )
    parser.add_argument("library", metavar="library.psd", help="the library PSD")
    parser.add_argument("--out", required=True, metavar="dir", help="directory the components are written to")
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="id",
        help="export only these component ids",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be exported, write nothing",
    )
    args = parser.parse_args(argv)

    if shutil.which(PHOTOCRAFT) is None:
        print(f"export_components.py: {PHOTOCRAFT} is not on PATH", file=sys.stderr)
        return 2
    library = Path(args.library)
    if not library.is_file():
        print(f"export_components.py: {library} does not exist", file=sys.stderr)
        return 2

    try:
        document = read_document(library)
    except ExportError as error:
        print(f"export_components.py: {error}", file=sys.stderr)
        return 1

    components, skipped = collect(document)
    if args.only:
        wanted = set(args.only)
        missing = sorted(wanted - {component.id for component in components})
        if missing:
            print(
                "export_components.py: not in the library: " + ", ".join(missing),
                file=sys.stderr,
            )
            return 2
        components = [component for component in components if component.id in wanted]

    if not components:
        print("export_components.py: the library holds no exportable component", file=sys.stderr)
        return 1

    target_dir = Path(args.out)
    if args.dry_run:
        for component in components:
            print(f"{component.id}: {component.size[0]}x{component.size[1]} [{_states_note(component)}]")
        for note in skipped:
            print(f"skip {note}")
        return 0

    target_dir.mkdir(parents=True, exist_ok=True)
    failed: list[str] = []
    for component in components:
        try:
            export_one(library, component, target_dir / f"{component.id}.psd")
        except ExportError as error:
            failed.append(f"{component.id}: {error}")
            continue
        print(
            f"wrote {component.id}.psd ({component.size[0]}x{component.size[1]}; "
            f"{_states_note(component)})"
        )

    write_index(target_dir, [c for c in components if c.id not in {f.split(':')[0] for f in failed}], skipped)
    for note in skipped:
        print(f"skip {note}", file=sys.stderr)
    for note in failed:
        print(f"FAIL {note}", file=sys.stderr)
    print(f"{len(components) - len(failed)} exported, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
