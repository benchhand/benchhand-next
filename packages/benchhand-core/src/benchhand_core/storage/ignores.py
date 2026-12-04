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
`ignores.restored` finding (FR-030).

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
  changes a hashed byte. Under `lfs` the binaries then go through `filter=lfs diff=lfs merge=lfs -text`, and
  a later line takes the record snapshot back out of LFS (FR-029).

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
sources. `check_tracking` asks git itself, through `storage.git`, which rules outside the managed files would
ignore or convert a record file once the managed files hold their managed content (FR-071; lead ruling
2026-12-04, bhn-mol-9jv.8). Setup MUST call it before it writes the managed files, and every seal before it
writes anything; either MUST refuse on any error finding. It never re-implements git's matching: git matches,
and this module only sorts each match by the rule's source, using git's precedence (gitignore(5),
gitattributes(5)).

- `ignores.shadowed`, from `git check-ignore --no-index --verbose --non-matching --stdin -z`. Git doesn't read
  `.benchhand/.gitignore` when a rule outside it excludes `.benchhand/` itself (a parent `.gitignore` with
  `.benchhand/`, or `*`), so every sealed file stays ignored. Git reports such a rule for `.benchhand` and
  `.benchhand/` and for every path below. The managed file outranks every other rule for the paths below it, so a
  parent `*.step` is no finding (R10). Any `.gitignore` below `.benchhand/` other than the managed one outranks
  it, and `git ls-files --cached --others` finds each such file wherever it is, whatever it holds.
- `ignores.converted`, from `git check-attr --source=<the empty tree> --stdin -z` for `text`, `eol`,
  `working-tree-encoding`, `ident`, `filter` and `crlf`. The empty tree leaves out every `.gitattributes` file,
  the managed one included, so what remains comes from `$GIT_DIR/info/attributes`, which outranks the managed
  file, from `core.attributesFile` or from the system file. Any value but `unspecified` or `unset` is a finding,
  whichever of those it came from. A `.gitattributes` below `.benchhand/` other than the managed one outranks the
  managed file too, and is a finding wherever it is.
- The probes are fixed paths in each tracked zone: the managed files, sealed text of each tracked extension
  and record snapshot files with each FR-032 and text extension, none and a folder. `records`, the record
  files a seal is about to write, are probed as well, so an attribute rule for any other name is found.
- A runner failure (git missing, a timeout, too much output, an unexpected exit or an answer that can't be
  read) is an error finding of the stage that asked, never an empty result. So is a match from a source this
  module can't name. Git older than 2.40 has no `check-attr --source`, and is refused that way.

What the check doesn't guard against: a parent rule that ignores only what `.benchhand/` holds (`.benchhand/*`)
is refused until the managed `.gitignore` exists, because git can't tell it apart from one that ignores the
folder until then (fail closed). A rule in `core.attributesFile` or the system file is refused although the
managed file outranks it (lead ruling 2026-12-04).
"""

from __future__ import annotations

import enum
import os
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries

from benchhand_core.storage.git import GitFailure, GitRunError, run_git
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot

__all__ = [
    "GITATTRIBUTES",
    "GITIGNORE",
    "IGNORES_CONVERTED",
    "IGNORES_RESTORED",
    "IGNORES_SHADOWED",
    "BINARY_EXTENSIONS",
    "IgnoresRefused",
    "IgnoresResult",
    "check_tracking",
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
    """Success: the managed files that were restored, by name, and an `ignores.restored` finding for each."""

    restored: tuple[str, ...]
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class IgnoresRefused:
    """Failure after a partial restore: a managed file was refused (FR-063) once an earlier one was restored.
    `restored` stays restored. `findings` hold every completed `ignores.restored` and the refusal's
    `storage.path_refused` error, so the findings alone show the failure."""

    restored: tuple[str, ...]
    findings: tuple[Finding, ...]
    refusal: PathRefusal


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
    lines = [f"# {_MANAGED}", f"sealed/** linguist-generated -diff {_NO_CONVERSION}"]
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


def _restore_one(root: SafeRoot, name: str, wanted: bytes) -> bool | PathRefusal:
    """Whether `name` was rewritten: it is when absent or when its bytes differ from `wanted`."""
    found = _read(root, name, len(wanted))
    if isinstance(found, PathRefusal):
        return found
    if found == wanted:
        return False
    refused = root.replace(name, wanted)
    return refused if refused is not None else True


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
    refusal: PathRefusal | None = None
    with root:
        for name, data in wanted.items():
            outcome = _restore_one(root, name, data)
            if isinstance(outcome, PathRefusal):
                refusal = outcome
                break
            if outcome:
                restored.append(name)
    if refusal is None:
        return IgnoresResult(tuple(restored), tuple(_restored(name) for name in restored))
    if not restored:
        return refusal
    findings = (*(_restored(name) for name in restored), refusal.finding)
    return IgnoresRefused(tuple(restored), findings, refusal)


# --- what git would do with the record files (FR-071) ------------------------------------------------------

_MACHINE = ".benchhand"
_SEALED = f"{_MACHINE}/sealed/"
_PROBE_VERSION = f"{_SEALED}versions/probe"
# `.benchhand` asks about the folder when it exists; `.benchhand/` also when it doesn't yet (see the docstring).
_FOLDER_PROBES = (_MACHINE, f"{_MACHINE}/")
_MANAGED_PROBES = (f"{_MACHINE}/{GITIGNORE}", f"{_MACHINE}/{GITATTRIBUTES}")
_SEALED_PROBES = (
    *(f"{_PROBE_VERSION}/probe.{extension}" for extension in _TEXT_EXTENSIONS),
    f"{_PROBE_VERSION}/record/probe",
    f"{_PROBE_VERSION}/record/folder/probe",
    *(f"{_PROBE_VERSION}/record/probe.{extension}" for extension in (*_TEXT_EXTENSIONS, *BINARY_EXTENSIONS)),
)
# gitattributes(5): every attribute that changes bytes at checkin or checkout. `crlf` is the old name of `text`,
# which git still reads when `text` is unspecified.
_CONVERSIONS = ("text", "eol", "working-tree-encoding", "ident", "filter", "crlf")
_UNCONVERTED = frozenset({"unspecified", "unset"})
_RULE_FILES = (f":(glob){_MACHINE}/**/{GITIGNORE}", f":(glob){_MACHINE}/**/{GITATTRIBUTES}")
_TRACKING = "record tracking"
_SHOWN_PATTERN = 200  # characters of a pattern a message shows; the whole rule is still refused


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
        "Check that git 2.40 or later runs in this project, then try again.",
    )


def _decoded(field: bytes) -> str:
    return field.decode("utf-8", "surrogateescape")


def _records(output: bytes, width: int, count: int) -> list[tuple[str, ...]]:
    """Git's `-z` answer as `count` records of `width` fields; any other shape can't be read."""
    fields = output.split(b"\0")
    if fields.pop() != b"" or len(fields) != width * count:
        raise GitRunError(GitFailure.unreadable)
    return [
        tuple(_decoded(field) for field in fields[at : at + width]) for at in range(0, len(fields), width)
    ]


def _prefix(root: Path) -> str:
    """The project's folder relative to the top of its repository, `""` or ending in `/`, as git names it."""
    output = _decoded(run_git(root, ["rev-parse", "--show-prefix"]))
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


def _shadowing(root: Path, prefix: str, files: tuple[str, ...]) -> list[Finding]:
    probes = (*_FOLDER_PROBES, *files)
    args = ["check-ignore", "--no-index", "--verbose", "--non-matching", "--stdin", "-z"]
    output = run_git(root, args, stdin=_fed(probes), accept=(0, 1))
    findings: list[Finding] = []
    for index, (source, _line, pattern, _path) in enumerate(_records(output, 4, len(probes))):
        kind = _source(source, prefix)
        if _shadows(kind, pattern, index < len(_FOLDER_PROBES)):
            findings.append(_shadowed(kind or _Source.unknown, pattern))
    return findings


def _rule_files(root: Path, records: tuple[str, ...]) -> list[Finding]:
    """A finding for each kind of git rule file below `.benchhand/` other than the two managed files, on disk,
    in the index or among the seal's `records`: each outranks the managed file of its kind wherever it is."""
    output = run_git(root, ["ls-files", "-z", "--cached", "--others", "--", *_RULE_FILES])
    found = {_decoded(name) for name in output.split(b"\0") if name}.union(records) - set(_MANAGED_PROBES)
    findings: list[Finding] = []
    if any(name.endswith(f"/{GITIGNORE}") for name in found):
        findings.append(_finding(IGNORES_SHADOWED, _BELOW_IGNORE, _RULE_FILE_ACTION))
    if any(name.endswith(f"/{GITATTRIBUTES}") for name in found):
        findings.append(_finding(IGNORES_CONVERTED, _BELOW_ATTRIBUTES, _RULE_FILE_ACTION))
    return findings


def _conversions(root: Path, files: tuple[str, ...]) -> list[Finding]:
    empty_tree = _decoded(run_git(root, ["hash-object", "-t", "tree", "--stdin"])).strip()
    if not empty_tree or any(char not in "0123456789abcdef" for char in empty_tree):
        raise GitRunError(GitFailure.unreadable)
    args = ["check-attr", f"--source={empty_tree}", "--stdin", "-z", *_CONVERSIONS]
    output = run_git(root, args, stdin=_fed(files))
    findings: list[Finding] = []
    for _path, attribute, value in _records(output, 3, len(files) * len(_CONVERSIONS)):
        if attribute not in _CONVERSIONS:
            raise GitRunError(GitFailure.unreadable)
        if value not in _UNCONVERTED:
            findings.append(_converted(attribute))
    return findings


def _fed(paths: tuple[str, ...]) -> bytes:
    return b"".join(path.encode("utf-8", "surrogateescape") + b"\0" for path in paths)


def _checked(records: Iterable[str]) -> tuple[str, ...]:
    """The seal's record files, each a project path below `.benchhand/sealed/`."""
    chosen = tuple(records)
    for path in chosen:
        parts = path.split("/")
        if not path.startswith(_SEALED) or "\0" in path or any(part in ("", ".", "..") for part in parts):
            raise ValueError("a record file must be a project path below .benchhand/sealed/")
    return chosen


def check_tracking(project: ProjectLayout, records: Iterable[str] = ()) -> tuple[Finding, ...]:
    """The error findings that keep the record files from reaching git byte for byte: `ignores.shadowed` for a
    rule outside the managed files that would ignore one, `ignores.converted` for an attribute that would
    convert one (FR-071). Empty means git will track every record file as written, once the managed files hold
    their managed content. `records` are the project paths of the files a seal is about to write. Setup and
    the seal call this first and refuse on any finding."""
    chosen = _checked(records)
    sealed = (*_SEALED_PROBES, *chosen)
    root = project.root
    findings: list[Finding] = []
    stage = IGNORES_SHADOWED
    try:
        prefix = _prefix(root)
        findings += _shadowing(root, prefix, (*_MANAGED_PROBES, *sealed))
        findings += _rule_files(root, chosen)
        stage = IGNORES_CONVERTED
        findings += _conversions(root, sealed)
    except GitRunError as error:
        findings.append(_unanswered(stage, error.reason))
    unique = {(finding.code, finding.message): finding for finding in findings}
    return tuple(unique.values())
