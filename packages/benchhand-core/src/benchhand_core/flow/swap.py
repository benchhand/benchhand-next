# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The swap that puts one commit's text in place of one target (spec 001, FR-061, research R17, step 5).

Every rename is the no-replace rename, so none overwrites a file:

- **install**: the target is renamed aside to `<target>.flow-prev-<DR-NNN>`, the new bytes are put in place
  from a temporary file in the same folder, and the set-aside file is hashed. Its base hash or the commit's
  own text means the swap is done;
- **rollback**, when the set-aside file is neither, because a save landed before the swap: the target is
  renamed aside to `<target>.flow-new-<DR-NNN>` and hashed. The commit's text means no later save, and the
  set-aside file goes back as the target; anything else is a later save, which goes back as the target, with
  the set-aside file kept beside it;
- **occupied**: when a rename finds its destination taken, the swap stops and leaves every file where it is.

A leftover set-aside file is a crash mid-swap, which the same rules resolve. A rollback, an occupied
destination or a target that holds neither its base nor the commit's text is a conflict, naming each file
involved. No `.flow-*` file is ever unlinked: a writer that still holds the old target open can write to it
after any hash check.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, auto

from benchhand_core.flow.commits import Commit, keep_settled, write_new_file
from benchhand_core.flow.files import Root, confined_walk, read_in, regular_status, sha256_hex, sync_chain
from benchhand_core.record.store import NEW_DOCUMENT_MODE, FolderWalk
from benchhand_core.storage import ancestry
from benchhand_core.storage.bundles import rename_noreplace


class Action(Enum):
    """What one target needs, from the files found at it."""

    keep = auto()  # the target holds the commit's text, and any set-aside file its base or that text
    install = auto()  # the target is absent, and was absent when read
    swap = auto()  # the target holds its base hash
    install_from_aside = auto()  # a crash after the target was set aside and before the new bytes went in
    rollback = auto()  # the target holds the commit's text, and the set-aside file a save that landed before
    restore_aside = auto()  # a crash after a set-aside of a save; it goes back
    finish_rollback = auto()  # a crash mid-rollback
    conflict = auto()  # anything else: leave every file where it is


CONFLICTING = frozenset({Action.rollback, Action.restore_aside, Action.finish_rollback, Action.conflict})


@dataclass(frozen=True)
class Found:
    """The sha256 of the target and of its set-aside files, each None when absent."""

    target: str | None
    prev: str | None
    new: str | None


@dataclass(frozen=True)
class SwapOutcome:
    """Whether the target now holds the commit's text, else the project paths of every file involved."""

    ok: bool
    involved: tuple[str, ...] = ()


def _absent_target(found: Found, base: str | None, text: str) -> Action:
    if found.prev is None:
        return Action.install if base is None else Action.conflict
    return Action.install_from_aside if found.prev in (base, text) else Action.restore_aside


def _present_target(found: Found, base: str | None, text: str) -> Action:
    if found.target == text:
        return Action.keep if found.prev in (None, base, text) else Action.rollback
    if found.target == base and found.prev is None:
        return Action.swap
    return Action.conflict


def classify(found: Found, base: str | None, text: str) -> Action:
    """The action for a target whose base sha256 is `base` and whose new text has the sha256 `text`."""
    if found.new is not None:
        return Action.finish_rollback if found.target is None else Action.conflict
    if found.target is None:
        return _absent_target(found, base, text)
    return _present_target(found, base, text)


@dataclass(frozen=True)
class _Target:
    """One target of one commit, with its folder held open."""

    walk: FolderWalk
    commit: Commit
    path: str

    @property
    def name(self) -> str:
        return self.walk.name

    @property
    def prev(self) -> str:
        return f"{self.name}.flow-prev-{self.commit.decision_id}"

    @property
    def new(self) -> str:
        return f"{self.name}.flow-new-{self.commit.decision_id}"

    def shown(self, name: str) -> str:
        return "/".join((*self.walk.folders, name))

    def sha256(self, name: str) -> str | None:
        """The hash of the file `name` beside the target. A set-aside file, which a replay or a roll-back renames
        into the target's place, passes the guarded walk of an existing child first (`read_in` with `guard`), so
        one another local user could change is never installed (PR #207 round 5); the target itself is the
        user's record, hashed as it stands, and is only ever set aside, never installed from."""
        guard = None if name == self.name else self.walk.held
        data = read_in(self.walk.folder, name, self.shown(name), guard=guard)
        return None if data is None else sha256_hex(data)

    def found(self) -> Found:
        return Found(self.sha256(self.name), self.sha256(self.prev), self.sha256(self.new))

    def named(self) -> tuple[str, ...]:
        """The target's own path, present or not, then each of its set-aside files present."""
        sidecars = (self.prev, self.new)
        return (
            self.shown(self.name),
            *(self.shown(name) for name in sidecars if self.sha256(name) is not None),
        )

    def rename(self, source: str, destination: str) -> None:
        self.walk.check_still_placed()
        rename_noreplace(self.walk.held, source, self.walk.held, destination)
        os.fsync(self.walk.folder)


def put_new_bytes(target: _Target) -> None:
    """Put the commit's text in place of the absent target, from a private temporary file in its folder, with
    the mode of the set-aside file or, for a new file, `NEW_DOCUMENT_MODE`."""
    folder = target.walk.folder
    prev = regular_status(folder, target.prev, target.shown(target.prev))
    mode = NEW_DOCUMENT_MODE if prev is None else prev.st_mode & 0o7777
    temporary = f".{target.name}.{secrets.token_hex(8)}.tmp"
    write_new_file(target.walk.held, temporary, target.commit.texts[target.path].encode("utf-8"), mode)
    try:
        target.rename(temporary, target.name)
    except BaseException:
        with ancestry.mutating(target.walk.held), contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=folder)  # benchhand's own temporary, never a set-aside file
        raise
    sync_chain(target.walk)  # the folders the walk made on the way are durable before .done


def _roll_back(target: _Target, text: str) -> None:
    """The target holds the commit's text and the set-aside file a save: set the target aside again, then put
    back whichever of the two isn't the commit's text."""
    target.rename(target.name, target.new)
    _finish_rollback(target, text)


def _finish_rollback(target: _Target, text: str) -> None:
    if target.sha256(target.new) == text and target.sha256(target.prev) is not None:
        target.rename(target.prev, target.name)
    else:
        target.rename(target.new, target.name)


def _install_verified(target: _Target, base: str | None, text: str) -> SwapOutcome:
    """Put the new bytes in place, then check the set-aside file, if any: its base hash or the commit's text
    means the swap is done; anything else is a save that landed before, and the swap rolls back. Both a
    fresh swap and one a crash left after its set-aside end here."""
    put_new_bytes(target)
    if target.sha256(target.prev) in (base, text):  # a plain install has no base and no set-aside file
        return SwapOutcome(True)
    _roll_back(target, text)
    return SwapOutcome(False, target.named())


def _swap(target: _Target, base: str | None, text: str) -> SwapOutcome:
    """Set the target aside, then install and verify."""
    target.rename(target.name, target.prev)
    return _install_verified(target, base, text)


def _act(target: _Target, action: Action, base: str | None, text: str) -> SwapOutcome:
    if action is Action.keep:  # a stop may have come before its rename's folders were synced
        sync_chain(target.walk)
        return SwapOutcome(True)
    if action in (Action.install, Action.install_from_aside):
        return _install_verified(target, base, text)
    if action is Action.swap:
        return _swap(target, base, text)
    if action is Action.rollback:
        _roll_back(target, text)
    elif action is Action.restore_aside:
        target.rename(target.prev, target.name)
    elif action is Action.finish_rollback:
        _finish_rollback(target, text)
    return SwapOutcome(False, target.named())


@contextlib.contextmanager
def _target(root: Root, commit: Commit, path: str) -> Iterator[_Target]:
    with confined_walk(root, path) as walk:
        yield _Target(walk, commit, path)


def plan(root: Root, commit: Commit, path: str) -> Action:
    """The action `path` needs to hold `commit`'s text, changing nothing."""
    with _target(root, commit, path) as target:
        return classify(target.found(), commit.base[path], commit.new_sha256(path))


def settle(root: Root, commit: Commit, path: str) -> SwapOutcome:
    """Put `commit`'s text at `path` by the swap, or resolve a crash mid-swap; a conflict changes no file
    but by the rules above, and names every file involved. An occupied destination stops the swap there."""
    with _target(root, commit, path) as target:
        base, text = commit.base[path], commit.new_sha256(path)
        action = classify(target.found(), base, text)
        try:
            return _act(target, action, base, text)
        except FileExistsError:
            return SwapOutcome(False, target.named())


def resolve(root: Root, commit: Commit, path: str, planned: Action) -> tuple[str, ...]:
    """Resolve the target at `path`, which recovery's plan found in conflict (`planned`, one of CONFLICTING),
    and name every file involved, the target's own path always first. A crash mid-swap is resolved by the
    swap's rules, which never install; when the files no longer give the planned action, as after a hand edit
    since the plan, nothing is moved. An occupied destination stops it with every file where it is."""
    with _target(root, commit, path) as target:
        base, text = commit.base[path], commit.new_sha256(path)
        if planned is not Action.conflict and classify(target.found(), base, text) is planned:
            with contextlib.suppress(FileExistsError):
                _act(target, planned, base, text)
        return target.named()


def has_sidecar(root: Root, commit: Commit, path: str) -> bool:
    """Whether a `.flow-prev-*` or `.flow-new-*` name of `commit`'s swap is beside the target at `path`, by a
    status that follows no link; no byte of it is read and no folder is made."""
    try:
        with confined_walk(root, path, create=False) as walk:
            names = (f"{walk.name}.flow-{kind}-{commit.decision_id}" for kind in ("prev", "new"))
            return any(_present(walk.folder, name) for name in names)
    except FileNotFoundError:  # a folder of the path is missing
        return False


def _present(folder_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def keep_aside(root: Root, commit: Commit, path: str) -> None:
    """After the commit is done, move the target's set-aside files into `settled/<DR-NNN>/`."""
    with _target(root, commit, path) as target:
        folder = target.walk.folder
        names = [
            name
            for name in (target.prev, target.new)
            if regular_status(folder, name, target.shown(name)) is not None
        ]
        keep_settled(root, target.walk, names, commit.decision_id)
