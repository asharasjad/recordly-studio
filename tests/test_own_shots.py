"""Packs that come with the owner's own screenshots: Studio opens no pages for them."""
import base64
import io
import threading

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Config
from app.main import create_app
from test_api import H, TOKEN, FakeShooter, script, stories_body, wait_phase


def start(c):
    run = c.post("/api/cc/stories", json=stories_body({"top": 1, "hack": 1, "repo": 2, "workstation": 1}), headers=H).json()
    c.post(f"/api/runs/{run['id']}/approve-stories", json={"approved": [3]}, headers=H)
    return run["id"], {"videos": [script(3)]}


def app_with(tmp_path, shooter):
    return create_app(Config(data_dir=tmp_path, app_token=TOKEN, timezone="Europe/London"), shooter_factory=shooter)


def wait_check(c, rid):
    for _ in range(200):
        r = c.get(f"/api/runs/{rid}", headers=H).json()
        if r["checking_until"] or r["phase"] == "failed":
            return r
        threading.Event().wait(0.05)
    raise AssertionError("capture never finished")


def put_own(c, rid):
    buf = io.BytesIO()
    Image.new("RGB", (1320, 2868), (200, 10, 10)).save(buf, "PNG")
    for beat in range(1, 5):
        r = c.post(f"/api/cc/runs/{rid}/swap", headers=H, json={
            "video": 1, "beat": beat, "url": "https://example.com/own", "label": "Own", "exact": True,
            "png_base64": base64.b64encode(buf.getvalue()).decode()})
        assert r.json()["ok"], r.text


def test_own_shots_opens_no_pages(tmp_path):
    def no_browser():
        raise AssertionError("the browser was started")
    with TestClient(app_with(tmp_path, no_browser)) as c:
        rid, body = start(c)
        r = c.post(f"/api/cc/runs/{rid}/scripts?own_shots=true", json=body, headers=H)
        assert r.status_code == 200, r.text
        assert wait_check(c, rid)["phase"] == "capturing"
        put_own(c, rid)
        assert c.post(f"/api/cc/runs/{rid}/release", headers=H).json()["phase"] == "finalReview"
        run = c.get(f"/api/runs/{rid}", headers=H).json()
        pack = c.get(f"/api/packs/{run['pack_date']}", headers=H).json()
        beats = next(v for v in pack["videos"] if v["number"] == 1)["beats"]
        assert all(b["source_url"] == "https://example.com/own" for b in beats)
        img = Image.open(io.BytesIO(c.get(f"/api/packs/{run['pack_date']}/{beats[0]['image']}", headers=H).content))
        assert img.size == (1320, 2868) and img.getpixel((5, 5))[0] > 180


def test_skip_capture_stops_a_running_capture(tmp_path):
    opened, first, go = [], threading.Event(), threading.Event()

    class Slow(FakeShooter):
        def capture(self, url):
            opened.append(url)
            first.set()
            go.wait(10)
            return super().capture(url)

    with TestClient(app_with(tmp_path, Slow)) as c:
        rid, body = start(c)
        assert c.post(f"/api/cc/runs/{rid}/skip-capture", headers=H).status_code == 409
        c.post(f"/api/cc/runs/{rid}/scripts", json=body, headers=H)
        assert first.wait(10)
        assert c.post(f"/api/cc/runs/{rid}/skip-capture", headers=H).status_code == 200
        go.set()
        wait_check(c, rid)
        assert len(opened) == 1
        put_own(c, rid)


def test_normal_run_still_captures(tmp_path):
    with TestClient(app_with(tmp_path, FakeShooter)) as c:
        rid, body = start(c)
        c.post(f"/api/cc/runs/{rid}/scripts", json=body, headers=H)
        assert any("Captured" in line for line in wait_check(c, rid)["log"])
