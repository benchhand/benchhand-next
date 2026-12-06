# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow's existing children under a protected project (spec 001, FR-061; spec 003, FR-063, FR-064; ADR-0025;
PR #207 round 5, findings 2 and 4).

Recovery reads a published commit, its markers and every file nested in it, and replays or installs from them;
the done path moves set-aside files into `settled/`; prune removes old settled commits. Each opens the existing
child, and every folder and file nested in it, through the guarded walk (owner, mode, ACL, mount) before any byte
is read, installed or unlinked, and a removal or listing counts its entries against the registry's walk budgets
as it takes them. A child another local user could change refuses with `storage.ancestry_unprotected`, never
skipped, and no protected byte changes; once the operator fixes it, the next call settles.

Another user is a real mode that opens the child to group or others (0777, or 0757 with no sticky bit), or an owner
other than this user through the `os.fstat` owner double (`ancestry_support.foreign`). Every test runs on a copy of
the reference lamp-arm record in tmp_path."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from ancestry_support import count_listings, foreign, lower_budgets
from benchhand_core.flow import boundary
from benchhand_core.flow.boundary import decision_statuses
from benchhand_core.flow.commits import (
    ASSEMBLY_AGE_SECONDS,
    SETTLED_RETENTION_DAYS,
    CommitState,
    commit_states,
    prune,
)
from benchhand_core.record.errors import AncestryUnprotectedError
from benchhand_core.record.store import flow_lock, next_decision_id

from .test_write_boundary import (
    FLOW,
    NEW_DECISION,
    NEW_ID,
    PRODUCT,
    codes,
    fail_at_call,
    files_under,
    make_boundary,
    moved_text,
    write,
)

UNPROTECTED = "storage.ancestry_unprotected"
FORGED = "general_tolerance: forged by another user\n"
COMMIT = f"{FLOW}/commits/{NEW_ID}"


def _unsettled(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A published commit of a moved product.yaml that a stop left unsettled before its first target: the first
    swap raises, so nothing is installed and no marker is made."""
    fail_at_call(monkeypatch, "settle", 1)
    with pytest.raises(OSError):
        write(root, moved_text(root))
    monkeypatch.undo()
    assert commit_states(root) == {NEW_ID: CommitState.unsettled}
    return root / COMMIT


def _forge(commit: Path) -> None:
    """What another user who can write the commit does: new text of their own for product.yaml, with the
    manifest's sha256 to match, so every check of the commit's own contents passes."""
    manifest = json.loads((commit / "manifest.json").read_bytes())
    (commit / PRODUCT).write_text(FORGED, encoding="utf-8")
    manifest["files"][PRODUCT] = hashlib.sha256(FORGED.encode()).hexdigest()
    (commit / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _mode(mode: int) -> Callable[[pytest.MonkeyPatch, Path], None]:
    def opened(_monkeypatch: pytest.MonkeyPatch, child: Path) -> None:
        child.chmod(mode)

    return opened


_HOSTILE: dict[str, Callable[[pytest.MonkeyPatch, Path], None]] = {
    "0777": _mode(0o777),
    "0757-no-sticky": _mode(0o757),
    "another-owner": foreign,
}
# the commit folder itself, a folder nested in it (the target's own path, and prior/), and a file it holds
_CHILDREN = {
    "commit": ".",
    "nested-folder": "design",
    "prior": "prior",
    "file": PRODUCT,
    "manifest": "manifest.json",
}


def _private(child: Path) -> None:
    child.chmod(0o700 if child.is_dir() else 0o600)


def attempt(call: Callable[[], object]) -> Exception | None:
    """The refusal `call` raised, None when it returned: the test asserts the bytes first, then the refusal."""
    try:
        call()
    except Exception as refusal:  # handed to the test, which checks its type and finding
        return refusal
    return None


def _findings_quote_nothing(refusal: Exception | None, root: Path) -> None:
    assert isinstance(refusal, AncestryUnprotectedError), refusal
    assert refusal.code == UNPROTECTED
    shown = json.dumps([finding.model_dump(mode="json") for finding in refusal.findings()])
    assert str(root) not in shown and "forged" not in shown


# --- finding 2: recovery never replays or installs from a commit another user could change -------------------


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
@pytest.mark.parametrize("child", sorted(_CHILDREN))
def test_recovery_refuses_a_commit_another_user_could_change_and_installs_nothing(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str, child: str
) -> None:
    """The recipe: a stop leaves a published commit unsettled; another user who can write the commit folder, a
    folder nested in it or one of its files puts text of their own in it, with the manifest's hash to match.
    Recovery refuses with `storage.ancestry_unprotected` before it reads the commit, so no target changes and the
    decision file isn't made: on the round-5 base it installed the forged text into product.yaml before the marker guard
    refused."""
    commit = _unsettled(lamp_arm, monkeypatch)
    _forge(commit)
    product = (lamp_arm / PRODUCT).read_bytes()
    design = files_under(lamp_arm / "design")
    entry = commit / _CHILDREN[child]
    _HOSTILE[hostile](monkeypatch, entry)
    try:
        refusal = attempt(make_boundary(lamp_arm).recover)
    finally:
        monkeypatch.undo()
        _private(entry)
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert files_under(lamp_arm / "design") == design
    assert not (lamp_arm / NEW_DECISION).exists()
    _findings_quote_nothing(refusal, lamp_arm)


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_write_meets_the_same_refusal_and_publishes_nothing(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    commit = _unsettled(lamp_arm, monkeypatch)
    _forge(commit)
    design = files_under(lamp_arm / "design")
    _HOSTILE[hostile](monkeypatch, commit)
    try:
        refusal = attempt(lambda: write(lamp_arm, moved_text(lamp_arm, "another write")))
    finally:
        monkeypatch.undo()
        _private(commit)
    assert files_under(lamp_arm / "design") == design
    assert sorted(path.name for path in (lamp_arm / FLOW / "commits").iterdir()) == [NEW_ID]
    _findings_quote_nothing(refusal, lamp_arm)


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
@pytest.mark.parametrize("child", sorted(_CHILDREN))
def test_once_the_commit_is_fixed_recovery_settles_it(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str, child: str
) -> None:
    """A refusal leaves nothing that breaks a retry: once the operator makes the child private again, the next
    recovery completes the commit and marks it done."""
    commit = _unsettled(lamp_arm, monkeypatch)
    text = (commit / PRODUCT).read_text(encoding="utf-8")
    entry = commit / _CHILDREN[child]
    _HOSTILE[hostile](monkeypatch, entry)
    refused = attempt(make_boundary(lamp_arm).recover)
    monkeypatch.undo()
    assert isinstance(refused, AncestryUnprotectedError), refused
    _private(entry)  # the operator's fix
    recovery = make_boundary(lamp_arm).recover()
    assert recovery is not None and recovery.state is CommitState.done and recovery.findings == ()
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.done}


def test_a_marker_others_can_write_never_settles_its_commit(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `.done` that another user wrote into an unsettled commit would make its decision effective for every
    reader: the marker is an existing child, so the read refuses, and the commit is reported as nothing else. On
    the round-5 base the commit read as done."""
    commit = _unsettled(lamp_arm, monkeypatch)
    marker = commit / ".done"
    marker.write_bytes(f"{NEW_ID} done\n".encode())
    marker.chmod(0o666)
    states, statuses = attempt(lambda: commit_states(lamp_arm)), attempt(lambda: decision_statuses(lamp_arm))
    assert isinstance(states, AncestryUnprotectedError), states
    assert isinstance(statuses, AncestryUnprotectedError), statuses
    marker.chmod(0o600)  # the operator's fix: the marker now counts, as a whole one
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.done}


# --- the done path: a set-aside move a folder refuses is reported, never skipped -----------------------------


def test_a_settled_folder_another_user_could_change_refuses_the_next_write_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop after `.done` leaves the set-aside file beside its target; its folder in `settled/` is open to
    others. The next write's recovery meets the refused move and refuses that write's commit with
    `storage.ancestry_unprotected`, writing nothing: on the round-5 base the refusal was suppressed and the write went on.
    Once the folder is private again, the next write moves the file and is written."""
    fail_at_call(monkeypatch, "keep_aside", 1)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    monkeypatch.undo()
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.done}
    aside = lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}"
    assert aside.is_file()
    kept = lamp_arm / FLOW / "settled" / NEW_ID
    kept.mkdir(parents=True)
    kept.chmod(0o777)
    design = files_under(lamp_arm / "design")
    outcome = write(lamp_arm, moved_text(lamp_arm, "the next write"))
    assert not outcome.written and codes(outcome) == {UNPROTECTED}
    assert files_under(lamp_arm / "design") == design
    kept.chmod(0o700)  # the operator's fix
    assert write(lamp_arm, moved_text(lamp_arm, "the next write")).written
    assert not aside.exists()
    assert (kept / f"{PRODUCT}.flow-prev-{NEW_ID}").is_file()


# --- the swap: a set-aside file a replay installs passes the guarded walk first ------------------------------


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_set_aside_file_another_user_could_change_is_never_installed_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """A stop right after the swap set product.yaml aside leaves `product.yaml.flow-prev-DR-011` and no target;
    the replay hashes the set-aside file and then installs and renames from it. A set-aside file another user
    could change refuses the recovery with nothing installed: on the round-5 base the commit's text was installed beside
    it. Once it is private again, the recovery settles."""
    commit = _unsettled(lamp_arm, monkeypatch)
    text = (commit / PRODUCT).read_text(encoding="utf-8")
    aside = lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}"
    (lamp_arm / PRODUCT).rename(aside)
    design = files_under(lamp_arm / "design")
    _HOSTILE[hostile](monkeypatch, aside)
    try:
        refusal = attempt(make_boundary(lamp_arm).recover)
    finally:
        monkeypatch.undo()
    assert files_under(lamp_arm / "design") == design
    assert not (lamp_arm / PRODUCT).exists()
    _findings_quote_nothing(refusal, lamp_arm)
    aside.chmod(0o644)  # the operator's fix
    recovery = make_boundary(lamp_arm).recover()
    assert recovery is not None and recovery.state is CommitState.done
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_file_the_walk_refuses_only_once_the_replay_runs_leaves_the_commit_unsettled_for_the_retry(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """The set-aside file passes the plan and is opened up before the replay reads it again: the replay's own
    guarded walk refuses, and the commit is left unsettled, never superseded or marked done, so the retry once the
    file is fixed settles it with the commit's text."""
    commit = _unsettled(lamp_arm, monkeypatch)
    text = (commit / PRODUCT).read_text(encoding="utf-8")
    aside = lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}"
    (lamp_arm / PRODUCT).rename(aside)
    kept = aside.read_bytes()
    replay = boundary.settle

    def open_up_then_replay(*args: object) -> object:
        _HOSTILE[hostile](monkeypatch, aside)
        return replay(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(boundary, "settle", open_up_then_replay)
    try:
        refusal = attempt(make_boundary(lamp_arm).recover)
    finally:
        monkeypatch.undo()
    _findings_quote_nothing(refusal, lamp_arm)
    assert aside.read_bytes() == kept
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    aside.chmod(0o644)  # the operator's fix
    recovery = make_boundary(lamp_arm).recover()
    assert recovery is not None and recovery.state is CommitState.done
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text


# --- finding 4: prune counts each folder against the entry budget as it lists it -----------------------------


def _old_settled(root: Path, files: int) -> tuple[Path, float]:
    assert write(root, moved_text(root)).written
    settled = root / FLOW / "settled" / NEW_ID
    for index in range(files):
        (settled / f"extra-{index}").write_bytes(b"x")
    return settled, time.time() + (SETTLED_RETENTION_DAYS + 1) * 86_400


def test_a_settled_folder_past_the_walk_entry_budget_refuses_the_prune_before_anything_is_removed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`storage.max_walk_entries` lowered to 4: the listing of the settled folder stops at its fifth entry, by the
    work counter of that folder's listings, and the prune refuses with `storage.budget_exceeded` naming the budget,
    every file kept. On the round-5 base the folder was listed whole and removed. With the budget back, it is pruned."""
    settled, later = _old_settled(lamp_arm, 10)
    before = files_under(settled)
    taken = count_listings(monkeypatch, settled)
    lower_budgets(monkeypatch, max_walk_entries=4)
    with flow_lock(lamp_arm):
        refusal = attempt(lambda: prune(lamp_arm, later))
    assert files_under(settled) == before
    assert taken == [5]
    assert refusal is not None and type(refusal).__name__ == "WalkStopped", refusal
    finding = refusal.finding  # type: ignore[attr-defined]
    assert finding.code == "storage.budget_exceeded" and "storage.max_walk_entries" in finding.message
    monkeypatch.undo()
    with flow_lock(lamp_arm):
        assert prune(lamp_arm, later) == (NEW_ID,)
    assert not settled.exists()


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
@pytest.mark.parametrize("child", [".", "nested"], ids=["settled-commit", "nested-folder"])
def test_a_settled_commit_another_user_could_change_refuses_the_prune_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str, child: str
) -> None:
    """The settled commit folder, or a folder nested in it, fails the guarded walk: the prune refuses before it
    lists it, keeps every file, and once the folder is private again prunes it."""
    settled, later = _old_settled(lamp_arm, 2)
    (settled / "nested").mkdir(mode=0o700)
    (settled / "nested" / "kept").write_bytes(b"kept\n")
    before = files_under(settled)
    _HOSTILE[hostile](monkeypatch, settled / child)
    with flow_lock(lamp_arm):
        refusal = attempt(lambda: prune(lamp_arm, later))
    monkeypatch.undo()
    assert files_under(settled) == before
    _findings_quote_nothing(refusal, lamp_arm)
    (settled / child).chmod(0o700)  # the operator's fix
    with flow_lock(lamp_arm):
        assert prune(lamp_arm, later) == (NEW_ID,)
    assert not settled.exists()


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_commits_folder_another_user_could_change_is_never_listed_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """`.benchhand/flow/commits/` names the commits recovery settles, the decisions a reader takes as effective and
    the ids a writer skips: another user who could write it could plant a commit with its own `.done`. Every listing
    of it refuses (the flow's, the decision statuses' and the id allocator's), and once it is private again each
    lists it."""
    assert write(lamp_arm, moved_text(lamp_arm)).written
    commits = lamp_arm / FLOW / "commits"
    design = files_under(lamp_arm / "design")
    _HOSTILE[hostile](monkeypatch, commits)
    try:
        refusals = [
            attempt(lambda: commit_states(lamp_arm)),
            attempt(lambda: decision_statuses(lamp_arm)),
            attempt(lambda: next_decision_id(lamp_arm)),
        ]
    finally:
        monkeypatch.undo()
    assert files_under(lamp_arm / "design") == design
    for refusal in refusals:
        _findings_quote_nothing(refusal, lamp_arm)
    commits.chmod(0o755)  # the operator's fix
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.done}
    assert next_decision_id(lamp_arm) == "DR-012"


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_commits_folder_another_user_could_change_names_no_unmarked_commit_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """A commit with no marker yet is named by the listing alone, with no marker to read: the listing of
    `commits/` itself refuses, so recovery is never handed a commit from a folder another user could change, and
    once the folder is private again the commit is listed as unsettled."""
    assert write(lamp_arm, moved_text(lamp_arm)).written
    commits = lamp_arm / FLOW / "commits"
    (commits / NEW_ID / ".done").unlink()
    before = files_under(lamp_arm)
    _HOSTILE[hostile](monkeypatch, commits)
    try:
        refusal = attempt(lambda: commit_states(lamp_arm))
    finally:
        monkeypatch.undo()
    assert files_under(lamp_arm) == before
    _findings_quote_nothing(refusal, lamp_arm)
    commits.chmod(0o755)  # the operator's fix
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_commits_folder_another_user_could_change_refuses_the_prune_of_an_assembly_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """With no published commit, prune's listing of `commits/` for a crash's assembly folder is the first to meet
    the folder: one another user could change refuses the prune and keeps the assembly, and once it is private
    again the prune removes it."""
    commits = lamp_arm / FLOW / "commits"
    assembly = commits / ".assembly-leftover"
    assembly.mkdir(mode=0o700, parents=True)
    (assembly / "kept").write_bytes(b"kept\n")
    before = files_under(commits)
    later = time.time() + 2 * ASSEMBLY_AGE_SECONDS  # past the age at which a crash left it
    _HOSTILE[hostile](monkeypatch, commits)
    with flow_lock(lamp_arm):
        refusal = attempt(lambda: prune(lamp_arm, later))
    monkeypatch.undo()
    assert files_under(commits) == before
    _findings_quote_nothing(refusal, lamp_arm)
    commits.chmod(0o700)  # the operator's fix
    with flow_lock(lamp_arm):
        assert prune(lamp_arm, later) == ()
    assert not assembly.exists()
