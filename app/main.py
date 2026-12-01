"""Recordly Studio HTTP API (the endpoints the iPhone app calls).

Private by design: listen on 127.0.0.1 in the container's published port, reached only
through Tailscale. Every /api route except /api/health needs `Authorization: Bearer <RECORDLY_TOKEN>`.
"""
from __future__ import annotations

import hmac

from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from . import markdown, sources
from .config import VERSION, Config
from .models import RunRequest
from .pipeline import Busy, Pipeline
from .scheduler import TIME_RE, Scheduler
from .store import Store


def create_app(cfg: Config | None = None, agent_factory=None, shooter_factory=None, start_scheduler: bool = True) -> FastAPI:
    cfg = cfg or Config.from_env()
    store = Store(cfg.data_dir)
    if agent_factory is None:
        from .agent import ClaudeAgent
        agent_factory = ClaudeAgent
    kwargs = {"shooter_factory": shooter_factory} if shooter_factory else {}
    pipeline = Pipeline(cfg, store, agent_factory, **kwargs)
    scheduler = Scheduler(cfg, store, pipeline)

    @asynccontextmanager
    async def lifespan(_app):
        if start_scheduler:
            scheduler.start()
        yield
        scheduler.stop()

    app = FastAPI(title="Recordly Studio", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.pipeline, app.state.store, app.state.scheduler = pipeline, store, scheduler

    def auth(authorization: str = Header("")) -> None:
        if not cfg.app_token:
            raise HTTPException(503, "RECORDLY_TOKEN is not set on the server.")
        given = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given.encode(), cfg.app_token.encode()):
            raise HTTPException(401, "Wrong or missing token.")

    def run_json(run) -> dict:
        return run.model_dump()

    @app.get("/health")
    @app.get("/api/health")
    def health():
        return {"version": VERSION, "claude": cfg.anthropic_configured, "token_set": bool(cfg.app_token),
                "sources": {**sources.enabled(cfg), "web": True}, "busy": pipeline.busy()}

    @app.get("/api/runs", dependencies=[Depends(auth)])
    def list_runs():
        return [run_json(r) for r in store.runs()[:50]]

    @app.post("/api/runs", dependencies=[Depends(auth)])
    def start_run(req: RunRequest):
        try:
            return run_json(pipeline.start_run(req))
        except Busy as e:
            raise HTTPException(409, str(e))
        except (RuntimeError, ValueError) as e:
            raise HTTPException(400, str(e))

    @app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
    def get_run(run_id: str):
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(404, "No such run.")
        return run_json(run)

    @app.post("/api/runs/{run_id}/approve-stories", dependencies=[Depends(auth)])
    def approve_stories(run_id: str, body: dict = Body(...)):
        approved = [int(n) for n in body.get("approved", [])]
        if not approved:
            raise HTTPException(400, "Keep at least one story.")
        try:
            return run_json(pipeline.approve_stories(run_id, approved))
        except Busy as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/runs/{run_id}/approve-pack", dependencies=[Depends(auth)])
    def approve_pack(run_id: str):
        try:
            return run_json(pipeline.approve_pack(run_id))
        except ValueError as e:
            raise HTTPException(400, str(e))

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
        # Keep server-side research notes and image paths; take the phone's text edits.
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
        return FileResponse(p)

    @app.post("/api/packs/{date}/recapture", dependencies=[Depends(auth)])
    def recapture(date: str, body: dict = Body(...)):
        try:
            pipeline.recapture(date, int(body["video"]), int(body["beat"]))
        except Busy as e:
            raise HTTPException(409, str(e))
        except (KeyError, StopIteration, TypeError, ValueError):
            raise HTTPException(400, "Unknown video or beat.")
        return {"ok": True}

    @app.get("/api/settings", dependencies=[Depends(auth)])
    def get_settings():
        return {**store.settings(cfg.default_schedule), "timezone": cfg.timezone,
                "max_runs_per_day": cfg.max_runs_per_day}

    @app.put("/api/settings", dependencies=[Depends(auth)])
    def put_settings(body: dict = Body(...)):
        s = store.settings(cfg.default_schedule)
        if "schedule_times" in body:
            times = [str(t).strip() for t in body["schedule_times"]]
            bad = [t for t in times if not TIME_RE.match(t)]
            if bad:
                raise HTTPException(400, f"Times must be HH:MM (24h): {bad}")
            s["schedule_times"] = sorted(set(times))
        if "default_request" in body:
            s["default_request"] = RunRequest.model_validate(body["default_request"]).model_dump()
        store.save_settings(s)
        return s

    @app.post("/api/drive/upload", dependencies=[Depends(auth)])
    def drive_upload():
        return JSONResponse({"detail": "Google Drive is not connected yet. Files are kept on the server."}, status_code=501)

    return app


app = None


def get_app() -> FastAPI:
    global app
    if app is None:
        app = create_app()
    return app


__all__ = ["create_app", "get_app"]
