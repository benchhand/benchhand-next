# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tool bodies of benchhand-core (spec 011, FR-060). Only the chain package reaches them: an edge module
never imports this package, and ``benchhand_core.middleware.build_chain`` binds them."""
