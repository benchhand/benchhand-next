# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Guide fragments: a ``FlowGuideFragment`` resolved to a file and a heading, read only inside the shipped guide
folder (spec 008, B5; FR-021, FR-050, FR-052; research R15; security review S3, CWE-22 and CWE-59; critique C7).

A fragment such as ``guides/parts.md#part-unit`` is a path relative to the shipped ``flow.yaml`` and an optional
heading anchor. ``resolve`` splits the two after checking the fragment against the contract's
``FlowGuideFragment`` pattern, so ``..``, an absolute path or a stray character is refused before any file is
looked at. ``GuideReader`` then opens the file, or the tool notes ``tools.md``, and slices the section under the
heading.

Containment reuses spec 011's ``open_contained``: ``os.path.realpath`` resolves the path, links followed, and it
must lie under the root; the file is then opened from a descriptor of the root's folder one part at a time with
``O_NOFOLLOW``, and ``fstat`` must show a regular file, so there is no check-then-open race. Its roots are those
of a ``CallContext``; this module builds one whose only root is the guide folder (for a fragment or the notes)
or the package folder (for the flow), and containment reads no other field of it. The one check added here is
that the guide folder itself resolves to ``<package>/<flow folder>/guides``, so a guide folder linked out of
the package is refused, and each read path reported is the file's true place in the package.

Each file read goes once to the reader's sink as a ``ReportedInput`` of spec 011 under the named root
``package``, its path relative to the package folder. The ``flow.guide`` binding (bead ``bhn-itwi``) hands them
to the call's ``ToolReport``. A path that leaves the folder, a link out, a missing or unreadable file, or a
heading the file lacks raises ``FragmentInvalid``: status ``error`` with ``guide.fragment_invalid``, whose
message is fixed and quotes no path, heading, file content or OS error text, only the errno name. No default
text stands in. The shipped flow is not a guide file, so a failed read of it carries spec 011's
``InputOutsideRoots`` or the ``OSError`` itself, which the guide service maps.

Stated limits, for one person on their own machine (spec 003, FR-063):

- ``os.path.realpath`` lstats and reads links along a link's target, which may lie outside the folder. It
  opens nothing there and reads no byte of any file.
- The package folder is trusted not to change during a call: the check that the guide folder is the package's
  own and the open are separate steps, so a swap of the guide folder between them is not caught here. Within
  the guide folder, a swap is caught by spec 011's open.
- A guide file's size is not bounded: it is package data, not user input.
- Where two headings share a slug, the first is the one an anchor names.
"""

from __future__ import annotations

import errno
import os
import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import violations
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus

import benchhand_core
from benchhand_core.flow.loader import FLOW_SCHEMA
from benchhand_core.middleware.containment import InputOutsideRoots, NamedRoot, open_contained
from benchhand_core.middleware.step import CallContext, InputHandle, ReportedInput, Surface
from benchhand_core.record.finding import Finding, Severity

__all__ = [
    "FRAGMENT_INVALID",
    "SHIPPED_FLOW",
    "TOOL_NOTES",
    "FragmentInvalid",
    "FragmentTarget",
    "GuidePackage",
    "GuideReader",
    "PackageReadSink",
    "resolve",
    "section",
    "slug",
]

FRAGMENT_INVALID = "guide.fragment_invalid"
"""A fragment or tool-notes path outside the guide folder, or a heading the file lacks (data-model.md)."""
SHIPPED_FLOW = "flow/data/flow.yaml"
"""The shipped flow, relative to the package folder. A fragment is relative to its folder."""
TOOL_NOTES = "tools.md"
"""The tool notes, one heading per tool name, in the guide folder (FR-032)."""

_GUIDES = "guides"
_FRAGMENT_DEF = f"{FLOW_SCHEMA}#/$defs/FlowGuideFragment"
_FRAGMENT_SUBJECT = "guide fragment"
_NOTES_SUBJECT = "tool notes"
_NOT_A_FRAGMENT = "A guide fragment is not a Markdown file under guides/ with an optional heading anchor."
_OUTSIDE = "A guide file is not a regular file inside the shipped guide folder."
_UNREADABLE = "A guide file could not be read ({errno})."
_NOT_TEXT = "A guide file is not UTF-8 text."
_NO_HEADING = "A guide file holds no heading for the anchor it was asked for."

_HEADING = re.compile(r"(#{1,6}) +(.+?)")
_FENCE = "```"

type PackageReadSink = Callable[[ReportedInput], None]
"""Where a reader reports each package file it read: spec 011's ``ReportedInput``, under ``package``."""


class FragmentInvalid(Exception):
    """A guide file that may not be read or lacks its heading; ``finding`` is its ``guide.fragment_invalid``,
    which the guide service returns on a result of status ``status``."""

    status = EnvelopeStatus.error

    def __init__(self, subject: str, message: str) -> None:
        super().__init__(message)
        fields = {"code": FRAGMENT_INVALID, "severity": Severity.error.value, "subject": subject}
        self.finding = Finding.model_validate(fields | {"message": message})


@dataclass(frozen=True)
class FragmentTarget:
    """A fragment resolved: its file relative to the guide folder with ``/`` separators, and its heading anchor,
    or None for the whole file."""

    file: str
    anchor: str | None


@dataclass(frozen=True)
class GuidePackage:
    """The package folder, the named root ``package``, and the shipped flow's path inside it."""

    root: Path
    flow: str = SHIPPED_FLOW

    @classmethod
    def shipped(cls) -> GuidePackage:
        """The installed ``benchhand_core`` package and its shipped flow."""
        return cls(root=Path(benchhand_core.__file__).parent)

    @property
    def guides(self) -> str:
        """The guide folder relative to the package folder: ``guides/`` beside the flow."""
        return posixpath.join(posixpath.dirname(self.flow), _GUIDES)


def resolve(fragment: str) -> FragmentTarget:
    """Split ``fragment`` into its file and its heading anchor, or raise ``FragmentInvalid`` when it breaks the
    contract's ``FlowGuideFragment`` pattern. No file is looked at."""
    if violations(_FRAGMENT_DEF, fragment):
        raise FragmentInvalid(_FRAGMENT_SUBJECT, _NOT_A_FRAGMENT)
    path, _, anchor = fragment.partition("#")
    return FragmentTarget(file=path.removeprefix(f"{_GUIDES}/"), anchor=anchor or None)


def slug(heading: str) -> str:
    """The anchor of a heading, as Markdown renderers write it: the text stripped and lower-cased, every character
    other than a word character, whitespace, ``-`` or ``_`` dropped, and each whitespace character made a
    hyphen."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", heading.strip().lower()))


def section(text: str, anchor: str) -> str | None:
    """The section of ``text`` under the first heading whose slug is ``anchor``: from that heading's line up to
    the next heading of the same or a higher level, or the end. A line inside a fenced block is never a heading.
    None when no heading has that slug."""
    lines = text.splitlines(keepends=True)
    start, level = -1, 0
    for index, depth, title in _headings(lines):
        if start < 0:
            if slug(title) == anchor:
                start, level = index, depth
        elif depth <= level:
            return "".join(lines[start:index])
    return "".join(lines[start:]) if start >= 0 else None


def _headings(lines: list[str]) -> Iterator[tuple[int, int, str]]:
    """Each ATX heading of ``lines`` outside a fenced block: its line index, its level and its text."""
    inside = False
    for index, line in enumerate(lines):
        bare = (line.splitlines() or [""])[0]
        if bare.startswith(_FENCE):
            inside = not inside
        elif not inside and (match := _HEADING.fullmatch(bare)):
            yield index, len(match[1]), match[2]


class GuideReader:
    """Reads the shipped flow, guide fragments and tool notes of one package for one call, reporting each file
    once to ``sink`` the first time it is read."""

    def __init__(self, package: GuidePackage, sink: PackageReadSink) -> None:
        self._package = package
        self._sink = sink
        self._read: dict[str, bytes] = {}

    def flow(self) -> bytes:
        """The bytes of the shipped flow, opened inside the package folder. A refusal raises spec 011's
        ``InputOutsideRoots``, and an OS error its ``OSError``."""
        root = os.path.realpath(self._package.root)
        return self._read_under(root, os.path.join(root, self._package.flow), "")

    def fragment(self, fragment: str) -> str:
        """The text of ``fragment``: the section under its anchor, or the whole file without one."""
        target = resolve(fragment)
        text = self._guide_text(target.file, _FRAGMENT_SUBJECT)
        return text if target.anchor is None else _section_of(text, target.anchor, _FRAGMENT_SUBJECT)

    def tool_note(self, tool: str) -> str:
        """The section of the tool notes under the heading of ``tool``'s name."""
        return _section_of(self._guide_text(TOOL_NOTES, _NOTES_SUBJECT), slug(tool), _NOTES_SUBJECT)

    def _guide_text(self, file: str, subject: str) -> str:
        folder = self._guide_folder()
        if folder is None:
            raise FragmentInvalid(subject, _OUTSIDE)
        try:
            data = self._read_under(folder, os.path.join(folder, file), self._package.guides)
        except InputOutsideRoots:
            raise FragmentInvalid(subject, _OUTSIDE) from None
        except OSError as failure:
            name = errno.errorcode.get(failure.errno or 0, "OSError")
            raise FragmentInvalid(subject, _UNREADABLE.format(errno=name)) from None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise FragmentInvalid(subject, _NOT_TEXT) from None

    def _guide_folder(self) -> str | None:
        """The guide folder, links resolved, when it is the package's own ``guides/`` beside the flow."""
        root = os.path.realpath(self._package.root)
        own = os.path.join(root, *self._package.guides.split("/"))
        resolved = os.path.realpath(os.path.join(self._package.root, self._package.guides))
        return resolved if resolved == own else None

    def _read_under(self, folder: str, path: str, prefix: str) -> bytes:
        """Open ``path`` inside ``folder`` alone, read it whole, and report it the first time under ``package``
        at ``prefix`` joined to its path inside ``folder``."""
        contained = open_contained(path, _only_root(folder))
        reported = posixpath.join(prefix, contained.path) if prefix else contained.path
        with InputHandle(contained.handle) as handle:
            if reported in self._read:
                return self._read[reported]
            data = handle.read()
            digest = handle.hexdigest()
        self._read[reported] = data
        self._sink(ReportedInput(root=NamedRoot.package, path=reported, sha256=digest))
        return data


def _section_of(text: str, anchor: str, subject: str) -> str:
    found = section(text, anchor)
    if found is None:
        raise FragmentInvalid(subject, _NO_HEADING)
    return found


def _only_root(folder: str) -> CallContext:
    """A context whose one allowed root is ``folder``, as ``package``. Containment reads only the roots, so the
    call fields are placeholders."""
    return CallContext(
        project_root=None,
        session_id="",
        call_id="",
        benchhand_version="",
        surface=Surface.cli,
        package_root=Path(folder),
    )
