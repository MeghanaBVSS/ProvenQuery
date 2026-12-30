"""Each rule: when it fires, when it must not, and whether it claims to be sound."""

import pytest

from provenquery.benchmark.queries import QUERIES
from provenquery.inspection.catalog import Catalog
from provenquery.sqlanalysis.indexes import suggest
from provenquery.sqlanalysis.rewrites import Rewrite, propose
from provenquery.sqlanalysis.validator import validate_ddl, validate_select


def run(sql: str, catalog: Catalog) -> dict[str, Rewrite]:
    return {r.strategy: r for r in propose(validate_select(sql), catalog)}


def sql_of(r: Rewrite) -> str:
    return " ".join(r.tree.sql(dialect="postgres").split())


@pytest.mark.parametrize("sql,strategy,sound", [
    ("SELECT id FROM orders WHERE date_trunc('day', created_at) = '2025-03-01'", "sargable_predicate", True),
    ("SELECT c.id, (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) n FROM customers c", "decorrelate_subquery", True),
    ("SELECT c.id, (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) n FROM customers c", "decorrelate_inner_join", False),
    ("SELECT id FROM customers c WHERE (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) > 0", "count_to_exists", True),
    ("SELECT id FROM customers WHERE id NOT IN (SELECT customer_id FROM fraud_flags)", "not_in_to_not_exists", False),
    ("SELECT id FROM orders WHERE customer_id = 5 OR coupon = 'A'", "or_to_union_all", None),
    ("SELECT DISTINCT id, status FROM orders", "drop_redundant_distinct", True),
    ("SELECT customer_id, sum(total_amount) FROM orders GROUP BY customer_id HAVING customer_id IN (1, 2)", "having_to_where", True),
    ("SELECT customer_id FROM orders UNION SELECT customer_id FROM fraud_flags", "union_to_union_all", False),
    ("WITH x AS MATERIALIZED (SELECT * FROM orders) SELECT id FROM x WHERE customer_id = 1", "inline_cte", True),
    ("SELECT id FROM customers WHERE lower(email) = 'a@b.c'", "drop_case_folding", False),
    ("SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id", "join_elimination", True),
])  # fmt: skip
def test_rule_fires_with_the_right_claim(catalog: Catalog, sql: str, strategy: str, sound: bool | None) -> None:
    found = run(sql, catalog)
    assert strategy in found, sorted(found)
    if sound is not None:
        assert found[strategy].sound is sound
    validate_select(found[strategy].tree.sql(dialect="postgres"))


def test_nullable_join_key_is_kept_as_a_null_check(catalog: Catalog) -> None:
    found = run("SELECT f.id FROM fraud_flags f JOIN customers c ON c.id = f.customer_id", catalog)
    assert "IS NULL" in sql_of(found["join_elimination"]).upper()
    assert not found["join_elimination_no_null_check"].sound


def test_needed_join_is_not_removed(catalog: Catalog) -> None:
    assert "join_elimination" not in run("SELECT o.id, c.email FROM orders o JOIN customers c ON c.id = o.customer_id", catalog)
    assert "join_elimination" not in run("SELECT c.id FROM customers c JOIN orders o ON o.customer_id = c.id", catalog)  # multiplies rows


def test_left_join_keeps_groups_without_children(catalog: Catalog) -> None:
    r = run("SELECT c.id, (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) n FROM customers c", catalog)["decorrelate_subquery"]
    assert "LEFT JOIN" in sql_of(r)
    assert "COALESCE" in sql_of(r)  # COUNT over no rows is 0 and not NULL


def test_upper_case_folding_is_speculative_and_described_as_upper(catalog: Catalog) -> None:
    rewrite = run("SELECT id FROM customers WHERE upper(email) = 'A@B.C'", catalog)["drop_case_folding"]
    assert rewrite.sound is False
    assert "UPPER()" in rewrite.title and "LOWER()" not in rewrite.title
    assert "UPPER()" in rewrite.hypothesis and "LOWER()" not in rewrite.hypothesis
    assert "email = 'A@B.C'" in sql_of(rewrite)


def test_aggregate_having_is_not_moved(catalog: Catalog) -> None:
    assert "having_to_where" not in run("SELECT customer_id FROM orders GROUP BY customer_id HAVING count(*) > 3", catalog)


def test_original_tree_is_never_modified(catalog: Catalog) -> None:
    for q in QUERIES:
        tree = validate_select(q.sql)
        before = tree.sql(dialect="postgres")
        propose(tree, catalog)
        assert tree.sql(dialect="postgres") == before, q.key


def ddl(sql: str, catalog: Catalog, table: str = "orders") -> list[str]:
    return [d for s in suggest(validate_select(sql), catalog, {table: 1.0}) for d in s.ddl]


def test_equality_comes_before_range_and_order(catalog: Catalog) -> None:
    out = ddl("SELECT id FROM orders WHERE created_at > '2025-01-01' AND customer_id = 5 ORDER BY created_at DESC", catalog)
    assert any("(customer_id, created_at" in d for d in out), out


def test_primary_key_lookup_needs_no_index(catalog: Catalog) -> None:
    assert ddl("SELECT * FROM orders WHERE id = 5", catalog) == []


def test_suggested_ddl_is_valid_and_named_uniquely(catalog: Catalog) -> None:
    out = ddl("SELECT id, status FROM orders WHERE customer_id = 5 AND status = 'paid' ORDER BY created_at LIMIT 10", catalog)
    assert out and len({d.split()[2] for d in out}) == len(out)
    for d in out:
        validate_ddl(d, set(catalog.tables))
