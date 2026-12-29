"""Integration tests need the environment that scripts/test.sh prepares. They refuse to run anywhere else,
because they create and drop databases."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from provenquery import services
from provenquery.config import env
from provenquery.db.models import Candidate, Investigation
from provenquery.db.session import session
from provenquery.domain.models import Budget, RunConfig, Thresholds
from provenquery.experiments import sandbox
from provenquery.inspection.catalog import Catalog

QUICK = Budget(measure_seconds=1, min_runs=5, max_runs=11, warmup_runs=1)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for i in items:
        if "integration" in str(i.path):
            i.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True, scope="session")
def _guard() -> None:
    if os.environ.get("PQ_ENVIRONMENT") != "test":
        pytest.skip("run scripts/test.sh integration", allow_module_level=False)


@pytest.fixture(scope="session")
def template() -> str:
    return sandbox.template_name(services.DEMO_ID)


@pytest.fixture(scope="session")
def catalog(_guard: None) -> Catalog:
    return services.schema(services.DEMO_ID)


@pytest.fixture
def clone(template: str) -> Iterator[Any]:
    """A writable connection to a disposable copy, dropped afterwards."""
    name = f"{sandbox.PREFIX}pytest_clone"
    sandbox.drop(name)
    sandbox.clone(template, name)
    with sandbox.connect(name, "pytest", 60, read_only=False) as c:
        yield c
    sandbox.drop(name)


@pytest.fixture
def investigate() -> Callable[..., tuple[Investigation, list[Candidate]]]:
    """Run the whole workflow in this process."""

    def go(sql: str, limits: Thresholds | None = None, budget: Budget | None = None, **kw: Any) -> tuple[Investigation, list[Candidate]]:
        from provenquery.agents import runner

        inv = services.create_investigation(services.DEMO_ID, sql, config=RunConfig(thresholds=limits or Thresholds(max_write_regression_pct=1000, max_storage_overhead_pct=1000), budget=budget or QUICK), **kw)
        runner.run(inv.id)
        return load(inv.id)

    return go


def load(iid: str) -> tuple[Investigation, list[Candidate]]:
    with session() as s:
        return s.get_one(Investigation, iid), list(s.query(Candidate).filter_by(investigation_id=iid).order_by(Candidate.ordinal))


def wait_for(check: Callable[[], Any], timeout: float = 60, every: float = 0.1) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := check():
            return value
        time.sleep(every)
    raise AssertionError(f"Timed out after {timeout} s")


def start_worker() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import sys; sys.argv=['provenquery','worker']; from provenquery.cli import main; main()"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.fixture
def worker() -> Iterator[subprocess.Popen[bytes]]:
    p = start_worker()
    yield p
    p.terminate()
    p.wait(20)


assert env  # imported for tests that need the DSNs
