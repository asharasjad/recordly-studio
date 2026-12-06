#!/usr/bin/env python3
"""Talks to Recordly Studio for the /recordly-pack Claude Code command.

Standard library only (the host has plain Python 3). The token is read from a file the owner
creates (default ~/.config/recordly/token, mode 600). It is never printed.

  recordly.py status                    is the server up?
  recordly.py history                   stories already covered (avoid repeats)
  recordly.py next                      wait for the owner to tap "Find news" in the app; claims it
  recordly.py stories FILE [--run ID] [--date D]   send stories; prints the run id
  recordly.py wait RUN_ID               wait for you to approve stories on the phone
  recordly.py check FILE                rule-check scripts without sending them
  recordly.py scripts RUN_ID FILE       send scripts; waits for screenshots
  recordly.py shots RUN_ID [DIR]        when screenshots are done, download them all to DIR (./shots) to check
  recordly.py swap RUN_ID V B URL [LABEL]  show another page in video V beat B (captures it now)
  recordly.py release RUN_ID            screenshots checked: send the pack to the phone
  recordly.py x "QUERY" [--latest]      search X (logged in as the owner's account); top posts, or newest
  recordly.py log RUN_ID MESSAGE        show a progress line on the phone
  recordly.py fail RUN_ID MESSAGE       mark the run as stopped
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = os.environ.get("RECORDLY_URL", "http://127.0.0.1:18807").rstrip("/")
TOKEN_FILE = Path(os.environ.get("RECORDLY_TOKEN_FILE", "~/.config/recordly/token")).expanduser()


def token() -> str:
    try:
        t = TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        sys.exit(f"No token file at {TOKEN_FILE}. Ask the owner to create it (see the README).")
    if not t:
        sys.exit(f"Token file {TOKEN_FILE} is empty.")
    return t


def call(method: str, path: str, body=None, auth: bool = True, timeout: int = 60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if auth:
        req.add_header("Authorization", "Bearer " + token())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:2000]
        sys.exit(f"Server said {e.code}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"Can't reach Recordly Studio at {URL}: {e.reason}")


def download(path: str, dest: Path) -> None:
    req = urllib.request.Request(URL + path, headers={"Authorization": "Bearer " + token()})
    with urllib.request.urlopen(req, timeout=60) as r:
        dest.write_bytes(r.read())


def wait_for_shots(run_id: str):
    """Waits (up to nine minutes) until the screenshots are done and waiting to be checked."""
    deadline = time.time() + 540
    while time.time() < deadline:
        run = call("GET", f"/api/runs/{run_id}")
        if run["phase"] != "capturing" or run.get("checking_until"):
            return run
        time.sleep(8)
    print("STILL_CAPTURING: screenshots are still being taken. Run shots again.")
    sys.exit(2)


def load(path: str):
    try:
        return json.loads(Path(path).read_text())
    except json.JSONDecodeError as e:
        sys.exit(f"{path} is not valid JSON: {e}")


X_LIMIT = 30          # searches per job, with pauses between them, so the account browses like a person
X_GAP = (5, 11)       # seconds between searches


def x_search(args: list[str]) -> None:
    import random
    import subprocess
    if not args:
        sys.exit('Usage: x "QUERY" [--latest]')
    count_file = Path(".x-searches")   # one per job folder
    used = int(count_file.read_text()) if count_file.exists() else 0
    if used >= X_LIMIT:
        sys.exit(f"X_LIMIT_REACHED: {X_LIMIT} X searches used for this job. Use web search for the rest.")
    if used:
        time.sleep(random.uniform(*X_GAP))
    count_file.write_text(str(used + 1))
    home = Path("~/.local/share/recordly-x").expanduser()
    env = dict(os.environ, LD_LIBRARY_PATH=str(home / "libs/root/usr/lib/x86_64-linux-gnu"))
    cmd = [str(home / "venv/bin/python"), str(Path(__file__).with_name("xsearch.py")), args[0]]
    if "--latest" in args:
        cmd.append("--latest")
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        sys.exit("X search timed out. Try again or use web search.")
    print((res.stdout or res.stderr[-800:]).strip())
    print(f"({used + 1} of {X_LIMIT} X searches used)")
    sys.exit(res.returncode)


X_POST = re.compile(r"^https?://(www\.)?(x|twitter)\.com/[^/]+/status/\d+")


def x_shots(urls: list[str]) -> dict[str, str]:
    """Screenshots X posts as the X app shows them (logged in on this machine). {url: png path or 'ERROR: ...'}"""
    if not urls:
        return {}
    home = Path("~/.local/share/recordly-x").expanduser()
    env = dict(os.environ, LD_LIBRARY_PATH=str(home / "libs/root/usr/lib/x86_64-linux-gnu"))
    out = Path(os.environ.get("RECORDLY_XSHOTS", ".xshots")); out.mkdir(parents=True, exist_ok=True)
    cmd = [str(home / "venv/bin/python"), str(Path(__file__).with_name("xshot.py")), str(out), *urls]
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60 + 40 * len(urls))
    except subprocess.TimeoutExpired:
        return {u: "ERROR: X screenshots timed out" for u in urls}
    got: dict[str, str] = {}
    for line in res.stdout.splitlines():
        if line.startswith("{"):
            d = json.loads(line)
            got[d["url"]] = d.get("file") or "ERROR: " + d.get("error", "failed")
        elif line.startswith("X_LOGIN"):
            print("  " + line)
    return {u: got.get(u, "ERROR: " + (res.stderr.strip().splitlines() or ["no output"])[-1][:200]) for u in urls}


def put_x_shot(run_id: str, video: int, beat: int, url: str, label: str, png_path: str, date: str = "") -> dict:
    """Uploads an X app screenshot for a beat (by run id, or by pack date when date is given)."""
    body = {"video": video, "beat": beat, "url": url, "label": label,
            "png_base64": base64.b64encode(Path(png_path).read_bytes()).decode()}
    for attempt in range(4):
        try:
            path = f"/api/cc/packs/{date}/swap" if date else f"/api/cc/runs/{run_id}/swap"
            return call("POST", path, body, timeout=180)
        except SystemExit as e:   # call() exits on errors; a 409 means screenshots are still being saved
            if "409" in str(e) and attempt < 3:
                time.sleep(10)
                continue
            return {"ok": False, "problem": str(e)[:300]}
    return {"ok": False, "problem": "server busy"}


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    cmd, args = argv[0], argv[1:]

    if cmd == "status":
        print(json.dumps(call("GET", "/health", auth=False)))
        call("GET", "/api/packs")  # proves the token works
        print("Token OK.")

    elif cmd == "history":
        for h in call("GET", "/api/history"):
            print(f"{h.get('date')}: {h.get('title')}")

    elif cmd == "next":
        deadline = time.time() + 540
        while time.time() < deadline:
            run = call("POST", "/api/cc/next")
            if run:
                q = run["request"]
                print(f"RUN_ID={run['id']}")
                print(f"ARGS: top={q['top']} hacks={q['hacks']} repos={q['repos']} models={q['models']} "
                      f"workstation={q['workstation']}" + (f' focus="{q["focus"]}"' if q.get("focus") else ""))
                print(f"Research these, then send them with: stories FILE --run {run['id']}")
                return
            time.sleep(5)
        print("NO_REQUEST_YET: nobody tapped Find news. Run next again.")
        sys.exit(2)

    elif cmd == "stories":
        query = []
        if "--date" in args:
            query.append("date=" + args[args.index("--date") + 1])
        if "--run" in args:
            query.append("run_id=" + args[args.index("--run") + 1])
        run = call("POST", "/api/cc/stories" + ("?" + "&".join(query) if query else ""), load(args[0]))
        pack = call("GET", f"/api/packs/{run['pack_date']}")
        print(f"RUN_ID={run['id']}  date={run['pack_date']}")
        for v in pack["videos"]:
            print(f"  {v['number']}. [{v['category']}] {v['title']}")
        print("Now ask the owner to review the stories in the Recordly app, then run: wait " + run["id"])

    elif cmd == "wait":
        run_id, deadline = args[0], time.time() + 540
        while time.time() < deadline:
            run = call("GET", f"/api/runs/{run_id}")
            if run["phase"] != "storyReview":
                break
            time.sleep(10)
        else:
            print("STILL_WAITING: the owner has not reviewed the stories yet. Run wait again.")
            sys.exit(2)
        if run["phase"] != "scripting":
            sys.exit(f"Run is now '{run['phase']}', not waiting for scripts. {run.get('error') or ''}")
        pack = call("GET", f"/api/packs/{run['pack_date']}")
        keep = [v for v in pack["videos"] if v.get("approved", True)]
        print(f"APPROVED {len(keep)} stories. Write scripts for these numbers (use them as 'number'):")
        for v in keep:
            r = v.get("research", {})
            print(json.dumps({"number": v["number"], "category": v["category"], "title": v["title"],
                              "hook": v["hook"], "flags": v.get("status_flags"), "link": v.get("link"),
                              "summary": r.get("summary"), "caveats": r.get("caveats"),
                              "sources": r.get("sources")}, ensure_ascii=False))

    elif cmd == "check":
        res = call("POST", "/api/cc/check", load(args[0]))
        print("ALL SCRIPTS PASS" if res["ok"] else "PROBLEMS:")
        for n, probs in res["problems"].items():
            if probs:
                print(f"  #{n}: " + "; ".join(probs))
        sys.exit(0 if res["ok"] else 1)

    elif cmd == "scripts":
        run_id = args[0]
        call("POST", f"/api/cc/runs/{run_id}/scripts", load(args[1]))
        print("Scripts sent. Taking screenshots (this takes a while). Next run: shots " + run_id)

    elif cmd == "shots":
        run_id = args[0]
        folder = Path(args[1] if len(args) > 1 else "shots")
        run = wait_for_shots(run_id)
        if run["phase"] != "capturing":
            sys.exit(f"Run is '{run['phase']}', not waiting for a screenshot check. {run.get('error') or ''}")
        for line in run["log"]:
            if "instead" in line or "Skipped" in line:
                print("  log: " + line)
        folder.mkdir(exist_ok=True)
        pack = call("GET", f"/api/packs/{run['pack_date']}")
        # X posts: the server can only show the bare embed card, so shoot them here as the X app
        # shows them (post, counts and replies) and upload those instead.
        xbeats = [(v, b) for v in pack["videos"] if v.get("approved", True)
                  for b in v.get("beats") or [] if X_POST.match(b.get("source_url") or "")]
        if xbeats:
            print(f"Shooting {len(xbeats)} X posts in the X app...")
            shots_by_url = x_shots(sorted({b["source_url"] for _, b in xbeats}))
            for v, b in xbeats:
                got = shots_by_url[b["source_url"]]
                if got.startswith("ERROR"):
                    print(f"  V{v['number']} B{b['n']}: X post not shot ({got[7:]}); kept the server's card. Check it.")
                    continue
                res = put_x_shot(run_id, v["number"], b["n"], b["source_url"], b.get("source_label") or "", got)
                if not res.get("ok"):
                    print(f"  V{v['number']} B{b['n']}: upload failed ({res.get('problem')}); kept the server's card. Check it.")
            pack = call("GET", f"/api/packs/{run['pack_date']}")
        print(f"Screenshots are in {folder}/. Look at every one. Each line: video, beat, file, label, link.")
        for v in pack["videos"]:
            if not v.get("approved", True) or not v.get("beats"):
                continue
            print(f"\nVIDEO {v['number']}: {v['title']}")
            for b in v["beats"]:
                name = b["image"].split("/")[-1]
                download(f"/api/packs/{run['pack_date']}/{b['image']}", folder / name)
                print(f"  V{v['number']} B{b['n']}  {folder}/{name}  | {b.get('source_label')} | {b['source_url']}")
            others = [s for s in (v.get("research") or {}).get("sources") or []
                      if s.get("url") not in {b['source_url'] for b in v['beats']}]
            for s in others:
                print(f"  other source: {s.get('label')} | {s.get('url')}")
        print(f"\nFix bad ones with: swap {run_id} V B URL \"LABEL\". When all are good: release {run_id}")

    elif cmd == "swap":
        run_id, video, beat, url = args[0], int(args[1]), int(args[2]), args[3]
        label = " ".join(args[4:])
        if X_POST.match(url):
            got = x_shots([url])[url]
            if got.startswith("ERROR"):
                print(f"FAILED: {got[7:]}. Try another post or page.")
                sys.exit(1)
            res = put_x_shot(run_id, video, beat, url, label, got)
            if not res.get("ok"):
                print(f"FAILED: {res.get('problem')}. Try again or use another page.")
                sys.exit(1)
        else:
            res = call("POST", f"/api/cc/runs/{run_id}/swap", {"video": video, "beat": beat, "url": url, "label": label},
                       timeout=180)
        if not res.get("ok"):
            print(f"FAILED: {res.get('problem')}. Try another page.")
            sys.exit(1)
        run = call("GET", f"/api/runs/{run_id}")
        folder = Path("shots"); folder.mkdir(exist_ok=True)
        dest = folder / res["image"].split("/")[-1]
        download(f"/api/packs/{run['pack_date']}/{res['image']}", dest)
        print(f"OK: V{video} B{beat} now shows {url}. New image: {dest} (look at it).")

    elif cmd == "release":
        run = call("POST", f"/api/cc/runs/{args[0]}/release")
        print(f"Released. Phase: {run['phase']}. The owner can review the pack on the phone now.")

    elif cmd == "x":
        x_search(args)

    elif cmd in ("log", "fail"):
        key = "message" if cmd == "log" else "error"
        call("POST", f"/api/cc/runs/{args[0]}/{cmd}", {key: " ".join(args[1:])})
        print("OK")

    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
