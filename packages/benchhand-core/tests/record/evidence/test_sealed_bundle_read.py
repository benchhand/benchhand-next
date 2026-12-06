# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A relied-on bundle is read no-follow, and every way its read fails is a typed refusal (spec 007 FR-039,
spec 003 FR-063; PR #218 round 3).

A bundle a ledger entry cites, or a finding disposition's producer bundle, is opened through storage.paths:
its manifest and each payload it lists one part at a time without following a link. A link is refused before
its target is opened, an unreadable payload refuses both digests with a finding rather than an exception, and a
payload whose bytes differ from the manifest gives evidence.hash_mismatch. No finding quotes a host path, a
payload name or OS error text.
"""

from __future__ import annotations

import builtins
import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record.evidence.built import DigestRefusal

from .conftest import WritePacket, seal, sha256, write_yaml
from .test_evidence import READBACK, ledger_entry, packet, write_ledger
from .test_inventory_completeness import _assert_refused, _both

BUNDLE = "hw/captures/v1/bench"
PAYLOAD = "placeholder payload\n"


def _disposition(root: Path, manifest_sha: str) -> None:
    producer = {"bundle": BUNDLE, "manifest_sha256": manifest_sha}
    disposition = {
        "finding": "sample_finding",
        "producer": producer,
        "status": "open",
        "reason": "Kept open.",
    }
    write_yaml(root / "design/manufacturing/findings.yaml", {"dispositions": [disposition]})


def _citation(root: Path, manifest_sha: str) -> None:
    version_sha = sha256(root / "hw/versions/v1/manifest.json")
    write_ledger(
        root, ledger_entry(root, version_sha, bundle={"path": BUNDLE, "manifest_sha256": manifest_sha})
    )


RELY: dict[str, Callable[[Path, str], None]] = {"disposition": _disposition, "citation": _citation}


@pytest.fixture(params=sorted(RELY))
def relied_on(
    request: pytest.FixtureRequest, built: tuple[Path, str], write_packet: WritePacket
) -> tuple[Path, Path]:
    """(the project root, the relied-on bundle folder): one sealed payload, relied on by a finding disposition
    or by a ledger citation, beside one sealed, bound packet that counts."""
    root, version_sha = built
    write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    producer = root / BUNDLE
    producer.mkdir(parents=True)
    (producer / "report.txt").write_text(PAYLOAD, encoding="utf-8")
    RELY[request.param](root, seal(producer))
    return root, producer


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> set[tuple[int, int]]:
    """The (device, inode) of every file or folder opened through os.open or io.open while the test runs."""
    seen: set[tuple[int, int]] = set()
    real_os_open, real_io_open = os.open, io.open

    def note(fd: int) -> None:
        found = os.fstat(fd)
        seen.add((found.st_dev, found.st_ino))

    def os_open(*args: Any, **kwargs: Any) -> int:
        fd = real_os_open(*args, **kwargs)
        note(fd)
        return fd

    def io_open(*args: Any, **kwargs: Any) -> Any:
        stream = real_io_open(*args, **kwargs)
        note(stream.fileno())
        return stream

    monkeypatch.setattr(os, "open", os_open)
    monkeypatch.setattr(io, "open", io_open)
    monkeypatch.setattr(builtins, "open", io_open)
    return seen


def _identity(path: Path) -> tuple[int, int]:
    found = path.stat()
    return found.st_dev, found.st_ino


def _shown(result: dict[str, Any], built: Any) -> str:
    return json.dumps([result, [finding.model_dump(mode="json") for finding in built.packet_findings]])


def test_a_relied_on_bundle_that_verifies_forms_the_same_digest_on_both_paths(
    relied_on: tuple[Path, Path],
) -> None:
    built, result, digest = _both(relied_on[0])
    assert built.digest_refusals == ()
    assert result["acceptance"]["status"] == "formed"
    assert result["acceptance"]["evidence_sha256"] == digest.digest


@pytest.mark.parametrize("linked", ["manifest.json", "report.txt"])
def test_a_link_in_a_relied_on_bundle_is_refused_before_its_target_is_opened(
    relied_on: tuple[Path, Path],
    tmp_path_factory: pytest.TempPathFactory,
    opened: set[tuple[int, int]],
    linked: str,
) -> None:
    """The link points outside the project at a file holding the very bytes it replaced, so following it
    would verify: only the no-follow open refuses it, and the target is never opened."""
    root, producer = relied_on
    sentinel = tmp_path_factory.mktemp("outside") / "target"
    sentinel.write_bytes((producer / linked).read_bytes())
    (producer / linked).unlink()
    (producer / linked).symlink_to(sentinel)
    target = _identity(sentinel)
    opened.clear()
    built, result, digest = _both(root)
    assert target not in opened
    assert "evidence.not_regular" in {finding.code for finding in built.packet_findings}
    assert str(sentinel.parent) not in _shown(result, built)
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode 000 file")
@pytest.mark.parametrize("unreadable", ["manifest.json", "report.txt"])
def test_an_unreadable_file_refuses_both_paths_with_a_finding(
    relied_on: tuple[Path, Path], unreadable: str
) -> None:
    root, producer = relied_on
    (producer / unreadable).chmod(0)
    try:
        built, result, digest = _both(root)
    finally:
        (producer / unreadable).chmod(0o644)
    [finding] = [finding for finding in built.packet_findings if finding.path == f"{BUNDLE}/manifest.json"]
    assert finding.code == "evidence.bundle_seal"
    shown_file = "its manifest.json" if unreadable == "manifest.json" else "a payload"
    assert finding.message == f"{BUNDLE}: {shown_file} does not read (EACCES)"
    shown = _shown(result, built)
    assert str(root) not in shown
    assert "Permission denied" not in shown
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_payload_that_changed_gives_the_named_hash_mismatch(relied_on: tuple[Path, Path]) -> None:
    root, producer = relied_on
    (producer / "report.txt").write_text("another placeholder\n", encoding="utf-8")
    built, result, digest = _both(root)
    [finding] = [finding for finding in built.packet_findings if finding.path == f"{BUNDLE}/manifest.json"]
    assert finding.code == "evidence.hash_mismatch"
    assert "evidence.hash_mismatch" in {found["code"] for found in result["findings"]}
    assert "report.txt" not in finding.message
    _assert_refused(result, digest, DigestRefusal.UNSEALED)
