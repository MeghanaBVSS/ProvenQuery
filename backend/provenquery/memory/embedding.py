"""Structural embeddings for optimization memory.

A vector has five blocks, one per facet: SQL structure, schema, plan shape, bottlenecks and strategy. Each block is
a signed feature hash of the facet's tokens, normalised and then weighted. This needs no model and no network,
is fully reproducible, and matches what "similar" means here: the same shape of problem, not similar wording.
"""

import hashlib
import math
from collections import Counter

import sqlglot
from sqlglot import exp

from provenquery.db.models import EMBEDDING_DIM
from provenquery.domain.models import Finding, Plan
from provenquery.inspection.catalog import Catalog
from provenquery.inspection.plan import walk
from provenquery.sqlanalysis.text import base_tables

# facet -> (dimensions, weight). Weights are squared shares of the final cosine similarity.
BLOCKS = {"sql": (96, 0.34), "schema": (48, 0.16), "plan": (56, 0.22), "bottleneck": (32, 0.20), "strategy": (24, 0.08)}
assert sum(d for d, _ in BLOCKS.values()) == EMBEDDING_DIM


def _sql_tokens(tree: exp.Expr) -> Counter[str]:
    c: Counter[str] = Counter()
    for n in tree.walk():
        if isinstance(n, exp.Literal | exp.Identifier | exp.Column | exp.Table | exp.TableAlias):
            continue
        parent = n.parent.key if n.parent else "root"
        c[n.key] += 1
        c[f"{parent}>{n.key}"] += 1
    return c


def _schema_tokens(tree: exp.Expr, catalog: Catalog) -> Counter[str]:
    c: Counter[str] = Counter()
    cols = {x.name for x in tree.find_all(exp.Column)}
    for t in base_tables(tree):
        table = catalog.tables.get(t)
        if table is None:
            continue
        c[f"table:{t}"] += 2
        c[f"size:{int(math.log10(max(table.rows, 1)))}"] += 1
        for col in table.columns:
            if col.name in cols:
                c[f"type:{col.type.split('(')[0]}:{'null' if col.nullable else 'notnull'}"] += 1
    return c


def _plan_tokens(plan: Plan) -> Counter[str]:
    c: Counter[str] = Counter()
    for n in walk(plan.root):
        c[n.type] += 1
        for child in n.children:
            c[f"{n.type}>{child.type}"] += 1
    return c


def _hash(tokens: Counter[str], dims: int) -> list[float]:
    v = [0.0] * dims
    for token, count in tokens.items():
        h = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
        v[h % dims] += (1 if (h >> 63) & 1 else -1) * (1 + math.log(count))
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def embed(sql: str, catalog: Catalog, plan: Plan, findings: list[Finding], strategy: str | None = None) -> list[float]:
    """Without a strategy the vector is a query, and the strategy block stays empty."""
    tree = sqlglot.parse_one(sql, read="postgres")
    facets = {
        "sql": _sql_tokens(tree), "schema": _schema_tokens(tree, catalog), "plan": _plan_tokens(plan),
        "bottleneck": Counter({f"{f.code}:{f.severity}": 1 for f in findings} | {f.code: 2 for f in findings}),
        "strategy": Counter(strategy.split("+")) if strategy else Counter(),
    }  # fmt: skip
    out: list[float] = []
    for name, (dims, weight) in BLOCKS.items():
        out.extend(x * math.sqrt(weight) for x in _hash(facets[name], dims))
    norm = math.sqrt(sum(x * x for x in out)) or 1.0
    return [round(x / norm, 6) for x in out]
