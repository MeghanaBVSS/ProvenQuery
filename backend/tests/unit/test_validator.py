import pytest

from provenquery.errors import UnsafeSQL
from provenquery.sqlanalysis.text import fingerprint, normalise, render
from provenquery.sqlanalysis.validator import validate_ddl, validate_select


@pytest.mark.parametrize("sql", [
    "SELECT 1", "SELECT * FROM orders WHERE id = 1;", "WITH x AS (SELECT 1 AS a) SELECT a FROM x", "SELECT a FROM t UNION ALL SELECT b FROM u",
    "SELECT count(*) FILTER (WHERE a > 1), row_number() OVER (PARTITION BY b ORDER BY c) FROM t GROUP BY b, c", "SELECT 'DROP TABLE x; DELETE FROM y' AS harmless",
])  # fmt: skip
def test_accepts_reads(sql: str) -> None:
    validate_select(sql)


@pytest.mark.parametrize("sql", [
    "", "   ", "not sql at all (", "DELETE FROM orders", "UPDATE orders SET id = 1", "INSERT INTO t VALUES (1)", "DROP TABLE orders", "TRUNCATE orders", "SELECT 1; DROP TABLE orders",
    "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "SELECT * INTO copy FROM orders", "SELECT * FROM orders FOR UPDATE", "COPY orders TO '/tmp/x'", "COPY orders TO PROGRAM 'sh'",
    "SELECT pg_read_file('/etc/passwd')", "SELECT pg_sleep(100)", "SELECT lo_import('/etc/passwd')", "SELECT dblink('host=evil', 'select 1')", "SELECT set_config('role', 'postgres', false)",
    "SELECT * FROM pg_shadow", "SELECT * FROM pg_catalog.pg_authid", "SELECT * FROM information_schema.tables", "EXPLAIN ANALYZE DELETE FROM orders", "SET ROLE postgres", "DO $$ BEGIN END $$", "CALL p()",
    "SELECT 1 /* */ ; -- x\n SELECT 2", "SELECT 1\x00",
])  # fmt: skip
def test_refuses_everything_else(sql: str) -> None:
    with pytest.raises(UnsafeSQL):
        validate_select(sql)


@pytest.mark.parametrize("ddl", [
    "CREATE INDEX a ON orders (customer_id)", "CREATE INDEX a ON orders (customer_id, created_at DESC) INCLUDE (status) WHERE status = 'x'", "CREATE INDEX a ON customers (LOWER(email))",
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
])  # fmt: skip
def test_accepts_plain_indexes(ddl: str) -> None:
    validate_ddl(ddl, {"orders", "customers"})


@pytest.mark.parametrize("ddl", [
    "DROP INDEX a", "CREATE TABLE t (a int)", "ALTER TABLE orders DROP COLUMN id", "CREATE UNIQUE INDEX a ON orders (id)", "CREATE INDEX CONCURRENTLY a ON orders (id)", "CREATE INDEX a ON unknown (id)",
    "CREATE INDEX a ON pg_catalog.pg_class (oid)", "CREATE INDEX a ON orders (id); DROP TABLE orders", "CREATE EXTENSION dblink", "CREATE EXTENSION IF NOT EXISTS plpython3u", "CREATE INDEX a ON orders (pg_read_file('/x'))",
    "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'select 1'", "GRANT ALL ON orders TO public",
])  # fmt: skip
def test_refuses_other_ddl(ddl: str) -> None:
    with pytest.raises(UnsafeSQL):
        validate_ddl(ddl, {"orders", "customers"})


def test_fingerprint_ignores_literals_and_layout_only() -> None:
    a, b = "select  id from orders where customer_id = 5", "SELECT id\nFROM orders\nWHERE customer_id = 99"
    assert fingerprint(a) == fingerprint(b)
    assert "5" not in normalise(a)
    assert fingerprint(a) != fingerprint("SELECT id FROM orders WHERE coupon = 'x'")
    assert render(validate_select(a)) == render(validate_select("SELECT id FROM orders WHERE customer_id = 5"))
