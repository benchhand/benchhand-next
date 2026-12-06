# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The existing-entry primitive (bhn-gqey.5, p2a): names, trust and need, the leaf rules, absence, the act's
identity, the receipt binding and the mount identity (design note sections 2 and 18.4, 18.12, 18.13)."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from ancestry_support import foreign
from benchhand_core.storage import _entries, ancestry
from benchhand_core.storage._entries import (
    Entry,
    EntryRefused,
    Kind,
    Need,
    Place,
    ProvenAbsent,
    Trust,
    ViewAbsent,
    acquire,
    require_proven,
)

linux = pytest.mark.skipif(sys.platform != "linux", reason="Linux statx and /proc")
darwin = pytest.mark.skipif(sys.platform != "darwin", reason="macOS open rules")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "root"
    folder.mkdir(mode=0o755)
    os.chmod(folder, 0o755)
    return folder


@pytest.fixture
def place(root: Path) -> Iterator[Place]:
    chain = ancestry.open_folder(root)
    try:
        yield Place(chain)
    finally:
        chain.close()


def _file(folder: Path, name: str, mode: int = 0o644, data: bytes = b"x") -> Path:
    path = folder / name
    path.write_bytes(data)
    os.chmod(path, mode)
    return path


def _acquired(place: Place, name: str, need: Need, kind: Kind = Kind.FILE) -> Entry:
    got = acquire(place, name, kind, need, Trust.WRITER)
    assert isinstance(got, Entry)
    return got


def _grant(place: Place, name: str, ops: Need = Need.MOVE) -> _entries.Grant:
    return _entries.Grant(place, name, ops, key=_entries._MINT)


def _setfacl(path: Path, spec: str) -> None:
    if shutil.which("setfacl") is None:
        pytest.skip("setfacl is not installed")
    done = subprocess.run(["setfacl", "-m", spec, str(path)], capture_output=True, check=False)
    if done.returncode != 0:
        pytest.skip("ACLs are off on this file system")


# --- names and construction (C9) ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".", "..", "\0x", "x" * 256, b"x"])
def test_a_name_that_is_not_one_component_refuses_before_any_call(
    place: Place, name: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-C9a: refused before the chain is checked or any name is looked up."""
    calls: list[str] = []
    monkeypatch.setattr(ancestry, "protected", lambda chain: calls.append("protected") or True)
    with pytest.raises(EntryRefused) as refused:
        acquire(place, name, Kind.FILE, Need.READ, Trust.WRITER)  # type: ignore[arg-type]
    assert refused.value.why == _entries.NAME_REFUSED
    assert calls == []


def test_a_255_byte_name_is_one_component(place: Place, root: Path) -> None:
    _file(root, "y" * 255)
    with _acquired(place, "y" * 255, Need.READ) as entry:
        assert entry.read(10) == b"x"


@pytest.mark.parametrize("trust", [Trust.CONTENT, Trust.VIEW])
@pytest.mark.parametrize("need", [Need.REMOVE, Need.MOVE, Need.REPLACE, Need.LINK, Need.LOCK, Need.STATE])
def test_a_reader_never_holds_a_mutating_need(place: Place, root: Path, trust: Trust, need: Need) -> None:
    """T-C9d: refused at construction."""
    _file(root, "a")
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, need | Need.READ, trust)
    assert refused.value.why == _entries.NEEDS_WRITER
    assert (root / "a").exists()


def test_a_trust_changed_after_construction_refuses_at_use(place: Place, root: Path) -> None:
    """T-C9e: the use check holds even when the construction check was bypassed."""
    _file(root, "a")
    entry = _acquired(place, "a", Need.REMOVE)
    object.__setattr__(entry._held.request, "trust", Trust.CONTENT)
    with entry, pytest.raises(EntryRefused):
        entry.unlink()
    assert (root / "a").exists()


def test_an_entry_has_no_setters(place: Place, root: Path) -> None:
    _file(root, "a")
    with _acquired(place, "a", Need.READ) as entry, pytest.raises(AttributeError):
        entry._held = None  # type: ignore[misc]


def test_a_method_whose_need_was_not_acquired_is_a_programming_error(place: Place, root: Path) -> None:
    _file(root, "a")
    with _acquired(place, "a", Need.READ) as entry, pytest.raises(TypeError):
        entry.unlink()
    assert (root / "a").exists()


# --- receipts and absences are bound (C9) ------------------------------------------------------------------


def test_an_absence_of_another_name_does_not_authorize_a_rename(place: Place, root: Path) -> None:
    """T-C9f."""
    _file(root, "a")
    absent_c = acquire(place, "c", Kind.FILE, Need.REPLACE, Trust.WRITER)
    assert isinstance(absent_c, ProvenAbsent)
    with _acquired(place, "a", Need.MOVE) as entry, pytest.raises(EntryRefused) as refused:
        entry.rename(_grant(place, "b"), replacing=absent_c)
    assert refused.value.why == _entries.UNBOUND
    assert sorted(os.listdir(root)) == ["a"]


def test_a_raw_folder_chain_never_authorizes_a_rename(place: Place, root: Path) -> None:
    """C9: a raw `ancestry.Held` destination refuses; only a `Grant` minted by `storage.paths` authorizes."""
    _file(root, "a")
    absent = acquire(place, "b", Kind.FILE, Need.REPLACE, Trust.WRITER)
    with _acquired(place, "a", Need.MOVE) as entry, pytest.raises(EntryRefused) as refused:
        entry.rename(place.chain, replacing=absent)  # type: ignore[arg-type]
    assert refused.value.why == _entries.UNGRANTED
    with pytest.raises(TypeError):
        _entries.Grant(place, "b", Need.MOVE, key=object())
    assert sorted(os.listdir(root)) == ["a"]


def test_a_receipt_from_another_folder_does_not_authorize_a_replace(place: Place, root: Path) -> None:
    """T-C9g: same name, another parent."""
    other = root / "other"
    other.mkdir(mode=0o755)
    _file(root, "a")
    _file(root, "b", data=b"keep")
    _file(other, "b", data=b"other")
    other_chain = ancestry.open_folder(other)
    try:
        elsewhere = _acquired(Place(other_chain, ("other",)), "b", Need.REPLACE)
        with elsewhere, _acquired(place, "a", Need.MOVE) as entry, pytest.raises(EntryRefused) as refused:
            entry.rename(_grant(place, "b"), replacing=elsewhere)
    finally:
        other_chain.close()
    assert refused.value.why == _entries.UNBOUND
    assert (root / "a").read_bytes() == b"x"
    assert (root / "b").read_bytes() == b"keep"


def test_an_absence_proved_for_removal_does_not_authorize_a_replace(place: Place, root: Path) -> None:
    """T-C9h."""
    _file(root, "a")
    absent = acquire(place, "b", Kind.FILE, Need.REMOVE, Trust.WRITER)
    assert isinstance(absent, ProvenAbsent)
    with _acquired(place, "a", Need.MOVE) as entry, pytest.raises(EntryRefused) as refused:
        entry.rename(_grant(place, "b"), replacing=absent)
    assert refused.value.why == _entries.UNBOUND
    assert sorted(os.listdir(root)) == ["a"]


def test_a_bound_absence_authorizes_the_no_replace_rename(place: Place, root: Path) -> None:
    _file(root, "a")
    absent = acquire(place, "b", Kind.FILE, Need.REPLACE, Trust.WRITER)
    assert isinstance(absent, ProvenAbsent)
    with _acquired(place, "a", Need.MOVE) as entry:
        entry.rename(_grant(place, "b"), replacing=absent)
    assert sorted(os.listdir(root)) == ["b"]


# --- absence --------------------------------------------------------------------------------------------


def test_a_writer_below_an_unprotected_folder_gets_a_refusal_not_an_absence(place: Place, root: Path) -> None:
    """ML1: absence is proved only after the chain passes."""
    os.chmod(root, 0o777)
    with pytest.raises(ancestry.Breach) as refused:
        acquire(place, "missing", Kind.FILE, Need.READ, Trust.WRITER)
    assert refused.value.code == ancestry.ANCESTRY_UNPROTECTED


def test_a_reader_absence_is_not_accepted_by_a_writer(place: Place) -> None:
    """ML53 (Q8 ruling): a VIEW absence handed to a writer API refuses."""
    seen = acquire(place, "missing", Kind.FILE, Need.READ, Trust.VIEW)
    assert isinstance(seen, ViewAbsent)
    with pytest.raises(EntryRefused):
        require_proven(seen)


def test_a_non_enoent_lookup_is_a_refusal_never_absence(place: Place, root: Path) -> None:
    os.symlink("elsewhere", root / "link")
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "link", Kind.FOLDER, Need.READ, Trust.WRITER)
    assert refused.value.why == ancestry.LEAF_KIND


# --- the leaf rules (T8, T9) ------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", [0o666, 0o646, 0o664])
def test_remove_of_a_group_or_other_writable_file_refuses_and_keeps_it(
    place: Place, root: Path, mode: int
) -> None:
    """T8, ML3."""
    _file(root, "a", mode)
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, Need.REMOVE, Trust.WRITER)
    assert refused.value.why == ancestry.LEAF_SHARED
    assert (root / "a").exists()


def test_remove_of_an_open_folder_refuses_and_keeps_it(place: Place, root: Path) -> None:
    """T8: a 0o777 folder."""
    (root / "d").mkdir()
    os.chmod(root / "d", 0o777)
    with pytest.raises(EntryRefused):
        acquire(place, "d", Kind.FOLDER, Need.REMOVE, Trust.WRITER)
    assert (root / "d").is_dir()


@pytest.mark.parametrize("make", ["fifo", "link"])
def test_remove_of_a_fifo_or_link_refuses_and_keeps_it(place: Place, root: Path, make: str) -> None:
    """T8, ML5: a wrong type is a refusal, never damage, and nothing is opened."""
    if make == "fifo":
        os.mkfifo(root / "a")
    else:
        _file(root, "target")
        os.symlink("target", root / "a")
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, Need.REMOVE, Trust.WRITER)
    assert refused.value.why == ancestry.LEAF_KIND
    assert os.path.lexists(root / "a")


def test_a_file_another_user_owns_refuses(place: Place, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ML2."""
    path = _file(root, "a")
    foreign(monkeypatch, path)
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, Need.REMOVE, Trust.WRITER)
    assert refused.value.why == ancestry.OWNED
    assert path.exists()


def test_a_root_owned_file_counts_for_a_writer_but_not_for_state(
    place: Place, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _file(root, "a", 0o600)
    foreign(monkeypatch, path, uid=0)
    with _acquired(place, "a", Need.READ):
        pass
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, Need.STATE | Need.READ, Trust.WRITER)
    assert refused.value.why == ancestry.OWNED


def test_rename_with_a_hostile_source_refuses_and_both_names_stay(place: Place, root: Path) -> None:
    """T9, ML24."""
    _file(root, "a", 0o666)
    with pytest.raises(EntryRefused):
        acquire(place, "a", Kind.FILE, Need.MOVE, Trust.WRITER)
    assert sorted(os.listdir(root)) == ["a"]


def test_replace_of_a_hostile_destination_refuses_and_both_names_stay(place: Place, root: Path) -> None:
    """T9, ML25."""
    _file(root, "a")
    _file(root, "b", 0o666, b"theirs")
    with pytest.raises(EntryRefused):
        acquire(place, "b", Kind.FILE, Need.REPLACE, Trust.WRITER)
    assert (root / "a").read_bytes() == b"x"
    assert (root / "b").read_bytes() == b"theirs"


def test_replace_over_a_checked_destination_moves(place: Place, root: Path) -> None:
    _file(root, "a", data=b"new")
    _file(root, "b", data=b"old")
    with _acquired(place, "b", Need.REPLACE) as target, _acquired(place, "a", Need.MOVE) as source:
        source.rename(_grant(place, "b"), replacing=target)
    assert sorted(os.listdir(root)) == ["b"]
    assert (root / "b").read_bytes() == b"new"


def test_a_name_changed_between_acquisition_and_act_refuses(place: Place, root: Path) -> None:
    """ML7: the act's no-follow identity check."""
    _file(root, "a")
    entry = _acquired(place, "a", Need.REMOVE)
    os.rename(root / "a", root / "old")
    _file(root, "a", data=b"swapped in")
    with entry, pytest.raises(EntryRefused) as refused:
        entry.unlink()
    assert refused.value.why == ancestry.MOVED
    assert (root / "a").read_bytes() == b"swapped in"


def test_the_act_checks_the_chain_again(place: Place, root: Path) -> None:
    _file(root, "a")
    entry = _acquired(place, "a", Need.REMOVE)
    os.chmod(root, 0o777)
    with entry, pytest.raises(ancestry.Breach):
        entry.unlink()
    assert (root / "a").exists()


# --- fences and state files: private, one link, no ACL grant (T14a, ML55) ----------------------------------


def test_a_lock_on_a_fence_with_two_links_refuses(place: Place, root: Path) -> None:
    _file(root, "fence", 0o600)
    os.link(root / "fence", root / "alias")
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "fence", Kind.FILE, Need.LOCK, Trust.WRITER)
    assert refused.value.why == ancestry.LEAF_LINKED
    assert (root / "fence").stat().st_mode & 0o777 == 0o600


def test_a_lock_on_a_readable_fence_refuses_and_its_mode_is_unchanged(place: Place, root: Path) -> None:
    _file(root, "fence", 0o644)
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "fence", Kind.FILE, Need.LOCK, Trust.WRITER)
    assert refused.value.why == ancestry.LEAF_PRIVATE
    assert (root / "fence").stat().st_mode & 0o777 == 0o644


def test_a_private_fence_locks(place: Place, root: Path) -> None:
    import fcntl

    _file(root, "fence", 0o600)
    with _acquired(place, "fence", Need.LOCK) as fence, fence.lock(fcntl.LOCK_EX | fcntl.LOCK_NB):
        pass


@linux
def test_an_acl_write_grant_on_a_leaf_refuses(place: Place, root: Path) -> None:
    """ML4."""
    path = _file(root, "a", 0o644)
    _setfacl(path, "u:nobody:rw,m::r")  # the mask (group bits) hides the write; the entry still grants it
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "a", Kind.FILE, Need.REMOVE, Trust.WRITER)
    assert refused.value.why == ancestry.ACL_GRANTS


@linux
def test_an_acl_read_grant_refuses_a_state_file_but_not_a_read(place: Place, root: Path) -> None:
    """T5 at primitive level, ML15: STATE refuses any grant; a plain writer read allows a read grant."""
    path = _file(root, "state.sqlite", 0o600)
    _setfacl(path, "u:nobody:r")
    os.chmod(path, 0o600)  # the mask is the group bits; the named entry still grants read
    with _acquired(place, "state.sqlite", Need.READ) as entry:
        assert entry.read(1) == b"x"
    with pytest.raises(EntryRefused) as refused:
        acquire(place, "state.sqlite", Kind.FILE, Need.STATE | Need.READ, Trust.WRITER)
    assert refused.value.why == ancestry.ACL_ANY


# --- reads ----------------------------------------------------------------------------------------------


def test_a_state_entry_reopens_the_same_inode_for_writing(place: Place, root: Path) -> None:
    """`STATE`: `reopen(O_RDWR)` gives a write handle on the acquired inode, never on a name looked up again."""
    path = _file(root, "state.sqlite", 0o600)
    with _acquired(place, "state.sqlite", Need.STATE) as entry:
        fd = entry.reopen(os.O_RDWR)
        try:
            os.write(fd, b"y")
            assert os.fstat(fd).st_ino == path.stat().st_ino
        finally:
            os.close(fd)
        with pytest.raises(TypeError):
            entry.reopen(os.O_WRONLY)
    assert path.read_bytes() == b"y"


def test_a_read_past_its_bound_is_a_refusal(place: Place, root: Path) -> None:
    _file(root, "a", data=b"12345")
    with _acquired(place, "a", Need.READ) as entry:
        assert entry.read(5) == b"12345"
        with pytest.raises(_entries.EntryTooLarge):
            entry.read(4)


@linux
def test_a_reader_below_an_open_folder_still_reads_on_linux(
    place: Place, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T18 at primitive level."""
    monkeypatch.setattr(_entries, "_platform", lambda: "linux")
    _file(root, "a")
    os.chmod(root, 0o775)
    got = acquire(place, "a", Kind.FILE, Need.READ, Trust.CONTENT)
    assert isinstance(got, Entry)
    with got:
        assert got.read(1) == b"x"


@darwin
def test_a_reader_below_an_open_folder_refuses_on_macos(place: Place, root: Path) -> None:
    """T18's macOS twin: no open below the folder can refuse a FIFO, so the reader refuses by value."""
    _file(root, "a")
    os.chmod(root, 0o775)
    with pytest.raises(ancestry.Breach) as refused:
        acquire(place, "a", Kind.FILE, Need.READ, Trust.CONTENT)
    assert refused.value.why == ancestry.UNSAFE_OPEN_DARWIN


def test_a_linux_reader_without_proc_refuses_with_the_linux_text(
    place: Place, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux with no `/proc`: an unguarded reader refuses with its own text, never the macOS one (ML80)."""
    monkeypatch.setattr(_entries, "_platform", lambda: "linux")
    monkeypatch.setattr(_entries, "_proc_fd_present", lambda: False)
    _file(root, "a")
    os.chmod(root, 0o775)
    got = acquire(place, "a", Kind.FILE, Need.READ, Trust.CONTENT)
    assert isinstance(got, Entry)
    with got, pytest.raises(ancestry.Breach) as refused:
        got.read(1)
    assert refused.value.why == (
        "is a file below a folder another local user could change, and /proc isn't mounted, so the checked file "
        "can't be reopened safely; mount /proc, or run benchhand inside its container"
    )
    assert refused.value.why != ancestry.UNSAFE_OPEN_DARWIN
    os.chmod(root, 0o700)
    again = acquire(place, "a", Kind.FILE, Need.READ, Trust.CONTENT)
    assert isinstance(again, Entry)
    with again:
        assert again.read(1) == b"x"


@pytest.mark.parametrize("trust", list(Trust))
def test_darwin_refuses_a_file_below_an_open_folder_before_any_open(
    place: Place, root: Path, monkeypatch: pytest.MonkeyPatch, trust: Trust
) -> None:
    """T-C6 at primitive level, ML45, ML79: before the trust branch, and with no open below the folder."""
    _file(root, "a")
    os.chmod(root, 0o775)
    monkeypatch.setattr(_entries, "_platform", lambda: "darwin")
    opened: list[object] = []
    real = os.open
    monkeypatch.setattr(_entries.os, "open", lambda *a, **k: opened.append(a) or real(*a, **k))
    with pytest.raises(ancestry.Breach) as refused:
        acquire(place, "a", Kind.FILE, Need.READ, trust)
    assert opened == []
    if trust is not Trust.WRITER:
        assert refused.value.why == ancestry.UNSAFE_OPEN_DARWIN


# --- mount identity (C5) --------------------------------------------------------------------------------


def test_statx_layout_matches_the_uapi() -> None:
    """T-C5abi; ML76."""
    layout = ancestry._Statx
    assert ctypes.sizeof(layout) == 256
    assert layout.stx_mask.offset == 0x00
    assert layout.stx_mode.offset == 0x1C
    assert layout.stx_ino.offset == 0x20
    assert layout.stx_dev_major.offset == 0x88
    assert layout.stx_mnt_id.offset == 0x90


@linux
def test_a_libc_without_statx_refuses(place: Place, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-C5sym, ML77: the one stubbed case; never counted as the same mount."""
    monkeypatch.setattr(ancestry, "_platform", lambda: "linux")
    monkeypatch.setattr(ancestry, "_statx_libc", lambda: object())
    _file(root, "a")
    with pytest.raises(ancestry.Breach) as refused:
        acquire(place, "a", Kind.FILE, Need.READ, Trust.WRITER)
    assert refused.value.why == ancestry.MOUNT_UNCHECKED


@linux
def test_a_statx_without_the_mount_id_refuses(
    place: Place, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-C5u: the kernel left STATX_MNT_ID out of stx_mask (before Linux 5.8)."""
    real = ancestry._libc()
    assert real is not None

    class _Old:
        @staticmethod
        def statx(fd: Any, path: Any, flags: Any, mask: Any, buffer: Any) -> int:
            done = int(real.statx(fd, path, flags, mask, buffer))
            buffer._obj.stx_mask &= ~ancestry.STATX_MNT_ID
            return done

    monkeypatch.setattr(ancestry, "_statx_libc", lambda: _Old())
    _file(root, "a")
    with pytest.raises(ancestry.Breach) as refused:
        acquire(place, "a", Kind.FILE, Need.READ, Trust.WRITER)
    assert refused.value.why == ancestry.MOUNT_UNCHECKED


def _mountinfo_id(path: Path) -> int:
    """Field 1 of the /proc/self/mountinfo record whose mount point is `path`'s longest matching prefix and
    whose major:minor is its st_dev."""
    found = path.stat()
    device = f"{os.major(found.st_dev)}:{os.minor(found.st_dev)}"
    best: tuple[int, int] | None = None
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        point = fields[4].replace("\\040", " ")
        inside = str(path) == point or str(path).startswith(point.rstrip("/") + "/")
        if fields[2] == device and inside and (best is None or len(point) > best[0]):
            best = (len(point), int(fields[0]))
    assert best is not None
    return best[1]


@linux
def test_the_ctypes_statx_reads_the_real_mount_id(root: Path) -> None:
    """T-C5real: a real syscall, no mock, on the supported floor."""
    path = _file(root, "a")
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        mount = ancestry.statx_mount(fd)
        found = ancestry._Statx()
        libc = ancestry._libc()
        assert libc is not None
        assert libc.statx(fd, b"", ancestry.AT_EMPTY_PATH, ancestry.STATX_MNT_ID, ctypes.byref(found)) == 0
    finally:
        os.close(fd)
    assert found.stx_mask & ancestry.STATX_MNT_ID
    assert found.stx_ino == path.stat().st_ino
    assert mount == _mountinfo_id(path.resolve())
    native = getattr(os, "statx", None)
    if native is not None:  # Python 3.15 and later
        native_mask: int = getattr(os, "STATX_MNT_ID")  # noqa: B009 - Python 3.15 only
        assert native(path, native_mask).stx_mnt_id == mount


def test_a_different_device_on_the_same_mount_refuses() -> None:
    """ML78: a Btrfs subvolume shares the mount id and has its own st_dev."""
    here = os.stat(".")
    other = list(here)
    other[2] = here.st_dev + 1
    assert ancestry.same_mount(0, here, 0, os.stat_result(other)) == (ancestry.MOUNT_CROSSED, None)


def test_a_different_mount_on_the_same_device_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    """ML43: a same-device bind mount."""
    here = os.stat(".")
    monkeypatch.setattr(ancestry, "mount_of", lambda fd: fd)
    assert ancestry.same_mount(1, here, 2, here) == (ancestry.MOUNT_CROSSED, None)
    assert ancestry.same_mount(1, here, 1, here) is None


# --- the POSIX ACL shape (section 8.2; ML26-ML28) ------------------------------------------------------------

_U = 0xFFFFFFFF


def _acl(*entries: tuple[int, int, int]) -> bytes:
    import struct

    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)


def test_the_kernel_shape_parses() -> None:
    value = _acl((0x01, 6, _U), (0x02, 7, 1000), (0x04, 4, _U), (0x10, 6, _U), (0x20, 4, _U))
    assert ancestry._posix_shape(value) is not None


@pytest.mark.parametrize(
    "entries",
    [
        # out of order: OTHER before GROUP_OBJ (ML28)
        ((0x01, 6, _U), (0x20, 4, _U), (0x04, 4, _U)),
        # an unnamed entry with a named id (ML27)
        ((0x01, 6, 5), (0x04, 4, _U), (0x20, 4, _U)),
        # a named entry with the undefined id (ML27)
        ((0x01, 6, _U), (0x02, 4, _U), (0x04, 4, _U), (0x10, 4, _U), (0x20, 4, _U)),
        # a named user repeated (ML26)
        ((0x01, 6, _U), (0x02, 4, 7), (0x02, 4, 7), (0x04, 4, _U), (0x10, 4, _U), (0x20, 4, _U)),
    ],
)
def test_a_shape_the_kernel_never_writes_refuses(entries: tuple[tuple[int, int, int], ...]) -> None:
    assert ancestry._posix_shape(_acl(*entries)) is None


def test_a_default_acl_on_a_file_refuses() -> None:
    found = os.stat(__file__)
    value = _acl((0x01, 6, _U), (0x04, 4, _U), (0x20, 4, _U))
    default, access = ancestry._POSIX_ACLS[1], ancestry._POSIX_ACLS[0]
    assert ancestry._xattr_reason(default, value, found, any_grant=False) == ancestry.ACL_UNREADABLE
    assert ancestry._xattr_reason(access, value, found, any_grant=False) is None
