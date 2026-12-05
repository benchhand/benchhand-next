# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check: a version is sealed only on the branch recorded in `design/product.yaml`
`storage.main_line` (spec 003, FR-023, FR-066; research R8; lead decision 003-Q2; plan-review S7; analyze check
S7; CWE-22, CWE-59, CWE-367, CWE-400).

Positive shape only (lead rulings, bhn-ji8c r4 and r5). The reader accepts only a positive, known shape: git's
files ref backend, git's repository signature, a repository config of a known files-backend shape, and a `HEAD`
whose framing git itself accepts. Each step classifies what it finds first and refuses anything it can't
classify as that shape, with `version.git_unreadable`: the environment (`check_main_line`), the `.git` entry
(`GitEntry.open`), the `gitdir:` target (`_target_kind`), the git folder's signature and ref backend
(`_check_signature`), the common folder's config (`_check_config`) and `HEAD` (`_head`). No step ever falls back
to "outside git" or to "on the main line", so a case git reads differently, now or in a later git, refuses.

The current branch is read from git's metadata directly, with no subprocess. The read finds the nearest `.git`
entry at the project folder or at a folder above it through `ProjectAnchor.find_git` (research R8, lead ruling
(b) on PR #185), each folder the physical parent of the one held before it. A folder `.git` is read as the `git`
root. A file `.git` is a `gitdir:` pointer: its target is walked one part at a time from a held folder
(`GitChain.walk`), the file system's root for an absolute pointer, else the folder that holds the `.git` file,
with no link followed and `..` taken as the physical parent of the held folder. Nothing is normalised or
resolved by path before the walk. The read opens only these files, each a regular file whose size, by `fstat`
on its held handle, is at most `storage.max_git_file_bytes` bytes before a byte is read, and which is read no
further than one byte past it (research R18): the `.git` file, the target's `HEAD`, the common git folder's
`config`, and, for a linked worktree, the target's `gitdir` back-reference and `commondir`. Other entries are
only `stat`ed, without following a link, in a held folder.

The common folder's `config` is checked before `HEAD` is trusted, in the `.git` folder, submodule and linked
worktree paths alike (`_check_config`; lead ruling 2026-12-04, bhn-ji8c r5): git's config syntax is parsed by
a bounded parser beside this module (`_gitconfig`, after git's config.c) that follows no include and refuses
what it can't classify, and the config must have a known files-backend shape, else `version.git_unreadable`
with the fixed text "The repository config is not a supported shape", naming no key or value. The shape:
`core.repositoryformatversion` absent or `0` with no `[extensions]` section, or `1` with only the extensions
`partialclone`, `noop`, `objectformat = sha1`, `preciousobjects`, `relativeworktrees` and `refstorage = files`;
`[core]` holding only `repositoryformatversion`, `filemode`, `bare` (false only), `logallrefupdates`,
`ignorecase`, `precomposeunicode`, `symlinks` and `autocrlf`, plus `worktree` in a submodule's folder, where
git writes it; no `[include]` or `[includeIf]`; no key of `[core]` or `[extensions]` given twice. Other
sections are ignored once they parse. A worktree's `config.worktree` isn't read: `extensions.worktreeConfig`,
without which git doesn't read it either, refuses.

Each file is framed as bytes, by the rule git's own reader applies to it, and its payload is then decoded and
validated unchanged; no Unicode whitespace is ever trimmed:

- `.git`: `read_gitfile_raw` in setup.c (via `read_gitfile_gently`): it starts with `gitdir: `, and only
  trailing LF and CR bytes are dropped;
- `commondir`: `get_common_dir_noenv` in setup.c: only trailing LF and CR bytes are dropped;
- the worktree's `gitdir` back-reference: `get_linked_worktree` in worktree.c: `strbuf_rtrim`, so trailing
  tab, LF, CR and space bytes (git's `isspace`, ctype.c) are dropped;
- `HEAD`: `read_ref_internal` and `parse_loose_ref_contents` in refs/files-backend.c: `strbuf_rtrim`, then a
  symbolic ref after `ref:` and any of those spaces, else an object ID.

A git folder must carry git's repository signature (setup.c, `is_git_directory`): a `HEAD` that `validate_headref`
accepts, `ref:`, any git spaces and `refs/` all within its first 255 bytes for a symbolic one, and the folders
`objects` and `refs` in its common folder, each a folder this process may search (`access(..., X_OK)`). The
common folder must also use git's files ref backend: it holds no `reftable` entry of any type, and its
`refs/heads` is a folder, both by a no-follow `stat`, and its `config` has the files-backend shape above. A `.git` folder, or a
submodule's folder, must also be an ordinary git folder, holding no `commondir`, which only a linked worktree's
admin folder may hold. A folder git would reject as incomplete, or one of another ref backend, refuses the seal
with `version.git_unreadable`, and the search for a `.git` doesn't go on above it as git's does: refusing is
stricter than git and can never authorize the wrong branch.

A `gitdir:` target must be one of FR-023's two layouts, told apart by the target's own entries, `commondir` and
`gitdir`, by a no-follow `stat` (`_target_kind`):

- both regular files: a linked worktree's admin folder `<common>/worktrees/<name>/`, whatever its path, a
  submodule's worktree included: its `gitdir` file names, by the same walk, the very `.git` file that was read
  (device and inode), and its `commondir` leads, by the same walk, to the held folder `<common>`;
- both absent: a plain git folder, which must be a submodule's folder `<super>/.git/modules/<path>/`, where
  `<super>` is a folder above the one that holds the `.git` file, compared by device and inode. A submodule
  whose path ends in `worktrees/<name>` is one.

Any other combination, or either entry of another type, refuses the seal with `version.git_unreadable`. A
worktree's admin folder whose path or pointers don't match, or a plain git folder that is no submodule's folder,
gives `version.git_unsupported`, naming the target through
`host_path`, with `~` for the home folder and its control and format characters escaped (FR-065), and nothing
under it is read. A `.git` that is
malformed, larger than the limit, unreadable, a link, gone after it was found, or whose `gitdir:` names no
readable folder gives `version.git_unreadable`, and a path breach adds the `storage.path_refused` finding of
`storage.paths`: either refuses the seal and never counts as outside git. So does a folder above the project that
can't be searched. A folder on the climb that is itself a bare git folder (`ProjectAnchor.find_git`: a `HEAD`
that is no folder, and a `commondir` or both `objects` and `refs`, each by a no-follow `stat` in the held folder,
nothing opened) is a repository git would use, so it gives `version.git_unreadable`, naming the folder as `.`
when it is the project folder, else as "an enclosing folder" (lead ruling 2026-12-04, bhn-ji8c r2b). So does
any of `GIT_DIR`, `GIT_COMMON_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY` or
`GIT_REFERENCE_BACKEND` present in the environment, empty included (lead ruling 2026-12-04, bhn-ji8c r4), read
once from the environment before anything else, with the fixed text "git environment overrides are set". Only a
project with no `.git` entry and no bare git folder at its folder or any folder above it, up to the file
system's root, is outside git and always on the main line. In git, a symbolic `HEAD` names the branch, which
must match the contract pattern of `storage.main_line`; a detached `HEAD` is on no branch. Another branch or a
detached `HEAD` gives `version.not_main_line`, naming the recorded branch; no recorded branch gives
`version.main_line_unset`.

The caller reads the record: `recorded` is the validated product record's `storage.main_line`, whose contract
pattern holds no control character, or None when it is absent (data-model.md names no reader). Findings carry a
fixed message with at most an errno's symbolic name. They never quote the current branch, a file's bytes or an
OS error's text.

What this module does not guard against (single-user threat model, FR-063). Each is a fail-closed limit: it can
only refuse a seal git would allow, or read the very branch git itself reads; none authorizes a branch other
than git's, and no case that could is a stated limit:

- `GIT_CEILING_DIRECTORIES` and `GIT_DISCOVERY_ACROSS_FILESYSTEM` aren't read. Both only stop git's discovery,
  so the climb to the nearest `.git` crosses mount points and stops only at the file system's root: a `.git` or
  bare git folder above a ceiling or a mount point is still read, and the answer errs towards refusing.
- A link git would follow (a `HEAD` link to `refs/`, an `objects` folder that is a link), and a NUL byte git
  would cut a path at, refuse the seal.
- A submodule's folder isn't checked to be this project's own submodule, as the superproject's `config` isn't
  read, and a
  hard link to the `.git` file elsewhere has its device and inode, so a back-reference that names the hard
  link is taken to name this `.git`. Either way the branch read is the one git reads through this `.git` file.
- The project folder's own path, resolved, is used only to show a relative target in `host_path`; a move of the
  project during the read can make that shown path stale, never the check.
- The branch is taken from `HEAD` as written: whether the branch's ref exists isn't checked, as git doesn't
  for the current branch either.
- A repository config outside the known files-backend shape refuses, though git might read the branch from
  `HEAD` all the same: a format-1 repository with any other extension (`worktreeConfig` included),
  `objectFormat = sha256`, any `[core]` key outside the list (`core.worktree` outside a submodule's folder
  included), a key of `[core]` or `[extensions]` given twice, `[core "x"]`, `[core.x]` or `[extensions "x"]`,
  any include, a byte-order mark or control byte, and any syntax the parser can't classify.
"""

from __future__ import annotations

import errno
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding, violations
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage._gitconfig import files_backend
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import (
    BareGitFolder,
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
_GITDIR_PREFIX = b"gitdir: "
_REF_PREFIX = b"ref:"
_REFS_PREFIX = b"refs/"
# validate_headref (setup.c) reads at most this many bytes of HEAD (`char buffer[256]`, one kept for the NUL).
_HEADREF_WINDOW = 255
_BRANCH_PREFIX = "refs/heads/"
# git's isspace(): the GIT_SPACE entries of ctype.c's sane_ctype, tab, LF, CR and space. No other byte, and no
# Unicode whitespace, is ever trimmed.
_GIT_SPACE = b"\t\n\r "
_LINE_ENDS = b"\n\r"
# parse_loose_ref_contents (refs/files-backend.c): an object ID ends the trimmed HEAD or is followed by a space.
_OBJECT_ID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})(?=[\t\n\r ]|\Z)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# The environment variables that move git's repository, work tree, index, object store or ref backend away from
# what discovery finds (git's environment.h, refs.c); any one present, empty included, refuses the seal.
_GIT_OVERRIDES = (
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_REFERENCE_BACKEND",
)

_GIT_ENTRY = "The .git entry"
_TARGET = "The folder the .git file's gitdir: line names"
_COMMON = "The folder the worktree's commondir file names"
_MALFORMED = "is malformed"
_OVERSIZED = "is larger than its read limit"
_UNREADABLE = "can't be read"
_INCOMPLETE = "is not a complete git folder, as it lacks an objects or refs folder"
_UNSEARCHABLE = "is not a complete git folder, as its objects or refs folder can't be searched"
_NOT_FILES = (
    "doesn't use git's files ref backend, as it holds a reftable entry or a refs/heads that is no folder"
)
_UNCLASSIFIED = (
    "is neither a linked worktree's admin folder nor a plain git folder, as it holds a commondir or gitdir entry "
    "but not both as regular files"
)
_UNRECOGNISED = "is not one git accepts, as it names no refs/ within its first 255 bytes"
_CHANGED = "changed while it was read"
_STRAY = "is in a git folder that is not a linked worktree's admin folder"
_LINKED = "is or passes through a symbolic link, or is not a regular file or folder"
_BARE = "A bare git folder, which git would use as the repository, was found at"
_ENCLOSING = "an enclosing folder"
_OVERRIDDEN = "git environment overrides are set"
_CONFIG = "The repository config"
_CONFIG_SHAPE = "is not a supported shape"
_UNSUPPORTED = (
    "The .git file's gitdir: line names a folder that is neither a linked worktree's admin folder that names "
    "this project back nor a submodule's folder, so the current branch wasn't read and the seal is refused."
)

type _Identity = tuple[int, int]

_WORKTREE = "worktree"
_PLAIN = "plain"
_FILE = "file"
_OTHER = "other"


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
    anchor: ProjectAnchor,
    recorded: str | None,
    *,
    max_git_file_bytes: int = _DEFAULT_LIMIT,
    environ: Mapping[str, str] = os.environ,
) -> MainLineCheck:
    """Whether a seal in the project of `anchor` is on its main line `recorded` (FR-023). `environ` is read
    once, first: any of git's environment overrides present, empty included, refuses the seal."""
    if any(name in environ for name in _GIT_OVERRIDES):
        return MainLineCheck((_overridden(),))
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
    """The `HEAD` of the nearest `.git`, or None outside git; a refusal for anything git can't be read from,
    and for a bare git folder on the climb."""
    try:
        entry = anchor.find_git()
    except OSError as error:
        raise _Refused(_unreadable(_GIT_ENTRY, _UNREADABLE, error)) from None
    if entry is None:
        return None
    if isinstance(entry, BareGitFolder):
        raise _Refused(_bare(entry))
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
    with opened:
        _check_ordinary(opened, _GIT_ENTRY, in_project=in_project)
        with opened.root(in_project=in_project) as root:
            _check_config(root, limit)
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
        data = _bounded(git_file.fd, limit, _GIT_ENTRY, in_project=in_project)
    finally:
        git_file.close()
    pointer = _gitdir_pointer(data, in_project=in_project)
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
    """A refusal unless `target` is a linked worktree's admin folder naming this `.git` file back, or a
    submodule's folder in a repository above the `.git` file (FR-023). The layout is classified first, from the
    target's own entries (`_target_kind`), before anything in it is opened, and the default is refusal: a
    worktree's admin folder has both pointers checked; a plain folder must be a submodule's folder and an
    ordinary git folder, else it is unsupported; anything else is unreadable."""
    kind = _target_kind(target)
    if kind == _WORKTREE:
        _check_worktree(pointed, target, root, limit)
    elif kind == _PLAIN and _is_submodule(pointed.holder, target):
        _check_ordinary(target, _TARGET)
        _check_config(root, limit, submodule=True)
    elif kind == _PLAIN:
        raise _Refused(_unsupported(pointed, target))
    else:
        raise _Refused(_unreadable(_TARGET, _UNCLASSIFIED))


def _target_kind(target: GitChain) -> str | None:
    """The layout of `target` by a no-follow `stat` of its `commondir` and `gitdir`: `_WORKTREE` when both are
    regular files, whatever its path, a submodule's worktree included; `_PLAIN` when both are absent, so a
    submodule whose path ends in `worktrees/<name>` is plain; None, unclassified, for anything else."""
    kinds = (_kind(target, "commondir", _TARGET), _kind(target, "gitdir", _TARGET))
    if kinds == (_FILE, _FILE):
        return _WORKTREE
    if kinds == (None, None):
        return _PLAIN
    return None


def _kind(chain: GitChain, name: str, what: str) -> str | None:
    """`_FILE` for a regular file `name` in the last folder of `chain`, None when it is absent, and `_OTHER` for
    any other entry, a link or a folder included."""
    found = _entry(chain, name, what)
    if found is None:
        return None
    return _FILE if stat.S_ISREG(found.st_mode) else _OTHER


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
    """A refusal unless `target` is `<common>/worktrees/<name>/`, its `gitdir` back-reference names this `.git`
    file, and its `commondir` leads to the held `<common>`, which carries git's signature (`objects/`, `refs/`)
    for the worktree."""
    if len(target.names) < 2 or target.names[-2] != "worktrees":
        raise _Refused(_unsupported(pointed, target))
    back = _git_file("gitdir")
    if _named_back(target, _back_reference(_read(root, "gitdir", limit)), back) != pointed.git_file:
        raise _Refused(_unsupported(pointed, target))
    common = _git_file("commondir")
    with _walk(target, _common_dir(_read(root, "commondir", limit)), common) as led:
        if _held_identity(led, common) != _held_identity(target, common, len(target.names) - 2):
            raise _Refused(_unsupported(pointed, target))
        _check_signature(led, _COMMON)
        with led.root() as common_root:
            _check_config(common_root, limit, submodule=_in_modules(led))


def _in_modules(chain: GitChain) -> bool:
    """Whether the last folder of `chain`, walked with no link followed, lies below a `.git/modules/` folder,
    where git keeps a submodule's folder."""
    names = chain.names
    return any(names[index : index + 2] == [".git", "modules"] for index in range(len(names) - 2))


def _check_config(root: SafeRoot, limit: int, *, submodule: bool = False) -> None:
    """A refusal unless the common git folder's `config`, read as `HEAD` is (`_read`: a held, no-follow handle,
    `fstat` size first, then a bounded read), has a known files-backend shape (`_gitconfig.files_backend`,
    lead ruling 2026-12-04, bhn-ji8c r5). No include is followed. `submodule` allows `core.worktree`, which git
    writes in a submodule's folder. A missing, linked, irregular, oversized or unreadable config refuses too."""
    if not files_backend(_read(root, "config", limit), submodule=submodule):
        raise _Refused(_unreadable(_CONFIG, _CONFIG_SHAPE))


def _check_ordinary(chain: GitChain, what: str, *, in_project: bool = False) -> None:
    """A refusal unless the last folder of `chain` is an ordinary git folder: it holds no `commondir`, which
    only a linked worktree's admin folder may hold (git honours one in any git folder, `get_common_dir_noenv` in
    setup.c), and it carries git's signature. Metadata only: nothing in it is opened here."""
    if _holds(chain, "commondir", what, in_project=in_project):
        raise _Refused(_unreadable(_git_file("commondir"), _STRAY, in_project=in_project))
    _check_signature(chain, what, in_project=in_project)


def _check_signature(chain: GitChain, what: str, *, in_project: bool = False) -> None:
    """A refusal unless the last folder of `chain`, a common git folder, has the positive shape: git's files ref
    backend (`_check_files_backend`) and the part of git's repository signature that lives in the common folder
    (setup.c, `is_git_directory`), the folders `objects` and `refs`, each by a no-follow `stat` and each one this
    process may search (`access(..., X_OK)`, as git checks it). The rest of the signature, `HEAD`, is checked
    when `HEAD` is read. A folder without them is one git rejects, so the seal is refused, and the search for a
    `.git` never goes on above it. Metadata only: nothing in it is opened as a file."""
    if _holds(chain, "reftable", what, in_project=in_project):
        raise _Refused(_unreadable(what, _NOT_FILES, in_project=in_project))
    _signature_folder(chain, "objects", what, in_project=in_project)
    refs = _signature_folder(chain, "refs", what, in_project=in_project)
    _check_files_backend(chain, refs, what, in_project=in_project)


def _signature_folder(chain: GitChain, name: str, what: str, *, in_project: bool) -> os.stat_result:
    """The no-follow `stat` of the signature folder `name` in the last folder of `chain`; a refusal unless it is
    a folder this process may search."""
    found = _entry(chain, name, what, in_project=in_project)
    if found is None or not stat.S_ISDIR(found.st_mode):
        raise _Refused(_unreadable(what, _INCOMPLETE, in_project=in_project))
    # is_git_directory (setup.c): access("<common>/objects", X_OK) and access("<common>/refs", X_OK).
    if not os.access(name, os.X_OK, dir_fd=chain.fd, follow_symlinks=False):
        raise _Refused(_unreadable(what, _UNSEARCHABLE, in_project=in_project))
    return found


def _check_files_backend(chain: GitChain, refs: os.stat_result, what: str, *, in_project: bool) -> None:
    """A refusal unless the common folder's `refs/heads` is a folder, by a no-follow `stat` in `refs`, held
    and checked to be the `refs` that was `stat`ed. git's reftable backend writes `refs/heads` as a file and a
    `reftable` folder (refs/reftable-backend.c), which `_check_signature` refuses first; the config's
    `extensions.refStorage` is checked by `_check_config`."""
    with _walk(chain, "refs", what) as held:
        if _held_identity(held, what) != _identity(refs):
            raise _Refused(_unreadable(what, _CHANGED, in_project=in_project))
        heads = _entry(held, "heads", what, in_project=in_project)
    if heads is None or not stat.S_ISDIR(heads.st_mode):
        raise _Refused(_unreadable(what, _NOT_FILES, in_project=in_project))


def _entry(chain: GitChain, name: str, what: str, *, in_project: bool = False) -> os.stat_result | None:
    """The no-follow `stat` of `name` in the last folder of `chain`, None when it is absent."""
    try:
        return chain.entry(name)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error, in_project=in_project)) from None


def _holds(chain: GitChain, name: str, what: str, *, in_project: bool = False) -> bool:
    return _entry(chain, name, what, in_project=in_project) is not None


def _named_back(target: GitChain, pointer: str, what: str) -> _Identity | None:
    """The device and inode of the regular file the back-reference `pointer` names, walked from `target`; None
    when it names no regular file."""
    folder, _, name = pointer.rpartition("/")
    if name in ("", ".", ".."):
        return None
    with _walk(target, folder or ("/" if pointer.startswith("/") else "."), what) as named:
        found = _entry(named, name, what)
    return _identity(found) if found is not None and stat.S_ISREG(found.st_mode) else None


def _held_identity(chain: GitChain, what: str, index: int = -1) -> _Identity:
    try:
        return chain.identity(index)
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error)) from None


def _head(root: SafeRoot, limit: int) -> _Head:
    """The branch the root's `HEAD` names, or a detached `HEAD`, framed as git frames a loose ref:
    `read_ref_internal` (refs/files-backend.c) trims the bytes with `strbuf_rtrim` (git's ASCII spaces only),
    then `parse_loose_ref_contents` takes a symbolic ref after `ref:` and any git spaces, else an object ID. A
    symbolic one must also pass git's `validate_headref` (setup.c), which looks for `ref:`, git spaces and `refs/`
    only in the first 255 bytes. The name is then decoded and validated unchanged: one the contract pattern of
    `storage.main_line` refuses, or anything else, is malformed."""
    what = _git_file("HEAD")
    raw = _read(root, "HEAD", limit)
    data = raw.rstrip(_GIT_SPACE)
    if not data.startswith(_REF_PREFIX):
        if _OBJECT_ID.match(data):
            return _Head(None)
        raise _Refused(_unreadable(what, _MALFORMED))
    if not _git_headref(raw):
        raise _Refused(_unreadable(what, _UNRECOGNISED))
    ref = _payload(data[len(_REF_PREFIX) :].lstrip(_GIT_SPACE), what)
    branch = ref.removeprefix(_BRANCH_PREFIX) if ref.startswith(_BRANCH_PREFIX) else ""
    if not branch or violations(_MAIN_LINE, branch):
        raise _Refused(_unreadable(what, _MALFORMED))
    return _Head(branch)


def _git_headref(raw: bytes) -> bool:
    """Whether the symbolic `HEAD` `raw` passes `validate_headref` (setup.c), as `is_git_directory` checks it:
    in the first 255 bytes only, `ref:`, then any git spaces, then `refs/`."""
    window = raw[:_HEADREF_WINDOW]
    return window.startswith(_REF_PREFIX) and window[len(_REF_PREFIX) :].lstrip(_GIT_SPACE).startswith(
        _REFS_PREFIX
    )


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
    """The bytes of the regular file open at `fd`. One whose size, by `fstat` on the held handle, is over
    `limit` is refused before a byte is read; one that grows past `limit` after that is refused once `limit + 1`
    bytes are read."""
    try:
        oversized = os.fstat(fd).st_size > limit
    except OSError as error:
        raise _Refused(_unreadable(what, _UNREADABLE, error, in_project=in_project)) from None
    if oversized:
        raise _Refused(_unreadable(what, _OVERSIZED, in_project=in_project))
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


def _gitdir_pointer(data: bytes, *, in_project: bool) -> str:
    """The path a `.git` file names, framed as git's `read_gitfile_raw` (setup.c, called by
    `read_gitfile_gently`) frames it: the bytes start with `gitdir: `, and only trailing LF and CR bytes are
    dropped, so a trailing space belongs to the path. The path is walked as written, never normalised."""
    if not data.startswith(_GITDIR_PREFIX):
        raise _Refused(_unreadable(_GIT_ENTRY, _MALFORMED, in_project=in_project))
    payload = data.rstrip(_LINE_ENDS)[len(_GITDIR_PREFIX) :]
    return _payload(payload, _GIT_ENTRY, in_project=in_project)


def _common_dir(data: bytes) -> str:
    """The path a worktree's `commondir` names, framed as git's `get_common_dir_noenv` (setup.c) frames it:
    only trailing LF and CR bytes are dropped."""
    return _payload(data.rstrip(_LINE_ENDS), _git_file("commondir"))


def _back_reference(data: bytes) -> str:
    """The path a worktree's `gitdir` back-reference names, framed as git's `get_linked_worktree` (worktree.c)
    frames it: `strbuf_rtrim` drops trailing git spaces (tab, LF, CR, space)."""
    return _payload(data.rstrip(_GIT_SPACE), _git_file("gitdir"))


def _payload(raw: bytes, what: str, *, in_project: bool = False) -> str:
    """The framed bytes `raw`, decoded and kept unchanged: not UTF-8, empty, or holding an ASCII control
    character (0x00 to 0x1F, 0x7F), a second line's newline or a NUL included, they are malformed. Any other
    character, a no-break space or a zero-width joiner say, is kept."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    if not text or _CONTROL.search(text):
        raise _Refused(_unreadable(what, _MALFORMED, in_project=in_project))
    return text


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


def _bare(folder: BareGitFolder) -> Finding:
    """The refusal for a bare git folder on the climb, named relative to the project only when it is the
    project folder."""
    what = "." if folder.in_project else _ENCLOSING
    message = f"{_BARE} {what}, so the current branch is unknown and the seal is refused."
    return _finding(GIT_UNREADABLE, message, **({"path": "."} if folder.in_project else {}))


def _overridden() -> Finding:
    return _finding(
        GIT_UNREADABLE, f"{_OVERRIDDEN}, so the current branch is unknown and the seal is refused."
    )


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
