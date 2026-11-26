"""What a hook gets besides its params: cancellation, progress, logs and artifacts."""

from __future__ import annotations

import hashlib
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
        """Send ``$/progress`` about this request. Dropped when the host didn't offer ``progress``.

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

    def artifact(self, path: Path | str, media_type: str, role: str) -> Artifact:
        """Describe a file the hook wrote under ``outDir``, with its size and sha256 (protocol section 6)."""
        file = Path(path)
        if not file.is_absolute():
            file = self.out_dir / file
        resolved = file.resolve()
        if not resolved.is_relative_to(self.out_dir.resolve()):
            raise ValueError(f"artifact {file} is not under outDir {self.out_dir}")
        digest = hashlib.sha256()
        size = 0
        with resolved.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
                size += len(block)
        return Artifact.model_validate(
            {
                "path": str(file),
                "mediaType": media_type,
                "role": role,
                "bytes": size,
                "sha256": digest.hexdigest(),
            }
        )
