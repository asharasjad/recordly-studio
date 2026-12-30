"""The topics of an @asharasjad batch, in the order the app shows them.

This is the only place to add one. The iPhone app draws its Story mix from GET /api/topics, so a new topic shows up there
without a new version of the app; the runner passes it on to the story desk and to laptop runs with its `about`.
How many stories a standard batch has of each is Studio's setting news.desk_mix; a topic missing there starts at 0.
"""
from __future__ import annotations

import re

MOST = 12      # stories of one topic in one batch

# id: lower-case letters only. category: the older name that packs and scripts are stored under.
# symbol: an SF Symbol. color: one of the app's (orange pink teal indigo mint green red blue purple yellow gray).
TOPICS: list[dict[str, str]] = [
    {"id": "hardware", "title": "AI on your own hardware", "symbol": "desktopcomputer", "color": "mint", "category": "workstation",
     "about": "AI running on a computer you own (Mac, PC, GPU, phone, tiny board), or a surprising deal or build for it."},
    {"id": "game", "title": "Games", "symbol": "gamecontroller.fill", "color": "orange", "category": "top",
     "about": "A mod, port, emulator or AI experiment around a game people know."},
    {"id": "tool", "title": "Free tools", "symbol": "wrench.and.screwdriver.fill", "color": "teal", "category": "repo",
     "about": "Something free a normal viewer would use this week, not only programmers."},
    {"id": "flaw", "title": "Flaws in everyday products", "symbol": "exclamationmark.shield.fill", "color": "pink", "category": "hack",
     "about": "A hole, leak or trick in a product ordinary people use."},
    {"id": "wildcard", "title": "Wildcard", "symbol": "sparkles", "color": "purple", "category": "top",
     "about": "Fits none of the others, but starts from something everybody knows."},
]
IDS = tuple(t["id"] for t in TOPICS)
ARG = {"top": "top", "hack": "hacks", "repo": "repos", "model": "models", "workstation": "workstation"}      # category to its name in a request

assert len(set(IDS)) == len(IDS) and all(re.fullmatch("[a-z]+", t["id"]) and t["category"] in ARG for t in TOPICS)


def split_of(mix: dict[str, int]) -> dict[str, int]:
    """Stories per topic as the older categories, for laptop runs, old app versions and pack files."""
    out = dict.fromkeys(ARG.values(), 0)
    for t in TOPICS:
        out[ARG[t["category"]]] += int(mix.get(t["id"]) or 0)
    return out


def listing(standard: dict[str, int]) -> list[dict]:
    """The topics with how many stories each has in a standard batch."""
    return [{**t, "count": min(MOST, max(0, int(standard.get(t["id"]) or 0)))} for t in TOPICS]
