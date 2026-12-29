"""Parses EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) into a tree with exclusive timings and evidence flags."""

import hashlib
from typing import Any

from provenquery.domain.models import Finding, Plan, PlanNode

_CONDITIONS = ("Index Cond", "Hash Cond", "Merge Cond", "Join Filter", "Recheck Cond", "TID Cond")
_KEEP = (
    "Strategy", "Partial Mode", "Parent Relationship", "Subplan Name", "Sort Method", "Sort Space Used", "Sort Space Type", "Hash Batches",
    "Original Hash Batches", "Peak Memory Usage", "Workers Planned", "Workers Launched", "Heap Fetches", "Rows Removed by Filter",
    "Rows Removed by Join Filter", "Rows Removed by Index Recheck", "Exact Heap Blocks", "Lossy Heap Blocks", "Scan Direction", "CTE Name", "Group Key",
    "Presorted Key", "Cache Hits", "Cache Misses", "Disk Usage", "HashAgg Batches", "Inner Unique",
)  # fmt: skip


def _node(raw: dict[str, Any], path: str, in_gather: float) -> PlanNode:
    loops = float(raw.get("Actual Loops", 1) or 0)
    # Under a Gather each loop is one worker running concurrently, so wall time is time per loop.
    # Everywhere else loops are sequential repeats and their times add up.
    divisor = max(in_gather, 1.0) if in_gather else 1.0
    per_loop = float(raw.get("Actual Total Time", 0) or 0)
    total_ms = per_loop * loops / divisor
    est = float(raw.get("Plan Rows", 0) or 0)
    actual_per_loop = float(raw.get("Actual Rows", 0) or 0)
    est_error = max((actual_per_loop + 1) / (est + 1), (est + 1) / (actual_per_loop + 1)) if loops else 1.0
    child_gather = in_gather
    if raw["Node Type"] in ("Gather", "Gather Merge"):
        child_gather = float(raw.get("Workers Launched", 0) or 0) + 1
    children = [_node(c, f"{path}.{i}", child_gather) for i, c in enumerate(raw.get("Plans", []))]

    def exclusive(key: str) -> int:
        return max(int(raw.get(key, 0)) - sum(int(c.get(key, 0)) for c in raw.get("Plans", [])), 0)

    cond = next((f"{k}: {raw[k]}" for k in _CONDITIONS if k in raw), None)
    removed = sum(float(raw.get(k, 0) or 0) for k in ("Rows Removed by Filter", "Rows Removed by Join Filter", "Rows Removed by Index Recheck"))
    return PlanNode(
        id=path, type=raw["Node Type"], relation=raw.get("Relation Name"), alias=raw.get("Alias"), index=raw.get("Index Name"),
        join_type=raw.get("Join Type"), condition=cond, filter=raw.get("Filter"), sort_key=raw.get("Sort Key", []),
        startup_cost=raw.get("Startup Cost", 0), total_cost=raw.get("Total Cost", 0), est_rows=est * max(loops, 1), actual_rows=actual_per_loop * loops,
        loops=loops, rows_removed=removed * loops, total_ms=round(total_ms, 3), hit_blocks=exclusive("Shared Hit Blocks"), read_blocks=exclusive("Shared Read Blocks"),
        temp_blocks=exclusive("Temp Read Blocks") + exclusive("Temp Written Blocks"), est_error=round(est_error, 2),
        workers=int(raw.get("Workers Launched", 0) or 0), never_executed=loops == 0,
        detail={k: raw[k] for k in _KEEP if k in raw}, children=children,
    )  # fmt: skip


def walk(node: PlanNode) -> list[PlanNode]:
    out = [node]
    for c in node.children:
        out.extend(walk(c))
    return out


def _flags(n: PlanNode) -> list[str]:
    f = []
    if n.type.endswith("Seq Scan") and n.rows_removed > 1000 and n.rows_removed > 4 * n.actual_rows:
        f.append("selective_seq_scan")
    elif n.type.endswith("Seq Scan") and n.loops > 10 and n.actual_rows + n.rows_removed > 10_000:
        f.append("repeated_seq_scan")
    if n.est_error >= 10 and max(n.actual_rows, n.est_rows) >= 100:
        f.append("cardinality_misestimate")
    if n.temp_blocks > 0:
        f.append("spills_to_disk")
    if n.type == "Nested Loop" and n.children and n.children[-1].loops > 5000:
        f.append("nested_loop_explosion")
    if n.type in ("Sort", "Incremental Sort") and n.actual_rows > 10_000:
        f.append("large_sort")
    if n.type == "Index Scan" and n.rows_removed > 1000 and n.rows_removed > 4 * n.actual_rows:
        f.append("index_filter_waste")
    if n.detail.get("Subplan Name", "").startswith("SubPlan") and n.loops >= 10:
        f.append("correlated_subplan")
    return f


def parse_explain(raw: Any) -> Plan:
    doc = raw[0] if isinstance(raw, list) else raw
    root = _node(doc["Plan"], "0", 0)
    nodes = walk(root)
    exec_ms = float(doc.get("Execution Time", root.total_ms))
    for n in nodes:
        # InitPlans and CTEs are charged to the node that reads them, so clamp rather than go negative.
        n.self_ms = round(max(n.total_ms - sum(c.total_ms for c in n.children), 0), 3)
    total_self = sum(n.self_ms for n in nodes) or 1.0
    for n in nodes:
        n.self_pct = round(100 * n.self_ms / total_self, 1)
        n.flags = _flags(n)
    top = max(nodes, key=lambda n: n.self_ms)
    shape = "|".join(f"{n.id}:{n.type}:{n.relation}:{n.index}" for n in nodes)
    return Plan(
        root=root, execution_ms=round(exec_ms, 3), planning_ms=round(float(doc.get("Planning Time", 0)), 3),
        jit_ms=round(float((doc.get("JIT") or {}).get("Timing", {}).get("Total", 0)), 3),
        hit_blocks=int(doc["Plan"].get("Shared Hit Blocks", 0)), read_blocks=int(doc["Plan"].get("Shared Read Blocks", 0)),
        temp_blocks=int(doc["Plan"].get("Temp Read Blocks", 0)) + int(doc["Plan"].get("Temp Written Blocks", 0)),
        bottleneck_id=top.id, shape_hash=hashlib.sha256(shape.encode()).hexdigest()[:16],
    )  # fmt: skip


def _ms(v: float) -> str:
    return f"{v:,.1f} ms"


def analyse(plan: Plan) -> list[Finding]:
    """Turn flags into findings. Each finding quotes the plan node that supports it."""
    out: list[Finding] = []
    for n in walk(plan.root):
        where = n.relation or n.type
        ev = {"self_ms": n.self_ms, "self_pct": n.self_pct, "actual_rows": n.actual_rows, "est_rows": n.est_rows, "loops": n.loops}
        sev = "high" if n.self_pct >= 30 else "medium" if n.self_pct >= 8 else "low"

        def add(code: str, title: str, detail: str, severity: Any = None, node: PlanNode = n, evidence: dict[str, Any] = ev, s: str = sev, **extra: Any) -> None:
            out.append(Finding(code=code, severity=severity or s, title=title, detail=detail, node_id=node.id, relation=node.relation, evidence={**evidence, **extra}))

        if "selective_seq_scan" in n.flags:
            add("selective_seq_scan", f"Sequential scan discards most of {where}",
                f"Read {n.actual_rows + n.rows_removed:,.0f} rows to keep {n.actual_rows:,.0f}. Filter: {n.filter}", rows_removed=n.rows_removed)  # fmt: skip
        if "repeated_seq_scan" in n.flags:
            add("repeated_seq_scan", f"{where} is scanned {n.loops:,.0f} times", f"Each loop is a full scan, {_ms(n.self_ms)} in total.")
        if "correlated_subplan" in n.flags:
            add("correlated_subplan", "Correlated subquery runs once per outer row", f"{n.detail.get('Subplan Name')} executed {n.loops:,.0f} times for {_ms(n.total_ms)}.",
                "high" if n.total_ms > 0.3 * plan.execution_ms else "medium", total_ms=n.total_ms)  # fmt: skip
        if "nested_loop_explosion" in n.flags:
            add("nested_loop_explosion", "Nested loop probes its inner side many times", f"Inner side ran {n.children[-1].loops:,.0f} times, {_ms(n.total_ms)} including children.", total_ms=n.total_ms)
        if "large_sort" in n.flags:
            add("large_sort", f"Sorts {n.actual_rows:,.0f} rows", f"Key: {', '.join(n.sort_key)}. Method: {n.detail.get('Sort Method', 'unknown')}.")
        if "spills_to_disk" in n.flags:
            add("spills_to_disk", f"{n.type} spills to disk", f"{n.temp_blocks:,} temporary blocks read or written ({n.temp_blocks * 8 / 1024:,.1f} MB).", temp_blocks=n.temp_blocks)
        if "index_filter_waste" in n.flags:
            add("index_filter_waste", f"Index on {where} fetches rows it then discards", f"{n.rows_removed:,.0f} rows removed after using {n.index}. Filter: {n.filter}")
        if "cardinality_misestimate" in n.flags:
            add("cardinality_misestimate", f"Row estimate for {where} is off by {n.est_error:,.0f}x", f"Planner expected {n.est_rows:,.0f} rows, got {n.actual_rows:,.0f}.",
                "medium" if n.est_error >= 100 else "low", est_error=n.est_error)  # fmt: skip
    if plan.bottleneck_id and not any(f.node_id == plan.bottleneck_id for f in out):
        n = next(x for x in walk(plan.root) if x.id == plan.bottleneck_id)
        out.append(Finding(code="dominant_operation", severity="medium", title=f"{n.type}{' on ' + n.relation if n.relation else ''} dominates the plan",
                           detail=f"{n.self_pct}% of node time ({_ms(n.self_ms)}) is spent here.", node_id=n.id, relation=n.relation, evidence={"self_ms": n.self_ms, "self_pct": n.self_pct}))  # fmt: skip
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda f: (order[f.severity], -float(f.evidence.get("self_ms", 0))))
