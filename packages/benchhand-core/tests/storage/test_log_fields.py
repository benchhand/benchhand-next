# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Storage log fields a caller cannot build (spec 003, FR-065, FR-063; bhn-gqey.11; CWE-532).

One pin per inventory row of the design note (sections 2 and 12.5) and per lead cut (C1-C5). Each test reads
public bytes only: a log file read back after `create_log(...).write(...)` in a tmp project with `HOME` set, a
finding's JSON, `repr`/`str`, or a refusal's fixed text. The file needs nothing but the public storage modules,
so it also runs on the commit before this change, where each row that leaked fails by behaviour: a marker or a key
is written, a `~` is shown for a path outside the home folder, or a refusal doesn't come. The few lines that adapt
to the older signatures are in `_create`, `_name` and `_count`. Every credential-shaped value is joined at run time
from neutral fragments.
"""

from __future__ import annotations

import dataclasses
import errno
import inspect
import pwd
from collections.abc import Callable, Iterator
from enum import Enum, IntEnum
from pathlib import Path, PosixPath
from typing import Any

import pytest
from benchhand_core.storage import ProjectLayout, credentials, layout, privacy
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import ProjectAnchor
from benchhand_core.storage.privacy import REMOVED, LogMessage

MARK = "SECRET" + "MARK" + "V92"
"""The probe marker, joined at run time; no byte of it may be written."""
_TOKEN = MARK + "Q7zR4w"
"""A value no row hits alone, and one the scheme row hits right after its scheme."""
_SCHEME = "Bear" + "er"
_HEX = "0123456789abcdef" * 2
_NEW = "home" not in inspect.signature(create_log).parameters
"""Whether the writer takes the home folder itself (this change), or a caller gives it (the commit before)."""
_MSG = LogMessage.log_opened
REPO = Path(__file__).resolve().parents[4]


def _name(*parts: Any) -> Any:
    """A name as the walk would mint it; before this change, any caller's `Name(*parts)`."""
    mint = getattr(privacy, "_NAME" + "_MINT", None)
    return privacy.Name(*parts) if mint is None else privacy.Name(mint, tuple(parts))


def _count(value: int) -> Any:
    """A count as a storage counter would mint it; before this change, the raw `int`."""
    mint = getattr(privacy, "_COUNT" + "_MINT", None)
    return value if mint is None else privacy.Count(mint, value)


def _create(anchor: ProjectAnchor, path: str) -> StorageLog:
    """A new log; before this change, given the home folder as its one caller, `Path.home()`, would."""
    log = create_log(anchor, path) if _NEW else create_log(anchor, path, home=Path.home())  # type: ignore[call-arg]
    assert isinstance(log, StorageLog), log
    return log


def _write(log: StorageLog, message: LogMessage | None, fields: dict[Any, Any]) -> None:
    """One line: through `write` for a member; else through the writer's own render for a test spec of
    `fields`' types, since no member declares their keys (before this change, any member took any key)."""
    if message is not None or not _NEW:
        log.write(message or _MSG, **fields)
        return
    spec = privacy._Spec("storage.test_fields", tuple((key, type(value)) for key, value in fields.items()))
    log._line(privacy._shown(spec, fields))


type Logged = Callable[..., bytes]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder.resolve()


@pytest.fixture
def anchor(tmp_path: Path) -> Iterator[ProjectAnchor]:
    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


@pytest.fixture
def logged(anchor: ProjectAnchor, home: Path) -> Logged:
    """`logged(message, **fields)`: the bytes one write puts in a new log file, read back."""
    count = iter(range(1_000_000))

    def write(message: LogMessage | None = None, /, **fields: Any) -> bytes:
        path = f"line-{next(count)}.log"
        log = _create(anchor, path)
        with log:
            _write(log, message, fields)
        return (anchor.layout.machine / "logs" / path).read_bytes()

    return write


def _fields(written: bytes) -> str:
    """The line's fields: its text after the message id, without the newline."""
    text = written.decode()
    assert text.endswith("\n") and text.count("\n") == 1, "one write is one line (R17)"
    return text.rstrip("\n").split("\t", 1)[1]


def _attempt(act: Callable[[], object]) -> object:
    try:
        return act()
    except (TypeError, ValueError) as refused:
        return refused


def _refused(outcome: object, text: str) -> TypeError | ValueError:
    """`outcome` is a refusal with the fixed `text`, carrying no context (R14)."""
    assert isinstance(outcome, TypeError | ValueError), "the call was not refused"
    assert text in str(outcome), "the refusal is not the fixed one"
    assert outcome.__context__ is None and outcome.__cause__ is None
    return outcome


# R2, R2b, R14: keys.


def test_an_undeclared_key_is_refused_before_formatting(logged: Logged) -> None:
    key = "a" + _HEX[:31]
    outcome = _attempt(lambda: logged(_MSG, path=_name("x"), **{key: _name("y")}))
    refused = _refused(outcome, "declared keys")
    assert key not in str(refused) and key not in repr(refused)


def test_a_missing_key_is_refused(logged: Logged) -> None:
    _refused(_attempt(lambda: logged(_MSG)), "declared keys")


class _Key(str):
    __slots__ = ()

    def __format__(self, spec: str) -> str:
        return MARK

    __str__ = __repr__ = lambda self: MARK  # noqa: E731


def test_a_key_subclass_is_refused(logged: Logged) -> None:
    outcome = _attempt(lambda: logged(_MSG, **{_Key("path"): _name("x")}))
    refused = _refused(outcome, "exact str")
    assert MARK not in str(refused)


# R3, R3b: a digest is the layout's own.


def _layout_digest() -> Any:
    return layout.state_subfolder_digest(ProjectLayout(Path("/nonexistent-project")))


def test_a_digest_is_made_only_by_the_layout(logged: Logged) -> None:
    """R3a: each caller construction is refused, or else its value is never written; a signature mismatch
    alone can't pass this, since a built digest is written and read back."""
    planted = "b" * 32
    for build in (
        lambda: privacy.Digest(object(), planted),
        lambda: privacy.Digest(planted),  # pyright: ignore[reportCallIssue]
        lambda: dataclasses.replace(_layout_digest(), value=planted),
    ):
        built = _attempt(build)
        if not isinstance(built, TypeError | ValueError):
            assert planted.encode() not in logged(sha=built), "a caller's digest value was written"
    _refused(_attempt(lambda: privacy.Digest(object(), "a" * 32)), "made only by storage.layout")


def test_a_layout_digest_renders_as_the_layout_named_its_folder(logged: Logged, tmp_path: Path) -> None:
    digest = _layout_digest()
    named = ProjectLayout(Path("/nonexistent-project")).state_subfolder(tmp_path).name
    assert _fields(logged(sha=digest)) == f"sha={named}"


class _Hex(str):
    __slots__ = ()

    def __format__(self, spec: str) -> str:
        return MARK


def test_no_digest_holds_a_caller_object(logged: Logged) -> None:
    built = _attempt(lambda: privacy.Digest(_Hex(_HEX)))  # pyright: ignore[reportCallIssue]
    if not isinstance(built, TypeError | ValueError):
        assert MARK.encode() not in logged(sha=built)
    _refused(_attempt(lambda: type("_Sub", (privacy.Digest,), {})), "no subclass")


# R4, R4b: an errno name is the system's own.


class _Errno(str):
    __slots__ = ()

    def __format__(self, spec: str) -> str:
        return MARK


class _Liar(str):
    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return True

    __hash__ = str.__hash__


def test_an_errno_name_takes_no_text(logged: Logged) -> None:
    for text in (_Errno("ENOENT"), _Liar("EZZZZQ")):
        built = _attempt(lambda text=text: privacy.ErrnoName(text))  # pyright: ignore[reportArgumentType]
        if not isinstance(built, TypeError | ValueError):
            written = logged(path=_name("x"), errno=built)
            assert MARK.encode() not in written and b"EZZZZQ" not in written
        else:
            _refused(built, "exact int")


def test_an_errno_name_is_the_builtin_name(logged: Logged) -> None:
    outcome = _attempt(lambda: logged(path=_name("x"), errno=privacy.ErrnoName(errno.ENOENT)))
    assert isinstance(outcome, bytes), "an exact errno number is no errno name"
    assert _fields(outcome) == f"path=x\terrno={errno.errorcode[errno.ENOENT]}"
    _refused(_attempt(lambda: privacy.ErrnoName(max(errno.errorcode) + 1)), "errno.errorcode")
    if _NEW:
        _refused(_attempt(lambda: privacy.ErrnoName(True)), "exact int")


# R5, R5c (C3): a name is the walk's or the layout's, and as a whole project-relative words.

_SPELLINGS = {
    "absolute": ("/srv/private",),
    "root-parts": tuple(PosixPath("/srv/private").parts),
    "dot-dot": ("..", "x"),
    "home": ("~", "x"),
    "empty": ("a", "", "b"),
    "nul": ("ok", "a\0b", "x"),
    "tab": ("ok", "a\tb", "x"),
    "newline": ("ok", "a\nb", "x"),
    "bidi": ("ok", "a\u202eb", "x"),
    "zero-width": ("ok", "a\u200bb", "x"),
    "fullwidth-dots": ("ok", "\uff0e\uff0e", "x"),
    "two-dot-leader": ("ok", "\u2025", "x"),
    "fullwidth-slash": ("ok", "a\uff0fb", "x"),
    "fullwidth-tilde": ("ok", "\uff5ex", "x"),
    "backslash": ("ok", "a\\b", "x"),
    "too-many": tuple(f"p{index}" for index in range(65)),
}


@pytest.mark.parametrize("case", sorted(_SPELLINGS))
def test_a_whole_name_spelling_is_removed(case: str, logged: Logged) -> None:
    assert _fields(logged(_MSG, path=_name(*_SPELLINGS[case]))) == f"path={REMOVED}\tremoved=1"


def test_nfc_and_nfd_spellings_render_alike(logged: Logged) -> None:
    nfc, nfd = "\u00e9t\u00e9", "e\u0301te\u0301"
    assert _fields(logged(_MSG, path=_name("ok", nfc))) == _fields(logged(_MSG, path=_name("ok", nfd)))


def test_a_name_is_made_only_by_the_walk_or_layout(anchor: ProjectAnchor, home: Path) -> None:
    text = "a name is made only by the storage walk or layout"
    for index, build in enumerate(
        (
            lambda: privacy.Name(*PosixPath("/srv/" + MARK).parts[1:]),  # pyright: ignore
            lambda: privacy.Name(object(), ("srv", MARK)),
        )
    ):
        built = _attempt(build)
        if not isinstance(built, TypeError | ValueError):
            log = _create(anchor, f"caller-{index}.log")
            with log:
                log.write(_MSG, path=built)  # pyright: ignore[reportArgumentType]
            written = (anchor.layout.machine / "logs" / f"caller-{index}.log").read_bytes()
            assert MARK.encode() not in written, "a caller's name was written"
    _refused(_attempt(lambda: privacy.Name(object(), ("srv", MARK))), text)
    log = create_log(anchor, "jobs/x.log") if _NEW else None
    assert log is not None and isinstance(log, StorageLog), "the log has no walk-made name"
    with log:
        log.write(_MSG, path=log.name)
    assert _fields((anchor.layout.machine / "logs" / "jobs" / "x.log").read_bytes()) == "path=jobs/x.log"


def test_a_name_is_minted_only_after_its_walk_check(anchor: ProjectAnchor) -> None:
    """C3: an unchecked child is no name: the walk mints one only after its no-follow `stat` found the entry."""
    from benchhand_core.storage.paths import PathRefusal, RootName, SafeRoot

    root = anchor.root(RootName.logs, create=True)
    assert isinstance(root, SafeRoot), root
    with root:
        held = root.folder(None)
        assert not isinstance(held, PathRefusal)
        with held, pytest.raises(FileNotFoundError):
            held.walked_name("absent-" + MARK)


# R6, R6b, R7 (FO1, FO2, C1, C2, C4): a host path is shown under the user's home only.


class _Claims(PosixPath):
    """A path whose `parts` claim the home folder, wherever it is."""

    claimed: tuple[str, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:  # type: ignore[override]
        return (*self.claimed, "x")

    def resolve(self, strict: bool = False) -> PosixPath:  # type: ignore[override]
        return PosixPath(*self.claimed)


def test_a_path_subclass_is_no_host_path(logged: Logged, home: Path) -> None:
    _Claims.claimed = home.parts
    outcome = _attempt(lambda: logged(p=privacy.HostPath(_Claims("/srv/x"))))
    if isinstance(outcome, bytes):
        assert b"~" not in outcome, "a caller's path object decided the home"
    else:
        _refused(outcome, "exact PosixPath")


def _host(logged: Logged, path: Path) -> str:
    return _fields(logged(p=privacy.HostPath(PosixPath(path))))


def test_a_link_under_home_to_outside_is_removed(
    logged: Logged, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x").write_text("x")
    (home / "ln").symlink_to(outside, target_is_directory=True)
    (home / "loop").symlink_to(home / "loop")
    assert _host(logged, home / "ln" / "x") == f"p={REMOVED}\tremoved=1"
    assert _host(logged, home / "loop" / "x") == f"p={REMOVED}\tremoved=1"
    linked = tmp_path / "hl"
    linked.symlink_to(home, target_is_directory=True)
    monkeypatch.setenv("HOME", str(linked))
    assert _host(logged, linked / "ln" / "x") == f"p={REMOVED}\tremoved=1"


def test_a_log_shows_tilde_only_for_the_user_home(
    logged: Logged, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "o"
    other.mkdir()
    (other / "x").write_text("x")
    (home / "a").mkdir()
    assert _host(logged, other / "x") == f"p={REMOVED}\tremoved=1"
    linked = tmp_path / "hl"
    linked.symlink_to(home, target_is_directory=True)
    monkeypatch.setenv("HOME", str(linked))
    assert _host(logged, home / "a") == "p=~/a"


def test_a_caller_home_never_decides_the_tilde(anchor: ProjectAnchor, home: Path, tmp_path: Path) -> None:
    other = tmp_path / "o"
    other.mkdir()
    (other / "x").write_text("x")
    outcome = _attempt(lambda: create_log(anchor, "given.log", home=other))  # type: ignore[call-arg]
    if isinstance(outcome, StorageLog):
        with outcome:
            outcome.write(_MSG, p=privacy.HostPath(PosixPath(other / "x")))  # type: ignore[call-arg]
        assert b"~" not in (anchor.layout.machine / "logs" / "given.log").read_bytes()
    else:
        assert isinstance(outcome, TypeError)
    _refused(_attempt(lambda: StorageLog(object(), 3, _name("x"))), "made only by create_log")  # type: ignore[call-arg]


def test_the_finding_helper_takes_no_caller_home(home: Path, tmp_path: Path) -> None:
    """FO1: the shared finding helper derives the home itself; a caller's folder never decides its `~`."""
    other = tmp_path / "o"
    other.mkdir()
    (other / "x").write_text("x")
    host = privacy.HostPath(PosixPath(other / "x")) if _NEW else PosixPath(other / "x")
    outcome = _attempt(lambda: privacy.shown_host_path(host, home=other))  # type: ignore[call-arg, arg-type]
    if isinstance(outcome, TypeError | ValueError):
        assert isinstance(outcome, TypeError), outcome
    else:
        assert outcome is None or "~" not in str(outcome), "a caller's folder decided the home"
    assert not _NEW or privacy.shown_host_path(host) is None  # type: ignore[arg-type]


def test_a_relative_home_shows_no_tilde(
    logged: Logged, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1: a relative `HOME` is no home; it is never read against the working folder."""
    (tmp_path / "rel" / "x").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", "rel")
    assert _host(logged, tmp_path / "rel" / "x") == f"p={REMOVED}\tremoved=1"


class _Account:
    def __init__(self, folder: Path) -> None:
        self.pw_dir = str(folder)


def test_an_unset_home_is_the_account_home(
    logged: Logged, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1: with `HOME` unset, the account's home folder; a failed lookup is no home."""
    account = tmp_path / "account"
    (account / "x").mkdir(parents=True)
    monkeypatch.delenv("HOME")
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: _Account(account))
    assert _host(logged, account / "x") == "p=~/x"

    def missing(uid: int) -> object:
        raise KeyError(uid)

    monkeypatch.setattr(pwd, "getpwuid", missing)
    assert _host(logged, account / "x") == f"p={REMOVED}\tremoved=1"


def test_a_path_that_does_not_resolve_strictly_is_removed(
    logged: Logged, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C2, the stated cost: a path that doesn't exist yet is removed, though it would lie under home."""
    assert _host(logged, home / "not-yet") == f"p={REMOVED}\tremoved=1"
    (home / "x").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "no-such-home"))
    assert _host(logged, home / "x") == f"p={REMOVED}\tremoved=1"


def test_a_host_path_is_resolved_once(logged: Logged, home: Path, tmp_path: Path) -> None:
    """FO2: the containment decided when the path is made is the one written, whatever the link is later."""
    (home / "in").mkdir()
    (tmp_path / "out").mkdir()
    (home / "ln").symlink_to(home / "in", target_is_directory=True)
    held = privacy.HostPath(PosixPath(home / "ln"))
    (home / "ln").unlink()
    (home / "ln").symlink_to(tmp_path / "out", target_is_directory=True)
    assert _fields(logged(p=held)) == "p=~/in"


def test_an_alias_scheme_still_hides_its_sibling(logged: Logged, home: Path) -> None:
    """C4: a link under home named by the scheme resolves to a plain name; its given words are read too."""
    (home / "plain").mkdir()
    (home / _SCHEME).symlink_to(home / "plain", target_is_directory=True)
    host = privacy.HostPath(PosixPath(home / _SCHEME))
    for written in (logged(p=host, n=_name(_TOKEN)), logged(n=_name(_TOKEN), p=host)):
        assert _TOKEN.encode() not in written


# R15, R16 (FO4, FO5): the joined scan reads both orders, and a refused name's words.


@pytest.mark.parametrize("token_first", [False, True], ids=["scheme-first", "token-first"])
def test_a_split_pair_is_found_in_either_order(token_first: bool, logged: Logged) -> None:
    a, b = (_TOKEN, _SCHEME) if token_first else (_SCHEME, _TOKEN)
    one = logged(a=_name(a), b=_name(b))
    assert _TOKEN.encode() not in one
    if _NEW:
        spec = privacy._Spec("storage.test_fields", (("a", privacy.Name), ("b", privacy.Name)))
        assert privacy._shown(spec, {"b": _name(b), "a": _name(a)}) == one.decode().rstrip("\n")


def test_a_refused_name_still_hides_its_sibling(logged: Logged) -> None:
    """FO5: the fullwidth `..` part refuses the whole name, and its words are still read with its sibling's."""
    for fields in (
        {"a": _name("\uff0e\uff0e", _SCHEME), "b": _name(_TOKEN)},
        {"b": _name(_TOKEN), "a": _name("\uff0e\uff0e", _SCHEME)},
    ):
        written = logged(**fields)
        assert _TOKEN.encode() not in written and f"b={REMOVED}".encode() in written


def test_a_message_has_at_most_two_name_fields() -> None:
    fields = tuple((key, privacy.Name) for key in ("a", "b", "c"))
    _refused(_attempt(lambda: privacy._Spec("storage.test_three", fields)), "at most two name fields")
    assert privacy._Spec("storage.test_two", fields[:2]).keys == {"a", "b"}


def test_line_scan_work_is_linear() -> None:
    def work(size: int) -> int:
        values = (_name(*("w" * 10,) * (size // 10)), _name(*("v" * 10,) * (size // 10)))
        return privacy._scanned(values).work

    assert work(400) <= 2.2 * work(200)


# R8, C5: a count is a storage counter's, exact and bounded.


def test_no_raw_int_is_a_field(logged: Logged) -> None:
    for value in (5, True):
        outcome = _attempt(lambda value=value: logged(_MSG, path=_name("x"), n=value))
        _refused(outcome, "declared keys")
    _refused(_attempt(lambda: privacy._Spec("storage.test_int", (("n", int),))), "log field types")


def test_a_count_is_made_only_by_a_storage_counter() -> None:
    _refused(_attempt(lambda: privacy.Count(object(), 3)), "made only by a storage counter")

    class _Number(IntEnum):
        planted = 7

    for value in (True, _Number.planted):
        _refused(_attempt(lambda value=value: _count(value)), "exact int")


@pytest.mark.parametrize("value", [-1, 2**31, 10**5000], ids=["negative", "past-31-bits", "huge"])
def test_a_count_out_of_range_is_removed(value: int, logged: Logged) -> None:
    assert _fields(logged(n=_count(value))) == f"n={REMOVED}\tremoved=1"


def test_an_int_based_enum_cannot_be_approved() -> None:
    class _Number(IntEnum):
        planted = 7

    _refused(_attempt(lambda: privacy._approved(frozenset({_Number}))), "no int, str or flag base")

    class _Plain(Enum):
        planted = "planted"

    _refused(_attempt(lambda: privacy._Spec("storage.test_enum", (("n", _Plain),))), "log field types")


# R1, R2d: the registry's own shape.


def test_a_message_from_another_enum_is_refused(logged: Logged) -> None:
    """R1: only a `LogMessage` member is a message, though another enum's value is a well-formed spec."""
    if not _NEW:
        pytest.skip("before this change a message's value was its text")

    class _Other(Enum):
        planted = privacy._Spec("storage.planted", (("path", privacy.Name),))

    _refused(_attempt(lambda: logged(_Other.planted, path=_name("x"))), "LogMessage member")  # type: ignore[arg-type]


def test_every_message_spec_is_well_formed() -> None:
    for member in LogMessage:
        spec = member.value
        assert spec.id.startswith("storage.") and len(spec.keys) == len(spec.fields)
    for key in ("path", "errno"):
        assert not credentials.verdict(f"{key}={privacy._LABEL_SAMPLE}").hit
    _refused(
        _attempt(lambda: privacy._Spec("storage.test_label", (("token", privacy.Name),))), "declares each key"
    )


# The text pin: each mint key stays in its own files.

_MINTS = {
    "_NAME" + "_MINT": {
        "src/benchhand_core/storage/privacy.py",
        "src/benchhand_core/storage/paths.py",
        "src/benchhand_core/storage/state.py",
        "tests/storage/conftest.py",
    },
    "_COUNT" + "_MINT": {"src/benchhand_core/storage/privacy.py", "tests/storage/conftest.py"},
    "_DIGEST" + "_MINT": {"src/benchhand_core/storage/layout.py"},
    "_LOG" + "_MINT": {"src/benchhand_core/storage/logs.py"},
    "_walked" + "_name": {"src/benchhand_core/storage/paths.py"},
}
_SKIPPED = ("reference", ".venv", "node_modules", ".git")


def test_mint_identifiers_stay_home() -> None:
    sites = {identifier: set() for identifier in _MINTS}
    for path in REPO.rglob("*.py"):
        relative = path.relative_to(REPO)
        if relative.parts[0] in _SKIPPED or "node_modules" in relative.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for identifier in _MINTS:
            if identifier in text:
                sites[identifier].add(relative.as_posix().removeprefix("packages/benchhand-core/"))
    for identifier, allowed in _MINTS.items():
        assert sites[identifier] <= allowed, identifier
        assert sites[identifier], identifier
