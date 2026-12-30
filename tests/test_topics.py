"""The topics the app shows, and what a mix sent by the app becomes."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app import topics
from app.config import Config
from app.main import create_app
from app.models import Run, RunRequest
from test_api import H, TOKEN

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "claude-code" / "recordly-pack"))
import recordly  # noqa: E402
import storydesk  # noqa: E402

MIX = {"hardware": 3, "game": 12, "tool": 0, "flaw": 1, "wildcard": 2}


def test_the_app_gets_the_list_and_sends_a_mix(tmp_path):
    app = create_app(Config(data_dir=tmp_path, app_token=TOKEN, timezone="Europe/London"))
    c = TestClient(app)
    assert c.get("/api/topics").status_code == 401
    got = c.get("/api/topics", headers=H).json()["topics"]
    assert {t["id"]: t["count"] for t in got} == {"hardware": 8, "game": 5, "tool": 5, "flaw": 5, "wildcard": 1}
    assert all(t["title"] and t["symbol"] and t["color"] for t in got)
    app.state.feedback.brain.save_brain({"news": {"desk_mix": {**{t["id"]: t["count"] for t in got}, "hardware": 9}}})
    assert c.get("/api/topics", headers=H).json()["topics"][0]["count"] == 9
    run = c.post("/api/runs", headers=H, json={"mix": {**MIX, "gone": 4}}).json()
    assert run["request"]["mix"] == MIX and run["request"]["top"] == 14 and run["request"]["repos"] == 0
    assert "18 stories" in c.get(f"/api/runs/{run['id']}", headers=H).json()["log"][0]
    assert Run.model_validate(run).request.total == 18                      # still loads after a restart
    assert storydesk.mix(run["request"]) == {"hardware": 3, "game": 12, "flaw": 1, "wildcard": 2}
    assert recordly.request_args(run["request"]).endswith(' mix="hardware 3, game 12, flaw 1, wildcard 2"')
    assert c.post("/api/runs", headers=H, json={"mix": dict.fromkeys(MIX, 0)}).status_code == 400


def test_older_apps_still_work():
    old = RunRequest(top=3, hacks=5, repos=6, models=5, workstation=5)
    assert old.total == 24 and not old.mix
    vc = RunRequest(channel="vc", mix=MIX)
    assert not vc.mix and vc.total == 21


def test_a_new_topic_needs_one_entry(monkeypatch):
    monkeypatch.setattr(topics, "TOPICS", [*topics.TOPICS, {"id": "robot", "title": "Robots", "symbol": "gear", "color": "blue", "category": "top", "about": "x"}])
    monkeypatch.setattr(topics, "IDS", (*topics.IDS, "robot"))
    assert topics.listing({"hardware": 8})[-1]["count"] == 0
    r = RunRequest(mix={"robot": 4, "hardware": 1})
    assert r.top == 4 and r.total == 5
