#!/usr/bin/env python3
"""Loads a finished batch, with the owner's own screenshots, into Recordly Studio.

    python3 tools/load_pack.py FOLDER          (needs RECORDLY_URL, or the helper's default)

FOLDER is named after the pack (such as 2026-12-27-fresh) and holds upload.json ({stories, scripts}),
screenshots.json ([{video, beat, file, url, label}], one per beat) and the image files it names.
Studio opens no pages itself. Safe to run again: it carries on from wherever the batch is and never
submits the stories twice. It does not approve the final pack. The token is never printed.
"""
import base64, json, os, sys, time
from pathlib import Path

if len(sys.argv) != 2:
    sys.exit(__doc__)
HERE = Path(sys.argv[1]).expanduser().resolve()
PACK = HERE.name
if Path("/etc/ssl/cert.pem").exists():   # Python on a Mac can come without root certificates
    os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "claude-code" / "recordly-pack"))
from recordly import call  # noqa: E402

data = json.loads((HERE / "upload.json").read_text())
shots = json.loads((HERE / "screenshots.json").read_text())
missing = [s["file"] for s in shots if not (HERE / s["file"]).exists()]
beats = {(v["number"], n) for v in data["scripts"]["videos"] for n in range(1, len(v["beats"]) + 1)}
if {(s["video"], s["beat"]) for s in shots} != beats or len(shots) != len(beats) or missing:
    sys.exit(f"Need exactly one screenshot for each of the {len(beats)} beats. Missing files: {missing}")


def find():
    runs = [r for r in call("GET", "/api/runs") if r.get("pack_date") == PACK]
    live = [r for r in runs if not r.get("stopped")]
    if runs and not live:
        sys.exit("This batch was stopped in Studio. Not touching it.")
    return live[0] if live else None


def skip_capture(rid):
    """Tells Studio not to open pages itself. An older Studio doesn't know this: then we just wait."""
    try:
        call("POST", f"/api/cc/runs/{rid}/skip-capture")
        print("Studio is skipping its own screenshots")
    except SystemExit as e:
        print("Studio can't skip its own screenshots yet, waiting for them:", e)


def titles():
    return sorted(v["title"] for v in call("GET", f"/api/packs/{PACK}")["videos"])


run = find()
if run is None:
    if any((p.get("date") if isinstance(p, dict) else p) == PACK for p in call("GET", "/api/packs")):
        sys.exit("The pack exists but has no run. Not overwriting it.")
    run = call("POST", f"/api/cc/stories?date={PACK}", data["stories"])
    print("stories submitted, run", run["id"])
elif titles() != sorted(s["title"] for s in data["stories"]["stories"]):
    sys.exit("A different batch already uses this name. Not touching it.")
rid = run["id"]
print("run", rid, "phase", run["phase"])
if run["phase"] == "ready":
    sys.exit("The pack is already approved. Not changing it.")
if run["phase"] == "storyReview":
    run = call("POST", f"/api/runs/{rid}/approve-stories", {"approved": [v["number"] for v in data["scripts"]["videos"]]})
if run["phase"] in ("scripting", "failed"):
    run = call("POST", f"/api/cc/runs/{rid}/scripts?own_shots=true", data["scripts"], timeout=180)
    print("scripts accepted")

if run["phase"] == "capturing" and not run.get("checking_until"):
    skip_capture(rid)
end = time.time() + 60 * 60
while run["phase"] == "capturing" and not run.get("checking_until"):
    if time.time() > end:
        sys.exit("Studio is still capturing after an hour. Run this again later.")
    time.sleep(3)
    run = call("GET", f"/api/runs/{rid}")
if run["phase"] not in ("capturing", "finalReview"):
    sys.exit(f"Stopped at phase {run['phase']}: {run.get('error')}. Run this again to retry.")

bad = []
for s in shots:
    r = call("POST", f"/api/cc/runs/{rid}/swap", {
        "video": s["video"], "beat": s["beat"], "url": s["url"], "label": s["label"], "exact": True,
        "png_base64": base64.b64encode((HERE / s["file"]).read_bytes()).decode()}, timeout=180)
    if not r.get("ok"):
        bad.append((s["video"], s["beat"], r.get("problem")))
loaded = {(v["number"], b["n"]): b for v in call("GET", f"/api/packs/{PACK}")["videos"] for b in v["beats"]}
for s in shots:
    b = loaded.get((s["video"], s["beat"])) or {}
    if not b.get("image") or b.get("source_url") != s["url"]:
        bad.append((s["video"], s["beat"], "not in the pack"))
if bad:
    sys.exit(f"{len(bad)} problem(s): {bad}. Run this again.")
if call("GET", f"/api/runs/{rid}")["phase"] == "capturing":
    call("POST", f"/api/cc/runs/{rid}/release")
print(f"done: {len(shots)} of {len(shots)} screenshots are the owner's, run", rid, "phase", call("GET", f"/api/runs/{rid}")["phase"])
