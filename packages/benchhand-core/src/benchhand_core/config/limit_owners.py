# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The modules that declare limits (ADR-0024, decision 2). Each owner declares its entries in its own module, as
a ``LIMITS`` tuple of ``LimitEntry``, and registers nothing when imported. ``REGISTRY`` imports each module listed
here on its first read and publishes every ``LIMITS`` at once. ``tests/test_limit_owners.py`` checks the list
against every module that defines a module-level tuple of ``LimitEntry``, and that each listed module exports
``LIMITS``."""

from __future__ import annotations

LIMIT_OWNERS: tuple[str, ...] = (
    "benchhand_core.env.limits",
    "benchhand_core.flow.limits",
    "benchhand_core.cel.limits",
    "benchhand_core.storage.limits",
    "benchhand_core.jobs.limits",
    "benchhand_core.record.limits",
    "benchhand_core.config.provider_limits",
    "benchhand_core.middleware.limits",
)
"""The owner modules, by import name: spec 009's own limits (FR-077), then those of specs 001, 002, 003, 004, 006
and 007, 010 and 011."""
