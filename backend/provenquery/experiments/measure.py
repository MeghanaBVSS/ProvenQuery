"""Timed runs. Durations are the server's own Execution Time, so client and network cost never enter."""

import statistics
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg

from provenquery.domain.models import Budget, Measurement, Plan, Series
from provenquery.errors import ExperimentTimeout
from provenquery.experiments import stats
from provenquery.experiments.sandbox import Conn
from provenquery.inspection.plan import parse_explain
from provenquery.sqlanalysis.text import clean


@dataclass
class Run:
    ms: float
    planning_ms: float
    hit: int
    read: int
    temp: int
    rows: int


def _explain(conn: Conn, sql: str, timing: bool) -> Any:
    # binary=True selects the extended protocol, which refuses multiple statements at the server.
    opts = f"ANALYZE, BUFFERS, TIMING {'ON' if timing else 'OFF'}, FORMAT JSON"
    try:
        row = conn.execute(f"EXPLAIN ({opts}) {clean(sql)}", binary=True).fetchone()  # type: ignore[arg-type]
    except psycopg.errors.QueryCanceled as e:
        raise ExperimentTimeout("The query was cancelled or exceeded its statement timeout") from e
    assert row is not None
    return row[0]


def explain_plan(conn: Conn, sql: str) -> Plan:
    """One run with per-node timing. Used for the plan tree only, never for the reported durations."""
    return parse_explain(_explain(conn, sql, timing=True))


def run_once(conn: Conn, sql: str) -> Run:
    d = _explain(conn, sql, timing=False)[0]
    p = d["Plan"]
    return Run(d["Execution Time"], d.get("Planning Time", 0), p.get("Shared Hit Blocks", 0), p.get("Shared Read Blocks", 0),
               p.get("Temp Read Blocks", 0) + p.get("Temp Written Blocks", 0), int(p["Actual Rows"] * p["Actual Loops"]))  # fmt: skip


def summarise(runs: list[Run]) -> Series:
    ms = [r.ms for r in runs]
    p95 = stats.p95(ms)
    return Series(
        runs_ms=[round(m, 3) for m in ms], median_ms=round(statistics.median(ms), 3), p95_ms=round(p95, 3) if p95 is not None else None,
        mean_ms=round(statistics.fmean(ms), 3), min_ms=round(min(ms), 3), max_ms=round(max(ms), 3), stdev_ms=round(statistics.stdev(ms), 3) if len(ms) > 1 else 0,
        planning_median_ms=round(statistics.median(r.planning_ms for r in runs), 3), hit_blocks=int(statistics.median(r.hit for r in runs)),
        read_blocks=int(statistics.median(r.read for r in runs)), temp_blocks=int(statistics.median(r.temp for r in runs)), rows=runs[-1].rows,
    )  # fmt: skip


def _count(per_round_ms: float, b: Budget) -> int:
    return max(b.min_runs, min(b.max_runs, int(b.measure_seconds * 1000 / max(per_round_ms, 0.01))))


def baseline(conn: Conn, sql: str, b: Budget, check: Callable[[], None]) -> Series:
    est = 0.0
    for _ in range(max(b.warmup_runs, 1)):
        check()
        est = run_once(conn, sql).ms
    runs = []
    for _ in range(_count(est, b)):
        check()
        runs.append(run_once(conn, sql))
    return summarise(runs)


def compare(base_conn: Conn, base_sql: str, cand_conn: Conn, cand_sql: str, b: Budget, check: Callable[[], None],
            on_round: Callable[[int, int, float, float], None] | None = None) -> Measurement:  # fmt: skip
    """Warm both sides up, then alternate A B B A ... so that drift in the host hits both equally."""
    est_b = est_c = 0.0
    for _ in range(max(b.warmup_runs, 1)):
        check()
        est_b = run_once(base_conn, base_sql).ms
        est_c = run_once(cand_conn, cand_sql).ms
    n = _count(est_b + est_c, b)
    base: list[Run] = []
    cand: list[Run] = []
    for i in range(n):
        check()
        if i % 2 == 0:
            base.append(run_once(base_conn, base_sql))
            cand.append(run_once(cand_conn, cand_sql))
        else:
            cand.append(run_once(cand_conn, cand_sql))
            base.append(run_once(base_conn, base_sql))
        if on_round:
            on_round(i + 1, n, base[-1].ms, cand[-1].ms)
    bs, cs = summarise(base), summarise(cand)
    lo, hi = stats.bootstrap_ratio([r.ms for r in base], [r.ms for r in cand])
    notes = [] if n >= stats.P95_MIN_SAMPLES else [f"p95 omitted: {n} runs, {stats.P95_MIN_SAMPLES} needed"]
    return Measurement(baseline=bs, candidate=cs, speedup=round(bs.median_ms / max(cs.median_ms, 0.001), 3), ci_low=round(lo, 3), ci_high=round(hi, 3),
                       p_value=round(stats.mann_whitney_p(bs.runs_ms, cs.runs_ms), 6), warmups=max(b.warmup_runs, 1), notes=notes)  # fmt: skip
