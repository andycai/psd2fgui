#!/usr/bin/env python3
"""Report whether this machine has what psd2ui needs, and how to fill the gaps.

The repository is used by people who mostly work on Windows and who did not
write the pipeline, so "it does not run here" has to become one command with a
remedy per line instead of a list of scattered 4-minute failures.  Each check
prints what was found and, when something is missing, the exact command or
setting that supplies it.

Checks are grouped so the exit code stays meaningful:

* **core** -- without these nothing runs: Python 3.12 in `pyproject/.venv`
  (with psd-tools and its compositing extra) and `uv`.
* **stage** -- needed only by specific stages: Node.js/npm and Playwright for
  browser acceptance, Google Chrome for that same acceptance, Unity for the
  `ugui` stage, photocraft-cli for `reverse --text-layers` and library export,
  ofgui for FairyGUI project validation, and FairyGUI Editor for the manual
  `fgui-open` confirmation.
* **optional** -- the PhotoCraft desktop GUI; the pipeline only calls its CLI.

A missing core dependency fails by default.  A missing stage dependency is a
warning because a PSD-to-HTML build is one command that needs none of them;
`--strict` also fails on warnings, which is what an onboarding check wants.
Anything that cannot be verified unattended (FairyGUI Editor's version, a
custom Chrome install) is reported as `manual` and never changes the exit code.

Usage (from the repository root)::

    uv run --project pyproject python scripts/check_env.py
    uv run --project pyproject python scripts/check_env.py --strict

Exit codes: 0 the machine is usable, 1 a core check failed (or, under
`--strict`, a stage check warned), 2 a usage problem.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON_MIN = (3, 12)
NODE_MIN = (20,)
UNITY_FAMILY = (2022, 3)
FAIRYGUI_VERSION = "6.1.4"
PHOTOCRAFT = "photocraft-cli"
OFGUI_PACKAGE = "@openfairygui/cli"

_VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_UNITY_BUILD = re.compile(r"(\d{4}\.\d+\.\d+[abfpx]\d+)")

OK, WARN, FAIL, MANUAL = "ok", "warn", "fail", "manual"
CORE, STAGE, OPTIONAL = "core", "stage", "optional"


@dataclass
class Check:
    """One line of the report: what was expected, what was found, what to do."""

    name: str
    tier: str
    status: str
    detail: str = ""
    fix: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """The first version number in *text*, or () when there is none."""
    match = _VERSION.search(text or "")
    if match is None:
        return ()
    return tuple(int(part) for part in match.groups() if part is not None)


def format_version(version: Sequence[int]) -> str:
    return ".".join(str(part) for part in version)


def at_least(found: Sequence[int], minimum: Sequence[int]) -> bool:
    """True when *found* starts with at least *minimum*."""
    return len(found) >= len(minimum) and tuple(found[: len(minimum)]) >= tuple(minimum)


def same_family(found: Sequence[int], family: Sequence[int]) -> bool:
    """True when *found* starts with exactly *family* (2.3.60 is not 2022.3)."""
    return len(found) >= len(family) and tuple(found[: len(family)]) == tuple(family)


def first_existing(paths: Iterable[Path]) -> Path | None:
    for path in paths:
        if path.is_file():
            return path
    return None


def platform_fix(env: Environment, windows: str, macos: str, other: str = "") -> str:
    """Pick the remedy that works here instead of printing every platform's command."""
    if env.platform == "win32":
        return windows
    if env.platform == "darwin":
        return macos
    return other or macos


def windows_bases(env: Environment) -> list[Path]:
    bases: list[Path] = []
    for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LocalAppData"):
        value = env.env.get(name)
        if value and Path(value) not in bases:
            bases.append(Path(value))
    return bases


def venv_python(repo: Path, platform: str) -> Path:
    """Where `uv sync` puts the interpreter, without checking that it exists."""
    if platform == "win32":
        return Path(repo) / "pyproject" / ".venv" / "Scripts" / "python.exe"
    return Path(repo) / "pyproject" / ".venv" / "bin" / "python"


def mac_bundle_version(executable: Path) -> tuple[int, ...]:
    """The version an .app bundle declares, for GUI tools that have no --version."""
    for parent in Path(executable).parents:
        if parent.suffix.lower() != ".app":
            continue
        plist = parent / "Contents" / "Info.plist"
        if not plist.is_file():
            return ()
        try:
            data = plistlib.loads(plist.read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException):
            return ()
        for key in ("CFBundleShortVersionString", "CFBundleGetInfoString", "CFBundleVersion"):
            value = data.get(key)
            if value:
                return parse_version(str(value))
        return ()
    return ()


def unity_version_from_path(path: Path) -> tuple[int, ...]:
    """Read the editor version from the bundle (macOS) or the Hub directory name."""
    version = mac_bundle_version(path)
    if version:
        return version
    match = _UNITY_BUILD.search(str(path))
    return parse_version(match.group(1)) if match else ()


def unity_expected_family(repo: Path) -> tuple[int, ...]:
    """The editor family the committed project was written with."""
    version_file = Path(repo) / "unityproject" / "ProjectSettings" / "ProjectVersion.txt"
    try:
        text = version_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    match = re.search(r"m_EditorVersion:\s*(\d+\.\d+)", text)
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def ofgui_expected_version(repo: Path) -> str:
    """The OpenFairyGUI version pinned by ofgui/package.json, or ''."""
    manifest = Path(repo) / "ofgui" / "package.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("dependencies", {}).get(OFGUI_PACKAGE, ""))


def run_command(argv: Sequence[str]) -> str:
    """Run a tool and return its version line; '' when it cannot be run.

    Windows batch shims (`npm.cmd`, `ofgui.cmd`) cannot be started directly by
    CreateProcess, so they go through the command processor.
    """
    command = [str(part) for part in argv]
    if os.name == "nt" and command[0].lower().endswith((".cmd", ".bat")):
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/c"] + command
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=20, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    output = (completed.stdout or "").strip() or (completed.stderr or "").strip()
    return output


class Environment:
    """The machine under inspection, with its lookups injectable for tests."""

    def __init__(
        self,
        repo: Path = REPO_ROOT,
        env: dict[str, str] | None = None,
        platform: str | None = None,
        which: Callable[..., str | None] | None = None,
        run: Callable[[Sequence[str]], str] | None = None,
    ) -> None:
        self.repo = Path(repo)
        self.env = dict(os.environ if env is None else env)
        self.platform = sys.platform if platform is None else platform
        self._which = which or shutil.which
        self._run = run or run_command

    def find(
        self, names: Iterable[str], extra_path: Path | None = None
    ) -> str | None:
        path = self.env.get("PATH", "")
        if extra_path is not None:
            path = str(extra_path) + os.pathsep + path
        for name in names:
            found = self._which(name, path=path)
            if found:
                return found
        return None

    def output(self, *argv: object) -> str:
        return self._run([str(part) for part in argv]).strip()


# --- checks ---------------------------------------------------------------


def python_check() -> Check:
    major, minor, patch = sys.version_info[:3]
    running = f"{major}.{minor}.{patch}"
    name = "Python (running interpreter)"
    if sys.version_info[:2] >= PYTHON_MIN:
        return Check(name, OPTIONAL, OK, running)
    return Check(
        name,
        OPTIONAL,
        WARN,
        running + " < " + format_version(PYTHON_MIN),
        "uv can manage its own interpreter: uv python install "
        + format_version(PYTHON_MIN)
        + " (the pipeline runs in pyproject/.venv, not this interpreter)",
    )


def uv_check(env: Environment) -> Check:
    exe = env.find(("uv",))
    if exe is None:
        return Check(
            "uv",
            CORE,
            FAIL,
            "uv is not on PATH",
            platform_fix(
                env,
                windows='Install uv (https://astral.sh/uv): powershell -ExecutionPolicy '
                'ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"',
                macos="Install uv (https://astral.sh/uv): curl -LsSf "
                "https://astral.sh/uv/install.sh | sh",
            ),
        )
    version = env.output(exe, "--version")
    return Check("uv", CORE, OK, version or ("found at " + exe))


def sync_check(env: Environment) -> Check:
    name = "uv sync (" + format_version(PYTHON_MIN) + "+ venv)"
    interpreter = venv_python(env.repo, env.platform)
    if not interpreter.is_file():
        return Check(
            name,
            CORE,
            FAIL,
            "no interpreter at " + str(interpreter),
            "Run from the repository root: uv sync --project pyproject",
        )
    report = env.output(
        interpreter,
        "-c",
        "import sys, psd_tools, aggdraw; print('%d.%d.%d' % sys.version_info[:3])",
    )
    if not report:
        return Check(
            name,
            CORE,
            FAIL,
            "the venv cannot import psd_tools/aggdraw",
            "Run from the repository root: uv sync --project pyproject",
        )
    version = parse_version(report)
    if version and not at_least(version, PYTHON_MIN):
        return Check(
            name,
            CORE,
            FAIL,
            "the venv runs Python " + report + " < " + format_version(PYTHON_MIN),
            "Delete pyproject/.venv and run: uv sync --project pyproject",
        )
    return Check(name, CORE, OK, report + ", psd-tools and compositing importable")


def node_check(env: Environment) -> Check:
    name = "Node.js " + str(NODE_MIN[0]) + "+"
    exe = env.find(("node",))
    if exe is None:
        return Check(
            name,
            STAGE,
            WARN,
            "node is not on PATH",
            platform_fix(
                env,
                windows="Install Node.js 20 LTS: winget install OpenJS.NodeJS.LTS",
                macos="Install Node.js 20 LTS: brew install node@20",
            )
            + ". Only browser acceptance needs it.",
        )
    version = parse_version(env.output(exe, "--version"))
    if version and not at_least(version, NODE_MIN):
        return Check(
            name,
            STAGE,
            WARN,
            "found " + format_version(version) + " at " + exe,
            "Upgrade to Node.js 20+; only browser acceptance needs it.",
        )
    detail = format_version(version) if version else "found at " + exe
    return Check(name, STAGE, OK, detail)


def npm_check(env: Environment) -> Check:
    exe = env.find(("npm",))
    if exe is None:
        return Check(
            "npm",
            STAGE,
            WARN,
            "npm is not on PATH",
            "npm ships with Node.js; reinstall Node.js 20 LTS and reopen the shell.",
        )
    version = env.output(exe, "--version")
    return Check("npm", STAGE, OK, version or ("found at " + exe))


def playwright_check(env: Environment) -> Check:
    name = "Playwright (pyproject/tests/html)"
    modules = env.repo / "pyproject" / "tests" / "html" / "node_modules"
    if (modules / "playwright").is_dir():
        return Check(name, STAGE, OK, "installed")
    return Check(
        name,
        STAGE,
        WARN,
        "node_modules/playwright is missing",
        "npm --prefix pyproject/tests/html ci  (Playwright drives the system Chrome; "
        "it downloads no browser)",
    )


def chrome_candidates(env: Environment) -> list[Path]:
    if env.platform == "win32":
        return [
            base / "Google" / "Chrome" / "Application" / "chrome.exe"
            for base in windows_bases(env)
        ]
    if env.platform == "darwin":
        return [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
    return [
        Path("/usr/bin/google-chrome"),
        Path("/usr/bin/google-chrome-stable"),
        Path("/opt/google/chrome/chrome"),
    ]


def chrome_check(env: Environment) -> Check:
    exe = first_existing(chrome_candidates(env))
    if exe is None:
        found = env.find(("google-chrome", "google-chrome-stable", "chrome", "chromium"))
        exe = Path(found) if found else None
    if exe is None:
        return Check(
            "Google Chrome",
            STAGE,
            WARN,
            "not found in the default install locations or on PATH",
            "Install Google Chrome (https://www.google.com/chrome/). Only the browser "
            "acceptance scripts need it.",
        )
    version = env.output(exe, "--version")
    return Check("Google Chrome", STAGE, OK, version or ("found at " + str(exe)))


def unity_candidates(env: Environment) -> list[Path]:
    if env.platform == "win32":
        candidates: list[Path] = []
        for base in windows_bases(env):
            root = base / "Unity"
            candidates.extend(sorted(root.glob("Hub/Editor/*/Editor/Unity.exe"), reverse=True))
            candidates.append(root / "Editor" / "Unity.exe")
        return candidates
    if env.platform == "darwin":
        candidates = [Path("/Applications/Unity/Unity.app/Contents/MacOS/Unity")]
        candidates.extend(
            sorted(
                Path("/Applications/Unity/Hub/Editor").glob(
                    "*/Unity.app/Contents/MacOS/Unity"
                ),
                reverse=True,
            )
        )
        return candidates
    return []


def unity_check(env: Environment) -> Check:
    expected = unity_expected_family(env.repo) or UNITY_FAMILY
    expected_text = format_version(expected)
    name = "Unity " + expected_text
    if env.platform == "win32":
        fix = (
            "Install Unity " + expected_text + " through Unity Hub, then (new shell) set "
            'PSD2UI_UNITY="C:\\Program Files\\Unity\\Hub\\Editor\\'
            + expected_text
            + '\\Editor\\Unity.exe"'
        )
    else:
        fix = platform_fix(
            env,
            windows="",
            macos="Install Unity "
            + expected_text
            + " through Unity Hub, then export PSD2UI_UNITY=\"/Applications/Unity/"
            "Hub/Editor/"
            + expected_text
            + '/Unity.app/Contents/MacOS/Unity"',
            other="Install Unity " + expected_text + " through Unity Hub, then export "
            "PSD2UI_UNITY to the editor executable",
        )
    override = env.env.get("PSD2UI_UNITY")
    if override:
        exe: Path | None = Path(override)
        if not exe.is_file():
            return Check(
                name,
                STAGE,
                WARN,
                "PSD2UI_UNITY points at a missing file: " + override,
                fix,
            )
    else:
        candidates = unity_candidates(env)
        preferred = [path for path in candidates if expected_text in str(path)]
        exe = first_existing(preferred) or first_existing(candidates)
        if exe is None:
            return Check(
                name,
                STAGE,
                WARN,
                "no Unity editor found",
                fix + " Only the ugui stage and the Unity import check need it.",
            )
    version = unity_version_from_path(exe)
    if version and not same_family(version, expected):
        return Check(
            name,
            STAGE,
            WARN,
            "found Unity " + format_version(version) + " at " + str(exe),
            "unityproject/ProjectSettings/ProjectVersion.txt pins "
            + expected_text
            + "; install that editor or point PSD2UI_UNITY at it.",
        )
    detail = ("Unity " + format_version(version)) if version else "version unknown"
    return Check(name, STAGE, OK, detail + " at " + str(exe))


def fairygui_candidates(env: Environment) -> list[Path]:
    if env.platform == "win32":
        candidates: list[Path] = []
        for base in windows_bases(env):
            if not base.is_dir():
                continue
            for folder in sorted(base.glob("FairyGUI*")):
                for exe in sorted(folder.glob("*.exe")):
                    if "fairy" in exe.name.lower():
                        candidates.append(exe)
                for exe in sorted(folder.glob("*/*.exe")):
                    if "fairy" in exe.name.lower():
                        candidates.append(exe)
        return candidates
    if env.platform == "darwin":
        return [
            Path("/Applications/FairyGUI-Editor.app/Contents/MacOS/FairyGUI-Editor"),
            Path.home()
            / "Applications/FairyGUI-Editor.app/Contents/MacOS/FairyGUI-Editor",
        ]
    return [Path("/usr/local/bin/FairyGUI-Editor")]


def fairygui_check(env: Environment) -> Check:
    name = "FairyGUI Editor " + FAIRYGUI_VERSION
    fix = (
        "Install FairyGUI Editor " + FAIRYGUI_VERSION + " (https://www.fairygui.com/). "
        "Only the manual fgui-open confirmation needs it; set PSD2UI_FAIRYGUI to the "
        "executable if it lives elsewhere."
    )
    override = env.env.get("PSD2UI_FAIRYGUI")
    if override:
        exe: Path | None = Path(override)
        if not exe.is_file():
            return Check(
                name,
                STAGE,
                WARN,
                "PSD2UI_FAIRYGUI points at a missing file: " + override,
                fix,
            )
    else:
        exe = first_existing(fairygui_candidates(env))
        if exe is None:
            found = env.find(("FairyGUI-Editor",))
            exe = Path(found) if found else None
    if exe is None:
        return Check(name, STAGE, WARN, "not found in the default install locations", fix)
    version = mac_bundle_version(exe)
    if version and not same_family(version, parse_version(FAIRYGUI_VERSION)):
        return Check(
            name,
            STAGE,
            WARN,
            "found " + format_version(version) + " at " + str(exe),
            "The generated project declares editor " + FAIRYGUI_VERSION
            + "; install that version.",
        )
    if version:
        return Check(name, STAGE, OK, format_version(version) + " at " + str(exe))
    return Check(
        name,
        STAGE,
        MANUAL,
        "found at " + str(exe) + "; confirm the version via Help > About",
    )


def photocraft_cli_check(env: Environment) -> Check:
    exe = env.find((PHOTOCRAFT,))
    if exe is None:
        return Check(
            PHOTOCRAFT,
            STAGE,
            WARN,
            "not on PATH",
            platform_fix(
                env,
                windows="Install PhotoCraft with the CLI option and add its folder to PATH",
                macos="Install PhotoCraft and link the photocraft-cli it ships into a PATH "
                "directory (e.g. /usr/local/bin)",
                other="Install PhotoCraft and put photocraft-cli on PATH",
            )
            + ". Only reverse --text-layers and scripts/export_components.py need it.",
        )
    version = env.output(exe, "--version")
    return Check(PHOTOCRAFT, STAGE, OK, version or ("found at " + exe))


def photocraft_app_check(env: Environment) -> Check:
    name = "PhotoCraft app (optional GUI)"
    candidates: list[Path] = []
    if env.platform == "win32":
        for base in windows_bases(env):
            candidates.extend(
                [
                    base / "PhotoCraft" / "PhotoCraft.exe",
                    base / "Programs" / "PhotoCraft" / "PhotoCraft.exe",
                ]
            )
    elif env.platform == "darwin":
        candidates.append(Path("/Applications/PhotoCraft.app"))
    exe = next((path for path in candidates if path.exists()), None)
    if exe is None:
        return Check(
            name,
            OPTIONAL,
            MANUAL,
            "not found in the default locations; the pipeline only calls photocraft-cli",
        )
    if exe.suffix.lower() == ".app":
        version = mac_bundle_version(exe / "Contents" / "MacOS" / "PhotoCraft")
        detail = ("PhotoCraft " + format_version(version)) if version else "found at " + str(exe)
    else:
        detail = "found at " + str(exe)
    return Check(name, OPTIONAL, OK, detail)


def ofgui_check(env: Environment) -> Check:
    expected = ofgui_expected_version(env.repo)
    name = "ofgui (" + OFGUI_PACKAGE + ((" " + expected) if expected else "") + ")"
    local_bin = env.repo / "ofgui" / "node_modules" / ".bin"
    exe = env.find(("ofgui", "openfairygui"), extra_path=local_bin)
    if exe is None:
        fix = "npm --prefix ofgui ci" + (
            "  (installs " + expected + ", pinned by ofgui/package.json)" if expected else ""
        )
        return Check(name, STAGE, WARN, "not installed and not on PATH", fix)
    version = env.output(exe, "--version")
    found = parse_version(version)
    if found == ():
        # Found on PATH but it would not run: on Windows a shim whose node is
        # missing still exists, so existence alone is not a usable tool.
        return Check(
            name,
            STAGE,
            WARN,
            f"found at {exe} but it does not run: {version or 'no output'}",
            "Check that Node.js is on PATH, then run: npm --prefix ofgui ci",
        )
    if expected and format_version(found) != expected:
        return Check(
            name,
            STAGE,
            WARN,
            "found " + format_version(found) + " at " + exe,
            "ofgui/package.json pins " + expected + "; run: npm --prefix ofgui ci",
        )
    return Check(name, STAGE, OK, version)


def run_checks(env: Environment) -> list[Check]:
    return [
        python_check(),
        uv_check(env),
        sync_check(env),
        node_check(env),
        npm_check(env),
        playwright_check(env),
        chrome_check(env),
        unity_check(env),
        fairygui_check(env),
        photocraft_cli_check(env),
        ofgui_check(env),
        photocraft_app_check(env),
    ]


def exit_status(checks: Sequence[Check], strict: bool = False) -> int:
    if any(check.status == FAIL for check in checks):
        return 1
    if strict and any(check.status == WARN for check in checks):
        return 1
    return 0


_LABELS = {OK: "[ok]  ", WARN: "[warn]", FAIL: "[fail]", MANUAL: "[?]   "}


def print_report(checks: Sequence[Check], env: Environment) -> None:
    width = max(len(check.name) for check in checks)
    print("psd2ui environment check")
    print(f"repo: {env.repo}")
    print(f"platform: {env.platform}, python {sys.version.split()[0]}")
    print()
    for check in checks:
        print(f"{_LABELS[check.status]} {check.name:{width}}  {check.detail}")
        if check.fix and check.status in (WARN, FAIL):
            print(f"       {'':{width}}  -> {check.fix}")
    counts = {
        status: sum(1 for check in checks if check.status == status)
        for status in (OK, WARN, MANUAL, FAIL)
    }
    print()
    print(
        f"{len(checks)} checks: {counts[OK]} ok, {counts[WARN]} warning(s), "
        f"{counts[MANUAL]} manual, {counts[FAIL]} failed"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check that this machine has the tools psd2ui needs.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="also fail when a stage-only tool (Unity, Chrome, ...) is missing",
    )
    args = parser.parse_args(argv)
    env = Environment()
    checks = run_checks(env)
    print_report(checks, env)

    status = exit_status(checks, strict=args.strict)
    if any(check.status == FAIL for check in checks):
        print("Core environment is incomplete; fix the [fail] lines above.")
    elif args.strict and status:
        print("Core environment is usable, but --strict found missing stage tools.")
    else:
        print("Environment is usable for the core pipeline.")
        if any(check.status == MANUAL for check in checks):
            print("Confirm the [?] lines by hand; they cannot be checked unattended.")
    return status


if __name__ == "__main__":
    sys.exit(main())
