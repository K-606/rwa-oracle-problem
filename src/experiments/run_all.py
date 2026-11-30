"""Run every experiment in the paper and write tables (CSV/JSON) and figures (PDF).

    python -m experiments.run_all          # full run (~2 min); run from src/ or with PYTHONPATH=src
    python -m experiments.run_all --quick  # smaller samples, for a smoke test only

Inputs:  data/synthetic_book.csv (python -m experiments.generate_data)
Outputs: results/*.csv, results/summary.json, results/environment.json, figures/*.pdf
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from anchordedup import oprf  # noqa: E402
from anchordedup.data import OutstandingIndex  # noqa: E402
from anchordedup.fingerprint import AnchoredBucketed, AnchoredExact, ExactHash, KeyFieldHash  # noqa: E402
from anchordedup.manipulations import CONFIRMABLE, OUT_OF_MODEL, combined  # noqa: E402
from anchordedup.oprf import HmacPRF, MultiServerOPRF, OPRFServer  # noqa: E402
from anchordedup.registry import Registry  # noqa: E402

from experiments.common import FIG, RES, SEEDS, load_book, record_environment  # noqa: E402

# Palette (validated default categorical order) and print-safe hatches.
C = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK2, GRID = "#191919", "#666666", "#e7e7e7"
plt.rcParams.update({
    "font.family": "serif", "font.size": 8, "axes.edgecolor": "#c2c2c2",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
    "savefig.bbox": "tight", "pdf.fonttype": 42,
})


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0.0, c - h), min(1.0, c + h)


# ------------------------------------------------------------------ E1
def e1_detection(book, n_samples, seed=SEEDS["e1_detection"]):
    """Pairwise detection: does any probe of the manipulated copy equal the
    canonical key of the original?  (Equality is preserved by any PRF.)"""
    rng = random.Random(seed)
    sample = rng.sample(book, n_samples)
    schemes = [ExactHash(), KeyFieldHash(), AnchoredExact(), AnchoredBucketed()]
    rows = []
    for group, manips in [("confirmable", CONFIRMABLE), ("out_of_model", OUT_OF_MODEL)]:
        for mname, fn in manips.items():
            copies = [fn(inv, random.Random(rng.random())) for inv in sample]
            for s in schemes:
                hits = 0
                for inv, pieces in zip(sample, copies):
                    canon = s.canonical(inv)
                    if any(canon in s.probes(p) for p in pieces):
                        hits += 1
                p, lo, hi = wilson(hits, len(sample))
                rows.append(dict(group=group, manipulation=mname, scheme=s.name, detected=hits,
                                 n=len(sample), rate=p, ci_lo=lo, ci_hi=hi))
    df = pd.DataFrame(rows)
    df.to_csv(RES / "e1_detection.csv", index=False)
    return df


# ------------------------------------------------------------------ E2
def run_fp(book, scheme):
    """Feed the legitimate book (no fraud) through a registry in issue order.
    Every flag is a false positive.  Returns flags per pattern."""
    reg = Registry(scheme, HmacPRF())
    flags, totals = Counter(), Counter()
    for inv in book:
        d = reg.submit(inv, f"lender{inv.uid % 5}", inv.issue_date)
        totals[inv.pattern] += 1
        if d.flagged:
            flags[inv.pattern] += 1
    return flags, totals


def e2_false_positives(book, sweep_n, seed=SEEDS["e2_sweep"]):
    out = {}
    # (a) by pattern, all schemes
    rows = []
    for s in [ExactHash(), KeyFieldHash(), AnchoredExact(), AnchoredBucketed()]:
        flags, totals = run_fp(book, s)
        for pat in sorted(totals):
            rows.append(dict(scheme=s.name, pattern=pat, flagged=flags[pat], n=totals[pat],
                             rate=flags[pat] / totals[pat]))
        rows.append(dict(scheme=s.name, pattern="ALL", flagged=sum(flags.values()),
                         n=sum(totals.values()), rate=sum(flags.values()) / sum(totals.values())))
    by_pattern = pd.DataFrame(rows)
    by_pattern.to_csv(RES / "e2_fp_by_pattern.csv", index=False)
    out["by_pattern"] = by_pattern

    # (b) parameter sweep: FP rate on the book vs detection of the combined
    # confirmable manipulation, as functions of (eps, W).
    rng = random.Random(seed)
    sample = rng.sample(book, sweep_n)
    copies = [combined(inv, random.Random(rng.random()))[0] for inv in sample]
    rows = []
    for eps in [0.0025, 0.005, 0.01, 0.02, 0.05]:
        for w in [1, 2, 3, 5, 7, 14]:
            s = AnchoredBucketed(eps=eps, window_days=w)
            flags, totals = run_fp(book, s)
            det = sum(s.canonical(a) in s.probes(b) for a, b in zip(sample, copies))
            rows.append(dict(eps=eps, W=w, fp_rate=sum(flags.values()) / sum(totals.values()),
                             detection=det / len(sample)))
    sweep = pd.DataFrame(rows)
    sweep.to_csv(RES / "e2_sweep.csv", index=False)
    out["sweep"] = sweep
    return out


def plot_e2_sweep(out):
    sw = out["sweep"]
    eps_vals = sorted(sw.eps.unique())
    w_vals = sorted(sw.W.unique())
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.3))
    for ax, col, title, fmt in [
        (axes[0], "detection", "Detection of combined manipulation (%)", "{:.0f}"),
        (axes[1], "fp_rate", "False-positive rate on legitimate book (%)", "{:.2f}"),
    ]:
        m = sw.pivot(index="eps", columns="W", values=col).loc[eps_vals, w_vals].values * 100
        im = ax.imshow(m, cmap="Blues", aspect="auto", vmin=0, vmax=max(m.max(), 1e-9))
        ax.set_xticks(range(len(w_vals)), [str(w) for w in w_vals])
        ax.set_yticks(range(len(eps_vals)), [f"{e * 100:g}%" for e in eps_vals])
        ax.set_xlabel("Due-date window W (days)")
        ax.set_ylabel("Amount bucket width eps")
        ax.set_title(title, fontsize=8, color=INK)
        for (i, j), v in np.ndenumerate(m):
            ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=6.5,
                    color="white" if v > 0.6 * m.max() else INK)
        ax.spines[:].set_visible(False)
        # mark default
        ax.add_patch(plt.Rectangle((w_vals.index(3) - 0.5, eps_vals.index(0.01) - 0.5), 1, 1,
                                   fill=False, edgecolor=INK, linewidth=1.2))
    fig.tight_layout()
    fig.savefig(FIG / "e2_sweep.pdf")
    plt.close(fig)


# ------------------------------------------------------------------ E3
def unequal_split(total: int, k: int, rng: random.Random, min_gap: float = 0.03):
    """Split into k pieces whose amounts differ pairwise by more than min_gap,
    so the pieces do not collide with each other in the amount buckets (an
    equal split is caught by the fingerprint alone, see the paper)."""
    while True:
        w = [rng.uniform(0.5, 1.5) for _ in range(k)]
        amounts = [int(total * x / sum(w)) for x in w]
        amounts[-1] += total - sum(amounts)
        a = sorted(amounts)
        if all(a[i + 1] > a[i] * (1 + min_gap) for i in range(k - 1)):
            return amounts


def e3_split(book, n_frauds, seed=SEEDS["e3_split"]):
    """Split attack: an invoice already financed at one lender is split into k
    pieces that are presented to a second lender a few days later.  Varies the
    financing penetration (share of invoices financed at all) and k.

    The buyer's confirmation of what it owes the seller is taken on the day of
    each financing request (the buyer acknowledges every invoice anyway)."""
    idx = OutstandingIndex(book)
    rows = []
    for penetration in [0.1, 0.25, 0.5, 0.75, 1.0]:
        rng = random.Random(seed + int(penetration * 100))
        financed = [inv for inv in book if rng.random() < penetration]
        frauds = rng.sample(financed, min(n_frauds, len(financed)))
        events = []  # (day, order, kind, invoice)
        for inv in financed:
            events.append((inv.issue_date + timedelta(days=rng.randint(0, 3)), 0, "legit", inv))
        for inv in frauds:
            events.append((inv.issue_date + timedelta(days=rng.randint(4, 10)), 1, "fraud", inv))
        events.sort(key=lambda e: (e[0], e[1], e[3].uid))
        for k in [2, 4]:
            for exposure in [False, True]:
                reg = Registry(AnchoredBucketed(), HmacPRF(), exposure_check=exposure)
                fp = det = over = det_over = 0
                for day, _, kind, inv in events:
                    owed = idx.outstanding(inv, day) if exposure else None
                    if kind == "legit":
                        fp += reg.submit(inv, "lenderA", day, owed).flagged
                        continue
                    amounts = unequal_split(inv.amount_cents, k, rng)
                    pieces = [inv.with_(amount_cents=a, invoice_no=f"{inv.invoice_no}-{i + 1}")
                              for i, a in enumerate(amounts)]
                    # Would financing all pieces push the relation above what the
                    # buyer owes?  (Measured with the exposure ledger, which is
                    # identical in both arms because legitimate flows never flag.)
                    if exposure:
                        overfin = reg.open_exposure("audit", day, inv) + inv.amount_cents > owed
                    flagged = False
                    reg.begin_tentative()
                    for piece in pieces:
                        d = reg.submit(piece, "lenderB", day, owed)
                        flagged |= d.flagged
                    reg.rollback()
                    det += flagged
                    if exposure:
                        over += overfin
                        det_over += flagged and overfin
                rows.append(dict(penetration=penetration, pieces=k, exposure_check=exposure,
                                 n_legit=len(financed), fp=fp, fp_rate=fp / len(financed),
                                 n_fraud=len(frauds), detected=det, detection=det / len(frauds),
                                 overfinancing=over if exposure else None,
                                 detected_overfinancing=det_over if exposure else None))
    df = pd.DataFrame(rows)
    df.to_csv(RES / "e3_split.csv", index=False)
    return df


def plot_e3(df):
    fig, ax = plt.subplots(figsize=(3.4, 2.2))
    for j, k in enumerate([2, 4]):
        d = df[(df.pieces == k) & df.exposure_check]
        lo_hi = np.array([wilson(r.detected, r.n_fraud)[1:] for r in d.itertuples()]) * 100
        if k == 2:
            ax.fill_between(d.penetration * 100, lo_hi[:, 0], lo_hi[:, 1], color=C[j], alpha=0.15, linewidth=0)
        ax.plot(d.penetration * 100, d.detection * 100, marker="o" if k == 2 else "D",
                markersize=4 if k == 2 else 6, linewidth=1.6 if k == 2 else 0,
                markerfacecolor=C[j] if k == 2 else "none", color=C[j],
                label=f"exposure check, {k} pieces")
    d0 = df[(df.pieces == 2) & ~df.exposure_check]
    ax.plot(d0.penetration * 100, d0.detection * 100, marker="s", markersize=4, linewidth=1.2,
            color=C[3], linestyle="--", label="fingerprint only")
    ax.set_xlabel("Financing penetration (% of invoices financed)")
    ax.set_ylabel("Split attacks detected (%)")
    ax.set_ylim(-3, 103)
    ax.yaxis.grid(True, color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.legend(fontsize=6.5, loc="upper left")
    fig.savefig(FIG / "e3_split.pdf")
    plt.close(fig)


# ------------------------------------------------------------------ E4
def e4_performance(n_iter):
    rows = []
    xs = [f"probe-key-{i}".encode() for i in range(n_iter)]
    # HMAC baseline (non-oblivious)
    h = HmacPRF()
    t0 = time.perf_counter()
    h.evaluate_obliviously(xs)
    rows.append(dict(op="HMAC-SHA256 (non-oblivious baseline)", servers=0,
                     ms=(time.perf_counter() - t0) / n_iter * 1000))
    srv = OPRFServer()
    tb, ts, tu = [], [], []
    for x in xs:
        t = time.perf_counter(); r, b = oprf.blind(x); tb.append(time.perf_counter() - t)
        t = time.perf_counter(); e = srv.evaluate(b); ts.append(time.perf_counter() - t)
        t = time.perf_counter(); oprf.unblind(x, r, e); tu.append(time.perf_counter() - t)
    for name, v in [("Client blind", tb), ("Server evaluate (incl. point validation)", ts), ("Client unblind", tu)]:
        rows.append(dict(op=name, servers=1, ms=statistics.median(v) * 1000))
    for n in [1, 2, 3]:
        ms = MultiServerOPRF.create(n)
        keys = [f"k{i}".encode() for i in range(10)]  # 9 probes + 1 pair key per invoice
        reps = max(3, n_iter // 20)
        t = time.perf_counter()
        for _ in range(reps):
            ms.evaluate_obliviously(keys)
        rows.append(dict(op="Full invoice check (10 keys)", servers=n,
                         ms=(time.perf_counter() - t) / reps * 1000))
    df = pd.DataFrame(rows)
    df["bytes_per_key_per_server"] = 2 * oprf.ELEMENT_BYTES
    df.to_csv(RES / "e4_performance.csv", index=False)
    return df


# ------------------------------------------------------------------ E5
def e5_probing(book):
    """How many registry queries a malicious lender needs to learn whether some
    other lender financed an invoice for a known seller/buyer pair, by scanning
    the (amount bucket x due-date bucket) grid.  Each query covers a 3x3 block."""
    s = AnchoredBucketed()
    scenarios = [
        ("No prior knowledge", 50_00, 10_000_000_00, 365),
        ("Amount within +/-20%, due within +/-30 d", 0.8, 1.2, 60),
        ("Amount within +/-5%, due within +/-7 d", 0.95, 1.05, 14),
    ]
    quota_evals = 500  # per lender per day
    evals_per_query = 10
    rows = []
    for name, lo, hi, days in scenarios:
        amount_buckets = math.ceil(math.log(hi / lo) / math.log1p(s.eps))
        date_buckets = math.ceil(days / s.window_days)
        queries = math.ceil(amount_buckets / 3) * math.ceil(date_buckets / 3)
        rows.append(dict(scenario=name, amount_buckets=amount_buckets, date_buckets=date_buckets,
                         queries=queries, days_at_quota=queries * evals_per_query / quota_evals))
    df = pd.DataFrame(rows)
    df.to_csv(RES / "e5_probing.csv", index=False)

    # Honest query-to-registration ratio from a normal run (audit baseline).
    reg = Registry(s, HmacPRF())
    for inv in book:
        reg.submit(inv, f"lender{inv.uid % 5}", inv.issue_date)
    ratios = [reg.query_to_registration_ratio(f"lender{i}") for i in range(5)]
    return df, ratios


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    n1, n2, n3, n4 = (300, 200, 100, 200) if args.quick else (2000, 1000, 400, 2000)

    t0 = time.time()
    book = load_book()
    summary = {"book_size": len(book), "patterns": dict(Counter(i.pattern for i in book))}

    e1 = e1_detection(book, n1)  # reported as a table
    print(f"E1 done ({time.time() - t0:.0f}s)")
    e2 = e2_false_positives(book, n2); plot_e2_sweep(e2)
    print(f"E2 done ({time.time() - t0:.0f}s)")
    e3 = e3_split(book, n3); plot_e3(e3)
    print(f"E3 done ({time.time() - t0:.0f}s)")
    e4 = e4_performance(n4)
    print(f"E4 done ({time.time() - t0:.0f}s)")
    e5, ratios = e5_probing(book)
    print(f"E5 done ({time.time() - t0:.0f}s)")

    summary.update({
        "e1": e1.to_dict("records"),
        "e2_by_pattern": e2["by_pattern"].to_dict("records"),
        "e2_sweep": e2["sweep"].to_dict("records"),
        "e3": e3.to_dict("records"),
        "e4": e4.to_dict("records"),
        "e5": e5.to_dict("records"),
        "honest_query_registration_ratios": ratios,
        "samples": dict(e1=n1, e2_sweep=n2, e3_frauds=n3, e4_iters=n4),
    })
    (RES / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    record_environment("run_all" + ("_quick" if args.quick else ""))
    print(f"All done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
