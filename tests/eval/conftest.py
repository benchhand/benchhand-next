# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The simple cases and journeys of the release eval (spec 017). With ``BENCHHAND_EVAL_INSTALLED=1`` the
installed-build guard clears ``PYTHONPATH`` and ``VIRTUAL_ENV`` and fails the session when a ``benchhand*`` module
loads from outside the candidate environment's ``site-packages`` (FR-002, research R3). Unset, the guard is off,
for the PR shards that test the checkout."""

from __future__ import annotations

import os

import pytest
from release_eval.guard import clear_inherited_paths, guard_failure, installed_run


def pytest_configure(config: pytest.Config) -> None:
    if not installed_run():
        return
    clear_inherited_paths(os.environ)
    failure = guard_failure()
    if failure is not None:
        raise pytest.UsageError(failure)
