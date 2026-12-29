"""Index suggestions derived from predicates, joins, ordering and column statistics."""

import hashlib
import re
from dataclasses import dataclass, field

from sqlglot import exp

from provenquery.inspection.catalog import Catalog, Column, Table
from provenquery.sqlanalysis.scope import Scope, scopes

RANGES = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between)
MIN_ROWS = 1000


@dataclass
class Usage:
    """How one table is used within one SELECT."""

    table: Table
    eq: list[str] = field(default_factory=list)
    ranges: list[str] = field(default_factory=list)
    joins: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)  # "col" or "col DESC"
    referenced: set[str] = field(default_factory=set)
    partial: list[tuple[str, str, float]] = field(default_factory=list)  # column, predicate, selectivity
    expressions: list[str] = field(default_factory=list)
    likes: list[tuple[str, str]] = field(default_factory=list)
    ors: list[str] = field(default_factory=list)  # columns that an OR tests against constants
    limited: bool = False
    star: bool = False


@dataclass
class Suggestion:
    ddl: list[str]
    table: str
    strategy: str
    title: str
    hypothesis: str
    benefit: str
    risks: list[str]
    weight: float


def _name(table: str, spec: str) -> str:
    words = re.sub(r"[^a-z0-9]+", "_", spec.lower()).strip("_")[:28].strip("_")
    return f"pq_{table}_{words}_{hashlib.sha256(spec.encode()).hexdigest()[:5]}"[:63]


def _const(e: exp.Expr | None) -> str | None:
    if isinstance(e, exp.Literal | exp.Boolean) or (isinstance(e, exp.Cast) and isinstance(e.this, exp.Literal)) or (isinstance(e, exp.Neg) and isinstance(e.this, exp.Literal)):
        return e.sql(dialect="postgres")
    return None


def _add(xs: list[str], x: str) -> None:
    if x not in xs:
        xs.append(x)


def _selectivity(c: Column, literal: str) -> float:
    value = literal.strip("'")
    if value in c.common_vals:
        return c.common_freqs[c.common_vals.index(value)]
    if c.n_distinct is None:
        return 0.1
    return 1 / c.n_distinct if c.n_distinct > 0 else 0.0001


def usages(tree: exp.Expr, catalog: Catalog) -> list[Usage]:
    out: list[Usage] = []
    for sc in scopes(tree, catalog):
        by_alias = {a: Usage(t) for a, t in sc.tables.items()}
        for col in sc.select.find_all(exp.Column):
            if (a := sc.alias_of(col)) is not None:
                by_alias[a].referenced.add(col.name)
        if any(isinstance(s, exp.Star) or (isinstance(s, exp.Column) and isinstance(s.this, exp.Star)) for s in sc.select.expressions):
            for u in by_alias.values():
                u.star = True
        for cond in sc.conjuncts() + sc.join_conjuncts():
            _classify(sc, by_alias, cond)
        order = sc.select.args.get("order")
        if order:
            _ordering(sc, by_alias, order, bool(sc.select.args.get("limit")))
        for w in sc.local(exp.Window):
            part = [sc.column(p) for p in w.args.get("partition_by") or []]
            if part and all(part) and w.args.get("order") and len({p[0] for p in part if p}) == 1:
                a = part[0][0]  # type: ignore[index]
                keys = [p[2].name for p in part if p]
                rest = [sc.column(o.this) for o in w.args["order"].expressions]
                if all(x and x[0] == a for x in rest):
                    by_alias[a].order = keys + [f"{x[2].name}{' DESC' if o.args.get('desc') else ''}" for x, o in zip(rest, w.args["order"].expressions, strict=True) if x]
        out.extend(by_alias.values())
    return out


def _classify(sc: Scope, by_alias: dict[str, Usage], cond: exp.Expr) -> None:
    cond = cond.unnest()
    if isinstance(cond, exp.Or):
        branch = {a: Usage(u.table) for a, u in by_alias.items()}
        for b in cond.flatten():
            _classify(sc, branch, b)
        for a, u in branch.items():
            cols = list(dict.fromkeys(u.eq + u.ranges))
            if len(cols) > 1:
                by_alias[a].ors = cols[:3]
            elif len(cols) == 1:
                _add(by_alias[a].eq if u.eq else by_alias[a].ranges, cols[0])
        return
    if isinstance(cond, exp.And):
        for b in cond.flatten():
            _classify(sc, by_alias, b)
        return
    if isinstance(cond, exp.EQ):
        left, right = sc.column(cond.this), sc.column(cond.expression)
        if left and right and left[0] != right[0]:
            _add(by_alias[left[0]].joins, left[2].name)
            _add(by_alias[right[0]].joins, right[2].name)
        elif (left or right) and (v := _const(cond.expression if left else cond.this)):
            a, _, c = left or right  # type: ignore[misc]
            _add(by_alias[a].eq, c.name)
            sel = _selectivity(c, v)
            if sel < 0.2 and c.n_distinct is not None and 0 < c.n_distinct <= 50:
                by_alias[a].partial.append((c.name, f"{c.name} = {v}", sel))
        elif (left or right) and isinstance(cond.expression if left else cond.this, exp.Column | exp.Subquery):
            a, _, c = left or right  # type: ignore[misc]
            _add(by_alias[a].joins, c.name)  # correlated or derived-table column
        elif _const(cond.expression) and isinstance(cond.this, exp.Lower | exp.Upper | exp.JSONExtractScalar) and (x := sc.column(cond.this.this)):
            bare = cond.this.copy()
            bare.this.set("table", None)
            by_alias[x[0]].expressions.append(bare.sql(dialect="postgres"))
    elif isinstance(cond, exp.In) and (x := sc.column(cond.this)):
        _add(by_alias[x[0]].eq if cond.expressions else by_alias[x[0]].joins, x[2].name)
    elif isinstance(cond, RANGES) and (x := sc.column(cond.this) or sc.column(cond.args.get("expression"))):
        _add(by_alias[x[0]].ranges, x[2].name)
    elif isinstance(cond, exp.Is) and isinstance(cond.expression, exp.Null) and (x := sc.column(cond.this)):
        if (x[2].null_frac or 0) < 0.3:
            by_alias[x[0]].partial.append((x[2].name, f"{x[2].name} IS NULL", x[2].null_frac or 0.001))
    elif isinstance(cond, exp.Not) and isinstance(cond.this, exp.Is) and isinstance(cond.this.expression, exp.Null) and (x := sc.column(cond.this.this)):
        present = 1 - (x[2].null_frac or 0)
        if present < 0.3:
            by_alias[x[0]].partial.append((x[2].name, f"{x[2].name} IS NOT NULL", present))
    elif isinstance(cond, exp.Like | exp.ILike) and (x := sc.column(cond.this)) and isinstance(cond.expression, exp.Literal):
        pat = str(cond.expression.this)
        prefix = isinstance(cond, exp.Like) and re.match(r"[^%_]{2,}", pat)
        by_alias[x[0]].likes.append((x[2].name, "prefix" if prefix else "trigram"))


def _ordering(sc: Scope, by_alias: dict[str, Usage], order: exp.Expr, limited: bool) -> None:
    keys, owner = [], None
    aliases = {e.alias: e.this for e in sc.select.expressions if isinstance(e, exp.Alias)}
    for o in order.expressions:
        e = o.this
        x = sc.column(e) or (sc.column(aliases[e.name]) if isinstance(e, exp.Column) and not e.table and e.name in aliases else None)
        if not x or (owner and x[0] != owner):
            break
        owner = x[0]
        keys.append(f"{x[2].name}{' DESC' if o.args.get('desc') else ''}")
    if owner and not by_alias[owner].order:
        by_alias[owner].order, by_alias[owner].limited = keys, limited


def _create(table: str, keys: list[str], include: list[str] | None = None, where: str | None = None, using: str = "") -> str:
    spec = ", ".join(keys)
    tail = (f" INCLUDE ({', '.join(include)})" if include else "") + (f" WHERE {where}" if where else "")
    return f"CREATE INDEX {_name(table, spec + tail)} ON {table}{using} ({spec}){tail}"


def _bare(k: str) -> str:
    return k.split()[0]


def suggest(tree: exp.Expr, catalog: Catalog, hot: dict[str, float]) -> list[Suggestion]:
    """hot maps a table to its share (0..1) of plan time. Only tables that matter get suggestions."""
    out: list[Suggestion] = []
    for u in usages(tree, catalog):
        t, share = u.table, hot.get(u.table.name, 0)
        if t.rows < MIN_ROWS or share < 0.04:
            continue

        def distinct(c: str, t: Table = t) -> float:
            n = getattr(t.column(c), "n_distinct", None) or 1
            return n if n > 0 else -n * t.rows

        eq = sorted(u.eq, key=distinct, reverse=True)
        order = [k for k in u.order if _bare(k) not in eq]
        useful_order = order if order and all(_bare(k) not in u.ranges for k in order[1:]) else []
        tail = useful_order if useful_order and (u.limited or not u.ranges) else u.ranges[:1]
        # A lookup by unique key is already as good as it gets.
        lookup = [j for j in u.joins if j not in eq and {j} not in t.unique_sets()]
        variants: list[tuple[list[str], str]] = []
        if eq or u.ranges or useful_order:
            variants.append((eq + [k for k in tail if _bare(k) not in eq], "filter"))
        if u.limited and useful_order and u.ranges and _bare(useful_order[0]) not in u.ranges:
            variants.append((eq + u.ranges[:1], "filter"))
        for j in lookup[:2]:
            variants.append(([j, *[k for k in (eq + tail) if _bare(k) != j]], "join"))
        for keys, why in variants:
            keys = list(dict.fromkeys(keys))[:4]
            names = [_bare(k) for k in keys]
            if not keys:
                continue
            what = "filters on" if why == "filter" else "looks up"
            base = 0.9 * share + (0.08 if len(keys) > 1 else 0.05)
            cols = ", ".join(names)
            if not t.has_index_prefix(names):
                out.append(Suggestion([_create(t.name, keys)], t.name, "composite_index" if len(keys) > 1 else "btree_index", f"Index {t.name} on {cols}",
                                      f"The query {what} {cols} but no index on {t.name} starts with {'these columns' if len(names) > 1 else 'this column'}, so it reads the whole table.",
                                      "Reads only matching rows" + (" and returns them in order, which removes the sort" if useful_order and tail is useful_order else ""),
                                      [f"Every write to {t.name} has to maintain it"], base))  # fmt: skip
            extra = sorted(u.referenced - set(names))
            narrow = all((c := t.column(x)) and (c.avg_width or 99) <= 40 and c.type != "jsonb" for x in extra)
            if extra and not u.star and len(extra) <= 5 and narrow:
                out.append(Suggestion([_create(t.name, keys, extra)], t.name, "covering_index", f"Covering index on {t.name} ({cols}) with {len(extra)} included column{'s' if len(extra) > 1 else ''}",
                                      f"With {', '.join(extra)} stored in the index, the query never has to visit the table.",
                                      "Index-only scan without heap fetches", ["Larger than a plain index", f"Updates to {', '.join(extra)} also touch the index"], base + 0.03))  # fmt: skip
        missing = [c for c in u.ors if not t.has_index_prefix([c])]
        if len(u.ors) > 1 and missing:
            out.append(Suggestion([_create(t.name, [c]) for c in missing], t.name, "bitmap_or_indexes", f"Separate indexes on {t.name} for {' and '.join(u.ors)}",
                                  "A composite index cannot serve an OR over different columns. With one index per column the planner can combine them in a BitmapOr.",
                                  "Bitmap scan over matching rows only", [f"Every write to {t.name} has to maintain {len(missing)} more index{'es' if len(missing) > 1 else ''}"], 0.9 * share + 0.08))  # fmt: skip
        for col, pred, sel in u.partial[:2]:
            keys = [c for c in eq if c != col] + [k for k in tail if _bare(k) != col]
            keys = (keys or lookup[:1] or [i.columns[0] for i in t.indexes if i.primary][:1])[:3]
            if keys:
                out.append(Suggestion([_create(t.name, keys, None, pred)], t.name, "partial_index", f"Partial index on {t.name} where {pred}",
                                      f"Only about {sel * 100:.1f}% of {t.name} satisfies {pred}. Indexing just those rows keeps the index small.",
                                      "Small index that also costs little on writes", ["Only helps queries with this exact condition"], 0.9 * share + 0.07))  # fmt: skip
        for e in dict.fromkeys(u.expressions):
            keys = [f"({e})", *[k for k in tail if u.limited]]
            out.append(Suggestion([_create(t.name, keys)], t.name, "expression_index", f"Expression index on {t.name} for {e}", f"The filter compares {e} with a constant. A plain index on the column cannot serve it, an index on the expression can.",
                                  "Index lookup and statistics for the expression", ["Helps only this expression"], 0.9 * share + 0.09))  # fmt: skip
        for col, kind in u.likes[:1]:
            if kind == "prefix":
                out.append(Suggestion([_create(t.name, [f"{col} text_pattern_ops"])], t.name, "pattern_index", f"Pattern index on {t.name}.{col}", "A prefix LIKE needs byte-wise ordering, which a default index does not offer in this collation.",
                                      "Index range scan over the prefix", ["Does not serve ORDER BY in the default collation"], 0.9 * share + 0.06))  # fmt: skip
            else:
                out.append(Suggestion(["CREATE EXTENSION IF NOT EXISTS pg_trgm", _create(t.name, [f"{col} gin_trgm_ops"], using=" USING gin")], t.name, "trigram_index", f"Trigram index on {t.name}.{col}",
                                      "A pattern that starts with a wildcard cannot use a B-tree. A trigram index finds candidate rows by three-letter fragments.",
                                      "Bitmap scan over likely matches", ["GIN indexes are expensive to update", "Needs the pg_trgm extension"], 0.9 * share + 0.06))  # fmt: skip
    seen: set[str] = set()
    unique = []
    for s in sorted(out, key=lambda s: -s.weight):
        if (key := "|".join(s.ddl)) not in seen:
            seen.add(key)
            unique.append(s)
    return unique
