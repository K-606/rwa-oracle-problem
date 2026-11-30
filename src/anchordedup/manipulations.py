"""Transformations a fraudster applies before presenting an already-financed
invoice to a second financier.

Threat model (Section III of the paper): each financier asks the buyer to
confirm the invoice before funding it.  An honest buyer confirms an invoice
whose amount is within ~1% and due date within ~3 days of its own records
(rounding, FX conversion, bank charges, weekend/holiday roll of the due date),
because ERP records rarely match a supplier's document to the cent and day.
Everything else on the document is under the seller's full control.

``CONFIRMABLE`` manipulations stay inside that envelope; ``OUT_OF_MODEL``
ones would need a colluding buyer (or a buyer that does not check) and are
reported separately as known limitations.
"""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Callable, Dict, List

from .data import format_id
from .invoice import Invoice
from .normalize import normalize_id

Manip = Callable[[Invoice, random.Random], List[Invoice]]


def _signed(rng: random.Random, lo: float, hi: float) -> float:
    return rng.uniform(lo, hi) * rng.choice([-1, 1])


def resubmit(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv]


def reformat(inv: Invoice, rng: random.Random) -> List[Invoice]:
    def name_variant(n: str) -> str:
        words = n.split()
        core, suffix = words[:-1], words[-1]
        style = rng.randrange(5)
        if style == 0:
            return n.upper()
        if style == 1:
            return " ".join(core)                      # drop legal form
        if style == 2:
            return " ".join(core) + ", " + suffix + "."
        if style == 3:
            return "\"" + " ".join(core) + "\" " + rng.choice(["TOO", "LLP", "Ltd."])
        return n.lower()

    def id_variant(raw: str) -> str:
        digits = normalize_id(raw).replace("BIN", "")
        return format_id(digits, rng.choice(["plain", "spaced", "prefixed"])) + rng.choice(["", " "])

    return [inv.with_(
        seller_name=name_variant(inv.seller_name),
        buyer_name=name_variant(inv.buyer_name),
        seller_id=id_variant(inv.seller_id),
        buyer_id=id_variant(inv.buyer_id),
        date_format=rng.choice(["%d.%m.%Y", "%d/%m/%Y", "%b %d, %Y", "%Y%m%d"]),
    )]


def renumber(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(invoice_no=f"INV{rng.randrange(10**6, 10**7)}")]


def reword(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(line_items=[f"Services rendered, ref {rng.randrange(1000, 9999)}"])]


def reissue_date(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(issue_date=inv.issue_date + timedelta(days=int(_signed(rng, 1, 10))))]


def amount_small(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(amount_cents=round(inv.amount_cents * (1 + _signed(rng, 0.001, 0.0099))))]


def due_small(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(due_date=inv.due_date + timedelta(days=rng.choice([-3, -2, -1, 1, 2, 3])))]


def combined(inv: Invoice, rng: random.Random) -> List[Invoice]:
    x = reformat(inv, rng)[0]
    x = renumber(x, rng)[0]
    x = reword(x, rng)[0]
    x = reissue_date(x, rng)[0]
    x = amount_small(x, rng)[0]
    x = due_small(x, rng)[0]
    return [x]


def amount_large(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(amount_cents=round(inv.amount_cents * (1 + _signed(rng, 0.05, 0.15))),
                      invoice_no=inv.invoice_no + "A")]


def due_large(inv: Invoice, rng: random.Random) -> List[Invoice]:
    return [inv.with_(due_date=inv.due_date + timedelta(days=int(_signed(rng, 10, 30))))]


def split2(inv: Invoice, rng: random.Random) -> List[Invoice]:
    a = inv.amount_cents // 2
    b = inv.amount_cents - a
    return [
        inv.with_(amount_cents=a, invoice_no=inv.invoice_no + "-1"),
        inv.with_(amount_cents=b, invoice_no=inv.invoice_no + "-2"),
    ]


def seller_affiliate(inv: Invoice, rng: random.Random) -> List[Invoice]:
    new_bin = "".join(str(rng.randint(0, 9)) for _ in range(12))
    return [inv.with_(seller_id=new_bin, seller_name=inv.seller_name.split()[0] + " Group LLP")]


CONFIRMABLE: Dict[str, Manip] = {
    "Identical resubmission": resubmit,
    "Reformatted names/IDs/dates": reformat,
    "New invoice number": renumber,
    "Reworded line items": reword,
    "Shifted issue date": reissue_date,
    "Amount changed < 1%": amount_small,
    "Due date moved 1-3 days": due_small,
    "All of the above combined": combined,
}

OUT_OF_MODEL: Dict[str, Manip] = {
    "Split into two invoices": split2,
    "Amount changed 5-15%": amount_large,
    "Due date moved 10-30 days": due_large,
    "Affiliate seller entity": seller_affiliate,
}
