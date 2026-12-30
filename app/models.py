"""Data shapes. pack.json and run JSON match what the Recordly iOS app decodes
(snake_case keys; the app converts them)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from . import topics

Phase = Literal["queued", "researching", "storyReview", "scripting", "capturing",
                "finalReview", "ready", "failed"]
# Which Instagram channel a run is for: "ai" is @asharasjad (AI and tech news), "vc" is @ashar.vc
# (startups and venture capital). A vc pack is stored as "<date>-vc" so both channels can have a pack a day.
Channel = Literal["ai", "vc"]
AI_CATEGORIES = ("top", "hack", "repo", "model", "workstation")
VC_CATEGORIES = ("funding", "exit", "growth", "playbook")
VC_OPENERS = {"funding": "FUNDING ALERT!!!", "exit": "BREAKING", "growth": "STARTUP OPPORTUNITY ALERT!!!",
              "playbook": "FOUNDER ALERT!!!"}


class RunRequest(BaseModel):
    channel: Channel = "ai"
    # Stories per topic (app/topics.py), sent by the app since 30 Dec 2026. The five numbers below then follow from it.
    mix: dict[str, int] = {}
    top: int = Field(6, ge=0, le=60)
    hacks: int = Field(5, ge=0, le=60)
    repos: int = Field(5, ge=0, le=60)
    models: int = Field(0, ge=0, le=60)
    workstation: int = Field(8, ge=0, le=60)
    # @ashar.vc split (used when channel is "vc"; the AI numbers above are ignored then).
    funding: int = Field(6, ge=0, le=12)
    exits: int = Field(3, ge=0, le=12)
    growth: int = Field(7, ge=0, le=12)
    playbooks: int = Field(5, ge=0, le=12)
    focus: str = Field("", max_length=300)
    runner: Literal["server", "laptop"] = "server"   # where Claude Code researches and writes

    @model_validator(mode="after")
    def _from_mix(self):
        if self.channel == "vc":
            self.mix = {}
        if self.mix:
            # A topic that has since been removed is left out, so old runs still load.
            self.mix = {k: min(topics.MOST, max(0, self.mix[k])) for k in topics.IDS if k in self.mix}
            for k, n in topics.split_of(self.mix).items():
                setattr(self, k, n)
        return self

    @property
    def total(self) -> int:
        return sum(self.split().values())

    def split(self) -> dict[str, int]:
        if self.channel == "vc":
            return {"funding": self.funding, "exit": self.exits, "growth": self.growth, "playbook": self.playbooks}
        return {"top": self.top, "hack": self.hacks, "repo": self.repos,
                "model": self.models, "workstation": self.workstation}

    def args(self) -> str:
        """The split as /recordly-pack arguments."""
        if self.channel == "vc":
            out = f"channel=vc funding={self.funding} exits={self.exits} growth={self.growth} playbooks={self.playbooks}"
        else:
            out = (f"top={self.top} hacks={self.hacks} repos={self.repos} models={self.models} "
                   f"workstation={self.workstation}")
        return out + (f' focus="{self.focus}"' if self.focus else "")


def now_iso() -> str:
    # Whole seconds with a Z: Swift's .iso8601 decoder rejects fractional seconds.
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


class Run(BaseModel):
    id: str
    started_at: str
    request: RunRequest
    phase: Phase = "queued"
    progress: float = 0.0
    step: str = "Queued"
    log: list[str] = []
    pack_date: Optional[str] = None
    error: Optional[str] = None
    trigger: str = "claude-code"
    approved: list[int] = []
    # Screenshots are done and Claude Code is checking them; the phone gets the pack when it
    # says they're fine, or at this time (epoch seconds) at the latest.
    checking_until: Optional[float] = None
    # The owner stopped this run from the phone. Claude Code can't bring it back.
    stopped: bool = False
    # When the phase last changed (runs from before 30 Dec 2026 don't have it).
    moved_at: Optional[str] = None
    # Off the phone's list. Its pack stays here, because repeats are checked against every earlier pack.
    archived: bool = False


# ---- Research output (what Claude submits) ----

class StorySource(BaseModel):
    label: str
    url: str


class Story(BaseModel):
    category: Literal["top", "hack", "repo", "model", "workstation", "funding", "exit", "growth", "playbook"]
    kind: str = ""    # the story desk's finer kind: hardware, tool, flaw, game or wildcard. Kept with the pack for results per kind.
    title: str = Field(description="Short headline, plain English")
    hook: str = Field(description="One-line on-screen hook in capitals")
    summary: str = Field(description="What happened, 3-6 sentences, facts only")
    traction: str = Field(description="Where it is trending and how much, e.g. '2.6K likes / 433K views on X'")
    caveats: str = Field(description="What is unverified, disputed or old")
    flags: list[Literal["THIN", "UNVERIFIED", "UNCONFIRMED", "RESURFACING"]] = []
    follow_up_of: str = ""
    sources: list[StorySource] = Field(description="2-5 links, best first")
    repo_or_model_url: str = Field("", description="@asharasjad: GitHub or Hugging Face URL if the story has one. "
                                   "@ashar.vc: the one page viewers can open or apply to (application, grant, "
                                   "free tool, template, report, startup site), never an article. Else empty")


class StoryList(BaseModel):
    request: RunRequest = RunRequest()
    stories: list[Story] = Field(min_length=1)
    skipped: list[str] = Field([], description="Stories considered and skipped, each with the reason")
    notes: str = ""


# ---- Script output ----

class ScriptBeat(BaseModel):
    say: str
    source_label: str
    source_url: str


class VideoScript(BaseModel):
    number: int = 0
    hook: str
    opener: Literal["BREAKING", "GITHUB REPO ALERT!!!", "OPEN MODEL ALERT!!!",
                    "FUNDING ALERT!!!", "STARTUP OPPORTUNITY ALERT!!!", "FOUNDER ALERT!!!"]
    beats: list[ScriptBeat]
    caption: str
    link: str = ""
    cta: str = ""


class ScriptSet(BaseModel):
    channel: Channel = "ai"   # for `check`; a run's own channel always wins when scripts are sent
    videos: list[VideoScript] = Field(min_length=1)
