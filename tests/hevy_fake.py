"""In-memory fake of the Hevy API (per https://developers.hevy.com/openapi.json)."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import httpx

API_KEY = "test-key-0123456789"
FIXTURES = Path(__file__).parent / "fixtures" / "hevy"


def make_workout(wid: str, start: str, updated: str, n_sets: int = 3, template: str = "79D0BB3A",
                 title: str = "Workout") -> dict:
    return {
        "id": wid, "title": title, "routine_id": None, "description": None,
        "start_time": start, "end_time": start, "updated_at": updated, "created_at": updated,
        "media": [],
        "exercises": [{
            "index": 0, "title": "Bench Press (Barbell)", "notes": None,
            "exercise_template_id": template, "superset_id": None,
            "sets": [{"index": i, "type": "normal", "weight_kg": 100.0, "reps": 5,
                      "distance_meters": None, "duration_seconds": None, "rpe": None,
                      "custom_metric": None} for i in range(n_sets)],
        }],
    }


def template(tid: str, primary: str = "chest", secondary=("triceps",), custom=False) -> dict:
    return {"id": tid, "title": f"Exercise {tid}", "type": "weight_reps",
            "primary_muscle_group": primary, "secondary_muscle_groups": list(secondary),
            "equipment": "barbell", "is_custom": custom, "thumbnail_url": None}


class FakeHevy:
    def __init__(self):
        self.workouts: dict[str, dict] = {}
        self.deleted: dict[str, str] = {}          # id -> deleted_at
        self.templates: list[dict] = [template("79D0BB3A"), template("C6C9B8A0", "abdominals", ())]
        self.routines: list[dict] = []
        self.body: list[dict] = []
        self.fail_next: list[int] = []              # status codes to return before serving
        self.calls: list[httpx.Request] = []

    def put(self, w: dict) -> None:
        self.workouts[w["id"]] = copy.deepcopy(w)
        self.deleted.pop(w["id"], None)

    def delete(self, wid: str, at: str) -> None:
        self.workouts.pop(wid, None)
        self.deleted[wid] = at

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    @staticmethod
    def _page(items: list, key: str, req: httpx.Request, max_size: int) -> httpx.Response:
        page = int(req.url.params.get("page", 1))
        size = int(req.url.params.get("pageSize", 10))
        if size > max_size:
            return httpx.Response(400, json={"error": "pageSize too large"})
        count = math.ceil(len(items) / size)
        chunk = items[(page - 1) * size: page * size]
        return httpx.Response(200, json={"page": page, "page_count": count, key: chunk})

    def _handle(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if self.fail_next:
            return httpx.Response(self.fail_next.pop(0), content=b"")
        if req.headers.get("api-key") != API_KEY:
            return httpx.Response(401, json={"error": "Unauthorized"})
        p = req.url.path
        if p == "/v1/workouts/count":
            return httpx.Response(200, json={"workout_count": len(self.workouts)})
        if p == "/v1/workouts/events":
            since = req.url.params.get("since", "1970-01-01T00:00:00Z")
            ev = [{"type": "updated", "workout": w} for w in self.workouts.values()
                  if _gt(w["updated_at"], since)]
            ev += [{"type": "deleted", "id": i, "deleted_at": t} for i, t in self.deleted.items()
                   if _gt(t, since)]
            # Newest first, so the adapter must sort.
            ev.sort(key=lambda e: e.get("deleted_at") or e["workout"]["updated_at"], reverse=True)
            return self._page(ev, "events", req, 10)
        if p == "/v1/exercise_templates":
            return self._page(self.templates, "exercise_templates", req, 100)
        if p == "/v1/routines":
            return self._page(self.routines, "routines", req, 10)
        if p == "/v1/body_measurements":
            return self._page(self.body, "body_measurements", req, 10)
        return httpx.Response(404, json={"error": "not found"})


def _gt(a: str, b: str) -> bool:
    from healthdash.adapters.hevy.normalize import parse_ts
    return parse_ts(a) > parse_ts(b)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())
