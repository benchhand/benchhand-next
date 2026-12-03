# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The modules that register limits (ADR-0024, decision 2). Each owner registers its entries from its own module;
this list only names them, so ``REGISTRY`` imports each before its first read and a reader never sees a registry
an owner hasn't filled. ``tests/test_limit_owners.py`` checks the list against every module that calls the
registry's ``register()``."""

from __future__ import annotations

LIMIT_OWNERS: tuple[str, ...] = ("benchhand_core.env.limits",)
"""The owner modules, by import name: spec 009's own limits (FR-077)."""
