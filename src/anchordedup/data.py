"""Synthetic invoice book.

Real receivables data is confidential, so the experiments use a generated book
with the structure that matters for duplicate detection: many sellers and
buyers, and seller/buyer relations with different billing patterns.  The
recurring patterns (same buyer, same amount, regular dates) are the main
source of false positives for any fuzzy scheme, so they are over-represented
relative to their likely share in practice.
"""

from __future__ import annotations

import random
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Tuple

from .invoice import Invoice

PATTERNS = {
    # name: (weight, period_days or None, relative amount sd)
    "oneoff": (0.35, None, None),
    "monthly_fixed": (0.15, 30, 0.0),
    "monthly_variable": (0.15, 30, 0.15),
    "biweekly_fixed": (0.10, 14, 0.0),
    "weekly_fixed": (0.10, 7, 0.0),
    "weekly_variable": (0.15, 7, 0.03),
}

_ADJ = ["Altyn", "Steppe", "Nomad", "Caspian", "Silk", "Aral", "Tengri", "Baikonur",
        "Northern", "Eastern", "Global", "Prime", "Unity", "Atlas", "Orion", "Delta",
        "Summit", "Vector", "Granite", "Cedar", "Falcon", "Meridian", "Zenith", "Aurora"]
_NOUN = ["Logistics", "Trading", "Agro", "Systems", "Construction", "Foods", "Energy",
         "Textiles", "Metals", "Pharma", "Retail", "Engineering", "Packaging", "Supply",
         "Motors", "Telecom", "Chemicals", "Furniture", "Paper", "Electric"]
_SUFFIX = ["LLP", "JSC", "TOO", "Ltd", "LLC"]
_ITEMS = ["Delivery of goods per contract", "Transport services", "Raw materials",
          "Maintenance services", "Spare parts", "Packaging materials", "Consulting services",
          "Equipment rental", "Fuel supply", "Software licence", "Cleaning services",
          "Construction works", "Office supplies", "Freight forwarding"]


@dataclass(frozen=True)
class Party:
    name: str
    bin: str            # 12-digit business identification number
    id_format: str      # how this party's id tends to be printed


def _party(rng: random.Random, used: set) -> Party:
    while True:
        name = f"{rng.choice(_ADJ)} {rng.choice(_NOUN)} {rng.choice(_SUFFIX)}"
        bin_ = "".join(str(rng.randint(0, 9)) for _ in range(12))
        if (name, bin_) not in used:
            used.add((name, bin_))
            return Party(name, bin_, rng.choice(["plain", "spaced", "prefixed"]))


def format_id(bin_: str, style: str) -> str:
    if style == "spaced":
        return f"{bin_[:4]} {bin_[4:8]} {bin_[8:]}"
    if style == "prefixed":
        return f"BIN-{bin_}"
    return bin_


def _business_day(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def generate_book(
    n_sellers: int = 300,
    n_buyers: int = 150,
    n_relations: int = 900,
    start: date = date(2025, 1, 1),
    horizon_days: int = 365,
    seed: int = 7,
) -> List[Invoice]:
    rng = random.Random(seed)
    used: set = set()
    sellers = [_party(rng, used) for _ in range(n_sellers)]
    buyers = [_party(rng, used) for _ in range(n_buyers)]
    names = list(PATTERNS)
    weights = [PATTERNS[n][0] for n in names]

    invoices: List[Invoice] = []
    seq: Dict[int, int] = defaultdict(int)
    pairs = set()
    uid = 0
    while len(pairs) < n_relations:
        si, bi = rng.randrange(n_sellers), rng.randrange(n_buyers)
        if (si, bi) in pairs:
            continue
        pairs.add((si, bi))
        s, b = sellers[si], buyers[bi]
        pattern = rng.choices(names, weights)[0]
        _, period, sd = PATTERNS[pattern]
        terms = rng.choice([30, 45, 60])
        base = int(round(rng.lognormvariate(8.3, 1.2) * 100))  # median ~ 4,000.00
        base = max(base, 5_000)
        prefix = "".join(w[0] for w in s.name.split()[:2]).upper()

        if period is None:
            dates = sorted(start + timedelta(days=rng.randrange(horizon_days)) for _ in range(rng.randint(1, 6)))
        else:
            first = start + timedelta(days=rng.randrange(period))
            dates = [first + timedelta(days=k * period) for k in range((horizon_days - (first - start).days) // period + 1)]
            dates = [d for d in dates if (d - start).days < horizon_days]

        for d in dates:
            if period is None:
                amount = max(int(round(rng.lognormvariate(8.3, 1.2) * 100)), 5_000)
            elif sd == 0:
                amount = base
            else:
                amount = max(int(round(base * rng.lognormvariate(0, sd))), 5_000)
            seq[si] += 1
            invoices.append(Invoice(
                invoice_no=f"{prefix}-{d.year}-{seq[si]:05d}",
                seller_name=s.name,
                seller_id=format_id(s.bin, s.id_format),
                buyer_name=b.name,
                buyer_id=format_id(b.bin, b.id_format),
                amount_cents=amount,
                currency="USD",
                issue_date=d,
                due_date=_business_day(d + timedelta(days=terms)),
                line_items=[rng.choice(_ITEMS) for _ in range(rng.randint(1, 3))],
                uid=uid,
                pattern=pattern,
            ))
            uid += 1
    invoices.sort(key=lambda i: (i.issue_date, i.uid))
    return invoices


class OutstandingIndex:
    """What a buyer would confirm it owes a seller on a given day (open invoices)."""

    def __init__(self, invoices: List[Invoice]):
        self._by_pair: Dict[Tuple[str, str], List[Invoice]] = defaultdict(list)
        for inv in invoices:
            self._by_pair[self._k(inv)].append(inv)
        for v in self._by_pair.values():
            v.sort(key=lambda i: i.issue_date)
        self._issue_dates = {k: [i.issue_date for i in v] for k, v in self._by_pair.items()}

    @staticmethod
    def _k(inv: Invoice) -> Tuple[str, str]:
        from .normalize import party_key
        return party_key(inv.seller_id, inv.seller_name), party_key(inv.buyer_id, inv.buyer_name)

    def outstanding(self, inv: Invoice, today: date) -> int:
        k = self._k(inv)
        v = self._by_pair.get(k, [])
        hi = bisect_right(self._issue_dates.get(k, []), today)
        return sum(i.amount_cents for i in v[:hi] if i.due_date >= today)


# ------------------------------------------------------------------ CSV I/O
_CSV_FIELDS = ["uid", "pattern", "invoice_no", "seller_name", "seller_id", "buyer_name", "buyer_id",
               "amount_cents", "currency", "issue_date", "due_date", "line_items", "date_format"]


def book_to_csv(book: List[Invoice], path) -> None:
    import csv
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(_CSV_FIELDS)
        for i in book:
            w.writerow([i.uid, i.pattern, i.invoice_no, i.seller_name, i.seller_id, i.buyer_name,
                        i.buyer_id, i.amount_cents, i.currency, i.issue_date.isoformat(),
                        i.due_date.isoformat(), ";".join(i.line_items), i.date_format])


def book_from_csv(path) -> List[Invoice]:
    import csv
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append(Invoice(
                invoice_no=r["invoice_no"], seller_name=r["seller_name"], seller_id=r["seller_id"],
                buyer_name=r["buyer_name"], buyer_id=r["buyer_id"], amount_cents=int(r["amount_cents"]),
                currency=r["currency"], issue_date=date.fromisoformat(r["issue_date"]),
                due_date=date.fromisoformat(r["due_date"]),
                line_items=r["line_items"].split(";") if r["line_items"] else [],
                date_format=r["date_format"], uid=int(r["uid"]), pattern=r["pattern"],
            ))
    return out
