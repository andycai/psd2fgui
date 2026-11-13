"""Registration of the `parse` subcommand."""

from __future__ import annotations

import argparse
import sys

from psd2ui import variants


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "parse",
        help="parse a PSD file into the 01-parse stage artifacts",
        description="Parse a PSD file and write the mode-agnostic 01-parse artifacts.",
    )
    parser.add_argument("psd_path", metavar="psd-path", help="path to the source .psd file")
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help="output directory, overwritten in place",
    )
    parser.add_argument(
        "--variant",
        default=None,
        metavar="spec",
        help="comma separated IR transforms: " + ", ".join(variants.VARIANT_NAMES),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="accepted for symmetry with later stages; parse always overwrites",
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    # Imported lazily so that `psd2ui --help` does not pay for the PSD stack.
    from psd2ui.parse.pipeline import run_parse

    try:
        return run_parse(
            psd_path=args.psd_path,
            out_dir=args.out,
            variant_spec=args.variant,
        )
    except (OSError, ValueError) as error:
        print(f"psd2ui parse: {error}", file=sys.stderr)
        return 1
