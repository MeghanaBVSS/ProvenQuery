"""HTTP API. Handlers stay thin: they validate input, call a service and shape the response."""

import asyncio
import json
import secrets
import statistics
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from sqlalchemy import func, or_, select, text

from provenquery import events, logs, security, services, settings_store
from provenquery.api import schemas as sc
from provenquery.benchmark import report
from provenquery.benchmark.queries import QUERIES, suite_position
from provenquery.config import env
from provenquery.db.models import (
    BenchmarkResult,
    BenchmarkRun,
    Candidate,
    Connection,
    Event,
    Investigation,
    Memory,
    Race,
)
from provenquery.db.session import session
from provenquery.domain.models import RunConfig
from provenquery.errors import Conflict, NotFound, ProvenQueryError
from provenquery.experiments import sandbox
from provenquery.inspection.catalog import Catalog
from provenquery.memory import store
from provenquery.memory.embedding import embed
from provenquery.sqlanalysis.text import render
from provenquery.sqlanalysis.validator import validate_select
from provenquery.tasks import app as tasks

log = structlog.get_logger(__name__)
INCORRECT = ("incorrect_results", "probe_counterexample", "ordering_changed", "schema_mismatch", "unverifiable", "unsafe_sql")
UNSAFE = (*INCORRECT, "write_regression", "storage_overhead")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logs.configure()
    await asyncio.to_thread(services.ensure_demo_connection)
    yield


app = FastAPI(title="ProvenQuery API", version="1.0.0", lifespan=lifespan, description="Evidence-based PostgreSQL optimization. Errors share one shape: `{error: {code, message, detail}}`.",
              responses={422: {"model": sc.ErrorResponse}, 404: {"model": sc.ErrorResponse}, 409: {"model": sc.ErrorResponse}})  # fmt: skip


def _error(status: int, code: str, message: str, detail: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "detail": detail or {}}}, status_code=status)


@app.exception_handler(ProvenQueryError)
async def _handled(_: Request, e: Exception) -> JSONResponse:
    assert isinstance(e, ProvenQueryError)
    return _error(e.status, e.code, e.message, {k: str(v) for k, v in e.detail.items()})


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, e: Exception) -> JSONResponse:
    assert isinstance(e, RequestValidationError)
    first = e.errors()[0]
    return _error(422, "invalid_input", f"{'.'.join(str(x) for x in first['loc'][1:])}: {first['msg']}")


@app.exception_handler(Exception)
async def _crash(_: Request, e: Exception) -> JSONResponse:
    log.error("unhandled", error=repr(e))
    return _error(500, "internal_error", "Something went wrong. The server log has the details")


@app.middleware("http")
async def _auth(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    token = env().api_token
    if token and not request.url.path.startswith("/health"):
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not secrets.compare_digest(given.encode(), token.encode()):
            return _error(401, "unauthorized", "Missing or wrong API token")
    return await call_next(request)


# Health
@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(response: Response) -> dict[str, Any]:
    def probe(fn: Callable[[], Any]) -> str:
        try:
            fn()
            return "ok"
        except Exception as e:
            return f"error: {type(e).__name__}"

    def db() -> None:
        with session() as s:
            s.execute(text("SELECT 1"))

    def box() -> None:
        with sandbox.admin() as c:
            c.execute("SELECT 1")

    checks = {"database": probe(db), "redis": probe(lambda: events.client().ping()), "sandbox": probe(box)}
    ok = all(v == "ok" for v in checks.values())
    workers = tasks.app.control.ping(timeout=0.4) if checks["redis"] == "ok" else []
    # A worker that is busy measuring does not always answer, so its absence is a hint and not a failure.
    response.status_code = 200 if ok else 503
    return {"status": "ok" if ok else "degraded", "checks": checks, "workers": len(workers)}


# Overview
def _summaries(rows: list[Investigation]) -> list[sc.InvestigationSummary]:
    ids = [r.id for r in rows]
    with session() as s:
        counts: dict[str, Counter[str]] = defaultdict(Counter)
        for iid, status, n in s.execute(select(Candidate.investigation_id, Candidate.status, func.count()).where(Candidate.investigation_id.in_(ids)).group_by(Candidate.investigation_id, Candidate.status)):
            counts[iid][status] = n
    out = []
    for r in rows:
        x = sc.InvestigationSummary.model_validate(r)
        rec = r.recommendation or {}
        x.baseline_ms, x.winner, x.speedup = (r.baseline or {}).get("median_ms"), rec.get("headline") if rec.get("winner_id") else None, rec.get("speedup")
        x.candidates, x.rejected = sum(counts[r.id].values()), counts[r.id]["rejected"]
        out.append(x)
    return out


@app.get("/overview", tags=["overview"])
def overview() -> sc.Overview:
    with session() as s:
        invs = list(s.scalars(select(Investigation).order_by(Investigation.created_at.desc())))
        by_reason = {str(k): v for k, v in s.execute(select(Candidate.rejection, func.count()).where(Candidate.rejection.in_(UNSAFE)).group_by(Candidate.rejection))}
        total = s.scalar(select(func.count()).select_from(Candidate)) or 0
        ids = [(i.recommendation or {}).get("winner_id") for i in invs if (i.recommendation or {}).get("winner_id")]
        winners = {c.id: c.measurement for c in s.scalars(select(Candidate).where(Candidate.id.in_(ids)))}
    latest: dict[str, Investigation] = {}  # newest finished version of each query
    for i in invs:
        if i.status == "completed":
            latest.setdefault(i.root_id, i)
    points = []
    for i in latest.values():
        m = winners.get((i.recommendation or {}).get("winner_id") or "")
        if m:
            points.append(sc.LatencyPoint(at=i.finished_at or i.created_at, title=i.title, investigation_id=i.id, baseline_ms=m["baseline"]["median_ms"], optimized_ms=m["candidate"]["median_ms"]))
    points.sort(key=lambda p: p.at)
    bottlenecks: Counter[str] = Counter()
    for i in latest.values():
        bottlenecks.update({f["code"] for f in i.findings or [] if f["severity"] != "low"})
    return sc.Overview(
        analyzed=len(latest), improved=len(points), median_speedup=round(statistics.median(p.baseline_ms / max(p.optimized_ms, 0.001) for p in points), 2) if points else None,
        saved_ms_per_run=round(sum(p.baseline_ms - p.optimized_ms for p in points), 1), prevented=sum(by_reason.values()), prevented_by_reason=by_reason,
        active=sum(i.status in ("queued", "running", "cancelling") for i in invs), candidates=total, recent=_summaries(invs[:12]), latency=points[-60:],
        bottlenecks=[{"code": k, "queries": v} for k, v in bottlenecks.most_common(8)],
    )  # fmt: skip


# Connections
@app.get("/connections", tags=["connections"])
def connections() -> list[sc.ConnectionOut]:
    with session() as s:
        return [sc.ConnectionOut.model_validate(c) for c in s.scalars(select(Connection).order_by(Connection.created_at))]


@app.post("/connections", tags=["connections"], status_code=201)
def add_connection(body: sc.ConnectionIn) -> sc.ConnectionOut:
    c = Connection(**body.model_dump(exclude={"password"}), password_enc=security.encrypt(body.password) if body.password else None, is_demo=False)
    services.check_source(c)
    with session() as s:
        if s.scalar(select(Connection.id).where(Connection.name == body.name)):
            raise Conflict("A connection with this name already exists")
        s.add(c)
    return sc.ConnectionOut.model_validate(services.get_connection(c.id))


@app.post("/connections/test", tags=["connections"])
def test_new(body: sc.ConnectionIn) -> sc.ConnectionTest:
    c = Connection(**body.model_dump(exclude={"password"}), password_enc=security.encrypt(body.password) if body.password else None, is_demo=False)
    return sc.ConnectionTest(**services.check_source(c))


@app.post("/connections/{cid}/test", tags=["connections"])
def test_existing(cid: str) -> sc.ConnectionTest:
    return sc.ConnectionTest(**services.check_source(services.get_connection(cid)))


@app.delete("/connections/{cid}", tags=["connections"], status_code=204)
def delete_connection(cid: str) -> None:
    c = services.get_connection(cid)
    if c.is_demo:
        raise Conflict("The demo connection cannot be removed")
    with session() as s:
        if s.scalar(select(func.count()).select_from(Investigation).where(Investigation.connection_id == cid, Investigation.status.in_(["queued", "running", "cancelling"]))):
            raise Conflict("Cancel the running investigations on this connection first")
        s.delete(s.get_one(Connection, cid))
    sandbox.cleanup(f"scratch_{cid}")
    sandbox.drop(sandbox.template_name(cid))


@app.post("/connections/{cid}/snapshot", tags=["connections"], status_code=202)
def snapshot(cid: str) -> sc.Accepted:
    services.get_connection(cid)
    with session() as s:
        s.get_one(Connection, cid).snapshot_status = "running"
    tasks.snapshot.delay(cid)
    return sc.Accepted(id=f"snap-{cid}")


@app.post("/connections/demo/dataset", tags=["connections"], status_code=202)
def dataset(body: sc.DatasetIn) -> sc.Accepted:
    if env().environment == "production":
        raise Conflict("Dataset generation is disabled in production")
    with session() as s:
        s.get_one(Connection, services.DEMO_ID).snapshot_status = "running"
    tasks.snapshot.delay(services.DEMO_ID, body.size)
    return sc.Accepted(id=f"snap-{services.DEMO_ID}")


@app.get("/connections/{cid}/schema", tags=["connections"])
def schema(cid: str) -> Catalog:
    return services.schema(cid)


@app.get("/samples", tags=["queries"])
def samples() -> list[sc.SampleOut]:
    return [sc.SampleOut(**vars(q)) for q in QUERIES]


@app.post("/analyze", tags=["queries"])
def analyze(body: sc.QueryIn) -> sc.PreviewOut:
    return sc.PreviewOut(**services.preview(body.connection_id, body.sql))


# Investigations
@app.post("/investigations", tags=["investigations"], status_code=202)
def start(body: sc.InvestigationIn) -> sc.InvestigationSummary:
    prefs = settings_store.load()
    cfg = RunConfig(thresholds=body.thresholds or prefs.thresholds, budget=body.budget or prefs.budget)
    inv = services.create_investigation(body.connection_id, body.sql, mode=body.mode, config=cfg, parent_id=body.parent_id, title=body.title or next((q.title for q in QUERIES if q.sql == body.sql.strip()), None))
    task = tasks.investigate.delay(inv.id)
    with session() as s:
        s.get_one(Investigation, inv.id).task_id = task.id
    return _summaries([inv])[0]


@app.get("/investigations", tags=["investigations"])
def list_investigations(status: str | None = None, source: str | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0) -> list[sc.InvestigationSummary]:
    stmt = select(Investigation).order_by(Investigation.created_at.desc()).limit(limit).offset(offset)
    if status:
        stmt = stmt.where(Investigation.status == status)
    if source:
        stmt = stmt.where(Investigation.source == source)
    with session() as s:
        rows = list(s.scalars(stmt))
    return _summaries(rows)


def _load(iid: str) -> Investigation:
    with session() as s:
        inv = s.get(Investigation, iid)
    if inv is None:
        raise NotFound("Unknown investigation")
    return inv


@app.get("/investigations/{iid}", tags=["investigations"])
def get_investigation(iid: str) -> sc.InvestigationOut:
    inv = _load(iid)
    with session() as s:
        items = [_candidate(c) for c in s.scalars(select(Candidate).where(Candidate.investigation_id == iid).order_by(Candidate.ordinal))]
    base = _summaries([inv])[0]
    out = sc.InvestigationOut.model_validate({**{k: getattr(inv, k) for k in ("config", "baseline", "plan", "findings", "recommendation", "usage", "decision_note", "decided_at")}, **base.model_dump()})
    out.items, out.formatted_sql = items, render(validate_select(inv.sql))
    return out


def _candidate(c: Candidate) -> sc.CandidateOut:
    return sc.CandidateOut.model_validate(c)


@app.post("/investigations/{iid}/cancel", tags=["investigations"])
def cancel(iid: str) -> sc.InvestigationSummary:
    return _summaries([services.cancel_investigation(iid)])[0]


@app.post("/investigations/{iid}/decision", tags=["investigations"])
def decide(iid: str, body: sc.DecisionIn) -> sc.InvestigationSummary:
    with session() as s:
        inv = s.get(Investigation, iid)
        if inv is None:
            raise NotFound("Unknown investigation")
        if inv.status != "completed":
            raise Conflict("Only a completed investigation can be decided")
        inv.decision, inv.decision_note, inv.decided_at = body.decision, body.note, services.now()
    events.emit(iid, "user", "decision", f"Marked as {body.decision}", body.note)
    return _summaries([_load(iid)])[0]


@app.get("/investigations/{iid}/report", tags=["investigations"], response_class=PlainTextResponse)
def investigation_report(iid: str) -> PlainTextResponse:
    return PlainTextResponse(report.investigation_markdown(iid), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="provenquery-{iid}.md"'})


# Live events
@app.get("/streams/{stream}/events", tags=["events"])
def stream_events(stream: str, after: int = 0) -> list[sc.EventOut]:
    with session() as s:
        return [sc.EventOut(**events.as_dict(e)) for e in s.scalars(select(Event).where(Event.stream == stream, Event.id > after).order_by(Event.id).limit(2000))]


@app.get("/streams/{stream}/live", tags=["events"])
async def stream_live(stream: str, request: Request, after: int = 0, last_event_id: Annotated[str | None, Header()] = None) -> StreamingResponse:
    """Server-sent events: first everything stored after `after`, then live. Reconnects resume from Last-Event-ID."""
    seen = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def generate() -> AsyncIterator[str]:
        nonlocal seen
        client = aioredis.Redis.from_url(env().redis_url, decode_responses=True)
        pubsub = client.pubsub()

        async def stored() -> list[str]:
            nonlocal seen
            rows = await asyncio.to_thread(stream_events, stream, seen)
            if rows:
                seen = rows[-1].id
            return [f"id: {r.id}\ndata: {r.model_dump_json()}\n\n" for r in rows]

        try:
            await pubsub.subscribe(f"pq:{stream}")  # subscribe first, so that nothing falls between replay and live
            yield "retry: 2000\n\n"
            for m in await stored():
                yield m
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=10)
                if msg is None:
                    yield ": keep-alive\n\n"
                    for m in await stored():
                        yield m
                elif json.loads(msg["data"]).get("kind") == "tick":
                    yield f"data: {msg['data']}\n\n"
                else:
                    for m in await stored():
                        yield m
        finally:
            await pubsub.aclose()  # type: ignore[no-untyped-call]
            await client.aclose()

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


# Race and workload
@app.post("/investigations/{iid}/race", tags=["race"], status_code=202)
def start_race(iid: str, body: sc.RaceIn) -> sc.RaceOut:
    _, cand = services.winner_of(iid)
    if body.candidate_id and body.candidate_id != cand.id:
        with session() as s:
            other = s.get(Candidate, body.candidate_id)
        if other is None or other.investigation_id != iid or other.status != "accepted":
            raise Conflict("Only accepted candidates of this investigation can race")
        cand = other
    race = Race(investigation_id=iid, candidate_id=cand.id)
    with session() as s:
        s.add(race)
    tasks.race.delay(race.id)
    return get_race(race.id)


@app.get("/races", tags=["race"])
def races(investigation_id: str | None = None) -> list[sc.RaceOut]:
    stmt = select(Race, Investigation.title).join(Investigation, Investigation.id == Race.investigation_id).order_by(Race.created_at.desc()).limit(30)
    if investigation_id:
        stmt = stmt.where(Race.investigation_id == investigation_id)
    with session() as s:
        return [sc.RaceOut.model_validate(r).model_copy(update={"title": t}) for r, t in s.execute(stmt)]


@app.get("/races/{rid}", tags=["race"])
def get_race(rid: str) -> sc.RaceOut:
    with session() as s:
        r = s.get(Race, rid)
        if r is None:
            raise NotFound("Unknown race")
        title = s.scalar(select(Investigation.title).where(Investigation.id == r.investigation_id))
        return sc.RaceOut.model_validate(r).model_copy(update={"title": title})


@app.post("/races/{rid}/cancel", tags=["race"])
def cancel_race(rid: str) -> sc.RaceOut:
    if get_race(rid).status not in ("queued", "running"):
        raise Conflict("The race is over")
    events.request_cancel(rid)
    sandbox.cancel(rid)
    return get_race(rid)


@app.post("/candidates/{cid}/workload", tags=["workload"], status_code=202)
def start_workload(cid: str) -> sc.Accepted:
    with session() as s:
        c = s.get(Candidate, cid)
        if c is None:
            raise NotFound("Unknown candidate")
        if not c.ddl:
            raise Conflict("This candidate adds no index, so it cannot affect other statements")
        if (c.workload or {}).get("status") == "running":
            raise Conflict("This workload is already being measured")
        c.workload = {"status": "running"}
    tasks.workload.delay(cid, f"wl{cid[:14]}")
    return sc.Accepted(id=f"wl{cid[:14]}")


@app.get("/candidates/{cid}", tags=["workload"])
def get_candidate(cid: str) -> sc.CandidateOut:
    with session() as s:
        c = s.get(Candidate, cid)
    if c is None:
        raise NotFound("Unknown candidate")
    return _candidate(c)


# Graveyard, history and memory
@app.get("/graveyard", tags=["graveyard"])
def graveyard(rejection: str | None = None, q: str | None = None, limit: Annotated[int, Query(ge=1, le=300)] = 120) -> list[sc.GraveOut]:
    stmt = select(Candidate, Investigation.title, Investigation.sql).join(Investigation, Investigation.id == Candidate.investigation_id).where(Candidate.status == "rejected").order_by(Candidate.created_at.desc()).limit(limit)
    if rejection:
        stmt = stmt.where(Candidate.rejection == rejection)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Candidate.title.ilike(like), Investigation.title.ilike(like), Candidate.strategy.ilike(like)))
    with session() as s:
        return [sc.GraveOut(**_candidate(c).model_dump(), query_title=t, original_sql=render(validate_select(o))) for c, t, o in s.execute(stmt)]


@app.get("/graveyard/stats", tags=["graveyard"])
def graveyard_stats() -> dict[str, int]:
    with session() as s:
        return {str(k): v for k, v in s.execute(select(Candidate.rejection, func.count()).where(Candidate.status == "rejected").group_by(Candidate.rejection).order_by(func.count().desc()))}


@app.get("/history", tags=["history"])
def history(q: str | None = None) -> list[sc.Lineage]:
    with session() as s:
        rows = list(s.scalars(select(Investigation).order_by(Investigation.created_at.desc()).limit(500)))
    groups: dict[str, list[sc.InvestigationSummary]] = {}
    for x in _summaries(rows):
        groups.setdefault(x.root_id, []).append(x)
    return [sc.Lineage(root_id=k, title=v[0].title, versions=v) for k, v in groups.items() if not q or q.lower() in v[0].title.lower()]


@app.get("/history/{root_id}", tags=["history"])
def lineage(root_id: str) -> list[sc.InvestigationOut]:
    with session() as s:
        ids = list(s.scalars(select(Investigation.id).where(Investigation.root_id == root_id).order_by(Investigation.version.desc()).limit(20)))
    if not ids:
        raise NotFound("Unknown query history")
    return [get_investigation(i) for i in ids]


@app.get("/memory", tags=["memory"])
def memory(outcome: str | None = None, strategy: str | None = None, limit: Annotated[int, Query(ge=1, le=300)] = 100) -> list[sc.MemoryOut]:
    stmt = select(Memory).order_by(Memory.created_at.desc()).limit(limit)
    if outcome:
        stmt = stmt.where(Memory.outcome == outcome)
    if strategy:
        stmt = stmt.where(Memory.strategy == strategy)
    with session() as s:
        return [sc.MemoryOut(**store.as_dict(m)) for m in s.scalars(stmt)]


@app.get("/memory/strategies", tags=["memory"])
def strategies() -> list[sc.StrategyStats]:
    groups: dict[str, list[Memory]] = defaultdict(list)
    with session() as s:
        for m in s.scalars(select(Memory)):
            groups[m.strategy].append(m)
    out = []
    for name, ms in groups.items():
        ok = [m for m in ms if m.outcome == "accepted"]
        top = Counter(m.rejection for m in ms if m.rejection).most_common(1)
        out.append(sc.StrategyStats(strategy=name, tried=len(ms), accepted=len(ok), success_rate=round(len(ok) / len(ms), 3), median_speedup=round(statistics.median(m.speedup for m in ok if m.speedup), 2) if ok else None, top_rejection=top[0][0] if top else None))
    return sorted(out, key=lambda x: (-x.tried, x.strategy))


@app.post("/memory/search", tags=["memory"])
def search_memory(body: sc.QueryIn) -> list[sc.MemoryOut]:
    p = services.preview(body.connection_id, body.sql)
    vec = embed(body.sql, services.schema(body.connection_id), p["plan"], p["findings"])
    return [sc.MemoryOut(**m) for m in store.recall(vec, limit=20, min_similarity=0.3)]


# Benchmarks
@app.post("/benchmarks", tags=["benchmarks"], status_code=202)
def start_benchmark(body: sc.BenchmarkIn) -> sc.BenchmarkOut:
    if unknown := set(body.keys or []) - {q.key for q in QUERIES}:
        raise NotFound(f"Unknown benchmark queries: {', '.join(sorted(unknown))}")
    prefs = settings_store.load()
    with session() as s:
        if s.scalar(select(func.count()).select_from(BenchmarkRun).where(BenchmarkRun.status.in_(["queued", "running"]))):
            raise Conflict("A benchmark is already running")
        run = BenchmarkRun(mode=prefs.mode, total=len(body.keys or QUERIES), config={
            "run": {"thresholds": prefs.thresholds.model_dump(), "budget": prefs.budget.model_copy(update={"measure_seconds": body.measure_seconds}).model_dump()},
            "keys": body.keys, "naive": body.naive, "connection_id": services.DEMO_ID})  # fmt: skip
        s.add(run)
        s.flush()
        s.refresh(run)
    tasks.benchmark.delay(run.id)
    return sc.BenchmarkOut.model_validate(run)


@app.get("/benchmarks", tags=["benchmarks"])
def benchmarks() -> list[sc.BenchmarkOut]:
    with session() as s:
        return [sc.BenchmarkOut.model_validate(r) for r in s.scalars(select(BenchmarkRun).order_by(BenchmarkRun.created_at.desc()).limit(20))]


@app.get("/benchmarks/{rid}", tags=["benchmarks"])
def benchmark(rid: str) -> sc.BenchmarkDetail:
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        if run is None:
            raise NotFound("Unknown benchmark run")
        rows = [sc.BenchmarkResultOut.model_validate(r) for r in sorted(s.scalars(select(BenchmarkResult).where(BenchmarkResult.run_id == rid)), key=lambda r: suite_position(r.query_key))]
    order = {q.key: i for i, q in enumerate(QUERIES)}
    return sc.BenchmarkDetail(**sc.BenchmarkOut.model_validate(run).model_dump(), results=sorted(rows, key=lambda r: order.get(r.query_key, 999)))


@app.post("/benchmarks/{rid}/cancel", tags=["benchmarks"])
def cancel_benchmark(rid: str) -> sc.BenchmarkOut:
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        if run is None:
            raise NotFound("Unknown benchmark run")
        if run.status not in ("queued", "running"):
            raise Conflict(f"The run is already {run.status}")
        events.request_cancel(rid)
        if run.status == "queued":
            run.status, run.finished_at = "cancelled", services.now()
        active = s.scalar(select(Investigation.id).where(Investigation.source == "benchmark", Investigation.status == "running").limit(1))
        s.flush()
        out = sc.BenchmarkOut.model_validate(run)
    if active:
        services.cancel_investigation(active)
    return out


@app.get("/benchmarks/{rid}/report", tags=["benchmarks"], response_class=PlainTextResponse)
def benchmark_report(rid: str) -> PlainTextResponse:
    return PlainTextResponse(report.markdown(rid), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="provenquery-benchmark-{rid}.md"'})


# Settings
@app.get("/settings", tags=["settings"])
def get_settings() -> sc.SettingsOut:
    return sc.SettingsOut(settings=settings_store.load(), keys=settings_store.key_status(), dataset_admin=env().environment != "production")


@app.put("/settings", tags=["settings"])
def put_settings(body: settings_store.Settings) -> sc.SettingsOut:
    settings_store.save(body)
    return get_settings()


@app.put("/settings/llm-key", tags=["settings"])
def put_key(body: sc.KeyIn) -> sc.SettingsOut:
    settings_store.set_key(body.provider, body.key)
    return get_settings()


@app.delete("/settings/llm-key/{provider}", tags=["settings"])
def delete_key(provider: str) -> sc.SettingsOut:
    settings_store.set_key(provider, None)
    return get_settings()
