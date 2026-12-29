"""The boundaries that hold even if every line of SQL checking were wrong."""

import threading
import time
from typing import Any

import psycopg
import pytest

from provenquery import services
from provenquery.benchmark import dataset
from provenquery.config import env
from provenquery.errors import ExperimentTimeout
from provenquery.experiments import measure, sandbox


@pytest.mark.parametrize("stmt", ["CREATE TABLE x (a int)", "DELETE FROM orders", "UPDATE orders SET status = 'x'", "DROP TABLE orders", "CREATE INDEX x ON orders (status)", "TRUNCATE orders"])
def test_source_role_cannot_write_even_when_it_turns_read_only_off(stmt: str) -> None:
    with psycopg.connect(env().source_dsn, autocommit=True) as c:
        c.execute("SET default_transaction_read_only = off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(stmt)


def test_source_role_cannot_reach_the_metadata_database() -> None:
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(env().source_dsn.replace("/shop", "/provenquery"))


@pytest.mark.parametrize("stmt", ["CREATE ROLE evil SUPERUSER", "COPY (SELECT 1) TO PROGRAM 'id'", "COPY (SELECT 1) TO '/tmp/pq-escape'", "SELECT pg_read_file('/etc/passwd')", "ALTER SYSTEM SET fsync = on"])
def test_sandbox_role_has_no_server_privileges(clone: Any, stmt: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        clone.execute(stmt)


def test_changes_stay_in_one_clone(clone: Any, template: str) -> None:
    before = dataset.counts(env().source_dsn)["orders"]
    clone.execute("DELETE FROM activity_logs")
    clone.execute("CREATE INDEX only_here ON orders (status)")
    other = f"{sandbox.PREFIX}pytest_other"
    sandbox.clone(template, other)
    try:
        with sandbox.connect(other, "pytest", 10) as c:
            assert c.execute("SELECT count(*) FROM activity_logs").fetchone()[0] > 0  # type: ignore[index]
            assert c.execute("SELECT to_regclass('only_here')").fetchone()[0] is None  # type: ignore[index]
    finally:
        sandbox.drop(other)
    assert dataset.counts(env().source_dsn)["orders"] == before


def test_measuring_connection_is_read_only_and_single_statement(template: str) -> None:
    name = f"{sandbox.PREFIX}pytest_ro"
    sandbox.clone(template, name)
    try:
        with sandbox.connect(name, "pytest", 5) as c:
            with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
                c.execute("DELETE FROM orders")
            with pytest.raises(psycopg.errors.SyntaxError):  # the extended protocol carries one statement only
                measure.run_once(c, "SELECT 1; DROP TABLE orders")
    finally:
        sandbox.drop(name)


def test_statement_timeout_and_cancellation(template: str) -> None:
    name = f"{sandbox.PREFIX}pytest_slow"
    slow = "SELECT count(*) FROM order_items a, order_items b, order_items c"
    sandbox.clone(template, name)
    try:
        with sandbox.connect(name, "pytest", 1) as c, pytest.raises(ExperimentTimeout):
            measure.run_once(c, slow)
        with sandbox.connect(name, "pytest-cancel", 60) as c:
            threading.Timer(0.5, lambda: sandbox.cancel("pytest-cancel")).start()
            started = time.monotonic()
            with pytest.raises((ExperimentTimeout, psycopg.errors.QueryCanceled)):
                measure.run_once(c, slow)
            assert time.monotonic() - started < 10
    finally:
        sandbox.drop(name)


def test_cleanup_drops_only_the_owner(template: str) -> None:
    mine, theirs = f"{sandbox.PREFIX}aaa_1", f"{sandbox.PREFIX}bbb_1"
    sandbox.clone(template, mine)
    sandbox.clone(template, theirs)
    assert sandbox.cleanup("aaa") == [mine]
    assert sandbox.exists(theirs) and sandbox.exists(template)
    assert theirs in sandbox.cleanup("bbb")


def test_dataset_is_reproducible() -> None:
    first = dataset.fingerprint(env().source_dsn)
    dataset.build(env().source_owner_dsn, "small")
    assert dataset.fingerprint(env().source_dsn) == first == "8cbc360632c08078"


def test_connection_check_reports_what_the_role_can_do() -> None:
    from provenquery.db.models import Connection

    info = services.check_source(services.get_connection(services.DEMO_ID))
    assert info["tables"] == 9 and not info["warnings"]
    owner = Connection(name="o", host="127.0.0.1", port=int(env().source_dsn.split(":")[-1].split("/")[0]), dbname="shop", username="shop_owner", sslmode="prefer", is_demo=False)
    from provenquery import security

    owner.password_enc = security.encrypt("shop_owner_dev")
    assert "can modify" in services.check_source(owner)["warnings"][0]
