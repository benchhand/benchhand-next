"""What a hook gets besides its params: cancellation, progress, logs and artifacts."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchhand_contracts.models.provider.protocol_schema import Artifact, LogParams, ProgressParams

from .contract import to_wire
from .errors import RequestCancelled

Notify = Callable[[str, dict[str, Any]], None]


class Context:
    """One hook request in flight. The runtime makes it; a hook only reads and calls it."""

    def __init__(
        self,
        request_id: int,
        out_dir: Path,
        features: frozenset[str],
        cancelled: threading.Event,
        notify: Notify,
    ) -> None:
        self.request_id = request_id
        self.out_dir = out_dir
        self.features = features
        """The features the host offered and the provider asked for (protocol section 3)."""
        self._cancelled = cancelled
        self._notify = notify
        self._fraction = 0.0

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
        """Send ``$/progress`` about this request. Dropped when the host didn't offer ``progress``, and once
        the request is answered.

        ``fraction`` runs from 0 to 1 and must not decrease (protocol section 5)."""
        if fraction is not None:
            if fraction < self._fraction:
                raise ValueError(f"progress fraction {fraction} is below the last one, {self._fraction}")
            self._fraction = fraction
        if "progress" not in self.features:
            return
        params = ProgressParams(id=self.request_id, fraction=fraction, message=message, stage=stage)
        self._notify("$/progress", to_wire(params))

    def log(self, level: str, message: str, data: Any = None) -> None:
        """Send ``$/log``: ``debug``, ``info``, ``warning`` or ``error``."""
        self._notify(
            "$/log", to_wire(LogParams.model_validate({"level": level, "message": message, "data": data}))
        )

    def out_path(self, name: str) -> Path:
        """``outDir/<name>``, refused unless it stays under ``outDir`` (protocol section 4)."""
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError(f"{name!r} is not a plain path under outDir")
        path = self.out_dir / relative
        if not path.parent.resolve().is_relative_to(self.out_dir.resolve()):
            raise ValueError(f"{path} is not under outDir {self.out_dir}")
        return path

    def write_artifact(self, name: str, data: bytes, media_type: str, role: str) -> Artifact:
        """Write ``outDir/<name>`` and describe it (protocol section 6).

        The bytes go to a new temporary file that is renamed onto the name, so an existing file or symlink
        there is replaced, never written through, and concurrent writers of one name never mix their
        bytes. Refused unless the host offered ``artifacts``."""
        if not self.artifacts:
            raise RuntimeError("the host didn't offer the artifacts feature")
        path = self.out_path(name)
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
        if not self.artifacts:
            raise RuntimeError("the host didn't offer the artifacts feature")
        file = Path(path)
        file = self.out_path(str(file.relative_to(self.out_dir)) if file.is_absolute() else str(file))
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"artifact {file} is not a regular file")
        return self._describe(file, file.read_bytes(), media_type, role)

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
