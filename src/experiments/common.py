"""Shared paths, seeds, data loading and environment recording for all experiment scripts."""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from anchordedup import oprf
from anchordedup.data import book_from_csv

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RES = ROOT / "results"
FIG = ROOT / "figures"
BOOK_CSV = DATA / "synthetic_book.csv"

# Every seed used anywhere in the experiments (also listed in the paper's appendix).
SEEDS = {"book": 7, "e1_detection": 11, "e2_sweep": 12, "e3_split": 13, "e6_dictionary": 21}

for d in (RES, FIG):
    d.mkdir(parents=True, exist_ok=True)


def load_book():
    if not BOOK_CSV.exists():
        raise SystemExit(f"{BOOK_CSV} is missing; run `python -m experiments.generate_data` first")
    return book_from_csv(BOOK_CSV)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_environment(name: str) -> None:
    """Append the software environment of this run to results/environment.json."""
    env_path = RES / "environment.json"
    env = json.loads(env_path.read_text()) if env_path.exists() else {}
    pkgs = {}
    for p in ["numpy", "pandas", "matplotlib"]:
        try:
            pkgs[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            pkgs[p] = None
    env[name] = {
        "utc_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": __import__("os").cpu_count(),
        "packages": pkgs,
        "libsodium": oprf.LIBSODIUM_VERSION,
        "seeds": SEEDS,
        "book_sha256": sha256_file(BOOK_CSV) if BOOK_CSV.exists() else None,
    }
    env_path.write_text(json.dumps(env, indent=2))
