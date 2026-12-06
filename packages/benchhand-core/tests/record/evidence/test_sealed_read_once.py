# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Each relied-on bundle and each ledger file is read once by handle, with exact membership (bhn-xbm5).

A faulted bundle supplies no file state, so nothing cited inside it is credited (amendment 1). Ledger names are
compared exactly against their folder's listing, and only a listed absence is optional (amendment 2). Two relied-on
bundles that share a held folder identity are both refused before either is read (amendment 3). A case-blind file
system is simulated at the os layer: an open or stat by a name its folder does not list falls back to a listed name
that differs only in case, as on APFS or HFS+.
"""

from __future__ import annotations

import errno
import importlib
import io
import json
import os
import shutil
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.built import DigestRefusal
from benchhand_core.record.evidence.reader import read_built_version, version_digest
from benchhand_core.record.store import load_record
from benchhand_core.storage.paths import Folder

from . import test_sealed_bundle_read as base
from .conftest import sha256, write_yaml
from .test_evidence import EVIDENCE, READBACK, ledger_entry, statuses, write_ledger
from .test_evidence import TODAY as _TODAY
from .test_inventory_completeness import _assert_refused, _both

BUNDLE, PAYLOAD = base.BUNDLE, base.PAYLOAD
relied_on, opened = base.relied_on, base.opened  # the shared fixtures
FINDINGS = Path("design/manufacturing/findings.yaml")


def _sealed_read() -> Any:
    """The sealed-read module, imported when a test needs its texts or seams, so the amendment tests also run,
    and fail by behaviour, against a reader without it."""
    return importlib.import_module("benchhand_core.record.evidence.sealed_read")


def _both_after(root: Path, arm: Callable[[], None]) -> tuple[Any, dict[str, Any], Any]:
    """`_both`, with `arm` run after the record is loaded and before each reader reads, so the record holds what
    was on disk and only the readers see the change."""
    record = load_record(root)
    arm()
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    result = assess(record, built, _TODAY).model_dump(mode="json", by_alias=True, exclude_none=True)
    arm()
    return built, result, version_digest(root, record, "v1")


def _each(root: Path, tmp_path: Path, arm: Callable[[Path], Callable[[], None]]) -> tuple[Any, dict, Any]:
    """The assessment and version_digest, each on its own fresh copy of the project with its own one-shot
    injection, so an injection the first reader uses up never leaves the second reading a file as absent."""
    first, second = tmp_path / "first", tmp_path / "second"
    shutil.copytree(root, first, symlinks=True)
    shutil.copytree(root, second, symlinks=True)
    record = load_record(first)
    disarm = arm(first)
    built = read_built_version(first, record, "v1", shipped_guidelines=None)
    disarm()
    result = assess(record, built, _TODAY).model_dump(mode="json", by_alias=True, exclude_none=True)
    record = load_record(second)
    disarm = arm(second)
    digest = version_digest(second, record, "v1")
    disarm()
    return built, result, digest


@pytest.fixture
def case_blind(monkeypatch: pytest.MonkeyPatch) -> None:
    """An os.open or os.stat relative to a folder handle, by a name the folder does not list, opens the listed
    name that differs only in case: a case-insensitive, case-preserving file system."""
    real_open, real_stat, real_scandir = os.open, os.stat, os.scandir

    def stored(name: Any, dir_fd: int | None) -> Any:
        if dir_fd is None or not isinstance(name, str) or "/" in name:
            return name
        with real_scandir(dir_fd) as listing:
            names = [entry.name for entry in listing]
        if name in names:
            return name
        return next((found for found in names if found.casefold() == name.casefold()), name)

    def blind_open(name: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        return real_open(stored(name, dir_fd), flags, mode, dir_fd=dir_fd)

    def blind_stat(name: Any, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> Any:
        return real_stat(stored(name, dir_fd), dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "open", blind_open)
    monkeypatch.setattr(os, "stat", blind_stat)


@pytest.fixture
def folder_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every name passed to Folder.open while the test runs."""
    names: list[str] = []
    real = Folder.open

    def spy(self: Folder, name: str) -> Any:
        names.append(name)
        return real(self, name)

    monkeypatch.setattr(Folder, "open", spy)
    return names


def _messages(built: Any, path: str) -> list[str]:
    return [finding.message for finding in built.packet_findings if finding.path == path]


def _manifest(directory: Path, files: dict[str, str]) -> str:
    (directory / "manifest.json").write_text(json.dumps({"files": files}, sort_keys=True), encoding="utf-8")
    return sha256(directory / "manifest.json")


def _cite_with(root: Path, **fields: Any) -> None:
    version_sha = sha256(root / "hw/versions/v1/manifest.json")
    write_ledger(root, ledger_entry(root, version_sha, **fields))


def _dispose(root: Path, bundle: str, manifest_sha: str) -> None:
    producer = {"bundle": bundle, "manifest_sha256": manifest_sha}
    disposition = {
        "finding": "sample_finding",
        "producer": producer,
        "status": "open",
        "reason": "Kept open.",
    }
    write_yaml(root / FINDINGS, {"dispositions": [disposition]})


# --- amendment 1: a faulted bundle supplies nothing ---------------------------------------------------------


def test_an_artifact_in_a_bundle_that_fails_its_seal_is_withheld_and_credits_nothing(
    built: tuple[Path, str],
) -> None:
    """A finding disposition relies on the bundle, and a ledger entry cites only an artifact inside it, with the
    artifact's true sha256. An unlisted file fails the bundle's seal: the artifact's bytes are withheld, so the
    entry is stale and credits nothing, and both digests refuse."""
    root, _ = built
    producer = root / BUNDLE
    producer.mkdir(parents=True)
    (producer / "report.txt").write_text(PAYLOAD, encoding="utf-8")
    _dispose(root, BUNDLE, _manifest(producer, {"report.txt": sha256(producer / "report.txt")}))
    artifact = {"path": f"{BUNDLE}/report.txt", "sha256": sha256(producer / "report.txt")}
    _cite_with(root, artifacts=[artifact])
    assert (
        statuses(_both(root)[1])[READBACK]["result"] == "pass"
    )  # baseline: the entry credits while it verifies
    (producer / "unlisted.txt").write_text("not sealed\n", encoding="utf-8")
    built_version, result, digest = _both(root)
    assert built_version.files[f"{BUNDLE}/report.txt"].sha256 is None
    assert statuses(result)[READBACK]["result"] != "pass"
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


# --- amendment 2: ledger names are exact ------------------------------------------------------------------


def test_a_ledger_file_listed_then_gone_refuses_both_digests(built: tuple[Path, str], tmp_path: Path) -> None:
    """evidence.yaml is present when the record loads and when its folder is listed, and unlinked right before
    its open: it changed while it was read, never a file that was absent from the start."""
    root, _ = built
    _cite_with(root)

    def arm(project: Path) -> Callable[[], None]:
        real_os_open, real_io_open = os.open, io.open
        state = {"armed": True}
        target = project / EVIDENCE

        def gone(name: Any) -> None:
            if state["armed"] and os.fspath(name).endswith("evidence.yaml") and target.exists():
                state["armed"] = False
                target.unlink()

        def os_open(name: Any, *args: Any, **kwargs: Any) -> int:
            gone(name)
            return real_os_open(name, *args, **kwargs)

        def io_open(name: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(name, (str, os.PathLike)):
                gone(name)
            return real_io_open(name, *args, **kwargs)

        patch = pytest.MonkeyPatch()
        patch.setattr(os, "open", os_open)
        patch.setattr(io, "open", io_open)
        patch.setattr("builtins.open", io_open)
        return patch.undo

    built_version, result, digest = _each(root, tmp_path, arm)
    assert _messages(built_version, str(EVIDENCE)) == [
        f"{EVIDENCE}: it changed or went away while it was read"
    ]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


@pytest.mark.parametrize("ledger", [EVIDENCE, FINDINGS], ids=["evidence", "findings"])
def test_a_ledger_file_stored_under_a_case_variant_name_is_refused_never_absent(
    relied_on: tuple[Path, Path], ledger: Path
) -> None:
    """The record loaded the ledger (as a case-blind file system would through its expected name); the folder
    lists it only as EVIDENCE.yaml or FINDINGS.yaml. It is a named finding and UNSEALED on both paths, and no
    credit stands on it."""
    root, _ = relied_on
    if not (root / ledger).exists():
        pytest.skip("this arm writes no such ledger")

    def rename() -> None:
        if (root / ledger).exists():
            (root / ledger).rename(root / ledger.parent / ledger.name.upper())

    built_version, result, digest = _both_after(root, rename)
    shown = f"{ledger}: its name differs in case or Unicode form from the ledger file's name"
    assert _messages(built_version, str(ledger)) == [shown]
    assert str(ledger) in built_version.refused_ledgers
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_refused_evidence_ledger_credits_nothing(built: tuple[Path, str]) -> None:
    """Row 2f: with no packet, the ledger entry alone credits the obligation; once evidence.yaml is refused
    (stored under a case variant), no pass derived from it stands."""
    root, _ = built
    _cite_with(root)
    assert statuses(_both(root)[1])[READBACK]["result"] == "pass"

    def rename() -> None:
        if (root / EVIDENCE).exists():
            (root / EVIDENCE).rename(root / EVIDENCE.parent / "EVIDENCE.yaml")

    _built, result, _digest = _both_after(root, rename)
    assert statuses(result)[READBACK]["result"] != "pass"


def test_a_ledger_file_never_written_is_absent_and_the_digest_forms(relied_on: tuple[Path, Path]) -> None:
    """Only a listed absence is optional: with no findings.yaml at all, both digests form and agree."""
    root, _ = relied_on
    if (root / FINDINGS).exists():
        pytest.skip("this arm writes findings.yaml")
    built_version, result, digest = _both(root)
    assert built_version.refused_ledgers == frozenset()
    assert result["acceptance"]["evidence_sha256"] == digest.digest


# --- amendment 3: nesting and aliasing by held-folder identity ----------------------------------------------


def _nested(root: Path) -> tuple[Path, Path]:
    outer = root / BUNDLE
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "report.txt").write_text(PAYLOAD, encoding="utf-8")
    (inner / "x.txt").write_text("inner payload\n", encoding="utf-8")
    inner_sha = _manifest(inner, {"x.txt": sha256(inner / "x.txt")})
    files = {
        "report.txt": sha256(outer / "report.txt"),
        "inner/x.txt": sha256(inner / "x.txt"),
        "inner/manifest.json": inner_sha,
    }
    outer_sha = _manifest(outer, files)
    _cite_with(root, bundle={"path": BUNDLE, "manifest_sha256": outer_sha})
    _dispose(root, f"{BUNDLE}/inner", inner_sha)
    return outer, inner


def test_a_relied_on_bundle_inside_another_refuses_both_before_either_is_read(
    built: tuple[Path, str], opened: set[tuple[int, int]]
) -> None:
    root, _ = built
    outer, inner = _nested(root)
    files = [outer / "report.txt", outer / "manifest.json", inner / "x.txt", inner / "manifest.json"]
    identities = {(path.stat().st_dev, path.stat().st_ino) for path in files}
    opened.clear()
    built_version, result, digest = _both(root)
    assert not identities & opened
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [
        f"{BUNDLE}: it holds another relied-on bundle"
    ]
    assert _messages(built_version, f"{BUNDLE}/inner/manifest.json") == [
        f"{BUNDLE}/inner: it lies inside another relied-on bundle"
    ]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


@pytest.mark.usefixtures("case_blind")
def test_the_same_bundle_folder_relied_on_under_two_names_refuses_both(
    relied_on: tuple[Path, Path],
) -> None:
    """On a case-blind file system, hw/captures/v1/BENCH is the folder hw/captures/v1/bench: a disposition and a
    citation that name it both ways are both refused, by folder identity, not by their spelling."""
    root, producer = relied_on
    alias = BUNDLE.upper().replace("HW/", "hw/")
    manifest_sha = sha256(producer / "manifest.json")
    _dispose(root, alias, manifest_sha)
    _cite_with(root, bundle={"path": BUNDLE, "manifest_sha256": manifest_sha})
    built_version, result, digest = _both(root)
    alias_text = "it is the folder of another relied-on bundle, under another name"
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [f"{BUNDLE}: {alias_text}"]
    assert _messages(built_version, f"{alias}/manifest.json") == [f"{alias}: {alias_text}"]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


@pytest.mark.usefixtures("case_blind")
def test_a_case_alias_nested_in_a_relied_on_bundle_refuses_both(
    built: tuple[Path, str],
) -> None:
    """bench and BENCH/inner: no lexical check sees the nesting; the held folder identities do."""
    root, _ = built
    _outer, inner = _nested(root)
    alias = f"{BUNDLE.upper().replace('HW/', 'hw/')}/inner"
    _dispose(root, alias, sha256(inner / "manifest.json"))
    built_version, result, digest = _both(root)
    assert _messages(built_version, f"{alias}/manifest.json") == [
        f"{alias}: it lies inside another relied-on bundle"
    ]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


# --- design rows: membership, Unicode form, stability -------------------------------------------------------


@pytest.mark.usefixtures("case_blind")
def test_a_case_alias_key_is_missing_and_never_opened(
    relied_on: tuple[Path, Path], folder_opens: list[str]
) -> None:
    """Row 1: the manifest lists report.txt and REPORT.txt, which a case-blind system opens as one file."""
    root, producer = relied_on
    sha = sha256(producer / "report.txt")
    manifest_sha = _manifest(producer, {"report.txt": sha, "REPORT.txt": sha})
    _cite_with(root, bundle={"path": BUNDLE, "manifest_sha256": manifest_sha})
    if (root / FINDINGS).exists():
        _dispose(root, BUNDLE, manifest_sha)
    folder_opens.clear()
    built_version, result, digest = _both(root)
    assert "REPORT.txt" not in folder_opens
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [f"{BUNDLE}: a payload is missing"]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_payload_whose_unicode_form_changed_on_disk_is_refused_with_its_cause(
    relied_on: tuple[Path, Path],
) -> None:
    """Row 1u: the manifest key is NFC, the file is stored NFD (as HFS+ stores it). The refusal names the cause
    and quotes neither form of the name."""
    root, producer = relied_on
    composed = unicodedata.normalize("NFC", "\u00e9t\u00e9.txt")
    decomposed = unicodedata.normalize("NFD", composed)
    (producer / decomposed).write_text("accented\n", encoding="utf-8")
    files = {"report.txt": sha256(producer / "report.txt"), composed: sha256(producer / decomposed)}
    manifest_sha = _manifest(producer, files)
    _cite_with(root, bundle={"path": BUNDLE, "manifest_sha256": manifest_sha})
    if (root / FINDINGS).exists():
        _dispose(root, BUNDLE, manifest_sha)
    built_version, result, digest = _both(root)
    [message] = _messages(built_version, f"{BUNDLE}/manifest.json")
    assert message == f"{BUNDLE}: {_sealed_read().UNICODE_FORM}"
    assert composed not in message and decomposed not in message and ".txt" not in message
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_payload_renamed_away_and_back_between_listing_and_open_is_read_changed(
    relied_on: tuple[Path, Path], tmp_path: Path
) -> None:
    """Row 1r: same inode, same bytes; only the folder's own change shows it."""

    def arm(project: Path) -> Callable[[], None]:
        folder = project / BUNDLE
        os.utime(folder, ns=(1_000_000_000, 1_000_000_000))
        real = Folder.open
        state = {"armed": True}

        def wrapped(self: Folder, name: str) -> Any:
            if state["armed"] and name == "report.txt":
                state["armed"] = False
                (folder / "report.txt").rename(folder / "x")
                (folder / "x").rename(folder / "report.txt")
            return real(self, name)

        patch = pytest.MonkeyPatch()
        patch.setattr(Folder, "open", wrapped)
        return patch.undo

    built_version, result, digest = _each(relied_on[0], tmp_path, arm)
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [f"{BUNDLE}: {_sealed_read().MOVED}"]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def _chunk_arm(change: Callable[[Path, list[bytes]], list[bytes]]) -> Callable[[Path], Callable[[], None]]:
    def arm(project: Path) -> Callable[[], None]:
        real = _sealed_read()._chunks
        state = {"armed": True}

        def chunks(stream: Any) -> Iterator[bytes]:
            found = list(real(stream))
            if (
                state["armed"]
                and os.path.basename(os.readlink(f"/proc/self/fd/{stream.fileno()}")) == "report.txt"
            ):
                state["armed"] = False
                found = change(project / BUNDLE / "report.txt", found)
            yield from found

        patch = pytest.MonkeyPatch()
        patch.setattr(_sealed_read(), "_chunks", chunks)
        return patch.undo

    return arm


def _touch_mtime(path: Path, found: list[bytes]) -> list[bytes]:
    found_stat = path.stat()
    os.utime(path, ns=(found_stat.st_atime_ns, found_stat.st_mtime_ns + 5_000_000_000))
    return found


def _short(path: Path, found: list[bytes]) -> list[bytes]:
    return [found[0][:-1]]


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="names the read file through /proc")
@pytest.mark.parametrize("change", [_touch_mtime, _short], ids=["mtime-only", "count-short"])
def test_a_payload_that_changes_during_its_read_is_read_changed(
    relied_on: tuple[Path, Path], tmp_path: Path, change: Callable[[Path, list[bytes]], list[bytes]]
) -> None:
    """Rows 2d-m and 2d-c: the file's mtime alone moves between its two fstats (its size and bytes unchanged), or
    the bytes read fall short of its size with its metadata unchanged."""
    built_version, result, digest = _each(relied_on[0], tmp_path, _chunk_arm(change))
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [
        f"{BUNDLE}: a payload changed or went away while it was read"
    ]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


# --- row 3: an unsearchable bundle is never probed by path -------------------------------------------------


def _unlink_arm(*, after_open: bool) -> Callable[[Path], Callable[[], None]]:
    """report.txt unlinked once, right before its open (listed, then gone) or right after it (gone during its
    read)."""

    def arm(project: Path) -> Callable[[], None]:
        real = Folder.open
        state = {"armed": True}
        target = project / BUNDLE / "report.txt"

        def wrapped(self: Folder, name: str) -> Any:
            fire = state["armed"] and name == "report.txt"
            if fire and not after_open:
                state["armed"] = False
                target.unlink()
            found = real(self, name)
            if fire and after_open:
                state["armed"] = False
                target.unlink()
            return found

        patch = pytest.MonkeyPatch()
        patch.setattr(Folder, "open", wrapped)
        return patch.undo

    return arm


@pytest.mark.parametrize("after_open", [False, True], ids=["before-open", "during-read"])
def test_a_payload_gone_after_its_listing_is_read_changed_never_missing(
    relied_on: tuple[Path, Path], tmp_path: Path, after_open: bool
) -> None:
    """Rows 2b and 2c: a payload the listing showed is unlinked before its open, or during its read (same bytes,
    no links left): it changed while it was read, not a payload that is missing."""
    built_version, result, digest = _each(relied_on[0], tmp_path, _unlink_arm(after_open=after_open))
    [message] = _messages(built_version, f"{BUNDLE}/manifest.json")
    # the unlink also changes the folder, so its own refusal may follow
    assert message.startswith(f"{BUNDLE}: a payload changed or went away while it was read")
    assert "is missing" not in message
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


# --- row 3: an unsearchable bundle is never probed by path -------------------------------------------------


def test_an_unsearchable_bundle_is_a_typed_fault_and_nothing_in_it_is_probed(
    relied_on: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """EACCES on the bundle folder's open. A cited artifact inside it (structured and in prose) is never probed
    by path: not by file_state, Path.resolve or Path.exists."""
    root, producer = relied_on
    from benchhand_core.record.evidence import path_judge, reader

    artifact = {"path": f"{BUNDLE}/report.txt", "sha256": sha256(producer / "report.txt")}
    manifest_sha = sha256(producer / "manifest.json")
    _cite_with(
        root,
        bundle={"path": BUNDLE, "manifest_sha256": manifest_sha},
        artifacts=[artifact],
        method=f"TST readback, see {BUNDLE}/report.txt",
    )
    record = load_record(root)
    probed: list[str] = []
    real_state, real_resolve, real_exists = reader.file_state, Path.resolve, Path.exists
    real_open = os.open

    def file_state(project: Path, path: str) -> Any:
        probed.append(path)
        return real_state(project, path)

    def resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
        probed.append(os.fspath(self))
        return real_resolve(self, *args, **kwargs)

    def exists(self: Path, *args: Any, **kwargs: Any) -> bool:
        probed.append(os.fspath(self))
        return real_exists(self, *args, **kwargs)

    def os_open(name: Any, *args: Any, **kwargs: Any) -> int:
        if name == "bench" and kwargs.get("dir_fd") is not None:
            raise PermissionError(errno.EACCES, "denied")
        return real_open(name, *args, **kwargs)

    monkeypatch.setattr(reader, "file_state", file_state)
    monkeypatch.setattr(path_judge.Path, "resolve", resolve)
    monkeypatch.setattr(path_judge.Path, "exists", exists)
    monkeypatch.setattr(os, "open", os_open)
    built_version = read_built_version(root, record, "v1", shipped_guidelines=None)
    digest = version_digest(root, record, "v1")
    result = assess(record, built_version, _TODAY).model_dump(mode="json", by_alias=True, exclude_none=True)
    assert not [path for path in probed if "captures/v1/bench" in path]
    assert _messages(built_version, f"{BUNDLE}/manifest.json") == [f"{BUNDLE}: it does not read (EACCES)"]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)
