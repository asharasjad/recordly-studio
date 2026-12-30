"""Old runs leave the phone's list; their packs stay for the repeat check."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.models import Run, RunRequest
from test_api import H, TOKEN


@pytest.fixture()
def world(tmp_path):
    app = create_app(Config(data_dir=tmp_path, app_token=TOKEN, timezone="Europe/London"))

    def add(rid, days, phase, **more):
        at = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        app.state.store.save_run(Run(id=rid, started_at=at, request=RunRequest(), phase=phase, pack_date="2026-12-16", **more))
    client = TestClient(app)
    return app, client, add, lambda: [r["id"] for r in client.get("/api/runs", headers=H).json()]


def test_a_waiting_run_leaves_after_three_days(world):
    app, client, add, shown = world
    app.state.store.save_pack({"date": "2026-12-16", "videos": []})
    add("old", 14, "finalReview")
    add("work", 5, "scripting")
    add("new", 1, "storyReview")
    assert shown() == ["new", "work"]
    assert client.get("/api/packs", headers=H).json() == ["2026-12-16"]
    assert client.get("/api/runs/old", headers=H).json()["archived"]


def test_days_count_from_the_last_step(world):
    app, _, add, shown = world
    add("slow", 5, "capturing")
    app.state.pipeline._update(app.state.store.get_run("slow"), phase="finalReview")
    assert shown() == ["slow"]


def test_archive_by_hand(world):
    _, client, add, shown = world
    add("a", 0, "finalReview")
    add("b", 0, "researching")
    assert client.post("/api/runs/a/archive", headers=H).status_code == 200 and shown() == ["b"]
    assert client.post("/api/runs/b/archive", headers=H).status_code == 409
    assert client.post("/api/runs/none/archive", headers=H).status_code == 404
