"""Workload impact: does an index that helps one query hurt the others?"""

from typing import Any

import structlog
from sqlalchemy import select

from provenquery import events, services
from provenquery.agents.nodes import new_indexes
from provenquery.benchmark.queries import QUERIES
from provenquery.db.models import Candidate, Investigation
from provenquery.db.session import session
from provenquery.domain.models import Budget
from provenquery.errors import ProvenQueryError
from provenquery.experiments import measure, sandbox, writes
from provenquery.experiments.writes import key_column
from provenquery.inspection.catalog import Catalog, load
from provenquery.sqlanalysis.text import base_tables, fingerprint
from provenquery.sqlanalysis.validator import validate_select

log = structlog.get_logger(__name__)
BUDGET = Budget(warmup_runs=2, min_runs=7, max_runs=15, measure_seconds=1.5)
NOISE_PCT = 10.0


def representative(cat: Catalog, tables: list[str], inv: Investigation) -> list[tuple[str, str]]:
    """(label, sql): point lookups and counts for each table, plus other known queries that read it."""
    out: list[tuple[str, str]] = []
    for t in tables:
        if key := key_column(cat.tables[t]):
            out.append((f"{t} by primary key", f'SELECT * FROM "{t}" WHERE "{key}" = (SELECT max("{key}") / 2 FROM "{t}")'))
        out.append((f"count of {t}", f'SELECT count(*) FROM "{t}"'))
    with session() as s:
        known = [(i.title, i.sql) for i in s.scalars(select(Investigation).where(Investigation.connection_id == inv.connection_id).order_by(Investigation.created_at.desc()).limit(200))]
    if inv.connection_id == services.DEMO_ID:
        known += [(q.title, q.sql) for q in QUERIES]
    seen = {inv.fingerprint}
    for title, sql in known:
        fp = fingerprint(sql)
        if fp not in seen and set(base_tables(validate_select(sql))) & set(tables):
            seen.add(fp)
            out.append((title, sql))
        if len(out) >= 10:
            break
    return out


def run(candidate_id: str, stream: str) -> None:
    with session() as s:
        cand = s.get_one(Candidate, candidate_id)
        inv = s.get_one(Investigation, cand.investigation_id)
    template = sandbox.template_name(inv.connection_id)
    a, b = f"{sandbox.PREFIX}{stream}_a", f"{sandbox.PREFIX}{stream}_b"

    def save(value: dict[str, Any]) -> None:
        with session() as s:
            s.get_one(Candidate, candidate_id).workload = value

    try:
        added = new_indexes(cand)
        with sandbox.measuring():
            sandbox.clone(template, a)
            sandbox.clone(template, b)
            with sandbox.connect(a, stream, 30) as before, sandbox.connect(b, stream, 300, read_only=False) as after:
                cat = load(before)
                for d in cand.ddl:
                    after.execute(d)
                queries = representative(cat, list(added), inv)
                reads = []
                for i, (label, sql) in enumerate(queries):
                    events.tick(stream, step=i + 1, of=len(queries) + 1, label=label)
                    try:
                        m = measure.compare(before, sql, after, sql, BUDGET, lambda: None)
                    except ProvenQueryError:
                        continue
                    change = round(100 * (m.candidate.median_ms / max(m.baseline.median_ms, 0.001) - 1), 1)
                    real = m.p_value < 0.05 and abs(change) > NOISE_PCT and abs(m.candidate.median_ms - m.baseline.median_ms) > 0.05
                    reads.append({"label": label, "sql": sql, "before_ms": m.baseline.median_ms, "after_ms": m.candidate.median_ms, "change_pct": change, "verdict": "unchanged" if not real else "faster" if change < 0 else "slower"})
                events.tick(stream, step=len(queries) + 1, of=len(queries) + 1, label="INSERT, UPDATE and DELETE")
                impact = writes.impact(after, cat, added, lambda: None)
                stored = writes.storage(after, added, 0)
        save({"status": "completed", "reads": reads, "writes": impact.model_dump(mode="json"), "storage": stored.model_dump(mode="json"), "noise_pct": NOISE_PCT})
        events.emit(stream, "workload", "finish", "Workload measured")
    except Exception as e:
        log.exception("workload_failed")
        save({"status": "failed", "error": str(e).splitlines()[0][:300]})
        events.emit(stream, "workload", "error", "Workload measurement failed", str(e).splitlines()[0][:300])
    finally:
        sandbox.cleanup(stream)
