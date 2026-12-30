"""Recordly Studio HTTP API.

Two callers, one token (`Authorization: Bearer <RECORDLY_TOKEN>`, every route except /health):
  * the iPhone app: lists runs, reviews stories and packs, downloads images, edits scripts;
  * Claude Code on the host (via claude-code/recordly-pack/recordly.py): posts stories and scripts.

Private by design: published on 127.0.0.1 only and reached through Tailscale.
"""
from __future__ import annotations

from typing import Literal

import base64
import hmac
import io
import time
from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import editorial, markdown, rules, screenshots, topics
from .brain import BrainStore, PROMPT_FILES, PlannerItemIn, PlannerItemUpdate, default_brain
from .config import VERSION, Config
from .feedback import Feedback, Refused
from .models import RunRequest, ScriptSet, StoryList
from .pipeline import Busy, Pipeline
from .store import Store

STATIC_DIR = Path(__file__).resolve().parent / "static"

def create_app(cfg: Config | None = None, shooter_factory=None) -> FastAPI:
    cfg = cfg or Config.from_env()
    store = Store(cfg.data_dir)
    brain = BrainStore(store)
    feedback = Feedback(store, brain)
    kwargs = {"shooter_factory": shooter_factory} if shooter_factory else {}
    pipeline = Pipeline(cfg, store, brain=brain, **kwargs)

    app = FastAPI(title="Recordly Studio", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.pipeline, app.state.store, app.state.brain = pipeline, store, brain
    app.state.feedback = feedback
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def ui_index():
        index = STATIC_DIR / "index.html"
        if not index.is_file():
            raise HTTPException(404, "Frontend not found.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    def auth(authorization: str = Header("")) -> None:
        if not cfg.app_token:
            raise HTTPException(503, "RECORDLY_TOKEN is not set on the server.")
        given = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given.encode(), cfg.app_token.encode()):
            raise HTTPException(401, "Wrong or missing token.")

    def run_or_404(run_id: str):
        pipeline.release_overdue()
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(404, "No such run.")
        return run

    @app.get("/health")
    @app.get("/api/health")
    def health():
        return {"version": VERSION, "mode": "claude-code", "token_set": bool(cfg.app_token), "busy": pipeline.busy()}

    @app.get("/api/topics", dependencies=[Depends(auth)])
    def list_topics():
        """What the app shows under Story mix for @asharasjad."""
        return {"topics": topics.listing(brain.get_brain()["news"].get("desk_mix") or {}), "most": topics.MOST}

    # ---------- runs (phone) ----------
    @app.get("/api/runs", dependencies=[Depends(auth)])
    def list_runs():
        pipeline.release_overdue()
        return [r.model_dump() for r in pipeline.open_runs()[:50]]

    @app.post("/api/runs", dependencies=[Depends(auth)])
    def start_run(req: RunRequest):
        if req.total == 0:
            raise HTTPException(400, "Ask for at least one story.")
        return pipeline.queue_run(req).model_dump()

    @app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
    def get_run(run_id: str):
        return run_or_404(run_id).model_dump()

    @app.post("/api/runs/{run_id}/archive", dependencies=[Depends(auth)])
    def archive_run(run_id: str):
        run_or_404(run_id)
        try:
            return pipeline.archive(run_id).model_dump()
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/runs/{run_id}/approve-stories", dependencies=[Depends(auth)])
    def approve_stories(run_id: str, body: dict = Body(...)):
        try:
            approved = [int(n) for n in body.get("approved", [])]
        except (TypeError, ValueError):
            raise HTTPException(400, "approved must be a list of story numbers.")
        if not approved:
            raise HTTPException(400, "Keep at least one story.")
        try:
            return pipeline.approve_stories(run_id, approved).model_dump()
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/runs/{run_id}/stop", dependencies=[Depends(auth)])
    def stop_run(run_id: str):
        run_or_404(run_id)
        try:
            return pipeline.stop(run_id).model_dump()
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/runs/{run_id}/approve-pack", dependencies=[Depends(auth)])
    def approve_pack(run_id: str):
        try:
            return pipeline.approve_pack(run_id).model_dump()
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ---------- Claude Code ----------
    @app.post("/api/cc/stories", dependencies=[Depends(auth)])
    def cc_stories(data: StoryList, date: str | None = None, run_id: str | None = None):
        try:
            return pipeline.submit_stories(data, date, run_id).model_dump()
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/cc/next", dependencies=[Depends(auth)])
    def cc_next(runner: Literal["server", "laptop"] = "server"):
        run = pipeline.claim_next(runner)
        return run.model_dump() if run else None

    @app.post("/api/cc/check", dependencies=[Depends(auth)])
    def cc_check(scripts: ScriptSet):
        problems = pipeline.check_scripts(scripts, rule_cfg=brain.get_brain()["rules"])
        return {"ok": not any(problems.values()), "problems": {str(k): v for k, v in problems.items()}}

    @app.post("/api/cc/runs/{run_id}/scripts", dependencies=[Depends(auth)])
    def cc_scripts(run_id: str, scripts: ScriptSet, own_shots: bool = False):
        run_or_404(run_id)
        try:
            return pipeline.submit_scripts(run_id, scripts, own_shots).model_dump()
        except Busy as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/cc/runs/{run_id}/skip-capture", dependencies=[Depends(auth)])
    def cc_skip_capture(run_id: str):
        run_or_404(run_id)
        try:
            return pipeline.skip_capture(run_id).model_dump()
        except ValueError as e:
            raise HTTPException(409, str(e))

    def do_swap(date: str, body: dict):
        try:
            png = base64.b64decode(body["png_base64"]) if body.get("png_base64") else None
            return pipeline.swap(date, int(body["video"]), int(body["beat"]),
                                 str(body["url"]), str(body.get("label", "")), png, bool(body.get("exact")))
        except Busy as e:
            raise HTTPException(409, str(e))
        except (ValueError, KeyError, TypeError, OSError) as e:   # OSError: not an image
            raise HTTPException(400, str(e))

    @app.post("/api/cc/runs/{run_id}/swap", dependencies=[Depends(auth)])
    def cc_swap(run_id: str, body: dict = Body(...)):
        run = run_or_404(run_id)
        if not run.pack_date:
            raise HTTPException(400, "This run has no pack yet.")
        return do_swap(run.pack_date, body)

    @app.post("/api/cc/packs/{date}/swap", dependencies=[Depends(auth)])
    def cc_swap_date(date: str, body: dict = Body(...)):
        return do_swap(date, body)

    @app.post("/api/cc/xjobs", dependencies=[Depends(auth)])
    def cc_xjobs():
        """X post recaptures the phone asked for; the runner claims them all."""
        return store.take_x_jobs()

    @app.post("/api/cc/runs/{run_id}/release", dependencies=[Depends(auth)])
    def cc_release(run_id: str):
        run_or_404(run_id)
        try:
            return pipeline.release(run_id).model_dump()
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/cc/runs/{run_id}/log", dependencies=[Depends(auth)])
    def cc_log(run_id: str, body: dict = Body(...)):
        run_or_404(run_id)
        return pipeline.log_line(run_id, str(body.get("message", ""))).model_dump()

    @app.post("/api/cc/runs/{run_id}/fail", dependencies=[Depends(auth)])
    def cc_fail(run_id: str, body: dict = Body(...)):
        run_or_404(run_id)
        return pipeline.fail(run_id, str(body.get("error", "Stopped"))).model_dump()

    @app.get("/api/history", dependencies=[Depends(auth)])
    def history(channel: Literal["ai", "vc"] | None = None):
        return store.history(channel)[-300:]

    # ---------- packs ----------
    @app.get("/api/packs", dependencies=[Depends(auth)])
    def list_packs():
        return store.list_packs()

    @app.get("/api/packs/{date}", dependencies=[Depends(auth)])
    def get_pack(date: str):
        pack = store.pack(date)
        if not pack:
            raise HTTPException(404, "No pack for that date.")
        return pack

    @app.put("/api/packs/{date}", dependencies=[Depends(auth)])
    def put_pack(date: str, pack: dict = Body(...)):
        current = store.pack(date)
        if not current or pack.get("date") != date or not isinstance(pack.get("videos"), list):
            raise HTTPException(400, "Pack date mismatch or no such pack.")
        # Take the phone's text edits but keep the server's research notes.
        by_n = {v["number"]: v for v in current["videos"]}
        for v in pack["videos"]:
            old = by_n.get(v.get("number"), {})
            if "research" in old:
                v["research"] = old["research"]
        store.save_pack(pack)
        markdown.write_all(pack, store.pack_dir(date))
        return {"ok": True}

    @app.get("/api/packs/{date}/{path:path}", dependencies=[Depends(auth)])
    def pack_file(date: str, path: str):
        try:
            p = store.pack_file(date, path)
        except ValueError:
            p = None
        if not p:
            raise HTTPException(404, "No such file.")
        # A re-shot image keeps its name, so phones must not reuse an old copy.
        return FileResponse(p, headers={"Cache-Control": "no-cache"})

    @app.post("/api/packs/{date}/recapture", dependencies=[Depends(auth)])
    def recapture(date: str, body: dict = Body(...)):
        try:
            via = pipeline.recapture(date, int(body["video"]), int(body["beat"]))
        except Busy as e:
            raise HTTPException(409, str(e))
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Unknown video or beat.")
        return {"ok": True, "via": via}

    @app.post("/api/drive/upload", dependencies=[Depends(auth)])
    def drive_upload():
        return JSONResponse({"detail": "Google Drive is not connected yet. Files are kept on the server."}, status_code=501)

    # ---------- Content Brain (settings, prompts, live testing) ----------
    @app.get("/api/brain", dependencies=[Depends(auth)])
    def get_brain():
        return {
            "brain": brain.get_brain(),
            "prompt_meta": {k: {"label": lbl, "file": fn} for k, (lbl, fn) in PROMPT_FILES.items()},
            "defaults": default_brain(),
        }

    @app.put("/api/brain", dependencies=[Depends(auth)])
    def put_brain(patch: dict = Body(...)):
        if not isinstance(patch, dict):
            raise HTTPException(400, "Expected JSON object.")
        return {"ok": True, "brain": brain.save_brain(patch)}

    @app.post("/api/brain/reset/{section}", dependencies=[Depends(auth)])
    def reset_brain(section: str):
        try:
            return {"ok": True, "brain": brain.reset_section(section)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/cc/brain", dependencies=[Depends(auth)])
    def cc_brain():
        """Live Brain config and prompt directives for the Claude Code runner."""
        return brain.get_brain()

    # ---------- batch feedback (app/feedback.py) ----------
    def feedback_call(fn, *args):
        try:
            return fn(*args)
        except KeyError as e:
            raise HTTPException(404, str(e.args[0]))
        except Refused as e:
            raise HTTPException(409, str(e))

    @app.get("/api/feedback", dependencies=[Depends(auth)])
    def feedback_page():
        return feedback.page()

    @app.post("/api/feedback/request", dependencies=[Depends(auth)])
    def feedback_request():
        return feedback_call(feedback.request)

    @app.put("/api/feedback/settings", dependencies=[Depends(auth)])
    def feedback_settings(enabled: bool = Body(..., embed=True)):
        brain.save_brain({"feedback": {"enabled": enabled}})
        return feedback.status()

    @app.post("/api/feedback/reviews/{rid}/{sid}", dependencies=[Depends(auth)])
    def feedback_decide(rid: str, sid: str, action: Literal["approve", "skip", "undo"] = Body(...), text: str = Body("")):
        return feedback_call(feedback.decide, rid, sid, action, text)

    @app.get("/api/cc/feedback", dependencies=[Depends(auth)])
    def cc_feedback():
        return feedback.status()

    @app.post("/api/cc/feedback/reels", dependencies=[Depends(auth)])
    def cc_feedback_reels(reels: list[dict] = Body(..., embed=True)):
        return feedback.sync(reels)

    @app.post("/api/cc/feedback/start", dependencies=[Depends(auth)])
    def cc_feedback_start():
        return feedback.start()

    @app.post("/api/cc/feedback/{rid}/kinds", dependencies=[Depends(auth)])
    def cc_feedback_kinds(rid: str, kinds: dict[str, str] = Body(..., embed=True)):
        return feedback_call(feedback.label, rid, kinds)

    @app.post("/api/cc/feedback/{rid}/notes", dependencies=[Depends(auth)])
    def cc_feedback_notes(rid: str, notes: dict[str, dict] = Body(..., embed=True)):
        return feedback_call(feedback.note, rid, notes)

    @app.post("/api/cc/feedback/{rid}/finish", dependencies=[Depends(auth)])
    def cc_feedback_finish(rid: str, result: dict = Body(..., embed=True)):
        return feedback_call(feedback.finish, rid, result)

    @app.post("/api/cc/feedback/{rid}/fail", dependencies=[Depends(auth)])
    def cc_feedback_fail(rid: str, error: str = Body(..., embed=True)):
        return feedback_call(feedback.fail, rid, error)

    @app.post("/api/brain/test-script", dependencies=[Depends(auth)])
    def test_script(body: dict = Body(...)):
        """Live rule & voice test for a draft script, using either the saved Brain rules or a preview override."""
        channel = body.get("channel") if body.get("channel") in ("ai", "vc") else "ai"
        beats = body.get("beats") or []
        if not isinstance(beats, list):
            raise HTTPException(400, "beats must be a list.")
        rule_cfg = body.get("rules_override") or brain.get_brain()["rules"]
        report = rules.check(
            beats=beats,
            link=str(body.get("link") or ""),
            cta=str(body.get("cta") or ""),
            hook=str(body.get("hook") or ""),
            caption=str(body.get("caption") or ""),
            channel=channel,
            rule_cfg=rule_cfg,
        )
        urls = [str(b.get("source_url") or "") for b in beats if isinstance(b, dict)]
        sources = body.get("sources") or urls
        src_issues = editorial.source_errors(
            urls,
            [str(u) for u in sources if u],
            min_posts=1 if channel == "vc" else int(brain.get_brain()["news"].get("min_x_posts_per_video", 3)),
        ) if any(urls) else []
        per_beat = []
        for idx, b in enumerate(beats, 1):
            say = str(b.get("say") or "")
            sents = rules.split_sentences(say)
            per_beat.append({
                "n": idx,
                "words": len(say.split()),
                "sentences": len(sents),
                "longest_sentence": max((len(s.split()) for s in sents), default=0),
                "voice_errors": editorial.voice_errors(say),
                "is_x": bool(editorial.post_id(str(b.get("source_url") or ""))),
                "is_independent": editorial.independent_page(str(b.get("source_url") or "")),
            })
        return {
            "passes": report.passes,
            "words": report.words,
            "longest_sentence": report.longest_sentence,
            "digits": report.digits,
            "dashes": report.dashes,
            "distinct_links": report.distinct_links,
            "has_question": report.has_question,
            "problems": report.problems,
            "source_problems": src_issues,
            "per_beat": per_beat,
            "limits": {
                "min_words": rule_cfg.get("min_words", 95),
                "max_words": rule_cfg.get("max_words", 125),
                "max_sentence_words": rule_cfg.get("max_sentence_words", 22),
                "first_sentence_max": rule_cfg.get("first_sentence_max", 14),
                "hook_max": rule_cfg.get("hook_max", 60),
            },
        }

    @app.post("/api/brain/test-screenshot", dependencies=[Depends(auth)])
    def test_screenshot(body: dict = Body(...)):
        """Live screenshot preview of any URL or X post using the studio screenshotter."""
        url = str(body.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(400, "Enter a valid http:// or https:// URL.")
        if pipeline.busy():
            raise HTTPException(409, "A pack capture job is currently running. Try again in a moment.")
        shot_cfg = body.get("screenshots_override") or brain.get_brain()["screenshots"]
        top_strip = max(0, min(int(shot_cfg.get("top_strip_px", screenshots.TOP)), 600))
        quality = max(50, min(int(shot_cfg.get("jpeg_quality", 88)), 100))
        t0 = time.monotonic()
        try:
            with pipeline._lock:
                with pipeline.shooter_factory() as shooter:
                    try:
                        png = shooter.capture(url, shot_cfg=shot_cfg)
                    except TypeError:
                        png = shooter.capture(url)
            img = screenshots.compose(png, top_strip=top_strip)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return {
                "ok": True,
                "url": url,
                "capture_url": screenshots.capture_url(
                    url,
                    x_theme=str(shot_cfg.get("x_theme", "dark")),
                    prefer_x_embed=bool(shot_cfg.get("prefer_x_embed", True)),
                ),
                "is_x": screenshots.is_x(url),
                "width": img.width,
                "height": img.height,
                "bytes": len(buf.getvalue()),
                "elapsed_ms": round((time.monotonic() - t0) * 1000),
                "image_data_url": f"data:image/jpeg;base64,{b64}",
            }
        except screenshots.Blocked as e:
            return {
                "ok": False,
                "blocked": True,
                "url": url,
                "capture_url": screenshots.capture_url(url),
                "is_x": screenshots.is_x(url),
                "elapsed_ms": round((time.monotonic() - t0) * 1000),
                "error": str(e),
            }
        except Exception as e:
            return {
                "ok": False,
                "blocked": False,
                "url": url,
                "capture_url": screenshots.capture_url(url),
                "is_x": screenshots.is_x(url),
                "elapsed_ms": round((time.monotonic() - t0) * 1000),
                "error": f"{type(e).__name__}: {e}",
            }

    # ---------- Content Planner (4 channels: 2 shortform, 1 longform, 1 Skool) ----------
    @app.get("/api/planner", dependencies=[Depends(auth)])
    def get_planner():
        return brain.get_planner()

    @app.post("/api/planner/items", dependencies=[Depends(auth)])
    def create_planner_item(item: PlannerItemIn):
        return brain.create_item(item)

    @app.put("/api/planner/items/{item_id}", dependencies=[Depends(auth)])
    def update_planner_item(item_id: str, patch: PlannerItemUpdate):
        try:
            return brain.update_item(item_id, patch)
        except KeyError:
            raise HTTPException(404, "No such planner item.")

    @app.delete("/api/planner/items/{item_id}", dependencies=[Depends(auth)])
    def delete_planner_item(item_id: str):
        if not brain.delete_item(item_id):
            raise HTTPException(404, "No such planner item.")
        return {"ok": True}

    @app.put("/api/planner/targets", dependencies=[Depends(auth)])
    def put_planner_targets(body: dict = Body(...)):
        targets = body.get("targets") if isinstance(body, dict) else None
        if not isinstance(targets, dict):
            raise HTTPException(400, "Expected {targets: {...}}.")
        return {"ok": True, "targets": brain.save_targets(targets)}

    return app


def _compose_custom(png: bytes, top_strip: int):
    from PIL import Image
    shot = Image.open(io.BytesIO(png)).convert("RGB")
    if shot.width != screenshots.WIDTH:
        shot = shot.resize((screenshots.WIDTH, round(shot.height * screenshots.WIDTH / shot.width)), Image.LANCZOS)
    bg = shot.getpixel((6, 6))
    canvas = Image.new("RGB", (screenshots.WIDTH, screenshots.HEIGHT), bg)
    canvas.paste(shot.crop((0, 0, screenshots.WIDTH, max(1, screenshots.HEIGHT - top_strip))), (0, top_strip))
    return canvas


_app = None


def get_app() -> FastAPI:
    global _app
    if _app is None:
        _app = create_app()
    return _app
