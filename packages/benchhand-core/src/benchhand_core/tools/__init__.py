# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tool bodies the registry binds to their descriptors (spec 011, FR-001). Only the chain runs them (FR-022):
an edge module never imports this package, and ``benchhand_core.middleware.build_chain`` binds them (FR-060)."""
