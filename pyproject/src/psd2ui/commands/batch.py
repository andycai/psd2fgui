"""Registration of the `batch` subcommand: many documents, one run.

The unified `build` command is deliberately about a single document: its
acceptance report answers "is *this* interface correct".  Production is about
hundreds of documents, and the two questions have different failure modes -- one
bad document out of two hundred must not discard the hundred and ninety-nine
that are fine, and a run has to say afterwards which ones it processed.

So this command adds orchestration and nothing else:

* every document gets its own output directory, named by
  :func:`psd2ui.doc_key.doc_key`, so no document can overwrite another's stages;
* the target that is meant to be shared -- the FairyGUI project -- is shared,
  and the stage files its products under the document's name;
* one document failing is recorded and the run continues, because a batch that
  stops at the first problem cannot tell you what the other 199 look like.  The
  exit status is still non-zero, so a caller that only looks at the code is not
  misled.

It runs the documents one at a time on purpose: they all write into the same
FairyGUI project, and two stages writing one project at once is how a project
gets corrupted.  Parallel stages are a separate change with their own
verification, not a flag on this one.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd2ui import pipeline
from psd2ui.doc_key import doc_key
from psd2ui.ir import serialize

USAGE_ERROR = 2
BATCH_FAILED = 1

REPORT_NAME = "batch.json"
REPORT_SCHEMA = "psd2ui.batch/1"


@dataclass
class DocumentRun:
    """What happened to one document, in the form the summary records it."""

    source: str
    key: str
    out_dir: str
    stages: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None

    def payload(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "key": self.key,
            "out": self.out_dir,
            "status": "ok" if self.ok else "failed",
            "stages": dict(sorted(self.stages.items())),
            "error": self.error,
            "seconds": round(self.seconds, 3),
        }


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "batch",
        help="build many documents into one shared FairyGUI project",
        description=(
            "Run the whole pipeline for every given PSD, each into its own output "
            "directory, then write a summary naming every document's status. One "
            "document failing does not stop the others; the exit status still "
            "reports that something failed."
        ),
    )
    parser.add_argument(
        "psd_paths",
        nargs="+",
        metavar="psd-path",
        help="one or more .psd files, or directories that are searched for them",
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="root-dir",
        help="root directory; each document writes into <root>/<document-key>",
    )
    parser.add_argument(
        "--fgui-project",
        default=None,
        metavar="dir",
        help=f"shared FairyGUI project (default {pipeline.DEFAULT_FGUI_PROJECT})",
    )
    parser.add_argument(
        "--mode",
        choices=("suffix", "auto"),
        default=pipeline.DEFAULT_MODE,
        help="classify mode, as for `build`",
    )
    parser.add_argument(
        "--fgui-engine",
        choices=("legacy", "ir"),
        default="legacy",
        help=(
            "legacy: FairyGUI from the classifier's component tree (default); "
            "ir: from the semantic layer, which the fgui pipeline then includes"
        ),
    )
    parser.add_argument(
        "--variant",
        default=None,
        metavar="spec",
        help="comma separated IR transforms applied before classification",
    )
    parser.add_argument(
        "--stop-on-error",
        action="store_true",
        help="stop at the first failing document instead of processing the rest",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list the documents and their output directories, then stop",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    return run_batch(
        args.psd_paths,
        args.out,
        fgui_project=args.fgui_project,
        fgui_engine=args.fgui_engine,
        mode=args.mode,
        variant=args.variant,
        stop_on_error=args.stop_on_error,
        dry_run=args.dry_run,
    )


def discover(paths: Sequence[str]) -> list[Path]:
    """Every PSD the arguments name, in a stable order, with duplicates removed.

    A directory contributes the .psd files directly inside it, sorted; a file
    contributes itself.  Sorting is what makes a run reproducible: the order the
    shell expands a glob in is not something a build should depend on.
    """
    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            found.extend(sorted(p for p in path.glob("*.psd") if p.is_file()))
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError(f"{raw} does not exist")
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in found:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return unique


def plan_documents(documents: Sequence[Path], out_root: str | Path) -> list[tuple[Path, str, Path]]:
    """Pair each document with its key and output directory.

    Two documents that would share a key are refused before anything runs: they
    would write into the same directory, so the second would silently replace the
    first -- the exact defect per-document keys exist to prevent.
    """
    root = Path(out_root)
    planned: list[tuple[Path, str, Path]] = []
    by_key: dict[str, Path] = {}
    for document in documents:
        key = doc_key(document)
        previous = by_key.get(key)
        if previous is not None:
            raise ValueError(
                f"{document} and {previous} would both be filed under {key!r}; "
                "rename one of them (a batch keys its output directories by document name)"
            )
        by_key[key] = document
        planned.append((document, key, root / key))
    return planned


def run_batch(
    psd_paths: Sequence[str],
    out_root: str | Path,
    *,
    fgui_project: str | Path | None = None,
    fgui_engine: str = "legacy",
    mode: str = pipeline.DEFAULT_MODE,
    variant: str | None = None,
    stop_on_error: bool = False,
    dry_run: bool = False,
) -> int:
    """Build every document and write the summary; return a process exit code."""
    try:
        documents = discover(psd_paths)
    except ValueError as error:
        print(f"psd2ui batch: {error}", file=sys.stderr)
        return USAGE_ERROR
    if not documents:
        print("psd2ui batch: no .psd files were named", file=sys.stderr)
        return USAGE_ERROR
    try:
        planned = plan_documents(documents, out_root)
    except ValueError as error:
        print(f"psd2ui batch: {error}", file=sys.stderr)
        return USAGE_ERROR

    fgui = Path(fgui_project) if fgui_project is not None else pipeline.DEFAULT_FGUI_PROJECT

    if dry_run:
        for document, key, out_dir in planned:
            print(f"{document} -> {out_dir} (project {fgui})")
        return 0

    runs: list[DocumentRun] = []
    for document, key, out_dir in planned:
        run = DocumentRun(source=str(document), key=key, out_dir=str(out_dir))
        started = time.perf_counter()
        try:
            run.stages.update(
                pipeline.run_build(
                    document,
                    out_dir,
                    mode=mode,
                    variant=variant,
                    fgui_project=fgui,
                    fgui_engine=fgui_engine,
                )
            )
        except pipeline.NodeFailure as failure:
            run.error = str(failure)
            # The node's name, not its artifact directory: a node that writes no
            # numbered stage (``ir``) has no directory, and keying by it turned
            # its failures into a "None" entry in the summary.
            run.stages = {failure.node: "failed"}
        except (OSError, ValueError) as error:
            run.error = f"{type(error).__name__}: {error}"
        run.seconds = time.perf_counter() - started
        runs.append(run)
        status = "ok  " if run.ok else "FAIL"
        print(f"{status} {document} -> {out_dir} ({run.seconds:.1f}s)")
        if run.error is not None:
            print(f"     {run.error}", file=sys.stderr)
            if stop_on_error:
                break

    summary = write_summary(out_root, runs, fgui=fgui)
    failed = [run for run in runs if not run.ok]
    suffix = f"; {len(failed)} of {len(runs)} failed" if failed else ""
    print(f"psd2ui batch: {len(runs) - len(failed)} of {len(runs)} documents ok{suffix}")
    print(f"psd2ui batch: summary at {summary}")
    return BATCH_FAILED if failed else 0


def write_summary(
    out_root: str | Path,
    runs: Sequence[DocumentRun],
    *,
    fgui: Path,
) -> Path:
    """Record every document's outcome beside the per-document directories.

    Fully determined by the runs it is given, so replaying the same batch writes
    the same bytes: no timestamps, no paths that depend on where the tool was
    invoked from beyond what the caller passed.
    """
    root = Path(out_root)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": REPORT_SCHEMA,
        "fgui_project": fgui.as_posix(),
        "documents": [run.payload() for run in runs],
        "counts": {
            "ok": sum(1 for run in runs if run.ok),
            "failed": sum(1 for run in runs if not run.ok),
        },
    }
    return serialize.dump_json(payload, root / REPORT_NAME)
