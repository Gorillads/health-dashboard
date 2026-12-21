"""Synthetic OpenPowerlifting rows (same columns as the bulk CSV) for tests and local runs.
Not real lifters: names are generated and lifts follow a simple model."""

from __future__ import annotations

import csv
import random
from pathlib import Path

COLUMNS = ["Name", "Sex", "Event", "Equipment", "Age", "AgeClass", "BodyweightKg",
           "Best3SquatKg", "Best3BenchKg", "Best3DeadliftKg", "TotalKg", "Place", "Date"]


def rows(n: int = 6000, seed: int = 1) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        sex = "M" if i % 3 else "F"
        bw = rnd.uniform(60, 120) if sex == "M" else rnd.uniform(48, 95)
        age = rnd.choice([None, *range(16, 70)])
        k = (1.0 if sex == "M" else 0.62) * (bw / 85) ** 0.67 * rnd.lognormvariate(0, 0.18)
        sq, be, dl = 190 * k, 125 * k, 220 * k
        if rnd.random() < 0.05:
            sq = -sq                                   # failed attempts are negative
        out.append({"Name": f"Lifter {i // 2}", "Sex": sex, "Event": "SBD",
                    "Equipment": "Raw" if i % 10 else "Single-ply",
                    "Age": "" if age is None else f"{age}.5" if i % 4 == 0 else str(age),
                    "AgeClass": "", "BodyweightKg": f"{bw:.1f}", "Best3SquatKg": f"{sq:.1f}",
                    "Best3BenchKg": f"{be:.1f}", "Best3DeadliftKg": f"{dl:.1f}",
                    "TotalKg": "", "Place": "1", "Date": "2025-06-01"})
    return out


def write(path: Path, n: int = 6000) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS)
        w.writeheader()
        w.writerows(rows(n))
    return path
