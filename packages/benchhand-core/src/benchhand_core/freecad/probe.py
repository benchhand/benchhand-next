"""The FreeCAD compatibility probe (ADR-0005).

It finds a FreeCAD on the host, runs ``FreeCADCmd`` headless with a tiny script that reports the version and
whether the modules benchhand needs import, and judges the version against freecad-versions.toml. The result
is a finding list in the shape env.doctor reports (``contracts/env/freecad-probe``), with stable codes.

The probe only runs the FreeCAD it finds. It installs nothing and changes nothing.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path

from benchhand_contracts.models.env.freecad_probe_schema import (
    BenchhandFreecadProbeReport as FreecadProbeReport,
)
from benchhand_contracts.models.env.freecad_probe_schema import (
    DoctorFinding,
    ListedStatus,
    LookupSource,
    ProbeVerdict,
)
from benchhand_contracts.models.env.freecad_versions_schema import (
    BenchhandFreecadVersionsToml,
    FreecadVersion,
    VersionStatus,
)

from . import findings
from .host import Host
from .install import ancestor_problem, cache_problem, install_problems, installed_freecads, trusted_freecadcmd
from .versions import bundled_versions, find_version

REQUIRED_MODULES = ("Part", "Import", "TechDraw")
"""What benchhand's FreeCAD work imports (the prototype's drawing, export and import scripts)."""

PROBE_TIMEOUT_SECONDS = 120.0
"""FreeCAD's first start on a machine can take a while."""

FREECADCMD_VARIABLE = "FREECADCMD"
OUTPUT_MARKER = "BENCHHAND-FREECAD-PROBE "
MACOS_APP_COMMAND = Path("FreeCAD.app/Contents/Resources/bin/freecadcmd")


class ProbeError(RuntimeError):
    """FreeCADCmd could not be run, or gave no usable report."""


@dataclass(frozen=True)
class Candidate:
    """A FreeCADCmd that the lookup found, and where."""

    path: Path
    source: LookupSource


@dataclass(frozen=True)
class Observed:
    """What the probe script reported from inside FreeCAD."""

    version: str | None
    modules: dict[str, bool]
    errors: dict[str, str]
    exit_status: int


def find_freecadcmd(host: Host) -> Candidate | None:
    """The FreeCADCmd to probe, by the first place that has one:

    1. ``FREECADCMD``, used as given. It is an explicit choice, so a wrong path is reported, not skipped.
    2. benchhand's managed install, the newest one.
    3. ``freecadcmd`` or ``FreeCADCmd`` on PATH.
    4. On macOS, FreeCAD.app in ~/Applications, then /Applications.
    5. ``~/.local/bin/freecadcmd``, the link the manual AppImage install makes.
    6. On Windows, FreeCAD*/bin/FreeCADCmd.exe under Program Files, the newest.
    """
    override = host.environ.get(FREECADCMD_VARIABLE)
    if override:
        return Candidate(Path(override), LookupSource.environment)
    for source, lookup in _LOOKUPS:
        path = lookup(host)
        if path is not None:
            return Candidate(path, source)
    return None


def _managed(host: Host) -> Path | None:
    """The newest managed install whose FreeCADCmd is inside its install directory and reached only through
    directories no other user can write. The check is made again here, as this is the executable that gets
    chosen ahead of PATH, and the resolved path is what is returned, so it is the one that gets launched."""
    return next((command for i in installed_freecads(host) if (command := trusted_freecadcmd(i, host))), None)


def _on_path(host: Host) -> Path | None:
    for name in ("freecadcmd", "FreeCADCmd"):
        found = shutil.which(name, path=host.environ.get("PATH", ""))
        if found:
            return Path(found)
    return None


def _macos_app(host: Host) -> Path | None:
    if host.system != "macos":
        return None
    for applications in (host.home / "Applications", Path("/Applications")):
        command = applications / MACOS_APP_COMMAND
        if _is_runnable(command):
            return command
    return None


def _home_link(host: Host) -> Path | None:
    command = host.home / ".local" / "bin" / "freecadcmd"
    return command if _is_runnable(command) else None


def _program_files(host: Host) -> Path | None:
    if host.system != "windows":
        return None
    root = Path(host.environ.get("ProgramFiles", r"C:\Program Files"))
    found = sorted(root.glob("FreeCAD*/bin/FreeCADCmd.exe"), reverse=True)
    return found[0] if found else None


_LOOKUPS = (
    (LookupSource.managed, _managed),
    (LookupSource.path, _on_path),
    (LookupSource.macos_app, _macos_app),
    (LookupSource.home_link, _home_link),
    (LookupSource.program_files, _program_files),
)


def _is_runnable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def run_probe(freecadcmd: Path, host: Host, timeout: float = PROBE_TIMEOUT_SECONDS) -> Observed:
    """Run the probe script in ``freecadcmd``, headless. Raises :class:`ProbeError`."""
    environ = {
        **host.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "BENCHHAND_PROBE_MODULES": ",".join(REQUIRED_MODULES),
    }
    with as_file(files("benchhand_core.freecad") / "in_freecad.py") as script:
        try:
            result = subprocess.run(
                [str(freecadcmd), str(script)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=environ,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ProbeError(f"it did not finish within {timeout:g} s") from None
        except OSError as error:
            raise ProbeError(f"it could not be started: {error}") from error
    return _parse(result)


VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


def _parse(result: subprocess.CompletedProcess[str]) -> Observed:
    lines = [line for line in result.stdout.splitlines() if line.startswith(OUTPUT_MARKER)]
    if not lines:
        tail = (result.stderr or result.stdout).strip()[-300:]
        raise ProbeError(f"it exited with status {result.returncode} and no report: {tail or 'no output'}")
    try:
        data = json.loads(lines[-1][len(OUTPUT_MARKER) :])
        version, modules, errors = data["version"], data["modules"], data["errors"]
        if not isinstance(modules, dict) or not isinstance(errors, dict):
            raise TypeError("modules and errors must be objects")
    except (ValueError, KeyError, TypeError) as error:
        raise ProbeError(f"its report is not readable: {error}") from error
    errors = {str(name): str(text) for name, text in errors.items()}
    if not (isinstance(version, str) and VERSION_PATTERN.match(version)):
        errors.setdefault("FreeCAD", f"it reported the version {version!r}, not three numbers")
        version = None
    return Observed(
        version, {str(n): v for n, v in modules.items() if isinstance(v, bool)}, errors, result.returncode
    )


def probe_freecad(
    host: Host,
    versions: BenchhandFreecadVersionsToml | None = None,
    *,
    allow_unsupported: bool = False,
    timeout: float = PROBE_TIMEOUT_SECONDS,
) -> FreecadProbeReport:
    """Find, run and judge the host's FreeCAD.

    ``allow_unsupported`` is for development: a version that isn't on the list, or can't be read, then gives
    the verdict ``unknown`` and a warning instead of ``unsupported`` and an error (ADR-0005). It doesn't
    forgive a FreeCAD that is absent, or one that lacks a module."""
    versions = versions or bundled_versions()
    report = _probe(host, versions, allow_unsupported, timeout)
    problems = [p for p in (cache_problem(host), *install_problems(host)) if p is not None]
    report.findings.extend(findings.cache_unsafe(problem) for problem in problems)
    untrusted = ancestor_problem(host)
    if untrusted is not None:
        report.findings.append(findings.cache_untrusted(untrusted))
    return report


def _probe(
    host: Host, versions: BenchhandFreecadVersionsToml, allow_unsupported: bool, timeout: float
) -> FreecadProbeReport:
    candidate = find_freecadcmd(host)
    if candidate is None:
        return _absent(
            versions,
            "No FreeCAD was found: FREECADCMD is not set, and neither benchhand's managed install, PATH nor the usual install places have one.",
        )
    executable = str(candidate.path)
    if not _is_runnable(candidate.path):
        return _absent(versions, f"FREECADCMD points to {executable}, which is not an executable file.")
    try:
        observed = run_probe(candidate.path, host, timeout)
    except ProbeError as error:
        return _unreadable(candidate, versions, allow_unsupported, str(error))
    return _judge(candidate, observed, versions, allow_unsupported)


def _absent(versions: BenchhandFreecadVersionsToml, reason: str) -> FreecadProbeReport:
    return FreecadProbeReport(verdict=ProbeVerdict.absent, findings=[findings.absent(reason, versions)])


def _unreadable(
    candidate: Candidate, versions: BenchhandFreecadVersionsToml, allowed: bool, cause: str
) -> FreecadProbeReport:
    return FreecadProbeReport(
        verdict=ProbeVerdict.unknown if allowed else ProbeVerdict.unsupported,
        executable=str(candidate.path),
        found_via=candidate.source,
        findings=[findings.unreadable(str(candidate.path), cause, versions, allowed)],
    )


def _judge(
    candidate: Candidate,
    observed: Observed,
    versions: BenchhandFreecadVersionsToml,
    allowed: bool,
) -> FreecadProbeReport:
    """Supported needs everything proven: a listed version, exit status 0, and a true for every required
    module. Anything the report leaves out counts as a failure, and a failure is never forgiven by
    ``allowed``, which only covers the version."""
    executable = str(candidate.path)
    modules = {name: observed.modules.get(name) is True for name in REQUIRED_MODULES}
    problems = _problems(observed, modules, executable)
    status: ListedStatus | None = None
    if observed.version is None:
        cause = observed.errors.get("FreeCAD", "FreeCAD did not report a version")
        verdict = ProbeVerdict.unknown if allowed else ProbeVerdict.unsupported
        version_findings = [findings.unreadable(executable, cause, versions, allowed)]
    else:
        verdict, version_findings = judge_version(observed.version, executable, versions, allowed)
        status = _listed_status(find_version(versions, observed.version))
    if problems and verdict in (ProbeVerdict.supported, ProbeVerdict.deprecated):
        verdict = ProbeVerdict.unsupported
    elif verdict is ProbeVerdict.supported:
        version_findings = [findings.ok(observed.version or "", executable)]
    return FreecadProbeReport(
        verdict=verdict,
        executable=executable,
        found_via=candidate.source,
        version=observed.version,
        version_status=status,
        modules=modules,
        findings=[*version_findings, *problems],
    )


def _problems(observed: Observed, modules: dict[str, bool], executable: str) -> list[DoctorFinding]:
    """What went wrong besides the version: a bad exit status, and each module that didn't import."""
    found = []
    if observed.exit_status != 0:
        found.append(findings.exit_failed(executable, observed.exit_status))
    for name, imported in modules.items():
        if not imported:
            cause = observed.errors.get(name) or "the probe did not report that it imported"
            found.append(findings.module_missing(observed.version, executable, name, cause))
    return found


def _listed_status(entry: FreecadVersion | None) -> ListedStatus:
    return ListedStatus(entry.status.value) if entry is not None else ListedStatus.unlisted


def judge_version(
    version: str, executable: str, versions: BenchhandFreecadVersionsToml, allowed: bool
) -> tuple[ProbeVerdict, list[DoctorFinding]]:
    """The verdict on a version, with the findings that explain it. supported, and deprecated with a warning,
    are on the list; a removed or unlisted version is unsupported, or unknown when ``allowed``."""
    entry = find_version(versions, version)
    status = entry.status if entry is not None else None
    if status is VersionStatus.supported:
        return ProbeVerdict.supported, []
    if status is VersionStatus.deprecated:
        return ProbeVerdict.deprecated, [findings.deprecated(version, executable, versions)]
    finding = findings.version_not_accepted(version, executable, status, versions, allowed)
    return (ProbeVerdict.unknown if allowed else ProbeVerdict.unsupported), [finding]


def main(argv: list[str] | None = None) -> int:
    """``python -m benchhand_core.freecad.probe [--allow-unsupported]``: print the report as JSON."""
    args = sys.argv[1:] if argv is None else argv
    report = probe_freecad(Host.current(), allow_unsupported="--allow-unsupported" in args)
    print(json.dumps(report.model_dump(mode="json", exclude_none=True), indent=2))
    return 1 if any(f.severity.value == "error" for f in report.findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
