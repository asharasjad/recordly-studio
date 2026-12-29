"""Content Brain configuration and 4-channel Content Planner storage.

Persisted in /data/brain.json and /data/planner.json so the container's root
filesystem stays read-only while the owner edits rules, prompts, screenshot
settings, and planner items from the Studio web UI.
"""
from __future__ import annotations

import copy
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .config import OPENERS
from .models import VC_OPENERS, now_iso
from .store import Store

REPO_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "claude-code" / "recordly-pack"

PROMPT_FILES = {
    "research_ai": ("Research · @asharasjad", "research.md"),
    "scripts_ai": ("Scripts · @asharasjad", "scripts.md"),
    "research_vc": ("Research · @ashar.vc", "research-vc.md"),
    "scripts_vc": ("Scripts · @ashar.vc", "scripts-vc.md"),
    "skill": ("Runner Skill", "SKILL.md"),
}

PLANNER_CHANNELS = [
    {
        "id": "shortform_ai",
        "name": "@asharasjad",
        "kind": "shortform",
        "subtitle": "AI & tech news",
        "accent": "ai",
        "default_weekly_target": 14,
        "formats": ["4-beat reel", "Repo alert", "Hack", "Workstation", "Open model"],
    },
    {
        "id": "shortform_vc",
        "name": "@ashar.vc",
        "kind": "shortform",
        "subtitle": "Startups & VC",
        "accent": "vc",
        "default_weekly_target": 10,
        "formats": ["Funding alert", "Exit / shakeup", "Growth opportunity", "Founder playbook"],
    },
    {
        "id": "longform_yt",
        "name": "YouTube",
        "kind": "longform",
        "subtitle": "Deep dives & breakdowns",
        "accent": "yt",
        "default_weekly_target": 1,
        "formats": ["Deep dive", "Build walkthrough", "Tool teardown", "Weekly roundup", "Essay"],
    },
    {
        "id": "skool",
        "name": "Skool · Local AI Club",
        "kind": "community",
        "subtitle": "Guides, setups & drops",
        "accent": "skool",
        "default_weekly_target": 3,
        "formats": ["Setup guide", "Repo drop", "Workflow template", "Community post", "Live workshop"],
    },
]

PLANNER_STAGES = ["idea", "research", "scripting", "filming", "editing", "scheduled", "published"]

DEFAULT_BANNED_WORDS = ["likes", "views", "viral", "tweet", "tweets", "retweet", "retweets", "repost", "reposts"]
DEFAULT_HYPE_WORDS = [
    "game changer", "gamechanger", "game changing", "revolutionary", "revolutionize", "revolutionise",
    "insane", "insanely", "mind blowing", "mindblowing", "buckle up", "let's dive in",
    "you won't believe", "in a world where",
]
DEFAULT_VC_HYPE_WORDS = [
    "delve", "landscape", "unleash", "seamless", "robust", "cutting-edge",
    "disrupt", "disruptive", "in today's world", "the future of", "10x your", "ten x your",
]
DEFAULT_FILLER_OPENERS = ["so", "okay", "ok", "hey", "today", "welcome", "in today's"]


def _read_prompt_file(filename: str) -> str:
    p = REPO_PROMPTS_DIR / filename
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def default_prompts() -> dict[str, str]:
    return {key: _read_prompt_file(fname) for key, (_, fname) in PROMPT_FILES.items()}


DEFAULT_DISCOVER_AI = {
    "top": '(OpenAI OR Anthropic OR DeepMind OR Gemini OR Claude OR ChatGPT OR Nvidia OR xAI OR Grok OR "Meta AI" OR Apple OR Microsoft) min_faves:500',
    "hack": '(breach OR breached OR hacked OR ransomware OR vulnerability OR CVE OR exploit OR "data leak" OR malware OR "zero-day") min_faves:150',
    "repo": '("github.com" OR "open source" OR "open-source") (AI OR LLM OR agent OR tool) min_faves:300',
    "model": '("huggingface.co" OR "open weights" OR "open-weight" OR "open model" OR "open source model") min_faves:150',
    "workstation": '("run locally" OR "local LLM" OR "llama.cpp" OR Ollama OR MLX OR "Mac Studio" OR "RTX 5090" OR "tokens/s" OR "tok/s" OR homelab) min_faves:150',
}

DEFAULT_DISCOVER_VC = {
    "funding": '("raised" OR "Series A" OR "Series B" OR "seed round" OR "led by" OR valuation OR unicorn OR "down round") (startup OR founders OR VC) min_faves:200',
    "funding_vcs": '(a16z OR Sequoia OR "Y Combinator" OR "Founders Fund" OR Benchmark OR Accel OR Lightspeed OR "new fund") min_faves:200',
    "exit": '(acquired OR acquisition OR IPO OR "S-1" OR "shutting down" OR layoffs OR acquihire) startup min_faves:200',
    "growth": '("ARR" OR "MRR" OR bootstrapped OR "startup idea" OR "request for startups" OR "underserved market") min_faves:150',
    "playbook": '("YC application" OR accelerator OR grant OR "pitch deck" OR "fundraising advice" OR "cold email" OR "go to market") founders min_faves:100',
}


def default_brain() -> dict[str, Any]:
    return {
        "news": {
            "default_runner": "laptop",
            "claude_model": "",
            "x_search_limit": 40,
            "prefer_live_x": True,
            "max_hn_per_pack": 1,
            "min_x_posts_per_video": 3,
            "ai_split": {"top": 6, "hacks": 5, "repos": 5, "models": 0, "workstation": 8},
            # Find news on the server: stories per kind in a standard batch (from the results of 25 to 29 Dec 2026).
            "desk_mix": {"hardware": 8, "game": 5, "tool": 5, "flaw": 5, "wildcard": 1},
            "vc_split": {"funding": 6, "exits": 3, "growth": 7, "playbooks": 5},
            "discover_ai": dict(DEFAULT_DISCOVER_AI),
            "discover_vc": dict(DEFAULT_DISCOVER_VC),
            "focus_presets": [
                "Local AI, open-weight models, and agent coding tools",
                "Developer repos with high GitHub momentum this week",
                "Seed/Series A AI infrastructure and solo-founder traction",
            ],
            "x_discovery_notes": "Laptop: live X search. Server: the story desk finds the stories and takes the screenshots (@asharasjad). Always verify against a primary source.",
        },
        "rules": {
            "beats_count": 4,
            "min_words": 95,
            "max_words": 125,
            "max_sentence_words": 22,
            "first_sentence_max": 14,
            "hook_max": 60,
            "min_links": 2,
            "max_links": 4,
            "require_question_beat4": True,
            "require_second_person": True,
            "forbid_digits": True,
            "forbid_dashes": True,
            "check_editorial_cues": True,
            "check_contrast_pivots": True,
            "banned_words": list(DEFAULT_BANNED_WORDS),
            "hype_words": list(DEFAULT_HYPE_WORDS),
            "vc_hype_words": list(DEFAULT_VC_HYPE_WORDS),
            "filler_openers": list(DEFAULT_FILLER_OPENERS),
            "openers": list(OPENERS),
            "vc_openers": dict(VC_OPENERS),
            "cta_repo": 'Comment "{kw}" and I\'ll send you the repo.',
            "cta_model": 'Comment "{kw}" and I\'ll send you the link to the model.',
            "cta_link": 'Comment "{kw}" and I\'ll send you the link.',
        },
        "screenshots": {
            "width": 1320,
            "height": 2868,
            "top_strip_px": 186,
            "jpeg_quality": 88,
            "x_theme": "dark",
            "prefer_x_embed": True,
            "decline_cookies": True,
            "hide_notices": True,
            "extra_blocked_domains": [],
            "extra_decline_selectors": [],
        },
        "services": [
            {
                "id": "studio",
                "name": "Recordly Studio",
                "role": "Research, 4-beat scripts, beat screenshots & Content Brain",
                "group": "pipeline",
                "url": "",
                "health_path": "/health",
                "self": True,
            },
            {
                "id": "batch",
                "name": "Anal8icly Batch Agent",
                "role": "Drive inbox, Whisper captions, ffmpeg SDR editing & draft handoff",
                "group": "pipeline",
                "url": "https://vmi3790942.taildde6c7.ts.net:8496",
                "health_path": "/api/health",
                "self": False,
            },
            {
                "id": "anal8icly",
                "name": "Anal8icly",
                "role": "Scheduled publishing, Instant AutoDM & performance analytics",
                "group": "pipeline",
                "url": "https://vmi3790942.taildde6c7.ts.net",
                "health_path": "/api/health",
                "self": False,
            },
            {
                "id": "webhook",
                "name": "Meta Webhook Funnel",
                "role": "Public Tailscale Funnel listener for instant Comment → DM pushes",
                "group": "pipeline",
                "url": "https://vmi3790942.taildde6c7.ts.net:8443",
                "health_path": "/",
                "self": False,
            },
            {
                "id": "agentdaddy",
                "name": "Agent Daddy Dashboard",
                "role": "Server watchdog, daily backups & deployment monitor",
                "group": "ops",
                "url": "https://agentdaddy-dashboard.taildde6c7.ts.net",
                "health_path": "/",
                "self": False,
            },
            {
                "id": "coolify",
                "name": "Coolify",
                "role": "Container builds, environment tokens & deployment logs",
                "group": "ops",
                "url": "http://vmi3790942.taildde6c7.ts.net:8000",
                "health_path": "/",
                "self": False,
            },
        ],
        # Batch feedback: how often finished batches are reviewed, and the rules the owner approved (app/feedback.py).
        "feedback": {"enabled": False, "every_days": 3},
        "playbook": {"rules": []},
        "prompts": default_prompts(),
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class PlannerItemIn(BaseModel):
    channel: Literal["shortform_ai", "shortform_vc", "longform_yt", "skool"]
    title: str = Field(min_length=1, max_length=200)
    hook: str = Field("", max_length=200)
    stage: Literal["idea", "research", "scripting", "filming", "editing", "scheduled", "published"] = "idea"
    scheduled_date: str = Field("", max_length=20)
    priority: Literal["normal", "high"] = "normal"
    format: str = Field("", max_length=60)
    notes: str = Field("", max_length=4000)
    script_notes: str = Field("", max_length=8000)
    links: list[str] = Field(default_factory=list)
    pack_ref: str = Field("", max_length=80)


class PlannerItemUpdate(BaseModel):
    channel: Literal["shortform_ai", "shortform_vc", "longform_yt", "skool"] | None = None
    title: str | None = Field(None, min_length=1, max_length=200)
    hook: str | None = Field(None, max_length=200)
    stage: Literal["idea", "research", "scripting", "filming", "editing", "scheduled", "published"] | None = None
    scheduled_date: str | None = Field(None, max_length=20)
    priority: Literal["normal", "high"] | None = None
    format: str | None = Field(None, max_length=60)
    notes: str | None = Field(None, max_length=4000)
    script_notes: str | None = Field(None, max_length=8000)
    links: list[str] | None = None
    pack_ref: str | None = Field(None, max_length=80)


class BrainStore:
    """Reads and writes /data/brain.json and /data/planner.json through Store's atomic lock."""

    def __init__(self, store: Store):
        self.store = store

    # ---------- Brain config ----------
    def get_brain(self) -> dict[str, Any]:
        with self.store.lock:
            saved = self.store._read("brain.json", {})
            defaults = default_brain()
            merged = _deep_merge(defaults, saved)
            # If a saved prompt is empty and repo has a default, keep default
            for k, v in defaults["prompts"].items():
                if not merged["prompts"].get(k) and v:
                    merged["prompts"][k] = v
            return merged

    def save_brain(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self.store.lock:
            current = self.get_brain()
            updated = _deep_merge(current, patch)
            # Validate numeric bounds lightly so bad UI input cannot break checks
            rules = updated["rules"]
            rules["min_words"] = max(20, min(int(rules.get("min_words", 95)), 400))
            rules["max_words"] = max(rules["min_words"], min(int(rules.get("max_words", 125)), 600))
            rules["max_sentence_words"] = max(6, min(int(rules.get("max_sentence_words", 22)), 80))
            rules["first_sentence_max"] = max(4, min(int(rules.get("first_sentence_max", 14)), 40))
            rules["hook_max"] = max(20, min(int(rules.get("hook_max", 60)), 140))
            rules["min_links"] = max(0, min(int(rules.get("min_links", 2)), 6))
            rules["max_links"] = max(rules["min_links"], min(int(rules.get("max_links", 4)), 8))
            shots = updated["screenshots"]
            shots["top_strip_px"] = max(0, min(int(shots.get("top_strip_px", 186)), 600))
            shots["jpeg_quality"] = max(50, min(int(shots.get("jpeg_quality", 88)), 100))
            if shots.get("x_theme") not in ("dark", "light"):
                shots["x_theme"] = "dark"
            updated["updated_at"] = now_iso()
            self.store._write(self.store.root / "brain.json", updated)
            return updated

    def reset_section(self, section: str) -> dict[str, Any]:
        defaults = default_brain()
        if section not in ("news", "rules", "screenshots", "prompts", "services"):
            raise ValueError(f"Unknown section: {section}")
        with self.store.lock:
            current = self.get_brain()
            current[section] = defaults[section]
            current["updated_at"] = now_iso()
            self.store._write(self.store.root / "brain.json", current)
            return current

    # ---------- Content Planner ----------
    def _default_planner(self) -> dict[str, Any]:
        return {
            "targets": {c["id"]: c["default_weekly_target"] for c in PLANNER_CHANNELS},
            "items": [],
        }

    def get_planner(self) -> dict[str, Any]:
        with self.store.lock:
            data = self.store._read("planner.json", None)
            if not isinstance(data, dict):
                data = self._default_planner()
            targets = {c["id"]: c["default_weekly_target"] for c in PLANNER_CHANNELS}
            targets.update(data.get("targets") or {})
            items = data.get("items") or []
            return {
                "channels": PLANNER_CHANNELS,
                "stages": PLANNER_STAGES,
                "targets": targets,
                "items": items,
            }

    def create_item(self, payload: PlannerItemIn) -> dict[str, Any]:
        with self.store.lock:
            data = self.store._read("planner.json", self._default_planner())
            ts = now_iso()
            item = {
                "id": uuid.uuid4().hex[:10],
                **payload.model_dump(),
                "created_at": ts,
                "updated_at": ts,
            }
            items = list(data.get("items") or [])
            items.insert(0, item)
            data["items"] = items
            self.store._write(self.store.root / "planner.json", data)
            return item

    def update_item(self, item_id: str, patch: PlannerItemUpdate) -> dict[str, Any]:
        with self.store.lock:
            data = self.store._read("planner.json", self._default_planner())
            items = list(data.get("items") or [])
            idx = next((i for i, x in enumerate(items) if x.get("id") == item_id), None)
            if idx is None:
                raise KeyError("No such planner item.")
            updates = patch.model_dump(exclude_none=True)
            items[idx] = {**items[idx], **updates, "updated_at": now_iso()}
            data["items"] = items
            self.store._write(self.store.root / "planner.json", data)
            return items[idx]

    def delete_item(self, item_id: str) -> bool:
        with self.store.lock:
            data = self.store._read("planner.json", self._default_planner())
            items = list(data.get("items") or [])
            new_items = [x for x in items if x.get("id") != item_id]
            if len(new_items) == len(items):
                return False
            data["items"] = new_items
            self.store._write(self.store.root / "planner.json", data)
            return True

    def save_targets(self, targets: dict[str, int]) -> dict[str, int]:
        with self.store.lock:
            data = self.store._read("planner.json", self._default_planner())
            cur = {c["id"]: c["default_weekly_target"] for c in PLANNER_CHANNELS}
            cur.update(data.get("targets") or {})
            for cid in cur:
                if cid in targets:
                    cur[cid] = max(0, min(int(targets[cid]), 50))
            data["targets"] = cur
            self.store._write(self.store.root / "planner.json", data)
            return cur
