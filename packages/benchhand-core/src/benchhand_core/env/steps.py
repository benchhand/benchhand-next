# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The Phase 3 setup step sources (spec 009, B5; research R8; FR-037, FR-039).

Two sources plan steps for ``SetupPlanner``, with its step and source types:

- :class:`SystemLibrariesSource` plans the Linux system libraries of the browser and OCP (FR-037): an automatic
  step on Debian-family systems, a manual step elsewhere, and no step off Linux. Phase 3 plans it only. Its run
  is refused as not built until ``bhn-f2gy`` swaps in the Debian install.
- :class:`StorageSource` plans the managed files and the main line through spec 003's ``storage.setup(layout)``
  entry point (``bhn-xqpt``), which isn't built. Until ``bhn-lrtf`` swaps it in, the source refuses as not built:
  it plans nothing, so the plan is refused with ``setup.source_failed``, and nothing is written or reported done.

Reading ``os-release`` is the only host probe here, and it is injected. A refusal names the :class:`NotBuilt`
exception, never a path or a value read from the host."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from benchhand_contracts.models.env.setup_schema import SetupStep

from benchhand_core.env.setup import SetupContext, StepOutcome

__all__ = [
    "LIBRARIES_STEP",
    "NotBuilt",
    "StorageSource",
    "SystemLibrariesSource",
    "parse_os_release",
    "read_os_release",
]

LIBRARIES_STEP = "system.libraries"
"""The Linux system libraries step's id, automatic or manual."""

_DEBIAN_FAMILY = frozenset({"debian", "ubuntu"})
_OS_RELEASE = Path("/etc/os-release")
_LIBRARIES = ("libglvnd-glx", "libX11", "expat")
"""The OCP shared libraries, by their package names, for the manual step (reference ``test_setup.py:115``)."""


class NotBuilt(RuntimeError):  # noqa: N818 - named for what it says, not as an error suffix.
    """The owner of this step isn't built yet, so the step refuses (fail closed)."""


# Hand-rolled, not ``shlex``: shlex repairs an unterminated or mismatched quote or splits it into words, and
# os-release(5) wants a value unquoted, or in one matching pair of quotes. Anything else is malformed.
_VALUE = re.compile(
    r"""(?:"(?P<double>(?:[^"\\$`]|\\["\\$`])*)"|'(?P<single>[^']*)'|(?P<bare>[\w.+~/:@%,-]*))""",
    re.ASCII,
)
_IDENTIFIER = re.compile(r"[a-z0-9._-]+", re.ASCII)
_ANCESTRY_KEYS = ("ID", "ID_LIKE")
"""The only keys read: they establish Debian ancestry. Every other line is ignored, unvalidated."""


def _os_release_value(raw: str) -> str | None:
    """``raw`` unquoted per os-release(5), or ``None`` when its quoting is malformed."""
    match = _VALUE.fullmatch(raw)
    if match is None:
        return None
    if match["double"] is not None:
        return re.sub(r"\\(.)", r"\1", match["double"])
    return match["single"] if match["single"] is not None else match["bare"]


def _is_identifiers(value: str, *, single: bool) -> bool:
    """Whether ``value`` is one identifier (``single``) or a non-empty list of them."""
    tokens = value.split()
    return (len(tokens) == 1 if single else bool(tokens)) and all(_IDENTIFIER.fullmatch(t) for t in tokens)


def parse_os_release(text: str) -> dict[str, str]:
    """The ``ID`` and ``ID_LIKE`` of an ``os-release`` file, unquoted. If either is present but badly quoted, empty
    or not made of identifiers, nothing is returned, so the file can't establish Debian ancestry."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, raw = line.strip().partition("=")
        if not separator or key not in _ANCESTRY_KEYS:
            continue
        value = _os_release_value(raw)
        if value is None or not _is_identifiers(value, single=key == "ID"):
            return {}
        fields[key] = value
    return fields


def read_os_release(path: Path = _OS_RELEASE) -> dict[str, str]:
    """``path`` parsed, or nothing when it can't be read, which no step reads as Debian."""
    try:
        return parse_os_release(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return {}


def _is_debian_family(release: Mapping[str, str]) -> bool:
    names = {release.get("ID", "").lower(), *release.get("ID_LIKE", "").lower().split()}
    return bool(names & _DEBIAN_FAMILY)


class SystemLibrariesSource:
    """The Linux system libraries step (FR-037). ``release`` reads ``os-release`` and ``linux`` says whether the
    host is Linux; both are injected."""

    name = LIBRARIES_STEP

    def __init__(
        self,
        release: Callable[[], Mapping[str, str]] = read_os_release,
        *,
        linux: bool | None = None,
    ) -> None:
        self._release = release
        self._linux = sys.platform.startswith("linux") if linux is None else linux

    def plan(self, context: SetupContext) -> Sequence[SetupStep]:  # noqa: ARG002 - the protocol's signature.
        if not self._linux:
            return []
        if _is_debian_family(self._release()):
            reason = (
                "The browser and OCP need system libraries, and this Debian-family system can install them."
            )
            return [_libraries("Install the system libraries for the browser and OCP", reason, "automatic")]
        reason = (
            f"The browser and OCP need system libraries ({', '.join(_LIBRARIES)}). Install them with your "
            "system's package manager: setup's install is for Debian and Ubuntu only."
        )
        return [_libraries("Install the system libraries for the browser and OCP yourself", reason, "manual")]

    def run(self, step: SetupStep, context: SetupContext) -> StepOutcome:
        # STUB(bhn-f2gy): the Debian install runs here; Phase 3 only plans it.
        raise NotBuilt


def _libraries(title: str, reason: str, kind: str) -> SetupStep:
    return SetupStep.model_validate(
        {
            "id": LIBRARIES_STEP,
            "title": title,
            "reason": reason,
            "kind": kind,
            "needs_freecad": False,
            "state": "planned",
        }
    )


class StorageSource:
    """The managed-files and main-line steps, through spec 003's ``storage.setup(layout)`` (FR-039)."""

    name = "record.storage"

    def plan(self, context: SetupContext) -> Sequence[SetupStep]:
        # STUB(bhn-lrtf): plan the managed files and the main line through storage.setup (bhn-xqpt).
        raise NotBuilt

    def run(self, step: SetupStep, context: SetupContext) -> StepOutcome:
        # STUB(bhn-lrtf): run the restore and the main-line record through storage.setup (bhn-xqpt).
        raise NotBuilt
