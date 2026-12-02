# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow write boundary, its swap and its confined files (spec 001, FR-061, FR-062, research R17)."""

from __future__ import annotations

import contextlib
import errno
import multiprocessing
import os
import stat
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.flow import boundary as boundary_module
from benchhand_core.flow import swap as swap_module
from benchhand_core.flow.boundary import (
    CONFLICT,
    DecisionStatus,
    WriteBoundary,
    WriteOutcome,
    decision_statuses,
    ignored_decisions,
)
from benchhand_core.flow.commits import SETTLED_RETENTION_DAYS, CommitState, commit_states, prune
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.files import NOT_REGULAR, OUTSIDE_ROOT, FlowFileError, read_confined
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError, RecordTooLargeError, WorkLimit
from benchhand_core.record.formats import split_front_matter
from benchhand_core.record.model import Decision
from benchhand_core.record.store import flow_lock, read_decision, save_document_text

PRODUCT = documents.PRODUCT.path
SOURCE = "DR-003-press-fit-pivot-pins.md"  # the lamp-arm decision each write records again, under a new id
NEW_ID = "DR-011"  # one more than lamp-arm's highest, DR-010
NEW_DECISION = documents.decision_path(f"{NEW_ID}-press-fit-pivot-pins.md")
FLOW = ".benchhand/flow"
# a child process starts fresh: no thread of the test process and no monkeypatch reaches it
_SPAWN = multiprocessing.get_context("spawn")


def make_boundary(root: Path) -> WriteBoundary:
    return WriteBoundary(root, RecordStoreDecisionWriter(root))


def the_decision(root: Path) -> Decision:
    return read_decision(root, SOURCE)


def moved_text(root: Path, mark: str = "moved by the flow") -> str:
    return (root / PRODUCT).read_text(encoding="utf-8") + f"# {mark}\n"


def write(root: Path, text: str) -> WriteOutcome:
    with make_boundary(root).write([PRODUCT]) as session:
        return session.commit(the_decision(root), {PRODUCT: text})


def _unlocked(_root: Path) -> contextlib.AbstractContextManager[None]:
    """A flow lock that doesn't reach the other writer, as on a file system where flock is local."""
    return contextlib.nullcontext()


def files_under(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and not path.is_symlink()
    }


def decisions_with(root: Path, key: str) -> list[str]:
    return sorted(name for name in os.listdir(root / documents.DECISIONS_DIR) if name.startswith(f"{key}-"))


def codes(outcome: WriteOutcome) -> set[str]:
    return {finding.code for finding in outcome.findings}


def _race(root: Path, text: str, barrier: Any, results: Any) -> None:
    """One racer of `test_boundary_commit_one_winner`, in a process of its own, whose flock doesn't reach the
    other racer: both read the same state."""
    setattr(boundary_module, "flow_lock", _unlocked)  # noqa: B010 - this process only
    boundary, decision = make_boundary(root), the_decision(root)
    with boundary.write([PRODUCT]) as session:
        barrier.wait()
        outcome = session.commit(decision, {PRODUCT: text})
    results.put((text, outcome.decision_id, sorted(codes(outcome))))


def _writer_between(root: Path, trying: Any, entered: Any, results: Any) -> None:
    """The second writer of `test_a_second_writer_blocks_from_the_first_read_until_done`: it asks for the
    flock, then reports the commits it finds once it holds it."""
    boundary, decision = make_boundary(root), the_decision(root)
    trying.set()
    with boundary.write([]) as session:
        entered.set()
        results.put(sorted((key, state.value) for key, state in commit_states(root).items()))
        outcome = session.commit(decision, {})
    results.put(outcome.decision_id)


def _second_writer(root: Path, go: Any, started: Any, finished: Any, results: Any) -> None:
    """The second writer of `test_flock_held_through_done`, in a process of its own: a decision alone."""
    boundary, decision = make_boundary(root), the_decision(root)
    go.wait(30)
    started.set()
    with boundary.write([]) as session:
        outcome = session.commit(decision, {})
    finished.set()
    results.put(outcome.decision_id)


def fail_at_call(
    monkeypatch: pytest.MonkeyPatch, name: str, call: int, when: Callable[..., bool] = lambda *_: True
) -> None:
    """Make the boundary's step `name` raise EIO at its `call`-th call that `when` accepts."""
    step = getattr(boundary_module, name)
    seen = [0]

    def failing(*args: Any) -> Any:
        if when(*args):
            seen[0] += 1
            if seen[0] == call:
                raise OSError(errno.EIO, "injected")
        return step(*args)

    monkeypatch.setattr(boundary_module, name, failing)


# --- the default decision writer (research R8) --------------------------------------------------------------


def test_default_writer_renders_a_decision_through_the_record_store_and_refuses_a_duplicate_id(
    lamp_arm: Path,
) -> None:
    writer = RecordStoreDecisionWriter(lamp_arm)
    decision = the_decision(lamp_arm)
    renamed = boundary_module._with_id(decision, NEW_ID)

    path, text = writer.render(renamed)

    assert path == NEW_DECISION
    front, body = split_front_matter(text)
    assert front["id"] == NEW_ID
    assert body == decision.body
    (lamp_arm / documents.decision_path(f"{NEW_ID}-another-slug.md")).write_text(text, encoding="utf-8")
    with pytest.raises(RecordError) as caught:
        writer.render(renamed)
    assert caught.value.code == "decision.duplicate"
    assert "STUB(bhn-6en6)" in (RecordStoreDecisionWriter.__doc__ or "")


# --- the commit point --------------------------------------------------------------------------------------


def test_boundary_writes_the_decision_then_the_effect_with_private_flow_files(lamp_arm: Path) -> None:
    original = (lamp_arm / PRODUCT).read_bytes()
    text = moved_text(lamp_arm)
    previous_umask = os.umask(0)  # the modes come from fchmod, not from the umask
    try:
        outcome = write(lamp_arm, text)
    finally:
        os.umask(previous_umask)

    assert outcome.written and outcome.decision_id == NEW_ID and outcome.findings == ()
    assert decisions_with(lamp_arm, NEW_ID) == [Path(NEW_DECISION).name]
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.done}
    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.effective}
    kept = lamp_arm / FLOW / "settled" / NEW_ID / f"{PRODUCT}.flow-prev-{NEW_ID}"
    assert kept.read_bytes() == original
    assert stat.S_IMODE((lamp_arm / NEW_DECISION).stat().st_mode) == 0o644
    flow = lamp_arm / FLOW
    for entry in [flow, *flow.rglob("*")]:
        if entry.is_file() and ".flow-" in entry.name:
            continue  # a set-aside record file keeps its own mode, as it keeps its bytes
        expected = 0o700 if entry.is_dir() else 0o600
        assert stat.S_IMODE(entry.stat().st_mode) == expected, entry.relative_to(lamp_arm)


def test_boundary_commit_one_winner(lamp_arm: Path) -> None:
    """Two writers whose flock doesn't reach each other read the same state and race for one id: the
    no-replace rename publishes exactly one commit."""
    texts = [moved_text(lamp_arm, "first"), moved_text(lamp_arm, "second")]
    barrier = _SPAWN.Barrier(2)
    results: Any = _SPAWN.Queue()

    racers = [_SPAWN.Process(target=_race, args=(lamp_arm, text, barrier, results)) for text in texts]
    for racer in racers:
        racer.start()
    outcomes = sorted((results.get(timeout=60) for _ in racers), key=lambda found: found[1] is None)
    for racer in racers:
        racer.join(30)

    (winner, won, _), (loser, lost, lost_codes) = outcomes
    assert (won, lost, lost_codes) == (NEW_ID, None, [CONFLICT])
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == winner
    assert loser.encode() not in b"".join(files_under(lamp_arm).values())
    assert list(commit_states(lamp_arm)) == [NEW_ID]
    assert decisions_with(lamp_arm, NEW_ID) == [Path(NEW_DECISION).name]


def test_boundary_conflict(lamp_arm: Path) -> None:
    """A hand edit, which takes no flock, between the read and the commit refuses the commit."""
    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / PRODUCT).write_text(moved_text(lamp_arm, "a hand edit"), encoding="utf-8")
        before = files_under(lamp_arm)
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, PRODUCT)]
    assert commit_states(lamp_arm) == {}
    assert {
        path: data for path, data in files_under(lamp_arm).items() if not path.startswith(".benchhand")
    } == {path: data for path, data in before.items() if not path.startswith(".benchhand")}


def test_boundary_parent_mismatch(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Writers the flock doesn't reach: a call whose parent went stale derives a taken id and is refused."""
    monkeypatch.setattr(boundary_module, "flow_lock", _unlocked)
    boundary, decision = make_boundary(lamp_arm), the_decision(lamp_arm)
    with boundary.write([PRODUCT]) as before_first:
        assert write(lamp_arm, moved_text(lamp_arm)).decision_id == NEW_ID
        with boundary.write([PRODUCT]) as after_first:
            assert write(lamp_arm, moved_text(lamp_arm, "again")).decision_id == "DR-012"
            before = files_under(lamp_arm)
            for stale in (before_first, after_first):
                outcome = stale.commit(decision, {PRODUCT: moved_text(lamp_arm, "stale")})
                assert not outcome.written and codes(outcome) == {CONFLICT}

    assert list(commit_states(lamp_arm)) == [NEW_ID, "DR-012"]  # no stale call took DR-013
    assert files_under(lamp_arm) == before


def test_a_second_writer_blocks_from_the_first_read_until_done(lamp_arm: Path) -> None:
    """The flock is held from the read of the parent through .done: a writer that asks for it in between
    enters only after the first write is done, and never between its read and its commit."""
    trying, entered = _SPAWN.Event(), _SPAWN.Event()
    results: Any = _SPAWN.Queue()
    decision = the_decision(lamp_arm)
    second = _SPAWN.Process(target=_writer_between, args=(lamp_arm, trying, entered, results))
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        second.start()
        assert trying.wait(60)  # the second writer is asking for the flock
        assert not entered.wait(2)  # and doesn't get it while this write holds it
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    seen, second_id = results.get(timeout=60), results.get(timeout=60)
    second.join(30)
    assert outcome.decision_id == NEW_ID
    assert seen == [(NEW_ID, CommitState.done.value)]  # it entered after .done
    assert second_id == "DR-012"


def test_boundary_decision_file_at_id(lamp_arm: Path) -> None:
    decision = the_decision(lamp_arm)
    by_hand = documents.decision_path(f"{NEW_ID}-written-by-hand.md")
    product = (lamp_arm / PRODUCT).read_bytes()
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / by_hand).write_bytes((lamp_arm / documents.decision_path(SOURCE)).read_bytes())
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, by_hand)]
    assert commit_states(lamp_arm) == {}
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert decisions_with(lamp_arm, NEW_ID) == [Path(by_hand).name]


# --- failure and recovery -----------------------------------------------------------------------------------


def _recovered_once(root: Path, text: str) -> None:
    """The next boundary call's recovery completes the commit with exactly one decision, reported apart."""
    recovery = make_boundary(root).recover()
    assert recovery is not None
    assert (recovery.decision_id, recovery.state, recovery.findings) == (NEW_ID, CommitState.done, ())
    assert decisions_with(root, NEW_ID) == [Path(NEW_DECISION).name]
    assert (root / PRODUCT).read_text(encoding="utf-8") == text
    assert ignored_decisions(root) == frozenset()
    assert make_boundary(root).recover() is None


def _pending(root: Path, original: bytes, decision_written: bool) -> None:
    """A fresh read finds the old state in force and the decision pending."""
    assert ignored_decisions(root) == {NEW_ID}
    assert (root / PRODUCT).read_bytes() == original
    assert decisions_with(root, NEW_ID) == ([Path(NEW_DECISION).name] if decision_written else [])


def test_boundary_failure_before_publish(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    fail_at_call(monkeypatch, "publish", 1)

    with pytest.raises(OSError):
        write(lamp_arm, text)

    assert commit_states(lamp_arm) == {}
    assert (lamp_arm / PRODUCT).read_bytes() == original
    assert decisions_with(lamp_arm, NEW_ID) == []
    monkeypatch.undo()
    retried = write(lamp_arm, text)
    assert (retried.decision_id, retried.recovery) == (NEW_ID, None)
    assert decisions_with(lamp_arm, NEW_ID) == [Path(NEW_DECISION).name]


def test_boundary_failure_after_publish(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    fail_at_call(monkeypatch, "settle", 1)

    with pytest.raises(OSError):
        write(lamp_arm, text)

    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    _pending(lamp_arm, original, decision_written=False)
    monkeypatch.undo()
    _recovered_once(lamp_arm, text)


def test_boundary_failure_after_decision(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    fail_at_call(monkeypatch, "settle", 2)

    with pytest.raises(OSError):
        write(lamp_arm, text)

    _pending(lamp_arm, original, decision_written=True)
    monkeypatch.undo()
    _recovered_once(lamp_arm, text)


def _done_mark(_root: Path, _key: str, state: CommitState) -> bool:
    return state is CommitState.done


def test_boundary_failure_after_effect(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = moved_text(lamp_arm)
    fail_at_call(monkeypatch, "mark", 1, when=_done_mark)

    with pytest.raises(OSError):
        write(lamp_arm, text)

    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text
    assert decisions_with(lamp_arm, NEW_ID) == [Path(NEW_DECISION).name]
    monkeypatch.undo()
    _recovered_once(lamp_arm, text)


def test_boundary_crash_before_done_effective(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fail_at_call(monkeypatch, "mark", 1, when=_done_mark)

    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))

    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.effective}
    assert ignored_decisions(lamp_arm) == frozenset()


def test_boundary_done_survives_edit(lamp_arm: Path) -> None:
    assert write(lamp_arm, moved_text(lamp_arm)).written
    (lamp_arm / PRODUCT).write_text(moved_text(lamp_arm, "a hand edit after the flow"), encoding="utf-8")

    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.effective}
    assert make_boundary(lamp_arm).recover() is None
    assert ignored_decisions(lamp_arm) == frozenset()


def test_recovery_supersedes_a_commit_whose_target_changed_and_writes_nothing(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_at_call(monkeypatch, "settle", 2)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    monkeypatch.undo()
    edited = moved_text(lamp_arm, "a record-tool save before recovery").encode()
    (lamp_arm / PRODUCT).write_bytes(edited)

    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        recovery = session.state.recovery
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert recovery is not None and recovery.state is CommitState.superseded
    assert [(finding.code, finding.path) for finding in recovery.findings] == [(CONFLICT, PRODUCT)]
    assert decision_statuses(lamp_arm) == {
        NEW_ID: DecisionStatus.superseded,
        "DR-012": DecisionStatus.effective,
    }
    assert outcome.decision_id == "DR-012"  # no gap, no reuse
    assert outcome.recovery == recovery  # reported apart from the call's own outcome


# --- the swap -----------------------------------------------------------------------------------------------


def _occupy_rename(
    monkeypatch: pytest.MonkeyPatch, call: int, before: Callable[[int], None] = lambda _: None
) -> list[str]:
    """Place a file at the destination of the swap's `call`-th rename, just before it runs; give its name."""
    rename = swap_module.rename_noreplace
    seen = [0]
    occupied: list[str] = []

    def occupying(src_fd: int, src: str, dst_fd: int, dst: str) -> None:
        seen[0] += 1
        before(seen[0])
        if seen[0] == call:
            occupant = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=dst_fd)
            os.write(occupant, b"another writer's bytes\n")
            os.close(occupant)
            occupied.append(dst)
        rename(src_fd, src, dst_fd, dst)

    monkeypatch.setattr(swap_module, "rename_noreplace", occupying)
    return occupied


def _assert_stopped(root: Path, outcome: WriteOutcome, occupied: str) -> None:
    """The call stopped at a conflict, left the occupant in place, and named each file of the target."""
    assert not outcome.written and codes(outcome) == {CONFLICT}
    assert commit_states(root) == {NEW_ID: CommitState.superseded}
    named = {finding.path or "" for finding in outcome.findings}
    [folder] = {Path(path).parent for path in named}
    assert (root / folder / occupied).read_bytes() == b"another writer's bytes\n"
    targets = {Path(path).name.split(".flow-")[0] for path in named}
    present = {
        (folder / entry).as_posix()
        for entry in os.listdir(root / folder)
        if any(entry == target or entry.startswith(f"{target}.flow-") for target in targets)
    }
    assert named == present


@pytest.mark.parametrize("call", [1, 2, 3], ids=["decision-install", "effect-set-aside", "effect-install"])
def test_swap_never_overwrites(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, call: int) -> None:
    original = (lamp_arm / PRODUCT).read_bytes()
    occupied = _occupy_rename(monkeypatch, call)

    outcome = write(lamp_arm, moved_text(lamp_arm))

    _assert_stopped(lamp_arm, outcome, Path(occupied[0]).name)
    assert (
        original in files_under(lamp_arm / documents.HW).values()
    )  # the base is kept, at the target or aside


@pytest.mark.parametrize("call", [3, 4], ids=["rollback-set-aside", "rollback-put-back"])
def test_swap_never_overwrites_in_a_rollback(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, call: int
) -> None:
    saved = moved_text(lamp_arm, "a save that landed before the swap").encode()

    def save_before_set_aside(seen: int) -> None:
        if seen == 2:  # the effect's set-aside: a writer that doesn't take the flock saves just before it
            (lamp_arm / PRODUCT).write_bytes(saved)

    occupied = _occupy_rename(monkeypatch, call + 1, save_before_set_aside)

    outcome = write(lamp_arm, moved_text(lamp_arm))

    _assert_stopped(lamp_arm, outcome, Path(occupied[0]).name)
    assert saved in files_under(lamp_arm / documents.HW).values()


def test_swap_rolls_back_a_save_that_landed_before_it(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = moved_text(lamp_arm, "a save that landed before the swap").encode()

    def save_before_set_aside(seen: int) -> None:
        if seen == 2:
            (lamp_arm / PRODUCT).write_bytes(saved)

    _occupy_rename(monkeypatch, 0, save_before_set_aside)

    outcome = write(lamp_arm, moved_text(lamp_arm))

    assert codes(outcome) == {CONFLICT}
    assert (lamp_arm / PRODUCT).read_bytes() == saved
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.superseded}
    assert ignored_decisions(lamp_arm) == {NEW_ID}


def test_open_writer_after_cleanup_keeps_bytes(lamp_arm: Path) -> None:
    original = (lamp_arm / PRODUCT).read_bytes()
    text = moved_text(lamp_arm)
    with (lamp_arm / PRODUCT).open("ab") as held:
        assert write(lamp_arm, text).written
        held.write(b"# written through the old handle\n")

    kept = lamp_arm / FLOW / "settled" / NEW_ID / f"{PRODUCT}.flow-prev-{NEW_ID}"
    assert kept.read_bytes() == original + b"# written through the old handle\n"
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text


def test_settled_pruned_after_retention(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert write(lamp_arm, moved_text(lamp_arm)).written
    settled = lamp_arm / FLOW / "settled" / NEW_ID
    later = time.time() + (SETTLED_RETENTION_DAYS + 1) * 86_400
    with flow_lock(lamp_arm):
        assert prune(lamp_arm, time.time()) == ()
    fail_at_call(monkeypatch, "settle", 1)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm, "unsettled"))
    monkeypatch.undo()

    with flow_lock(lamp_arm):
        assert prune(lamp_arm, later) == ()  # a commit is unsettled: the flow isn't idle
    assert settled.is_dir()
    make_boundary(lamp_arm).recover()  # recovery settles DR-012
    with flow_lock(lamp_arm):
        assert NEW_ID in prune(lamp_arm, later)
    assert not settled.exists()


# --- one writer at a time -----------------------------------------------------------------------------------


def test_flock_held_through_done(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    go, started, finished = _SPAWN.Event(), _SPAWN.Event(), _SPAWN.Event()
    results: Any = _SPAWN.Queue()
    second = _SPAWN.Process(target=_second_writer, args=(lamp_arm, go, started, finished, results))
    second.start()  # a fresh process: the patch below doesn't reach it
    at_done, release = threading.Event(), threading.Event()
    mark = boundary_module.mark

    def held_mark(root: Path, key: str, state: CommitState) -> None:
        if state is CommitState.done:
            at_done.set()
            release.wait(30)
        mark(root, key, state)

    monkeypatch.setattr(boundary_module, "mark", held_mark)
    first = threading.Thread(target=write, args=(lamp_arm, moved_text(lamp_arm)))
    saved_text = moved_text(lamp_arm, "a record-store save")
    save = threading.Thread(target=save_document_text, args=(lamp_arm, documents.PRODUCT, saved_text))
    first.start()
    assert at_done.wait(30)
    go.set()
    save.start()
    assert started.wait(30)
    time.sleep(0.5)

    assert not finished.is_set() and save.is_alive()  # both wait for the flock the first call holds
    release.set()
    first.join(30)
    save.join(30)
    second.join(30)
    assert results.get(timeout=5) == "DR-012"
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == saved_text
    assert sorted(os.listdir(lamp_arm / FLOW)) == [".lock", "commits", "settled"]
    assert (lamp_arm / FLOW / ".lock").read_bytes() == b""  # it names no owner


# --- confined files (FR-062) --------------------------------------------------------------------------------


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "secret.yaml").write_bytes(b"outside: true\n")
    return folder


def refused(root: Path, path: str) -> str:
    with pytest.raises(FlowFileError) as caught:
        read_confined(root, path)
    finding = caught.value.finding()
    assert "outside: true" not in finding.message and str(root) not in finding.message
    return caught.value.code


def test_read_escapes_project_root(lamp_arm: Path, outside: Path) -> None:
    (lamp_arm / "hw" / "linked.yaml").symlink_to(outside / "secret.yaml")

    assert refused(lamp_arm, "../outside/secret.yaml") == OUTSIDE_ROOT
    assert refused(lamp_arm, str(outside / "secret.yaml")) == OUTSIDE_ROOT
    assert refused(lamp_arm, "hw/linked.yaml") == OUTSIDE_ROOT
    with pytest.raises(FlowFileError), make_boundary(lamp_arm).write(["hw/linked.yaml"]):
        pass


def test_read_escapes_provider_package(tmp_path: Path, outside: Path) -> None:
    package = tmp_path / "provider"
    (package / "policy").mkdir(parents=True)
    (package / "policy" / "contribution.yaml").write_bytes(b"inside: true\n")
    (package / "policy" / "linked.yaml").symlink_to(outside / "secret.yaml")

    assert read_confined(package, "policy/contribution.yaml") == b"inside: true\n"
    assert refused(package, "policy/../../outside/secret.yaml") == OUTSIDE_ROOT
    assert refused(package, "policy/linked.yaml") == OUTSIDE_ROOT


def test_read_through_symlinked_parent(lamp_arm: Path, outside: Path) -> None:
    (lamp_arm / "hw" / "linked").symlink_to(outside, target_is_directory=True)

    assert refused(lamp_arm, "hw/linked/secret.yaml") == OUTSIDE_ROOT


def test_read_non_regular_file(lamp_arm: Path) -> None:
    os.mkfifo(lamp_arm / "hw" / "pipe.yaml")

    assert refused(lamp_arm, "hw/pipe.yaml") == NOT_REGULAR
    assert refused(lamp_arm, "hw/parts") == NOT_REGULAR


def test_write_to_symlink_target(lamp_arm: Path, outside: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish = boundary_module.publish
    linked = lamp_arm / PRODUCT

    def published_then_linked(root: Path, assembly: str, key: str) -> None:
        publish(root, assembly, key)
        linked.unlink()
        linked.symlink_to(outside / "secret.yaml")

    monkeypatch.setattr(boundary_module, "publish", published_then_linked)

    outcome = write(lamp_arm, moved_text(lamp_arm))

    assert [(finding.code, finding.path) for finding in outcome.findings] == [(OUTSIDE_ROOT, PRODUCT)]
    assert linked.is_symlink() and os.readlink(linked) == str(outside / "secret.yaml")
    assert files_under(outside) == {"secret.yaml": b"outside: true\n"}
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.superseded}


def test_write_through_symlinked_parent(lamp_arm: Path, outside: Path) -> None:
    decision = the_decision(lamp_arm)
    decisions = lamp_arm / documents.DECISIONS_DIR
    product = (lamp_arm / PRODUCT).read_bytes()
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        decisions.rename(lamp_arm / "hw" / "decisions-moved")
        decisions.symlink_to(outside, target_is_directory=True)
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [finding.code for finding in outcome.findings] == [OUTSIDE_ROOT]
    assert files_under(outside) == {"secret.yaml": b"outside: true\n"}
    assert decisions.is_symlink() and (lamp_arm / PRODUCT).read_bytes() == product
    assert commit_states(lamp_arm) == {}


# --- work bounds (spec 007, FR-041) -------------------------------------------------------------------------


def small_document_bound(monkeypatch: pytest.MonkeyPatch, value: int) -> WorkLimit:
    """Patch the record store's `record.max_document_bytes` to `value`, as test_work_bounds does."""
    limit = WorkLimit("record.max_document_bytes", value, "bytes")
    monkeypatch.setattr(store, "MAX_DOCUMENT_BYTES", limit)
    return limit


def test_a_confined_read_takes_the_record_document_bound(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limit = small_document_bound(monkeypatch, 64)
    (lamp_arm / "hw" / "at-the-limit.yaml").write_bytes(b"#" * limit.value)
    (lamp_arm / "hw" / "past-the-limit.yaml").write_bytes(b"#" * (limit.value + 1))

    assert read_confined(lamp_arm, "hw/at-the-limit.yaml") == b"#" * limit.value
    with pytest.raises(RecordTooLargeError) as caught:
        read_confined(lamp_arm, "hw/past-the-limit.yaml")
    assert caught.value.code == "record.too_large"


def test_a_target_grown_past_its_bound_refuses_the_write_and_keeps_its_bytes(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decision = the_decision(lamp_arm)
    size = (lamp_arm / PRODUCT).stat().st_size
    small_document_bound(monkeypatch, size + 100)
    grown = (lamp_arm / PRODUCT).read_bytes() + b"#" * 200

    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / PRODUCT).write_bytes(grown)  # a save that takes no flock
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [(finding.code, finding.path) for finding in outcome.findings] == [("record.too_large", PRODUCT)]
    assert (lamp_arm / PRODUCT).read_bytes() == grown
    assert commit_states(lamp_arm) == {}
