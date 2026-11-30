"""Fingerprint schemes.

Every scheme maps an invoice to

* one *canonical key*, which is registered when the invoice is financed, and
* a set of *probe keys*, which are looked up before financing.

A new invoice is flagged as a duplicate when any of its probe keys equals a
canonical key already in the registry.  Keys are plain strings here; before
they leave the lender they are passed through a (oblivious) PRF, see
``oprf.py`` and ``registry.py``.

Schemes
-------
ExactHash         hash of the byte-exact document (naive baseline).
KeyFieldHash      normalised seller id, buyer id, invoice number, exact amount
                  and issue date -- the "document fingerprint" style used by
                  deployed trade-finance registries.
AnchoredExact     only the anchored fields (seller, buyer, amount, due date),
                  normalised but compared exactly.
AnchoredBucketed  anchored fields, with amount and due date quantised into
                  buckets and +/-1 neighbour probing (our scheme).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from itertools import product
from typing import List

from .invoice import Invoice
from .normalize import normalize_id, party_key

_EPOCH = date(2000, 1, 1)


class Scheme:
    name: str = "abstract"

    def canonical(self, inv: Invoice) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    def probes(self, inv: Invoice) -> List[str]:
        return [self.canonical(inv)]


class ExactHash(Scheme):
    name = "Exact document hash"

    def canonical(self, inv: Invoice) -> str:
        return "EXACT|" + inv.raw_serialisation()


class KeyFieldHash(Scheme):
    name = "Key-field hash"

    def canonical(self, inv: Invoice) -> str:
        return "|".join([
            "KEYF",
            normalize_id(inv.seller_id),
            normalize_id(inv.buyer_id),
            normalize_id(inv.invoice_no),
            str(inv.amount_cents),
            inv.issue_date.isoformat(),
        ])


class AnchoredExact(Scheme):
    name = "Anchored, exact"

    def canonical(self, inv: Invoice) -> str:
        return "|".join([
            "ANCX",
            party_key(inv.seller_id, inv.seller_name),
            party_key(inv.buyer_id, inv.buyer_name),
            inv.currency.upper(),
            str(inv.amount_cents),
            inv.due_date.isoformat(),
        ])


@dataclass
class AnchoredBucketed(Scheme):
    """Anchored fields with quantisation and neighbour probing.

    Amount bucket  b_a = floor( ln(amount) / ln(1 + eps) )
    Due-date bucket b_d = floor( days_since_epoch / window_days )

    The canonical key uses (b_a, b_d); the probe set uses all nine
    combinations of (b_a + i, b_d + j) for i, j in {-1, 0, 1}.

    Guarantee (Lemma 1 in the paper): if two invoices share seller, buyer and
    currency, |ln(a'/a)| <= ln(1+eps) and |d' - d| <= window_days, then a
    probe of one hits the canonical key of the other.  Conversely a hit
    implies |ln(a'/a)| < 2 ln(1+eps) and |d' - d| < 2 * window_days, which
    bounds the false-positive region.
    """

    eps: float = 0.01
    window_days: int = 3
    probe_radius: int = 1

    @property
    def name(self) -> str:  # type: ignore[override]
        return f"Anchored, bucketed (eps={self.eps:g}, W={self.window_days}d)"

    def amount_bucket(self, amount_cents: int) -> int:
        return math.floor(math.log(max(amount_cents, 1)) / math.log1p(self.eps))

    def date_bucket(self, d: date) -> int:
        return (d - _EPOCH).days // self.window_days

    def _key(self, inv: Invoice, ba: int, bd: int) -> str:
        return "|".join([
            "ANCB",
            f"{self.eps:g}",
            str(self.window_days),
            party_key(inv.seller_id, inv.seller_name),
            party_key(inv.buyer_id, inv.buyer_name),
            inv.currency.upper(),
            str(ba),
            str(bd),
        ])

    def canonical(self, inv: Invoice) -> str:
        return self._key(inv, self.amount_bucket(inv.amount_cents), self.date_bucket(inv.due_date))

    def probes(self, inv: Invoice) -> List[str]:
        ba = self.amount_bucket(inv.amount_cents)
        bd = self.date_bucket(inv.due_date)
        r = range(-self.probe_radius, self.probe_radius + 1)
        return [self._key(inv, ba + i, bd + j) for i, j in product(r, r)]

    def pair_key(self, inv: Invoice) -> str:
        """Key of the seller/buyer relation, used by the exposure check."""
        return "|".join([
            "PAIR",
            party_key(inv.seller_id, inv.seller_name),
            party_key(inv.buyer_id, inv.buyer_name),
            inv.currency.upper(),
        ])


def default_schemes() -> List[Scheme]:
    return [ExactHash(), KeyFieldHash(), AnchoredExact(), AnchoredBucketed()]
