"""Deterministic Optimization Strategist: combines rewrites and indexes into ranked, distinct proposals."""

import re

import sqlglot

from provenquery.domain.models import CandidateKind, Plan, Proposal
from provenquery.inspection.catalog import Catalog
from provenquery.inspection.plan import walk
from provenquery.sqlanalysis import indexes, rewrites
from provenquery.sqlanalysis.text import base_tables, equal, render


def hot_tables(plan: Plan) -> dict[str, float]:
    """Share of node time spent on each table. Joins and sorts are charged to the tables below them."""
    total = sum(n.self_ms for n in walk(plan.root)) or 1
    out: dict[str, float] = {}
    for n in walk(plan.root):
        rels = {n.relation} if n.relation else {c.relation for c in walk(n) if c.relation}
        for r in rels:
            if r:
                out[r] = out.get(r, 0) + n.self_ms / total / len(rels)
    return out


def propose(sql: str, catalog: Catalog, plan: Plan, strategy_scores: dict[str, float] | None = None) -> list[Proposal]:
    """All proposals, best first. strategy_scores comes from memory and only nudges the order."""
    scores = strategy_scores or {}
    tree = sqlglot.parse_one(sql, read="postgres")
    hot = hot_tables(plan)
    out: list[Proposal] = []
    original = indexes.suggest(tree, catalog, hot)
    for s in original:
        out.append(Proposal(title=s.title, strategy=s.strategy, kind=CandidateKind.index, sql=sql, ddl=s.ddl, hypothesis=s.hypothesis, expected_benefit=s.benefit, risks=s.risks,
                            dependencies=["pg_trgm extension"] if s.strategy == "trigram_index" else [], priority=s.weight))  # fmt: skip
    by_table: dict[str, indexes.Suggestion] = {}
    for s in original:
        by_table.setdefault(s.table, s)
    if len(by_table) > 1:
        pair = sorted(by_table.values(), key=lambda s: -s.weight)[:2]
        out.append(Proposal(title=f"Index {pair[0].table} and {pair[1].table} together", strategy="index_pair", kind=CandidateKind.index, sql=sql, ddl=[d for s in pair for d in s.ddl],
                            hypothesis=f"Time is spread over {pair[0].table} and {pair[1].table}. Fixing one side of the join alone may leave the other as the new bottleneck.",
                            expected_benefit="Both sides of the join become index lookups", risks=[r for s in pair for r in s.risks], priority=pair[1].weight + 0.12))  # fmt: skip
    for rw in rewrites.propose(tree, catalog):
        text = render(rw.tree)
        if equal(text, sql):
            continue
        out.append(Proposal(title=rw.title, strategy=rw.strategy, kind=CandidateKind.rewrite, sql=text, hypothesis=rw.hypothesis, expected_benefit=rw.benefit, risks=rw.risks, priority=rw.weight))
        # The rewritten query may read tables in ways the old plan never showed, so score them as hot.
        fresh = {t: max(hot.get(t, 0), 0.4) for t in base_tables(rw.tree)}
        options = indexes.suggest(rw.tree, catalog, fresh)
        if options:
            s = options[0]
            # Every UNION branch reads through its own path, so one index is not enough there.
            ddl = [d for o in options[:2] for d in o.ddl] if rw.strategy.startswith("or_to_union") else s.ddl
            out.append(Proposal(title=f"{rw.title}, with an index on {s.table}", strategy=f"{rw.strategy}+{s.strategy}", kind=CandidateKind.combined, sql=text, ddl=ddl,
                                hypothesis=f"{rw.hypothesis} {s.hypothesis}", expected_benefit=s.benefit, risks=[*rw.risks, *s.risks], priority=rw.weight + 0.06 - (0.0 if rw.sound else 0.1)))  # fmt: skip
    for p in out:
        p.priority = round(p.priority + sum(scores.get(x, 0) for x in p.strategy.split("+")), 4)
    seen: set[tuple[str, tuple[str, ...]]] = set()
    unique = []
    for p in sorted(out, key=lambda p: -p.priority):
        key = (re.sub(r"\s+", " ", p.sql or ""), tuple(p.ddl))
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def select(proposals: list[Proposal], limit: int) -> list[Proposal]:
    """Take the best proposals while keeping the kinds and strategies mixed."""
    picked: list[Proposal] = []
    per_kind: dict[str, int] = {}
    per_strategy: dict[str, int] = {}
    cap = max(2, (limit + 1) // 2)
    for strict in (True, False):
        for p in proposals:
            if len(picked) >= limit:
                return picked
            if p in picked or (strict and (per_kind.get(p.kind, 0) >= cap or per_strategy.get(p.strategy, 0) >= 2)):
                continue
            picked.append(p)
            per_kind[p.kind] = per_kind.get(p.kind, 0) + 1
            per_strategy[p.strategy] = per_strategy.get(p.strategy, 0) + 1
    return picked


def narrower(p: Proposal) -> Proposal | None:
    """A cheaper version of an index that was too expensive: the same keys without the included columns."""
    slim = [re.sub(r" INCLUDE \([^)]*\)", "", d) for d in p.ddl]
    slim = [re.sub(r"CREATE INDEX (\S+)", lambda m: f"CREATE INDEX {m[1][:55]}_slim", d) if d != o else d for d, o in zip(slim, p.ddl, strict=True)]
    if slim == p.ddl:
        return None
    return p.model_copy(update={"ddl": slim, "title": p.title.split(" with ")[0] + " without included columns", "strategy": p.strategy.replace("covering_index", "composite_index"),
                                "hypothesis": "The covering version was rejected for its cost. The key columns alone should keep most of the gain.", "priority": p.priority})  # fmt: skip
