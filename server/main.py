"""Campaign Studio HTTP API. Run with python -m uvicorn server.main:app."""
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from . import agent_engine, browser_audit
from .database import Receipt, Store, Version, append_version, claimed_count, state, studio_row
from .langgraph_evolve import GRAPH_TOPOLOGY, resume_evolve_graph, run_evolve_graph
from .schemas import Campaign, Claim, Draft, Generate, Identity, Mutation, Restore, SessionToken


class DecidePayload(BaseModel):
    revision: int
    thread_id: str
    approved: bool

ROOT = Path(__file__).resolve().parents[1]
CATALOG = [
    {"id": "canvas-bag", "name": "城市漫步帆布袋", "price": 89, "category": "生活配件"},
    {"id": "ceramic-mug", "name": "手作陶瓷马克杯", "price": 129, "category": "家居器物"},
    {"id": "travel-tumbler", "name": "便携不锈钢随行杯", "price": 159, "category": "户外出行"},
]


def assert_revision(studio, revision):
    if studio.revision != revision:
        raise HTTPException(409, f"当前草稿是版本 {studio.revision}。请刷新后重试。")


def checked_config(data):
    try:
        return Campaign.model_validate(data).model_dump()
    except ValidationError as exc:
        message = exc.errors(include_input=False)[0]["msg"]
        raise HTTPException(422, "生成的活动配置未通过校验：" + message) from exc


def create_app(database_url=None, dist_dir=None):
    database_url = database_url or os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT / 'data' / 'studio.db'}"
    dist = Path(dist_dir or ROOT / "web" / "dist").resolve()

    @asynccontextmanager
    async def lifespan(app):
        store = Store(database_url)
        try:
            store.initialize(agent_engine.initial_strategy())
            app.state.store = store
            yield
        finally:
            store.engine.dispose()

    app = FastAPI(title="Campaign Studio", version="1.0", lifespan=lifespan)

    app.include_router(browser_audit.router)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        issue = exc.errors()[0]
        field = ".".join(str(part) for part in issue["loc"] if part not in ("body", "query"))
        return JSONResponse(status_code=422, content={"detail": f"请检查 {field or '请求内容'}（{issue['msg']}）"})

    @app.get("/api/health")
    @app.get("/health", include_in_schema=False)
    def health():
        with app.state.store.transaction() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/api/products")
    def products():
        return CATALOG

    @app.get("/api/state")
    def read_state():
        with app.state.store.transaction() as db:
            return state(db, studio_row(db))

    @app.put("/api/draft")
    def save_draft(body: Draft):
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            append_version(db, studio, body.config.model_dump(), body.note)
            return state(db, studio)

    def agent_input(revision):
        # Release the read connection before any external model call.
        with app.state.store.transaction() as db:
            studio = studio_row(db)
            assert_revision(studio, revision)
            return db.get(Version, revision).config, studio.strategy, studio.browser_report or {}

    @app.post("/api/generate")
    def generate(body: Generate):
        config, strategy, _ = agent_input(body.revision)
        try:
            proposed, note = agent_engine.plan(config, body.prompt, body.selected, strategy)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        validated = checked_config(proposed)
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            append_version(db, studio, validated, note)
            return state(db, studio)

    @app.post("/api/restore")
    def restore(body: Restore):
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            target = db.get(Version, body.target)
            if target is None:
                raise HTTPException(404, "找不到指定的历史版本")
            append_version(db, studio, target.config, f"恢复版本 {body.target}")
            return state(db, studio)

    @app.post("/api/publish")
    def publish(body: Mutation):
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            config = db.get(Version, studio.revision).config
            used = claimed_count(db, "live")
            if config["stock"] < used:
                raise HTTPException(409, f"已发出 {used} 张券，总库存不得低于已发数量")
            studio.published = studio.revision
            return state(db, studio)

    @app.get("/api/live")
    def live():
        with app.state.store.transaction() as db:
            revision = studio_row(db).published
            if revision is None:
                raise HTTPException(404, "此活动尚未发布")
            return {"revision": revision, "config": db.get(Version, revision).config}

    @app.get("/api/agent/report")
    def agent_report():
        with app.state.store.transaction() as db:
            report = studio_row(db).report
            return report if report.get("total") else None

    @app.post("/api/agent/evolve")
    def evolve(body: Mutation):
        config, previous, evidence = agent_input(body.revision)
        verified_failure = (evidence.get("revision") == body.revision and evidence.get("status") == "failed"
                            and evidence.get("finding") == "unreconciled_commit")
        try:
            if verified_failure:
                strategy, report = agent_engine.evolve(previous, evidence)
            else:
                strategy, report = agent_engine.evolve(previous)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        revised = checked_config({**config, "recoverTimeout": strategy["recoverTimeout"]})
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            if verified_failure:
                report["steps"] = [{
                    "title": "浏览器复现领券超时",
                    "detail": f"版本 {body.revision} 的实际浏览器验收发现发券已入账，页面未核对结果。",
                }, *report["steps"]]
                report["browserEvidence"] = evidence
            studio.strategy, studio.report = strategy, report
            if revised != config or previous != strategy:
                append_version(db, studio, revised, "运行回归并更新生成策略")
            return {**state(db, studio), "report": report}

    @app.get("/api/agent/graph")
    def agent_graph():
        return GRAPH_TOPOLOGY

    def _ckpt_path() -> Path:
        p = Path(app.state.store.engine.url.database or "studio.db")
        return p.with_name(p.stem + "_lg_ckpt.db") if str(p) != ":memory:" else Path("lg_ckpt.db")

    @app.post("/api/agent/evolve/propose")
    def evolve_propose(body: Mutation):
        _, previous, evidence = agent_input(body.revision)
        verified_failure = (
            evidence.get("revision") == body.revision
            and evidence.get("status") == "failed"
            and evidence.get("finding") == "unreconciled_commit"
        )
        tid = f"evolve-{body.revision}-{uuid4().hex[:8]}"
        return run_evolve_graph(
            previous,
            evidence if verified_failure else None,
            require_hitl=True,
            thread_id=tid,
            db_path=_ckpt_path(),
        )

    @app.post("/api/agent/evolve/decide")
    def evolve_decide(body: DecidePayload):
        config, previous, evidence = agent_input(body.revision)
        verified_failure = (
            evidence.get("revision") == body.revision
            and evidence.get("status") == "failed"
            and evidence.get("finding") == "unreconciled_commit"
        )
        resumed = resume_evolve_graph(body.thread_id, body.approved, _ckpt_path())
        strategy, report = resumed["strategy"], resumed["report"]
        revised = checked_config({**config, "recoverTimeout": strategy["recoverTimeout"]})
        with app.state.store.transaction(write=True) as db:
            studio = studio_row(db, lock=True)
            assert_revision(studio, body.revision)
            if verified_failure:
                report["steps"] = [
                    {
                        "title": "浏览器复现领券超时",
                        "detail": f"版本 {body.revision} 的实际浏览器验收发现发券已入账，页面未核对结果。",
                    },
                    *report["steps"],
                ]
                report["browserEvidence"] = evidence
            studio.strategy, studio.report = strategy, report
            if body.approved and (revised != config or previous != strategy):
                append_version(db, studio, revised, "LangGraph HITL 审批晋升策略")
            return {
                "status": resumed["status"],
                "trace": resumed["trace"],
                **state(db, studio),
                "report": report,
            }

    @app.get("/api/agent/evolve/history")
    def evolve_history():
        ckpt = _ckpt_path()
        with app.state.store.transaction(write=False) as db:
            rows = (
                db.query(Version)
                .order_by(Version.revision.desc())
                .limit(12)
                .all()
            )
            versions = [
                {
                    "revision": r.revision,
                    "note": r.note,
                    "recoverTimeout": bool((r.config or {}).get("recoverTimeout")),
                }
                for r in rows
            ]
        return {
            "ckpt_exists": ckpt.exists(),
            "ckpt_size_bytes": ckpt.stat().st_size if ckpt.exists() else 0,
            "versions": versions,
        }

    @app.get("/rsi", include_in_schema=False)
    def rsi_studio():
        page = Path(__file__).with_name("rsi_studio.html")
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    def coupon(preview, identity, browser, submit, audit_cookie=""):
        with app.state.store.transaction(write=submit) as db:
            studio = studio_row(db, lock=submit)
            revision = studio.revision if preview else studio.published
            if revision is None:
                raise HTTPException(404, "此活动尚未发布")
            scope = f"preview:{revision}" if preview else "live"
            if preview and re.fullmatch(r"[a-f0-9]{32}", audit_cookie):
                scope = f"audit:{revision}:{audit_cookie}"
            config = db.get(Version, revision).config
            receipt = db.get(Receipt, (scope, identity, browser))
            remaining = config["stock"] - claimed_count(db, scope)
            if not submit or receipt:
                return {"claimed": receipt is not None, "remaining": remaining}
            if identity == "guest":
                raise HTTPException(401, "请先登录，再领取优惠券")
            if config["membersOnly"] and identity != "member":
                raise HTTPException(403, "本券仅限会员领取")
            if "coupon" not in config["blocks"]:
                raise HTTPException(409, "当前活动未开放领取")
            if config["startsAt"]:
                start = datetime.fromisoformat(config["startsAt"].replace("Z", "+00:00"))
                if datetime.now(timezone.utc) < start:
                    raise HTTPException(409, "活动尚未开始")
            if remaining <= 0:
                raise HTTPException(409, "优惠券已领完")
            db.add(Receipt(scope=scope, identity=identity, session=browser))
            return {"claimed": True, "remaining": remaining - 1}

    @app.get("/api/claim")
    def claim_status(identity: Identity, session: SessionToken):
        return coupon(False, identity, session, False)

    @app.post("/api/claim")
    def claim(body: Claim):
        return coupon(False, body.identity, body.session, True)

    @app.get("/api/preview/claim")
    def preview_status(identity: Identity, session: SessionToken, request: Request):
        return coupon(True, identity, session, False, request.cookies.get("studio_audit", ""))

    @app.post("/api/preview/claim")
    def preview_claim(body: Claim, request: Request):
        return coupon(True, body.identity, body.session, True, request.cookies.get("studio_audit", ""))

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        file = (dist / path).resolve()
        if not file.is_relative_to(dist):
            raise HTTPException(404)
        if file.is_file():
            return FileResponse(file)
        if path.startswith("assets/") or Path(path).suffix:
            raise HTTPException(404)
        index = dist / "index.html"
        if not index.is_file():
            raise HTTPException(503, "前端尚未构建，请在 web 目录运行 npm run build")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
