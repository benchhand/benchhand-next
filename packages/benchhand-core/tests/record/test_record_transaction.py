# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record transaction (spec 005, FR-006, FR-080, FR-081, SC-017; data-model.md, Record transaction; beads
bhn-t442 and bhn-6rao): one writer at a time, the flow lock before the record transaction lock, a journal of
earlier bytes that the next store open restores, and reads that see one committed state.

Every test runs on a copy of the migrated lamp-arm record in tmp_path. A second writer is a real child process
that stops at a named write and waits for its input to close, or a thread of this one; each step waits on a line,
an event or a flock probe, never on a timer, and every wait is bounded by WAIT so a hang fails the test."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.config import REGISTRY, ConfigPaths, load_config, resolve_limits
from benchhand_core.flow import boundary as boundary_module
from benchhand_core.flow.boundary import WriteBoundary, WriteOutcome
from benchhand_core.flow.commits import commit_states
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError, RecordTooLargeError, RecordTransactionError, WorkLimit
from benchhand_core.record.model import as_json
from benchhand_core.record.validate import validate
from benchhand_core.storage import fences as fences_module

WAIT = 60  # seconds: the most any step waits for another process or thread
PRODUCT = documents.PRODUCT.path
REQUIREMENTS = documents.REQUIREMENTS.path
INTERFACES = documents.INTERFACES.path
ASSEMBLY = documents.ASSEMBLY.path
SOURCE_DECISION = "DR-004-bushings-lampholder-insert-and-retaining-rings-for-production.md"
NEXT_FREE = "DR-011"  # the lamp-arm record holds DR-001 to DR-005 and DR-010
OLD_TOLERANCE, NEW_TOLERANCE = 'general_tolerance: "ISO 2768-m"', 'general_tolerance: "ISO 2768-f"'
OUTSIDE_TEXT = b"a file outside the project\n"

_CHILD = r"""
import dataclasses, json, sys
from pathlib import Path

from benchhand_core.record import store

root, plan = Path(sys.argv[1]), json.loads(sys.argv[2])
real = store._replace_through
stopped = []

def replaced_then_wait(fds, folders, name, path, text):
    real(fds, folders, name, path, text)
    if not stopped and path.startswith(plan["stop_after"]):
        stopped.append(path)
        print("stopped", flush=True)
        sys.stdin.read()

store._replace_through = replaced_then_wait

def decision(decision_id):
    source = store.read_decision(root, plan["source"])
    front = source.front.model_copy(update={"id": decision_id})
    return dataclasses.replace(source, slug=plan["slug"], front=front)

found = None
if plan["kind"] == "save_decision":
    found = plan["id"]
    store.save_decision(root, decision(found))
else:
    allocates = plan["kind"] == "allocate"
    with store.RecordTransaction(root, targets=list(plan["writes"]), allocates=allocates) as transaction:
        if allocates:
            found = transaction.allocate_decision_id()
            transaction.write(*store.render_new_decision(decision(found)))
        for path, text in plan["writes"].items():
            transaction.write(path, text)
print("committed " + json.dumps(found), flush=True)
"""
"""A writer process: it runs the transaction `plan` names, says `stopped` after its first replace of a path
that starts with `plan["stop_after"]`, waits there for its input to close, and says `committed` at the end."""

_FLOW_HOLDER = """
import sys
from pathlib import Path

from benchhand_core.record.store import flow_lock

with flow_lock(Path(sys.argv[1])):
    print("held", flush=True)
    sys.stdin.read()
"""
"""A flow write boundary stand-in: it holds only spec 001's flow lock until its input closes."""

_BOUNDARY = """
import json, sys
from pathlib import Path

from benchhand_core.record.store import flow_lock

root, plan = Path(sys.argv[1]), json.loads(sys.argv[2])
with flow_lock(root):
    print("held", flush=True)
    sys.stdin.readline()
    (root / plan["path"]).write_text(plan["text"], encoding="utf-8")
print("written", flush=True)
"""
"""A flow write boundary stand-in that publishes a decision (spec 001, FR-061): under the flow lock alone, it writes
the decision file `plan` names once it reads a line."""


# --- helpers ------------------------------------------------------------------------------------------------


def tree(root: Path, below: str = "") -> dict[str, bytes]:
    """Every file under `root`/`below` with its bytes, by its path from `root`."""
    top = root / below
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in top.rglob("*") if path.is_file()}


def record_files(root: Path) -> dict[str, bytes]:
    return tree(root, documents.DESIGN)


PROOF = ".benchhand/anchored"


def proof_of(root: Path) -> dict[str, bytes]:
    """The proof every save writes into the project folder `root` once it has flushed the folder's chain (spec 005,
    bhn-9qao; r2 review, F2), as `tree` shows it: version 2, its salt and its own inode, then the ancestry, the
    device and inode of each folder from the top down to `root`, each with its salted name's digest. The oracle
    takes the salt and the ancestry's length from the file and works out every line from `root`'s own ancestors."""
    proof = root / PROOF
    head, *lines = proof.read_bytes().decode("ascii").splitlines()
    salt = bytes.fromhex(head.split(" ")[3])
    folders = [*reversed(root.parents), root][-len(lines) :] if lines else []
    text = f"benchhand anchored 2 {salt.hex()} {proof.stat().st_ino}\n"
    for folder in folders:
        found, digest = folder.stat(), hashlib.sha256(salt + os.fsencode(folder.name)).hexdigest()[:16]
        text += f"{found.st_dev} {found.st_ino} {digest}\n"
    return {PROOF: text.encode()}


def changed_pair(root: Path, tag: str = "changed") -> dict[str, str]:
    """New texts of product.yaml and requirements.yaml: a finer general tolerance, and a first rationale `tag`."""
    product = (root / PRODUCT).read_text(encoding="utf-8")
    assert OLD_TOLERANCE in product
    requirements = (root / REQUIREMENTS).read_text(encoding="utf-8")
    rationale = store.read_document(root, documents.REQUIREMENTS).requirements[0].rationale
    assert rationale and f'"{rationale}"' in requirements
    return {
        PRODUCT: product.replace(OLD_TOLERANCE, NEW_TOLERANCE),
        REQUIREMENTS: requirements.replace(f'"{rationale}"', f'"{tag}"', 1),
    }


def pair_of(read: store.RecordRead) -> tuple[str, str]:
    """The state a read saw of the pair `changed_pair` writes: the tolerance and the first rationale."""
    assert read.product is not None and read.requirements is not None
    return as_json(read.product)["general_tolerance"], as_json(read.requirements)["requirements"][0][
        "rationale"
    ]


def commit(root: Path, writes: dict[str, str]) -> None:
    with store.RecordTransaction(root, targets=list(writes)) as transaction:
        for path, text in writes.items():
            transaction.write(path, text)


def codes(caught: pytest.ExceptionInfo[RecordError] | RecordError) -> list[str]:
    error = caught.value if isinstance(caught, pytest.ExceptionInfo) else caught
    return [finding.code for finding in error.findings()]


def transaction_codes(read: store.RecordRead) -> list[str]:
    return [error.code for error in read.errors if isinstance(error, RecordTransactionError)]


def _line(process: subprocess.Popen[str]) -> str:
    """The next line the child writes, waiting at most WAIT seconds."""
    assert process.stdout is not None
    ready, _, _ = select.select([process.stdout], [], [], WAIT)
    assert ready, "the child wrote nothing in time"
    return process.stdout.readline()


@contextlib.contextmanager
def writer(root: Path, plan: dict[str, Any], script: str = _CHILD) -> Iterator[subprocess.Popen[str]]:
    """A child writer, killed on the way out if it is still running."""
    command = [sys.executable, "-c", script, str(root), json.dumps(plan)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(WAIT)


def finish(process: subprocess.Popen[str]) -> str:
    """Let a stopped child go on, and give the rest of its output once it exits cleanly."""
    out, _ = process.communicate(timeout=WAIT)
    assert process.returncode == 0, out
    return out


def kill(process: subprocess.Popen[str]) -> None:
    process.send_signal(signal.SIGKILL)
    assert process.wait(WAIT) == -signal.SIGKILL


def held(path: Path) -> bool:
    """Whether another open holds the file or folder at `path` under any flock; False when it is absent."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def interrupted(root: Path, writes: dict[str, str], stop_after: str) -> None:
    """A transaction of `writes` in a child process, killed once it has replaced `stop_after`."""
    plan = {"kind": "writes", "writes": writes, "stop_after": stop_after}
    with writer(root, plan) as process:
        assert _line(process) == "stopped\n"
        kill(process)


def wait_flagged(monkeypatch: pytest.MonkeyPatch, thread_name: str) -> threading.Event:
    """An event set when the thread `thread_name` would wait for an exclusive flock another open holds."""
    waiting = threading.Event()
    real_flock = fences_module.fcntl.flock

    def flock(fd: int, operation: int) -> None:
        if threading.current_thread().name == thread_name and operation == fcntl.LOCK_EX:
            try:
                return real_flock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                waiting.set()
        return real_flock(fd, operation)

    monkeypatch.setattr(fences_module.fcntl, "flock", flock)
    return waiting


def run_in_thread(name: str, work: Callable[[], Any], results: list[Any]) -> threading.Thread:
    def run() -> None:
        try:
            results.append(work())
        except BaseException as failure:  # handed to the test, which asserts on it
            results.append(failure)

    thread = threading.Thread(target=run, name=name)
    thread.start()
    return thread


# --- write and fail -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failing", "landed"),
    [(2, False), (4, True)],
    ids=["refused-after-the-first-write", "failing-once-the-last-write-landed"],
)
def test_a_failed_write_leaves_every_file_as_it_was_and_no_created_file(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, failing: int, landed: bool
) -> None:
    """FR-006 and the bead's first criterion, through save_record (lead ruling 2): a save that changes two files,
    creates a part file and changes a decision fails on its second write, or once its fourth and last write has
    landed. Every file is byte-identical to before, the created part file is gone, and no journal is left."""
    record = store.load_record(lamp_arm)
    texts = changed_pair(lamp_arm)
    record.product = store.document_from_text(documents.PRODUCT, texts[PRODUCT])
    record.requirements = store.document_from_text(documents.REQUIREMENTS, texts[REQUIREMENTS])
    record.parts["LMP-0099"] = record.parts["LMP-0001"].model_copy(update={"pn": "LMP-0099"})
    decision = record.decisions["DR-004"]
    record.decisions["DR-004"] = dataclasses.replace(decision, body=f"{decision.body}\nA later note.\n")
    before = record_files(lamp_arm)
    real = store._replace_through
    written: list[str] = []

    def replace(fds: list[int], folders: list[str], name: str, path: str, text: str | bytes) -> None:
        if path.startswith(f"{documents.DESIGN}/"):
            written.append(path)
            if len(written) == failing:
                if landed:
                    real(fds, folders, name, path, text)
                raise OSError(errno.ENOSPC, f"the disk at {lamp_arm} is full")
        real(fds, folders, name, path, text)

    monkeypatch.setattr(store, "_replace_through", replace)

    with pytest.raises(RecordError) as caught:
        store.save_record(lamp_arm, record)

    assert caught.value.message == "cannot be written: the system refused it (ENOSPC)"
    assert str(lamp_arm) not in str(caught.value)
    order = [PRODUCT, REQUIREMENTS, documents.part("LMP-0099").path, documents.decision_path(SOURCE_DECISION)]
    assert written[:failing] == order[:failing]  # then the roll-back's own writes
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()
    assert store.read_record(lamp_arm).errors == []


# --- one writer at a time -----------------------------------------------------------------------------------


def test_a_second_writer_is_refused_with_one_record_busy_and_writes_nothing(lamp_arm: Path) -> None:
    """SC-017: a child holds a transaction of two files mid-way, after its first write. A second transaction
    from this process is refused with one record.busy and changes no record file and no transaction state; the
    child then commits."""
    writes = {
        REQUIREMENTS: changed_pair(lamp_arm)[REQUIREMENTS],
        INTERFACES: (lamp_arm / INTERFACES).read_text(),
    }
    with writer(lamp_arm, {"kind": "writes", "writes": writes, "stop_after": REQUIREMENTS}) as process:
        assert _line(process) == "stopped\n"
        before = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)

        with pytest.raises(RecordError) as caught:
            store.save_document_text(lamp_arm, documents.ASSEMBLY, (lamp_arm / ASSEMBLY).read_text() + "\n")

        after = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
        assert finish(process).startswith("committed")

    assert codes(caught) == ["record.busy"]
    assert after == before
    assert (lamp_arm / REQUIREMENTS).read_text(encoding="utf-8") == writes[REQUIREMENTS]


@pytest.mark.parametrize("holder", ["allocate", "save_decision"])
def test_a_decision_id_is_allocated_under_the_flow_lock_so_two_writers_never_share_one(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, holder: str
) -> None:
    """FR-081's allocation, and the contention test of lead ruling 1 (bhn-6rao, spec 012 FR-005): a child writes a
    new decision, by a transaction that allocates its id or by save_decision, and stops before it commits. A
    transaction here that allocates an id waits for the flow lock, so it allocates only once the child's decision
    is in place: the two ids differ, and each is held by one file."""
    plan = {
        "kind": holder,
        "writes": {},
        "stop_after": f"{documents.DECISIONS_DIR}/",
        "source": SOURCE_DECISION,
    }
    plan |= {"slug": "child-decision", "id": NEXT_FREE}
    waiting = wait_flagged(monkeypatch, "allocator")
    results: list[Any] = []

    def allocate() -> str:
        source = store.read_decision(lamp_arm, SOURCE_DECISION)
        with store.RecordTransaction(lamp_arm, allocates=True) as transaction:
            found = transaction.allocate_decision_id()
            front = source.front.model_copy(update={"id": found})
            transaction.write(
                *store.render_new_decision(dataclasses.replace(source, slug="this-one", front=front))
            )
        return found

    with writer(lamp_arm, plan) as process:
        assert _line(process) == "stopped\n"
        thread = run_in_thread("allocator", allocate, results)
        assert waiting.wait(WAIT)
        child = json.loads(finish(process).removeprefix("committed "))
        thread.join(WAIT)

    assert not thread.is_alive()
    [mine] = results
    assert child == NEXT_FREE and mine == "DR-012"
    names = sorted(path.name for path in (lamp_arm / documents.DECISIONS_DIR).glob("DR-01[12]-*.md"))
    assert names == ["DR-011-child-decision.md", "DR-012-this-one.md"]


def test_an_allocation_waits_for_a_boundary_writer_that_holds_only_the_flow_lock(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lead ruling 1 (bhn-6rao, spec 012 FR-005): spec 001's write boundary publishes a decision under the flow
    lock alone. A transaction that allocates an id takes that lock first, so it waits while the boundary holds it
    and then allocates past the boundary's decision; it never takes the same id."""
    source = store.read_decision(lamp_arm, SOURCE_DECISION)
    front = source.front.model_copy(update={"id": NEXT_FREE})
    path, text = store.render_new_decision(dataclasses.replace(source, slug="boundary-decision", front=front))
    waiting_or_done = wait_flagged(monkeypatch, "allocator")
    results: list[Any] = []

    def allocate() -> str:
        try:
            with store.RecordTransaction(lamp_arm, allocates=True) as transaction:
                found = transaction.allocate_decision_id()
                mine = dataclasses.replace(
                    source, slug="this-one", front=source.front.model_copy(update={"id": found})
                )
                transaction.write(*store.render_new_decision(mine))
            return found
        finally:
            waiting_or_done.set()

    with writer(lamp_arm, {"path": path, "text": text}, _BOUNDARY) as process:
        assert _line(process) == "held\n"
        thread = run_in_thread("allocator", allocate, results)
        assert waiting_or_done.wait(WAIT)
        assert process.stdin is not None
        process.stdin.write("publish\n")
        process.stdin.flush()
        assert finish(process) == "written\n"
        thread.join(WAIT)

    assert not thread.is_alive() and results == ["DR-012"]
    names = sorted(path.name for path in (lamp_arm / documents.DECISIONS_DIR).glob("DR-01[12]-*.md"))
    assert names == ["DR-011-boundary-decision.md", "DR-012-this-one.md"]


def test_the_flow_lock_is_taken_before_the_record_transaction_lock(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lead ruling 1 (bhn-6rao): a transaction that writes a flow effect target takes `.benchhand/flow/.lock`,
    waiting, and only then `.benchhand/record-txn/lock`, without waiting. Every exclusive flock it takes is noted
    by the file it locks."""
    taken: list[tuple[tuple[int, int], int]] = []
    real_flock = fences_module.fcntl.flock

    def flock(fd: int, operation: int) -> None:
        if not operation & fcntl.LOCK_UN:
            status = os.fstat(fd)
            taken.append(((status.st_dev, status.st_ino), operation))
        return real_flock(fd, operation)

    monkeypatch.setattr(fences_module.fcntl, "flock", flock)
    store.save_document_text(lamp_arm, documents.PRODUCT, changed_pair(lamp_arm)[PRODUCT])

    def identity(path: str) -> tuple[int, int]:
        status = (lamp_arm / path).stat()
        return status.st_dev, status.st_ino

    order = [
        (identity_, operation) for identity_, operation in taken if identity_ != identity(".benchhand/flow")
    ]
    assert order == [
        (identity(store.FLOW_LOCK_PATH), fcntl.LOCK_EX),
        (identity(store.TXN_LOCK), fcntl.LOCK_EX | fcntl.LOCK_NB),
    ]


def test_a_writer_waiting_for_the_flow_lock_holds_no_record_transaction_lock(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lead ruling 1 (bhn-6rao): while another process holds the flow lock, a transaction of a flow effect target
    waits for it holding nothing of `.benchhand/record-txn/lock`, so it never takes that lock before the flow
    lock; a transaction of other files meanwhile writes."""
    store.recover(lamp_arm)  # the lock files exist
    waiting = wait_flagged(monkeypatch, "flow-writer")
    results: list[Any] = []
    texts = changed_pair(lamp_arm)
    with writer(lamp_arm, {}, _FLOW_HOLDER) as process:
        assert _line(process) == "held\n"
        thread = run_in_thread("flow-writer", lambda: commit(lamp_arm, {PRODUCT: texts[PRODUCT]}), results)
        assert waiting.wait(WAIT)
        txn_lock_held_while_waiting = held(lamp_arm / store.TXN_LOCK)
        commit(
            lamp_arm, {REQUIREMENTS: texts[REQUIREMENTS]}
        )  # not a flow effect target: it needs no flow lock
        finish(process)
        thread.join(WAIT)

    assert not txn_lock_held_while_waiting
    assert not thread.is_alive() and results == [None]
    assert record_files(lamp_arm)[PRODUCT].decode() == texts[PRODUCT]
    assert record_files(lamp_arm)[REQUIREMENTS].decode() == texts[REQUIREMENTS]


def test_a_new_decision_id_that_is_taken_or_malformed_is_refused(lamp_arm: Path) -> None:
    """FR-005 and FR-081: under the lock, an existing id is refused, a malformed one too, and nothing is written."""
    before = record_files(lamp_arm)
    with store.RecordTransaction(lamp_arm, allocates=True) as transaction:
        with pytest.raises(RecordError) as taken:
            transaction.claim_decision_id("DR-004")
        with pytest.raises(RecordError) as malformed:
            transaction.claim_decision_id("DR-4")
        transaction.claim_decision_id(NEXT_FREE)
        assert transaction.allocate_decision_id() == "DR-012"  # past the claimed one

    assert codes(taken) == ["decision.duplicate"] and codes(malformed) == ["decision.file_name"]
    assert record_files(lamp_arm) == before


# --- recovery -----------------------------------------------------------------------------------------------


def test_a_writer_killed_after_its_first_write_is_rolled_back_by_the_next_store_open(lamp_arm: Path) -> None:
    """SC-017 and the bead's fourth criterion: a child killed after its first of two writes leaves the journal.
    A reader reports the transaction open and restores nothing; the next store open restores every file
    byte-identical and reports one record.transaction_recovered; then the record reads."""
    before = record_files(lamp_arm)
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    assert record_files(lamp_arm) != before  # the first write landed

    assert transaction_codes(store.read_record(lamp_arm)) == ["record.transaction_open"]
    assert record_files(lamp_arm) != before  # a reader never restores
    recovered = store.recover(lamp_arm)

    assert [(finding.code, finding.severity.value, finding.path) for finding in recovered] == [
        ("record.transaction_recovered", "info", store.TXN_JOURNAL)
    ]
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()
    assert store.read_record(lamp_arm).errors == []
    assert store.recover(lamp_arm) == []


def _unreadable_manifest(journal: Path) -> None:
    (journal / "manifest.json").chmod(0o000)


def _garbled_manifest(journal: Path) -> None:
    (journal / "manifest.json").write_bytes(b"{not json")


def _damaged_entry(journal: Path) -> None:
    (journal / "0").write_bytes(b"other bytes\n")


def _missing_entry(journal: Path) -> None:
    (journal / "0").unlink()


def _journal_not_a_folder(journal: Path) -> None:
    for entry in journal.iterdir():
        entry.unlink()
    journal.rmdir()
    journal.write_bytes(b"")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
@pytest.mark.parametrize(
    "spoil", [_unreadable_manifest, _garbled_manifest, _damaged_entry, _missing_entry, _journal_not_a_folder]
)
def test_a_journal_that_cant_be_restored_refuses_every_write(
    lamp_arm: Path, spoil: Callable[[Path], None]
) -> None:
    """The bead's fourth criterion, failing closed: a journal that can't be read, parsed or checked against its
    sizes and digests is never taken as absent. The next store open and every later write are refused with
    record.transaction_unrecoverable naming the journal, and no file changes."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    journal = lamp_arm / store.TXN_JOURNAL
    spoil(journal)
    left = record_files(lamp_arm)
    try:
        with pytest.raises(RecordTransactionError) as on_open:
            store.recover(lamp_arm)
        with pytest.raises(RecordTransactionError) as on_write:
            store.save_document_text(lamp_arm, documents.ASSEMBLY, (lamp_arm / ASSEMBLY).read_text() + "\n")
    finally:
        if journal.is_dir() and (journal / "manifest.json").exists():
            (journal / "manifest.json").chmod(0o600)

    for caught in (on_open, on_write):
        assert caught.value.code == "record.transaction_unrecoverable"
        assert caught.value.path == store.TXN_JOURNAL
        assert str(lamp_arm) not in str(caught.value.findings())
    assert record_files(lamp_arm) == left
    assert os.path.lexists(journal)


def test_a_restore_target_replaced_by_a_link_outside_the_root_is_refused(
    lamp_arm: Path, tmp_path: Path
) -> None:
    """FR-080 and the bead's last criterion: after an interrupted transaction, its first target is replaced by a
    link to a file outside the root. The restore is refused with record.path_refused at that target, so the journal
    stays and writes are refused; the outside file is unchanged."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    outside = tmp_path / "outside.yaml"
    outside.write_bytes(OUTSIDE_TEXT)
    (lamp_arm / PRODUCT).unlink()
    (lamp_arm / PRODUCT).symlink_to(outside)

    with pytest.raises(RecordTransactionError) as caught:
        store.recover(lamp_arm)

    assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
        ("record.transaction_unrecoverable", store.TXN_JOURNAL),
        ("record.path_refused", PRODUCT),
    ]
    assert outside.read_bytes() == OUTSIDE_TEXT
    assert (lamp_arm / PRODUCT).is_symlink()
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


# --- the journal's bounds -----------------------------------------------------------------------------------


def test_the_journal_bounds_have_their_defaults() -> None:
    assert (store.MAX_JOURNAL_ENTRIES.name, store.MAX_JOURNAL_ENTRIES.value) == (
        "record.max_journal_entries",
        10_000,
    )
    assert (store.MAX_JOURNAL_BYTES.name, store.MAX_JOURNAL_BYTES.value) == (
        "record.max_journal_bytes",
        64 * 2**20,
    )


@pytest.mark.parametrize("bound", ["max_journal_entries", "max_journal_bytes"])
def test_a_transaction_past_a_journal_bound_is_refused_before_any_write(lamp_arm: Path, bound: str) -> None:
    """A transaction whose journal would pass its entry or byte bound, as the project's benchhand.toml lowers it,
    is refused with record.too_large before the journal or any target is written."""
    project_lowers(lamp_arm, **{bound: 1 if bound == "max_journal_entries" else 100})
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        commit(lamp_arm, changed_pair(lamp_arm))

    assert (caught.value.path, caught.value.limit.name) == (store.TXN_JOURNAL, f"record.{bound}")
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


@pytest.mark.parametrize("bound", ["max_journal_entries", "max_journal_bytes"])
def test_a_journal_past_a_bound_is_not_restored_and_refuses_writes(lamp_arm: Path, bound: str) -> None:
    """Recovery reads a journal within the same bounds, as the project's benchhand.toml lowers them: one past its
    entries or bytes is refused as unrecoverable before any entry is read, and nothing is restored."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    left = record_files(lamp_arm)
    project_lowers(lamp_arm, **{bound: 1 if bound == "max_journal_entries" else 100})

    with pytest.raises(RecordTransactionError) as caught:
        store.recover(lamp_arm)

    assert caught.value.code == "record.transaction_unrecoverable"
    # PR #184 review r4, low: the bound is named, and its value in force, which the project set, never quoted
    assert caught.value.message == (
        f"the journal is past its bound record.{bound}, so writes are refused until the journal is restored or "
        "removed by hand"
    )
    assert record_files(lamp_arm) == left


# --- readers ------------------------------------------------------------------------------------------------


def test_a_read_while_another_process_holds_a_transaction_reports_it_open_and_no_validity(
    lamp_arm: Path,
) -> None:
    """The bead's fifth criterion: a child holds the lock mid-transaction, after its first write. A read reports
    record.transaction_open alone and no document; validate reports that one error; load_record raises it."""
    with writer(
        lamp_arm, {"kind": "writes", "writes": changed_pair(lamp_arm), "stop_after": PRODUCT}
    ) as process:
        assert _line(process) == "stopped\n"
        read = store.read_record(lamp_arm)
        findings = validate(lamp_arm)
        with pytest.raises(RecordTransactionError) as loaded:
            store.load_record(lamp_arm)
        finish(process)

    assert transaction_codes(read) == ["record.transaction_open"] and len(read.errors) == 1
    assert read.product is None and read.requirements is None
    assert [(finding.code, finding.severity.value) for finding in findings] == [
        ("record.transaction_open", "error")
    ]
    assert loaded.value.code == "record.transaction_open"


def after_first_file(monkeypatch: pytest.MonkeyPatch, hook: Callable[[int], None]) -> None:
    """Run `hook(n)` right after the n-th read pass reads its first file, product.yaml."""
    read_document = store.read_document
    passes: list[int] = []

    def read_then_hook(root: Path, spec: documents.DocumentSpec) -> Any:
        document = read_document(root, spec)
        if spec == documents.PRODUCT:
            passes.append(len(passes) + 1)
            hook(passes[-1])
        return document

    monkeypatch.setattr(store, "read_document", read_then_hook)


def test_a_transaction_that_commits_after_the_first_file_gives_one_state_of_the_pair(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bead's sixth criterion: after the reader's first file, a transaction changes product.yaml and
    requirements.yaml and commits. The read gives the old pair or the new pair, never one of each."""
    old = pair_of(store.read_record(lamp_arm))
    texts = changed_pair(lamp_arm)
    after_first_file(monkeypatch, lambda n: commit(lamp_arm, texts) if n == 1 else None)

    read = store.read_record(lamp_arm)

    assert read.errors == []
    assert pair_of(read) in (old, ("ISO 2768-f", "changed"))
    assert pair_of(read) == ("ISO 2768-f", "changed")  # the second pass read the committed state


def test_a_transaction_that_only_starts_after_the_first_file_gives_it_open_or_the_old_pair(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bead's seventh criterion: after the reader's first file, a writer thread writes its journal, bumps the
    generation and stops, holding the lock. The read gives record.transaction_open or the old pair, never a mix."""
    old = pair_of(store.read_record(lamp_arm))
    texts = changed_pair(lamp_arm)
    started, release = threading.Event(), threading.Event()
    real = store._replace_through

    def replace(fds: list[int], folders: list[str], name: str, path: str, text: str | bytes) -> None:
        real(fds, folders, name, path, text)
        if threading.current_thread().name == "writer" and not started.is_set():
            started.set()  # its journal is written and the generation bumped; no target is written yet
            assert release.wait(WAIT)

    monkeypatch.setattr(store, "_replace_through", replace)
    results: list[Any] = []

    def start(n: int) -> None:
        if n == 1:
            run_in_thread("writer", lambda: commit(lamp_arm, texts), results)
            assert started.wait(WAIT)

    after_first_file(monkeypatch, start)
    try:
        read = store.read_record(lamp_arm)
    finally:
        release.set()
    for thread in threading.enumerate():
        if thread.name == "writer":
            thread.join(WAIT)

    assert results == [None]
    if transaction_codes(read):
        assert transaction_codes(read) == ["record.transaction_open"] and len(read.errors) == 1
    else:
        assert pair_of(read) == old
    assert transaction_codes(read) == ["record.transaction_open"]  # the second pass found the journal


def test_a_transaction_that_commits_on_every_pass_gives_one_read_inconsistent_and_no_validity(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bead's eighth criterion: a transaction commits after the first file of every read pass. The read gives
    exactly one record.read_inconsistent and no document, and validate that one error."""
    texts = [changed_pair(lamp_arm, "first"), changed_pair(lamp_arm, "second")]
    commits: list[int] = []

    def commit_each_pass(n: int) -> None:
        commits.append(n)
        commit(lamp_arm, texts[len(commits) % 2])

    after_first_file(monkeypatch, commit_each_pass)

    read = store.read_record(lamp_arm)
    findings = validate(lamp_arm)

    assert transaction_codes(read) == ["record.read_inconsistent"] and len(read.errors) == 1
    assert read.product is None
    assert [(finding.code, finding.severity.value) for finding in findings] == [
        ("record.read_inconsistent", "error")
    ]
    assert commits == [1, 2, 3, 4]  # two passes for the read, two for validate's


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into a read-only folder")
def test_a_read_of_a_copy_whose_machine_folder_is_read_only_succeeds_and_creates_nothing(
    lamp_arm: Path,
) -> None:
    """The bead's ninth criterion: a reader takes no lock and needs no write access. With .benchhand/ and all in it
    read-only, the record reads and validates as before, and no file or folder is made."""
    expected = validate(lamp_arm)
    store.recover(lamp_arm)  # .benchhand/ holds the lock files a writer leaves
    machine = lamp_arm / ".benchhand"
    folders = [machine, *(path for path in machine.rglob("*") if path.is_dir())]
    before = sorted(lamp_arm.rglob("*"))
    for folder in folders:
        folder.chmod(0o555)
    try:
        read = store.read_record(lamp_arm)
        findings = validate(lamp_arm)
    finally:
        for folder in reversed(folders):
            folder.chmod(0o755)

    assert transaction_codes(read) == []
    assert findings == expected
    assert sorted(lamp_arm.rglob("*")) == before


def test_a_read_of_a_project_with_no_machine_folder_creates_none(lamp_arm: Path) -> None:
    store.read_record(lamp_arm)
    validate(lamp_arm)
    assert not (lamp_arm / ".benchhand").exists()


# --- round 1: durability of new folders ---------------------------------------------------------------------


def test_a_new_folder_is_flushed_into_its_parent_before_the_first_replace_and_the_journal_delete(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-081's durability (PR #184 review r1, P1): on a project with no .benchhand/, a transaction writes a file
    into a part folder it creates. Every flush and rename is noted. The project, .benchhand/'s parent, and
    .benchhand/, record-txn/'s parent, are flushed before the first target is replaced; design/parts/, the new part
    folder's parent, before the journal is deleted."""
    part = documents.part("LMP-0099").path
    text = (lamp_arm / documents.part("LMP-0001").path).read_text(encoding="utf-8")
    events: list[tuple[str, Any]] = []
    real_fsync, real_rename = os.fsync, os.rename

    def fsync(fd: int) -> None:
        status = os.fstat(fd)
        events.append(("fsync", (status.st_dev, status.st_ino)))
        real_fsync(fd)

    def rename(
        source: str, target: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        events.append(("rename", target))
        real_rename(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "rename", rename)
    assert not (lamp_arm / ".benchhand").exists() and not (lamp_arm / part).parent.exists()

    commit(lamp_arm, {part: text})

    def flushed(path: Path) -> int:
        status = path.stat()
        return events.index(("fsync", (status.st_dev, status.st_ino)))

    first_replace = events.index(("rename", Path(part).name))
    [deleted] = [
        index
        for index, (kind, name) in enumerate(events)
        if kind == "rename" and str(name).startswith(store._DISCARD_PREFIX)
    ]
    assert flushed(lamp_arm) < first_replace
    assert flushed(lamp_arm / ".benchhand") < first_replace
    assert first_replace < deleted
    assert flushed(lamp_arm / documents.PARTS_DIR) < deleted
    assert (lamp_arm / part).read_text(encoding="utf-8") == text


# --- round 1: live contention is record.busy ------------------------------------------------------------------


def test_a_save_that_meets_a_live_flow_transaction_is_refused_with_one_record_busy(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-017 (PR #184 review r1, medium): a child holds a transaction of product.yaml, a flow effect target,
    mid-way, with both locks and its journal. A save of another file in a thread here is refused with exactly one
    record.busy before it waits for any lock, and changes no record file and no transaction state; the child then
    commits."""
    writes = {PRODUCT: changed_pair(lamp_arm)[PRODUCT]}
    blocked_or_done = wait_flagged(monkeypatch, "saver")
    results: list[Any] = []

    def save() -> None:
        try:
            results.append(
                store.save_document_text(
                    lamp_arm, documents.ASSEMBLY, (lamp_arm / ASSEMBLY).read_text() + "\n"
                )
            )
        except BaseException as failure:  # handed to the test, which asserts on it
            results.append(failure)
        finally:
            blocked_or_done.set()

    with writer(lamp_arm, {"kind": "writes", "writes": writes, "stop_after": PRODUCT}) as process:
        assert _line(process) == "stopped\n"
        before = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
        thread = threading.Thread(target=save, name="saver")
        thread.start()
        assert blocked_or_done.wait(WAIT)
        answered = list(results)  # empty when the save waits for a lock instead
        after = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
        assert finish(process).startswith("committed")
        thread.join(WAIT)

    assert not thread.is_alive()
    assert len(answered) == 1 and isinstance(answered[0], RecordError)
    assert codes(answered[0]) == ["record.busy"]
    assert after == before
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == writes[PRODUCT]


# --- round 1: the effective journal bounds, checked before the reads they bound -----------------------------


def lowered(tmp_path: Path, **values: int) -> store.JournalLimits:
    """The journal bounds in force when a project's benchhand.toml sets `values` in its [record] table."""
    project = tmp_path / "config" / "benchhand.toml"
    project.parent.mkdir()
    project.write_text("[record]\n" + "".join(f"{key} = {value}\n" for key, value in values.items()))
    loaded = load_config(ConfigPaths(None, project), limit_paths=REGISTRY.key_paths())
    resolved = resolve_limits(loaded.layers)
    assert loaded.findings == () and resolved.findings == ()
    return store.JournalLimits.resolved(loaded, resolved)


def record_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The record files read through `bounded_read`, in order."""
    reads: list[str] = []
    real = store.bounded_read

    def bounded_read(stream: Any, path: str, limit: WorkLimit | None) -> bytes:
        if path.startswith(f"{documents.DESIGN}/"):
            reads.append(path)
        return real(stream, path, limit)

    monkeypatch.setattr(store, "bounded_read", bounded_read)
    return reads


def test_the_journal_bounds_in_force_are_the_project_lowered_ones(tmp_path: Path) -> None:
    limits = lowered(tmp_path, max_journal_entries=3, max_journal_bytes=4096)
    assert limits == store.JournalLimits(
        WorkLimit("record.max_journal_entries", 3, "entries"),
        WorkLimit("record.max_journal_bytes", 4096, "bytes"),
    )
    assert store.JournalLimits.default() == store.JournalLimits(
        store.MAX_JOURNAL_ENTRIES, store.MAX_JOURNAL_BYTES
    )


def test_a_transaction_past_the_lowered_entry_bound_reads_no_earlier_bytes(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CWE-400 (PR #184 review r1, medium): with a project's record.max_journal_entries lowered to 1, a
    transaction of two files is refused with record.too_large at that bound before it reads either file."""
    limits = lowered(tmp_path, max_journal_entries=1)
    texts = changed_pair(lamp_arm)
    reads = record_reads(monkeypatch)
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        with store.RecordTransaction(lamp_arm, targets=list(texts), limits=limits) as transaction:
            for path, text in texts.items():
                transaction.write(path, text)

    assert (caught.value.path, caught.value.limit) == (store.TXN_JOURNAL, limits.entries)
    assert reads == []
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_transaction_past_the_lowered_byte_bound_stops_before_the_read_that_would_pass_it(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CWE-400 (PR #184 review r1, medium): with a project's record.max_journal_bytes lowered to one byte more
    than product.yaml, a transaction of product.yaml and requirements.yaml reads product.yaml, then is refused
    with record.too_large at that bound, by requirements.yaml's size, before it reads requirements.yaml."""
    limits = lowered(tmp_path, max_journal_bytes=(lamp_arm / PRODUCT).stat().st_size + 1)
    texts = changed_pair(lamp_arm)
    assert list(texts) == [PRODUCT, REQUIREMENTS]
    reads = record_reads(monkeypatch)
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        with store.RecordTransaction(lamp_arm, targets=list(texts), limits=limits) as transaction:
            for path, text in texts.items():
                transaction.write(path, text)

    assert (caught.value.path, caught.value.limit) == (store.TXN_JOURNAL, limits.total_bytes)
    assert reads == [PRODUCT]
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


# --- round 1: the seam with spec 001's write boundary --------------------------------------------------------


def boundary_write(root: Path, text: str) -> tuple[WriteOutcome, dict[str, bytes | None], list[str]]:
    """One publication through the real write boundary: a decision and product.yaml's new `text`. It gives the
    outcome, the files the session read and the codes of its record journal settle. A session whose start
    refuses, such as a settle that meets a live record writer, read nothing: its refusal is the outcome."""
    with contextlib.ExitStack() as stack:
        try:
            session = stack.enter_context(WriteBoundary(root, RecordStoreDecisionWriter()).write([PRODUCT]))
        except RecordError as refused:
            findings = tuple(refused.findings())
            return WriteOutcome(None, findings), {}, [finding.code for finding in findings]
        read = dict(session.state.files)
        settled = [finding.code for finding in session.state.records]
        outcome = session.commit(store.read_decision(root, SOURCE_DECISION), {PRODUCT: text})
    return outcome, read, settled


def test_the_boundary_settles_a_killed_record_writers_journal_before_it_reads_and_its_write_survives(
    lamp_arm: Path,
) -> None:
    """PR #184 review r1, P1 (spec 001 FR-061 with 005 FR-081): a record writer is killed after its first write,
    product.yaml. A boundary publication then reads product.yaml as it was before that writer, publishes its own
    text, and leaves no journal, so no later store open puts older bytes over the publication."""
    before = record_files(lamp_arm)
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    assert record_files(lamp_arm) != before
    flow_text = before[PRODUCT].decode() + "# moved by the flow\n"

    outcome, read, settled = boundary_write(lamp_arm, flow_text)

    assert read[PRODUCT] == before[PRODUCT]
    assert settled == ["record.transaction_recovered"]
    assert outcome.written and outcome.findings == ()
    assert not (lamp_arm / store.TXN_JOURNAL).exists()
    assert store.recover(lamp_arm) == []
    assert (lamp_arm / PRODUCT).read_text(encoding="utf-8") == flow_text
    assert (lamp_arm / REQUIREMENTS).read_bytes() == before[REQUIREMENTS]


def test_the_boundary_refuses_to_publish_over_a_record_journal_it_cant_restore(lamp_arm: Path) -> None:
    """PR #184 review r1, P1, failing closed: after a killed record writer, its journal's manifest is garbled. A
    boundary publication is refused with record.transaction_unrecoverable naming the journal; no commit is
    published, no file changes and the journal stays."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    _garbled_manifest(lamp_arm / store.TXN_JOURNAL)
    left = record_files(lamp_arm)

    outcome, _, settled = boundary_write(lamp_arm, left[PRODUCT].decode() + "# moved by the flow\n")

    assert not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [
        ("record.transaction_unrecoverable", store.TXN_JOURNAL)
    ]
    assert settled == ["record.transaction_unrecoverable"]
    assert commit_states(lamp_arm) == {}
    assert record_files(lamp_arm) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


def record_allocation(root: Path, slug: str) -> str:
    """A new decision through a record transaction that allocates its id; it gives the id."""
    source = store.read_decision(root, SOURCE_DECISION)
    with store.RecordTransaction(root, allocates=True) as transaction:
        found = transaction.allocate_decision_id()
        mine = dataclasses.replace(source, slug=slug, front=source.front.model_copy(update={"id": found}))
        transaction.write(*store.render_new_decision(mine))
    return found


def boundary_allocation(root: Path, slug: str) -> str | None:
    outcome, _, _ = boundary_write(root, (root / PRODUCT).read_text(encoding="utf-8") + f"# {slug}\n")
    assert outcome.findings == (), slug
    return outcome.decision_id


@pytest.mark.parametrize("first", ["record", "boundary"])
def test_the_boundary_and_a_record_transaction_share_one_decision_id_allocator(
    lamp_arm: Path, first: str
) -> None:
    """PR #184 review r1, P1 (spec 001 FR-061, spec 012 FR-005): the real write boundary and a record transaction
    that allocates take turns, each writer order, four decisions in all, so the boundary has a flow parent when
    the record writer's id is newer. Every decision gets the next id, each held by one file, and none is reused."""
    writers = {"record": record_allocation, "boundary": boundary_allocation}
    second = "boundary" if first == "record" else "record"
    order = [first, second, first, second]

    ids = [writers[name](lamp_arm, f"{name}-{turn}") for turn, name in enumerate(order)]

    assert ids == ["DR-011", "DR-012", "DR-013", "DR-014"]
    held = sorted(path.name[:6] for path in (lamp_arm / documents.DECISIONS_DIR).glob("DR-01[1-4]-*.md"))
    assert held == ids
    assert sorted(commit_states(lamp_arm)) == [
        ids[turn] for turn, name in enumerate(order) if name == "boundary"
    ]


# --- round 2: the folder chains are flushed on every transaction ---------------------------------------------


def flush_and_rename_events(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """Every `os.fsync`, by the device and inode of the folder or file flushed, and every `os.rename`, by its new
    name, in order."""
    events: list[tuple[str, Any]] = []
    real_fsync, real_rename = os.fsync, os.rename

    def fsync(fd: int) -> None:
        status = os.fstat(fd)
        events.append(("fsync", (status.st_dev, status.st_ino)))
        real_fsync(fd)

    def rename(
        source: str, target: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        events.append(("rename", target))
        real_rename(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "rename", rename)
    return events


def test_folders_an_interrupted_writer_made_are_flushed_before_the_first_replace_and_the_journal_delete(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-081's durability (PR #184 review r2, P1): a writer killed after its mkdir and before its parent's flush
    leaves .benchhand/record-txn/ and a part folder that may not be on disk. The next transaction finds them and
    creates no folder, yet flushes the journal's folder chain, the project, .benchhand/ and record-txn/, once the
    journal is named and before the first target is replaced, and the target's chain, the project, design/ and
    design/parts/, before the journal is deleted."""
    part = documents.part("LMP-0099").path
    text = (lamp_arm / documents.part("LMP-0001").path).read_text(encoding="utf-8")
    (lamp_arm / store.TXN_FOLDER).mkdir(parents=True)  # no flush of any parent, as a killed writer leaves it
    (lamp_arm / part).parent.mkdir()
    events = flush_and_rename_events(monkeypatch)

    commit(lamp_arm, {part: text})

    def flushes(path: Path) -> list[int]:
        status = path.stat()
        return [
            index for index, event in enumerate(events) if event == ("fsync", (status.st_dev, status.st_ino))
        ]

    named = events.index(("rename", "journal"))
    first_replace = events.index(("rename", Path(part).name))
    [deleted] = [
        index
        for index, (kind, name) in enumerate(events)
        if kind == "rename" and str(name).startswith(store._DISCARD_PREFIX)
    ]
    for folder in (lamp_arm, lamp_arm / ".benchhand", lamp_arm / store.TXN_FOLDER):
        assert any(named < index < first_replace for index in flushes(folder)), folder.name
    for folder in (lamp_arm, lamp_arm / documents.DESIGN, lamp_arm / documents.PARTS_DIR):
        assert any(index < deleted for index in flushes(folder)), folder.name
    assert first_replace < deleted
    assert (lamp_arm / part).read_text(encoding="utf-8") == text


# --- round 2: the boundary never waits for a live record writer ----------------------------------------------


def test_a_boundary_publication_that_meets_a_live_record_writer_is_refused_with_one_record_busy(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #184 review r2, medium (bhn-6rao): a child holds a record transaction of assembly.yaml, no flow effect
    target, mid-way, with the record transaction lock and its journal. A publication through the real write
    boundary in a thread here holds the flow lock, and is refused with exactly one record.busy before it waits for
    the record transaction lock; it publishes nothing and changes no file. The child then commits."""
    assert not store._is_flow_effect_target(ASSEMBLY)
    writes = {ASSEMBLY: (lamp_arm / ASSEMBLY).read_text(encoding="utf-8") + "\n"}
    blocked_or_done = wait_flagged(monkeypatch, "boundary")
    results: list[Any] = []

    def publish() -> tuple[WriteOutcome, dict[str, bytes | None], list[str]]:
        try:
            return boundary_write(lamp_arm, (lamp_arm / PRODUCT).read_text(encoding="utf-8") + "# flow\n")
        finally:
            blocked_or_done.set()

    with writer(lamp_arm, {"kind": "writes", "writes": writes, "stop_after": ASSEMBLY}) as process:
        assert _line(process) == "stopped\n"
        before = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
        thread = run_in_thread("boundary", publish, results)
        assert blocked_or_done.wait(WAIT)
        answered = list(results)  # empty when the boundary waits for the record transaction lock instead
        after = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
        published = commit_states(lamp_arm)
        assert finish(process).startswith("committed")
        thread.join(WAIT)

    assert not thread.is_alive()
    assert len(answered) == 1 and isinstance(answered[0], tuple), answered
    outcome, _, settled = answered[0]
    assert not outcome.written
    assert [(finding.code, finding.path) for finding in outcome.findings] == [("record.busy", store.TXN_LOCK)]
    assert settled == ["record.busy"]
    assert after == before
    assert published == {}
    assert (lamp_arm / ASSEMBLY).read_text(encoding="utf-8") == writes[ASSEMBLY]


# --- round 2: the project's journal bounds reach every save and recovery without a caller passing them -------


def project_lowers(root: Path, **values: int) -> None:
    """Write the project's own benchhand.toml, setting `values` in its [record] table."""
    lines = "".join(f"{key} = {value}\n" for key, value in values.items())
    (root / "benchhand.toml").write_text("[record]\n" + lines, encoding="utf-8")


def test_a_transaction_in_a_project_that_lowers_the_entry_bound_reads_no_earlier_bytes(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CWE-400 (PR #184 review r2, medium): the project's benchhand.toml lowers record.max_journal_entries to 1. A
    transaction of two files, given no bounds, is refused with record.too_large at the project's bound before it
    reads either file's earlier bytes."""
    project_lowers(lamp_arm, max_journal_entries=1)
    texts = changed_pair(lamp_arm)
    reads = record_reads(monkeypatch)
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        commit(lamp_arm, texts)

    assert caught.value.path == store.TXN_JOURNAL
    assert (caught.value.limit.name, caught.value.limit.value) == ("record.max_journal_entries", 1)
    assert reads == []
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_save_in_a_project_that_lowers_the_byte_bound_is_refused_before_it_reads_the_file(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CWE-400 (PR #184 review r2, medium): the project's benchhand.toml lowers record.max_journal_bytes below
    product.yaml's size. `save_document_text` of product.yaml is refused with record.too_large at the project's
    bound, by the file's size, before its earlier bytes are read."""
    bound = (lamp_arm / PRODUCT).stat().st_size - 1
    project_lowers(lamp_arm, max_journal_bytes=bound)
    earlier = store._earlier
    preimages: list[bytes | None] = []

    def noted(root: Path, path: str, remaining: int, limit: WorkLimit) -> bytes | None:
        preimages.append(earlier(root, path, remaining, limit))
        return preimages[-1]

    monkeypatch.setattr(store, "_earlier", noted)
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        store.save_document_text(lamp_arm, documents.PRODUCT, changed_pair(lamp_arm)[PRODUCT])

    assert caught.value.path == store.TXN_JOURNAL
    assert (caught.value.limit.name, caught.value.limit.value) == ("record.max_journal_bytes", bound)
    assert preimages == []  # the one call was refused before it gave any bytes
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


@pytest.mark.parametrize("lowered_to", [{"max_journal_entries": 1}, {"max_journal_bytes": 64}])
def test_the_boundary_recovers_a_journal_within_the_projects_lowered_bounds_only(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, lowered_to: dict[str, int]
) -> None:
    """CWE-400 (PR #184 review r2, medium): a record writer is killed after its first write, leaving a journal of
    two files. The project's benchhand.toml then lowers a journal bound below that journal. A publication through
    the real write boundary, given no bounds, refuses with record.transaction_unrecoverable, reads no journalled
    bytes, publishes nothing and keeps the journal. With the project's file gone, the next publication restores
    the journal and publishes."""
    before = record_files(lamp_arm)
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    left = record_files(lamp_arm)
    project_lowers(lamp_arm, **lowered_to)
    entry_bytes = store._entry_bytes
    read_entries: list[int] = []

    def noted(fd: int, index: int, size: int | None, digest: str | None) -> bytes | None:
        read_entries.append(index)
        return entry_bytes(fd, index, size, digest)

    monkeypatch.setattr(store, "_entry_bytes", noted)
    flow_text = before[PRODUCT].decode() + "# moved by the flow\n"

    refused, _, settled = boundary_write(lamp_arm, flow_text)

    assert not refused.written
    assert [(finding.code, finding.path) for finding in refused.findings] == [
        ("record.transaction_unrecoverable", store.TXN_JOURNAL)
    ]
    assert settled == ["record.transaction_unrecoverable"]
    assert read_entries == []
    assert commit_states(lamp_arm) == {}
    assert record_files(lamp_arm) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()

    (lamp_arm / "benchhand.toml").unlink()
    outcome, read, settled = boundary_write(lamp_arm, flow_text)

    assert settled == ["record.transaction_recovered"]
    assert read[PRODUCT] == before[PRODUCT]
    assert outcome.written


def test_a_save_in_a_project_whose_settings_cant_be_read_is_refused_and_writes_nothing(
    lamp_arm: Path,
) -> None:
    """Failing closed (PR #184 review r2, medium): the project's benchhand.toml isn't valid TOML, so the journal
    bounds it may lower can't be known. A save is refused with the loader's settings.parse_error, naming only the
    file, and no record file or transaction state is written."""
    (lamp_arm / "benchhand.toml").write_text("[record\nmax_journal_entries = 1\n", encoding="utf-8")
    before = record_files(lamp_arm)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(lamp_arm, documents.PRODUCT, changed_pair(lamp_arm)[PRODUCT])

    assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
        ("settings.parse_error", "benchhand.toml")
    ]
    assert str(lamp_arm) not in str(caught.value)
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_FOLDER).exists()


# --- rounds 2 and 3: the shared allocator under real contention, each lock order forced ----------------------

_CONTENDER = r"""
import dataclasses, fcntl, json, sys
from pathlib import Path

from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.record import documents, store

root, plan = Path(sys.argv[1]), json.loads(sys.argv[2])
source = store.read_decision(root, plan["source"])
product = documents.PRODUCT.path
real_flock = fcntl.flock

def flock(fd, operation):
    # a lock another writer holds: say `blocked` before this writer waits for it, so the parent knows it contends
    if operation == fcntl.LOCK_EX:
        try:
            return real_flock(fd, operation | fcntl.LOCK_NB)
        except BlockingIOError:
            print("blocked", flush=True)
    return real_flock(fd, operation)

fcntl.flock = flock
turn = 0
while sys.stdin.readline() == "go\n":  # one turn per line; the parent closes the input at the end
    slug = f"{plan['kind']}-{turn}"
    turn += 1
    if plan["kind"] == "record":
        with store.RecordTransaction(root, allocates=True) as transaction:
            print("held", flush=True)
            assert sys.stdin.readline() == "proceed\n"
            key = transaction.allocate_decision_id()
            mine = dataclasses.replace(source, slug=slug, front=source.front.model_copy(update={"id": key}))
            transaction.write(*store.render_new_decision(mine))
    else:
        with WriteBoundary(root, RecordStoreDecisionWriter()).write([product]) as session:
            print("held", flush=True)
            assert sys.stdin.readline() == "proceed\n"
            text = session.state.files[product].decode() + f"# {slug}\n"
            outcome = session.commit(source, {product: text})
        if outcome.findings:
            print("refused " + " ".join(finding.code for finding in outcome.findings), flush=True)
            sys.exit(1)
        key = outcome.decision_id
    print("done " + json.dumps(key), flush=True)
"""
"""A contender: for each `go` line it reads, it makes one new decision, through a record transaction that
allocates or through the real write boundary. It says `blocked` when the flow lock is held by another writer and
it is about to wait for it, `held` once it holds the flow lock, its allocator's lock, then waits for `proceed`
before it allocates, and says `done` with the id once its locks are released."""


def _send(process: subprocess.Popen[str], line: str) -> None:
    assert process.stdin is not None
    process.stdin.write(line)
    process.stdin.flush()


def _release_turn(process: subprocess.Popen[str]) -> None:
    """Release `process` for one turn: it then takes the flow lock, or says `blocked` and waits for it."""
    _send(process, "go\n")


@pytest.mark.parametrize("first", ["record", "boundary"])
def test_a_record_writer_and_the_boundary_in_either_forced_lock_order_never_share_a_decision_id(
    lamp_arm: Path, first: str
) -> None:
    """PR #184 review r2, P2, r3 and r4 (spec 001 FR-061, spec 012 FR-005): a record writer and the real write
    boundary, each in its own process, take the flow lock in turns, `first` first, four decisions in all. Each
    order and each overlap is forced, not left to start-up or timing: a writer that holds the lock allocates only
    once the next one says it is `blocked` on that lock, so the two always contend and the next takes the lock
    only after the holder released it. So the boundary allocates both with a flow parent older than the record
    writer's id and, `first` the record, with none. Every decision gets the next id, held by one file, the
    boundary's each by one commit, and none is reused."""
    second = "boundary" if first == "record" else "record"
    order = [first, second, first, second]
    with contextlib.ExitStack() as stack:
        processes = {}
        for kind in (first, second):
            plan = {"kind": kind, "source": SOURCE_DECISION}
            command = [sys.executable, "-c", _CONTENDER, str(lamp_arm), json.dumps(plan)]
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            stack.callback(process.wait, WAIT)
            stack.callback(lambda process=process: process.poll() is None and process.kill())
            processes[kind] = process
        _release_turn(processes[order[0]])
        assert _line(processes[order[0]]) == "held\n"
        ids = []
        for turn, kind in enumerate(order):
            following = order[turn + 1] if turn + 1 < len(order) else None
            if following is not None:
                _release_turn(processes[following])
                assert _line(processes[following]) == "blocked\n", (turn + 1, following)  # on `kind`'s lock
            _send(processes[kind], "proceed\n")
            line = _line(processes[kind])
            assert line.startswith("done "), (turn, kind, line)
            ids.append(json.loads(line.removeprefix("done ")))
            if following is not None:
                assert _line(processes[following]) == "held\n", (turn + 1, following)
        for process in processes.values():
            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(WAIT) == 0

    assert ids == ["DR-011", "DR-012", "DR-013", "DR-014"]
    held = sorted(path.name[:6] for path in (lamp_arm / documents.DECISIONS_DIR).glob("DR-01[1-9]-*.md"))
    assert held == ids
    boundary_ids = [ids[turn] for turn, kind in enumerate(order) if kind == "boundary"]
    assert sorted(commit_states(lamp_arm)) == boundary_ids
    assert store.read_record(lamp_arm).errors == []


# --- round 3: a restore found already done is flushed before the journal is deleted -------------------------


def fsync_fails_after(monkeypatch: pytest.MonkeyPatch, change: str, name: str) -> list[str]:
    """The first `os.fsync` after the `os.rename` onto, or the `os.unlink` of, the file `name` raises EIO, as a
    recovery killed between its namespace change and that change's flush stops there. It gives what failed."""
    armed: list[str] = []
    failed: list[str] = []
    real_fsync, real_change = os.fsync, getattr(os, change)

    def changed(*args: Any, **kwargs: Any) -> None:
        real_change(*args, **kwargs)
        if (args[1] if change == "rename" else args[0]) == name:
            armed.append(name)

    def fsync(fd: int) -> None:
        if armed:
            failed.append(armed.pop())
            raise OSError(errno.EIO, "the flush failed")
        real_fsync(fd)

    monkeypatch.setattr(os, change, changed)
    monkeypatch.setattr(os, "fsync", fsync)
    return failed


def _part_target(root: Path) -> tuple[dict[str, str], str, str]:
    """A new part file, absent before its transaction, which a roll-back removes by `os.unlink`."""
    part = documents.part("LMP-0099").path
    text = (root / documents.part("LMP-0001").path).read_text(encoding="utf-8")
    return {part: text}, part, "unlink"


def _product_target(root: Path) -> tuple[dict[str, str], str, str]:
    """product.yaml, whose earlier bytes a roll-back puts back by `os.rename`."""
    return changed_pair(root), PRODUCT, "rename"


@pytest.mark.parametrize("target", [_product_target, _part_target], ids=["earlier-bytes", "absent-before"])
def test_a_restore_a_killed_recovery_left_unflushed_is_flushed_before_the_journal_is_deleted(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, target: Callable[[Path], tuple[dict[str, str], str, str]]
) -> None:
    """FR-081's durability (PR #184 review r3, P1): a writer is killed after its first write, and the recovery
    that follows puts the target back, by a rename of its earlier bytes or an unlink of a file it created, then
    fails before it flushes that change. The target is as it was in memory only, and the journal stays. The next
    recovery finds it so and changes nothing, yet flushes every folder of the target's chain before it deletes
    the journal, so no power loss brings the uncommitted target back with no journal left to undo it."""
    before = record_files(lamp_arm)
    writes, path, change = target(lamp_arm)
    interrupted(lamp_arm, writes, path)
    assert record_files(lamp_arm) != before

    with monkeypatch.context() as patched:
        failed = fsync_fails_after(patched, change, Path(path).name)
        with pytest.raises(RecordTransactionError) as caught:
            store.recover(lamp_arm)
    assert failed == [Path(path).name]
    assert caught.value.code == "record.transaction_unrecoverable"
    assert record_files(lamp_arm) == before  # put back, but not yet flushed
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()

    events = flush_and_rename_events(monkeypatch)
    recovered = store.recover(lamp_arm)

    assert [finding.code for finding in recovered] == ["record.transaction_recovered"]
    assert not [event for event in events if event == ("rename", Path(path).name)]  # nothing left to change
    [deleted] = [
        index
        for index, (kind, name) in enumerate(events)
        if kind == "rename" and str(name).startswith(store._DISCARD_PREFIX)
    ]
    flushed = {event[1] for event in events[:deleted] if event[0] == "fsync"}
    chain = [lamp_arm, *[lamp_arm / parent for parent in Path(path).parents if parent != Path()]]
    for folder in chain:
        status = folder.stat()
        assert (status.st_dev, status.st_ino) in flushed, folder.relative_to(lamp_arm.parent).as_posix()
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


# --- round 3: a journal bound the loader refused is never taken as its default ------------------------------

_UNKNOWN_BOUNDS = {
    "quoted-entries": '[record]\nmax_journal_entries = "5"\n',
    "quoted-bytes": '[record]\nmax_journal_bytes = "4096"\n',
    "wrong-typed-entries": "[record]\nmax_journal_entries = true\n",
    "wrong-typed-bytes": "[record]\nmax_journal_bytes = 409.6\n",
    "table-is-a-number": "record = 5\n",
    "table-is-an-array": "record = [1, 2]\n",
    "misspelt-in-the-table": "[record]\nmax_journal_entires = 1\n",
}


@pytest.mark.parametrize("text", list(_UNKNOWN_BOUNDS.values()), ids=list(_UNKNOWN_BOUNDS))
def test_a_save_and_a_recovery_under_a_refused_journal_bound_are_refused_and_write_nothing(
    lamp_arm: Path, text: str
) -> None:
    """CWE-400, failing closed (PR #184 review r3, medium): the project's benchhand.toml sets a journal bound the
    loader refuses, quoted, wrong-typed, as a [record] table that isn't a table, or a misspelt key in that table.
    The loader prunes it and keeps the file, so the bound would resolve to its 10,000-entry default. A real save,
    and a real recovery of a killed writer's journal, are each refused with the loader's own settings finding,
    naming only the file and quoting no value; neither writes a record file or any transaction state."""
    (lamp_arm / "benchhand.toml").write_text(text, encoding="utf-8")
    loaded = load_config(ConfigPaths(None, lamp_arm / "benchhand.toml"), limit_paths=REGISTRY.key_paths())
    [expected] = {finding.code for finding in loaded.findings}
    assert expected.startswith("settings.") and len(loaded.layers) == 1  # pruned, not dropped
    before = record_files(lamp_arm)

    with pytest.raises(RecordError) as on_save:
        store.save_document_text(lamp_arm, documents.PRODUCT, changed_pair(lamp_arm)[PRODUCT])

    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_FOLDER).exists()

    (lamp_arm / "benchhand.toml").unlink()
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    (lamp_arm / "benchhand.toml").write_text(text, encoding="utf-8")
    left = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)

    with pytest.raises(RecordError) as on_recovery:
        store.recover(lamp_arm)

    for caught in (on_save, on_recovery):
        assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
            (expected, "benchhand.toml")
        ]
        assert str(lamp_arm) not in str(caught.value)
        for value in ('"5"', '"4096"', "true", "409.6", "[1, 2]"):
            assert value not in str(caught.value)
    assert tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


def test_a_project_without_benchhand_toml_keeps_the_default_journal_bounds_with_no_finding(
    lamp_arm: Path,
) -> None:
    """A missing benchhand.toml is no refusal: the journal bounds are the registry defaults, and a save and the
    recovery of a killed writer's journal both run, with no settings finding."""
    assert not (lamp_arm / "benchhand.toml").exists()
    assert store.journal_limits(lamp_arm) == store.JournalLimits.default()

    assert (
        store.save_document_text(lamp_arm, documents.ASSEMBLY, (lamp_arm / ASSEMBLY).read_text() + "\n") == []
    )
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    assert [finding.code for finding in store.recover(lamp_arm)] == ["record.transaction_recovered"]


def test_a_save_and_a_recovery_under_a_dangling_benchhand_toml_link_are_refused_and_write_nothing(
    lamp_arm: Path,
) -> None:
    """PR #184 review r4, P1, failing closed (spec 005 FR-081, spec 009 FR-063): the project's benchhand.toml is a
    dangling link inside the project. Its open finds no file, yet the entry is there, so it is no missing file and
    the journal bounds it may lower aren't known. A real save, and a real recovery of a killed writer's journal,
    are each refused with settings.unreadable and the errno's name, naming only the file and never the link's
    target; neither writes a record file or any transaction state."""
    link = lamp_arm / "benchhand.toml"
    link.symlink_to("gone-settings.toml")
    before = record_files(lamp_arm)

    with pytest.raises(RecordError) as on_save:
        store.save_document_text(lamp_arm, documents.PRODUCT, changed_pair(lamp_arm)[PRODUCT])

    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_FOLDER).exists()

    link.unlink()
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    link.symlink_to("gone-settings.toml")
    left = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)

    with pytest.raises(RecordError) as on_recovery:
        store.recover(lamp_arm)

    for caught in (on_save, on_recovery):
        assert [(finding.code, finding.path) for finding in caught.value.findings()] == [
            ("settings.unreadable", "benchhand.toml")
        ]
        assert "(ENOENT)" in str(caught.value)
        assert "gone-settings" not in str(caught.value) and str(lamp_arm) not in str(caught.value)
    assert tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


@pytest.mark.parametrize(
    "elsewhere",
    ["[nonsense]\nkey = 1\n", '[flow]\nmax_issues = "3"\n'],
    ids=["unknown-table", "quoted-flow-limit"],
)
def test_a_refused_setting_outside_the_record_table_leaves_the_lowered_journal_bound_in_force(
    lamp_arm: Path, elsewhere: str
) -> None:
    """A refusal outside [record] says nothing about the journal bounds: the loader prunes only that value, and
    the project's own lowered bound stays in force. A transaction of two files is refused with record.too_large at
    that bound of 1, not by a settings finding and not at the default."""
    (lamp_arm / "benchhand.toml").write_text(
        "[record]\nmax_journal_entries = 1\n" + elsewhere, encoding="utf-8"
    )
    loaded = load_config(ConfigPaths(None, lamp_arm / "benchhand.toml"), limit_paths=REGISTRY.key_paths())
    assert [finding.code for finding in loaded.findings] in (
        ["settings.unknown_key"],
        ["settings.invalid_value"],
    )
    before = record_files(lamp_arm)

    with pytest.raises(RecordTooLargeError) as caught:
        commit(lamp_arm, changed_pair(lamp_arm))

    assert (caught.value.limit.name, caught.value.limit.value) == ("record.max_journal_entries", 1)
    assert record_files(lamp_arm) == before


# --- round 3: a journal refusal is the boundary's one result ------------------------------------------------


def exhaust_decision_ids(root: Path) -> None:
    """Give the project a decision DR-999, so the next allocation would refuse with decision.ids_exhausted."""
    source = store.read_decision(root, SOURCE_DECISION)
    last = dataclasses.replace(source, slug="last", front=source.front.model_copy(update={"id": "DR-999"}))
    path, text = store.render_new_decision(last)
    (root / path).write_text(text, encoding="utf-8")
    with pytest.raises(RecordError) as exhausted:
        store.next_decision_id(root)
    assert codes(exhausted) == ["decision.ids_exhausted"]


def session_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each snapshot read, decision-id allocation and flow recovery a write session runs, by its name."""
    ran: list[str] = []
    for name in ("read_confined", "commit_states", "last_settled", "next_decision_id"):
        real = getattr(boundary_module, name)

        def spy(*args: Any, _real: Callable[..., Any] = real, _name: str = name, **kwargs: Any) -> Any:
            ran.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(boundary_module, name, spy)
    real_recover = WriteBoundary._recover

    def recover(self: WriteBoundary) -> Any:
        ran.append("_recover")
        return real_recover(self)

    monkeypatch.setattr(WriteBoundary, "_recover", recover)
    return ran


def test_a_publication_that_meets_a_live_record_writer_gives_record_busy_before_it_reads_or_allocates(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #184 review r3, medium (spec 001 FR-061): the project's decision ids are exhausted, and a child holds a
    record transaction of assembly.yaml mid-way, no flow effect target, with its lock. A publication through the
    real write boundary gives exactly one record.busy, not decision.ids_exhausted: the settle refuses first, and
    the session reads no file, parent or decision id and runs no flow recovery. Every file is byte-identical."""
    exhaust_decision_ids(lamp_arm)
    with store.flow_lock(lamp_arm):  # the lock file exists before the snapshot, so the comparison holds it
        pass
    writes = {ASSEMBLY: (lamp_arm / ASSEMBLY).read_text(encoding="utf-8") + "\n"}
    flow_text = (lamp_arm / PRODUCT).read_text(encoding="utf-8") + "# flow\n"
    ran = session_reads(monkeypatch)

    with writer(lamp_arm, {"kind": "writes", "writes": writes, "stop_after": ASSEMBLY}) as process:
        assert _line(process) == "stopped\n"
        before = tree(lamp_arm)
        outcome, read, settled = boundary_write(lamp_arm, flow_text)
        after = tree(lamp_arm)
        assert finish(process).startswith("committed")

    assert [(finding.code, finding.path) for finding in outcome.findings] == [("record.busy", store.TXN_LOCK)]
    assert not outcome.written and read == {} and settled == ["record.busy"]
    assert ran == []
    assert after == before
    assert commit_states(lamp_arm) == {}
