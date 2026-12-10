# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The decision update (spec 012, FR-013; bead `bhn-uoi`) on the converted lamp-arm record.

Each test changes a real project folder through `update_decision` and reads the folder back: the decision file,
its new name, the links that cite it, and, for a refusal, that no file changed."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import (
    MAX_SLUG,
    DecisionUpdate,
    RecordStoreDecisionWriter,
    rewrite_links,
    slug_of,
    update_decision,
)
from benchhand_core.flow.findings import CONFLICT, UNKNOWN_DECISION
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError
from benchhand_core.record.model import as_json

DECISIONS = documents.DECISIONS_DIR
PINS = "DR-003-press-fit-pivot-pins.md"
INDEX = f"{DECISIONS}/index.md"
NOTE = f"{documents.PARTS_DIR}/LMP-0001/part.yaml"
CITING = f"{DECISIONS}/DR-005-print-the-petg-parts-in-house-on-a-bambu-lab-h2d.md"


def tree(root: Path) -> dict[str, bytes]:
    """Every file under `root` but the state folder `.benchhand/` (the lock and the transaction counter), by its relative path."""
    found = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    return {path: data for path, data in found.items() if not path.startswith(".benchhand/")}


def boundary(root: Path) -> WriteBoundary:
    return WriteBoundary(root, RecordStoreDecisionWriter())


def cite_pins(root: Path) -> None:
    """A part note and a decision body that link to DR-003's file, and a code span and a fenced block that only
    show its name."""
    with (root / NOTE).open("a", encoding="utf-8") as note:
        note.write(f"# pins: [DR-003](../../decisions/{PINS})\n")
    with (root / CITING).open("a", encoding="utf-8") as body:
        body.write(f"\nSee [the pins]({PINS}#context) and `[x]({PINS})`.\n\n```\n[x]({PINS})\n```\n")


@pytest.fixture
def cited(lamp_arm: Path) -> Path:
    cite_pins(lamp_arm)
    assert PINS in (lamp_arm / INDEX).read_text(encoding="utf-8")
    return lamp_arm


def test_a_retitle_renames_the_file_and_rewrites_every_link_to_it(cited: Path) -> None:
    """FR-013, IR-214: the title and the file name change, the id stays, and each link that cited the old file name
    (the index, a decision body, a part note) cites the new one; the other decisions read as before."""
    before = tree(cited)
    new_name = "DR-003-press-fit-pivot-pins-with-a-shoulder.md"

    outcome = update_decision(
        boundary(cited), DecisionUpdate("DR-003", title="Press-fit pivot pins, with a shoulder")
    )

    assert outcome.findings == ()
    assert outcome.decision is not None and outcome.decision.file_name == new_name
    after = tree(cited)
    assert f"{DECISIONS}/{PINS}" not in after and f"{DECISIONS}/{new_name}" in after
    assert store.read_decision(cited, new_name).front.title == "Press-fit pivot pins, with a shoulder"
    assert store.read_decision(cited, new_name).id == "DR-003"
    assert set(outcome.rewritten) == {INDEX, CITING, NOTE}
    assert f"[DR-003]({new_name})" in after[INDEX].decode()
    assert f"]({new_name}#context)" in after[CITING].decode()
    assert f"../../decisions/{new_name})" in after[NOTE].decode()
    # the code span and the fenced block only show the old name, and are left alone
    assert f"`[x]({PINS})`" in after[CITING].decode() and f"```\n[x]({PINS})\n```" in after[CITING].decode()
    untouched = set(before) - {INDEX, CITING, NOTE, f"{DECISIONS}/{PINS}"}
    assert all(after[path] == before[path] for path in untouched)
    assert PINS not in "".join(after[path].decode() for path in after if path not in {CITING})
    store.load_record(cited)  # every decision and document still reads


def test_a_retitle_to_the_same_slug_rewrites_the_title_and_renames_nothing(lamp_arm: Path) -> None:
    before = tree(lamp_arm)

    outcome = update_decision(boundary(lamp_arm), DecisionUpdate("DR-003", title="Press-fit pivot pins!"))

    assert outcome.findings == () and outcome.rewritten == ()
    after = tree(lamp_arm)
    assert set(after) == set(before)
    assert {path for path in after if after[path] != before[path]} == {f"{DECISIONS}/{PINS}"}
    assert store.read_decision(lamp_arm, PINS).front.title == "Press-fit pivot pins!"


def test_a_status_change_to_superseded_writes_superseded_by_and_keeps_the_file(lamp_arm: Path) -> None:
    before = tree(lamp_arm)
    name = "DR-002-rebaseline-part-mass-targets-from-f3-references.md"
    body = store.read_decision(lamp_arm, name).body

    outcome = update_decision(
        boundary(lamp_arm), DecisionUpdate("DR-002", status="superseded", superseded_by=("DR-004",))
    )

    assert outcome.findings == ()
    front = as_json(store.read_decision(lamp_arm, name).front)
    assert (front["status"], front["superseded_by"]) == ("superseded", ["DR-004"])
    after = tree(lamp_arm)
    assert {path for path in after if after[path] != before.get(path)} == {f"{DECISIONS}/{name}"}
    assert store.read_decision(lamp_arm, name).body == body
    store.load_record(lamp_arm)


def test_a_status_change_away_from_superseded_drops_superseded_by(lamp_arm: Path) -> None:
    outcome = update_decision(boundary(lamp_arm), DecisionUpdate("DR-003", status="accepted"))

    assert outcome.findings == ()
    front = as_json(store.read_decision(lamp_arm, PINS).front)
    assert front["status"] == "accepted" and "superseded_by" not in front


def test_a_slug_rename_without_a_retitle_renames_the_file_and_rewrites_links(cited: Path) -> None:
    outcome = update_decision(boundary(cited), DecisionUpdate("DR-003", slug="pivot-pins"))

    assert outcome.findings == ()
    after = tree(cited)
    assert f"{DECISIONS}/DR-003-pivot-pins.md" in after and f"{DECISIONS}/{PINS}" not in after
    assert store.read_decision(cited, "DR-003-pivot-pins.md").front.title == "Press-fit pivot pins"
    assert "[DR-003](DR-003-pivot-pins.md)" in after[INDEX].decode()


def test_a_decision_citing_its_own_file_name_cites_the_new_one(lamp_arm: Path) -> None:
    path = lamp_arm / DECISIONS / PINS
    path.write_text(path.read_text(encoding="utf-8") + f"\nThis file: [here]({PINS}).\n", encoding="utf-8")

    outcome = update_decision(boundary(lamp_arm), DecisionUpdate("DR-003", slug="pivot-pins"))

    assert outcome.findings == ()
    assert "[here](DR-003-pivot-pins.md)" in (lamp_arm / DECISIONS / "DR-003-pivot-pins.md").read_text()


REFUSED = {
    "an id no file holds": (DecisionUpdate("DR-099", title="Nothing"), UNKNOWN_DECISION),
    "a status the kind doesn't have": (DecisionUpdate("DR-002", status="approved"), "record.schema"),
    "superseded with no replacement": (DecisionUpdate("DR-002", status="superseded"), "record.schema"),
    "a replacement no file holds": (
        DecisionUpdate("DR-002", status="superseded", superseded_by=("DR-099",)),
        "decision.reference",
    ),
    "a decision replacing itself": (
        DecisionUpdate("DR-002", status="superseded", superseded_by=("DR-002",)),
        "decision.reference",
    ),
    "a slug that isn't lowercase words": (DecisionUpdate("DR-002", slug="Not A Slug"), "decision.file_name"),
    "a title with no letter": (DecisionUpdate("DR-002", title="???"), "decision.file_name"),
    "a title over a line": (DecisionUpdate("DR-002", title="two\nlines"), "record.schema"),
}


@pytest.mark.parametrize("update", [pair[0] for pair in REFUSED.values()], ids=list(REFUSED))
def test_a_refused_update_changes_nothing(cited: Path, update: DecisionUpdate) -> None:
    """A refusal names its finding and leaves every file of the project as it was."""
    before = tree(cited)
    expected = next(code for given, code in REFUSED.values() if given is update)

    outcome = update_decision(boundary(cited), update)

    assert outcome.decision is None and outcome.rewritten == ()
    assert [finding.code for finding in outcome.findings] == [expected]
    assert tree(cited) == before


def test_a_decision_that_does_not_read_is_not_updated(lamp_arm: Path) -> None:
    path = lamp_arm / DECISIONS / PINS
    path.write_text("no front matter here\n", encoding="utf-8")
    before = tree(lamp_arm)

    outcome = update_decision(boundary(lamp_arm), DecisionUpdate("DR-003", title="Another title"))

    assert outcome.decision is None and [finding.code for finding in outcome.findings] != []
    assert tree(lamp_arm) == before


def test_a_file_edited_after_the_call_read_it_refuses_the_update_and_is_kept(cited: Path) -> None:
    """A save between the session's read and the commit gives `flow.write.conflict`; neither the rename nor any
    rewrite is made, and the editor's save stands. Driven through the session, the way the engine's calls are."""
    from benchhand_core.flow import decisions

    with boundary(cited).write(decisions._linked_files) as session:
        files = session.state.files
        old_path = f"{DECISIONS}/{PINS}"
        current = store.read_decision(cited, PINS)
        updated = decisions._updated(current, DecisionUpdate("DR-003", slug="pivot-pins"), {"DR-004"})
        (cited / NOTE).write_text((cited / NOTE).read_text() + "# edited by hand\n", encoding="utf-8")
        edited = tree(cited)
        rewrites = decisions._rewrites(files, old_path, PINS, updated.file_name)
        outcome = session.commit_update(old_path, updated, rewrites)

    assert [finding.code for finding in outcome.findings] == [CONFLICT]
    assert tree(cited) == edited


def test_the_next_new_decision_still_takes_the_number_after_the_highest(lamp_arm: Path) -> None:
    """The update never moves a number (FR-014): a rewrite of DR-003 leaves the next id where it was."""
    assert store.next_decision_id(lamp_arm) == "DR-011"

    update_decision(boundary(lamp_arm), DecisionUpdate("DR-003", title="A new title for the pins"))

    assert store.next_decision_id(lamp_arm) == "DR-011"


# --- rewrite_links, slug_of ---------------------------------------------------------------------------------

OLD, NEW = "DR-003-old.md", "DR-003-new.md"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("see [a](DR-003-old.md)", "see [a](DR-003-new.md)"),
        ("see [a](../decisions/DR-003-old.md#why)", "see [a](../decisions/DR-003-new.md#why)"),
        ("see [a](<DR-003-old.md> 'title')", "see [a](<DR-003-new.md> 'title')"),
        ("[a]: DR-003-old.md\n", "[a]: DR-003-new.md\n"),
        ("a [x](DR-003-old.md) b [y](DR-003-old.md)", "a [x](DR-003-new.md) b [y](DR-003-new.md)"),
        ("a `[x](DR-003-old.md)` b [y](DR-003-old.md)", "a `[x](DR-003-old.md)` b [y](DR-003-new.md)"),
        (
            "```\n[x](DR-003-old.md)\n```\n[y](DR-003-old.md)",
            "```\n[x](DR-003-old.md)\n```\n[y](DR-003-new.md)",
        ),
        ("~~~md\n[x](DR-003-old.md)\n~~~\n", "~~~md\n[x](DR-003-old.md)\n~~~\n"),
        ("a\r\n[x](DR-003-old.md)\r\n", "a\r\n[x](DR-003-new.md)\r\n"),
    ],
)
def test_rewrite_links_changes_the_links_to_the_old_name_only(text: str, expected: str) -> None:
    assert rewrite_links(text, OLD, NEW) == expected


@pytest.mark.parametrize(
    "text",
    [
        "[a](DR-003-old.md.bak)",
        "[a](DR-003-older.md)",
        "[a](XDR-003-old.md)",
        "plain DR-003-old.md mention",
        "[DR-003-old.md](other.md)",
    ],
)
def test_rewrite_links_leaves_what_is_not_a_link_to_the_old_name(text: str) -> None:
    assert rewrite_links(text, OLD, NEW) == text


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("Press-fit pivot pins", "press-fit-pivot-pins"),
        ("  Bushings, lampholder insert & rings!  ", "bushings-lampholder-insert-rings"),
        ("Ünïcode plus ASCII 42", "n-code-plus-ascii-42"),
    ],
)
def test_slug_of_takes_lowercase_ascii_words(title: str, slug: str) -> None:
    assert slug_of(title) == slug


def test_slug_of_ends_a_long_title_at_a_whole_word() -> None:
    slug = slug_of(" ".join(["word"] * 60))

    assert len(slug) <= MAX_SLUG and slug.endswith("word") and not slug.endswith("-")


def test_slug_of_refuses_a_title_with_no_ascii_letter_or_digit() -> None:
    with pytest.raises(RecordError):
        slug_of("???")
