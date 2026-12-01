"""The run lifecycle:

  queued -> researching -> storyReview  (you approve or drop stories on the phone)
         -> scripting -> capturing -> finalReview  (you review scripts and screenshots)
         -> ready  (the pack is in the Record tab)

Only one run works at a time (one container, one worker thread).
"""
from __future__ import annotations

import threading
import traceback
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import markdown, screenshots
from .config import Config
from .models import Run, RunRequest, Story, now_iso
from .store import Store

CATEGORY_ORDER = ["top", "hack", "repo", "model", "workstation"]


class Busy(Exception):
    pass


class Pipeline:
    def __init__(self, cfg: Config, store: Store, agent_factory, shooter_factory=screenshots.Screenshotter):
        self.cfg = cfg
        self.store = store
        self.agent_factory = agent_factory
        self.shooter_factory = shooter_factory
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._mark_interrupted()

    # ---------- helpers ----------
    def _today(self) -> str:
        return datetime.now(ZoneInfo(self.cfg.timezone)).strftime("%Y-%m-%d")

    def _mark_interrupted(self) -> None:
        for r in self.store.runs():
            if r.phase in ("queued", "researching", "scripting", "capturing"):
                r.phase, r.error, r.step = "failed", "Interrupted by a server restart.", "Interrupted"
                self.store.save_run(r)

    def busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _update(self, run: Run, **kw) -> Run:
        latest = self.store.get_run(run.id) or run
        data = latest.model_dump()
        data.update(kw)
        new = Run.model_validate(data)
        self.store.save_run(new)
        return new

    def _logger(self, run: Run):
        def log(msg: str) -> None:
            latest = self.store.get_run(run.id) or run
            latest.log = (latest.log + [f"{datetime.now(ZoneInfo(self.cfg.timezone)).strftime('%H:%M:%S')} {msg}"])[-300:]
            latest.step = msg[:140]
            self.store.save_run(latest)
        return log

    def _start(self, target, *args) -> None:
        with self._lock:
            if self.busy():
                raise Busy("Another run is working. Wait for it to reach a review step.")
            self._worker = threading.Thread(target=target, args=args, daemon=True)
            self._worker.start()

    def runs_today(self) -> int:
        today = self._today()
        return sum(1 for r in self.store.runs() if r.pack_date == today or r.started_at[:10] == today)

    # ---------- public actions ----------
    def start_run(self, req: RunRequest, trigger: str = "manual") -> Run:
        if not self.cfg.anthropic_configured:
            raise RuntimeError("ANTHROPIC_API_KEY is not set on the server.")
        if req.total == 0:
            raise ValueError("Ask for at least one story.")
        if self.runs_today() >= self.cfg.max_runs_per_day:
            raise RuntimeError(f"Daily limit reached ({self.cfg.max_runs_per_day} runs). Raise RECORDLY_MAX_RUNS_PER_DAY to allow more.")
        run = Run(id=uuid.uuid4().hex[:12], started_at=now_iso(), request=req, trigger=trigger,
                  phase="queued", step="Starting research…", pack_date=self._today())
        self.store.save_run(run)
        self._start(self._research, run)
        return run

    def approve_stories(self, run_id: str, approved: list[int]) -> Run:
        run = self.store.get_run(run_id)
        if not run or run.phase != "storyReview" or not run.pack_date:
            raise ValueError("This run is not waiting for story review.")
        pack = self.store.pack(run.pack_date)
        keep = set(approved)
        for v in pack["videos"]:
            v["approved"] = v["number"] in keep
        self.store.save_pack(pack)
        run = self._update(run, phase="scripting", progress=0.45, step=f"Writing {len(keep)} scripts…")
        self._start(self._script_and_capture, run)
        return run

    def approve_pack(self, run_id: str) -> Run:
        run = self.store.get_run(run_id)
        if not run or run.phase not in ("finalReview", "ready") or not run.pack_date:
            raise ValueError("This run is not waiting for final review.")
        pack = self.store.pack(run.pack_date)
        self.store.add_history(pack["date"], [
            {"title": v["title"], "url": (v.get("research", {}).get("sources") or [{}])[0].get("url", "")}
            for v in pack["videos"] if v.get("approved", True)])
        self.log_line(run, "Approved. The pack is ready to record.")
        return self._update(run, phase="ready", progress=1.0, step="Ready to record")

    def log_line(self, run: Run, msg: str) -> None:
        self._logger(run)(msg)

    def recapture(self, date: str, video: int, beat: int) -> None:
        pack = self.store.pack(date)
        if not pack:
            raise ValueError("No pack for that date.")
        v = next((x for x in pack["videos"] if x["number"] == video), None)
        b = next((x for x in (v or {}).get("beats", []) if x["n"] == beat), None)
        if not b or not b.get("image"):
            raise ValueError("Unknown video or beat.")

        def job():
            name = b["image"].split("/")[-1]
            order = int(name.split("-")[0]) if name[:2].isdigit() else 1
            base = datetime.strptime(date, "%Y-%m-%d").replace(hour=9)
            screenshots.capture_beats([{"order": order, "video": video, "beat": beat,
                                        "label": b.get("source_label", ""), "url": b["source_url"]}],
                                      self.store.pack_dir(date) / "images", base, lambda m: None,
                                      self.shooter_factory)
        self._start(job)

    # ---------- workers ----------
    def _research(self, run: Run) -> None:
        log = self._logger(run)
        try:
            run = self._update(run, phase="researching", progress=0.05)
            agent = self.agent_factory(self.cfg)
            history = [f"{h['date']}: {h['title']}" for h in self.store.history()[-200:]]
            result = agent.research(run.pack_date, run.request.split(), run.request.focus, history, log)
            stories = sorted(result.stories, key=lambda s: CATEGORY_ORDER.index(s.category))
            pack = {
                "date": run.pack_date,
                "split": run.request.split(),
                "skipped": result.skipped,
                "videos": [self._story_video(i + 1, s) for i, s in enumerate(stories)],
            }
            self.store.save_pack(pack)
            markdown.write_all(pack, self.store.pack_dir(pack["date"]))
            log(f"{len(stories)} stories found. Review them on your phone.")
            self._update(run, phase="storyReview", progress=0.4, usage=agent.usage)
        except Exception as e:
            log(f"Research failed: {e}")
            traceback.print_exc()
            self._update(run, phase="failed", error=str(e)[:500], step="Research failed")

    @staticmethod
    def _story_video(number: int, s: Story) -> dict:
        return {
            "number": number, "title": s.title, "category": s.category, "status_flags": s.flags,
            "opener": {"repo": "GITHUB REPO ALERT!!!", "model": "OPEN MODEL ALERT!!!"}.get(s.category, "BREAKING"),
            "hook": s.hook, "link": s.repo_or_model_url or None, "cta": None, "caption": s.summary,
            "approved": True, "beats": [],
            "research": {"summary": s.summary, "traction": s.traction, "caveats": s.caveats,
                         "follow_up_of": s.follow_up_of,
                         "sources": [x.model_dump() for x in s.sources]},
        }

    def _script_and_capture(self, run: Run) -> None:
        log = self._logger(run)
        try:
            pack = self.store.pack(run.pack_date)
            agent = self.agent_factory(self.cfg)
            chosen = [v for v in pack["videos"] if v.get("approved", True)]
            for i, v in enumerate(chosen, 1):
                r = v["research"]
                story = Story(category=v["category"], title=v["title"], hook=v["hook"], summary=r["summary"],
                              traction=r["traction"], caveats=r["caveats"], flags=v.get("status_flags") or [],
                              follow_up_of=r.get("follow_up_of", ""), sources=r["sources"],
                              repo_or_model_url=v.get("link") or "")
                log(f"Writing script {i}/{len(chosen)}: {v['title'][:60]}")
                script, problems = agent.write_script(story, log)
                v.update({"hook": script.hook, "opener": script.opener, "caption": script.caption,
                          "link": script.link or None, "cta": script.cta or None, "rule_problems": problems,
                          "beats": [{"n": k + 1, "say": b.say, "image": "", "source_label": b.source_label,
                                     "source_url": b.source_url} for k, b in enumerate(script.beats)]})
                self.store.save_pack(pack)
                self._update(run, progress=0.45 + 0.3 * i / max(len(chosen), 1))

            # Renumber the kept videos 1..n so file names and the phone list stay in order.
            items, order = [], 0
            for new_n, v in enumerate(chosen, 1):
                v["number"] = new_n
                for b in v["beats"]:
                    order += 1
                    items.append({"order": order, "video": new_n, "beat": b["n"],
                                  "label": b["source_label"], "url": b["source_url"], "ref": b})
            dropped = [v for v in pack["videos"] if not v.get("approved", True)]
            for k, v in enumerate(dropped, len(chosen) + 1):
                v["number"] = k
            pack["videos"] = chosen + dropped
            self._update(run, phase="capturing", progress=0.78, usage=agent.usage)
            log(f"Capturing {len(items)} screenshots…")
            base = datetime.strptime(run.pack_date, "%Y-%m-%d").replace(hour=9)
            names = screenshots.capture_beats([{k: x[k] for k in x if k != "ref"} for x in items],
                                              self.store.pack_dir(run.pack_date) / "images", base, log,
                                              self.shooter_factory)
            for it, name in zip(items, names):
                it["ref"]["image"] = f"images/{name}"
            self.store.save_pack(pack)
            markdown.write_all(pack, self.store.pack_dir(pack["date"]))
            failing = sum(1 for v in chosen if v.get("rule_problems"))
            log("Scripts and screenshots are ready. Review them on your phone."
                + (f" {failing} script(s) still break a rule." if failing else ""))
            self._update(run, phase="finalReview", progress=0.9, usage=agent.usage)
        except Exception as e:
            log(f"Scripting or capture failed: {e}")
            traceback.print_exc()
            self._update(run, phase="failed", error=str(e)[:500], step="Failed")
