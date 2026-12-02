# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain's cache slot (spec 011, FR-050, FR-053; research R14).

Until the fact cache lands in Phase 4 the slot is empty and every call passes through. The slot's interface
already carries the stamp's ``cached`` flag, so the step list doesn't change when a cache fills it (US7).

Whatever fills the slot MUST:

- store the miss's stamp with its answer, because the body doesn't run on a hit and reports no inputs (FR-050);
- publish a store atomically, as the last operation of ``store`` that can fail: the chain can't undo a store
  after it happens, and a store needs no undoing when a different step fails later;
- keep a deep copy of every envelope it stores and return a copy on a hit, because the chain's isolation covers
  the state it owns, not a reference a step keeps (see ``Step``); otherwise a later step that edits the envelope
  in place and raises changes the stored entry;
- make no result depend on whether the cache exists (FR-053)."""

from __future__ import annotations

from typing import Protocol

from benchhand_core.middleware.step import CacheOutcome, CallState, Envelope


class Cache(Protocol):
    """What fills the cache slot."""

    def lookup(self, call: CallState) -> Envelope | None:
        """The stored envelope of the call, whose stamp is the miss's stamp, or None on a miss. It returns a
        copy. The step marks the stamp ``cached`` true, so the cache needn't."""
        ...

    def store(self, call: CallState) -> None:
        """Keep the envelope of a miss. ``call.envelope`` is the call's own object: store a deep copy of it.
        The outbound pass reaches the cache before the provenance step, so the stamp isn't on it yet; a cache
        that must store the stamp has to take it from a later hook of its own (open question, bhn-w1l5)."""
        ...


class CacheStep:
    """The cache slot's step: it asks the cache for an answer on the way in and offers it the miss on the way
    out. A call the cache answered is marked ``call.cache_outcome`` ``hit`` so the provenance step keeps the stored stamp."""

    def __init__(self, cache: Cache) -> None:
        self._cache = cache

    def inbound(self, call: CallState) -> Envelope | None:
        hit = self._cache.lookup(call)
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
        # Only a call that reached the cache and missed is offered: a refused call never is (FR-053).
        if call.cache_outcome is CacheOutcome.miss and call.envelope is not None:
            self._cache.store(call)

    def commit(self, call: CallState) -> None:
        return None
