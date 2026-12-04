# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The acceptance anchor of a freeze (FR-046): flow.frozen.evidence_sha256 is the acceptance digest of the frozen
version as it stands now.

A port of the prototype's validate.py `check_acceptance_anchor` (skills/cad-record/scripts/validate.py at
release.toml reference_commit 412b5d9, lines 871-898). The digest is the evidence service's (`version_digest`, the
inventory and digest `assess` forms), read with no git (FR-013). A changed digest, an inventory that cannot form,
or a frozen version that is not built or fails its seal is `record.evidence_anchor`. A freeze whose record did not
read in full is `record.evidence_anchor_unassessed`, never the changed-digest finding: a digest over a partial
record proves nothing either way. The prototype skips a frozen version that is not built, since its check_flow
reports one; nothing here does, so it is a finding. A finding quotes no digest, version, path or error text
(FR-040).
"""

from __future__ import annotations

from pathlib import Path

from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError
from benchhand_core.record.evidence.reader import BuiltVersionError, version_digest
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.rules.assembly import AssemblyTooLargeError
from benchhand_core.record.store import RecordRead

EVIDENCE_ANCHOR = "record.evidence_anchor"
EVIDENCE_ANCHOR_UNASSESSED = "record.evidence_anchor_unassessed"
__all__ = ["EVIDENCE_ANCHOR", "EVIDENCE_ANCHOR_UNASSESSED", "check"]

ANCHOR_POINTER = pointer("flow", "frozen", "evidence_sha256")
CHANGE_ACTION = "Re-anchor the freeze with a decision the user approves, or open an engineering change."
UNFORMED = (
    "flow/frozen/evidence_sha256 cannot be checked: the acceptance inventory of the frozen version cannot be "
    "formed, as a file it holds is missing, a link or outside hw/"
)
UNBUILT = (
    "flow/frozen/evidence_sha256 cannot be checked: the frozen version is not built, lies behind a link or "
    "fails its seal"
)
CHANGED = (
    "flow/frozen/evidence_sha256 is not the acceptance digest of the frozen version as it stands: the evidence, "
    "dispositions, verification, relied-on bundles or sources changed after the freeze"
)
UNASSESSED = (
    "flow/frozen/evidence_sha256 is not assessed: a record document did not read or is past a work bound, so no "
    "acceptance digest is formed over the record"
)


def _anchor_error(message: str, action: str) -> Finding:
    return error(EVIDENCE_ANCHOR, documents.PRODUCT.path, message, pointer=ANCHOR_POINTER, action=action)


def _unassessed() -> Finding:
    action = "Fix the record's own findings; the anchor is checked once every document reads."
    return info(
        EVIDENCE_ANCHOR_UNASSESSED, documents.PRODUCT.path, UNASSESSED, pointer=ANCHOR_POINTER, action=action
    )


def check(root: Path, read: RecordRead) -> list[Finding]:
    """The anchor finding of the project at `root`, whose record `read` holds: none without a frozen, anchored
    product.yaml. A product.yaml that did not read has its own finding and is not read again (FR-026)."""
    frozen = read.product.flow.frozen if read.product is not None else None
    if frozen is None or frozen.evidence_sha256 is None:
        return []  # a release refuses a freeze without an anchor
    try:
        record = read.record()
    except RecordError:
        return [_unassessed()]
    try:
        digest = version_digest(root, record, frozen.version)
    except AssemblyTooLargeError:
        return [_unassessed()]  # FR-055: the size budget refuses the record; it is never read as empty
    except BuiltVersionError:
        return [_anchor_error(UNBUILT, "Build the frozen version again, or open an engineering change.")]
    except OSError:
        digest = None  # a file the inventory holds does not read: never raw OS text (FR-040)
    if digest is None:
        return [
            _anchor_error(UNFORMED, "Restore the file, or record the change through an engineering change.")
        ]
    if digest != frozen.evidence_sha256:
        return [_anchor_error(CHANGED, CHANGE_ACTION)]
    return []
