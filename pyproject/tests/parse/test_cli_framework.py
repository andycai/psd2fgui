"""Contract tests for the pluggable command framework (design D-6, plan T-01/T-12).

The framework must discover command modules, let each one register itself, and
fail loudly -- naming the module -- when a module cannot be loaded.
"""

from __future__ import annotations

import importlib
import json
import sys
import textwrap
from pathlib import Path
from types import ModuleType

import pytest

from psd2ui import cli, manifest
from psd2ui.ir import serialize


@pytest.fixture
def command_package(tmp_path: Path):
    """Create throwaway command packages and import them under unique names."""
    created: list[str] = []

    def _make(name: str, modules: dict[str, str]) -> ModuleType:
        package_dir = tmp_path / name
        package_dir.mkdir()
        (package_dir / "__init__.py").write_text("", encoding="utf-8")
        for module_name, source in modules.items():
            (package_dir / f"{module_name}.py").write_text(
                textwrap.dedent(source), encoding="utf-8"
            )
        sys.path.insert(0, str(tmp_path))
        try:
            importlib.invalidate_caches()
            module = importlib.import_module(name)
        finally:
            sys.path.remove(str(tmp_path))
        created.append(name)
        return module

    yield _make

    for name in created:
        for module_name in [
            key for key in list(sys.modules) if key == name or key.startswith(name + ".")
        ]:
            del sys.modules[module_name]


REGISTER_ALPHA = """
    def register(subparsers):
        parser = subparsers.add_parser("alpha", help="alpha command")
        parser.set_defaults(handler=lambda args: 0)
"""

REGISTER_BETA = """
    def register(subparsers):
        parser = subparsers.add_parser("beta", help="beta command")
        parser.set_defaults(handler=lambda args: 0)
"""


def test_framework_registers_every_discovered_module(command_package):
    package = command_package("cmdpkg_multi", {"alpha": REGISTER_ALPHA, "beta": REGISTER_BETA})

    parser = cli.build_parser(package)

    assert parser.parse_args(["alpha"]).command == "alpha"
    assert parser.parse_args(["beta"]).command == "beta"


def test_framework_reports_module_that_fails_to_import(command_package):
    package = command_package(
        "cmdpkg_broken_import",
        {"alpha": REGISTER_ALPHA, "kaboom": "raise RuntimeError('boom')\n"},
    )

    with pytest.raises(cli.CommandLoadError) as excinfo:
        cli.build_parser(package)

    assert excinfo.value.module_name == "cmdpkg_broken_import.kaboom"
    assert isinstance(excinfo.value.cause, RuntimeError)


def test_framework_reports_module_that_fails_to_register(command_package):
    package = command_package(
        "cmdpkg_broken_register",
        {
            "alpha": REGISTER_ALPHA,
            "bad": "def register(subparsers):\n    raise ValueError('nope')\n",
        },
    )

    with pytest.raises(cli.CommandLoadError) as excinfo:
        cli.build_parser(package)

    assert excinfo.value.module_name == "cmdpkg_broken_register.bad"


def test_main_exits_non_zero_and_names_module_on_load_failure(command_package, capsys):
    package = command_package(
        "cmdpkg_main_failure",
        {"kaboom": "raise RuntimeError('boom')\n"},
    )

    exit_code = cli.main(["--help"], package=package)

    captured = capsys.readouterr()
    assert exit_code != 0
    assert "cmdpkg_main_failure.kaboom" in captured.err


def test_default_package_contains_the_semantic_command():
    parser = cli.build_parser()

    args = parser.parse_args(["uiir", "art/screens/ugui-demo.psd", "--out", "out"])

    assert args.command == "uiir"


def test_every_discovered_module_exposes_register():
    from psd2ui import commands

    modules = cli.discover_command_modules(commands)

    # Containment, not equality: design D-6 gives every downstream slice its own
    # command module under this package, so the set of modules found here grows
    # as the project is built out.  What must hold is that the framework finds
    # the modules that exist and that each one can register itself.
    assert "psd2ui.commands.uiir" in modules
    assert modules == sorted(modules)
    for module_name in modules:
        register = getattr(importlib.import_module(module_name), "register", None)
        assert callable(register), f"{module_name} does not expose a callable register"


def test_aggregate_accepts_a_partial_set_of_stages(tmp_path):
    serialize.dump_json({"schema": "psd2ui.layers/1"}, tmp_path / "01-parse" / "layers.json")
    manifest.write_stage(
        tmp_path,
        "01-parse",
        {"status": "ok", "artifacts": ["01-parse/layers.json"]},
    )

    payload = json.loads(manifest.aggregate(tmp_path).read_text(encoding="utf-8"))

    assert payload["stages"] == {"01-parse": "ok"}
    assert payload["input"] is None
    assert payload["missing_fonts"] == []
    assert payload["degraded_nodes"] == []
    assert payload["skipped_hidden"] == []
    assert [artifact["path"] for artifact in payload["artifacts"]] == ["01-parse/layers.json"]


def test_aggregate_without_any_stage_report_is_still_valid(tmp_path):
    payload = json.loads(manifest.aggregate(tmp_path).read_text(encoding="utf-8"))

    assert payload["stages"] == {}
    assert payload["artifacts"] == []
