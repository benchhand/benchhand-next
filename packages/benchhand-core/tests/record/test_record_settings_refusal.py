# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A settings file that exists and can't be used never gives a save the default journal bounds (spec 005, FR-081;
spec 009, FR-061, FR-063; PR #184 review r5, P1, lead ruling 2026-12-05).

A user's or a project's ``benchhand.toml`` that isn't valid TOML, that fails its contract as a whole, or that holds
a ``[record]`` value of the wrong type leaves the journal bounds it may lower unknown. A real save and a real
recovery are refused with the loader's own finding, quoting no value of the file and no host path, and write
nothing. Only a file whose entry ``lstat`` proves missing gives the defaults, with no finding. Every test runs on a
copy of the migrated lamp-arm record in tmp_path."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_core.config import REGISTRY, ConfigPaths, load_config, resolve_limits
from benchhand_core.config.load import LoadedConfig
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError

from .test_record_transaction import PRODUCT, SOURCE_DECISION, changed_pair, interrupted, record_files, tree

LOWERED = "4321"
"""The journal bound each broken file lowers, which no refusal may quote."""

# Each kind of file that exists and can't be used: its text, the loader's own finding code, and whether the loader
# drops the whole file (no layer) or only refuses its [record] value.
BROKEN_SETTINGS: dict[str, tuple[str, str, bool]] = {
    "toml-syntax": (f"[record\nmax_journal_entries = {LOWERED}\n", "settings.parse_error", True),
    "whole-file-check": (
        f"[record]\nmax_journal_entries = {LOWERED}\n[providers]\nmanifests = [0x" + "f" * 5000 + "]\n",
        "settings.invalid_value",
        True,
    ),
    "record-wrong-type": (f'[record]\nmax_journal_entries = "{LOWERED}"\n', "settings.invalid_value", False),
}


def _paths(tmp_path: Path, root: Path) -> ConfigPaths:
    """Where a caller that holds both files finds them: the user's under tmp_path, the project's in `root`."""
    user_folder = tmp_path / "user-config"
    user_folder.mkdir(exist_ok=True)
    return ConfigPaths(user_folder / "benchhand.toml", root / "benchhand.toml")


def _loaded(paths: ConfigPaths) -> LoadedConfig:
    return load_config(paths, limit_paths=REGISTRY.key_paths())


def _caller_limits(paths: ConfigPaths) -> store.JournalLimits:
    """The journal bounds a caller that holds the user's and the project's file passes to a save."""
    loaded = _loaded(paths)
    return store.JournalLimits.resolved(loaded, resolve_limits(loaded.layers))


def _assert_refused(caught: pytest.ExceptionInfo[RecordError], code: str, tmp_path: Path) -> None:
    assert [finding.code for finding in caught.value.findings()] == [code]
    shown = str(caught.value) + "".join(finding.model_dump_json() for finding in caught.value.findings())
    assert LOWERED not in shown and "f" * 20 not in shown
    assert str(tmp_path) not in shown


def _given_limits(
    paths: ConfigPaths, layer: str, code: str, tmp_path: Path
) -> list[store.JournalLimits | None]:
    """The limits a save or a recovery is given while the `layer`'s file is bad, each built before the call, so a
    test fails only if the store itself fails to refuse (PR #210 review r3, low). A caller that holds both files is
    refused as it resolves them, with the finding `code`, so it never reaches the store. When the project's file is
    the bad one, which the store reads itself, the call is given the registry defaults, which never stand in for the
    store's own check (PR #210 review r3, P1), and no limits."""
    with pytest.raises(RecordError) as on_resolve:
        _caller_limits(paths)
    _assert_refused(on_resolve, code, tmp_path)
    return [store.JournalLimits.default(), None] if layer == "project" else []


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", BROKEN_SETTINGS.values(), ids=BROKEN_SETTINGS.keys())
def test_a_save_and_a_recovery_under_a_settings_file_that_cant_be_used_are_refused_and_write_nothing(
    lamp_arm: Path, tmp_path: Path, layer: str, case: tuple[str, str, bool]
) -> None:
    """The layer's file is broken. A save that resolves its bounds from both files, and for the project's file
    also a save that reads it itself, is refused with the loader's finding before anything is written; so is the
    recovery of a killed writer's journal, which stays for the next writer."""
    text, code, dropped = case
    paths = _paths(tmp_path, lamp_arm)
    file = paths.user_file if layer == "user" else paths.project_file
    assert file is not None
    file.write_text(text, encoding="utf-8")
    loaded = _loaded(paths)
    assert code in [finding.code for finding in loaded.findings]
    assert len(loaded.layers) == (0 if dropped else 1), "the kind of fault the case names"
    _assert_save_and_recovery_refused(lamp_arm, tmp_path, layer, text, code)


# Each journal bound out of its range (minimum 1; ceilings 160,000 entries and 1 GiB): the file's text. Each value
# holds LOWERED, so a refusal that quoted it would show.
OUT_OF_RANGE_BOUNDS = {
    "entries-below-minimum": f"[record]\nmax_journal_entries = -{LOWERED}\n",
    "entries-above-ceiling": f"[record]\nmax_journal_entries = {LOWERED}000\n",
    "bytes-below-minimum": f"[record]\nmax_journal_bytes = -{LOWERED}\n",
    "bytes-above-ceiling": f"[record]\nmax_journal_bytes = {LOWERED}0000000\n",
}


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("text", OUT_OF_RANGE_BOUNDS.values(), ids=OUT_OF_RANGE_BOUNDS.keys())
def test_a_save_and_a_recovery_under_a_journal_bound_out_of_its_range_are_refused_and_write_nothing(
    lamp_arm: Path, tmp_path: Path, layer: str, text: str
) -> None:
    """PR #210 review r1, medium (spec 009, FR-073, owner ruling REFUSE of 2026-12-05; spec 005, FR-081): the
    layer's file sets a journal bound below its minimum or above its ceiling. The loader keeps the file and the
    resolver refuses the value, so the layer below would give the bound. A real save and a real recovery of a killed
    writer's journal are each refused with the resolver's settings.limit_out_of_range, quoting no value and no host
    path; no record file, no transaction state and no journal changes."""
    paths = _paths(tmp_path, lamp_arm)
    file = paths.user_file if layer == "user" else paths.project_file
    assert file is not None
    file.write_text(text, encoding="utf-8")
    loaded = _loaded(paths)
    assert loaded.findings == () and len(loaded.layers) == 1, "the loader keeps the value for the resolver"
    _assert_save_and_recovery_refused(lamp_arm, tmp_path, layer, text, "settings.limit_out_of_range")


def _assert_save_and_recovery_refused(
    lamp_arm: Path, tmp_path: Path, layer: str, text: str, code: str
) -> None:
    """The ``layer``'s file holds ``text``. A caller that resolves its bounds from both files is refused with the
    finding ``code``; for the project's file, a save given the registry defaults or no limits is refused with it too,
    before anything is written, and so is the recovery of a killed writer's journal, which stays as it was for the
    next writer (`_given_limits`)."""
    paths = _paths(tmp_path, lamp_arm)
    file = paths.user_file if layer == "user" else paths.project_file
    assert file is not None
    new_product = changed_pair(lamp_arm)[PRODUCT]
    before = record_files(lamp_arm)

    for limits in _given_limits(paths, layer, code, tmp_path):
        with pytest.raises(RecordError) as on_save:
            store.save_document_text(lamp_arm, documents.PRODUCT, new_product, limits=limits)
        _assert_refused(on_save, code, tmp_path)
        assert record_files(lamp_arm) == before
        assert not (lamp_arm / store.TXN_FOLDER).exists()

    file.unlink()
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    file.write_text(text, encoding="utf-8")
    left = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
    for limits in _given_limits(paths, layer, code, tmp_path):
        with pytest.raises(RecordError) as on_recovery:
            store.recover(lamp_arm, limits=limits)
        _assert_refused(on_recovery, code, tmp_path)
    assert tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


def test_missing_settings_files_give_a_caller_the_default_journal_bounds_with_no_finding(
    lamp_arm: Path, tmp_path: Path
) -> None:
    """The control: neither file has an entry, so the caller's bounds are the registry defaults, and a save and
    the recovery of a killed writer's journal both run."""
    paths = _paths(tmp_path, lamp_arm)
    assert _loaded(paths).findings == ()
    assert _caller_limits(paths) == store.JournalLimits.default()

    assembly = (lamp_arm / documents.ASSEMBLY.path).read_text(encoding="utf-8") + "\n"
    assert (
        store.save_document_text(lamp_arm, documents.ASSEMBLY, assembly, limits=_caller_limits(paths)) == []
    )
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    recovered = store.recover(lamp_arm, limits=_caller_limits(paths))
    assert [finding.code for finding in recovered] == ["record.transaction_recovered"]


def edit_while_read(monkeypatch: pytest.MonkeyPatch, file: Path) -> list[int]:
    """A spy on `os.fstat`: each time a descriptor of `file` has read some of its bytes, a hand edit in place lands
    in `file` before that `fstat` looks, so every read of it is torn, however often it is read again. The list it
    gives grows by one for each edit."""
    real_fstat = os.fstat
    edits: list[int] = []

    def fstat(fd: int) -> os.stat_result:
        found = real_fstat(fd)
        try:
            current = os.stat(file)
        except FileNotFoundError:
            return found
        if (found.st_dev, found.st_ino) != (current.st_dev, current.st_ino) or os.lseek(
            fd, 0, os.SEEK_CUR
        ) == 0:
            return found
        with file.open("ab") as writer:
            writer.write(b"# edited while it was read\n")
        edits.append(fd)
        return real_fstat(fd)

    monkeypatch.setattr(os, "fstat", fstat)
    return edits


@pytest.mark.parametrize("layer", ["user", "project"])
def test_a_save_and_a_recovery_under_a_settings_file_edited_while_it_is_read_are_refused_and_write_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer: str
) -> None:
    """PR #184 review r6, F1, fail closed (spec 005 FR-081; spec 009 FR-061, FR-063): the layer's file, which lowers
    a journal bound, is edited in place each time it is read, between the read and the check of its descriptor's
    identity. The bytes read may be of neither state, so the bound is unknown: a real save and a real recovery are
    refused with settings.unreadable, quoting no value and no host path, and write nothing."""
    paths = _paths(tmp_path, lamp_arm)
    file = paths.user_file if layer == "user" else paths.project_file
    assert file is not None
    text = f"[record]\nmax_journal_entries = {LOWERED}\n"
    file.write_text(text, encoding="utf-8")
    edits = edit_while_read(monkeypatch, file)
    new_product = changed_pair(lamp_arm)[PRODUCT]
    before = record_files(lamp_arm)

    given = _given_limits(paths, layer, "settings.unreadable", tmp_path)
    for limits in given:
        with pytest.raises(RecordError) as on_save:
            store.save_document_text(lamp_arm, documents.PRODUCT, new_product, limits=limits)
        _assert_refused(on_save, "settings.unreadable", tmp_path)
        assert "changed while it was read" in str(on_save.value)
        assert record_files(lamp_arm) == before
        assert not (lamp_arm / store.TXN_FOLDER).exists()
    assert len(edits) == 1 + len(given), "the caller's read and each save's read of the file were torn"

    file.unlink()
    interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
    file.write_text(text, encoding="utf-8")
    left = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
    for limits in _given_limits(paths, layer, "settings.unreadable", tmp_path):
        with pytest.raises(RecordError) as on_recovery:
            store.recover(lamp_arm, limits=limits)
        _assert_refused(on_recovery, "settings.unreadable", tmp_path)
    assert tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER) == left
    assert (lamp_arm / store.TXN_JOURNAL).is_dir()


# --- PR #210 review r2, P1 (b): every limit the store reads, a work bound as much as a journal bound ---------

CHANGED_BOM = ("Base plate", "Base plate revised")
"""A title in the lamp-arm BOM, and what a valid new BOM text renames it to."""


def _whole(root: Path) -> dict[str, bytes | None]:
    """Every entry under `root`, a folder as None and a file by its bytes: the project folder, the record, the
    settings file and any transaction state, which a refused save leaves as they were."""
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in sorted(root.rglob("*"))
    }


def _bom_texts(root: Path) -> dict[str, str]:
    """Two BOM texts a save is given: a valid one that renames a part, and one that breaks the row contract, so a
    save that checked it before the limit gate would give the contract's finding instead."""
    old, new = CHANGED_BOM
    current = (root / documents.BOM.path).read_text(encoding="utf-8")
    assert old in current and new not in current
    return {"valid": current.replace(old, new, 1), "breaks-its-contract": "not,a,bom\n1,2,3\n"}


def _bad_file(tmp_path: Path, root: Path, layer: str, text: str) -> ConfigPaths:
    paths = _paths(tmp_path, root)
    file = paths.user_file if layer == "user" else paths.project_file
    assert file is not None
    file.write_text(text, encoding="utf-8")
    return paths


def _limit_findings(paths: ConfigPaths) -> list[str]:
    """The loader's and the resolver's codes for the two files: proof that a case's value is a bad one."""
    loaded = _loaded(paths)
    ranged = [finding for found in resolve_limits(loaded.layers).by_limit.values() for finding in found]
    return [finding.code for finding in (*loaded.findings, *ranged)]


BAD_BOM_ROW_BOUNDS = {
    "quoted": ('[record]\nmax_bom_rows = "4321"\n', "settings.invalid_value"),
    "below-minimum": ("[record]\nmax_bom_rows = -4321\n", "settings.limit_out_of_range"),
}


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", BAD_BOM_ROW_BOUNDS.values(), ids=BAD_BOM_ROW_BOUNDS.keys())
@pytest.mark.parametrize("bom", ["valid", "breaks-its-contract"])
def test_a_bom_save_under_a_bad_bom_row_bound_is_refused_with_its_finding_before_anything_is_checked_or_made(
    lamp_arm: Path, tmp_path: Path, layer: str, case: tuple[str, str], bom: str
) -> None:
    """PR #210 review r2, P1 (b) (spec 009, FR-073, owner ruling REFUSE of 2026-12-05; spec 005, FR-041): the
    layer's file sets `record.max_bom_rows`, which the store reads, to a value the loader or the resolver refuses.
    A direct `save_document_text` of the BOM is refused with that finding, quoting no value and no host path,
    before the text is checked, so a BOM that breaks its contract gets the same refusal; the target, the journal
    and the project folder are left exactly as they were."""
    text, code = case
    paths = _bad_file(tmp_path, lamp_arm, layer, text)
    assert code in _limit_findings(paths), "the case's value is a bad one"
    new_bom = _bom_texts(lamp_arm)[bom]
    before = _whole(lamp_arm)

    for limits in _given_limits(paths, layer, code, tmp_path):
        with pytest.raises(RecordError) as on_save:
            store.save_document_text(lamp_arm, documents.BOM, new_bom, limits=limits)
        _assert_refused(on_save, code, tmp_path)
        assert _whole(lamp_arm) == before


BAD_WORK_BOUNDS = {
    "matrix-bytes-quoted": ('[record]\nmax_matrix_bytes = "4321"\n', "settings.invalid_value"),
    "bom-bytes-below-minimum": ("[record]\nmax_bom_bytes = -4321\n", "settings.limit_out_of_range"),
    "document-depth-above-ceiling": (
        "[record]\nmax_document_depth = 4321000\n",
        "settings.limit_out_of_range",
    ),
    "yaml-aliases-below-minimum": ("[evidence]\nyaml_aliases = -4321\n", "settings.limit_out_of_range"),
}
"""Each other work bound a save reads, set to a value that can't be applied: the file's text and the code."""

Save = Callable[[store.JournalLimits | None], object]


def _store_saves(root: Path) -> dict[str, Save]:
    """One call of each save of the store and of `recover`, each given a valid change or the record as it is. The
    record save comes first, so the saves after it leave their changes in place."""
    product = store.document_from_text(documents.PRODUCT, changed_pair(root)[PRODUCT])
    record = store.load_record(root)
    decision = store.read_decision(root, SOURCE_DECISION)
    bom = _bom_texts(root)["valid"]
    return {
        "save_record": lambda limits: store.save_record(root, record, limits=limits),
        "save_decision": lambda limits: store.save_decision(root, decision, limits=limits),
        "save_document": lambda limits: store.save_document(root, documents.PRODUCT, product, limits=limits),
        "save_document_text": lambda limits: store.save_document_text(
            root, documents.BOM, bom, limits=limits
        ),
        "recover": lambda limits: store.recover(root, limits=limits),
    }


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", BAD_WORK_BOUNDS.values(), ids=BAD_WORK_BOUNDS.keys())
def test_every_save_and_a_recovery_under_a_bad_work_bound_are_refused_with_its_finding_and_write_nothing(
    lamp_arm: Path, tmp_path: Path, layer: str, case: tuple[str, str]
) -> None:
    """PR #210 review r2, P1 (b): the layer's file sets another work bound the store reads to a value the loader
    or the resolver refuses. `save_document`, `save_document_text`, `save_record`, `save_decision` and `recover`
    are each refused with that finding and leave the project folder as it was; so is the recovery of a killed
    writer's journal, which stays for the next writer."""
    text, code = case
    saves = _store_saves(lamp_arm)
    paths = _bad_file(tmp_path, lamp_arm, layer, text)
    assert code in _limit_findings(paths), "the case's value is a bad one"
    before = _whole(lamp_arm)

    for name, save in saves.items():
        for limits in _given_limits(paths, layer, code, tmp_path):
            with pytest.raises(RecordError) as on_save:
                save(limits)
            _assert_refused(on_save, code, tmp_path)
            assert _whole(lamp_arm) == before, name
    _assert_save_and_recovery_refused(lamp_arm, tmp_path, layer, text, code)


@pytest.mark.parametrize(
    "path", ["save_document", "save_document_text", "save_record", "save_decision", "recover"]
)
def test_a_callers_explicit_default_limits_never_stand_in_for_the_projects_own_check(
    lamp_arm: Path, tmp_path: Path, path: str
) -> None:
    """PR #210 review r3, P1 (spec 009, FR-073, owner ruling REFUSE of 2026-12-05): the project's file sets
    `record.max_bom_rows`, which a save reads, to a quoted value. A caller that passes the registry defaults, a
    plain `JournalLimits` no settings file gave, to the BOM's `save_document_text`, to `save_record` or to the
    recovery of a killed writer's journal is refused with the loader's own finding, quoting no value and no host
    path; the target, the journal and the project folder are left exactly as they were."""
    text, code = BAD_BOM_ROW_BOUNDS["quoted"]
    saves = _store_saves(lamp_arm)
    if path == "recover":
        interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
        assert (lamp_arm / store.TXN_JOURNAL).is_dir()
    paths = _bad_file(tmp_path, lamp_arm, "project", text)
    assert code in _limit_findings(paths), "the case's value is a bad one"
    defaults = store.JournalLimits.default()
    before = _whole(lamp_arm)

    with pytest.raises(RecordError) as refused:
        saves[path](defaults)
    _assert_refused(refused, code, tmp_path)
    assert _whole(lamp_arm) == before


# The journal byte bound a file lowers to: far below the earlier bytes of any record file a save journals.
ONE_BYTE = "[record]\nmax_journal_bytes = 1\n"


@pytest.mark.parametrize("layer", ["user", "project"])
def test_a_callers_limits_lower_the_projects_bound_and_keep_the_users_layer(
    lamp_arm: Path, tmp_path: Path, layer: str
) -> None:
    """Lower only (`_store_limits`): the `layer`'s file lowers `record.max_journal_bytes` to one byte. With the
    project's file, a caller's registry defaults are lowered to it; with the user's file, which the store never
    reads, the bound a caller such as the CLI edge resolved from both files is kept. Either way the BOM save,
    whose journal holds the BOM's earlier bytes, is refused as past the journal's byte bound; the record is left
    as it was and no journal is made."""
    paths = _bad_file(tmp_path, lamp_arm, layer, ONE_BYTE)
    assert _limit_findings(paths) == [], "the lowered bound is a valid one"
    limits = _caller_limits(paths) if layer == "user" else store.JournalLimits.default()
    new_bom = _bom_texts(lamp_arm)["valid"]
    before = record_files(lamp_arm)

    with pytest.raises(RecordError) as refused:
        store.save_document_text(lamp_arm, documents.BOM, new_bom, limits=limits)
    assert [(finding.code, finding.subject) for finding in refused.value.findings()] == [
        ("record.too_large", "record.max_journal_bytes")
    ]
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


NOT_READ_BY_THE_STORE = {
    "flow-limit-quoted": ('[flow]\nmax_issues = "4321"\n', "settings.invalid_value"),
    "provider-limit-below-minimum": ("[providers]\nhook_timeout_s = -4321\n", "settings.limit_out_of_range"),
    "record-quote-limit-below-minimum": (
        "[record]\nquote_max_chars = -4321\n",
        "settings.limit_out_of_range",
    ),
    "part-folders-not-an-integer": ("[record]\nmax_part_folders = 4321.5\n", "settings.invalid_value"),
    "part-folders-below-minimum": ("[record]\nmax_part_folders = -4321\n", "settings.limit_out_of_range"),
}
"""A bad value of a registered limit no save and no recovery reads: `record.quote_max_chars`, and
`record.max_part_folders`, which only the record reader enforces (PR #210 review r3, medium; its reader's
refusal is bhn-rx90's), both in the store's own `[record]` table."""


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", NOT_READ_BY_THE_STORE.values(), ids=NOT_READ_BY_THE_STORE.keys())
def test_a_bad_value_of_a_limit_the_store_doesnt_read_never_refuses_a_save(
    lamp_arm: Path, tmp_path: Path, layer: str, case: tuple[str, str]
) -> None:
    """The pin that keeps the one rule narrow (spec 009, FR-073; PR #210 review r1, medium): the store refuses
    only for the limits it reads, never for every limit in a table, so a bad `flow.*`, `providers.*` or
    `record.quote_max_chars` or `record.max_part_folders` value leaves every save and a recovery running, whether
    they are given a caller's limits, the registry defaults or none, and the BOM save writes its text."""
    text, code = case
    new_bom = _bom_texts(lamp_arm)["valid"]
    saves = _store_saves(lamp_arm)
    paths = _bad_file(tmp_path, lamp_arm, layer, text)
    assert code in _limit_findings(paths), "the case's value is a bad one"
    given = [_caller_limits(paths), store.JournalLimits.default()] + ([None] if layer == "project" else [])

    for limits in given:
        interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
        recovered = store.recover(lamp_arm, limits=limits)
        assert [finding.code for finding in recovered] == ["record.transaction_recovered"]
    for limits in given:
        for save in saves.values():
            save(limits)
    assert (lamp_arm / documents.BOM.path).read_text(encoding="utf-8") == new_bom
