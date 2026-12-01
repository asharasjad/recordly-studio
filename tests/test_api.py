"""End to end through the HTTP API with a fake Claude and a fake browser (no network, no spend)."""
import io
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Config
from app.main import create_app
from app.models import ScriptBeat, Story, StoryList, StorySource, VideoScript
from app.rules import check

TOKEN = "test-token-123"
H = {"Authorization": f"Bearer {TOKEN}"}

SAY = [
    "A new open repo lets you run a full coding agent on a tiny board you can buy for pocket money.",
    "It hooks into your phone over Bluetooth and taps through apps for you while you sit back and watch it work.",
    "The author says it was built in a weekend and the code is short enough to read over lunch today.",
    "People are already wiring it into home setups and swapping notes on what breaks first. "
    "Would you trust a little board to drive your phone? Comment \"BOARD\" and I'll send you the repo.",
]


class FakeAgent:
    def __init__(self, cfg):
        self.usage = {"input_tokens": 10, "output_tokens": 5}

    def research(self, date, split, focus, history, log):
        log("fake research")
        mk = lambda cat, n: Story(category=cat, title=f"{cat} story {n}", hook=f"{cat.upper()} HOOK {n}",
                                  summary="Something happened.", traction="lots", caveats="none",
                                  sources=[StorySource(label="Source", url=f"https://example.com/{cat}/{n}"),
                                           StorySource(label="Repo", url=f"https://github.com/a/{cat}{n}")],
                                  repo_or_model_url=f"https://github.com/a/{cat}{n}" if cat == "repo" else "")
        stories = [mk(c, i) for c, k in split.items() for i in range(k)]
        return StoryList(stories=list(reversed(stories)), skipped=["old news: already covered"])

    def write_script(self, story, log):
        urls = ["https://example.com/a", "https://github.com/a/b", "https://example.com/c", "https://github.com/a/b"]
        beats = [ScriptBeat(say=s, source_label=f"L{i}", source_url=urls[i]) for i, s in enumerate(SAY)]
        script = VideoScript(hook=story.hook, opener="GITHUB REPO ALERT!!!", beats=beats, caption="cap",
                             link="https://github.com/a/b", cta='Comment "BOARD" and I\'ll send you the repo.')
        rep = check([b.model_dump() for b in beats], script.link, script.cta)
        return script, rep.problems


class FakeShooter:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def capture(self, url):
        if "fail" in url:
            raise RuntimeError("boom")
        buf = io.BytesIO()
        Image.new("RGB", (1320, 2682), (20, 20, 20)).save(buf, "PNG")
        return buf.getvalue()


@pytest.fixture()
def client(tmp_path):
    cfg = Config(data_dir=tmp_path, app_token=TOKEN, anthropic_configured=True, model="m", effort="high",
                 x_bearer_token="", github_token="", timezone="Europe/London", default_schedule="07:30",
                 max_runs_per_day=2, research_max_iterations=5, web_search_max_uses=5)
    app = create_app(cfg, agent_factory=FakeAgent, shooter_factory=FakeShooter, start_scheduler=False)
    with TestClient(app) as c:
        yield c


def wait_phase(c, run_id, phase, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        r = c.get(f"/api/runs/{run_id}", headers=H).json()
        if r["phase"] in (phase, "failed"):
            return r
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {phase}")


def test_health_is_open_and_api_needs_token(client):
    assert client.get("/api/health").json()["claude"] is True
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/runs", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_full_run(client):
    r = client.post("/api/runs", json={"top": 1, "hacks": 1, "repos": 2, "models": 0, "workstation": 1}, headers=H)
    assert r.status_code == 200, r.text
    run = wait_phase(client, r.json()["id"], "storyReview")
    assert run["phase"] == "storyReview", run
    date = run["pack_date"]
    pack = client.get(f"/api/packs/{date}", headers=H).json()
    assert [v["category"] for v in pack["videos"]] == ["top", "hack", "repo", "repo", "workstation"]
    assert pack["videos"][0]["beats"] == []

    # Second run while one waits is fine only after review; daily limit is 2.
    r = client.post(f"/api/runs/{run['id']}/approve-stories", json={"approved": [1, 3, 5]}, headers=H)
    assert r.status_code == 200, r.text
    run = wait_phase(client, run["id"], "finalReview")
    assert run["phase"] == "finalReview", run
    pack = client.get(f"/api/packs/{date}", headers=H).json()
    kept = [v for v in pack["videos"] if v["approved"]]
    assert [v["number"] for v in kept] == [1, 2, 3]
    assert all(len(v["beats"]) == 4 and v["beats"][0]["image"].startswith("images/01-") is (v["number"] == 1)
               for v in kept)
    assert kept[0]["rule_problems"] == []
    img = client.get(f"/api/packs/{date}/{kept[2]['beats'][3]['image']}", headers=H)
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (1320, 2868)
    assert client.get(f"/api/packs/{date}/../runs.json", headers=H).status_code == 404
    for f in ("news.md", "scripts.md", "list.md", "captions.txt"):
        assert client.get(f"/api/packs/{date}/{f}", headers=H).status_code == 200

    # Phone edits a line, server keeps research notes.
    pack["videos"][0]["beats"][0]["say"] = "Edited on the phone."
    pack["videos"][0].pop("research")
    assert client.put(f"/api/packs/{date}", json=pack, headers=H).json() == {"ok": True}
    saved = client.get(f"/api/packs/{date}", headers=H).json()
    assert saved["videos"][0]["beats"][0]["say"] == "Edited on the phone."
    assert "research" in saved["videos"][0]

    assert client.post(f"/api/packs/{date}/recapture", json={"video": 2, "beat": 1}, headers=H).status_code == 200
    assert client.post(f"/api/packs/{date}/recapture", json={"video": 99, "beat": 1}, headers=H).status_code == 400

    run = client.post(f"/api/runs/{run['id']}/approve-pack", headers=H).json()
    assert run["phase"] == "ready"
    assert client.get("/api/packs", headers=H).json() == [date]


def test_settings_and_scheduler(client):
    s = client.get("/api/settings", headers=H).json()
    assert s["schedule_times"] == ["07:30"] and s["timezone"] == "Europe/London"
    assert client.put("/api/settings", json={"schedule_times": ["25:00"]}, headers=H).status_code == 400
    s = client.put("/api/settings", json={"schedule_times": ["08:15", "08:15"],
                                          "default_request": {"top": 1, "hacks": 0, "repos": 0, "workstation": 0}},
                   headers=H).json()
    assert s["schedule_times"] == ["08:15"]
    sched = client.app.state.scheduler
    tz = ZoneInfo("Europe/London")
    assert sched.tick(datetime(2026, 12, 1, 8, 14, tzinfo=tz)) is None
    run_id = sched.tick(datetime(2026, 12, 1, 8, 15, tzinfo=tz))
    assert run_id
    assert sched.tick(datetime(2026, 12, 1, 8, 15, 30, tzinfo=tz)) is None  # once per minute
    assert wait_phase(client, run_id, "storyReview")["trigger"] == "schedule"


def test_daily_limit_and_drive(client):
    for _ in range(2):
        r = client.post("/api/runs", json={"top": 1, "hacks": 0, "repos": 0, "workstation": 0}, headers=H)
        assert r.status_code == 200, r.text
        wait_phase(client, r.json()["id"], "storyReview")
    r = client.post("/api/runs", json={"top": 1, "hacks": 0, "repos": 0, "workstation": 0}, headers=H)
    assert r.status_code == 400 and "limit" in r.text
    assert client.post("/api/drive/upload?folder=a&name=b", headers=H).status_code == 501


def test_rules():
    beats = [{"say": s, "source_url": u} for s, u in zip(SAY, ["https://a", "https://b", "https://a", "https://b"])]
    assert check(beats, "https://github.com/a/b", 'Comment "BOARD" and I\'ll send you the repo.').problems == []
    bad = [{"say": "It went viral with 10 views — wow.", "source_url": "https://a"}] * 4
    probs = " ".join(check(bad, "https://github.com/a/b", "").problems)
    for word in ("digit", "dash", "viral"):
        assert word in probs.lower(), probs
