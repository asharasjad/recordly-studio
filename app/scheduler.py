"""Starts the daily research run at the times in settings.json (HH:MM, Europe/London).
Change times from the phone or with PUT /api/settings; no redeploy needed."""
from __future__ import annotations

import re
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from .models import RunRequest

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Scheduler:
    def __init__(self, cfg, store, pipeline, interval: float = 20):
        self.cfg, self.store, self.pipeline, self.interval = cfg, store, pipeline, interval
        self._fired: set[str] = set()
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def tick(self, now: datetime | None = None) -> str | None:
        now = now or datetime.now(ZoneInfo(self.cfg.timezone))
        s = self.store.settings(self.cfg.default_schedule)
        hhmm = now.strftime("%H:%M")
        key = f"{now:%Y-%m-%d} {hhmm}"
        if hhmm not in [t for t in s.get("schedule_times", []) if TIME_RE.match(t)] or key in self._fired:
            return None
        self._fired.add(key)
        try:
            req = RunRequest.model_validate(s.get("default_request") or {})
            run = self.pipeline.start_run(req, trigger="schedule")
            return run.id
        except Exception as e:  # logged, not fatal
            print(f"[scheduler] {key}: did not start: {e}", flush=True)
            return None

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.tick()
