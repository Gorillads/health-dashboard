"""Where a lift sits among lifters like you, from the precomputed OpenPowerlifting table.

The table (opl_baseline.json next to this file, built by scripts/build_baseline.py) holds, per sex, age group
and 2.5 kg bodyweight bin, the number of lifters and the lift at every 2.5th percentile.
For a comparison we pool the bins around your bodyweight until at least MIN_LIFTERS are in
it, and treat the pool as a mixture: its CDF is the count-weighted mean of the bins' CDFs.
"""

from __future__ import annotations

import bisect
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

BIN_KG = 2.5
QUANTILES = [i * 2.5 for i in range(41)]          # 0, 2.5, ..., 100
AGE_GROUPS = {"14-17": (14, 17), "18-23": (18, 23), "24-34": (24, 34), "35-39": (35, 39),
              "40-49": (40, 49), "50-59": (50, 59), "60+": (60, 200)}
MIN_LIFTERS = 300
START_PCT, STEP_PCT, MAX_PCT = 5.0, 2.5, 20.0       # bodyweight window, +/- % of your weight
DATA = Path(__file__).parent / "opl_baseline.json"
LIFT_NAMES = {"squat": "Squat", "bench": "Bench press", "deadlift": "Deadlift"}


def age_group(age: float | None) -> str | None:
    if age is None:
        return None
    for name, (lo, hi) in AGE_GROUPS.items():
        if lo <= age < hi + 1:
            return name
    return None


def bw_bin(bw: float) -> float:
    """Lower edge of the 2.5 kg bin holding bw."""
    return int(bw // BIN_KG) * BIN_KG


def bin_cdf(q: list[float], x: float) -> float:
    """Share of the bin below x (0..1), interpolating between its stored percentiles."""
    if x <= q[0]:
        return 0.0
    if x >= q[-1]:
        return 1.0
    i = bisect.bisect_right(q, x)        # q[i-1] <= x < q[i]
    lo, hi = q[i - 1], q[i]
    frac = (x - lo) / (hi - lo) if hi > lo else 1.0
    return (QUANTILES[i - 1] + frac * (QUANTILES[i] - QUANTILES[i - 1])) / 100


class BaselineMissing(RuntimeError):
    pass


@dataclass
class Pool:
    sex: str
    age: str              # age group used ("all" if yours had too few lifters)
    bw_lo: float
    bw_hi: float
    cells: list[dict]     # {"n", "q"} per bin

    @property
    def n(self) -> int:
        return sum(c["n"] for c in self.cells)

    def cdf(self, x: float) -> float:
        return sum(c["n"] * bin_cdf(c["q"], x) for c in self.cells) / self.n

    def quantile(self, p: float) -> float:
        """Lift at which cdf == p (0..1), by bisection."""
        lo = min(c["q"][0] for c in self.cells)
        hi = max(c["q"][-1] for c in self.cells)
        for _ in range(50):
            mid = (lo + hi) / 2
            if self.cdf(mid) < p:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2


class Baseline:
    def __init__(self, data: dict):
        self.data = data
        self.groups: dict[str, dict] = data["groups"]

    @classmethod
    def load(cls, path: Path = DATA) -> Baseline:
        if not path.exists():
            raise BaselineMissing(f"{path.name} not built yet (see scripts/build_baseline.py)")
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def about(self) -> dict:
        d = self.data
        return {k: d[k] for k in ("source", "source_url", "license", "data_date", "built",
                                  "lifters")}

    def _cells(self, lift: str, sex: str, age: str, lo: float, hi: float) -> list[dict]:
        out = []
        b = bw_bin(lo)
        while b < hi:
            c = self.groups.get(f"{sex}|{age}|{b:g}", {}).get(lift)
            if c:
                out.append(c)
            b += BIN_KG
        return out

    def pool(self, lift: str, sex: str, age: str | None, bw: float) -> Pool | None:
        """Lifters of your sex and age group within a widening bodyweight window. Falls back
        to all ages when your age group is too small even at the widest window."""
        for ag in ([age, "all"] if age and age != "all" else ["all"]):
            pct = START_PCT
            while True:
                lo, hi = bw * (1 - pct / 100), bw * (1 + pct / 100)
                cells = self._cells(lift, sex, ag, lo, hi)
                pool = Pool(sex, ag, round(lo, 1), round(hi, 1), cells) if cells else None
                if pool and pool.n >= MIN_LIFTERS:
                    return pool
                if pct >= MAX_PCT:
                    break
                pct += STEP_PCT
        return pool if pool and pool.n >= 30 else None

    def compare(self, lift: str, sex: str, age: str | None, bw: float, value: float
                ) -> dict | None:
        """Your percentile, the group median and the curve for the chart."""
        pool = self.pool(lift, sex, age, bw)
        if pool is None:
            return None
        median = pool.quantile(0.5)
        return {"lift": lift, "value": round(value, 1),
                "percentile": round(100 * pool.cdf(value), 1),
                "median": round(median, 1),
                "vs_median_pct": round(100 * (value / median - 1), 1),
                "group": {"sex": sex, "age": pool.age, "age_asked": age or "all",
                          "bw_lo": pool.bw_lo, "bw_hi": pool.bw_hi, "n": pool.n},
                "curve": [[p, round(pool.quantile(p / 100), 1)] for p in range(1, 100)]}


@lru_cache
def default() -> Baseline:
    return Baseline.load()
