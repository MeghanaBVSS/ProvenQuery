"""Runs one investigation from start, or from its last checkpoint after a crash."""

import time

import psycopg
import structlog

from querypilot import events
from querypilot.agents.graph import compiled
from querypilot.config import env
from querypilot.db.models import Investigation
from querypilot.db.session import session
from querypilot.domain.models import Status
from querypilot.errors import Cancelled, QueryPilotError
from querypilot.experiments import sandbox
from querypilot.services import now

log = structlog.get_logger(__name__)


def run(iid: str) -> str:
    structlog.contextvars.bind_contextvars(investigation=iid)
    # Held for the whole run and released by the server if this process dies, so a redelivered task cannot run twice.
    with psycopg.connect(env().app_dsn, autocommit=True) as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (iid,)).fetchone()[0]:  # type: ignore[index]
            log.info("already_running")
            return "skipped"
        try:
            return _run(iid)
        finally:
            sandbox.cleanup(iid)
            structlog.contextvars.unbind_contextvars("investigation")


def _finish(iid: str, status: Status, error: dict[str, object] | None = None) -> str:
    with session() as s:
        inv = s.get_one(Investigation, iid)
        inv.status, inv.finished_at, inv.error = status, now(), error
        if status == Status.completed:
            inv.stage = "done"
    return str(status)


def _run(iid: str) -> str:
    with session() as s:
        inv = s.get(Investigation, iid)
        if inv is None or inv.status in (Status.completed, Status.cancelled, Status.failed):
            return "skipped"
        inv.status = Status.running
        inv.started_at = inv.started_at or now()
        initial = {"investigation_id": iid, "connection_id": inv.connection_id, "template": sandbox.template_name(inv.connection_id), "sql": inv.sql, "mode": inv.mode, "config": inv.config, "tested": [], "round": 0}
    started = time.perf_counter()
    try:
        with compiled() as graph:
            cfg = {"configurable": {"thread_id": iid}, "recursion_limit": 200}
            resuming = bool(graph.get_state(cfg).next)
            events.emit(iid, "system", "status", "Resumed from the last checkpoint" if resuming else "Investigation started", f"{inv.mode} mode")
            graph.invoke(None if resuming else initial, cfg)
        events.emit(iid, "system", "status", "Investigation completed", f"{time.perf_counter() - started:.1f} s")
        return _finish(iid, Status.completed)
    except Exception as e:
        # A cancelled statement can surface as any database error, so the request itself decides what this was.
        if isinstance(e, Cancelled) or events.cancel_requested(iid):
            events.clear_cancel(iid)
            events.emit(iid, "system", "status", "Investigation cancelled")
            return _finish(iid, Status.cancelled)
        return _failed(iid, e)


def _failed(iid: str, e: Exception) -> str:
    if isinstance(e, QueryPilotError):
        events.emit(iid, "system", "error", "Investigation failed", e.message)
        return _finish(iid, Status.failed, {"code": e.code, "message": e.message})
    log.exception("investigation_crashed")
    message = str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__
    events.emit(iid, "system", "error", "Investigation failed", message)
    return _finish(iid, Status.failed, {"code": "internal_error", "message": message})
