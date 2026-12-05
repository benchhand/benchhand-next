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

Containment builds on spec 011's. The package folder and every folder above it are the trusted install, such as
a site-packages or virtual-environment path that may itself be a link, so the package folder is pinned once, at
the first read in the process, and that descriptor serves every later read of the flow, a fragment or the tool
notes: a package path swapped afterwards is never looked at again. Everything below the pin is opened without
following a link: the guide folder beneath the pin one part at a time, and the file beneath the guide folder's
descriptor the same way, every part with ``O_NOFOLLOW`` through ``open_beneath`` and ``open_folder_beneath``.
No part of the path below the package folder may be a link, so no name is checked and then opened again: a
guide folder, an ancestor of it below the package folder, or a file swapped for a link at any moment fails the
open, and nothing outside is opened. ``O_NONBLOCK`` keeps a FIFO from blocking the open, and ``fstat`` must show
a regular file before a byte is read, so any other file is refused once it is open. A fragment path has no
``..``, ``.`` or empty part, which containment refuses even without the contract's pattern. Each read path
reported is the file's true place in the package.

Each file read goes once to the reader's sink as a ``ReportedInput`` of spec 011 under the named root
``package``, its path relative to the package folder. The ``flow.guide`` binding (bead ``bhn-itwi``) hands them
to the call's ``ToolReport``. A path that leaves the folder, a link out, a missing or unreadable file, or a
heading the file lacks raises ``FragmentInvalid``: status ``error`` with ``guide.fragment_invalid``, whose
message is fixed and quotes no path, heading, file content or OS error text, only the errno name. No default
text stands in. The shipped flow is not a guide file, so a failed read of it carries spec 011's
``InputOutsideRoots`` or the ``OSError`` itself, which the guide service maps.

Stated limits, for one person on their own machine (spec 003, FR-063). Each needs control of the package tree:

- A hard link in the guide folder to a file elsewhere is read as that file, as no open can tell it apart.
- A device node in the guide folder is opened before ``fstat`` refuses it, and a device driver may ignore
  ``O_NONBLOCK``, so that open can block.
- A guide file's size is not bounded: it is package data, not user input.
"""

from __future__ import annotations

import errno
import os
import posixpath
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import violations
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus

import benchhand_core
from benchhand_core.flow.loader import FLOW_SCHEMA
from benchhand_core.middleware.containment import (
    InputOutsideRoots,
    NamedRoot,
    open_beneath,
    open_folder_beneath,
)
from benchhand_core.middleware.step import InputHandle, ReportedInput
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
_PIN_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_FRAGMENT_DEF = f"{FLOW_SCHEMA}#/$defs/FlowGuideFragment"
_FRAGMENT_SUBJECT = "guide fragment"
_NOTES_SUBJECT = "tool notes"
_NOT_A_FRAGMENT = "A guide fragment is not a Markdown file under guides/ with an optional heading anchor."
_OUTSIDE = "A guide file is not a regular file inside the shipped guide folder."
_UNREADABLE = "A guide file could not be read ({errno})."
_NOT_TEXT = "A guide file is not UTF-8 text."
_NO_HEADING = "A guide file holds no heading for the anchor it was asked for."

_HEADING = re.compile(r"(#{1,6}) +(.+?)")
_FENCE_OPENING = re.compile(r"( {0,3})(`{3,}(?=[^`]*$)|~{3,})(.*)")
"""A fence opens with three or more backticks or tildes, indented by at most three spaces (CommonMark). The info
string of a backtick fence holds no backtick."""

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
    hyphen. Two headings can share a slug. An anchor then names the first of them (see ``section``)."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", heading.strip().lower()))


def section(text: str, anchor: str) -> str | None:
    """The section of ``text`` under the first heading whose slug is ``anchor``: from that heading's line up to
    the next heading of the same or a higher level, or the end. A line inside a fenced block is never a heading:
    a fence is a backtick or tilde fence as CommonMark has it, and only a run of its own character, as long or
    longer, closes it. Where two headings share the slug, the first is the section. None when no heading has that
    slug."""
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
    """Each ATX heading of ``lines`` outside a fenced block: its line index, its level and its text. A fence that
    never closes runs to the end."""
    fence: str | None = None
    for index, line in enumerate(lines):
        bare = (line.splitlines() or [""])[0]
        if fence is not None:
            fence = None if _closes(bare, fence) else fence
        elif opening := _FENCE_OPENING.fullmatch(bare):
            fence = opening[2]
        elif match := _HEADING.fullmatch(bare):
            yield index, len(match[1]), match[2]


def _closes(line: str, fence: str) -> bool:
    """Whether ``line`` closes the fence ``fence`` opened: at most three spaces of indent, a run of the same
    character at least as long, and only spaces or tabs after it."""
    return re.fullmatch(rf" {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*", line) is not None


class GuideReader:
    """Reads the shipped flow, guide fragments and tool notes of one package for one call, reporting each file
    once to ``sink`` the first time it is read."""

    def __init__(self, package: GuidePackage, sink: PackageReadSink) -> None:
        self._package = package
        self._sink = sink
        self._read: dict[str, bytes] = {}

    def flow(self) -> bytes:
        """The bytes of the shipped flow, opened beneath the pinned package folder with no part a link. A refusal
        raises spec 011's ``InputOutsideRoots``, and an OS error its ``OSError``."""
        return self._read_beneath("", self._package.flow)

    def fragment(self, fragment: str) -> str:
        """The text of ``fragment``: the section under its anchor, or the whole file without one."""
        target = resolve(fragment)
        text = self._guide_text(target.file, _FRAGMENT_SUBJECT)
        return text if target.anchor is None else _section_of(text, target.anchor, _FRAGMENT_SUBJECT)

    def tool_note(self, tool: str) -> str:
        """The section of the tool notes under the heading of ``tool``'s name."""
        return _section_of(self._guide_text(TOOL_NOTES, _NOTES_SUBJECT), slug(tool), _NOTES_SUBJECT)

    def _guide_text(self, file: str, subject: str) -> str:
        try:
            data = self._read_beneath(self._package.guides, file)
        except InputOutsideRoots:
            raise FragmentInvalid(subject, _OUTSIDE) from None
        except OSError as failure:
            name = errno.errorcode.get(failure.errno or 0, "OSError")
            raise FragmentInvalid(subject, _UNREADABLE.format(errno=name)) from None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise FragmentInvalid(subject, _NOT_TEXT) from None

    def _read_beneath(self, folder: str, file: str) -> bytes:
        """Open ``file`` beneath the package's ``folder`` (the package folder itself for ``""``), no part a link,
        read it whole, and report it the first time under ``package`` at its path in the package."""
        reported = posixpath.join(folder, file)
        with self._folder(folder) as held, InputHandle(open_beneath(held, file)) as handle:
            if reported in self._read:
                return self._read[reported]
            data = handle.read()
            digest = handle.hexdigest()
        self._read[reported] = data
        self._sink(ReportedInput(root=NamedRoot.package, path=reported, sha256=digest))
        return data

    @contextmanager
    def _folder(self, folder: str) -> Iterator[int]:
        """A descriptor of the package's ``folder``: the package folder's pin, or ``folder`` opened beneath it part
        by part with no part a link. The block's end closes the descriptor it opened, after an error too, and
        never the pin."""
        package = _pinned(self._package.root)
        if not folder:
            yield package
            return
        guides = open_folder_beneath(package, folder)
        try:
            yield guides
        finally:
            os.close(guides)


_PINS: dict[str, int] = {}
"""The pinned package folders of the process, by absolute path: a descriptor opened at the first read and held
until the process ends, never closed, so no read can find it closed under it."""
_PINS_LOCK = threading.Lock()


def _pinned(root: Path) -> int:
    """The process's descriptor of the package folder ``root``, opened at its first use and reused from then on.
    The open follows links: the folder and its ancestors are the trusted install. An open that fails pins
    nothing, and its ``OSError`` propagates."""
    key = os.path.abspath(root)
    with _PINS_LOCK:
        if key not in _PINS:
            _PINS[key] = os.open(key, _PIN_FLAGS)
        return _PINS[key]


def _section_of(text: str, anchor: str, subject: str) -> str:
    found = section(text, anchor)
    if found is None:
        raise FragmentInvalid(subject, _NO_HEADING)
    return found
