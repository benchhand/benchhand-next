# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow write boundary on the record transaction (spec 001, FR-061; security cut S13).

A flow write puts its decision and its effects in one record transaction. A writer is killed at one step by a fault
injected at that exact call (`os._exit` in a child process), never by timing, and the next flow write's recovery
leaves both or neither. An editor's save between the session's read and its commit gives `flow.write.conflict` and
nothing is written; an edit made after a crash is never overwritten. Every flow read and write first settles an
earlier release's `.benchhand/flow/commits/`, from the saved trees under `fixtures/legacy_flow/`."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from benchhand_contracts.models.record.policy_schema import Rigor
from benchhand_core.flow.boundary import JournalRefusedError, WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.files import FlowFileError
from benchhand_core.flow.findings import (
    CONFLICT,
    LEGACY_SET_ASIDE,
    LEGACY_UNRESOLVED,
    NOT_REGULAR,
    OUTSIDE_ROOT,
)
from benchhand_core.flow.legacy_settle import LegacyFlowRefusedError
from benchhand_core.flow.policy import PolicyService, RigorChange
from benchhand_core.flow.records import read_evaluation_record
from benchhand_core.record import documents, store
from benchhand_core.record.errors import WorkLimit
from benchhand_core.record.formats import split_front_matter
from benchhand_core.record.model import Decision
from benchhand_core.storage.lock import ProjectLock

from .test_legacy_settle import SET_ASIDE, SETTLED, TRIALS_SET_ASIDE, design, from_fixture, settle, tree
from .test_policy import TODAY, _flow

PRODUCT = documents.PRODUCT.path
CRASHED = 17  # the exit status of a writer killed at its crash point
WAIT = 60

_CRASHER = r"""
import json, os, sys
from pathlib import Path

from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.record import documents, store

root, plan = Path(sys.argv[1]), json.loads(sys.argv[2])
name = plan["crash"]

def crashing(real):
    def crashed(*args, **kwargs):
        found = real(*args, **kwargs)
        shown = os.path.basename(str(args[1]))
        if shown.startswith(name) if name.endswith("-") else shown == name:
            os._exit(17)
        return found
    return crashed

os.rename, os.replace, os.link = crashing(os.rename), crashing(os.replace), crashing(os.link)
product = documents.PRODUCT.path
decision = store.read_decision(root, plan["decision"])
with WriteBoundary(root, RecordStoreDecisionWriter()).write([product]) as session:
    session.commit(decision, {product: plan["text"]})
"""
"""A flow write of one decision and product.yaml's new text, killed by `os._exit` right after its first
`os.rename`, `os.replace` or `os.link` onto the name `plan["crash"]` (a name ending in `-` is a prefix)."""


def _source(root: Path) -> str:
    """The file name of the record's first decision, which each write here copies under a new id."""
    return sorted(path.name for path in (root / documents.DECISIONS_DIR).iterdir())[0]


def _boundary(root: Path) -> WriteBoundary:
    return WriteBoundary(root, RecordStoreDecisionWriter())


def _decisions(root: Path, key: str) -> list[Path]:
    return sorted((root / documents.DECISIONS_DIR).glob(f"{key}-*.md"))


def _flow_text(root: Path) -> str:
    return (root / PRODUCT).read_text(encoding="utf-8") + "# placeholder flow effect\n"


def crash(root: Path, text: str, name: str) -> None:
    """Run a flow write of product.yaml's `text` in a child process that dies at `name`, and check that it did."""
    plan = {"crash": name, "decision": _source(root), "text": text}
    command = [sys.executable, "-c", _CRASHER, str(root), json.dumps(plan)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=WAIT, check=False)
    assert done.returncode == CRASHED, done.stderr[-2000:]


def write(root: Path, text: str) -> str:
    """One flow write of a decision and product.yaml's new `text`; the decision id it wrote."""
    with _boundary(root).write([PRODUCT]) as session:
        outcome = session.commit(store.read_decision(root, _source(root)), {PRODUCT: text})
    assert outcome.findings == () and outcome.decision_id is not None, outcome.findings
    return outcome.decision_id


# --- both or neither after a crash -------------------------------------------------------------------------

# what the next flow write's recovery finds: a journal it restores, or a commit that stands
NEITHER, BOTH = "neither", "both"
CRASH_POINTS = {
    "journal-named": ("journal", NEITHER),
    "decision-created": ("DR-011-", NEITHER),
    "effect-replaced": (Path(PRODUCT).name, NEITHER),
    "generation-bumped": ("generation", NEITHER),
    "journal-renamed-away": (store._DISCARD_PREFIX, BOTH),
}


@pytest.mark.parametrize("point", CRASH_POINTS.values(), ids=CRASH_POINTS.keys())
def test_a_flow_write_killed_at_each_step_leaves_both_or_neither_after_the_next_flow_write(
    lamp_arm: Path, point: tuple[str, str]
) -> None:
    """FR-061: a flow write is killed at one step of its record transaction. The next flow write session
    recovers first, and then the decision and product.yaml's new text are both in place or neither is."""
    name, expected = point
    assert store.next_decision_id(lamp_arm) == "DR-011"
    before = (lamp_arm / PRODUCT).read_bytes()
    text = _flow_text(lamp_arm)

    crash(lamp_arm, text, name)
    with _boundary(lamp_arm).write([PRODUCT]) as session:
        recovered = [finding.code for finding in session.state.records]
        read = session.state.files[PRODUCT]

    assert not (lamp_arm / store.TXN_JOURNAL).exists()
    if expected == BOTH:
        assert (recovered, read) == ([], text.encode())
        assert len(_decisions(lamp_arm, "DR-011")) == 1
    else:
        assert (recovered, read) == (["record.transaction_recovered"], before)
        assert _decisions(lamp_arm, "DR-011") == []
    assert store.read_record(lamp_arm).errors == []


def test_an_edit_made_after_a_crash_is_kept_and_refuses_the_next_flow_write(lamp_arm: Path) -> None:
    """FR-061 with spec 005 FR-081: a flow write is killed once its decision and effect are written, before its
    commit point, and product.yaml is then edited by hand. The next flow write's recovery finds the edit, neither
    the earlier bytes nor the after-state, and refuses with record.recovery_conflict before it reads a file: the
    edit stands and nothing is written."""
    crash(lamp_arm, _flow_text(lamp_arm), "generation")
    edit = "# placeholder hand edit\n"
    (lamp_arm / PRODUCT).write_text(edit, encoding="utf-8")
    left = tree(lamp_arm)

    with pytest.raises(JournalRefusedError) as refused, _boundary(lamp_arm).write([PRODUCT]):
        pytest.fail("a session whose recovery refuses never starts")

    assert [(finding.code, finding.path) for finding in refused.value.findings()] == [
        ("record.recovery_conflict", store.TXN_JOURNAL)
    ]
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == edit
    assert tree(lamp_arm) == left


# --- the lost-update guard -------------------------------------------------------------------------------


def test_an_editor_save_between_the_read_and_the_commit_gives_a_conflict_and_writes_nothing(
    lamp_arm: Path,
) -> None:
    """FR-061: the session reads product.yaml, an editor then saves it, and the commit's re-check of its sha256
    refuses with flow.write.conflict naming the file. No decision is written and the save stands."""
    saved = "# placeholder editor save\n"
    with _boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / PRODUCT).write_text(saved, encoding="utf-8")
        left = tree(lamp_arm)
        outcome = session.commit(store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: "# lost\n"})

    assert outcome.decision_id is None and not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, PRODUCT)]
    assert tree(lamp_arm) == left
    assert _decisions(lamp_arm, "DR-011") == []


def test_a_save_reverted_before_the_commit_is_no_conflict(lamp_arm: Path) -> None:
    """The re-check compares bytes, not times: a save the editor reverts before the commit leaves the sha256 the
    session read, so the write goes through."""
    original = (lamp_arm / PRODUCT).read_bytes()
    text = _flow_text(lamp_arm)
    with _boundary(lamp_arm).write([PRODUCT]) as session:
        (lamp_arm / PRODUCT).write_text("# placeholder editor save\n", encoding="utf-8")
        (lamp_arm / PRODUCT).write_bytes(original)
        outcome = session.commit(store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: text})

    assert outcome.written and outcome.findings == ()
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == text


@dataclasses.dataclass(frozen=True)
class _SaveWhileRendering:
    """A decision writer during whose rendering, after the decision id is allocated, a hand save lands at
    `path`: the allocated decision's own path when `path` is None."""

    root: Path
    path: str | None
    saved: str

    def render(self, decision: Decision) -> tuple[str, str]:
        path, text = RecordStoreDecisionWriter().render(decision)
        (self.root / (self.path or path)).write_text(self.saved, encoding="utf-8")
        return path, text


def test_an_editor_save_between_the_rendering_and_the_commit_gives_a_conflict_and_writes_nothing(
    lamp_arm: Path,
) -> None:
    """S13 review r1, P1 (FR-061): product.yaml is saved once the decision id is allocated and the decision
    rendered, the latest point before the transaction journals its targets. The re-check runs after that, so the
    commit refuses with flow.write.conflict naming the file: no decision is written and the save stands."""
    saved = "# placeholder editor save\n"
    writer = _SaveWhileRendering(lamp_arm, PRODUCT, saved)
    with WriteBoundary(lamp_arm, writer).write([PRODUCT]) as session:
        outcome = session.commit(store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: "# lost\n"})

    assert outcome.decision_id is None and not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [(CONFLICT, PRODUCT)]
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == saved
    assert _decisions(lamp_arm, "DR-011") == []
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_hand_save_at_the_allocated_decision_path_is_a_conflict_and_writes_nothing(lamp_arm: Path) -> None:
    """S13 review r1, P1 (FR-061), ported from the deleted write-boundary suite: a decision file is saved by hand
    at the allocated decision's path while the decision renders. The decision is installed without a replace, so
    the commit refuses with flow.write.conflict naming that path, the hand save stands and product.yaml keeps its
    bytes."""
    saved = "a hand save at the allocated path\n"
    product = (lamp_arm / PRODUCT).read_bytes()
    with WriteBoundary(lamp_arm, _SaveWhileRendering(lamp_arm, None, saved)).write([PRODUCT]) as session:
        outcome = session.commit(
            store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: _flow_text(lamp_arm)}
        )

    [hand] = _decisions(lamp_arm, "DR-011")
    assert outcome.decision_id is None and not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [
        (CONFLICT, hand.relative_to(lamp_arm).as_posix())
    ]
    assert hand.read_text(encoding="utf-8") == saved
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


@dataclasses.dataclass(frozen=True)
class _LinkWhileRendering:
    """A decision writer during whose rendering a dangling link to `referent`, a project path, lands at the
    allocated decision's path."""

    root: Path
    referent: str

    def render(self, decision: Decision) -> tuple[str, str]:
        path, text = RecordStoreDecisionWriter().render(decision)
        os.symlink(f"{self.root}/{self.referent}", self.root / path)  # a str keeps a trailing slash
        return path, text


def test_a_dangling_link_at_the_allocated_decision_path_is_a_conflict_and_is_left_as_it_was(
    lamp_arm: Path,
) -> None:
    """S13 review r2, P1 (FR-061): a dangling link into the project lands at the allocated decision's path while
    the decision renders. The link takes the name, so the commit refuses with flow.write.conflict naming that path:
    the link is left as it was, its referent is not created and product.yaml keeps its bytes."""
    referent = f"{documents.DECISIONS_DIR}/not-there.md"
    product = (lamp_arm / PRODUCT).read_bytes()
    with WriteBoundary(lamp_arm, _LinkWhileRendering(lamp_arm, referent)).write([PRODUCT]) as session:
        outcome = session.commit(
            store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: _flow_text(lamp_arm)}
        )

    [link] = _decisions(lamp_arm, "DR-011")
    assert outcome.decision_id is None and not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [
        (CONFLICT, link.relative_to(lamp_arm).as_posix())
    ]
    assert link.is_symlink() and link.readlink() == lamp_arm / referent
    assert not os.path.lexists(lamp_arm / referent)
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_link_at_the_allocated_decision_path_that_cant_be_read_through_is_a_conflict(
    lamp_arm: Path,
) -> None:
    """S13 final delta, P1: the link landing at the allocated decision's path while it renders points through a
    regular file (`product.yaml/`), so reading through it fails with ENOTDIR. The name is still taken: the commit
    refuses with flow.write.conflict instead of raising, and the link and product.yaml are left as they were."""
    product = (lamp_arm / PRODUCT).read_bytes()
    with WriteBoundary(lamp_arm, _LinkWhileRendering(lamp_arm, f"{PRODUCT}/")).write([PRODUCT]) as session:
        outcome = session.commit(
            store.read_decision(lamp_arm, _source(lamp_arm)), {PRODUCT: _flow_text(lamp_arm)}
        )

    [link] = _decisions(lamp_arm, "DR-011")
    assert outcome.decision_id is None and not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [
        (CONFLICT, link.relative_to(lamp_arm).as_posix())
    ]
    assert link.is_symlink()
    assert (lamp_arm / PRODUCT).read_bytes() == product
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_refused_flow_write_leaves_no_record_journal_folder(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S13 review r1, P1: on a project whose lock file is there but that never had a record journal, a flow write
    whose effect is past the record text bound is refused with record.too_large before it journals anything, and it
    leaves no `.benchhand/record-txn/` folder behind. The bound is lowered here."""
    with ProjectLock.hold(lamp_arm):  # makes .benchhand/lock
        pass
    assert (lamp_arm / ".benchhand" / "lock").exists() and not (lamp_arm / store.TXN_FOLDER).exists()
    before = tree(lamp_arm)
    decision = store.read_decision(lamp_arm, _source(lamp_arm))
    bound = max(
        len(before[PRODUCT]), len((lamp_arm / documents.DECISIONS_DIR / _source(lamp_arm)).read_bytes())
    )
    monkeypatch.setattr(store, "MAX_DOCUMENT_BYTES", WorkLimit("record.text_bytes", bound, "bytes"))

    with _boundary(lamp_arm).write([PRODUCT]) as session:
        outcome = session.commit(decision, {PRODUCT: "x" * (bound + 1)})

    assert [finding.code for finding in outcome.findings] == ["record.too_large"]
    assert not (lamp_arm / store.TXN_FOLDER).exists()
    assert tree(lamp_arm) == before


# --- simple containment ----------------------------------------------------------------------------------


def test_a_flow_write_refuses_a_target_outside_the_project_or_not_regular_and_writes_nothing(
    lamp_arm: Path, tmp_path: Path
) -> None:
    """Security cut S13 (ADR-0026, simple containment): the write session reads each file it names with the
    contained read. product.yaml as a link to a file outside the project gives flow.file.outside_root, and as a
    FIFO flow.file.not_regular, each before any session starts, and the tree stays as it was."""
    outside = tmp_path / "outside.yaml"
    outside.write_text("placeholder outside the project\n", encoding="utf-8")
    (lamp_arm / PRODUCT).unlink()
    found: list[str] = []
    for make in (lambda: (lamp_arm / PRODUCT).symlink_to(outside), lambda: os.mkfifo(lamp_arm / PRODUCT)):
        (lamp_arm / PRODUCT).unlink(missing_ok=True)
        make()
        before = tree(lamp_arm)
        with pytest.raises(FlowFileError) as refused, _boundary(lamp_arm).write([PRODUCT]):
            pytest.fail("a session whose read refuses never starts")
        found.append(refused.value.finding().code)
        assert tree(lamp_arm) == before

    assert found == [OUTSIDE_ROOT, NOT_REGULAR]
    assert outside.read_text(encoding="utf-8") == "placeholder outside the project\n"


# --- decision id allocation ------------------------------------------------------------------------------


def test_two_flow_writes_in_a_row_take_the_next_two_ids_each_in_its_file_and_front_matter(
    lamp_arm: Path,
) -> None:
    """FR-061, spec 012 FR-005: each write takes the next id from the project's one allocator, whatever id the
    decision it was given carries, and its file holds that id in its name and its front matter."""
    assert store.read_decision(lamp_arm, _source(lamp_arm)).id != "DR-011"

    ids = [write(lamp_arm, _flow_text(lamp_arm)) for _ in range(2)]

    assert ids == ["DR-011", "DR-012"]
    for key in ids:
        [path] = _decisions(lamp_arm, key)
        front, _ = split_front_matter(path.read_text(encoding="utf-8"))
        assert front["id"] == key


def test_a_decision_file_saved_by_hand_moves_the_next_flow_id_past_it(lamp_arm: Path) -> None:
    """The allocator reads the decision files under the lock, so a decision saved by hand with the next id is
    never written over: the flow write takes the one after it."""
    source = (lamp_arm / documents.DECISIONS_DIR / _source(lamp_arm)).read_text(encoding="utf-8")
    front_id = store.read_decision(lamp_arm, _source(lamp_arm)).id
    hand = lamp_arm / documents.decision_path("DR-011-placeholder-hand-save.md")
    hand.write_text(source.replace(f"id: {front_id}", "id: DR-011", 1), encoding="utf-8")

    assert write(lamp_arm, _flow_text(lamp_arm)) == "DR-012"
    assert _decisions(lamp_arm, "DR-011") == [hand]


# --- reads and writes gated on legacy flow state ---------------------------------------------------------


@pytest.fixture
def prototype(flow_folder: Path) -> Flow:
    return _flow(flow_folder)


def _legacy_project(name: str, root: Path) -> Path:
    return from_fixture(name, root / "project")


def test_the_first_flow_read_settles_a_legacy_tree_and_says_so_once(tmp_path: Path, prototype: Flow) -> None:
    """Security cut S13: a policy load on a project whose previous release left an unsettled flow commit settles
    it first, under the project lock, to what the old readers showed, and retires `.benchhand/flow/`. The run that
    settled reports each set-aside file once, as an info by its project path; the next read reports nothing."""
    root = _legacy_project("unsettled-in-force", tmp_path)
    service = PolicyService(_boundary(root), prototype)

    first = service.load()
    second = service.load()

    assert design(root) == SETTLED["unsettled-in-force"]
    assert not (root / ".benchhand" / "flow").exists()
    assert [path.name for path in (root / ".benchhand").glob("flow.retired-*")] != []
    assert [(finding.code, finding.path, finding.severity.value) for finding in first.records] == [
        (LEGACY_SET_ASIDE, SET_ASIDE, "info"),
        (LEGACY_SET_ASIDE, TRIALS_SET_ASIDE, "info"),
    ]
    assert str(root) not in " ".join(finding.message for finding in first.records)
    assert second.records == ()


def test_a_legacy_tree_the_settle_cant_decide_refuses_the_read_and_the_write_unchanged(
    tmp_path: Path,
    prototype: Flow,
) -> None:
    """Security cut S13: a conflicted commit of the previous release can't be settled. A policy load and a policy
    change each refuse with flow.legacy_state_unresolved as their finding, and every file stays byte for byte."""
    root = _legacy_project("conflicted", tmp_path)
    service = PolicyService(_boundary(root), prototype)
    before = tree(root)

    load = service.load()
    change = service.set(RigorChange(Rigor.regulated, "Regulated."), today=TODAY)

    assert load.policy is None and {finding.code for finding in load.findings} == {LEGACY_UNRESOLVED}
    assert change.decision_id is None and {finding.code for finding in change.findings} == {LEGACY_UNRESOLVED}
    assert tree(root) == before
    assert (root / ".benchhand" / "flow" / "commits").is_dir()


def test_a_flow_write_on_a_legacy_tree_settles_it_before_it_reads(tmp_path: Path) -> None:
    """The write session settles the previous release's state before its own read: it reads the bytes the old
    readers showed, and the settle's notices come with the session's records."""
    root = _legacy_project("unsettled-set-aside", tmp_path)

    with _boundary(root).write([PRODUCT]) as session:
        read = session.state.files[PRODUCT]
        records = [(finding.code, finding.path) for finding in session.state.records]

    assert read == SETTLED["unsettled-set-aside"][PRODUCT].encode()
    assert records == [(LEGACY_SET_ASIDE, SET_ASIDE)]
    assert not (root / ".benchhand" / "flow").exists()


def test_an_evaluation_read_settles_a_legacy_tree_first_and_gives_its_notices(tmp_path: Path) -> None:
    """S13 review r1, P1: the evaluation reader settles the previous release's flow state before it reads the
    record, so it reads the bytes the old readers showed, and the run that settled gives the settle's notices apart
    from the record's findings."""
    root = _legacy_project("unsettled-in-force", tmp_path)

    read = read_evaluation_record(root)

    assert design(root) == SETTLED["unsettled-in-force"]
    assert not (root / ".benchhand" / "flow").exists()
    assert [(finding.code, finding.path) for finding in read.records] == [
        (LEGACY_SET_ASIDE, SET_ASIDE),
        (LEGACY_SET_ASIDE, TRIALS_SET_ASIDE),
    ]


def test_a_legacy_tree_the_settle_cant_decide_refuses_each_read_with_the_settles_own_findings(
    tmp_path: Path, prototype: Flow
) -> None:
    """S13 review r1, P1: on a conflicted commit of the previous release, an evaluation read and a policy load each
    give no result and exactly the findings the settle refused with, its repair instruction included, and every
    file stays byte for byte."""
    root = _legacy_project("conflicted", tmp_path)
    with pytest.raises(LegacyFlowRefusedError) as refused:
        settle(from_fixture("conflicted", tmp_path / "copy"))
    expected = [(finding.code, finding.path, finding.message) for finding in refused.value.findings()]
    before = tree(root)

    read = read_evaluation_record(root)
    load = PolicyService(_boundary(root), prototype).load()

    assert read.record is None and [(f.code, f.path, f.message) for f in read.findings] == expected
    assert load.policy is None and [(f.code, f.path, f.message) for f in load.findings] == expected
    assert tree(root) == before


def test_a_file_at_the_legacy_commits_folder_refuses_the_read_and_the_write_with_a_finding(
    lamp_arm: Path, prototype: Flow
) -> None:
    """S13 review r1, P1: a regular file where the previous release kept `.benchhand/flow/commits/` is legacy
    state the settle can't read. A policy load and a flow write each refuse with flow.legacy_state_unresolved,
    never an uncaught OSError, and nothing is written."""
    commits = lamp_arm / ".benchhand" / "flow" / "commits"
    commits.parent.mkdir(parents=True)
    commits.write_text("placeholder, not a folder\n", encoding="utf-8")
    before = tree(lamp_arm)

    load = PolicyService(_boundary(lamp_arm), prototype).load()
    with pytest.raises(JournalRefusedError) as refused, _boundary(lamp_arm).write([PRODUCT]):
        pytest.fail("a session whose settle refuses never starts")

    assert load.policy is None and {finding.code for finding in load.findings} == {LEGACY_UNRESOLVED}
    assert {finding.code for finding in refused.value.findings()} == {LEGACY_UNRESOLVED}
    assert tree(lamp_arm) == before


def test_a_legacy_commits_probe_that_fails_refuses_the_read_and_the_write_with_a_finding(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S13 review r2, P1: the probe for `.benchhand/flow/commits` raises PermissionError, as on an unsearchable
    `.benchhand/flow/`. An evaluation read and a flow write each refuse with flow.legacy_state_unresolved, never an
    uncaught OSError, and nothing is written. The probe is patched rather than the folder's mode."""
    real = Path.exists

    def probe(self: Path, *, follow_symlinks: bool = True) -> bool:
        if self.parts[-3:] == (".benchhand", "flow", "commits"):
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, follow_symlinks=follow_symlinks)

    before = tree(lamp_arm)
    monkeypatch.setattr(Path, "exists", probe)

    read = read_evaluation_record(lamp_arm)
    with pytest.raises(JournalRefusedError) as refused, _boundary(lamp_arm).write([PRODUCT]):
        pytest.fail("a session whose settle refuses never starts")

    assert read.record is None and {finding.code for finding in read.findings} == {LEGACY_UNRESOLVED}
    assert {finding.code for finding in refused.value.findings()} == {LEGACY_UNRESOLVED}
    monkeypatch.undo()
    assert tree(lamp_arm) == before


def test_a_policy_read_that_fails_after_the_settle_keeps_its_notices(tmp_path: Path, prototype: Flow) -> None:
    """S13 review r1, P1: the settle succeeds, then design/policy.yaml can't be read (a folder here). The policy
    load refuses, and the run that settled still gives the settle's one-time notices."""
    root = _legacy_project("unsettled-in-force", tmp_path)
    (root / documents.POLICY.path).unlink(missing_ok=True)
    (root / documents.POLICY.path).mkdir()

    load = PolicyService(_boundary(root), prototype).load()

    assert load.policy is None and load.findings != ()
    assert [(finding.code, finding.path) for finding in load.records] == [
        (LEGACY_SET_ASIDE, SET_ASIDE),
        (LEGACY_SET_ASIDE, TRIALS_SET_ASIDE),
    ]
