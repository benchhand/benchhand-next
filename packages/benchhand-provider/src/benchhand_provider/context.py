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
from typing import Any

from benchhand_contracts.models.provider.protocol_schema import Artifact, LogParams, ProgressParams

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
        """``outDir/<name>``, for a hook that writes the file itself. Raises :class:`RuleViolation` unless it
        stays under ``outDir``, and for a name that is already a symlink, wherever it points (FR-056).

        It checks the path when called and can't stop a link swapped in after the check: the write follows
        it. :meth:`write_artifact` can't be redirected that way; prefer it where the bytes are at hand."""
        path = self._under_out_dir(name)
        if path.is_symlink():  # with its folder under outDir, a leaf that is no link stays there too
            raise RuleViolation(f"{path} is a symlink")
        return path

    def _under_out_dir(self, name: str) -> Path:
        """``outDir/<name>`` for a plain relative name whose folder is under ``outDir``; the leaf may be
        anything."""
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise RuleViolation(f"{name!r} is not a plain path under outDir")
        path = self.out_dir / relative
        if not path.parent.resolve().is_relative_to(self.out_dir.resolve()):
            raise RuleViolation(f"{path} is not under outDir {self.out_dir}")
        return path

    def write_artifact(self, name: str, data: bytes, media_type: str, role: str) -> Artifact:
        """Write ``outDir/<name>`` and describe it (protocol section 6).

        The bytes go to a new temporary file that is renamed onto the name, so an existing file or symlink
        there is replaced, never written through, and concurrent writers of one name never mix their
        bytes. Refused unless the host offered ``artifacts``."""
        self._need_artifacts()
        path = self._under_out_dir(name)
        temporary = path.with_name(f".{path.name}.{self.request_id}.{threading.get_ident()}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        descriptor = os.open(temporary, flags, 0o644)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            os.replace(temporary, path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return self._describe(path, data, media_type, role)

    def artifact(self, path: Path | str, media_type: str, role: str) -> Artifact:
        """Describe a file the hook wrote under ``outDir``, with its size and sha256 (protocol section 6).

        Refused for a path outside ``outDir``, a symlink, and when the host didn't offer ``artifacts``."""
        self._need_artifacts()
        file = Path(path)
        if file.is_absolute():
            if not file.is_relative_to(self.out_dir):
                raise RuleViolation(f"{file} is not under outDir {self.out_dir}")
            file = file.relative_to(self.out_dir)
        file = self._under_out_dir(str(file))
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"artifact {file} is not a regular file")
        return self._describe(file, file.read_bytes(), media_type, role)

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
