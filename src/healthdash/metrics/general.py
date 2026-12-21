"""General-population comparison: Cooper Institute bench press norms, squat and deadlift
estimated from them.

Bench press: 1RM / bodyweight at the 5th, 25th, 50th, 75th and 95th percentile by sex and age
band, from The Cooper Institute, Physical Fitness Assessments and Norms for Adults and Law
Enforcement (2013), Cooper Clinic patients tested on a Universal (machine) bench press. Values
as listed by fitnessnorms.com/strength/cooper-bench-press.

Squat and deadlift: no general-population norms exist, so they are estimated as the bench
norm times the median squat/bench and deadlift/bench ratio of raw lifters in OpenPowerlifting
(first full-power meet per lifter, 2026-12-19 data: men 292,194, women 136,362).

Between the published percentiles the distribution is interpolated on the normal z scale,
and extended past the 5th and 95th with the slope of the outer segments.
"""

from __future__ import annotations

import bisect
from statistics import NormalDist

PCTS = (5, 25, 50, 75, 95)
COOPER_BENCH = {
    "M": {"20-29": (0.72, 0.90, 1.06, 1.26, 1.63), "30-39": (0.65, 0.81, 0.93, 1.08, 1.35),
          "40-49": (0.59, 0.74, 0.84, 0.96, 1.20), "50-59": (0.53, 0.66, 0.75, 0.87, 1.05),
          "60+": (0.49, 0.60, 0.68, 0.79, 0.94)},
    "F": {"20-29": (0.44, 0.53, 0.65, 0.77, 1.01), "30-39": (0.39, 0.49, 0.57, 0.65, 0.82),
          "40-49": (0.35, 0.45, 0.52, 0.60, 0.77), "50-59": (0.31, 0.41, 0.46, 0.53, 0.68),
          "60+": (0.26, 0.39, 0.45, 0.53, 0.72)},
}
AGE_BANDS = ("20-29", "30-39", "40-49", "50-59", "60+")
# Median ratio to bench press among raw lifters (OpenPowerlifting, see above).
RATIO = {"M": {"bench": 1.0, "squat": 1.51, "deadlift": 1.765},
         "F": {"bench": 1.0, "squat": 1.806, "deadlift": 2.211}}
_N = NormalDist()
_Z = [_N.inv_cdf(p / 100) for p in PCTS]

ABOUT = {
    "source": "The Cooper Institute",
    "title": "Physical Fitness Assessments and Norms for Adults and Law Enforcement (2013)",
    "url": "https://fitnessnorms.com/strength/cooper-bench-press/",
    "population": "Cooper Clinic patients, machine bench press 1RM",
    "ratios": RATIO,
}


def band(years: int | None) -> str | None:
    if years is None:
        return None
    if years < 30:
        return "20-29"           # under 20 uses the youngest band
    if years >= 60:
        return "60+"
    return f"{years // 10 * 10}-{years // 10 * 10 + 9}"


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    i = min(max(bisect.bisect_right(xs, x), 1), len(xs) - 1)
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def compare(lift: str, sex: str, age: str, bw: float, value: float) -> dict | None:
    """Same shape as Baseline.compare, with kg values for your bodyweight."""
    table = COOPER_BENCH.get(sex, {}).get(age)
    if table is None or lift not in RATIO[sex] or not bw:
        return None
    kg = [r * RATIO[sex][lift] * bw for r in table]
    z = _interp(kg, _Z, value)
    pct = min(99.9, max(0.1, 100 * _N.cdf(z)))
    median = kg[2]
    curve = [[p, round(_interp(_Z, kg, _N.inv_cdf(p / 100)), 1)] for p in range(1, 100)]
    return {"lift": lift, "value": round(value, 1), "percentile": round(pct, 1),
            "median": round(median, 1), "vs_median_pct": round(100 * (value / median - 1), 1),
            "group": {"sex": sex, "age": age, "age_asked": age, "bw_lo": round(bw, 1),
                      "bw_hi": round(bw, 1), "n": None, "estimated": lift != "bench",
                      "ratio": RATIO[sex][lift]},
            "curve": curve}
