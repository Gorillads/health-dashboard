"""In-memory fake of the MacrosFirst Personal API (per my.macrosfirst.com/openapi.json)."""

from __future__ import annotations

from datetime import date, timedelta

import httpx

TOKEN = "mf_live_test_0123456789"


def day(d: str, kcal=0.0, p=0.0, c=0.0, f=0.0, weight=None, goal=(2800, 180, 300, 80),
        meals=None) -> dict:
    logged = kcal > 0
    return {
        "day": d, "calories": kcal, "protein": p, "carbs": c, "fat": f, "saturated_fat": 0,
        "fiber": 30 if logged else 0, "sodium": 0, "potassium": 0, "sugar": 0,
        "sugar_alcohol": 0, "weight": weight, "water": 2500 if logged else None,
        "steps": 9000, "note": None, "nutrients": {},
        "meals": meals if meals is not None else (
            [{"name": "Breakfast", "calories": kcal, "protein": p, "carbs": c, "fat": f,
              "foods": [{"name": "Oats"}]}] if logged else []),
        "goal": None if goal is None else {"name": "Plan", "calories": goal[0],
                                           "protein": goal[1], "carbs": goal[2], "fat": goal[3]},
    }


class FakeMacrosFirst:
    def __init__(self):
        self.days: dict[str, dict] = {}
        self.expenditure: dict[str, float] = {}
        self.plan: dict | None = {
            "mode": 0, "weight_goal": 0, "start_date": "2026-09-01", "start_weight": 88.0,
            "target_weight": 92.0, "weekly_weight_change_rate_percentage": 0.25,
            "next_check_in_date": "2026-12-14",
            "schedule": {k: {"calories": 2800, "protein": 180, "carbs": 300, "fat": 80}
                         for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}}
        self.calls: list[httpx.Request] = []
        self.fail_next: list[int] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _range(self, req):
        a = date.fromisoformat(req.url.params["from_date"])
        b = date.fromisoformat(req.url.params["to_date"])
        return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]

    def _handle(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if self.fail_next:
            return httpx.Response(self.fail_next.pop(0), json={"detail": "error"})
        if req.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "Unauthorized"})
        if req.method != "GET":
            return httpx.Response(405, json={"detail": "fake is read only"})
        p = req.url.path
        if p == "/v1/days":
            dates = self._range(req)
            if len(dates) > 62:
                return httpx.Response(422, json={"detail": "max 62 days"})
            # Every date comes back; unlogged dates as zeros (worst case for the parser).
            return httpx.Response(200, json=[self.days.get(d) or day(d, goal=None)
                                             for d in dates])
        if p == "/v1/summary/days":
            out = []
            for d in self._range(req):
                if d in self.days or d in self.expenditure:
                    x = self.days.get(d) or day(d)
                    exp = self.expenditure.get(d)
                    out.append({"date": d, "water": x["water"] or 0, "drinks": 0,
                                "weight": x["weight"], "steps": x["steps"],
                                "expenditure": None if exp is None else
                                {"kcal": exp, "mode": "updating"},
                                "macros": {"protein": x["protein"], "carbs": x["carbs"],
                                           "fat": x["fat"], "calories": x["calories"],
                                           "fiber": x["fiber"]}, "nutrients": {}})
            return httpx.Response(200, json=out)
        if p == "/v1/nutritional-plan/":
            if self.plan is None:
                return httpx.Response(404, json={"detail": "Not Found"})
            return httpx.Response(200, json=self.plan)
        return httpx.Response(404, json={"detail": "Not Found"})
