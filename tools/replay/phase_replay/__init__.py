# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The phase replay: a record copy judged under the pinned legacy flow and the draft hybrid profile (bhn-db47).

It derives, per version, the stage, the server-side phase, freeze and issue eligibility under both models,
stale commitments, results accepted as not verified, and where each finding is routed. It is a simulation
for the owner's review gate, not the engine.
"""
