"""The findings of the FreeCAD probe, with their stable codes. The wording names what is wrong and what fixes
it; the code is what a caller matches on."""

from __future__ import annotations

from benchhand_contracts.models.env.freecad_probe_schema import (
    DoctorFinding,
    Severity,
)
from benchhand_contracts.models.env.freecad_versions_schema import BenchhandFreecadVersionsToml, VersionStatus

from .versions import offered_versions

OK = "freecad.ok"
ABSENT = "freecad.absent"
PROBE_FAILED = "freecad.probe_failed"
VERSION_DEPRECATED = "freecad.version_deprecated"
VERSION_REMOVED = "freecad.version_removed"
VERSION_UNSUPPORTED = "freecad.version_unsupported"
VERSION_UNSUPPORTED_ALLOWED = "freecad.version_unsupported_allowed"
MODULE_MISSING = "freecad.module_missing"
CACHE_UNSAFE = "freecad.cache_unsafe"
CACHE_UNTRUSTED = "freecad.cache_untrusted"


def _supported(versions: BenchhandFreecadVersionsToml) -> str:
    return ", ".join(entry.version for entry in offered_versions(versions)) or "none"


def install_action(versions: BenchhandFreecadVersionsToml) -> str:
    """What fixes a FreeCAD that is absent or not on the list: the managed install, or one's own."""
    return (
        f"Run `benchhand setup` to install a supported FreeCAD ({_supported(versions)}), "
        "or point FREECADCMD at one."
    )


def absent(reason: str, versions: BenchhandFreecadVersionsToml) -> DoctorFinding:
    return DoctorFinding(
        code=ABSENT, severity=Severity.error, message=reason, action=install_action(versions)
    )


def ok(version: str, executable: str) -> DoctorFinding:
    return DoctorFinding(
        code=OK, severity=Severity.info, message=f"FreeCAD {version} at {executable} is supported."
    )


def module_missing(version: str | None, executable: str, module: str, error: str | None) -> DoctorFinding:
    named = f"FreeCAD {version}" if version else "FreeCAD"
    cause = f": {error}" if error else ""
    return DoctorFinding(
        code=MODULE_MISSING,
        severity=Severity.error,
        message=f"{named} at {executable} can't import {module}{cause}",
        action="Install the complete FreeCAD bundle, or run `benchhand setup` to install a supported version.",
    )


def exit_failed(executable: str, status: int) -> DoctorFinding:
    """FreeCADCmd printed a report and then failed: whatever it reported can't be trusted."""
    return DoctorFinding(
        code=PROBE_FAILED,
        severity=Severity.error,
        message=f"FreeCADCmd at {executable} exited with status {status} after the probe script ran.",
        action="Run it by hand with the probe script to see why, or install a fresh FreeCAD with `benchhand setup`.",
    )


def unreadable(
    executable: str, cause: str, versions: BenchhandFreecadVersionsToml, allowed: bool
) -> DoctorFinding:
    """The probe ran FreeCADCmd but got no version out of it: the version can't be on the list."""
    suffix = _allowed_suffix() if allowed else ""
    return DoctorFinding(
        code=PROBE_FAILED,
        severity=Severity.warning if allowed else Severity.error,
        message=f"FreeCADCmd at {executable} gave no version: {cause}.{suffix}",
        action=install_action(versions),
    )


def _allowed_suffix() -> str:
    return " Going on because --allow-unsupported was given; checks that depend on FreeCAD report UNKNOWN, not PASS."


def version_not_accepted(
    version: str,
    executable: str,
    status: VersionStatus | None,
    versions: BenchhandFreecadVersionsToml,
    allowed: bool,
) -> DoctorFinding:
    """A version that is removed, or not on the list."""
    why = (
        "was removed from the supported list"
        if status is VersionStatus.removed
        else "is not on the supported list"
    )
    message = f"FreeCAD {version} at {executable} {why} (supported: {_supported(versions)})."
    if allowed:
        return DoctorFinding(
            code=VERSION_UNSUPPORTED_ALLOWED,
            severity=Severity.warning,
            message=message + _allowed_suffix(),
            action=install_action(versions),
        )
    code = VERSION_REMOVED if status is VersionStatus.removed else VERSION_UNSUPPORTED
    return DoctorFinding(code=code, severity=Severity.error, message=message, action=install_action(versions))


def deprecated(version: str, executable: str, versions: BenchhandFreecadVersionsToml) -> DoctorFinding:
    return DoctorFinding(
        code=VERSION_DEPRECATED,
        severity=Severity.warning,
        message=f"FreeCAD {version} at {executable} still works but is deprecated (supported: {_supported(versions)}).",
        action=install_action(versions),
    )


def cache_unsafe(problem: str) -> DoctorFinding:
    """The managed installs can't be used: anyone who can write to their directory could swap the executable."""
    return DoctorFinding(
        code=CACHE_UNSAFE,
        severity=Severity.warning,
        message=f"benchhand's managed FreeCAD installs were skipped: {problem}.",
        action="Make the directory private to you (`chmod go-w`), or point BENCHHAND_CACHE_DIR at one that is.",
    )


def cache_untrusted(problem: str) -> DoctorFinding:
    """The managed installs were skipped because a directory above the cache can be replaced by another user."""
    return DoctorFinding(
        code=CACHE_UNTRUSTED,
        severity=Severity.warning,
        message=f"benchhand's managed FreeCAD installs were skipped: {problem}.",
        action=(
            "Put the cache under a directory only you control, for example by setting BENCHHAND_CACHE_DIR "
            "to a folder in your home directory, or remove group and other write permission from the "
            "directory named above (`chmod go-w`)."
        ),
    )
