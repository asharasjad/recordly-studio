"""Find news on the server: the runner's story desk against the real Studio app, with a stand-in for the desk itself."""
import io
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Config
from app.main import create_app
from test_api import H, TOKEN, script, stories_body

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "claude-code" / "recordly-pack"))
import storydesk  # noqa: E402

REQUEST = {"top": 5, "hacks": 7, "repos": 7, "models": 0, "workstation": 5, "runner": "server"}


def write_batch(folder: Path):
    """What a finished batch looks like, already in Studio's category order. Story n has pictures of colour n."""
    stories = stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1})
    stories["stories"].sort(key=lambda s: ["top", "hack", "repo", "model", "workstation"].index(s["category"]))
    for n, s in enumerate(stories["stories"], 1):
        s["kind"] = {"top": "game", "hack": "flaw", "repo": "tool", "workstation": "hardware"}[s["category"]]
    videos = [script(n) for n in range(1, 6)]
    (folder / "screenshots").mkdir(parents=True, exist_ok=True)
    shots = []
    for v in videos:
        for b, beat in enumerate(v["beats"], 1):
            name = f"screenshots/{v['number']:02d}-{b}.jpg"
            Image.new("RGB", (1320, 2868), (v["number"] * 40, b * 40, 0)).save(folder / name, quality=95)
            shots.append({"video": v["number"], "beat": b, "file": name, "url": beat["source_url"], "label": beat["source_label"], "focus": f"sentence {v['number']}-{b}"})
    (folder / "upload.json").write_text(json.dumps({"stories": stories, "scripts": {"channel": "ai", "videos": videos}}))
    (folder / "screenshots.json").write_text(json.dumps(shots))
    (folder / "plan.txt").write_text("made")


@pytest.fixture
def world(tmp_path, monkeypatch):
    def no_browser():
        raise AssertionError("Studio opened a page")
    app = create_app(Config(data_dir=tmp_path / "data", app_token=TOKEN, timezone="Europe/London"), shooter_factory=no_browser)
    run_sh = tmp_path / "run.sh"
    run_sh.write_text("")
    monkeypatch.setattr(storydesk, "ROOT", tmp_path / "desk")
    monkeypatch.setattr(storydesk, "RUN", run_sh)
    with TestClient(app) as c:
        def api(method, path, body=None):
            r = c.request(method, path, json=body, headers=H)
            return r.json() if r.status_code < 400 else None
        notes = []
        d = storydesk.Desk(api, notes.append, tmp_path / "work", lambda p: None, sleep=lambda s: __import__("time").sleep(0.02))
        d.calls, d.notes = [], notes

        def fake(rid, cmd, env, codes=[]):
            d.calls.append((cmd[1:], env["DESK_MIX"], env.get("DESK_PARTIAL")))
            code = d.codes.pop(0) if d.codes else 0
            if code == 0:
                write_batch(storydesk.ROOT / "batches" / cmd[1])
            return code
        d.codes, d._run = [], fake
        yield c, d, api


def ask(c, **kw):
    c.post("/api/runs", json={**REQUEST, **kw}, headers=H)
    return c.post("/api/cc/next?runner=server", headers=H).json()


def test_from_find_news_to_review(world):
    c, d, api = world
    run = ask(c)
    assert d.step([run])
    run = api("GET", f"/api/runs/{run['id']}")
    assert run["phase"] == "storyReview"
    assert d.calls[0][0][1] == "24" and d.calls[0][1] == "hardware=8 game=5 tool=5 flaw=5 wildcard=1"
    pack = api("GET", f"/api/packs/{run['pack_date']}")
    assert [v["kind"] for v in pack["videos"]] == ["game", "flaw", "tool", "tool", "hardware"]
    assert not d.step([run])                     # waits for the owner
    kept = [1, 3, 5]
    titles = [v["title"] for v in pack["videos"] if v["number"] in kept]
    api("POST", f"/api/runs/{run['id']}/approve-stories", {"approved": kept})
    assert d.step(api("GET", "/api/runs"))
    run = api("GET", f"/api/runs/{run['id']}")
    assert run["phase"] == "finalReview", (run["error"], d.notes)
    videos = [v for v in api("GET", f"/api/packs/{run['pack_date']}")["videos"] if v["approved"]]
    assert [v["title"] for v in videos] == titles
    for v, desk_number in zip(videos, kept):
        for b in v["beats"]:
            img = Image.open(io.BytesIO(c.get(f"/api/packs/{run['pack_date']}/{b['image']}", headers=H).content))
            red, green, _ = img.getpixel((600, 1500))
            assert (round(red / 40), round(green / 40)) == (desk_number, b["n"])
    assert not d.step(api("GET", "/api/runs"))   # done once


def test_a_second_batch_never_replaces_the_first(world):
    c, d, api = world
    for name in ("", "-b2"):
        run = ask(c)
        d.step([run])
        assert api("GET", f"/api/runs/{run['id']}")["pack_date"][10:] == name


def test_usage_limit_waits_and_other_stops_keep_what_is_done(world):
    c, d, api = world
    run, d.codes = ask(c), [75, 75, 1, 1, 1, 0]
    d.step([run])
    assert api("GET", f"/api/runs/{run['id']}")["phase"] == "storyReview"
    assert [p for *_, p in d.calls] == [None] * 5 + ["1"]


def test_stop_from_the_phone(world):
    c, d, api = world
    run, d.codes = ask(c), [75] * 9
    api("POST", f"/api/runs/{run['id']}/stop")
    d.step([run])
    now = api("GET", f"/api/runs/{run['id']}")
    assert now["stopped"] and len(d.calls) == 1 and not d.step(api("GET", "/api/runs"))


def test_carries_on_after_a_restart(world):
    c, d, api = world
    ask(c)
    assert d.step(api("GET", "/api/runs"))       # still "researching", nobody claimed it just now
    assert api("GET", "/api/runs")[0]["phase"] == "storyReview"


def test_an_old_list_is_not_left_waiting_forever(world, monkeypatch):
    c, d, api = world
    run = ask(c)                                 # its stories come from somewhere else, as before the desk
    api("POST", f"/api/cc/stories?run_id={run['id']}", stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}))
    api("POST", f"/api/runs/{run['id']}/approve-stories", {"approved": [1]})
    phase = lambda: api("GET", f"/api/runs/{run['id']}")["phase"]
    for _ in range(2):                           # a pack loaded by hand sends its scripts within this time
        assert not d.step(api("GET", "/api/runs")) and phase() == "scripting"
    monkeypatch.setattr(storydesk, "ORPHAN_WAIT", -1)
    d.step(api("GET", "/api/runs"))
    assert phase() == "failed" and "Tap Find news" in api("GET", f"/api/runs/{run['id']}")["error"] and not d.calls


def test_mix():
    m = storydesk.mix
    assert m(REQUEST) == storydesk.STANDARD
    assert m({"top": 3, "hacks": 5, "repos": 6, "models": 5, "workstation": 5}) == storydesk.STANDARD   # still saved in the app
    assert m(REQUEST, {"hardware": 10, "game": 2, "odd": 3}) == {"hardware": 10, "game": 2}
    assert m({"top": 6, "hacks": 5, "repos": 5, "models": 0, "workstation": 8}) == storydesk.STANDARD
    assert m({"top": 0, "hacks": 0, "repos": 2, "models": 1, "workstation": 1}) == {"hardware": 2, "tool": 2}


def test_whose_runs():
    assert storydesk.mine({"request": {"runner": "server", "channel": "ai"}})
    assert not storydesk.mine({"request": {"runner": "laptop", "channel": "ai"}})
    assert not storydesk.mine({"request": {"runner": "server", "channel": "vc"}})


def test_progress_and_real_process(world, tmp_path):
    c, d, api = world
    run = ask(c)
    storydesk.RUN.write_text("echo '10:00 started: 3 game'; echo noise; echo '10:05 checking: 3 game'; echo '10:08 short: 2 hardware'; echo '10:09 finished: 3 game'; exit 75")
    part = tmp_path / "desk" / "batches" / "x" / "parts" / "1-game"
    part.mkdir(parents=True)
    (part / "titles.txt").write_text("a\nb\nc\n")
    (part / "done").touch()
    (tmp_path / "work" / run["id"]).mkdir(parents=True)
    assert storydesk.Desk._run(d, run["id"], [str(storydesk.RUN), "x", "3"], {"PATH": "/usr/bin:/bin"}) == 75
    log = " ".join(api("GET", f"/api/runs/{run['id']}")["log"])
    assert "writing 3 × games." in log and "Checking the facts and screenshots of 3 × games" in log and "noise" not in log
    assert "2 × AI on your own hardware missing" in log and "Done: 3 × games. 3 of 3 stories are ready." in log


def test_recapture_goes_to_the_desk(world):
    c, d, api = world
    run = ask(c)
    d.step([run])
    api("POST", f"/api/runs/{run['id']}/approve-stories", {"approved": [5]})
    d.step(api("GET", "/api/runs"))
    date = api("GET", f"/api/runs/{run['id']}")["pack_date"]
    assert [api("POST", f"/api/packs/{date}/recapture", {"video": 1, "beat": b})["via"] for b in (1, 2, 3, 4)] == ["x"] * 4
    # Lines 2 and 4 show the same page, each with its own sentence.
    urls = {b["n"]: b["source_url"] for b in api("GET", f"/api/packs/{date}")["videos"][0]["beats"]}
    assert urls[2] == urls[4]
    assert [d._focus(urls[b], date, 1, b) for b in (2, 4)] == ["sentence 5-2", "sentence 5-4"]
    assert d._focus("https://example.com/other", date, 1, 2) == ""


def test_a_laptop_run_says_it_needs_the_laptop(world):
    c, d, api = world
    run = c.post("/api/runs", json={**REQUEST, "runner": "laptop"}, headers=H).json()
    c.post("/api/cc/next?runner=laptop", headers=H)
    api("POST", f"/api/cc/stories?run_id={run['id']}", stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}))
    now = api("POST", f"/api/runs/{run['id']}/approve-stories", {"approved": [1, 2]})
    assert now["phase"] == "scripting" and "laptop" in now["step"] and "awake" in now["step"]
