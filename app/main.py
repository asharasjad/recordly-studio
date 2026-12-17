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

from fastapi import Body, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from . import markdown
from .config import VERSION, Config
from .models import RunRequest, ScriptSet, StoryList
from .pipeline import Busy, Pipeline
from .store import Store

def create_app(cfg: Config | None = None, shooter_factory=None) -> FastAPI:
    cfg = cfg or Config.from_env()
    store = Store(cfg.data_dir)
    kwargs = {"shooter_factory": shooter_factory} if shooter_factory else {}
    pipeline = Pipeline(cfg, store, **kwargs)

    app = FastAPI(title="Recordly Studio", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.pipeline, app.state.store = pipeline, store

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

    # ---------- runs (phone) ----------
    @app.get("/api/runs", dependencies=[Depends(auth)])
    def list_runs():
        pipeline.release_overdue()
        return [r.model_dump() for r in store.runs()[:50]]

    @app.post("/api/runs", dependencies=[Depends(auth)])
    def start_run(req: RunRequest):
        if req.total == 0:
            raise HTTPException(400, "Ask for at least one story.")
        return pipeline.queue_run(req).model_dump()

    @app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
    def get_run(run_id: str):
        return run_or_404(run_id).model_dump()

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
        problems = pipeline.check_scripts(scripts)
        return {"ok": not any(problems.values()), "problems": {str(k): v for k, v in problems.items()}}

    @app.post("/api/cc/runs/{run_id}/scripts", dependencies=[Depends(auth)])
    def cc_scripts(run_id: str, scripts: ScriptSet):
        run_or_404(run_id)
        try:
            return pipeline.submit_scripts(run_id, scripts).model_dump()
        except Busy as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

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

    return app


_app = None


def get_app() -> FastAPI:
    global _app
    if _app is None:
        _app = create_app()
    return _app
