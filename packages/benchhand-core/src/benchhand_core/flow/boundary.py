# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow write boundary: one commit per decision id (spec 001, FR-061, research R17).

Every engine write that pairs a decision with its effect goes through `WriteBoundary`:

1. **Recover.** Before the call validates its own step, `write` settles the newest commit when it is neither
   done nor superseded, and reports what it did apart from the call's own outcome.
2. **Read.** `write` then keeps the sha256 of each record file the call reads, the parent (the last settled
   commit) and the highest decision id a decision file holds, and gives a `WriteSession`.
3. **Assemble.** `WriteSession.commit` derives the decision id from the parent, the parent's number plus one,
   or before the first commit one more than the highest decision id read. It renders the decision through the
   `DecisionWriter` and writes it, each effect's new text, the parent and the base hashes into an assembly
   folder beside the commits.
4. **Publish.** It hashes the read files again, against an edit by a writer that doesn't take the flock, and
   checks that the parent is still the last settled commit and that no decision file holds the id, then
   publishes the commit by the no-replace rename. A changed file, a stale parent, a decision file at the id or
   a taken id refuses with `flow.write.conflict` and changes nothing.
5. **Complete.** It writes the decision, then each effect, each by the swap of `flow.swap`, then marks the
   commit done and moves the set-aside files to `settled/<DR-NNN>/`. A conflict in a swap marks the commit
   superseded and names each file involved.

`write` holds the flock on `.benchhand/flow/.lock` once, from the recovery and the read of the parent through
`.done`, so between benchhand writers the hash check and the replace are one critical section; `recover` takes
it the same way. The record store's saves of the flow's targets take the same lock. The flock holds no owner
and goes away with its process. Where it doesn't reach another writer, the no-replace rename still gives one
winner. A decision is effective once its commit is done or every target holds the commit's text;
`ignored_decisions` gives the ids every reader must ignore.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from benchhand_contracts import Finding

from benchhand_core.flow.commits import (
    Commit,
    CommitDamagedError,
    CommitState,
    assemble,
    commit_states,
    decision_at,
    decision_id,
    discard_assembly,
    flow_path,
    highest_decision,
    last_settled,
    mark,
    number,
    prune,
    publish,
    read_commit,
)
from benchhand_core.flow.decisions import DecisionWriter
from benchhand_core.flow.files import FlowFileError, read_confined, sha256_hex
from benchhand_core.flow.records import safe_path
from benchhand_core.flow.swap import CONFLICTING, keep_aside, plan, settle
from benchhand_core.record.errors import RecordTooLargeError
from benchhand_core.record.finding import error
from benchhand_core.record.model import Decision
from benchhand_core.record.store import flow_lock

CONFLICT = "flow.write.conflict"

_CHANGED = "this file changed after the call read it"
_STALE_PARENT = "another flow write settled after the call read the record"
_TAKEN = "another flow write took this decision id"
_DECISION_AT_ID = "a decision file that no flow write made already holds this decision id"
_SWAP = "this file changed while the flow wrote it; the files beside it are kept for the user to resolve"
_RECOVERED = "this file changed before the flow finished an earlier write, which is superseded"
_DAMAGED = "this flow commit doesn't match its manifest, so it is superseded"
# a file the boundary may not read: a link, a file that isn't regular, or one past its work bound
_REFUSED = (FlowFileError, RecordTooLargeError)


def _refused(failure: FlowFileError | RecordTooLargeError) -> tuple[Finding, ...]:
    return (failure.finding(),) if isinstance(failure, FlowFileError) else tuple(failure.findings())


class DecisionStatus(StrEnum):
    effective = "effective"
    pending = "pending"
    superseded = "superseded"


@dataclass(frozen=True)
class Recovery:
    """What a call's recovery did to the newest commit, apart from the call's own outcome."""

    decision_id: str
    state: CommitState
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class ReadState:
    """What a call read: the sha256 of each record file (None when absent), the parent and the highest
    decision id, with the recovery the read did."""

    files: Mapping[str, str | None]
    parent: str | None
    highest_decision: int
    recovery: Recovery | None = None


@dataclass(frozen=True)
class WriteOutcome:
    """The decision id the call wrote, or None with the `flow.write.conflict` findings that refused it."""

    decision_id: str | None
    findings: tuple[Finding, ...] = ()
    recovery: Recovery | None = None

    @property
    def written(self) -> bool:
        return self.decision_id is not None


def _conflicts(paths: Iterable[str], message: str) -> tuple[Finding, ...]:
    return tuple(error(CONFLICT, safe_path(path), message) for path in paths)


def _sha256(root: Path, path: str) -> str | None:
    data = read_confined(root, path)
    return None if data is None else sha256_hex(data)


def _changed(root: Path, files: Mapping[str, str | None]) -> list[str]:
    return [path for path, digest in files.items() if _sha256(root, path) != digest]


def _with_id(decision: Decision, key: str) -> Decision:
    return dataclasses.replace(decision, front=decision.front.model_copy(update={"id": key}))


def _holds_text(root: Path, commit: Commit) -> bool:
    try:
        return all(_sha256(root, path) == commit.new_sha256(path) for path in commit.targets)
    except _REFUSED:
        return False


def _status(root: Path, key: str, state: CommitState) -> DecisionStatus:
    if state is CommitState.done:
        return DecisionStatus.effective
    if state is CommitState.superseded:
        return DecisionStatus.superseded
    try:
        effective = _holds_text(root, read_commit(root, key))
    except CommitDamagedError:
        effective = False
    return DecisionStatus.effective if effective else DecisionStatus.pending


def decision_statuses(root: Path) -> dict[str, DecisionStatus]:
    """The status of each decision a commit wrote, by id. A decision with no commit, such as one written by
    hand, has none and is read as it stands."""
    return {key: _status(root, key, state) for key, state in commit_states(root).items()}


def ignored_decisions(root: Path) -> frozenset[str]:
    """The ids of the decisions every reader ignores: pending or superseded (FR-061). Gate derivation, the
    stage check, next actions, the guide and `policy.get` read through this."""
    return frozenset(
        key for key, status in decision_statuses(root).items() if status is not DecisionStatus.effective
    )


class WriteSession:
    """One flow write, inside `WriteBoundary.write`, which holds the flock: what the call read, and its one
    commit."""

    def __init__(self, boundary: WriteBoundary, state: ReadState) -> None:
        self._boundary = boundary
        self.state = state
        self._open = True

    def commit(self, decision: Decision, effects: Mapping[str, str]) -> WriteOutcome:
        """Write `decision`, with the id the boundary derives from what the call read, and each effect's new
        text, by `effects`' project path in write order. Each effect must be a file the call read."""
        if not self._open:
            raise RuntimeError("a write session commits once, while its flock is held")
        self._open = False
        if any(path not in self.state.files for path in effects):
            raise ValueError("every effect target is a file the call read")
        try:
            return self._boundary._write(self.state, decision, effects)
        except _REFUSED as failure:  # before the publish: nothing is written
            return WriteOutcome(None, _refused(failure), self.state.recovery)

    def close(self) -> None:
        self._open = False


@dataclass(frozen=True)
class WriteBoundary:
    """The one write boundary of the project at `root`, rendering decisions through `writer`."""

    root: Path
    writer: DecisionWriter

    @contextlib.contextmanager
    def write(self, paths: Iterable[str]) -> Iterator[WriteSession]:
        """Take the flock, recover, and read the sha256 of each project file of `paths`, the parent and the
        highest decision id; hold the flock until the session's commit is done and the block ends. A path
        outside the project, a link, a file that isn't regular or one past its work bound gives
        `FlowFileError` or `RecordTooLargeError`."""
        with flow_lock(self.root):
            recovery = self._recover()
            files = {path: _sha256(self.root, path) for path in paths}
            parent = last_settled(commit_states(self.root))
            session = WriteSession(self, ReadState(files, parent, highest_decision(self.root), recovery))
            try:
                yield session
            finally:
                session.close()

    def recover(self) -> Recovery | None:
        """Settle the newest commit under the flock, as a write's recovery does, and report it."""
        with flow_lock(self.root):
            return self._recover()

    def _write(self, state: ReadState, decision: Decision, effects: Mapping[str, str]) -> WriteOutcome:
        recovery = state.recovery
        key = decision_id((number(state.parent) if state.parent else state.highest_decision) + 1)
        refusal = self._refusal(state, key)
        if refusal:
            return WriteOutcome(None, refusal, recovery)
        path, text = self.writer.render(_with_id(decision, key))
        texts = {path: text} | dict(effects)
        base = {path: None} | {target: state.files[target] for target in effects}
        return self._publish(state, Commit(key, state.parent, texts, base), recovery)

    def _refusal(self, state: ReadState, key: str) -> tuple[Finding, ...]:
        """The conflicts that refuse a commit with id `key` from `state`, none when it may publish."""
        states = commit_states(self.root)
        if key in states:
            return _conflicts([flow_path(self.root, "commits", key)], _TAKEN)
        current = last_settled(states)
        if current != state.parent:
            shown = flow_path(self.root, "commits", *([current] if current else []))
            return _conflicts([shown], _STALE_PARENT)
        found = decision_at(self.root, key)
        if found is not None:
            return _conflicts([found], _DECISION_AT_ID)
        return _conflicts(_changed(self.root, state.files), _CHANGED)

    def _publish(self, state: ReadState, commit: Commit, recovery: Recovery | None) -> WriteOutcome:
        assembly = assemble(self.root, commit)
        refusal = self._refusal(state, commit.decision_id)
        if refusal:
            discard_assembly(self.root, assembly)
            return WriteOutcome(None, refusal, recovery)
        try:
            publish(self.root, assembly, commit.decision_id)
        except FileExistsError:
            return WriteOutcome(
                None, _conflicts([flow_path(self.root, "commits", commit.decision_id)], _TAKEN), recovery
            )
        settled, findings = self._complete(commit, _SWAP)
        if settled is CommitState.done:
            return WriteOutcome(commit.decision_id, (), recovery)
        return WriteOutcome(None, findings, recovery)

    def _complete(self, commit: Commit, message: str) -> tuple[CommitState, tuple[Finding, ...]]:
        """Write each target of `commit` in order and mark it done, or superseded at the first conflict or
        the first target that is a link or not a regular file."""
        for path in commit.targets:
            try:
                outcome = settle(self.root, commit, path)
            except _REFUSED as failure:
                mark(self.root, commit.decision_id, CommitState.superseded)
                return CommitState.superseded, _refused(failure)
            if not outcome.ok:
                mark(self.root, commit.decision_id, CommitState.superseded)
                return CommitState.superseded, _conflicts(outcome.involved, message)
        mark(self.root, commit.decision_id, CommitState.done)
        self._keep_aside(commit)
        return CommitState.done, ()

    def _keep_aside(self, commit: Commit) -> None:
        """Move a done commit's set-aside files to `settled/`, then prune; a set-aside name that is a link
        stays where it is."""
        for path in commit.targets:
            with contextlib.suppress(FlowFileError):
                keep_aside(self.root, commit, path)
        prune(self.root)

    def _recover(self) -> Recovery | None:
        """Settle the newest commit when it is neither done nor superseded; tidy a done one's set-aside
        files a crash left. Only the newest commit can be unsettled."""
        states = commit_states(self.root)
        if not states:
            return None
        key, state = next(reversed(states.items()))
        if state is CommitState.superseded:
            return None
        try:
            commit = read_commit(self.root, key)
        except CommitDamagedError:
            if state is CommitState.done:
                return None
            mark(self.root, key, CommitState.superseded)
            return Recovery(
                key, CommitState.superseded, _conflicts([flow_path(self.root, "commits", key)], _DAMAGED)
            )
        if state is CommitState.done:
            self._keep_aside(commit)
            return None
        return self._settle_unsettled(commit)

    def _settle_unsettled(self, commit: Commit) -> Recovery:
        """Complete `commit` when every target holds its base or its text; otherwise resolve any crash mid-swap
        by the swap's rules, write nothing more, and mark it superseded."""
        try:
            actions = {path: plan(self.root, commit, path) for path in commit.targets}
        except _REFUSED as failure:
            mark(self.root, commit.decision_id, CommitState.superseded)
            return Recovery(commit.decision_id, CommitState.superseded, _refused(failure))
        if not CONFLICTING.intersection(actions.values()):
            settled, findings = self._complete(commit, _RECOVERED)
            return Recovery(commit.decision_id, settled, findings)
        involved: list[str] = []
        for path, action in actions.items():
            if action in CONFLICTING:
                involved.extend(settle(self.root, commit, path).involved)
        mark(self.root, commit.decision_id, CommitState.superseded)
        return Recovery(commit.decision_id, CommitState.superseded, _conflicts(involved, _RECOVERED))


__all__ = [
    "CONFLICT",
    "DecisionStatus",
    "ReadState",
    "Recovery",
    "WriteBoundary",
    "WriteOutcome",
    "decision_statuses",
    "ignored_decisions",
]
