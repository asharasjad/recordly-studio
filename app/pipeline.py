"""The run lifecycle. Claude Code (on the owner's subscription) does the thinking; this
service stores, checks, screenshots and serves.

  you tap "Find news" on the phone -> queued     (waits for the owner's Claude Code session)
  Claude Code picks it up          -> researching
  Claude Code posts stories      -> storyReview   (you keep or drop stories on the phone)
  you approve on the phone       -> scripting     (Claude Code sees this and writes scripts)
  Claude Code posts scripts      -> capturing     (this service screenshots every beat)
                                 -> finalReview   (you review scripts and images on the phone)
  you approve on the phone       -> ready         (the pack is in the Record tab)

When the owner supplies the screenshots (scripts sent with own_shots=true, or skip-capture during a
run), no pages are opened and the images arrive through the swap endpoint with exact=true.

Only one screenshot job runs at a time (one container, one browser).
"""
from __future__ import annotations

import re
import threading
import time
import traceback
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import markdown, screenshots
from .config import Config
from .models import AI_CATEGORIES, VC_CATEGORIES, VC_OPENERS, Run, ScriptSet, StoryList, Story, now_iso
from .rules import GH_HF, check
from .editorial import independent_page, is_hn, post_id, source_errors, voice_errors
from .store import Store, channel_of, pack_key

CATEGORY_ORDER = [*AI_CATEGORIES, *VC_CATEGORIES]
CHECK_MINUTES = 25   # how long Claude Code gets to check the screenshots before the phone gets them anyway


# Phases a run can be stopped in from the phone: before screenshots start.
STOPPABLE = ("queued", "researching", "storyReview", "scripting")
WORKING = ("queued", "researching", "scripting", "capturing")
KEEP_DAYS = 3       # a run that hasn't moved for this long leaves the phone's list
STOPPED = "This run was stopped from the phone."

def fallbacks(video: dict, beat: dict) -> list[dict]:
    """Other pages a beat can show if its own can't be captured: the story's X posts first, then
    its other sources and the links of its other beats."""
    seen, out = {beat.get("source_url")}, []
    cands = [{"url": s.get("url", ""), "label": s.get("label", "")}
             for s in (video.get("research") or {}).get("sources") or []]
    cands += [{"url": b.get("source_url", ""), "label": b.get("source_label", "")} for b in video.get("beats", [])]
    used = {b.get("source_url") for b in video.get("beats", [])}
    used_ids = {post_id(u) for u in used if u}
    cands = [c for c in cands if not post_id(c["url"]) or post_id(c["url"]) not in used_ids]
    cands.sort(key=lambda c: (c["url"] in used, not screenshots.is_x(c["url"])))
    for c in cands:
        if c["url"] and not is_hn(c["url"]) and c["url"] not in seen:
            seen.add(c["url"])
            out.append(c)
    return out


class Busy(Exception):
    pass


class Pipeline:
    def __init__(self, cfg: Config, store: Store, shooter_factory=screenshots.Screenshotter, brain=None):
        self.cfg = cfg
        self.store = store
        self.shooter_factory = shooter_factory
        self.brain = brain
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._own_shots: set[str] = set()   # runs whose screenshots the owner supplies
        self._mark_interrupted()

    def _brain(self) -> dict:
        return self.brain.get_brain() if self.brain is not None else {}

    # ---------- helpers ----------
    def _today(self) -> str:
        return datetime.now(ZoneInfo(self.cfg.timezone)).strftime("%Y-%m-%d")

    def _mark_interrupted(self) -> None:
        for r in self.store.runs():
            if r.phase == "capturing" and r.checking_until:
                r.phase, r.checking_until, r.progress = "finalReview", None, 0.9
                r.step = "Scripts and screenshots are ready. Review them."
                self.store.save_run(r)
            elif r.phase == "capturing":
                r.phase, r.error, r.step = "failed", "Interrupted by a server restart. Ask Claude Code to resend the scripts.", "Interrupted"
                self.store.save_run(r)

    def release_overdue(self) -> None:
        """Hands the pack to the phone when Claude Code's screenshot check ran out of time."""
        for r in self.store.runs():
            if r.phase == "capturing" and r.checking_until and time.time() > r.checking_until:
                try:
                    self.release(r.id, note="Screenshot check timed out; sending what we have.")
                except ValueError:   # released at the same moment by Claude Code
                    pass

    def release(self, run_id: str, note: str = "Claude Code checked the screenshots.") -> Run:
        """Screenshots are checked: the phone can review the pack."""
        run = self.store.get_run(run_id)
        if not run or run.phase != "capturing" or not run.checking_until:
            raise ValueError("This run is not waiting for a screenshot check.")
        self.log_line(run_id, note + " Review them on your phone.", step=False)
        return self._update(run, phase="finalReview", progress=0.9, checking_until=None,
                            step="Scripts and screenshots are ready. Review them.")

    def swap(self, date: str, video: int, beat: int, url: str, label: str = "", png: bytes | None = None,
             exact: bool = False) -> dict:
        """Points a beat at another page and captures it now (or uses png, a phone-sized screenshot
        taken elsewhere, such as an X post shot through the owner's logged-in X; exact keeps it as it is,
        for the owner's own picture from the phone). Returns what happened."""
        if self.busy():
            raise Busy("Screenshots are still being taken. Try again when they're done.")
        pack = self.store.pack(date)
        if not pack:
            raise ValueError("No pack for that date.")
        v = next((x for x in pack["videos"] if x["number"] == video), None)
        b = next((x for x in (v or {}).get("beats", []) if x["n"] == beat), None)
        if not b or not b.get("image"):
            raise ValueError("Unknown video or beat.")
        if not exact and is_hn(url) and any(
                other is not b and is_hn(other.get("source_url") or "")
                for item in pack["videos"] for other in item.get("beats", [])):
            return {"ok": False, "problem": "Use an original source. This pack already shows Hacker News."}
        if not exact and post_id(url) and any(
                other is not b and post_id(other.get("source_url") or "") == post_id(url)
                for other in v["beats"]):
            return {"ok": False, "problem": "This post already appears in this video."}
        name = b["image"].split("/")[-1]
        order = int(name.split("-")[0]) if name[:2].isdigit() else 1
        it = {"order": order, "video": video, "beat": beat, "label": label or b.get("source_label", ""), "url": url}
        taken = datetime.strptime(date[:10], "%Y-%m-%d").replace(hour=9)
        shot_cfg = self._brain().get("screenshots") or {}
        with self._lock:
            if png is not None:
                name = f"{order:02d}-video{video:02d}-beat{beat}-{screenshots.slug(it['label'])}.jpg"
                img = screenshots.as_is(png) if exact else screenshots.compose(png, top_strip=int(shot_cfg.get("top_strip_px", screenshots.TOP)))
                screenshots.save_jpeg(img, self.store.pack_dir(date) / "images" / name,
                                      taken + timedelta(minutes=order), quality=int(shot_cfg.get("jpeg_quality", 88)))
                names = [name]
            else:
                names = screenshots.capture_beats([it], self.store.pack_dir(date) / "images", taken,
                                                  lambda m: None, self.shooter_factory, save_failed=False,
                                                  shot_cfg=shot_cfg)
        if it.get("failed"):
            return {"ok": False, "problem": it.get("problem") or "capture failed", "image": b["image"]}
        old = self.store.pack_dir(date) / b["image"]
        b.update({"source_url": url, "source_label": it["label"], "image": f"images/{names[0]}"})
        if old.name != names[0] and old.exists():
            old.unlink()
        self.store.save_pack(pack)
        markdown.write_all(pack, self.store.pack_dir(date))
        return {"ok": True, "image": b["image"]}

    def busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _update(self, run: Run, **kw) -> Run:
        latest = self.store.get_run(run.id) or run
        data = latest.model_dump()
        data.update(kw)
        if data["phase"] != latest.phase:
            data["moved_at"] = now_iso()
        new = Run.model_validate(data)
        self.store.save_run(new)
        return new

    def log_line(self, run_id: str, msg: str, step: bool = True) -> Run:
        with self.store.lock:
            run = self.store.get_run(run_id)
            if not run:
                raise ValueError("No such run.")
            stamp = datetime.now(ZoneInfo(self.cfg.timezone)).strftime("%H:%M:%S")
            run.log = (run.log + [f"{stamp} {msg[:400]}"])[-300:]
            if step:
                run.step = msg[:140]
            self.store.save_run(run)
            return run

    def _start(self, target, *args) -> None:
        with self._lock:
            if self.busy():
                raise Busy("Screenshots for another run are still being taken. Try again in a minute.")
            self._worker = threading.Thread(target=target, args=args, daemon=True)
            self._worker.start()

    # ---------- queue (phone asks, Claude Code picks up) ----------
    def queue_run(self, request) -> Run:
        run = Run(id=uuid.uuid4().hex[:12], started_at=now_iso(), request=request, phase="queued",
                  progress=0.05, step=f"Waiting for Claude Code on your {request.runner} to pick this up…", trigger="app")
        self.store.save_run(run)
        who = "@ashar.vc" if request.channel == "vc" else "@asharasjad"
        self.log_line(run.id, f"Requested {request.total} stories for {who} from the phone.", step=False)
        return run

    def claim_next(self, runner: str = "server") -> Run | None:
        """The oldest queued run meant for this runner (the server or the owner's laptop)."""
        with self._lock:
            queued = sorted((r for r in self.store.runs() if r.phase == "queued" and r.request.runner == runner),
                            key=lambda r: r.started_at)
            if not queued:
                return None
            run = self._update(queued[0], phase="researching", progress=0.15,
                               step="Claude Code is researching today's news…")
        self.log_line(run.id, "Claude Code picked this up.", step=False)
        return run

    # ---------- Claude Code side ----------
    def submit_stories(self, data: StoryList, date: str | None = None, run_id: str | None = None) -> Run:
        existing = self.store.get_run(run_id) if run_id else None
        if run_id and not existing:
            raise ValueError("No such run.")
        if existing and existing.stopped:
            raise ValueError(STOPPED)
        # The run the phone started decides the channel; a story list without a run says it itself.
        channel = existing.request.channel if existing else data.request.channel
        allowed = VC_CATEGORIES if channel == "vc" else AI_CATEGORIES
        if wrong := sorted({s.category for s in data.stories if s.category not in allowed}):
            who = "@ashar.vc" if channel == "vc" else "@asharasjad"
            raise ValueError(f"{who} stories use the categories {', '.join(allowed)}, not {', '.join(wrong)}.")
        date = pack_key(date or self._today(), channel)
        stories = sorted(data.stories, key=lambda s: CATEGORY_ORDER.index(s.category))
        news_cfg = self._brain().get("news") or {}
        rule_cfg = self._brain().get("rules") or {}
        max_hn = int(news_cfg.get("max_hn_per_pack", 1))
        if sum(is_hn(src.url) for story in stories for src in story.sources) > max_hn:
            raise ValueError(f"Use at most {max_hn} Hacker News discussion(s) across the pack. Find the original source.")
        for i, story in enumerate(stories,1):
            if errors := voice_errors(
                story.hook,
                check_cues=bool(rule_cfg.get("check_editorial_cues", True)),
                check_pivots=bool(rule_cfg.get("check_contrast_pivots", True)),
            ):
                raise ValueError(f"Story {i} hook · {errors[0]}")
            if not any(independent_page(src.url) for src in story.sources):
                raise ValueError(f"Story {i} needs a separate primary source or original reporting.")
            story.sources.sort(key=lambda src: 0 if post_id(src.url) else 2 if is_hn(src.url) else 1)
        request = data.request.model_copy(update={"channel": channel})
        if existing:
            # The story list doesn't say where it ran; keep the run's own runner so a laptop run is scripted on the laptop.
            request = request.model_copy(update={"runner": existing.request.runner, "mix": existing.request.mix})
        pack = {
            "date": date,
            "channel": channel,
            "split": request.split(),
            "skipped": data.skipped,
            "notes": data.notes,
            "videos": [self._story_video(i + 1, s) for i, s in enumerate(stories)],
        }
        fields = dict(request=request, pack_date=date, phase="storyReview", progress=0.4, error=None,
                      step=f"{len(stories)} stories found. Review them on your phone.")
        self.store.save_pack(pack)
        markdown.write_all(pack, self.store.pack_dir(date))
        if existing:
            run = self._update(existing, **fields)
        else:
            run = Run(id=uuid.uuid4().hex[:12], started_at=now_iso(), **fields)
            self.store.save_run(run)
        self.log_line(run.id, f"Claude Code found {len(stories)} stories.", step=False)
        short = self.shortfall(data.model_copy(update={"request": request}))
        if short:
            self.log_line(run.id, "Fewer than asked for: " + ", ".join(short) + ".", step=False)
        return run

    @staticmethod
    def shortfall(data: StoryList) -> list[str]:
        """Categories with fewer stories than the split asked for, e.g. ['repo 4 of 7']."""
        got = {c: sum(1 for s in data.stories if s.category == c) for c in data.request.split()}
        return [f"{c} {got[c]} of {want}" for c, want in data.request.split().items() if got[c] < want]

    @staticmethod
    def _story_video(number: int, s: Story) -> dict:
        return {
            "number": number, "title": s.title, "category": s.category, "kind": s.kind, "status_flags": s.flags,
            "opener": {"repo": "GITHUB REPO ALERT!!!", "model": "OPEN MODEL ALERT!!!", **VC_OPENERS}.get(s.category, "BREAKING"),
            "hook": s.hook, "link": s.repo_or_model_url or None, "cta": None, "caption": s.summary,
            "approved": True, "beats": [],
            "research": {"summary": s.summary, "traction": s.traction, "caveats": s.caveats,
                         "follow_up_of": s.follow_up_of,
                         "sources": [x.model_dump() for x in s.sources]},
        }

    @staticmethod
    def check_scripts(scripts: ScriptSet, channel: str | None = None,
                      rule_cfg: dict | None = None) -> dict[int, list[str]]:
        channel = channel or scripts.channel
        results = {}
        hn = 0
        keywords: dict[str, int] = {}
        for v in scripts.videos:
            issues = check([b.model_dump() for b in v.beats], v.link, v.cta, v.hook, v.caption,
                           channel, rule_cfg=rule_cfg).problems
            if v.cta and (kw := re.search(r'"([A-Z0-9]+)"', v.cta)):
                if kw[1] in keywords:
                    issues.append(f"The comment keyword {kw[1]} is already used by video {keywords[kw[1]]}. Pick another.")
                keywords.setdefault(kw[1], v.number)
            urls = [b.source_url for b in v.beats]
            hn += sum(is_hn(url) for url in urls)
            if hn > 1 and any(is_hn(url) for url in urls):
                issues.append("Only one Hacker News screenshot is allowed across a pack.")
            ids = [post_id(url) for url in urls if post_id(url)]
            if len(ids) != len(set(ids)):
                issues.append("Choose a distinct X status for each screenshot.")
            if v.number in results:
                issues.append("Duplicate video number.")
            results[v.number] = issues
        return results

    def skip_capture(self, run_id: str) -> Run:
        """The owner supplies the screenshots: stop opening pages. The page being opened now still
        finishes; the pack then waits for the swap endpoint."""
        run = self.store.get_run(run_id)
        if not run or run.phase != "capturing":
            raise ValueError("This run is not taking screenshots.")
        if not run.checking_until:
            self._own_shots.add(run_id)
            self.log_line(run_id, "Stopping page captures: using your own screenshots.")
        return self.store.get_run(run_id) or run

    def submit_scripts(self, run_id: str, scripts: ScriptSet, own_shots: bool = False) -> Run:
        run = self.store.get_run(run_id)
        if run and run.stopped:
            raise ValueError(STOPPED)
        if not run or run.phase not in ("scripting", "failed") or not run.pack_date:
            raise ValueError("This run is not waiting for scripts. Stories must be approved on the phone first.")
        pack = self.store.pack(run.pack_date)
        chosen = [v for v in pack["videos"] if v.get("approved", True)]
        by_n = {v.number: v for v in scripts.videos}
        missing = [v["number"] for v in chosen if v["number"] not in by_n]
        if missing:
            raise ValueError(f"Missing scripts for approved stories: {missing}")
        channel = run.request.channel
        b = self._brain()
        rule_cfg = b.get("rules") or None
        news_cfg = b.get("news") or {}
        problems = self.check_scripts(scripts, channel, rule_cfg=rule_cfg)
        for v in chosen:
            n = v["number"]
            # Only a repo or model link (@asharasjad), or a page to open or apply to (@ashar.vc), is carried
            # into a script (it drives the CTA); any other link stays empty.
            approved = v.get("link") or ""
            expected = approved if channel == "vc" or GH_HF.match(approved) else ""
            if by_n[n].link != expected:
                problems[n].append("Use exactly the approved repo or model link; leave it empty for any other link."
                                   if approved and not expected else
                                   "Use exactly the approved link field, including an empty field.")
            min_x = 1 if channel == "vc" else int(news_cfg.get("min_x_posts_per_video", 3))
            problems[n].extend(source_errors([b.source_url for b in by_n[n].beats],
                               [s["url"] for s in v["research"]["sources"]],
                               min_posts=min_x))
        failed = [f"#{n} " + "; ".join(errors) for n, errors in problems.items() if errors]
        if failed:
            raise ValueError("Fix scripts before capture. " + " | ".join(failed)[:1600])
        for v in chosen:
            s = by_n[v["number"]]
            v.update({"hook": s.hook, "opener": s.opener, "caption": s.caption, "link": s.link or None,
                      "cta": s.cta or None, "rule_problems": problems[s.number],
                      "beats": [{"n": k + 1, "say": b.say, "image": "", "source_label": b.source_label,
                                 "source_url": b.source_url} for k, b in enumerate(s.beats)]})

        # Renumber the kept videos 1..n so file names and the phone list stay in order.
        for new_n, v in enumerate(chosen, 1):
            v["number"] = new_n
        dropped = [v for v in pack["videos"] if not v.get("approved", True)]
        for k, v in enumerate(dropped, len(chosen) + 1):
            v["number"] = k
        pack["videos"] = chosen + dropped
        pack["own_shots"] = own_shots
        self.store.save_pack(pack)
        run = self._update(run, phase="capturing", progress=0.78, error=None,
                           step=f"Capturing {sum(len(v['beats']) for v in chosen)} screenshots…")
        (self._own_shots.add if own_shots else self._own_shots.discard)(run_id)
        try:
            self._start(self._capture, run)
        except Busy:
            self._update(run, phase="failed", error="Screenshot worker busy.", step="Busy")
            raise
        return run

    def fail(self, run_id: str, error: str) -> Run:
        run = self.store.get_run(run_id)
        if not run:
            raise ValueError("No such run.")
        if run.stopped:
            return run
        self.log_line(run_id, f"Stopped: {error}")
        return self._update(run, phase="failed", error=error[:500], step="Stopped by Claude Code")

    # ---------- phone side ----------
    def archive(self, run_id: str) -> Run:
        """Takes a finished or waiting run off the phone's list. Nothing is deleted."""
        with self._lock:
            run = self.store.get_run(run_id)
            if not run:
                raise ValueError("No such run.")
            if run.phase in WORKING:
                raise ValueError("This run is still working. Stop it first.")
            return self._update(run, archived=True)

    def open_runs(self) -> list[Run]:
        """The runs the phone shows. One that hasn't moved on for KEEP_DAYS is taken off the list, so an old batch
        never comes back in place of a new one."""
        with self._lock:
            limit = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
            for run in self.store.runs():
                if not run.archived and run.phase not in WORKING and datetime.fromisoformat((run.moved_at or run.started_at).replace("Z", "+00:00")) < limit:
                    self._update(run, archived=True)
            return sorted((r for r in self.store.runs() if not r.archived), key=lambda r: r.started_at, reverse=True)

    def stop(self, run_id: str) -> Run:
        """The owner stops a run from the phone. The runner sees it and ends that Claude Code job."""
        with self._lock:
            run = self.store.get_run(run_id)
            if not run:
                raise ValueError("No such run.")
            if run.phase not in STOPPABLE:
                raise ValueError("Screenshots are being taken and can't be stopped. Wait for them to finish."
                                 if run.phase == "capturing" else "This run has already finished.")
            run = self._update(run, phase="failed", stopped=True, error="Stopped from the phone.",
                               step="Stopped from the phone", checking_until=None)
        self.log_line(run_id, "Stopped from the phone.", step=False)
        return self.store.get_run(run_id) or run

    def approve_stories(self, run_id: str, approved: list[int]) -> Run:
        run = self.store.get_run(run_id)
        if not run or run.phase != "storyReview" or not run.pack_date:
            raise ValueError("This run is not waiting for story review.")
        pack = self.store.pack(run.pack_date)
        keep = set(approved)
        for v in pack["videos"]:
            v["approved"] = v["number"] in keep
        self.store.save_pack(pack)
        self.log_line(run.id, f"You kept {len(keep)} stories.", step=False)
        step = (f"Your laptop writes the {len(keep)} scripts. It has to be awake and online."   # nothing happens while it sleeps
                if run.request.runner == "laptop" else f"Claude Code is writing {len(keep)} scripts…")
        return self._update(run, phase="scripting", progress=0.5, approved=sorted(keep), step=step)

    def approve_pack(self, run_id: str) -> Run:
        run = self.store.get_run(run_id)
        if not run or run.phase not in ("finalReview", "ready") or not run.pack_date:
            raise ValueError("This run is not waiting for final review.")
        pack = self.store.pack(run.pack_date)
        self.store.add_history(pack["date"], [
            {"title": v["title"], "url": (v.get("research", {}).get("sources") or [{}])[0].get("url", "")}
            for v in pack["videos"] if v.get("approved", True)], channel_of(pack["date"]))
        self.log_line(run.id, "Approved. The pack is ready to record.", step=False)
        return self._update(run, phase="ready", progress=1.0, step="Ready to record")

    def recapture(self, date: str, video: int, beat: int) -> str:
        """Takes a beat's screenshot again. X posts, and every page of a pack that came with its own
        screenshots, go to the runner on the server, whose story desk shoots and uploads them; returns
        "x" for those, "server" otherwise."""
        pack = self.store.pack(date)
        if not pack:
            raise ValueError("No pack for that date.")
        v = next((x for x in pack["videos"] if x["number"] == video), None)
        b = next((x for x in (v or {}).get("beats", []) if x["n"] == beat), None)
        if not b or not b.get("image"):
            raise ValueError("Unknown video or beat.")
        if pack.get("own_shots") or screenshots.is_x(b.get("source_url") or ""):
            self.store.add_x_job({"date": date, "video": video, "beat": beat, "url": b["source_url"],
                                  "label": b.get("source_label", ""), "at": time.time()})
            return "x"

        def job():
            name = b["image"].split("/")[-1]
            order = int(name.split("-")[0]) if name[:2].isdigit() else 1
            base = datetime.strptime(date[:10], "%Y-%m-%d").replace(hour=9)
            screenshots.capture_beats([{"order": order, "video": video, "beat": beat,
                                        "label": b.get("source_label", ""), "url": b["source_url"]}],
                                      self.store.pack_dir(date) / "images", base, lambda m: None,
                                      self.shooter_factory, save_failed=False,
                                      shot_cfg=self._brain().get("screenshots") or {})
        self._start(job)
        return "server"

    # ---------- worker ----------
    def _capture(self, run: Run) -> None:
        log = lambda m: self.log_line(run.id, m)
        try:
            pack = self.store.pack(run.pack_date)
            chosen = [v for v in pack["videos"] if v.get("approved", True)]
            items, order = [], 0
            refs = []
            for v in chosen:
                for b in v["beats"]:
                    order += 1
                    items.append({"order": order, "video": v["number"], "beat": b["n"],
                                  "label": b["source_label"], "url": b["source_url"],
                                  "fallbacks": fallbacks(v, b)})
                    refs.append(b)
            base = datetime.strptime(run.pack_date[:10], "%Y-%m-%d").replace(hour=9)
            names = screenshots.capture_beats(items, self.store.pack_dir(run.pack_date) / "images", base, log,
                                              nullcontext if run.id in self._own_shots else self.shooter_factory,
                                              shot_cfg=self._brain().get("screenshots") or {},
                                              skip=lambda: run.id in self._own_shots)
            swapped, failed = 0, 0
            for it, b, name in zip(items, refs, names):
                b["image"] = f"images/{name}"
                if it.get("failed"):
                    failed += 1
                elif it["used_url"] != b["source_url"]:
                    swapped += 1
                    log(f"Video {it['video']} beat {it['beat']}: {it['problem']}, used {it['used_url'][:70]} instead.")
                    b["source_url"], b["source_label"] = it["used_url"], it["used_label"]
            self.store.save_pack(pack)
            markdown.write_all(pack, self.store.pack_dir(pack["date"]))
            failing = sum(1 for v in chosen if v.get("rule_problems"))
            x_count = sum(bool(post_id(b["source_url"])) and not it.get("failed") for it,b in zip(items,refs))
            log(f"X screenshots after fallbacks {x_count}/{len(items)}.")
            log(f"Screenshots done ({swapped} swapped for a cleaner source, {failed} failed)."
                + (f" {failing} script(s) still break a rule." if failing else "")
                + " Claude Code is checking them.")
            self._update(run, progress=0.86, checking_until=time.time() + CHECK_MINUTES * 60,
                         step="Claude Code is checking every screenshot…")
        except Exception as e:
            log(f"Capture failed: {e}")
            traceback.print_exc()
            self._update(run, phase="failed", error=str(e)[:500], step="Capture failed")
