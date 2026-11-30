"""Duplicate-financing registry.

The registry stores only PRF tags.  A lender that wants to finance an invoice:

1. computes the canonical and probe keys of the invoice locally;
2. obtains their PRF tags from the registry operators through the OPRF
   (operators never see the keys; each evaluation counts against the lender's
   daily quota);
3. asks the registry whether any probe tag is already registered;
4. if not flagged, registers the canonical tag.

Optionally the registry also runs an *exposure check* on the seller/buyer
relation: the total financed against a relation must not exceed what the
buyer has confirmed it owes the seller.  This is what catches split invoices,
which a per-invoice fingerprint cannot see.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .fingerprint import AnchoredBucketed, Scheme
from .invoice import Invoice


class RateLimitExceeded(Exception):
    pass


@dataclass
class Decision:
    duplicate: bool
    exposure_exceeded: bool = False
    matched_lenders: Tuple[str, ...] = ()

    @property
    def flagged(self) -> bool:
        return self.duplicate or self.exposure_exceeded


@dataclass
class _Entry:
    lender: str
    registered_on: date
    uid: int


@dataclass
class Registry:
    scheme: Scheme
    prf: object                                  # HmacPRF or MultiServerOPRF
    daily_quota: Optional[int] = None            # PRF evaluations per lender per day
    exposure_check: bool = False
    exposure_slack: float = 0.0                  # tolerated over-exposure (fraction)

    _tags: Dict[bytes, _Entry] = field(default_factory=dict)
    _usage: Dict[Tuple[str, date], int] = field(default_factory=lambda: defaultdict(int))
    _exposure: Dict[bytes, List[Tuple[int, date]]] = field(default_factory=lambda: defaultdict(list))
    stats_queries: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    stats_registrations: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    _journal: Optional[list] = None

    # ------------------------------------------------------------ experiments
    def begin_tentative(self) -> None:
        """Start recording registrations so they can be rolled back (used to
        let one attack's pieces see each other without polluting later runs)."""
        self._journal = []

    def rollback(self) -> None:
        for kind, key, value in reversed(self._journal or []):
            if kind == "tag":
                self._tags.pop(key, None)
            else:
                self._exposure[key].remove(value)
        self._journal = None

    def open_exposure(self, lender: str, today: date, inv: Invoice) -> int:
        assert isinstance(self.scheme, AnchoredBucketed)
        pair_tag = self.evaluate(lender, today, [self.scheme.pair_key(inv)])[0]
        return sum(a for a, due in self._exposure[pair_tag] if due >= today)

    # ------------------------------------------------------------ PRF access
    def evaluate(self, lender: str, today: date, keys: Sequence[str]) -> List[bytes]:
        if self.daily_quota is not None:
            used = self._usage[(lender, today)]
            if used + len(keys) > self.daily_quota:
                raise RateLimitExceeded(f"{lender} exceeded {self.daily_quota} evaluations on {today}")
        self._usage[(lender, today)] += len(keys)
        return self.prf.evaluate_obliviously([k.encode() for k in keys])

    # ------------------------------------------------------------ queries
    def check_tags(self, lender: str, probe_tags: Sequence[bytes]) -> Tuple[str, ...]:
        self.stats_queries[lender] += 1
        hits: Set[str] = set()
        for t in probe_tags:
            e = self._tags.get(t)
            if e is not None:
                hits.add(e.lender)
        return tuple(sorted(hits))

    def register_tag(self, lender: str, today: date, tag: bytes, uid: int) -> None:
        self.stats_registrations[lender] += 1
        if tag not in self._tags:
            self._tags[tag] = _Entry(lender, today, uid)
            if self._journal is not None:
                self._journal.append(("tag", tag, None))

    # ------------------------------------------------------------ full flow
    def submit(
        self,
        inv: Invoice,
        lender: str,
        today: date,
        buyer_confirmed_outstanding: Optional[int] = None,
        register_if_clean: bool = True,
    ) -> Decision:
        canonical = self.scheme.canonical(inv)
        probes = self.scheme.probes(inv)
        keys = list(dict.fromkeys([canonical, *probes]))  # de-duplicate, keep order
        tags = dict(zip(keys, self.evaluate(lender, today, keys)))

        matched = self.check_tags(lender, [tags[p] for p in probes])
        decision = Decision(duplicate=bool(matched), matched_lenders=matched)

        pair_tag = None
        if self.exposure_check and isinstance(self.scheme, AnchoredBucketed):
            pair_tag = self.evaluate(lender, today, [self.scheme.pair_key(inv)])[0]
            if buyer_confirmed_outstanding is not None:
                open_sum = sum(a for a, due in self._exposure[pair_tag] if due >= today)
                limit = buyer_confirmed_outstanding * (1 + self.exposure_slack)
                decision.exposure_exceeded = open_sum + inv.amount_cents > limit

        if register_if_clean and not decision.flagged:
            self.register_tag(lender, today, tags[canonical], inv.uid)
            if pair_tag is not None:
                rec = (inv.amount_cents, inv.due_date)
                self._exposure[pair_tag].append(rec)
                if self._journal is not None:
                    self._journal.append(("exp", pair_tag, rec))
        return decision

    def query_to_registration_ratio(self, lender: str) -> float:
        r = self.stats_registrations.get(lender, 0)
        return self.stats_queries.get(lender, 0) / max(r, 1)
