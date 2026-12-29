"""Runs the whole suite through the real agent workflow and summarises what was measured."""

import os
import platform
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select

from provenquery import events, services
from provenquery.agents import runner
from provenquery.benchmark import naive
from provenquery.benchmark.dataset import SEED
from provenquery.benchmark.queries import QUERIES
from provenquery.db.models import BenchmarkResult, BenchmarkRun, Candidate, Investigation, new_id
from provenquery.db.session import session
from provenquery.domain.models import Mode, RunConfig
from provenquery.experiments import sandbox

log = structlog.get_logger(__name__)
WRONG = ("incorrect_results", "probe_counterexample", "ordering_changed", "schema_mismatch")


def environment(connection_id: str) -> dict[str, Any]:
    cpu = next((line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), platform.processor()) if Path("/proc/cpuinfo").exists() else platform.processor()
    memory = next((round(int(line.split()[1]) / 1048576, 1) for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal")), None) if Path("/proc/meminfo").exists() else None
    cat = services.schema(connection_id)
    with sandbox.admin() as c:
        names = ["server_version", "shared_buffers", "work_mem", "effective_cache_size", "random_page_cost", "max_parallel_workers_per_gather", "jit", "autovacuum"]
        settings = {n: c.execute("SELECT current_setting(%s)", (n,)).fetchone()[0] for n in names}  # type: ignore[index]
    return {"cpu": cpu, "cores": os.cpu_count(), "memory_gb": memory, "os": platform.platform(), "python": platform.python_version(), "postgres": settings, "dataset_bytes": cat.database_bytes,
            "rows": {t: int(x.rows) for t, x in cat.tables.items()}, "seed": SEED, "cache": "warm: every query runs at least twice before it is timed", "schema_fingerprint": cat.fingerprint}  # fmt: skip


def summarise(run_id: str) -> dict[str, Any]:
    with session() as s:
        results = list(s.scalars(select(BenchmarkResult).where(BenchmarkResult.run_id == run_id)))
        ids = [r.investigation_id for r in results if r.investigation_id]
        cands = list(s.scalars(select(Candidate).where(Candidate.investigation_id.in_(ids))))
        invs = list(s.scalars(select(Investigation).where(Investigation.id.in_(ids))))
    eligible = [r for r in results if r.outcome != "failed"]
    improved = [r for r in eligible if r.outcome == "improved"]
    # Queries without an accepted change keep their original form, so they count as exactly 1x.
    all_speedups = [r.speedup if r.outcome == "improved" and r.speedup else 1.0 for r in eligible]
    rejected = Counter(c.rejection for c in cands if c.status == "rejected")
    winners = {(i.recommendation or {}).get("winner_id") for i in invs}
    winner_bytes = sum((c.storage or {}).get("index_bytes", 0) for c in cands if c.id in winners)
    accepted = sum(c.status == "accepted" for c in cands)
    n = Counter((r.naive or {}).get("outcome") for r in results if r.naive)
    naive_speed = [(r.naive or {}).get("speedup") or 1.0 if (r.naive or {}).get("outcome") == "improved" else 1.0 for r in eligible if r.naive]
    usage = [i.usage for i in invs if i.usage]
    return {
        "queries": len(results), "eligible": len(eligible), "failed": len(results) - len(eligible), "improved": len(improved), "unchanged": len(eligible) - len(improved),
        "median_speedup_all": round(statistics.median(all_speedups), 2) if all_speedups else None,
        "median_speedup_improved": round(statistics.median(r.speedup for r in improved if r.speedup), 2) if improved else None,
        "geomean_speedup_all": round(statistics.geometric_mean(all_speedups), 2) if all_speedups else None,
        "candidates": len(cands), "accepted": accepted, "acceptance_rate": round(accepted / len(cands), 3) if cands else 0,
        "rejections": dict(rejected), "correctness_failures": sum(rejected[k] for k in WRONG), "write_regressions": rejected["write_regression"], "storage_rejections": rejected["storage_overhead"],
        "unsafe_or_incorrect": sum(rejected[k] for k in (*WRONG, "unsafe_sql", "unverifiable")), "winner_index_bytes": winner_bytes,
        "seconds": round(sum(r.seconds or 0 for r in results), 1), "input_tokens": sum(u.get("input_tokens", 0) for u in usage), "output_tokens": sum(u.get("output_tokens", 0) for u in usage),
        "cost_usd": round(sum(u.get("cost_usd") or 0 for u in usage), 4),
        "naive": {"source": next(((r.naive or {}).get("source") for r in results if r.naive and (r.naive or {}).get("source")), None), "outcomes": {str(k): v for k, v in n.items()},
                  "median_speedup_all": round(statistics.median(naive_speed), 2) if naive_speed else None, "index_bytes": sum((r.naive or {}).get("index_bytes", 0) for r in results)},
    }  # fmt: skip


def run(run_id: str) -> None:
    with session() as s:
        br = s.get_one(BenchmarkRun, run_id)
        if br.status in ("completed", "cancelled"):
            return
        br.status = "running"
        cfg, mode = RunConfig.model_validate(br.config["run"]), Mode(br.mode)
        keys, with_naive, cid = br.config.get("keys"), br.config.get("naive", True), br.config["connection_id"]
        finished = set(s.scalars(select(BenchmarkResult.query_key).where(BenchmarkResult.run_id == run_id)))
    suite = [q for q in QUERIES if not keys or q.key in keys]
    status, error = "completed", None
    try:
        env = environment(cid)
        with session() as s:
            row = s.get_one(BenchmarkRun, run_id)
            row.environment, row.total = env, len(suite)
        for q in suite:
            if q.key in finished:
                continue
            if events.cancel_requested(run_id):
                status = "cancelled"
                break
            started = time.perf_counter()
            inv = services.create_investigation(cid, q.sql, mode=mode, config=cfg, title=q.title, source="benchmark")
            events.emit(run_id, "benchmark", "query", q.title, investigation_id=inv.id, key=q.key)
            outcome = runner.run(inv.id)
            baseline = services.sandbox.template_name(cid)
            advice = naive.evaluate(baseline, new_id(), inv.sql, cfg.thresholds, cfg.budget, mode == Mode.ai) if with_naive and outcome == "completed" else None
            with session() as s:
                done = s.get_one(Investigation, inv.id)
                win = s.get(Candidate, (done.recommendation or {}).get("winner_id") or "")
                s.add(BenchmarkResult(run_id=run_id, query_key=q.key, title=q.title, category=q.category, trap=q.trap, investigation_id=inv.id,
                                      outcome="failed" if outcome != "completed" else "improved" if win else "unchanged",
                                      # The paired baseline of the winner, so that baseline, optimized and speedup come from the same runs.
                                      baseline_ms=((win.measurement or {}).get("baseline") if win else done.baseline or {}).get("median_ms"),  # type: ignore[union-attr]
                                      optimized_ms=(win.measurement or {})["candidate"]["median_ms"] if win else None, speedup=win.speedup if win else None, strategy=win.strategy if win else None,
                                      naive=advice, seconds=round(time.perf_counter() - started, 1)))  # fmt: skip
                row = s.get_one(BenchmarkRun, run_id)
                row.done += 1
                step = row.done
            summary = summarise(run_id)
            with session() as s:
                s.get_one(BenchmarkRun, run_id).summary = summary
            events.emit(run_id, "benchmark", "result", q.title, f"{win.speedup:.2f}x with {win.strategy}" if win else "No accepted change", done=step, total=len(suite))
    except Exception as e:
        log.exception("benchmark_failed")
        status, error = "failed", str(e).splitlines()[0][:300]
    with session() as s:
        row = s.get_one(BenchmarkRun, run_id)
        row.status, row.error, row.finished_at = status, error, services.now()
    events.emit(run_id, "benchmark", "finish", f"Benchmark {status}", error)
