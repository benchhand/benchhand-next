# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The decision writer seam (spec 001, FR-018, research R8) and the decision update (spec 012, FR-013, bead
`bhn-uoi`).

A `DecisionWriter` renders a decision the write boundary has given its id: the decision file's path and
text. It reads no file. The boundary owns every check against the live record: it refuses an id a decision
file already holds with `flow.write.conflict`, naming the file, both before and after it renders. It puts the
text into its commit and writes it, so the commit, not the writer, decides which call gets an id. Spec 16's
decision writer (AP-1) replaces the default through the engine's argument.

`update_decision` changes a decision that exists: its title, its status, and its slug. It is one write boundary
session, so one record transaction under the project lock. A title change takes the slug of the new title unless
the update names one; a slug that changes renames the file, and every Markdown link to the old file name in the
project's `design/` documents is rewritten to the new one, in that same transaction. Links in code spans and
fenced blocks are left alone (research R7). The decision keeps its id, so a citation by id needs no rewrite.
The call then reads the decision back from disk. A refused update changes nothing.

Not here, because the main line has not built it: the regeneration of `design/decisions/index.md` (spec 012,
FR-008, task `bhn-pu2`). An index that exists is a document like any other, so its links are rewritten.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from benchhand_contracts import Finding

from benchhand_core.flow.boundary import JournalRefusedError, WriteBoundary, WriteSession
from benchhand_core.flow.files import FlowFileError, ProjectAnchor, read_confined, root_path
from benchhand_core.flow.findings import READ_BACK, UNKNOWN_DECISION
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError, RecordTooLargeError, WorkLimit
from benchhand_core.record.finding import error
from benchhand_core.record.formats import join_front_matter
from benchhand_core.record.model import Decision, as_json
from benchhand_core.record.store import (
    DECISION_FILE,
    decision_from_text,
    decoded_text,
    render_new_decision,
)

MAX_LINKED_FILES = WorkLimit("record.link_files", 2000, "files")
"""The most `.md` and `.yaml` files of `design/` that one update reads for links to rewrite."""
MAX_SLUG = 100  # characters of a slug taken from a title, so a file name stays short
_LINKED_SUFFIXES = (".md", ".yaml")
_UNKNOWN = "no decision file holds this id"
_NO_SLUG = "the title has no letter or digit a file name can take; name the slug"
_SELF_OR_MISSING = "superseded_by names the decision itself or one no file holds"
_READ_BACK = "the decision file read back differs from what the update wrote"


class DecisionWriter(Protocol):
    def render(self, decision: Decision) -> tuple[str, str]:
        """The project-relative path and the text of `decision`'s new file."""
        ...


@dataclass(frozen=True)
class RecordStoreDecisionWriter:
    """The Phase 2 default: the record store's rendering of a new decision file, which checks the front matter
    and the file name and reads no file.

    STUB(bhn-6en6): spec 16's decision writer replaces this default."""

    def render(self, decision: Decision) -> tuple[str, str]:
        return render_new_decision(decision)


# --- the update ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DecisionUpdate:
    """What changes in the decision `decision_id`; a field left None stays. A new `title` also gives the slug of
    the file name (`slug_of`) unless `slug` names one. `status` is a status value of the decision's own kind,
    and a status of `superseded` takes the decisions that replace it in `superseded_by`, which any other status
    drops."""

    decision_id: str
    title: str | None = None
    status: str | None = None
    superseded_by: tuple[str, ...] | None = None
    slug: str | None = None


@dataclass(frozen=True)
class UpdateOutcome:
    """The decision as read back from disk after the update, or None with the findings that refused it, in
    which case nothing was written. `rewritten` is the project path of each other file whose links to the old
    file name were rewritten."""

    decision: Decision | None
    findings: tuple[Finding, ...] = ()
    rewritten: tuple[str, ...] = ()


def slug_of(title: str) -> str:
    """The file-name slug of `title`: its ASCII letters and digits in lower case, as words joined by `-`, at
    most `MAX_SLUG` characters and ending at a whole word. A title with none gives RecordError."""
    slug = "-".join(re.findall(r"[a-z0-9]+", title.lower()))
    if len(slug) > MAX_SLUG:
        slug = slug[: MAX_SLUG + 1].rpartition("-")[0] or slug[:MAX_SLUG]
    if not slug:
        raise RecordError(documents.DECISIONS_DIR, _NO_SLUG, code="decision.file_name")
    return slug


_FENCE = re.compile(r" {0,3}(```|~~~)")
_CODE_SPAN = re.compile(r"(`+).+?\1")


def rewrite_links(text: str, old_name: str, new_name: str) -> str:
    """`text` with each Markdown link to the file `old_name` pointing at `new_name`, its folder and its
    `#fragment` kept: an inline link `[x](path/old.md)` and a reference definition `[x]: path/old.md`. Text in a
    code span or a fenced block is left alone."""
    name = re.escape(old_name)
    inline = re.compile(rf"(\]\(\s*<?(?:[^()\s<>]*/)?){name}(?=[#?)>\s])")
    definition = re.compile(rf"^( {{0,3}}\[[^\]]+\]:\s*<?(?:[^\s<>]*/)?){name}(?=[#?>\s]|$)")

    def rewrite(piece: str) -> str:
        return definition.sub(
            lambda found: found[1] + new_name, inline.sub(lambda found: found[1] + new_name, piece)
        )

    fence: str | None = None
    lines = []
    for line in text.splitlines(keepends=True):
        opening = _FENCE.match(line)
        if fence is None and opening:
            fence = opening[1]
        elif fence is not None and line.lstrip().startswith(fence):
            fence = None
        elif fence is None:
            line = _outside_code_spans(line, rewrite)
        lines.append(line)
    return "".join(lines)


def _outside_code_spans(line: str, rewrite: Callable[[str], str]) -> str:
    pieces = []
    last = 0
    for span in _CODE_SPAN.finditer(line):
        pieces.extend((rewrite(line[last : span.start()]), span[0]))
        last = span.end()
    pieces.append(rewrite(line[last:]))
    return "".join(pieces)


def _linked_files(at: ProjectAnchor) -> list[str]:
    """The project path of each `.md` and `.yaml` file under `design/`, in order; a link or a folder that is a
    link is no file of the record's."""
    top = root_path(at)
    found: list[str] = []
    for folder, folders, names in os.walk(top / documents.DESIGN):
        folders.sort()
        for name in sorted(names):
            file = Path(folder) / name
            if name.endswith(_LINKED_SUFFIXES) and not file.is_symlink():
                found.append(file.relative_to(top).as_posix())
        if len(found) > MAX_LINKED_FILES.value:
            raise RecordTooLargeError(documents.DESIGN, MAX_LINKED_FILES)
    return found


def _decision_paths(files: Mapping[str, bytes | None]) -> dict[str, list[str]]:
    """The decision files among `files`, by the id in each file name."""
    held: dict[str, list[str]] = {}
    for path in files:
        match = DECISION_FILE.fullmatch(PurePosixPath(path).name)
        if match is not None and PurePosixPath(path).parent.as_posix() == documents.DECISIONS_DIR:
            held.setdefault(match["id"], []).append(path)
    return held


def _new_slug(current: Decision, update: DecisionUpdate) -> str:
    if update.slug is not None:
        return update.slug
    return slug_of(update.title) if update.title is not None else current.slug


def _data_of(current: Decision, update: DecisionUpdate) -> dict[str, object]:
    data = as_json(current.front)
    if update.title is not None:
        data["title"] = update.title
    if update.status is not None:
        data["status"] = update.status
        if update.status != "superseded":
            data.pop("superseded_by", None)
    if update.superseded_by is not None:
        data["superseded_by"] = list(update.superseded_by)
    return data


def _check_replacements(
    current: Decision, update: DecisionUpdate, data: Mapping[str, object], known: set[str]
) -> None:
    """A status or a `superseded_by` in `update` leaves a superseded decision that names the decisions that
    replace it, each another decision a file holds (spec 012, FR-013)."""
    if update.status is None and update.superseded_by is None:
        return
    path = documents.decision_path(current.file_name)
    cited = data.get("superseded_by")
    if isinstance(cited, list) and any(ref == current.id or ref not in known for ref in cited):
        raise RecordError(path, _SELF_OR_MISSING, code="decision.reference")


def _updated(current: Decision, update: DecisionUpdate, known: set[str]) -> Decision:
    """`current` with `update` applied, checked as a read of its new file checks it, with its body's links to its
    own old file name rewritten when the slug changes."""
    data = _data_of(current, update)
    slug = _new_slug(current, update)
    body = current.body
    if slug != current.slug:
        body = rewrite_links(body, current.file_name, f"{current.id}-{slug}.md")
    updated = decision_from_text(f"{current.id}-{slug}.md", join_front_matter(data, body))
    _check_replacements(current, update, data, known)
    return updated


def _rewrites(files: Mapping[str, bytes | None], skip: str, old_name: str, new_name: str) -> dict[str, str]:
    """The new text of each file but `skip` whose links to `old_name` change; one that isn't UTF-8 has none."""
    found: dict[str, str] = {}
    for path, data in files.items():
        if path == skip or data is None:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        rewritten = rewrite_links(text, old_name, new_name)
        if rewritten != text:
            found[path] = rewritten
    return found


def _read_back(boundary: WriteBoundary, written: Decision, old_path: str) -> Decision | None:
    """The decision as its file reads now when it equals `written` and the old file name is gone, else None."""
    path = documents.decision_path(written.file_name)
    data = read_confined(boundary.root, path)
    if data is None:
        return None
    read = decision_from_text(written.file_name, decoded_text(path, data))
    same = (read.slug, as_json(read.front), read.body) == (written.slug, as_json(written.front), written.body)
    gone = path == old_path or read_confined(boundary.root, old_path) is None
    return read if same and gone else None


def _finding(refusal: RecordError | FlowFileError | RecordTooLargeError) -> tuple[Finding, ...]:
    return (refusal.finding(),) if isinstance(refusal, FlowFileError) else tuple(refusal.findings())


def _update(boundary: WriteBoundary, session: WriteSession, update: DecisionUpdate) -> UpdateOutcome:
    files = session.state.files
    held = _decision_paths(files)
    paths = held.get(update.decision_id, [])
    if len(paths) != 1:
        return UpdateOutcome(None, (error(UNKNOWN_DECISION, documents.DECISIONS_DIR, _UNKNOWN),))
    old_path = paths[0]
    old_name = PurePosixPath(old_path).name
    try:
        data = files[old_path]
        assert data is not None  # a listed decision file was read
        current = decision_from_text(old_name, decoded_text(old_path, data))
        updated = _updated(current, update, set(held))
    except RecordError as refusal:
        return UpdateOutcome(None, _finding(refusal))
    moved = updated.file_name != old_name
    rewrites = _rewrites(files, old_path, old_name, updated.file_name) if moved else {}
    outcome = session.commit_update(old_path, updated, rewrites)
    if not outcome.written:
        return UpdateOutcome(None, outcome.findings)
    try:
        read = _read_back(boundary, updated, old_path)
    except RecordError as refusal:
        return UpdateOutcome(None, _finding(refusal))
    if read is None:
        return UpdateOutcome(
            None, (error(READ_BACK, documents.decision_path(updated.file_name), _READ_BACK),)
        )
    return UpdateOutcome(read, (), tuple(rewrites))


def update_decision(boundary: WriteBoundary, update: DecisionUpdate) -> UpdateOutcome:
    """Change one decision as `update` says, through `boundary`: a retitle, a status change, a slug rename, or
    any of them at once, in one write session and one record transaction under the project lock. A slug that
    changes renames the file and rewrites the links to it in the project's `design/` documents (`rewrite_links`),
    in that same transaction. The decision keeps its id. The result is the decision read back from disk.

    The call is refused, and nothing is written, for an id no file holds (`flow.decision.unknown`), a decision
    that doesn't read, a change the decision contract or its file name rule refuses, a `superseded` status
    with no replacing decision a file holds, and a file that changed after the call read it
    (`flow.write.conflict`)."""
    try:
        with boundary.write(_linked_files) as session:
            return _update(boundary, session, update)
    except JournalRefusedError as refusal:
        return UpdateOutcome(None, _finding(refusal))
    except (FlowFileError, RecordTooLargeError) as failure:
        return UpdateOutcome(None, _finding(failure))
