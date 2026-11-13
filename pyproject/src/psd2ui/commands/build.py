"""Registration of the unified `build` entry point and the `clean` command.

The CLI framework discovers this module, so cli.py stays untouched (core D-6).

`build` is the one command a caller needs: it names the deliverables wanted and
the pipeline is composed from the nodes that produce them.

    psd2ui build fgui --src art/screens/bag.psd
    psd2ui build --src art/screens/bag.psd          # every target (there is one)

Nothing positional names a directory that is not a convention: the artifacts go
to ``artifacts/<document key>`` and the FairyGUI project to ``fguiproject``.
Each of those is overridable, but a canonical run never has to say so.

`clean` is the opposite: it exists so that a rebuild can start from nothing, and
it therefore deletes only directories the caller names explicitly.  A wildcard or
an implicit default would make an ordinary convenience command destructive.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from psd2ui import pipeline

USAGE_ERROR = 2
BUILD_ERROR = 1

#: Characters that make a path a pattern rather than a directory.  The shell
#: would have expanded them already in the common case, so seeing one here means
#: the caller quoted it on purpose -- and a quoted pattern is not a list of
#: directories to delete.
_WILDCARDS = ("*", "?", "[")


def parse_targets(values: Iterable[str]) -> tuple[str, ...]:
    """The targets a caller asked for, accepting ``fgui`` as one of several arguments.

    A comma is accepted because it is how the deliverable is usually spelled out
    in a sentence; spaces would otherwise make the same request two arguments.
    Unknown names are refused by :func:`psd2ui.pipeline.context`, before anything
    is written, rather than silently dropped here: a typo must not turn into a
    build of something else.
    """
    return tuple(
        dict.fromkeys(
            name.strip()
            for value in values
            for name in value.split(",")
            if name.strip()
        )
    )


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "build",
        help="compose a pipeline from the nodes and run it",
        description=(
            "Produce the named deliverables from one PSD. The targets select the "
            "pipeline: fgui runs parse, classify, assets, the semantic layer (ir) "
            "and fgui. Any node that fails stops the run and is named."
        ),
    )
    parser.add_argument(
        "targets",
        nargs="*",
        metavar="target",
        help=(
            f"deliverables to produce: {', '.join(pipeline.ALL_TARGETS)}; "
            "comma separated or repeated (default: all of them)"
        ),
    )
    parser.add_argument(
        "--src",
        required=True,
        metavar="psd-path",
        help="path to the source .psd file",
    )
    parser.add_argument(
        "--out",
        default=None,
        metavar="artifact-dir",
        help="artifact directory (default: artifacts/<document key>)",
    )
    parser.add_argument(
        "--mode",
        choices=("suffix", "auto"),
        default=pipeline.DEFAULT_MODE,
        help="suffix: classify from layer names; auto: from structure alone",
    )
    parser.add_argument(
        "--variant",
        default=None,
        metavar="spec",
        help="comma separated IR transforms applied before classification",
    )
    parser.add_argument(
        "--fgui-project",
        default=None,
        metavar="dir",
        help=f"FairyGUI project (default: {pipeline.DEFAULT_FGUI_PROJECT})",
    )
    parser.add_argument(
        "--engine",
        choices=("auto", "legacy", "ir"),
        default="auto",
        help="FairyGUI generator: auto decides by whether the document declares packages",
    )
    parser.add_argument(
        "--project-root",
        default=".",
        metavar="dir",
        help=(
            "base every layer identity and FGUI item id is derived from (default: cwd); "
            "changing it renames every identity the run produces, so pin it in CI"
        ),
    )
    parser.add_argument(
        "--nineslice-single-axis",
        action="store_true",
        help=(
            "also publish a border that is safe for one stretch direction only; "
            "the asset then must not be resized along the other axis"
        ),
    )
    parser.add_argument(
        "--library-index",
        default=None,
        metavar="index.json",
        help=(
            "component library index written by `psd2ui library`; a screen's copied "
            "component then resolves to the library package instead of a duplicate"
        ),
    )
    parser.set_defaults(handler=_run_build)

    cleaner = subparsers.add_parser(
        "clean",
        help="delete the products of an earlier run, then rebuild from nothing",
        description=(
            "Delete the directories named by --products. There is no default and "
            "no wildcard: every directory to remove has to be spelled out."
        ),
    )
    cleaner.add_argument(
        "--products",
        required=True,
        nargs="+",
        metavar="dir",
        help="one or more product directories to delete, named explicitly",
    )
    cleaner.set_defaults(handler=_run_clean)


def _run_build(args: argparse.Namespace) -> int:
    return build(
        args.src,
        targets=parse_targets(args.targets) or pipeline.ALL_TARGETS,
        out=args.out,
        mode=args.mode,
        variant=args.variant,
        fgui_project=args.fgui_project,
        fgui_engine=args.engine,
        project_root=args.project_root,
        library_index=args.library_index,
        nineslice_single_axis=args.nineslice_single_axis,
    )


def build(
    src: str,
    *,
    targets: Iterable[str] = pipeline.ALL_TARGETS,
    out: str | None = None,
    mode: str = pipeline.DEFAULT_MODE,
    variant: str | None = None,
    fgui_project: str | None = None,
    fgui_engine: str = "auto",
    project_root: str = ".",
    library_index: str | None = None,
    nineslice_single_axis: bool = False,
) -> int:
    """Compose the pipeline for *targets*, run it, then record the verdicts.

    A variant run leaves the canonical path entirely (design D-6): its exit code
    follows the nodes alone, and the artifacts record that the canonical items
    were not evaluated rather than that they failed.  They are not applicable --
    the variant departs from the document on purpose -- and reporting them as a
    failure would be false, while omitting them would let a reader believe a
    canonical product was checked.
    """
    try:
        request = pipeline.context(
            src,
            out=out,
            targets=targets,
            mode=mode,
            variant=variant,
            fgui_project=fgui_project,
            fgui_engine=fgui_engine,
            project_root=project_root,
            library_index=library_index,
            nineslice_single_axis=nineslice_single_axis,
        )
    except ValueError as error:
        print(f"psd2ui build: {error}", file=sys.stderr)
        return USAGE_ERROR

    try:
        pipeline.run(request)
    except pipeline.NodeFailure as failure:
        print(f"psd2ui build: {failure}", file=sys.stderr)
        return BUILD_ERROR
    except (OSError, ValueError) as error:
        print(f"psd2ui build: {error}", file=sys.stderr)
        return BUILD_ERROR

    if variant is not None:
        from psd2ui.verify import report

        report.write_not_applicable(request.out, variant)
        return 0

    from psd2ui.verify import report

    verdicts = run_verification(request)
    # A target whose product this run did not produce has no verdict to fold in;
    # the items are judged where they apply and the report says which targets ran.
    failed = sorted(
        item
        for item, verdict in verdicts.items()
        if report.verdict_status(verdict) != "passed"
    )
    if failed:
        print(
            "psd2ui build: the acceptance checks failed: " + ", ".join(failed),
            file=sys.stderr,
        )
        return BUILD_ERROR
    return 0


def run_verification(request: pipeline.Context) -> Mapping[str, Any]:
    """Write the acceptance report beside the artifacts; return its verdicts.

    The product locations are the ones this run resolved, so the checks inspect
    exactly what it produced, and only the targets it selected.
    """
    from psd2ui.verify import report

    verdicts = report.evaluate(
        out_dir=request.out,
        psd_path=request.src,
        fgui_project=request.fgui_project,
        targets=request.targets,
    )
    closure = report.editor_confirmed(
        Path(request.out) / report.FGUI_STAGE / report.CLOSURE_NAME
    )
    report.write_report(request.out, verdicts, closure, targets=request.targets)
    return verdicts


def _run_clean(args: argparse.Namespace) -> int:
    return clean(args.products)


def contains(candidate: Path, other: Path) -> bool:
    """Whether *candidate* is *other* or one of its ancestors."""
    return candidate == other or candidate in other.parents


def refusal(path: str, *, protected: Sequence[Path]) -> str | None:
    """Explain why *path* must not be deleted, or return None when it is safe.

    The named directory is deleted outright, so a path that turns out to name
    this checkout or one of its parents would take the working tree with it.
    Instead of trusting the caller to notice, every path that contains one of
    *protected* is refused -- which is also what catches '.' , '..' and the empty
    string, none of which look dangerous at the call site.
    """
    for marker in _WILDCARDS:
        if marker in path:
            return f"refusing to treat {path!r} as a pattern; name each directory"
    resolved = Path(path).resolve()
    for anchor in protected:
        if contains(resolved, anchor.resolve()):
            return f"refusing to delete {resolved}: it contains {anchor.resolve()}"
    return None


def clean(products: Sequence[str], *, cwd: Path | None = None) -> int:
    """Delete every directory in *products*, or none of them.

    Every path is checked before anything is removed, so a rejected request
    leaves the tree exactly as it was.
    """
    protected = [pipeline.REPO_ROOT, cwd if cwd is not None else Path.cwd()]
    for path in products:
        reason = refusal(path, protected=protected)
        if reason is not None:
            print(f"psd2ui clean: {reason}", file=sys.stderr)
            return USAGE_ERROR

    for path in products:
        target = Path(path)
        if not target.exists():
            print(f"psd2ui clean: {path} does not exist; nothing to remove")
            continue
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as error:
            # Named rather than raised: a traceback here would say "Permission
            # denied" and leave the reader unsure which of several paths failed.
            print(f"psd2ui clean: {path}: {error}", file=sys.stderr)
            return BUILD_ERROR
        print(f"psd2ui clean: removed {path}")
    return 0
