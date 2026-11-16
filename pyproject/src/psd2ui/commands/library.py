"""Registration of the `library` subcommand: index the component library.

A library is the set of PSDs under ``art/library/``; each one is a package named
by its path, and each component is a top-level node of its document -- a group or
a smart object, since a kit's component is routinely the latter.  A screen links a component by
referencing its file.  Two things have to be answerable without opening every kit
by hand, and this command answers both:

* **does this component id exist, and which package owns it** -- ``index.json``;
* **which components still need work** -- the summary prints the ones missing
  state layers, which is the list an artist actually acts on.

It writes the index rather than holding it in memory because the exporter, the
structure checker and a screen's link all have to read the same answer.  Nothing
here decides that a gap is fatal: a component with fewer states still exports and
still links, so the summary is a report and the exit status stays 0 unless the
library itself is inconsistent (a duplicate id, or a PSD with nothing exportable).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from psd2ui import library

USAGE_ERROR = 2
LIBRARY_INCONSISTENT = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "library",
        help="index the component library and report the gaps",
        description=(
            "Scan every PSD under a directory and write index.json: one entry per "
            "component with its package, file, states, slots and size. "
            "Prints the components that are missing state layers or slots."
        ),
    )
    parser.add_argument(
        "root",
        nargs="?",
        default="art/library",
        metavar="dir",
        help="directory to scan; the path names each package (default art/library)",
    )
    parser.add_argument(
        "--out",
        default=None,
        metavar="index.json",
        help="where the index is written (default <dir>/index.json)",
    )
    parser.add_argument(
        "--project-root",
        default=".",
        metavar="dir",
        help="repository root the recorded paths are relative to (default cwd)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="report only: write nothing, exit 1 when the library is inconsistent",
    )
    parser.add_argument(
        "--min-references",
        type=int,
        default=None,
        metavar="n",
        help=(
            "also report the components the given screen documents reference at "
            "least n times; needs --screen"
        ),
    )
    parser.add_argument(
        "--screen",
        action="append",
        default=[],
        metavar="name=path",
        help="a screen document to count references from, as name=path to an IR (repeatable)",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    return run_library(
        args.root,
        out=args.out,
        project_root=args.project_root,
        check=args.check,
        screens=args.screen,
        min_references=args.min_references,
    )


def run_library(
    root: str | Path,
    *,
    out: str | None = None,
    project_root: str | Path = ".",
    check: bool = False,
    screens: list[str] | None = None,
    min_references: int | None = None,
) -> int:
    """Scan the library, write the index and print what is missing."""
    index = library.scan(root, project_root=project_root)

    if not library.library_psds(Path(root)):
        print(
            f"psd2ui library: {root} holds no .psd; "
            "point it at a directory of library PSDs",
            file=sys.stderr,
        )
        return USAGE_ERROR

    target = Path(out) if out is not None else Path(root) / library.INDEX_NAME
    if not check:
        library.write(index, target)
        print(f"psd2ui library: {len(index.components)} components -> {target}")

    for package, ids in index.by_package().items():
        print(f"  {package}: {len(ids)} components")

    missing = {
        entry.id: entry.missing_states
        for entry in index.components.values()
        if entry.missing_states
    }
    if missing:
        print(f"  {len(missing)} of {len(index.components)} are missing state layers:")
        for component_id, states in sorted(missing.items()):
            print(f"    {component_id}: " + "、".join("@" + state for state in states))
    else:
        print("  every component with state layers carries all five")

    if screens:
        _report_references(index, screens, min_references)

    for note in index.problems:
        print(f"psd2ui library: {note}", file=sys.stderr)
    if index.problems:
        return LIBRARY_INCONSISTENT
    return 0


def _report_references(
    index: library.LibraryIndex, screens: list[str], min_references: int | None
) -> None:
    """Count how often each component id is referenced across the given screens.

    The count is what decides whether a component's missing states are worth
    filling now or later: an id used by two screens is used in two places.
    """
    import json

    counts: dict[str, int] = {}
    unknown: set[str] = set()
    for entry in screens:
        name, _, path = entry.partition("=")
        if not path:
            print(f"psd2ui library: --screen needs name=path, got {entry!r}", file=sys.stderr)
            continue
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            print(f"psd2ui library: {name}: unreadable IR ({error})", file=sys.stderr)
            continue
        for document in payload.get("documents") or ():
            for node in (document.get("nodes") or {}).values():
                component = (node.get("smart_object") or {}).get("component")
                if not component:
                    continue
                counts[component] = counts.get(component, 0) + 1
                if component not in index.components:
                    unknown.add(component)

    threshold = min_references if min_references is not None else 2
    frequent = sorted(
        ((component, count) for component, count in counts.items() if count >= threshold),
        key=lambda item: (-item[1], item[0]),
    )
    print(f"  referenced at least {threshold} time(s) across {len(screens)} screen(s):")
    for component, count in frequent:
        mark = "" if component in index.components else "  (not in the library)"
        print(f"    {component}: {count}{mark}")
    if unknown:
        print(
            "  referenced but absent from the library: " + "、".join(sorted(unknown)),
            file=sys.stderr,
        )
