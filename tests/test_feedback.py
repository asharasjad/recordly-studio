"""Batch feedback: scoring, limits, the owner's decisions, and the runner's loop with a stand-in for Claude."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.feedback import iso, views_at
from app.main import create_app
from test_api import H, TOKEN

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "claude-code" / "recordly-pack"))
import feedback as loop  # noqa: E402
import recordly  # noqa: E402
import storydesk  # noqa: E402

NOW = datetime(2026, 12, 29, 18, tzinfo=timezone.utc)
KINDS = ["hardware"] * 4 + ["tool"] * 4 + ["flaw", "game", "wildcard", "news"]


def reel(i, born, title, final, **more):
    """A reel with readings every six hours; three quarters of its views come evenly over the first three days."""
    age = (NOW - born).total_seconds() / 3600
    early = [{"at": iso(born + timedelta(hours=h)), "views": round(final * .75 * h / 72)} for h in range(3, 73, 3) if h < age]
    return {"id": i, "title": title, "publishedAt": iso(born), "early": early, "insightsAt": iso(NOW), "durationSec": 40.0, "permalink": "https://example.com/" + i,
            "metrics": {"views": final, "saves": 20, "shares": 10, "hookRate": .6, "avgViewSec": 9.0}, **more}


@pytest.fixture()
def world(tmp_path):
    app = create_app(Config(data_dir=tmp_path, app_token=TOKEN, timezone="Europe/London"))
    fb = app.state.feedback
    fb.now = lambda: NOW
    reels = [reel(f"old{n}", NOW - timedelta(days=20, hours=n), f"An older unrelated video number {n} about nothing here", 4000 + 100 * n) for n in range(30)]
    for days in (9, 8, 7, 6, 1):
        born = NOW - timedelta(days=days)
        date = born.strftime("%Y-%m-%d")
        words = ["apple", "robot", "phone", "router", "laptop", "camera", "printer", "tablet", "watch", "console", "speaker", "drone"]
        caption = lambda n: f"Day {days}: the {words[n]} story, where someone took a {words[n]} apart and made a {words[-n]} out of it"  # noqa: E731,B023
        app.state.store.save_pack({"date": date, "videos": [{"number": n + 1, "title": f"{words[n]} {days}", "hook": "HOOK", "caption": caption(n) + ". More text.",
                                                            "beats": [{"say": f"Line about {words[n]}"}], **({"kind": KINDS[n]} if days != 9 else {})} for n in range(12)]})
        reels += [reel(f"{date}-{n}", born + timedelta(minutes=n), caption(n)[:100], 20000 if KINDS[n] == "hardware" else 3000) for n in range(12)]
    return TestClient(app), fb, reels


def claude(monkeypatch, client, suggestions, skip_once=()):
    """The runner's loop against the real Studio, with Claude's answers made here."""
    skipped = set(skip_once)

    def api(method, path, body=None):
        r = client.request(method, path, json=body, headers=H)
        return r.json() if r.status_code == 200 else said.append(r.text)

    said = []
    lp = loop.Loop(api, said.append, "claude", Path("/tmp"))

    def ask(prompt, data, model):
        if prompt == loop.KINDS:
            return {"kinds": {v["id"]: KINDS[int(v["id"].rsplit("-", 1)[1])] for v in data}}
        if prompt == loop.LOOK:
            assert len(data["videos"]) <= loop.AT_ONCE
            out = {v["id"]: {"worked": f"About {v['title']}", "didnt": ""} for v in data["videos"] if v["id"] not in skipped}
            skipped.clear()
            return {"notes": out}
        return {"summary": "Fine.", "worked": ["Hardware."], "didnt": [], "suggestions": suggestions(data) if callable(suggestions) else suggestions}
    monkeypatch.setattr(lp, "ask", ask)
    return lp, said


def sync(client, reels):
    assert client.post("/api/cc/feedback/reels", json={"reels": reels}, headers=H).status_code == 200


def test_views_at_same_age():
    born = NOW - timedelta(days=5)
    r = reel("a", born, "x", 7200)
    assert views_at(r, 24) == 1800 and views_at(r, 72) == 5400
    assert views_at({**r, "early": []}, 72) is None                 # only today's number is no guess at day three
    assert views_at(reel("b", NOW - timedelta(hours=30), "x", 100), 72) is None


def test_only_old_enough_batches_and_kept_after_delete(world):
    client, fb, reels = world
    sync(client, reels)
    assert len(fb.waiting()) == 4 and not any(k.startswith("2026-12-28") for k in fb.waiting())
    sync(client, [r for r in reels if not r["id"].startswith("old")])
    assert "old3" in fb.data()["reels"]
    assert client.get("/api/cc/feedback", headers=H).json()["due"] is False      # off until the owner turns it on
    assert client.get("/api/feedback").status_code == 401


def test_review_covers_every_video_and_applies_what_is_approved(world, monkeypatch):
    client, fb, reels = world
    ids = {}

    def suggestions(data):
        ids["all"] = [v["id"] for b in data["batches"] for v in b["videos"] if v["kind"] == "hardware"]
        return [
            {"type": "mix", "from": "tool", "to": "hardware", "slots": 2, "why": "More views."},
            {"type": "mix", "from": "game", "to": "hardware", "slots": 1, "why": "Too few games."},
            {"type": "hook", "rule": "Name the device in the first line.", "why": "It held.", "videos": ids["all"][:8]},
            {"type": "script", "rule": "End with one short question.", "why": "Guess.", "videos": ids["all"][:2]},
        ]
    lp, said = claude(monkeypatch, client, suggestions, skip_once=[f"{(NOW - timedelta(days=9)).strftime('%Y-%m-%d')}-0"])
    monkeypatch.setattr(lp, "sync", lambda: sync(client, reels))
    assert client.post("/api/feedback/request", headers=H).status_code == 200
    lp.tick()
    page = client.get("/api/feedback", headers=H).json()
    review = page["reviews"][0]
    assert review["status"] == "done", said
    assert sum(len(b["videos"]) for b in review["batches"]) == 48 == len(review["notes"])
    assert [s["type"] for s in review["suggestions"]] == ["mix", "hook"] and len(review["refused"]) == 2
    assert review["kinds"]["hardware"]["videos"] == 16
    assert page["status"]["waiting"] == [] and client.post("/api/feedback/request", headers=H).status_code == 409

    url = f"/api/feedback/reviews/{review['id']}/"
    assert fb.active_rules() == []                                                # nothing changes before an approval
    client.post(url + "s1", json={"action": "approve"}, headers=H)
    page = client.post(url + "s2", json={"action": "approve", "text": "Say the device first."}, headers=H).json()
    brain = client.get("/api/cc/brain", headers=H).json()
    assert page["mix"] == {"hardware": 10, "game": 5, "tool": 3, "flaw": 5, "wildcard": 1}
    assert brain["news"]["ai_split"] == {"top": 6, "hacks": 5, "repos": 3, "models": 0, "workstation": 10}
    assert "first line: Say the device first." in recordly.playbook(brain)
    # The phone may still send the numbers from before the change, or the new ones: both are the standard mix.
    for sent in ({"top": 6, "hacks": 5, "repos": 5, "models": 0, "workstation": 8}, brain["news"]["ai_split"]):
        assert storydesk.mix(sent, brain["news"]["desk_mix"], brain["news"]["past_splits"]) == page["mix"]
    assert client.post(url + "s1", json={"action": "approve"}, headers=H).status_code == 409
    client.post(url + "s1", json={"action": "undo"}, headers=H)
    page = client.post(url + "s2", json={"action": "undo"}, headers=H).json()
    assert page["mix"]["tool"] == 5 and page["rules"] == []


def test_stopped_review_carries_on(world, monkeypatch):
    client, fb, reels = world
    sync(client, reels)
    client.put("/api/feedback/settings", json={"enabled": True}, headers=H)
    lp, said = claude(monkeypatch, client, [])
    monkeypatch.setattr(lp, "sync", lambda: None)
    good = lp.ask
    calls = []

    def flaky(prompt, data, model):
        calls.append(prompt)
        if len(calls) == 5:
            raise RuntimeError("usage limit")
        return good(prompt, data, model)
    monkeypatch.setattr(lp, "ask", flaky)
    lp.tick()
    review = fb.reviews()[0]
    assert review["status"] == "working" and review["error"] == "usage limit" and len(review["notes"]) == 12
    n = len(calls)
    lp.tick()
    assert len(calls) == n                                                        # waits an hour first
    fb.now = lambda: NOW + timedelta(hours=1, minutes=1)
    lp.tick()
    assert fb.reviews()[0]["status"] == "done" and len(fb.reviews()) == 1
    assert calls.count(loop.LOOK) == 13                                           # finished notes aren't asked again
    fb.now = lambda: NOW + timedelta(days=2)
    assert not fb.status()["due"]
    fb.now = lambda: NOW + timedelta(days=3, hours=1)
    assert fb.status()["due"] and fb.status()["waiting"] == ["2026-12-28"]


def test_rule_judged_after_two_batches(world, monkeypatch):
    client, fb, reels = world
    fb.brain.save_brain({"playbook": {"rules": [{"id": "r1", "area": "hook", "text": "Old rule here", "approved_at": "2026-12-21T09:00:00Z"},
                                                {"id": "r2", "area": "hook", "text": "New rule here", "approved_at": "2026-12-22T09:00:00Z"}]}})
    lp, _ = claude(monkeypatch, client, [{"type": "drop_rule", "rule_id": "r1", "why": "No gain."}])
    monkeypatch.setattr(lp, "sync", lambda: sync(client, reels))
    client.post("/api/feedback/request", headers=H)
    lp.tick()
    review = fb.reviews()[0]
    assert {r["id"]: r["can_judge"] for r in review["rules"]} == {"r1": True, "r2": False}
    client.post(f"/api/feedback/reviews/{review['id']}/s1", json={"action": "approve"}, headers=H)
    assert [r["id"] for r in fb.active_rules()] == ["r2"]


def test_answers_with_words_around_them():
    assert loop.parse('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        loop.parse("no idea")
