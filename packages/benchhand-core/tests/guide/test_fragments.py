# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Guide fragments read only inside the guide folder, and each package file reported (spec 008, B5; FR-050,
FR-052; security review S3; critique C7; task review T10)."""

from __future__ import annotations

import hashlib
import io
import os
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.guide.fragments import (
    FRAGMENT_INVALID,
    SHIPPED_FLOW,
    FragmentInvalid,
    GuidePackage,
    GuideReader,
    resolve,
    slug,
)
from benchhand_core.middleware.containment import NamedRoot
from benchhand_core.middleware.step import ReportedInput

SECRET = "outside-secret.md"
"""The name of the file outside the guide folder. An open of any path ending in it is an open outside."""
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
    return Tree(package=package, guides=guides, outside=outside)


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every path handed to ``os.open`` or ``io.open`` while the test runs, as given."""
    seen: list[str] = []
    real_os_open, real_io_open = os.open, io.open

    def os_spy(path: Any, *args: Any, **kwargs: Any) -> int:
        seen.append(os.fspath(path))
        return real_os_open(path, *args, **kwargs)

    def io_spy(path: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(os.fspath(path) if not isinstance(path, int) else "")
        return real_io_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", os_spy)
    monkeypatch.setattr(io, "open", io_spy)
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


def opened_outside(opened: list[str], *names: str) -> list[str]:
    return [path for path in opened if path.endswith((SECRET, *names))]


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


@pytest.mark.parametrize(
    "fragment",
    [
        pytest.param("../outside/" + SECRET, id="dot-dot"),
        pytest.param("guides/../../../../outside/" + SECRET, id="dot-dot-under-guides"),
        pytest.param("absolute", id="absolute"),
        pytest.param("guides/", id="no-file"),
    ],
)
def test_fragment_path_escape_refused(tree: Tree, opened: list[str], fragment: str) -> None:
    given = str(tree.outside / SECRET) if fragment == "absolute" else fragment
    guide = reader(tree)
    refused(lambda: guide.fragment(given), tree)
    refused(lambda: resolve(given), tree)
    assert opened_outside(opened) == []


@pytest.mark.parametrize("link", ["file", "folder"])
def test_fragment_symlink_escape_refused(tree: Tree, opened: list[str], link: str) -> None:
    if link == "file":
        (tree.guides / "linked.md").symlink_to(tree.outside / SECRET)
        fragment = "guides/linked.md#part-unit"
    else:
        (tree.guides / "linked").symlink_to(tree.outside, target_is_directory=True)
        fragment = f"guides/linked/{SECRET.removesuffix('.md')}.md#part-unit"
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(lambda: guide.fragment(fragment), tree)
    assert opened_outside(opened, "linked.md") == []
    assert reads == []


def test_fragment_inside_link_is_read_as_its_target(tree: Tree) -> None:
    (tree.guides / "alias.md").symlink_to(tree.guides / "parts.md")
    reads: list[ReportedInput] = []
    assert reader(tree, reads.append).fragment("guides/alias.md#light-review").startswith("## Light review")
    assert [read.path for read in reads] == ["flow/data/guides/parts.md"]


def test_guide_folder_linked_out_of_the_package_refused(tree: Tree, opened: list[str]) -> None:
    moved = tree.outside / "guides"
    tree.guides.rename(moved)
    tree.guides.symlink_to(moved, target_is_directory=True)
    guide = reader(tree)
    refused(lambda: guide.fragment("guides/parts.md"), tree)
    refused(lambda: guide.tool_note("flow.guide"), tree)
    assert opened_outside(opened, "parts.md", "tools.md") == []


def test_tools_notes_symlink_escape_refused(tree: Tree, opened: list[str]) -> None:
    (tree.guides / "tools.md").unlink()
    (tree.guides / "tools.md").symlink_to(tree.outside / "tools.md")
    reads: list[ReportedInput] = []
    guide = reader(tree, reads.append)
    refused(lambda: guide.tool_note("flow.guide"), tree)
    assert opened_outside(opened, "tools.md") == []
    assert reads == []


def test_missing_heading_refused(tree: Tree) -> None:
    guide = reader(tree)
    refused(lambda: guide.fragment("guides/parts.md#no-such-heading"), tree)
    # A heading-like line inside a fenced block is no heading.
    (tree.guides / "fenced.md").write_text("# Top\n\n```\n## Hidden\n```\n", encoding="utf-8")
    refused(lambda: guide.fragment("guides/fenced.md#hidden"), tree)
    refused(lambda: guide.tool_note("job.run"), tree)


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
