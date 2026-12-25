"""Everything lives under the data volume:

  /data/runs.json                     run records
  /data/history.json                  stories already covered (for no-repeat research)
  /data/settings.json                 schedule and default split (editable from the phone)
  /data/packs/<date>/pack.json        the Day Pack the phone downloads (@asharasjad)
  /data/packs/<date>-vc/pack.json     the same for @ashar.vc
  /data/packs/<date>-<name>/pack.json an extra @asharasjad pack for that day, e.g. 2026-12-25-researched
  /data/packs/<date>/images/*.jpg     beat screenshots
  /data/packs/<date>/news.md, scripts.md, list.md, captions.txt
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from .models import Run

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(-[a-z][a-z0-9]{0,19})?\Z")


def pack_key(date: str, channel: str) -> str:
    """A pack's id: the day, plus "-vc" for @ashar.vc. An extra @asharasjad pack keeps its own name
    ("2026-12-25-researched"), so it sits beside that day's normal pack instead of replacing it."""
    day = date[:10]
    if channel == "vc":
        return f"{day}-vc"
    return date if DATE_RE.match(date) and channel_of(date) == "ai" else day


def channel_of(key: str) -> str:
    return "vc" if key.endswith("-vc") else "ai"


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.packs = root / "packs"
        self.packs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    # -- json helpers --
    def _read(self, name: str, default):
        p = self.root / name
        try:
            return json.loads(p.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def _write(self, path: Path, data) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        os.replace(tmp, path)

    # -- runs --
    def runs(self) -> list[Run]:
        with self.lock:
            return [Run.model_validate(r) for r in self._read("runs.json", [])]

    def get_run(self, run_id: str) -> Run | None:
        return next((r for r in self.runs() if r.id == run_id), None)

    def save_run(self, run: Run) -> None:
        with self.lock:
            runs = [r for r in self.runs() if r.id != run.id]
            runs.insert(0, run)
            self._write(self.root / "runs.json", [r.model_dump() for r in runs[:200]])

    # -- X post recaptures (done by the runner, which is logged in to X) --
    def add_x_job(self, job: dict) -> None:
        with self.lock:
            jobs = [j for j in self._read("xjobs.json", []) if (j["date"], j["video"], j["beat"]) != (job["date"], job["video"], job["beat"])]
            self._write(self.root / "xjobs.json", (jobs + [job])[-50:])

    def take_x_jobs(self) -> list[dict]:
        with self.lock:
            jobs = self._read("xjobs.json", [])
            if jobs:
                self._write(self.root / "xjobs.json", [])
            return jobs

    # -- settings --
    def settings(self, default_schedule: str) -> dict:
        s = self._read("settings.json", {})
        s.setdefault("schedule_times", [t for t in default_schedule.split(",") if t.strip()])
        s.setdefault("default_request", {})
        return s

    def save_settings(self, s: dict) -> None:
        with self.lock:
            self._write(self.root / "settings.json", s)

    # -- history --
    def history(self, channel: str | None = None) -> list[dict]:
        h = self._read("history.json", [])
        return h if channel is None else [x for x in h if x.get("channel", "ai") == channel]

    def add_history(self, date: str, items: list[dict], channel: str = "ai") -> None:
        with self.lock:
            h = [x for x in self.history() if (x.get("date"), x.get("channel", "ai")) != (date, channel)]
            h.extend({"date": date, "channel": channel, **i} for i in items)
            self._write(self.root / "history.json", h[-2000:])

    # -- packs --
    def pack_dir(self, date: str) -> Path:
        if not DATE_RE.match(date):
            raise ValueError("bad date")
        return self.packs / date

    def pack(self, date: str) -> dict | None:
        try:
            return json.loads((self.pack_dir(date) / "pack.json").read_text())
        except (FileNotFoundError, json.JSONDecodeError, ValueError):
            return None

    def save_pack(self, pack: dict) -> None:
        with self.lock:
            self._write(self.pack_dir(pack["date"]) / "pack.json", pack)

    def pack_file(self, date: str, rel: str) -> Path | None:
        """Resolve a file inside a pack, refusing anything outside it."""
        base = self.pack_dir(date).resolve()
        p = (base / rel).resolve()
        if base not in p.parents or not p.is_file():
            return None
        return p

    def list_packs(self) -> list[str]:
        return sorted((d.name for d in self.packs.iterdir() if (d / "pack.json").exists()), reverse=True)
