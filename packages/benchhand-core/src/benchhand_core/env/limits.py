# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 009's fixed bounds (FR-066, FR-068 and FR-069; research R16; ADR-0024, ADR-0026): the probe bounds of
``doctor``, the managed download's bounds of ``setup``, and the walk bounds and list count of ``rules compile``.
Each was a ``doctor.*``, ``setup.*`` or ``rules.*`` setting once; each is now a constant at its old default, and
``benchhand.toml`` holds no ``doctor``, ``setup`` or ``rules`` table (security cut S24).

Only the probe bounds are read today. The download, extraction and walk bounds are for code that isn't built yet:
the managed FreeCAD download (spec 009 FR-068; spec 015) and the walk of ``rules compile`` (FR-069)."""

from __future__ import annotations

PROBE_TIMEOUT_S = 5.0
"""A probe's time limit, in seconds. ``env/probe.py`` reads it."""
PROBE_MAX_OUTPUT_BYTES = 65_536
"""A probe's output cap, in bytes: 64 KiB. ``env/probe.py`` reads it."""

DOWNLOAD_TIMEOUT_S = 1800
"""The longest the managed download may take, in seconds: 30 minutes. Bound for the managed download (FR-068), not
built yet."""
DOWNLOAD_MAX_BYTES = 2_147_483_648
"""The most bytes the managed download may fetch: 2 GiB. Bound for the managed download (FR-068), not built yet."""
EXTRACT_MAX_BYTES = 8_589_934_592
"""The most bytes the extraction of a download may write: 8 GiB. Bound for the extraction (FR-068), not built yet."""
EXTRACT_MAX_ENTRIES = 200_000
"""The most archive entries the extraction of a download may write. Bound for the extraction (FR-068), not built
yet."""

MAX_WALK_ENTRIES = 10_000
"""The most directory entries the walk of ``rules compile`` may visit under its root. Bound for the walk (FR-069),
not built yet."""
MAX_WALK_DEPTH = 32
"""How many levels below its root the walk of ``rules compile`` may descend. Bound for the walk (FR-069), not built
yet."""
MAX_LISTS = 256
"""The most rule lists one run of ``rules compile`` may compile. Bound for the walk (FR-069), not built yet."""
