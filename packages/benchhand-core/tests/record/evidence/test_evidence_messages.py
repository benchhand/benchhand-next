# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Findings and reasons the evidence service builds name a failed read by fixed wording and typed fields only
(bead bhn-r1kb; spec 008 findings rules, spec 003 FR-063, spec 009 FR-065): an errno name, a record-relative
name or a relative place, never the OS's text, a host path, git's output or the bytes a read met.

Each test drives the public reading path (`read_built_version` then `assess`, or `version_digest`), injects a
failure that names a placeholder host path, and checks every string of the result. The verdict stays as it was:
the same finding code, the same refusal kind. The scan at the end reads `record/evidence/` with `ast` and pins the
class: no message interpolates a caught exception, OS or subprocess text, or a `Path`.
"""

from __future__ import annotations

import ast
import errno
import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import benchhand_core
import pytest
from benchhand_core.record.evidence import path_judge, reader
from benchhand_core.record.evidence.built import DigestRefusal, NotComputed
from benchhand_core.record.evidence.reader import read_built_version, version_digest
from benchhand_core.record.store import load_record

from .conftest import WritePacket, seal
from .test_evidence import READBACK, ledger_entry, packet, run, statuses, write_ledger

OS_TEXT = "Permission denied"


def strings(value: Any) -> Iterator[str]:
    """Every string in a JSON-shaped value, its keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def finding_text(result: dict[str, Any]) -> list[str]:
    """Every string of every finding, and every reason of every status, of an assessment."""
    found = list(strings(result["findings"]))
    for status in result["statuses"]:
        found += list(strings(status.get("reasons", [])))
    return found


def assert_clean(result: dict[str, Any], *leaks: str) -> None:
    """No string of the assessment holds any of `leaks`."""
    for text in strings(result):
        for leak in leaks:
            assert leak not in text, f"{leak!r} leaked into {text!r}"


def failing_read(monkeypatch: pytest.MonkeyPatch, name: str, below: str, filename: str) -> None:
    """Make Path.read_text raise EACCES, naming `filename`, for each file `name` below a folder `below`."""
    original = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name == name and below in self.parts:
            raise OSError(errno.EACCES, OS_TEXT, filename)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)


def packet_findings(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [finding for finding in result["findings"] if finding["code"] == "packet.invalid"]


# reader.py: _collected and _manifest, through _collect


def test_an_unreadable_result_json_is_named_by_its_errno_only(
    built: tuple[Path, str], write_packet: WritePacket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_collected: an OSError reading result.json is a packet.invalid finding with EACCES, and its file name
    and text appear nowhere; the version digest still refuses it as MALFORMED."""
    root, version_sha = built
    write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    placeholder = "/placeholder-root/placeholder-a/result.json"
    failing_read(monkeypatch, "result.json", "checks", placeholder)
    result = run(root)
    assert_clean(result, placeholder, OS_TEXT)
    [finding] = packet_findings(result)
    assert finding["message"] == (
        "hw/checks/v1/cad: result.json cannot be read: the system refused it (EACCES)"
    )
    assert version_digest(root, load_record(root), "v1").refusal == DigestRefusal.MALFORMED


def test_a_result_json_that_is_no_utf8_json_quotes_no_byte(
    built: tuple[Path, str], write_packet: WritePacket
) -> None:
    """_collected: a ValueError (here a UnicodeDecodeError, which quotes the byte it met) is fixed text; the
    digest still refuses it as MALFORMED."""
    root, version_sha = built
    bundle = write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    (bundle / "result.json").write_bytes(b"\xfe PLACEHOLDER_VALUE_B")
    seal(bundle, version_manifest_sha256=version_sha)
    result = run(root)
    assert_clean(result, "0xfe", "PLACEHOLDER_VALUE_B", "codec")
    [finding] = packet_findings(result)
    assert finding["message"] == "hw/checks/v1/cad: result.json is not UTF-8 JSON"
    assert version_digest(root, load_record(root), "v1").refusal == DigestRefusal.MALFORMED


def test_an_unreadable_bundle_manifest_is_named_by_its_errno_only(
    built: tuple[Path, str], write_packet: WritePacket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_manifest: an OSError reading a check bundle's manifest.json is a stale packet.invalid finding with
    EACCES, and its file name and text appear nowhere; the digest still refuses it as UNSEALED."""
    root, version_sha = built
    write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    placeholder = "/placeholder-root/placeholder-c/manifest.json"
    failing_read(monkeypatch, "manifest.json", "checks", placeholder)
    result = run(root)
    assert_clean(result, placeholder, OS_TEXT)
    [finding] = packet_findings(result)
    assert finding["message"] == (
        "hw/checks/v1/cad: stale: manifest.json cannot be read: the system refused it (EACCES)"
    )
    assert version_digest(root, load_record(root), "v1").refusal == DigestRefusal.UNSEALED


def test_an_unsafe_manifest_path_is_not_quoted(built: tuple[Path, str], write_packet: WritePacket) -> None:
    """seal_problems: a manifest that lists an absolute path is refused without quoting it."""
    root, version_sha = built
    bundle = write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    placeholder = "/placeholder-root/placeholder-d/payload.txt"
    manifest["files"][placeholder] = "0" * 64
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = run(root)
    assert_clean(result, placeholder)
    [finding] = packet_findings(result)
    assert finding["message"] == "hw/checks/v1/cad: stale: the manifest lists an unsafe path"
    assert version_digest(root, load_record(root), "v1").refusal == DigestRefusal.UNSEALED


def test_a_manifest_contract_violation_names_no_key_of_the_manifest(
    built: tuple[Path, str], write_packet: WritePacket
) -> None:
    """_manifest: a bundle manifest that breaks its contract below a key it chose is refused at the redacted
    pointer, which quotes no key of the file."""
    root, version_sha = built
    bundle = write_packet(root, "cad", packet(root, {READBACK: "pass"}), version_sha)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["placeholder-file-m.txt"] = "PLACEHOLDER_VALUE_N"
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = run(root)
    assert_clean(result, "placeholder-file-m", "PLACEHOLDER_VALUE_N")
    [finding] = packet_findings(result)
    assert finding["message"].startswith("hw/checks/v1/cad: stale: manifest.json breaks its contract at /")


def test_a_packet_contract_violation_names_no_key_of_the_packet(
    built: tuple[Path, str], write_packet: WritePacket
) -> None:
    """_upgraded_packet: a packet that breaks its contract below a key it chose is refused at the redacted
    pointer, which quotes no key of the file."""
    root, version_sha = built
    data = packet(root, {READBACK: "pass"}, dependencies={"placeholder_value_k": "PLACEHOLDER_VALUE_L"})
    write_packet(root, "cad", data, version_sha)
    result = run(root)
    assert_clean(result, "placeholder_value_k", "PLACEHOLDER_VALUE_L")
    [finding] = packet_findings(result)
    assert finding["message"].startswith(
        "hw/checks/v1/cad: result.json breaks manufacturing-check-result at /"
    )


# reader.py: _staleness and read_snapshot


def staleness_reason(root: Path) -> str:
    built = read_built_version(root, load_record(root), "v1", shipped_guidelines=None)
    assert isinstance(built.staleness, NotComputed)
    return built.staleness.reason


def test_a_missing_snapshot_names_no_host_path(built: tuple[Path, str]) -> None:
    """_staleness: a version sealed with no record snapshot is not computed, and the reason holds no path."""
    root, _ = built
    shutil.rmtree(root / "hw/versions/v1/record")
    seal(root / "hw/versions/v1", version="v1")
    assert staleness_reason(root) == "the version has no record snapshot"
    assert_clean(run(root), str(root), root.name)


def test_a_snapshot_at_another_record_version_names_no_host_path_or_value(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """read_snapshot and _staleness: a snapshot product.yaml at an unknown record_version is named by its
    snapshot-relative path and its code, never the snapshot's host path or the value it holds. The contract's
    const refuses such a file before the version check today, so the test lets one through the contract."""
    root, _ = built
    original = reader.document_from_text

    def unchecked_version(spec: Any, text: str) -> Any:
        found = original(spec, text)
        return found.model_copy(update={"record_version": 731}) if spec.path == "product.yaml" else found

    monkeypatch.setattr(reader, "document_from_text", unchecked_version)
    expected = "the record snapshot does not read: product.yaml: record.version_unsupported"
    assert staleness_reason(root) == expected
    assert_clean(run(root), str(root), root.name, "731")


def test_a_snapshot_document_that_is_no_utf8_quotes_no_byte(built: tuple[Path, str]) -> None:
    """_staleness: a snapshot document whose bytes are not UTF-8 is named by its code; the RecordError
    message, which quotes the byte, is not shown."""
    root, _ = built
    (root / "hw/versions/v1/record/requirements.yaml").write_bytes(b"\xfd PLACEHOLDER_VALUE_E")
    seal(root / "hw/versions/v1", version="v1")
    assert staleness_reason(root) == "the record snapshot does not read: requirements.yaml: record.unreadable"
    assert_clean(run(root), "0xfd", "PLACEHOLDER_VALUE_E", "codec")


# path_judge.py: _git_marker and git_view


def git_refused(root: Path, version_sha: str) -> dict[str, Any]:
    """The assessment of a ledger entry citing an unmanaged file, which git must judge; it stays refused."""
    write_ledger(root, ledger_entry(root, version_sha))
    result = run(root)
    assert statuses(result)[READBACK]["result"] == "unknown"
    return result


def git_reasons(result: dict[str, Any]) -> list[str]:
    return [text for text in finding_text(result) if "cannot be checked against git" in text]


def test_an_unreadable_git_marker_is_named_by_its_place_and_errno(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """_git_marker: a .git that cannot be looked at is named by its place relative to the root and EACCES."""
    root, version_sha = built
    placeholder = "/placeholder-root/placeholder-f/.git"
    original = Path.lstat

    def lstat(self: Path) -> Any:
        if self.name == ".git" and self.parent == root.resolve():
            raise OSError(errno.EACCES, OS_TEXT, placeholder)
        return original(self)

    monkeypatch.setattr(Path, "lstat", lstat)
    result = git_refused(root, version_sha)
    assert_clean(result, placeholder, OS_TEXT, str(root.resolve()))
    assert any(
        "the project root's .git cannot be read: the system refused it (EACCES)" in t
        for t in git_reasons(result)
    )


@pytest.mark.parametrize(
    ("where", "place"),
    [("root", "the project root's .git"), ("parent", "the .git 1 folder(s) above the project root")],
)
def test_a_git_marker_is_named_by_its_place_not_its_path(
    built: tuple[Path, str], where: str, place: str
) -> None:
    """_git_marker: an empty .git, which git walks past, is named relative to the root, never by its path."""
    root, version_sha = built
    (root / ".git" if where == "root" else root.parent / ".git").mkdir()
    result = git_refused(root, version_sha)
    assert_clean(result, str(root.resolve()), str(root.parent.resolve()))
    assert any(f"but {place} exists" in text for text in git_reasons(result))


def test_git_that_cannot_run_is_named_by_its_errno(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """git_view: git that cannot be started is named by ENOENT, never the OS text or the program's path."""
    root, version_sha = built
    placeholder = "/placeholder-root/placeholder-g/git"

    def run_git(*args: Any, **kwargs: Any) -> Any:
        raise OSError(errno.ENOENT, "No such file or directory", placeholder)

    monkeypatch.setattr(path_judge.subprocess, "run", run_git)
    result = git_refused(root, version_sha)
    assert_clean(result, placeholder, "No such file or directory")
    assert any("git cannot run: the system refused it (ENOENT)" in text for text in git_reasons(result))


GIT_FAILURES = {
    "rev-parse fails": {
        "rev-parse": (128, b"", b"fatal: /placeholder-root/placeholder-h PLACEHOLDER_VALUE_H")
    },
    "rev-parse prints no true": {
        "rev-parse": (0, b"/placeholder-root/placeholder-h PLACEHOLDER_VALUE_H", b"")
    },
    "ls-files fails": {
        "rev-parse": (0, b"true\n", b""),
        "ls-files": (128, b"", b"fatal: /placeholder-root/placeholder-h PLACEHOLDER_VALUE_H"),
    },
}


@pytest.mark.parametrize("failure", sorted(GIT_FAILURES))
def test_git_output_is_never_quoted(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """git_view: a git that fails is named by its exit status; its output, which can name a host path, is not
    shown."""
    root, version_sha = built
    replies = GIT_FAILURES[failure]

    def fake_git(where: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
        code, out, err = replies[args[0]]
        return subprocess.CompletedProcess(["git", *args], code, out, err)

    monkeypatch.setattr(path_judge, "_git", fake_git)
    result = git_refused(root, version_sha)
    assert_clean(result, "/placeholder-root/placeholder-h", "PLACEHOLDER_VALUE_H")
    assert any("(exit status " in text for text in git_reasons(result))


def test_git_output_is_not_quoted_beside_a_broken_marker(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """git_view: "not a git repository" under a .git that does not resolve quotes neither git's text nor the
    marker's path."""
    root, version_sha = built
    (root / ".git").mkdir()
    stderr = b"fatal: not a git repository: /placeholder-root/placeholder-i PLACEHOLDER_VALUE_I"
    monkeypatch.setattr(
        path_judge, "_git", lambda where, *args: subprocess.CompletedProcess(["git", *args], 128, b"", stderr)
    )
    result = git_refused(root, version_sha)
    assert_clean(result, "/placeholder-root/placeholder-i", "PLACEHOLDER_VALUE_I", str(root.resolve()))
    assert any(
        "git says the root is in no git repository, but the project root's .git exists" in t
        for t in git_reasons(result)
    )


# guideline_files.py: _read


def test_a_guideline_file_that_is_no_utf8_quotes_no_byte(built: tuple[Path, str], tmp_path: Path) -> None:
    """guideline_files._read: a shipped guideline file whose bytes are not UTF-8 is refused with fixed text."""
    root, _ = built
    shipped = tmp_path / "placeholder-shipped"
    shipped.mkdir()
    (shipped / "placeholder-set.yaml").write_bytes(b"id: \xfc PLACEHOLDER_VALUE_J\n")
    result = run(root, shipped=shipped)
    assert_clean(result, "0xfc", "PLACEHOLDER_VALUE_J", "codec")
    messages = [f["message"] for f in result["findings"]]
    expected = "shipped/placeholder-set.yaml is refused: the file is not UTF-8 text"
    assert any(expected in message for message in messages)


# The class, pinned: a scan of record/evidence/ with ast

EVIDENCE = Path(benchhand_core.__file__).parent / "record" / "evidence"
OS_TEXT_ATTRIBUTES = frozenset({"strerror", "filename", "filename2", "stderr", "stdout"})
# A Path attribute or method whose value is a relative name, not the host path it was taken from.
RELATIVE_PARTS = frozenset({"name", "stem", "suffix", "relative_to"})
# The methods whose result carries their receiver's text on: a Path's, or a subprocess output's.
PASSING_METHODS = frozenset(
    {"resolve", "absolute", "as_posix", "joinpath", "with_name", "with_suffix", "expanduser", "readlink"}
    | {"decode", "strip", "lstrip", "rstrip", "replace", "splitlines", "split", "join"}
)
# Allowed by file and function, each with why. Keep this short: a new site argues its way in here.
ALLOWED = {
    ("reader.py", "_staleness", "error.path"): "read_snapshot names each RecordError by its snapshot path",
    ("reader.py", "_staleness", "error.code"): "a RecordError code is a fixed name from a closed set",
    ("reader.py", "_snapshot_document", "failure"): "_staleness never shows the RecordReadError message",
}
Function = ast.FunctionDef | ast.AsyncFunctionDef


def _names_a_path(annotation: ast.expr | None) -> bool:
    return annotation is not None and any(
        isinstance(node, ast.Name) and node.id == "Path" for node in ast.walk(annotation)
    )


class _Scan:
    """The leaking values of one function: a caught exception, OS or subprocess text, or a Path, and every name
    the function binds to one of them."""

    def __init__(self, function: Function) -> None:
        self.caught = {
            node.name for node in ast.walk(function) if isinstance(node, ast.ExceptHandler) and node.name
        }
        arguments = function.args.posonlyargs + function.args.args + function.args.kwonlyargs
        self.tainted = self.caught | {arg.arg for arg in arguments if _names_a_path(arg.annotation)}
        self._spread(function)

    def _spread(self, function: Function) -> None:
        """Taint each name bound to a leaking value, until no name is added."""
        while True:
            before = len(self.tainted)
            for node in ast.walk(function):
                if isinstance(node, ast.Assign) and self.leaks(node.value):
                    targets = node.targets
                elif isinstance(node, ast.For) and self.leaks(node.iter):
                    targets = [node.target]
                else:
                    continue
                self.tainted |= {
                    name.id for t in targets for name in ast.walk(t) if isinstance(name, ast.Name)
                }
            if len(self.tainted) == before:
                return

    def holds_caught(self, node: ast.AST) -> bool:
        return any(isinstance(name, ast.Name) and name.id in self.caught for name in ast.walk(node))

    def leaks(self, node: ast.AST) -> bool:
        """Whether the value of `node` carries a leaking value's text."""
        if isinstance(node, ast.Name):
            return node.id in self.tainted
        if isinstance(node, ast.Attribute):
            return node.attr in OS_TEXT_ATTRIBUTES or (
                node.attr not in RELATIVE_PARTS and self.leaks(node.value)
            )
        if isinstance(node, ast.Call):
            return self._call_leaks(node)
        if isinstance(node, ast.IfExp):  # the test only chooses
            return self.leaks(node.body) or self.leaks(node.orelse)
        if isinstance(node, ast.Compare | ast.Constant | ast.Lambda | ast.comprehension):
            return False
        return any(self.leaks(child) for child in ast.iter_child_nodes(node))

    def _call_leaks(self, node: ast.Call) -> bool:
        """A call's result is its own, but for Path(), str() and repr() of a leaking value, and a method that
        passes its receiver's text on."""
        if isinstance(node.func, ast.Name):
            passes = node.func.id in ("str", "repr") and any(map(self.leaks, node.args))
            return node.func.id == "Path" or passes
        if isinstance(node.func, ast.Attribute) and node.func.attr in PASSING_METHODS:
            return self.leaks(node.func.value)
        return False


def _interpolated(function: Function) -> Iterator[ast.expr]:
    """Each expression `function` puts into a string: an f-string field, a .format argument, a % operand."""
    for node in ast.walk(function):
        if isinstance(node, ast.FormattedValue):
            yield node.value
        elif (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
        ):
            if isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str):
                yield from node.args
                yield from (keyword.value for keyword in node.keywords)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                yield node.right


def _stringified(function: Function) -> Iterator[ast.expr]:
    """Each argument of str() or repr() in `function`."""
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("str", "repr"):
            yield from node.args


def leaking_sites() -> set[tuple[str, str, str]]:
    """(file, function, expression) of each interpolation in record/evidence/ that leaks, and of each str() of a
    caught exception."""
    found: set[tuple[str, str, str]] = set()
    for path in sorted(EVIDENCE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if isinstance(function, Function):
                scan = _Scan(function)
                leaking = [expr for expr in _interpolated(function) if scan.leaks(expr)]
                leaking += [expr for expr in _stringified(function) if scan.holds_caught(expr)]
                found |= {(path.name, function.name, ast.unparse(expr)) for expr in leaking}
    return found


def test_no_evidence_message_interpolates_an_exception_os_text_or_a_path() -> None:
    """The class: no string built in record/evidence/ holds a caught exception, str() of one, OS or subprocess
    text, or a Path, outside the sites ALLOWED names. Stated limit: a lint, not a proof. It follows names bound
    in the same function only, so a value returned by another function, or taken from a record value, is out of
    its reach; the behavioural tests above pin those sites."""
    leaking = sorted(leaking_sites() - set(ALLOWED))
    assert not leaking, "\n".join(map(str, leaking))


def test_every_allowed_site_is_still_there() -> None:
    """An allowed site that no longer leaks leaves the list."""
    assert sorted(set(ALLOWED) - leaking_sites()) == []
