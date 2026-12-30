"""Command line: provenquery migrate | seed | snapshot | bench | worker | api"""

import argparse
import json
from importlib.metadata import version
import sys
from pathlib import Path

from provenquery import logs


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    from provenquery.services import ensure_demo_connection

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "db" / "migrations"))
    command.upgrade(cfg, "head")
    ensure_demo_connection()


def main() -> None:
    p = argparse.ArgumentParser(prog="provenquery")
    p.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('provenquery')}",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="create or upgrade the metadata schema")
    seed = sub.add_parser("seed", help="generate the demo dataset and snapshot it")
    seed.add_argument("--size", choices=["small", "medium", "large"], default="medium")
    seed.add_argument("--if-empty", action="store_true", help="do nothing when a snapshot already exists")
    sub.add_parser("fingerprint", help="checksum of the demo dataset")
    bench = sub.add_parser("bench", help="run the benchmark suite in this process")
    bench.add_argument("--keys", nargs="*")
    bench.add_argument("--no-naive", action="store_true")
    bench.add_argument("--measure-seconds", type=float, default=2.5)
    bench.add_argument("--report", type=Path)
    sub.add_parser("worker")
    api = sub.add_parser("api")
    api.add_argument("--port", type=int, default=8000)
    api.add_argument("--host", default="127.0.0.1")
    a = p.parse_args()
    logs.configure()
    if a.cmd == "migrate":
        migrate()
    elif a.cmd == "seed":
        from provenquery import services
        from provenquery.benchmark import dataset
        from provenquery.config import env

        services.ensure_demo_connection()
        if a.if_empty and services.get_connection("demo").snapshot_status == "ready":
            return
        print(json.dumps(dataset.build(env().source_owner_dsn, a.size)))
        print(json.dumps(services.refresh_snapshot("demo")))
    elif a.cmd == "fingerprint":
        from provenquery.benchmark import dataset
        from provenquery.config import env

        print(dataset.fingerprint(env().source_dsn))
    elif a.cmd == "bench":
        from provenquery import settings_store
        from provenquery.benchmark import report, runner
        from provenquery.db.models import BenchmarkRun
        from provenquery.db.session import session

        prefs = settings_store.load()
        budget = prefs.budget.model_copy(update={"measure_seconds": a.measure_seconds})
        with session() as s:
            run = BenchmarkRun(mode=prefs.mode, config={"run": {"thresholds": prefs.thresholds.model_dump(), "budget": budget.model_dump()}, "keys": a.keys, "naive": not a.no_naive, "connection_id": "demo"})
            s.add(run)
        runner.run(run.id)
        text = report.markdown(run.id)
        if a.report:
            a.report.write_text(text)
        print(text)
    elif a.cmd == "worker":
        from provenquery.tasks.app import app

        app.worker_main(["worker", "--loglevel=WARNING", "--concurrency=1", "--without-gossip", "--without-mingle"])
    elif a.cmd == "api":
        import uvicorn

        uvicorn.run("provenquery.api.main:app", host=a.host, port=a.port, log_level="warning")
    sys.exit(0)
