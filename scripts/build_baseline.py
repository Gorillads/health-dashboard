"""Build src/healthdash/metrics/opl_baseline.json from the OpenPowerlifting bulk CSV.

Usage:
    uv run python scripts/build_baseline.py raw/openpowerlifting-YYYY-MM-DD.csv

Data: OpenPowerlifting (https://www.openpowerlifting.org), released into the public domain.
Download: https://openpowerlifting.gitlab.io/opl-csv/bulk-csv.html

Method (also shown in the app):
* Raw (unequipped) entries only, sex M or F, successful best lifts only.
* Each lifter counts once per lift: the entry with their heaviest successful lift, with the
  bodyweight and age from that meet.
* Bench press uses full-power and bench-only meets; squat and deadlift use any event that
  contains the lift.
* Groups: sex x age group x 2.5 kg bodyweight bin. For each group and lift we store the count
  and the lift at every 2.5th percentile. The app mixes neighbouring bins until it has enough
  lifters (see src/healthdash/metrics/baseline.py).
"""

from __future__ import annotations

import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from healthdash.metrics.baseline import AGE_GROUPS, BIN_KG, QUANTILES, age_group, bw_bin

LIFTS = {"squat": "Best3SquatKg", "bench": "Best3BenchKg", "deadlift": "Best3DeadliftKg"}
OUT = Path(__file__).resolve().parents[1] / "src" / "healthdash" / "metrics" / "opl_baseline.json"


def _num(v: str) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def best_per_lifter(rows) -> dict[str, dict[str, tuple[float, float, float | None]]]:
    """lift -> lifter key -> (lift kg, bodyweight kg, age) of their heaviest successful lift."""
    best: dict[str, dict] = {lift: {} for lift in LIFTS}
    for r in rows:
        if r.get("Equipment") != "Raw" or r.get("Sex") not in ("M", "F"):
            continue
        bw = _num(r.get("BodyweightKg"))
        if bw is None:
            continue
        age = _num(r.get("Age"))
        who = (r.get("Name") or "", r["Sex"])
        for lift, col in LIFTS.items():
            v = _num(r.get(col))
            if v is None:
                continue
            cur = best[lift].get(who)
            if cur is None or v > cur[0]:
                best[lift][who] = (v, bw, age)
    return best


def quantiles(values: list[float]) -> list[float]:
    """Lift at each QUANTILES point (linear interpolation between order statistics)."""
    v = sorted(values)
    n = len(v)
    out = []
    for q in QUANTILES:
        pos = q / 100 * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        out.append(round(v[lo] + (v[hi] - v[lo]) * (pos - lo), 1))
    return out


def build(rows, source_date: str) -> dict:
    best = best_per_lifter(rows)
    groups: dict[str, dict] = {}
    lifters = {}
    for lift, by_lifter in best.items():
        lifters[lift] = len(by_lifter)
        cells: dict[tuple, list[float]] = {}
        for (_, sex), (v, bw, age) in by_lifter.items():
            b = bw_bin(bw)
            for ag in {"all", age_group(age)} - {None}:
                cells.setdefault((sex, ag, b), []).append(v)
        for (sex, ag, b), vals in cells.items():
            groups.setdefault(f"{sex}|{ag}|{b:g}", {})[lift] = {"n": len(vals),
                                                              "q": quantiles(vals)}
    return {"source": "OpenPowerlifting", "source_url": "https://www.openpowerlifting.org",
            "license": "Public domain", "data_date": source_date,
            "built": date.today().isoformat(), "bin_kg": BIN_KG, "quantiles": QUANTILES,
            "age_groups": list(AGE_GROUPS), "lifters": lifters, "groups": groups}


def main(path: str) -> None:
    p = Path(path)
    m = re.search(r"\d{4}-\d{2}-\d{2}", p.name)
    data_date = m.group(0) if m else "unknown"
    with p.open(encoding="utf-8", newline="") as f:
        out = build(csv.DictReader(f), data_date)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB): "
          + ", ".join(f"{k} {v:,} lifters" for k, v in out["lifters"].items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
