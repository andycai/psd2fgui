"""Screen assembly: is there one entry per target, and does it show the tree?

Design D-7 / contract 6.  The earlier items each asked whether *a part* of the
product was right -- the description parsed, the geometry matched.  None asked
whether the target has a single thing a person can open that contains the whole
interface, so fifty disconnected components passed.  This module answers that
question for the one target that exists here.

Every judgement is made on the product itself rather than on the generator's own
account of it: the component's display list and the files it references.

Boundary: this decides structure and entry, not appearance.  Whether the
assembled interface *looks* right is still a human question -- the FairyGUI
product has no unattended renderer.  A green structure item must not be read as
a visual acceptance.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as element_tree
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

PASSED = "passed"
FAILED = "failed"

CLASSIFY_STAGE = "02-classify"
TREE_NAME = "component-tree.json"
FGUI_STAGE = "06-fgui"
REPORT_NAME = "report.json"
FGUI_DISPLAY_LIST = "displayList"
FGUI_COMPONENT_TAG = "component"

#: The value the IR engine's stage report carries under ``engine``.  Its Screen
#: is a package root, not the document root, so the display list is judged by
#: its references rather than by the component tree's root children.
IR_ENGINE = "uiir"

REPO_ROOT = Path(__file__).resolve().parents[4]


class AssemblyError(Exception):
    """One backend's entry is not an assembled interface.

    Carries the entry it was judging so the failure still names the product the
    reader would have opened.
    """

    def __init__(self, entry: str, detail: str) -> None:
        super().__init__(detail)
        self.entry = entry
        self.detail = detail


def _stage_report(out_dir: Path, stage: str) -> Mapping[str, Any]:
    path = out_dir / stage / REPORT_NAME
    if not path.is_file():
        raise ValueError(f"{stage}/{REPORT_NAME} is missing from {out_dir}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"{stage}/{REPORT_NAME} is not a JSON object")
    return payload


def _tree(out_dir: Path) -> Mapping[str, Any]:
    path = out_dir / CLASSIFY_STAGE / TREE_NAME
    if not path.is_file():
        raise ValueError(f"{CLASSIFY_STAGE}/{TREE_NAME} is missing from {out_dir}")
    return json.loads(path.read_text(encoding="utf-8"))


def _relative(recorded: Any) -> PurePosixPath:
    """A product path a report recorded relative to its own project root.

    Rejects the absolute and parent-escaping forms the inventory helpers also
    refuse: a report is data, and joining whatever it names would let a bad
    report point this check at a file outside the project it describes.
    """
    if not isinstance(recorded, str) or not recorded:
        raise ValueError(f"the report records an unusable product name {recorded!r}")
    path = PurePosixPath(recorded)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"the report records {recorded!r}, which is not relative")
    return path


def _strip_label(project_dir: Path, path: PurePosixPath) -> PurePosixPath:
    """Drop the project label a report may have prefixed its product with."""
    label = Path(project_dir).name
    if path.parts and path.parts[0] == label:
        return PurePosixPath(*path.parts[1:])
    return path


def _display(project_dir: Path, recorded: Any) -> str:
    """A product path as a reader would name it, with the project label kept."""
    label = Path(project_dir).name
    path = _strip_label(project_dir, _relative(recorded))
    return f"{label}/{path.as_posix()}" if path.parts else label


def _product(project_dir: Path, recorded: Any) -> Path:
    """Resolve a path a report recorded relative to its own project root."""
    path = _strip_label(project_dir, _relative(recorded))
    return Path(project_dir) / Path(path)


# --- fgui -------------------------------------------------------------------


def _check_library_package(report: Mapping[str, Any], project: Path) -> dict[str, str]:
    """A document with no interface: every described file must exist.

    docs/psd-spec.md §2.7 allows a library-only PSD (a PSD with only #lib
    groups), and such a document has no screen to compare a display list
    against.  What can still be judged is assembly: the report names
    descriptions and pictures, and every one of them has to be on disk.
    """
    components = [
        item
        for item in report.get("components", ())
        if isinstance(item, Mapping) and item.get("file")
    ]
    if not components:
        raise ValueError(f"{FGUI_STAGE}: its report describes no component")
    entry = _display(project, components[0]["file"])
    missing = [item["file"] for item in components if not _product(project, item["file"]).is_file()]
    resources = [
        item
        for item in report.get("resources", ())
        if isinstance(item, Mapping) and item.get("file")
    ]
    missing.extend(
        item["file"] for item in resources if not _product(project, item["file"]).is_file()
    )
    if missing:
        raise AssemblyError(entry, f"the package names files that are not there: {missing}")
    return {
        "status": PASSED,
        "entry": entry,
        "detail": "library package: this document has no screen component",
    }


def _cross_package_problem(child: Any, project_dir: Path) -> list[str]:
    """Why a cross-package reference does not resolve, or an empty list.

    The reference names the target package by id and the file by ``path + name``,
    so resolution walks the project's packages rather than this package's
    component table: the description is deliberately absent here.
    """
    package_id = child.get("pkg")
    file_name = child.get("fileName")
    node_id = child.get("id")
    if not file_name:
        return [f"{node_id} names package {package_id} but no fileName"]
    assets = Path(project_dir) / "assets"
    for package_dir in sorted(path for path in assets.iterdir() if path.is_dir()):
        description = package_dir / "package.xml"
        if not description.is_file():
            continue
        declared = element_tree.parse(description).getroot().get("id")  # noqa: S314
        if declared != package_id:
            continue
        if (package_dir / file_name).is_file():
            return []
        return [f"{node_id} -> {package_dir.name}/{file_name} (missing)"]
    return [f"{node_id} names package {package_id}, which the project does not have"]


def check_fgui(out_dir: Path, fgui_project: Path) -> dict[str, str]:
    """The component exists and its display list matches the tree root's children."""
    report = _stage_report(out_dir, FGUI_STAGE)
    if "screen" not in report:
        raise ValueError(f"{FGUI_STAGE}: its report has no 'screen' entry at all")
    screen = report["screen"]
    if screen is None:
        # An explicit null states that the document has no interface (a library
        # package); a missing key would mean the report lost it, which is a
        # defect and is judged differently below.
        return _check_library_package(report, fgui_project)
    if not isinstance(screen, Mapping):
        raise ValueError(f"{FGUI_STAGE}: its 'screen' entry is not an object")
    component = screen.get("component")
    entry = _display(fgui_project, component)
    path = _product(fgui_project, component)
    if not path.is_file():
        raise AssemblyError(entry, f"the screen component does not exist: {path}")

    tree = _tree(out_dir)
    roots = list(tree["root"])
    if len(roots) != 1:
        raise AssemblyError(entry, f"the component tree has {len(roots)} roots, not one")
    expected = list(tree["nodes"][roots[0]].get("children", ()))

    # Parsed file is the FGUI component this stage just wrote into the project
    # directory, not third-party input; defusedxml is not a dependency and adding
    # one to read our own output would be the larger change.
    display = element_tree.parse(path).getroot().find(  # noqa: S314
        FGUI_DISPLAY_LIST
    )
    if display is None:
        raise AssemblyError(entry, f"{path} has no <{FGUI_DISPLAY_LIST}>")
    actual = [child.get("id") for child in display]
    # The IR engine describes several packages, one per #screen/#lib group, so
    # the Screen being checked is a *package* root and its display list holds
    # that package's content.  The component tree describes the whole document,
    # so the two lists are not two spellings of one thing and comparing them
    # would fail on every correct export.  What still has to hold -- and is
    # checked below -- is that every component the screen names was written.
    if report.get("engine") != IR_ENGINE and actual != expected:
        raise AssemblyError(
            entry,
            f"the display list children {actual} do not match the tree root's "
            f"children {expected}",
        )

    # The display list names its component children by id and refers to their
    # files; resolving those references is what separates an assembled screen
    # from a root that points at component files that were never written.
    # The display list names a component by ``src``, which is the *definition's*
    # editor id: a placement of a smart object carries an ``id`` of its own
    # (``834urxc7``) and still points at the definition's id (``u6x3ml1e``).  The
    # report says which of its fields is that id -- ``id`` when it carries one
    # (the IR engine), ``node`` otherwise, because the legacy generator's item
    # ids are its node ids.  Indexing by ``node`` alone made every IR-engine
    # product fail this item with "(no component record)" while all its files
    # were present and `ofgui validate` called the project VALID; the earlier
    # fixtures hid it by putting the editor id in ``node``.
    files: dict[str, str] = {}
    for item in report.get("components", ()):
        if not isinstance(item, Mapping) or not item.get("file"):
            continue
        key = item.get("id") or item.get("node")
        if key:
            files[str(key)] = str(item["file"])
    unresolved: list[str] = []
    for child in display:
        if child.tag != FGUI_COMPONENT_TAG:
            continue
        node_id = child.get("src") or child.get("id")
        package_id = child.get("pkg")
        if package_id:
            # A cross-package reference names the *target* package and its file,
            # because the description lives there and not here.  Looking the
            # instance's id up in this package's component table could never
            # succeed -- measured: an `ofgui validate`-clean product failed this
            # item with "(no component record)".
            unresolved.extend(_cross_package_problem(child, fgui_project))
            continue
        recorded = files.get(node_id)
        if recorded is None:
            unresolved.append(f"{node_id} (no component record)")
            continue
        target = _product(fgui_project, recorded)
        if not target.is_file():
            unresolved.append(f"{node_id} -> {recorded} (missing)")
    if unresolved:
        raise AssemblyError(
            entry,
            f"the screen component refers to component files that are not there: "
            f"{unresolved}",
        )
    return {"status": PASSED, "entry": entry, "detail": ""}


# --- the aggregated item ----------------------------------------------------


#: The targets the item judges, in the order it reports them.
BACKENDS: tuple[str, ...] = ("fgui",)


def check_screen_assembly(
    out_dir: str | Path,
    fgui_project: str | Path,
    *,
    targets: Sequence[str] | None = None,
) -> dict[str, dict[str, str]]:
    """Judge each target's entry independently.

    A backend that raises is failed with its own detail; the others keep their
    verdicts, which is what lets a reader locate the broken target (FRD AC-9).

    *targets* restricts the judgement to the deliverables a run produced.  A
    target that was not asked for has no product to assemble, and judging it
    would fail the run for something nobody requested.
    """
    out = Path(out_dir)
    checks = {
        "fgui": lambda: check_fgui(out, Path(fgui_project)),
    }
    selected = tuple(targets) if targets is not None else BACKENDS
    results: dict[str, dict[str, str]] = {}
    for backend in selected:
        results[backend] = _verdict(checks[backend])
    return results


def _verdict(run: Any) -> dict[str, str]:
    try:
        return run()
    except AssemblyError as error:
        return {"status": FAILED, "entry": error.entry, "detail": error.detail}
    except Exception as error:  # noqa: BLE001 - any failure is a failed backend
        return {
            "status": FAILED,
            "entry": "",
            "detail": f"{type(error).__name__}: {error}",
        }


__all__ = [
    "AssemblyError",
    "FAILED",
    "PASSED",
    "check_fgui",
    "check_screen_assembly",
]
