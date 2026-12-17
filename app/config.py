"""Settings from environment variables (set in Coolify). No AI keys: research and scripts
come from Claude Code on the host, running on the owner's own subscription."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

VERSION = "recordly-studio 0.2.0"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    app_token: str
    timezone: str

    @staticmethod
    def from_env() -> "Config":
        return Config(
            data_dir=Path(os.environ.get("RECORDLY_DATA_DIR", "/data")),
            app_token=os.environ.get("RECORDLY_TOKEN", ""),
            timezone=os.environ.get("TZ", "Europe/London"),
        )


CATEGORIES = {
    "top": "Top story",
    "hack": "Hack",
    "repo": "Repo",
    "model": "Open model",
    "workstation": "Workstation",
    "funding": "Funding & VC",
    "exit": "Exits & shakeups",
    "growth": "Growth opportunity",
    "playbook": "Founder playbook",
}

CHANNELS = {"ai": "@asharasjad", "vc": "@ashar.vc"}

OPENERS = ("BREAKING", "GITHUB REPO ALERT!!!", "OPEN MODEL ALERT!!!",
           "FUNDING ALERT!!!", "STARTUP OPPORTUNITY ALERT!!!", "FOUNDER ALERT!!!")
