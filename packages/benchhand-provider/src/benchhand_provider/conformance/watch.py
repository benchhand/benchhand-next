"""What the kit can see of a provider's writes: before and after states of the directories it controls.

The kit watches the session's project root and the ``TMPDIR`` it gives the provider. It can't see writes
anywhere else: ``HOME`` (passed through, for caches), other absolute paths, or a file changed and restored
between two snapshots.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable
from pathlib import Path

HASH_LIMIT = 4 * 1024 * 1024

Signature = tuple[object, ...]
Snapshot = dict[Path, Signature]


def snapshot(roots: Iterable[Path]) -> Snapshot:
    """Every file, symlink and directory under ``roots``, with what identifies its contents."""
    found: Snapshot = {}
    for root in roots:
        for directory, dirnames, filenames in os.walk(root):
            base = Path(directory)
            for name in dirnames:
                path = base / name
                found[path] = ("link", os.readlink(path)) if path.is_symlink() else ("dir",)
            for name in filenames:
                found[base / name] = _file_signature(base / name)
    return found


def _file_signature(path: Path) -> Signature:
    if path.is_symlink():
        return ("link", os.readlink(path))
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return ("gone",)
    digest = hashlib.sha256(path.read_bytes()).hexdigest() if stat.st_size <= HASH_LIMIT else ""
    return ("file", stat.st_size, stat.st_mtime_ns, stat.st_ino, digest)


def changed(before: Snapshot, after: Snapshot) -> set[Path]:
    """Paths created, modified or deleted between two snapshots."""
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


def is_file_like(signature: Signature | None) -> bool:
    return signature is not None and signature[0] in ("file", "link")


def modified_ns(signature: Signature | None) -> int | None:
    if signature is not None and signature[0] == "file":
        value = signature[2]
        return value if isinstance(value, int) else None
    return None
