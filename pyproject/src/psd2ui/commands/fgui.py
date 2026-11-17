"""Registration of the fgui subcommand (design contract 1, plan T-08).

The CLI framework discovers this module, so cli.py stays untouched (core D-6).
The stage reads the semantic layer (``uiir.json``) and writes its own stage
directory plus the FairyGUI project it is given.
"""

from __future__ import annotations

import argparse
import sys

from psd2ui.generate.fgui_ir import generator

STAGE = generator.STAGE
REPORT_SCHEMA = generator.REPORT_SCHEMA


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "fgui",
        help="generate a FairyGUI editor project from the semantic layer",
        description=(
            "Read uiir.json and write a FairyGUI editor project, one package "
            "per artifact directory."
        ),
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help="artifact directory holding uiir.json, overwritten in place",
    )
    parser.add_argument(
        "--project",
        required=True,
        metavar="project-dir",
        help="FairyGUI project directory; created when absent, refreshed in place when present",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    try:
        return run_fgui(out_dir=args.out, project_dir=args.project)
    except (OSError, ValueError, KeyError) as error:
        print(f"psd2ui fgui: {error}", file=sys.stderr)
        return 1


def run_fgui(out_dir: str, project_dir: str) -> int:
    """Generate the FairyGUI project into *project_dir* and return an exit code.

    The packages are the ones the semantic layer found (docs/psd-spec.md §1, §7):
    one per document, named by its path.
    """
    generator.generate(out_dir, project_dir)
    return 0
