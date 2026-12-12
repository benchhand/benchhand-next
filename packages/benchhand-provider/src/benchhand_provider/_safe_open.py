# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Open a file under ``outDir`` without following a link anywhere on the way (FR-056, protocol section 4).

This is the provider-side sibling of core's storage leaf primitive (bead bhn-gqey.5). It is the same pattern,
kept local because ``benchhand-provider`` doesn't depend on ``benchhand-core``, and the two converge later.

The root rule: ``outDir`` is reached through its parent, opened by path (so a system link above it, such as
macOS's ``/tmp`` or ``/var``, still works). The root itself is opened relative to the parent with
``O_NOFOLLOW``, so a link at the root is refused. The root must be owned by this user and not writable by its
group or others, and the parent must not be writable by its group or others unless it is sticky, as ``/tmp``
is. On Linux an ACL that grants write to another user or group sets the group write bit (the ACL mask), so
the mode check refuses it too. On macOS an extended ACL can grant write while the mode bits look private, so
the root's ACL, and a non-sticky parent's, is read through libSystem (``acl_get_fd_np``, by ``ctypes``): an
entry that lets anyone but the folder's owner write, delete or change it is refused, and so is an ACL that
can't be checked: one ``acl_valid`` rejects, a call that fails or can't be resolved, or a failed ``acl_free``.

Below the root, every part of the relative name is opened relative to the descriptor before it, with
``O_NOFOLLOW``, and so is the leaf. A link swapped in after any check fails the open, so nothing here checks a
path and then uses it. Every descriptor it opens is closed on every path, except the one :func:`open_under`
returns to its caller.
"""

from __future__ import annotations

import errno
import functools
import os
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from .errors import WINDOWS_REFUSAL, RuleViolation

_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR})
"""What an ``O_NOFOLLOW`` open of a link gives: ``ELOOP`` (Linux, macOS), ``EMLINK`` (FreeBSD), and
``ENOTDIR`` for a folder part that is a link or a file."""

_FILE_MODE = 0o644
_FOREIGN_WRITE = stat.S_IWGRP | stat.S_IWOTH
_SAFE_NEXT_STEP = "pass a fresh private outDir (created by this user, mode 0700)"


def _dir_flags() -> int:
    """Read at call time, after the platform guard: native Windows has no ``O_DIRECTORY``, and the import
    must still succeed there so the call can refuse with the container text (FR-069)."""
    return os.O_RDONLY | os.O_DIRECTORY


def _refuse_windows() -> None:
    """The opener needs ``dir_fd`` and ``O_NOFOLLOW``, which native Windows lacks (FR-069)."""
    if sys.platform == "win32":
        raise RuleViolation(WINDOWS_REFUSAL)


def parts_of(relative_name: str) -> tuple[str, ...]:
    """The parts of a plain relative name, split on ``/``.

    Raises :class:`RuleViolation` for an absolute name, a ``..`` or ``.`` part, and an empty part, before
    any open. The message names the relative name only, never a host path."""
    if relative_name.startswith(("/", "\\")) or Path(relative_name).is_absolute():
        raise RuleViolation("an absolute artifact name is refused: name a path relative to outDir")
    parts = tuple(relative_name.split("/"))
    if any(part in ("", ".", "..") or "\\" in part or "\0" in part for part in parts):
        raise RuleViolation(f"{relative_name!r} is not a plain relative name under outDir")
    return parts


def owner_and_mode(status: os.stat_result) -> tuple[int, int]:
    """The check seam: the owner and the mode the root rule reads from a ``stat_result``."""
    return status.st_uid, status.st_mode


def _root_refused(rule: str) -> RuleViolation:
    """A refusal at ``outDir`` itself. It names the rule and the next step, never the host path."""
    return RuleViolation(f"outDir is refused: {rule}; {_SAFE_NEXT_STEP}")


def _check_parent(parent: int) -> None:
    """A parent that others can write may swap the root, unless it is sticky (``/tmp``)."""
    owner, mode = owner_and_mode(os.fstat(parent))
    if mode & stat.S_ISVTX:
        return
    if mode & _FOREIGN_WRITE:
        raise _root_refused("its parent folder is writable by its group or others and is not sticky")
    _check_acl(parent, owner, "its parent folder")


def _check_root(root: int) -> None:
    owner, mode = owner_and_mode(os.fstat(root))
    if owner != os.getuid():
        raise _root_refused("it is not owned by this user")
    if mode & _FOREIGN_WRITE:
        raise _root_refused("it is writable by its group or others")
    _check_acl(root, owner, "it")


# Darwin's extended ACLs, from <sys/acl.h> and <membership.h> --------------------------------------------

_LIBSYSTEM = "/usr/lib/libSystem.B.dylib"
_ACL_TYPE_EXTENDED = 0x00000100
_ACL_FIRST_ENTRY, _ACL_NEXT_ENTRY = 0, -1
_ACL_EXTENDED_DENY = 2
_ID_TYPE_UID = 0
_ACL_WRITE_PERMS = (1 << 2, 1 << 4, 1 << 5, 1 << 6, 1 << 8, 1 << 10, 1 << 12, 1 << 13)
"""``ACL_WRITE_DATA`` (``ACL_ADD_FILE``), ``ACL_DELETE``, ``ACL_APPEND_DATA`` (``ACL_ADD_SUBDIRECTORY``),
``ACL_DELETE_CHILD``, ``ACL_WRITE_ATTRIBUTES``, ``ACL_WRITE_EXTATTRIBUTES``, ``ACL_WRITE_SECURITY`` and
``ACL_CHANGE_OWNER``."""


@functools.cache
def _acl_library() -> Any:
    """libSystem's ACL calls, resolved on first use. A failure raises and isn't cached, so each check refuses
    and a later one tries again."""
    import ctypes

    lib = ctypes.CDLL(_LIBSYSTEM, use_errno=True)
    ptr, cint, out = ctypes.c_void_p, ctypes.c_int, ctypes.POINTER
    signatures = {
        "acl_get_fd_np": ([cint, cint], ptr),
        "acl_valid": ([ptr], cint),
        "acl_get_entry": ([ptr, cint, out(ptr)], cint),
        "acl_get_tag_type": ([ptr, out(cint)], cint),
        "acl_get_permset": ([ptr, out(ptr)], cint),
        "acl_get_perm_np": ([ptr, cint], cint),
        "acl_get_qualifier": ([ptr], ptr),
        "mbr_uuid_to_id": ([ptr, out(ctypes.c_uint32), out(cint)], cint),
        "acl_free": ([ptr], cint),
    }
    for name, (argtypes, restype) in signatures.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = argtypes, restype
    return lib


_ACL_NEXT_STEP = (
    "remove the extended ACL from that folder with chmod -N, or pass a fresh private outDir in a folder that "
    "only its owner can write to"
)


def _check_acl(fd: int, owner: int, what: str) -> None:
    """Darwin: refuse an extended ACL entry that lets anyone but the folder's owner write, delete or change it,
    and refuse an ACL that can't be checked: a missing library or symbol, an ACL ``acl_valid`` rejects, a
    failed call, or a failed ``acl_free``. Each text is fixed: it names the rule and the next step, never a
    path, a value or the OS error."""
    if sys.platform != "darwin":
        return
    try:
        granted = _acl_grants_another(fd, owner)
    except Exception:  # the grant can't be ruled out
        raise RuleViolation(
            f"outDir is refused: the ACL on {what} can't be checked, so a write grant can't be ruled out; "
            f"{_ACL_NEXT_STEP}"
        ) from None
    if granted:
        raise RuleViolation(
            f"outDir is refused: {what} has an ACL that lets someone other than its owner write to it; "
            f"{_ACL_NEXT_STEP}"
        )


def _failed(call: str) -> OSError:
    import ctypes

    return OSError(ctypes.get_errno(), f"{call} failed")


def _free(lib: Any, handle: int, *, refused: bool) -> None:
    """The one ``acl_free`` attempt for ``handle``, made once the work on it is done. A failed free refuses,
    unless a refusal from that work is already on its way: that one wins."""
    if lib.acl_free(handle) != 0 and not refused:
        raise _failed("acl_free")


def _acl_grants_another(fd: int, owner: int) -> bool:
    import ctypes

    lib = _acl_library()
    ctypes.set_errno(0)
    acl = lib.acl_get_fd_np(fd, _ACL_TYPE_EXTENDED)
    if not acl:
        if ctypes.get_errno() == errno.ENOENT:
            return False  # the folder has no extended ACL
        raise _failed("acl_get_fd_np")
    try:
        granted = _validated_walk(lib, acl, owner)
    except BaseException:
        _free(lib, acl, refused=True)
        raise
    _free(lib, acl, refused=granted)
    return granted


def _validated_walk(lib: Any, acl: int, owner: int) -> bool:
    """Whether any entry of ``acl`` grants a write to someone but ``owner``. ``acl_get_entry`` answers
    ``EINVAL`` both at the end of the list and for an invalid ACL, so the ACL is checked with ``acl_valid``
    before the walk, and only then does ``EINVAL`` end it."""
    import ctypes

    ctypes.set_errno(0)
    if lib.acl_valid(acl) != 0:
        raise _failed("acl_valid")
    return any(_grants_another(lib, entry, owner) for entry in _entries(lib, acl))


def _entries(lib: Any, acl: int) -> Iterator[int | None]:
    """The entries of an ACL that passed ``acl_valid``."""
    import ctypes

    entry, which = ctypes.c_void_p(), _ACL_FIRST_ENTRY
    ctypes.set_errno(0)
    while lib.acl_get_entry(acl, which, ctypes.pointer(entry)) == 0:
        yield entry.value
        which = _ACL_NEXT_ENTRY
        ctypes.set_errno(0)
    if ctypes.get_errno() != errno.EINVAL:  # EINVAL ends a valid list; anything else is a walk that failed
        raise _failed("acl_get_entry")


def _grants_another(lib: Any, entry: int | None, owner: int) -> bool:
    """Whether ``entry`` allows a write permission to someone who can't be shown to be ``owner``."""
    import ctypes

    tag, permset = ctypes.c_int(), ctypes.c_void_p()
    if lib.acl_get_tag_type(entry, ctypes.pointer(tag)) != 0:
        raise _failed("acl_get_tag_type")
    if tag.value == _ACL_EXTENDED_DENY:
        return False
    if lib.acl_get_permset(entry, ctypes.pointer(permset)) != 0:
        raise _failed("acl_get_permset")
    found = [lib.acl_get_perm_np(permset.value, perm) for perm in _ACL_WRITE_PERMS]
    if any(result < 0 for result in found):
        raise _failed("acl_get_perm_np")
    return any(found) and not _is_owner(lib, entry, owner)


def _is_owner(lib: Any, entry: int | None, owner: int) -> bool:
    qualifier = lib.acl_get_qualifier(entry)
    if not qualifier:
        raise _failed("acl_get_qualifier")
    try:
        owned = _names_owner(lib, qualifier, owner)
    except BaseException:
        _free(lib, qualifier, refused=True)
        raise
    _free(lib, qualifier, refused=not owned)  # not the owner: the entry's grant refuses, and that wins
    return owned


def _names_owner(lib: Any, qualifier: int, owner: int) -> bool:
    import ctypes

    ident, kind = ctypes.c_uint32(), ctypes.c_int()
    if lib.mbr_uuid_to_id(qualifier, ctypes.pointer(ident), ctypes.pointer(kind)) != 0:
        return False  # not shown to be the owner
    return kind.value == _ID_TYPE_UID and ident.value == owner


def _open_root(parent: int, name: str) -> int:
    """The root, opened relative to its parent without following a link at the root."""
    try:
        return os.open(name, _dir_flags() | os.O_NOFOLLOW, dir_fd=parent)
    except OSError as exc:
        if exc.errno in _LINK_ERRNOS:
            raise _root_refused("it is a link or not a folder, and the runtime doesn't follow it") from None
        raise


def _root_fd(path: Path) -> int:
    """``path`` as a checked directory descriptor the caller closes (the root rule, module docstring)."""
    if path.name in ("", ".."):
        raise _root_refused("it doesn't name a folder")
    parent = os.open(path.parent, _dir_flags())
    try:
        _check_parent(parent)
        root = _open_root(parent, path.name)
    finally:
        os.close(parent)
    try:
        _check_root(root)
    except BaseException:
        os.close(root)
        raise
    return root


@contextmanager
def opened_dir(path: Path) -> Iterator[int]:
    """``path`` (the request's ``outDir``) as a directory descriptor, closed on exit.

    Raises :class:`RuleViolation` when the root rule refuses it."""
    _refuse_windows()
    fd = _root_fd(path)
    try:
        yield fd
    finally:
        os.close(fd)


def _refused(relative_name: str) -> RuleViolation:
    return RuleViolation(
        f"{relative_name!r} is a link or lies under one, and the runtime doesn't follow links"
    )


def _open_part(parent: int, part: str, relative_name: str, create: bool) -> int:
    """One folder part, opened relative to ``parent`` without following a link; made first if missing."""
    if create:
        try:
            os.mkdir(part, dir_fd=parent)
        except FileExistsError:
            pass  # a folder, or anything else the open below refuses
    try:
        return os.open(part, _dir_flags() | os.O_NOFOLLOW, dir_fd=parent)
    except OSError as exc:
        if exc.errno in _LINK_ERRNOS:
            raise _refused(relative_name) from None
        raise


def _walk(dir_fd: int, folders: tuple[str, ...], relative_name: str, create: bool) -> int:
    """The folder that holds the leaf, as a new descriptor the caller closes."""
    current = os.dup(dir_fd)
    try:
        for part in folders:
            following = _open_part(current, part, relative_name, create)
            os.close(current)
            current = following
    except BaseException:
        os.close(current)
        raise
    return current


@contextmanager
def parent_of(dir_fd: int, relative_name: str, *, create: bool) -> Iterator[tuple[int, str]]:
    """The folder that holds ``relative_name``'s leaf, as a descriptor closed on exit, and the leaf's name.

    With ``create``, a missing folder part is made."""
    _refuse_windows()
    parts = parts_of(relative_name)
    folder = _walk(dir_fd, parts[:-1], relative_name, create)
    try:
        yield folder, parts[-1]
    finally:
        os.close(folder)


def _open_leaf(folder: int, leaf: str, flags: int, mode: int) -> int:
    """The leaf open, relative to the folder the walk ended in. Never follows a link."""
    return os.open(leaf, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=folder)


def _checked_leaf(folder: int, leaf: str, relative_name: str, flags: int) -> int:
    """Opens the leaf and refuses anything but a regular file with one name (a hard link could reach
    outside ``outDir``). Returns a blocking descriptor the caller closes."""
    try:
        fd = _open_leaf(folder, leaf, flags, _FILE_MODE)
    except OSError as exc:
        if exc.errno in _LINK_ERRNOS:
            raise _refused(relative_name) from None
        raise
    try:
        status = os.fstat(fd)
        if not stat.S_ISREG(status.st_mode):
            raise ValueError(f"artifact {relative_name!r} is not a regular file")
        if flags & (os.O_WRONLY | os.O_RDWR) and status.st_nlink > 1:
            raise RuleViolation(f"{relative_name!r} has another name, which may lie outside outDir")
        os.set_blocking(fd, True)
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_under(dir_fd: int, relative_name: str, flags: int) -> int:
    """Open ``relative_name`` under the folder ``dir_fd`` and return the leaf's descriptor.

    Every folder part and the leaf are opened with ``O_NOFOLLOW`` relative to the part before; with
    ``O_CREAT`` a missing folder part is made first. Pass ``O_EXCL`` where the call only creates. Raises
    :class:`RuleViolation` for a refused name or a link, and ``ValueError`` for a leaf that isn't a regular
    file. Write without ``O_TRUNC`` and truncate the descriptor: the open can't truncate a file before the
    checks ran."""
    with parent_of(dir_fd, relative_name, create=bool(flags & os.O_CREAT)) as (folder, leaf):
        return _checked_leaf(folder, leaf, relative_name, flags)


def _write_and_close(fd: int, data: bytes) -> None:
    """Writes ``data`` through a buffered file that owns ``fd`` from here on, and closes it on every path."""
    try:
        handle = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)  # no file took ownership of fd
        raise
    with handle:  # closing the file closes fd, after a failed write too
        handle.write(data)


def _refuse_a_link_at(folder: int, leaf: str, relative_name: str) -> None:
    try:
        mode = os.lstat(leaf, dir_fd=folder).st_mode
    except FileNotFoundError:
        return
    if stat.S_ISLNK(mode):
        raise _refused(relative_name)


def replace_under(dir_fd: int, relative_name: str, data: bytes, temporary: str) -> None:
    """Write ``data`` to ``relative_name`` under ``dir_fd``, through a new temporary file in the same folder
    that is renamed onto the leaf.

    A link at the leaf is refused. One swapped in after that check is replaced by the rename, never
    written through. A failed write unlinks the temporary file through the same folder descriptor."""
    with parent_of(dir_fd, relative_name, create=True) as (folder, leaf):
        fd = _checked_leaf(folder, temporary, relative_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            _write_and_close(fd, data)
            _refuse_a_link_at(folder, leaf, relative_name)
            os.rename(temporary, leaf, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=folder)
            raise
