# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow write boundary, its swap and its confined files (spec 001, FR-061, FR-062, research R17)."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import fcntl
import multiprocessing
import os
import shutil
import stat
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.record.decision_schema import MigratedGate
from benchhand_core.flow import boundary as boundary_module
from benchhand_core.flow import commits as commits_module
from benchhand_core.flow import swap as swap_module
from benchhand_core.flow.boundary import (
    CONFLICT,
    MIGRATED_GATE,
    DecisionStatus,
    WriteBoundary,
    WriteOutcome,
    decision_statuses,
    effective_text,
    ignored_decisions,
)
from benchhand_core.flow.commits import SETTLED_RETENTION_DAYS, CommitState, commit_states, prune
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.files import NOT_REGULAR, OUTSIDE_ROOT, FlowFileError, read_confined
from benchhand_core.record import documents, store
from benchhand_core.record.errors import AncestryUnprotectedError, RecordTooLargeError, WorkLimit
from benchhand_core.record.formats import split_front_matter
from benchhand_core.record.model import Decision
from benchhand_core.record.store import flow_lock, read_decision
from benchhand_core.storage.ancestry import Held
from benchhand_core.storage.bounds import Budgets

PRODUCT = documents.PRODUCT.path
SOURCE = "DR-003-press-fit-pivot-pins.md"  # the lamp-arm decision each write records again, under a new id
NEW_ID = "DR-011"  # one more than lamp-arm's highest, DR-010
NEW_DECISION = documents.decision_path(f"{NEW_ID}-press-fit-pivot-pins.md")
FLOW = ".benchhand/flow"
# a child process starts fresh: no thread of the test process and no monkeypatch reaches it
_SPAWN = multiprocessing.get_context("spawn")


def make_boundary(root: Path) -> WriteBoundary:
    return WriteBoundary(root, RecordStoreDecisionWriter())


def small_budgets(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    """Lower the registry's walk budgets `values` for every `Budgets.from_registry` call from now on."""
    real = Budgets.from_registry

    def from_registry(*args: Any, **kwargs: Any) -> Budgets:
        return dataclasses.replace(real(*args, **kwargs), **values)

    monkeypatch.setattr(Budgets, "from_registry", from_registry)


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
    other racer. Both pass every check, then meet at the barrier right before the publish, so their no-replace
    renames collide; it reports whether its publish found the id taken."""
    setattr(boundary_module, "flow_lock", _unlocked)  # noqa: B010 - this process only
    publish, collided = boundary_module.publish, [False]

    def publish_together(at: Path, assembly: str, key: str) -> None:
        barrier.wait()
        try:
            publish(at, assembly, key)
        except FileExistsError:
            collided[0] = True
            raise

    setattr(boundary_module, "publish", publish_together)  # noqa: B010 - this process only
    boundary, decision = make_boundary(root), the_decision(root)
    with boundary.write([PRODUCT]) as session:
        outcome = session.commit(decision, {PRODUCT: text})
    results.put((text, outcome.decision_id, sorted(codes(outcome)), collided[0]))


def _flock_probe(root: Path, asks: Any, answers: Any) -> None:
    """A process of its own that answers each ask with whether another process holds the flow flock: a
    non-blocking flock on its own open of `.benchhand/flow/.lock`, released at once when it gets it."""
    while asks.get() == "probe":
        fd = os.open(root / FLOW / ".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            answers.put(True)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
            answers.put(False)
        finally:
            os.close(fd)


class FlockProbe:
    """Asks `_flock_probe` in its own process whether the flow flock is held, and waits for its answer."""

    def __init__(self, root: Path) -> None:
        self._asks: Any = _SPAWN.Queue()
        self._answers: Any = _SPAWN.Queue()
        self._process = _SPAWN.Process(target=_flock_probe, args=(root, self._asks, self._answers))
        self._process.start()

    def held(self) -> bool:
        self._asks.put("probe")
        return self._answers.get(timeout=60)

    def stop(self) -> None:
        self._asks.put("stop")
        self._process.join(30)


@pytest.fixture
def flock_probe(lamp_arm: Path) -> Iterator[FlockProbe]:
    with flow_lock(lamp_arm):
        pass  # the lock file exists for the probe to open
    probe = FlockProbe(lamp_arm)
    yield probe
    probe.stop()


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


def test_default_writer_renders_a_new_decision_through_the_record_store(lamp_arm: Path) -> None:
    """The writer checks and renders; whether a file already holds the id is the boundary's check."""
    writer = RecordStoreDecisionWriter()
    decision = the_decision(lamp_arm)
    renamed = boundary_module._with_id(decision, NEW_ID)

    path, text = writer.render(renamed)

    assert path == NEW_DECISION
    front, body = split_front_matter(text)
    assert front["id"] == NEW_ID
    assert body == decision.body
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

    (winner, won, _, _), (loser, lost, lost_codes, collided) = outcomes
    assert (won, lost, lost_codes, collided) == (NEW_ID, None, [CONFLICT], True)  # the rename collided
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


def test_a_decision_carrying_a_migrated_gate_is_refused_and_nothing_is_written(lamp_arm: Path) -> None:
    """Only record migrate writes the migrated_gate trace (spec 012, FR-053), so a flow write that carries one is
    refused with a fixed message that quotes neither the trace nor the decision, and writes nothing."""
    decision = the_decision(lamp_arm)
    trace = MigratedGate.model_validate({"from": "layout", "to": "parts"})
    traced = dataclasses.replace(decision, front=decision.front.model_copy(update={"migrated_gate": trace}))
    before = {p: d for p, d in files_under(lamp_arm).items() if not p.startswith(FLOW)}
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        outcome = session.commit(traced, {PRODUCT: moved_text(lamp_arm)})

    assert not outcome.written
    assert [(f.code, f.path, f.message) for f in outcome.findings] == [
        (MIGRATED_GATE, documents.DECISIONS_DIR, boundary_module._MIGRATED_GATE)
    ]
    assert commit_states(lamp_arm) == {}
    assert {p: d for p, d in files_under(lamp_arm).items() if not p.startswith(FLOW)} == before
    assert write(lamp_arm, moved_text(lamp_arm)).decision_id == NEW_ID  # the same decision without it writes


def test_boundary_parent_mismatch(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Writers the flock doesn't reach: a call whose parent another write settled after it read is refused as
    stale, naming the commit now last settled."""
    monkeypatch.setattr(boundary_module, "flow_lock", _unlocked)
    boundary, decision = make_boundary(lamp_arm), the_decision(lamp_arm)
    with boundary.write([PRODUCT]) as before_first:
        assert write(lamp_arm, moved_text(lamp_arm)).decision_id == NEW_ID
        with boundary.write([PRODUCT]) as after_first:
            assert write(lamp_arm, moved_text(lamp_arm, "again")).decision_id == "DR-012"
            before = files_under(lamp_arm)
            for stale in (before_first, after_first):
                outcome = stale.commit(decision, {PRODUCT: moved_text(lamp_arm, "stale")})
                assert [(finding.path, finding.message) for finding in outcome.findings] == [
                    (f"{FLOW}/commits/DR-012", boundary_module._STALE_PARENT)
                ]

    assert list(commit_states(lamp_arm)) == [NEW_ID, "DR-012"]  # no stale call took DR-013
    assert files_under(lamp_arm) == before


def test_boundary_taken_id(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Writers the flock doesn't reach: another write published the id and stopped before settling it, so the
    parent is unchanged but the id is taken; the call is refused and writes nothing."""
    monkeypatch.setattr(boundary_module, "flow_lock", _unlocked)
    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        with monkeypatch.context() as crashing:
            fail_at_call(crashing, "settle", 1)
            with pytest.raises(OSError):
                write(lamp_arm, moved_text(lamp_arm, "published, then stopped"))
        before = files_under(lamp_arm)
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [(finding.path, finding.message) for finding in outcome.findings] == [
        (f"{FLOW}/commits/{NEW_ID}", boundary_module._TAKEN)
    ]
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    assert files_under(lamp_arm) == before


def test_the_flock_is_held_from_the_read_through_done(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, flock_probe: FlockProbe
) -> None:
    """A process of its own probes the flock without blocking: it is held after the read, while the commit
    is marked done and while recovery runs, and free once the write ends. The lock file names no owner."""
    held: dict[str, bool] = {}
    mark, recover = boundary_module.mark, WriteBoundary._recover

    def probed_mark(root: Path, key: str, state: CommitState) -> None:
        if state is CommitState.done:
            held["done"] = flock_probe.held()
        mark(root, key, state)

    def probed_recover(self: WriteBoundary) -> Any:
        held.setdefault("recovery", flock_probe.held())
        return recover(self)

    monkeypatch.setattr(boundary_module, "mark", probed_mark)
    monkeypatch.setattr(WriteBoundary, "_recover", probed_recover)
    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        held["read"] = flock_probe.held()
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})
    held["after"] = flock_probe.held()
    del held["recovery"]
    make_boundary(lamp_arm).recover()

    assert outcome.decision_id == NEW_ID
    assert held == {"recovery": True, "read": True, "done": True, "after": False}
    assert not flock_probe.held()
    assert sorted(os.listdir(lamp_arm / FLOW)) == [".lock", "commits", "settled"]
    assert (lamp_arm / FLOW / ".lock").read_bytes() == b""  # it names no owner


def _changed_decision(root: Path) -> Decision:
    decision = read_decision(root, SOURCE)
    return dataclasses.replace(decision, body=f"{decision.body}\nA save changes this decision.\n")


@pytest.mark.parametrize("save", ["save_decision", "save_record"])
def test_a_record_save_holds_the_flock_from_its_checks_through_its_replace(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, flock_probe: FlockProbe, save: str
) -> None:
    """A save checks a decision id is free and replaces the file inside one hold of the flow flock, so a flow
    write can't publish the id between them."""
    seen: dict[str, list[bool]] = {"check": [], "replace": []}
    check, replace = store._check_one_file_per_decision, store._replace_through

    def probed_check(*args: Any) -> None:
        seen["check"].append(flock_probe.held())
        check(*args)

    def probed_replace(*args: Any) -> None:
        seen["replace"].append(flock_probe.held())
        replace(*args)

    monkeypatch.setattr(store, "_check_one_file_per_decision", probed_check)
    monkeypatch.setattr(store, "_replace_through", probed_replace)
    if save == "save_decision":
        store.save_decision(lamp_arm, _changed_decision(lamp_arm))
    else:
        record = store.load_record(lamp_arm)
        key = next(key for key, decision in record.decisions.items() if decision.slug in SOURCE)
        record.decisions[key] = _changed_decision(lamp_arm)
        store.save_record(lamp_arm, record)

    assert seen["check"] and seen["replace"]
    assert all(seen["check"]) and all(seen["replace"])
    assert not flock_probe.held()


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


def test_a_recovery_conflict_refuses_the_call_and_writes_nothing_of_its_own(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recovery supersedes a commit whose target changed before it finished; the call that recovered it
    returns that conflict and makes no write of its own (FR-061). The next call writes the id after it."""
    fail_at_call(monkeypatch, "settle", 2)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    monkeypatch.undo()
    edited = moved_text(lamp_arm, "a record-tool save before recovery").encode()
    (lamp_arm / PRODUCT).write_bytes(edited)

    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        recovery = session.state.recovery
        before = files_under(lamp_arm)
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert recovery is not None and recovery.state is CommitState.superseded
    assert [(finding.code, finding.path) for finding in recovery.findings] == [(CONFLICT, PRODUCT)]
    assert (outcome.decision_id, outcome.findings, outcome.recovery) == (None, recovery.findings, recovery)
    assert files_under(lamp_arm) == before
    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.superseded}
    assert (lamp_arm / PRODUCT).read_bytes() == edited
    assert write(lamp_arm, moved_text(lamp_arm)).decision_id == "DR-012"  # no gap, no reuse


# --- the swap -----------------------------------------------------------------------------------------------


def _occupy_rename(
    monkeypatch: pytest.MonkeyPatch, call: int, before: Callable[[int], None] = lambda _: None
) -> list[str]:
    """Place a file at the destination of the swap's `call`-th rename, just before it runs; give its name."""
    rename = swap_module.rename_noreplace
    seen = [0]
    occupied: list[str] = []

    def occupying(source: Held, src: str, target: Held, dst: str) -> None:
        seen[0] += 1
        before(seen[0])
        if seen[0] == call:
            occupant = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=target.fd)
            os.write(occupant, b"another writer's bytes\n")
            os.close(occupant)
            occupied.append(dst)
        rename(source, src, target, dst)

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
        original in files_under(lamp_arm / documents.DESIGN).values()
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
    assert saved in files_under(lamp_arm / documents.DESIGN).values()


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


# --- folders another local user could change (spec 003, FR-063; ADR-0025) ------------------------------------

UNPROTECTED = "storage.ancestry_unprotected"


def test_pruning_removes_nothing_inside_a_shared_folder_below_the_settled_commit(lamp_arm: Path) -> None:
    """Round 1, finding 3: the removal walks the tree descriptor by descriptor and checks each folder's chain
    before it unlinks in it. A group-writable folder inside an old settled commit stops the prune with the choke
    point's refusal, and what that folder holds is kept, byte for byte."""
    assert write(lamp_arm, moved_text(lamp_arm)).written
    settled = lamp_arm / FLOW / "settled" / NEW_ID
    shared = settled / "design" / "shared"
    shared.mkdir(parents=True)
    (shared / "kept.yaml").write_bytes(b"kept\n")
    shared.chmod(0o775)
    later = time.time() + (SETTLED_RETENTION_DAYS + 1) * 86_400
    with flow_lock(lamp_arm), pytest.raises(AncestryUnprotectedError) as caught:
        prune(lamp_arm, later)
    assert caught.value.code == UNPROTECTED and str(lamp_arm) not in caught.value.message
    assert (shared / "kept.yaml").read_bytes() == b"kept\n"


def test_a_discarded_assembly_keeps_what_a_shared_folder_inside_it_holds(lamp_arm: Path) -> None:
    """The assembly cleanup takes the same walk: a group-writable folder inside the assembly isn't emptied."""
    commits = lamp_arm / FLOW / "commits"
    commits.mkdir(parents=True, mode=0o700)
    shared = commits / ".assembly-0123456789abcdef" / "prior"
    shared.mkdir(parents=True)
    (shared / "kept.yaml").write_bytes(b"kept\n")
    shared.chmod(0o775)
    with pytest.raises(AncestryUnprotectedError):
        commits_module.discard_assembly(lamp_arm, ".assembly-0123456789abcdef")
    assert (shared / "kept.yaml").read_bytes() == b"kept\n"


def test_a_protected_settled_tree_is_still_pruned_whole(lamp_arm: Path) -> None:
    assert write(lamp_arm, moved_text(lamp_arm)).written
    settled = lamp_arm / FLOW / "settled" / NEW_ID
    (settled / "design" / "deep" / "deeper").mkdir(parents=True)
    (settled / "design" / "deep" / "deeper" / "file").write_bytes(b"x")
    later = time.time() + (SETTLED_RETENTION_DAYS + 1) * 86_400
    with flow_lock(lamp_arm):
        assert prune(lamp_arm, later) == (NEW_ID,)
    assert not settled.exists()


def test_a_tree_past_the_removal_depth_refuses_the_prune_and_keeps_it_whole(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the registry's `storage.max_walk_depth` (lowered to 1 through `Budgets.from_registry`) the prune
    refuses with `storage.budget_exceeded` naming the budget, and removes nothing: the whole tree is counted
    before anything in it is unlinked (PR #207 round 5, finding 4)."""
    assert write(lamp_arm, moved_text(lamp_arm)).written
    small_budgets(monkeypatch, max_walk_depth=1)
    settled = lamp_arm / FLOW / "settled" / NEW_ID
    (settled / "a" / "b" / "c").mkdir(parents=True)
    before = files_under(settled)
    later = time.time() + (SETTLED_RETENTION_DAYS + 1) * 86_400
    with flow_lock(lamp_arm):
        try:
            prune(lamp_arm, later)
        except Exception as stopped:  # checked below, after the bytes
            refusal: Exception | None = stopped
        else:
            refusal = None
    assert files_under(settled) == before and (settled / "a" / "b" / "c").is_dir()
    assert type(refusal).__name__ == "WalkStopped", refusal
    finding = refusal.finding  # type: ignore[union-attr]
    assert finding.code == "storage.budget_exceeded" and "storage.max_walk_depth" in finding.message


def test_a_shared_effect_folder_supersedes_the_commit_with_the_finding(lamp_arm: Path) -> None:
    """Round 1, finding 4: a target below a group-writable folder is refused by the choke point after the publish.
    The commit is superseded and the call gives `storage.ancestry_unprotected` as its finding, nothing raised, no
    target written; a later recovery meets a settled commit and refuses nothing more."""
    product = (lamp_arm / PRODUCT).read_bytes()
    (lamp_arm / "design").chmod(0o775)
    outcome = write(lamp_arm, moved_text(lamp_arm))
    assert outcome.decision_id is None and codes(outcome) == {UNPROTECTED}
    assert all(str(lamp_arm) not in finding.message for finding in outcome.findings)
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.superseded}
    assert (lamp_arm / PRODUCT).read_bytes() == product and not (lamp_arm / NEW_DECISION).exists()
    assert make_boundary(lamp_arm).recover() is None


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
    (lamp_arm / "design" / "linked.yaml").symlink_to(outside / "secret.yaml")

    assert refused(lamp_arm, "../outside/secret.yaml") == OUTSIDE_ROOT
    assert refused(lamp_arm, str(outside / "secret.yaml")) == OUTSIDE_ROOT
    assert refused(lamp_arm, "design/linked.yaml") == OUTSIDE_ROOT
    with pytest.raises(FlowFileError), make_boundary(lamp_arm).write(["design/linked.yaml"]):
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
    (lamp_arm / "design" / "linked").symlink_to(outside, target_is_directory=True)

    assert refused(lamp_arm, "design/linked/secret.yaml") == OUTSIDE_ROOT


def test_read_non_regular_file(lamp_arm: Path) -> None:
    os.mkfifo(lamp_arm / "design" / "pipe.yaml")

    assert refused(lamp_arm, "design/pipe.yaml") == NOT_REGULAR
    assert refused(lamp_arm, "design/parts") == NOT_REGULAR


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
        decisions.rename(lamp_arm / "design" / "decisions-moved")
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
    (lamp_arm / "design" / "at-the-limit.yaml").write_bytes(b"#" * limit.value)
    (lamp_arm / "design" / "past-the-limit.yaml").write_bytes(b"#" * (limit.value + 1))

    assert read_confined(lamp_arm, "design/at-the-limit.yaml") == b"#" * limit.value
    with pytest.raises(RecordTooLargeError) as caught:
        read_confined(lamp_arm, "design/past-the-limit.yaml")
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


# --- review round 2 (PR #103) -------------------------------------------------------------------------------

TRIALS = documents.TRIALS.path


def _edit_before_settling(monkeypatch: pytest.MonkeyPatch, root: Path, path: str, data: bytes) -> None:
    """A save that takes no flock lands at `path` just before the boundary settles it."""
    settle = boundary_module.settle

    def saved_then_settled(at: Path, commit: Any, target: str) -> Any:
        if target == path:
            (root / path).write_bytes(data)
        return settle(at, commit, target)

    monkeypatch.setattr(boundary_module, "settle", saved_then_settled)


def _two_effects(root: Path) -> WriteOutcome:
    with make_boundary(root).write([PRODUCT, TRIALS]) as session:
        return session.commit(the_decision(root), {PRODUCT: moved_text(root), TRIALS: "trials: []\n"})


def test_the_boundary_reads_no_live_decision_file_and_refuses_one_at_the_new_id(
    lamp_arm: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No live decision file is opened through a reader that follows links: a link at the new decision's path
    refuses the call with `flow.write.conflict`, naming it, from the confined listing (research R8)."""

    def no_live_read(*_: Any) -> str:
        raise AssertionError("the flow read a live record file through a reader that follows links")

    decision = the_decision(lamp_arm)
    renamed = boundary_module._with_id(decision, NEW_ID)
    monkeypatch.setattr(store, "read_text", no_live_read)
    assert RecordStoreDecisionWriter().render(renamed)[0] == NEW_DECISION

    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / NEW_DECISION).symlink_to(outside / "secret.yaml")  # after the read: the id stays DR-011
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, NEW_DECISION)]
    assert files_under(outside) == {"secret.yaml": b"outside: true\n"}
    assert commit_states(lamp_arm) == {}


@dataclasses.dataclass(frozen=True)
class _HandSaveFirst:
    """A decision writer before whose rendering a hand save lands at the allocated decision's path."""

    root: Path

    def render(self, decision: Decision) -> tuple[str, str]:
        path, text = RecordStoreDecisionWriter().render(decision)
        (self.root / path).write_text("a hand save at the allocated path\n", encoding="utf-8")
        return path, text


def test_a_hand_save_at_the_allocated_decision_path_is_a_conflict(lamp_arm: Path) -> None:
    decision = the_decision(lamp_arm)
    product = (lamp_arm / PRODUCT).read_bytes()
    with WriteBoundary(lamp_arm, _HandSaveFirst(lamp_arm)).write([PRODUCT]) as session:
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})

    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, NEW_DECISION)]
    assert (lamp_arm / NEW_DECISION).read_text(encoding="utf-8") == "a hand save at the allocated path\n"
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert commit_states(lamp_arm) == {}


def test_a_conflict_at_a_later_effect_leaves_the_earlier_one_and_readers_take_its_prior_bytes(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The call stops at the conflict with every file where it is (FR-061, Occupied target and Recovery): the
    first effect keeps its new text, the commit is superseded, and a reader takes the prior bytes."""
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    _edit_before_settling(monkeypatch, lamp_arm, TRIALS, b"# a save that takes no flock\n")

    outcome = _two_effects(lamp_arm)

    assert not outcome.written and codes(outcome) == {CONFLICT}
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text
    assert (lamp_arm / TRIALS).read_bytes() == b"# a save that takes no flock\n"
    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.superseded}
    assert NEW_ID in ignored_decisions(lamp_arm)
    assert effective_text(lamp_arm, PRODUCT) == original
    assert effective_text(lamp_arm, TRIALS) == b"# a save that takes no flock\n"  # a later save reads as is
    assert make_boundary(lamp_arm).recover() is None
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text  # recovery overwrites nothing


def test_effective_text_is_the_file_once_the_commit_is_done(lamp_arm: Path) -> None:
    text = moved_text(lamp_arm)
    assert write(lamp_arm, text).written
    assert effective_text(lamp_arm, PRODUCT) == text.encode()
    assert effective_text(lamp_arm, TRIALS) is None


def _stopped_set_aside(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """Stop after the product was set aside and before its new bytes went in."""
    put = swap_module.put_new_bytes

    def stopped(target: Any) -> None:
        if target.path == PRODUCT:
            raise OSError(errno.EIO, "injected")
        put(target)

    monkeypatch.setattr(swap_module, "put_new_bytes", stopped)
    with pytest.raises(OSError):
        write(root, moved_text(root))


def _stopped_mid_rollback(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """A save lands before the set-aside; the swap installs, finds it, and stops after setting its own text
    aside as `.flow-new-*` and before putting the save back."""
    saved = moved_text(root, "a save that landed before the swap").encode()

    def save_before_set_aside(seen: int) -> None:
        if seen == 2:
            (root / PRODUCT).write_bytes(saved)

    _occupy_rename(monkeypatch, 0, save_before_set_aside)
    monkeypatch.setattr(swap_module, "_finish_rollback", _raise_eio)
    with pytest.raises(OSError):
        write(root, moved_text(root))


def _raise_eio(*_: Any) -> None:
    raise OSError(errno.EIO, "injected")


def _stopped_after_install(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    fail_at_call(monkeypatch, "mark", 1, when=_done_mark)
    with pytest.raises(OSError):
        write(root, moved_text(root))
    (root / documents.decision_path(f"{NEW_ID}-press-fit-pivot-pins.md")).unlink()  # so it isn't effective


@pytest.mark.parametrize(
    ("stop", "live"),
    [
        (_stopped_after_install, "the commit's text"),
        (_stopped_set_aside, "absent, set aside"),
        (_stopped_mid_rollback, "absent, mid-rollback"),
    ],
    ids=["new-text", "set-aside", "mid-rollback"],
)
def test_effective_text_gives_the_prior_bytes_while_the_commit_is_pending(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, stop: Callable[..., None], live: str
) -> None:
    original = (lamp_arm / PRODUCT).read_bytes()
    stop(monkeypatch, lamp_arm)
    monkeypatch.undo()

    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.pending}, live
    assert ((lamp_arm / PRODUCT).exists(), live.startswith("absent")) in {(True, False), (False, True)}
    assert effective_text(lamp_arm, PRODUCT) == original


def _occupy(marker: Path, occupant: str, outside: Path) -> None:
    """Put `occupant` at the marker's name: a link to a file holding the marker's bytes, a folder, or a file
    with other bytes."""
    if occupant == "symlink":
        (outside / "done").write_bytes(f"{NEW_ID} done\n".encode())
        marker.symlink_to(outside / "done")
    elif occupant == "directory":
        marker.mkdir()
    else:
        marker.write_bytes(b"")


@pytest.mark.parametrize("occupant", ["symlink", "directory", "other-bytes"])
def test_an_occupied_done_name_is_a_conflict_never_completion(
    lamp_arm: Path, outside: Path, monkeypatch: pytest.MonkeyPatch, occupant: str
) -> None:
    """A stop after the decision and before the effect, then something at `.done`: the commit is conflicted,
    its decision ignored, and recovery reports the marker instead of completing it."""
    original = (lamp_arm / PRODUCT).read_bytes()
    fail_at_call(monkeypatch, "settle", 2)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    monkeypatch.undo()
    _occupy(lamp_arm / FLOW / "commits" / NEW_ID / ".done", occupant, outside)

    assert commit_states(lamp_arm) == {NEW_ID: CommitState.conflicted}
    assert NEW_ID in ignored_decisions(lamp_arm)
    outcome = write(lamp_arm, moved_text(lamp_arm))

    assert outcome.recovery is not None and outcome.recovery.state is CommitState.conflicted
    assert not outcome.written
    assert (CONFLICT, f"{FLOW}/commits/{NEW_ID}/.done") in {(f.code, f.path) for f in outcome.findings}
    assert (lamp_arm / PRODUCT).read_bytes() == original
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.conflicted}


def test_a_done_name_occupied_during_the_write_leaves_the_effect_and_readers_take_its_prior_bytes(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    publish = boundary_module.publish

    def published_then_occupied(root: Any, assembly: str, key: str) -> None:
        publish(root, assembly, key)
        (lamp_arm / FLOW / "commits" / key / ".done").mkdir()

    monkeypatch.setattr(boundary_module, "publish", published_then_occupied)

    outcome = write(lamp_arm, text)

    assert not outcome.written
    assert (CONFLICT, f"{FLOW}/commits/{NEW_ID}/.done") in {(f.code, f.path) for f in outcome.findings}
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text
    assert decision_statuses(lamp_arm) == {NEW_ID: DecisionStatus.conflicted}
    assert effective_text(lamp_arm, PRODUCT) == original


def _folders_by_inode(root: Path) -> dict[tuple[int, int], str]:
    folders = [root, *(path for path in root.rglob("*") if path.is_dir() and not path.is_symlink())]
    return {(path.stat().st_dev, path.stat().st_ino): path.relative_to(root).as_posix() for path in folders}


def test_every_folder_a_write_adds_an_entry_to_is_synced_before_publish_and_done(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each new entry's folder and each folder made on the way, up to the project, is synced bottom-up: the
    assembly before the publish, the installed files before `.done`, both folders of a move into `settled/`."""
    synced: list[tuple[int, int]] = []
    seen: dict[str, frozenset[tuple[int, int]]] = {}
    fsync, publish, mark = os.fsync, boundary_module.publish, boundary_module.mark

    def recorded_fsync(fd: int) -> None:
        status = os.fstat(fd)
        if stat.S_ISDIR(status.st_mode):
            synced.append((status.st_dev, status.st_ino))
        fsync(fd)

    def recorded_publish(root: Path, assembly: str, key: str) -> None:
        seen["publish"] = frozenset(synced)
        publish(root, assembly, key)

    def recorded_mark(root: Path, key: str, state: CommitState) -> None:
        seen[state.value] = frozenset(synced)
        mark(root, key, state)
        synced.clear()  # what the move into settled/ syncs, apart from what came before it

    monkeypatch.setattr(os, "fsync", recorded_fsync)
    monkeypatch.setattr(boundary_module, "publish", recorded_publish)
    monkeypatch.setattr(boundary_module, "mark", recorded_mark)
    assert write(lamp_arm, moved_text(lamp_arm)).written
    names = _folders_by_inode(lamp_arm)
    at = {step: {names[key] for key in keys if key in names} for step, keys in seen.items()}
    at["end"] = {names[key] for key in synced if key in names}

    commit = f"{FLOW}/commits/{NEW_ID}"
    chain = {".", ".benchhand", FLOW, f"{FLOW}/commits"}
    assembly = {
        commit,
        f"{commit}/design",
        f"{commit}/design/decisions",
        f"{commit}/prior",
        f"{commit}/prior/design",
    }
    assert at["publish"] >= chain | assembly
    assert at["done"] >= chain | assembly | {"design", "design/decisions"}
    settled = f"{FLOW}/settled/{NEW_ID}"
    assert at["end"] >= {
        f"{FLOW}/settled",
        settled,
        f"{settled}/design",
        "design",
    }  # both folders of the move


def test_a_resumed_install_checks_the_set_aside_file(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop after the target was set aside and before its new bytes went in; an old open writer then saves
    to the set-aside file just as recovery installs. Recovery rolls back to that save, it doesn't mark done."""
    put = swap_module.put_new_bytes
    saved = moved_text(lamp_arm, "written through an old open handle").encode()
    aside = lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}"

    def stopped(target: Any) -> None:
        if target.path == PRODUCT:
            raise OSError(errno.EIO, "injected")
        put(target)

    def saved_then_put(target: Any) -> None:
        if target.path == PRODUCT:
            aside.write_bytes(saved)
        put(target)

    monkeypatch.setattr(swap_module, "put_new_bytes", stopped)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    assert not (lamp_arm / PRODUCT).exists() and aside.is_file()
    monkeypatch.setattr(swap_module, "put_new_bytes", saved_then_put)

    recovery = make_boundary(lamp_arm).recover()

    assert recovery is not None and recovery.state is CommitState.superseded
    assert (lamp_arm / PRODUCT).read_bytes() == saved
    assert NEW_ID in ignored_decisions(lamp_arm)


def test_an_effect_past_its_bound_is_refused_before_the_publish(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = (lamp_arm / PRODUCT).read_bytes()
    small_document_bound(monkeypatch, len(original) + 100)

    outcome = write(lamp_arm, original.decode("utf-8") + "#" * 200 + "\n")

    assert [(finding.code, finding.path) for finding in outcome.findings] == [("record.too_large", PRODUCT)]
    assert (lamp_arm / PRODUCT).read_bytes() == original
    assert commit_states(lamp_arm) == {}
    assert not (lamp_arm / FLOW / "commits").exists()  # nothing was assembled


@pytest.mark.parametrize("target", [NEW_DECISION, f"{FLOW}/.lock", documents.REQUIREMENTS.path])
def test_an_effect_targets_only_a_flow_effect_document(lamp_arm: Path, target: str) -> None:
    decision = the_decision(lamp_arm)
    before = files_under(lamp_arm / documents.DESIGN)
    with make_boundary(lamp_arm).write([PRODUCT, target]) as session, pytest.raises(ValueError):
        session.commit(decision, {target: "an effect the boundary refuses\n"})
    assert files_under(lamp_arm / documents.DESIGN) == before
    assert commit_states(lamp_arm) == {}


@dataclasses.dataclass(frozen=True)
class _MisnamingWriter:
    path: str

    def render(self, decision: Decision) -> tuple[str, str]:
        return self.path, f"{decision.body}\n"


@pytest.mark.parametrize("path", [documents.decision_path("DR-012-another-id.md"), PRODUCT])
def test_the_writers_path_must_name_the_allocated_id(lamp_arm: Path, path: str) -> None:
    decision = the_decision(lamp_arm)
    before = files_under(lamp_arm / documents.DESIGN)
    with (
        WriteBoundary(lamp_arm, _MisnamingWriter(path)).write([PRODUCT]) as session,
        pytest.raises(ValueError),
    ):
        session.commit(decision, {})
    assert files_under(lamp_arm / documents.DESIGN) == before


def test_the_session_gives_the_bytes_the_call_read_and_rechecks_exactly_them(lamp_arm: Path) -> None:
    """The caller validates from the captured bytes; the final re-check compares with those bytes, so a file
    changed and changed back (A, B, A) still holds what the caller assessed."""
    original = (lamp_arm / PRODUCT).read_bytes()
    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT, TRIALS]) as session:
        assert session.state.files == {PRODUCT: original, TRIALS: None}
        (lamp_arm / PRODUCT).write_bytes(b"# B\n")
        (lamp_arm / PRODUCT).write_bytes(original)
        outcome = session.commit(decision, {PRODUCT: moved_text(lamp_arm)})
    assert outcome.written


# --- review round 3 (PR #103) -------------------------------------------------------------------------------

_STOPPED = 17  # the exit code of a process stopped on purpose


def _stopped_marking(root: Path, at: str) -> None:
    """A write in a process of its own that stops while marking its commit done: at "create" after the
    marker's file is created and before its bytes are written, at "rename" after they are written and before
    the file is published at the marker's name."""
    write_new_file, rename = commits_module.write_new_file, commits_module.rename_noreplace
    marker = f"{NEW_ID} done\n".encode()

    def marker_file(folder: Held, name: str, data: bytes, mode: int = commits_module.FILE_MODE) -> None:
        if data == marker and at == "create":
            os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder.fd))
            os._exit(_STOPPED)
        write_new_file(folder, name, data, mode)

    def publishing(source: Held, src: str, target: Held, dst: str) -> None:
        if dst == ".done" and at == "rename":
            os._exit(_STOPPED)
        rename(source, src, target, dst)

    setattr(commits_module, "write_new_file", marker_file)  # noqa: B010 - this process only
    setattr(commits_module, "rename_noreplace", publishing)  # noqa: B010 - this process only
    write(root, moved_text(root))


@pytest.mark.parametrize("at", ["create", "rename"])
def test_a_stop_while_marking_done_leaves_no_marker_and_recovery_completes(lamp_arm: Path, at: str) -> None:
    text = moved_text(lamp_arm)
    stopped = _SPAWN.Process(target=_stopped_marking, args=(lamp_arm, at))
    stopped.start()
    stopped.join(120)

    assert stopped.exitcode == _STOPPED
    assert not (lamp_arm / FLOW / "commits" / NEW_ID / ".done").exists()
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.unsettled}
    recovery = make_boundary(lamp_arm).recover()
    assert recovery is not None and (recovery.state, recovery.findings) == (CommitState.done, ())
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text


def test_recovery_syncs_the_publication_and_each_kept_target_before_done(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop after every target was installed and before `.done`, as if before their folders were synced:
    recovery syncs the commit's publication before it replays it, and each target it keeps before `.done`."""
    fail_at_call(monkeypatch, "mark", 1, when=_done_mark)
    with pytest.raises(OSError):
        write(lamp_arm, moved_text(lamp_arm))
    monkeypatch.undo()
    synced: list[tuple[int, int]] = []
    seen: dict[str, frozenset[tuple[int, int]]] = {}
    fsync, plan, mark = os.fsync, boundary_module.plan, boundary_module.mark

    def recorded_fsync(fd: int) -> None:
        status = os.fstat(fd)
        if stat.S_ISDIR(status.st_mode):
            synced.append((status.st_dev, status.st_ino))
        fsync(fd)

    def recorded_plan(root: Any, commit: Any, path: str) -> Any:
        seen.setdefault("replay", frozenset(synced))
        return plan(root, commit, path)

    def recorded_mark(root: Any, key: str, state: CommitState) -> None:
        seen[state.value] = frozenset(synced)
        mark(root, key, state)

    monkeypatch.setattr(os, "fsync", recorded_fsync)
    monkeypatch.setattr(boundary_module, "plan", recorded_plan)
    monkeypatch.setattr(boundary_module, "mark", recorded_mark)
    recovery = make_boundary(lamp_arm).recover()

    assert recovery is not None and recovery.state is CommitState.done
    names = _folders_by_inode(lamp_arm)
    at = {step: {names[key] for key in keys if key in names} for step, keys in seen.items()}
    assert at["replay"] >= {f"{FLOW}/commits/{NEW_ID}", f"{FLOW}/commits", FLOW, ".benchhand", "."}
    assert at["done"] >= {"design", "design/decisions", "."}


def test_a_project_moved_and_replaced_mid_call_is_never_written(lamp_arm: Path, tmp_path: Path) -> None:
    """Every walk of the call starts from the project folder reached once from `/` (spec 003, FR-063), and the
    choke point checks every held folder still placed, the project folder's own name included (ADR-0025): a
    project moved away and replaced at its path by another checkout refuses the commit, and neither checkout
    is written."""
    decision, text = the_decision(lamp_arm), moved_text(lamp_arm)
    moved = tmp_path / "moved"
    before = (lamp_arm / PRODUCT).read_text(encoding="utf-8")
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        lamp_arm.rename(moved)
        shutil.copytree(moved, lamp_arm, symlinks=True)  # another checkout at the original path
        replaced = files_under(lamp_arm)
        outcome = session.commit(decision, {PRODUCT: text})

    assert outcome.decision_id is None and codes(outcome) == {OUTSIDE_ROOT}
    assert (moved / PRODUCT).read_text(encoding="utf-8") == before != text
    assert files_under(lamp_arm) == replaced


# --- review round 3, the final fixes (PR #103) --------------------------------------------------------------


def _marked_unsynced(monkeypatch: pytest.MonkeyPatch, root: Path, kind: CommitState) -> None:
    """A write that stops after its marker of `kind` is renamed into place and before the marker's folders are
    synced, so the marker isn't on disk yet."""
    sync_chain = commits_module.sync_chain

    def stopped_at_the_marker(walk: Any) -> None:
        if walk.name == f".{kind.value}":
            raise OSError(errno.EIO, "injected")
        sync_chain(walk)

    monkeypatch.setattr(commits_module, "sync_chain", stopped_at_the_marker)
    if kind is CommitState.superseded:
        _edit_before_settling(monkeypatch, root, PRODUCT, b"# a save that takes no flock\n")
    with pytest.raises(OSError):
        write(root, moved_text(root))
    monkeypatch.undo()


@pytest.mark.parametrize("kind", [CommitState.done, CommitState.superseded], ids=["done", "superseded"])
def test_a_marker_counts_as_a_parent_only_once_its_folder_is_synced(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, kind: CommitState
) -> None:
    """A stop after the marker's rename and before its sync: before the next commit publishes with this one
    as its parent, recovery syncs the marked commit's folder chain."""
    _marked_unsynced(monkeypatch, lamp_arm, kind)
    assert commit_states(lamp_arm) == {NEW_ID: kind}
    synced: list[tuple[int, int]] = []
    seen: dict[str, frozenset[tuple[int, int]]] = {}
    fsync, publish = os.fsync, boundary_module.publish

    def recorded_fsync(fd: int) -> None:
        status = os.fstat(fd)
        if stat.S_ISDIR(status.st_mode):
            synced.append((status.st_dev, status.st_ino))
        fsync(fd)

    def recorded_publish(root: Any, assembly: str, key: str) -> None:
        seen.setdefault(key, frozenset(synced))
        publish(root, assembly, key)

    monkeypatch.setattr(os, "fsync", recorded_fsync)
    monkeypatch.setattr(boundary_module, "publish", recorded_publish)
    outcome = write(lamp_arm, moved_text(lamp_arm, "the next commit"))

    assert outcome.decision_id == "DR-012"
    names = _folders_by_inode(lamp_arm)
    assert f"{FLOW}/commits/{NEW_ID}" in {names[key] for key in seen["DR-012"] if key in names}


def _superseded_leaving_b(monkeypatch: pytest.MonkeyPatch, root: Path) -> bytes:
    """DR-011 installs B at the product, then meets a save at the trials and is superseded; give B."""
    _edit_before_settling(monkeypatch, root, TRIALS, b"# a save that takes no flock\n")
    assert not _two_effects(root).written
    monkeypatch.undo()
    assert decision_statuses(root) == {NEW_ID: DecisionStatus.superseded}
    return (root / PRODUCT).read_bytes()


def _pending_proposal(monkeypatch: pytest.MonkeyPatch, root: Path, text: str) -> None:
    """DR-012 publishes `text` for the product and stops before it installs anything."""
    fail_at_call(monkeypatch, "settle", 1)
    with pytest.raises(OSError):
        write(root, text)
    monkeypatch.undo()
    assert decision_statuses(root)["DR-012"] is DecisionStatus.pending


def test_effective_text_steps_back_over_every_commit_that_isnt_effective(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DR-011 is superseded with B live and DR-012 is pending with C: readers see A, the bytes before both. A
    hand deletion after DR-012 read B reads as absent, though DR-011's set-aside file is still beside it."""
    original = (lamp_arm / PRODUCT).read_bytes()
    b = _superseded_leaving_b(monkeypatch, lamp_arm)
    assert b != original and effective_text(lamp_arm, PRODUCT) == original

    _pending_proposal(monkeypatch, lamp_arm, moved_text(lamp_arm, "C"))

    assert (lamp_arm / PRODUCT).read_bytes() == b
    assert effective_text(lamp_arm, PRODUCT) == original

    (lamp_arm / PRODUCT).unlink()
    assert (lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}").is_file()
    assert not (lamp_arm / f"{PRODUCT}.flow-prev-DR-012").exists()
    assert effective_text(lamp_arm, PRODUCT) is None


def test_a_hand_save_over_a_superseded_effect_is_never_hidden(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hand save D over B matches no commit's text: readers take D, and recovery reports it as a conflict."""
    _superseded_leaving_b(monkeypatch, lamp_arm)
    _pending_proposal(monkeypatch, lamp_arm, moved_text(lamp_arm, "C"))
    d = moved_text(lamp_arm, "D, a hand save").encode()
    (lamp_arm / PRODUCT).write_bytes(d)

    assert effective_text(lamp_arm, PRODUCT) == d
    recovery = make_boundary(lamp_arm).recover()
    assert recovery is not None and recovery.state is CommitState.superseded
    assert [(finding.code, finding.path) for finding in recovery.findings] == [(CONFLICT, PRODUCT)]
    assert (lamp_arm / PRODUCT).read_bytes() == d


def _deleted(monkeypatch: pytest.MonkeyPatch, root: Path, _original: bytes) -> None:
    (root / PRODUCT).unlink()


def _back_to_base_after_the_plan(monkeypatch: pytest.MonkeyPatch, root: Path, original: bytes) -> None:
    """A hand edit that recovery's plan finds, then undone before recovery resolves the target."""
    (root / PRODUCT).write_bytes(moved_text(root, "a hand edit").encode())
    plan = boundary_module.plan

    def planned_then_restored(at: Any, commit: Any, path: str) -> Any:
        action = plan(at, commit, path)
        if path == PRODUCT:
            (root / PRODUCT).write_bytes(original)
        return action

    monkeypatch.setattr(boundary_module, "plan", planned_then_restored)


@pytest.mark.parametrize("change", [_deleted, _back_to_base_after_the_plan], ids=["deleted", "back-to-base"])
def test_a_recovery_conflict_names_the_target_and_never_installs(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, change: Callable[..., None]
) -> None:
    """A stop before the effect, then the target deleted, or changed and changed back after the plan: recovery
    supersedes the commit naming the target, installs nothing, and the call writes nothing of its own."""
    original, text = (lamp_arm / PRODUCT).read_bytes(), moved_text(lamp_arm)
    fail_at_call(monkeypatch, "settle", 2)
    with pytest.raises(OSError):
        write(lamp_arm, text)
    monkeypatch.undo()
    change(monkeypatch, lamp_arm, original)
    expected = None if change is _deleted else original

    decision = the_decision(lamp_arm)
    with make_boundary(lamp_arm).write([PRODUCT]) as session:
        recovery = session.state.recovery
        before = files_under(lamp_arm)
        outcome = session.commit(decision, {PRODUCT: text})

    assert recovery is not None and recovery.state is CommitState.superseded
    assert [(finding.code, finding.path) for finding in recovery.findings] == [(CONFLICT, PRODUCT)]
    assert (outcome.decision_id, outcome.findings) == (None, recovery.findings)
    assert files_under(lamp_arm) == before
    assert commit_states(lamp_arm) == {NEW_ID: CommitState.superseded}
    assert read_confined(lamp_arm, PRODUCT) == expected


def test_effective_text_only_checks_that_a_set_aside_name_exists(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop between set-aside and install, then an old open writer grows the set-aside file past the
    document bound: a reader still takes the stored prior bytes, and reads no set-aside byte or makes a
    folder."""
    original = (lamp_arm / PRODUCT).read_bytes()
    _stopped_set_aside(monkeypatch, lamp_arm)
    monkeypatch.undo()
    small_document_bound(monkeypatch, len(original) + 100)
    with (lamp_arm / f"{PRODUCT}.flow-prev-{NEW_ID}").open("ab") as held:
        held.write(b"#" * 200)

    assert effective_text(lamp_arm, PRODUCT) == original
    (lamp_arm / documents.DESIGN).rename(lamp_arm / "moved-away")
    assert effective_text(lamp_arm, PRODUCT) is None
    assert not (lamp_arm / documents.DESIGN).exists()


_STORED = f"{FLOW}/commits/{NEW_ID}"


@pytest.mark.parametrize(
    ("read_back_as", "shown"),
    [
        (NEW_DECISION, NEW_DECISION),
        (f"{_STORED}/prior/{PRODUCT}", PRODUCT),
        (f"{_STORED}/manifest.json", f"{_STORED}/manifest.json"),
    ],
    ids=["decision", "prior-copy", "manifest"],
)
def test_each_commit_file_past_the_bound_it_is_read_back_under_is_refused_before_the_publish(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, read_back_as: str, shown: str
) -> None:
    """Only `read_back_as` has a small bound, so each of the decision, prior-copy and manifest checks has a
    case of its own."""
    original = (lamp_arm / PRODUCT).read_bytes()
    small = WorkLimit("record.max_document_bytes", 16, "bytes")
    byte_limit = commits_module.byte_limit
    monkeypatch.setattr(
        commits_module, "byte_limit", lambda path: small if path == read_back_as else byte_limit(path)
    )

    outcome = write(lamp_arm, moved_text(lamp_arm))

    assert [(finding.code, finding.path) for finding in outcome.findings] == [("record.too_large", shown)]
    assert (lamp_arm / PRODUCT).read_bytes() == original
    assert not (lamp_arm / FLOW / "commits").exists()
