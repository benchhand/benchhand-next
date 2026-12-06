# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Where a project's repository is, whether the tree git stages from is the project's own, and whether git could
fetch in it: the first questions `check_tracking` asks, before any git command that can read an object (spec 003,
FR-071; lead ruling 2026-12-05, round 5, bhn-mol-9jv.8; bhn-gqey.2; CWE-78, CWE-400, CWE-693).

`repository` asks `git rev-parse` for the project's prefix, the top of its working tree, its git folder and its
common git folder, each an absolute path. Rev-parse reads no object for these. It then proves that the tree git
stages from is the project's own (bhn-gqey.2, invariant 1): `git add` run in the project stages the files of the
working tree git names, and a `core.worktree` that points at another folder makes that another folder's bytes.
Before rev-parse, every `core.bare` and `core.worktree` value of every configuration file git reads for the
repository (`git config -z --get-regexp`, which reads the system, global, repository and, under
`extensions.worktreeConfig`, the linked worktree's `config.worktree` files, with includes; git-config(1), git
2.39) is read: a `core.bare` that isn't false, and a `core.worktree` that is relative or empty (git resolves one
from the git folder, a base the check doesn't pin), refuse. Then the top of the working tree joined with the
prefix, and each `core.worktree` value, are opened as folders and compared with the project folder, and with the
top, by `st_dev` and `st_ino` of the open descriptors: identity decides, not the spelling of a path, so a
symlinked alias of the project passes and a sibling tree with other bytes at the same paths doesn't. Any other
answer is `ForeignTree`.

A partial clone fetches an object it lacks the moment a command reads it: git starts `git fetch` as a subprocess
(promisor-remote.c), which runs the configured transport, its helpers and `uploadpack`, and writes the object
store. Git 2.45 and later honour `GIT_NO_LAZY_FETCH`, which the runner always sets (`storage.git`), so there a
read of a missing object fails and nothing is fetched; the check judges such a clone, and a missing object it
must read refuses (bhn-gqey.4, ruling 9). An older git ignores the variable, so there the check reads no object in
a repository that could fetch one. `partial` says whether git's configuration or the object folder marks the
repository as one (any is enough): `extensions.partialClone` set, any `remote.<name>.promisor` or
`remote.<name>.partialclonefilter` set, an `objects/info/promisor` file, or a `*.promisor` pack marker in
`objects/pack/`. A shallow clone is judged like any other (ruling 8): the check walks no history, and an object
it lacks fails the read that needs it. The configuration is read with `git config`; neither reads an object.
`object_format` names the repository's hash (`git rev-parse --show-object-format`, which reads no object), for
the index reader.

`replaced` says whether git could replace an object the check reads (round 6, finding 2). The check's isolated
calls honour no replace ref (`GIT_NO_REPLACE_OBJECTS=1`), while the user's git does, so a replaced `HEAD` or blob
could hold attributes no view shows. Any of these is enough: a ref below `refs/replace/` in the common git folder
or the git folder (any entry that isn't a folder, found by listing the folders without reading a ref, or a
`refs/replace/` line in `packed-refs`); a `reftable` entry or an `extensions.refStorage` setting, whose refs no
plain read can list (reftable came in git 2.45); `core.useReplaceRefs` set to any value
(git-config(1), git 2.39); or `GIT_REPLACE_REF_BASE` or `GIT_NO_REPLACE_OBJECTS` set in benchhand's own
environment (git 2.39 `environment.c`, git-replace(1)), which move or switch off the replace refs of every git it
starts.

Every plain file read here (`packed-refs`, `shallow`, `objects/info/promisor`) is read through `storage.plain`
(bhn-gqey.2, invariant 3): opened without blocking and without following a link, a regular file, at most
`PLAIN_FILE_LIMIT` bytes. A file it can't read that way is `Unread`, naming the file by its fixed name and the
reason by its fixed text; a folder that can't be listed counts as holding a ref, and an entry at `reftable` that
can't be looked at counts as present.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchhand_core.storage.git import GitFailure, GitRunError, run_git
from benchhand_core.storage.plain import PlainRefused, read_plain

__all__ = [
    "ForeignTree",
    "Repository",
    "Unread",
    "object_format",
    "partial",
    "replaced",
    "repository",
]

# git-config(1), git 2.39: what marks a promisor remote or a partial clone. Names are matched in git's canonical
# form (section and key in lower case), a remote's name as it stands.
_PARTIAL = r"^(extensions\.partialclone|remote\..*\.promisor|remote\..*\.partialclonefilter)$"
# What changes which replace refs git honours, or keeps them where no plain read finds them.
_REPLACING = r"^(core\.usereplacerefs|extensions\.refstorage)$"
_REPLACING_VARIABLES = ("GIT_REPLACE_REF_BASE", "GIT_NO_REPLACE_OBJECTS")
_PACKED_REPLACE = b" refs/replace/"
# git-config(1), git 2.39: what names the working tree git stages from, or says there is none.
_TREE_KEYS = r"^core\.(worktree|bare)$"
_WORKTREE = "core.worktree"
_BARE = "core.bare"
_FALSE = frozenset({"false", "no", "off", "0", ""})  # git-config(1): a boolean's false spellings
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
# `git rev-parse --show-object-format` names the hash; its object ids are this many bytes.
_HASH_SIZES = {"sha1": 20, "sha256": 32}


class ForeignTree(Exception):
    """The tree git stages from isn't proven to be the project folder: a `core.bare` that isn't false, a relative
    or empty `core.worktree`, or a working tree, prefix or `core.worktree` whose folder isn't the project's own."""


class Unread(Exception):
    """A plain file of the repository's git folder couldn't be read as one; `name` is the file's fixed name and
    `reason` fixed text (`storage.plain`)."""

    def __init__(self, name: str, reason: str) -> None:
        super().__init__(f"{name}: {reason}")
        self.name = name
        self.reason = reason


@dataclass(frozen=True)
class Repository:
    """The project's repository: `top` of its working tree, its `git_dir` and `common_dir` (the same folder but
    in a linked worktree), and `prefix`, the project folder relative to `top`, `""` or ending in `/`."""

    top: Path
    git_dir: Path
    common_dir: Path
    prefix: str


def _line(root: Path, args: list[str]) -> str:
    """Git's one-line answer, without its newline."""
    output = run_git(root, ["rev-parse", *args]).decode("utf-8", "surrogateescape")
    value = output.removesuffix("\n")
    if value == output:
        raise GitRunError(GitFailure.unreadable)
    return value


def _absolute(value: str) -> Path:
    if not os.path.isabs(value):
        raise GitRunError(GitFailure.unreadable)
    return Path(value)


def _tree_settings(root: Path) -> list[tuple[str, str | None]]:
    """Every `core.worktree` and `core.bare` value of every configuration file git reads, in git's order; None
    for a key with no value. `-z` gives `<key>\\n<value>\\0`, or `<key>\\0` for no value."""
    entries = run_git(root, ["config", "-z", "--get-regexp", _TREE_KEYS], accept=(0, 1)).split(b"\0")
    if entries.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    found: list[tuple[str, str | None]] = []
    for entry in entries:
        key, newline, value = entry.partition(b"\n")
        name = key.decode("utf-8", "surrogateescape")
        if name not in (_WORKTREE, _BARE):
            raise GitRunError(GitFailure.unreadable)
        found.append((name, value.decode("utf-8", "surrogateescape") if newline else None))
    return found


def _identity(folder: Path) -> tuple[int, int]:
    """The `st_dev` and `st_ino` of `folder`, from a descriptor opened on it; one that can't be opened as a folder
    is `ForeignTree`."""
    try:
        fd = os.open(folder, _FOLDER_FLAGS)
    except OSError:
        raise ForeignTree from None
    try:
        found = os.fstat(fd)
    except OSError:
        raise ForeignTree from None
    finally:
        os.close(fd)
    return found.st_dev, found.st_ino


def _unusable(settings: list[tuple[str, str | None]]) -> bool:
    """Whether a `core.bare` isn't false, or a `core.worktree` is relative or empty."""
    for key, value in settings:
        if key == _BARE and (value is None or value.lower() not in _FALSE):
            return True
        if key == _WORKTREE and (value is None or not os.path.isabs(value)):
            return True
    return False


def repository(root: Path) -> Repository:
    """The repository `root` is in, once the tree git stages from is proven to be `root` itself (the module
    docstring); `ForeignTree` otherwise. No object is read."""
    settings = _tree_settings(root)
    if _unusable(settings):
        raise ForeignTree
    prefix = _line(root, ["--show-prefix"])
    if prefix and not prefix.endswith("/"):
        raise GitRunError(GitFailure.unreadable)
    found = Repository(
        top=_absolute(_line(root, ["--show-toplevel"])),
        git_dir=_absolute(_line(root, ["--absolute-git-dir"])),
        common_dir=_absolute(_line(root, ["--path-format=absolute", "--git-common-dir"])),
        prefix=prefix,
    )
    top = _identity(found.top)
    if _identity(found.top / prefix) != _identity(root):
        raise ForeignTree
    if any(
        _identity(Path(value)) != top for key, value in settings if key == _WORKTREE and value is not None
    ):
        raise ForeignTree
    return found


def _read(folder: Path, name: str, shown: str) -> bytes | None:
    """The plain file `name` of a git folder through `storage.plain`, None when absent; any other failure is
    `Unread`, naming the file as `shown`."""
    try:
        return read_plain(folder / name)
    except PlainRefused as refused:
        raise Unread(shown, refused.reason) from None


def _marked(path: Path) -> bool:
    """Whether `path` holds an entry of any kind; one that can't be looked at counts as present."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _promisor_pack(pack: Path) -> bool:
    try:
        with os.scandir(pack) as entries:
            return any(entry.name.endswith(".promisor") for entry in entries)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def partial(root: Path, found: Repository) -> bool:
    """Whether git's configuration or the object folder marks the repository as a partial clone."""
    if run_git(root, ["config", "-z", "--name-only", "--get-regexp", _PARTIAL], accept=(0, 1)):
        return True
    objects = found.common_dir / "objects"
    return _read(objects, "info/promisor", "objects/info/promisor") is not None or _promisor_pack(
        objects / "pack"
    )


def object_format(root: Path) -> int:
    """The size in bytes of the repository's object ids: 20 for sha1, 32 for sha256. Any other answer is
    `unreadable`."""
    size = _HASH_SIZES.get(_line(root, ["--show-object-format"]))
    if size is None:
        raise GitRunError(GitFailure.unreadable)
    return size


def _holds_ref(folder: Path) -> bool:
    """Whether `folder` holds, at any depth, an entry that isn't a folder; a link or an entry that can't be
    listed counts as one."""
    pending = [folder]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    if not entry.is_dir(follow_symlinks=False):
                        return True
                    pending.append(Path(entry.path))
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def _packed_replace(folder: Path) -> bool:
    """Whether the folder's `packed-refs` names a ref below `refs/replace/`."""
    packed = _read(folder, "packed-refs", "packed-refs")
    return packed is not None and _PACKED_REPLACE in packed


def replaced(root: Path, found: Repository, environ: Mapping[str, str]) -> bool:
    """Whether git could replace an object the check reads: a replace ref, refs no plain read can list, a
    replace setting, or a replace variable in benchhand's own environment (the module docstring)."""
    if any(name in environ for name in _REPLACING_VARIABLES):
        return True
    if run_git(root, ["config", "-z", "--name-only", "--get-regexp", _REPLACING], accept=(0, 1)):
        return True
    folders = dict.fromkeys((found.common_dir, found.git_dir))
    return (
        any(_holds_ref(folder / "refs" / "replace") for folder in folders)
        or any(_packed_replace(folder) for folder in folders)
        or _marked(found.common_dir / "reftable")
    )
