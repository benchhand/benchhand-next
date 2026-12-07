# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The legacy flow-state settler (security cut S12; ADR-0026 decision 4).

Each state is built by the previous release's write boundary (`flow/boundary.py`) and a stop or a save injected at
one of its steps, so the settler is proven on the real old format, never on hand-written manifests. The same trees
are kept under `fixtures/legacy_flow/` for S13, which deletes the code that builds them. Every file holds a
placeholder."""

from __future__ import annotations

import errno
import fcntl
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.record.decision_schema import DesignDecision
from benchhand_core.flow import boundary as boundary_module
from benchhand_core.flow import legacy_settle
from benchhand_core.flow import swap as swap_module
from benchhand_core.flow.boundary import WriteBoundary, WriteOutcome
from benchhand_core.flow.commits import CommitState, commit_states
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.findings import LEGACY_UNRESOLVED
from benchhand_core.flow.legacy_settle import LegacyFlowRefusedError, SettleResult, settle_legacy_flow
from benchhand_core.record import documents, store
from benchhand_core.record.model import Decision
from benchhand_core.storage.lock import BUSY, ProjectLock

FIXTURES = Path(__file__).parent / "fixtures" / "legacy_flow"
PRODUCT = documents.PRODUCT.path
TRIALS = documents.TRIALS.path
COMMIT_ID = "DR-001"
DECISION = documents.decision_path(f"{COMMIT_ID}-placeholder.md")
COMMIT = f".benchhand/flow/commits/{COMMIT_ID}"
PRODUCT_V0, TRIALS_V0 = "placeholder product v0\n", "placeholder trials v0\n"
PRODUCT_V1, TRIALS_V1 = "placeholder product v1\n", "placeholder trials v1\n"
SAVE = "placeholder hand save\n"
SAVE_2 = "placeholder second hand save\n"
DECISION_TEXT = f"---\nid: {COMMIT_ID}\nkind: design\ntitle: Placeholder\ndate: '2026-01-01'\nstatus: accepted\n---\nPlaceholder.\n"
SET_ASIDE = f"{PRODUCT}.flow-prev-{COMMIT_ID}"
TRIALS_SET_ASIDE = f"{TRIALS}.flow-prev-{COMMIT_ID}"
_KEPT_OUT = (".benchhand/lock", ".benchhand/record-txn/")  # the lock file and the record journal's folder


def new_project(root: Path) -> Path:
    (root / documents.DECISIONS_DIR).mkdir(parents=True)
    (root / PRODUCT).write_text(PRODUCT_V0, encoding="utf-8")
    (root / TRIALS).write_text(TRIALS_V0, encoding="utf-8")
    return root


def flow_write(root: Path, effects: dict[str, str] | None = None) -> WriteOutcome:
    """One write of the old boundary: a decision, then `effects`, by default the product and the trials."""
    effects = {PRODUCT: PRODUCT_V1, TRIALS: TRIALS_V1} if effects is None else effects
    front = {
        "id": COMMIT_ID,
        "kind": "design",
        "title": "Placeholder",
        "date": "2026-01-01",
        "status": "accepted",
    }
    decision = Decision("placeholder", DesignDecision.model_validate(front), "Placeholder.\n")
    with WriteBoundary(root, RecordStoreDecisionWriter()).write(list(effects)) as session:
        return session.commit(decision, effects)


def tree(root: Path) -> dict[str, bytes]:
    """Every file under `root` but the lock file and the record journal's folder, by its relative path."""
    files = (path for path in sorted(root.rglob("*")) if path.is_file())
    found = {path.relative_to(root).as_posix(): path.read_bytes() for path in files}
    return {path: data for path, data in found.items() if not path.startswith(_KEPT_OUT)}


def design(root: Path) -> dict[str, str]:
    return {
        path: data.decode() for path, data in tree(root).items() if path.startswith(f"{documents.DESIGN}/")
    }


def settle(root: Path) -> SettleResult:
    with ProjectLock.hold(root) as lock:
        return settle_legacy_flow(root, lock=lock)


def _injected(*_: Any) -> None:
    raise OSError(errno.EIO, "injected")


def _when_marking_done(
    monkeypatch: pytest.MonkeyPatch, step: Callable[[Any, str, CommitState], None]
) -> None:
    """Run `step` in place of the boundary's marking of a commit done; marking it superseded runs as it is."""
    mark = boundary_module.mark

    def marking(root: Any, commit_id: str, state: CommitState) -> None:
        if state is CommitState.done:
            step(root, commit_id, state)
        else:
            mark(root, commit_id, state)

    monkeypatch.setattr(boundary_module, "mark", marking)


# --- the states, each built by the old boundary -------------------------------------------------------------


def superseded_part_applied(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A save lands on the trials after the publish and before their swap: the decision and the product are in
    place, the trials' swap conflicts, and the commit is superseded."""
    _save_before_swap(monkeypatch, root, TRIALS, SAVE)
    assert not flow_write(root).written
    assert commit_states(root) == {COMMIT_ID: CommitState.superseded}


def _save_before_swap(monkeypatch: pytest.MonkeyPatch, root: Path, at: str, text: str) -> None:
    """Save `text` at the target `at` just before the old boundary swaps it."""
    real = boundary_module.settle

    def save_first(where: Any, commit: Any, path: str) -> Any:
        if path == at:
            (root / at).write_text(text, encoding="utf-8")
        return real(where, commit, path)

    monkeypatch.setattr(boundary_module, "settle", save_first)


def unsettled_set_aside(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop after the product was set aside and before its new bytes went in: the product survives only as its
    set-aside file."""
    put = swap_module.put_new_bytes

    def stopped(target: Any) -> None:
        if target.path == PRODUCT:
            _injected()
        put(target)

    monkeypatch.setattr(swap_module, "put_new_bytes", stopped)
    with pytest.raises(OSError):
        flow_write(root)
    assert commit_states(root) == {COMMIT_ID: CommitState.unsettled}
    assert not (root / PRODUCT).exists() and (root / SET_ASIDE).exists()


def done(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert flow_write(root).written
    assert commit_states(root) == {COMMIT_ID: CommitState.done}


def unsettled_in_force(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop before `.done` once every target holds the commit's text: the old readers took it as in force."""
    _when_marking_done(monkeypatch, _injected)
    with pytest.raises(OSError):
        flow_write(root)
    assert commit_states(root) == {COMMIT_ID: CommitState.unsettled}


def hand_save_after_crash(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stop before `.done`, then a hand save of the product: the commit is no longer in force."""
    unsettled_in_force(root, monkeypatch)
    (root / PRODUCT).write_text(SAVE, encoding="utf-8")


def conflicted(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Something else takes the `.done` name just before the boundary marks the commit done."""
    mark = boundary_module.mark

    def occupied(at: Any, commit_id: str, state: CommitState) -> None:
        (root / COMMIT / ".done").write_text("placeholder something else\n", encoding="utf-8")
        mark(at, commit_id, state)

    _when_marking_done(monkeypatch, occupied)
    assert not flow_write(root).written
    assert commit_states(root) == {COMMIT_ID: CommitState.conflicted}


def damaged_manifest(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    done(root, monkeypatch)
    (root / COMMIT / "manifest.json").write_text('{"placeholder": "not a manifest"}\n', encoding="utf-8")


BUILT: dict[str, Callable[[Path, pytest.MonkeyPatch], None]] = {
    "superseded-part-applied": superseded_part_applied,
    "unsettled-set-aside": unsettled_set_aside,
    "done": done,
    "unsettled-in-force": unsettled_in_force,
    "hand-save-after-crash": hand_save_after_crash,
    "conflicted": conflicted,
    "damaged-manifest": damaged_manifest,
}

# What each state settles to: the design files the old readers showed, or the paths the refusal names.
SETTLED: dict[str, dict[str, str]] = {
    "superseded-part-applied": {PRODUCT: PRODUCT_V0, SET_ASIDE: PRODUCT_V0, TRIALS: SAVE},  # the save stands
    "unsettled-set-aside": {PRODUCT: PRODUCT_V0, TRIALS: TRIALS_V0, SET_ASIDE: PRODUCT_V0},
    "done": {DECISION: DECISION_TEXT, PRODUCT: PRODUCT_V1, TRIALS: TRIALS_V1},
    "unsettled-in-force": {
        DECISION: DECISION_TEXT,
        PRODUCT: PRODUCT_V1,
        SET_ASIDE: PRODUCT_V0,
        TRIALS: TRIALS_V1,
        TRIALS_SET_ASIDE: TRIALS_V0,
    },
    "hand-save-after-crash": {
        PRODUCT: SAVE,
        SET_ASIDE: PRODUCT_V0,
        TRIALS: TRIALS_V0,
        TRIALS_SET_ASIDE: TRIALS_V0,
    },
}
CHANGED: dict[str, tuple[str, ...]] = {
    "superseded-part-applied": (DECISION, PRODUCT),
    "unsettled-set-aside": (DECISION, PRODUCT),
    "done": (),
    "unsettled-in-force": (),
    "hand-save-after-crash": (DECISION, TRIALS),
}
SET_ASIDES: dict[str, tuple[str, ...]] = {
    "superseded-part-applied": (SET_ASIDE,),
    "unsettled-set-aside": (SET_ASIDE,),
    "unsettled-in-force": (SET_ASIDE, TRIALS_SET_ASIDE),
    "hand-save-after-crash": (SET_ASIDE, TRIALS_SET_ASIDE),
}
UNRESOLVED: dict[str, list[str]] = {
    "conflicted": [COMMIT, DECISION, PRODUCT, TRIALS],
    "damaged-manifest": [COMMIT],
}


def built(name: str, root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    new_project(root)
    with monkeypatch.context() as patched:
        BUILT[name](root, patched)
    return root


def from_fixture(name: str, root: Path) -> Path:
    shutil.copytree(FIXTURES / name, root)
    return root


def assert_settles(name: str, root: Path) -> None:
    """`root`, in the state `name`, settles to what the old readers showed, or refuses and changes nothing."""
    before = tree(root)
    if name in UNRESOLVED:
        with pytest.raises(LegacyFlowRefusedError) as caught:
            settle(root)
        assert caught.value.code == LEGACY_UNRESOLVED
        assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
            (LEGACY_UNRESOLVED, path) for path in UNRESOLVED[name]
        ]
        assert tree(root) == before
        return
    result = settle(root)
    assert design(root) == SETTLED[name]
    assert result.commits == (COMMIT_ID,)
    assert result.changed == CHANGED[name]
    assert result.set_asides == SET_ASIDES.get(name, ())
    assert result.retired is not None and result.retired.startswith(".benchhand/flow.retired-")
    assert not (root / ".benchhand" / "flow").exists()
    retired = {path for path in tree(root) if path.startswith(f"{result.retired}/")}
    assert retired == {
        path.replace(".benchhand/flow/", f"{result.retired}/", 1) for path in before if "/flow/" in path
    } | {f"{result.retired}/legacy-settled"}


@pytest.mark.parametrize("name", list(BUILT))
def test_a_state_the_old_boundary_left_settles_to_what_its_readers_showed(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert_settles(name, built(name, tmp_path / "project", monkeypatch))


@pytest.mark.parametrize("name", list(BUILT))
def test_a_saved_fixture_settles_as_its_built_state_does(name: str, tmp_path: Path) -> None:
    assert_settles(name, from_fixture(name, tmp_path / "project"))


@pytest.mark.parametrize("name", list(BUILT))
def test_each_saved_fixture_is_the_state_the_old_boundary_builds(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fixtures S13 keeps are the old format exactly, as long as the old boundary is here to build it."""
    assert tree(FIXTURES / name) == tree(built(name, tmp_path / "project", monkeypatch))


def test_a_second_settle_after_a_stop_before_the_retire_changes_nothing_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop after the record transaction and before `.benchhand/flow/` is renamed: the next settle finds every
    file already showing what the old readers showed."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    with monkeypatch.context() as patched:
        patched.setattr(legacy_settle, "_retire", _injected)
        with pytest.raises(OSError):
            settle(root)
    assert design(root) == SETTLED["superseded-part-applied"]

    result = settle(root)

    assert result.changed == ()
    assert design(root) == SETTLED["superseded-part-applied"]


def test_a_settle_stopped_with_its_record_journal_open_settles_on_the_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r1: a stop after the transaction's writes and before its journal is renamed away leaves the
    journal open. The retry rolls it back before it plans, so it plans from the old state, not the partial one."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    with monkeypatch.context() as patched:
        patched.setattr(store, "_rename_journal_away", _injected)
        patched.setattr(store, "_roll_back", lambda *_: None)  # the stop: nothing after the writes runs
        with pytest.raises(OSError):
            settle(root)
    assert (root / store.TXN_JOURNAL).exists()

    result = settle(root)

    assert design(root) == SETTLED["superseded-part-applied"]
    assert result.changed == CHANGED["superseded-part-applied"]
    assert result.retired is not None and not (root / ".benchhand" / "flow").exists()


def test_a_retry_after_a_stop_before_the_retire_only_retires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r1: two superseded commits. The first proposes v0 -> v1 and installs v1 before the trials
    conflict; the second reads a hand save, proposes it -> v0, and conflicts when a save puts v1 back. The settle
    walks the product back to v0, where the second commit's text now stands, so a retry that planned again would
    write the hand save. It finds the marker instead and only retires."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    (root / PRODUCT).write_text(SAVE_2, encoding="utf-8")
    with monkeypatch.context() as patched:
        _save_before_swap(patched, root, PRODUCT, PRODUCT_V1)
        assert not flow_write(root, {PRODUCT: PRODUCT_V0}).written
    assert commit_states(root) == {COMMIT_ID: CommitState.superseded, "DR-002": CommitState.superseded}
    with monkeypatch.context() as patched:
        patched.setattr(legacy_settle, "_retire", _injected)
        with pytest.raises(OSError):
            settle(root)
    settled = design(root)
    assert settled == {PRODUCT: PRODUCT_V0, SET_ASIDE: PRODUCT_V0, TRIALS: SAVE}

    result = settle(root)

    assert design(root) == settled
    assert (result.commits, result.changed) == ((COMMIT_ID, "DR-002"), ())
    assert result.retired is not None and (root / result.retired / "legacy-settled").is_file()
    assert not (root / ".benchhand" / "flow").exists()


def test_a_hand_saved_decision_of_a_commit_not_in_force_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r1: the decision file of a superseded commit holds other bytes than it proposed: a save. It
    stands, and the settle names it."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    saved = DECISION_TEXT.replace("Placeholder.\n", "Placeholder, saved by hand.\n")
    (root / DECISION).write_text(saved, encoding="utf-8")

    result = settle(root)

    assert design(root) == {**SETTLED["superseded-part-applied"], DECISION: saved}
    assert (result.changed, result.kept_saves) == ((PRODUCT,), (DECISION,))


def test_a_target_absent_with_its_set_aside_lost_refuses_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r1: the unsettled-set-aside state with its set-aside file removed. The product's absence reads
    as a lost set-aside as well as a deletion, so the settle refuses, naming the commit and the product."""
    root = built("unsettled-set-aside", tmp_path / "project", monkeypatch)
    (root / SET_ASIDE).unlink()
    before = tree(root)

    with pytest.raises(LegacyFlowRefusedError) as caught:
        settle(root)

    assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
        (LEGACY_UNRESOLVED, COMMIT),
        (LEGACY_UNRESOLVED, PRODUCT),
    ]
    assert tree(root) == before


def test_a_retry_returns_the_kept_saves_and_set_asides_the_first_run_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r2: a hand-saved decision of a commit not in force, and a stop before the retire. The retry only
    retires, and the marker gives it back what the first run found."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    saved = DECISION_TEXT.replace("Placeholder.\n", "Placeholder, saved by hand.\n")
    (root / DECISION).write_text(saved, encoding="utf-8")
    with monkeypatch.context() as patched:
        patched.setattr(legacy_settle, "_retire", _injected)
        with pytest.raises(OSError):
            settle(root)

    result = settle(root)

    assert (result.changed, result.kept_saves, result.set_asides) == ((), (DECISION,), (SET_ASIDE,))
    assert result.retired is not None and not (root / ".benchhand" / "flow").exists()


def test_a_retry_whose_journal_folder_sync_fails_raises_and_does_not_retire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r2: the transaction's own sync of `record-txn/` ignores a failure, so the settle syncs it itself
    before it retires, and a failed sync leaves `.benchhand/flow/` where it is."""
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    with monkeypatch.context() as patched:
        patched.setattr(legacy_settle, "_retire", _injected)
        with pytest.raises(OSError):
            settle(root)
    journal_folder = (root / store.TXN_FOLDER).stat().st_ino
    fsync = os.fsync

    def failing(fd: int) -> None:
        if os.fstat(fd).st_ino == journal_folder:
            _injected()
        fsync(fd)

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", failing)
        with pytest.raises(OSError):
            settle(root)
    assert (root / ".benchhand" / "flow" / "legacy-settled").is_file()

    assert settle(root).retired is not None
    assert not (root / ".benchhand" / "flow").exists()


def test_a_refusal_after_recovering_an_unrelated_open_journal_changes_no_flow_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r2: recovering the record's open journal comes first, as for every record operation, so the
    refusal leaves the unrelated file restored and every flow file as it was."""
    root = built("unsettled-set-aside", tmp_path / "project", monkeypatch)
    (root / SET_ASIDE).unlink()
    other = documents.decision_path("DR-009-unrelated.md")
    (root / other).write_text("placeholder unrelated v0\n", encoding="utf-8")
    with monkeypatch.context() as patched:
        patched.setattr(store, "_rename_journal_away", _injected)
        patched.setattr(store, "_roll_back", lambda *_: None)  # the stop: nothing after the writes runs
        with ProjectLock.hold(root) as lock, pytest.raises(OSError):
            with store.RecordTransaction(root, lock=lock) as transaction:
                transaction.write(other, "placeholder unrelated v1\n")
    assert (root / store.TXN_JOURNAL).exists() and (root / other).read_text(encoding="utf-8").endswith("v1\n")
    flow_before = {path: data for path, data in tree(root).items() if "/flow/" in path}

    with pytest.raises(LegacyFlowRefusedError) as caught:
        settle(root)

    assert caught.value.code == LEGACY_UNRESOLVED
    assert (root / other).read_text(encoding="utf-8") == "placeholder unrelated v0\n"
    assert {path: data for path, data in tree(root).items() if "/flow/" in path} == flow_before


def test_a_held_old_flow_lock_refuses_with_storage_busy_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = built("superseded-part-applied", tmp_path / "project", monkeypatch)
    old_lock = root / ".benchhand" / "flow" / ".lock"
    old_lock.touch()
    before = tree(root)
    fd = os.open(old_lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(LegacyFlowRefusedError) as caught:
            settle(root)
    finally:
        os.close(fd)

    assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
        (BUSY, ".benchhand/flow/.lock")
    ]
    assert tree(root) == before


def test_a_free_old_flow_lock_is_taken_and_retired_with_the_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = built("done", tmp_path / "project", monkeypatch)
    (root / ".benchhand" / "flow" / ".lock").touch()

    result = settle(root)

    assert result.retired is not None and (root / result.retired / ".lock").exists()


def test_a_project_without_flow_commits_is_left_as_it_is(tmp_path: Path) -> None:
    root = new_project(tmp_path / "project")
    (root / ".benchhand" / "flow").mkdir(parents=True)
    before = tree(root)

    assert settle(root) == SettleResult()
    assert tree(root) == before
    assert (root / ".benchhand" / "flow").is_dir()


@pytest.mark.parametrize(
    "text",
    [
        '{"stamp": "20261207T120000Z", "commits": [], "set_asides": [0], "kept_saves": []}\n',
        "[" * 100_000 + "]" * 100_000,
    ],
    ids=["non-string-path", "deeply-nested"],
)
def test_a_malformed_marker_refuses_and_retires_nothing(
    text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S12 review r3: a marker that isn't one the settle wrote refuses as unresolved, and the flow folder stays."""
    root = built("done", tmp_path / "project", monkeypatch)
    marker = root / legacy_settle.FLOW_SETTLED_MARKER
    marker.write_text(text, encoding="utf-8")
    with pytest.raises(LegacyFlowRefusedError) as caught:
        settle(root)
    assert caught.value.code == LEGACY_UNRESOLVED
    assert (root / ".benchhand" / "flow").is_dir()
    assert marker.read_text(encoding="utf-8") == text
