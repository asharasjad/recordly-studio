"""End to end through the HTTP API with a fake Claude and a fake browser (no network, no spend)."""
import base64
import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Config
from app.main import create_app
from app.rules import check

TOKEN = "test-token-123"
H = {"Authorization": f"Bearer {TOKEN}"}

SAY = [
    "A coding agent now runs on a board that costs pocket money. "
    "It's a new open repo, and it runs the whole agent on that tiny board.",
    "It hooks into your phone over Bluetooth and taps through apps for you while you sit back and watch it work.",
    "The author says it was built in a weekend and the code is short enough to read over lunch today.",
    "People are already wiring it into home setups and swapping notes on what breaks first. "
    "Would you trust a little board to drive your phone? Comment \"BOARD\" and I'll send you the repo.",
]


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
    cfg = Config(data_dir=tmp_path, app_token=TOKEN, timezone="Europe/London")
    app = create_app(cfg, shooter_factory=FakeShooter)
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


def stories_body(split):
    stories = []
    for cat, k in split.items():
        for i in range(k):
            stories.append({"category": cat, "title": f"{cat} story {i}", "hook": f"{cat.upper()} HOOK {i}",
                            "summary": "Something happened.", "traction": "lots", "caveats": "none",
                            "sources": [{"label": "Source", "url": f"https://example.com/{cat}/{i}"},
                                        {"label": "Repo", "url": f"https://github.com/a/{cat}{i}"}],
                            "repo_or_model_url": f"https://github.com/a/{cat}{i}" if cat == "repo" else ""})
    return {"request": {"top": 1, "hacks": 1, "repos": 2, "models": 0, "workstation": 1},
            "stories": list(reversed(stories)), "skipped": ["old: covered"]}


def script(number, url3="https://example.com/c"):
    urls = ["https://example.com/a", "https://github.com/a/b", url3, "https://github.com/a/b"]
    video = {"number": number, "hook": f"HOOK {number}", "opener": "GITHUB REPO ALERT!!!", "caption": "cap",
            "link": "https://github.com/a/b", "cta": 'Comment "BOARD" and I\'ll send you the repo.',
            "beats": [{"say": s, "source_label": f"L{i}", "source_url": urls[i]} for i, s in enumerate(SAY)]}
    if number == 3:
        video["link"] = "https://github.com/a/repo1"
        video["caption"] += " " + video["cta"]
    else:
        video["link"] = video["cta"] = ""
        video["beats"][-1]["say"] = SAY[-1].split(" Comment")[0].replace("your phone?", "your phone while you sleep?")
    return video


def test_health_is_open_and_api_needs_token(client):
    assert client.get("/api/health").json()["mode"] == "claude-code"
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/runs", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/api/runs", json={"top": 0, "hacks": 0, "repos": 0, "workstation": 0}, headers=H).status_code == 400


def test_phone_button_queues_and_claude_code_claims(client):
    assert client.post("/api/cc/next", headers=H).json() is None
    run = client.post("/api/runs", json={"top": 1, "hacks": 1, "repos": 2, "workstation": 1}, headers=H).json()
    assert run["phase"] == "queued" and run["trigger"] == "app"
    claimed = client.post("/api/cc/next", headers=H).json()
    assert claimed["id"] == run["id"] and claimed["phase"] == "researching"
    assert client.post("/api/cc/next", headers=H).json() is None   # claimed once only
    r = client.post(f"/api/cc/stories?date=2026-12-02&run_id={run['id']}",
                    json=stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}), headers=H).json()
    assert r["id"] == run["id"] and r["phase"] == "storyReview"
    assert [x["id"] for x in client.get("/api/runs", headers=H).json()] == [run["id"]]


def test_laptop_runs_wait_for_the_laptop(client):
    run = client.post("/api/runs", json={"top": 1, "hacks": 0, "repos": 0, "workstation": 0, "runner": "laptop"},
                      headers=H).json()
    assert run["request"]["runner"] == "laptop" and "laptop" in run["step"]
    assert client.post("/api/cc/next", headers=H).json() is None                  # the server leaves it alone
    claimed = client.post("/api/cc/next?runner=laptop", headers=H).json()
    assert claimed["id"] == run["id"] and claimed["phase"] == "researching"
    assert client.post("/api/cc/next?runner=laptop", headers=H).json() is None
    assert client.post("/api/cc/next?runner=phone", headers=H).status_code == 422


def test_laptop_run_keeps_its_runner_and_a_page_link_stays_out_of_the_script(client):
    run = client.post("/api/runs", json={"top": 1, "hacks": 1, "repos": 2, "workstation": 1, "runner": "laptop"},
                      headers=H).json()
    client.post("/api/cc/next?runner=laptop", headers=H)
    body = stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1})
    page = next(s for s in body["stories"] if s["title"] == "repo story 1")
    page["repo_or_model_url"] = "https://ora-omni.github.io/"      # a project page, not a repo or model
    r = client.post(f"/api/cc/stories?date=2026-12-03&run_id={run['id']}", json=body, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["request"]["runner"] == "laptop"                # the story list doesn't reset it to server
    pack = client.get("/api/packs/2026-12-03", headers=H).json()
    n = next(v["number"] for v in pack["videos"] if v.get("link") == "https://ora-omni.github.io/")
    client.post(f"/api/runs/{run['id']}/approve-stories", json={"approved": [n]}, headers=H)
    plain = dict(script(1), number=n)                                # a script with no link or CTA
    sent = client.post(f"/api/cc/runs/{run['id']}/scripts", json={"videos": [plain]}, headers=H)
    assert sent.status_code == 200, sent.text                       # empty link passes both checks


def test_full_run(client):
    r = client.post("/api/cc/stories?date=2026-12-01",
                    json=stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}), headers=H)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["phase"] == "storyReview"
    date = run["pack_date"]
    pack = client.get(f"/api/packs/{date}", headers=H).json()
    assert [v["category"] for v in pack["videos"]] == ["top", "hack", "repo", "repo", "workstation"]
    assert [x["id"] for x in client.get("/api/runs", headers=H).json()] == [run["id"]]

    # Scripts before approval are refused.
    assert client.post(f"/api/cc/runs/{run['id']}/scripts", json={"videos": [script(1)]}, headers=H).status_code == 400

    run = client.post(f"/api/runs/{run['id']}/approve-stories", json={"approved": [1, 3, 5]}, headers=H).json()
    assert run["phase"] == "scripting" and run["approved"] == [1, 3, 5]

    bad = script(3); bad["beats"][0]["say"] = "It went viral with 10 views."
    res = client.post("/api/cc/check", json={"videos": [script(1), bad]}, headers=H).json()
    assert res["ok"] is False and res["problems"]["1"] == [] and res["problems"]["3"]

    r = client.post(f"/api/cc/runs/{run['id']}/scripts", json={"videos": [script(1), script(3)]}, headers=H)
    assert r.status_code == 400 and "[5]" in r.text
    client.post(f"/api/cc/runs/{run['id']}/log", json={"message": "Writing scripts"}, headers=H)
    r = client.post(f"/api/cc/runs/{run['id']}/scripts",
                    json={"videos": [script(1), script(3), script(5, "https://fail.example/x")]}, headers=H)
    assert r.status_code == 200, r.text
    end = time.time() + 20
    while time.time() < end:
        run = client.get(f"/api/runs/{run['id']}", headers=H).json()
        if run.get("checking_until") or run["phase"] == "failed":
            break
        time.sleep(0.1)
    # Screenshots are done; the phone waits while Claude Code checks them.
    assert run["phase"] == "capturing" and run["checking_until"], run
    assert any("Writing scripts" in l for l in run["log"])
    assert any("Skipped https://fail.example" in l for l in run["log"])
    assert any("used https://example.com" in l for l in run["log"]), run["log"]

    # Claude Code swaps a bad screenshot for another page, then releases the pack to the phone.
    bad = client.post(f"/api/cc/runs/{run['id']}/swap", json={"video": 3, "beat": 2, "url": "https://fail.example/y"}, headers=H).json()
    assert bad["ok"] is False and "boom" in bad["problem"]
    good = client.post(f"/api/cc/runs/{run['id']}/swap",
                       json={"video": 3, "beat": 2, "url": "https://x.com/someone/status/123", "label": "Someone on X"}, headers=H).json()
    assert good["ok"] is True
    beat = client.get(f"/api/packs/{date}", headers=H).json()["videos"][2]["beats"][1]
    assert beat["source_url"] == "https://x.com/someone/status/123" and beat["image"] == good["image"]
    # An X post shot in the logged-in X app arrives as a ready PNG.
    buf = io.BytesIO(); Image.new("RGB", (1320, 2682), (0, 0, 0)).save(buf, "PNG")
    up = client.post(f"/api/cc/runs/{run['id']}/swap", headers=H, json={
        "video": 3, "beat": 3, "url": "https://x.com/other/status/456", "label": "Other on X",
        "png_base64": base64.b64encode(buf.getvalue()).decode()}).json()
    assert up["ok"] is True
    beat = client.get(f"/api/packs/{date}", headers=H).json()["videos"][2]["beats"][2]
    assert beat["source_url"] == "https://x.com/other/status/456" and beat["image"] == up["image"]
    img = client.get(f"/api/packs/{date}/{up['image']}", headers=H)
    assert Image.open(io.BytesIO(img.content)).size == (1320, 2868)

    # A failed swap keeps the good image (no "Screenshot failed" placeholder over it).
    again = client.post(f"/api/cc/runs/{run['id']}/swap", headers=H,
                        json={"video": 3, "beat": 3, "url": "https://fail.example/z", "label": "Other on X"}).json()
    assert again["ok"] is False
    assert client.get(f"/api/packs/{date}/{up['image']}", headers=H).content == img.content

    # The phone's Recapture on an X post goes to the runner (logged in to X), once.
    r = client.post(f"/api/packs/{date}/recapture", json={"video": 3, "beat": 3}, headers=H).json()
    assert r == {"ok": True, "via": "x"}
    jobs = client.post("/api/cc/xjobs", headers=H).json()
    assert [(j["video"], j["beat"], j["url"]) for j in jobs] == [(3, 3, "https://x.com/other/status/456")]
    assert client.post("/api/cc/xjobs", headers=H).json() == []
    up2 = client.post(f"/api/cc/packs/{date}/swap", headers=H, json={
        "video": 3, "beat": 3, "url": jobs[0]["url"], "label": jobs[0]["label"],
        "png_base64": base64.b64encode(buf.getvalue()).decode()}).json()
    assert up2["ok"] is True

    # The owner's own picture from the phone is kept as it is.
    jpg = io.BytesIO(); Image.new("RGB", (900, 1600), (200, 10, 10)).save(jpg, "JPEG")
    own = client.post(f"/api/cc/packs/{date}/swap", headers=H, json={
        "video": 3, "beat": 1, "url": "https://example.com/a", "label": "Mine", "exact": True,
        "png_base64": base64.b64encode(jpg.getvalue()).decode()}).json()
    assert own["ok"] is True
    got = Image.open(io.BytesIO(client.get(f"/api/packs/{date}/{own['image']}", headers=H).content))
    assert got.size == (900, 1600)
    bad = client.post(f"/api/cc/packs/{date}/swap", headers=H, json={
        "video": 3, "beat": 1, "url": "u", "png_base64": base64.b64encode(b"not an image").decode(), "exact": True})
    assert bad.status_code == 400
    run = client.post(f"/api/cc/runs/{run['id']}/release", headers=H).json()
    assert run["phase"] == "finalReview" and run["checking_until"] is None

    pack = client.get(f"/api/packs/{date}", headers=H).json()
    kept = [v for v in pack["videos"] if v["approved"]]
    assert [v["number"] for v in kept] == [1, 2, 3] and [v["title"] for v in kept] == ["top story 0", "repo story 1", "workstation story 0"]
    assert [b["image"][:9] for v in kept for b in v["beats"]][:5] == ["images/01", "images/02", "images/03", "images/04", "images/05"]
    assert kept[0]["rule_problems"] == []
    img = client.get(f"/api/packs/{date}/{kept[2]['beats'][3]['image']}", headers=H)
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (1320, 2868)
    assert client.get(f"/api/packs/{date}/../runs.json", headers=H).status_code == 404
    for f in ("news.md", "scripts.md", "list.md", "captions.txt"):
        assert client.get(f"/api/packs/{date}/{f}", headers=H).status_code == 200

    pack["videos"][0]["beats"][0]["say"] = "Edited on the phone."
    pack["videos"][0].pop("research")
    assert client.put(f"/api/packs/{date}", json=pack, headers=H).json() == {"ok": True}
    saved = client.get(f"/api/packs/{date}", headers=H).json()
    assert saved["videos"][0]["beats"][0]["say"] == "Edited on the phone." and "research" in saved["videos"][0]

    assert client.post(f"/api/packs/{date}/recapture", json={"video": 2, "beat": 1}, headers=H).status_code == 200
    assert client.post(f"/api/packs/{date}/recapture", json={"video": 99, "beat": 1}, headers=H).status_code == 400

    run = client.post(f"/api/runs/{run['id']}/approve-pack", headers=H).json()
    assert run["phase"] == "ready"
    assert client.get("/api/packs", headers=H).json() == [date]
    assert len(client.get("/api/history", headers=H).json()) == 3


def test_fail_and_drive(client):
    run = client.post("/api/cc/stories", json=stories_body({"top": 1}), headers=H).json()
    run = client.post(f"/api/cc/runs/{run['id']}/fail", json={"error": "No good stories"}, headers=H).json()
    assert run["phase"] == "failed" and run["error"] == "No good stories"
    assert client.post("/api/cc/stories", json={"stories": []}, headers=H).status_code == 422
    assert client.post("/api/drive/upload?folder=a&name=b", headers=H).status_code == 501


def test_rules():
    beats = [{"say": s, "source_url": u} for s, u in zip(SAY, ["https://a", "https://b", "https://a", "https://b"])]
    assert check(beats, "https://github.com/a/b", 'Comment "BOARD" and I\'ll send you the repo.').problems == []
    bad = [{"say": "It went viral with 10 views — wow.", "source_url": "https://a"}] * 4
    probs = " ".join(check(bad, "https://github.com/a/b", "").problems)
    for word in ("digit", "dash", "viral"):
        assert word in probs.lower(), probs


def test_punchy_voice_rules():
    def beats(first: str):
        return [{"say": s, "source_url": u} for s, u in zip([first, *SAY[1:]], ["https://a", "https://b", "https://a", "https://b"])]
    ok = check(beats(SAY[0]), "https://github.com/a/b", 'Comment "BOARD" and I\'ll send you the repo.', "A $5 BOARD NOW RUNS A CODING AGENT")
    assert ok.problems == [], ok.problems
    long_open = " ".join(check(beats("So a brand new open repo now lets anyone run a full coding agent on a tiny cheap board. " + SAY[0]), "", "").problems)
    assert "first sentence" in long_open and "filler" in long_open, long_open
    hype = " ".join(check(beats("This insane repo is a game changer. " + SAY[0]), "", "", "X" * 61).problems)
    assert "game changer" in hype and "insane" in hype and "hook is 61" in hype, hype
    no_you = [{"say": "A board runs an agent. It is cheap and small and quick and neat and fun to use. Is it good?", "source_url": u} for u in ("https://a", "https://b", "https://a", "https://b")]
    assert any("you" in p for p in check(no_you).problems)


def test_shortfall_names_short_categories():
    from app.models import RunRequest, Story, StoryList, StorySource
    from app.pipeline import Pipeline
    story = dict(title="t", hook="H", summary="s", traction="X: no posts found", caveats="Broke 4 Dec.", sources=[StorySource(label="a", url="https://a")])
    data = StoryList(request=RunRequest(top=1, hacks=0, repos=2, models=0, workstation=0),
                     stories=[Story(category="top", **story), Story(category="repo", **story)])
    assert Pipeline.shortfall(data) == ["repo 1 of 2"]
    data.stories.append(Story(category="repo", **story))
    assert Pipeline.shortfall(data) == []


def test_phone_stops_a_news_run(client):
    run = client.post("/api/runs", headers=H, json={"top": 1, "hacks": 1, "repos": 2, "models": 0, "workstation": 1}).json()
    claimed = client.post("/api/cc/next", headers=H).json()
    assert claimed["id"] == run["id"]
    stopped = client.post(f"/api/runs/{run['id']}/stop", headers=H).json()
    assert stopped["phase"] == "failed" and stopped["stopped"] is True
    # The job that was researching can't bring the run back or overwrite why it ended.
    r = client.post(f"/api/cc/stories?date=2026-12-02&run_id={run['id']}", headers=H,
                    json=stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}))
    assert r.status_code == 400 and "stopped" in r.json()["detail"]
    client.post(f"/api/cc/runs/{run['id']}/fail", headers=H, json={"error": "Claude Code stopped"})
    after = client.get(f"/api/runs/{run['id']}", headers=H).json()
    assert after["phase"] == "failed" and after["error"] == "Stopped from the phone."
    # A finished run can't be stopped again.
    assert client.post(f"/api/runs/{run['id']}/stop", headers=H).status_code == 409


def test_a_queued_run_stopped_before_pickup_is_never_claimed(client):
    run = client.post("/api/runs", headers=H, json={"top": 1, "hacks": 1, "repos": 2, "models": 0, "workstation": 1}).json()
    assert client.post(f"/api/runs/{run['id']}/stop", headers=H).json()["stopped"] is True
    assert client.post("/api/cc/next", headers=H).json() is None


def test_named_pack_sits_beside_the_days_normal_pack(client):
    client.post("/api/cc/stories?date=2026-12-07", json=stories_body({"top": 1}), headers=H)
    before = client.get("/api/packs/2026-12-07", headers=H).json()
    r = client.post("/api/cc/stories?date=2026-12-07-researched", json=stories_body({"top": 1}), headers=H)
    assert r.status_code == 200 and r.json()["pack_date"] == "2026-12-07-researched"
    named = client.get("/api/packs/2026-12-07-researched", headers=H).json()
    assert named["channel"] == "ai"
    assert client.get("/api/packs/2026-12-07", headers=H).json() == before
    # A bad name falls back to the day, as before, and never leaves the packs folder.
    assert client.post("/api/cc/stories?date=2026-12-08-../x", json=stories_body({"top": 1}),
                       headers=H).json()["pack_date"] == "2026-12-08"
