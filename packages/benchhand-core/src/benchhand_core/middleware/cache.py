# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain's cache slot (spec 011, FR-050, FR-053; research R6 and R14).

Until the fact cache lands in Phase 4 the slot is empty and every call passes through. The slot's interface
already carries the stamp's ``cached`` flag, so the step list doesn't change when a cache fills it (US7).

The step asks the cache for an answer on the way in (after validation and policy, so a refused call never reaches
it), and offers it the miss at commit, on the final stamped envelope, when the status is ``ok`` (research R6, "The
commit phase"). A miss that has no stamp, because the provenance step failed, isn't offered: a later lookup would
refuse it. A failed ``store`` gives the ``chain.cache.failed`` warning and nothing stored; a failed lookup
runs the body as a miss. The lookup gets a copy of the call, so it can't change the call it answers.

Whatever fills the slot MUST:

- keep the envelope ``store`` gets, with the miss's stamp in it, because the body doesn't run on a hit and reports
  no inputs (FR-050); the stored envelope keeps that call's chain warnings;
- publish a store atomically, as the last operation of ``store`` that can fail: the chain can't undo a store
  after it happens, and a store needs no undoing when a different step fails later;
- keep a deep copy of every envelope it stores and return a copy on a hit, because the chain's isolation covers
  the state it owns, not a reference a step keeps (see ``Step``); otherwise a later step that edits the envelope
  in place and raises changes the stored entry;
- make no result depend on whether the cache exists (FR-053)."""

from __future__ import annotations

import copy
from typing import Protocol

from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus

from benchhand_core.middleware.step import CacheOutcome, CallState, Envelope


class Cache(Protocol):
    """What fills the cache slot."""

    def lookup(self, call: CallState) -> Envelope | None:
        """The stored envelope of the call, with the miss's stamp in it, or None on a miss. ``call`` is a copy, and
        the answer must be one too. The step marks the stamp ``cached`` true, so the cache needn't."""
        ...

    def store(self, envelope: Envelope) -> None:
        """Keep the final envelope of a miss whose status is ``ok`` and that has its stamp. It is a copy the step
        made, but the cache still keeps its own deep copy, and publishes atomically as its last operation that can
        fail. Raise to report that nothing was stored."""
        ...


class CacheStep:
    """The cache slot's step. A call the cache answered has ``call.cache_outcome`` ``hit``, so the provenance step
    keeps the stored stamp."""

    def __init__(self, cache: Cache) -> None:
        self._cache = cache

    def inbound(self, call: CallState) -> Envelope | None:
        hit = self._cache.lookup(copy.deepcopy(call))
        if hit is None:
            call.cache_outcome = CacheOutcome.miss
            return None
        answer = hit.model_copy(deep=True)
        stamp = answer.provenance
        if stamp is None:
            raise ValueError("the cache answered without the miss's stamp")
        answer.provenance = stamp.model_copy(update={"cached": True})
        call.cache_outcome = CacheOutcome.hit
        return answer

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        # Only a call that reached the cache and missed is offered, only an ok result (FR-053), and only with the
        # stamp a hit replays (FR-050).
        envelope = call.envelope
        if (
            call.cache_outcome is CacheOutcome.miss
            and envelope is not None
            and envelope.status is EnvelopeStatus.ok
            and envelope.provenance is not None
        ):
            self._cache.store(envelope.model_copy(deep=True))
