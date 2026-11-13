"""Registration of the fgui subcommand (design contract 1, plan T-08).

The CLI framework discovers this module, so cli.py stays untouched (core D-6).
The stage consumes 02-classify and 03-assets and writes only its own stage
directory plus the FairyGUI project it is given.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from psd2ui.generate.fgui import generator
from psd2ui.generate.fgui_ir import generator as ir_generator
from psd2ui.uiir import build as ir_build
from psd2ui.uiir import markers
from psd2ui.uiir import screens as screens_module

STAGE = generator.STAGE
REPORT_SCHEMA = generator.REPORT_SCHEMA


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "fgui",
        help="generate a FairyGUI editor project from the classified component tree",
        description=(
            "Read the 02-classify component tree and the 03-assets slice record "
            "and write a FairyGUI editor project, one package per source document."
        ),
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help="artifact directory holding the upstream stages, overwritten in place",
    )
    parser.add_argument(
        "--project",
        required=True,
        metavar="project-dir",
        help="FairyGUI project directory; created when absent, refreshed in place when present",
    )
    parser.add_argument(
        "--engine",
        choices=("auto", "legacy", "ir"),
        default="auto",
        help=(
            "auto: packages declared with #screen/#lib come from the IR, which "
            "keeps one package per marker group; a document that declares none "
            "keeps the legacy one-package-per-file output (default). "
            "legacy: the classifier's component tree, always one package per "
            "document. ir: read uiir.json, which requires `psd2ui uiir --assets` first"
        ),
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    try:
        return run_fgui(
            out_dir=args.out, project_dir=args.project, engine=args.engine
        )
    except (OSError, ValueError, KeyError) as error:
        print(f"psd2ui fgui: {error}", file=sys.stderr)
        return 1


def run_fgui(out_dir: str, project_dir: str, *, engine: str = "auto") -> int:
    """Generate the FairyGUI project into *project_dir* and return an exit code.

    A document that names its packages with ``#screen`` / ``#lib`` states a
    layout the one-package-per-file model cannot express, so those documents are
    generated from the IR, where the packages already are (docs/psd-spec.md
    §2.2).  Everything else keeps the legacy output, which the committed
    products and their acceptance checks were built from.
    """
    if engine == "legacy":
        generator.generate(out_dir, project_dir)
        return 0
    if engine == "ir":
        # The parse record travels with the run: the aggregate refuses stage
        # reports that disagree about the input document, and the two stages
        # spell the source relative to different bases.  The auto path already
        # handed it forward; the explicit engine did not, so a composed build
        # failed at the very end with "stage reports disagree".
        ir_generator.generate(
            out_dir, project_dir, input_record=generator.stage_input(out_dir)
        )
        return 0
    if engine != "auto":  # pragma: no cover - the command line restricts the set
        raise ValueError(f"unknown fgui engine: {engine!r}")
    if not declares_packages(out_dir):
        generator.generate(out_dir, project_dir)
        return 0
    if _read_ir(out_dir) is None:
        # `psd2ui uiir` already ran and its output is what we are reading; only a
        # caller that came through 01-parse has an IR to build.
        _write_ir(out_dir)
    ir_generator.generate(
        out_dir, project_dir, input_record=generator.stage_input(out_dir)
    )
    return 0


def _read_ir(out_dir: str) -> Mapping[str, Any] | None:
    """The IR this run already wrote, or None when there is none."""
    path = Path(out_dir) / ir_generator.IR_NAME
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, Mapping) else None


def declares_packages(out_dir: str, *, project_root: str | Path = ".") -> bool:
    """Whether the document names its packages with markers.

    Asked of the IR when the source PSD can be found, because the answer must not
    depend on what the earlier stages kept: the classifier drops hidden layers,
    so a document whose only marker group is hidden would look marker-less and
    fall back to one package per file -- the very layout the markers exist to
    replace, with nothing in the output saying so.  The IR reads the PSD, so a
    hidden marker still declares its package (measured: it does).

    When the recorded source cannot be located -- a caller may hand this stage an
    ``--out`` directory whose parse report came from elsewhere -- the classifier's
    own view is the fallback rather than an exception: a wrong guess degrades to
    the legacy layout, while refusing would break a stage for a caller that did
    nothing wrong.
    """
    ir = _read_ir(out_dir)
    if ir is not None:
        # `psd2ui uiir` writes the answer: a screen whose rung is a marker source
        # is a package the document declared.  Asked of the IR first because an
        # IR-only out directory has no 01-parse stage to ask.
        screens = ir.get("screens") or {}
        return any(
            isinstance(scope, Mapping) and scope.get("rung") in screens_module.MARKER_SOURCES
            for scope in screens.values()
        )
    document = generator.stage_input(out_dir)
    if not document or not document.get("path"):
        raise ValueError(
            "out directory holds neither uiir.json nor an 01-parse document; "
            "cannot tell whether the document declares packages"
        )
    source = _source_path(str(document["path"]))
    declared = (
        _markers_from_source(source, project_root=project_root) if source is not None else None
    )
    if declared is not None:
        return declared
    return _markers_in_tree(out_dir)


def _markers_from_source(source: Path, *, project_root: str | Path = ".") -> bool | None:
    """The IR's answer for one PSD, or None when it cannot be read.

    *project_root* is the same base the semantic layer will use.  It used to be
    ``source.parent`` here, so the two questions were asked against two different
    documents' worth of identity; only the boolean was read, which hid the
    disagreement rather than making it harmless.
    """
    try:
        result = ir_build.build(source, project_root=project_root)
    except (OSError, ValueError):
        return None
    return any(
        scope.source in screens_module.MARKER_SOURCES
        for parsed in result.documents
        for scope in parsed.screens
    )


def _source_path(recorded: str) -> Path | None:
    """The source PSD the parse stage recorded, or None when it is not on disk.

    The record is relative to the working directory the parse stage ran in, which
    is not necessarily this process's; the checkout root is the second place to
    look, and that is where a ``psd/`` path normally lives.
    """
    for base in (Path.cwd(), Path(__file__).resolve().parents[4]):
        candidate = Path(recorded)
        candidate = candidate if candidate.is_absolute() else base / candidate
        if candidate.is_file():
            return candidate
    return None


def _markers_in_tree(out_dir: str) -> bool:
    """The classifier's view: any node whose original layer name has a marker."""
    tree = generator.stage_document(out_dir, generator.TREE_STAGE, generator.TREE_NAME)
    nodes = tree.get("nodes") or {}
    return any(
        markers.parse(str(node.get("layer") or node.get("name") or "")).is_package_root
        for node in nodes.values()
        if isinstance(node, Mapping)
    )


def _write_ir(out_dir: str) -> None:
    """Build the semantic layer the IR engine reads, from the stage's own input."""
    from psd2ui.commands.uiir import run_uiir

    document = generator.stage_input(out_dir)
    if not document or not document.get("path"):
        raise ValueError(
            "01-parse/stage.json carries no input document; the marker layout "
            "needs the source PSD to build the IR"
        )
    code = run_uiir(psd_path=str(document["path"]), out_dir=out_dir, assets=True)
    if code != 0:
        raise ValueError("uiir 报告阻断性诊断，未生成包：见上方错误码")
