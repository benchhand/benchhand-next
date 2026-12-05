# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Where a project's repository is, and whether git could fetch in it: the first questions `check_tracking` asks,
before any git command that can read an object (spec 003, FR-071; lead ruling 2026-12-05, round 5,
bhn-mol-9jv.8; CWE-78, CWE-693).

`repository` asks `git rev-parse` for the project's prefix, the top of its working tree, its git folder and its
common git folder, each an absolute path. Rev-parse reads no object for these.

A partial clone fetches an object it lacks the moment a command reads it: git 2.39 starts `git fetch` as a
subprocess (promisor-remote.c), which runs the configured transport, its helpers and `uploadpack`, and writes the
object store. `GIT_NO_LAZY_FETCH` came in git 2.44, past the 2.39 floor, so no switch can stop it. The check
therefore never reads an object in a repository that could fetch one. `partial` says whether git's configuration
or the object folder marks the repository as one (any is enough): `extensions.partialClone` set, any
`remote.<name>.promisor` or `remote.<name>.partialclonefilter` set, an `objects/info/promisor` entry, or a
`*.promisor` pack marker in `objects/pack/`. `shallow` says whether a `shallow` file is in the git folder or the
common one: a shallow clone lacks history, and the check refuses rather than reason about which command needs it.
The configuration is read with `git config`, the markers with plain file reads; neither reads an object. A marker
that can't be read is taken as present.

`replaced` says whether git could replace an object the check reads (round 6, finding 2). The check's isolated
calls honour no replace ref (`GIT_NO_REPLACE_OBJECTS=1`), while the user's git does, so a replaced `HEAD` or blob
could hold attributes no view shows. Any of these is enough: a ref below `refs/replace/` in the common git folder
or the git folder (a loose ref, any entry that isn't a folder, or a `refs/replace/` line in `packed-refs`); a
`reftable` folder or an `extensions.refStorage` setting, whose refs no plain read can list (reftable came in git
2.45, past the floor); `core.useReplaceRefs` set to any value (git-config(1), git 2.39); or `GIT_REPLACE_REF_BASE`
or `GIT_NO_REPLACE_OBJECTS` set in benchhand's own environment (git 2.39 `environment.c`, git-replace(1)), which
move or switch off the replace refs of every git it starts. Read as the promisor markers are.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchhand_core.storage.git import GitFailure, GitRunError, run_git

__all__ = ["Repository", "partial", "replaced", "repository", "shallow"]

# git-config(1), git 2.39: what marks a promisor remote or a partial clone. Names are matched in git's canonical
# form (section and key in lower case), a remote's name as it stands.
_PARTIAL = r"^(extensions\.partialclone|remote\..*\.promisor|remote\..*\.partialclonefilter)$"
# What changes which replace refs git honours, or keeps them where no plain read finds them.
_REPLACING = r"^(core\.usereplacerefs|extensions\.refstorage)$"
_REPLACING_VARIABLES = ("GIT_REPLACE_REF_BASE", "GIT_NO_REPLACE_OBJECTS")
_PACKED_REPLACE = b" refs/replace/"
_READ_CHUNK = 65536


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


def repository(root: Path) -> Repository:
    """The repository `root` is in; no object is read."""
    prefix = _line(root, ["--show-prefix"])
    if prefix and not prefix.endswith("/"):
        raise GitRunError(GitFailure.unreadable)
    return Repository(
        top=_absolute(_line(root, ["--show-toplevel"])),
        git_dir=_absolute(_line(root, ["--absolute-git-dir"])),
        common_dir=_absolute(_line(root, ["--path-format=absolute", "--git-common-dir"])),
        prefix=prefix,
    )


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
    return _marked(objects / "info" / "promisor") or _promisor_pack(objects / "pack")


def shallow(found: Repository) -> bool:
    """Whether the repository is a shallow clone: a `shallow` file in its git folder or its common one."""
    return _marked(found.git_dir / "shallow") or _marked(found.common_dir / "shallow")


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


def _packed_replace(packed: Path) -> bool:
    """Whether `packed-refs` names a ref below `refs/replace/`, read in chunks that overlap by the needle's
    length; one that can't be read counts as naming one."""
    tail = b""
    try:
        with packed.open("rb") as source:
            while chunk := source.read(_READ_CHUNK):
                if _PACKED_REPLACE in tail + chunk:
                    return True
                tail = chunk[-len(_PACKED_REPLACE) :]
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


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
        or any(_packed_replace(folder / "packed-refs") for folder in folders)
        or _marked(found.common_dir / "reftable")
    )
