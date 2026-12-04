# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The two managed files of `.benchhand/`: `.gitignore` and `.gitattributes`, rendered from the storage choice,
compared byte for byte and rewritten atomically on a difference (spec 003, FR-015, FR-026 to FR-031, FR-063;
research R10; plan-review C2; ADR-0023 Decisions 3 and 4).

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

STUB(bhn-mol-9jv.8): when an ancestor ignore rule excludes `.benchhand/` itself (a parent `.gitignore` with
`.benchhand/`), git never reads the managed exceptions below it, so every sealed file stays ignored. Detection
with git itself and the refusal (`ignores.shadowed`) land with that bead; until then nothing may call
`restore_managed_files` from setup or seal.

STUB(bhn-mol-9jv.8): `$GIT_DIR/info/attributes` outranks every `.gitattributes` file, the managed one included, so
a `text eol=lf` there still normalises a sealed record file at `git add`, and a clone then fails its digest. The
managed attributes can't override it. The same bead adds the fail-closed check: before a seal, `git check-attr`
refuses any effective checkout conversion on a record snapshot file, whatever its source.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries

from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot

__all__ = [
    "GITATTRIBUTES",
    "GITIGNORE",
    "IGNORES_RESTORED",
    "BINARY_EXTENSIONS",
    "IgnoresRefused",
    "IgnoresResult",
    "render_gitattributes",
    "render_gitignore",
    "restore_managed_files",
]

IGNORES_RESTORED = "ignores.restored"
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
