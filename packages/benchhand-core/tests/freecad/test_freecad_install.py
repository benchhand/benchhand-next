"""The managed FreeCAD download, against a local HTTP server and small fake archives (ADR-0005).

No test downloads FreeCAD. The fake archives have the layout of the real ones: an AppImage that extracts
itself into squashfs-root, a dmg with a .app, and 7z and zip files with a bin directory."""

from __future__ import annotations

import functools
import hashlib
import http.server
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import ContractViolation, validate
from benchhand_contracts.models.env.freecad_versions_schema import (
    ArchiveKind,
    FreecadPlatform,
    FreecadVersion,
)
from benchhand_core.freecad import install as install_module
from benchhand_core.freecad import unpack as unpack_module
from benchhand_core.freecad.host import Host
from benchhand_core.freecad.install import (
    InstallError,
    NotOfferedError,
    Offer,
    UnsafeCacheError,
    ancestor_problem,
    cache_problem,
    install_directory,
    install_freecad,
    install_problems,
    installed_freecads,
    resolve_offer,
    staging_root,
    trusted_freecadcmd,
)
from benchhand_core.freecad.unpack import UnpackBudget
from benchhand_core.freecad.versions import load_versions


def _tar_version() -> str:
    try:
        return subprocess.run(["tar", "--version"], capture_output=True, text=True, check=False).stdout
    except OSError:
        return ""


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fake AppImage is a shell script")
macos_only = pytest.mark.skipif(sys.platform != "darwin", reason="hdiutil exists on macOS only")
needs_7z_tool = pytest.mark.skipif(
    shutil.which("7z") is None and shutil.which("7zz") is None and "bsdtar" not in _tar_version(),
    reason="needs 7-Zip or bsdtar to build and unpack a 7z",
)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@dataclass(frozen=True)
class Served:
    """A directory served over http://127.0.0.1."""

    directory: Path
    base_url: str

    def offer(self, name: str, kind: str, platform: str = "linux-x86_64", sha256: str | None = None) -> Offer:
        """The offer of the file `name` in the directory; its sha256 is the file's unless one is given."""
        digest = sha256 or hashlib.sha256((self.directory / name).read_bytes()).hexdigest()
        asset = FreecadPlatform.model_validate(
            {"name": platform, "kind": kind, "url": self.base_url + name, "sha256": digest}
        )
        version = FreecadVersion.model_validate(
            {
                "version": "9.9.9",
                "status": "supported",
                "release_url": "https://example.com/9.9.9",
                "platforms": [asset.model_dump(mode="json")],
            }
        )
        return Offer(version, asset)

    def fake_zip(
        self,
        members: dict[str, str],
        name: str = "FreeCAD_9.9.9-Windows-x86_64.zip",
        compress: bool = False,
    ) -> str:
        method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        with zipfile.ZipFile(self.directory / name, "w", method) as bundle:
            for member, content in members.items():
                bundle.writestr(member, content)
        return name

    def fake_appimage(self, marker: Path) -> str:
        """A shell script that, as the real AppImage does for --appimage-extract, writes squashfs-root/."""
        name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
        (self.directory / name).write_text(
            "#!/bin/sh\n"
            f'echo ran >> "{marker}"\n'
            '[ "$1" = "--appimage-extract" ] || exit 2\n'
            "mkdir -p squashfs-root/usr/bin\n"
            "printf '#!/bin/sh\\necho FreeCAD 9.9.9\\n' > squashfs-root/usr/bin/freecadcmd\n"
            "chmod +x squashfs-root/usr/bin/freecadcmd\n"
        )
        return name


@pytest.fixture
def served(tmp_path: Path) -> Iterator[Served]:
    directory = tmp_path / "served"
    directory.mkdir()
    handler = functools.partial(_Quiet, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield Served(directory, f"http://127.0.0.1:{server.server_address[1]}/")
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def host(tmp_path: Path) -> Host:
    home = tmp_path / "home"
    home.mkdir()
    return Host("linux", "x86_64", home, {"BENCHHAND_CACHE_DIR": str(tmp_path / "cache")})


def _list_entry(version: str, status: str, platform: str) -> str:
    return f"""
[[versions]]
version = "{version}"
status = "{status}"
release_url = "https://example.com/{version}"

[[versions.platforms]]
name = "{platform}"
kind = "zip"
url = "https://example.com/{version}.zip"
sha256 = "{"ab" * 32}"
"""


def test_the_newest_supported_version_for_the_platform_is_offered(tmp_path: Path) -> None:
    path = tmp_path / "v.toml"
    path.write_text(
        _list_entry("1.0.0", "deprecated", "linux-x86_64")
        + _list_entry("1.1.0", "supported", "linux-x86_64")
        + _list_entry("1.2.0", "supported", "macos-arm64")
    )
    host = Host("linux", "x86_64", tmp_path, {})
    offer = resolve_offer(load_versions(path), host.platform)
    assert (offer.version.version, offer.asset.name.value) == ("1.1.0", "linux-x86_64")


def test_a_deprecated_version_cannot_be_asked_for_and_the_error_names_the_supported_ones(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v.toml"
    path.write_text(
        _list_entry("1.0.0", "deprecated", "linux-x86_64") + _list_entry("1.1.0", "supported", "linux-x86_64")
    )
    host = Host("linux", "x86_64", tmp_path, {})
    with pytest.raises(NotOfferedError, match=r"1\.0\.0 is not offered.*Supported versions: 1\.1\.0"):
        resolve_offer(load_versions(path), host.platform, "1.0.0")


def test_a_platform_no_supported_version_has_a_download_for_is_named(tmp_path: Path) -> None:
    path = tmp_path / "v.toml"
    path.write_text(_list_entry("1.1.0", "supported", "macos-arm64"))
    with pytest.raises(NotOfferedError, match="linux-aarch64"):
        resolve_offer(load_versions(path), Host("linux", "aarch64", tmp_path, {}).platform)


def test_a_zip_is_downloaded_with_progress_checked_unpacked_and_recorded(served: Served, host: Host) -> None:
    name = served.fake_zip({"FreeCAD/bin/FreeCADCmd.exe": "exe", "FreeCAD/bin/other.dll": "x" * 3_000_000})
    offer = served.offer(name, "zip", "windows-x86_64")
    progress: list[tuple[int, int | None]] = []

    install = install_freecad(offer, host, lambda done, total: progress.append((done, total)))

    assert install.freecadcmd.read_text() == "exe"
    assert install.directory == install_directory(host, "9.9.9")
    assert install.directory.is_relative_to(host.cache_dir)
    assert install.record.freecadcmd == "FreeCAD/bin/FreeCADCmd.exe"
    assert install.record.sha256 == offer.asset.sha256
    assert install.record.url == offer.asset.url
    size = (served.directory / name).stat().st_size
    assert progress[-1] == (size, size)
    assert len(progress) > 1
    assert [done for done, _ in progress] == sorted(done for done, _ in progress)
    assert [i.record for i in installed_freecads(host)] == [install.record]
    # The downloaded archive is gone and the staging area is empty; only the install directory is left.
    assert list(staging_root(host).iterdir()) == []
    assert not list(install.directory.glob("*.zip"))


@posix_only
def test_an_appimage_extracts_itself_and_its_freecadcmd_is_recorded(
    served: Served, host: Host, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    offer = served.offer(served.fake_appimage(marker), "appimage")

    install = install_freecad(offer, host)

    assert install.record.freecadcmd == "squashfs-root/usr/bin/freecadcmd"
    result = subprocess.run([str(install.freecadcmd)], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "FreeCAD 9.9.9"
    assert marker.read_text() == "ran\n"


@posix_only
def test_a_download_with_the_wrong_sha256_is_refused_before_anything_is_unpacked(
    served: Served, host: Host, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    offer = served.offer(served.fake_appimage(marker), "appimage", sha256="0" * 64)

    with pytest.raises(InstallError, match="not the listed 0{64}; nothing was unpacked"):
        install_freecad(offer, host)

    assert not marker.exists(), "the AppImage was run although its checksum didn't match"
    assert installed_freecads(host) == []
    assert not install_directory(host, "9.9.9").exists()
    assert list(staging_root(host).iterdir()) == []


def test_a_download_the_server_refuses_leaves_nothing(served: Served, host: Host) -> None:
    name = served.fake_zip({"bin/freecadcmd": "x"})
    offer = served.offer(name, "zip", "windows-x86_64")
    (served.directory / name).unlink()

    with pytest.raises(InstallError, match="404"):
        install_freecad(offer, host)

    assert installed_freecads(host) == []
    assert list(staging_root(host).iterdir()) == []


def test_a_zip_with_a_path_outside_the_install_directory_is_refused(served: Served, host: Host) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", "../escape.txt": "x"})
    with pytest.raises(InstallError, match="leaves the install directory"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    assert not (host.cache_dir / "freecad" / "escape.txt").exists()
    assert installed_freecads(host) == []


def test_an_archive_without_a_freecadcmd_is_not_installed(served: Served, host: Host) -> None:
    name = served.fake_zip({"readme.txt": "no binaries"})
    offer = served.offer(name, "zip", "windows-x86_64")
    with pytest.raises(InstallError, match="holds no bin/freecadcmd"):
        install_freecad(offer, host)
    assert not install_directory(host, "9.9.9").exists()


def test_installing_again_replaces_the_install(served: Served, host: Host) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "first", "old.txt": "x"})
    first = install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    served.fake_zip({"bin/FreeCADCmd.exe": "second"})
    second = install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    assert second.directory == first.directory
    assert second.freecadcmd.read_text() == "second"
    assert not (second.directory / "old.txt").exists()


def test_a_directory_without_a_valid_record_is_not_an_install(served: Served, host: Host) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    install = install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    damaged = install.directory.parent / "9.8.0"
    damaged.mkdir()
    (damaged / "install.json").write_text("{not json")
    bare = install.directory.parent / "9.7.0"
    bare.mkdir()
    assert [i.directory for i in installed_freecads(host)] == [install.directory]
    install.freecadcmd.unlink()
    assert installed_freecads(host) == []


@macos_only
def test_a_dmg_is_mounted_its_app_copied_and_the_image_detached(
    served: Served, host: Host, tmp_path: Path
) -> None:
    source = tmp_path / "dmg-source"
    binary = source / "FreeCAD.app" / "Contents" / "Resources" / "bin" / "freecadcmd"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\necho FreeCAD 9.9.9\n")
    binary.chmod(0o755)
    name = "FreeCAD_9.9.9-macOS-arm64.dmg"
    subprocess.run(
        [
            "hdiutil",
            "create",
            "-quiet",
            "-srcfolder",
            str(source),
            "-volname",
            "FreeCADFake",
            str(served.directory / name),
        ],
        check=True,
    )

    install = install_freecad(served.offer(name, "dmg", "macos-arm64"), host)

    assert install.record.freecadcmd == "FreeCAD.app/Contents/Resources/bin/freecadcmd"
    run = subprocess.run([str(install.freecadcmd)], capture_output=True, text=True, check=True)
    assert run.stdout.strip() == "FreeCAD 9.9.9"
    attached = subprocess.run(["hdiutil", "info"], capture_output=True, text=True, check=True).stdout
    assert "FreeCADFake" not in attached


@needs_7z_tool
def test_a_7z_is_unpacked(served: Served, host: Host, tmp_path: Path) -> None:
    source = tmp_path / "7z-source"
    (source / "FreeCAD" / "bin").mkdir(parents=True)
    (source / "FreeCAD" / "bin" / "FreeCADCmd.exe").write_text("exe")
    name = "FreeCAD_9.9.9-Windows-x86_64.7z"
    subprocess.run(["tar", "-a", "-cf", str(served.directory / name), "-C", str(source), "."], check=True)
    offer = served.offer(name, "7z", "windows-x86_64")
    assert offer.asset.kind is ArchiveKind.field_7z

    install = install_freecad(offer, host)

    assert install.freecadcmd.read_text() == "exe"


# The managed executable stays inside the install, and the cache is the user's own.

INSTALL_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/env/freecad-install.schema.json"
RECORD = {
    "version": "9.9.9",
    "platform": "linux-x86_64",
    "kind": "zip",
    "url": "https://example.com/9.9.9.zip",
    "sha256": "ab" * 32,
    "freecadcmd": "bin/freecadcmd",
    "installed_at": "2026-11-30T09:12:44+00:00",
}


def _installed(served: Served, host: Host):
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    return install_freecad(served.offer(name, "zip", "windows-x86_64"), host)


@pytest.mark.parametrize(
    "path",
    [
        "../outside/freecadcmd",
        "bin/../../outside",
        "..",
        "/usr/bin/freecadcmd",
        "C:/FreeCAD/bin/freecadcmd",
        "\\x",
        "a\\b",
    ],
)
def test_the_install_record_refuses_a_path_that_could_leave_the_install(path: str) -> None:
    with pytest.raises(ContractViolation):
        validate(INSTALL_SCHEMA_ID, {**RECORD, "freecadcmd": path})
    validate(INSTALL_SCHEMA_ID, {**RECORD, "freecadcmd": "FreeCAD.app/Contents/Resources/bin/freecadcmd"})


@posix_only
def test_a_freecadcmd_that_links_outside_the_install_is_not_recorded(
    served: Served, host: Host, tmp_path: Path
) -> None:
    name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
    outside = tmp_path / "outside-tool"
    outside.write_text("#!/bin/sh\n")
    (served.directory / name).write_text(
        f'#!/bin/sh\nmkdir -p squashfs-root/usr/bin\nln -s "{outside}" squashfs-root/usr/bin/freecadcmd\n'
    )
    offer = served.offer(name, "appimage")

    with pytest.raises(InstallError, match="link that leaves the install directory"):
        install_freecad(offer, host)

    assert installed_freecads(host) == []
    assert not install_directory(host, "9.9.9").exists()
    assert list(staging_root(host).iterdir()) == []


@posix_only
def test_a_contained_freecadcmd_is_chosen_when_a_nearer_one_links_outside(
    served: Served, host: Host, tmp_path: Path
) -> None:
    name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
    outside = tmp_path / "outside-tool"
    outside.write_text("#!/bin/sh\n")
    (served.directory / name).write_text(
        "#!/bin/sh\nmkdir -p squashfs-root/usr/bin squashfs-root/opt/app/bin\n"
        f'ln -s "{outside}" squashfs-root/usr/bin/freecadcmd\n'
        "echo real > squashfs-root/opt/app/bin/freecadcmd\n"
    )
    install = install_freecad(served.offer(name, "appimage"), host)
    assert install.record.freecadcmd == "squashfs-root/opt/app/bin/freecadcmd"


@posix_only
def test_a_link_inside_the_install_is_allowed_and_one_that_escapes_later_is_not_listed(
    served: Served, host: Host, tmp_path: Path
) -> None:
    install = _installed(served, host)
    inside = install.directory / "bin" / "real"
    inside.write_text("x")
    install.freecadcmd.unlink()
    install.freecadcmd.symlink_to(inside)
    assert [i.directory for i in installed_freecads(host)] == [install.directory]

    outside = tmp_path / "outside-tool"
    outside.write_text("x")
    install.freecadcmd.unlink()
    install.freecadcmd.symlink_to(outside)
    assert installed_freecads(host) == []


@posix_only
def test_an_install_directory_that_is_a_link_out_of_the_cache_is_not_listed(
    served: Served, host: Host, tmp_path: Path
) -> None:
    install = _installed(served, host)
    elsewhere = tmp_path / "elsewhere"
    install.directory.rename(elsewhere)
    install.directory.symlink_to(elsewhere)
    assert installed_freecads(host) == []


@pytest.mark.parametrize("path", ["../../escape", "/bin/sh"])
def test_an_install_record_naming_a_path_outside_the_install_is_not_listed(
    served: Served, host: Host, path: str
) -> None:
    install = _installed(served, host)
    record = json.loads((install.directory / "install.json").read_text())
    (install.directory / "install.json").write_text(json.dumps({**record, "freecadcmd": path}))
    assert installed_freecads(host) == []


@posix_only
def test_a_cache_directory_other_users_can_write_is_refused_and_nothing_is_downloaded(
    served: Served, host: Host
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    host.cache_dir.mkdir(mode=0o700)
    host.cache_dir.chmod(0o777)

    with pytest.raises(UnsafeCacheError, match="writable by group or others"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)

    assert not (host.cache_dir / "freecad").exists()


@posix_only
def test_an_install_in_a_cache_that_became_group_writable_is_not_listed(served: Served, host: Host) -> None:
    _installed(served, host)
    assert len(installed_freecads(host)) == 1
    (host.cache_dir / "freecad").chmod(0o770)
    assert installed_freecads(host) == []
    assert "group or others" in (cache_problem(host) or "")


@posix_only
def test_a_cache_directory_owned_by_someone_else_is_refused(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    host.cache_dir.mkdir(mode=0o700)
    owner = host.cache_dir.stat().st_uid
    monkeypatch.setattr(os, "getuid", lambda: owner + 1)

    assert "owned by another user" in (cache_problem(host) or "")
    with pytest.raises(UnsafeCacheError, match="owned by"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)


@posix_only
def test_the_directories_an_install_creates_are_private(served: Served, host: Host) -> None:
    _installed(served, host)
    for directory in (host.cache_dir, host.cache_dir / "freecad"):
        assert stat.S_IMODE(directory.stat().st_mode) & 0o077 == 0


# Extraction limits: an archive that unpacks to more than the budget leaves no install and no receipt.


def _nothing_left(host: Host, offer: Offer) -> None:
    assert installed_freecads(host) == []
    assert not install_directory(host, "9.9.9").exists()
    assert list(staging_root(host).iterdir()) == []


def test_a_zip_that_unpacks_to_more_bytes_than_the_budget_is_refused(served: Served, host: Host) -> None:
    # 3 MB of zeros is a few kilobytes in the zip, so the download is small and the expansion is not.
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", "big.bin": "\0" * 3_000_000}, compress=True)
    offer = served.offer(name, "zip", "windows-x86_64")
    assert (served.directory / name).stat().st_size < 100_000

    with pytest.raises(InstallError, match="more than 1000000 bytes"):
        install_freecad(offer, host, budget=UnpackBudget(max_bytes=1_000_000))

    _nothing_left(host, offer)


def test_a_zip_with_more_entries_than_the_budget_is_refused_before_any_is_written(
    served: Served, host: Host
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", **{f"files/{i}": "" for i in range(40)}})
    offer = served.offer(name, "zip", "windows-x86_64")

    with pytest.raises(InstallError, match="more than 10 entries"):
        install_freecad(offer, host, budget=UnpackBudget(max_entries=10))

    _nothing_left(host, offer)


def test_a_zip_member_larger_than_its_header_says_is_stopped_while_it_is_written(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", "big.bin": "\0" * 3_000_000}, compress=True)
    offer = served.offer(name, "zip", "windows-x86_64")
    # The listing check sees only what the headers declare; skip it, as a lying header would.
    monkeypatch.setattr(unpack_module, "_check_zip_listing", lambda *_: None)

    with pytest.raises(InstallError, match="more than 1000000 bytes"):
        install_freecad(offer, host, budget=UnpackBudget(max_bytes=1_000_000))

    _nothing_left(host, offer)


@posix_only
@pytest.mark.parametrize(
    ("write", "budget", "message"),
    [
        ("head -c 3000000 /dev/zero > squashfs-root/big", UnpackBudget(max_bytes=1_000_000), "1000000 bytes"),
        ('for i in $(seq 40); do : > "squashfs-root/f$i"; done', UnpackBudget(max_entries=10), "10 entries"),
    ],
)
def test_a_tool_that_writes_past_the_budget_is_killed_and_leaves_no_install(
    served: Served, host: Host, write: str, budget: UnpackBudget, message: str
) -> None:
    name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
    (served.directory / name).write_text(f"#!/bin/sh\nmkdir -p squashfs-root/usr/bin\n{write}\nsleep 60\n")
    offer = served.offer(name, "appimage")
    fast = replace(budget, poll_seconds=0.05)

    started = time.monotonic()
    with pytest.raises(InstallError, match=message):
        install_freecad(offer, host, budget=fast)

    assert time.monotonic() - started < 30, "the tool was left to run to its end"
    _nothing_left(host, offer)


@needs_7z_tool
def test_a_7z_that_unpacks_past_the_budget_is_refused(served: Served, host: Host, tmp_path: Path) -> None:
    source = tmp_path / "7z-source"
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "FreeCADCmd.exe").write_text("exe")
    (source / "big.bin").write_bytes(b"\0" * 3_000_000)
    name = "FreeCAD_9.9.9-Windows-x86_64.7z"
    subprocess.run(["tar", "-a", "-cf", str(served.directory / name), "-C", str(source), "."], check=True)
    offer = served.offer(name, "7z", "windows-x86_64")

    with pytest.raises(InstallError, match="more than 1000000 bytes"):
        install_freecad(offer, host, budget=UnpackBudget(max_bytes=1_000_000, poll_seconds=0.05))

    _nothing_left(host, offer)


class _Truncated(http.server.BaseHTTPRequestHandler):
    """Promises a megabyte, sends a kilobyte and closes the connection."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        self.wfile.write(b"x" * 1000)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


def test_a_transfer_that_ends_early_is_an_install_error_and_leaves_nothing(host: Host) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Truncated)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        asset = FreecadPlatform.model_validate(
            {
                "name": "windows-x86_64",
                "kind": "zip",
                "url": f"http://127.0.0.1:{server.server_address[1]}/FreeCAD.zip",
                "sha256": "0" * 64,
            }
        )
        version = FreecadVersion.model_validate(
            {
                "version": "9.9.9",
                "status": "supported",
                "release_url": "https://example.com/9.9.9",
                "platforms": [asset.model_dump(mode="json")],
            }
        )
        with pytest.raises(InstallError, match="ended after 1000 of 1000000 bytes"):
            install_freecad(Offer(version, asset), host)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert installed_freecads(host) == []
    assert list(staging_root(host).iterdir()) == []


# Entries include implicit directories; tool output is capped; an extractor needs the disk space first.

DEEP = "a/b/c/d/e/f/g/file.txt"


def test_a_zip_counts_the_parent_directories_its_files_need_as_entries(served: Served, host: Host) -> None:
    # One header, eight entries: the file and its seven directories.
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", DEEP: "x"})
    offer = served.offer(name, "zip", "windows-x86_64")

    with pytest.raises(InstallError, match="more than 5 entries"):
        install_freecad(offer, host, budget=UnpackBudget(max_entries=5))

    _nothing_left(host, offer)


def test_a_zip_counts_the_parent_directories_as_they_are_created_too(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", DEEP: "x"})
    offer = served.offer(name, "zip", "windows-x86_64")
    monkeypatch.setattr(unpack_module, "_check_zip_listing", lambda *_: None)

    with pytest.raises(InstallError, match="more than 5 entries"):
        install_freecad(offer, host, budget=UnpackBudget(max_entries=5))

    _nothing_left(host, offer)


def test_a_zip_with_the_entries_inside_the_budget_installs(served: Served, host: Host) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", DEEP: "x"})
    install = install_freecad(
        served.offer(name, "zip", "windows-x86_64"), host, budget=UnpackBudget(max_entries=10)
    )
    assert install.freecadcmd.read_text() == "x"


@pytest.mark.parametrize("member", ["bin/C:/escape.txt", "a/D:evil", "..\\x", "bin\\..\\..\\x"])
def test_a_zip_path_with_a_drive_in_any_component_or_a_parent_step_is_refused(
    served: Served, host: Host, member: str
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x", member: "x"})
    with pytest.raises(InstallError, match="leaves the install directory"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    assert installed_freecads(host) == []


def test_the_tail_of_a_tools_output_is_kept_and_the_rest_dropped() -> None:
    stream = io.BytesIO(b"x" * 5_000_000 + b"the end")
    tail = unpack_module._Tail(stream, 1000)
    text = tail.text()
    assert len(text) == 1000
    assert text.endswith("the end")


@posix_only
def test_a_tool_that_prints_without_end_is_stopped_by_the_budget_and_its_log_stays_small(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
    (served.directory / name).write_text(
        "#!/bin/sh\nmkdir -p squashfs-root\nhead -c 30000000 /dev/zero | tr '\\0' 'y'\necho boom >&2\nexit 3\n"
    )
    offer = served.offer(name, "appimage")
    kept: list[int] = []
    original = unpack_module._Tail.text

    def measure(self: unpack_module._Tail) -> str:
        text = original(self)
        kept.append(len(text))
        return text

    monkeypatch.setattr(unpack_module._Tail, "text", measure)

    with pytest.raises(InstallError, match="status 3.*boom"):
        install_freecad(offer, host, budget=UnpackBudget(max_log_bytes=2000))

    assert kept
    assert max(kept) <= 2000
    _nothing_left(host, offer)


@posix_only
def test_an_extractor_is_not_started_when_the_disk_cannot_hold_the_budget(
    served: Served, host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "ran"
    offer = served.offer(served.fake_appimage(marker), "appimage")
    monkeypatch.setattr(
        unpack_module.shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(100, 50, 50)
    )

    with pytest.raises(InstallError, match="only 50 bytes are free.*up to 1000"):
        install_freecad(offer, host, budget=UnpackBudget(max_bytes=1000))

    assert not marker.exists(), "the extractor was started although the disk was too small"
    _nothing_left(host, offer)


def test_a_zip_needs_no_free_space_check_because_it_counts_what_it_writes(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    monkeypatch.setattr(
        unpack_module.shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(100, 99, 1)
    )
    install_freecad(served.offer(name, "zip", "windows-x86_64"), host, budget=UnpackBudget(max_bytes=1000))


@posix_only
def test_an_archive_with_group_writable_directories_is_installed_private(served: Served, host: Host) -> None:
    name = "FreeCAD_9.9.9-Linux-x86_64.AppImage"
    (served.directory / name).write_text(
        "#!/bin/sh\nmkdir -p squashfs-root/usr/bin\n"
        "echo x > squashfs-root/usr/bin/freecadcmd\n"
        "chmod 777 squashfs-root squashfs-root/usr squashfs-root/usr/bin squashfs-root/usr/bin/freecadcmd\n"
    )
    install = install_freecad(served.offer(name, "appimage"), host)

    assert trusted_freecadcmd(install, host) == install.freecadcmd.resolve()
    for path in (install.directory, install.freecadcmd.parent, install.freecadcmd):
        assert stat.S_IMODE(path.stat().st_mode) & 0o022 == 0, path


@posix_only
@pytest.mark.parametrize("which", ["install", "inner", "file"])
def test_every_directory_down_to_the_executable_is_checked(served: Served, host: Host, which: str) -> None:
    name = served.fake_zip({"inner/bin/FreeCADCmd.exe": "x"})
    install = install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    assert trusted_freecadcmd(install, host) is not None
    target = {
        "install": install.directory,
        "inner": install.directory / "inner",
        "file": install.freecadcmd,
    }[which]
    target.chmod(stat.S_IMODE(target.stat().st_mode) | 0o020)

    assert trusted_freecadcmd(install, host) is None
    assert installed_freecads(host) == []
    assert str(target) in install_problems(host)[0]


# Directories above the cache, and the staging directory, can't be a way to substitute what runs.


@pytest.fixture
def deep_host(tmp_path: Path) -> Host:
    """A host whose cache sits three directories below tmp_path, all of them the user's own."""
    home = tmp_path / "home"
    home.mkdir()
    cache = tmp_path / "a" / "b" / "cache"
    return Host("linux", "x86_64", home, {"BENCHHAND_CACHE_DIR": str(cache)})


@posix_only
@pytest.mark.parametrize("mode", [0o775, 0o757, 0o777])
def test_an_ancestor_of_the_cache_that_others_can_write_is_refused(
    served: Served, deep_host: Host, tmp_path: Path, mode: int
) -> None:
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a").chmod(mode)
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})

    problem = ancestor_problem(deep_host)
    assert problem is not None
    assert str(tmp_path / "a") in problem
    assert "without the sticky bit" in problem
    with pytest.raises(UnsafeCacheError, match="without the sticky bit"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), deep_host)
    assert installed_freecads(deep_host) == []


@posix_only
def test_a_sticky_world_writable_ancestor_like_tmp_is_accepted(
    served: Served, deep_host: Host, tmp_path: Path
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a").chmod(0o1777)
    assert ancestor_problem(deep_host) is None

    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    install = install_freecad(served.offer(name, "zip", "windows-x86_64"), deep_host)
    assert trusted_freecadcmd(install, deep_host) is not None


@posix_only
def test_an_ancestor_owned_by_neither_the_user_nor_root_is_refused(
    deep_host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a" / "b").mkdir(parents=True)
    owner = (tmp_path / "a").stat().st_uid
    assert ancestor_problem(deep_host) is None
    monkeypatch.setattr(os, "getuid", lambda: owner + 1)

    problem = ancestor_problem(deep_host)

    assert problem is not None
    assert "owned by neither you nor root" in problem


@posix_only
def test_ancestors_that_do_not_exist_yet_are_skipped(deep_host: Host) -> None:
    assert not deep_host.cache_dir.parent.exists()
    assert ancestor_problem(deep_host) is None


@posix_only
def test_a_swappable_ancestor_hides_a_finished_install(
    served: Served, deep_host: Host, tmp_path: Path
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    install = install_freecad(served.offer(name, "zip", "windows-x86_64"), deep_host)
    assert [i.directory for i in installed_freecads(deep_host)] == [install.directory]

    (tmp_path / "a").chmod(0o777)

    assert installed_freecads(deep_host) == []
    assert trusted_freecadcmd(install, deep_host) is None


@posix_only
def test_a_missing_staging_directory_is_created_private(host: Host) -> None:
    install_module._private_cache(host)
    staging = install_module.prepare_staging(host)
    assert staging == staging_root(host)
    assert stat.S_IMODE(staging.stat().st_mode) == 0o700


@posix_only
def test_a_staging_directory_that_is_a_symlink_is_refused_and_nothing_is_extracted_through_it(
    served: Served, host: Host, tmp_path: Path
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    (host.cache_dir / "freecad").mkdir(parents=True, mode=0o700)
    staging_root(host).symlink_to(elsewhere)

    with pytest.raises(UnsafeCacheError, match="is a symbolic link"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)

    assert list(elsewhere.iterdir()) == []


@posix_only
@pytest.mark.parametrize("mode", [0o770, 0o707, 0o755, 0o500])
def test_a_staging_directory_that_is_not_mode_0700_is_refused(served: Served, host: Host, mode: int) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    (host.cache_dir / "freecad").mkdir(parents=True, mode=0o700)
    staging_root(host).mkdir(mode=0o700)
    staging_root(host).chmod(mode)

    with pytest.raises(UnsafeCacheError, match="not 0700"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)

    staging_root(host).chmod(0o700)
    assert list(staging_root(host).iterdir()) == []


@posix_only
def test_a_staging_directory_owned_by_another_user_is_refused(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    (host.cache_dir / "freecad").mkdir(parents=True, mode=0o700)
    staging_root(host).mkdir(mode=0o700)
    real = install_module._lstat

    def lstat(path: Path) -> os.stat_result:
        info = real(path)
        if path == staging_root(host):
            fields = list(info)
            fields[stat.ST_UID] = info.st_uid + 1
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(install_module, "_lstat", lstat)

    with pytest.raises(UnsafeCacheError, match="owned by another user"):
        install_freecad(served.offer(name, "zip", "windows-x86_64"), host)


@posix_only
def test_a_staging_directory_resolving_outside_the_cache_is_refused(host: Host, tmp_path: Path) -> None:
    # <cache>/freecad is a link out of the cache, so <cache>/freecad/.staging is a real directory elsewhere.
    outside = tmp_path / "outside"
    (outside / ".staging").mkdir(parents=True, mode=0o700)
    host.cache_dir.mkdir(mode=0o700)
    (host.cache_dir / "freecad").symlink_to(outside)

    with pytest.raises(UnsafeCacheError, match="outside the cache directory"):
        install_module.prepare_staging(host)


@posix_only
def test_each_install_gets_its_own_temporary_directory_inside_staging(
    served: Served, host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Path] = []
    real = install_module.tempfile.mkdtemp

    def record(*args: Any, **kwargs: Any) -> str:
        path = real(*args, **kwargs)
        made.append(Path(path))
        return path

    monkeypatch.setattr(install_module.tempfile, "mkdtemp", record)
    name = served.fake_zip({"bin/FreeCADCmd.exe": "x"})
    install_freecad(served.offer(name, "zip", "windows-x86_64"), host)
    install_freecad(served.offer(name, "zip", "windows-x86_64"), host)

    assert len(made) == 2
    assert made[0] != made[1]
    assert all(path.parent == staging_root(host) for path in made)
