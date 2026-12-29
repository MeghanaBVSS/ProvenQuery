"""Use cases shared by the API, the worker and the command line."""

from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import conninfo
from sqlalchemy import func, select

from provenquery import events, security, settings_store
from provenquery.config import env
from provenquery.db.models import Candidate, Connection, Investigation, new_id
from provenquery.db.session import session
from provenquery.domain.models import Mode, Plan, RunConfig, Status
from provenquery.errors import Conflict, NotFound, SourceError
from provenquery.experiments import measure, sandbox
from provenquery.inspection import catalog
from provenquery.inspection.plan import analyse, parse_explain
from provenquery.sqlanalysis.text import clean, fingerprint
from provenquery.sqlanalysis.validator import validate_select

DEMO_ID = "demo"


def now() -> datetime:
    return datetime.now(UTC)


def dsn_of(c: Connection) -> str:
    if c.is_demo:
        return env().source_dsn
    return conninfo.make_conninfo(host=c.host, port=c.port, dbname=c.dbname, user=c.username, password=security.decrypt(c.password_enc) if c.password_enc else None,
                                  sslmode=c.sslmode, connect_timeout=8, options="-c default_transaction_read_only=on -c statement_timeout=60000 -c lock_timeout=2000", application_name="provenquery")  # fmt: skip


def get_connection(cid: str) -> Connection:
    with session() as s:
        c = s.get(Connection, cid)
    if c is None:
        raise NotFound("Unknown connection")
    return c


def ensure_demo_connection() -> None:
    p = conninfo.conninfo_to_dict(env().source_dsn)
    with session() as s:
        if s.get(Connection, DEMO_ID) is None:
            s.add(Connection(id=DEMO_ID, name="Demo shop", host=str(p.get("host", "")), port=int(p.get("port") or 5432), dbname=str(p.get("dbname", "")), username=str(p.get("user", "")), is_demo=True, sslmode="prefer"))


def check_source(c: Connection) -> dict[str, Any]:
    """Connect and report what the role could do. A role that can write works, but the user should know."""
    try:
        with psycopg.connect(dsn_of(c), connect_timeout=8) as conn:
            row = conn.execute(
                """SELECT current_setting('server_version'), pg_database_size(current_database()), r.rolsuper,
                   EXISTS (SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = 'public' AND t.relkind = 'r'
                           AND has_table_privilege(t.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')),
                   (SELECT count(*) FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = 'public' AND t.relkind IN ('r', 'p'))
                   FROM pg_roles r WHERE r.rolname = current_user"""
            ).fetchone()
    except psycopg.Error as e:
        raise SourceError(f"Connection failed: {str(e).strip().splitlines()[0]}") from e
    assert row is not None
    version, size, superuser, can_write, tables = row
    warnings = []
    if superuser:
        warnings.append("This role is a superuser. Use a role that only has SELECT.")
    elif can_write:
        warnings.append("This role can modify tables. ProvenQuery opens read-only sessions, but a SELECT-only role is safer.")
    if size > env().max_snapshot_mb * 1048576:
        warnings.append(f"The database is larger than the {env().max_snapshot_mb} MB snapshot limit.")
    return {"server_version": version, "bytes": size, "tables": tables, "warnings": warnings}


def refresh_snapshot(cid: str) -> dict[str, Any]:
    c = get_connection(cid)
    with session() as s:
        s.merge(c).snapshot_status = "running"
    try:
        info = sandbox.snapshot(dsn_of(c), cid)
        with sandbox.connect(info["template"], "catalog", 30) as t:
            fp = catalog.load(t).fingerprint
    except Exception as e:
        with session() as s:
            row = s.merge(c)
            row.snapshot_status, row.snapshot_error = "failed", str(e)[:500]
        raise
    with session() as s:
        row = s.get_one(Connection, cid)
        row.snapshot_status, row.snapshot_error, row.snapshot_at, row.snapshot_bytes, row.schema_fingerprint = "ready", None, now(), info["bytes"], fp
    return info


def _scratch(c: Connection) -> str:
    """A long-lived clone for previews, so that nothing ever holds the template open."""
    if c.snapshot_status != "ready":
        raise Conflict("This database has no snapshot yet. Create one under Connections")
    stamp = int(c.snapshot_at.timestamp()) if c.snapshot_at else 0
    name = f"{sandbox.PREFIX}scratch_{c.id[:16]}_{stamp}"
    if not sandbox.exists(name):
        with sandbox.admin() as lock:  # the editor asks for the schema and the plan at once, and only one may create the clone
            lock.execute("SELECT pg_advisory_lock(%s)", (sandbox.SCRATCH_LOCK,))
            if not sandbox.exists(name):
                sandbox.cleanup(f"scratch_{c.id[:16]}")
                sandbox.clone(sandbox.template_name(c.id), name)
    return name


def schema(cid: str) -> catalog.Catalog:
    with sandbox.connect(_scratch(get_connection(cid)), "preview", 30) as c:
        return catalog.load(c)


def preview(cid: str, sql: str, timeout_s: float = 30) -> dict[str, Any]:
    """Plan and findings for the editor. Runs the query only when no experiment is being measured."""
    validate_select(sql)
    name = _scratch(get_connection(cid))
    with sandbox.admin() as lock:
        free = lock.execute("SELECT pg_try_advisory_lock(%s)", (sandbox.MEASURE_LOCK,)).fetchone()[0]  # type: ignore[index]
        with sandbox.connect(name, "preview", timeout_s) as c:
            try:
                if free:
                    measure.run_once(c, sql)
                    plan = measure.explain_plan(c, sql)
                else:
                    plan = parse_explain(c.execute(f"EXPLAIN (FORMAT JSON) {clean(sql)}", binary=True).fetchone()[0])  # type: ignore[arg-type, index]
            except psycopg.Error as e:
                raise SourceError(str(e).strip().splitlines()[0]) from e
    return {"plan": plan, "findings": analyse(plan) if free else [], "executed": bool(free)}


def create_investigation(connection_id: str, sql: str, *, mode: Mode | None = None, config: RunConfig | None = None, parent_id: str | None = None, title: str | None = None, source: str = "user") -> Investigation:
    validate_select(sql)
    c = get_connection(connection_id)
    if c.snapshot_status != "ready":
        raise Conflict("This database has no snapshot yet. Create one under Connections")
    prefs = settings_store.load()
    mode = mode or prefs.mode
    if mode == Mode.ai and not settings_store.get_key(prefs.llm.provider):
        raise Conflict(f"AI mode needs an API key for {prefs.llm.provider}. Add one in Settings or use deterministic mode")
    cfg = config or RunConfig(thresholds=prefs.thresholds, budget=prefs.budget)
    fp = fingerprint(sql)
    with session() as s:
        parent = s.get(Investigation, parent_id) if parent_id else None
        if parent_id and parent is None:
            raise NotFound("Unknown parent investigation")
        if parent is None:  # the same query shape continues its own history
            parent = s.scalars(select(Investigation).where(Investigation.fingerprint == fp, Investigation.connection_id == connection_id).order_by(Investigation.created_at.desc()).limit(1)).first()
        iid = new_id()
        inv = Investigation(id=iid, root_id=parent.root_id if parent else iid, parent_id=parent.id if parent else None, connection_id=connection_id, title=(title or (parent.title if parent else _title(sql)))[:200], sql=clean(sql), fingerprint=fp, source=source, mode=mode, status=Status.queued, config=cfg.model_dump(mode="json"))
        inv.version = (s.scalar(select(func.max(Investigation.version)).where(Investigation.root_id == inv.root_id)) or 0) + 1 if parent else 1
        s.add(inv)
    return inv


def _title(sql: str) -> str:
    tree = validate_select(sql)
    from provenquery.sqlanalysis.text import base_tables

    names = base_tables(tree)
    return f"Query on {', '.join(names[:3])}" if names else "Query"


def cancel_investigation(iid: str) -> Investigation:
    with session() as s:
        inv = s.get(Investigation, iid)
        if inv is None:
            raise NotFound("Unknown investigation")
        if inv.status not in (Status.queued, Status.running):
            raise Conflict(f"The investigation is already {inv.status}")
        events.request_cancel(iid)
        was_queued = inv.status == Status.queued
        inv.status = Status.cancelled if was_queued else Status.cancelling
        if was_queued:
            inv.finished_at = now()
    sandbox.cancel(iid)
    events.emit(iid, "system", "status", "Cancelled before it started" if was_queued else "Cancelling")
    return inv


def winner_of(iid: str) -> tuple[Investigation, Candidate]:
    with session() as s:
        inv = s.get(Investigation, iid)
        if inv is None:
            raise NotFound("Unknown investigation")
        wid = (inv.recommendation or {}).get("winner_id")
        cand = s.get(Candidate, wid) if wid else None
    if cand is None:
        raise Conflict("This investigation has no accepted optimization")
    return inv, cand


def plan_model(raw: dict[str, Any] | None) -> Plan | None:
    return Plan.model_validate(raw) if raw else None
