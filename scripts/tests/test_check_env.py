"""Tests for scripts/check_env.py.

Run from the repository root:

    uv run --project pyproject pytest scripts/tests -q
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_env.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_env", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load_script()


def _env(repo: Path, **overrides):
    """An Environment that finds nothing and runs nothing unless told otherwise."""
    fields = {
        "repo": repo,
        "env": {"PATH": ""},
        "platform": "win32",
        "which": lambda name, path=None: None,
        "run": lambda argv: "",
    }
    fields.update(overrides)
    return check.Environment(**fields)


# --- version parsing ------------------------------------------------------


def test_parse_version_reads_the_first_version():
    assert check.parse_version("v24.15.0") == (24, 15, 0)
    assert check.parse_version("uv 0.12.5 (210d1f6 2026-08-14)") == (0, 12, 5)
    assert check.parse_version("photocraft-cli 0.16.0 (dev build)") == (0, 16, 0)
    assert check.parse_version("6.1.4") == (6, 1, 4)


def test_parse_version_reports_nothing_when_there_is_no_number():
    assert check.parse_version("") == ()
    assert check.parse_version("not found") == ()


def test_at_least_compares_only_the_leading_components():
    assert check.at_least((24, 15, 0), (20,))
    assert not check.at_least((18, 19, 0), (20,))
    assert not check.at_least((), (20,))


# --- paths and manifests --------------------------------------------------


def test_venv_python_follows_the_platform_layout(tmp_path):
    assert check.venv_python(tmp_path, "win32") == (
        tmp_path / "pyproject" / ".venv" / "Scripts" / "python.exe"
    )
    assert check.venv_python(tmp_path, "darwin") == (
        tmp_path / "pyproject" / ".venv" / "bin" / "python"
    )


def test_unity_version_from_a_hub_path():
    path = Path("/Program Files/Unity/Hub/Editor/2022.3.60f1/Editor/Unity.exe")
    assert check.unity_version_from_path(path) == (2022, 3, 60)


def test_unity_version_of_an_arbitrary_path_is_unknown(tmp_path):
    assert check.unity_version_from_path(tmp_path / "Unity.exe") == ()


def test_ofgui_expected_version_comes_from_the_manifest(tmp_path):
    (tmp_path / "ofgui").mkdir()
    (tmp_path / "ofgui" / "package.json").write_text(
        json.dumps({"dependencies": {"@openfairygui/cli": "0.7.0"}})
    )
    assert check.ofgui_expected_version(tmp_path) == "0.7.0"


# --- individual checks ----------------------------------------------------


def test_uv_missing_is_a_core_failure(tmp_path):
    result = check.uv_check(_env(tmp_path))
    assert result.status == "fail"
    assert "astral.sh/uv" in result.fix


def test_sync_check_reports_a_missing_environment(tmp_path):
    result = check.sync_check(_env(tmp_path))
    assert result.status == "fail"
    assert "uv sync" in result.fix


def test_sync_check_reads_the_venv_interpreter(tmp_path):
    interpreter = check.venv_python(tmp_path, "win32")
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("")
    result = check.sync_check(_env(tmp_path, run=lambda argv: "3.13.2"))
    assert result.status == "ok"
    assert "3.13.2" in result.detail


def test_ofgui_missing_is_a_warning_with_the_pinned_fix(tmp_path):
    (tmp_path / "ofgui").mkdir()
    (tmp_path / "ofgui" / "package.json").write_text(
        json.dumps({"dependencies": {"@openfairygui/cli": "0.7.0"}})
    )
    result = check.ofgui_check(_env(tmp_path))
    assert result.status == "warn"
    assert "npm" in result.fix


def test_ofgui_version_mismatch_warns_and_names_the_pin(tmp_path):
    (tmp_path / "ofgui").mkdir()
    (tmp_path / "ofgui" / "package.json").write_text(
        json.dumps({"dependencies": {"@openfairygui/cli": "0.7.0"}})
    )
    env = _env(
        tmp_path,
        which=lambda name, path=None: "ofgui.cmd" if name == "ofgui" else None,
        run=lambda argv: "0.6.0",
    )
    result = check.ofgui_check(env)
    assert result.status == "warn"
    assert "0.6.0" in result.detail
    assert "0.7.0" in result.fix


def test_ofgui_that_exists_but_does_not_run_is_a_warning(tmp_path):
    env = _env(
        tmp_path,
        which=lambda name, path=None: "ofgui.cmd" if name == "ofgui" else None,
        run=lambda argv: "env: node: No such file or directory",
    )
    result = check.ofgui_check(env)
    assert result.status == "warn"
    assert "Node.js" in result.fix


def test_ofgui_is_found_through_the_repo_local_bin(tmp_path):
    env = _env(tmp_path)
    seen: list[str] = []

    def which(name: str, path: str | None = None) -> str | None:
        seen.append(path or "")
        return "ofgui" if name == "ofgui" else None

    env._which = which
    env._run = lambda argv: "0.7.0"
    result = check.ofgui_check(env)
    assert result.status == "ok"
    assert str(tmp_path / "ofgui" / "node_modules" / ".bin") in seen[0]


def test_chrome_is_found_in_the_windows_install_location(tmp_path):
    exe = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    env = _env(
        tmp_path,
        env={"PATH": "", "ProgramFiles": str(tmp_path)},
        run=lambda argv: "Google Chrome 120.0.6099.110",
    )
    result = check.chrome_check(env)
    assert result.status == "ok"
    assert "120.0" in result.detail


def test_unity_prefers_the_version_the_project_pins(tmp_path):
    settings = tmp_path / "unityproject" / "ProjectSettings"
    settings.mkdir(parents=True)
    (settings / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.60f1\n")
    for version in ("6000.0.1f1", "2022.3.60f1"):
        exe = tmp_path / "Unity" / "Hub" / "Editor" / version / "Editor" / "Unity.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
    env = _env(tmp_path, env={"PATH": "", "ProgramFiles": str(tmp_path)})
    result = check.unity_check(env)
    assert result.status == "ok"
    assert "2022.3.60f1" in result.detail


# --- exit status ----------------------------------------------------------


def test_exit_status_only_fails_for_errors_unless_strict():
    ok = check.Check("a", "core", "ok")
    warn = check.Check("b", "stage", "warn")
    fail = check.Check("c", "core", "fail")
    manual = check.Check("d", "stage", "manual")
    assert check.exit_status([ok, warn, manual]) == 0
    assert check.exit_status([ok, warn, manual], strict=True) == 1
    assert check.exit_status([fail, warn]) == 1
    assert check.exit_status([manual], strict=True) == 0


# --- report and entry point ------------------------------------------------


def test_every_check_is_listed_once(tmp_path):
    names = [result.name for result in check.run_checks(_env(tmp_path))]
    assert len(names) == 12
    assert len(set(names)) == 12


def test_report_puts_a_fix_below_each_warning_and_failure(capsys):
    checks = [
        check.Check("good", "core", "ok", "1.2.3"),
        check.Check("broken", "core", "fail", "missing", "install it"),
        check.Check("old", "stage", "warn", "1.0", "upgrade it"),
        check.Check("unverifiable", "stage", "manual", "check by hand"),
    ]
    check.print_report(checks, _env(Path("/repo")))
    lines = capsys.readouterr().out.splitlines()
    assert any(line.endswith("-> install it") for line in lines)
    assert any(line.endswith("-> upgrade it") for line in lines)
    assert sum(line.lstrip().startswith("->") for line in lines) == 2
    assert lines[-1].startswith("4 checks: 1 ok, 1 warning(s), 1 manual, 1 failed")


def test_unknown_option_is_a_usage_error():
    with pytest.raises(SystemExit) as exit_info:
        check.main(["--bogus"])
    assert exit_info.value.code == 2


def test_help_is_not_an_error(capsys):
    with pytest.raises(SystemExit) as exit_info:
        check.main(["--help"])
    assert exit_info.value.code == 0
    assert "--strict" in capsys.readouterr().out
