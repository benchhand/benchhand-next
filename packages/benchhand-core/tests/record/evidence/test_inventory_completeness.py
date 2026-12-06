# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The acceptance inventory is complete or no digest forms (spec 007 FR-026, FR-039; PR #218 round 2).

Every way the reader refuses a check bundle (PacketRefusal, enumerated from the code) leaves the inventory
incomplete: the assessment refuses acceptance with no evidence_sha256, and version_digest refuses as well,
through the one completeness check (inventory_refusal) both apply. A name that is no project path, a lone
surrogate from a non-UTF-8 POSIX name included, is refused at a fixed location and never rendered.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.built import DigestRefusal, PacketRefusal, inventory_refusal
from benchhand_core.record.evidence.reader import read_built_version, version_digest
from benchhand_core.record.store import load_record

from .conftest import WritePacket, seal, write_yaml
from .test_evidence import READBACK, packet

TODAY = date(2026, 6, 1)
SURROGATE = os.fsdecode(b"ca\xffd")  # a POSIX name that is no UTF-8: a lone surrogate once decoded

Scenario = Callable[[Path, str, WritePacket], None]


def _checks_folder(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    folder = root / "hw/checks/v1"
    shutil.rmtree(folder)
    folder.write_text("no directory\n", encoding="utf-8")


def _unsafe_name(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "ca\\d", packet(root, {READBACK: "pass"}), version_sha)


def _unsealed(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "other", packet(root, {READBACK: "pass"}), "0" * 64)


def _unread(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "other", {}, version_sha)


def _invalid(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "other", packet(root, {READBACK: "pass"}, schema_version=7), version_sha)


def _unupgradable(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "other", packet(root, {READBACK: "pass"}, record_version=2, producer=7), version_sha)


SCENARIOS: dict[PacketRefusal, Scenario] = {
    PacketRefusal.CHECKS_FOLDER: _checks_folder,
    PacketRefusal.UNSAFE_NAME: _unsafe_name,
    PacketRefusal.UNSEALED: _unsealed,
    PacketRefusal.UNREAD: _unread,
    PacketRefusal.INVALID: _invalid,
    PacketRefusal.UNUPGRADABLE: _unupgradable,
}


def _both(root: Path) -> tuple[Any, dict[str, Any], Any]:
    """(the BuiltVersion read, the assessment, version_digest) of v1 for the project at `root`."""
    record = load_record(root)
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    result = assess(record, built, TODAY).model_dump(mode="json", by_alias=True, exclude_none=True)
    return built, result, version_digest(root, record, "v1")


def _assert_refused(result: dict[str, Any], digest: Any, refusal: DigestRefusal) -> None:
    assert result["acceptance"]["status"] == "refused"
    assert "evidence_sha256" not in result["acceptance"]
    assert "inventory" not in result["acceptance"]
    assert digest.digest is None
    assert digest.refusal == refusal


@pytest.fixture
def good(built: tuple[Path, str], write_packet: WritePacket) -> tuple[Path, str]:
    """The built lamp arm with one sealed, bound packet that counts: acceptance forms over it."""
    root, version_sha = built
    write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    return root, version_sha


def test_a_complete_inventory_forms_the_same_digest_on_both_paths(good: tuple[Path, str]) -> None:
    built, result, digest = _both(good[0])
    assert built.digest_refusals == ()
    assert result["acceptance"]["status"] == "formed"
    assert digest.refusal is None
    assert result["acceptance"]["evidence_sha256"] == digest.digest


def test_every_packet_refusal_has_a_scenario() -> None:
    """A new way to refuse a bundle fails here until a scenario below proves it refuses both digests."""
    assert set(SCENARIOS) == set(PacketRefusal)


@pytest.mark.parametrize("refusal", list(PacketRefusal), ids=str)
def test_every_packet_refusal_refuses_both_digests(
    good: tuple[Path, str], write_packet: WritePacket, refusal: PacketRefusal
) -> None:
    root, version_sha = good
    SCENARIOS[refusal](root, version_sha, write_packet)
    built, result, digest = _both(root)
    assert refusal.code in {finding.code for finding in built.packet_findings}
    # every packet finding the reader gives is a registry refusal, and refuses the digest
    assert {finding.code for finding in built.packet_findings} <= {member.code for member in PacketRefusal}
    assert refusal.refusal in built.digest_refusals
    _assert_refused(result, digest, refusal.refusal)


@pytest.mark.parametrize("refusal", list(DigestRefusal), ids=str)
def test_the_completeness_check_refuses_on_every_digest_refusal(refusal: DigestRefusal) -> None:
    assert inventory_refusal([refusal]) is not None
    assert inventory_refusal([DigestRefusal.UNSEALED, refusal]) is not None
    assert inventory_refusal([]) is None


def test_a_dangling_checks_link_refuses_both_digests(good: tuple[Path, str]) -> None:
    """hw/checks as a dangling link reads as holding no packets unless it is refused."""
    root, _ = good
    shutil.rmtree(root / "hw/checks")
    (root / "hw/checks").symlink_to(root / "nowhere")
    built, result, digest = _both(root)
    assert [finding.path for finding in built.packet_findings] == ["hw/checks/v1/result.json"]
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_disposition_bundle_that_fails_its_seal_refuses_both_digests(good: tuple[Path, str]) -> None:
    """A finding disposition's producer bundle outside the version's checks: the inventory holds only its
    manifest, so a payload changed under an unchanged manifest must refuse the assessment's digest too."""
    root, _ = good
    producer = root / "hw/checks/v0/old"
    producer.mkdir(parents=True)
    (producer / "report.txt").write_text("old report\n", encoding="utf-8")
    bundle = {"bundle": "hw/checks/v0/old", "manifest_sha256": seal(producer)}
    disposition = {"finding": "late_finding", "producer": bundle, "status": "open", "reason": "Kept open."}
    write_yaml(root / "design/manufacturing/findings.yaml", {"dispositions": [disposition]})
    _, result, digest = _both(root)
    assert result["acceptance"]["evidence_sha256"] == digest.digest
    (producer / "report.txt").write_text("another report\n", encoding="utf-8")
    _, result, digest = _both(root)
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def _surrogate_bundle(root: Path, version_sha: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sealed, bound bundle whose folder name is a lone surrogate. Where the file system refuses such a
    name, the listing seam yields it instead."""
    checks = root / "hw/checks/v1"
    data = json.dumps(packet(root, {READBACK: "pass"}), indent=1)
    try:
        bundle = checks / SURROGATE
        bundle.mkdir()
    except (OSError, UnicodeEncodeError):
        listing = Path.iterdir

        def iterdir(self: Path) -> Any:
            yield from listing(self)
            if self == checks:
                yield checks / SURROGATE

        monkeypatch.setattr(Path, "iterdir", iterdir)
        return
    (bundle / "result.json").write_text(data, encoding="utf-8")
    seal(bundle, version_manifest_sha256=version_sha)


def test_a_bundle_name_that_is_no_utf8_is_refused_never_rendered(
    good: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, version_sha = good
    _surrogate_bundle(root, version_sha, monkeypatch)
    built, result, digest = _both(root)
    [finding] = built.packet_findings
    assert finding.path == "hw/checks/v1/result.json"
    assert SURROGATE not in json.dumps(result, ensure_ascii=False)
    _assert_refused(result, digest, DigestRefusal.UNSEALED)


def test_a_file_name_that_is_no_utf8_inside_a_bundle_is_refused_never_rendered(
    good: tuple[Path, str],
) -> None:
    root, _ = good
    try:
        (root / "hw/checks/v1/cad" / SURROGATE).write_text("x\n", encoding="utf-8")
    except (OSError, UnicodeEncodeError):
        pytest.skip("the file system refuses a name that is no UTF-8")
    built, result, digest = _both(root)
    [finding] = built.packet_findings
    assert finding.path == "hw/checks/v1/cad/result.json"
    assert "no project path" in finding.message
    assert SURROGATE not in json.dumps(result, ensure_ascii=False)
    _assert_refused(result, digest, DigestRefusal.UNSEALED)
