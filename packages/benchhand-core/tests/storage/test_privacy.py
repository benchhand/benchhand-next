# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Storage privacy on real folders (spec 003, FR-065, FR-063; research R11; plan-review S5; analyze check S5):
private modes, host paths with `~`, escaped control characters, no credential-bearing value, and the log
writer."""

from __future__ import annotations

import os
import random
import re
import stat
import string
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest
from benchhand_contracts import Finding
from benchhand_core.storage import ProjectLayout, StateOpening, privacy, storage_registry
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import PATH_REFUSED, PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.privacy import REDACTED, REMOVED, Text, escaped, home_relative, redacted
from benchhand_core.storage.state import StateDatabase, StateUnavailable, StateUnavailableReason
from hypothesis import given, settings
from hypothesis import strategies as st

# An obviously fake credential, planted where a remote URL's token would be.
_TOKEN = "planted-not-a-real-credential"
_REMOTE = f"https://someone:{_TOKEN}@git.example.invalid/owner/repo.git"

_MSG = "storage"
"""The fixed message each ported `StorageLog.write` call writes; its one free-text field is `line`."""
_PREFIX = f"{_MSG}\tline="


def _read(path: Path) -> str:
    """A log file's text with each line's fixed message and `line=` field name taken off, so a ported case keeps
    its expected value; a line whose field was removed keeps its `removed=<count>`."""
    lines = path.read_text().splitlines(keepends=True)
    assert all(line.startswith(_PREFIX) for line in lines), lines
    return "".join(line[len(_PREFIX) :] for line in lines)


_GONE = f"{REMOVED}\tremoved=1"
"""What `_read` gives for a line whose one free-text field was removed."""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def project(home: Path) -> Path:
    """A git project in the home folder whose remote URL carries a token, which storage never reads."""
    root = home / "project"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {_REMOTE}\n')
    return root


@pytest.fixture
def opened() -> Iterator[list[StateOpening]]:
    openings: list[StateOpening] = []
    yield openings
    for opening in openings:
        if isinstance(opening.state, StateDatabase):
            opening.state.close()


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


@pytest.fixture
def umasked(request: pytest.FixtureRequest, anchor: ProjectAnchor) -> Iterator[int]:
    """The umask a test runs under, set once the home and project folders are made."""
    previous = os.umask(request.param)
    yield request.param
    os.umask(previous)


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path, follow_symlinks=False).st_mode)


def _open(
    opened: list[StateOpening], project: Path, state_dir: Path | None = None, home: Path | None = None
) -> StateOpening:
    opening = storage_registry().open(ProjectLayout(project), state_dir, home=home)
    opened.append(opening)
    return opening


def _database(opening: StateOpening) -> StateDatabase:
    assert isinstance(opening.state, StateDatabase), opening
    return opening.state


def _with_sidecars(database: StateDatabase) -> None:
    """A write that leaves `-wal` and `-shm` beside the database while the connection is open."""
    database.connection.execute("INSERT INTO object_uses VALUES ('a', 'b')")
    assert database.path.with_name("state.sqlite-wal").exists()
    assert database.path.with_name("state.sqlite-shm").exists()


def _log(anchor: ProjectAnchor, path: str, home: Path) -> StorageLog:
    log = create_log(anchor, path, home=home)
    assert isinstance(log, StorageLog), log
    return log


def _foreign(project: Path, state_dir: Path) -> None:
    """A state subfolder that records another project's path."""
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_text(f"{project.parent}/someone-else\n")


# Private modes (FR-065, research R11).


@pytest.mark.parametrize("umasked", [0o022, 0o000], indirect=True, ids=["umask-022", "umask-000"])
@pytest.mark.usefixtures("umasked")
def test_a_fresh_state_subfolder_its_project_file_and_database_are_private(
    project: Path, home: Path, opened: list[StateOpening]
) -> None:
    state_dir = home / "state"
    database = _database(_open(opened, project, state_dir, home))
    _with_sidecars(database)
    layout = ProjectLayout(project.resolve())
    assert _mode(layout.state_subfolder(state_dir)) == 0o700
    for name in ("project", "state.sqlite", "state.sqlite-wal", "state.sqlite-shm"):
        assert _mode(layout.state_subfolder(state_dir) / name) == 0o600, name


@pytest.mark.parametrize("umasked", [0o022, 0o000], indirect=True, ids=["umask-022", "umask-000"])
@pytest.mark.usefixtures("umasked")
def test_a_fresh_project_database_and_its_sidecars_are_private(
    project: Path, opened: list[StateOpening]
) -> None:
    database = _database(_open(opened, project))
    _with_sidecars(database)
    for name in ("state.sqlite", "state.sqlite-wal", "state.sqlite-shm"):
        assert _mode(project / ".benchhand" / name) == 0o600, name


@pytest.mark.parametrize("umasked", [0o022, 0o000], indirect=True, ids=["umask-022", "umask-000"])
@pytest.mark.usefixtures("umasked")
def test_the_logs_folder_storage_creates_is_private(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    _log(anchor, "storage.log", home).close()
    assert _mode(project / ".benchhand" / "logs") == 0o700


@pytest.mark.parametrize("umasked", [0o277, 0o777], indirect=True, ids=["umask-277", "umask-777"])
@pytest.mark.usefixtures("umasked")
def test_a_first_nested_log_on_a_fresh_project_is_made_whatever_the_umask(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """A umask that masks owner write would leave a fresh `.benchhand/` or `logs/jobs/` unwritable."""
    with _log(anchor, "jobs/job-1.log", home) as log:
        log.write(_MSG, line=Text("first"))
    machine = project / ".benchhand"
    for folder in (machine, machine / "logs", machine / "logs" / "jobs"):
        assert _mode(folder) == 0o700, folder
    assert _mode(machine / "logs" / "jobs" / "job-1.log") == 0o600
    assert _read(machine / "logs" / "jobs" / "job-1.log") == "first\n"


def test_a_log_keeps_the_mode_of_a_folder_that_exists(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    (project / ".benchhand").mkdir()
    os.chmod(project / ".benchhand", 0o755)
    _log(anchor, "storage.log", home).close()
    assert _mode(project / ".benchhand") == 0o755


# The log writer (FR-065).


@pytest.fixture
def log_folders(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    """`.benchhand/logs/jobs/`, made before a narrow umask."""
    _log(anchor, "jobs/made-first.log", home).close()


@pytest.mark.parametrize(
    "umasked", [0o022, 0o000, 0o277], indirect=True, ids=["umask-022", "umask-000", "umask-277"]
)
@pytest.mark.parametrize("path", ["storage.log", "jobs/job-1.log"])
@pytest.mark.usefixtures("log_folders", "umasked")
def test_each_log_file_is_0600_whatever_the_umask(
    path: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    _log(anchor, path, home).close()
    assert _mode(project / ".benchhand" / "logs" / path) == 0o600


def test_a_log_line_has_its_control_characters_escaped(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """A newline, an escape sequence or a bidirectional override can't forge a line or hide text (CWE-117)."""
    with _log(anchor, "storage.log", home) as log:
        log.write(_MSG, line=Text("took a\nforged line\x1b[31m\u202e"))
        log.write(_MSG, line=Text("second"))
    written = _read(project / ".benchhand" / "logs" / "storage.log")
    assert written == "took a%0Aforged line%1B[31m%E2%80%AE\nsecond\n"


def test_a_log_line_with_a_token_url_is_written_without_the_token(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    with _log(anchor, "jobs/job-1.log", home) as log:
        log.write(_MSG, line=Text(f"fetched {_REMOTE} in 2 s"))
    written = _read(project / ".benchhand" / "logs" / "jobs" / "job-1.log")
    assert _TOKEN not in written and "someone" not in written
    assert written == "fetched https://git.example.invalid/owner/repo.git in 2 s\n"


_ENCODED = _TOKEN.replace("-", "%2D")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            f"someone:{_TOKEN}@git.example.invalid:owner/repo.git",
            f"{REDACTED}@git.example.invalid:owner/repo.git",
        ),
        (f"'someone:{_TOKEN}@git.example.invalid:o/r'", f"'{REDACTED}@git.example.invalid:o/r'"),
        (f"https://some%40one:{_ENCODED}@git.example.invalid/x", "https://git.example.invalid/x"),
        (f"https://{_TOKEN}@git.example.invalid/x", "https://git.example.invalid/x"),
        (f"HTTPS://someone:{_TOKEN}@GIT.EXAMPLE.INVALID/x", "HTTPS://git.example.invalid/x"),
        (f"https://git.example.invalid/x?access_token={_TOKEN}", _GONE),
        (f"HTTPS://git.example.invalid/x#{_TOKEN} done", "HTTPS://git.example.invalid/x done"),
        (f"https://u:{_TOKEN}@git.example.invalid/x?t={_TOKEN}", "https://git.example.invalid/x"),
        ("asked why? at 10:00 #3", "asked why? at 10:00 #3"),
    ],
    ids=[
        "scp",
        "scp-quoted",
        "percent-encoded",
        "token-only",
        "uppercase",
        "query",
        "fragment",
        "both",
        "no-url",
    ],
)
def test_a_logged_url_keeps_no_credential_query_or_fragment(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    with _log(anchor, "storage.log", home) as log:
        log.write(_MSG, line=Text(line))
    written = _read(project / ".benchhand" / "logs" / "storage.log")
    assert written == (f"{_GONE}\n" if expected == _GONE else f"{escaped(expected)}\n")
    assert _TOKEN not in written and _ENCODED not in written and "someone" not in written


def _logged(anchor: ProjectAnchor, project: Path, home: Path, line: str) -> str:
    """The bytes `StorageLog.write` writes for `line`, read back as text."""
    with _log(anchor, "storage.log", home) as log:
        log.write(_MSG, line=Text(line))
    return _read(project / ".benchhand" / "logs" / "storage.log")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("https://u:1234 x@example.invalid", "https://example.invalid"),
        ("https://u:12 34@example.invalid", "https://example.invalid"),
        ("https://u:SECRETMARK x@h.example.invalid/p", "https://h.example.invalid/p"),
        ("https://a/SECRETMARK b@h.example.invalid/p", "https://h.example.invalid/p"),
        ("https://u:12/SECRETMARK x@h.example.invalid", "https://h.example.invalid"),
        ("https://u:SECRETMARK'x@example.invalid/p", "https://example.invalid/p"),
        ("https://example.invalid/p?q='SECRETMARK", "https://example.invalid/p"),
        ("https://example.invalid/p#'SECRETMARK", "https://example.invalid/p"),
        ("'https://example.invalid:12/p'", "'https://example.invalid/p'"),
        ('"https://example.invalid:12/p"', '"https://example.invalid/p"'),
        ("(https://example.invalid:12/p)", "(https://example.invalid/p)"),
        ("<https://example.invalid:12/p>", "<https://example.invalid/p>"),
        ("'https://u:SECRETMARK@example.invalid/p'.", "'https://example.invalid/p'."),
        ("https://Host.example/a/b?q=1#f", "https://host.example/a/b"),
        ("https://example.invalid./p", "https://example.invalid/p"),
        ("https://-example.invalid/SECRETMARK", REDACTED),
        ("https://a@b@example.invalid/p", "https://example.invalid/p"),
        ("https://example.invalid/https://u:SECRETMARK x@example.invalid/p", "https://example.invalid/p"),
        ("https://example.invalid/p?q=@example.invalid/SECRETMARK", REDACTED),
        ("https://u@h.example.invalid/p#frag@x", REDACTED),
        ("https://example.invalid/p#SECRETMARK x@example.invalid/p", "https://example.invalid/p"),
        ("https://example.invalid/SECRETMARK https://u@h.example.invalid/p", "https://h.example.invalid/p"),
        ("https://example.invalid/p?q=\x00SECRETMARK", "https://example.invalid/p"),
        ("https:/u: SECRETMARK x@example.invalid/p", REDACTED),
        ("file:u: SECRETMARK x@example.invalid/p", REDACTED),
        ("https://example.invalid/u'user?q=SECRETMARK", "https://example.invalid/u'user"),
        (
            "SECRETMARK@example.invalid https://example.invalid/p",
            f"{REDACTED}@example.invalid https://example.invalid/p",
        ),
    ],
    ids=[
        "split-port",
        "split-digits",
        "split-userinfo",
        "split-path",
        "split-slash",
        "apostrophe-userinfo",
        "apostrophe-query",
        "apostrophe-fragment",
        "single-quote",
        "double-quote",
        "parentheses",
        "angles",
        "quote-then-dot",
        "lowercase-host",
        "trailing-dot-host",
        "invalid-host-label",
        "multiple-at",
        "nested-split-userinfo",
        "query-union-no-promotion",
        "fragment-union-no-promotion",
        "fragment-before-at",
        "two-standard-urls",
        "query-spans-control",
        "split-malformed-url",
        "split-legacy-file-url",
        "apostrophe-in-kept-path",
        "at-before-first-url",
    ],
)
def test_line_redaction_uses_original_offsets(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(anchor, project, home, line)
    assert "SECRETMARK" not in written
    assert written == f"{expected}\n"


def test_generated_secrets_do_not_reach_the_log(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    punctuation = st.text(alphabet=":/?#[]@!$&'()*+,;=%.u", max_size=12)

    @settings(max_examples=160, derandomize=True, database=None)
    @given(before=punctuation, after=punctuation, spaces=st.integers(0, 3))
    def write_variations(before: str, after: str, spaces: int) -> None:
        value = f"{before}SECRETMARK{after}"
        log.write(_MSG, line=Text(f"https://u:{' ' * spaces}{value}@example.invalid/p"))
        log.write(_MSG, line=Text(f"https://example.invalid/p{' ' * spaces}{value} x@example.invalid/p"))
        log.write(_MSG, line=Text(f"https://example.invalid/p?q={value}"))
        log.write(_MSG, line=Text(f"https://example.invalid/p#{value}"))
        log.write(_MSG, line=Text(f"{value}@example.invalid"))
        assert b"SECRETMARK" not in persisted.read()

    path = project / ".benchhand" / "logs" / "storage.log"
    with _log(anchor, "storage.log", home) as log, path.open("rb") as persisted:
        write_variations()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param("1https://example.invalid/p?q=SECRETMARK", "1https://example.invalid/p", id="digit"),
        pytest.param("-https://example.invalid/p?q=SECRETMARK", "-https://example.invalid/p", id="hyphen"),
        pytest.param(
            "500-https://example.invalid/p?q=SECRETMARK", "500-https://example.invalid/p", id="label"
        ),
        pytest.param("2https://example.invalid/p#SECRETMARK", "2https://example.invalid/p", id="fragment"),
        pytest.param("-https://u:SECRETMARK x@example.invalid/p", "-https://example.invalid/p", id="last-at"),
        pytest.param(
            "+.https://example.invalid/p?q=SECRETMARK", "+.https://example.invalid/p", id="plus-dot"
        ),
        pytest.param("://u:SECRETMARK@example.invalid", REDACTED, id="empty-scheme"),
        pytest.param("9://example.invalid/p#SECRETMARK", f"9{REDACTED}", id="no-letter"),
        pytest.param("://u:SECRETMARK x@example.invalid", REDACTED, id="no-scheme-last-at"),
        pytest.param(
            "https://example.invalid 1https://example.invalid/p?q=SECRETMARK",
            "https://example.invalid 1https://example.invalid/p",
            id="second-url",
        ),
    ],
)
def test_every_url_separator_starts_redaction(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(anchor, project, home, line)
    assert "SECRETMARK" not in written
    assert written == f"{expected}\n"


def test_generated_scheme_prefixes_do_not_leak(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    prefixes = st.text(alphabet="uU09+-.!:/?#[]@'()=", max_size=12)

    @settings(max_examples=160, derandomize=True, database=None)
    @given(prefix=prefixes)
    def write_variations(prefix: str) -> None:
        log.write(_MSG, line=Text(f"{prefix}://u:SECRETMARK@example.invalid/p"))
        log.write(_MSG, line=Text(f"{prefix}://example.invalid/p?q=SECRETMARK"))
        log.write(_MSG, line=Text(f"{prefix}://example.invalid/p#SECRETMARK"))
        log.write(_MSG, line=Text(f"{prefix}://example.invalid/p SECRETMARK u@example.invalid/p"))
        assert b"SECRETMARK" not in persisted.read()

    path = project / ".benchhand" / "logs" / "storage.log"
    with _log(anchor, "storage.log", home) as log, path.open("rb") as persisted:
        write_variations()


@pytest.mark.parametrize(
    "case",
    [
        pytest.param((size, split), id=f"{kind}-{size}")
        for kind, split in (("scheme-run", False), ("control-split", True))
        for size in (1024, 2048, 4096)
    ],
)
def test_url_scan_has_linear_work(
    case: tuple[int, bool],
    monkeypatch: pytest.MonkeyPatch,
    anchor: ProjectAnchor,
    project: Path,
    home: Path,
) -> None:
    scheme_char = privacy._scheme_char
    query_pattern = privacy._QUERY_OR_FRAGMENT
    examined = 0

    def count(char: str) -> bool:
        nonlocal examined
        examined += 1
        return scheme_char(char)

    class CountQuery:
        def search(self, text: str, start: int, end: int) -> re.Match[str] | None:
            nonlocal examined
            match = query_pattern.search(text, start, end)
            examined += (end if match is None else match.end()) - start
            return match

    monkeypatch.setattr(privacy, "_scheme_char", count)
    monkeypatch.setattr(privacy, "_QUERY_OR_FRAGMENT", CountQuery())
    size, control_split = case
    if control_split:
        line = "https://example.invalid/\x01" * size
        expected = "https://example.invalid/%01" * size
    else:
        line = f"{'u' * size}'u@h.example.invalid https://example.invalid/p"
        expected = f"{REDACTED}@h.example.invalid https://example.invalid/p"
    assert _logged(anchor, project, home, line) == f"{expected}\n"
    assert len(line) <= examined <= 3 * len(line)


# Round 7: once a line has a URL start, each `?` or `#` at or after it drops through the next space; no control
# character, the tab, the newline, U+0085 and U+2028 among them, ends that drop.
_CONTROL_CHARS = [chr(code) for code in (*range(0x20), *range(0x7F, 0xA0))] + ["\u2028", "\u2029"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(
            "https://u:x y@h.example.invalid/p?q=a\x01b=SECRETMARK",
            "https://h.example.invalid/p",
            id="split-userinfo-c0-in-query",
        ),
        pytest.param(
            "://u:x\ty@h.example.invalid/p\x9f#SECRETMARK", f"{REDACTED}\x9f", id="c1-before-fragment"
        ),
        pytest.param(
            "https://u:a?b c@h.example.invalid/p?\x01SECRETMARK",
            "https://h.example.invalid/p",
            id="query-mark-in-split-userinfo",
        ),
        pytest.param(
            "https://h.example.invalid/p x?u\x01SECRETMARK done",
            "https://h.example.invalid/p x done",
            id="later-word-query",
        ),
        pytest.param(
            "https://h.example.invalid/p?q=1 x#\x85\u2028SECRETMARK done",
            "https://h.example.invalid/p x done",
            id="later-word-fragment-after-a-query",
        ),
        pytest.param(
            "https://h.example.invalid/p?q=\tSECRETMARK done", "https://h.example.invalid/p done", id="tab"
        ),
        pytest.param(
            "https://h.example.invalid/p#\nSECRETMARK done", "https://h.example.invalid/p done", id="newline"
        ),
        pytest.param(
            "https://h.example.invalid/p?\u00a0SECRETMARK done",
            "https://h.example.invalid/p done",
            id="no-break-space",
        ),
        pytest.param(
            "why? https://h.example.invalid/p #3",
            "why? https://h.example.invalid/p ",
            id="marks-before-and-after-the-url",
        ),
    ],
)
def test_a_query_or_fragment_after_a_url_start_drops_through_the_next_space(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(anchor, project, home, line)
    assert "SECRETMARK" not in written
    assert written == (f"{_GONE}\n" if expected == _GONE else f"{escaped(expected)}\n")
    assert privacy.scrubbed(line, home) == escaped(expected)


_FALLBACK_URLS = [
    pytest.param("https://example.invalid:invalid", id="ordinary-invalid-port"),
    pytest.param("https://https://example.invalid", id="ordinary-nested-scheme"),
    pytest.param("://a@h.example.invalid", id="joined-no-valid-scheme"),
    pytest.param("https://h@?SECRETMARK", id="joined-nothing-after-the-at"),
    pytest.param("https://a@/p", id="joined-path-after-the-at"),
    pytest.param("https://a%zz@h.example.invalid", id="joined-malformed-escape"),
    pytest.param("https://a@http://h.example.invalid", id="joined-scheme-after-the-at"),
    pytest.param("https://a@h.example.invalid:invalid", id="joined-unshowable-url"),
]


@pytest.mark.parametrize("url", _FALLBACK_URLS)
def test_a_url_that_falls_back_to_the_placeholder_keeps_the_text_before_it(
    url: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    line = f"u?{url}"
    written = _logged(anchor, project, home, line)
    assert "SECRETMARK" not in written
    assert written == f"u?{REDACTED}\n"
    assert privacy.scrubbed(line, home) == f"u?{REDACTED}"


@pytest.mark.parametrize("url", _FALLBACK_URLS)
def test_a_fallback_url_still_loses_userinfo_in_the_text_before_it(
    url: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    line = f"u:SECRETMARK@{url}"
    written = _logged(anchor, project, home, line)
    assert "SECRETMARK" not in written
    assert written == f"{REDACTED}@{REDACTED}\n"
    assert privacy.scrubbed(line, home) == f"{REDACTED}@{REDACTED}"


@settings(max_examples=300, derandomize=True, database=None)
@given(
    prefix=st.text(alphabet=string.ascii_letters + string.digits + " .-=,;", max_size=12),
    url=st.sampled_from([param.values[0] for param in _FALLBACK_URLS]),
)
def test_the_text_before_a_fallback_url_is_kept_whatever_it_holds(prefix: str, url: str) -> None:
    """A prefix without `@`, `://`, `?` or `#`, ended by a character no scheme holds, comes back whole."""
    line = f"{prefix}_{url}"
    assert privacy.scrubbed(line) == f"{prefix}_{REDACTED}"


_RUNS = st.lists(st.sampled_from([*_CONTROL_CHARS, *"ux:/@=&.%'()[]?#"]), max_size=6).map("".join)


@st.composite
def _marked_lines(draw: st.DrawFn) -> str:
    """A line whose every `SECRETMARK` follows a `?` or `#` after its first `://` with no space between: a
    prefix before `://`, userinfo split by zero to three spaces, any number of `@`, and control characters."""
    prefix = draw(st.text(alphabet="uU09+-.!'(=@:\x01", max_size=8))
    userinfo = " ".join(draw(st.lists(_RUNS, min_size=1, max_size=4)))
    line = f"{prefix}://{userinfo}{'@' * draw(st.integers(0, 3))}h.example.invalid/p"
    for _ in range(draw(st.integers(1, 3))):
        apart = draw(st.sampled_from(("", " ")))
        mark = draw(st.sampled_from("?#"))
        line += f"{apart}{draw(_RUNS)}{mark}{draw(_RUNS)}SECRETMARK{draw(_RUNS)}"
    return line


def test_no_mark_after_a_query_or_fragment_in_its_space_free_run_survives(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """The invariant: no `SECRETMARK` that follows a `?` or `#` at or after a URL start, within the same run
    without a space, survives, in `scrubbed` or in the persisted log."""

    @settings(max_examples=400, derandomize=True, database=None)
    @given(line=_marked_lines())
    def write_variations(line: str) -> None:
        assert "SECRETMARK" not in privacy.scrubbed(line, home)
        log.write(_MSG, line=Text(line))
        assert b"SECRETMARK" not in persisted.read()

    path = project / ".benchhand" / "logs" / "storage.log"
    with _log(anchor, "storage.log", home) as log, path.open("rb") as persisted:
        write_variations()


def test_a_targeted_fuzz_of_split_userinfo_and_controls_leaks_nothing(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """The round-6 reviewer's shape, CI-sized and seeded: split userinfo, then control characters, a `?` or `#`
    and `SECRETMARK` in the word after the last `@`."""
    chosen = random.Random(20261205)
    pool = [*_CONTROL_CHARS, *"ux=&:/@%."]

    def run() -> str:
        return "".join(chosen.choice(pool) for _ in range(chosen.randint(0, 4)))

    lines = []
    for _ in range(3000):
        splits = " ".join(run() for _ in range(chosen.randint(1, 4)))
        scheme = chosen.choice(("https", "", "u+x"))
        mark = chosen.choice("?#")
        lines.append(f"{scheme}://u:x{splits}@h.example.invalid/p{run()}{mark}{run()}SECRETMARK{run()}")
    assert [line for line in lines if "SECRETMARK" in privacy.scrubbed(line, home)] == []
    with _log(anchor, "storage.log", home) as log:
        for line in lines:
            log.write(_MSG, line=Text(line))
    assert b"SECRETMARK" not in (project / ".benchhand" / "logs" / "storage.log").read_bytes()


_HIDDEN = f"{REDACTED}@git.example.invalid"
_SHOWN = "https://git.example.invalid/o/r.git"
# Each URL form, as a log line may hold it, and how the writer shows it.
_FORMS = {
    "scheme-user-token": (f"https://someone:{_TOKEN}@git.example.invalid/o/r.git", _SHOWN),
    "scheme-token": (f"https://{_TOKEN}@git.example.invalid/o/r.git", _SHOWN),
    "scheme-percent-encoded": (f"https://some%40one:{_ENCODED}@git.example.invalid/o/r.git", _SHOWN),
    "scp-user-token": (f"someone:{_TOKEN}@git.example.invalid:o/r.git", f"{_HIDDEN}:o/r.git"),
    "scp-token": (f"{_TOKEN}@git.example.invalid:o/r.git", f"{_HIDDEN}:o/r.git"),
}
# Each delimiter that sets a URL apart from a field label, as the text before and after it.
_DELIMITERS = {
    "space": (" ", " "),
    "tab": ("\t", "\t"),
    "newline": ("\n", "\n"),
    "double-quote": ('"', '"'),
    "single-quote": ("'", "'"),
    "equals": ("=", ""),
    "angle-brackets": ("<", ">"),
}


@pytest.mark.parametrize("form", list(_FORMS))
@pytest.mark.parametrize("delimiter", list(_DELIMITERS))
def test_a_logged_url_loses_its_userinfo_whatever_delimiter_sets_it_apart(
    delimiter: str, form: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """A scheme URL keeps its label; an SCP-like form's userinfo runs back across a quote or an angle bracket,
    which a password may hold, and across `=`, to the last whitespace or control character, and the label before
    them goes with it."""
    (before, after), (url, shown) = _DELIMITERS[delimiter], _FORMS[form]
    written = _logged(anchor, project, home, f"remote{before}{url}{after} done")
    label = f"remote{before}" if form.startswith("scheme") or before.isspace() else ""
    assert written == f"{escaped(f'{label}{shown}{after} done')}\n"
    assert _TOKEN not in written and _ENCODED not in written and "someone" not in written


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            f"fetched https://someone:{_TOKEN}@a.example.invalid/x and someone:{_TOKEN}@b.example.invalid:o/r",
            f"fetched {REDACTED}",
        ),
        (
            f'"https://a.example.invalid/x","https://someone:{_TOKEN}@b.example.invalid/y"',
            '"https://b.example.invalid/y"',
        ),
        (f"https://someone:{_TOKEN}==@git.example.invalid/x", "https://git.example.invalid/x"),
        (f"https://someone:{_TOKEN}'x@git.example.invalid/x", "https://git.example.invalid/x"),
        (f"https://someone:{_TOKEN}\tx@git.example.invalid/x", "https://git.example.invalid/x"),
        (f"https:/\t/{_TOKEN}@git.example.invalid/x", REDACTED),
        (f"someone:{_TOKEN}=@git.example.invalid:o/r", f"{_HIDDEN}:o/r"),
        (f"https:someone:{_TOKEN}@git.example.invalid/x", REDACTED),
        (f"remote\t//{_TOKEN}@git.example.invalid/x", f"remote\t{_HIDDEN}/x"),
        (f"url:\thttps://{_TOKEN}@git.example.invalid/x", "url:\thttps://git.example.invalid/x"),
        (f"https://git.example.invalid/x;a=b?access_token={_TOKEN}", _GONE),
        (f'url="https://git.example.invalid/x?t={_TOKEN}" done', 'url="https://git.example.invalid/x done'),
        (f"https://git.example.invalid/x?next=https://someone:{_TOKEN}@h/y", REDACTED),
        ("mailed ann@example.invalid at 10:00", f"mailed {REDACTED}@example.invalid at 10:00"),
        ("https://git.example.invalid/a@b", "https://b"),
        (f"https://someone:{_TOKEN}?x@git.example.invalid/y?t=1", REDACTED),
        (f"https://someone:{_TOKEN}#x@git.example.invalid/y", REDACTED),
        (f"https://someone:{_TOKEN}/x@git.example.invalid/y", "https://git.example.invalid/y"),
        (f"someone:{_TOKEN}?x@git.example.invalid:o/r", f"{_HIDDEN}:o/r"),
        (f"someone:{_TOKEN}/x@git.example.invalid:o/r", f"{_HIDDEN}:o/r"),
        (f"someone:{_TOKEN}'x@git.example.invalid:o/r", f"{_HIDDEN}:o/r"),
        (f"someone:{_TOKEN}>x@git.example.invalid:o/r", _GONE),
        (
            f"someone:{_TOKEN}@a.example.invalid:https://someone:{_TOKEN}@b.example.invalid/y",
            f"{REDACTED}@a.example.invalid:https://b.example.invalid/y",
        ),
    ],
    ids=[
        "two-urls",
        "two-urls-joined-by-quotes",
        "password-with-equals",
        "password-with-quote",
        "tab-in-userinfo",
        "tab-in-slashes",
        "scp-password-with-equals",
        "scheme-without-slashes",
        "protocol-relative",
        "tab-after-a-field-label",
        "query-after-equals",
        "query-in-quotes",
        "url-in-a-query",
        "email-local-part-removed",
        "at-in-a-path",
        "query-mark-in-password",
        "fragment-mark-in-password",
        "slash-in-password",
        "scp-query-mark-in-password",
        "scp-slash-in-password",
        "scp-quote-in-password",
        "scp-angle-bracket-in-password",
        "scp-then-url-in-one-word",
    ],
)
def test_a_logged_line_keeps_no_userinfo_or_query_in_any_url_it_holds(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(anchor, project, home, line)
    assert written == (f"{_GONE}\n" if expected == _GONE else f"{escaped(expected)}\n")
    assert _TOKEN not in written and "someone" not in written


_REBUILT = "https://git.example.invalid"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"https://git.example.invalid?x=@{_TOKEN}", REDACTED),
        (f"https://git.example.invalid#@{_TOKEN}", REDACTED),
        (f"https://git.example.invalid?{_TOKEN}", _REBUILT),
        (f"https:git.example.invalid?{_TOKEN}", REDACTED),
        (f"HTTPS:git.example.invalid?{_TOKEN}", REDACTED),
        (f"https://someone:{_TOKEN}@git.example.invalid?t={_TOKEN}", _REBUILT),
        (f"https://git.example.invalid\\@{_TOKEN}/x", REDACTED),
        (f"https://someone:{_TOKEN}%zz@git.example.invalid/x", REDACTED),
        (f"https://someone:{_TOKEN}@g\u00eft.example.invalid/x", REDACTED),
        (f"https://{_TOKEN}\uff20git.example.invalid/x", REDACTED),
        (f"https://someone:{_TOKEN}@git.example.invalid:99999/x", REDACTED),
        (
            f"fetched https://someone:{_TOKEN}@a.example.invalid?t={_TOKEN} and "
            f"https://b.example.invalid#{_TOKEN} done",
            "fetched https://a.example.invalid and https://b.example.invalid done",
        ),
        (
            f"https://a.example.invalid/x,https://someone:{_TOKEN}@b.example.invalid/y",
            "https://b.example.invalid/y",
        ),
        (f"https://someone:1234/{_TOKEN}@git.example.invalid/y", "https://git.example.invalid/y"),
        (f"https://someone@[::1]@[{_TOKEN}]/x", REDACTED),
        (f"https://{_TOKEN}%40git.example.invalid/x", REDACTED),
        (f"file://someone:{_TOKEN}@localhost/srv/x?t={_TOKEN}", _GONE),
        (f"file:{_TOKEN}?x", REDACTED),
    ],
    ids=[
        "at-in-the-query-of-a-url-with-no-path",
        "at-in-the-fragment-of-a-url-with-no-path",
        "query-with-no-path-slash",
        "query-with-no-slash-at-all",
        "query-with-no-slash-at-all-uppercase",
        "userinfo-and-query-with-no-path",
        "backslash-in-the-authority",
        "percent-without-two-hex-digits",
        "non-ascii-host",
        "fullwidth-at-in-the-host",
        "invalid-port",
        "two-urls-on-one-line",
        "url-userinfo-in-a-path",
        "digit-password-cut-by-a-slash",
        "bracketed-host-that-is-no-ip-literal",
        "percent-encoded-host",
        "file-uri-with-userinfo-and-query",
        "file-uri-whose-path-would-split-back-as-a-host",
    ],
)
def test_a_logged_url_is_written_in_its_known_shape_or_as_the_placeholder(
    line: str, expected: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """The positive-shape rule: a URL is rebuilt as `scheme://host` and its path only when it re-parses
    the same, with only RFC 3986 characters; anything else is the placeholder, whole (CWE-532)."""
    written = _logged(anchor, project, home, line)
    assert written == (f"{_GONE}\n" if expected == _GONE else f"{escaped(expected)}\n")
    assert _TOKEN not in written and "someone" not in written


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://git.example.invalid:8443/owner/repo.git", "https://git.example.invalid/owner/repo.git"),
        ("ssh://git.example.invalid:22/o/r.git", "ssh://git.example.invalid/o/r.git"),
        ("http://[2001:db8::1]:8080/a/b;c=d", "http://[2001:db8::1]/a/b;c=d"),
        ("https://git.example.invalid", "https://git.example.invalid"),
        ("file:///srv/x", _GONE),
    ],
)
def test_a_well_formed_url_keeps_its_scheme_host_and_path_but_no_port(
    url: str, shown: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    expected = f"{_GONE}\n" if shown == _GONE else f"fetched {shown} done\n"
    assert _logged(anchor, project, home, f"fetched {url} done") == expected


def test_a_log_line_shows_the_home_folder_as_a_tilde(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    with _log(anchor, "storage.log", home) as log:
        log.write(_MSG, line=Text(f"read {home}/notes.txt and {home}"))
        log.write(_MSG, line=Text(f"kept {home}-other"))
    written = _read(project / ".benchhand" / "logs" / "storage.log")
    assert written == f"read ~/notes.txt and ~\n{_GONE}\n"


@pytest.fixture
def linked_home(home: Path, tmp_path: Path) -> Path:
    """A link to the home folder, as a home reached by a link is given."""
    link = tmp_path / "linked-home"
    link.symlink_to(home, target_is_directory=True)
    return link


def test_a_log_line_shows_a_linked_home_as_a_tilde_by_either_spelling(
    anchor: ProjectAnchor, project: Path, home: Path, linked_home: Path
) -> None:
    with _log(anchor, "storage.log", linked_home) as log:
        log.write(_MSG, line=Text(f"read {linked_home}/a and {home}/b"))
    written = _read(project / ".benchhand" / "logs" / "storage.log")
    assert written == "read ~/a and ~/b\n"


def test_a_log_line_keeps_a_path_that_only_shares_a_prefix_with_home(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    short = tmp_path / "al"
    short.mkdir()
    with _log(anchor, "storage.log", short) as log:
        log.write(_MSG, line=Text(f"read {tmp_path}/alice/x and {short}/y"))
    written = _read(project / ".benchhand" / "logs" / "storage.log")
    assert written == f"{_GONE}\n"


def test_a_log_line_shows_home_in_a_file_uri_as_a_tilde(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    written = _logged(
        anchor, project, home, f"file://{home}/a FILE://{home}/b file:{home}/c file://localhost{home}/d"
    )
    assert written == "file://~/a FILE://~/b file://~/c file://localhost~/d\n"


def test_a_file_uri_shows_a_linked_home_as_a_tilde_by_either_spelling(
    anchor: ProjectAnchor, project: Path, home: Path, linked_home: Path
) -> None:
    written = _logged(anchor, project, linked_home, f"file://{linked_home}/a file://{home}/b")
    assert written == "file://~/a file://~/b\n"


def test_a_file_uri_keeps_a_path_that_only_shares_a_prefix_with_home(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    short = tmp_path / "al"
    short.mkdir()
    written = _logged(anchor, project, short, f"file://{tmp_path}/alice/x file://{short}/y")
    assert written == f"{_GONE}\n"


def test_a_file_uri_shows_a_percent_encoded_home_as_a_tilde(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    spaced = tmp_path / "example user"
    spaced.mkdir()
    written = _logged(anchor, project, spaced, f"file://{quote(os.fspath(spaced))}/x and {spaced}/y")
    assert written == "file://~/x and ~/y\n"


def test_a_log_file_that_exists_is_not_reopened(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    _log(anchor, "storage.log", home).close()
    with pytest.raises(FileExistsError):
        create_log(anchor, "storage.log", home=home)


@pytest.mark.parametrize("kind", ["link", "dangling-link", "folder"])
def test_a_link_or_a_folder_at_the_log_name_is_refused(
    kind: str, anchor: ProjectAnchor, project: Path, home: Path, tmp_path: Path
) -> None:
    """FR-063: the log's own name is a link, to a file outside the project or to nothing, or a folder."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "target.log").write_text("")
    logs = project / ".benchhand" / "logs"
    logs.mkdir(parents=True)
    at = logs / "storage.log"
    if kind == "folder":
        at.mkdir()
    else:
        at.symlink_to(outside / ("target.log" if kind == "link" else "absent.log"))
    refused = create_log(anchor, "storage.log", home=home)
    assert isinstance(refused, PathRefusal), refused
    assert refused.finding.code == PATH_REFUSED
    assert refused.finding.path == ".benchhand/logs/storage.log"
    assert str(tmp_path) not in refused.finding.model_dump_json()
    assert sorted(path.name for path in outside.iterdir()) == ["target.log"]
    assert (outside / "target.log").read_text() == ""


@pytest.mark.parametrize("at", ["logs", "logs/jobs"])
def test_a_linked_logs_folder_is_refused_and_nothing_is_written_outside(
    at: str, anchor: ProjectAnchor, project: Path, home: Path, tmp_path: Path
) -> None:
    """FR-063: `.benchhand/logs`, or a folder below it, replaced by a link to a folder outside the project."""
    outside = tmp_path / "outside"
    outside.mkdir()
    machine = project / ".benchhand"
    (machine / at).parent.mkdir(parents=True, exist_ok=True)
    (machine / at).symlink_to(outside)
    refused = create_log(anchor, "jobs/job-1.log", home=home)
    assert isinstance(refused, PathRefusal), refused
    assert refused.finding.code == PATH_REFUSED
    assert refused.finding.path == f".benchhand/{at}"
    assert str(tmp_path) not in refused.finding.model_dump_json()
    assert list(outside.iterdir()) == []


def test_a_log_path_that_leaves_its_root_is_refused(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    refused = create_log(anchor, "../escaped.log", home=home)
    assert isinstance(refused, PathRefusal), refused
    assert refused.finding.code == PATH_REFUSED
    assert not (project / ".benchhand" / "escaped.log").exists()


# Host paths and escaping in findings (FR-065).


def _foreign_finding(opened: list[StateOpening], project: Path, state_dir: Path, home: Path) -> Finding:
    _foreign(project, state_dir)
    opening = _open(opened, project, state_dir, home)
    assert isinstance(opening.state, StateUnavailable)
    assert opening.state.reason is StateUnavailableReason.foreign_project
    (finding,) = opening.findings
    assert finding.code == "state.foreign_project"
    return finding


def test_a_foreign_project_finding_shows_the_home_folder_as_a_tilde(
    project: Path, home: Path, opened: list[StateOpening]
) -> None:
    state_dir = home / ".local" / "state" / "benchhand"
    finding = _foreign_finding(opened, project, state_dir, home)
    subfolder = ProjectLayout(project.resolve()).state_subfolder(state_dir).name
    assert finding.host_path == f"~/.local/state/benchhand/{subfolder}"
    assert finding.path is None
    assert str(home) not in finding.model_dump_json()


def test_a_finding_outside_the_home_folder_names_no_host_path(
    project: Path, home: Path, tmp_path: Path, opened: list[StateOpening]
) -> None:
    state_dir = (tmp_path / "elsewhere").resolve()
    finding = _foreign_finding(opened, project, state_dir, home)
    assert finding.host_path is None
    assert str(state_dir) not in finding.model_dump_json()


def test_a_state_directory_under_a_linked_home_keeps_its_host_path(
    project: Path, home: Path, linked_home: Path, opened: list[StateOpening]
) -> None:
    """The state directory resolves through the link, so it is held to the resolved home (FR-065)."""
    state_dir = linked_home / "state"
    finding = _foreign_finding(opened, project, state_dir, linked_home)
    subfolder = ProjectLayout(project.resolve()).state_subfolder(state_dir).name
    assert finding.host_path == f"~/state/{subfolder}"
    shown = finding.model_dump_json()
    assert str(home) not in shown and str(linked_home) not in shown


def test_a_state_directory_that_only_shares_a_prefix_with_home_names_no_host_path(
    project: Path, tmp_path: Path, opened: list[StateOpening]
) -> None:
    short = (tmp_path / "al").resolve()
    short.mkdir()
    state_dir = (tmp_path / "alice" / "state").resolve()
    finding = _foreign_finding(opened, project, state_dir, short)
    assert finding.host_path is None
    assert str(tmp_path) not in finding.model_dump_json()


def test_a_host_path_with_a_control_character_is_escaped(
    project: Path, home: Path, opened: list[StateOpening]
) -> None:
    state_dir = home / "st\nate\x1b"
    finding = _foreign_finding(opened, project, state_dir, home)
    subfolder = ProjectLayout(project.resolve()).state_subfolder(state_dir).name
    assert finding.host_path == f"~/[removed]/{subfolder}"


def test_home_relative_is_the_tilde_or_nothing(home: Path, tmp_path: Path) -> None:
    assert home_relative(home, home) == "~"
    assert home_relative(home / "a" / "b", home) == "~/a/b"
    assert home_relative(tmp_path / "other", home) is None
    assert home_relative(home / "a", None) is None
    assert home_relative(Path("/etc/x"), Path("/")) is None  # a home of `/` would show every path


def test_a_file_name_with_a_newline_is_escaped_for_a_finding_path() -> None:
    """The escape `version.file_unlisted` names an unlisted file by.

    STUB(bhn-q6ve): bundle verification, the producer of `version.file_unlisted`, hasn't landed; its finding
    takes its path from `escaped`, and the end-to-end case lands with it."""
    shown = escaped("parts/PN-1/a\nb%.step")
    assert shown == "parts/PN-1/a%0Ab%25.step"
    finding = Finding.model_validate(
        {"code": "version.file_unlisted", "severity": "error", "path": shown, "message": "An unlisted file."}
    )
    assert finding.path == shown


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"url = {_REMOTE}", "url = https://git.example.invalid/owner/repo.git"),
        (f'"{_REMOTE}"', '"https://git.example.invalid/owner/repo.git"'),
        (f"https:\\\\someone:{_TOKEN}@host/x", REDACTED),
        ("https://git.example.invalid/owner/repo.git", "https://git.example.invalid/owner/repo.git"),
        ("https://host/a@b", "https://b"),
        ("at 10:00 by ann@example.invalid", f"at 10:00 by {REDACTED}@example.invalid"),
    ],
)
def test_redacted_writes_a_url_in_its_known_shape_or_the_placeholder(text: str, expected: str) -> None:
    assert redacted(text) == expected


# No credential-bearing value (FR-065).


def _everything_under(folder: Path) -> bytes:
    """The bytes of every file below `folder`, not following a link."""
    files = (path for path in sorted(folder.rglob("*")) if not path.is_symlink() and path.is_file())
    return b"".join(path.read_bytes() for path in files)


def test_a_token_url_in_git_config_reaches_no_finding_row_or_log_line(
    project: Path, home: Path, tmp_path: Path, anchor: ProjectAnchor, opened: list[StateOpening]
) -> None:
    """Storage reads no `.git/config`; a caller that logs the remote URL has its token removed.

    STUB(bhn-q6ve): bundle manifests have no producer yet; the bundle assembly holds them to project-relative
    paths when it lands. Leases, the claim rows, are state rows: the database bytes and rows are read here."""
    findings: list[Finding] = []
    in_project = _database(_open(opened, project, home=home))
    _with_sidecars(in_project)
    moved = _database(_open(opened, project, home / "state", home))
    _with_sidecars(moved)
    foreign_dir = home / "foreign"
    _foreign(project, foreign_dir)
    findings += _open(opened, project, foreign_dir, home).findings
    (project / ".benchhand" / "sealed").mkdir()
    (project / ".benchhand" / "sealed" / "link").symlink_to(project / ".git" / "config")
    findings.append(_refusal_finding(anchor))
    with _log(anchor, "jobs/job-1.log", home) as log:
        log.write(_MSG, line=Text(f"remote {_REMOTE}"))
    rows = [
        row
        for database in (in_project, moved)
        for table in database.tables
        for row in database.connection.execute(f"SELECT * FROM {table}")  # the registry's own table names
    ]
    assert findings and rows
    assert _TOKEN not in "".join(finding.model_dump_json() for finding in findings)
    assert _TOKEN not in repr(rows)
    for folder in (project / ".benchhand", home / "state", foreign_dir):
        assert _TOKEN.encode() not in _everything_under(folder), folder


def _refusal_finding(anchor: ProjectAnchor) -> Finding:
    root = anchor.root(RootName.sealed)
    assert isinstance(root, SafeRoot)
    with root:
        refused = root.open_file("link")
    assert isinstance(refused, PathRefusal)
    return refused.finding
