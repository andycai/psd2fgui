"""Command-line framework for psd2ui.

This module is deliberately a *framework only*: it discovers the modules under
:mod:`psd2ui.commands` and lets each of them register its own subcommand, so
adding a subcommand never requires editing this file (design D-6).  A module
that cannot be imported or registered aborts the run with a message naming it,
instead of silently dropping the subcommand.
"""

from __future__ import annotations

import argparse
import importlib
import pkgutil
import sys
from types import ModuleType
from typing import Sequence

from psd2ui import __version__, commands

USAGE_ERROR = 2

_DESCRIPTION = "Parse a PSD document into a mode-agnostic intermediate representation."


class CommandLoadError(Exception):
    """A command module could not be imported or could not register itself."""

    def __init__(self, module_name: str, cause: BaseException) -> None:
        super().__init__(f"{module_name}: {cause}")
        self.module_name = module_name
        self.cause = cause


def discover_command_modules(package: ModuleType = commands) -> list[str]:
    """Return the dotted names of the command modules inside *package*."""
    return sorted(
        f"{package.__name__}.{info.name}"
        for info in pkgutil.iter_modules(package.__path__)
        if info.name != "__init__"
    )


def load_commands(subparsers: argparse._SubParsersAction, package: ModuleType = commands) -> None:
    """Import every command module and let it register its subparsers."""
    for module_name in discover_command_modules(package):
        try:
            module = importlib.import_module(module_name)
            register = module.register
        except Exception as exc:  # noqa: BLE001 - reported verbatim, then aborts
            raise CommandLoadError(module_name, exc) from exc
        try:
            register(subparsers)
        except Exception as exc:  # noqa: BLE001 - reported verbatim, then aborts
            raise CommandLoadError(module_name, exc) from exc


def build_parser(package: ModuleType = commands) -> argparse.ArgumentParser:
    """Build the top-level parser from the command modules found in *package*."""
    parser = argparse.ArgumentParser(prog="psd2ui", description=_DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"psd2ui {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    load_commands(subparsers, package)
    return parser


def main(argv: Sequence[str] | None = None, package: ModuleType = commands) -> int:
    """Entry point for the `psd2ui` console script."""
    try:
        parser = build_parser(package)
    except CommandLoadError as exc:
        print(
            f"psd2ui: cannot load command module {exc.module_name}: {exc.cause}",
            file=sys.stderr,
        )
        return USAGE_ERROR
    args = parser.parse_args(argv)
    return args.handler(args)
