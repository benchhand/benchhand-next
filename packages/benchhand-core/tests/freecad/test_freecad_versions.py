"""The shipped freecad-versions.toml and the loader that guards it (ADR-0005)."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_core.freecad.host import Host, UnsupportedPlatformError
from benchhand_core.freecad.install import install_directory
from benchhand_core.freecad.versions import (
    VersionListError,
    asset_for,
    bundled_versions,
    find_version,
    load_versions,
    offered_versions,
    version_key,
)

GITHUB_DOWNLOADS = "https://github.com/FreeCAD/FreeCAD/releases/download/"
ALL_PLATFORMS = {"macos-arm64", "macos-x86_64", "linux-x86_64", "linux-aarch64", "windows-x86_64"}


def _entry(version: str, status: str, platform: str = "linux-x86_64") -> str:
    return f"""
[[versions]]
version = "{version}"
status = "{status}"
release_url = "https://example.com/{version}"

[[versions.platforms]]
name = "{platform}"
kind = "appimage"
url = "https://example.com/{version}.AppImage"
sha256 = "{"ab" * 32}"
"""


def test_the_shipped_list_offers_1_1_4_for_every_platform_from_freecads_release() -> None:
    entry = find_version(bundled_versions(), "1.1.4")
    assert entry is not None
    assert entry.status.value == "supported"
    assert {asset.name.value for asset in entry.platforms} == ALL_PLATFORMS
    for asset in entry.platforms:
        assert asset.url.startswith(f"{GITHUB_DOWNLOADS}1.1.4/FreeCAD_1.1.4-")


def test_a_deprecated_version_is_listed_but_not_offered(tmp_path: Path) -> None:
    path = tmp_path / "freecad-versions.toml"
    path.write_text(_entry("1.0.2", "deprecated") + _entry("1.1.4", "supported") + _entry("1.2.0", "removed"))
    versions = load_versions(path)
    assert [entry.version for entry in offered_versions(versions)] == ["1.1.4"]
    assert find_version(versions, "1.0.2") is not None


def test_the_newest_supported_version_comes_first(tmp_path: Path) -> None:
    path = tmp_path / "freecad-versions.toml"
    path.write_text(_entry("1.9.0", "supported") + _entry("1.10.0", "supported"))
    assert [entry.version for entry in offered_versions(load_versions(path))] == ["1.10.0", "1.9.0"]
    assert version_key("1.10.0") > version_key("1.9.0")


def test_asset_for_is_none_on_a_platform_the_release_has_no_download_for(tmp_path: Path) -> None:
    path = tmp_path / "freecad-versions.toml"
    path.write_text(_entry("1.1.4", "supported"))
    entry = find_version(load_versions(path), "1.1.4")
    assert entry is not None
    host = Host("windows", "AMD64", tmp_path, {})
    assert asset_for(entry, host.platform) is None
    assert asset_for(entry, Host("linux", "x86_64", tmp_path, {}).platform) is not None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (_entry("1.1.4", "supported") + _entry("1.1.4", "deprecated"), "listed twice"),
        (_entry("1.1.4", "supported").replace('status = "supported"', 'status = "latest"'), "latest"),
        (_entry("1.1.4", "supported").replace("ab" * 32, "AB" * 32), "does not match"),
        (_entry("1.1.4", "supported").replace("1.1.4", "1.1"), "does not match"),
        ("versions = []", "non-empty"),
        ("not toml [", "freecad-versions.toml: "),
    ],
)
def test_a_list_that_breaks_its_contract_is_refused(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "freecad-versions.toml"
    path.write_text(text)
    with pytest.raises(VersionListError) as error:
        load_versions(path)
    assert message in str(error.value)


def test_a_platform_twice_in_one_version_is_refused(tmp_path: Path) -> None:
    doubled = (
        _entry("1.1.4", "supported")
        + """
[[versions.platforms]]
name = "linux-x86_64"
kind = "appimage"
url = "https://example.com/other.AppImage"
sha256 = "%s"
"""
        % ("cd" * 32)
    )
    path = tmp_path / "freecad-versions.toml"
    path.write_text(doubled)
    with pytest.raises(VersionListError, match="lists a platform twice"):
        load_versions(path)


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("macos", "arm64", "macos-arm64"),
        ("macos", "x86_64", "macos-x86_64"),
        ("linux", "x86_64", "linux-x86_64"),
        ("linux", "aarch64", "linux-aarch64"),
        ("windows", "AMD64", "windows-x86_64"),
    ],
)
def test_the_host_platform_names_what_freecad_publishes(
    tmp_path: Path, system: str, machine: str, expected: str
) -> None:
    assert Host(system, machine, tmp_path, {}).platform.value == expected


@pytest.mark.parametrize(
    ("system", "machine"), [("linux", "riscv64"), ("windows", "ARM64"), ("freebsd", "x86_64")]
)
def test_a_host_with_no_download_is_named_in_the_error(tmp_path: Path, system: str, machine: str) -> None:
    with pytest.raises(UnsupportedPlatformError, match=system):
        _ = Host(system, machine, tmp_path, {}).platform


def test_the_cache_directory_follows_each_os_and_the_override(tmp_path: Path) -> None:
    assert Host("macos", "arm64", tmp_path, {}).cache_dir == tmp_path / "Library/Caches/benchhand"
    assert Host("linux", "x86_64", tmp_path, {}).cache_dir == tmp_path / ".local/share/benchhand"
    assert Host("linux", "x86_64", tmp_path, {"XDG_DATA_HOME": "/x"}).cache_dir == Path("/x/benchhand")
    assert Host("windows", "AMD64", tmp_path, {"LOCALAPPDATA": "/l"}).cache_dir == Path("/l/benchhand/Cache")
    assert Host("linux", "x86_64", tmp_path, {"BENCHHAND_CACHE_DIR": "/c"}).cache_dir == Path("/c")


def test_a_version_installs_to_the_directory_design_plan_d5_names_on_linux(tmp_path: Path) -> None:
    host = Host("linux", "x86_64", tmp_path, {})
    assert install_directory(host, "1.1.4") == tmp_path / ".local/share/benchhand/freecad/1.1.4"
