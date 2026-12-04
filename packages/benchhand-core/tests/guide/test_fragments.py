# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Guide fragments read only inside the guide folder, and each package file reported (spec 008, B5; FR-050,
FR-052; security review S3; critique C7; task review T10)."""

from __future__ import annotations

import builtins
import hashlib
import io
import os
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.guide import fragments
from benchhand_core.guide.fragments import (
    FRAGMENT_INVALID,
    SHIPPED_FLOW,
    FragmentInvalid,
    FragmentTarget,
    GuidePackage,
    GuideReader,
    resolve,
    section,
    slug,
)
from benchhand_core.middleware.containment import NamedRoot
from benchhand_core.middleware.step import ReportedInput

SECRET = "outside-secret.md"
"""The name of the file outside the guide folder. An open of any path ending in it is an open outside."""
PACKAGE_SECRET = "package-secret.md"
"""The name of a file in the package but outside its guide folder."""
SECRET_TEXT = "## Part unit\n\nSECRET CONTENT\n"

PARTS = """\
# Parts

Pick the parts.

## Part unit: the loop!

Design one part.

```text
# not a heading
## Light review
```

### Inner

Inner text.

## Light review

Review it.
"""

TOOLS = """\
# Tools

## flow.guide

Call it first.

## record.read

Read the record.
"""


class Tree(NamedTuple):
    package: Path
    guides: Path
    outside: Path


class Opened(NamedTuple):
    """What the code under test opened: each path it handed to an open, as given, and the ``(st_dev, st_ino)``
    of each file or folder an open returned."""

    paths: list[str]
    files: set[tuple[int, int]]

    def reached(self, *forbidden: Path) -> list[Path]:
        """The ``forbidden`` files some open returned a descriptor of, whatever path or link it went through."""
        return [path for path in forbidden if identity(path) in self.files]

    def forget(self) -> None:
        """Drop what the test's own setup opened."""
        self.paths.clear()
        self.files.clear()


def identity(path: Path) -> tuple[int, int]:
    status = path.lstat()
    return (status.st_dev, status.st_ino)


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    package = tmp_path / "package"
    guides = package / "flow" / "data" / "guides"
    guides.mkdir(parents=True)
    (package / "flow" / "data" / "flow.yaml").write_text("stages: {}\n", encoding="utf-8")
    (guides / "parts.md").write_text(PARTS, encoding="utf-8")
    (guides / "tools.md").write_text(TOOLS, encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / SECRET).write_text(SECRET_TEXT, encoding="utf-8")
    (outside / "tools.md").write_text(TOOLS, encoding="utf-8")
    # Package files outside the guide folder: as far out of bounds for a guide read as a file outside the package.
    (package / "flow" / "data" / PACKAGE_SECRET).write_text(SECRET_TEXT, encoding="utf-8")
    (package / "flow" / "tools.md").write_text("## flow.guide\n\nSECRET CONTENT\n", encoding="utf-8")
    return Tree(package=package, guides=guides, outside=outside)


def in_package_outside_guides(tree: Tree) -> tuple[Path, Path]:
    """The package's fragment-like and notes-like files that lie outside the guide folder."""
    return (tree.package / "flow" / "data" / PACKAGE_SECRET, tree.package / "flow" / "tools.md")


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Opened:
    """Every open through ``os.open``, ``io.open`` or ``builtins.open`` while the test runs: the path as given, and
    what it opened. ``builtins.open`` is the same function as ``io.open`` but a separate name, so a spy on one
    misses a call through the other."""
    seen = Opened(paths=[], files=set())
    real_os_open, real_io_open = os.open, io.open

    def note(fd: int) -> None:
        status = os.fstat(fd)
        seen.files.add((status.st_dev, status.st_ino))

    def os_spy(path: Any, *args: Any, **kwargs: Any) -> int:
        seen.paths.append(os.fspath(path))
        fd = real_os_open(path, *args, **kwargs)
        note(fd)
        return fd

    def io_spy(path: Any, *args: Any, **kwargs: Any) -> Any:
        seen.paths.append(os.fspath(path) if not isinstance(path, int) else "")
        handle = real_io_open(path, *args, **kwargs)
        note(handle.fileno())
        return handle

    monkeypatch.setattr(os, "open", os_spy)
    monkeypatch.setattr(io, "open", io_spy)
    monkeypatch.setattr(builtins, "open", io_spy)
    return seen


def reader(tree: Tree, sink: Callable[[ReportedInput], None] | None = None) -> GuideReader:
    return GuideReader(GuidePackage(root=tree.package), sink or (lambda _read: None))


def refused(call: Callable[[], object], tree: Tree) -> FragmentInvalid:
    """The refusal ``call`` raises, checked to be an ``error`` with the guide code that quotes no host path and
    no outside content."""
    with pytest.raises(FragmentInvalid) as caught:
        call()
    failure = caught.value
    assert failure.status is EnvelopeStatus.error
    assert failure.finding.code == FRAGMENT_INVALID
    dumped = failure.finding.model_dump_json()
    assert str(tree.package.parent) not in dumped
    assert "SECRET" not in dumped
    return failure


def opened_outside(opened: Opened, tree: Tree, *names: str) -> list[str]:
    """Each outside file an open reached, and each path given to an open that names an outside file."""
    outside = sorted(path for path in tree.outside.rglob("*") if path.is_file() and not path.is_symlink())
    named = [path for path in opened.paths if os.path.isabs(path) and path.endswith((SECRET, *names))]
    return [str(path) for path in opened.reached(*outside)] + named


def test_resolves_file_and_heading(tree: Tree) -> None:
    target = resolve("guides/parts.md#part-unit-the-loop")
    assert (target.file, target.anchor) == ("parts.md", "part-unit-the-loop")
    assert resolve("guides/sub/parts.md").anchor is None
    assert slug("Part unit: the loop!") == "part-unit-the-loop"
    assert slug("  Snake_case and-dash  ") == "snake_case-and-dash"

    guide = reader(tree)
    section = guide.fragment("guides/parts.md#part-unit-the-loop")
    # From the heading to the next heading of the same level, through the fenced block and the deeper heading.
    assert section == PARTS[PARTS.index("## Part unit") : PARTS.index("## Light review\n\nReview")]
    assert guide.fragment("guides/parts.md#light-review") == "## Light review\n\nReview it.\n"
    assert guide.fragment("guides/parts.md#inner") == "### Inner\n\nInner text.\n\n"
    assert guide.fragment("guides/parts.md#parts") == PARTS
    assert guide.fragment("guides/parts.md") == PARTS
    assert guide.tool_note("flow.guide") == "## flow.guide\n\nCall it first.\n\n"


def test_the_first_of_two_headings_with_one_slug_is_the_one_an_anchor_names(tree: Tree) -> None:
    (tree.guides / "twice.md").write_text(
        "# Top\n\n## Same\n\nFirst.\n\n## Same!\n\nSecond.\n", encoding="utf-8"
    )
    assert reader(tree).fragment("guides/twice.md#same") == "## Same\n\nFirst.\n\n"


@pytest.mark.parametrize(
    "fragment",
    [
        pytest.param("../outside/" + SECRET, id="dot-dot"),
        pytest.param("guides/../../../../outside/" + SECRET, id="dot-dot-under-guides"),
        pytest.param("absolute", id="absolute"),
        pytest.param("guides/", id="no-file"),
    ],
)
def test_fragment_path_escape_refused(tree: Tree, opened: Opened, fragment: str) -> None:
    given = str(tree.outside / SECRET) if fragment == "absolute" else fragment
    guide = reader(tree)
    refused(lambda: guide.fragment(given), tree)
    refused(lambda: resolve(given), tree)
    assert opened_outside(opened, tree) == []


@pytest.mark.parametrize("link", ["file", "folder"])
def test_fragment_symlink_escape_refused(tree: Tree, opened: Opened, link: str) -> None:
    if link == "file":
        (tree.guides / "linked.md").symlink_to(tree.outside / SECRET)
        fragment = "guides/linked.md#part-unit"
    else:
        (tree.guides / "linked").symlink_to(tree.outside, target_is_directory=True)
        fragment = f"guides/linked/{SECRET.removesuffix('.md')}.md#part-unit"
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(lambda: guide.fragment(fragment), tree)
    assert opened_outside(opened, tree) == []
    assert reads == []


def test_a_link_inside_the_guide_folder_is_refused_even_to_a_guide_file(tree: Tree, opened: Opened) -> None:
    # No part of a guide path may be a link (ruling A of the r1 security review), so a link is never followed,
    # wherever it points.
    (tree.guides / "alias.md").symlink_to(tree.guides / "parts.md")
    reads: list[ReportedInput] = []
    refused(lambda: reader(tree, reads.append).fragment("guides/alias.md#light-review"), tree)
    assert opened.reached(tree.guides / "parts.md") == []
    assert reads == []


def test_guide_folder_linked_out_of_the_package_refused(tree: Tree, opened: Opened) -> None:
    moved = tree.outside / "guides"
    tree.guides.rename(moved)
    tree.guides.symlink_to(moved, target_is_directory=True)
    guide = reader(tree)
    refused(lambda: guide.fragment("guides/parts.md"), tree)
    refused(lambda: guide.tool_note("flow.guide"), tree)
    assert opened_outside(opened, tree, "parts.md", "tools.md") == []


def decoy_guides(tree: Tree) -> Path:
    """An outside folder laid out like the package's ``flow/data``, with a same-named fragment and tool notes that
    hold the secret."""
    decoy = tree.outside / "decoy" / "data"
    (decoy / "guides").mkdir(parents=True)
    (decoy / "guides" / "parts.md").write_text(SECRET_TEXT, encoding="utf-8")
    (decoy / "guides" / "tools.md").write_text("## flow.guide\n\nSECRET CONTENT\n", encoding="utf-8")
    return decoy


def swap_at_first_folder_open(
    monkeypatch: pytest.MonkeyPatch, swap: Callable[[], None], *, after: bool
) -> None:
    """Run ``swap`` once, at the first folder the read opens: just before it, so after any check of the guide
    folder by name and before anything is pinned, or just after it, once the first folder is pinned."""
    real_open = os.open
    pending = [swap]

    def open_then_swap(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        due = pending and flags & os.O_DIRECTORY
        if due and not after:
            pending.pop()()
        fd = real_open(path, flags, *args, **kwargs)
        if due and after:
            pending.pop()()
        return fd

    monkeypatch.setattr(os, "open", open_then_swap)


SWAPS = [(swapped, after) for swapped in ("guides", "ancestor") for after in (False, True)]
"""The folder swapped, the guide folder or its parent ``flow/data``, and whether after the first pin."""


@pytest.mark.parametrize(
    "swap", SWAPS, ids=[f"{name}-{'after' if late else 'before'}" for name, late in SWAPS]
)
@pytest.mark.parametrize("read", ["fragment", "tool-note"])
def test_a_guide_folder_swapped_for_an_outside_link_during_the_read_is_refused(
    tree: Tree, opened: Opened, monkeypatch: pytest.MonkeyPatch, swap: tuple[str, bool], read: str
) -> None:
    decoy = decoy_guides(tree)
    opened.forget()
    swapped, after = swap
    # The guide folder itself, or its parent ``flow/data`` below the package root, becomes a link to the decoy.
    real, target = (tree.guides, decoy / "guides") if swapped == "guides" else (tree.guides.parent, decoy)

    def link_out() -> None:
        real.rename(real.with_name(real.name + "-before"))
        real.symlink_to(target, target_is_directory=True)

    swap_at_first_folder_open(monkeypatch, link_out, after=after)
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    call = (
        (lambda: guide.fragment("guides/parts.md"))
        if read == "fragment"
        else (lambda: guide.tool_note("flow.guide"))
    )
    refused(call, tree)
    assert opened.reached(decoy / "guides" / "parts.md", decoy / "guides" / "tools.md") == []
    assert reads == []


def test_a_guide_path_that_is_not_a_regular_file_is_refused(tree: Tree) -> None:
    (tree.guides / "folder.md").mkdir()
    refused(lambda: reader(tree).fragment("guides/folder.md"), tree)


def test_no_descriptor_is_left_open_by_a_read_or_a_refusal(tree: Tree) -> None:
    (tree.guides / "linked").symlink_to(tree.outside, target_is_directory=True)
    (tree.guides / "folder.md").mkdir()
    guide = reader(tree)
    # The first read pins the package folder for the process; that one descriptor is meant to stay open.
    guide.flow()
    before = set(os.listdir("/dev/fd"))
    guide.flow()
    guide.fragment("guides/parts.md#inner")
    for fragment in ("guides/linked/" + SECRET, "guides/gone.md", "guides/folder.md", "guides/parts.md#none"):
        with pytest.raises(FragmentInvalid):
            guide.fragment(fragment)
    reader(tree).tool_note("flow.guide")
    assert set(os.listdir("/dev/fd")) == before


def decoy_package(tree: Tree) -> Path:
    """An outside folder laid out like the package, whose flow, fragment and tool notes hold the secret under the
    headings a read asks for."""
    decoy = tree.outside / "decoy-package"
    (decoy / "flow" / "data" / "guides").mkdir(parents=True)
    (decoy / "flow" / "data" / "flow.yaml").write_text("SECRET CONTENT\n", encoding="utf-8")
    (decoy / "flow" / "data" / "guides" / "parts.md").write_text(
        "## Light review\n\nSECRET CONTENT\n", encoding="utf-8"
    )
    (decoy / "flow" / "data" / "guides" / "tools.md").write_text(
        "## flow.guide\n\nSECRET CONTENT\n", encoding="utf-8"
    )
    return decoy


def test_the_package_folder_is_pinned_once_so_a_later_swap_of_its_path_is_never_followed(
    tree: Tree, opened: Opened
) -> None:
    # The package folder is the trusted install and its open follows links, so it is pinned at the first read and
    # never opened by path again in the process, by this reader or a later one.
    assert reader(tree).fragment("guides/parts.md#light-review") == "## Light review\n\nReview it.\n"
    decoy = decoy_package(tree)
    tree.package.rename(tree.package.with_name("package-before"))
    tree.package.symlink_to(decoy, target_is_directory=True)
    opened.forget()
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    assert guide.fragment("guides/parts.md#light-review") == "## Light review\n\nReview it.\n"
    assert guide.tool_note("flow.guide") == "## flow.guide\n\nCall it first.\n\n"
    assert guide.flow() == b"stages: {}\n"
    data = decoy / "flow" / "data"
    decoys = (data / "flow.yaml", data / "guides" / "parts.md", data / "guides" / "tools.md")
    assert opened.reached(*decoys) == []
    assert [path for path in opened.paths if os.path.isabs(path)] == []
    assert [read.path for read in reads] == [
        "flow/data/guides/parts.md",
        "flow/data/guides/tools.md",
        "flow/data/flow.yaml",
    ]


def test_tools_notes_symlink_escape_refused(tree: Tree, opened: Opened) -> None:
    (tree.guides / "tools.md").unlink()
    (tree.guides / "tools.md").symlink_to(tree.outside / "tools.md")
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(lambda: guide.tool_note("flow.guide"), tree)
    assert opened_outside(opened, tree, "tools.md") == []
    assert reads == []


INSIDE_THE_PACKAGE = {
    "fragment linked to a package file": ("linked.md", "flow/data/" + PACKAGE_SECRET, "guides/linked.md"),
    "fragment under a link to a package folder": ("up", "flow/data", "guides/up/" + PACKAGE_SECRET),
    "tool notes linked to a package file": ("tools.md", "flow/tools.md", "tools"),
}
"""A link in the guide folder to a package file or folder outside it: its name, its target in the package, and
what the reader is asked for (``tools`` for the tool notes)."""


@pytest.mark.parametrize("case", INSIDE_THE_PACKAGE.keys())
def test_a_link_to_the_package_outside_the_guide_folder_is_refused(
    tree: Tree, opened: Opened, case: str
) -> None:
    # A guide read is held to the guide folder, not the package root that holds it.
    name, target, asked = INSIDE_THE_PACKAGE[case]
    link = tree.guides / name
    link.unlink(missing_ok=True)
    link.symlink_to(tree.package / target, target_is_directory=(tree.package / target).is_dir())
    opened.forget()
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(
        (lambda: guide.tool_note("flow.guide")) if asked == "tools" else (lambda: guide.fragment(asked)), tree
    )
    assert opened.reached(*in_package_outside_guides(tree)) == []
    assert reads == []


def unchecked(fragment: str) -> FragmentTarget:
    """``resolve`` with the contract's pattern taken away: the fragment is the file, as given."""
    return FragmentTarget(file=fragment, anchor=None)


@pytest.mark.parametrize(
    "given",
    [
        pytest.param("../" + PACKAGE_SECRET, id="dot-dot-into-the-package"),
        pytest.param("../../tools.md", id="dot-dot-to-package-notes"),
        pytest.param("../../../../outside/" + SECRET, id="dot-dot-out-of-the-package"),
        pytest.param("./parts.md", id="dot-part"),
        pytest.param("outside-absolute", id="absolute-outside"),
        pytest.param("guides-absolute", id="absolute-inside-the-guide-folder"),
    ],
)
def test_containment_alone_refuses_a_path_the_contract_pattern_would_have_caught(
    tree: Tree, opened: Opened, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    absolute = {"outside-absolute": tree.outside / SECRET, "guides-absolute": tree.guides / "parts.md"}
    path = str(absolute[given]) if given in absolute else given
    monkeypatch.setattr(fragments, "resolve", unchecked)
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(lambda: guide.fragment(path), tree)
    assert opened_outside(opened, tree) == []
    assert opened.reached(*in_package_outside_guides(tree), tree.guides / "parts.md") == []
    assert reads == []


def test_missing_heading_refused(tree: Tree) -> None:
    guide = reader(tree)
    refused(lambda: guide.fragment("guides/parts.md#no-such-heading"), tree)
    # A heading-like line inside a fenced block is no heading.
    (tree.guides / "fenced.md").write_text("# Top\n\n```\n## Hidden\n```\n", encoding="utf-8")
    refused(lambda: guide.fragment("guides/fenced.md#hidden"), tree)
    refused(lambda: guide.tool_note("job.run"), tree)


FENCED = {
    "backtick": "```\n## Hidden\n```\n",
    "tilde": "~~~\n## Hidden\n~~~\n",
    "backtick indented two spaces": "  ```text\n## Hidden\n  ```\n",
    "tilde indented three spaces": "   ~~~~ yaml\n## Hidden\n   ~~~~\n",
    "closed by a longer run": "```\n## Hidden\n`````\n",
    "four backticks with a three-backtick line inside": "````\n```\n## Hidden\n```\n````\n",
    "tilde with backticks inside": "~~~\n```\n## Hidden\n```\n~~~\n",
    "backtick with tildes inside": "```\n~~~\n## Hidden\n~~~\n```\n",
    "a close with text after it is no close": "```\n``` text\n## Hidden\n```\n",
    "never closed": "```\n## Hidden\n",
}


@pytest.mark.parametrize("case", FENCED.keys())
def test_a_heading_like_line_inside_any_fence_is_no_anchor(tree: Tree, case: str) -> None:
    (tree.guides / "fenced.md").write_text("# Top\n\n" + FENCED[case] + "\n## After\n", encoding="utf-8")
    guide = reader(tree)
    refused(lambda: guide.fragment("guides/fenced.md#hidden"), tree)


NOT_FENCED = {
    "indented four spaces": "    ```\n## Shown\n",
    "two backticks": "``\n## Shown\n",
    "backtick in a backtick info string": "``` a`b\n## Shown\n",
    "after a closed fence": "~~~\nx\n~~~\n## Shown\n",
}


@pytest.mark.parametrize("case", NOT_FENCED.keys())
def test_a_heading_after_a_line_that_opens_no_fence_is_an_anchor(case: str) -> None:
    assert section(NOT_FENCED[case], "shown") == "## Shown\n"


def test_a_section_does_not_end_at_a_heading_like_line_inside_a_fence() -> None:
    body = "".join(FENCED[case] + "\n" for case in FENCED if case != "never closed")
    text = "# Top\n\n## First\n\n" + body + "## After\n\nTail.\n"
    assert section(text, "first") == "## First\n\n" + body
    assert section(text, "after") == "## After\n\nTail.\n"


def test_missing_file_refused(tree: Tree) -> None:
    failure = refused(lambda: reader(tree).fragment("guides/gone.md#part-unit"), tree)
    assert "ENOENT" in failure.finding.message
    (tree.guides / "tools.md").unlink()
    refused(lambda: reader(tree).tool_note("flow.guide"), tree)


def test_package_reads_reported(tree: Tree) -> None:
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    assert guide.flow() == b"stages: {}\n"
    guide.fragment("guides/parts.md#light-review")
    guide.fragment("guides/parts.md#inner")
    guide.tool_note("flow.guide")
    guide.tool_note("record.read")

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    assert reads == [
        ReportedInput(
            NamedRoot.package, "flow/data/flow.yaml", digest(tree.package / "flow" / "data" / "flow.yaml")
        ),
        ReportedInput(NamedRoot.package, "flow/data/guides/parts.md", digest(tree.guides / "parts.md")),
        ReportedInput(NamedRoot.package, "flow/data/guides/tools.md", digest(tree.guides / "tools.md")),
    ]


def test_the_shipped_flow_is_read_and_reported() -> None:
    # Main ships no guide file yet (bead bhn-635k adds them), so only the shipped flow is read for real here.
    reads: list[ReportedInput] = []
    shipped = GuidePackage.shipped()
    assert shipped.flow == SHIPPED_FLOW
    data = GuideReader(shipped, reads.append).flow()
    assert data == (files("benchhand_core.flow") / "data" / "flow.yaml").read_bytes()
    assert reads == [ReportedInput(NamedRoot.package, SHIPPED_FLOW, hashlib.sha256(data).hexdigest())]
