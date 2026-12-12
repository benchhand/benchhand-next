# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fuzz targets of the release eval (spec 017). This conftest registers the ``ci``, ``nightly`` and ``round``
hypothesis profiles and loads the one ``HYPOTHESIS_PROFILE`` names, ``ci`` by default. Each target counts its
cells' budgets with the session's ``fuzz_budget`` (FR-028). With ``BENCHHAND_EVAL_INSTALLED=1`` the installed-build
guard clears ``PYTHONPATH`` and ``VIRTUAL_ENV`` and fails the session when a ``benchhand*`` module loads from
outside the candidate environment's ``site-packages`` (FR-002, research R3)."""

from __future__ import annotations

import os

import pytest
from hypothesis import settings
from release_eval.budget import DEFAULT_PROFILE, PROFILE_VARIABLE, BudgetCounter, register_profiles
from release_eval.guard import clear_inherited_paths, guard_failure, installed_run

register_profiles(settings)
settings.load_profile(os.environ.get(PROFILE_VARIABLE, DEFAULT_PROFILE))


def pytest_configure(config: pytest.Config) -> None:
    if not installed_run():
        return
    clear_inherited_paths(os.environ)
    failure = guard_failure()
    if failure is not None:
        raise pytest.UsageError(failure)


@pytest.fixture(scope="session")
def fuzz_budget() -> BudgetCounter:
    """The budget counter of this run: one independent cell per tool, path parameter or matrix cell."""
    return BudgetCounter()
