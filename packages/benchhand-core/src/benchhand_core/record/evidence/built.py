# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What the evidence rules read about a built version, beside the record: the evidence service's only inputs.

The reader (benchhand_core.record.evidence.reader) forms a BuiltVersion from the files of hw/versions/<V>/,
hw/checks/<V>/ and the files the record cites. Phase 2's snapshot service can replace that reader; the rules
read only these types.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from benchhand_core.record.evidence.guidelines import GuidelineCatalog
from benchhand_core.record.evidence.paths import PathQuery, Verdict
from benchhand_core.record.finding import Finding


@dataclass(frozen=True)
class Packet:
    """A sealed required-check packet: its bundle (hw/checks/<V>/<S>), the sha256 of the bundle's
    manifest.json (what a finding disposition cites) and its result.json, which met the
    manufacturing-check-result contract."""

    bundle: str
    manifest_sha256: str
    data: Mapping[str, Any]


@dataclass(frozen=True)
class ChangedSinceBuild:
    """The dependency domains that changed per subject key between the built record and the current one."""

    changed: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True)
class NotComputed:
    """Build staleness could not be computed: no producer outcome that it would decide counts."""

    reason: str


@dataclass(frozen=True)
class FileState:
    """One file of the project, below design/ or a sealed bundle under hw/: its sha256, or why it cannot be read (missing, a link, not normalized)."""

    sha256: str | None = None
    problem: str | None = None


@dataclass(frozen=True)
class BuiltVersion:
    """A built version and what was read about it. `current_geometry` maps each PN to the sha256 of its
    current design/parts/<PN>/model.py; `files` maps a project path to its state, for every file the acceptance
    inventory and the ledger entries cite; `bundle_seals` maps each bundle a ledger entry cites to why it
    fails its seal (empty when every payload file verifies); `path_verdicts` judges every path the ledgers
    cite against the project's filesystem and git; `packet_findings` are the bundles the reader refused."""

    label: str
    manifest_sha256: str
    staleness: ChangedSinceBuild | NotComputed
    packets: tuple[Packet, ...] = ()
    packet_findings: tuple[Finding, ...] = ()
    # warnings about the packets it counted (record.url_credentials): never a refusal, so they leave the packet
    # credited and the assessment complete
    packet_warnings: tuple[Finding, ...] = ()
    # every check bundle sealed and bound to this build whose result.json is a required-check packet (it has
    # expected and outcomes), valid or not: the inventory holds them all (evidence.py:1207 collects them
    # before packet_problems refuses any)
    bound_bundles: tuple[str, ...] = ()
    # one typed refusal per input of the acceptance inventory the reader could not verify: each check bundle it
    # refused (packet_findings) and a relied-on bundle that fails its seal. inventory_refusal judges them
    digest_refusals: tuple[DigestRefusal, ...] = ()
    current_geometry: Mapping[str, str | None] = field(default_factory=dict)
    files: Mapping[str, FileState] = field(default_factory=dict)
    bundle_seals: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    path_verdicts: Mapping[PathQuery, Verdict] = field(default_factory=dict)
    # every ledger file the reader read and refused (not a listed absence): credit derived from it is withheld
    refused_ledgers: frozenset[str] = frozenset()
    # the current guideline catalog (the project's sets over the shipped ones) the `source` fingerprints
    # resolve through; `guideline_catalog_missing` when the build copied shipped sets but none are read now,
    # and then `catalog_missing_subjects` are the subject keys whose `source` resolves a guideline set in
    # the build or now: their evidence is stale whatever the hashes show
    guidelines: GuidelineCatalog = field(default_factory=GuidelineCatalog)
    guideline_catalog_missing: bool = False
    catalog_missing_subjects: frozenset[str] = frozenset()


class DigestRefusal(StrEnum):
    """Why no acceptance digest of a built version was formed, from a closed set that quotes no file or error."""

    UNFORMED = (
        "unformed"  # a file the inventory holds is missing, a link, outside the record or does not read
    )
    # a relied-on bundle (one a ledger entry cites, or a check bundle of the version) fails its seal, lies behind
    # a link, misses its result or manifest, or is bound to another build
    UNSEALED = "unsealed"
    # a manifest or check result does not parse, is no packet, breaks its contract or is nested too deep
    MALFORMED = "malformed"


@dataclass(frozen=True)
class VersionDigest:
    """The acceptance digest (evidence_sha256) of a built version, or why none was formed."""

    digest: str | None = None
    refusal: DigestRefusal | None = None


class PacketRefusal(StrEnum):
    """Each way the reader refuses a check bundle of a version. Every one leaves the acceptance inventory
    incomplete, so no digest is formed over it: `code` is its finding's code, `refusal` the digest refusal."""

    CHECKS_FOLDER = (
        "checks_folder"  # hw/checks or hw/checks/<V> is a link, even a dangling one, or no directory
    )
    UNSAFE_NAME = "unsafe_name"  # a bundle folder's name is no project path
    UNSEALED = "unsealed"  # behind a link, no result.json or manifest, a failed seal or another build
    UNREAD = "unread"  # result.json does not parse or is no required-check packet
    INVALID = "invalid"  # result.json breaks the manufacturing-check-result contract
    UNUPGRADABLE = "unupgradable"  # a prototype packet that breaks the contract even upgraded

    @property
    def code(self) -> str:
        return "packet.unupgradable" if self is PacketRefusal.UNUPGRADABLE else "packet.invalid"

    @property
    def refusal(self) -> DigestRefusal:
        sealed = self in (PacketRefusal.CHECKS_FOLDER, PacketRefusal.UNSAFE_NAME, PacketRefusal.UNSEALED)
        return DigestRefusal.UNSEALED if sealed else DigestRefusal.MALFORMED


def inventory_refusal(refusals: Iterable[DigestRefusal]) -> DigestRefusal | None:
    """The one completeness check of the acceptance inventory, which the assessment and version_digest both
    apply: any input the reader could not verify leaves it incomplete, so no digest is formed. MALFORMED when
    one of them is, else UNSEALED; None when every input verified."""
    found = set(refusals)
    if DigestRefusal.MALFORMED in found:
        return DigestRefusal.MALFORMED
    return DigestRefusal.UNSEALED if found else None
