"""Why tags must be keyed: brute-forcing an *unkeyed* anchored-fingerprint registry.

If a registry (or a public chain) stored plain SHA-256 hashes of anchored keys,
anyone who knows a seller/buyer pair could enumerate every (amount bucket,
due-date bucket) cell and invert the hash, recovering the financed amount to
within 1% and the due date to within 3 days.  This script measures how long
that takes for invoices from the synthetic book.

    python -m experiments.dictionary_attack   # from src/ or with PYTHONPATH=src
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import time
from datetime import date, timedelta

from anchordedup.fingerprint import AnchoredBucketed, _EPOCH

from experiments.common import RES, SEEDS, load_book, record_environment


def main(n_targets: int = 20, seed: int = SEEDS["e6_dictionary"]) -> None:
    s = AnchoredBucketed()
    book = load_book()
    rng = random.Random(seed)
    targets = rng.sample(book, n_targets)

    # Search space an attacker would cover with no prior knowledge.
    lo_b, hi_b = s.amount_bucket(50_00), s.amount_bucket(10_000_000_00)
    d0, d1 = s.date_bucket(date(2025, 1, 1)), s.date_bucket(date(2026, 6, 30))
    cells = (hi_b - lo_b + 1) * (d1 - d0 + 1)

    times, found = [], 0
    for inv in targets:
        target = hashlib.sha256(s.canonical(inv).encode()).digest()
        t0 = time.perf_counter()
        hit = None
        for ba in range(lo_b, hi_b + 1):
            for bd in range(d0, d1 + 1):
                if hashlib.sha256(s._key(inv, ba, bd).encode()).digest() == target:
                    hit = (ba, bd)
                    break
            if hit:
                break
        times.append(time.perf_counter() - t0)
        if hit:
            found += 1
            amount_lo = math.exp(hit[0] * math.log1p(s.eps)) / 100
            due_lo = _EPOCH + timedelta(days=hit[1] * s.window_days)
            assert amount_lo <= inv.amount_cents / 100 < amount_lo * (1 + s.eps) + 0.01
            assert due_lo <= inv.due_date < due_lo + timedelta(days=s.window_days)

    out = dict(cells=cells, targets=n_targets, recovered=found,
               median_seconds=statistics.median(times), max_seconds=max(times))
    (RES / "e6_dictionary.json").write_text(json.dumps(out, indent=2))
    record_environment("dictionary_attack")
    print(out)


if __name__ == "__main__":
    main()
