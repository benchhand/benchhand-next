# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow write boundary: one commit per decision id (spec 001, FR-061, research R17).

Every engine write that pairs a decision with its effect goes through `WriteBoundary.write`, which takes the
project lock `.benchhand/lock` (spec 003, FR-069) once and holds it from the recovery and the read of the parent
through `.done`, so between benchhand writers the hash check and the replace are one critical section:

1. **Recover.** Before the call reads or validates anything, `write` settles what an interrupted record transaction
   left (`record.store.settle_journal`, spec 005 FR-081), under the lock it already holds, so a record
   journal's restore never lands over this call's commit. A lock wait that runs out, `storage.busy` (spec 003
   FR-069), or a settle
   that refuses, `record.transaction_unrecoverable` for a journal that can't be restored, is the call's primary
   result: `write` raises it as `JournalRefusedError` before any snapshot read, any decision-id allocation and
   the flow's own recovery, so no caller judges or publishes anything (PR #184 review r3). It then settles the
   newest commit when it isn't done.
   It reports what it did apart from the call's own outcome, and a recovery that finds a conflict refuses the
   call's own commit with that conflict.
2. **Read.** `write` then reads each record file the call names and keeps its bytes, the parent (the last
   settled commit) and the call's decision id, and gives a `WriteSession`. The caller
   validates its step from `session.state.files`, the bytes the final re-check compares with.
3. **Assemble.** `WriteSession.commit` uses the decision id `write` took, under the lock, from the project's
   one allocator, `record.store.next_decision_id`, which every record transaction that allocates also calls
   under the lock: one past every id a decision file or a commit holds (spec 001, FR-061; spec 012, FR-005).
   It renders the
   decision through the
   `DecisionWriter`, checks every file against the work bounds it will be read back under, and writes the
   decision, each effect's new text, the bytes each effect target held, and the parent into an assembly
   folder beside the commits.
4. **Publish.** It checks that the parent is still the last settled commit, that the id is free and that no
   decision file holds it, and that each read file still holds exactly the bytes it read, against a writer
   that doesn't take the lock, such as an editor. It then publishes the commit by the no-replace rename. Any of
   these refuses
   with `flow.write.conflict` and changes nothing. `WriteSession.commit` refuses a design decision that carries
   a `migrated_gate` trace with `flow.write.migrated_gate`, before it renders it, and writes nothing: only record
   migrate writes that trace (spec 012, FR-053; docs/contract/record-migration.md).
5. **Complete.** It writes the decision, then each effect, each by the swap of `flow.swap`, then marks the
   commit done and moves the set-aside files to `settled/<DR-NNN>/`. A conflict in a swap stops the call
   there with every file where it is, and marks the commit superseded. An effect already installed stays at
   its path: a reader ignores a decision that isn't effective, and takes the target's prior bytes through
   `effective_text`, so the stage stays where it was.

Recovery never overwrites a file. Before it accepts a commit's `.done` or `.superseded` marker, or replays an
unsettled commit, it syncs the commit's folder chain, so a commit becomes a parent only once its marker is on
disk; a target it finds holding the commit's text has its folders synced before `.done`. `recover` takes the
lock the same way as `write`.

Every walk of one transaction starts from the project folder opened once, a `ProjectAnchor` (spec 003, FR-063).
Every record transaction takes the same lock, and a write session passes its held lock down (`WriteSession.lock`)
to a record transaction it nests, which then takes none of its own. The lock holds no owner and goes away with
its process. Where it doesn't reach another writer, the no-replace rename still gives one winner. A decision is
effective once its commit is done or every target holds
the commit's text: `ignored_decisions` gives the ids every reader ignores, and `effective_text` the bytes a
reader takes for an effect target.

Known limit: a hand save whose bytes exactly equal an older superseded commit's new text can't be told apart
from that commit's leftover, so `effective_text` steps back over it and readers see the bytes from before that
commit. Benchhand has a single user (spec 003, FR-063), so such a save repeats the flow's own proposal.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum

from benchhand_contracts import Finding
from benchhand_contracts.models.record.decision_schema import DesignDecision

from benchhand_core.flow.commits import (
    Commit,
    CommitDamagedError,
    CommitState,
    MarkerConflictError,
    assemble,
    check_sizes,
    commit_states,
    decision_at,
    discard_assembly,
    flow_path,
    last_settled,
    mark,
    marker_conflicts,
    prune,
    publish,
    read_commit,
    sync_published,
)
from benchhand_core.flow.decisions import DecisionWriter
from benchhand_core.flow.files import (
    FlowFileError,
    ProjectAnchor,
    Root,
    project_anchor,
    read_confined,
    sha256_hex,
)
from benchhand_core.flow.findings import CONFLICT, MIGRATED_GATE
from benchhand_core.flow.records import safe_path
from benchhand_core.flow.swap import CONFLICTING, has_sidecar, keep_aside, plan, resolve, settle
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError, RecordTooLargeError
from benchhand_core.record.finding import error
from benchhand_core.record.model import Decision
from benchhand_core.record.store import (
    DECISION_FILE,
    FLOW_EFFECT_DOCUMENTS,
    JournalLimits,
    next_decision_id,
    record_lock,
    settle_journal,
)
from benchhand_core.storage.lock import BUSY, ProjectLock

_CHANGED = "this file changed after the call read it"
_STALE_PARENT = "another flow write settled after the call read the record"
_TAKEN = "another flow write took this decision id"
_DECISION_AT_ID = "a decision file that no flow write made already holds this decision id"
_SWAP = "this file changed while the flow wrote it; the files beside it are kept for the user to resolve"
_RECOVERED = "this file changed before the flow finished an earlier write, which is superseded"
_DAMAGED = "this flow commit doesn't match its manifest, so it is superseded"
_MARKER = "this flow commit's marker name holds something else, so the commit isn't settled"
_MIGRATED_GATE = "only record migrate writes a migrated_gate trace, so the flow writes no decision with one"
# a file the boundary may not read: a link, a file that isn't regular, or one past its work bound
_REFUSED = (FlowFileError, RecordTooLargeError)
_UNREADABLE = (CommitDamagedError, FlowFileError, RecordTooLargeError)


class CommitStateReadError(OSError):
    """A lock-free read of a flow commit's state, its folder listing or a manifest, failed with an `OSError`. It
    is an `OSError` of the commit state only: one from reading the effect target itself is not this class."""


def _commit_states_read(root: Root) -> dict[str, CommitState]:
    try:
        return commit_states(root)
    except OSError as failure:
        raise CommitStateReadError(failure.errno, "a flow commit's state can't be read") from failure


def _commit_read(root: Root, key: str) -> Commit:
    try:
        return read_commit(root, key)
    except OSError as failure:
        raise CommitStateReadError(failure.errno, "a flow commit's manifest can't be read") from failure


def _refused(failure: FlowFileError | RecordTooLargeError) -> tuple[Finding, ...]:
    return (failure.finding(),) if isinstance(failure, FlowFileError) else tuple(failure.findings())


class DecisionStatus(StrEnum):
    effective = "effective"
    pending = "pending"
    superseded = "superseded"
    conflicted = "conflicted"


@dataclass(frozen=True)
class Recovery:
    """What a call's recovery did to the newest commit, apart from the call's own outcome. Findings mean a
    conflict, which refuses the call's own commit."""

    decision_id: str
    state: CommitState
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class ReadState:
    """What a call read: the bytes of each record file (None when absent), the parent and the decision id the
    project's allocator gave under the lock, with the recovery the call did first. `records` are the findings of
    the record journal's settle before it, an info when it restored one; a settle that refuses gives no state, and
    raises `JournalRefusedError` instead. The caller validates its step from these bytes."""

    files: Mapping[str, bytes | None]
    parent: str | None
    decision_id: str
    recovery: Recovery | None = None
    records: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class WriteOutcome:
    """The decision id the call wrote, or None with the findings that refused it."""

    decision_id: str | None
    findings: tuple[Finding, ...] = ()
    recovery: Recovery | None = None

    @property
    def written(self) -> bool:
        return self.decision_id is not None


FileReader = Callable[[ProjectAnchor, str], "bytes | None"]
"""How a write session reads one project file of its call: the anchor and the project path, giving its bytes or
None when it is absent."""


class SnapshotReadError(Exception):
    """The read of a write session's files, by its caller's `FileReader`, raised `failure` after the session's
    recovery ran: `recovery` is what that recovery did, and `records` what the settle of a record journal did
    before it, for the caller to report apart from its refusal (FR-061). Nothing is written once the read fails."""

    def __init__(
        self, failure: Exception, recovery: Recovery | None, records: tuple[Finding, ...] = ()
    ) -> None:
        super().__init__("the write session's read of its files failed")
        self.failure = failure
        self.recovery = recovery
        self.records = records


def _conflicts(paths: Iterable[str], message: str) -> tuple[Finding, ...]:
    return tuple(error(CONFLICT, safe_path(path), message) for path in paths)


class JournalRefusedError(RecordError):
    """The project lock or the settle of a record journal, a write session's first steps, refused the session:
    `storage.busy` for a lock wait that ran out (spec 003, FR-069), or the recovery's own refusal, such as
    `record.transaction_unrecoverable`. `WriteBoundary.write` raises it before it reads a file, the parent or a
    decision id, so the refusal is the call's one result and nothing is judged or published (PR #184 review r3).
    Its findings are the settle's own."""

    def __init__(self, refusal: RecordError) -> None:
        super().__init__(refusal.path, refusal.message, code=refusal.code)
        self.refusal = refusal

    def findings(self) -> list[Finding]:
        return self.refusal.findings()


def _hold_lock(stack: contextlib.ExitStack, at: ProjectAnchor) -> ProjectLock:
    """Take the project lock on `stack`; a wait that runs out, `storage.busy`, or another failure to take it,
    raises `JournalRefusedError`."""
    try:
        return stack.enter_context(record_lock(at.path, busy_code=BUSY))
    except RecordError as refusal:
        raise JournalRefusedError(refusal) from None


def _settle_records(
    at: ProjectAnchor, lock: ProjectLock, limits: JournalLimits | None
) -> tuple[Finding, ...]:
    """Settle a record journal under the held lock and give what it restored; a refusal raises
    `JournalRefusedError`."""
    try:
        return tuple(settle_journal(at.fd, at.path, lock, limits))
    except RecordError as refusal:
        raise JournalRefusedError(refusal) from None


def _sha256(root: Root, path: str) -> str | None:
    data = read_confined(root, path)
    return None if data is None else sha256_hex(data)


def _with_id(decision: Decision, key: str) -> Decision:
    return dataclasses.replace(decision, front=decision.front.model_copy(update={"id": key}))


def _holds_text(root: Root, commit: Commit) -> bool:
    try:
        return all(_sha256(root, path) == commit.new_sha256(path) for path in commit.targets)
    except _REFUSED:
        return False


def _status(root: Root, key: str, state: CommitState) -> DecisionStatus:
    if state is CommitState.done:
        return DecisionStatus.effective
    if state is not CommitState.unsettled:
        return DecisionStatus(state.value)
    try:
        effective = _holds_text(root, _commit_read(root, key))
    except _UNREADABLE:
        effective = False
    return DecisionStatus.effective if effective else DecisionStatus.pending


def decision_statuses(root: Root) -> dict[str, DecisionStatus]:
    """The status of each decision a commit wrote, by id. A decision with no commit, such as one written by
    hand, has none and is read as it stands."""
    with project_anchor(root) as at:
        return {key: _status(at, key, state) for key, state in commit_states(at).items()}


def ignored_decisions(root: Root) -> frozenset[str]:
    """The ids of the decisions every reader ignores: pending, superseded or conflicted (FR-061). Gate
    derivation, the stage check, next actions, the guide and `policy.get` read through this."""
    return frozenset(
        key for key, status in decision_statuses(root).items() if status is not DecisionStatus.effective
    )


def effective_text(root: Root, path: str) -> bytes | None:
    """The bytes a reader takes for the effect target `path`, so the stage stays where it was until a decision
    is in force (FR-061). It walks back through the commits with an effect at `path`, newest first, from the
    file's own bytes. An effective commit gives the bytes reached. A commit that isn't effective, and whose swap
    is what those bytes are, steps back to the bytes the target held when that call read it (None when it was
    absent): the bytes are the commit's text, or, for the file itself, it is absent while the swap's
    `.flow-prev-*` or `.flow-new-*` name is beside it. Bytes no such commit proposed are a save, and stand. An
    absent target stops the walk at a commit that read it present and has no set-aside name of its own: the
    target existed after every older commit, so the absence is a deletion, whatever an older swap left."""
    with project_anchor(root) as at:
        return effective_from(at, path, read_confined(at, path))


def effective_from(root: Root, path: str, current: bytes | None) -> bytes | None:
    """The bytes a reader takes for the effect target `path` when it holds `current` (None when absent), the
    bytes a caller read, as `effective_text` walks back from the file's own bytes. A write session passes the
    bytes it read, which its publish checks again, so its change is made on exactly those bytes."""
    with project_anchor(root) as at:
        is_live = True
        for commit, effective in _effects_at(at, path):
            if effective:
                return current
            if _proposed_by(at, commit, path, current, is_live):
                current, is_live = commit.prior[path], False
            elif current is None and commit.prior[path] is not None:
                return current  # it read the target present after every older commit: a deletion since
        return current


def _proposed_by(root: Root, commit: Commit, path: str, current: bytes | None, is_live: bool) -> bool:
    """Whether `current`, the bytes reached at `path`, are what `commit`'s swap left there."""
    if current is not None:
        return sha256_hex(current) == commit.new_sha256(path)
    return is_live and has_sidecar(root, commit, path)


def _effects_at(root: Root, path: str) -> Iterator[tuple[Commit, bool]]:
    """Each readable commit with an effect at `path`, newest first, and whether its decision is effective."""
    states = _commit_states_read(root)
    for key in reversed(states):
        try:
            commit = _commit_read(root, key)
        except _UNREADABLE:
            continue
        if path in commit.effects:
            yield commit, _status(root, key, states[key]) is DecisionStatus.effective


def unsettled_effect_at(root: Root, path: str, states: Mapping[str, CommitState]) -> bool:
    """Whether a commit of `states` is unsettled and has an effect at `path`, or is unsettled and can't be read.
    Its swap may be between the set-aside and `.done`, where the target's bytes and the commit markers don't
    agree, so a lock-free reader of `path` doesn't take that sample as settled. S13's settler replaces this rule."""
    for key, state in states.items():
        if state is not CommitState.unsettled:
            continue
        try:
            commit = _commit_read(root, key)
        except _UNREADABLE:
            return True
        if path in commit.effects:
            return True
    return False


def _check_effects(state: ReadState, effects: Mapping[str, str]) -> None:
    for path in effects:
        if path not in FLOW_EFFECT_DOCUMENTS:
            raise ValueError("a flow effect targets a flow effect document: product, policy or trials")
        if path not in state.files:
            raise ValueError("every effect target is a file the call read")


def _check_decision_path(path: str, key: str) -> None:
    folder, _, name = path.rpartition("/")
    match = DECISION_FILE.fullmatch(name)
    if folder != documents.DECISIONS_DIR or match is None or match["id"] != key:
        raise ValueError("the decision writer's path doesn't name the decision id the boundary allocated")


class WriteSession:
    """One flow write, inside `WriteBoundary.write`, which holds the project lock: what the call read, and its one
    commit. `lock` is that held lock, which a record transaction nested in the session is passed."""

    def __init__(self, boundary: WriteBoundary, state: ReadState, lock: ProjectLock) -> None:
        self._boundary = boundary
        self.state = state
        self.lock = lock
        self._open = True

    def commit(self, decision: Decision, effects: Mapping[str, str]) -> WriteOutcome:
        """Write `decision`, with the id the boundary derives from what the call read, and each effect's new
        text, by `effects`' project path in write order. Each effect is a flow effect document the call read.
        A recovery that found a conflict refuses the commit with it, and so does a design decision with a
        migrated_gate trace, which only record migrate writes; then nothing is written."""
        if not self._open:
            raise RuntimeError("a write session commits once, while its lock is held")
        self._open = False
        _check_effects(self.state, effects)
        recovery = self.state.recovery
        if recovery is not None and recovery.findings:
            return WriteOutcome(None, recovery.findings, recovery)
        if isinstance(decision.front, DesignDecision) and decision.front.migrated_gate is not None:
            refusal = error(MIGRATED_GATE, documents.DECISIONS_DIR, _MIGRATED_GATE)
            return WriteOutcome(None, (refusal,), recovery)
        try:
            return self._boundary._write(self.state, decision, effects)
        except _REFUSED as failure:  # before the publish: nothing is written
            return WriteOutcome(None, _refused(failure), recovery)

    def close(self) -> None:
        self._open = False


@dataclass(frozen=True)
class WriteBoundary:
    """The one write boundary of the project at `root`, rendering decisions through `writer`. Inside a
    transaction `root` is the project's anchor. `journal_limits` are the record journal's bounds in force, which
    the command or service that builds the boundary resolved; when None, the settle of a record journal takes
    them from the project's benchhand.toml (`record.store.journal_limits`), and refuses when it can't."""

    root: Root
    writer: DecisionWriter
    journal_limits: JournalLimits | None = None

    @contextlib.contextmanager
    def write(
        self,
        paths: Iterable[str] | Callable[[ProjectAnchor], Iterable[str]],
        *,
        read: FileReader | None = None,
    ) -> Iterator[WriteSession]:
        """Take the project lock, recover, and read the bytes of each project file of `paths`, the parent and the
        highest decision id; hold the lock until the session's commit is done and the block ends. A path
        outside the project, a link, a file that isn't regular or one past its work bound gives
        `FlowFileError` or `RecordTooLargeError`. A caller whose paths come from a listing of the project passes
        the listing instead, called with the session's anchor once the record journal is settled, so the listing
        never runs, or refuses, before that settle (PR #184 review r4, P1).

        A caller that passes `read` reads each file with it instead of `read_confined`, and gets any exception
        of that read as `SnapshotReadError`, which carries the recovery this session ran before it (FR-061).

        A lock wait that runs out, or a record journal settle that refuses, raises `JournalRefusedError` first,
        before any file, the parent or a decision id is read and before the flow's own recovery."""
        with project_anchor(self.root) as at, contextlib.ExitStack() as stack:
            lock = _hold_lock(stack, at)
            bound = dataclasses.replace(self, root=at)
            records = _settle_records(at, lock, self.journal_limits)
            listed = tuple(paths(at) if callable(paths) else paths)
            recovery = bound._recover()
            if read is None:
                files = {path: read_confined(at, path) for path in listed}
            else:
                try:
                    files = {path: read(at, path) for path in listed}
                except Exception as failure:
                    raise SnapshotReadError(failure, recovery, records) from failure
            parent = last_settled(commit_states(at))
            state = ReadState(files, parent, next_decision_id(at.fd), recovery, records)
            session = WriteSession(bound, state, lock)
            try:
                yield session
            finally:
                session.close()

    def recover(self) -> Recovery | None:
        """Settle a record journal and then the newest commit under the project lock, as a write's recovery does,
        and report the commit's. A lock wait that runs out raises `storage.busy`, and a record journal that can't
        be restored its `RecordTransactionError`; the commit is then left as it is."""
        with project_anchor(self.root) as at, record_lock(at.path, busy_code=BUSY) as lock:
            settle_journal(at.fd, at.path, lock, self.journal_limits)
            return dataclasses.replace(self, root=at)._recover()

    def _write(self, state: ReadState, decision: Decision, effects: Mapping[str, str]) -> WriteOutcome:
        key = state.decision_id
        refusal = self._refusal(state, key)
        if refusal:
            return WriteOutcome(None, refusal, state.recovery)
        path, text = self.writer.render(_with_id(decision, key))
        _check_decision_path(path, key)
        prior = {path: None} | {target: state.files[target] for target in effects}
        commit = Commit(key, state.parent, {path: text} | dict(effects), prior)
        check_sizes(self.root, commit)
        return self._publish(state, commit)

    def _refusal(self, state: ReadState, key: str) -> tuple[Finding, ...]:
        """The conflicts that refuse a commit with id `key` from `state`, none when it may publish."""
        states = commit_states(self.root)
        current = last_settled(states)
        if current != state.parent:
            shown = flow_path(self.root, "commits", *([current] if current else []))
            return _conflicts([shown], _STALE_PARENT)
        if key in states:
            return _conflicts([flow_path(self.root, "commits", key)], _TAKEN)
        found = decision_at(self.root, key)
        if found is not None:
            return _conflicts([found], _DECISION_AT_ID)
        changed = [path for path, data in state.files.items() if read_confined(self.root, path) != data]
        return _conflicts(changed, _CHANGED)

    def _publish(self, state: ReadState, commit: Commit) -> WriteOutcome:
        assembly = assemble(self.root, commit)
        refusal = self._refusal(state, commit.decision_id)
        if refusal:
            discard_assembly(self.root, assembly)
            return WriteOutcome(None, refusal, state.recovery)
        try:
            publish(self.root, assembly, commit.decision_id)
        except FileExistsError:
            taken = _conflicts([flow_path(self.root, "commits", commit.decision_id)], _TAKEN)
            return WriteOutcome(None, taken, state.recovery)
        settled, findings = self._complete(commit, _SWAP)
        if settled is CommitState.done:
            return WriteOutcome(commit.decision_id, (), state.recovery)
        return WriteOutcome(None, findings, state.recovery)

    def _complete(self, commit: Commit, message: str) -> tuple[CommitState, tuple[Finding, ...]]:
        """Write each target of `commit` in order and mark it done. At the first conflict, or the first target
        that is a link, isn't regular or is past its bound, supersede it."""
        for path in commit.targets:
            try:
                outcome = settle(self.root, commit, path)
            except _REFUSED as failure:
                return self._supersede(commit, _refused(failure))
            if not outcome.ok:
                return self._supersede(commit, _conflicts(outcome.involved, message))
        try:
            mark(self.root, commit.decision_id, CommitState.done)
        except MarkerConflictError as occupied:
            return self._supersede(commit, _conflicts([occupied.path], _MARKER))
        self._keep_aside(commit)
        return CommitState.done, ()

    def _supersede(
        self, commit: Commit, findings: tuple[Finding, ...]
    ) -> tuple[CommitState, tuple[Finding, ...]]:
        """Mark `commit` superseded and write nothing more; an occupied marker name leaves it conflicted."""
        try:
            mark(self.root, commit.decision_id, CommitState.superseded)
        except MarkerConflictError as occupied:
            return CommitState.conflicted, (*findings, *_conflicts([occupied.path], _MARKER))
        return CommitState.superseded, findings

    def _keep_aside(self, commit: Commit) -> None:
        """Move a done commit's set-aside files to `settled/`, then prune; a set-aside name that is a link
        stays where it is."""
        for path in commit.targets:
            with contextlib.suppress(FlowFileError):
                keep_aside(self.root, commit, path)
        prune(self.root)

    def _recover(self) -> Recovery | None:
        """Settle the newest commit; only the newest can be unsettled. A done one's set-aside files a crash
        left move to `settled/`; a conflicted one is reported, and nothing is written."""
        states = commit_states(self.root)
        if not states:
            return None
        key, state = next(reversed(states.items()))
        if state is not CommitState.conflicted:  # a stop may have come between a publish or a marker's rename
            # and its folder's sync. Neither counts until it is on disk: not the replay, the move into
            # settled/, nor the parent of the call's own commit, which is this one under the same lock.
            sync_published(self.root, key)
        try:
            commit = read_commit(self.root, key)
        except _UNREADABLE:
            return self._recover_damaged(key, state)
        if state is CommitState.done:
            self._keep_aside(commit)
            return None
        if state is CommitState.superseded:
            return None
        if state is CommitState.conflicted:
            return Recovery(key, state, _conflicts(marker_conflicts(self.root, key), _MARKER))
        return self._settle_unsettled(commit)

    def _recover_damaged(self, key: str, state: CommitState) -> Recovery | None:
        if state in (CommitState.done, CommitState.superseded):
            return None
        damaged = _conflicts([flow_path(self.root, "commits", key)], _DAMAGED)
        if state is CommitState.unsettled:
            with contextlib.suppress(MarkerConflictError):
                mark(self.root, key, CommitState.superseded)
        return Recovery(key, state if state is CommitState.conflicted else CommitState.superseded, damaged)

    def _settle_unsettled(self, commit: Commit) -> Recovery:
        """Complete `commit` when every target holds its base or its text. Otherwise resolve each target the
        plan found in conflict by the swap's rules, never installing, name it, write nothing more, and
        supersede the commit."""
        try:
            actions = {path: plan(self.root, commit, path) for path in commit.targets}
            if not CONFLICTING.intersection(actions.values()):
                return Recovery(commit.decision_id, *self._complete(commit, _RECOVERED))
            involved = [
                file
                for path, action in actions.items()
                if action in CONFLICTING
                for file in resolve(self.root, commit, path, action)
            ]
        except _REFUSED as failure:
            return Recovery(commit.decision_id, *self._supersede(commit, _refused(failure)))
        return Recovery(commit.decision_id, *self._supersede(commit, _conflicts(involved, _RECOVERED)))


__all__ = [
    "CONFLICT",
    "DecisionStatus",
    "ReadState",
    "Recovery",
    "WriteBoundary",
    "WriteOutcome",
    "decision_statuses",
    "effective_text",
    "ignored_decisions",
]
