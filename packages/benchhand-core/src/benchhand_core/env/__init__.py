# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The environment doctor (spec 009, FR-019 to FR-030): ``DoctorService`` runs ``CheckSource`` objects and folds
their checks into a ``DoctorReport``. The setup planner lives in ``benchhand_core.env.setup``."""

from __future__ import annotations

from .checks import (
    CheckSource,
    ProviderNameError,
    check_from_finding,
    provider_id_segment,
    provider_id_segments,
)
from .doctor import PROVIDER_NAMES_CHECK_ID, DoctorService, fold_status

__all__ = [
    "PROVIDER_NAMES_CHECK_ID",
    "CheckSource",
    "DoctorService",
    "ProviderNameError",
    "check_from_finding",
    "fold_status",
    "provider_id_segment",
    "provider_id_segments",
]
