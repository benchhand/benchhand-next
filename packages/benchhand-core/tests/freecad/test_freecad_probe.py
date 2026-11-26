"""The FreeCAD compatibility probe (ADR-0005), against a fake FreeCADCmd.

The fake is a Python script that puts a directory of fake FreeCAD modules on sys.path and then runs the
real probe script (in_freecad.py) the way FreeCADCmd runs a script file, so the script's own logic is
exercised, and the host side sees a real subprocess."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from benchhand_contracts import validate
from benchhand_contracts.models.env.freecad_probe_schema import ListedStatus, LookupSource, ProbeVerdict
from benchhand_core.freecad.host import Host
from benchhand_core.freecad.install import install_directory
from benchhand_core.freecad.probe import find_freecadcmd, probe_freecad
from benchhand_core.freecad.versions import load_versions

PROBE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/env/freecad-probe.schema.json"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake FreeCADCmd has a shebang")

VERSION_LIST = """
[[versions]]
version = "1.1.4"
status = "supported"
release_url = "https://example.com/1.1.4"

[[versions.platforms]]
name = "linux-x86_64"
kind = "appimage"
url = "https://example.com/1.1.4.AppImage"
sha256 = "{digest}"

[[versions]]
version = "1.0.2"
status = "deprecated"
release_url = "https://example.com/1.0.2"

[[versions.platforms]]
name = "linux-x86_64"
kind = "appimage"
url = "https://example.com/1.0.2.AppImage"
sha256 = "{digest}"

[[versions]]
version = "0.21.2"
status = "removed"
release_url = "https://example.com/0.21.2"

[[versions.platforms]]
name = "linux-x86_64"
kind = "appimage"
url = "https://example.com/0.21.2.AppImage"
sha256 = "{digest}"
""".format(digest="ab" * 32)

IN_FREECAD = Path(__file__).parents[2] / "src" / "benchhand_core" / "freecad" / "in_freecad.py"


@pytest.fixture
def versions(tmp_path: Path):
    path = tmp_path / "freecad-versions.toml"
    path.write_text(VERSION_LIST)
    return load_versions(path)


def make_fake_freecad(root: Path, version: str | None = "1.1.4", missing: tuple[str, ...] = ()) -> Path:
    """A FreeCADCmd that runs the probe script against fake FreeCAD modules; returns its path."""
    modules = root / "fake-modules"
    modules.mkdir(parents=True, exist_ok=True)
    if version is None:
        (modules / "FreeCAD.py").write_text("raise ImportError('no FreeCAD in this build')\n")
    else:
        major, minor, patch = version.split(".")
        (modules / "FreeCAD.py").write_text(
            f"def Version():\n    return ['{major}', '{minor}', '{patch}', 'rev']\n"
        )
    for name in ("Part", "Import", "TechDraw"):
        body = f"raise ImportError(\"No module named '{name}'\")\n" if name in missing else "\n"
        (modules / f"{name}.py").write_text(body)
    command = root / "bin" / "freecadcmd"
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text(
        f"#!{sys.executable}\n"
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(modules)!r})\n"
        "print('FreeCAD start-up noise')\n"
        "runpy.run_path(sys.argv[1], run_name='__main__')\n"
    )
    command.chmod(command.stat().st_mode | stat.S_IXUSR)
    return command


def make_host(tmp_path: Path, command: Path | None, **environ: str) -> Host:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {"BENCHHAND_CACHE_DIR": str(tmp_path / "cache"), "PATH": "", **environ}
    if command is not None:
        env["FREECADCMD"] = str(command)
    return Host("linux", "x86_64", home, env)


def codes(report) -> list[str]:
    return [finding.code for finding in report.findings]


def test_a_supported_freecad_with_every_module_is_ok(tmp_path: Path, versions) -> None:
    command = make_fake_freecad(tmp_path)

    report = probe_freecad(make_host(tmp_path, command), versions)

    assert report.verdict is ProbeVerdict.supported
    assert report.version == "1.1.4"
    assert report.version_status is ListedStatus.supported
    assert report.found_via is LookupSource.environment
    assert report.executable == str(command)
    assert report.modules == {"Part": True, "Import": True, "TechDraw": True}
    assert codes(report) == ["freecad.ok"]
    validate(PROBE_SCHEMA_ID, report.model_dump(mode="json", exclude_none=True))


def test_a_deprecated_version_works_with_a_warning(tmp_path: Path, versions) -> None:
    command = make_fake_freecad(tmp_path, "1.0.2")
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.deprecated
    assert codes(report) == ["freecad.version_deprecated"]
    assert report.findings[0].severity.value == "warning"
    assert "1.1.4" in (report.findings[0].action or "")


@pytest.mark.parametrize(
    ("version", "code"),
    [("1.2.0", "freecad.version_unsupported"), ("0.21.2", "freecad.version_removed")],
)
def test_an_unlisted_or_removed_version_is_unsupported_with_an_error_that_names_the_supported_ones(
    tmp_path: Path, versions, version: str, code: str
) -> None:
    command = make_fake_freecad(tmp_path, version)
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert codes(report) == [code]
    assert report.findings[0].severity.value == "error"
    assert "supported: 1.1.4" in report.findings[0].message
    assert "benchhand setup" in (report.findings[0].action or "")


@pytest.mark.parametrize("version", ["1.2.0", "0.21.2"])
def test_allow_unsupported_turns_an_unsupported_version_into_unknown(
    tmp_path: Path, versions, version: str
) -> None:
    command = make_fake_freecad(tmp_path, version)
    report = probe_freecad(make_host(tmp_path, command), versions, allow_unsupported=True)
    assert report.verdict is ProbeVerdict.unknown
    assert codes(report) == ["freecad.version_unsupported_allowed"]
    assert report.findings[0].severity.value == "warning"
    assert "UNKNOWN, not PASS" in report.findings[0].message


def test_allow_unsupported_changes_nothing_for_a_supported_version(tmp_path: Path, versions) -> None:
    command = make_fake_freecad(tmp_path)
    assert probe_freecad(make_host(tmp_path, command), versions, allow_unsupported=True).verdict is (
        ProbeVerdict.supported
    )


def make_scripted_freecad(root: Path, report: dict | None, exit_status: int = 0) -> Path:
    """A FreeCADCmd that prints exactly `report` (as the probe script would) and exits with `exit_status`."""
    command = root / "bin" / "freecadcmd"
    command.parent.mkdir(parents=True, exist_ok=True)
    line = "BENCHHAND-FREECAD-PROBE " + json.dumps(report) if report is not None else ""
    command.write_text(f"#!{sys.executable}\nimport sys\nprint({line!r})\nsys.exit({exit_status})\n")
    command.chmod(0o755)
    return command


FULL_REPORT = {"version": "1.1.4", "modules": {"Part": True, "Import": True, "TechDraw": True}, "errors": {}}


def test_a_module_that_fails_to_import_makes_the_freecad_unsupported_even_on_the_list(
    tmp_path: Path, versions
) -> None:
    command = make_fake_freecad(tmp_path, missing=("TechDraw",))
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert report.version_status is ListedStatus.supported
    assert report.modules == {"Part": True, "Import": True, "TechDraw": False}
    assert codes(report) == ["freecad.module_missing"]
    assert report.findings[0].severity.value == "error"
    assert "can't import TechDraw: ImportError: No module named 'TechDraw'" in report.findings[0].message


@pytest.mark.parametrize(
    "modules",
    [{}, {"Part": True, "Import": True}, {"Part": True, "Import": True, "TechDraw": "yes"}],
)
def test_a_report_that_does_not_prove_every_module_is_not_supported(
    tmp_path: Path, versions, modules: dict
) -> None:
    command = make_scripted_freecad(tmp_path, {**FULL_REPORT, "modules": modules})
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert "freecad.ok" not in codes(report)
    assert set(codes(report)) == {"freecad.module_missing"}
    assert report.modules is not None
    assert not all(report.modules.values())
    assert "did not report that it imported" in report.findings[-1].message


def test_a_freecadcmd_that_reports_and_then_exits_non_zero_is_not_supported(tmp_path: Path, versions) -> None:
    command = make_scripted_freecad(tmp_path, FULL_REPORT, exit_status=139)
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert report.version_status is ListedStatus.supported
    assert codes(report) == ["freecad.probe_failed"]
    assert "exited with status 139" in report.findings[0].message


def test_a_deprecated_version_with_a_failed_module_is_unsupported(tmp_path: Path, versions) -> None:
    command = make_fake_freecad(tmp_path, "1.0.2", missing=("Part",))
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert report.version_status is ListedStatus.deprecated
    assert codes(report) == ["freecad.version_deprecated", "freecad.module_missing"]


def test_a_version_that_is_not_three_numbers_is_unreadable(tmp_path: Path, versions) -> None:
    command = make_scripted_freecad(tmp_path, {**FULL_REPORT, "version": "1.1"})
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert report.version is None
    assert "not three numbers" in report.findings[0].message


def test_allow_unsupported_keeps_a_missing_module_beside_the_unknown_verdict(
    tmp_path: Path, versions
) -> None:
    unlisted = make_fake_freecad(tmp_path / "a", "1.2.0", missing=("Import",))
    report = probe_freecad(make_host(tmp_path, unlisted), versions, allow_unsupported=True)
    assert report.verdict is ProbeVerdict.unknown
    assert report.version_status is ListedStatus.unlisted
    assert codes(report) == ["freecad.version_unsupported_allowed", "freecad.module_missing"]

    no_version = make_scripted_freecad(
        tmp_path / "b",
        {
            "version": None,
            "modules": {"Part": True, "Import": True, "TechDraw": False},
            "errors": {"TechDraw": "ImportError: gone"},
        },
    )
    report = probe_freecad(make_host(tmp_path, no_version), versions, allow_unsupported=True)
    assert report.verdict is ProbeVerdict.unknown
    assert codes(report) == ["freecad.probe_failed", "freecad.module_missing"]
    assert report.findings[1].severity.value == "error"


def test_no_freecad_anywhere_is_absent(tmp_path: Path, versions) -> None:
    report = probe_freecad(make_host(tmp_path, None), versions)
    assert report.verdict is ProbeVerdict.absent
    assert codes(report) == ["freecad.absent"]
    assert report.executable is None
    assert "benchhand setup" in (report.findings[0].action or "")


def test_allow_unsupported_does_not_make_an_absent_freecad_present(tmp_path: Path, versions) -> None:
    report = probe_freecad(make_host(tmp_path, None), versions, allow_unsupported=True)
    assert report.verdict is ProbeVerdict.absent


def test_a_freecadcmd_variable_that_points_nowhere_is_reported_and_not_skipped(
    tmp_path: Path, versions
) -> None:
    on_path = make_fake_freecad(tmp_path / "other")
    host = make_host(tmp_path, tmp_path / "missing" / "freecadcmd", PATH=str(on_path.parent))
    report = probe_freecad(host, versions)
    assert report.verdict is ProbeVerdict.absent
    assert "FREECADCMD points to" in report.findings[0].message


def test_a_freecad_that_reports_no_version_is_unsupported_or_unknown(tmp_path: Path, versions) -> None:
    command = make_fake_freecad(tmp_path, version=None)
    strict = probe_freecad(make_host(tmp_path, command), versions)
    assert strict.verdict is ProbeVerdict.unsupported
    assert codes(strict) == ["freecad.probe_failed"]
    assert "no FreeCAD in this build" in strict.findings[0].message
    lenient = probe_freecad(make_host(tmp_path, command), versions, allow_unsupported=True)
    assert lenient.verdict is ProbeVerdict.unknown
    assert lenient.findings[0].severity.value == "warning"


def test_a_freecadcmd_that_crashes_without_a_report_is_a_probe_failure(tmp_path: Path, versions) -> None:
    command = tmp_path / "bin" / "freecadcmd"
    command.parent.mkdir()
    command.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stderr.write('Segmentation fault')\nsys.exit(139)\n"
    )
    command.chmod(0o755)
    report = probe_freecad(make_host(tmp_path, command), versions)
    assert report.verdict is ProbeVerdict.unsupported
    assert codes(report) == ["freecad.probe_failed"]
    assert "status 139" in report.findings[0].message
    assert "Segmentation fault" in report.findings[0].message


def test_a_freecadcmd_that_hangs_is_stopped_at_the_timeout(tmp_path: Path, versions) -> None:
    command = tmp_path / "bin" / "freecadcmd"
    command.parent.mkdir()
    command.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
    command.chmod(0o755)
    report = probe_freecad(make_host(tmp_path, command), versions, timeout=1)
    assert codes(report) == ["freecad.probe_failed"]
    assert "did not finish within 1 s" in report.findings[0].message


def test_the_lookup_order_is_the_variable_then_the_managed_install_then_path_then_the_home_link(
    tmp_path: Path,
) -> None:
    on_path = make_fake_freecad(tmp_path / "path")
    link = make_fake_freecad(tmp_path / "link")
    host = make_host(tmp_path, None, PATH=str(on_path.parent))
    (host.home / ".local" / "bin").mkdir(parents=True)
    (host.home / ".local" / "bin" / "freecadcmd").symlink_to(link)

    found = find_freecadcmd(host)
    assert found is not None
    assert (found.path, found.source) == (on_path, LookupSource.path)

    without_path = make_host(tmp_path, None)
    found = find_freecadcmd(without_path)
    assert found is not None
    assert found.source is LookupSource.home_link

    managed = _managed_install(tmp_path, without_path)
    found = find_freecadcmd(host)
    assert found is not None
    assert (found.path, found.source) == (managed, LookupSource.managed)


def test_a_managed_install_whose_freecadcmd_links_outside_it_is_not_chosen_over_path(tmp_path: Path) -> None:
    on_path = make_fake_freecad(tmp_path / "path")
    host = make_host(tmp_path, None, PATH=str(on_path.parent))
    managed = _managed_install(tmp_path, host)
    outside = make_fake_freecad(tmp_path / "outside")
    managed.unlink()
    managed.symlink_to(outside)

    found = find_freecadcmd(host)

    assert found is not None
    assert (found.path, found.source) == (on_path, LookupSource.path)


def test_managed_installs_in_a_cache_others_can_write_are_skipped_and_reported(
    tmp_path: Path, versions
) -> None:
    on_path = make_fake_freecad(tmp_path / "path")
    host = make_host(tmp_path, None, PATH=str(on_path.parent))
    _managed_install(tmp_path, host)
    (host.cache_dir / "freecad").chmod(0o777)

    report = probe_freecad(host, versions)

    assert report.found_via is LookupSource.path
    assert report.verdict is ProbeVerdict.supported
    assert codes(report) == ["freecad.ok", "freecad.cache_unsafe"]
    assert report.findings[1].severity.value == "warning"
    assert "writable by group or others" in report.findings[1].message


def _managed_install(tmp_path: Path, host: Host) -> Path:
    """A finished managed install in the host's cache directory, written the way the installer writes it."""
    directory = install_directory(host, "1.1.4")
    command = make_fake_freecad(directory)
    (directory / "install.json").write_text(
        json.dumps(
            {
                "version": "1.1.4",
                "platform": "linux-x86_64",
                "kind": "appimage",
                "url": "https://example.com/1.1.4.AppImage",
                "sha256": "ab" * 32,
                "freecadcmd": command.relative_to(directory).as_posix(),
                "installed_at": "2026-11-30T09:12:44+00:00",
            }
        )
    )
    return command


def test_the_macos_app_is_found_in_the_users_applications_folder(tmp_path: Path) -> None:
    host = Host("macos", "arm64", tmp_path / "home", {"PATH": ""})
    command = make_fake_freecad(tmp_path / "home" / "Applications" / "FreeCAD.app" / "Contents" / "Resources")
    found = find_freecadcmd(host)
    assert found is not None
    assert (found.path, found.source) == (command, LookupSource.macos_app)


@pytest.mark.parametrize("which", ["install", "bin"])
def test_a_managed_install_with_a_directory_others_can_write_is_not_chosen_and_is_reported(
    tmp_path: Path, versions, which: str
) -> None:
    on_path = make_fake_freecad(tmp_path / "path")
    host = make_host(tmp_path, None, PATH=str(on_path.parent))
    managed = _managed_install(tmp_path, host)
    {"install": install_directory(host, "1.1.4"), "bin": managed.parent}[which].chmod(0o775)

    found = find_freecadcmd(host)
    report = probe_freecad(host, versions)

    assert found is not None
    assert found.source is LookupSource.path
    assert report.found_via is LookupSource.path
    unsafe = [f for f in report.findings if f.code == "freecad.cache_unsafe"]
    assert len(unsafe) == 1
    assert "writable by group or others" in unsafe[0].message
    assert str(managed.parent if which == "bin" else install_directory(host, "1.1.4")) in unsafe[0].message


def test_a_managed_freecadcmd_that_is_a_link_inside_the_install_is_launched_by_its_resolved_path(
    tmp_path: Path, versions
) -> None:
    host = make_host(tmp_path, None, PATH="")
    managed = _managed_install(tmp_path, host)
    real = managed.with_name("freecadcmd-real")
    managed.rename(real)
    managed.symlink_to(real)

    found = find_freecadcmd(host)
    report = probe_freecad(host, versions)

    assert found is not None
    assert found.source is LookupSource.managed
    assert found.path == real.resolve()
    assert found.path != managed
    assert report.executable == str(real.resolve())
    assert report.verdict is ProbeVerdict.supported


def test_a_managed_install_under_a_swappable_ancestor_is_skipped_with_a_cache_untrusted_finding(
    tmp_path: Path, versions
) -> None:
    on_path = make_fake_freecad(tmp_path / "path")
    host = make_host(tmp_path, None, PATH=str(on_path.parent))
    _managed_install(tmp_path, host)
    assert find_freecadcmd(host).source is LookupSource.managed  # type: ignore[union-attr]
    tmp_path.chmod(0o777)

    found = find_freecadcmd(host)
    report = probe_freecad(host, versions)

    assert found is not None
    assert found.source is LookupSource.path
    untrusted = [f for f in report.findings if f.code == "freecad.cache_untrusted"]
    assert len(untrusted) == 1
    assert str(tmp_path.resolve()) in untrusted[0].message
    assert "without the sticky bit" in untrusted[0].message
    assert "BENCHHAND_CACHE_DIR" in (untrusted[0].action or "")
    assert untrusted[0].severity.value == "warning"
