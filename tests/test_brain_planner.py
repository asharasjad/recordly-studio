"""Tests for the Content Brain frontend, rule overrides, live test endpoints, and 4-channel Planner."""
from __future__ import annotations

import io
from pathlib import Path
from PIL import Image

from app.brain import BrainStore, PLANNER_CHANNELS, PlannerItemIn, PlannerItemUpdate, default_brain
from app.config import Config
from app.main import create_app
from app.rules import check
from app.store import Store


def _fake_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (440, 894), (16, 16, 18)).save(buf, "PNG")
    return buf.getvalue()


class _FakeShooter:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def shoot(self, url: str) -> bytes:
        return _fake_png()


def test_brain_store_defaults_and_overrides(tmp_path: Path):
    store = Store(tmp_path)
    brain = BrainStore(store)
    cfg = brain.get_brain()
    assert cfg["rules"]["min_words"] == 95
    assert cfg["rules"]["max_words"] == 125
    assert cfg["news"]["ai_split"]["top"] == 5
    assert cfg["screenshots"]["top_strip_px"] == 186

    updated = brain.save_brain({"rules": {"min_words": 80, "banned_words": ["synergy"]}})
    assert updated["rules"]["min_words"] == 80
    assert updated["rules"]["banned_words"] == ["synergy"]
    assert brain.get_brain()["rules"]["min_words"] == 80

    reset = brain.reset_section("rules")
    assert reset["rules"]["min_words"] == default_brain()["rules"]["min_words"]


def test_rules_respect_live_brain_overrides():
    beats = [
        {"say": "OpenAI shipped a local model that runs on your laptop with fast inference.", "source_url": "https://x.com/a/status/1"},
        {"say": "You can run it offline and keep your private files completely local today.", "source_url": "https://x.com/b/status/2"},
        {"say": "Benchmarks show strong speed across coding tasks without cloud latency or fees.", "source_url": "https://example.com/blog"},
        {"say": "Would you switch to a local model for daily coding work?", "source_url": "https://x.com/c/status/3"},
    ]
    # Default min_words=95 rejects this ~50-word script
    r_default = check(beats)
    assert not r_default.passes
    assert any("too short" in p for p in r_default.problems)

    # Custom brain override min_words=40 lets it pass
    r_custom = check(beats, rule_cfg={"min_words": 40, "max_words": 140})
    assert r_custom.passes, r_custom.problems

    # Custom banned word catches it
    r_banned = check(beats, rule_cfg={"min_words": 40, "banned_words": ["benchmarks"]})
    assert not r_banned.passes
    assert any("benchmarks" in p for p in r_banned.problems)

    # Editorial cue toggle works live
    beats_cue = list(beats)
    beats_cue[0] = {"say": "Here's what OpenAI shipped for your laptop with fast local inference.", "source_url": "https://x.com/a/status/1"}
    assert not check(beats_cue, rule_cfg={"min_words": 40, "check_editorial_cues": True}).passes
    assert check(beats_cue, rule_cfg={"min_words": 40, "check_editorial_cues": False}).passes


def test_planner_crud_all_four_channels(tmp_path: Path):
    store = Store(tmp_path)
    brain = BrainStore(store)
    p0 = brain.get_planner()
    assert [c["id"] for c in p0["channels"]] == ["shortform_ai", "shortform_vc", "longform_yt", "skool"]
    assert len(PLANNER_CHANNELS) == 4

    created = []
    for ch, title in [
        ("shortform_ai", "New local agent repo"),
        ("shortform_vc", "Seed round breakdown"),
        ("longform_yt", "Full Mac Studio local AI setup"),
        ("skool", "Weekly Local AI Club workflow drop"),
    ]:
        it = brain.create_item(PlannerItemIn(channel=ch, title=title, stage="scripting", scheduled_date="2026-12-18"))
        created.append(it)

    assert len(brain.get_planner()["items"]) == 4

    upd = brain.update_item(created[2]["id"], PlannerItemUpdate(stage="filming", priority="high"))
    assert upd["stage"] == "filming"
    assert upd["priority"] == "high"

    targets = brain.save_targets({"longform_yt": 2, "skool": 4})
    assert targets["longform_yt"] == 2
    assert targets["skool"] == 4

    assert brain.delete_item(created[0]["id"]) is True
    assert brain.delete_item("nonexistent") is False
    assert len(brain.get_planner()["items"]) == 3


def test_app_routes_and_static_assets(tmp_path: Path):
    app = create_app(Config(data_dir=tmp_path, app_token="secret", timezone="Europe/London"), shooter_factory=_FakeShooter)
    paths = {r.path for r in app.routes}
    for expected in [
        "/",
        "/api/brain",
        "/api/brain/reset/{section}",
        "/api/brain/test-script",
        "/api/brain/test-screenshot",
        "/api/cc/brain",
        "/api/planner",
        "/api/planner/items",
        "/api/planner/items/{item_id}",
        "/api/planner/targets",
    ]:
        assert expected in paths
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    assert (static_dir / "index.html").is_file()
    assert (static_dir / "styles.css").is_file()
    assert (static_dir / "app.js").is_file()
