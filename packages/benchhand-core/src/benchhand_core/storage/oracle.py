# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The byte oracle behind `storage.ignores.check_tracking`: git itself shows what it would do to a record file's
bytes in each attribute view, and no configured code ever runs (spec 003, FR-071; lead rulings 2026-12-04 and
2026-12-05, rounds 4 to 6, bhn-mol-9jv.8; CWE-78, CWE-400, CWE-693).

**The views (lead ruling, round 5; round 6, finding 1).** Git takes a path's attributes from the `.gitattributes`
files of the folders above it, and which copy it reads depends on the direction (attr.c `read_attr`, git 2.39):
at checkin it reads the working tree's file and, where the disk holds none, the index's; at checkout
(`unpack_trees`: `git reset --hard`, `git read-tree -u`, `git checkout <commit>`, a clone) it reads the index
being checked out first and, file by file where that holds none, the working tree's. `git checkout -- <path>` and
`git restore` read as checkin does. Each view reproduces one of these lookups exactly, with no file git wouldn't
read:

- checkin: the working tree's files, the index's where the disk holds none;
- checkout of the index: the index's files, the working tree's where the index holds none;
- checkout of `HEAD` into this working tree, when `HEAD` names a commit (`git read-tree HEAD` into a throwaway
  index): `HEAD`'s files, the working tree's where `HEAD` holds none;
- a fresh checkout of `HEAD` (a clone, `git worktree add`), only when `HEAD` holds no managed
  `.benchhand/.gitattributes`: `HEAD`'s files alone. It judges only the paths `HEAD` holds, as it writes no
  others.

The prospective views come on top, each a separate view (round 6): the index's files, and `HEAD`'s, each with the
managed `.gitattributes` added at its managed content where that source holds none (lead ruling 2, round 4), and
no working-tree fallback, as a fresh checkout of the commit the seal makes reads them. A source whose managed file
differs is read as git holds it. Views that hold the same files are judged once; the checkin view is always the
first. Every view must keep the bytes, and any difference refuses.

A view is a throwaway working tree (`Scratch`) holding exactly that view's copy of each `.gitattributes` file on a
queried path's folders, written byte for byte, and an index that doesn't exist. Git runs in it with
`GIT_DIR` at the repository's own git folder and `GIT_WORK_TREE` at the view, so it reads the view's files and
nothing else of the working tree or the index, and still `$GIT_DIR/info/attributes`, the user's attributes file and
the system's, as the user's git does. `git hash-object` and `git cat-file --filters` never read the index's
`.gitattributes` (git 2.39 and later load no index for them), so no question about a view can be asked of the
repository as it stands. A `.gitattributes` git would read through a link, in conflict (a stage other than 0), at
any mode but 100644, with an index tag but `H` (assume-unchanged or skip-worktree, git-ls-files(1) `-v`), larger
than `GIT_OUTPUT_LIMIT` or that can't be read refuses the view (`Unjudged`): the check refuses what it can't copy
as git reads it. So do more `.gitattributes` files than `ATTRIBUTE_FILE_LIMIT`, or more bytes of them together
than `ATTRIBUTE_BYTES_LIMIT`, from the disk, the index and `HEAD` (each blob read once), counted before any view
is written (round 6, finding 8). Every copy is charged too (bhn-gqey.2, invariant 4): each file any view, route
probe view or origin probe writes, one per path per view however many share a blob, is counted and summed
against the same two limits before it is written, so the folder never holds more than they allow.

**The effective source (bhn-gqey.2, invariant 5).** `origins` names, for each attribute a finding reports, the
source whose line git's lookup picked in the view that gave it, in gitattributes(5)'s order for git 2.39
(`$GIT_DIR/info/attributes`, then the `.gitattributes` of the path's folder and of each folder above it, the
nearest first, then the user's file, then the system's). Git decides: a line that gives every attribute a probe
value is placed just below one source at a time (the end of the path's own folder's `.gitattributes`, below
`info/attributes`; the start of each `.gitattributes`; the start of a copy of the user's file, read through
`storage.plain`), and the first source above which the probe doesn't come back is the one git used. A user's
file that can't be read so names no source but refuses all the same.

**The oracle, in each view.** Git keeps the bytes when, at checkin, `git hash-object -w --path=<path> --stdin`
equals `git hash-object --no-filters --stdin` of them, and, at checkout, `git cat-file --filters --path=<path>
<blob>` of their blob gives them back, by size and sha256. Checkin writes its object as `git add` does, so git
dies where `git add` dies (convert.c applies `CONV_WRITE_OBJECT`, and with it a failed `working-tree-encoding`
and `core.safecrlf`, only to a write; round 6, finding 4). The blob is written with `git hash-object -w
--no-filters --stdin` into a throwaway object folder, set as `GIT_OBJECT_DIRECTORY` for those calls alone, so git
can neither write into nor freshen the repository's objects, and every read of it names that folder as its only
object folder: no call sets an alternate (round 6, finding 10). Each oracle runs on `PROBE` (both line endings,
both `$Id$` forms, and two- and four-byte UTF-8, so every newline, `ident` and encoding conversion changes it)
and on a record file's own bytes when it exists, fed from a descriptor the caller opened without following a
link. Git never opens a record path itself. Any byte difference in any view refuses. `git check-attr` never
decides a conversion: its text prints `unset` for `-text` and for `text=unset` alike. The caller uses it, in each
view, only to find drivers to refuse first, to read the managed LFS route and to refuse a `working-tree-encoding`
on bytes the oracle can't see.

**Isolation (lead ruling 1, round 4; round 5).** Every call in a view, and every call that builds an index or
reads an object, reads neither the system nor the user's configuration (`GIT_CONFIG_NOSYSTEM=1`,
`GIT_CONFIG_GLOBAL=/dev/null`, `GitStore(user_config=False)`), honours no replace ref (`GIT_NO_REPLACE_OBJECTS`),
and, as every call of the runner, runs with `core.hooksPath` at an empty private folder and
`core.fsmonitor=false`. The user's conversion settings still reach it (lead ruling H3): `isolation` first reads the
effective value of each key of `FORWARDED` from the real configuration (`git config -z --get-regexp`, which
tells a key with no value from an empty one) and passes exactly those as `-c` to every call in a view. A
`core.attributesFile` that names a relative path is read from wherever git runs, a sparse checkout
(`core.sparseCheckout`) skips the index's `.gitattributes` outside it, and `attr.tree` (git 2.46 and later)
reads every attribute from a tree in place of any `.gitattributes` file, so each refuses (`Unjudged`), from any
configuration file. The repository's own configuration is read as it stands. `environment` refuses, before any
git call, what in benchhand's own environment would make a git it starts read other attributes (round 6):
`GIT_ATTR_SOURCE` (git 2.41 and later read every attribute from that tree, as for `attr.tree`), and a `HOME` or
`XDG_CONFIG_HOME` that is relative, or set and empty, which git resolves from the folder it runs in.

No configured code runs: the caller refuses, before any oracle, every path whose `filter`, `diff` or `merge` is
anything but `unspecified` or `unset` in any view, save the managed LFS route, which never enters the oracle.
`state_drivers` reports a driver configured under the names `unset` or `unspecified`, which `git check-attr`
can't tell from none. `--no-filters` runs no filter, and every oracle call also switches off the `lfs`, `unset`
and `unspecified` filter drivers (`-c filter.<name>.clean=` and its `smudge`, `process` and `required`), as a
second wall. An empty command runs nothing (gitattributes(5), Filter). No object is read before
`storage.repository` has ruled out a repository that could fetch one, or replace one.

`Scratch` is the throwaway folder: private (`tempfile.mkdtemp`, mode 0700) below the system temporary folder,
holding the views, the throwaway indexes, the probe's blob and, one at a time, a record file's blob, each removed
as soon as its read is done; the whole folder is removed on exit.

The bounds (ADR-0024; spec 003's limits table, research R18). STUB(bhn-mol-9jv.9): spec 009's registry has no
entry for them yet; that task swaps each constant for its registry entry, as for `storage.git`'s bounds.

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| paths one check runs the oracle on | `ORACLE_PATH_LIMIT` | 10000 | 100000 |
| `.gitattributes` files one check reads, and copies it writes | `ATTRIBUTE_FILE_LIMIT` | 1000 | 16000 |
| bytes of those files, together, and of those copies | `ATTRIBUTE_BYTES_LIMIT` | 16 MiB | 256 MiB |
"""

from __future__ import annotations

import enum
import hashlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import TracebackType

from benchhand_core.storage import git as git_module
from benchhand_core.storage.git import GitFailure, GitRunError, GitStore, digest_git, run_git
from benchhand_core.storage.plain import PlainRefused, read_plain
from benchhand_core.storage.repository import Repository

__all__ = [
    "ATTRIBUTES",
    "ATTRIBUTE_BYTES_LIMIT",
    "ATTRIBUTE_FILE_LIMIT",
    "FORWARDED",
    "NO_DRIVERS",
    "ORACLE_PATH_LIMIT",
    "PROBE",
    "Answers",
    "Isolation",
    "Origin",
    "Scratch",
    "Unconverted",
    "Unjudged",
    "Unsure",
    "View",
    "answers",
    "attribute_views",
    "batches",
    "decoded",
    "environment",
    "fed",
    "isolation",
    "kept",
    "origins",
    "probed",
    "records",
    "state_drivers",
    "unconverted",
]

# gitattributes(5): every attribute that changes bytes at checkin or checkout, and the two that name a driver git
# runs on diff and merge. `crlf` is the old name of `text`.
ATTRIBUTES = ("text", "eol", "crlf", "working-tree-encoding", "ident", "filter", "diff", "merge")
# Both line endings, an `$Id$` to expand and an expanded one to collapse, a two- and a four-byte UTF-8 character
# (an encoding that keeps ASCII still changes them), and no lone CR or NUL, which would make `text=auto` take it
# for binary.
PROBE = b"benchhand probe\r\nline\n$Id$\n$Id: 0 $\n\xc3\xa9 \xf0\x9f\x98\x80\n"
# git-config(1) and gitattributes(5), git 2.39: every setting that changes how git converts a file's bytes or
# which attributes it reads for a path. Each one the real configuration sets reaches every call in a view.
FORWARDED = (
    "core.autocrlf",
    "core.eol",
    "core.safecrlf",
    "core.checkroundtripencoding",
    "core.ignorecase",
    "core.precomposeunicode",
    "core.protectntfs",
    "core.protecthfs",
    "core.attributesfile",
)
# STUB(bhn-mol-9jv.9): the paths one check runs the oracle on; default 10000, ceiling 100000. Spec 009's registry
# has no entry for it yet (ADR-0024).
ORACLE_PATH_LIMIT = 10_000
# STUB(bhn-mol-9jv.9): the `.gitattributes` files one check reads, from the disk, the index and the committed tree
# together, each blob once, and the copies it writes, each one; default 1000, ceiling 16000. Spec 009's registry
# has no entry for it yet (ADR-0024).
ATTRIBUTE_FILE_LIMIT = 1_000
# STUB(bhn-mol-9jv.9): the bytes of those files, together; default 16 MiB, ceiling 256 MiB. As above.
ATTRIBUTE_BYTES_LIMIT = 16 * 1024 * 1024

Answers = dict[str, tuple[str, ...]]  # each path's values of `ATTRIBUTES`, in that order

_BATCH = 1000  # paths per git call, so that each call's answer stays far below `GIT_OUTPUT_LIMIT`
_ATTRIBUTE_FILE = ".gitattributes"
_MANAGED_ATTRIBUTES = f".benchhand/{_ATTRIBUTE_FILE}"
_ATTRIBUTE_FILES = f":(top,glob)**/{_ATTRIBUTE_FILE}"
_SPARSE = "core.sparsecheckout"
# git-config(1), git 2.46: `attr.tree` names a tree git reads every attribute from instead of the working tree's
# and the index's `.gitattributes`. Git 2.39 has no such key; any value refuses, the stricter side.
_ATTRIBUTE_TREE = "attr.tree"
_UNFORWARDED = (_SPARSE, _ATTRIBUTE_TREE)
_SETTINGS = "^(" + "|".join(re.escape(key) for key in (*FORWARDED, *_UNFORWARDED)) + ")$"
_FALSE = frozenset({"false", "no", "off", "0", ""})  # git-config(1): a boolean's false spellings
_ATTRIBUTES_FILE_KEY = "core.attributesfile"
_NO_SPLIT_INDEX = (
    "-c",
    "core.splitIndex=false",
)  # a split index would write its shared part into the repository
NO_DRIVERS = tuple(
    part
    for name in ("lfs", "unset", "unspecified")
    for setting in ("clean=", "smudge=", "process=", "required=false")
    for part in ("-c", f"filter.{name}.{setting}")
)
_STATE_DRIVERS = r"^(filter|diff|merge)\.(unset|unspecified)\."
_OBJECT_ID = re.compile(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?\n")
_ENTRY = re.compile(r"([A-Za-z]) ([0-7]{6}) ([0-9a-f]{40}(?:[0-9a-f]{24})?) ([0-3])")
_READ_CHUNK = 65536
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class Unsure(enum.Enum):
    """Why a view can't be built as git would read it."""

    attribute_file = "attribute_file"  # a `.gitattributes` git reads that can't be copied as git reads it
    attributes_file_setting = "attributes_file_setting"  # `core.attributesFile` names a relative path
    sparse = "sparse"  # a sparse checkout, in which git skips the index's `.gitattributes` outside it
    attribute_tree = "attribute_tree"  # `attr.tree`: git 2.46 and later read attributes from that tree
    attribute_source = (
        "attribute_source"  # `GIT_ATTR_SOURCE` in benchhand's own environment (git 2.41 and later)
    )
    config_home = "config_home"  # `HOME` or `XDG_CONFIG_HOME` relative, or set and empty
    attribute_budget = (
        "attribute_budget"  # more `.gitattributes` files, or bytes of them, than the check reads
    )


class Unjudged(Exception):
    """A view the check can't build as git would read it; `reason` says why."""

    def __init__(self, reason: Unsure) -> None:
        super().__init__(reason.value)
        self.reason = reason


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
            shutil.rmtree(self.folder)
        except OSError:
            return  # a temporary folder left behind is no refusal

    def made(self) -> Path:
        """A new empty folder inside, for one object folder, index or view."""
        self._made += 1
        folder = self.folder / str(self._made)
        try:
            folder.mkdir()
        except OSError:
            raise GitRunError(GitFailure.no_input) from None
        return folder


# --- isolation: the user's conversion settings, passed in (lead ruling, round 5) ----------------------------


@dataclass(frozen=True)
class Isolation:
    """What every call in a view shares: the project folder `root`, its repository, the `-c` settings forwarded
    from the real configuration, the names of the keys among them, the check's `Scratch`, the `.gitattributes`
    budget every read and every copy is charged to, and the forwarded `core.attributesFile` value, if any."""

    root: Path
    repository: Repository
    settings: tuple[str, ...]
    forwarded: frozenset[str]
    scratch: Scratch
    budget: _Budget
    attributes_file: str | None = None


def _settings(output: bytes) -> dict[str, str | None]:
    """`git config -z --get-regexp` output as each key's last value, None for a key with no value (`[core]
    autocrlf`, which is true), where `-z` gives `<key>\\n<value>\\0`, or `<key>\\0` for no value."""
    entries = output.split(b"\0")
    if entries.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    found: dict[str, str | None] = {}
    for entry in entries:
        key, newline, value = entry.partition(b"\n")
        name = decoded(key)
        if name not in (*FORWARDED, *_UNFORWARDED):
            raise GitRunError(GitFailure.unreadable)
        found[name] = decoded(value) if newline else None
    return found


def _usable(values: Mapping[str, str | None]) -> None:
    """Refuses a sparse checkout, an attribute tree, and a `core.attributesFile` git would read relative to where
    it runs."""
    if _ATTRIBUTE_TREE in values:
        raise Unjudged(Unsure.attribute_tree)
    if _SPARSE in values:
        value = values[_SPARSE]
        if value is None or value.lower() not in _FALSE:
            raise Unjudged(Unsure.sparse)
    if _ATTRIBUTES_FILE_KEY in values:
        value = values[_ATTRIBUTES_FILE_KEY]
        if value is None or not (value.startswith("~") or os.path.isabs(value)):
            raise Unjudged(Unsure.attributes_file_setting)


def isolation(root: Path, repository: Repository, scratch: Scratch) -> Isolation:
    """The effective value of each `FORWARDED` key in the real configuration, as `-c` settings."""
    output = run_git(root, ["config", "-z", "--get-regexp", _SETTINGS], accept=(0, 1))
    values = _settings(output)
    _usable(values)
    forwarded = {name: value for name, value in values.items() if name in FORWARDED}
    settings = tuple(
        part
        for name, value in forwarded.items()
        for part in ("-c", name if value is None else f"{name}={value}")
    )
    return Isolation(
        root,
        repository,
        settings,
        frozenset(forwarded),
        scratch,
        _Budget(),
        forwarded.get(_ATTRIBUTES_FILE_KEY),
    )


_ATTRIBUTE_SOURCE = "GIT_ATTR_SOURCE"
_CONFIG_HOMES = ("HOME", "XDG_CONFIG_HOME")


def environment(environ: Mapping[str, str]) -> None:
    """Refuses what in benchhand's own environment makes a git it starts read other attributes than every view
    reads (round 6, findings 3 and 6): `GIT_ATTR_SOURCE` (git 2.41 and later read every attribute from that
    tree, like `attr.tree`), and a `HOME` or `XDG_CONFIG_HOME` that is relative, or set and empty. Git resolves a
    relative one from the folder it runs in, so the user's attributes file (`core.attributesFile`, by default
    `$XDG_CONFIG_HOME/git/attributes` or `$HOME/.config/git/attributes`) would be one file in a view and another
    in the repository. Once both are absolute, every run resolves that file to the same absolute path."""
    if _ATTRIBUTE_SOURCE in environ:
        raise Unjudged(Unsure.attribute_source)
    for name in _CONFIG_HOMES:
        if name in environ and not os.path.isabs(environ[name]):
            raise Unjudged(Unsure.config_home)


# --- the views ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class View:
    """One attribute view: the bytes of each `.gitattributes` it holds on a queried path's folders, by path
    from the top of the repository, the throwaway working tree that holds them, an index that doesn't exist,
    the bytes of the managed `.benchhand/.gitattributes` in it, and the paths it judges, relative to the project
    folder (`governs`; None for every path)."""

    files: Mapping[str, bytes]
    tree: Path
    index: Path
    managed: bytes | None
    governs: frozenset[str] | None = None

    def judges(self, path: str) -> bool:
        return self.governs is None or path in self.governs

    def chosen(self, paths: Sequence[str]) -> tuple[str, ...]:
        """Those of `paths` this view judges, in order."""
        return tuple(path for path in paths if self.judges(path))


def _store(isolated: Isolation, view: View, *, objects: Path | None = None) -> GitStore:
    """The store of a call in `view`: the repository's git folder, the view as the working tree, no index, no
    system or user configuration, and `objects`, when given, as the only object folder."""
    return GitStore(
        objects=objects,
        index=view.index,
        user_config=False,
        git_dir=isolated.repository.git_dir,
        work_tree=view.tree,
    )


def _parts(path: str) -> list[str]:
    parts = path.split("/")
    if any(part in ("", ".", "..") or "\0" in part for part in parts):
        raise GitRunError(GitFailure.unreadable)
    return parts


def _materialized(
    isolated: Isolation, files: Mapping[str, bytes], governs: frozenset[str] | None = None
) -> View:
    """A view holding `files`, each written byte for byte at its path below a new throwaway working tree. The
    caller has charged every copy to the budget first (`_Budget.charge`)."""
    folder = isolated.scratch.made()
    tree = folder / "tree"
    try:
        tree.mkdir()
        for path, data in files.items():
            target = tree.joinpath(*_parts(path))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except OSError:
        raise GitRunError(GitFailure.no_input) from None
    managed = files.get(f"{isolated.repository.prefix}{_MANAGED_ATTRIBUTES}")
    return View(dict(files), tree, folder / "index", managed, governs)


def _attribute_paths(tops: Sequence[str]) -> frozenset[str]:
    """The `.gitattributes` git reads for any of `tops`: one in each folder above each, the top one included."""
    folders: set[str] = set()
    for top in tops:
        parts = top.split("/")[:-1]
        folders.update("/".join(parts[:depth]) for depth in range(len(parts) + 1))
    return frozenset(f"{folder}/{_ATTRIBUTE_FILE}" if folder else _ATTRIBUTE_FILE for folder in folders)


def _listed(root: Path, index: Path | None = None) -> bytes:
    """`git ls-files -v -s -z` of every `.gitattributes` in the index, or in the throwaway `index`."""
    store = GitStore(index=index, user_config=False)
    return run_git(root, ["ls-files", "-v", "-s", "-z", "--full-name", "--", _ATTRIBUTE_FILES], store=store)


def _indexed(listed: bytes, wanted: frozenset[str]) -> dict[str, str]:
    """The blob of each of `wanted` that `git ls-files -v -s -z` output holds. An entry with any tag but `H`
    (assume-unchanged, skip-worktree, ...: git-ls-files(1) `-t`, `-v`), at any stage but 0 or any mode but
    100644 is one git reads otherwise or not at all: `Unjudged`."""
    entries = listed.split(b"\0")
    if entries.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    found: dict[str, str] = {}
    for entry in entries:
        meta, tab, name = entry.partition(b"\t")
        fields = _ENTRY.fullmatch(decoded(meta))
        if not tab or fields is None:
            raise GitRunError(GitFailure.unreadable)
        path = decoded(name)
        if path not in wanted:
            continue
        if fields[1] != "H" or fields[2] != "100644" or fields[4] != "0" or path in found:
            raise Unjudged(Unsure.attribute_file)
        found[path] = fields[3]
    return found


class _Budget:
    """What one check reads of `.gitattributes` files, and what it writes of them (bhn-gqey.2, invariant 4;
    CWE-400). Reads: from the disk, the index and the committed tree together, each blob once. Copies: every file
    any view, probe view or attribution writes, one per path per view, however many share a blob, charged before
    it is written. Past `ATTRIBUTE_FILE_LIMIT` files or `ATTRIBUTE_BYTES_LIMIT` bytes, of either, is `Unjudged`
    (round 6, finding 8), and nothing more is written."""

    def __init__(self) -> None:
        self.files = 0
        self.size = 0
        self.blobs: dict[str, bytes] = {}
        self.copies = 0
        self.copied = 0

    def count(self, files: int) -> None:
        self.files += files
        if self.files > ATTRIBUTE_FILE_LIMIT:
            raise Unjudged(Unsure.attribute_budget)

    def take(self, data: bytes) -> bytes:
        self.size += len(data)
        if self.size > ATTRIBUTE_BYTES_LIMIT:
            raise Unjudged(Unsure.attribute_budget)
        return data

    def charge(self, files: int, size: int) -> None:
        """`files` copies of `size` bytes together, about to be written; past either limit is `Unjudged`."""
        self.copies += files
        self.copied += size
        if self.copies > ATTRIBUTE_FILE_LIMIT or self.copied > ATTRIBUTE_BYTES_LIMIT:
            raise Unjudged(Unsure.attribute_budget)

    def charge_view(self, files: Mapping[str, bytes]) -> None:
        """Every file of a view about to be written: one copy per path, whatever its blob."""
        self.charge(len(files), sum(len(data) for data in files.values()))


def _blobs(root: Path, blobs: Mapping[str, str], budget: _Budget) -> dict[str, bytes]:
    """The bytes of each blob, by path; never more than `GIT_OUTPUT_LIMIT` each, each blob read once, and the
    files counted before any is read."""
    store = GitStore(user_config=False)
    fresh = sorted(set(blobs.values()) - budget.blobs.keys())
    budget.count(len(fresh))
    for blob in fresh:
        budget.blobs[blob] = budget.take(run_git(root, ["cat-file", "blob", blob], store=store))
    return {path: budget.blobs[blob] for path, blob in blobs.items()}


def _descend(folder: int, part: str) -> int | None:
    """The folder `part` in `folder`, opened without following a link; None when the disk holds none there."""
    try:
        return os.open(part, _FOLDER_FLAGS, dir_fd=folder)
    except FileNotFoundError:
        return None
    except NotADirectoryError:
        try:
            linked = stat.S_ISLNK(os.stat(part, dir_fd=folder, follow_symlinks=False).st_mode)
        except OSError:
            linked = True
        if linked:
            raise Unjudged(Unsure.attribute_file) from None
        return None  # a file where a folder would be: git finds no `.gitattributes` below it
    except OSError:
        raise Unjudged(Unsure.attribute_file) from None


def _read_regular(folder: int, name: str) -> bytes | None:
    """The bytes of the regular file `name` in `folder` through `storage.plain`, None when absent; a link, another
    kind of entry, one that can't be read or one past `GIT_OUTPUT_LIMIT` is `Unjudged`."""
    try:
        return read_plain(name, dir_fd=folder, limit=git_module.GIT_OUTPUT_LIMIT)
    except PlainRefused:
        raise Unjudged(Unsure.attribute_file) from None


def _on_disk(top: Path, path: str) -> bytes | None:
    """The `.gitattributes` at `path` below the working tree's `top`, None when the disk holds none there."""
    parts = _parts(path)
    try:
        folder = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        raise Unjudged(Unsure.attribute_file) from None
    try:
        for part in parts[:-1]:
            child = _descend(folder, part)
            if child is None:
                return None
            os.close(folder)
            folder = child
        return _read_regular(folder, parts[-1])
    finally:
        os.close(folder)


def _head(root: Path) -> str | None:
    """The committed tree's id, None when `HEAD` names no commit yet."""
    output = run_git(
        root, ["rev-parse", "--verify", "-q", "HEAD^{tree}"], accept=(0, 1), store=GitStore(user_config=False)
    )
    if not output:
        return None
    if not _OBJECT_ID.fullmatch(output):
        raise GitRunError(GitFailure.unreadable)
    return output.decode().removesuffix("\n")


@dataclass(frozen=True)
class _Committed:
    """The committed tree, read into the throwaway `index`: the blob of each queried `.gitattributes` in it."""

    blobs: dict[str, str]
    index: Path


def _committed(isolated: Isolation, wanted: frozenset[str]) -> _Committed | None:
    """The blob of each of `wanted` in the committed tree, None when `HEAD` names no commit yet: `git read-tree`
    into a throwaway index, an index-building call that reads no system or user configuration (lead ruling 1)."""
    tree = _head(isolated.root)
    if tree is None:
        return None
    index = isolated.scratch.made() / "index"
    store = GitStore(index=index, user_config=False)
    run_git(isolated.root, [*_NO_SPLIT_INDEX, "read-tree", tree], store=store)
    return _Committed(_indexed(_listed(isolated.root, index), wanted), index)


def _held(isolated: Isolation, committed: _Committed, paths: Sequence[str]) -> frozenset[str]:
    """Those of `paths` (relative to the project folder) the committed tree holds: a fresh checkout of it writes
    those and no others."""
    prefix = isolated.repository.prefix
    spec = f":(top,literal){prefix}{_MANAGED_ATTRIBUTES.split('/', 1)[0]}"
    store = GitStore(index=committed.index, user_config=False)
    names = run_git(isolated.root, ["ls-files", "-z", "--full-name", "--", spec], store=store).split(b"\0")
    if names.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    tops = {decoded(name) for name in names}
    return frozenset(path for path in paths if f"{prefix}{path}" in tops)


def _overlaid(files: Mapping[str, bytes], managed_path: str, managed: bytes) -> dict[str, bytes]:
    """`files` with the managed `.gitattributes` at `managed` where they hold none (lead ruling 2, round 4)."""
    return {**files} if managed_path in files else {**files, managed_path: managed}


def _first(primary: Mapping[str, bytes], fallback: Mapping[str, bytes]) -> dict[str, bytes]:
    """Each file as `primary` holds it, and as `fallback` does where `primary` holds none: git's lookup, file by
    file (attr.c `read_attr`)."""
    return {**fallback, **primary}


def _worktree(top: Path, wanted: frozenset[str], budget: _Budget) -> dict[str, bytes]:
    """Each of `wanted` the working tree holds, as its bytes on disk."""
    found: dict[str, bytes] = {}
    for path in sorted(wanted):
        data = _on_disk(top, path)
        if data is not None:
            budget.count(1)
            found[path] = budget.take(data)
    return found


_Plan = tuple[dict[str, bytes], frozenset[str] | None]


def _distinct(plans: Sequence[_Plan]) -> list[_Plan]:
    """`plans` without one that an earlier plan holding the same files already judges on as many paths."""
    kept: list[_Plan] = []
    for files, governs in plans:
        if not any(files == other and judged in (None, governs) for other, judged in kept):
            kept.append((files, governs))
    return kept


def _from_head(
    isolated: Isolation,
    paths: Sequence[str],
    committed: _Committed,
    sources: tuple[dict[str, bytes], bytes, _Budget],
) -> list[_Plan]:
    """The plans of the views `HEAD` adds: its checkout into this working tree (`HEAD` first, then the working
    tree, file by file), the prospective view (its files and the managed file where it holds none) and, when it
    holds no managed file, a fresh checkout of it (a clone, `git worktree add`), which judges only the paths it
    holds, since it writes no others."""
    worktree, managed, budget = sources
    managed_path = f"{isolated.repository.prefix}{_MANAGED_ATTRIBUTES}"
    files = _blobs(isolated.root, committed.blobs, budget)
    plans: list[_Plan] = [(_first(files, worktree), None), (_overlaid(files, managed_path, managed), None)]
    if managed_path not in files:
        held = _held(isolated, committed, paths)
        if held:
            plans.append((files, held))
    return plans


def attribute_views(isolated: Isolation, paths: tuple[str, ...], managed: bytes) -> list[View]:
    """The views of `paths` (each relative to the project folder), each with the attribute lookup git really
    uses for its direction (round 6, finding 1): checkin reads the working tree's `.gitattributes` first and the
    index's where the disk holds none (`git add`, and `git checkout -- <path>`, which reads the same way);
    checkout, from the index or from `HEAD`, reads that source first and the working tree's file by file where it
    holds none (`git reset --hard`, `git read-tree -u`, `git checkout <commit>`). No real view holds a file git
    wouldn't read. The prospective views come on top: the index's files, and `HEAD`'s, with the managed file at
    `managed` where that source holds none, as a fresh checkout of a commit that adds it reads them. The checkin
    view is always first. Past the `.gitattributes` budget is `Unjudged`, before any view is written: every copy
    of every view is charged (one per path per view, bhn-gqey.2), and only then is the first one written."""
    prefix = isolated.repository.prefix
    wanted = _attribute_paths([f"{prefix}{path}" for path in paths])
    managed_path = f"{prefix}{_MANAGED_ATTRIBUTES}"
    budget = isolated.budget
    indexed = _blobs(isolated.root, _indexed(_listed(isolated.root), wanted), budget)
    worktree = _worktree(isolated.repository.top, wanted, budget)
    plans: list[_Plan] = [
        (_first(worktree, indexed), None),
        (_first(indexed, worktree), None),
        (_overlaid(indexed, managed_path, managed), None),
    ]
    committed = _committed(isolated, wanted)
    if committed is not None:
        plans += _from_head(isolated, paths, committed, (worktree, managed, budget))
    distinct = _distinct(plans)
    for files, _ in distinct:
        budget.charge_view(files)
    return [_materialized(isolated, files, governs) for files, governs in distinct]


def answers(isolated: Isolation, view: View, paths: tuple[str, ...]) -> Answers:
    """`git check-attr` of `ATTRIBUTES` for each of `paths` that `view` judges, by path relative to the project
    folder."""
    prefix = isolated.repository.prefix
    args = [*isolated.settings, "check-attr", "--stdin", "-z", *ATTRIBUTES]
    width = len(ATTRIBUTES)
    found: Answers = {}
    for batch in batches(view.chosen(paths)):
        tops = [f"{prefix}{path}" for path in batch]
        output = run_git(view.tree, args, stdin=fed(tops), store=_store(isolated, view))
        rows = records(output, 3, len(batch) * width)
        for index, (path, top) in enumerate(zip(batch, tops, strict=True)):
            row = rows[index * width : (index + 1) * width]
            if [(echoed, name) for echoed, name, _ in row] != [(top, name) for name in ATTRIBUTES]:
                raise GitRunError(GitFailure.unreadable)
            found[path] = tuple(value for _, _, value in row)
    return found


def probed(isolated: Isolation, view: View, probe: bytes, paths: tuple[str, ...]) -> Answers:
    """The answers of `view` with `probe` in place of the managed `.gitattributes`, whatever the view holds there:
    a question about which rules outrank the managed file's lines, never a view of what git will do. Its copies
    are charged to the budget before it is written."""
    managed_path = f"{isolated.repository.prefix}{_MANAGED_ATTRIBUTES}"
    files = {**view.files, managed_path: probe}
    isolated.budget.charge_view(files)
    return answers(isolated, _materialized(isolated, files), paths)


def state_drivers(root: Path) -> bool:
    """Whether git's configuration names a filter, diff or merge driver `unset` or `unspecified`, which `git
    check-attr` can't tell from none: `git config --get-regexp` exits 1 when it names none."""
    args = ["config", "-z", "--name-only", "--get-regexp", _STATE_DRIVERS]
    return bool(run_git(root, args, accept=(0, 1)))


# --- the effective source of an attribute (bhn-gqey.2, invariant 5) --------------------------------------------


class Origin(enum.Enum):
    """The source whose line git's lookup picked for an attribute of a path in a view, by kind: never a path of the
    host or a byte of the file."""

    info = "info/attributes"
    managed = "the .benchhand/.gitattributes"
    below = "a .gitattributes below .benchhand/"
    parent = "a .gitattributes above .benchhand/"
    user = "core.attributesFile"
    system = "the system attributes file"
    unknown = "a source the check couldn't pin down"


# The value the origin probe gives every attribute of `ATTRIBUTES`; no rule of the user's does.
_ORIGIN_PROBE = "benchhand-origin-probe"
_ORIGIN_LINE = ("* " + " ".join(f"{name}={_ORIGIN_PROBE}" for name in ATTRIBUTES) + "\n").encode()
_Pending = dict[str, set[str]]  # each path's attributes whose source isn't found yet


class _Unpinned(Exception):
    """The user's attributes file couldn't be copied as git reads it."""


def _folder(top: str) -> str:
    return top.rpartition("/")[0]


def _attribute_file(folder: str) -> str:
    return f"{folder}/{_ATTRIBUTE_FILE}" if folder else _ATTRIBUTE_FILE


def _arranged(
    isolated: Isolation, view: View, changes: Mapping[str, bytes], paths: tuple[str, ...]
) -> Answers:
    """The answers of `view` for `paths` with each file of `changes` (by path from the top of the repository)
    holding those bytes for the one call, every byte charged to the budget first; each file is put back as the
    view held it, or removed, after."""
    isolated.budget.charge(len(changes), sum(len(data) for data in changes.values()))
    written: list[Path] = []
    try:
        for path, data in changes.items():
            target = view.tree.joinpath(*_parts(path))
            target.parent.mkdir(parents=True, exist_ok=True)
            written.append(target)
            target.write_bytes(data)
        return answers(isolated, view, paths)
    except OSError:
        raise GitRunError(GitFailure.no_input) from None
    finally:
        _put_back(view, written)


def _put_back(view: View, written: Sequence[Path]) -> None:
    try:
        for target in written:
            original = view.files.get(target.relative_to(view.tree).as_posix())
            if original is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(original)
    except OSError:
        raise GitRunError(GitFailure.no_input) from None


def _settle(
    found: dict[tuple[str, str], Origin], pending: _Pending, answered: Answers, origin: Origin
) -> None:
    """`origin` for each pending attribute whose probe value didn't come back: a line at or above the probe's
    place set it."""
    for path, values in answered.items():
        for name, value in zip(ATTRIBUTES, values, strict=True):
            if name in pending[path] and value != _ORIGIN_PROBE:
                found[(path, name)] = origin
                pending[path].discard(name)


def _labelled(isolated: Isolation, file: str) -> Origin:
    """The kind of the `.gitattributes` at `file`, by path from the top of the repository."""
    machine = f"{isolated.repository.prefix}{_MANAGED_ATTRIBUTES.split('/', 1)[0]}"
    folder = _folder(file)
    if folder == machine:
        return Origin.managed
    return Origin.below if folder.startswith(f"{machine}/") else Origin.parent


def _waiting(pending: _Pending, folder: str | None, prefix: str) -> tuple[str, ...]:
    """The paths with an attribute still pending, below `folder` when one is given (`""` is the top)."""
    return tuple(
        path
        for path, names in pending.items()
        if names and (folder is None or not folder or f"{prefix}{path}".startswith(f"{folder}/"))
    )


def _user_file(isolated: Isolation) -> Path | None:
    """The user's attributes file as git 2.39 finds it (gitattributes(5)): `core.attributesFile` with a leading
    `~` expanded, or else `$XDG_CONFIG_HOME/git/attributes`, or else `$HOME/.config/git/attributes`."""
    if isolated.attributes_file is not None:
        return Path(os.path.expanduser(isolated.attributes_file))
    for name, below in (
        ("XDG_CONFIG_HOME", ("git", "attributes")),
        ("HOME", (".config", "git", "attributes")),
    ):
        if os.environ.get(name):
            return Path(os.environ[name], *below)
    return None


def _with_user_probe(isolated: Isolation, view: View, paths: tuple[str, ...]) -> Answers:
    """The answers of `view` with the origin probe first in a copy of the user's attributes file, which every call
    then reads in its place; no answers when the user has none. One that can't be read through `storage.plain` is
    `_Unpinned`."""
    located = _user_file(isolated)
    try:
        data = None if located is None else read_plain(located, limit=git_module.GIT_OUTPUT_LIMIT)
    except PlainRefused:
        raise _Unpinned from None
    if data is None:
        return {}
    copy = isolated.scratch.made() / "attributes"
    isolated.budget.charge(1, len(_ORIGIN_LINE) + len(data))
    try:
        copy.write_bytes(_ORIGIN_LINE + data)
    except OSError:
        raise GitRunError(GitFailure.no_input) from None
    probing = replace(isolated, settings=(*isolated.settings, "-c", f"core.attributesFile={copy}"))
    return answers(probing, view, paths)


def origins(
    isolated: Isolation, view: View, wanted: Mapping[str, Sequence[str]]
) -> dict[tuple[str, str], Origin]:
    """For each path of `wanted` that `view` judges and each attribute named for it, the source whose line git's
    lookup picked in `view` (gitattributes(5), git 2.39: `$GIT_DIR/info/attributes` first, then the
    `.gitattributes` of the path's folder and of each folder above it, the nearest first, then the user's file,
    then the system's). Git decides: a line that gives every attribute the origin probe's value is placed just
    below one source at a time, and the first source above which the probe doesn't come back is the one git
    used. Just below `info/attributes` is the end of the `.gitattributes` in the path's own folder; just below a
    `.gitattributes` is its own start; just below the user's file is the start of a copy of it. A source no probe
    places is the system's, the last one git reads. The view is put back after each call; every byte written is
    charged to the budget."""
    prefix = isolated.repository.prefix
    pending: _Pending = {path: set(names) for path, names in wanted.items() if view.judges(path)}
    found: dict[tuple[str, str], Origin] = {}
    tails = {
        file: view.files.get(file, b"") + b"\n" + _ORIGIN_LINE
        for file in {_attribute_file(_folder(f"{prefix}{path}")) for path in pending}
    }
    _settle(found, pending, _arranged(isolated, view, tails, _waiting(pending, None, prefix)), Origin.info)
    for file in sorted(view.files, key=lambda name: name.count("/"), reverse=True):
        below = _waiting(pending, _folder(file), prefix)
        if below:
            answered = _arranged(isolated, view, {file: _ORIGIN_LINE + view.files[file]}, below)
            _settle(found, pending, answered, _labelled(isolated, file))
    rest = _waiting(pending, None, prefix)
    try:
        if rest:
            _settle(found, pending, _with_user_probe(isolated, view, rest), Origin.user)
        last = Origin.system
    except _Unpinned:
        last = Origin.unknown
    found.update({(path, name): last for path, names in pending.items() for name in names})
    return found


# --- the byte oracle ----------------------------------------------------------------------------------------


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


def _object_id(output: bytes) -> str:
    if not _OBJECT_ID.fullmatch(output):
        raise GitRunError(GitFailure.unreadable)
    return output.decode().removesuffix("\n")


def _blob(root: Path, content: _Content, objects: Path) -> tuple[str, Path]:
    """The id of `content`'s bytes, unconverted, and `objects`, into which their blob is written and nowhere
    else."""
    raw_args = ["hash-object", "--no-filters", "--stdin"]
    raw = _object_id(run_git(root, raw_args, stdin=_rewound(content), store=GitStore(user_config=False)))
    store = GitStore(objects=objects, user_config=False)
    written = _object_id(
        run_git(root, ["hash-object", "-w", *raw_args[1:]], stdin=_rewound(content), store=store)
    )
    if written != raw:
        raise GitRunError(GitFailure.unreadable)
    return raw, objects


def _checked_out(
    isolated: Isolation, view: View, top: str, content: _Content, blob: tuple[str, Path]
) -> bool:
    """Whether git's checkout of the blob at `top` in `view` gives back `content`; more bytes than it holds
    don't. The throwaway folder that holds the blob is the call's only object folder: no alternate."""
    raw, objects = blob
    args = [*NO_DRIVERS, *isolated.settings, "cat-file", "--filters", f"--path={top}", raw]
    store = _store(isolated, view, objects=objects)
    try:
        found = digest_git(view.tree, args, limit=content.size, store=store)
    except GitRunError as error:
        if error.reason is GitFailure.too_long:
            return False
        raise
    return found == (content.size, content.digest)


def _kept_in(isolated: Isolation, view: View, top: str, content: _Content, blob: tuple[str, Path]) -> bool:
    """Whether git keeps `content` at `top` in `view`, at checkin and at checkout. Checkin writes the object, into
    the content's throwaway object folder, as `git add` does: git dies on a conversion it can't do only when it
    writes (convert.c `CONV_WRITE_OBJECT`; round 6, finding 4), and a bare hash only warns. Git failing on them
    (`exit`) is a change; any other failure is `GitRunError`."""
    args = [*NO_DRIVERS, *isolated.settings, "hash-object", "-w", f"--path={top}", "--stdin"]
    store = _store(isolated, view, objects=blob[1])
    try:
        checked_in = run_git(view.tree, args, stdin=_rewound(content), store=store)
        return _object_id(checked_in) == blob[0] and _checked_out(isolated, view, top, content, blob)
    except GitRunError as error:
        if error.reason is GitFailure.exit:
            return False
        raise


def kept(
    isolated: Isolation, views: Sequence[View], path: str, fd: int | None, ids: dict[str, str] | None = None
) -> list[bool]:
    """For each of `views` that judges `path` (relative to the project folder), in order, whether git keeps the
    bytes there, at checkin and at checkout: `PROBE`'s, or with `fd` the file's open there. With `fd`, `ids`
    takes the id of the file's unconverted blob, by path."""
    top = f"{isolated.repository.prefix}{path}"
    scratch = isolated.scratch
    views = [view for view in views if view.judges(path)]
    if fd is None:
        if scratch.probe is None:
            scratch.probe = _blob(isolated.root, _PROBE, scratch.made())
        return [_kept_in(isolated, view, top, _PROBE, scratch.probe) for view in views]
    content = _measured(fd)
    objects = scratch.made()
    try:
        blob = _blob(isolated.root, content, objects)
        if ids is not None:
            ids[path] = blob[0]
        return [_kept_in(isolated, view, top, content, blob) for view in views]
    finally:
        shutil.rmtree(objects, ignore_errors=True)  # one record file's blob at a time


@dataclass(frozen=True)
class Unconverted:
    """What the bytes of a file on disk are, unconverted: the id of their blob in the repository's object format,
    and their sha256 and size, which a Git LFS pointer to them names."""

    blob: str
    sha256: str
    size: int


def unconverted(root: Path, fd: int) -> Unconverted:
    """The blob id, sha256 and size of the file open at `fd`, read from its start. `git hash-object
    --no-filters` names the blob and writes nothing (git-hash-object(1), git 2.39), so no filter runs."""
    content = _measured(fd)
    args = ["hash-object", "--no-filters", "--stdin"]
    blob = _object_id(run_git(root, args, stdin=_rewound(content), store=GitStore(user_config=False)))
    return Unconverted(blob, content.digest.hex(), content.size)
