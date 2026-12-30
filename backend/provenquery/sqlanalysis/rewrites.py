"""Rule-based query rewrites on the SQL AST.

Rules come in two kinds. A *sound* rule is only applied when the catalog proves its precondition. A
*speculative* rule states a precondition it cannot prove, just as a human or a language model would, and
leaves it to the sandbox to find out. Speculative rewrites are the ones that fill the Graveyard.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date

from sqlglot import exp

from provenquery.inspection.catalog import Catalog
from provenquery.sqlanalysis.scope import Scope, has_aggregate, scopes, set_where


@dataclass
class Rewrite:
    strategy: str
    title: str
    tree: exp.Expr
    hypothesis: str
    benefit: str
    risks: list[str] = field(default_factory=list)
    sound: bool = True
    weight: float = 0.5


Rule = Callable[[exp.Expr, Catalog], Iterator[Rewrite]]
TIMESTAMPS = ("timestamp", "date")


def lit(value: object) -> exp.Expr:
    return exp.Literal.string(str(value)) if isinstance(value, str) else exp.Literal.number(value)  # type: ignore[arg-type]


def _string(e: exp.Expr | None) -> str | None:
    if isinstance(e, exp.Cast):
        return _string(e.this)
    return str(e.this) if isinstance(e, exp.Literal) and e.is_string else None


def _number(e: exp.Expr | None) -> float | None:
    if isinstance(e, exp.Literal) and not e.is_string:
        return float(e.this)
    return None


def _range(col: exp.Expr, lo: date, hi: date) -> list[exp.Expr]:
    return [exp.GTE(this=col.copy(), expression=lit(lo.isoformat())), exp.LT(this=col.copy(), expression=lit(hi.isoformat()))]


def _next(d: date, unit: str) -> date | None:
    unit = unit.lower()
    if unit == "day":
        return date.fromordinal(d.toordinal() + 1)
    if unit == "week":
        return date.fromordinal(d.toordinal() + 7)
    if unit in ("month", "quarter"):
        m = d.month - 1 + (1 if unit == "month" else 3)
        return date(d.year + m // 12, m % 12 + 1, 1)
    return date(d.year + 1, 1, 1) if unit == "year" else None


def _parse_date(s: str | None) -> date | None:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T]00:00(?::00)?)?", s or "")
    try:
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def sargable_dates(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed, cols = tree.copy(), False, []
    for sc in scopes(new, catalog):
        out: list[exp.Expr] = []
        year: dict[str, tuple[exp.Expr, int]] = {}
        month: dict[str, int] = {}
        conds = sc.conjuncts()
        for c in conds:  # EXTRACT(YEAR) and EXTRACT(MONTH) are read together
            if isinstance(c, exp.EQ) and isinstance(c.this, exp.Extract) and (v := _number(c.expression)) is not None:
                part, col = str(c.this.this.name).lower(), c.this.expression
                if sc.column(col) and part == "year":
                    year[col.sql()] = (col, int(v))
                elif sc.column(col) and part == "month":
                    month[col.sql()] = int(v)
        for c in conds:
            rng: list[exp.Expr] | None = None
            if isinstance(c, exp.EQ):
                f = c.this
                if isinstance(f, exp.Extract) and (key := f.expression.sql()) in year:
                    col, y = year[key]
                    part = str(f.this.name).lower()
                    if part == "year":
                        m = month.get(key)
                        rng = _range(col, date(y, m, 1), _next(date(y, m, 1), "month")) if m and 1 <= m <= 12 else _range(col, date(y, 1, 1), date(y + 1, 1, 1))  # type: ignore[arg-type]
                    elif part == "month":
                        changed = True
                        continue
                elif (isinstance(f, exp.Date) or (isinstance(f, exp.Cast) and f.to.is_type("date"))) and sc.column(f.this) and (d := _parse_date(_string(c.expression))):
                    rng = _range(f.this, d, _next(d, "day"))  # type: ignore[arg-type]
                elif isinstance(f, exp.TimestampTrunc | exp.DateTrunc) and sc.column(f.this) and (d := _parse_date(_string(c.expression))):
                    unit = str(f.args["unit"].name)
                    hi = _next(d, unit)
                    aligned = unit.lower() == "day" or (unit.lower() == "month" and d.day == 1) or (unit.lower() == "year" and (d.month, d.day) == (1, 1))
                    if hi and aligned:
                        rng = _range(f.this, d, hi)
                elif isinstance(f, exp.TimeToStr) and sc.column(f.this) and (s := _string(c.expression)):
                    fmt = _string(f.args.get("format"))
                    if fmt == "%Y-%m" and (d := _parse_date(s + "-01")):
                        rng = _range(f.this, d, _next(d, "month"))  # type: ignore[arg-type]
                    elif fmt == "%Y-%m-%d" and (d := _parse_date(s)):
                        rng = _range(f.this, d, _next(d, "day"))  # type: ignore[arg-type]
            if rng and (r := sc.column(rng[0].this)) and r[2].type.startswith(TIMESTAMPS):
                out.extend(rng)
                cols.append(r[2].name)
                changed = True
            else:
                out.append(c)
        if changed:
            set_where(sc.select, out)
    if changed and cols:
        yield Rewrite("sargable_predicate", f"Compare {cols[0]} with a range instead of a function result", new,
                      f"Wrapping {cols[0]} in a function hides it from indexes and from the column statistics. A half-open range selects the same rows and is visible to both.",
                      "Better row estimates right away, and an index range scan once an index exists", ["The bounds use the session time zone, as the original expression did"], weight=0.8)  # fmt: skip


def _correlation(sub: Scope, outer: Scope) -> tuple[exp.Column, exp.Column, list[exp.Expr]] | None:
    """Split a subquery's WHERE into its single `inner = outer` link and the rest."""
    link, rest = None, []
    for c in sub.conjuncts():
        foreign = [x for x in c.find_all(exp.Column) if sub.column(x) is None]
        if not foreign:
            rest.append(c)
            continue
        if link or not isinstance(c, exp.EQ) or not isinstance(c.this, exp.Column) or not isinstance(c.expression, exp.Column):
            return None
        a, b = c.this, c.expression
        inner, out = (a, b) if sub.column(a) else (b, a)
        if not sub.column(inner) or not outer.column(out):
            return None
        link = (inner, out)
    return (*link, rest) if link else None


def _simple_aggregate(e: exp.Expr) -> tuple[exp.Expr, exp.Expr | None] | None:
    """(aggregate expression, value when there are no rows). None when the shape is not supported."""
    if isinstance(e, exp.Alias):
        e = e.this
    if isinstance(e, exp.Count):
        return e, lit(0)
    if isinstance(e, exp.Sum | exp.Avg | exp.Min | exp.Max):
        return e, None
    if isinstance(e, exp.Coalesce) and isinstance(e.this, exp.Sum | exp.Avg | exp.Min | exp.Max) and len(e.expressions) == 1 and isinstance(e.expressions[0], exp.Literal):
        return e.this, e.expressions[0]
    return None


def _decorrelate(tree: exp.Expr, catalog: Catalog, inner_join: bool) -> tuple[exp.Expr, int, bool]:
    new = tree.copy()
    done, all_filtering = 0, True
    for sc in scopes(new, catalog):
        if sc.select.args.get("group") or sc.select.args.get("distinct") or not sc.tables or any(has_aggregate(e) for e in sc.select.expressions):
            continue
        conjuncts = sc.conjuncts()
        for sq in list(sc.local(exp.Subquery)):
            inner = sq.this
            if not isinstance(inner, exp.Select) or isinstance(sq.parent, exp.From | exp.Join | exp.In) or any(inner.args.get(k) for k in ("group", "limit", "having", "distinct", "with_")):
                continue
            isc = Scope(inner, catalog)
            if len(inner.expressions) != 1 or inner.find(exp.Subquery) or (agg := _simple_aggregate(inner.expressions[0])) is None:
                continue
            link = _correlation(isc, sc)
            if link is None:
                continue
            in_where = sq.find_ancestor(exp.Where)
            filtering = False
            if in_where is not None and in_where.find_ancestor(exp.Select) is sc.select:
                conj = next((c for c in conjuncts if any(n is sq for n in c.walk())), None)
                filtering = isinstance(conj, exp.EQ | exp.GT | exp.GTE | exp.LT | exp.LTE | exp.NEQ) and agg[1] is None
                if not filtering and not isinstance(conj, exp.EQ | exp.GT | exp.GTE | exp.LT | exp.LTE | exp.NEQ):
                    continue
            all_filtering &= filtering
            done += 1
            alias = f"agg{done}"
            derived = exp.Select(expressions=[exp.alias_(link[0].copy(), "k"), exp.alias_(agg[0].copy(), "v")])
            for k in ("from_", "joins"):
                if inner.args.get(k):
                    derived.set(k, inner.args[k].copy() if not isinstance(inner.args[k], list) else [j.copy() for j in inner.args[k]])
            set_where(derived, link[2])
            derived.set("group", exp.Group(expressions=[link[0].copy()]))
            value: exp.Expr = exp.column("v", alias)
            if agg[1] is not None and not inner_join:
                value = exp.Coalesce(this=value, expressions=[agg[1].copy()])
            side = None if filtering or inner_join else "LEFT"
            join = exp.Join(this=exp.Subquery(this=derived, alias=exp.TableAlias(this=exp.to_identifier(alias))), side=side,
                            on=exp.EQ(this=exp.column("k", alias), expression=link[1].copy()))  # fmt: skip
            sq.replace(value)
            sc.select.append("joins", join)
    return new, done, all_filtering


def decorrelate(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, n, filtering = _decorrelate(tree, catalog, inner_join=False)
    if not n:
        return
    s = "s" if n > 1 else ""
    yield Rewrite("decorrelate_subquery", f"Aggregate once and join instead of {n} correlated subquer{'ies' if n > 1 else 'y'}", new,
                  f"The correlated subquery{s} run once per outer row. Grouping the inner table once and joining the result does the same work in one pass.",
                  "Cost changes from rows x inner scan to a single aggregate plus a hash join", ["Aggregates groups that the outer query may never use"], weight=0.95)  # fmt: skip
    if not filtering:
        aggressive, _, _ = _decorrelate(tree, catalog, inner_join=True)
        yield Rewrite("decorrelate_inner_join", "Aggregate once and use an inner join", aggressive,
                      "An inner join gives the planner more freedom than an outer join. It assumes that every outer row has at least one match.",
                      "Smaller join input and more join orders to choose from", ["Drops outer rows without a match", "The assumption is not backed by a constraint"], sound=False, weight=0.55)  # fmt: skip


def count_to_exists(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed = tree.copy(), False
    for cmp in list(new.find_all(exp.GT, exp.GTE, exp.EQ, exp.NEQ)):
        sq, v = cmp.this, _number(cmp.expression)
        if not isinstance(sq, exp.Subquery) or v is None or not isinstance(sq.this, exp.Select) or len(sq.this.expressions) != 1:
            continue
        e = sq.this.expressions[0]
        if isinstance(e, exp.Alias):
            e = e.this
        if not isinstance(e, exp.Count) or not isinstance(e.this, exp.Star) or any(sq.this.args.get(k) for k in ("group", "limit", "having")):
            continue
        positive = (isinstance(cmp, exp.GT | exp.NEQ) and v == 0) or (isinstance(cmp, exp.GTE) and v == 1)
        negative = isinstance(cmp, exp.EQ) and v == 0
        if not (positive or negative):
            continue
        body = sq.this.copy()
        body.set("expressions", [lit(1)])
        ex: exp.Expr = exp.Exists(this=body)
        cmp.replace(exp.Not(this=ex) if negative else ex)
        changed = True
    if changed:
        yield Rewrite("count_to_exists", "Test for existence instead of counting", new,
                      "Counting every match only to compare the count with zero does needless work. EXISTS stops at the first match and can become a semi-join.",
                      "Turns a correlated aggregate into a semi-join or anti-join", weight=0.95)  # fmt: skip


def not_in_to_not_exists(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed, sound = tree.copy(), False, True
    for sc in scopes(new, catalog):
        for n in list(sc.local(exp.Not)):
            e = n.this
            if not isinstance(e, exp.In) or not isinstance(e.args.get("query"), exp.Subquery):
                continue
            sub = e.args["query"].this
            if not isinstance(sub, exp.Select) or len(sub.expressions) != 1 or any(sub.args.get(k) for k in ("group", "having", "limit", "distinct")):
                continue
            isc = Scope(sub, catalog)
            item = sub.expressions[0].unalias()
            inner, outer = isc.column(item), sc.column(e.this)
            if not inner or not outer:
                continue
            excluded = any(isinstance(c, exp.Not) and isinstance(c.this, exp.Is) and c.this.this.name == item.name and isinstance(c.this.expression, exp.Null) for c in isc.conjuncts())
            sound &= (not inner[2].nullable or excluded) and not outer[2].nullable
            body = sub.copy()
            inner_col = exp.column(item.name, inner[0])
            outer_col = e.this.copy() if e.this.table else exp.column(e.this.name, outer[0])
            if inner[0] == outer[0]:
                continue
            body.set("expressions", [lit(1)])
            set_where(body, [*Scope(body, catalog).conjuncts(), exp.EQ(this=inner_col, expression=outer_col)])
            n.replace(exp.Not(this=exp.Exists(this=body)))
            changed = True
    if changed:
        yield Rewrite("not_in_to_not_exists", "Use NOT EXISTS instead of NOT IN", new,
                      "NOT IN cannot become an anti-join because of its NULL rules, so the planner filters through a subplan. NOT EXISTS can.",
                      "Hash anti-join in place of a filtered subplan",
                      [] if sound else ["NOT IN returns no rows at all once the subquery yields a NULL, NOT EXISTS does not", "The subquery column is nullable"], sound=sound, weight=0.8)  # fmt: skip


def or_to_union(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    if not isinstance(tree, exp.Select) or any(tree.args.get(k) for k in ("group", "having", "distinct", "with_")) or any(has_aggregate(e) for e in tree.expressions):
        return
    sc = Scope(tree, catalog)
    conds = sc.conjuncts()
    ors = [c for c in conds if isinstance(c.unnest(), exp.Or)]
    if len(ors) != 1:
        return
    branches = list(ors[0].unnest().flatten())
    keys = {tuple(sorted({c.sql() for c in b.find_all(exp.Column)})) for b in branches}
    if len(branches) > 3 or len(keys) < 2:
        return
    rest = [c for c in conds if c is not ors[0]]
    order = tree.args.get("order")
    outputs = {e.alias_or_name for e in tree.expressions}
    if order and any(not isinstance(o.this, exp.Column) or o.this.name not in outputs for o in order.expressions):
        return

    def build(union_all: bool) -> exp.Expr:
        parts = []
        for i, b in enumerate(branches):
            s = tree.copy()
            for k in ("order", "limit", "offset"):
                s.set(k, None)
            extra = [exp.Not(this=exp.Is(this=exp.paren(p.copy()), expression=exp.Boolean(this=True))) for p in branches[:i]] if union_all else []
            set_where(s, [*rest, b, *extra])
            parts.append(s)
        u: exp.Expr = parts[0]
        for p in parts[1:]:
            u = exp.Union(this=u, expression=p, distinct=not union_all)
        if order:
            u.set("order", exp.Order(expressions=[exp.Ordered(this=exp.column(o.this.name), desc=o.args.get("desc"), nulls_first=o.args.get("nulls_first")) for o in order.expressions]))
        for k in ("limit", "offset"):
            if tree.args.get(k):
                u.set(k, tree.args[k].copy())
        return u

    yield Rewrite("or_to_union_all", "Split OR into UNION ALL branches", build(True),
                  "An OR over different columns rules out a single index scan. Each UNION ALL branch can use its own access path, and later branches exclude rows that earlier ones returned.",
                  "One index scan per branch", ["Scans the table once per branch when no suitable index exists"], weight=0.5)  # fmt: skip
    names = {e.name for e in tree.expressions if isinstance(e, exp.Column)}
    if not any(sc.unique_key_in(a, names) for a in sc.tables) or len(sc.tables) > 1:
        yield Rewrite("or_to_union", "Split OR into UNION branches", build(False),
                      "UNION removes the overlap between the branches without extra conditions. This assumes the original rows are already distinct.",
                      "One index scan per branch with simpler predicates", ["UNION also removes duplicates that the original returns"], sound=False, weight=0.45)  # fmt: skip


def distinct_rules(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    if not isinstance(tree, exp.Select) or not tree.args.get("distinct") or tree.args["distinct"].args.get("on") or tree.args.get("group"):
        return
    sc = Scope(tree, catalog)
    if not sc.tables or len(sc.tables) != len(sc.sources):
        return
    projected: dict[str, set[str]] = {}
    for e in tree.expressions:
        r = sc.column(e.unalias())
        if r:
            projected.setdefault(r[0], set()).add(r[2].name)
    keyed = {a for a in sc.tables if a in projected and sc.unique_key_in(a, projected[a])}
    joins = tree.args.get("joins") or []

    # A join is harmless when it goes to a unique key of the joined table.
    def many_to_one(j: exp.Join) -> bool:
        a = j.this.alias_or_name
        on = j.args.get("on")
        cols = {c.name for eq in (on.flatten() if isinstance(on, exp.And) else [on] if on else []) if isinstance(eq, exp.EQ) for c in (eq.this, eq.expression) if (r := sc.column(c)) and r[0] == a}
        return a in sc.tables and sc.unique_key_in(a, cols)

    base = tree.args["from_"].this.alias_or_name
    fanout = [j for j in joins if not many_to_one(j)]
    plain = tree.copy()
    plain.set("distinct", None)
    if base in keyed and not fanout:
        yield Rewrite("drop_redundant_distinct", "Remove a DISTINCT that cannot remove anything", plain,
                      "The select list contains a unique key and no join multiplies rows, so every row is distinct already.",
                      "Saves the sort or hash over the full result", weight=0.7)  # fmt: skip
        return
    if joins:
        yield Rewrite("drop_distinct", "Remove DISTINCT", plain, "If the join does not multiply rows, DISTINCT only adds a sort.",
                      "Saves the sort or hash over the full result", ["Returns duplicates when the join does multiply rows"], sound=False, weight=0.4)  # fmt: skip
    if len(projected) == 1 and len(joins) == 1 and not joins[0].side and fanout:
        keep = next(iter(projected))
        other = joins[0].this if joins[0].this.alias_or_name != keep else tree.args["from_"].this
        kept = tree.args["from_"].this if other is joins[0].this else joins[0].this
        order = tree.args.get("order")
        if (order and any((r := sc.column(c)) is None or r[0] != keep for c in order.find_all(exp.Column))) or joins[0].args.get("on") is None:
            return
        on = joins[0].args["on"]
        inner_conds = [*(on.flatten() if isinstance(on, exp.And) else [on])]
        outer_conds: list[exp.Expr] = []
        for c in sc.conjuncts():
            owners = {sc.alias_of(x) for x in c.find_all(exp.Column)}
            (outer_conds if owners == {keep} else inner_conds).append(c)
        body = exp.Select(expressions=[lit(1)])
        body.set("from_", exp.From(this=other.copy()))
        set_where(body, inner_conds)
        new = tree.copy()
        new.set("from_", exp.From(this=kept.copy()))
        new.set("joins", None)
        set_where(new, [*outer_conds, exp.Exists(this=body)])
        if keep in keyed:
            new.set("distinct", None)
        yield Rewrite("distinct_join_to_exists", "Replace DISTINCT over a join with EXISTS", new,
                      "The joined table is only used to test for a match, yet the join multiplies rows that DISTINCT then removes. EXISTS never creates them.",
                      "Semi-join instead of join plus deduplication", weight=0.85)  # fmt: skip


def having_to_where(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed = tree.copy(), False
    for sc in scopes(new, catalog):
        having, group = sc.select.args.get("having"), sc.select.args.get("group")
        if not having or not group or group.args.get("rollup") or group.args.get("cube") or group.args.get("grouping_sets"):
            continue
        keys = {g.sql() for g in group.expressions}
        conds = list(having.this.flatten()) if isinstance(having.this, exp.And) else [having.this]
        move = [c for c in conds if not c.find(exp.AggFunc) and not c.find(exp.Subquery) and all(x.sql() in keys for x in c.find_all(exp.Column))]
        if not move:
            continue
        stay = [c for c in conds if c not in move]
        set_where(sc.select, [*sc.conjuncts(), *move])
        sc.select.set("having", exp.Having(this=exp.and_(*[c.copy() for c in stay])) if stay else None)
        changed = True
    if changed:
        yield Rewrite("having_to_where", "Filter before grouping", new, "The HAVING condition only uses grouping columns, so it can remove rows before they are aggregated.",
                      "Aggregates fewer rows and exposes the filter to indexes", weight=0.7)  # fmt: skip


def union_to_union_all(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed = tree.copy(), False
    for u in new.find_all(exp.Union):
        if u.args.get("distinct"):
            u.set("distinct", False)
            changed = True
    if changed:
        yield Rewrite("union_to_union_all", "Use UNION ALL instead of UNION", new, "UNION sorts or hashes the combined result to remove duplicates. If the branches never overlap that work is wasted.",
                      "Saves the deduplication step", ["Returns duplicates when the branches overlap or repeat rows"], sound=False, weight=0.6)  # fmt: skip


def inline_cte(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, names = tree.copy(), []
    for c in new.find_all(exp.CTE):
        if c.args.get("materialized"):
            c.set("materialized", None)
            uses = sum(1 for t in new.find_all(exp.Table) if t.name == c.alias_or_name)
            if uses > 1:
                c.set("materialized", False)
            names.append(c.alias_or_name)
    if names:
        yield Rewrite("inline_cte", f"Let the planner inline {', '.join(names)}", new, "MATERIALIZED computes the whole CTE before any outer filter applies. Inlining lets the planner push filters down and use indexes.",
                      "Reads only the rows the outer query needs", weight=0.8)  # fmt: skip


def coalesce_predicate(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, null_match, changed = tree.copy(), False, False
    lossy = tree.copy()
    for target, keep_null in ((new, True), (lossy, False)):
        for sc in scopes(target, catalog):
            for eq in list(sc.local(exp.EQ)):
                f = eq.this
                if not isinstance(f, exp.Coalesce) or len(f.expressions) != 1 or not sc.column(f.this) or not isinstance(f.expressions[0], exp.Literal) or not isinstance(eq.expression, exp.Literal):
                    continue
                same = f.expressions[0] == eq.expression
                null_match |= same
                changed = True
                plain = exp.EQ(this=f.this.copy(), expression=eq.expression.copy())
                eq.replace(exp.paren(exp.or_(plain, exp.Is(this=f.this.copy(), expression=exp.Null()))) if same and keep_null else plain)
    if changed:
        yield Rewrite("coalesce_predicate", "Compare the column directly instead of through COALESCE", new, "COALESCE hides the column from indexes and statistics. The NULL case can be written out.",
                      "Better estimates and access to an index", weight=0.7)  # fmt: skip
        if null_match:
            yield Rewrite("coalesce_predicate_no_null", "Compare the column directly and drop the NULL case", lossy, "A single equality is easier to index than an OR with IS NULL. It assumes the column holds no NULLs.",
                          "Plain index equality lookup", ["Loses rows where the column is NULL"], sound=False, weight=0.55)  # fmt: skip


def cast_and_arithmetic(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, names, months = tree.copy(), [], False
    for sc in scopes(new, catalog):
        for cmp in list(sc.local(exp.EQ)) + [n for k in (exp.GT, exp.GTE, exp.LT, exp.LTE) for n in sc.local(k)]:
            left, right = cmp.this.unnest(), cmp.expression
            if isinstance(left, exp.Cast) and isinstance(cmp, exp.EQ) and left.to.is_type("text", "varchar") and (r := sc.column(left.this)) and r[2].type in ("integer", "bigint"):
                s = _string(right)
                if s and re.fullmatch(r"[1-9]\d{0,8}|0", s):
                    cmp.set("this", left.this.copy())
                    cmp.set("expression", lit(int(s)))
                    names.append(r[2].name)
            elif isinstance(left, exp.Mul | exp.Add | exp.Sub | exp.Div) and (r := sc.column(left.this)) and isinstance(right, exp.Literal | exp.Cast):
                k = left.expression
                numeric = r[2].type.startswith(("numeric", "integer", "bigint"))
                if isinstance(k, exp.Literal) and not k.is_string and numeric and float(k.this) > 0 and isinstance(right, exp.Literal):
                    if isinstance(left, exp.Div) and not r[2].type.startswith("numeric"):
                        continue  # integer division is not invertible
                    inverse = {exp.Mul: exp.Div, exp.Add: exp.Sub, exp.Sub: exp.Add, exp.Div: exp.Mul}[type(left)]
                    value: exp.Expr = exp.Cast(this=right.copy(), to=exp.DataType.build("numeric")) if inverse is exp.Div else right.copy()
                    cmp.set("expression", inverse(this=value, expression=k.copy()))
                elif isinstance(k, exp.Interval) and isinstance(left, exp.Add | exp.Sub) and r[2].type.startswith("timestamp"):
                    months |= str(k.args.get("unit") or k.sql()).upper().startswith(("MONTH", "YEAR"))
                    typed = exp.Cast(this=exp.Literal.string(_string(right) or ""), to=exp.DataType.build(r[2].type.split("(")[0].replace("timestamp with time zone", "timestamptz"), dialect="postgres"))
                    cmp.set("expression", (exp.Sub if isinstance(left, exp.Add) else exp.Add)(this=typed, expression=k.copy()))
                else:
                    continue
                cmp.set("this", left.this.copy())
                names.append(r[2].name)
    if names:
        yield Rewrite("isolate_column", f"Move the calculation away from {names[0]}", new, f"An expression around {names[0]} cannot use a plain index or column statistics. Applying the inverse to the constant leaves the column bare.",
                      "Index range scan and accurate estimates", ["Month arithmetic is not invertible at month ends"] if months else [], sound=not months, weight=0.75)  # fmt: skip


def case_folding(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, name = tree.copy(), None
    for sc in scopes(new, catalog):
        for eq in list(sc.local(exp.EQ)):
            if isinstance(eq.this, (exp.Lower, exp.Upper)) and (r := sc.column(eq.this.this)) and _string(eq.expression):
                function = "LOWER" if isinstance(eq.this, exp.Lower) else "UPPER"
                case = "lower" if function == "LOWER" else "upper"
                eq.set("this", eq.this.this.copy())
                name = r[2].name
    if name:
        yield Rewrite("drop_case_folding", f"Compare {name} without {function}()", new, f"If {name} is always stored in {case} case, {function}() is redundant and blocks a plain index.",
                      "Plain index equality lookup", [f"Misses rows stored with {'capital' if case == 'lower' else 'lower'} letters"], sound=False, weight=0.45)  # fmt: skip


def join_elimination(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new = tree.copy()
    for sc in scopes(new, catalog):
        if any(isinstance(e, exp.Star) for e in sc.select.expressions):
            continue
        for j in list(sc.select.args.get("joins") or []):
            a, on = j.this.alias_or_name, j.args.get("on")
            if j.side or a not in sc.tables or not isinstance(on, exp.EQ) or j.kind not in ("", "INNER"):
                continue
            uses = [c for c in sc.select.find_all(exp.Column) if c.table == a or (not c.table and sc.alias_of(c) == a)]
            left, right = sc.column(on.this), sc.column(on.expression)
            if len(uses) != 1 or not left or not right:
                continue
            (child, parent) = (left, right) if right[0] == a else (right, left)
            fk = next((f for f in child[1].foreign_keys if f.columns == [child[2].name] and f.ref_table == parent[1].name and f.ref_columns == [parent[2].name] and f.validated), None)
            if fk is None:
                continue
            sc.select.args["joins"].remove(j)
            if child[2].nullable:
                yield Rewrite("join_elimination_no_null_check", f"Remove the unused join to {parent[1].name} outright", new.copy(), f"No column of {parent[1].name} is used, so the join looks redundant. This assumes {child[2].name} is never NULL.",
                              f"Skips reading {parent[1].name} and the join", [f"The inner join also filters out rows whose {child[2].name} is NULL"], sound=False, weight=0.7)  # fmt: skip
                col = on.this if left is child else on.expression
                set_where(sc.select, [*sc.conjuncts(), exp.Not(this=exp.Is(this=col.copy(), expression=exp.Null()))])
            yield Rewrite("join_elimination", f"Remove the unused join to {parent[1].name}", new, f"No column of {parent[1].name} is used, and the foreign key {fk.name} guarantees exactly one match per row.",
                          f"Skips reading {parent[1].name} and the join", weight=0.75)  # fmt: skip
            return


def window_to_distinct_on(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new = tree.copy()
    for sc in scopes(new, catalog):
        frm = sc.select.args.get("from_")
        if not frm or not isinstance(frm.this, exp.Subquery) or sc.select.args.get("joins") or not isinstance(frm.this.this, exp.Select):
            continue
        inner = frm.this.this
        wins = [e for e in inner.expressions if isinstance(e, exp.Alias) and isinstance(e.this, exp.Window) and isinstance(e.this.this, exp.RowNumber)]
        if len(wins) != 1 or any(inner.args.get(k) for k in ("group", "order", "limit", "distinct")):
            continue
        rn, win = wins[0].alias, wins[0].this
        conds = sc.conjuncts()
        hit = next((c for c in conds if isinstance(c, exp.EQ) and isinstance(c.this, exp.Column) and c.this.name == rn and _number(c.expression) == 1), None)
        others = [x for x in sc.select.find_all(exp.Column) if x.name == rn and x.find_ancestor(exp.Select) is sc.select]
        part, order = win.args.get("partition_by"), win.args.get("order")
        if hit is None or len(others) != 1 or not part or not order or any(isinstance(e, exp.Star) for e in sc.select.expressions):
            continue
        inner.set("expressions", [e for e in inner.expressions if e is not wins[0]])
        inner.set("distinct", exp.Distinct(on=exp.Tuple(expressions=[p.copy() for p in part])))
        inner.set("order", exp.Order(expressions=[exp.Ordered(this=p.copy()) for p in part] + [o.copy() for o in order.expressions]))
        set_where(sc.select, [c for c in conds if c is not hit])
        yield Rewrite("window_to_distinct_on", "Pick one row per group with DISTINCT ON", new, "ROW_NUMBER() numbers every row and then discards all but the first of each group. DISTINCT ON keeps only the first and needs no numbering.",
                      "Drops the window step and can read an index in order", ["If the ordering has ties, either query may pick a different row"], weight=0.6)  # fmt: skip
        return


def drop_inner_order(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    new, changed = tree.copy(), False
    for sub in new.find_all(exp.Subquery, exp.CTE):
        s = sub.this
        if isinstance(s, exp.Select) and s.args.get("order") and not s.args.get("limit") and not (s.args.get("distinct") and s.args["distinct"].args.get("on")):
            outer = sub.find_ancestor(exp.Select)
            if outer and any(e.find(exp.GroupConcat, exp.ArrayAgg) for e in outer.expressions):
                continue  # the aggregate depends on input order
            s.set("order", None)
            changed = True
    if changed:
        yield Rewrite("drop_subquery_order", "Remove ORDER BY from a subquery", new, "The outer query does not preserve the order of its input, so sorting the subquery has no effect on the result.",
                      "Saves a full sort", weight=0.75)  # fmt: skip


def deferred_join(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    if not isinstance(tree, exp.Select) or not tree.args.get("offset") or not tree.args.get("limit") or tree.args.get("joins") or tree.args.get("group") or tree.args.get("distinct"):
        return
    sc = Scope(tree, catalog)
    if len(sc.tables) != 1 or not tree.args.get("order"):
        return
    alias, table = next(iter(sc.tables.items()))
    pk = next((i.columns for i in table.indexes if i.primary and len(i.columns) == 1), None)
    if not pk:
        return
    new = tree.copy()
    inner = exp.Select(expressions=[exp.column(pk[0], alias)])
    for k in ("from_", "where", "order", "limit", "offset"):
        if tree.args.get(k):
            inner.set(k, tree.args[k].copy())
            if k not in ("from_", "order"):
                new.set(k, None)
    for c in new.find_all(exp.Column):
        if not c.table:
            c.set("table", exp.to_identifier(alias))
    new.append("joins", exp.Join(this=exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier("page"))), on=exp.EQ(this=exp.column(pk[0], "page"), expression=exp.column(pk[0], alias))))
    yield Rewrite("deferred_join", "Find the page of keys first, then fetch the rows", new, "Deep OFFSET carries full rows through the sort only to skip them. Sorting just the keys moves much less data.",
                  "Smaller sort, and an index-only scan when the sort key is indexed", ["Rows with equal sort keys may land on a different page"], weight=0.6)  # fmt: skip


def eager_aggregation(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    if not isinstance(tree, exp.Select) or not (group := tree.args.get("group")) or tree.args.get("having") or tree.args.get("distinct"):
        return
    sc = Scope(tree, catalog)
    joins = tree.args.get("joins") or []
    if len(joins) != 1 or len(sc.tables) != 2 or joins[0].side or not isinstance(joins[0].args.get("on"), exp.EQ):
        return
    on = joins[0].args["on"]
    left, right = sc.column(on.this), sc.column(on.expression)
    if not left or not right:
        return
    gcols = [sc.column(g) for g in group.expressions]
    if any(g is None for g in gcols):
        return
    owners = {g[0] for g in gcols if g}
    if len(owners) != 1:
        return
    parent = owners.pop()
    (p, ch) = (left, right) if left[0] == parent else (right, left)
    if not sc.unique_key_in(parent, {p[2].name}) or p[2].name not in {g[2].name for g in gcols if g}:
        return
    aggs = [a for a in tree.find_all(exp.AggFunc)]
    if not aggs or any((x := sc.column(c)) is None or x[0] != ch[0] for a in aggs for c in a.find_all(exp.Column)) or any(a.find_ancestor(exp.Window) for a in aggs):
        return
    child_conds, parent_conds = [], []
    for c in sc.conjuncts():
        o = {sc.alias_of(x) for x in c.find_all(exp.Column)}
        if o == {ch[0]}:
            child_conds.append(c)
        elif o == {parent}:
            parent_conds.append(c)
        else:
            return
    new = tree.copy()
    child_src = joins[0].this if joins[0].this.alias_or_name == ch[0] else tree.args["from_"].this
    parent_src = tree.args["from_"].this if child_src is joins[0].this else joins[0].this
    seen: dict[str, str] = {}
    for a in list(new.find_all(exp.AggFunc)):
        name = seen.setdefault(a.sql(), f"v{len(seen) + 1}")
        parent_node = a.parent
        repl = exp.column(name, "g")
        if isinstance(parent_node, exp.Select):  # keep the output column name
            a.replace(exp.alias_(repl, a.key.lower()))
        else:
            a.replace(repl)
    uniq: dict[str, exp.Expr] = {}
    for a in aggs:
        uniq.setdefault(a.sql(), a)
    derived = exp.Select(expressions=[exp.alias_(exp.column(ch[2].name, ch[0]), "k")] + [exp.alias_(a.copy(), seen[s]) for s, a in uniq.items()])
    derived.set("from_", exp.From(this=child_src.copy()))
    set_where(derived, child_conds)
    derived.set("group", exp.Group(expressions=[exp.column(ch[2].name, ch[0])]))
    new.set("group", None)
    new.set("from_", exp.From(this=parent_src.copy()))
    new.set("joins", [exp.Join(this=exp.Subquery(this=derived, alias=exp.TableAlias(this=exp.to_identifier("g"))), on=exp.EQ(this=exp.column("k", "g"), expression=exp.column(p[2].name, parent)))])
    set_where(new, parent_conds)
    yield Rewrite("eager_aggregation", f"Aggregate {ch[1].name} before joining", new, f"The query joins every {ch[1].name} row and then groups by columns of {sc.tables[parent].name}. Grouping first shrinks the join input to one row per key.",
                  "Fewer rows in the join and a cheaper grouping key", weight=0.65)  # fmt: skip


def materialize_count_distinct(tree: exp.Expr, catalog: Catalog) -> Iterator[Rewrite]:
    if not isinstance(tree, exp.Select) or len(tree.expressions) != 1 or any(tree.args.get(k) for k in ("group", "having", "order", "limit", "with_")):
        return
    e = tree.expressions[0]
    c = e.unalias()
    if not isinstance(c, exp.Count) or not isinstance(c.this, exp.Distinct) or len(c.this.expressions) != 1:
        return
    x = c.this.expressions[0]
    inner = tree.copy()
    inner.set("expressions", [exp.alias_(x.copy(), "x")])
    inner.set("distinct", exp.Distinct())
    new = exp.Select(expressions=[exp.alias_(exp.Count(this=exp.column("x", "d"), big_int=True), e.alias or "count")])
    new.set("from_", exp.From(this=exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier("d")))))
    yield Rewrite("count_distinct_subquery", "Deduplicate in a subquery and count the result", new, "COUNT(DISTINCT) always sorts its input on one process. A DISTINCT subquery can hash, run in parallel and use an index.",
                  "Hash aggregate in place of a full sort", weight=0.7)  # fmt: skip


RULES: list[Rule] = [
    decorrelate, count_to_exists, sargable_dates, not_in_to_not_exists, distinct_rules, inline_cte, having_to_where, union_to_union_all, or_to_union, coalesce_predicate,
    cast_and_arithmetic, case_folding, join_elimination, window_to_distinct_on, drop_inner_order, deferred_join, eager_aggregation, materialize_count_distinct,
]  # fmt: skip


def propose(tree: exp.Expr, catalog: Catalog) -> list[Rewrite]:
    out: list[Rewrite] = []
    for rule in RULES:
        out.extend(rule(tree, catalog))
    return out
