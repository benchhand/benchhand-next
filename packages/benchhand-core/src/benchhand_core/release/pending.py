# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The pending release ref, and the open's settling of one (design-v8.7 §3, §5 Open step 3, Release kill table;
beads bhn-hdcaj.5 and bhn-hdcaj.6, M4.5 and M4.6).

``<P>/release-pending/<semver>`` names the commit that holds ``approval.json`` and the exact ``manifest.json``
bytes. An open, under the project lock, settles each one:

- its version has no release tag, ``refs/tags/release/<pfx><semver>``: it reports ``release.interrupted``, a
  warning whose message names the next step, ``release.compose(<semver>)``, and writes nothing;
- the release tag exists and its message holds this very approval, the last row of the kill table: the release is
  issued, so the open deletes the pending ref by a matching delete, then B2, and reports nothing;
- the release tag exists and holds another approval: it is left as it is, since no compose can finish it.

The pending commit, and the manifest bytes in it, are never written by an open."""

from __future__ import annotations

import json

import pygit2
from benchhand_contracts import Finding

from benchhand_core.project.refs import REF_ROOT, RefMovedError, RefSyncError, delete_ref
from benchhand_core.project.store import Store
from benchhand_core.project.versions import saved_versions
from benchhand_core.record.finding import warning
from benchhand_core.release.tag import held_message

__all__ = [
    "INTERRUPTED",
    "PENDING",
    "approval_bytes",
    "pending_ref",
    "release_tag",
    "settle_releases",
]

INTERRUPTED = "release.interrupted"
PENDING = "release-pending"
APPROVAL_FILE = "approval.json"
_APPROVAL_CAP = 64 * 1024 * 1024


def pending_ref(project_id: str, version: str) -> str:
    """``<P>/release-pending/<semver>``."""
    return f"{REF_ROOT}{project_id}/{PENDING}/{version}"


def release_tag(tag_name: str) -> str:
    """The release tag of the version tag ``tag_name``: ``refs/tags/release/<pfx><semver>``."""
    return f"refs/tags/release/{tag_name}"


def approval_bytes(repo: pygit2.Repository, commit: pygit2.Oid) -> bytes | None:
    """The ``approval.json`` bytes of the pending commit ``commit``, None when it holds no such file within its cap."""
    found = repo.get(commit)
    if not isinstance(found, pygit2.Commit):
        return None
    try:
        entry = found.tree[APPROVAL_FILE]
    except KeyError:
        return None
    if not isinstance(entry, pygit2.Blob) or entry.size > _APPROVAL_CAP:
        return None
    return entry.data


def _pending(
    repo: pygit2.Repository, project_id: str, project_path: str
) -> list[tuple[str, str, str | None]]:
    """Each pending ref of the project: its name, its version and the version's release tag, None with no tag."""
    prefix = pending_ref(project_id, "")
    pending = sorted(name for name in repo.references if name.startswith(prefix))
    if not pending:
        return []
    names = {tag.version: tag.name for tag in saved_versions(repo, project_id, project_path).tags}
    found: list[tuple[str, str, str | None]] = []
    for ref in pending:
        version = ref.removeprefix(prefix)
        tag = names.get(version)
        found.append((ref, version, None if tag is None else release_tag(tag)))
    return found


def _interrupted(version: str) -> Finding:
    message = (
        f"the release of {version} was approved and its zip isn't composed and tagged yet; "
        f"next: release.compose({version})"
    )
    return warning(INTERRUPTED, ".", message, subject=version)


def _issued(repo: pygit2.Repository, ref: str, tag: str) -> pygit2.Oid | None:
    """The pending commit of ``ref`` when the release tag ``tag`` holds its very approval, else None."""
    target = repo.references[ref].target
    if not isinstance(target, pygit2.Oid):
        return None
    held, stored = held_message(repo, tag), approval_bytes(repo, target)
    if held is None or stored is None:
        return None
    try:
        return target if json.loads(stored) == held["approval"] else None
    except ValueError:
        return None


def settle_releases(store: Store, project_id: str, project_path: str) -> list[Finding]:
    """Settle each pending release of the project under the project lock (the module's rules): the findings to
    report, each ``release.interrupted`` and any failed B2 of a delete."""
    repo = store.repo
    found: list[Finding] = []
    for ref, version, tag in _pending(repo, project_id, project_path):
        if tag is None or repo.references.get(tag) is None:
            found.append(_interrupted(version))
            continue
        commit = _issued(repo, ref, tag)
        if commit is None:
            continue
        try:
            delete_ref(store, ref, commit)
        except RefMovedError:
            continue
        except RefSyncError as failed:
            message = f"{ref} was deleted and the deletion couldn't be synced to disk ({failed.strerror})"
            found.append(warning("store.sync_failed", ".", message, subject=version))
    return found
