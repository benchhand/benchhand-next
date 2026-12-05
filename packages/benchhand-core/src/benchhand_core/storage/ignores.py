# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The two managed files of `.benchhand/`: `.gitignore` and `.gitattributes`, rendered from the storage choice,
compared byte for byte and rewritten atomically on a difference, and the check that git will track the record
files they govern (spec 003, FR-015, FR-026 to FR-031, FR-063, FR-071; research R10; plan-review C2; ADR-0023
Decisions 3 and 4).

`render_gitignore` and `render_gitattributes` are pure. `restore_managed_files` writes only through the managed
root of `storage.paths` (`RootName.managed`: the two files and nothing else), reading each file with a no-follow
open and replacing it with that root's atomic replace. A link at `.benchhand`, or at either file, is a
`storage.path_refused` and nothing is written outside the project (FR-063). Each restore is an
`ignores.restored` finding (FR-030). Its result names the files it created, where none was before, and
`remove_created` removes exactly those, for a setup whose check refused.

The rules, relative to `.benchhand/` (a `.gitignore` there governs only paths below it, so the user's top-level
`.gitignore` stays untouched and nothing in `design/` or `releases/` can be ignored, FR-026, FR-031):

- Everything is ignored (`/*`) except the two managed files and `sealed/`. Inside `sealed/` the folders, the
  text (`*.json`, `*.yaml`, `*.csv`, `*.md`) and every file of `sealed/versions/*/record/`, whatever its
  extension, are tracked; the record rule comes last, so a top-level `*.step` rule can't drop a supplier STEP
  from a record snapshot (FR-027, plan-review C2). Objects, staging, the database, `rules/`, `work/`, `logs/`,
  `flow/`, `jobs/` and `migrate-backups/` stay ignored under every choice.
- The generated binaries (FR-032) under `sealed/` follow the storage choice: ignored under `ignored`, tracked
  under `lfs` and `git` (FR-028).
- `sealed/**` is `linguist-generated -diff` and has every checkout conversion of gitattributes(5) switched off
  (`-text -eol -working-tree-encoding -ident -filter`), so no parent rule (an encoding, `ident` or LFS filter)
  changes a hashed byte. The two managed files have the same conversions switched off for themselves, so a
  parent `* text=auto` can't change them either. Under `lfs` the binaries then go through
  `filter=lfs diff=lfs merge=lfs -text`, and a later line takes the record snapshot back out of LFS (FR-029).

What this module does not guard against (single-user threat model, FR-063):

- Another process of this user that edits a managed file between the comparison and the replace has its edit
  replaced; the next restore sees only the managed bytes.
- A managed file the user makes read-only is still replaced: the replace goes through a rename.
- The rules are matched by the user's git, not here. A user rule in a parent `.gitignore` is overridden below
  `.benchhand/` by design (R10); nothing here reads a `.gitignore` outside `.benchhand/`.
- The storage choice is the caller's: this module doesn't read `design/product.yaml`. `None` is the spec
  default for a record with no choice (data-model.md, FR-028); callers must propagate read and validation
  failures and never pass `None` for them.

The managed rules work only where git reads them, and nothing written below `.benchhand/` can outrank some git
sources. `check_tracking` asks git itself, through `storage.git`, which ignore and attribute rules apply to the
record files, in the real working tree with the managed files in place (FR-071; lead ruling 2026-12-04 and its
round-1 rulings H1 and H2, bhn-mol-9jv.8). Setup MUST restore the managed files first, then call it, then write
anything else; every seal MUST call it before it writes anything. Either MUST refuse on any error finding, and
setup then removes the managed files its restore created (`remove_created`). It never re-implements git's
matching or conversion: git matches, converts and decides, and this module only sorts git's answer, using
git's precedence (gitignore(5), gitattributes(5)).

- The managed files must hold their managed content first. A managed file that is absent or differs is an
  error finding and nothing is asked of git: the rest of the check reads git's answer on the premise that the
  managed rules are the ones git applies below `.benchhand/`.
- `ignores.shadowed`, from `git check-ignore --no-index --verbose --non-matching --stdin -z`. Git doesn't read
  `.benchhand/.gitignore` when a rule outside it excludes `.benchhand/` itself (a parent `.gitignore` with
  `.benchhand/`, or `*`), so every sealed file stays ignored. Git reports such a rule for `.benchhand` and
  `.benchhand/` and for every path below. The managed file outranks every other rule for the paths below it, so a
  parent `*.step` is no finding (R10). Any `.gitignore` below `.benchhand/` other than the managed one outranks
  it, and `git ls-files --cached --others` finds each such file wherever it is, whatever it holds.
- `ignores.converted`, decided by observing git, never by predicting it (lead ruling, round-3 re-plan;
  `storage.oracle`). Three checks decide, and `git check-attr` (`text`, `eol`, `crlf`, `working-tree-encoding`,
  `ident`, `filter`) only words their findings, naming each attribute git gives a value:
  - No filter runs. A path whose `filter` is anything but `unspecified` or `unset` in any view is refused and
    no oracle runs on it, save the managed LFS route: under the `lfs` choice, on a path the managed LFS lines
    match by this module's own list (`BINARY_EXTENSIONS`), never by git's answer, with every view giving
    `filter=lfs` and `-text`. A configured filter driver named `unset` or `unspecified`, which `git
    check-attr` can't tell from no filter, is refused, and every oracle call switches off the `lfs`, `unset`
    and `unspecified` drivers.
  - The attribute views agree: the working tree's, the index's and, when `HEAD` exists, the committed tree's,
    the last two read with the managed `.gitattributes` at its managed content, as it will be committed. A
    difference refuses, so a checkout can't apply other rules than the checkin did.
  - The byte oracle keeps the bytes: at checkin `git hash-object --path` equals `git hash-object
    --no-filters`, and at checkout `git cat-file --filters --path` of that blob gives the bytes back. It runs
    on a fixed probe (both line endings, both `$Id$` forms) for every path, and on each existing record file's
    own bytes, read from a descriptor opened without following a link. A record path that holds a link or
    anything but a regular file is refused. The blob is written into a throwaway object folder, never into
    the repository.
  What the managed file switches off can only come back from a source that outranks it:
  `$GIT_DIR/info/attributes`, a macro, or a `.gitattributes` below `.benchhand/` (found as for `.gitignore`).
  `core.autocrlf` and `core.eol` are read with `git config --get`, only to word a line-ending finding.
- `ignores.shadowed` for a repository boundary: a `.git` entry (file or folder) anywhere below `.benchhand/`,
  found by the walk, or a gitlink (mode 160000) at or below it in the index, from `git ls-files
  --format=%(objectmode)`. `git add` would stage a submodule there in place of the record files.
- What is asked: fixed probes in each tracked zone (sealed text of each tracked extension and record snapshot
  files with each FR-032 and text extension, none and a folder), the two managed files, and the real files. With
  `paths=None` (setup) those are every entry below `.benchhand/` that isn't a folder, listed by a walk that opens
  each folder from the one above it without following a link and refuses past `MACHINE_WALK_LIMIT` entries.
  With `paths` (a seal) they are the seal's complete planned file list; `.benchhand/` is still walked, for a
  `.git` entry. Only the managed files and `sealed/` are asked about attributes: the managed `/*` ignores the
  rest of `.benchhand/`, so its attributes never reach a commit. More than `ORACLE_PATH_LIMIT` of them is
  refused.
- A runner failure (git missing, a timeout, too much output, an unexpected exit or an answer that can't be
  read or classified) is an error finding of the stage that asked, never an empty result. So is a match from a
  source this module can't name, and a walk that can't finish. Git exiting with an error on the bytes the
  oracle feeds it is a change of those bytes.

The bounds (ADR-0024). STUB(bhn-mol-9jv.9): spec 009's limit registry has no entry for the walk yet; that task
swaps the constant for its registry entry, as for `storage.git`'s bounds. `storage.oracle` holds
`ORACLE_PATH_LIMIT`.

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| entries below `.benchhand/` the check walks | `MACHINE_WALK_LIMIT` | 100000 | 1000000 |
"""

from __future__ import annotations

import enum
import os
import stat
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries

from benchhand_core.storage.git import GitFailure, GitRunError, run_git
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.oracle import (
    ATTRIBUTES,
    ORACLE_PATH_LIMIT,
    Answers,
    Scratch,
    attribute_views,
    batches,
    decoded,
    fed,
    kept,
    records,
    state_drivers,
)
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot

__all__ = [
    "GITATTRIBUTES",
    "GITIGNORE",
    "IGNORES_CONVERTED",
    "IGNORES_RESTORED",
    "IGNORES_SHADOWED",
    "BINARY_EXTENSIONS",
    "MACHINE_WALK_LIMIT",
    "IgnoresRefused",
    "IgnoresResult",
    "check_tracking",
    "remove_created",
    "render_gitattributes",
    "render_gitignore",
    "restore_managed_files",
]

IGNORES_RESTORED = "ignores.restored"
IGNORES_SHADOWED = "ignores.shadowed"
IGNORES_CONVERTED = "ignores.converted"
GITIGNORE = ".gitignore"
GITATTRIBUTES = ".gitattributes"

# FR-032 names the generated binary outputs; no contract holds the list. It is fixed policy, not a setting.
BINARY_EXTENSIONS = ("step", "stl", "3mf", "glb", "png", "pdf", "svg", "FCStd")
_TEXT_EXTENSIONS = ("json", "yaml", "csv", "md")

# Every conversion git applies at checkout, from gitattributes(5): `text` and `eol` (newlines),
# `working-tree-encoding`, `ident` ($Id$ expansion) and `filter` (clean/smudge, such as LFS). A parent
# `.gitattributes` may set any of them, so each is unset on `sealed/**`.
_NO_CONVERSION = "-text -eol -working-tree-encoding -ident -filter"

_SUBJECT = "managed ignore file"
_MANAGED = "Managed by benchhand: edits are overwritten on the next setup or seal (spec 003, FR-026)."
_RECORD = "/sealed/versions/*/record/**"
_LFS = "filter=lfs diff=lfs merge=lfs -text"
_READ_CHUNK = 65536


@dataclass(frozen=True)
class IgnoresResult:
    """Success: the managed files that were restored, by name, and an `ignores.restored` finding for each.
    `created` are those of them that didn't exist before, for `remove_created`."""

    restored: tuple[str, ...]
    findings: tuple[Finding, ...]
    created: tuple[str, ...] = ()


@dataclass(frozen=True)
class IgnoresRefused:
    """Failure after a partial restore: a managed file was refused (FR-063) once an earlier one was restored.
    `restored` stays restored. `findings` hold every completed `ignores.restored` and the refusal's
    `storage.path_refused` error, so the findings alone show the failure. `created` as for `IgnoresResult`."""

    restored: tuple[str, ...]
    findings: tuple[Finding, ...]
    refusal: PathRefusal
    created: tuple[str, ...] = ()


def _tracked(choice: SealedBinaries | None) -> bool:
    """Whether the generated binaries are tracked: under `lfs` and `git`; an absent choice is `ignored`."""
    return choice in (SealedBinaries.lfs, SealedBinaries.git)


def render_gitignore(choice: SealedBinaries | None = None) -> bytes:
    """The managed `.gitignore` for `choice`, relative to `.benchhand/`. Order matters: the last match wins."""
    lines = [
        f"# {_MANAGED}",
        "/*",
        f"!/{GITIGNORE}",
        f"!/{GITATTRIBUTES}",
        "!/sealed/",
        "/sealed/**",
        "!/sealed/**/",
        *(f"!/sealed/**/*.{extension}" for extension in _TEXT_EXTENSIONS),
    ]
    if _tracked(choice):
        lines.extend(f"!/sealed/**/*.{extension}" for extension in BINARY_EXTENSIONS)
    lines.append(f"!{_RECORD}")  # last: every record snapshot file, whatever its extension (FR-027)
    return ("\n".join(lines) + "\n").encode()


def render_gitattributes(choice: SealedBinaries | None = None) -> bytes:
    """The managed `.gitattributes` for `choice`, relative to `.benchhand/`. Under `lfs` the record snapshot is
    taken back out of LFS by a later line (FR-029)."""
    lines = [
        f"# {_MANAGED}",
        *(f"/{name} {_NO_CONVERSION}" for name in (GITIGNORE, GITATTRIBUTES)),  # the managed files themselves
        f"sealed/** linguist-generated -diff {_NO_CONVERSION}",
    ]
    if choice == SealedBinaries.lfs:
        lines.extend(f"sealed/**/*.{extension} {_LFS}" for extension in BINARY_EXTENSIONS)
        lines.append("sealed/versions/*/record/** -filter !merge -diff -text")
    return ("\n".join(lines) + "\n").encode()


def _read(root: SafeRoot, name: str, limit: int) -> bytes | None | PathRefusal:
    """At most `limit` bytes of the managed file `name`, None when absent; a link is refused."""
    try:
        fd = root.open_file(name)
    except FileNotFoundError:
        return None
    if isinstance(fd, PathRefusal):
        return fd
    chunks: list[bytes] = []
    try:
        size = 0
        while size <= limit and (chunk := os.read(fd, _READ_CHUNK)):
            chunks.append(chunk)
            size += len(chunk)
    finally:
        os.close(fd)
    return b"".join(chunks)


def _restored(name: str) -> Finding:
    return Finding.model_validate(
        {
            "code": IGNORES_RESTORED,
            "severity": Severity.info,
            "subject": _SUBJECT,
            "message": "A managed file differed from its managed content and was restored.",
            "path": f".benchhand/{name}",
        }
    )


class _Restore(enum.Enum):
    unchanged = "unchanged"
    rewritten = "rewritten"
    created = "created"


def _restore_one(root: SafeRoot, name: str, wanted: bytes) -> _Restore | PathRefusal:
    """Whether `name` was rewritten, or created where it was absent; it is left when its bytes are `wanted`."""
    found = _read(root, name, len(wanted))
    if isinstance(found, PathRefusal):
        return found
    if found == wanted:
        return _Restore.unchanged
    refused = root.replace(name, wanted)
    if refused is not None:
        return refused
    return _Restore.created if found is None else _Restore.rewritten


def restore_managed_files(
    anchor: ProjectAnchor, choice: SealedBinaries | None = None
) -> IgnoresResult | IgnoresRefused | PathRefusal:
    """Both managed files brought to the content rendered for `choice`: each is compared byte for byte and, on a
    difference or when absent, replaced atomically. An absent file is made too, and reported (FR-030). A breach
    before anything was restored is returned as its `storage.path_refused`; one after a restore comes back as
    `IgnoresRefused`, whose findings hold the error and the repair that stays. Callers must handle both refusal
    variants: only `IgnoresResult` means both files are managed."""
    root = anchor.root(RootName.managed, create=True)
    if isinstance(root, PathRefusal):
        return root
    wanted = {GITIGNORE: render_gitignore(choice), GITATTRIBUTES: render_gitattributes(choice)}
    restored: list[str] = []
    created: list[str] = []
    refusal: PathRefusal | None = None
    with root:
        for name, data in wanted.items():
            outcome = _restore_one(root, name, data)
            if isinstance(outcome, PathRefusal):
                refusal = outcome
                break
            if outcome is not _Restore.unchanged:
                restored.append(name)
            if outcome is _Restore.created:
                created.append(name)
    if refusal is None:
        return IgnoresResult(tuple(restored), tuple(_restored(name) for name in restored), tuple(created))
    if not restored:
        return refusal
    findings = (*(_restored(name) for name in restored), refusal.finding)
    return IgnoresRefused(tuple(restored), findings, refusal, tuple(created))


def remove_created(
    anchor: ProjectAnchor, restore: IgnoresResult | IgnoresRefused
) -> tuple[str, ...] | PathRefusal:
    """Undo what `restore` made: each managed file it created is removed, and one that existed before it stays as
    restored. Setup calls this when `check_tracking` refuses, so a refused setup leaves no managed file that
    wasn't there (lead ruling H1). Returns the names removed; a file already gone is no error. A breach is its
    `storage.path_refused`, and the files not yet removed stay."""
    if not restore.created:
        return ()
    root = anchor.root(RootName.managed)
    if isinstance(root, PathRefusal):
        return root
    removed: list[str] = []
    with root:
        for name in restore.created:
            try:
                refused = root.remove(name)
            except FileNotFoundError:
                continue
            if refused is not None:
                return refused
            removed.append(name)
    return tuple(removed)


# --- what git would do with the record files (FR-071) ------------------------------------------------------

# STUB(bhn-mol-9jv.9): the entries below `.benchhand/` that setup's check lists before it refuses; default
# 100000, ceiling 1000000. Spec 009's registry has no entry for it yet (ADR-0024), as for `storage.git`'s bounds.
MACHINE_WALK_LIMIT = 100_000

_MACHINE = ".benchhand"
_SEALED = f"{_MACHINE}/sealed/"
_PROBE_VERSION = f"{_SEALED}versions/probe"
# `.benchhand` asks about the folder when it exists; `.benchhand/` also when it doesn't yet (see the docstring).
_FOLDER_PROBES = (_MACHINE, f"{_MACHINE}/")
_MANAGED_PATHS = (f"{_MACHINE}/{GITIGNORE}", f"{_MACHINE}/{GITATTRIBUTES}")
_SEALED_PROBES = (
    *(f"{_PROBE_VERSION}/probe.{extension}" for extension in _TEXT_EXTENSIONS),
    f"{_PROBE_VERSION}/record/probe",
    f"{_PROBE_VERSION}/record/folder/probe",
    *(f"{_PROBE_VERSION}/record/probe.{extension}" for extension in (*_TEXT_EXTENSIONS, *BINARY_EXTENSIONS)),
)
# What `git check-attr` prints for an attribute that changes nothing: no value, or switched off. It prints the
# same for the string values `unset` and `unspecified`, so these decide nothing about bytes: the oracle does.
_QUIET = frozenset({"unspecified", "unset"})
_TEXT = ATTRIBUTES.index("text")
_FILTER = ATTRIBUTES.index("filter")
# git-config(1): what changes the line endings of a file whose `text` attribute decides nothing; read only to
# word a finding.
_LINE_ENDINGS = ("core.autocrlf", "core.eol")
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_REPOSITORY = ".git"
_LFS_SUFFIXES = tuple(f".{extension}" for extension in BINARY_EXTENSIONS)
_RULE_FILES = (f":(glob){_MACHINE}/**/{GITIGNORE}", f":(glob){_MACHINE}/**/{GITATTRIBUTES}")
_RENDERINGS = {GITIGNORE: render_gitignore, GITATTRIBUTES: render_gitattributes}
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_TRACKING = "record tracking"
_SHOWN_PATTERN = 200  # characters of a pattern a message shows; the whole rule is still refused
_TOO_MANY = "it holds more entries than the check lists"
_UNOPENED = "a folder in it could not be opened without following a link"


class _Unlisted(Exception):
    """The entries below `.benchhand/` couldn't all be listed; `reason` is fixed text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Source(enum.Enum):
    """Where the rule git reports comes from, as this check sorts it."""

    managed = "the managed .benchhand/.gitignore"
    below = "a .gitignore below .benchhand/"
    parent = "a parent .gitignore"
    exclude = "info/exclude"
    excludes_file = "core.excludesFile"
    unknown = "a source benchhand doesn't recognise"


_ATTRIBUTE_SOURCES = "info/attributes, core.attributesFile or the system attributes file"
_BELOW_IGNORE = "A .gitignore below .benchhand/ outranks the managed one, so it may ignore record files."
_BELOW_ATTRIBUTES = (
    "A .gitattributes below .benchhand/ outranks the managed one, so it may convert record files."
)
_RULE_FILE_ACTION = (
    "Remove it: only the managed files may hold git rules below .benchhand/ (FR-026). "
    "`git ls-files --cached --others '.benchhand/**/.git*'` lists them."
)


def _escaped(text: str) -> str:
    """`text` with each control, format or separator character and each surrogate as `%XX` escapes (FR-065)."""
    return "".join(
        "".join(f"%{byte:02X}" for byte in char.encode("utf-8", "surrogatepass"))
        if char == "%" or unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp")
        else char
        for char in text
    )


def _finding(code: str, message: str, action: str) -> Finding:
    return Finding.model_validate(
        {"code": code, "severity": Severity.error, "subject": _TRACKING, "message": message, "action": action}
    )


def _shadowed(source: _Source, pattern: str) -> Finding:
    shown = _escaped(pattern[:_SHOWN_PATTERN])
    return _finding(
        IGNORES_SHADOWED,
        f"A git ignore rule in {source.value}, `{shown}`, would ignore record files the version must track.",
        "Narrow or remove that rule so git reads .benchhand/.gitignore, then try again.",
    )


def _converted(attribute: str) -> Finding:
    return _finding(
        IGNORES_CONVERTED,
        f"A git attribute in {_ATTRIBUTE_SOURCES}, `{attribute}`, would convert a record file at checkin or "
        "checkout.",
        "Remove that attribute for .benchhand/sealed/, then try again.",
    )


def _unanswered(code: str, reason: GitFailure) -> Finding:
    return _finding(
        code,
        f"Git couldn't say which rules apply to the record files: {reason.value}. Nothing may be tracked until it can.",
        "Check that git runs in this project, then try again.",
    )


def _unlisted(reason: str) -> Finding:
    return _finding(
        IGNORES_SHADOWED,
        f"The files below .benchhand/ couldn't be listed: {reason}. Nothing may be tracked until they can.",
        "Make sure .benchhand/ and each folder in it is a real folder, not a link, then try again.",
    )


def _not_managed(name: str) -> Finding:
    return _finding(
        IGNORES_SHADOWED if name == GITIGNORE else IGNORES_CONVERTED,
        f"The managed .benchhand/{name} doesn't hold its managed content, so git's rules for the record files "
        "can't be judged.",
        "Run setup, which restores the managed files before it checks, then try again.",
    )


_LINE_ENDING_ACTION = "Remove core.autocrlf and core.eol from this repository's git configuration and from yours, then try again."
# What git does with a path whose `text` is unspecified: converts it by core.autocrlf and core.eol. A path whose
# `text` is unset (the managed `-text`) isn't converted, whatever those hold (lead ruling, 2026-12-04).
_LINE_ENDINGS_FINDING = _finding(
    IGNORES_CONVERTED,
    "Git's core.autocrlf or core.eol is set, and a rule outside the managed files leaves `text` unspecified "
    "on a record file, so git would change its line endings.",
    _LINE_ENDING_ACTION,
)
_CHANGED = _finding(
    IGNORES_CONVERTED,
    "Git would change a record file's bytes at checkin or checkout, by a rule or setting outside the managed "
    "files.",
    "Remove the git attributes and settings that convert files below .benchhand/sealed/, then try again.",
)
_DIVERGENT = _finding(
    IGNORES_CONVERTED,
    "The git attributes of a record file differ between the working tree, the index and the last commit, so a "
    "checkout could change bytes that checkin kept.",
    "Commit or undo the changes to .gitattributes files and their macros, then try again.",
)
_STATE_DRIVER = _finding(
    IGNORES_CONVERTED,
    "A git filter driver named `unset` or `unspecified` is configured, so git can't tell a record file's filter "
    "from none.",
    "Remove the filter.unset or filter.unspecified settings from your git configuration, then try again.",
)
_TOO_MANY_PATHS = _finding(
    IGNORES_CONVERTED,
    "The record holds more files than the check compares byte for byte. Nothing may be tracked until it can.",
    "Seal fewer files in one version, then try again.",
)
_NOT_A_FILE = _finding(
    IGNORES_CONVERTED,
    "A record file is a link or not a regular file, so git wouldn't store its bytes.",
    "Replace it with a regular file, then try again.",
)
_BOUNDARY = _finding(
    IGNORES_SHADOWED,
    "A git repository boundary below .benchhand/, a .git entry or a submodule in the index, would keep record "
    "files out of this repository's commits.",
    "Remove the nested repository or the submodule from .benchhand/, then try again.",
)


def _prefix(root: Path) -> str:
    """The project's folder relative to the top of its repository, `""` or ending in `/`, as git names it."""
    output = decoded(run_git(root, ["rev-parse", "--show-prefix"]))
    prefix = output.removesuffix("\n")
    if output == prefix or (prefix and not prefix.endswith("/")):
        raise GitRunError(GitFailure.unreadable)
    return prefix


def _source(source: str, prefix: str) -> _Source | None:
    """Who wrote the rule: per-folder files are named from the repository's top, other files by their own path."""
    if not source:
        return None
    if source.endswith("info/exclude"):
        return _Source.exclude
    if source.startswith("/"):
        return _Source.excludes_file
    if source == f"{prefix}{_MACHINE}/{GITIGNORE}":
        return _Source.managed
    if source.startswith(f"{prefix}{_MACHINE}/"):
        return _Source.below
    if source == GITIGNORE or source.endswith(f"/{GITIGNORE}"):
        return _Source.parent
    return _Source.unknown


def _shadows(source: _Source | None, pattern: str, folder: bool) -> bool:
    """Whether a match hides a tracked path whatever the managed `.gitignore` says. Only a rule that excludes
    `.benchhand` itself does; the managed file outranks the rest for paths below it, and `_rule_files` reports
    a `.gitignore` below it."""
    if source is _Source.unknown:
        return True
    if source in (None, _Source.managed, _Source.below) or pattern.startswith("!"):
        return False
    return folder


def _shadowing(root: Path, prefix: str, paths: tuple[str, ...]) -> list[Finding]:
    args = ["check-ignore", "--no-index", "--verbose", "--non-matching", "--stdin", "-z"]
    findings: list[Finding] = []
    for batch in batches(paths):
        output = run_git(root, args, stdin=fed(batch), accept=(0, 1))
        for path, (source, _line, pattern, echoed) in zip(batch, records(output, 4, len(batch)), strict=True):
            if echoed != path:
                raise GitRunError(GitFailure.unreadable)
            kind = _source(source, prefix)
            if _shadows(kind, pattern, path in _FOLDER_PROBES):
                findings.append(_shadowed(kind or _Source.unknown, pattern))
    return findings


def _rule_files(root: Path, listed: tuple[str, ...]) -> list[Finding]:
    """A finding for each kind of git rule file below `.benchhand/` other than the two managed files, on disk,
    in the index or among `listed`: each outranks the managed file of its kind wherever it is."""
    output = run_git(root, ["ls-files", "-z", "--cached", "--others", "--", *_RULE_FILES])
    found = {decoded(name) for name in output.split(b"\0") if name}.union(listed) - set(_MANAGED_PATHS)
    findings: list[Finding] = []
    if any(name.endswith(f"/{GITIGNORE}") for name in found):
        findings.append(_finding(IGNORES_SHADOWED, _BELOW_IGNORE, _RULE_FILE_ACTION))
    if any(name.endswith(f"/{GITATTRIBUTES}") for name in found):
        findings.append(_finding(IGNORES_CONVERTED, _BELOW_ATTRIBUTES, _RULE_FILE_ACTION))
    return findings


def _configured(root: Path, key: str) -> bool:
    """Whether git's effective configuration sets `key`, to any value: `git config --get` exits 1 when not."""
    output = run_git(root, ["config", "-z", "--get", key], accept=(0, 1))
    if output and (not output.endswith(b"\0") or output.count(b"\0") != 1):
        raise GitRunError(GitFailure.unreadable)
    return bool(output)


def _routed_to_lfs(path: str) -> bool:
    """Whether the managed `lfs` attributes route `path` to LFS: a generated binary under `sealed/` that is no
    record snapshot file (FR-029). Matched case for case; git matching another case is a finding."""
    parts = path.split("/")
    record = len(parts) > 5 and parts[2] == "versions" and parts[4] == "record"
    return path.startswith(_SEALED) and not record and parts[-1].endswith(_LFS_SUFFIXES)


def _explained(path: str, values: tuple[str, ...], *, lfs: bool, line_endings: bool) -> list[Finding]:
    """The wording of a refusal on `path`: each attribute git gives a value, save the managed LFS route; a
    line-ending setting; or a plain change. It words a refusal and never decides one."""
    route = lfs and _routed_to_lfs(path)
    named = [
        name
        for name, value in zip(ATTRIBUTES, values, strict=True)
        if value not in _QUIET and not (name == "filter" and route and value == "lfs")
    ]
    if named:
        return [_converted(name) for name in named]
    return [_LINE_ENDINGS_FINDING if line_endings else _CHANGED]


def _filtered(path: str, values: list[tuple[str, ...]], lfs: bool) -> bool:
    """Whether a filter keeps the oracle off `path`: any `filter` but none, in any view, save the managed LFS
    route. That is exempt only under the `lfs` choice, on a path the managed LFS lines match by this module's
    own list (not by git's answer), with every view giving `filter=lfs` and `-text`."""
    if all(view[_FILTER] in _QUIET for view in values):
        return False
    exempt = lfs and _routed_to_lfs(path)
    return not (exempt and all(view[_FILTER] == "lfs" and view[_TEXT] == "unset" for view in values))


class _NotAFile(Exception):
    """A record path holds a link, a folder or another entry that isn't a regular file."""


def _regular(fd: int) -> int:
    try:
        regular = stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        regular = False
    if not regular:
        os.close(fd)
        raise _NotAFile
    return fd


def _opened(root: Path, path: str) -> int | None:
    """The record file at `path`, opened from `.benchhand` down without following a link; None when absent."""
    parts = tuple(path.split("/"))
    try:
        top = os.open(root / parts[0], _FOLDER_FLAGS)
    except FileNotFoundError:
        return None
    except OSError:
        raise _NotAFile from None
    try:
        folder = _open_folder(top, parts[1:-1])
        try:
            fd = os.open(parts[-1], _FILE_FLAGS, dir_fd=folder)
        finally:
            os.close(folder)
    except FileNotFoundError:
        return None
    except OSError:
        raise _NotAFile from None
    finally:
        os.close(top)
    return _regular(fd)


@dataclass(frozen=True)
class _Oracle:
    root: Path
    prefix: str
    lfs: bool
    line_endings: bool
    scratch: Scratch

    def judged(self, path: str, values: list[tuple[str, ...]]) -> list[Finding]:
        """The findings for `path`: none when git keeps `PROBE` and the file's own bytes both ways."""
        wording = {"lfs": self.lfs, "line_endings": self.line_endings}
        if _filtered(path, values, self.lfs):
            return _explained(path, values[0], **wording)  # no oracle: it would run the filter
        try:
            fd = _opened(self.root, path)
        except _NotAFile:
            return [_NOT_A_FILE]
        try:
            same = kept(self.root, self.prefix, path, None, self.scratch) and (
                fd is None or kept(self.root, self.prefix, path, fd, self.scratch)
            )
        finally:
            if fd is not None:
                os.close(fd)
        return [] if same else _explained(path, values[0], **wording)


def _conversions(root: Path, prefix: str, paths: tuple[str, ...], lfs: bool, managed: bytes) -> list[Finding]:
    if len(paths) > ORACLE_PATH_LIMIT:
        return [_TOO_MANY_PATHS]
    if state_drivers(root):
        return [_STATE_DRIVER]
    line_endings = any(_configured(root, key) for key in _LINE_ENDINGS)
    with Scratch() as scratch:
        views: list[Answers] = attribute_views(root, prefix, paths, managed, scratch)
        findings = [_DIVERGENT] if any(view != views[0] for view in views[1:]) else []
        oracle = _Oracle(root, prefix, lfs, line_endings, scratch)
        for path in paths:
            findings += oracle.judged(path, [view[path] for view in views])
    return findings


def _boundaries(root: Path, nested: bool) -> list[Finding]:
    """A finding when the walk found a `.git` below `.benchhand/` (`nested`), or the index holds a gitlink
    (mode 160000) at or below it: `git add` would stage a submodule there instead of the files."""
    output = run_git(root, ["ls-files", "-z", "--format=%(objectmode)", "--", f":(literal){_MACHINE}"])
    modes = output.split(b"\0")
    if modes.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    return [_BOUNDARY] if nested or b"160000" in modes else []


def _checked(paths: Sequence[str]) -> tuple[str, ...]:
    """The seal's planned files, each a project path below `.benchhand/sealed/`."""
    chosen = tuple(paths)
    for path in chosen:
        parts = path.split("/")
        if not path.startswith(_SEALED) or "\0" in path or any(part in ("", ".", "..") for part in parts):
            raise ValueError("a record file must be a project path below .benchhand/sealed/")
    return chosen


def _open_folder(top: int, parts: tuple[str, ...]) -> int:
    """The folder at `parts` below `top`, each part opened from the one above it without following a link."""
    fd = os.dup(top)
    for part in parts:
        try:
            child = os.open(part, _FOLDER_FLAGS, dir_fd=fd)
        finally:
            os.close(fd)
        fd = child
    return fd


def _entries(top: int, parts: tuple[str, ...]) -> Iterator[tuple[str, bool]]:
    """Each entry of the folder at `parts` below `top`, and whether it is a folder; a link never is one."""
    fd = _open_folder(top, parts)
    try:
        with os.scandir(fd) as entries:
            for entry in entries:
                yield entry.name, entry.is_dir(follow_symlinks=False)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class _Walk:
    files: tuple[str, ...]
    nested: bool  # a `.git` entry somewhere below `.benchhand/`


def _walked(root: Path) -> _Walk:
    """Every entry below `.benchhand/` that isn't a folder, as a project path, and whether a `.git` entry is
    among them (not walked into). No link is followed, and more than `MACHINE_WALK_LIMIT` entries, or a folder
    that can't be opened that way, is `_Unlisted`."""
    try:
        top = os.open(root / _MACHINE, _FOLDER_FLAGS)
    except FileNotFoundError:
        return _Walk((), nested=False)
    except OSError:
        raise _Unlisted(_UNOPENED) from None
    files: list[str] = []
    pending: list[tuple[str, ...]] = [()]
    count = 0
    nested = False
    try:
        while pending:
            parts = pending.pop()
            for name, folder in _entries(top, parts):
                count += 1
                if count > MACHINE_WALK_LIMIT:
                    raise _Unlisted(_TOO_MANY)
                if name == _REPOSITORY:
                    nested = True
                elif folder:
                    pending.append((*parts, name))
                else:
                    files.append("/".join((_MACHINE, *parts, name)))
    except OSError:
        raise _Unlisted(_UNOPENED) from None
    finally:
        os.close(top)
    return _Walk(tuple(files), nested)


def _read_managed(root: SafeRoot) -> dict[str, bytes | None] | PathRefusal:
    found: dict[str, bytes | None] = {}
    for name, render in _RENDERINGS.items():
        try:
            data = _read(root, name, max(len(render(choice)) for choice in SealedBinaries))
        except OSError:
            data = None
        if isinstance(data, PathRefusal):
            return data
        found[name] = data
    return found


def _managed_contents(project: ProjectLayout) -> dict[str, bytes | None] | PathRefusal:
    """The bytes of each managed file, None for one that can't be read; a link is refused."""
    absent: dict[str, bytes | None] = dict.fromkeys(_RENDERINGS)
    try:
        anchor = ProjectAnchor.open(project)
    except OSError:
        return absent
    with anchor:
        try:
            root = anchor.root(RootName.managed)
        except OSError:
            return absent
        if isinstance(root, PathRefusal):
            return root
        with root:
            return _read_managed(root)


def _in_place(project: ProjectLayout) -> tuple[list[Finding], bool, bytes]:
    """A finding for each managed file that doesn't hold managed content, whether the managed attributes
    record the `lfs` choice (and so route the generated binaries to LFS), and the managed attributes' bytes."""
    contents = _managed_contents(project)
    if isinstance(contents, PathRefusal):
        return [contents.finding], False, b""
    findings = [
        _not_managed(name)
        for name, render in _RENDERINGS.items()
        if contents[name] not in {render(choice) for choice in SealedBinaries}
    ]
    attributes = contents[GITATTRIBUTES] or b""
    return findings, attributes == render_gitattributes(SealedBinaries.lfs), attributes


def check_tracking(project: ProjectLayout, paths: Sequence[str] | None = None) -> tuple[Finding, ...]:
    """The error findings that keep the record files from reaching git byte for byte: `ignores.shadowed` for a
    rule that would ignore one, `ignores.converted` for an attribute or setting that would convert one
    (FR-071). Empty means git will track every record file as written.

    Git is asked about the real working tree with the managed files in place, so the caller restores them
    first: one that doesn't hold managed content is a finding, and git isn't asked. Setup's order is: restore
    the managed files (`restore_managed_files`, inside `.benchhand/` only and idempotent), call this with
    `paths=None`, and only then write anything else. On any finding setup refuses, and removes the managed files
    its restore created with `remove_created`; the ones that existed stay. With `paths=None` every entry below
    `.benchhand/` is asked about; a seal passes `paths`, its complete planned file list below
    `.benchhand/sealed/`, before it writes anything, and refuses on any finding. The fixed probes and the managed
    files are asked about either way, and `.benchhand/` is walked either way for a nested repository."""
    planned = None if paths is None else _checked(paths)
    findings, lfs, managed = _in_place(project)
    if findings:
        return tuple(findings)
    root = project.root
    stage = IGNORES_SHADOWED
    try:
        walk = _walked(root)
        real = walk.files if planned is None else planned
        tracked = (*_MANAGED_PATHS, *_SEALED_PROBES)
        prefix = _prefix(root)
        findings += _boundaries(root, walk.nested)
        findings += _shadowing(root, prefix, tuple(dict.fromkeys((*_FOLDER_PROBES, *tracked, *real))))
        findings += _rule_files(root, real)
        stage = IGNORES_CONVERTED
        sealed = (path for path in real if path.startswith(_SEALED))
        findings += _conversions(root, prefix, tuple(dict.fromkeys((*tracked, *sealed))), lfs, managed)
    except _Unlisted as error:
        findings.append(_unlisted(error.reason))
    except GitRunError as error:
        findings.append(_unanswered(stage, error.reason))
    unique = {(finding.code, finding.message): finding for finding in findings}
    return tuple(unique.values())
