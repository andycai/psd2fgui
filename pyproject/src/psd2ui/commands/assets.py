"""Registration of the `assets` subcommand (design contract 1, plan T-08).

The CLI framework discovers this module, so `cli.py` stays untouched (core D-6).
The stage consumes the 01-parse artifacts and writes only its own stage directory.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from psd2ui import manifest
from psd2ui.assets import dedup, export, phash, record

STAGE = "03-assets"

PARSE_STAGE_DOC = export.PARSE_STAGE


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "assets",
        help="export, deduplicate and slice the image assets into the 03-assets stage",
        description=(
            "Read the 01-parse artifacts and write one PNG per distinct image "
            "resource, with the dedup and nine-slice records beside it."
        ),
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help="output directory, overwritten in place",
    )
    parser.add_argument(
        "--enable-phash",
        action="store_true",
        help="also merge images that are perceptually similar rather than equal",
    )
    parser.add_argument(
        "--phash-threshold",
        type=float,
        default=phash.PHASH_DEFAULT_THRESHOLD,
        metavar="ratio",
        help=(
            "similarity needed to merge under --enable-phash "
            f"(default {phash.PHASH_DEFAULT_THRESHOLD})"
        ),
    )
    parser.add_argument(
        "--nineslice-single-axis",
        action="store_true",
        help=(
            "also publish a border that is safe for one stretch direction only, "
            "with a zero inset on the other; the asset then must not be resized "
            "along that axis"
        ),
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    try:
        return run_assets(
            out_dir=args.out,
            enable_phash=args.enable_phash,
            phash_threshold=args.phash_threshold,
            nineslice_single_axis=args.nineslice_single_axis,
        )
    except (OSError, ValueError) as error:
        print(f"psd2ui assets: {error}", file=sys.stderr)
        return 1


def _stage_input(out_dir: Path) -> dict[str, Any] | None:
    """Carry the source document forward so the manifest stays consistent."""
    report = out_dir / PARSE_STAGE_DOC / "stage.json"
    if not report.is_file():
        return None
    return json.loads(report.read_text(encoding="utf-8")).get("input")


def run_assets(
    out_dir: str | Path,
    *,
    enable_phash: bool = False,
    phash_threshold: float = phash.PHASH_DEFAULT_THRESHOLD,
    nineslice_single_axis: bool = False,
) -> int:
    """Export the assets stage into *out_dir* and return a process exit code."""
    started = time.perf_counter()
    out = Path(out_dir)
    sources = export.load_stage(out, allow_single_axis=nineslice_single_axis)
    decision = dedup.plan(
        sources, enable_phash=enable_phash, phash_threshold=phash_threshold
    )

    stage_dir = out / STAGE
    if stage_dir.exists():
        # The stage is written in place, so anything left over from an earlier
        # run would otherwise survive as an artifact nobody claims (contract 4).
        shutil.rmtree(stage_dir)
    images = export.write_resource_images(stage_dir, decision.images)
    records = record.write_records(stage_dir, decision)

    pictures = [f"{export.IMAGE_DIRNAME}/{name}" for name in images]
    artifacts = sorted([*records, *pictures])
    manifest.write_stage(
        out,
        STAGE,
        {
            "status": "ok",
            "artifacts": [f"{STAGE}/{path}" for path in artifacts],
            "input": _stage_input(out),
        },
    )
    manifest.aggregate(out)
    manifest.write_run(out, {STAGE: time.perf_counter() - started})
    return 0