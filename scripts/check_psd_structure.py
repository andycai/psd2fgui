#!/usr/bin/env python3
"""Command line for the PSD layout rules of docs/psd-spec.md §2.7.

The rules themselves live in :mod:`psd2ui.structure`, because the semantic layer
applies the same ones and two copies would let one document pass here and fail
there.  This module owns only what belongs to a command line: expanding
directories into a deterministic file list, rendering the result, and the exit
code.

Usage (from the repository root)::

    uv run --project pyproject python scripts/check_psd_structure.py art/screens/ugui-demo.psd
    uv run --project pyproject python scripts/check_psd_structure.py art/screens/ --json
    uv run --project pyproject python scripts/check_psd_structure.py art/screens/ --strict

Exit codes: 0 when every checked file passes, 1 on any hierarchy error (or a
warning under --strict), 2 on a usage problem.
"""

# pyright: reportMissingImports=false
# The LSP workspace does not load pyproject/.venv for root-level scripts;
# run this file through `uv run --project pyproject` (see the usage section).
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from psd2ui.structure import (
    ERROR_CODES,
    PSD_SUFFIXES,
    SCHEMA,
    SKIPPED_DIRECTORIES,
    WARNING_CODES,
    AddIssue,
    FileResult,
    Issue,
    Node,
    Severity,
    check_file,
    check_library_file,
    check_tree,
    node_from_layer,
    package_name,
    report_ids_across_files,
)

#: Re-exported on purpose.  The rules moved into the package so that ``uiir`` and
#: this command line cannot disagree, but everything that imported them from here
#: keeps working: the rule vocabulary is part of this module's published surface,
#: and moving a definition is not a reason to break its callers.
__all__ = [
    "ERROR_CODES",
    "PSD_SUFFIXES",
    "SCHEMA",
    "SKIPPED_DIRECTORIES",
    "WARNING_CODES",
    "AddIssue",
    "FileResult",
    "Issue",
    "Node",
    "Severity",
    "UsageError",
    "check_file",
    "check_library_file",
    "check_tree",
    "discover",
    "main",
    "node_from_layer",
    "package_name",
    "report_ids_across_files",
]


def discover(paths: Sequence[str], *, recursive: bool) -> list[Path]:
    """Expand files and directories into a deterministic list of PSD paths."""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.exists():
            raise UsageError(f"路径不存在：{raw}")
        if path.is_file():
            if path.suffix.lower() not in PSD_SUFFIXES:
                raise UsageError(f"不是 PSD/PSB 文件：{raw}")
            found.append(path)
            continue
        if not path.is_dir():
            raise UsageError(f"既不是文件也不是目录：{raw}")
        if recursive:
            for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
                dirnames[:] = sorted(
                    name for name in dirnames if name not in SKIPPED_DIRECTORIES
                )
                for name in filenames:
                    candidate = Path(dirpath) / name
                    if candidate.suffix.lower() in PSD_SUFFIXES:
                        found.append(candidate)
        else:
            for candidate in path.iterdir():
                if candidate.is_file() and candidate.suffix.lower() in PSD_SUFFIXES:
                    found.append(candidate)

    unique: dict[Path, Path] = {}
    for path in found:
        unique.setdefault(path.resolve(), path)
    return [unique[key] for key in sorted(unique)]


class UsageError(Exception):
    """A bad invocation, reported with exit code 2."""


def _render_text(results: Sequence[FileResult], *, strict: bool) -> str:
    lines: list[str] = []
    for result in results:
        lines.append(f"{result.status.upper():4s}  {result.path}")
        for issue in result.issues:
            location = f"  @ {issue.where}" if issue.where else ""
            lines.append(
                f"       {issue.severity.upper():7s} {issue.code}: "
                f"{issue.message}{location}"
            )

    failed = sum(1 for result in results if result.failed(strict=strict))
    errors = sum(len(result.errors) for result in results)
    warnings = sum(len(result.warnings) for result in results)
    lines.append("")
    lines.append(
        f"检查 {len(results)} 个文件：{len(results) - failed} 通过，{failed} 失败；"
        f"错误 {errors}，警告 {warnings}"
        + ("（--strict：警告视为失败）" if strict else "")
    )
    return "\n".join(lines)


def _render_json(results: Sequence[FileResult], *, strict: bool) -> str:
    failed = sum(1 for result in results if result.failed(strict=strict))
    payload = {
        "schema": SCHEMA,
        "strict": strict,
        "files": [
            {
                "path": str(result.path),
                "status": result.status,
                "ok": not result.failed(strict=strict),
                "issues": [issue.payload() for issue in result.issues],
            }
            for result in results
        ],
        "summary": {
            "files": len(results),
            "passed": len(results) - failed,
            "failed": failed,
            "errors": sum(len(result.errors) for result in results),
            "warnings": sum(len(result.warnings) for result in results),
        },
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "检查 PSD/PSB 的图层层级是否符合 docs/psd-spec.md §2.7。"
        )
    )
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PSD_OR_DIR",
        help="单个 .psd/.psb 文件，或包含 PSD 的目录",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出机器可读的 JSON",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="警告也视为失败（退出码 1）",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="目录扫描只检查第一层，不递归",
    )
    parser.add_argument(
        "--library",
        action="store_true",
        help=(
            "按库（一个组一个组件 id）校验，而不是按界面的模块层级；"
            "组件 id 会变成 <id>.psd 供界面链接"
        ),
    )
    parser.add_argument(
        "--list-codes",
        action="store_true",
        help="打印错误/警告码表后退出，供规范 §9 对拍",
    )
    args = parser.parse_args(argv)

    if args.list_codes:
        print("errors:", " ".join(sorted(ERROR_CODES)))
        print("warnings:", " ".join(sorted(WARNING_CODES)))
        return 0

    if not args.paths:
        parser.error("至少给出一个 PSD/PSB 文件或目录")

    try:
        files = discover(args.paths, recursive=not args.no_recursive)
    except UsageError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    if not files:
        print("错误：没有找到 .psd/.psb 文件", file=sys.stderr)
        return 2

    if args.library:
        pairs = [check_library_file(path) for path in files]
        results = report_ids_across_files(pairs)
    else:
        results = [check_file(path) for path in files]
    if args.json:
        print(_render_json(results, strict=args.strict))
    else:
        print(_render_text(results, strict=args.strict))
    return 0 if all(not result.failed(strict=args.strict) for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
