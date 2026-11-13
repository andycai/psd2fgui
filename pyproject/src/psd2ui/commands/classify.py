"""Registration of the classify subcommand (design D-5/D-6, contract 6).

The CLI framework discovers this module; nothing here edits the framework
itself.  The command reads the 01-parse IR, classifies it, derives the screen
root and the display names on top of that result, writes the 02-classify
artifacts, records this stage's report and refreshes the aggregate manifest.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from psd2ui import manifest
from psd2ui.classify import base, naming, report, screen
from psd2ui.classify.auto import AutoClassifier
from psd2ui.classify.suffix import SuffixClassifier

MODES = ("suffix", "auto")
DEFAULT_MODE = "auto"


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "classify",
        help="classify the parsed IR into the 02-classify stage artifacts",
        description="Turn the mode-agnostic parse IR into a unified component tree.",
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help="output directory holding 01-parse, overwritten in place",
    )
    parser.add_argument(
        "--mode",
        choices=MODES,
        default=DEFAULT_MODE,
        help="suffix: classify from layer names; auto: from structure alone",
    )
    parser.add_argument(
        "--scramble-names",
        action="store_true",
        help="replace every layer name with deterministic nonsense before classifying",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    try:
        return run_classify(args.out, mode=args.mode, scramble_names=args.scramble_names)
    except (OSError, ValueError) as error:
        print(f"psd2ui classify: {error}", file=sys.stderr)
        return 1


def build_derived_tree(ir: base.Ir, mode: str = DEFAULT_MODE) -> base.ComponentTree:
    """Classify *ir* and derive the single screen root and the display names.

    The derivation runs on top of the classifier result, so the layer names
    read for display never reach a decision feature (design D-2/D-6, contracts
    7 and 8).  It is unconditional: even an IR with a single top-level node
    gets a root covering the whole canvas, which keeps "the root bbox equals
    the canvas" a total invariant (design contract 7).
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; known modes: {', '.join(MODES)}")
    classifier = SuffixClassifier() if mode == "suffix" else AutoClassifier()
    classified = classifier.classify(
        ir, base.ClassifyOptions(mode=mode, use_name_hints=mode == "suffix")
    )
    types = {
        node_id: classified.nodes[node_id]["type"] for node_id in classified.order()
    }
    root_id = screen.screen_id(ir)
    names = naming.display_names(ir, root_id, types)
    return base.build_tree(
        ir,
        classified.mode,
        classified.verdicts,
        classified.threshold,
        screen=(screen.derive_screen_node(ir, root_id), screen.screen_verdict(root_id)),
        names=names,
    )


def run_classify(
    out_dir: str | Path,
    mode: str = DEFAULT_MODE,
    scramble_names: bool = False,
) -> int:
    """Classify the IR in *out_dir* and return a process exit code."""
    ir = base.load_ir(out_dir)
    if scramble_names:
        ir = ir.scrambled()
    tree = build_derived_tree(ir, mode)
    base.validate_tree(tree, ir.order(), set(ir.nodes), derived=tree.derived_ids)

    artifacts = report.write_outputs(out_dir, tree)
    manifest.write_stage(
        out_dir,
        base.STAGE,
        {
            "status": "ok",
            "input": _parse_input(out_dir),
            "artifacts": artifacts,
            "missing_fonts": [],
            "degraded_nodes": [],
            "skipped_hidden": [],
        },
    )
    manifest.aggregate(out_dir)
    return 0


def _parse_input(out_dir: str | Path) -> dict[str, Any] | None:
    """Reuse the parse stage's input record so the manifest keeps one input."""
    path = Path(out_dir) / base.PARSE_STAGE / manifest.STAGE_REPORT_NAME
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload.get("input")
