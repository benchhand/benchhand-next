# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record journal's existing children under a protected project (spec 003, FR-063; spec 005, FR-081; ADR-0025;
PR #207 round 5, findings 1 and 3).

Recovery reads an existing `journal` folder, its manifest and its entry files, and leftover cleanup unlinks inside
existing `.journal-*` and `.discard-*` folders: each of these opens the child, and every file nested in it, through
the guarded walk (owner, mode, ACL, mount) before any byte of it is read, restored or unlinked. A child another
local user could change refuses with `storage.ancestry_unprotected` and no record byte changes; once the operator
fixes the child, the next store open settles.

Another user is made two ways: a real mode that opens the child to group or others (0777, or 0757 with no sticky
bit), with no double, and an owner other than this user through the `os.fstat` owner double at the boundary, as
tests/storage/test_ancestry.py does, since pace runs without sudo. Every test runs on a copy of the migrated
lamp-arm record in tmp_path; the interrupted transaction is a real child process killed after its first write."""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from ancestry_support import count_listings, foreign, lower_budgets
from benchhand_core.record import documents, store
from benchhand_core.record.errors import AncestryUnprotectedError, RecordError

from .test_record_transaction import PRODUCT, changed_pair, interrupted, record_files

UNPROTECTED = "storage.ancestry_unprotected"
FORGED = b"general_tolerance: forged by another user\n"


def _forge(journal: Path) -> None:
    """What another user who can write the journal does: rollback bytes of their own for its first entry, with the
    manifest's size and sha256 to match, so every check of the journal's own contents passes."""
    manifest = json.loads((journal / "manifest.json").read_bytes())
    first = next(index for index, entry in enumerate(manifest["entries"]) if entry["size"] is not None)
    (journal / str(first)).write_bytes(FORGED)
    manifest["entries"][first] |= {"size": len(FORGED), "sha256": hashlib.sha256(FORGED).hexdigest()}
    (journal / "manifest.json").write_bytes(json.dumps(manifest).encode())


def _open_up(mode: int) -> Callable[[pytest.MonkeyPatch, Path], None]:
    def opened(_monkeypatch: pytest.MonkeyPatch, child: Path) -> None:
        child.chmod(mode)

    return opened


_HOSTILE: dict[str, Callable[[pytest.MonkeyPatch, Path], None]] = {
    "0777": _open_up(0o777),
    "0757-no-sticky": _open_up(0o757),
    "another-owner": foreign,
}


def _refused(refusal: Exception | None, root: Path) -> None:
    assert isinstance(refusal, AncestryUnprotectedError), refusal
    assert refusal.code == UNPROTECTED, refusal.findings()
    assert [finding.code for finding in refusal.findings()] == [UNPROTECTED]
    assert str(root) not in json.dumps([finding.model_dump(mode="json") for finding in refusal.findings()])
    assert FORGED.decode() not in refusal.message


def attempt(call: Callable[[], object]) -> Exception | None:
    """The refusal `call` raised, None when it returned: the test asserts the bytes first, then the refusal."""
    try:
        call()
    except Exception as refusal:  # handed to the test, which checks its type and finding
        return refusal
    return None


def _names(folder: Path) -> list[str]:
    """The names left in `folder`, none once it is removed."""
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


# --- finding 1: the journal folder, its manifest and its entry files -----------------------------------------


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
@pytest.mark.parametrize("child", [".", "manifest.json", "0"], ids=["journal-folder", "manifest", "entry"])
def test_a_journal_another_user_could_write_refuses_recovery_and_changes_no_record_byte(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str, child: str
) -> None:
    """The recipe: a writer is killed after its first write, so a journal is left; another user who can write the
    journal folder, its manifest or an entry file puts rollback bytes and hashes of their own in it. The next store
    open refuses with `storage.ancestry_unprotected` before it reads the journal, so no record byte changes: on
    the round-5 base it restored the forged bytes into product.yaml."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    journal = lamp_arm / store.TXN_JOURNAL
    _forge(journal)
    left = record_files(lamp_arm)
    _HOSTILE[hostile](monkeypatch, journal / child)
    try:
        refusal = attempt(lambda: store.recover(lamp_arm))
    finally:
        monkeypatch.undo()
        with contextlib.suppress(FileNotFoundError):  # gone when the journal was consumed
            (journal / child).chmod(0o700 if child == "." else 0o600)
    assert record_files(lamp_arm) == left
    assert FORGED not in record_files(lamp_arm).values()
    assert journal.is_dir()
    _refused(refusal, lamp_arm)


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_once_the_journal_is_fixed_the_next_store_open_restores_every_record_byte(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """A refusal leaves nothing that breaks a retry: the journal another user could write is refused, and once the
    operator makes it private again, the next store open restores the record byte for byte and reports it."""
    before = record_files(lamp_arm)
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    journal = lamp_arm / store.TXN_JOURNAL
    _HOSTILE[hostile](monkeypatch, journal)
    refused = attempt(lambda: store.recover(lamp_arm))
    monkeypatch.undo()
    assert isinstance(refused, AncestryUnprotectedError), refused
    journal.chmod(0o700)  # the operator's fix
    recovered = store.recover(lamp_arm)
    assert [finding.code for finding in recovered] == [store.TRANSACTION_RECOVERED]
    assert record_files(lamp_arm) == before
    assert not journal.exists()


def test_a_save_through_a_journal_another_user_could_write_is_refused_too(lamp_arm: Path) -> None:
    """Every writer opens the store first: a save meets the same refusal and writes nothing."""
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    journal = lamp_arm / store.TXN_JOURNAL
    _forge(journal)
    journal.chmod(0o777)
    left = record_files(lamp_arm)
    assembly = (lamp_arm / documents.ASSEMBLY.path).read_text()
    try:
        refusal = attempt(lambda: store.save_document_text(lamp_arm, documents.ASSEMBLY, assembly))
    finally:
        with contextlib.suppress(FileNotFoundError):  # gone when the journal was consumed
            journal.chmod(0o700)
    assert record_files(lamp_arm) == left
    _refused(refusal, lamp_arm)


# --- finding 3: leftover cleanup unlinks only inside a child that passes the guarded walk --------------------


def _leftover(root: Path, prefix: str) -> Path:
    """What a writer killed while it staged or retired a journal leaves in `.benchhand/record-txn/`."""
    store.recover(root)  # makes `.benchhand/record-txn/`, private
    folder = root / store.TXN_FOLDER / f"{prefix}0123456789abcdef"
    folder.mkdir(mode=0o700)
    (folder / "0").write_bytes(b"kept\n")
    (folder / "manifest.json").write_bytes(b"{}")
    return folder


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
@pytest.mark.parametrize("prefix", [store._STAGING_PREFIX, store._DISCARD_PREFIX], ids=["journal", "discard"])
def test_a_leftover_another_user_could_change_is_refused_and_nothing_in_it_is_unlinked(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str, prefix: str
) -> None:
    """The recipe: a leftover `.journal-*` or `.discard-*` folder another user owns, or one open to group or
    others, in the private `record-txn/`. The next store open refuses with `storage.ancestry_unprotected` before it
    lists the leftover, every file in it is kept, and no record byte changes: on the round-5 base its files were unlinked
    inside the unchecked child."""
    folder = _leftover(lamp_arm, prefix)
    left = record_files(lamp_arm)
    _HOSTILE[hostile](monkeypatch, folder)
    try:
        refusal = attempt(lambda: store.recover(lamp_arm))
    finally:
        monkeypatch.undo()
    assert _names(folder) == ["0", "manifest.json"]
    assert (folder / "0").read_bytes() == b"kept\n"
    assert record_files(lamp_arm) == left
    _refused(refusal, lamp_arm)


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_once_a_leftover_is_fixed_the_next_store_open_removes_it(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    folder = _leftover(lamp_arm, store._DISCARD_PREFIX)
    _HOSTILE[hostile](monkeypatch, folder)
    refused = attempt(lambda: store.recover(lamp_arm))
    monkeypatch.undo()
    assert isinstance(refused, AncestryUnprotectedError), refused
    folder.chmod(0o700)  # the operator's fix
    assert store.recover(lamp_arm) == []
    assert not folder.exists()


def test_a_leftover_past_the_walk_entry_budget_is_refused_before_anything_in_it_is_unlinked(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 4 for the journal's removal walk: the leftover's listing counts its entries as it takes them and stops
    at the first past `storage.max_walk_entries` (lowered to 3), before any unlink. The work counter is the number
    of entries the listing of that folder took: the budget plus one, never the whole folder. Once the budget is
    back, the next open removes it."""
    folder = _leftover(lamp_arm, store._DISCARD_PREFIX)
    for index in range(1, 10):
        (folder / str(index)).write_bytes(b"x")
    taken = count_listings(monkeypatch, folder)
    lower_budgets(monkeypatch, max_walk_entries=3)
    refusal = attempt(lambda: store.recover(lamp_arm))
    assert len(_names(folder)) == 11
    assert taken == [4]
    assert isinstance(refusal, RecordError), refusal
    assert refusal.code == "storage.budget_exceeded"
    assert "storage.max_walk_entries" in refusal.message
    monkeypatch.undo()
    assert store.recover(lamp_arm) == []
    assert not folder.exists()


@pytest.mark.parametrize("hostile", sorted(_HOSTILE))
def test_a_record_txn_folder_another_user_could_change_is_never_listed_until_it_is_fixed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
) -> None:
    """`record-txn/` itself, with no journal and no leftover in it: its names decide what recovery removes, so its
    listing passes the guarded walk first. One another user could change refuses the open with nothing changed,
    and once it is private again the open settles."""
    store.recover(lamp_arm)  # makes `.benchhand/record-txn/`, private
    txn = lamp_arm / store.TXN_FOLDER
    left = record_files(lamp_arm)
    _HOSTILE[hostile](monkeypatch, txn)
    try:
        refusal = attempt(lambda: store.recover(lamp_arm))
    finally:
        monkeypatch.undo()
    assert record_files(lamp_arm) == left
    _refused(refusal, lamp_arm)
    txn.chmod(0o700)  # the operator's fix
    assert store.recover(lamp_arm) == []


def test_a_record_txn_folder_past_the_walk_entry_budget_is_refused_before_any_name_is_used(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listing of `record-txn/` is bounded: it takes the budget plus one entry, never the whole folder, and
    refuses before any leftover in it is removed. Once the budget is back, the open removes the leftover."""
    folder = _leftover(lamp_arm, store._DISCARD_PREFIX)
    txn = folder.parent
    for index in range(9):
        (txn / f"other-{index}").write_bytes(b"x")
    taken = count_listings(monkeypatch, txn)
    lower_budgets(monkeypatch, max_walk_entries=3)
    refusal = attempt(lambda: store.recover(lamp_arm))
    assert taken == [4]
    assert _names(folder) == ["0", "manifest.json"]
    assert isinstance(refusal, RecordError), refusal
    assert refusal.code == "storage.budget_exceeded"
    monkeypatch.undo()
    assert store.recover(lamp_arm) == []
    assert not folder.exists()


# --- the generation: read by every writer and reader --------------------------------------------------------


def test_a_generation_file_others_can_write_refuses_the_write_and_the_read_until_it_is_fixed(
    lamp_arm: Path,
) -> None:
    """The counter a reader compares and a writer bumps is an existing child too: one open to others refuses both,
    with no record byte changed, and once it is private again both proceed."""
    store.recover(lamp_arm)
    text = (lamp_arm / documents.ASSEMBLY.path).read_text(encoding="utf-8") + "\n"
    store.save_document_text(lamp_arm, documents.ASSEMBLY, text)  # writes the generation
    generation = lamp_arm / store.TXN_GENERATION
    generation.chmod(0o666)
    left = record_files(lamp_arm)
    refusal = attempt(lambda: store.save_document_text(lamp_arm, documents.ASSEMBLY, text + "\n"))
    assert record_files(lamp_arm) == left
    _refused(refusal, lamp_arm)
    assert [error.code for error in store.read_record(lamp_arm).errors] == [UNPROTECTED]
    generation.chmod(0o644)  # the operator's fix
    assert store.read_record(lamp_arm).errors == []
    store.save_document_text(lamp_arm, documents.ASSEMBLY, text + "\n")
    assert (lamp_arm / documents.ASSEMBLY.path).read_text(encoding="utf-8") == text + "\n"
