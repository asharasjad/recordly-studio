"""Settings come from environment variables (set in Coolify) and, for the schedule,
from /data/settings.json so it can change without a redeploy."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

VERSION = "recordly-studio 0.1.0"


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    data_dir: Path
    app_token: str
    anthropic_configured: bool
    model: str
    effort: str
    x_bearer_token: str
    github_token: str
    timezone: str
    default_schedule: str
    max_runs_per_day: int
    research_max_iterations: int
    web_search_max_uses: int

    @staticmethod
    def from_env() -> "Config":
        return Config(
            data_dir=Path(os.environ.get("RECORDLY_DATA_DIR", "/data")),
            app_token=os.environ.get("RECORDLY_TOKEN", ""),
            anthropic_configured=bool(os.environ.get("ANTHROPIC_API_KEY")),
            model=os.environ.get("RECORDLY_MODEL", "claude-opus-5-5"),
            effort=os.environ.get("RECORDLY_EFFORT", "high"),
            x_bearer_token=os.environ.get("X_BEARER_TOKEN", ""),
            github_token=os.environ.get("GITHUB_TOKEN", ""),
            timezone=os.environ.get("TZ", "Europe/London"),
            default_schedule=os.environ.get("RECORDLY_SCHEDULE", ""),
            max_runs_per_day=_int("RECORDLY_MAX_RUNS_PER_DAY", 2),
            research_max_iterations=_int("RECORDLY_RESEARCH_MAX_ITERATIONS", 60),
            web_search_max_uses=_int("RECORDLY_WEB_SEARCH_MAX_USES", 40),
        )


# Category keys used everywhere (run request, pack.json, prompts).
CATEGORIES = {
    "top": "Top story",
    "hack": "Hack",
    "repo": "Repo",
    "model": "Open model",
    "workstation": "Workstation",
}

OPENERS = ("BREAKING", "GITHUB REPO ALERT!!!", "OPEN MODEL ALERT!!!")
