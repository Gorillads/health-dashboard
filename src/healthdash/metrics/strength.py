"""The Strength tab: your squat, bench press and deadlift compared with the general population
(Cooper Institute bench press norms, squat and deadlift estimated from them, see general.py)
or with OpenPowerlifting raw competitors of your sex, age group and bodyweight, month by
month, plus every other exercise measured against your own main lifts.

Sources: Hevy sets (main lifts by the titles in [training] main_lifts), bodyweight from the
weight trend (MacrosFirst, through daily_metric_resolved), sex and birth date from
[profile]. The caller may override sex, age group and bodyweight for a what-if view.
"""

from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta

from healthdash.metrics import calc, general, load
from healthdash.metrics.baseline import AGE_GROUPS, Baseline, age_group, default

WINDOW_DAYS = 365          # "now" = best estimated max in the last 12 months
MIN_SESSIONS = 2           # an exercise needs this many sessions to show in the balance table
SEXES = {"male": "M", "female": "F"}

# Which of your main lifts an exercise is compared with, by Hevy's primary muscle group.
REFERENCE = {
    "chest": "bench", "shoulders": "bench", "triceps": "bench",
    "quadriceps": "squat", "glutes": "squat", "calves": "squat", "adductors": "squat",
    "abductors": "squat",
    "hamstrings": "deadlift", "lower_back": "deadlift", "lats": "deadlift",
    "upper_back": "deadlift", "traps": "deadlift", "biceps": "deadlift", "forearms": "deadlift",
}


class StrengthError(ValueError):
    pass


def lift_key(name: str) -> str | None:
    """Your main-lift name -> the OpenPowerlifting lift it is compared with."""
    n = name.lower()
    for key in ("squat", "bench", "deadlift"):
        if key in n:
            return key
    return None


def working_sets(conn: sqlite3.Connection, today: date, max_reps: int) -> list[dict]:
    """Every weighted working set up to today with an estimated max, oldest first."""
    out = []
    for r in conn.execute(load._WORKING_SETS, ("0000-01-01", (today + timedelta(days=1))
                                                .isoformat())):
        v = calc.e1rm_epley(r["weight_kg"], r["reps"], max_reps)
        if v is None or r["primary_muscle"] in ("exclude", "cardio"):
            continue
        out.append({"date": date.fromisoformat(r["local_date"]), "title": r["title"],
                    "muscle": r["primary_muscle"], "weight_kg": r["weight_kg"],
                    "reps": int(r["reps"]), "e1rm": v})
    return out


def best(sets: list[dict], since: date | None = None) -> dict | None:
    top = None
    for s in sets:
        if (since is None or s["date"] >= since) and (top is None or s["e1rm"] > top["e1rm"]):
            top = s
    return top


def monthly_best(sets: list[dict]) -> list[dict]:
    by: dict[str, dict] = {}
    for s in sets:
        m = s["date"].strftime("%Y-%m")
        if m not in by or s["e1rm"] > by[m]["e1rm"]:
            by[m] = s
    return [{"month": m, **by[m]} for m in sorted(by)]


class Bodyweight:
    """Weight trend by date. Before the first weigh-in the first trend value is used."""

    def __init__(self, days: list[dict]):
        self.points = [(d["date"], d["trend_kg"]) for d in days if d.get("trend_kg")]

    def on(self, d: date) -> float | None:
        if not self.points:
            return None
        val = self.points[0][1]
        for day, v in self.points:
            if day > d:
                break
            val = v
        return round(val, 1)

    def latest(self) -> tuple[float | None, date | None]:
        return (round(self.points[-1][1], 1), self.points[-1][0]) if self.points else (None, None)


REFS = ("general", "competitors")


def check_overrides(ref: str, sex: str | None, age: str | None, bw: float | None) -> None:
    if ref not in REFS:
        raise StrengthError("ref must be general or competitors")
    if sex is not None and sex not in ("M", "F"):
        raise StrengthError("sex must be M or F")
    ok_ages = general.AGE_BANDS if ref == "general" else (*AGE_GROUPS, "all")
    if age is not None and age not in ok_ages:
        raise StrengthError("unknown age group")
    if bw is not None and (not math.isfinite(bw) or not 30 <= bw <= 250):
        raise StrengthError("bodyweight must be between 30 and 250 kg")


def balance(sets: list[dict], since: date, main_titles: set[str], ref: dict[str, float | None],
            bw: float | None) -> list[dict]:
    """One row per other exercise done in at least MIN_SESSIONS sessions since `since`:
    best estimated max, x bodyweight and % of the main lift it is compared with."""
    per: dict[str, dict] = {}
    for s in sets:
        if s["date"] < since or s["title"] in main_titles:
            continue
        cur = per.setdefault(s["title"], {"top": s, "days": set()})
        cur["days"].add(s["date"])
        if s["e1rm"] > cur["top"]["e1rm"]:
            cur["top"] = s
    rows = []
    for title, v in per.items():
        if len(v["days"]) < MIN_SESSIONS:
            continue
        t = v["top"]
        key = REFERENCE.get(t["muscle"] or "")
        ref_v = ref.get(key) if key else None
        rows.append({"title": title, "muscle": t["muscle"], "e1rm": round(t["e1rm"], 1),
                     "best": {"weight_kg": t["weight_kg"], "reps": t["reps"],
                              "date": t["date"].isoformat()},
                     "sessions": len(v["days"]),
                     "x_bw": round(t["e1rm"] / bw, 2) if bw else None,
                     "ref": key,
                     "pct_of_ref": round(100 * t["e1rm"] / ref_v, 1) if ref_v else None})
    order = {"bench": 0, "squat": 1, "deadlift": 2, None: 3}
    rows.sort(key=lambda r: (order[r["ref"]], -(r["pct_of_ref"] or 0), -r["e1rm"]))
    return rows


def build(conn: sqlite3.Connection, cfg, today: date, sex: str | None = None,
          age: str | None = None, bw: float | None = None,
          base: Baseline | None = None, ref: str = "general") -> dict:
    """ref: "general" (Cooper norms) or "competitors" (OpenPowerlifting). sex (M/F), age (an
    age group of that reference) and bw (kg) override the profile and the weight trend."""
    check_overrides(ref, sex, age, bw)
    base = base or default()
    gen = ref == "general"
    prof = cfg.profile
    birth = None
    if prof.birth_date:
        try:
            birth = date.fromisoformat(prof.birth_date)
        except ValueError:
            birth = None
    sex_used = sex or SEXES.get(prof.sex)
    weights = Bodyweight(load.daily(conn, today))
    trend_bw, trend_date = weights.latest()
    bw_used = bw if bw is not None else trend_bw

    def age_at(d: date) -> str | None:
        if age is not None:
            return age
        years = calc.age_on(birth, d) if birth else None
        if gen:
            return general.band(years)
        return age_group(years) or "all"

    def compare(key: str, d: date, w: float, value: float) -> dict | None:
        if gen:
            a = age_at(d)
            return general.compare(key, sex_used, a, w, value) if a else None
        return base.compare(key, sex_used, age_at(d), w, value)

    def bw_at(d: date) -> float | None:
        return bw if bw is not None else weights.on(d)

    since = today - timedelta(days=WINDOW_DAYS)
    sets = working_sets(conn, today, cfg.training.e1rm_max_reps)
    lifts, ref_kg, main_titles = [], {}, set()
    for name, titles in cfg.training.main_lifts.items():
        key = lift_key(name)
        main_titles |= set(titles)
        if key is None:
            continue
        mine = [s for s in sets if s["title"] in titles]
        top = best(mine, since) or best(mine)
        row: dict = {"lift": key, "name": name, "titles": titles, "sets": len(mine)}
        if top is None:
            lifts.append({**row, "status": "no_sets"})
            continue
        recent = top["date"] >= since
        if recent:
            ref_kg[key] = top["e1rm"]
        row.update(recent=recent, best={"date": top["date"].isoformat(), "title": top["title"],
                                        "weight_kg": top["weight_kg"], "reps": top["reps"],
                                        "e1rm": round(top["e1rm"], 1)},
                   x_bw=round(top["e1rm"] / bw_used, 2) if bw_used else None)
        if not sex_used or not bw_used or (gen and not age_at(today)):
            lifts.append({**row, "status": "no_profile"})
            continue
        cmp = compare(key, today, bw_used, top["e1rm"])
        if cmp is None:
            lifts.append({**row, "status": "no_group"})
            continue
        history = []
        for m in monthly_best(mine):
            mbw = bw_at(m["date"]) or bw_used
            c = compare(key, m["date"], mbw, m["e1rm"])
            if c:
                history.append({"month": m["month"], "e1rm": round(m["e1rm"], 1), "bw": mbw,
                                "age": c["group"]["age"], "percentile": c["percentile"]})
        cmp.pop("lift", None)
        cmp.pop("value", None)
        lifts.append({**row, "status": "ok", **cmp, "history": history})

    needs = [k for k, v in (("sex", sex_used), ("bodyweight", bw_used),
                            ("age", age_at(today) if gen else "all")) if not v]
    return {
        "profile": {
            "sex": sex_used, "sex_source": "chosen" if sex else "settings" if sex_used else None,
            "age": age_at(today) or "",
            "age_source": "chosen" if age else "birth date" if birth else None,
            "years": calc.age_on(birth, today) if birth else None,
            "bw": bw_used, "bw_source": "chosen" if bw is not None else
            "weight trend" if trend_bw else None,
            "bw_date": trend_date.isoformat() if trend_date and bw is None else None,
        },
        "needs": needs, "since": since.isoformat(), "window_days": WINDOW_DAYS,
        "ref": ref, "age_groups": list(general.AGE_BANDS if gen else AGE_GROUPS),
        "lifts": lifts,
        "balance": balance(sets, since, main_titles, ref_kg, bw_used),
        "min_sessions": MIN_SESSIONS, "baseline": base.about(), "general": general.ABOUT,
    }
