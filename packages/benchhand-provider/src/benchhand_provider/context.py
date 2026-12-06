# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What a hook gets besides its params: cancellation, progress, logs and artifacts."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from benchhand_contracts.models.provider.protocol_schema import Artifact, LogParams, ProgressParams

from . import _safe_open
from .contract import to_wire
from .errors import RequestCancelled, RuleViolation

Notify = Callable[[str, dict[str, Any]], None]
"""Sends one notification about the request, or raises :class:`RuleViolation` (the runtime's check)."""


@dataclass(frozen=True)
class Request:
    """The request a :class:`Context` is about, as the runtime received it."""

    request_id: int
    out_dir: Path
    features: frozenset[str]
    """The features the host offered and the provider asked for (protocol section 3)."""
    cancelled: threading.Event


class Context:
    """One hook request in flight. The runtime makes it; a hook only reads and calls it."""

    def __init__(self, request: Request, notify: Notify) -> None:
        self.request_id = request.request_id
        self.out_dir = request.out_dir
        self.features = request.features
        self._cancelled = request.cancelled
        self._notify = notify
        self._fraction = 0.0
        self._fraction_lock = threading.Lock()

    @property
    def cancelled(self) -> bool:
        """True once the host sent ``$/cancelRequest`` for this request, or shut the provider down."""
        return self._cancelled.is_set()

    @property
    def artifacts(self) -> bool:
        """Whether the result may carry ``artifacts``: the host offered the feature (protocol section 3)."""
        return "artifacts" in self.features

    def raise_if_cancelled(self) -> None:
        """Stop the hook with ``request-cancelled`` if the host cancelled it."""
        if self._cancelled.is_set():
            raise RequestCancelled()

    def wait_cancelled(self, seconds: float) -> bool:
        """Sleep up to ``seconds``, waking early on a cancel. Returns whether the request is cancelled."""
        return self._cancelled.wait(seconds)

    def progress(
        self, fraction: float | None = None, message: str | None = None, stage: str | None = None
    ) -> None:
        """Send ``$/progress`` about this request (protocol section 5). Dropped when the host didn't offer
        ``progress``.

        Raises :class:`RuleViolation` for a ``fraction`` below the last one, before ``initialized``, and once
        the request is answered (FR-056)."""
        params = to_wire(ProgressParams(id=self.request_id, fraction=fraction, message=message, stage=stage))
        with self._fraction_lock:
            if fraction is not None and fraction < self._fraction:
                raise RuleViolation(f"progress fraction {fraction} is below the last one, {self._fraction}")
            self._notify("$/progress", params)
            if fraction is not None:
                self._fraction = fraction

    def log(self, level: str, message: str, data: Any = None) -> None:
        """Send ``$/log``: ``debug``, ``info``, ``warning`` or ``error``. Raises :class:`RuleViolation` before
        ``initialized`` and once the request is answered (FR-056)."""
        params = LogParams.model_validate({"level": level, "message": message, "data": data})
        self._notify("$/log", to_wire(params))

    def out_path(self, name: str) -> Path:
        """``outDir/<name>``, the name of an artifact. It only returns the name: it never writes and doesn't
        look at the file system. Raises :class:`RuleViolation` for a name that isn't a plain relative path.

        Writes go through the runtime's opener, which never follows a link (FR-056): :meth:`write_artifact`
        where the bytes are at hand, :meth:`open_out` where the hook writes the file itself, and
        :meth:`artifact` to describe a file written that way. These are the mediated routes. A hook that
        opens the returned name by path itself is outside the runtime's mediated-write guarantee: nothing
        checks a link at it, on the way to it, or at ``outDir``."""
        return self.out_dir.joinpath(*_safe_open.parts_of(name))

    def open_out(self, name: str) -> BinaryIO:
        """Open ``outDir/<name>`` for writing, emptied, making any missing folder on the way.

        No part of the name may be a link, and the leaf must be a regular file with one name or missing: the
        opener opens each part relative to the one before without following a link, so a link swapped in
        after a check fails the open (FR-056). Raises :class:`RuleViolation` for a refused name or a link."""
        self.out_path(name)  # the name is refused before any open
        with _safe_open.opened_dir(self.out_dir) as root:
            fd = _safe_open.open_under(root, name, os.O_WRONLY | os.O_CREAT)
        try:
            os.ftruncate(fd, 0)
        except BaseException:
            os.close(fd)
            raise
        return os.fdopen(fd, "wb")

    def write_artifact(self, name: str, data: bytes, media_type: str, role: str) -> Artifact:
        """Write ``outDir/<name>`` and describe it (protocol section 6).

        The bytes go to a new temporary file in the leaf's folder, renamed onto the name through the same
        folder descriptor, so concurrent writers of one name never mix their bytes. A link at the name or
        on the way to it is refused with :class:`RuleViolation`, never written through. Refused unless the
        host offered ``artifacts``."""
        self._need_artifacts()
        path = self.out_path(name)
        temporary = f".{path.name}.{self.request_id}.{threading.get_ident()}.tmp"
        with _safe_open.opened_dir(self.out_dir) as root:
            _safe_open.replace_under(root, name, data, temporary)
        return self._describe(path, data, media_type, role)

    def artifact(self, path: Path | str, media_type: str, role: str) -> Artifact:
        """Describe a file the hook wrote under ``outDir``, with its size and sha256 (protocol section 6).

        The file is read through the opener, so a link at it or on the way to it is refused with
        :class:`RuleViolation` and never followed. Refused for a path outside ``outDir``, and when the host
        didn't offer ``artifacts``. ``ValueError`` for a file that isn't a regular file."""
        self._need_artifacts()
        file = Path(path)
        if file.is_absolute():
            if not file.is_relative_to(self.out_dir):
                raise RuleViolation("an artifact path is not under outDir")
            file = file.relative_to(self.out_dir)
        name = file.as_posix()
        path = self.out_path(name)
        with _safe_open.opened_dir(self.out_dir) as root:
            fd = _safe_open.open_under(root, name, os.O_RDONLY)
        with os.fdopen(fd, "rb") as handle:
            data = handle.read()
        return self._describe(path, data, media_type, role)

    def _need_artifacts(self) -> None:
        if not self.artifacts:
            raise RuleViolation("the host didn't offer the artifacts feature")

    @staticmethod
    def _describe(path: Path, data: bytes, media_type: str, role: str) -> Artifact:
        return Artifact.model_validate(
            {
                "path": str(path),
                "mediaType": media_type,
                "role": role,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
