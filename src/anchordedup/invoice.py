"""Invoice data model.

An invoice carries two kinds of fields:

* *Anchored* fields -- seller identity, buyer identity, amount payable and due
  date.  These are the values the buyer confirms to a financier before the
  invoice is funded (buyer acknowledgement).  A fraudster cannot move them far
  without the buyer refusing to confirm.
* *Free* fields -- invoice number, issue date, line-item wording, formatting of
  names and identifiers.  The seller controls these completely.

The ``raw_*`` fields keep the exact strings the seller typed, so that a naive
exact-hash baseline sees the same bytes a real document would contain.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from typing import List


@dataclass(frozen=True)
class Invoice:
    invoice_no: str
    seller_name: str          # raw, as printed on the document
    seller_id: str            # raw tax / business identifier, as printed
    buyer_name: str
    buyer_id: str
    amount_cents: int         # gross amount payable, in minor units
    currency: str
    issue_date: date
    due_date: date
    line_items: List[str] = field(default_factory=list)
    date_format: str = "%Y-%m-%d"   # how dates are printed on the document

    # Ground-truth metadata used only by the experiments (never hashed).
    uid: int = -1             # id of the underlying real receivable
    pattern: str = "oneoff"   # billing pattern of the seller/buyer relation

    def raw_serialisation(self) -> str:
        """Byte-exact rendering of the document, as an exact-hash scheme sees it."""
        parts = [
            self.invoice_no,
            self.seller_name,
            self.seller_id,
            self.buyer_name,
            self.buyer_id,
            f"{self.amount_cents / 100:.2f}",
            self.currency,
            self.issue_date.strftime(self.date_format),
            self.due_date.strftime(self.date_format),
            *self.line_items,
        ]
        return "|".join(parts)

    def with_(self, **changes) -> "Invoice":
        return replace(self, **changes)
