# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check: a version is sealed only on the branch recorded in `design/product.yaml`
`storage.main_line` (spec 003, FR-023, FR-066; research R8; lead decision 003-Q2; plan-review S7; analyze check
S7; CWE-22, CWE-59, CWE-400).

The current branch is read from git's metadata directly, with no subprocess. The read opens the project's `.git`
entry through `ProjectAnchor.git_entry`: a folder is read as the `git` root, and a file is a `gitdir:` pointer
whose target folder is opened through `open_git_target`. It opens only these files, each a regular file of at
most `storage.max_git_file_bytes` bytes (research R18): the `.git` file, the target's `HEAD`, and, for a linked
worktree, the target's `gitdir` back-reference and `commondir`. A `gitdir:` target must be one of FR-023's two
layouts:

- a linked worktree's admin folder `<common>/worktrees/<name>/`, whose `gitdir` file names this project's `.git`
  file back and whose `commondir` leads to `<common>`;
- a submodule's folder `<super>/.git/modules/<path>/`, where `<super>` is a folder that contains the project.

Any other target gives `version.git_unsupported`, naming the target through `host_path`, with `~` for the home
folder (FR-065), and nothing under it is read. A `.git` that is malformed, larger than the limit, unreadable, a
link, or whose `gitdir:` names no readable folder gives `version.git_unreadable`, and a path breach adds the
`storage.path_refused` finding of `storage.paths`: either refuses the seal and never counts as outside git. A
project with no `.git` entry is outside git and always on the main line. In git, a symbolic `HEAD` names the
branch; a detached `HEAD` is on no branch. Another branch or a detached `HEAD` gives `version.not_main_line`,
naming the recorded branch; no recorded branch gives `version.main_line_unset`.

The caller reads the record: `recorded` is the validated product record's `storage.main_line`, whose contract
pattern holds no control character, or None when it is absent (data-model.md names no reader). Findings carry a
fixed message with at most an errno's symbolic name. They never quote the current branch, a file's bytes or an
OS error's text.

What this module does not guard against (single-user threat model, FR-063):

- Only the `.git` entry at the project folder is read (research R16; `ProjectAnchor.git_entry`). A project
  folder below a repository's top level, with no `.git` of its own, counts as outside git.
- The `gitdir:` target's own path is checked for a link by resolving it (`os.path.realpath`) before it is
  opened by path. Another process of this user that swaps a link into that path after the check isn't seen.
- The layout is judged by the target's path and, for a worktree, its back-reference and `commondir`. A
  submodule's folder isn't checked to be this project's own submodule, as its `config` isn't read, and
  `<common>` isn't read at all.
- A `.git` entry removed between its `stat` and its open counts as absent, so as outside git.
- The branch is taken from `HEAD` as written: whether the branch's ref exists isn't checked.
"""

from __future__ import annotations

import errno
import os
import re
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import GitFile, PathRefusal, ProjectAnchor, SafeRoot, open_git_target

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
_SUBJECT = "main line"
_GITDIR_PREFIX = "gitdir: "
_BRANCH_PREFIX = "refs/heads/"
_OBJECT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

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
    """The project's `HEAD`, or None outside git; a refusal for anything git can't be read from."""
    try:
        entry = anchor.git_entry()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error, in_project=True)) from None
    if isinstance(entry, PathRefusal):
        raise _Refused(_unreadable(_GIT_ENTRY, _LINKED, in_project=True), entry.finding)
    if isinstance(entry, GitFile):
        return _through_gitdir(anchor, entry, limit)
    with entry:
        return _head(entry, limit)


def _through_gitdir(anchor: ProjectAnchor, git_file: GitFile, limit: int) -> _Head:
    """The `HEAD` of the supported folder that the `.git` file's `gitdir:` line names."""
    try:
        text = _bounded(git_file.fd, limit, _GIT_ENTRY, in_project=True)
    finally:
        git_file.close()
    project = _real_project(anchor)
    target = _path_line(text, project, _GIT_ENTRY, prefix=_GITDIR_PREFIX, in_project=True)
    root = _open_target(target)
    with root:
        _check_layout(root, target, project, limit)
        return _head(root, limit)


def _real_project(anchor: ProjectAnchor) -> Path:
    """The project folder's own path, its links resolved: a relative `gitdir:` is taken from it, as the kernel
    takes `..` from the folder itself."""
    try:
        return Path(os.path.realpath(anchor.layout.root, strict=True))
    except OSError as error:
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error, in_project=True)) from None


def _open_target(target: Path) -> SafeRoot:
    """The `gitdir:` target as a read-only `git` root; a target whose path passes through a link is refused."""
    try:
        if os.path.realpath(target) != str(target):
            raise _Refused(_unreadable(_TARGET, _LINKED))
        root = open_git_target(target)
    except OSError as error:
        raise _Refused(_unreadable(_TARGET, _UNREADABLE, error)) from None
    if isinstance(root, PathRefusal):
        raise _Refused(_unreadable(_TARGET, _LINKED), root.finding)
    return root


def _check_layout(root: SafeRoot, target: Path, project: Path, limit: int) -> None:
    """A refusal unless `target` is a linked worktree's admin folder naming this project back, or a
    submodule's folder in a repository that contains the project (FR-023)."""
    if target.parent.name == "worktrees" and len(target.parts) > 3:
        _check_worktree(root, target, project, limit)
    elif not _is_submodule(target, project):
        raise _Refused(_unsupported(target))


def _check_worktree(root: SafeRoot, target: Path, project: Path, limit: int) -> None:
    named = _path_line(_read(root, "gitdir", limit), target, _git_file("gitdir"))
    if named != project / ".git":
        raise _Refused(_unsupported(target))
    common = _path_line(_read(root, "commondir", limit), target, _git_file("commondir"))
    if common != target.parent.parent:
        raise _Refused(_unsupported(target))


def _is_submodule(target: Path, project: Path) -> bool:
    """Whether `target` lies below `<super>/.git/modules/`, `<super>` a folder that contains the project."""
    parts = target.parts
    for index in range(2, len(parts) - 1):
        if parts[index] == "modules" and parts[index - 1] == ".git":
            repository = Path(*parts[: index - 1])
            if project != repository and project.is_relative_to(repository):
                return True
    return False


def _head(root: SafeRoot, limit: int) -> _Head:
    """The branch the root's `HEAD` names, or a detached `HEAD`; anything else is malformed."""
    what = _git_file("HEAD")
    line = _line(_read(root, "HEAD", limit), what)
    if _OBJECT_ID.fullmatch(line):
        return _Head(None)
    ref = line.removeprefix("ref:").lstrip() if line.startswith("ref:") else ""
    branch = ref.removeprefix(_BRANCH_PREFIX) if ref.startswith(_BRANCH_PREFIX) else ""
    if not branch:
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
    """The file's one line, trailing whitespace trimmed as git does; not UTF-8, empty, or holding a control
    character or a second line, it is malformed."""
    try:
        line = data.decode("utf-8").rstrip()
    except UnicodeDecodeError:
        line = ""
    if not line or not line.isprintable():
        raise _Refused(_unreadable(what, _MALFORMED, in_project=in_project))
    return line


def _path_line(data: bytes, base: Path, what: str, *, prefix: str = "", in_project: bool = False) -> Path:
    """The path the file's line names after `prefix`, taken from `base` when relative, its `.` and `..` parts
    folded."""
    line = _line(data, what, in_project=in_project)
    value = line.removeprefix(prefix) if line.startswith(prefix) else ""
    if not value:
        raise _Refused(_unreadable(what, _MALFORMED, in_project=in_project))
    return Path(os.path.normpath(base / value))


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


def _unsupported(target: Path) -> Finding:
    return _finding(GIT_UNSUPPORTED, _UNSUPPORTED, host_path=_shown(target))


def _shown(target: Path) -> str:
    """`target` with `~` for the home folder (FR-065). It holds no control character: `_line` refused any."""
    try:
        home = Path(os.path.realpath(Path.home()))
    except (RuntimeError, KeyError, OSError):
        return target.as_posix()
    if target.is_relative_to(home):
        return "~/" + target.relative_to(home).as_posix()
    return target.as_posix()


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
