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
  it, and the index (in any case) and the walk find each such file wherever it is, whatever it holds, under
  any spelling whose alias key (`storage.aliases`) is its name's. A path that
  must be tracked (a seal's planned file, a probe, a managed file) that any rule ignores, the managed file's
  own rules included, is refused: git would leave it out (lead ruling 3, round 4). Setup's other paths keep the
  managed file's intentional exclusions (see `check_tracking`).
- Before any git call, benchhand's own environment refuses (round 6, `storage.oracle.environment`):
  `GIT_ATTR_SOURCE`, and a relative or empty `HOME` or `XDG_CONFIG_HOME`. The check judges only that environment:
  a shell the user runs later, with other variables, is outside what any check can see.
- Before any repository discovery, `git version` (which reads no repository) refuses a git older than 2.34.2
  (2.35.2 on the 2.35 line), the first releases that enforce `safe.directory` ownership, on the line every
  command the check runs is proven against (bhn-gqey.4, ruling 6 and final round F2); an answer the check can't
  parse as `major.minor.patch` refuses too.
- Before any git command that can read an object, a repository that could fetch one, or replace one, refuses
  (lead ruling 2, round 5; round 6, finding 2; `storage.repository`): under a git older than 2.45, which has no
  `GIT_NO_LAZY_FETCH`, a partial clone or a promisor remote (`extensions.partialClone`, any
  `remote.<name>.promisor` or `remote.<name>.partialCloneFilter`, an `objects/info/promisor` or a `*.promisor`
  pack; ruling 9); or any replace ref, replace setting or variable, or ref storage the check can't read
  (`storage.repository.replaced`). A shallow clone, and a partial clone under git 2.45 and later, are judged like
  any other (ruling 8): an object the check must read that git can't is `oracle.MissingObject`, a fixed finding.
  Each is read from the configuration, the environment or the file system alone, and every plain file through
  `storage.plain` (bhn-gqey.2, invariant 3): a FIFO, a link, another kind of entry or one past `PLAIN_FILE_LIMIT`
  refuses.
- The real index is read once, as a file, by `storage.index` (bhn-gqey.4): no git command of the check reads it,
  so none can refresh, rewrite or follow it, run its fsmonitor or hash a racily clean file through a filter.
  An index git can't read refuses with a fix of its own; so does a split index (its `link` extension; ruling
  2), whose shared part is never opened. Leftover `sharedindex.*` files are never read.
- `ignores.shadowed` when the tree git stages from isn't proven to be the project folder (bhn-gqey.2, invariant
  1; `storage.repository.repository`): a `core.bare` that isn't false, a relative or empty `core.worktree`, or a
  top of the working tree plus prefix, or a `core.worktree`, whose folder isn't the project's own by `st_dev`
  and `st_ino`. `git add` would otherwise stage another folder's bytes at the record paths.
- `ignores.shadowed` for an index entry below `.benchhand/` (in any case) marked assume-unchanged or
  skip-worktree, or a `core.ignoreStat` that isn't false in any configuration file (round 6, finding 5): `git add`
  could then keep the index's old bytes in place of a record file's. A sparse checkout is judged per path (ruling
  7): a skip-worktree entry refuses only where the check needs the path. A sparse index is judged per path too
  (final round, P2-3; `index.sparse` no longer refuses by itself): it refuses only when `.benchhand`, a managed
  file, a probe or a planned path lies under one of its sparse-directory entries.
  `core.fsmonitor` no longer refuses (ruling 4): the runner passes `core.fsmonitor=false` to every command.
- `ignores.shadowed` when a judged tracked file below `.benchhand/` has an index blob that isn't the clean side of
  its bytes on disk, what `git add` would store: the oracle's path-aware checkin blob, proven equal to the
  unconverted one (any path where they differ is refused as converted first), or for the managed LFS route the
  one canonical LFS pointer to them (bhn-gqey.2, invariant 2; bhn-gqey.4, final round F1). The comparison runs
  whatever the stat data, the racy-git state or an fsmonitor-valid bit say: `git add` trusts
  `CE_FSMONITOR_VALID` before it compares stat data (diff-lib.c, git 2.50.1 l.226-242), so a hook that calls a
  changed file clean keeps the index's bytes. A record file edited and not yet added therefore refuses until it
  is added. `feature.manyFiles` and `core.untrackedCache`
  no longer refuse (ruling 3): the version 4 index and the untracked cache they write are read as any other.
- Once any of the checks above refuses, no attribute view is written (bhn-gqey.2, invariant 4); every copy of a
  `.gitattributes` any view writes is charged to the oracle's budget before it is written.
- `ignores.converted`, decided by observing git, never by predicting it (lead rulings, round-3 re-plan, rounds
  4 to 6; `storage.oracle`). Each attribute view (checkin; the checkout of the index and of `HEAD`, each read
  as git reads it; a fresh checkout of `HEAD`; and the prospective index and `HEAD` with the managed file) is
  judged on its own, in isolation, with the user's conversion settings passed in. Attributes come first, from
  `git check-attr` in each view (`text`, `eol`, `crlf`, `working-tree-encoding`, `ident`, `filter`), which runs
  no driver. Each finding names the source whose line git's lookup picked for the
  attribute in the view that gave it (`storage.oracle.origins`; bhn-gqey.2, invariant 5):
  - No configured code runs. A path whose `filter` is anything but `unspecified` or `unset` in any view names a
    driver git would run, so it is refused and no oracle runs on any path, save the managed LFS route. A
    configured filter driver named `unset` or `unspecified`, which `git check-attr` can't tell from none, is
    refused. `diff` and `merge` are never asked (bhn-gqey.4, ruling 1): no command of the check runs a diff or
    merge driver, and neither changes the bytes `git add` stores. So no driver setting (`filter.<x>.process`,
    `clean`, `smudge`, `diff.<x>.textconv`, `merge.<x>.driver`) can run in the check.
  - The managed LFS route: under the `lfs` choice, and only when every view holds the managed LFS attributes
    byte for byte (lead ruling 4, round 5), a path the managed LFS lines match by this module's own list
    (`BINARY_EXTENSIONS`), never by git's answer, whose values come from the managed line itself: a route probe
    (`storage.oracle.probed`, each view with the managed file's LFS lines giving every attribute a probe
    value) gives that value back for every attribute in every view, so no rule outranks the line, and every
    view gives `filter=lfs diff=lfs merge=lfs -text` and the `sealed/**` line's `-eol -working-tree-encoding
    -ident`. The same values from any other source, or on any other path, refuse (lead clarification, round
    4). A path on the route never enters the oracle; it must only be a regular file.
  - The byte oracle keeps the bytes in every view that judges the path (lead ruling 1, round 5): at checkin
    `git hash-object -w --path` equals `git hash-object --no-filters`, and at checkout `git cat-file --filters
    --path` of that blob gives the bytes back. It runs on a fixed probe (both line endings, both `$Id$` forms,
    non-ASCII UTF-8) for every path, and on each existing record file's own bytes, read from a descriptor opened
    without following a link. A record path that holds a link or anything but a regular file is refused. The
    blob is written into a throwaway object folder, never into the repository. `check-attr`'s text never decides
    a conversion: it prints `unset` for `-text` and `text=unset` alike. A change only a view other than checkin
    makes is worded as views that differ.
  - A `working-tree-encoding` any view sets refuses unless the oracle ran on the exact bytes git will be given
    (round 6, finding 4): setup's walked files and the managed files. A seal's planned files are judged before
    they are written, and no probe stands in for their bytes.
  What the managed file switches off can only come back from a source that outranks it:
  `$GIT_DIR/info/attributes`, a macro, or a `.gitattributes` below `.benchhand/` (found as for `.gitignore`).
  `core.autocrlf` and `core.eol` are read with the forwarded settings, only to word a line-ending finding. A
  `core.attributesFile` that names a relative path and `attr.tree` (git 2.46 and later read every attribute from
  that tree) refuse, from any configuration file: no view can show what git then reads. A sparse checkout's
  skipped `.gitattributes` refuses per path (ruling 7).
- `ignores.shadowed` for names that alias (lead ruling 3, round 5): two record file names, or a record file and
  an entry the index (in any case) or the disk holds below `.benchhand/sealed/`, that differ but share an alias
  key (`storage.aliases.alias_key`: NFC, then casefold, per component) for some leading run of components. A
  file system that folds case or normalises Unicode keeps one entry for both.
- `ignores.shadowed` for a repository boundary: a name git takes for `.git` (`_dotgit`: any case by the alias
  key, and the NTFS and HFS+ spellings git's reserved-name check refuses) as a component of a planned path or
  as an entry (file or folder) the walk finds anywhere below `.benchhand/`, or a gitlink (mode 160000) at or
  below it, in any case, in the parsed index. `git add` would stage a submodule there in place
  of the record files, or refuse the path (lead ruling 4, round 4).
- What is asked: fixed probes in each tracked zone (sealed text of each tracked extension and record snapshot
  files with each FR-032 and text extension, none and a folder), the two managed files, and the real files. With
  `paths=None` (setup) those are every entry below `.benchhand/` that isn't a folder, listed by a walk that opens
  each folder from the one above it without following a link and refuses past `MACHINE_WALK_LIMIT` entries.
  With `paths` (a seal) they are the seal's complete planned file list; `.benchhand/` is still walked, for a
  `.git` entry. Only the managed files and `sealed/` are asked about attributes: the managed `/*` ignores the
  rest of `.benchhand/`, so its attributes never reach a commit. More than `ORACLE_PATH_LIMIT` of them is
  refused.
- A runner failure (git missing, a timeout, too much output, an unexpected exit, a repository git refuses as
  another user's, or an answer that can't be read or classified) is an error finding of the stage that asked,
  with a fixed text and fix per cause (bhn-gqey.4, ruling 5), never an empty result. So is a match from a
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
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries

from benchhand_core.storage.aliases import alias_key
from benchhand_core.storage.git import (
    NO_LAZY_FETCH_SINCE,
    GitFailure,
    GitRunError,
    git_supported,
    git_version,
    run_git,
)
from benchhand_core.storage.index import (
    BAD_CHECKSUM,
    BAD_ENTRY,
    BAD_EXTENSION,
    BAD_HEADER,
    UNORDERED,
    Entry,
    Index,
    SplitIndex,
    read_index,
)
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.oracle import (
    ATTRIBUTES,
    ORACLE_PATH_LIMIT,
    Answers,
    Isolation,
    MissingObject,
    Origin,
    Scratch,
    Unconverted,
    Unjudged,
    Unsure,
    View,
    answers,
    attribute_views,
    batches,
    blob_id,
    decoded,
    environment,
    fed,
    isolation,
    kept,
    origins,
    probed,
    records,
    state_drivers,
    unconverted,
)
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.plain import PlainRefused, read_head
from benchhand_core.storage.repository import (
    ForeignTree,
    Repository,
    Unread,
    object_format,
    partial,
    replaced,
    repository,
)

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
    """At most `limit + 1` bytes of the managed file `name`, None when absent: opened through `storage.paths`,
    which refuses a link or anything but a regular file, and read through `storage.plain` (bhn-gqey.4, invariant
    5). One that can't be read is absent: it differs from the managed bytes."""
    try:
        fd = root.open_file(name)
    except FileNotFoundError:
        return None
    if isinstance(fd, PathRefusal):
        return fd
    try:
        return read_head(fd, limit)
    except PlainRefused:
        return None
    finally:
        os.close(fd)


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
# gitattributes(5): the attribute that names a driver git runs at checkin and checkout (`filter`). `diff` and
# `merge` name drivers too, but only `git diff` and a merge run them, and no command of the check does either; nor do
# they change the bytes git stores (bhn-gqey.4, ruling 1), so their values decide nothing here.
_DRIVERS = ("filter",)
_INERT = frozenset({"diff", "merge"})
# The value the route probe gives every attribute on the managed LFS lines (`probed`); no other rule does.
_ROUTE_PROBE = "benchhand-route-probe"
# What every view must give a path on the managed LFS route, once no rule outranks the managed lines: the LFS line's
# values, and the `sealed/**` line's for the rest. `crlf` isn't read under an unset `text` (gitattributes(5)).
_ROUTED = {
    "filter": "lfs",
    "diff": "lfs",
    "merge": "lfs",
    "text": "unset",
    "eol": "unset",
    "working-tree-encoding": "unset",
    "ident": "unset",
}
# HFS+ ignores these code points in a name, so git's `is_hfs_dotgit` skips them (utf8.c, `next_hfs_char`).
_HFS_IGNORED = frozenset(
    chr(point)
    for point in (0x200C, 0x200D, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF)
)
# The spellings git's `is_ntfs_dotgit` takes for `.git`, once trailing dots and spaces are gone, as alias keys.
_NTFS_DOTGIT = (alias_key(".git"), alias_key("git~1"))
# Settings that change the line endings of a file whose `text` attribute decides nothing; only to word a finding.
_LINE_ENDINGS = frozenset({"core.autocrlf", "core.eol"})
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_LFS_SUFFIXES = tuple(f".{extension}" for extension in BINARY_EXTENSIONS)
# The index entries below `.benchhand/`, in any case: on a file system that folds case `.BenchHand/` is the same
# folder. Git's `icase` magic folds ASCII only, and no other character folds to a letter of `.benchhand`.
_INDEXED = f":(icase,literal){_MACHINE}"
_MACHINE_KEY = alias_key(_MACHINE)
_SEALED_KEY = alias_key(f"{_MACHINE}/sealed")
_RULE_FILE_KEYS = {alias_key(GITIGNORE)[0]: GITIGNORE, alias_key(GITATTRIBUTES)[0]: GITATTRIBUTES}
_RENDERINGS = {GITIGNORE: render_gitignore, GITATTRIBUTES: render_gitattributes}
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_TRACKING = "record tracking"
_SHOWN_PATTERN = 200  # characters of a pattern a message shows; the whole rule is still refused
_TOO_MANY = "it holds more entries than the check lists"
_UNOPENED = "a folder in it could not be opened without following a link"
_ENCODING = "working-tree-encoding"
# git-config(1), git 2.34: settings under which git trusts the index over the working tree's files. A repository
# `core.fsmonitor` is no matter: no command of the check reads the real index, and the runner turns it off for the
# empty throwaway one (bhn-gqey.4, ruling 4).
_MASKING = r"^core\.ignorestat$"
_FALSE = frozenset({"false", "no", "off", "0", ""})  # git-config(1): a boolean's false spellings
_REGULAR_MODES = frozenset({0o100644, 0o100755})
_GITLINK = 0o160000
# What git-lfs's `Encoded()` writes for a pointer (lfs/pointer.go; the spec's "exactly one valid encoding").
_POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:{sha256}\nsize {size}\n"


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


def _converted(attribute: str, origin: Origin) -> Finding:
    return _finding(
        IGNORES_CONVERTED,
        f"A git attribute in {origin.value}, `{attribute}`, would convert a record file at checkin or checkout.",
        "Remove that attribute for .benchhand/sealed/, then try again.",
    )


def _driver(attribute: str, origin: Origin) -> Finding:
    return _finding(
        IGNORES_CONVERTED,
        f"A git attribute in {origin.value}, `{attribute}`, names a driver git would run on a record file.",
        "Remove that attribute for the files below .benchhand/, then try again.",
    )


def _unanswered(code: str, reason: GitFailure) -> Finding:
    """The finding for a git call that gave no answer, one fixed text and action for each cause (bhn-gqey.4,
    ruling 5)."""
    message, action = _UNANSWERED[reason]
    return _finding(code, f"{message} Nothing may be tracked until it does.", action)


_UNANSWERED = {
    GitFailure.unavailable: (
        "Git couldn't be started: no `git` program was found on PATH, or it couldn't run.",
        "Install git 2.34.2 or later (2.35.2 or later on the 2.35 line) and put it on PATH, then try again.",
    ),
    GitFailure.no_input: (
        "The check couldn't prepare git's input in the temporary folder.",
        "Free space in the temporary folder (TMPDIR) and make it writable, then try again.",
    ),
    GitFailure.timeout: (
        "Git didn't answer within the check's time limit.",
        "Make sure no other git command holds this repository busy, then try again.",
    ),
    GitFailure.too_long: (
        "Git's answer was longer than the check reads.",
        "Seal fewer files in one version, or shorten the git configuration and rules that apply, then try again.",
    ),
    GitFailure.exit: (
        "Git stopped with an error while the check asked it which rules apply to the record files.",
        "Run `git status` in the project to see git's error, fix it, then try again.",
    ),
    GitFailure.unreadable: (
        "Git's answer wasn't in the form the check reads.",
        "Use a git release from git-scm.com or your system's packages, 2.34.2 or later (2.35.2 or later on the "
        "2.35 line), then try again.",
    ),
    GitFailure.ownership: (
        "Git refused this repository as owned by another user (safe.directory), and benchhand never overrides "
        "that.",
        "Run benchhand as the repository's owner, or, if you trust the folder, run `git config --global --add "
        "safe.directory <project>` yourself, then try again.",
    ),
}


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
    "Remove the filter settings named unset or unspecified from your git configuration, then try again.",
)
_PLANNED_IGNORED = _finding(
    IGNORES_SHADOWED,
    "The managed .benchhand/.gitignore ignores a file the version must track, so git would leave it out.",
    "Seal only the files the storage choice tracks, or change the choice, then try again.",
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
_PARTIAL_CLONE = _finding(
    IGNORES_SHADOWED,
    "This repository is a partial clone or names a promisor remote, and this git is older than 2.45, so reading an "
    "object it lacks would start a fetch. The check reads no object here, so nothing may be tracked.",
    "Upgrade git to 2.45 or later, with which the check stops git from fetching and judges the clone, or "
    "re-clone the repository without --filter. Then try again.",
)
_MISSING_OBJECT = _finding(
    IGNORES_SHADOWED,
    "Git couldn't read an object the check must read (the last commit's tree or a .gitattributes blob), which a "
    "shallow or partial clone can lack, so the check can't tell what git will stage.",
    "Fetch the missing objects (`git fetch --unshallow` for a shallow clone), or re-clone without --filter, then "
    "try again.",
)
_OLD_GIT = _finding(
    IGNORES_SHADOWED,
    "This git is older than 2.34.2 (2.35.2 on the 2.35 line), the oldest release that refuses a repository owned "
    "by another user (safe.directory) and whose commands the check has proven to read without writing.",
    "Install git 2.34.2 or later (2.35.2 or later on the 2.35 line) and put it first on PATH, then try again.",
)
_SPLIT_INDEX = _finding(
    IGNORES_SHADOWED,
    "Git keeps this repository's index split in two (core.splitIndex), and git rewrites the shared part whenever "
    "it reads it, so the check can't read it. Nothing may be tracked until it is whole.",
    "Run `git update-index --no-split-index` and remove core.splitIndex, then try again.",
)
_REPLACED = _finding(
    IGNORES_CONVERTED,
    "Git could replace objects in this repository (a replace ref, a replace setting or variable, or refs kept "
    "where the check can't read them), so the commit or the files git reads could hold rules the check doesn't "
    "see.",
    "Remove the replace refs (`git replace -d`), core.useReplaceRefs, GIT_REPLACE_REF_BASE and "
    "GIT_NO_REPLACE_OBJECTS, and use the files ref storage, then try again.",
)
_MASKED = _finding(
    IGNORES_SHADOWED,
    "An index entry below .benchhand/ is marked assume-unchanged or skip-worktree, or git is set to trust the "
    "index over the files, so git add could keep old bytes in place of a record file.",
    "Clear the flags with `git update-index --no-assume-unchanged --no-skip-worktree` and remove "
    "core.ignoreStat, then try again.",
)
_SPARSE_DIRECTORY = _finding(
    IGNORES_SHADOWED,
    "Git's sparse index folds a folder the check needs (.benchhand/ or a folder above it) into one entry, so git "
    "add would leave the record files out.",
    "Add the project's .benchhand/ folder to the sparse checkout with `git sparse-checkout add`, or turn the "
    "sparse index off with `git sparse-checkout init --no-sparse-index`, then try again.",
)
_FOREIGN_TREE = _finding(
    IGNORES_SHADOWED,
    "Git's working tree for this repository isn't proven to be the project folder (core.worktree or core.bare "
    "points elsewhere, or names no folder the check can pin down), so git add could stage another folder's files "
    "in place of the record files.",
    "Remove core.worktree and core.bare from the repository's configuration, or set core.worktree to the "
    "project's own folder as an absolute path, then try again.",
)
_STALE = _finding(
    IGNORES_SHADOWED,
    "Git's index records a record file as unchanged, but the file's bytes on disk differ from the index's, so "
    "git add would keep the old bytes.",
    "Remove the file from git's index with `git rm --cached` and add it again, then try again.",
)


# One action for each reason `storage.index` gives; any other reason of the index is a plain-file one.
_REBUILD = "Rebuild the index with `git read-tree HEAD` (it unstages what is staged), then try again."
_INDEX_ACTIONS = {
    BAD_HEADER: _REBUILD,
    BAD_ENTRY: _REBUILD,
    UNORDERED: _REBUILD,
    BAD_EXTENSION: _REBUILD,
    BAD_CHECKSUM: _REBUILD,
}


def _unread(error: Unread) -> Finding:
    if error.name == "index" and error.reason in _INDEX_ACTIONS:
        return _finding(
            IGNORES_SHADOWED,
            f"Git's index in this repository can't be read as git writes it ({error.reason}), so the check can't "
            "tell what git will stage. Nothing may be tracked until it can.",
            _INDEX_ACTIONS[error.reason],
        )
    return _finding(
        IGNORES_SHADOWED,
        f"Git's {error.name} file in this repository isn't a plain file the check can read ({error.reason}), so "
        "the check can't tell what git reads from it. Nothing may be tracked until it can.",
        "Make it a regular file git wrote, or remove it if git doesn't need it, then try again.",
    )


_ALIASED = _finding(
    IGNORES_SHADOWED,
    "Two record file names, or a record file and an entry git or the disk already holds below .benchhand/, "
    "differ only in letter case or Unicode normalisation, so a file system that folds them (macOS, Windows) "
    "would keep one file for both.",
    "Rename one of them so no two names below .benchhand/sealed/ differ only in case or normalisation, then "
    "try again.",
)
_UNJUDGED = {
    Unsure.attribute_file: _finding(
        IGNORES_CONVERTED,
        "A .gitattributes file that applies to a record file is a link, in conflict, marked assume-unchanged or "
        "skip-worktree, too large or unreadable in the working tree, the index or the last commit, so git's "
        "reading of it can't be judged.",
        "Make each .gitattributes file above .benchhand/ a regular, committed file with no index flag, then try "
        "again.",
    ),
    Unsure.attributes_file_setting: _finding(
        IGNORES_CONVERTED,
        "Git's core.attributesFile names a relative path, which git reads from wherever it runs, so the check "
        "can't see the file git will read.",
        "Set core.attributesFile to an absolute path or one that starts with `~/`, then try again.",
    ),
    Unsure.attribute_tree: _finding(
        IGNORES_CONVERTED,
        "Git's attr.tree names a tree git reads attributes from in place of every .gitattributes file, the "
        "managed one included, so the check can't see the rules git will apply.",
        "Remove attr.tree from this repository's git configuration and from yours, then try again.",
    ),
    Unsure.attribute_source: _finding(
        IGNORES_CONVERTED,
        "GIT_ATTR_SOURCE is set, so git reads attributes from that tree in place of every .gitattributes file, "
        "the managed one included, and the check can't see the rules git will apply.",
        "Unset GIT_ATTR_SOURCE in the environment benchhand runs in, then try again.",
    ),
    Unsure.config_home: _finding(
        IGNORES_CONVERTED,
        "HOME or XDG_CONFIG_HOME is a relative path, or set and empty, so git finds the user's attributes and "
        "configuration in a different place depending on where it runs.",
        "Set HOME and XDG_CONFIG_HOME to absolute paths, or unset XDG_CONFIG_HOME, then try again.",
    ),
    Unsure.attribute_budget: _finding(
        IGNORES_CONVERTED,
        "The .gitattributes files that apply to the record files are more, or larger together, than the check "
        "reads. Nothing may be tracked until they fit.",
        "Merge or shorten the .gitattributes files above .benchhand/, then try again.",
    ),
}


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


def _shadows(source: _Source | None, pattern: str, *, folder: bool, tracked: bool) -> bool:
    """Whether a match hides a path git must track. On a path that must be tracked (`tracked`: the seal's
    planned files, the probes, the managed files) any rule that ignores it does, the managed file's too. On
    setup's other paths only a rule that excludes `.benchhand` itself does: the managed file outranks the rest
    for paths below it, it ignores what setup doesn't track on purpose, and `_rule_files` reports a
    `.gitignore` below it."""
    if source is _Source.unknown:
        return True
    if source is None or pattern.startswith("!"):
        return False
    if tracked:
        return True
    return folder and source not in (_Source.managed, _Source.below)


def _shadowing(root: Path, prefix: str, paths: tuple[str, ...], tracked: frozenset[str]) -> list[Finding]:
    args = ["check-ignore", "--no-index", "--verbose", "--non-matching", "--stdin", "-z"]
    findings: list[Finding] = []
    for batch in batches(paths):
        output = run_git(root, args, stdin=fed(batch), accept=(0, 1))
        for path, (source, _line, pattern, echoed) in zip(batch, records(output, 4, len(batch)), strict=True):
            if echoed != path:
                raise GitRunError(GitFailure.unreadable)
            kind = _source(source, prefix)
            if not _shadows(kind, pattern, folder=path in _FOLDER_PROBES, tracked=path in tracked):
                continue
            findings.append(
                _PLANNED_IGNORED if kind is _Source.managed else _shadowed(kind or _Source.unknown, pattern)
            )
    return findings


def _rule_files(names: Iterable[str]) -> list[Finding]:
    """A finding for each kind of git rule file below `.benchhand/` other than the two managed files, among
    `names` (the index's entries, the walk's and the planned files): each outranks the managed file of its kind
    wherever it is. A name is a rule file when its last component's alias key is one, so a `.GITIGNORE` that git
    on a case-folding file system opens as `.gitignore` counts too."""
    kinds = {
        _RULE_FILE_KEYS.get(alias_key(name)[-1])
        for name in names
        if name not in _MANAGED_PATHS and alias_key(name)[0] == _MACHINE_KEY[0]
    }
    findings: list[Finding] = []
    if GITIGNORE in kinds:
        findings.append(_finding(IGNORES_SHADOWED, _BELOW_IGNORE, _RULE_FILE_ACTION))
    if GITATTRIBUTES in kinds:
        findings.append(_finding(IGNORES_CONVERTED, _BELOW_ATTRIBUTES, _RULE_FILE_ACTION))
    return findings


@dataclass(frozen=True)
class _Indexed:
    """The index's entries below `.benchhand/`, in any case: each path, whether any is a gitlink, whether any is
    flagged so git may skip its working-tree file, and each entry at stage 0 by path."""

    paths: tuple[str, ...]
    gitlink: bool
    masked: bool
    entries: Mapping[str, Entry] = field(default_factory=dict)


def _below_machine(name: str, prefix: str) -> str | None:
    """`name` (from the top of the repository) relative to the project folder `prefix`, when it is `.benchhand` or
    below it in any ASCII case, as git's `:(icase,literal)` pathspec matches it; None otherwise. No other
    character folds to a letter of `.benchhand`."""
    if not name.startswith(prefix):
        return None
    path = name[len(prefix) :]
    head = path[: len(_MACHINE)]
    if head.isascii() and head.lower() == _MACHINE and path[len(_MACHINE) : len(_MACHINE) + 1] in ("", "/"):
        return path
    return None


def _indexed(index: Index, prefix: str) -> _Indexed:
    """The snapshot's entries below `.benchhand/` in any case (`storage.index`: no git reads the real index)."""
    below = [
        (path, entry) for entry in index.entries if (path := _below_machine(decoded(entry.name), prefix))
    ]
    return _Indexed(
        tuple(path for path, _ in below),
        any(entry.mode == _GITLINK for _, entry in below),
        any(entry.assume_valid or entry.skip_worktree for _, entry in below),
        {path: entry for path, entry in below if entry.stage == 0 and entry.mode in _REGULAR_MODES},
    )


def _config_values(root: Path, pattern: str) -> list[tuple[str, str | None]]:
    """Every value of every key `pattern` matches, in every configuration file git reads, in git's order; None for
    a key with no value. `-z` gives `<key>\\n<value>\\0`, or `<key>\\0` for no value."""
    entries = run_git(root, ["config", "-z", "--get-regexp", pattern], accept=(0, 1)).split(b"\0")
    if entries.pop() != b"":
        raise GitRunError(GitFailure.unreadable)
    found: list[tuple[str, str | None]] = []
    for entry in entries:
        key, newline, value = entry.partition(b"\n")
        found.append((decoded(key), decoded(value) if newline else None))
    return found


def _folded(index: Index, prefix: str, paths: Sequence[str]) -> bool:
    """Whether `.benchhand` or any of `paths` (relative to the project folder `prefix`) lies under a sparse-directory
    entry of the snapshot (bhn-gqey.4 final round, P2-3): git add would leave it out. Names are compared case-folded,
    the side that refuses more; a sparse directory elsewhere is no matter."""
    folders = [decoded(name).casefold() for name in index.sparse_directories()]
    if not folders:
        return False
    needed = [f"{prefix}{path}".casefold() for path in (f"{_MACHINE}/", *paths)]
    return any(path.startswith(folder) for folder in folders for path in needed)


def _masking(root: Path) -> bool:
    """Whether any configuration file sets `core.ignoreStat` to anything but false: git then
    trusts the index over a file's bytes (round 6, finding 5). Every value is read."""
    return any(value is None or value.lower() not in _FALSE for _, value in _config_values(root, _MASKING))


def _aliased(names: Iterable[str]) -> list[Finding]:
    """`_ALIASED` when two of `names` differ but share an alias key (`storage.aliases`) for some leading run of
    their components, so a file system that folds case or normalises Unicode takes them, or a folder of each,
    for one entry (lead ruling 3, round 5)."""
    spelled: dict[tuple[str, ...], str] = {}
    for name in names:
        parts = name.split("/")
        key = alias_key(name)
        for depth in range(1, len(parts) + 1):
            if spelled.setdefault(key[:depth], "/".join(parts[:depth])) != "/".join(parts[:depth]):
                return [_ALIASED]
    return []


def _compared(planned: Sequence[str], indexed: _Indexed, walk: _Walk) -> list[str]:
    """The names whose aliases matter: the record files (planned, or on disk at setup), every index entry below
    `.benchhand/`, and the entries on disk below `.benchhand/sealed/` and at the managed files' paths, by key."""
    managed = {alias_key(path) for path in _MANAGED_PATHS}
    on_disk = [
        name
        for name in (*walk.files, *walk.folders)
        if alias_key(name)[:2] == _SEALED_KEY or alias_key(name) in managed
    ]
    return [*planned, *indexed.paths, *on_disk]


def _routed_to_lfs(path: str) -> bool:
    """Whether the managed `lfs` attributes route `path` to LFS: a generated binary under `sealed/` that is no
    record snapshot file (FR-029). Matched case for case: a route path in another case is no route path, so its
    `filter=lfs` refuses."""
    parts = path.split("/")
    record = len(parts) > 5 and parts[2] == "versions" and parts[4] == "record"
    return path.startswith(_SEALED) and not record and parts[-1].endswith(_LFS_SUFFIXES)


# An attribute whose source a finding must name: (attribute, path, index among the views that judge the path).
_Request = tuple[str, str, int]


def _first_view(values: list[tuple[str, ...]], at: int, differs: frozenset[str] | str) -> int | None:
    """The first view whose value at `at` is not among `differs` (one value, or a set), None when none is."""
    allowed = {differs} if isinstance(differs, str) else differs
    return next((index for index, view in enumerate(values) if view[at] not in allowed), None)


def _explained(path: str, values: tuple[str, ...], *, line_endings: bool) -> list[Finding | _Request]:
    """The wording of an oracle refusal in the checkin view: each conversion attribute git gives a value, whose
    source the finding names; a line-ending setting; or a plain change. It words a refusal and never decides
    one."""
    named: list[Finding | _Request] = [
        (name, path, 0)
        for name, value in zip(ATTRIBUTES, values, strict=True)
        if name not in _DRIVERS and name not in _INERT and value not in _QUIET
    ]
    return named or [_LINE_ENDINGS_FINDING if line_endings else _CHANGED]


def _attributed(isolated: Isolation, views: list[View], requests: Sequence[_Request]) -> list[Finding]:
    """A finding for each request, naming the attribute and the source git's lookup picked for it in the view
    that gave it (`storage.oracle.origins`; data-model.md, `ignores.converted`)."""
    located = [
        (name, path, [k for k, view in enumerate(views) if view.judges(path)][at])
        for name, path, at in requests
    ]
    by_view: dict[int, dict[str, list[str]]] = {}
    for name, path, k in located:
        by_view.setdefault(k, {}).setdefault(path, []).append(name)
    found = {k: origins(isolated, views[k], wanted) for k, wanted in by_view.items()}
    return [
        (_driver if name in _DRIVERS else _converted)(name, found[k].get((path, name), Origin.unknown))
        for name, path, k in located
    ]


def _driven(path: str, values: list[tuple[str, ...]]) -> list[_Request]:
    """The driver attribute (`filter`) any view gives a value but none, with the first view that does: it names a
    driver git would run. `unset` and `unspecified` are none; `state_drivers` refuses a driver of either name."""
    found: list[_Request] = []
    for at, name in enumerate(ATTRIBUTES):
        view = _first_view(values, at, _QUIET) if name in _DRIVERS else None
        if view is not None:
            found.append((name, path, view))
    return found


def _off_route(path: str, values: list[tuple[str, ...]], probes: list[tuple[str, ...]]) -> list[_Request]:
    """The attributes that keep a path the managed LFS lines match (by this module's list) off the managed LFS
    route, each with the first view that does; none when it is on it. First, each a rule outranking the managed
    lines sets in any view: the route probe, which gives every attribute of those lines `_ROUTE_PROBE`, doesn't
    come back. Then, each a view gives another value than the managed lines do. So `filter=lfs diff=lfs merge=lfs
    -text` is exempt only where it comes from the managed line itself, in every view (lead clarification, round 4;
    lead ruling 4, round 5), and `-text` is the managed one, not the string `unset`. `diff` and `merge` are no
    matter (`_INERT`)."""
    outranked = [
        (name, _first_view(probes, at, _ROUTE_PROBE))
        for at, name in enumerate(ATTRIBUTES)
        if name not in _INERT
    ]
    if any(view is not None for _, view in outranked):
        return [(name, path, view) for name, view in outranked if view is not None]
    differing = [
        (name, _first_view(values, at, _ROUTED[name]))
        for at, name in enumerate(ATTRIBUTES)
        if name in _ROUTED and name not in _INERT
    ]
    return [(name, path, view) for name, view in differing if view is not None]


def _route_probe() -> bytes:
    """The managed `lfs` attributes with each LFS line giving every attribute `_ROUTE_PROBE` instead."""
    probe = " ".join(f"{name}={_ROUTE_PROBE}" for name in ATTRIBUTES)
    return render_gitattributes(SealedBinaries.lfs).replace(_LFS.encode(), probe.encode())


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
    isolated: Isolation
    views: list[View]
    line_endings: bool
    exact: frozenset[str]  # the paths whose bytes on disk are the bytes git will be given
    ids: dict[str, Unconverted] = field(default_factory=dict)  # what each existing file holds, by path
    routed_bytes: dict[str, Unconverted] = field(default_factory=dict)  # each existing routed file's, by path

    def _kept(self, path: str, fd: int | None) -> list[bool]:
        """For each view that judges `path`, whether git keeps `PROBE` and, when the file exists, its own bytes,
        both ways."""
        flags = kept(self.isolated, self.views, path, None)
        if fd is None or not all(flags):
            return flags
        return kept(self.isolated, self.views, path, fd, self.ids)

    def _flags(self, path: str, fd: int | None, *, routed: bool) -> list[bool]:
        """`_kept`'s answer, or for a routed path, which never enters the oracle, a pass once its bytes are
        measured for the stale-entry check (bhn-gqey.2, invariant 2)."""
        if not routed:
            return self._kept(path, fd)
        if fd is not None:
            self.routed_bytes[path] = unconverted(self.isolated.root, fd)
        return [True]

    def _unproven(self, path: str, values: list[tuple[str, ...]], fd: int | None) -> int | None:
        """The first view that sets `working-tree-encoding` on `path` while the oracle can't run on the exact bytes
        git will be given: a planned file (the seal checks before it writes), a probe, or a file gone from the
        disk. No sentinel stands in for those bytes (round 6, finding 4)."""
        if fd is not None and path in self.exact:
            return None
        return _first_view(values, ATTRIBUTES.index(_ENCODING), _QUIET)

    def judged(self, path: str, values: list[tuple[str, ...]], *, routed: bool) -> list[Finding | _Request]:
        """The findings for `path`, or the attributes whose source a finding must name: none when git keeps its
        bytes in every view that judges it. A path on the managed LFS route (`routed`) never enters the oracle: it
        must only be a regular file or absent. A change only a view other than the working tree's makes is a
        checkout that could change bytes checkin kept."""
        try:
            fd = _opened(self.isolated.root, path)
        except _NotAFile:
            return [_NOT_A_FILE]
        try:
            encoded = None if routed else self._unproven(path, values, fd)
            if encoded is not None:
                return [(_ENCODING, path, encoded)]
            flags = self._flags(path, fd, routed=routed)
        finally:
            if fd is not None:
                os.close(fd)
        if all(flags):
            return []
        if flags[0]:
            return [_DIVERGENT]
        return _explained(path, values[0], line_endings=self.line_endings)


def _refused(
    isolated: Isolation, views: list[View], values: dict[str, list[tuple[str, ...]]], lfs: bool
) -> tuple[list[_Request], set[str]]:
    """The attributes that refuse a path before any oracle runs, and the paths on the managed LFS route. Every
    path git gives a driver is refused, save the route (lead rulings 1 and 5, round 4). The route needs the
    managed LFS attributes byte for byte in every view (lead ruling 4, round 5): one view that holds other
    bytes there, even with the same rules, gives the LFS values from another source. Once a path off the route
    refuses, no route probe view is built (bhn-gqey.2, invariant 4)."""
    lfs_attributes = render_gitattributes(SealedBinaries.lfs)
    provenance = lfs and all(view.managed == lfs_attributes for view in views)
    candidates = tuple(path for path in values if provenance and _routed_to_lfs(path))
    requests = [
        request
        for path, found in values.items()
        if path not in candidates
        for request in _driven(path, found)
    ]
    if requests or not candidates:
        return requests, set()
    probes = [probed(isolated, view, _route_probe(), view.chosen(candidates)) for view in views]
    routed: set[str] = set()
    for path in candidates:
        found = _off_route(path, values[path], [probe[path] for probe in probes if path in probe])
        requests += found
        if not found:
            routed.add(path)
    return requests, routed


@dataclass(frozen=True)
class _Asked:
    """The paths the conversion stage asks about, those of them whose bytes on disk are the bytes git will be
    given (setup's walked files and the managed files; never a seal's planned files or a probe), and the snapshot
    of the index every view reads its `.gitattributes` entries from."""

    paths: tuple[str, ...]
    exact: frozenset[str]
    index: Index


@dataclass(frozen=True)
class _Measured:
    """What each file the oracle read holds, unconverted, and what each routed file holds, by path."""

    held: Mapping[str, Unconverted] = field(default_factory=dict)
    routed: Mapping[str, Unconverted] = field(default_factory=dict)


def _conversions(
    root: Path, found: Repository, asked: _Asked, lfs: bool, managed: bytes
) -> tuple[list[Finding], _Measured]:
    """Attributes first, from `git check-attr` in each view, which runs no driver; a driver refuses before any
    oracle. Then the byte oracle, in each view that judges the path. Each attribute a finding names comes with the
    source git's lookup picked for it. Also returns what the files on disk hold, unconverted."""
    paths = asked.paths
    if len(paths) > ORACLE_PATH_LIMIT:
        return [_TOO_MANY_PATHS], _Measured()
    if state_drivers(root):
        return [_STATE_DRIVER], _Measured()
    with Scratch() as scratch:
        isolated = isolation(root, found, scratch, asked.index)
        views = attribute_views(isolated, paths, managed)
        per_view: list[Answers] = [answers(isolated, view, paths) for view in views]
        values = {path: [view[path] for view in per_view if path in view] for path in paths}
        requests, routed = _refused(isolated, views, values, lfs)
        if requests:  # no oracle: it could run a driver
            return _attributed(isolated, views, list(dict.fromkeys(requests))), _Measured()
        line_endings = bool(_LINE_ENDINGS & isolated.forwarded)
        oracle = _Oracle(isolated, views, line_endings, asked.exact)
        findings: list[Finding] = []
        for path in paths:
            for item in oracle.judged(path, values[path], routed=path in routed):
                if isinstance(item, Finding):
                    findings.append(item)
                else:
                    requests.append(item)
        findings += _attributed(isolated, views, requests)
    return findings, _Measured(oracle.ids, oracle.routed_bytes)


def _dotgit(name: str) -> bool:
    """Whether git takes the path component `name` for `.git`, as its reserved-name check does (read-cache.c
    `verify_path`, path.c `is_ntfs_dotgit`, utf8.c `is_hfs_dotgit`): `.git` in any case; on NTFS also `git~1`, and
    either with trailing dots or spaces, up to a `\\` or an alternate stream's `:`; on HFS+ `.git` with any of
    the code points it ignores. Git applies the last two where `core.protectNTFS` and `core.protectHFS` are on;
    this check applies them everywhere, as a clone may land on either. Names are compared by their alias key
    (`storage.aliases`), which folds more than git's ASCII case: the stricter side."""
    if alias_key("".join(char for char in name if char not in _HFS_IGNORED)) == _NTFS_DOTGIT[0]:
        return True
    return any(alias_key(part.split(":", 1)[0].rstrip(". ")) in _NTFS_DOTGIT for part in name.split("\\"))


def _crosses_repository(path: str) -> bool:
    return any(_dotgit(part) for part in path.split("/"))


def _boundaries(indexed: _Indexed, nested: bool) -> list[Finding]:
    """A finding when the walk or a planned path found a `.git` below `.benchhand/` (`nested`), or the index holds
    a gitlink (mode 160000) at or below it, in any case: `git add` would stage a submodule there instead of the
    files."""
    return [_BOUNDARY] if nested or indexed.gitlink else []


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
    folders: tuple[str, ...]
    nested: bool  # a `.git` entry somewhere below `.benchhand/`


def _walked(root: Path) -> _Walk:
    """Every entry below `.benchhand/`, as a project path, the folders apart, and whether a `.git` entry is
    among them (not walked into). No link is followed, and more than `MACHINE_WALK_LIMIT` entries, or a folder
    that can't be opened that way, is `_Unlisted`."""
    try:
        top = os.open(root / _MACHINE, _FOLDER_FLAGS)
    except FileNotFoundError:
        return _Walk((), (), nested=False)
    except OSError:
        raise _Unlisted(_UNOPENED) from None
    files: list[str] = []
    folders: list[str] = []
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
                if _dotgit(name):
                    nested = True
                    continue
                if folder:
                    pending.append((*parts, name))
                (folders if folder else files).append("/".join((_MACHINE, *parts, name)))
    except OSError:
        raise _Unlisted(_UNOPENED) from None
    finally:
        os.close(top)
    return _Walk(tuple(files), tuple(folders), nested)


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
    files are asked about either way, and `.benchhand/` is walked either way for a nested repository.

    Ignores: a planned file, a probe or a managed file that any rule ignores, the managed `.gitignore` included,
    is refused, since git would leave out a file the version must track (lead ruling 3, round 4). Setup's other
    paths are those the walk finds; the managed `.gitignore` ignores some of them on purpose (objects, staging,
    the database, and the generated binaries under `ignored`), so for them only a rule that hides `.benchhand`
    itself refuses. Every planned path, as every path the walk finds, is also checked on each component for a
    repository boundary: a name git takes for `.git` (`_dotgit`) refuses (lead ruling 4)."""
    planned = None if paths is None else _checked(paths)
    findings, lfs, managed = _in_place(project)
    if findings:
        return tuple(findings)
    stage = [IGNORES_SHADOWED]
    try:
        findings += _judged(project.root, planned, lfs, managed, stage)
    except _Unlisted as error:
        findings.append(_unlisted(error.reason))
    except Unjudged as error:
        findings.append(_UNJUDGED[error.reason])
    except ForeignTree:
        findings.append(_FOREIGN_TREE)
    except SplitIndex:
        findings.append(_SPLIT_INDEX)
    except MissingObject:
        findings.append(_MISSING_OBJECT)
    except Unread as error:
        findings.append(_unread(error))
    except GitRunError as error:
        findings.append(_unanswered(stage[0], error.reason))
    unique = {(finding.code, finding.message): finding for finding in findings}
    return tuple(unique.values())


def _fetching_or_replaced(root: Path, found: Repository, version: tuple[int, int, int]) -> list[Finding]:
    """A finding when the repository could fetch an object the check would read (a partial clone, with a git that
    can't be stopped from fetching: bhn-gqey.4, ruling 9), or replace one (lead ruling 2, round 5; round 6,
    finding 2); asked before any command that can read an object. A shallow clone is judged like any other (ruling
    8): an object it lacks is `_MISSING_OBJECT` when it is read."""
    if version[:2] < NO_LAZY_FETCH_SINCE and partial(root, found):
        return [_PARTIAL_CLONE]
    if replaced(root, found, os.environ):
        return [_REPLACED]
    return []


def _canonical_pointer(held: Unconverted) -> bytes:
    """The one Git LFS pointer to the bytes `held` describes (git-lfs `docs/spec.md`, The Pointer: "there is exactly
    one valid encoding", and an empty file is the pointer of an empty file; lfs/pointer.go `Encoded()`)."""
    if held.size == 0:
        return b""
    return _POINTER.format(sha256=held.sha256, size=held.size).encode()


def _kept_entry(root: Path, path: str, entry: Entry, measured: _Measured) -> bool:
    """Whether the index entry's blob is the clean side of the file's bytes, what `git add` stores for them: for a
    file the oracle judged, the blob its checkin view's path-aware `git hash-object -w --path` wrote, which the
    oracle has proven equal to the unconverted blob in every view (any path where they differ is refused as
    converted first); for a file on the managed LFS route, the blob of the one canonical pointer to the bytes
    (`blob_id`, which runs no filter), what git-lfs's clean filter writes, or their unconverted blob, what git stores
    where no `filter.lfs` driver is configured (a filter attribute without a driver passes the bytes through)."""
    held = measured.routed.get(path) or measured.held[path]
    if entry.oid == held.blob:
        return True
    return path in measured.routed and entry.oid == blob_id(root, _canonical_pointer(held))


def _stale(root: Path, indexed: _Indexed, measured: _Measured) -> list[Finding]:
    """`_STALE` when a judged tracked file's index blob isn't the clean side of its bytes on disk (bhn-gqey.2,
    invariant 2; bhn-gqey.4, final round F1). Neither the stat data, the racy-git state nor an fsmonitor-valid bit
    is consulted: `git add` trusts `CE_FSMONITOR_VALID` before it compares stat data (diff-lib.c, git 2.50.1
    l.226-242), so a hook that wrongly calls a changed file clean would keep the index's bytes whatever the stat
    data say. A file staged as it is passes; one edited and not yet added refuses until it is added."""
    known = {**measured.held, **measured.routed}
    if any(
        path in known and not _kept_entry(root, path, entry, measured)
        for path, entry in indexed.entries.items()
    ):
        return [_STALE]
    return []


def _snapshot(root: Path, found: Repository) -> Index:
    """The one snapshot of the index every stage reads (`storage.index`); a split index is `_SplitIndex`."""
    return read_index(found.git_dir, object_format(root))


def _judged(
    root: Path, planned: tuple[str, ...] | None, lfs: bool, managed: bytes, stage: list[str]
) -> list[Finding]:
    """`check_tracking`'s questions to git, in order; `stage` holds the code of the one being asked. Benchhand's own
    environment is judged before any git call (round 6). The tree git stages from must be the project's own
    (bhn-gqey.2, invariant 1), and a repository that could fetch, or replace an object, is refused, before any
    command that can read an object (lead ruling 2, round 5; round 6, finding 2). The index is read once, as a
    file, and no git reads it (bhn-gqey.4, invariants 1 and 2). Once any stage refuses, no attribute view is built
    (bhn-gqey.2, invariant 4). Last, a tracked record file git isn't sure to hash again must hold the index's
    bytes."""
    environment(os.environ)
    version = git_version(root)  # first of all git calls: `git version` reads no repository (F2)
    if not git_supported(version):
        return [_OLD_GIT]
    found = repository(root)
    refused = _fetching_or_replaced(root, found, version)
    if refused:
        return refused
    index = _snapshot(root, found)
    walk = _walked(root)
    indexed = _indexed(index, found.prefix)
    real = walk.files if planned is None else planned
    tracked = (*_MANAGED_PATHS, *_SEALED_PROBES)
    nested = walk.nested or any(_crosses_repository(path) for path in planned or ())
    findings = _boundaries(indexed, nested) + _aliased(_compared(real, indexed, walk))
    if indexed.masked or _masking(root):
        findings.append(_MASKED)
    if _folded(index, found.prefix, (*tracked, *real)):
        findings.append(_SPARSE_DIRECTORY)
    must_track = frozenset((*tracked, *(planned or ())))
    asked = tuple(dict.fromkeys((*_FOLDER_PROBES, *tracked, *real)))
    findings += _shadowing(root, found.prefix, asked, must_track)
    findings += _rule_files((*indexed.paths, *walk.files, *real))
    if findings:
        return findings
    stage[0] = IGNORES_CONVERTED
    sealed = (path for path in real if path.startswith(_SEALED))
    exact = frozenset((*_MANAGED_PATHS, *(walk.files if planned is None else ())))
    judged = _Asked(tuple(dict.fromkeys((*tracked, *sealed))), exact, index)
    findings, measured = _conversions(root, found, judged, lfs, managed)
    if findings:
        return findings
    stage[0] = IGNORES_SHADOWED
    return _stale(root, indexed, measured)
