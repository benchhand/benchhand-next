# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check: a version is sealed only on the branch recorded in `design/product.yaml`
`storage.main_line` (spec 003, FR-023, FR-066; research R8; lead decision 003-Q2; plan-review S7; analyze check
S7; CWE-22, CWE-59, CWE-367, CWE-400).

The current branch is read from git's metadata directly, with no subprocess. The read finds the nearest `.git`
entry at the project folder or at a folder above it through `ProjectAnchor.find_git` (research R8, lead ruling
(b) on PR #185), each folder the physical parent of the one held before it. A folder `.git` is read as the `git`
root. A file `.git` is a `gitdir:` pointer: its target is walked one part at a time from a held folder
(`GitChain.walk`), the file system's root for an absolute pointer, else the folder that holds the `.git` file,
with no link followed and `..` taken as the physical parent of the held folder. Nothing is normalised or
resolved by path before the walk. The read opens only these files, each a regular file of at most
`storage.max_git_file_bytes` bytes (research R18): the `.git` file, the target's `HEAD`, and, for a linked
worktree, the target's `gitdir` back-reference and `commondir`. A `gitdir:` target must be one of FR-023's two
layouts, judged in this order:

- a submodule's folder `<super>/.git/modules/<path>/`, where `<super>` is a folder above the one that holds the
  `.git` file, compared by device and inode;
- a linked worktree's admin folder `<common>/worktrees/<name>/`, whose `gitdir` file names, by the same walk,
  the very `.git` file that was read (device and inode), and whose `commondir` leads, by the same walk, to the
  held folder `<common>`.

Any other target gives `version.git_unsupported`, naming the target through `host_path`, with `~` for the home
folder and its control and format characters escaped (FR-065), and nothing under it is read. A `.git` that is
malformed, larger than the limit, unreadable, a link, gone after it was found, or whose `gitdir:` names no
readable folder gives `version.git_unreadable`, and a path breach adds the `storage.path_refused` finding of
`storage.paths`: either refuses the seal and never counts as outside git. So does a folder above the project that
can't be searched. Only a project with no `.git` entry at its folder or any folder above it, up to the file
system's root, is outside git and always on the main line. In git, a symbolic `HEAD` names the branch, which must
match the contract pattern of `storage.main_line`; a detached `HEAD` is on no branch. Another branch or a detached
`HEAD` gives `version.not_main_line`, naming the recorded branch; no recorded branch gives
`version.main_line_unset`.

The caller reads the record: `recorded` is the validated product record's `storage.main_line`, whose contract
pattern holds no control character, or None when it is absent (data-model.md names no reader). Findings carry a
fixed message with at most an errno's symbolic name. They never quote the current branch, a file's bytes or an
OS error's text.

What this module does not guard against (single-user threat model, FR-063):

- The climb to the nearest `.git` crosses mount points and stops only at the file system's root; git's own
  ceilings (`GIT_CEILING_DIRECTORIES`, `GIT_DISCOVERY_ACROSS_FILESYSTEM`) aren't read. A `.git` above a ceiling
  is still read, so the answer errs towards refusing.
- The layout is judged by the names and identities the walk held. A submodule's folder isn't checked to be this
  project's own submodule, as its `config` isn't read, and nothing in `<common>` is read.
- A regular file is accepted by its type: a hard link to the `.git` file elsewhere has its device and inode, so a
  back-reference that names the hard link is taken to name this `.git`.
- The project folder's own path, resolved, is used only to show a relative target in `host_path`; a move of the
  project during the read can make that shown path stale, never the check.
- The branch is taken from `HEAD` as written: whether the branch's ref exists isn't checked.
"""

from __future__ import annotations

import errno
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding, violations
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import (
    GitChain,
    GitEntry,
    GitFile,
    PathRefusal,
    ProjectAnchor,
    SafeRoot,
    escaped,
)

__all__ = [
    "GIT_UNREADABLE",
    "GIT_UNSUPPORTED",
    "MAIN_LINE_UNSET",
    "NOT_MAIN_LINE",
    "MainLineCheck",
    "check_main_line",
]

NOT_MAIN_LINE = "version.not_main_line"
MAIN_LINE_UNSET = "version.main_line_unset"
GIT_UNREADABLE = "version.git_unreadable"
GIT_UNSUPPORTED = "version.git_unsupported"

_DEFAULT_LIMIT = ENTRIES["storage.max_git_file_bytes"].default
_MAIN_LINE = (
    "https://benchhand.github.io/benchhand/contracts/record/product.schema.json"
    "#/properties/storage/properties/main_line"
)
_SUBJECT = "main line"
_GITDIR_PREFIX = "gitdir: "
_BRANCH_PREFIX = "refs/heads/"
_OBJECT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_GIT_ENTRY = "The .git entry"
_TARGET = "The folder the .git file's gitdir: line names"
_MALFORMED = "is malformed"
_OVERSIZED = "is larger than its read limit"
_UNREADABLE = "can't be read"
_LINKED = "is or passes through a symbolic link, or is not a regular file or folder"
_UNSUPPORTED = (
    "The .git file's gitdir: line names a folder that is neither a linked worktree's admin folder that names "
    "this project back nor a submodule's folder, so the current branch wasn't read and the seal is refused."
)

type _Identity = tuple[int, int]


@dataclass(frozen=True)
class MainLineCheck:
    """The main-line check's answer: no finding when the seal may go ahead, else the refusal's findings, the
    first one actionable."""

    findings: tuple[Finding, ...]

    @property
    def allowed(self) -> bool:
        return not self.findings


@dataclass(frozen=True)
class _Head:
    branch: str | None  # None for a detached HEAD


class _Refused(Exception):
    """Unwinds the git read to `check_main_line`, which returns its findings."""

    def __init__(self, *findings: Finding) -> None:
        super().__init__(findings[0].code)
        self.findings = findings


@dataclass(frozen=True)
class _Pointed:
    """What a `.git` file points from: the folder that holds it, its device and inode, and the project anchor,
    used only to show a relative target."""

    holder: GitChain
    git_file: _Identity
    anchor: ProjectAnchor


def check_main_line(
    anchor: ProjectAnchor, recorded: str | None, *, max_git_file_bytes: int = _DEFAULT_LIMIT
) -> MainLineCheck:
    """Whether a seal in the project of `anchor` is on its main line `recorded` (FR-023)."""
    try:
        head = _current_head(anchor, max_git_file_bytes)
    except _Refused as refused:
        return MainLineCheck(refused.findings)
    if head is None:
        return MainLineCheck(())
    if not recorded:
        return MainLineCheck((_main_line_unset(),))
    if head.branch != recorded:
        return MainLineCheck((_not_main_line(recorded, detached=head.branch is None),))
    return MainLineCheck(())


# --- the git read ------------------------------------------------------------------------------------------


def _current_head(anchor: ProjectAnchor, limit: int) -> _Head | None:
    """The `HEAD` of the nearest `.git`, or None outside git; a refusal for anything git can't be read from."""
    try:
        entry = anchor.find_git()
    except OSError as error:
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error)) from None
    if entry is None:
        return None
    with entry:
        return _entry_head(anchor, entry, limit)


def _entry_head(anchor: ProjectAnchor, entry: GitEntry, limit: int) -> _Head:
    """The `HEAD` of the `.git` entry that was found. Once found, an entry that can't be opened, a gone one
    included, is unreadable: only an entry that was never there is absent."""
    in_project = entry.in_project
    try:
        opened = entry.open()
    except OSError as error:
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error, in_project=in_project)) from None
    if isinstance(opened, PathRefusal):
        raise _Refused(_unreadable(_GIT_ENTRY, _LINKED, in_project=in_project), opened.finding)
    if isinstance(opened, GitFile):
        return _through_gitdir(_pointed(anchor, entry, opened), opened, limit, in_project=in_project)
    with opened, opened.root(in_project=in_project) as root:
        return _head(root, limit)


def _pointed(anchor: ProjectAnchor, entry: GitEntry, git_file: GitFile) -> _Pointed:
    try:
        identity = _identity(os.fstat(git_file.fd))
    except OSError as error:
        git_file.close()
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error, in_project=entry.in_project)) from None
    return _Pointed(entry.holder, identity, anchor)


def _through_gitdir(pointed: _Pointed, git_file: GitFile, limit: int, *, in_project: bool) -> _Head:
    """The `HEAD` of the supported folder that the `.git` file's `gitdir:` line names."""
    try:
        text = _bounded(git_file.fd, limit, _GIT_ENTRY, in_project=in_project)
    finally:
        git_file.close()
    pointer = _pointer(text, _GIT_ENTRY, prefix=_GITDIR_PREFIX, in_project=in_project)
    with _walk(pointed.holder, pointer, _TARGET) as target, target.root() as root:
        _check_layout(pointed, target, root, limit)
        return _head(root, limit)


def _walk(start: GitChain, pointer: str, what: str) -> GitChain:
    """The folder `pointer` names, walked from `start` by `GitChain.walk`."""
    try:
        chain = start.walk(pointer)
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error)) from None
    if isinstance(chain, PathRefusal):
        raise _Refused(_unreadable(what, _LINKED), chain.finding)
    return chain


def _check_layout(pointed: _Pointed, target: GitChain, root: SafeRoot, limit: int) -> None:
    """A refusal unless `target` is a submodule's folder in a repository above the `.git` file, or a linked
    worktree's admin folder naming this `.git` file back (FR-023). The submodule layout is judged first, so a
    submodule whose path ends in `worktrees/<name>` is one."""
    if _is_submodule(pointed.holder, target):
        return
    if len(target.names) >= 2 and target.names[-2] == "worktrees":
        _check_worktree(pointed, target, root, limit)
        return
    raise _Refused(_unsupported(pointed, target))


def _is_submodule(holder: GitChain, target: GitChain) -> bool:
    """Whether `target` lies below `<super>/.git/modules/`, `<super>` a held folder above `holder`."""
    names = target.names
    supers = [index for index in range(len(names) - 2) if names[index : index + 2] == [".git", "modules"]]
    if not supers:
        return False
    try:
        above = holder.ancestors()
        return any(target.identity(index) in above for index in supers)
    except OSError as error:
        raise _Refused(_unreadable(_TARGET, _UNREADABLE, error)) from None


def _check_worktree(pointed: _Pointed, target: GitChain, root: SafeRoot, limit: int) -> None:
    back = _git_file("gitdir")
    if _named_back(target, _pointer(_read(root, "gitdir", limit), back), back) != pointed.git_file:
        raise _Refused(_unsupported(pointed, target))
    common = _git_file("commondir")
    with _walk(target, _pointer(_read(root, "commondir", limit), common), common) as led:
        if _held_identity(led, common) != _held_identity(target, common, len(target.names) - 2):
            raise _Refused(_unsupported(pointed, target))


def _named_back(target: GitChain, pointer: str, what: str) -> _Identity | None:
    """The device and inode of the regular file the back-reference `pointer` names, walked from `target`; None
    when it names no regular file."""
    folder, _, name = pointer.rpartition("/")
    if name in ("", ".", ".."):
        return None
    with _walk(target, folder or ("/" if pointer.startswith("/") else "."), what) as named:
        try:
            found = named.entry(name)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise _Refused(_unreadable(what, _UNREADABLE, error)) from None
    return _identity(found) if stat.S_ISREG(found.st_mode) else None


def _held_identity(chain: GitChain, what: str, index: int = -1) -> _Identity:
    try:
        return chain.identity(index)
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error)) from None


def _head(root: SafeRoot, limit: int) -> _Head:
    """The branch the root's `HEAD` names, or a detached `HEAD`; a branch name the contract pattern of
    `storage.main_line` refuses, or anything else, is malformed."""
    what = _git_file("HEAD")
    line = _line(_read(root, "HEAD", limit), what)
    if _OBJECT_ID.fullmatch(line):
        return _Head(None)
    ref = line.removeprefix("ref:").lstrip() if line.startswith("ref:") else ""
    branch = ref.removeprefix(_BRANCH_PREFIX) if ref.startswith(_BRANCH_PREFIX) else ""
    if not branch or violations(_MAIN_LINE, branch):
        raise _Refused(_unreadable(what, _MALFORMED))
    return _Head(branch)


# --- bounded reads -----------------------------------------------------------------------------------------


def _read(root: SafeRoot, name: str, limit: int) -> bytes:
    """The regular file `name` in `root`, at most `limit` bytes."""
    what = _git_file(name)
    try:
        fd = root.open_file(name)
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error)) from None
    if isinstance(fd, PathRefusal):
        raise _Refused(_unreadable(what, _LINKED), fd.finding)
    try:
        return _bounded(fd, limit, what)
    finally:
        os.close(fd)


def _bounded(fd: int, limit: int, what: str, *, in_project: bool = False) -> bytes:
    """The bytes of the file open at `fd`; one longer than `limit` is refused once `limit + 1` are read."""
    chunks: list[bytes] = []
    size = 0
    try:
        while size <= limit:
            chunk = os.read(fd, limit + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error, in_project=in_project)) from None
    if size > limit:
        raise _Refused(_unreadable(what, _OVERSIZED, in_project=in_project))
    return b"".join(chunks)


def _line(data: bytes, what: str, *, in_project: bool = False) -> str:
    """The file's one line, trailing whitespace trimmed as git does; not UTF-8, empty, or holding an ASCII
    control character (0x00 to 0x1F, 0x7F), a second line's newline included, it is malformed. Any other
    character, a zero-width joiner say, is kept."""
    try:
        line = data.decode("utf-8").rstrip()
    except UnicodeDecodeError:
        line = ""
    if not line or _CONTROL.search(line):
        raise _Refused(_unreadable(what, _MALFORMED, in_project=in_project))
    return line


def _pointer(data: bytes, what: str, *, prefix: str = "", in_project: bool = False) -> str:
    """The path the file's line names after `prefix`, as written: it is walked, never normalised."""
    line = _line(data, what, in_project=in_project)
    value = line.removeprefix(prefix) if line.startswith(prefix) else ""
    if not value:
        raise _Refused(_unreadable(what, _MALFORMED, in_project=in_project))
    return value


def _identity(found: os.stat_result) -> _Identity:
    return (found.st_dev, found.st_ino)


# --- findings ----------------------------------------------------------------------------------------------


def _finding(code: str, message: str, **fields: str) -> Finding:
    return Finding.model_validate(
        {"code": code, "severity": Severity.error, "subject": _SUBJECT, "message": message, **fields}
    )


def _git_file(name: str) -> str:
    return f"The git file {name}"


def _unreadable(what: str, why: str, error: OSError | None = None, *, in_project: bool = False) -> Finding:
    name = errno.errorcode.get(error.errno or 0) if error is not None else None
    suffix = f" ({name})" if name else ""
    message = f"{what} {why}{suffix}, so the current branch is unknown and the seal is refused."
    return _finding(GIT_UNREADABLE, message, **({"path": ".git"} if in_project else {}))


def _unsupported(pointed: _Pointed, target: GitChain) -> Finding:
    return _finding(GIT_UNSUPPORTED, _UNSUPPORTED, host_path=_shown(_target_path(pointed, target)))


def _target_path(pointed: _Pointed, target: GitChain) -> Path:
    """The path the walk reached, to show it: from the file system's root, or from the project folder's own
    path, resolved, and `ups` levels up. It is never opened."""
    if target.absolute:
        return Path("/", *target.names)
    base = Path(os.path.realpath(pointed.anchor.layout.root))
    for _ in range(target.ups):
        base = base.parent
    return base.joinpath(*target.names)


def _shown(target: Path) -> str:
    """`target` with `~` for the home folder and each control or format character escaped (FR-065)."""
    try:
        home = Path(os.path.realpath(Path.home()))
    except (RuntimeError, KeyError, OSError):
        return escaped(target.as_posix())
    if target.is_relative_to(home):
        return escaped("~/" + target.relative_to(home).as_posix())
    return escaped(target.as_posix())


def _main_line_unset() -> Finding:
    return _finding(
        MAIN_LINE_UNSET,
        "No main line is recorded in storage.main_line, so a seal in git is refused.",
        path="design/product.yaml",
        action="Run benchhand setup to record the current branch as the main line.",
    )


def _not_main_line(recorded: str, *, detached: bool) -> Finding:
    where = "HEAD is detached" if detached else "The current branch is another branch"
    message = f"{where}, not the main line {recorded}; a version is sealed only on the main line."
    return _finding(NOT_MAIN_LINE, message)
