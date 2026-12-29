from typing import Any

from provenquery.inspection.plan import analyse, parse_explain, walk


def node(kind: str, total: float, rows: float = 1, loops: float = 1, **kw: Any) -> dict[str, Any]:
    return {"Node Type": kind, "Startup Cost": 0, "Total Cost": 10, "Plan Rows": kw.pop("est", rows), "Plan Width": 8, "Actual Startup Time": 0, "Actual Total Time": total, "Actual Rows": rows, "Actual Loops": loops, "Shared Hit Blocks": 0, "Shared Read Blocks": 0, **kw}


def explain(root: dict[str, Any]) -> Any:
    return [{"Plan": root, "Planning Time": 0.2, "Execution Time": root["Actual Total Time"]}]


def test_self_time_excludes_children_and_counts_loops() -> None:
    inner = node("Index Scan", 0.5, rows=1, loops=100, **{"Relation Name": "orders", "Shared Hit Blocks": 300})
    outer = node("Seq Scan", 10, rows=100, **{"Relation Name": "customers", "Shared Hit Blocks": 50})
    plan = parse_explain(explain(node("Nested Loop", 70, rows=100, Plans=[outer, inner], **{"Shared Hit Blocks": 350})))
    join, a, b = plan.root, *plan.root.children
    assert b.total_ms == 50 and b.actual_rows == 100
    assert abs(join.self_ms - 10) < 1e-6 and a.self_ms == 10
    assert join.hit_blocks == 0 and b.hit_blocks == 300 and plan.hit_blocks == 350
    assert plan.bottleneck_id == b.id


def test_selective_scan_is_reported_with_its_evidence() -> None:
    plan = parse_explain(explain(node("Seq Scan", 40, rows=5, **{"Relation Name": "orders", "Filter": "(customer_id = 1)", "Rows Removed by Filter": 199_995})))
    f = next(x for x in analyse(plan) if x.code == "selective_seq_scan")
    assert (f.severity == "high" and f.relation == "orders" and "199,995" in f.detail + str(f.evidence)) or "200,000" in f.detail


def test_disk_sort_and_bad_estimate() -> None:
    sort = node("Sort", 90, rows=50_000, est=10, Plans=[node("Seq Scan", 10, rows=50_000, est=10, **{"Relation Name": "orders"})], **{"Sort Key": ["created_at"], "Sort Method": "external merge", "Sort Space Type": "Disk", "Sort Space Used": 9000, "Temp Read Blocks": 1100, "Temp Written Blocks": 1100})
    codes = {f.code for f in analyse(parse_explain(explain(sort)))}
    assert "spills_to_disk" in codes and "cardinality_misestimate" in codes


def test_plan_without_execution_has_no_timings() -> None:
    raw = [{"Plan": {"Node Type": "Seq Scan", "Startup Cost": 0, "Total Cost": 5, "Plan Rows": 9, "Plan Width": 4, "Relation Name": "orders"}}]
    plan = parse_explain(raw)
    assert plan.execution_ms == 0 and plan.root.est_rows == 9


def test_shape_hash_depends_on_structure_not_on_numbers() -> None:
    a, b = parse_explain(explain(node("Seq Scan", 40, **{"Relation Name": "orders"}))), parse_explain(explain(node("Seq Scan", 1, **{"Relation Name": "orders"})))
    c = parse_explain(explain(node("Index Scan", 1, **{"Relation Name": "orders"})))
    assert a.shape_hash == b.shape_hash != c.shape_hash
    assert len(walk(a.root)) == 1
