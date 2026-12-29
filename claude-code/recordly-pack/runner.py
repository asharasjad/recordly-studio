#!/usr/bin/env python3
"""Recordly runner: lets the Recordly app drive Claude Code on this machine with no one at the keyboard.

Runs on the server (RECORDLY_RUNNER=server, the default) or on the owner's laptop (RECORDLY_RUNNER=laptop).
The app picks where each Find news job runs; each runner only takes its own jobs. X recaptures stay on the
server.

On the server, @asharasjad jobs are made by the story desk (storydesk.py): it finds the stories and takes the
screenshots itself. The rest (@ashar.vc, and every laptop job) runs the recordly-pack skill as below.

Polls Recordly Studio every few seconds (no AI involved while idle):
  - the owner taps Find news      -> claims the run, starts `claude -p "/recordly-pack research …"`
  - the owner approves stories    -> starts `claude -p "/recordly-pack scripts RUN_ID"`
Each job is a fresh, headless Claude Code process on the owner's own subscription, limited to the
tools the job needs. One job at a time. Standard library only.

  runner.py            run forever (start it with start-runner.sh)
"""
from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recordly  # noqa: E402  (the helper: call(), token handling)
import feedback  # noqa: E402
import storydesk  # noqa: E402

CLAUDE = os.environ.get("RECORDLY_CLAUDE", str(Path("~/.local/bin/claude").expanduser()))
WORK = Path(os.environ.get("RECORDLY_WORK", "~/recordly-work")).expanduser()
STATE = WORK / "handled.json"
JOB_TIMEOUT = 75 * 60
STOP_CHECK = 5          # seconds between checks for a stop from the phone
RUNNER = os.environ.get("RECORDLY_RUNNER", "server")
if RUNNER not in ("server", "laptop"):
    sys.exit("RECORDLY_RUNNER must be server or laptop.")
HELPER = f"python3 {HERE / 'recordly.py'}"
# Read-only research tools plus the helper. File writes are limited to the job folder (acceptEdits).
TOOLS = [
    f"Bash({HELPER}:*)", "Bash(gh api:*)", "Bash(gh repo view:*)", "Bash(gh search:*)",
    "Bash(curl -s https://huggingface.co/api/:*)", "Bash(curl -s 'https://huggingface.co/api/:*)",
    "WebSearch", "WebFetch", "Read", "Glob", "Grep", "Skill",
]


def say(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def api(method: str, path: str, body=None):
    """recordly.call exits on errors; the runner must survive them."""
    try:
        return recordly.call(method, path, body)
    except SystemExit as e:
        say(f"server: {e}")
        return None


def handled() -> set[str]:
    try:
        return set(json.loads(STATE.read_text()))
    except (FileNotFoundError, ValueError):
        return set()


def mark(key: str) -> None:
    done = handled() | {key}
    STATE.write_text(json.dumps(sorted(done)[-500:]))


PROMPT_MAP = {
    "research_ai": "research.md",
    "scripts_ai": "scripts.md",
    "research_vc": "research-vc.md",
    "scripts_vc": "scripts-vc.md",
    "skill": "SKILL.md",
}


def sync_brain() -> dict:
    """Pull live prompt directives and model settings from Recordly Studio before each job."""
    brain = api("GET", "/api/cc/brain")
    if not isinstance(brain, dict):
        return {}
    prompts = brain.get("prompts") or {}
    synced = 0
    for key, filename in PROMPT_MAP.items():
        text = prompts.get(key)
        if isinstance(text, str) and text.strip():
            dest = HERE / filename
            try:
                if not dest.exists() or dest.read_text(encoding="utf-8") != text:
                    dest.write_text(text, encoding="utf-8")
                    synced += 1
            except OSError as e:
                say(f"brain sync: could not write {filename}: {e}")
    if synced:
        say(f"brain sync: updated {synced} prompt file(s) from Studio.")
    return brain


def end(proc: subprocess.Popen) -> None:
    """Ends Claude Code and everything it started: politely first, then for sure."""
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            pass


def watch(run_id: str, proc: subprocess.Popen) -> int | None:
    """Waits for a job, ending it early if the owner stops the run on the phone or it runs too long."""
    deadline = time.time() + JOB_TIMEOUT
    while proc.poll() is None:
        if time.time() > deadline:
            say(f"{run_id}: Claude Code ran too long; ending it.")
            end(proc)
            return None
        try:
            proc.wait(STOP_CHECK)
        except subprocess.TimeoutExpired:
            run = api("GET", f"/api/runs/{run_id}")
            if run and run.get("stopped"):
                say(f"{run_id}: stopped from the phone; ending Claude Code.")
                end(proc)
                return None
    return proc.returncode


def run_claude(run_id: str, prompt: str, channel: str = "ai") -> None:
    job = WORK / run_id
    job.mkdir(parents=True, exist_ok=True)
    brain = sync_brain()
    model = str((brain.get("news") or {}).get("claude_model") or "").strip()
    say(f"{run_id}: starting Claude Code{f' ({model})' if model else ''}: {prompt}")
    prompt += (f"\n\nYou are running unattended. Call the helper exactly as `{HELPER} …` (written out in full, "
               f"not $H). Write your JSON files in the current directory.")
    if channel == "ai" and (rules := recordly.playbook(brain)):
        prompt += "\n\n" + rules
    cmd = [CLAUDE, "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", *TOOLS]
    if model:
        cmd.extend(["--model", model])
    with open(job / "claude.log", "a") as log:
        # Its own process group, so a stop ends Claude Code and every command it started.
        proc = subprocess.Popen(cmd, cwd=job, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
        ok = watch(run_id, proc) == 0
    run = api("GET", f"/api/runs/{run_id}")
    say(f"{run_id}: Claude Code finished (ok={ok}), run is {run and run['phase']}")
    if not ok and run and not run.get("stopped") and run["phase"] in ("researching", "scripting"):
        api("POST", f"/api/cc/runs/{run_id}/fail",
            {"error": f"Claude Code on the {RUNNER} stopped before finishing. Tap Find news to try again."})


DESK = storydesk.Desk(api, say, WORK, end)


def x_recaptures() -> None:
    """Screenshots the owner asked to take again on the phone: taken by the story desk and uploaded."""
    jobs = recordly.call("POST", "/api/cc/xjobs") or []   # errors are logged once by x_loop
    if not jobs:
        return
    folder = WORK / "xshots"
    folder.mkdir(parents=True, exist_ok=True)
    for n, j in enumerate(jobs):
        shot = folder / f"again-{n}.jpg"
        shot.unlink(missing_ok=True)
        what = f"Recapture {j['date']} V{j['video']} B{j['beat']}"
        if problem := DESK.picture(j["url"], shot, j["date"], j["video"], j["beat"]):
            say(f"{what} failed: {problem}")
            continue
        res = recordly.call("POST", f"/api/cc/packs/{j['date']}/swap", {
            "video": j["video"], "beat": j["beat"], "url": j["url"], "label": j.get("label", ""), "exact": True,
            "png_base64": base64.b64encode(shot.read_bytes()).decode()}, timeout=180)
        say(f"{what}: {'ok' if res.get('ok') else res.get('problem')}")


def x_loop() -> None:
    last = ""
    while True:
        try:
            x_recaptures()
            last = ""
            time.sleep(5)
        except (Exception, SystemExit) as e:
            # Say a problem once, not every few seconds, and check less often while it lasts.
            msg = str(e) if isinstance(e, SystemExit) else repr(e)
            if msg != last:
                say(f"X recaptures: {msg}")
                last = msg
            time.sleep(60)


def tick() -> None:
    run = api("POST", f"/api/cc/next?runner={RUNNER}")
    if run and RUNNER == "server" and storydesk.mine(run):
        DESK.step([run])
        return
    if run:
        args = recordly.request_args(run["request"])
        run_claude(run["id"], f"/recordly-pack research {run['id']} {args}", run["request"].get("channel", "ai"))
        return
    runs = api("GET", "/api/runs") or []
    if RUNNER == "server" and DESK.step(runs):
        return
    done = handled()
    for r in runs:
        if RUNNER == "server" and storydesk.mine(r):
            continue   # never the old way
        key = f"scripts:{r['id']}"
        if r["phase"] == "scripting" and key not in done and r["request"].get("runner", "server") == RUNNER:
            mark(key)
            run_claude(r["id"], f"/recordly-pack scripts {r['id']}", r["request"].get("channel", "ai"))
            return


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    say(f"Recordly runner started on the {RUNNER}. Waiting for the app.")
    if RUNNER == "server":
        threading.Thread(target=x_loop, daemon=True).start()   # X recaptures don't wait behind a Claude job
        # Reel results every day and the batch review when it's due; it uses no tools, so it can run beside a job.
        threading.Thread(target=feedback.Loop(api, say, CLAUDE, WORK).run, daemon=True).start()
    while True:
        try:
            tick()
        except Exception as e:  # keep going whatever happens
            say(f"error: {e!r}")
        time.sleep(5)


if __name__ == "__main__":
    main()
