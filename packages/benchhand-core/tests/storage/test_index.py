# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The index reader against the indexes real git writes: every entry as `git ls-files --debug -s` lists it, for
each version, flag, extension and object format git writes, and every malformed or split index refused (spec
003, FR-063, FR-071; bhn-gqey.4, invariants 1, 2 and 6; CWE-400)."""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_core.storage import index as index_module
from benchhand_core.storage.index import (
    BAD_CHECKSUM,
    BAD_ENTRY,
    BAD_EXTENSION,
    BAD_HEADER,
    UNORDERED,
    Entry,
    SplitIndex,
    parse_index,
    read_index,
)
from benchhand_core.storage.plain import NOT_REGULAR, TOO_LARGE
from benchhand_core.storage.repository import Unread

_ENV = {
    "PATH": os.environ["PATH"],
    "HOME": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "LANG": "C",
    "LC_ALL": "C",
}
_IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
_VALID = 0x8000  # ce_flags as `ls-files --debug` prints them (cache.h)
_SKIP_WORKTREE = 1 << 30
_INTENT_TO_ADD = 1 << 29


def _git(repo: Path, *args: str, check: bool = True) -> str:
    found = subprocess.run(
        ["git", "-C", str(repo), *_IDENTITY, *args], capture_output=True, text=True, env=_ENV, check=False
    )
    if check:
        assert found.returncode == 0, found.stderr
    return found.stdout


def _version() -> tuple[int, int]:
    words = _git(Path.cwd(), "version").split()[2].split(".")
    return int(words[0]), int(words[1])


def _repo(tmp_path: Path, *config: str, object_format: str = "sha1") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", f"--object-format={object_format}")
    for setting in config:
        key, value = setting.split("=", 1)
        _git(repo, "config", key, value)
    return repo


def _files(repo: Path, *names: str) -> None:
    for name in names:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"{name}\n".encode())


def _hash_size(repo: Path) -> int:
    return {"sha1": 20, "sha256": 32}[_git(repo, "rev-parse", "--show-object-format").strip()]


def _listed(repo: Path) -> list[tuple[bytes, int, int, str, int, int, int, bool, bool, bool]]:
    """Each entry as `git ls-files --debug -s` prints it, in its order (ls-files.c `print_debug`)."""
    lines = _git(repo, "-c", "core.quotepath=off", "ls-files", "--debug", "-s").splitlines()
    found = []
    for at in range(0, len(lines), 6):
        meta, name = lines[at].split("\t", 1)
        mode, oid, stage = meta.split()
        ctime = int(lines[at + 1].split()[1].split(":")[0])
        mtime = int(lines[at + 2].split()[1].split(":")[0])
        size_field, flags_field = lines[at + 5].split("\t")
        flags = int(flags_field.split()[1], 16)
        found.append(
            (
                name.encode(),
                int(stage),
                int(mode, 8),
                oid,
                int(size_field.split()[1]),
                mtime,
                ctime,
                bool(flags & _VALID),
                bool(flags & _SKIP_WORKTREE),
                bool(flags & _INTENT_TO_ADD),
            )
        )
    return found


def _ours(entry: Entry) -> tuple[bytes, int, int, str, int, int, int, bool, bool, bool]:
    return (
        entry.name,
        entry.stage,
        entry.mode,
        entry.oid,
        entry.size,
        entry.mtime,
        entry.ctime,
        entry.assume_valid,
        entry.skip_worktree,
        entry.intent_to_add,
    )


def _extensions(data: bytes, hash_size: int, entries_end: int) -> list[bytes]:
    """The signatures of the extensions between `entries_end` and the trailer."""
    found = []
    at = entries_end
    while at < len(data) - hash_size:
        signature, size = struct.unpack_from(">4sL", data, at)
        found.append(signature)
        at += 8 + size
    return found


def _end_of_entries(repo: Path) -> int:
    """Where the entries end, from git's own EOIE, which `index.recordEndOfIndexEntries` writes last."""
    data = (repo / ".git" / "index").read_bytes()
    hash_size = _hash_size(repo)
    (offset,) = struct.unpack_from(">L", data, len(data) - hash_size - 4 - hash_size)
    return offset


def _assert_read_as_git_lists(repo: Path) -> bytes:
    data = (repo / ".git" / "index").read_bytes()
    index = read_index(repo / ".git", _hash_size(repo))
    assert [_ours(entry) for entry in index.entries] == _listed(repo)
    return data


def _populated(repo: Path) -> None:
    _files(repo, "a.txt", "dir/b.txt", "dir/sub/c.txt", "dir/sub/d.txt", "e.txt")
    _git(repo, "add", "--all")


@pytest.mark.parametrize("version", ["2", "4"])
def test_each_version_git_writes_is_read_as_git_lists_it(tmp_path: Path, version: str) -> None:
    # Version 3 is version 2 with extended entries; git writes it only for one (the flags test).
    repo = _repo(tmp_path, f"index.version={version}")
    _populated(repo)
    _git(repo, "commit", "-q", "-m", "c")  # a TREE extension
    data = _assert_read_as_git_lists(repo)
    assert struct.unpack_from(">L", data, 4)[0] == int(version)


def test_flags_git_writes_are_read_as_git_lists_them(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _populated(repo)
    _git(repo, "commit", "-q", "-m", "c")
    _files(repo, "new.txt")
    _git(repo, "add", "-N", "new.txt")  # intent-to-add: an extended entry, version 3
    _git(repo, "update-index", "--skip-worktree", "dir/b.txt")
    _git(repo, "update-index", "--assume-unchanged", "e.txt")
    data = _assert_read_as_git_lists(repo)
    assert struct.unpack_from(">L", data, 4)[0] == 3
    flagged = {entry.name: entry for entry in read_index(repo / ".git", 20).entries}
    assert flagged[b"new.txt"].intent_to_add
    assert flagged[b"dir/b.txt"].skip_worktree
    assert flagged[b"e.txt"].assume_valid
    assert not any((flagged[b"a.txt"].intent_to_add, flagged[b"a.txt"].skip_worktree))


@pytest.mark.parametrize("version", ["2", "4"])
def test_a_name_past_the_length_field_is_read_whole(tmp_path: Path, version: str) -> None:
    # A length of 0xFFF means "up to the NUL" (read-cache.c `create_from_disk`); git takes such a name as it is.
    repo = _repo(tmp_path, f"index.version={version}")
    blob = (
        subprocess.run(
            ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
            input=b"x\n",
            capture_output=True,
            env=_ENV,
            check=True,
        )
        .stdout.decode()
        .strip()
    )
    long = "/".join(["d" * 200] * 25) + "/file"
    shorter = "/".join(["d" * 200] * 25) + "/fil"
    for name in (shorter, long):
        _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
    _assert_read_as_git_lists(repo)
    names = [entry.name for entry in read_index(repo / ".git", 20).entries]
    assert names == [shorter.encode(), long.encode()]
    assert len(long) > 0xFFF


def test_a_sha256_index_is_read_as_git_lists_it(tmp_path: Path) -> None:
    repo = _repo(tmp_path, object_format="sha256")
    _populated(repo)
    _git(repo, "commit", "-q", "-m", "c")
    _assert_read_as_git_lists(repo)
    assert all(len(entry.oid) == 64 for entry in read_index(repo / ".git", 32).entries)


@pytest.mark.parametrize(
    "config",
    [
        ("core.untrackedCache=true",),
        ("feature.manyFiles=true",),
        ("index.recordEndOfIndexEntries=true", "index.recordOffsetTable=true", "index.threads=4"),
        (
            "index.version=4",
            "index.recordEndOfIndexEntries=true",
            "index.recordOffsetTable=true",
            "index.threads=3",
        ),
    ],
    ids=["untracked cache", "manyFiles", "offset table", "v4 offset table"],
)
def test_optional_extensions_are_skipped_unread(tmp_path: Path, config: tuple[str, ...]) -> None:
    # Ruling 3: an uppercase first byte is optional (gitformat-index), so git and this reader skip it.
    repo = _repo(tmp_path, *config)
    _files(repo, *(f"dir{number % 3}/file{number}.txt" for number in range(40)))
    _git(repo, "add", "--all")
    _git(repo, "status", "--porcelain")  # writes the untracked cache where it is on
    data = _assert_read_as_git_lists(repo)
    if "core.untrackedCache=true" in config or "feature.manyFiles=true" in config:
        assert b"UNTR" in data
    if "index.threads=3" in config or "index.threads=4" in config:
        assert _extensions(data, 20, _end_of_entries(repo))[-2:] == [b"IEOT", b"EOIE"]
    if "feature.manyFiles=true" in config:
        assert struct.unpack_from(">L", data, 4)[0] == 4
        if _version() >= (2, 40):
            assert data[-20:] == bytes(20)  # index.skipHash


def test_the_fsmonitor_extension_is_skipped_unread(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    hook = tmp_path / "fsmonitor-hook"
    hook.write_text("#!/bin/sh\nprintf 'token\\0/\\0'\n")
    hook.chmod(0o755)
    _git(repo, "config", "core.fsmonitor", str(hook))
    _git(repo, "config", "core.fsmonitorHookVersion", "2")
    _populated(repo)
    _git(repo, "status", "--porcelain")
    data = _assert_read_as_git_lists(repo)
    assert b"FSMN" in data


def test_a_resolved_conflict_and_its_stages_are_read_as_git_lists_them(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _files(repo, "a.txt")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "side")
    (repo / "a.txt").write_bytes(b"side\n")
    _git(repo, "commit", "-q", "-am", "side")
    _git(repo, "checkout", "-q", "-")
    (repo / "a.txt").write_bytes(b"main\n")
    _git(repo, "commit", "-q", "-am", "main")
    _git(repo, "merge", "-q", "side", check=False)
    _assert_read_as_git_lists(repo)
    assert [entry.stage for entry in read_index(repo / ".git", 20).entries] == [1, 2, 3]
    (repo / "a.txt").write_bytes(b"both\n")
    _git(repo, "add", "a.txt")  # a REUC extension
    data = _assert_read_as_git_lists(repo)
    assert b"REUC" in data


def test_no_index_yet_is_no_entry(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert read_index(repo / ".git", 20).entries == ()


# --- what is refused ----------------------------------------------------------------------------------------


def _sealed(body: bytes, hash_size: int = 20) -> bytes:
    """`body` with its sha1 trailer."""
    return body + hashlib.new({20: "sha1", 32: "sha256"}[hash_size], body).digest()


def _committed_index(tmp_path: Path, *config: str) -> bytes:
    repo = _repo(tmp_path, *config)
    _populated(repo)
    return (repo / ".git" / "index").read_bytes()


def _refused(data: bytes, reason: str) -> None:
    with pytest.raises(Unread) as refused:
        parse_index(data, 20)
    assert (refused.value.name, refused.value.reason) == ("index", reason)


def test_a_split_index_is_split_and_nothing_is_followed(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "core.splitIndex=true")
    _populated(repo)
    assert list((repo / ".git").glob("sharedindex.*"))
    with pytest.raises(SplitIndex):
        read_index(repo / ".git", 20)


def test_a_truncated_index_is_refused(tmp_path: Path) -> None:
    data = _committed_index(tmp_path)
    _refused(_sealed(data[:-40]), BAD_ENTRY)
    _refused(data[:20], BAD_HEADER)


def test_a_bad_checksum_is_refused_and_a_zero_one_accepted(tmp_path: Path) -> None:
    data = _committed_index(tmp_path)
    _refused(data[:-1] + bytes([data[-1] ^ 1]), BAD_CHECKSUM)
    assert parse_index(data[:-20] + bytes(20), 20).entries == parse_index(data, 20).entries


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda body: b"DIRX" + body[4:], BAD_HEADER),
        (lambda body: body[:4] + struct.pack(">L", 5) + body[8:], BAD_HEADER),
        (lambda body: body[:8] + struct.pack(">L", 10**9) + body[12:], BAD_ENTRY),
        (lambda body: body + b"abcd" + struct.pack(">L", 0), BAD_EXTENSION),
        (lambda body: body + b"ABCD" + struct.pack(">L", 100), BAD_EXTENSION),
        (lambda body: body + b"AB", BAD_EXTENSION),
        (lambda body: body + b"sdir" + struct.pack(">L", 4), BAD_EXTENSION),
    ],
    ids=[
        "signature",
        "version",
        "count",
        "unknown required extension",
        "overrun",
        "leftover",
        "sparse overrun",
    ],
)
def test_a_malformed_index_is_refused(tmp_path: Path, change: Callable[[bytes], bytes], reason: str) -> None:
    data = _committed_index(tmp_path)
    _refused(_sealed(change(data[:-20])), reason)


def test_a_sparse_index_is_read_and_marked_sparse(tmp_path: Path) -> None:
    # bhn-gqey.4 final round, P2-3: the `sdir` extension no longer refuses the index; it marks it sparse, so the
    # check can judge each path against its sparse-directory entries.
    data = _committed_index(tmp_path)
    plain = parse_index(data, 20)
    assert not plain.sparse and plain.sparse_directories() == ()
    sparse = parse_index(_sealed(data[:-20] + b"sdir" + struct.pack(">L", 0)), 20)
    assert sparse.sparse and sparse.entries == plain.entries


def test_a_link_extension_is_split_wherever_it_is(tmp_path: Path) -> None:
    data = _committed_index(tmp_path)
    with pytest.raises(SplitIndex):
        parse_index(_sealed(data[:-20] + b"link" + struct.pack(">L", 20) + bytes(20)), 20)


def test_an_optional_extension_the_reader_doesnt_know_is_skipped(tmp_path: Path) -> None:
    data = _committed_index(tmp_path)
    grown = _sealed(data[:-20] + b"ZZZZ" + struct.pack(">L", 3) + b"abc")
    assert parse_index(grown, 20).entries == parse_index(data, 20).entries


def _first_entry_flags_at() -> int:
    return 12 + 40 + 20  # the header, the stat fields and the object id


def test_an_unknown_extended_flag_is_refused(tmp_path: Path) -> None:
    # Only skip-worktree and intent-to-add are known (cache.h `CE_EXTENDED_FLAGS`); git dies on any other bit.
    repo = _repo(tmp_path)
    _files(repo, "a.txt")
    _git(repo, "add", "-N", "a.txt")  # one extended entry
    data = bytearray((repo / ".git" / "index").read_bytes()[:-20])
    at = _first_entry_flags_at()
    assert struct.unpack_from(">HH", data, at) == (0x4000 | len("a.txt"), 0x2000)
    struct.pack_into(">H", data, at + 2, 0x2001)
    _refused(_sealed(bytes(data)), BAD_ENTRY)
    struct.pack_into(">H", data, at + 2, 0x6000)
    [entry] = parse_index(_sealed(bytes(data)), 20).entries
    assert (entry.skip_worktree, entry.intent_to_add) == (True, True)


def test_unordered_entries_are_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _files(repo, "a.txt", "b.txt")
    _git(repo, "add", "--all")
    data = (repo / ".git" / "index").read_bytes()[:-20]
    size = (len(data) - 12) // 2  # two entries of one size: names of one length
    first, second = data[12 : 12 + size], data[12 + size : 12 + 2 * size]
    _refused(_sealed(data[:12] + second + first), UNORDERED)


def test_a_v4_name_that_strips_more_than_the_previous_name_is_refused(tmp_path: Path) -> None:
    data = _committed_index(tmp_path, "index.version=4")[:-20]
    at = _first_entry_flags_at() + 2
    assert data[at] == 0  # the first entry strips nothing
    _refused(_sealed(data[:at] + b"\x05" + data[at + 1 :]), BAD_ENTRY)


def test_an_index_past_the_limit_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    _populated(repo)
    size = (repo / ".git" / "index").stat().st_size
    monkeypatch.setattr(index_module, "INDEX_FILE_LIMIT", size)
    assert read_index(repo / ".git", 20).entries
    monkeypatch.setattr(index_module, "INDEX_FILE_LIMIT", size - 1)
    with pytest.raises(Unread) as refused:
        read_index(repo / ".git", 20)
    assert refused.value.reason == TOO_LARGE


def test_an_index_that_isnt_a_regular_file_is_refused_without_blocking(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    os.mkfifo(repo / ".git" / "index")
    with pytest.raises(Unread) as refused:
        read_index(repo / ".git", 20)
    assert refused.value.reason == NOT_REGULAR


def test_a_linked_index_is_never_followed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _populated(repo)
    target = tmp_path / "elsewhere"
    shutil.move(repo / ".git" / "index", target)
    (repo / ".git" / "index").symlink_to(target)
    with pytest.raises(Unread) as refused:
        read_index(repo / ".git", 20)
    assert refused.value.reason == "ELOOP"


def test_the_index_file_limit_default_is_pinned() -> None:
    # ADR-0024: spec 003's limits table (research R18) names this default; the registry swap moves it.
    assert index_module.INDEX_FILE_LIMIT == 64 * 1024 * 1024
