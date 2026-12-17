"""@ashar.vc runs: their own split, categories, pack id, script rules and history."""
import time

from app.rules import check
from tests.test_api import H, SAY, client, script, stories_body  # noqa: F401  (client is a fixture)

VC_SPLIT = {"funding": 1, "exit": 1, "growth": 1, "playbook": 1}
VC_REQ = {"channel": "vc", "funding": 1, "exits": 1, "growth": 1, "playbooks": 1}
GRANT = 'Comment "GRANT" and I\'ll send you the link.'


def vc_stories():
    body = stories_body(VC_SPLIT)
    for s in body["stories"]:
        s["repo_or_model_url"] = "https://example.org/apply" if s["category"] == "playbook" else ""
    body["request"] = VC_REQ
    return body


def vc_script(number, link=""):
    v = script(number)
    v["opener"] = "FOUNDER ALERT!!!" if link else "FUNDING ALERT!!!"
    v["link"] = link
    last = SAY[-1].split(" Comment")[0].replace("your phone?", "your phone while you sleep?")
    v["cta"] = GRANT if link else ""
    v["beats"][-1]["say"] = f"{last} {GRANT}" if link else last
    v["caption"] = "cap" + (f" {GRANT}" if link else "")
    return v


def test_vc_run_end_to_end(client):
    run = client.post("/api/runs", json=VC_REQ, headers=H).json()
    assert run["request"]["channel"] == "vc"
    assert "@ashar.vc" in client.get(f"/api/runs/{run['id']}", headers=H).json()["log"][0]
    claimed = client.post("/api/cc/next", headers=H).json()
    assert claimed["id"] == run["id"]

    # AI categories are refused for a vc run.
    wrong = client.post(f"/api/cc/stories?date=2026-12-05&run_id={run['id']}",
                        json=stories_body({"top": 1}), headers=H)
    assert wrong.status_code == 400 and "funding" in wrong.text

    r = client.post(f"/api/cc/stories?date=2026-12-05&run_id={run['id']}", json=vc_stories(), headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["pack_date"] == "2026-12-05-vc"
    pack = client.get("/api/packs/2026-12-05-vc", headers=H).json()
    assert pack["channel"] == "vc"
    assert [v["category"] for v in pack["videos"]] == ["funding", "exit", "growth", "playbook"]
    assert [v["opener"] for v in pack["videos"]] == [
        "FUNDING ALERT!!!", "BREAKING", "STARTUP OPPORTUNITY ALERT!!!", "FOUNDER ALERT!!!"]
    assert pack["videos"][3]["link"] == "https://example.org/apply"

    client.post(f"/api/runs/{run['id']}/approve-stories", json={"approved": [1, 4]}, headers=H)
    # A playbook story's page link is carried into the script with the "send you the link" CTA.
    bad = client.post(f"/api/cc/runs/{run['id']}/scripts",
                      json={"videos": [vc_script(1), vc_script(4)]}, headers=H)
    assert bad.status_code == 400 and "approved link" in bad.text
    sent = client.post(f"/api/cc/runs/{run['id']}/scripts",
                       json={"videos": [vc_script(1), vc_script(4, "https://example.org/apply")]}, headers=H)
    assert sent.status_code == 200, sent.text
    end = time.time() + 20
    while time.time() < end:
        r = client.get(f"/api/runs/{run['id']}", headers=H).json()
        if r.get("checking_until") or r["phase"] == "failed":
            break
        time.sleep(0.1)
    assert r["phase"] == "capturing", r
    client.post(f"/api/cc/runs/{run['id']}/release", headers=H)
    assert client.post(f"/api/runs/{run['id']}/approve-pack", headers=H).json()["phase"] == "ready"
    assert [h["channel"] for h in client.get("/api/history?channel=vc", headers=H).json()] == ["vc", "vc"]
    assert client.get("/api/history?channel=ai", headers=H).json() == []


def test_both_channels_keep_their_own_pack_on_the_same_day(client):
    client.post("/api/cc/stories?date=2026-12-06", json=stories_body({"top": 1}), headers=H)
    client.post("/api/cc/stories?date=2026-12-06", json=vc_stories(), headers=H)
    assert client.get("/api/packs", headers=H).json() == ["2026-12-06-vc", "2026-12-06"]
    assert client.get("/api/packs/2026-12-06", headers=H).json()["channel"] == "ai"
    assert client.get("/api/packs/2026-12-06-other", headers=H).status_code == 404


def test_vc_rules():
    beats = [{"say": s, "source_url": u} for s, u in zip(
        SAY[:3] + [SAY[3].split(" Comment")[0] + " " + GRANT],
        ["https://x.com/a/status/1", "https://example.com/a", "https://example.com/b", "https://x.com/a/status/1"])]
    assert check(beats, "https://example.org/apply", GRANT, "HOOK", "cap " + GRANT, "vc").passes
    # The same CTA is wrong on @asharasjad, where only repos and models get one.
    assert not check(beats, "https://example.org/apply", GRANT, "HOOK", "cap " + GRANT, "ai").passes
    hype = [dict(b) for b in beats]
    hype[1]["say"] = "It will disrupt the whole landscape for you. " + hype[1]["say"]
    probs = check(hype, "https://example.org/apply", GRANT, "HOOK", "cap " + GRANT, "vc").problems
    assert any("disrupt" in p and "landscape" in p for p in probs)


def test_vc_keywords_are_unique_per_pack(client):
    a, b = vc_script(1, "https://example.org/a"), vc_script(2, "https://example.org/b")
    res = client.post("/api/cc/check", json={"channel": "vc", "videos": [a, b]}, headers=H).json()
    assert res["problems"]["1"] == [] and "already used" in res["problems"]["2"][0]
