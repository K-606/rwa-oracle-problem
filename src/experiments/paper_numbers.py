"""Turn the files in results/ into LaTeX macros and tables for the paper.

    python -m experiments.paper_numbers

Writes paper/generated/numbers.tex (one \\newcommand per number quoted in the
text) and paper/generated/tab_*.tex (table bodies).  The paper \\input{}s these
files, so no number in the paper is typed by hand.  If results/gas.csv is
missing (it needs Foundry: `make gas`), the gas macros print a visible
"[run make gas]" marker instead of a number.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from experiments.common import RES, ROOT

OUT = ROOT / "paper" / "generated"


def fmt_int(n: int) -> str:
    return f"{int(n):,}".replace(",", "{,}")


def pct(x: float, nd: int = 1) -> str:
    return f"{100 * x:.{nd}f}"


def wilson_low(k: int, n: int, z: float = 1.96) -> float:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h


def write_table(name: str, spec: str, header: str, body: str, footer: str = "") -> None:
    """Write a complete tabular environment, so the paper can \\input it anywhere."""
    (OUT / f"tab_{name}.tex").write_text(
        f"\\begin{{tabular}}{{{spec}}}\n\\toprule\n{header} \\\\\n\\midrule\n"
        f"{body.rstrip()}\n\\bottomrule\n{footer}\\end{{tabular}}\n")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    s = json.loads((RES / "summary.json").read_text())
    m: dict[str, str] = {}

    # ---------------------------------------------------------------- book
    m["NBook"] = fmt_int(s["book_size"])
    weekly = s["patterns"]["weekly_fixed"] + s["patterns"]["weekly_variable"]
    m["WeeklyShare"] = f"{round(100 * weekly / s['book_size'])}"

    # ---------------------------------------------------------------- E1
    e1 = pd.read_csv(RES / "e1_detection.csv")
    n1 = int(e1.n.iloc[0])
    m["NDet"] = fmt_int(n1)
    m["WilsonLow"] = pct(wilson_low(n1, n1))
    order_conf = list(dict.fromkeys(e1[e1.group == "confirmable"].manipulation))
    order_out = list(dict.fromkeys(e1[e1.group == "out_of_model"].manipulation))
    schemes = ["Exact document hash", "Key-field hash", "Anchored, exact",
               next(x for x in e1.scheme.unique() if x.startswith("Anchored, bucketed"))]
    piv = e1.pivot(index="manipulation", columns="scheme", values="rate")

    def det_rows(names):
        rows = []
        for mname in names:
            cells = []
            for sc in schemes:
                v = round(100 * piv.loc[mname, sc])
                cells.append(f"\\textbf{{{v}}}" if v == 100 else str(v))
            label = mname.replace("%", "\\%").replace("< 1", "$<$1").replace("1-3", "1--3") \
                .replace("5-15", "5--15").replace("10-30", "10--30")
            rows.append(f"{label} & " + " & ".join(cells) + r" \\")
        return "\n".join(rows)

    write_table(
        "detection", "@{}lcccc@{}",
        r"Manipulation & Exact & Key-field & Anch.-exact & \textbf{Ours}",
        "\\multicolumn{5}{@{}l}{\\emph{Within the buyer's confirmation envelope}}\\\\\n"
        + det_rows(order_conf)
        + "\n\\midrule\n\\multicolumn{5}{@{}l}{\\emph{Outside the envelope (needs buyer collusion or a split)}}\\\\\n"
        + det_rows(order_out))
    ours = e1[e1.scheme == schemes[3]]
    m["OursConfDetected"] = str(int((ours[ours.group == "confirmable"].rate == 1).sum()))
    kf = e1[(e1.scheme == "Key-field hash") & (e1.group == "confirmable")]
    m["KeyFieldConfDetected"] = str(int((kf.rate == 1).sum()))
    m["NConf"] = str(len(order_conf))

    # ---------------------------------------------------------------- E2
    fp = pd.read_csv(RES / "e2_fp_by_pattern.csv")
    o = fp[fp.scheme == schemes[3]].set_index("pattern")
    labels = [("oneoff", "One-off"), ("monthly_fixed", "Monthly, fixed"),
              ("monthly_variable", "Monthly, variable (15\\%)"), ("biweekly_fixed", "Biweekly, fixed"),
              ("weekly_fixed", "Weekly, fixed"), ("weekly_variable", "Weekly, variable (3\\%)")]
    rows = [f"{lab} & {fmt_int(o.loc[k, 'n'])} & {int(o.loc[k, 'flagged'])} \\\\" for k, lab in labels]
    total = o.loc["ALL"]
    rows.append("\\midrule")
    rows.append(f"Total & {fmt_int(total.n)} & {int(total.flagged)} ({total.rate * 100:.3f}\\%) \\\\")
    write_table("fp", "@{}lrr@{}", "Billing pattern & Invoices & Flagged", "\n".join(rows))
    m["FPCount"] = str(int(total.flagged))
    m["FPRate"] = f"{total.rate * 100:.3f}"
    for sc, key in [("Exact document hash", "FPExact"), ("Key-field hash", "FPKeyField")]:
        m[key] = str(int(fp[(fp.scheme == sc) & (fp.pattern == "ALL")].flagged.iloc[0]))

    sw = pd.read_csv(RES / "e2_sweep.csv")
    big_w = sw[sw.W >= 5]
    m["SweepFPMin"] = f"{round(100 * big_w.fp_rate.min())}"
    m["SweepFPMax"] = f"{round(100 * big_w.fp_rate.max())}"
    m["NSweep"] = fmt_int(s["samples"]["e2_sweep"])

    # ---------------------------------------------------------------- E3
    e3 = pd.read_csv(RES / "e3_split.csv")
    ex = e3[(e3.exposure_check) & (e3.pieces == 2)].sort_values("penetration")
    m["NSplit"] = fmt_int(int(ex.n_fraud.iloc[0]))
    m["SplitDetLow"] = pct(ex.detection.iloc[0])
    m["SplitDetHigh"] = pct(ex.detection.iloc[-1])
    m["SplitPenLow"] = f"{round(100 * ex.penetration.iloc[0])}"
    m["SplitPenHigh"] = f"{round(100 * ex.penetration.iloc[-1])}"
    over = [int(v) for v in ex.overfinancing]
    m["SplitOverList"] = ", ".join(str(v) for v in over[:-1]) + f" and {over[-1]}"
    m["SplitPenList"] = ",".join(str(round(100 * p)) for p in ex.penetration)
    assert (ex.overfinancing == ex.detected_overfinancing).all(), "exposure check missed an over-financing"
    same_k = (e3[(e3.exposure_check) & (e3.pieces == 2)].detection.values
              == e3[(e3.exposure_check) & (e3.pieces == 4)].detection.values).all()
    m["SplitKInvariant"] = "identical" if same_k else "different"
    fp_only = e3[~e3.exposure_check]
    m["SplitFingerprintOnly"] = pct(fp_only.detection.max())
    expo_fp = e3[e3.exposure_check].fp.max() - e3[~e3.exposure_check].fp.max()
    m["SplitExposureFP"] = str(int(expo_fp))

    # ---------------------------------------------------------------- E4
    e4 = pd.read_csv(RES / "e4_performance.csv")

    def ms(op, servers=1):
        return float(e4[(e4.op.str.startswith(op)) & (e4.servers == servers)].ms.iloc[0])

    rows = [
        f"HMAC-SHA256 tag (non-oblivious baseline) & {ms('HMAC', 0) * 1000:.1f}\\,$\\mu$s \\\\",
        f"Client blind & {ms('Client blind') * 1000:.0f}\\,$\\mu$s \\\\",
        f"Operator evaluate (incl.\\ point validation) & {ms('Server evaluate') * 1000:.0f}\\,$\\mu$s \\\\",
        f"Client unblind & {ms('Client unblind') * 1000:.0f}\\,$\\mu$s \\\\",
    ] + [f"Full invoice check (10 keys), {n} operator{'s' if n > 1 else ''} & {ms('Full invoice', n):.2f}\\,ms \\\\"
         for n in (1, 2, 3)]
    write_table("perf", "@{}lr@{}", "Operation & Time", "\n".join(rows))
    m["CheckOne"] = f"{ms('Full invoice', 1):.1f}"
    m["CheckThree"] = f"{ms('Full invoice', 3):.1f}"
    bpk = int(e4.bytes_per_key_per_server.iloc[0])
    m["BytesPerKey"] = str(bpk)
    m["BytesPerInvoice"] = fmt_int(bpk * 10)
    m["NPerfIter"] = fmt_int(s["samples"]["e4_iters"])

    # ---------------------------------------------------------------- E5
    e5 = pd.read_csv(RES / "e5_probing.csv")
    names = ["None (\\$50--\\$10M, 1 year)", "Amount $\\pm20\\%$, due $\\pm30$\\,d", "Amount $\\pm5\\%$, due $\\pm7$\\,d"]
    rows = [f"{n} & ${r.amount_buckets}\\times{r.date_buckets}$ & {fmt_int(r.queries)} & {r.days_at_quota:.1f} \\\\"
            for n, r in zip(names, e5.itertuples())]
    write_table("probe", "@{}lrrr@{}", r"Prober's prior knowledge & Cells & Queries & Days\textsuperscript{*}",
                "\n".join(rows),
                footer="\\multicolumn{4}{@{}l}{\\footnotesize *at a quota of 500 OPRF evaluations per lender per day}\n")
    m["ProbeBlindDays"] = f"{e5.days_at_quota.iloc[0]:.0f}"
    m["ProbeTargetQueries"] = str(int(e5.queries.iloc[-1]))
    m["HonestRatio"] = f"{max(s['honest_query_registration_ratios']):.2f}"

    # ---------------------------------------------------------------- E6
    e6 = json.loads((RES / "e6_dictionary.json").read_text())
    m["DictCells"] = fmt_int(e6["cells"])
    m["DictTargets"] = str(e6["targets"])
    m["DictRecovered"] = str(e6["recovered"])
    m["DictMedian"] = f"{e6['median_seconds']:.2f}"
    m["DictMax"] = f"{e6['max_seconds']:.2f}"

    # ---------------------------------------------------------------- environment
    env = json.loads((RES / "environment.json").read_text()).get("run_all", {})
    m["EnvPython"] = env.get("python", "?")
    m["EnvLibsodium"] = env.get("libsodium", "?")
    m["EnvCPU"] = str(env.get("cpu_count", "?"))
    m["EnvDate"] = env.get("utc_time", "?")[:10]
    m["BookSHA"] = (env.get("book_sha256") or "?")[:16]

    # ---------------------------------------------------------------- gas (Foundry)
    gas_csv = RES / "gas.csv"
    missing = r"\textbf{[run make gas]}"
    if gas_csv.exists():
        g = pd.read_csv(gas_csv).set_index("operation").execution_gas
        get = lambda k: fmt_int(int(g[k]))  # noqa: E731
        m.update(GasMint=get("mint (first)"), GasMintNext=get("mint (subsequent)"),
                 GasReject=get("mint (rejected duplicate)"), GasChallenge=get("challenge (void + slash 2 attestors)"),
                 GasFinalize=get("finalize"), GasTransfer=get("transfer"), GasSettle=get("settle"))
        rows = [f"{op.replace('&', 'and')} & {fmt_int(v)} \\\\" for op, v in g.items()]
        write_table("gas", "@{}lr@{}", "Operation & Gas", "\n".join(rows))
    else:
        print("WARNING: results/gas.csv not found; run `make gas` (requires Foundry) before submitting")
        for k in ["GasMint", "GasMintNext", "GasReject", "GasChallenge", "GasFinalize", "GasTransfer", "GasSettle"]:
            m[k] = missing
        write_table("gas", "@{}lr@{}", "Operation & Gas", f"\\multicolumn{{2}}{{c}}{{{missing}}} \\\\")

    # ---------------------------------------------------------------- code size
    py = sum(len(p.read_text().splitlines()) for p in (ROOT / "src" / "anchordedup").glob("*.py"))
    sol = ROOT / "src" / "contracts" / "src" / "AnchoredInvoiceToken.sol"
    m["PyLines"] = fmt_int(round(py, -1))
    m["SolLines"] = fmt_int(len(sol.read_text().splitlines()))
    tests = ROOT / "src" / "contracts" / "test" / "AnchoredInvoiceToken.t.sol"
    m["SolTests"] = str(tests.read_text().count("function test"))
    m["PyTests"] = str(sum(p.read_text().count("    def test_") for p in (ROOT / "tests").glob("test_*.py")))

    lines = ["% Generated by src/experiments/paper_numbers.py -- do not edit by hand."]
    lines += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(m.items())]
    (OUT / "numbers.tex").write_text("\n".join(lines) + "\n")
    print(f"wrote {len(m)} macros and 5 tables to {OUT}")


if __name__ == "__main__":
    main()
