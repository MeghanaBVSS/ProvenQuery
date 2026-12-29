"""Celery application and jobs.

One worker process with concurrency 1 runs everything that is measured. Tasks are acknowledged late, so a job
whose worker dies is delivered again and continues from its LangGraph checkpoint.
"""

from typing import Any

import structlog
from celery import Celery
from celery.signals import worker_ready
from sqlalchemy import select

from provenquery import events, logs, services
from provenquery.config import env
from provenquery.db.models import BenchmarkRun, Investigation
from provenquery.db.session import session
from provenquery.errors import ProvenQueryError
from provenquery.experiments import sandbox

log = structlog.get_logger(__name__)
app = Celery("provenquery", broker=env().redis_url)
app.conf.update(
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1, worker_concurrency=1, task_ignore_result=True, task_default_queue="experiments",
    broker_transport_options={"visibility_timeout": 6 * 3600}, broker_connection_retry_on_startup=True, worker_hijack_root_logger=False, task_track_started=False,
)  # fmt: skip


@worker_ready.connect
def _recover(**_: Any) -> None:
    logs.configure()
    try:
        sandbox.sweep_orphans()
        with session() as s:
            stuck = list(s.scalars(select(Investigation.id).where(Investigation.status.in_(["running", "cancelling"]), Investigation.source == "user")))
            runs = list(s.scalars(select(BenchmarkRun.id).where(BenchmarkRun.status == "running")))
        for iid in stuck:
            investigate.delay(iid)
        for rid in runs:
            benchmark.delay(rid)
        log.info("worker_ready", resumed=stuck + runs)
    except Exception:
        log.exception("recovery_failed")


@app.task(name="investigate")
def investigate(iid: str) -> str:
    from provenquery.agents import runner

    return runner.run(iid)


@app.task(name="race")
def race(race_id: str) -> None:
    from provenquery.experiments import race as mod

    mod.run(race_id)


@app.task(name="workload")
def workload(candidate_id: str, stream: str) -> None:
    from provenquery.experiments import workload as mod

    mod.run(candidate_id, stream)


@app.task(name="benchmark")
def benchmark(run_id: str) -> None:
    from provenquery.benchmark import runner

    runner.run(run_id)


@app.task(name="snapshot", autoretry_for=(ConnectionError,), max_retries=2, retry_backoff=True)
def snapshot(connection_id: str, dataset_size: str | None = None) -> None:
    stream = f"snap-{connection_id}"
    try:
        if dataset_size:
            from provenquery.benchmark.dataset import build

            events.emit(stream, "system", "status", f"Generating the {dataset_size} dataset")
            build(env().source_owner_dsn, dataset_size)
        info = services.refresh_snapshot(connection_id)
        events.emit(stream, "system", "finish", "Snapshot ready", f"{info['bytes'] / 1048576:.0f} MB in {info['seconds']} s")
    except ProvenQueryError as e:
        events.emit(stream, "system", "error", "Snapshot failed", e.message)
