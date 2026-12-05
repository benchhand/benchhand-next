# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The byte oracle behind `storage.ignores.check_tracking`: git itself shows what it would do to a record file's
bytes, and no filter driver ever runs (spec 003, FR-071; lead ruling 2026-12-04 and its round-3 re-plan,
bhn-mol-9jv.8; CWE-78, CWE-400, CWE-693).

Three things are asked of git, every one through `storage.git`'s runner (the allowlisted environment, a timeout
and an output bound) and with the paths batched so each answer stays below that bound:

- **The attribute views.** `git check-attr` of `ATTRIBUTES` for every queried path, three times: from the working
  tree, as `git add` reads it; from the index; and, when `HEAD` exists, from the committed tree. The index and
  the committed tree are each read from a throwaway index in which the managed `.benchhand/.gitattributes`
  stands at its managed content, as it will once it is committed with the record files (`git ls-files -s` of
  every `.gitattributes` in the index, or `git read-tree HEAD`, then `git update-index --index-info`). Every
  other `.gitattributes` and every macro is read as git holds it. The caller refuses any difference.
- **The checkin oracle.** `git hash-object --path=<path> --stdin` must equal `git hash-object --no-filters
  --stdin` of the same bytes: git keeps them as they are at `git add`.
- **The checkout oracle.** `git cat-file --filters --path=<path> <blob>` of the blob of those bytes must give
  them back, by size and sha256: git writes them as they are at checkout. The blob is written with `git
  hash-object -w --no-filters --stdin` into a throwaway object folder, set as `GIT_OBJECT_DIRECTORY` for that
  call alone and with no alternate, so git can neither write into nor freshen the repository's objects; the
  read that follows sees the throwaway folder as an alternate and the repository's objects as its own.

Each oracle runs on `PROBE` (both line endings and both `$Id$` forms, so every newline, `ident` and encoding
conversion changes it), and on a record file's own bytes when it exists, fed from a descriptor the caller
opened without following a link. Git never opens a record path itself.

No filter runs. `--no-filters` runs none, and the caller refuses, before any oracle, every path whose `filter`
is anything but `unspecified` or `unset`, save the managed LFS route. `git check-attr` prints `unset` and
`unspecified` for the string values `filter=unset` and `filter=unspecified` too, and git then looks for a driver
of that name, so `state_drivers` reports any such driver configured, and every oracle call also switches off
the `lfs`, `unset` and `unspecified` drivers (`-c filter.<name>.clean=` and its `smudge`, `process` and
`required`). An empty command runs nothing (gitattributes(5), Filter).

`Scratch` is the throwaway folder: private (`tempfile.mkdtemp`, mode 0700) below the system temporary folder,
holding the throwaway indexes, the probe's blob and, one at a time, a record file's blob, each removed as soon as
its read is done; the whole folder is removed on exit.

The bound (ADR-0024). STUB(bhn-mol-9jv.9): spec 009's registry has no entry for it yet; that task swaps the
constant for its registry entry, as for `storage.git`'s bounds.

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| paths one check runs the oracle on | `ORACLE_PATH_LIMIT` | 10000 | 100000 |
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from benchhand_core.storage.git import GitFailure, GitRunError, GitStore, digest_git, run_git

__all__ = [
    "ATTRIBUTES",
    "ORACLE_PATH_LIMIT",
    "PROBE",
    "Answers",
    "Scratch",
    "attribute_views",
    "batches",
    "decoded",
    "fed",
    "kept",
    "records",
    "state_drivers",
]

# gitattributes(5): every attribute that changes bytes at checkin or checkout. `crlf` is the old name of `text`.
ATTRIBUTES = ("text", "eol", "crlf", "working-tree-encoding", "ident", "filter")
# Both line endings, an `$Id$` to expand and an expanded one to collapse, and no lone CR or NUL, which would make
# `text=auto` take it for binary.
PROBE = b"benchhand probe\r\nline\n$Id$\n$Id: 0 $\n"
# STUB(bhn-mol-9jv.9): the paths one check runs the oracle on; default 10000, ceiling 100000. Spec 009's registry
# has no entry for it yet (ADR-0024).
ORACLE_PATH_LIMIT = 10_000

Answers = dict[str, tuple[str, ...]]  # each path's values of `ATTRIBUTES`, in that order

_BATCH = 1000  # paths per git call, so that each call's answer stays far below `GIT_OUTPUT_LIMIT`
_MANAGED_ATTRIBUTES = ".benchhand/.gitattributes"
_ATTRIBUTE_FILES = ":(top,glob)**/.gitattributes"
_NO_SPLIT_INDEX = (
    "-c",
    "core.splitIndex=false",
)  # a split index would write its shared part into the repository
_NO_DRIVERS = tuple(
    part
    for name in ("lfs", "unset", "unspecified")
    for setting in ("clean=", "smudge=", "process=", "required=false")
    for part in ("-c", f"filter.{name}.{setting}")
)
_STATE_DRIVERS = r"^filter\.(unset|unspecified)\."
_OBJECT_ID = re.compile(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?\n")
_READ_CHUNK = 65536


def decoded(field: bytes) -> str:
    return field.decode("utf-8", "surrogateescape")


def fed(paths: Sequence[str]) -> bytes:
    """`paths` as git's `--stdin -z` input."""
    return b"".join(path.encode("utf-8", "surrogateescape") + b"\0" for path in paths)


def batches(paths: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    for start in range(0, len(paths), _BATCH):
        yield paths[start : start + _BATCH]


def records(output: bytes, width: int, count: int) -> list[tuple[str, ...]]:
    """Git's `-z` answer as `count` records of `width` fields; any other shape can't be read."""
    fields = output.split(b"\0")
    if fields.pop() != b"" or len(fields) != width * count:
        raise GitRunError(GitFailure.unreadable)
    return [tuple(decoded(field) for field in fields[at : at + width]) for at in range(0, len(fields), width)]


class Scratch:
    """The throwaway folder of one check: private, below the system temporary folder, removed on exit."""

    def __init__(self) -> None:
        try:
            self.folder = Path(tempfile.mkdtemp(prefix="benchhand-git-"))
        except OSError:
            raise GitRunError(GitFailure.no_input) from None
        self._made = 0
        self.probe: tuple[str, Path] | None = None  # `PROBE`'s id and the folder that keeps its blob

    def __enter__(self) -> Scratch:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        try:
            shutil.rmtree(self.folder, ignore_errors=True)
        except OSError:  # ignore_errors already swallows them; the folder is temporary
            pass

    def made(self) -> Path:
        """A new empty folder inside, for one object folder or index."""
        self._made += 1
        folder = self.folder / str(self._made)
        try:
            folder.mkdir()
        except OSError:
            raise GitRunError(GitFailure.no_input) from None
        return folder


def _object_id(output: bytes) -> str:
    if not _OBJECT_ID.fullmatch(output):
        raise GitRunError(GitFailure.unreadable)
    return output.decode().removesuffix("\n")


def _written(root: Path, stdin: bytes | int, objects: Path) -> str:
    """The id of `stdin`'s bytes, unconverted, written as a blob into `objects` and nowhere else."""
    args = ["hash-object", "-w", "--no-filters", "--stdin"]
    return _object_id(run_git(root, args, stdin=stdin, store=GitStore(objects=objects)))


def _answers(root: Path, paths: tuple[str, ...], *, store: GitStore | None = None) -> Answers:
    args = ["check-attr", "--stdin", "-z", *(["--cached"] if store is not None else []), *ATTRIBUTES]
    width = len(ATTRIBUTES)
    found: Answers = {}
    for batch in batches(paths):
        output = run_git(root, args, stdin=fed(batch), store=store)
        rows = records(output, 3, len(batch) * width)
        for index, path in enumerate(batch):
            row = rows[index * width : (index + 1) * width]
            if [(echoed, name) for echoed, name, _ in row] != [(path, name) for name in ATTRIBUTES]:
                raise GitRunError(GitFailure.unreadable)
            found[path] = tuple(value for _, _, value in row)
    return found


def _entry(blob: str, path: str) -> bytes:
    return f"100644 {blob} 0\t{path}".encode("utf-8", "surrogateescape") + b"\0"


def _without(listed: bytes, path: str) -> bytes:
    """`git ls-files -s -z` entries, minus those of `path`, as `git update-index -z --index-info` input."""
    entries = listed.split(b"\0")
    if entries.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    kept_entries = [
        entry for entry in entries if entry.partition(b"\t")[2] != path.encode("utf-8", "surrogateescape")
    ]
    if any(b"\t" not in entry for entry in kept_entries):
        raise GitRunError(GitFailure.unreadable)
    return b"".join(entry + b"\0" for entry in kept_entries)


def _head(root: Path) -> str | None:
    """The committed tree's id, None when `HEAD` names no commit yet."""
    output = run_git(root, ["rev-parse", "--verify", "-q", "HEAD^{tree}"], accept=(0, 1))
    return _object_id(output) if output else None


def _overlaid(root: Path, index: Path, entries: bytes, objects: Path) -> GitStore:
    """`index` with `entries` added: the store a `--cached` question about it uses."""
    store = GitStore(alternates=objects, index=index)
    run_git(root, [*_NO_SPLIT_INDEX, "update-index", "-z", "--index-info"], stdin=entries, store=store)
    return store


def attribute_views(
    root: Path, prefix: str, paths: tuple[str, ...], managed: bytes, scratch: Scratch
) -> list[Answers]:
    """The answers of the working tree, the index and, when `HEAD` exists, the committed tree, the last two
    with the managed `.gitattributes` at `managed`, its managed content."""
    views = [_answers(root, paths)]
    objects = scratch.made()
    top_managed = f"{prefix}{_MANAGED_ATTRIBUTES}"
    managed_entry = _entry(_written(root, managed, objects), top_managed)
    listed = run_git(root, ["ls-files", "-s", "-z", "--full-name", "--", _ATTRIBUTE_FILES])
    index = scratch.made() / "index"
    views.append(
        _answers(
            root, paths, store=_overlaid(root, index, _without(listed, top_managed) + managed_entry, objects)
        )
    )
    tree = _head(root)
    if tree is not None:
        committed = scratch.made() / "index"
        run_git(root, [*_NO_SPLIT_INDEX, "read-tree", tree], store=GitStore(index=committed))
        views.append(_answers(root, paths, store=_overlaid(root, committed, managed_entry, objects)))
    return views


def state_drivers(root: Path) -> bool:
    """Whether git's configuration names a filter driver `unset` or `unspecified`, which `git check-attr` can't
    tell from no filter: `git config --get-regexp` exits 1 when it names none."""
    args = ["config", "-z", "--name-only", "--get-regexp", _STATE_DRIVERS]
    return bool(run_git(root, args, accept=(0, 1)))


@dataclass(frozen=True)
class _Content:
    """Bytes to judge: `stdin` as the runner feeds it, and their size and sha256."""

    stdin: bytes | int
    size: int
    digest: bytes


_PROBE = _Content(PROBE, len(PROBE), hashlib.sha256(PROBE).digest())


def _measured(fd: int) -> _Content:
    """The size and sha256 of the file open at `fd`, read from its start."""
    digest = hashlib.sha256()
    size = 0
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        while chunk := os.read(fd, _READ_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    except OSError:
        raise GitRunError(GitFailure.no_input) from None
    return _Content(fd, size, digest.digest())


def _rewound(content: _Content) -> bytes | int:
    if isinstance(content.stdin, int):
        try:
            os.lseek(content.stdin, 0, os.SEEK_SET)
        except OSError:
            raise GitRunError(GitFailure.no_input) from None
    return content.stdin


def _checked_out(root: Path, top_path: str, blob: str, content: _Content, objects: Path) -> bool:
    """Whether git's checkout of `blob` at `top_path` gives back `content`; more bytes than it holds don't."""
    args = [*_NO_DRIVERS, "cat-file", "--filters", f"--path={top_path}", blob]
    try:
        found = digest_git(root, args, limit=content.size, store=GitStore(alternates=objects))
    except GitRunError as error:
        if error.reason is GitFailure.too_long:
            return False
        raise
    return found == (content.size, content.digest)


def _blob(root: Path, content: _Content, objects: Path) -> tuple[str, Path]:
    """The id of `content`'s bytes, unconverted, and `objects`, into which their blob is written."""
    raw = _object_id(run_git(root, ["hash-object", "--no-filters", "--stdin"], stdin=_rewound(content)))
    if _written(root, _rewound(content), objects) != raw:
        raise GitRunError(GitFailure.unreadable)
    return raw, objects


def _kept(root: Path, prefix: str, path: str, content: _Content, blob: tuple[str, Path]) -> bool:
    raw, objects = blob
    args = [*_NO_DRIVERS, "hash-object", f"--path={path}", "--stdin"]
    checked_in = _object_id(run_git(root, args, stdin=_rewound(content)))
    return checked_in == raw and _checked_out(root, f"{prefix}{path}", raw, content, objects)


def _kept_file(root: Path, prefix: str, path: str, fd: int, scratch: Scratch) -> bool:
    content = _measured(fd)
    objects = scratch.made()
    try:
        return _kept(root, prefix, path, content, _blob(root, content, objects))
    finally:
        shutil.rmtree(objects, ignore_errors=True)  # one record file's blob at a time


def kept(root: Path, prefix: str, path: str, fd: int | None, scratch: Scratch) -> bool:
    """Whether git keeps the bytes at `path`, at checkin and at checkout: `PROBE`'s, or with `fd` the file's
    open there. Git failing on them (`exit`) is a change; any other failure is `GitRunError`."""
    try:
        if fd is not None:
            return _kept_file(root, prefix, path, fd, scratch)
        if scratch.probe is None:
            scratch.probe = _blob(root, _PROBE, scratch.made())
        return _kept(root, prefix, path, _PROBE, scratch.probe)
    except GitRunError as error:
        if error.reason is GitFailure.exit:
            return False
        raise
