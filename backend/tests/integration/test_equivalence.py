"""Result comparison and probes on real tables."""

from typing import Any

import pytest

from provenquery.inspection.catalog import Catalog
from provenquery.safety.equivalence import compare
from provenquery.safety.probes import Prober


@pytest.fixture
def t(clone: Any) -> Any:
    clone.execute("CREATE TABLE t (a int, b text, f float8, j json)")
    clone.execute("INSERT INTO t VALUES (1,'x',0.1,'{}'), (1,'x',0.1,'{}'), (2,NULL,0.2,'{}'), (NULL,'y',0.3,'{}'), (3,'z',0.4,'{}')")
    return clone


@pytest.mark.parametrize("a,b,verdict", [
    ("SELECT a, b FROM t", "SELECT a, b FROM t WHERE true", "equivalent"),
    ("SELECT a, b FROM t", "SELECT DISTINCT a, b FROM t", "different"),  # one duplicate lost
    ("SELECT DISTINCT a, b FROM t", "SELECT a, b FROM t", "different"),  # one duplicate gained
    ("SELECT a FROM t WHERE a <> 2 OR a IS NULL", "SELECT a FROM t WHERE a <> 2", "different"),  # the NULL row
    ("SELECT b FROM t WHERE a IS NULL", "SELECT b FROM t WHERE a = NULL", "different"),
    ("SELECT a FROM t ORDER BY a", "SELECT a FROM t ORDER BY a DESC", "different"),
    ("SELECT a FROM t", "SELECT a FROM t ORDER BY a DESC", "equivalent"),  # no order was promised
    ("SELECT a, b FROM t ORDER BY a LIMIT 2", "SELECT a, b FROM t ORDER BY a DESC LIMIT 2", "different"),
    ("SELECT a FROM t", "SELECT a::bigint FROM t", "different"),
    ("SELECT a FROM t", "SELECT a AS other FROM t", "different"),
    ("SELECT a, b FROM t", "SELECT a FROM t", "different"),
    ("SELECT j FROM t", "SELECT j FROM t WHERE true", "equivalent"),  # json has no equality operator
    ("SELECT sum(f) FROM t", "SELECT sum(f) FROM (SELECT f FROM t ORDER BY f DESC) x", "equivalent"),  # float addition order
    ("SELECT a FROM t WHERE random() < 2", "SELECT a FROM t", "unverifiable"),
    ("SELECT a FROM t WHERE a > 100", "SELECT a FROM t WHERE a > 200", "equivalent"),  # empty on both sides
])  # fmt: skip
def test_verdicts(t: Any, a: str, b: str, verdict: str) -> None:
    out = compare(t, a, b)
    assert out.verdict == verdict, out


def test_counterexample_rows_are_kept(t: Any) -> None:
    out = compare(t, "SELECT a, b FROM t", "SELECT DISTINCT a, b FROM t")
    assert (out.missing_rows, out.extra_rows, out.missing_sample) == (1, 0, [[1, "x"]])


def test_ties_are_not_mistaken_for_differences(clone: Any) -> None:
    clone.execute("CREATE TABLE s (k int, v int)")
    clone.execute("INSERT INTO s SELECT 1, g FROM generate_series(1, 20) g")
    out = compare(clone, "SELECT k, v FROM s ORDER BY k LIMIT 5", "SELECT k, v FROM (SELECT * FROM s ORDER BY v DESC) x ORDER BY k LIMIT 5")
    assert out.verdict == "equivalent" and out.ordering == "ties_only"
    wrong = compare(clone, "SELECT k, v FROM s ORDER BY k LIMIT 5", "SELECT k, v + 100 AS v FROM s ORDER BY k LIMIT 5")
    assert wrong.verdict == "different"  # rows that were never in the result


@pytest.mark.parametrize("name,original,candidate", [
    ("customers without orders", "SELECT c.id, (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) AS n FROM customers c", "SELECT c.id, x.n FROM customers c JOIN (SELECT customer_id, count(*) AS n FROM orders GROUP BY 1) x ON x.customer_id = c.id"),
    ("NULL status", "SELECT id FROM customers WHERE marketing_opt_in IS NOT TRUE", "SELECT id FROM customers WHERE marketing_opt_in = false"),
    ("boundary", "SELECT id FROM orders WHERE total_amount >= 500", "SELECT id FROM orders WHERE total_amount > 500"),
])  # fmt: skip
def test_probes_find_what_the_current_data_hides(clone: Any, catalog: Catalog, name: str, original: str, candidate: str) -> None:
    # Remove every row that would give the difference away.
    clone.execute("DELETE FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id) AND NOT EXISTS (SELECT 1 FROM activity_logs l WHERE l.customer_id = c.id)")
    clone.execute("DELETE FROM activity_logs WHERE customer_id IN (SELECT id FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id))")
    clone.execute("DELETE FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id)")
    clone.execute("UPDATE customers SET marketing_opt_in = false WHERE marketing_opt_in IS NULL")
    clone.execute("UPDATE orders SET total_amount = 501 WHERE total_amount = 500")
    assert compare(clone, original, candidate).verdict == "equivalent", name
    failed = [p for p in Prober(clone, catalog, original, candidate, lambda: None).run() if not p.passed]
    assert failed and all(p.error is None for p in failed), name


def test_probes_leave_no_trace(clone: Any, catalog: Catalog) -> None:
    q = "SELECT count(*), sum(total_amount), count(coupon_code) FROM orders"
    before = clone.execute(q).fetchone()
    sql = "SELECT id FROM orders WHERE coupon_code = 'SPRING10'"
    results = Prober(clone, catalog, sql, sql + " AND true", lambda: None).run()
    assert results and all(p.passed for p in results)
    assert clone.execute(q).fetchone() == before
