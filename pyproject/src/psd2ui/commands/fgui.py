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
from psd2ui.uiir import roles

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
            "auto: a document whose path names a package (under screens/ or "
            "library/) comes from the IR, one package per document; a document "
            "outside both keeps the legacy one-package-per-file output (default). "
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

    A document whose path names a package (``screens/**`` or ``library/**``) is
    generated from the IR, where the packages already are (docs/psd-spec.md
    §1).  Everything else keeps the legacy output, which the committed products
    and their acceptance checks were built from.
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


def declares_packages(out_dir: str) -> bool:
    """Whether the document's path names a package.

    The path is the answer (§1): a PSD under ``screens/`` or ``library/`` is a
    package, anything else declares nothing and is built as one package per file
    so an unsorted document still produces something.  Asked of the IR first,
    because an IR-only out directory has no 01-parse stage to ask; the parse
    stage records the same path, so both answers agree by construction.
    """
    ir = _read_ir(out_dir)
    if ir is not None:
        documents = ir.get("documents") or {}
        return any(roles.role_of(str(key)) is not None for key in documents)
    document = generator.stage_input(out_dir)
    if not document or not document.get("path"):
        raise ValueError(
            "out directory holds neither uiir.json nor an 01-parse document; "
            "cannot tell whether the document declares a package"
        )
    return roles.role_of(str(document["path"])) is not None


def _source_path(recorded: str) -> Path | None:
    """The source PSD the parse stage recorded, or None when it is not on disk.

    The record is relative to the working directory the parse stage ran in, which
    is not necessarily this process's; the checkout root is the second place to
    look, and that is where an ``art/`` path normally lives.
    """
    for base in (Path.cwd(), Path(__file__).resolve().parents[4]):
        candidate = Path(recorded)
        candidate = candidate if candidate.is_absolute() else base / candidate
        if candidate.is_file():
            return candidate
    return None


def _write_ir(out_dir: str) -> None:
    """Build the semantic layer the IR engine reads, from the stage's own input."""
    from psd2ui.commands.uiir import run_uiir

    document = generator.stage_input(out_dir)
    if not document or not document.get("path"):
        raise ValueError(
            "01-parse/stage.json carries no input document; the path layout "
            "needs the source PSD to build the IR"
        )
    source = _source_path(str(document["path"]))
    if source is None:
        raise ValueError(f"找不到源 PSD：{document['path']}")
    code = run_uiir(psd_path=str(source), out_dir=out_dir, assets=True)
    if code != 0:
        raise ValueError("uiir 报告阻断性诊断，未生成包：见上方错误码")
