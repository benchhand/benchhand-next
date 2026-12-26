# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The release kill table and the release tag: a kill at each row and a fresh open, a rerun of ``release.compose``,
an older zip a newer approval leaves, a name that holds other bytes, and a signing git that doesn't answer (design-v8.7
§5 Release, kill table; §12 Bounded system git; V7-8; bead bhn-hdcaj.6, M4.6).

Each kill forks a child that runs the real :func:`~benchhand_core.release.approve.approve` or
:func:`~benchhand_core.release.compose.compose` to a named pause point, then kills it with ``SIGKILL`` and opens the
project afresh, with no cleanup between. On main, ``benchhand_core.release.compose`` doesn't exist."""

from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import time
import traceback
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_contracts import Finding
from benchhand_core.env.probe import ProbeLimits
from benchhand_core.project.faults import fault_hook
from benchhand_core.project.pause import PAUSE_AT, PAUSE_DIR, pause, signal_file
from benchhand_core.project.ulid import new_ulid
from benchhand_core.release import tag as tagging
from benchhand_core.release.approve import approve
from benchhand_core.release.compose import compose
from benchhand_core.release.pending import pending_ref
from project.save_support import World

from release.test_release import _approval, _code
from release.test_release_compose import (
    approved,
    built,
    composed,
    exports,
    prepared,
    repo_of,
    tag_message,
)
from release.test_release_compose import no_signing_key as no_signing_key

_WAIT_SECONDS = 60.0
_POLL_SECONDS = 0.01
_RELEASES = "refs/tags/release/"


def _kill_at(project: World, point: str, action: Callable[[], object]) -> None:
    """Run ``action`` in a forked child that stops at the pause point ``point``, and kill it there."""
    pauses = project.root.parent / f"pauses-{new_ulid()}"
    pauses.mkdir()
    pid = os.fork()
    if pid == 0:  # the child: run, and leave without any of pytest's cleanup
        status = 0
        try:
            os.environ[PAUSE_DIR] = str(pauses)
            os.environ[PAUSE_AT] = point
            with fault_hook(pause):
                action()
        except BaseException:
            (pauses / "error").write_text(traceback.format_exc())
            status = 1
        finally:
            os._exit(status)
    ready = signal_file(pauses, point, "ready")
    deadline = time.monotonic() + _WAIT_SECONDS
    while not ready.exists():
        done, _ = os.waitpid(pid, os.WNOHANG)
        error = pauses / "error"
        assert not done, f"the child left before {point}: {error.read_text() if error.exists() else ''}"
        assert time.monotonic() < deadline, f"the child never reached {point}"
        time.sleep(_POLL_SECONDS)
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    shutil.rmtree(pauses)


def _release_tags(project: World) -> list[str]:
    return sorted(name for name in repo_of(project).references if name.startswith(_RELEASES))


def _codes(project: World) -> list[str]:
    return [each.code for each in project.open().findings if each.code.startswith("release.")]


def _kill_compose_at(project: World, version: str, point: str) -> None:
    opened = project.open()
    _kill_at(project, point, lambda: compose(opened, version))


@pytest.fixture
def lamp(tmp_path: Path) -> tuple[World, str]:
    return built(tmp_path)


def test_a_kill_before_the_pending_ref_leaves_nothing_pending_and_compose_is_not_approved(
    lamp: tuple[World, str],
) -> None:
    """Row 1 [V7-8]: approve is killed after its records are written and before the pending ref. An open reports
    nothing pending, ``release.compose`` returns ``release.not_approved``, and ``exports/`` gains no file."""
    project, version = lamp
    opened, approval = project.open(), _approval(prepared(project, version))

    _kill_at(project, "release.recorded", lambda: approve(opened, approval))

    assert _codes(project) == []
    assert repo_of(project).references.get(pending_ref(project.open().project_id, version)) is None
    assert _code(compose(project.open(), version)) == "release.not_approved"
    assert not (project.folder / "exports").exists()
    assert _release_tags(project) == []


def test_a_kill_after_the_pending_ref_is_reported_and_a_rerun_composes_and_tags_it(
    lamp: tuple[World, str],
) -> None:
    """Row 2: approve is killed after the pending ref, before its B2. An open reports ``release.interrupted``, and a
    rerun of ``release.compose`` composes from the stored approval, tags it and deletes the pending ref."""
    project, version = lamp
    opened, approval = project.open(), _approval(prepared(project, version))
    _kill_at(project, "ref.created", lambda: approve(opened, approval))
    assert _codes(project) == ["release.interrupted"]

    found = composed(project, version)

    message = tag_message(project, found.release_tag)
    assert exports(project) == {message.zip.name: message.zip.sha256}
    assert message.zip.sha256 == found.zip_sha256
    assert _codes(project) == []
    assert repo_of(project).references.get(pending_ref(project.open().project_id, version)) is None


def test_a_kill_after_the_zip_link_reruns_to_the_same_zip_bytes_and_name_and_tags_it(
    lamp: tuple[World, str],
) -> None:
    """Row 3: compose is killed with the zip linked in ``exports/`` and no tag. An open reports
    ``release.interrupted``; a rerun builds the same bytes, finds the name with an equal sha256, accepts it and
    tags it."""
    project, version = lamp
    approved(project, version)
    _kill_compose_at(project, version, "release.zip_linked")
    left = exports(project)
    assert len(left) == 1 and _release_tags(project) == []
    assert _codes(project) == ["release.interrupted"]

    found = composed(project, version)

    assert exports(project) == left
    assert {Path(found.zip).name: found.zip_sha256} == left
    message = tag_message(project, found.release_tag)
    assert {message.zip.name: message.zip.sha256} == left


def test_a_kill_after_the_release_tag_is_finished_by_the_open_alone(lamp: tuple[World, str]) -> None:
    """Row 4: compose is killed after the release tag's B2 and before the pending ref's delete. The tag's approval
    equals the pending one, so the open deletes the pending ref; no rerun is needed, and one finds the release
    issued."""
    project, version = lamp
    stored = approved(project, version)
    _kill_compose_at(project, version, "release.tagged")
    (tag,) = _release_tags(project)
    name = stored.ref
    assert repo_of(project).references.get(name) is not None

    assert _codes(project) == []

    assert repo_of(project).references.get(name) is None
    message = tag_message(project, tag)
    assert message.approval == stored.approval
    assert exports(project) == {message.zip.name: message.zip.sha256}
    assert _code(compose(project.open(), version)) == "release.released"


def test_a_newer_approval_leaves_the_older_zip_untagged_in_exports(lamp: tuple[World, str]) -> None:
    """A zip composed from an older approval, killed before its tag, stays in ``exports/`` under its own ``sha8``
    when a newer approval replaces the pending one; the release tag names the newer zip."""
    project, version = lamp
    approved(project, version, quote="Release it")
    _kill_compose_at(project, version, "release.zip_linked")
    older = exports(project)
    assert len(older) == 1

    approved(project, version, quote="Release it, with the new words")
    found = composed(project, version)

    now = exports(project)
    assert set(older) < set(now) and len(now) == 2
    assert {name: now[name] for name in older} == older
    message = tag_message(project, found.release_tag)
    assert message.zip.name not in older and now[message.zip.name] == message.zip.sha256


def test_a_zip_name_that_holds_other_bytes_is_a_conflict_and_is_left_as_it_is(
    lamp: tuple[World, str],
) -> None:
    """The zip's name is linked create-only: a file the user put there with other bytes gives
    ``release.zip_conflict``, keeps its bytes, and nothing is tagged."""
    project, version = lamp
    approved(project, version)
    _kill_compose_at(project, version, "release.zip_linked")
    (name,) = exports(project)
    (project.folder / "exports" / name).write_bytes(b"the user's own file\n")

    found = compose(project.open(), version)

    assert _code(found) == "release.zip_conflict"
    assert (project.folder / "exports" / name).read_bytes() == b"the user's own file\n"
    assert _release_tags(project) == []


def _stub_git(folder: Path, key: Path) -> Path:
    """A ``git`` that names ``key`` as the signing key and, asked to tag, sleeps past any bound; anything else runs
    the real git."""
    real = shutil.which("git")
    assert real is not None
    folder.mkdir()
    stub = folder / "git"
    stub.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        f'  *" config --get user.signingkey "*) echo "{key}"; exit 0 ;;\n'
        '  *" tag "*) sleep 30; exit 0 ;;\n'
        "esac\n"
        f'exec "{real}" "$@"\n'
    )
    stub.chmod(0o755)
    return folder


def _ssh_signing(project: World, tmp_path: Path) -> Path:
    """An SSH signing key in the repository's own configuration, and the allowed-signers file that verifies it."""
    key = tmp_path / "signing key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "owner", "-f", str(key)], check=True)
    for name, value in (
        ("gpg.format", "ssh"),
        ("user.signingkey", str(key)),
        ("user.name", "The owner"),
        ("user.email", "owner@example.com"),
    ):
        project.git("config", name, value)
    signers = tmp_path / "allowed signers"
    signers.write_text(f"owner@example.com {Path(f'{key}.pub').read_text().strip()}\n")
    return signers


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen for a signing key")
def test_a_signing_git_that_times_out_leaves_the_pending_release_for_a_rerun(
    lamp: tuple[World, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§12 runner table, ``git tag -s``: with the signing bound lowered, a ``git`` that sleeps past it gives
    ``release.sign_failed``, no release tag and no unsigned tag, and the pending ref stays. A rerun with a working
    git and a signing key tags the release, signed, with a signature git verifies."""
    project, version = lamp
    stored = approved(project, version)
    signers = _ssh_signing(project, tmp_path)
    monkeypatch.setattr(tagging, "SIGN_LIMITS", ProbeLimits(timeout_s=1.0, max_output_bytes=64 * 1024))
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{_stub_git(tmp_path / 'stub', tmp_path / 'signing key')}{os.pathsep}{path}")

    started = time.monotonic()
    failed = compose(project.open(), version)

    assert _code(failed) == "release.sign_failed"
    assert isinstance(failed, Finding) and "timeout" in failed.message
    assert time.monotonic() - started < 25
    assert _release_tags(project) == []
    assert str(repo_of(project).references[stored.ref].target) == str(stored.commit)

    monkeypatch.setenv("PATH", path)
    found = composed(project, version)

    assert found.signed and found.findings == ()
    assert _release_tags(project) == [found.release_tag]
    assert tag_message(project, found.release_tag).approval == stored.approval
    verified = subprocess.run(
        ["git", "-C", str(project.root), "-c", f"gpg.ssh.allowedSignersFile={signers}", "verify-tag",
         found.release_tag.removeprefix("refs/tags/")],
        capture_output=True, check=False,
    )  # fmt: skip
    assert verified.returncode == 0, verified.stderr
    assert hashlib.sha256((project.folder / found.zip).read_bytes()).hexdigest() == found.zip_sha256
    assert repo_of(project).references.get(stored.ref) is None


def test_with_no_git_on_the_path_the_release_tag_is_unsigned_with_its_warning(
    lamp: tuple[World, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only no git, or no ``user.signingkey``, gives an unsigned tag: with no git on ``PATH`` the release is tagged
    by benchhand itself, with the warning ``release.unsigned``."""
    project, version = lamp
    approved(project, version)
    empty = tmp_path / "empty bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    found = composed(project, version)

    assert not found.signed and [each.code for each in found.findings] == ["release.unsigned"]
    assert _release_tags(project) == [found.release_tag]
