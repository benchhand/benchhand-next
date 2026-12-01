# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The job handle's wire budget (spec 004 FR-058, research R21).

`JOB_HANDLE_MAX_BYTES` is the reserved budget of one `JobHandle` of `contracts/jobs/job.tsp` in RFC 8785 JSON: the
bytes spec 011's cut reserves for it inside spec 008's result bound. The largest handle the contract's field bounds
allow fits inside it, so it is not a tunable limit and has no entry in spec 009's limit registry (ADR-0024). A
wider field bound that pushes the largest handle past it needs a smaller bound elsewhere in the contract; a larger
reserved budget is the lead's call, because spec 011's fallback budget includes it.
"""

from __future__ import annotations

from typing import Final

JOB_HANDLE_MAX_BYTES: Final = 11_264
"""11 KiB, spec 011's estimate. tests/test_contracts_job_handle_bounds.py builds the largest handle the contract
accepts and checks that its RFC 8785 form fits."""
