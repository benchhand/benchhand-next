# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Whole-field, positive-shape rendering (spec 003, FR-065; bhn-gqey.3; CWE-532).

Each round-4 recipe and medium, through the three surfaces: `StorageLog.write`, a `storage.paths` refusal and a
`storage.state` finding. Then the cross-field verdict (G1), layout digests (G2), `removed=<count>` (Q2), host
paths outside the home folder (Q4), and properties over neighbour classes. Every credential-shaped value is built
at run time from neutral fragments; the marker is joined at run time too.
"""

from __future__ import annotations

import itertools
import re
import string
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path

import pytest
from benchhand_contracts import Finding
from benchhand_core.storage import (
    ProjectLayout,
    StateOpening,
    StateUnavailable,
    credentials,
    privacy,
    storage_registry,
)
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.privacy import (
    REMOVED,
    Digest,
    ErrnoName,
    HostPath,
    Name,
    Text,
    escaped,
    shown_component,
    shown_line,
    shown_name,
)
from benchhand_core.storage.state import StateDatabase
from hypothesis import given, settings
from hypothesis import strategies as st

MARK = "SECRET" + "MARK" + "V92"
"""The probe marker, joined at run time; no byte of it may be shown on any surface."""
_LOGIN = "Pass" + "word"
_PROPERTY = settings(max_examples=200, derandomize=True, database=None, deadline=None)
_MSG = "storage"


# The round-4 recipes (the FULL review at 1be852d1), each as written there.

RECIPES: dict[str, str] = {
    "c1-scp-userinfo-invented": f"note token=front@{MARK}.invalid:tail",
    "c1-all-at-value": f"token=@@@@ {MARK}",
    "c2-quoted-switch": f'tool "--api-key" {MARK}',
    "c2-sshpass-flag": f"sshpass -p '{MARK}'",
    "c3-subscripted-key": f'api_keys["prod"] = {MARK}',
    "c4-parenthesised-continuation": f'token = ("a"\n"{MARK}")',
    "c5-backslash-crlf": f"token=a\\\r\n{MARK}",
    "c6-bearer-break-indent": f"Bearer\n  {MARK}",
    "c7-attributes-uneven": f'  value="{MARK}"\n x="ordinary"\n  key="ClearText"+("{_LOGIN[:4]}"+"{_LOGIN[4:]}")',
    "c8-ligature-vendor": f"\ufb02ickr={MARK}",
    "c9-yaml-tag-before-secret": f"kind: !!str Secret\ndata:\n  db: {MARK}",
}
MEDIUMS: dict[str, str] = {
    "m2-hockey-puck": "hockey" + "Puck=" + "assembly",
    "m3-private-use": "a \ue000 b",
}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def project(home: Path) -> Path:
    root = home / "project"
    (root / ".git").mkdir(parents=True)
    return root


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


def _logged(anchor: ProjectAnchor, project: Path, home: Path, **fields: privacy.Field) -> bytes:
    log = create_log(anchor, "storage.log", home=home)
    assert isinstance(log, StorageLog), log
    with log:
        log.write(_MSG, **fields)
    return (project / ".benchhand" / "logs" / "storage.log").read_bytes()


def _path_finding(anchor: ProjectAnchor, project: Path, name: str) -> Finding:
    link = project / ".benchhand" / "logs" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(project / "elsewhere")
    root = anchor.root(RootName.logs)
    assert isinstance(root, SafeRoot), root
    with root:
        refused = root.open_file(name)
    assert isinstance(refused, PathRefusal), refused
    return refused.finding


def _state_finding(project: Path, home: Path, name: str) -> Finding:
    state_dir = home / name
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_text(f"{project.parent}/someone-else\n")
    opening: StateOpening = storage_registry().open(ProjectLayout(project), state_dir, home=home)
    if isinstance(opening.state, StateDatabase):
        opening.state.close()
    assert isinstance(opening.state, StateUnavailable), opening
    (finding,) = opening.findings
    return finding


def _finding_bytes(finding: Finding) -> str:
    return " ".join((str(finding.path), str(finding.host_path), repr(finding), finding.model_dump_json()))


# Acceptance 5: each recipe on each surface.


@pytest.mark.parametrize("case_id", sorted(RECIPES))
def test_a_recipe_leaves_no_byte_in_the_log(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(anchor, project, home, count=3, line=Text(RECIPES[case_id]))
    assert MARK.encode() not in written
    assert written == f"{_MSG}\tcount=3\tline={REMOVED}\tremoved=1\n".encode()


@pytest.mark.parametrize("case_id", sorted(RECIPES))
def test_a_recipe_as_a_file_name_is_removed_from_its_refusal(
    case_id: str, anchor: ProjectAnchor, project: Path
) -> None:
    finding = _path_finding(anchor, project, RECIPES[case_id])
    assert finding.path is not None and finding.path.endswith(f"/{REMOVED}"), finding
    assert MARK not in _finding_bytes(finding)


@pytest.mark.parametrize("case_id", sorted(RECIPES))
def test_a_recipe_as_a_state_directory_is_removed_from_its_finding(
    case_id: str, project: Path, home: Path
) -> None:
    finding = _state_finding(project, home, RECIPES[case_id])
    assert finding.host_path is not None and finding.host_path.startswith(f"~/{REMOVED}/"), finding
    assert MARK not in _finding_bytes(finding)


def test_m1_a_scheme_run_copies_nothing_and_its_work_is_counted() -> None:
    """M1: `"token " * n + "z" * n + "://example.invalid"` took a copy of the run per needle."""
    small, large = (("token " * n) + ("z" * n) + "://example.invalid" for n in (512, 2048))
    work_small, work_large = credentials.verdict(small).work, credentials.verdict(large).work
    assert work_large <= 4.5 * work_small
    found = credentials.verdict(large)
    assert found.work <= found.bound and found.view_work >= 3 * len(large)


@pytest.mark.parametrize("case_id", sorted(MEDIUMS))
def test_a_medium_is_shown_byte_for_byte(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """M2 (`hockeyPuck` is `hockey` then `Puck`) and M3 (a literal U+E000 is text, no sentinel exists)."""
    line = MEDIUMS[case_id]
    written = _logged(anchor, project, home, line=Text(line))
    assert written == f"{_MSG}\tline={escaped(line)}\n".encode()


def test_m2_hockey_puck_as_a_name_is_shown(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    finding = _path_finding(anchor, project, "hockeyPuck.step")
    assert finding.path == ".benchhand/logs/hockeyPuck.step"
    state = _state_finding(project, home, "hockeyPuck")
    assert state.host_path is not None and state.host_path.startswith("~/hockeyPuck/")


def test_the_class_7_recipe_reads_its_key_joined() -> None:
    """`"ClearText"+("Pass"+"word")` is one key only once V3 takes its joints out, parentheses included."""
    key = f'key="ClearText"+("{_LOGIN[:4]}"+"{_LOGIN[4:]}")'
    scanned, _ = credentials.views(key)
    assert scanned[0] == key and "+" not in scanned[-1] and f"ClearText{_LOGIN}" in scanned[-1]
    assert credentials.verdict(key).hit


def test_v3_alone_reads_a_label_made_of_quoted_pieces() -> None:
    """Neither piece names a secret; joined, with parentheses round one, they do."""
    text = f'"tok" + ("en") = {MARK}'
    scanned, _ = credentials.views(text)
    first = credentials.Scan(scanned[0])
    assert not any(end > start for rule in credentials.RULES for start, end in rule.spans(first))
    assert credentials.verdict(text).hit
    assert shown_line(_MSG, {"line": Text(text)}, None) == f"{_MSG}\tline={REMOVED}\tremoved=1"


# G1: a label and its value split across fields, at each boundary.

_SPLITS = [
    (label, separator, cut)
    for label in ("token", "db_" + _LOGIN.lower())
    for separator in ("=", " = ", ": ", "=>")
    for cut in ("after-label", "after-separator")
]


def _halves(label: str, separator: str, cut: str) -> tuple[str, str]:
    whole = f"{label}{separator}{MARK}"
    at = len(label) if cut == "after-label" else len(label) + len(separator)
    return whole[:at], whole[at:]


@pytest.mark.parametrize(("label", "separator", "cut"), _SPLITS)
@pytest.mark.parametrize("kinds", ["text-text", "text-name", "name-text"])
def test_a_label_split_across_fields_removes_every_free_field(
    label: str, separator: str, cut: str, kinds: str
) -> None:
    left, right = _halves(label, separator, cut)
    make = {"text": Text, "name": Name}
    first, second = (make[kind] for kind in kinds.split("-"))
    line = shown_line(_MSG, {"a": first(left), "n": 7, "b": second(right)}, None)
    assert MARK not in line
    assert line == f"{_MSG}\ta={REMOVED}\tn=7\tb={REMOVED}\tremoved=2"


def test_a_name_then_a_text_split_needs_the_joined_view() -> None:
    """Neither field hits alone: `db_<login>` is a name in its shape, `=<marker>` names no secret."""
    name, text = Name("db_" + _LOGIN.lower()), Text(f"={MARK}")
    assert shown_line(_MSG, {"a": name}, None) == f"{_MSG}\ta=db_{_LOGIN.lower()}"
    assert not credentials.verdict(text.value).hit
    assert shown_line(_MSG, {"a": name, "b": text}, None) == f"{_MSG}\ta={REMOVED}\tb={REMOVED}\tremoved=2"


def test_a_joined_view_past_its_bound_removes_the_whole_line(monkeypatch: pytest.MonkeyPatch) -> None:
    real = credentials.verdict
    joined = "alpha beta"

    def bounded(text: str, rules: object = credentials.RULES) -> credentials.Verdict:
        found = real(text)
        if text == joined:  # only the joined view passes its bound; each field alone is within it
            return credentials.Verdict(found.hit, found.bound + 1, found.view_work, found.bound)
        return found

    monkeypatch.setattr(credentials, "verdict", bounded)
    line = shown_line(_MSG, {"a": Text("alpha"), "n": 1, "b": Text("beta")}, None)
    assert line == f"{REMOVED}\tremoved=3"


def test_a_field_past_its_bound_removes_the_whole_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(credentials, "LINE_WORK_PER_CHAR", 0)
    assert shown_line(_MSG, {"a": Text("alpha")}, None) == f"{REMOVED}\tremoved=1"


# G2: layout digests.

_HEX32, _HEX64 = "0123456789abcdef" * 2, "0123456789abcdef" * 4


def test_a_digest_is_shown_and_the_same_hex_as_a_plain_name_is_not() -> None:
    assert shown_name("objects", Digest(_HEX64)) == f"objects/{_HEX64}"
    assert shown_name(Digest(_HEX32), "state.sqlite") == f"{_HEX32}/state.sqlite"
    assert shown_name("objects", _HEX64) == f"objects/{REMOVED}"
    assert shown_name(_HEX32) == REMOVED
    assert shown_name("x" + _HEX32 + "y") == REMOVED
    assert shown_line(_MSG, {"sha": Digest(_HEX64), "at": Name(_HEX64)}, None) == (
        f"{_MSG}\tsha={_HEX64}\tat={REMOVED}\tremoved=1"
    )


@pytest.mark.parametrize("value", [_HEX32[:31], _HEX64 + "0", _HEX32.upper(), "g" * 32, ""])
def test_a_bad_digest_fails_when_it_is_made(value: str) -> None:
    with pytest.raises(ValueError, match="digest"):
        Digest(value)


def test_a_digest_of_another_type_fails_when_it_is_made() -> None:
    with pytest.raises(TypeError):
        Digest(12)  # type: ignore[arg-type]


def test_a_base64url_run_that_mixes_letters_and_digits_is_removed() -> None:
    mixed = ("Ab3" * 14)[:40]
    assert shown_name(mixed) == REMOVED
    assert shown_name("x" * 40) == "x" * 40  # one class only: no digit in it


_JOB = "01HZX3K5Q8W2E4R6T8Y0V2M4N6"


def _real_names(project: Path) -> list[tuple[str | Digest, ...]]:
    """Every name the real record and the layout give: lamp-arm's files, and the layout's paths with sample
    values, each digest position as a `Digest`."""
    root = Path(__file__).resolve().parents[4] / "reference" / "examples" / "lamp-arm"
    names: list[tuple[str | Digest, ...]] = [path.relative_to(root).parts for path in sorted(root.rglob("*"))]
    layout = ProjectLayout(project)
    state_dir = project.parent / "state"
    paths = [
        layout.state_database,
        layout.state_subfolder(state_dir),
        layout.state_project_file(state_dir),
        layout.moved_state_database(state_dir),
        layout.object_file(_HEX64),
        layout.object_pin("holder-1", _HEX64),
        layout.staged_build_manifest(_JOB),
        layout.removing_build(_JOB),
        layout.seal_assembly(4242, "seal-1"),
        layout.job_fence(_JOB),
        layout.flow_lock,
        layout.job_logs / f"{_JOB}.log",
        layout.job_logs / f"{_JOB}.result.json",
    ]
    for path in paths:
        parts = path.relative_to(state_dir if path.is_relative_to(state_dir) else project).parts
        names.append(
            tuple(Digest(part) if re.fullmatch("[0-9a-f]{32}|[0-9a-f]{64}", part) else part for part in parts)
        )
    return names


_Q8_SLUGS = frozenset(
    (
        "DR-001-three-link-revolute-lamp-arm-layout.md",
        "DR-002-rebaseline-part-mass-targets-from-f3-references.md",
        "DR-004-bushings-lampholder-insert-and-retaining-rings-for-production.md",
        "DR-005-print-the-petg-parts-in-house-on-a-bambu-lab-h2d.md",
    )
)
"""The real decision file names whose slug is a run of 40 or more base64url characters that mixes letters and
digits, which the data model's wording removes (Q8). A design conflict with the G2 pin, reported for the lead."""


def test_every_real_name_is_shown_as_itself(project: Path) -> None:
    names = _real_names(project)
    assert len(names) >= 60
    for parts in names:
        plain = "/".join(part.value if isinstance(part, Digest) else part for part in parts)
        expected = "/".join(REMOVED if part in _Q8_SLUGS else str(part) for part in plain.split("/"))
        assert shown_name(*parts) == expected, plain


# Q2: `removed=<count>`.


class _Kind(StrEnum):
    copy = "copy"


def test_removed_counts_each_removed_field_and_component() -> None:
    line = shown_line(
        _MSG,
        {
            "kind": _Kind.copy,
            "errno": ErrnoName("ENOENT"),
            "at": Name("parts", "a b=c", "x.step"),
            "ok": True,
        },
        None,
    )
    assert line == f"{_MSG}\tkind=copy\terrno=ENOENT\tat=parts/{REMOVED}/x.step\tok=true\tremoved=1"


def test_a_line_with_nothing_removed_has_no_count() -> None:
    line = shown_line(_MSG, {"n": 2, "at": Name("parts/x.step"), "note": Text("copied 2 files")}, None)
    assert line == f"{_MSG}\tn=2\tat=parts/x.step\tnote=copied 2 files"
    assert "removed=" not in line


def test_a_field_named_removed_or_a_bare_str_is_refused() -> None:
    with pytest.raises(ValueError, match="field name"):
        shown_line(_MSG, {"removed": 1}, None)
    with pytest.raises(TypeError):
        shown_line(_MSG, {"line": "bare"}, None)
    with pytest.raises(ValueError, match="control"):
        shown_line("two\nlines", {}, None)


def test_no_field_type_takes_a_fragment_of_streamed_output() -> None:
    """G3: a job log records counts for worker output; no field holds a stream or a fragment handle."""
    for fragment in (b"bytes", bytearray(b"x"), memoryview(b"x"), iter(["x"]), ["x"]):
        with pytest.raises(TypeError):
            shown_line(_MSG, {"output": fragment}, None)
        with pytest.raises(TypeError):
            Text(fragment)  # type: ignore[arg-type]
    assert shown_line(_MSG, {"lines": 3, "bytes": 120}, None) == f"{_MSG}\tlines=3\tbytes=120"


# Q4: a host path outside the home folder.


def test_a_text_with_a_host_path_outside_home_is_removed(home: Path) -> None:
    assert shown_line(_MSG, {"t": Text("read /srv/data/x")}, home) == f"{_MSG}\tt={REMOVED}\tremoved=1"
    assert shown_line(_MSG, {"t": Text(f"read {home}-other/x")}, home) == f"{_MSG}\tt={REMOVED}\tremoved=1"
    assert shown_line(_MSG, {"t": Text(f"read {home}/notes.txt")}, home) == f"{_MSG}\tt=read ~/notes.txt"
    assert shown_line(_MSG, {"t": Text("see https://example.invalid/a/b")}, home) == (
        f"{_MSG}\tt=see https://example.invalid/a/b"
    )


def test_a_host_path_field_shows_home_or_is_removed(home: Path) -> None:
    assert shown_line(_MSG, {"p": HostPath(home / "a" / "b.txt")}, home) == f"{_MSG}\tp=~/a/b.txt"
    assert shown_line(_MSG, {"p": HostPath(Path("/srv/x"))}, home) == f"{_MSG}\tp={REMOVED}\tremoved=1"


# Properties over neighbour classes.

_LABELS = ("token", "api_key", "secret", "client_secret", "apiKey", "AUTH_TOKEN", "db_" + _LOGIN.lower())
_SEPARATORS = (
    "=",
    ":",
    " = ",
    ": ",
    "=>",
    ":=",
    "==",
    "\uff1d",
    "\uff1a",
    "=a\\\n",
    " =a\\\r\n",
    " = (",
    "\n  =",
)
_VALUE_PARTS = (MARK, "X" * 6, "@", ".", ":", "/", "'", '"', "\\", "(", ")", "\n", "\n    ", "@@@")


@st.composite
def _labels(draw: st.DrawFn) -> str:
    label = draw(st.sampled_from(_LABELS))
    label = draw(st.sampled_from((label, label.upper(), label.title())))
    tail = draw(st.sampled_from(("", "[0]", '["prod"]', "_value", "\u200b")))
    return draw(st.sampled_from(("", "\u200b"))).join((label[:2], label[2:])) + tail


@st.composite
def _values(draw: st.DrawFn) -> str:
    parts = draw(st.lists(st.sampled_from(_VALUE_PARTS), min_size=0, max_size=5))
    at = draw(st.integers(0, len(parts)))
    return "".join([*parts[:at], MARK, *parts[at:]])


@st.composite
def _labelled(draw: st.DrawFn) -> str:
    return draw(_labels()) + draw(st.sampled_from(_SEPARATORS)) + draw(_values())


@st.composite
def _attributes(draw: st.DrawFn) -> str:
    key = draw(
        st.sampled_from((f'key="ClearText{_LOGIN}"', f'key="ClearText"+("{_LOGIN[:4]}"+"{_LOGIN[4:]}")'))
    )
    pieces = [key, f'value="{MARK}"', 'x="ordinary"']
    order = draw(st.permutations(pieces))
    indents = [" " * draw(st.integers(0, 3)) for _ in order]
    return "\n".join(indent + piece for indent, piece in zip(indents, order, strict=True))


@st.composite
def _wrapped(draw: st.DrawFn) -> str:
    form = draw(st.sampled_from(("bearer", "yaml", "tool", "switch")))
    if form == "bearer":
        return (
            draw(st.sampled_from(("Bearer", "bearer", "BEARER")))
            + draw(st.sampled_from((" ", "\n  ", "\t")))
            + MARK
        )
    if form == "yaml":
        props = draw(st.sampled_from(("", "!!str ", "!secret ", "&a ", "!<tag:x> &b ")))
        return f"kind: {props}Secret;data: {{db: {MARK}}}"
    if form == "tool":
        tool, flag = draw(
            st.sampled_from((("sshpass", "-p "), ("/usr/bin/mysql", "-p"), ("redis-cli", "-a ")))
        )
        return f"{tool} {flag}'{MARK}'"
    return draw(st.sampled_from(('tool "--api-key" ', "tool '--token' ", "run --client-secret="))) + MARK


_HITS = st.one_of(_labelled(), _attributes(), _wrapped())
_CLEAN_WORDS = (
    "lobster",
    "monkey",
    "hockeyPuck",
    "assembly",
    "bracket",
    "\ue000",
    "https://example.invalid/a/b",
    *sorted(word for word in credentials._ORDINARY if word.isalpha()),
)
_CLEAN = st.lists(st.sampled_from(_CLEAN_WORDS), min_size=1, max_size=6).map(" ".join)


@_PROPERTY
@given(text=_HITS)
def test_property_every_composed_credential_removes_its_field(text: str) -> None:
    line = shown_line(_MSG, {"line": Text(text)}, None)
    assert line == f"{_MSG}\tline={REMOVED}\tremoved=1" and MARK not in line


@_PROPERTY
@given(text=_HITS, before=_CLEAN, after=_CLEAN)
def test_property_a_credential_beside_clean_fields_removes_them_all(
    text: str, before: str, after: str
) -> None:
    line = shown_line(_MSG, {"a": Text(before), "b": Text(text), "c": Name(after.replace(" ", "-"))}, None)
    assert line == f"{_MSG}\ta={REMOVED}\tb={REMOVED}\tc={REMOVED}\tremoved=3"


@_PROPERTY
@given(text=_CLEAN)
def test_property_a_clean_text_is_shown_byte_for_byte(text: str) -> None:
    assert shown_line(_MSG, {"line": Text(text)}, None) == f"{_MSG}\tline={escaped(text)}"


_SHAPE_CHARS = string.ascii_letters + string.digits + "._-"


def _in_shape(part: str) -> bool:
    """The data model's shape, written out a character at a time, apart from `privacy`'s pattern."""
    if not 1 <= len(part) <= 128 or part.startswith(("-", " ")) or part.endswith(" ") or "  " in part:
        return False
    if any(char not in _SHAPE_CHARS + " " for char in part):
        return False
    hex_run = max((len(run) for run in re.findall("[0-9A-Fa-f]+", part)), default=0)
    word_runs = re.findall("[A-Za-z0-9_-]+", part)
    mixed = any(
        len(run) >= 40 and re.search("[0-9]", run) and re.search("[A-Za-z]", run) for run in word_runs
    )
    return hex_run < 32 and not mixed


@_PROPERTY
@given(part=st.text(alphabet=_SHAPE_CHARS + " %~@=:\n\x1b\u00e9\ue000/", min_size=0, max_size=40))
def test_property_a_component_is_shown_iff_it_is_in_its_shape_and_nothing_hits(part: str) -> None:
    part = part.replace("/", "")
    expected = part if _in_shape(part) and not credentials.verdict(part).hit else REMOVED
    assert shown_component(part) == expected


@_PROPERTY
@given(text=_HITS, folder=st.sampled_from(("parts", "a b", "x.step")))
def test_property_a_composed_credential_is_no_shown_name(text: str, folder: str) -> None:
    shown = shown_name(folder, *text.split("/"))
    assert MARK not in shown and REMOVED in shown


@_PROPERTY
@given(
    size=st.integers(64, 1024),
    unit=st.sampled_from(("a", "'+'", "!!", "\ufb02", "sshpass ", "token ", "\u200b")),
)
def test_property_the_verdict_takes_linear_work(size: int, unit: str) -> None:
    text = unit * size + "://example.invalid"
    found = credentials.verdict(text)
    assert found.work <= 3 * credentials.LINE_WORK_PER_CHAR * len(text) + found.view_work
    assert found.view_work >= len(text) and not found.over  # V1 is whole; V2 and V3 may be shorter


@_PROPERTY
@given(
    label=st.sampled_from(_LABELS), separator=st.sampled_from(("=", " = ", ": ", "=>")), cut=st.integers(0, 1)
)
def test_property_a_label_split_across_two_fields_is_still_one_hit(
    label: str, separator: str, cut: int
) -> None:
    left, right = _halves(label, separator, ("after-label", "after-separator")[cut])
    for first, second in itertools.product((Text, Name), repeat=2):
        line = shown_line(_MSG, {"a": first(left), "b": second(right)}, None)
        assert MARK not in line and line.endswith(f"a={REMOVED}\tb={REMOVED}\tremoved=2"), line
