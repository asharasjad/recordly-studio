"""Find news on the server for @asharasjad: the story desk makes the batch, this file connects it to Recordly.

The story desk (a separate private program on the server, ~/story-desk) finds the stories, writes the scripts
and takes the screenshots in one go. So a run goes like this:
  Find news        -> make():    the desk makes the whole batch; its stories go to the phone for review
  stories approved -> deliver(): the scripts and screenshots of the kept stories go to Studio at once
Studio opens no pages itself for these packs. Everything can be repeated after a stop or a restart: finished
work is kept in the batch folder. Standard library only.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import recordly

ROOT = Path(os.environ.get("DESK_HOME", "~/story-desk")).expanduser()
RUN = Path(os.environ.get("DESK_RUN", str(ROOT / "app/story-desk/run.sh"))).expanduser()
LIMIT = 75                      # run.sh ends with this when the Claude plan's usage limit stopped it
LIMIT_WAIT = 15 * 60            # seconds before trying again after a usage limit
GIVE_UP = 24 * 3600             # a batch that still isn't finished after this long is delivered as it is
QUIET = 10 * 60                 # seconds without news before the phone hears that the desk is still at work
ORPHAN_WAIT = 30 * 60           # approved stories the desk didn't make: seconds to wait for scripts from somewhere else
TRIES = 3                       # for stops with another cause
SPLIT = ("top", "hacks", "repos", "models", "workstation")
# Numbers from before the new mix that the app still remembers: its old default, the owner's of 26 December,
# and the first standard mix. Studio adds each later standard mix to news.past_splits when the owner approves a change.
OLD_SPLITS = ((5, 7, 7, 0, 5), (3, 5, 6, 5, 5), (6, 5, 5, 0, 8))
STANDARD = {"hardware": 8, "game": 5, "tool": 5, "flaw": 5, "wildcard": 1}      # used when Studio has no mix of its own
NAMES = {"hardware": "AI on your own hardware", "tool": "free tools", "flaw": "flaws in everyday products",
         "game": "games", "wildcard": "wildcard"}


class Stopped(Exception):
    """The owner stopped the run on the phone."""


class Final(Exception):
    """Trying again won't help."""


def mine(run: dict) -> bool:
    """Runs this file handles: @asharasjad, asked for on the server."""
    q = run.get("request") or {}
    return q.get("runner", "server") == "server" and q.get("channel", "ai") == "ai"


def mix(request: dict, standard: dict[str, int] | None = None, past=()) -> dict[str, int]:
    """The app's numbers per category as story desk kinds. Numbers saved before the new mix mean the standard one, which
    comes from Studio's settings (news.desk_mix)."""
    if sent := {k: int(n) for k, n in (request.get("mix") or {}).items() if int(n) > 0}:
        return sent                                  # the app's own list of topics: nothing to guess
    standard = {k: int(n) for k, n in (standard or {}).items() if k in STANDARD and int(n) > 0} or STANDARD
    q = {k: int(request.get(k) or 0) for k in SPLIT}
    n = {k: standard.get(k, 0) for k in STANDARD}
    now = (n["game"] + n["wildcard"], n["flaw"], n["tool"], 0, n["hardware"])
    if tuple(q.values()) in (now, *OLD_SPLITS, *map(tuple, past or ())) or not any(q.values()):
        return dict(standard)
    wild = (q["top"] + 1) // 4                       # "top" is games, and about one in four a wildcard
    out = {"hardware": q["workstation"] + q["models"], "tool": q["repos"], "flaw": q["hacks"],
           "game": q["top"] - wild, "wildcard": wild}
    return {k: n for k, n in out.items() if n}


class Desk:
    def __init__(self, api, say, work: Path, end, sleep=time.sleep):
        self.api, self.say, self.work, self.end, self.sleep = api, say, work, end, sleep

    # ---------- what is known about a run ----------
    def _file(self, run_id: str) -> Path:
        return self.work / run_id / "desk.json"

    def state(self, run_id: str) -> dict:
        try:
            return json.loads(self._file(run_id).read_text())
        except (FileNotFoundError, ValueError):
            return {}

    def save(self, run_id: str, **new) -> dict:
        s = {**self.state(run_id), **new}
        self._file(run_id).parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file(run_id).with_suffix(".new")
        tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False))
        tmp.replace(self._file(run_id))
        return s

    def note(self, run_id: str, message: str) -> None:
        self.say(f"{run_id}: {message}")
        self.api("POST", f"/api/cc/runs/{run_id}/log", {"message": message})

    def fail(self, run_id: str, why: str) -> None:
        self.say(f"{run_id}: failed: {why}")
        self.api("POST", f"/api/cc/runs/{run_id}/fail", {"error": why})

    def _check_stop(self, run_id: str) -> None:
        run = self.api("GET", f"/api/runs/{run_id}")
        if run and run.get("stopped"):
            raise Stopped

    def must(self, method: str, path: str, body=None):
        """A call that has to work: a few tries, because Studio may be restarting."""
        for wait in (5, 15, 45, 0):
            got = self.api(method, path, body)
            if got is not None:
                return got
            self.sleep(wait)
        raise RuntimeError(f"Studio did not accept {path.split('?')[0]}. See the runner's log.")

    # ---------- one thing at a time, called again and again by the runner ----------
    def step(self, runs: list[dict]) -> bool:
        """Does the next piece of work, if there is any. True when it did something."""
        for run in sorted(runs, key=lambda r: r.get("started_at") or ""):
            if not mine(run) or run.get("stopped"):
                continue
            state = self.state(run["id"])
            if run["phase"] == "scripting" and not state.get("batch"):
                self._orphan(run, state)
                continue
            if run["phase"] == "researching" and not state and self._old(run):
                continue   # left over from before the story desk; never start a batch nobody is waiting for
            work = (self.make if run["phase"] == "researching" else     # also after a restart: it carries on
                    self.deliver if state.get("batch") and not state.get("delivered") and run["phase"] in ("scripting", "capturing") else None)
            if not work:
                continue
            try:
                work(run)
            except Stopped:
                self.say(f"{run['id']}: stopped from the phone.")
            except Exception as e:
                tries = self.state(run["id"]).get("tries", 0) + 1
                self.save(run["id"], tries=tries)
                self.say(f"{run['id']}: attempt {tries}: {e!r}")
                if tries >= TRIES or isinstance(e, Final):
                    self.fail(run["id"], f"The server could not finish this batch: {str(e)[:300]}")
                else:
                    self.sleep(30)   # finished work is kept, so the next attempt starts where this one stopped
            return True
        return False

    def _orphan(self, run: dict, state: dict) -> None:
        """Approved stories the desk didn't make (a list from before it) would wait for scripts forever: say so instead.
        A pack that is being loaded by hand passes through here too, so give it time to send its own scripts."""
        if not state.get("waiting_since"):
            self.save(run["id"], waiting_since=time.time())
        elif time.time() - state["waiting_since"] > ORPHAN_WAIT:
            self.fail(run["id"], "This story list is from before the new Find news, so no scripts are coming. "
                                 "Tap Find news for a fresh batch.")

    @staticmethod
    def _old(run: dict) -> bool:
        started = datetime.fromisoformat(run["started_at"].replace("Z", "+00:00"))
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - started > timedelta(hours=12)

    # ---------- Find news ----------
    def make(self, run: dict) -> None:
        rid = run["id"]
        state = self.state(rid) or self.save(rid, folder=f"{self._today()}-{re.sub(r'[^a-z0-9]', '', rid.lower())}", began=time.time())
        folder = ROOT / "batches" / state["folder"]
        if not RUN.exists():
            raise Final(f"the story desk is not installed at {RUN}")
        brain = self.api("GET", "/api/cc/brain") or {}
        news = brain.get("news") or {}
        kinds = state.get("mix") or mix(run["request"], news.get("desk_mix"), news.get("past_splits"))
        rules = state["rules"] if "rules" in state else recordly.playbook(brain)      # a resumed batch keeps its mix and rules
        self.save(rid, mix=kinds, rules=rules)
        count = sum(kinds.values())
        listed = (self.api("GET", "/api/topics") or {}).get("topics") or []
        names = {**{t["id"]: t["title"] for t in listed}, **NAMES}
        # Topics the desk may not know yet: what they are and which category they are stored under.
        extra = {t["id"]: {"about": t["about"], "category": t["category"]} for t in listed if t["id"] in kinds and t["id"] not in STANDARD}
        if not (folder / "plan.txt").exists():
            self.note(rid, f"Finding {count} stories: " + ", ".join(f"{n} {names.get(k, k)}" for k, n in kinds.items()) + ".")
        env = dict(os.environ, DESK_MIX=" ".join(f"{k}={n}" for k, n in kinds.items()), DESK_FOCUS=run["request"].get("focus") or "", DESK_RULES=rules,
                   DESK_TOPICS=json.dumps(extra) if extra else "")
        env.pop("DESK_PARTIAL", None)
        tries, code = 0, None
        while code != 0:
            code = self._run(rid, [str(RUN), state["folder"], str(count)], env)
            if code == 0:
                break
            late = time.time() - state["began"] > GIVE_UP
            if code == LIMIT and not late:
                self.note(rid, "Paused: your Claude plan's usage limit is reached. It carries on by itself when the limit resets.")
                self._wait(rid, LIMIT_WAIT)
                continue
            tries += 1
            if tries < TRIES and not late:
                self.note(rid, "Something went wrong, trying again. Finished stories are kept.")
                self._wait(rid, 60)
                continue
            if env.get("DESK_PARTIAL"):
                raise Final("no stories could be finished. Tap Find news to try again")
            self.note(rid, "Not every story could be finished. Sending the ones that are.")
            env["DESK_PARTIAL"] = "1"
        self._check_stop(rid)
        self._send_stories(run, folder)

    def _wait(self, rid: str, seconds: int) -> None:
        for _ in range(0, seconds, 30):
            self._check_stop(rid)
            self.sleep(30)

    def _run(self, rid: str, cmd: list[str], env: dict) -> int:
        """Runs the desk, passing its progress to the phone, and ends it when the owner stops the run."""
        log = self.work / rid / "desk.log"
        with open(log, "a") as out:
            start = out.tell()
            proc = subprocess.Popen(["bash", *cmd], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, start_new_session=True)
        told, quiet = 0, time.time()
        try:
            while True:
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    pass
                with open(log) as f:
                    f.seek(start)
                    news = [m[1] for line in f.read().splitlines() if (m := re.match(r"\d\d:\d\d step: (.+)$", line))]
                for step in news[told:]:
                    self.note(rid, step[:200])
                if len(news) > told:
                    quiet = time.time()
                elif time.time() - quiet > QUIET:
                    quiet = time.time()
                    self.note(rid, f"Still working. {self._ready(cmd)}")
                told = len(news)
                if proc.poll() is not None:
                    return proc.returncode
                self._check_stop(rid)
        finally:
            if proc.poll() is None:
                self.end(proc)

    @staticmethod
    def _ready(cmd: list[str]) -> str:
        """How many stories of the batch are finished, e.g. "19 of 24 stories are ready." """
        done = sum(len(f.read_text().splitlines()) for f in (ROOT / "batches" / cmd[1]).glob("parts/*/titles.txt") if (f.parent / "done").exists())
        return f"{done} of {cmd[2]} stories are ready."

    def _today(self) -> str:
        return datetime.now(ZoneInfo(os.environ.get("RECORDLY_TZ", "Europe/London"))).strftime("%Y-%m-%d")

    def _pack_name(self) -> str:
        """Today's name, or that name with b2, b3 and so on when that pack already exists: never write over a pack."""
        taken = {p.get("date") if isinstance(p, dict) else p for p in self.must("GET", "/api/packs")}
        today = self._today()
        return next(n for n in [today] + [f"{today}-b{k}" for k in range(2, 100)] if n not in taken)

    def _send_stories(self, run: dict, folder: Path) -> None:
        rid = run["id"]
        data = json.loads((folder / "upload.json").read_text())
        stories = data["stories"]
        # Keep what was asked for in the app, so the phone shows the owner's own numbers.
        stories["request"] = {**run["request"], **{k: stories["request"][k] for k in SPLIT}}
        name = self._pack_name()
        self.must("POST", f"/api/cc/stories?date={name}&run_id={rid}", stories)
        titles = [s["title"] for s in stories["stories"]]
        shown = {str(v["number"]): titles.index(v["title"]) + 1 for v in self.must("GET", f"/api/packs/{name}")["videos"]}
        self.save(rid, batch=str(folder), pack=name, shown=shown, tries=0)
        self.say(f"{rid}: {len(titles)} stories are on the phone as {name}.")

    # ---------- stories approved ----------
    def deliver(self, run: dict) -> None:
        rid, state = run["id"], self.state(run["id"])
        folder, name = Path(state["batch"]), state["pack"]
        videos = {v["number"]: v for v in json.loads((folder / "upload.json").read_text())["scripts"]["videos"]}
        shots = json.loads((folder / "screenshots.json").read_text())
        if run["phase"] == "scripting":
            kept = [v["number"] for v in self.must("GET", f"/api/packs/{name}")["videos"] if v.get("approved", True)]
            state = self.save(rid, order=[state["shown"][str(n)] for n in kept])     # Studio numbers the kept ones from 1 again
            self.must("POST", f"/api/cc/runs/{rid}/scripts?own_shots=true",
                      {"channel": "ai", "videos": [{**videos[state["shown"][str(n)]], "number": n} for n in kept]})
        for _ in range(1200):
            now = self.must("GET", f"/api/runs/{rid}")
            if now["phase"] != "capturing" or now.get("checking_until"):
                break
            self.sleep(3)
        if now["phase"] != "capturing":
            raise RuntimeError(f"Studio stopped: {now.get('error') or now['phase']}")
        for new, n in enumerate(state["order"], 1):
            for s in (s for s in shots if s["video"] == n):
                got = self.must("POST", f"/api/cc/runs/{rid}/swap", {
                    "video": new, "beat": s["beat"], "url": s["url"], "label": s["label"], "exact": True,
                    "png_base64": base64.b64encode((folder / s["file"]).read_bytes()).decode()})
                if not got.get("ok"):
                    raise RuntimeError(f"screenshot {new}-{s['beat']}: {got.get('problem')}")
        self.must("POST", f"/api/cc/runs/{rid}/release")
        self.save(rid, delivered=True)
        self.say(f"{rid}: {len(state['order'])} videos with their screenshots are ready to review.")

    # ---------- one screenshot again ----------
    def _focus(self, url: str, date: str, video: int, beat: int) -> str:
        """The sentence that was marked in this very picture (a story can show the same page twice)."""
        for f in self.work.glob("*/desk.json"):
            state = self.state(f.parent.name)
            if state.get("pack") != date or not 0 < video <= len(state.get("order") or []):
                continue
            for s in json.loads((Path(state["batch"]) / "screenshots.json").read_text()):
                if (s["video"], s["beat"], s["url"]) == (state["order"][video - 1], beat, url):
                    return s.get("focus", "")
        return ""

    def picture(self, url: str, dest: Path, date: str = "", video: int = 0, beat: int = 0) -> str:
        """Takes one page or X post again, with the same marked sentence as before. Returns a problem, or ""."""
        focus = self._focus(url, date, video, beat)
        script = '[ -f "$1/env.sh" ] && . "$1/env.sh"; exec python3 "$2/desk.py" one "$3" "$4" "$5"'
        try:
            got = subprocess.run(["bash", "-c", script, "desk", str(ROOT), str(RUN.parent), url, str(dest), focus],
                                 capture_output=True, text=True, timeout=180, cwd=dest.parent)
        except subprocess.TimeoutExpired:
            return "timed out"
        return "" if got.returncode == 0 and dest.exists() else (got.stdout + got.stderr).strip()[-300:] or "no picture"
