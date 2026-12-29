"""Decides whether two queries return the same result. Pure SQL and code: no model is consulted.

Results are compared as multisets with EXCEPT ALL, which counts duplicates and treats NULLs as equal, and as
sequences when the original has an ORDER BY. Ties and LIMIT are handled explicitly, because a query without
a total order has more than one correct answer.
"""

from itertools import zip_longest

import psycopg
import sqlglot
from sqlglot import exp

from provenquery.domain.models import Equivalence
from provenquery.experiments.sandbox import Conn
from provenquery.sqlanalysis.text import clean
from provenquery.sqlanalysis.validator import volatile_functions

FLOATS = {700, 701}
TEXT_COMPARED = {114, 142, 600, 601, 602, 603, 604, 628, 718}  # json, xml and geometry have no usable equality
MAX_ORDER_ROWS = 1_000_000
SAMPLE = 5


def _columns(conn: Conn, sql: str) -> list[tuple[str, int]]:
    cur = conn.execute(f"SELECT * FROM (\n{clean(sql)}\n) pq LIMIT 0", binary=True)  # type: ignore[arg-type]
    return [(d.name, d.type_code) for d in cur.description or []]


def _wrap(sql: str, types: list[int]) -> str:
    names = [f"c{i}" for i in range(len(types))]
    exprs = [f"{n}::real" if t in FLOATS else f"{n}::text" if t in TEXT_COMPARED else n for n, t in zip(names, types, strict=True)]
    return f"SELECT {', '.join(f'{e} AS {n}' for e, n in zip(exprs, names, strict=True))} FROM (\n{clean(sql)}\n) pq({', '.join(names)})"


def _strip_limit(tree: exp.Expr) -> str | None:
    if not (tree.args.get("limit") or tree.args.get("offset")):
        return None
    t = tree.copy()
    t.set("limit", None)
    t.set("offset", None)
    return t.sql(dialect="postgres")


def order_positions(tree: exp.Expr) -> list[int] | None:
    """Output positions of the outer ORDER BY keys. [] without ORDER BY, None if a key is not in the output."""
    order = tree.args.get("order")
    if not order:
        return []
    if not isinstance(tree, exp.Select):
        selects = tree.selects if isinstance(tree, exp.Query) else []
    else:
        selects = tree.expressions
    if any(isinstance(s, exp.Star) or (isinstance(s, exp.Column) and isinstance(s.this, exp.Star)) for s in selects):
        return None
    out = []
    for item in order.expressions:
        key = item.this if isinstance(item, exp.Ordered) else item
        if isinstance(key, exp.Literal) and not key.is_string:
            out.append(int(key.this) - 1)
            continue
        pos = next((i for i, s in enumerate(selects) if s.alias_or_name and isinstance(key, exp.Column) and not key.table and s.alias_or_name == key.name), None)
        if pos is None:
            pos = next((i for i, s in enumerate(selects) if (s.this if isinstance(s, exp.Alias) else s) == key), None)
        if pos is None and isinstance(key, exp.Column):
            pos = next((i for i, s in enumerate(selects) if isinstance(s, exp.Column) and s.name == key.name and (not s.table or not key.table)), None)
        if pos is None:
            return None
        out.append(pos)
    return out


def _sequences(conn: Conn, a: str, b: str, keys: list[int]) -> tuple[bool, bool, int]:
    """(rows identical in order, sort keys identical in order, rows seen)."""
    same = keys_same = True
    n = 0
    with conn.transaction(), conn.cursor("pq_a") as ca, conn.cursor("pq_b") as cb:
        ca.itersize = cb.itersize = 5000
        ca.execute(a)  # type: ignore[arg-type]
        cb.execute(b)  # type: ignore[arg-type]
        for x, y in zip_longest(ca, cb):
            n += 1
            if x != y:
                same = False
                if x is None or y is None or any(x[k] != y[k] for k in keys):
                    keys_same = False
                    break
    return same, keys_same, n


def compare(conn: Conn, original: str, candidate: str, *, samples: bool = True) -> Equivalence:
    """Compare on the data currently visible to conn."""
    tree = sqlglot.parse_one(original, read="postgres")
    same_sql = clean(original) == clean(candidate)
    if vol := volatile_functions(tree) or volatile_functions(sqlglot.parse_one(candidate, read="postgres")):
        return Equivalence(verdict="unverifiable", method="static", reason=f"Uses volatile function {', '.join(vol)}()")
    co, cc = _columns(conn, original), _columns(conn, candidate)
    names = [n for n, _ in co]
    if [t for _, t in co] != [t for _, t in cc] or names != [n for n, _ in cc]:
        return Equivalence(verdict="different", method="schema", columns=names, reason=f"Output columns changed from {names} to {[n for n, _ in cc]}" if names != [n for n, _ in cc] else "Output column types changed")
    types = [t for _, t in co]
    a, b = _wrap(original, types), _wrap(candidate, types)
    try:
        n_o, n_c, missing, extra = conn.execute(
            f"""WITH o AS MATERIALIZED ({a}), c AS MATERIALIZED ({b})
            SELECT (SELECT count(*) FROM o), (SELECT count(*) FROM c), (SELECT count(*) FROM (TABLE o EXCEPT ALL TABLE c) x), (SELECT count(*) FROM (TABLE c EXCEPT ALL TABLE o) x)""",  # type: ignore[arg-type]
            binary=True,
        ).fetchone()  # type: ignore[misc]
    except psycopg.errors.UndefinedFunction as e:
        return Equivalence(verdict="unverifiable", method="multiset", columns=names, reason=f"A column type has no equality: {str(e).splitlines()[0]}")
    result = Equivalence(verdict="equivalent", method="multiset (EXCEPT ALL)", orig_rows=n_o, cand_rows=n_c, missing_rows=missing, extra_rows=extra, columns=names)
    ordered = bool(tree.args.get("order"))
    keys = order_positions(tree)

    if missing or extra:
        unlimited = _strip_limit(tree)
        if unlimited and n_o == n_c:
            # Without a total order LIMIT may pick different, equally valid rows. Accept them only if they really
            # belong to the unlimited result and the visible sort keys still agree position by position.
            stray = conn.execute(f"WITH o AS MATERIALIZED ({_wrap(unlimited, types)}), c AS MATERIALIZED ({b}) SELECT count(*) FROM (TABLE c EXCEPT ALL TABLE o) x").fetchone()[0]  # type: ignore[arg-type, index]
            if stray == 0 and ordered and keys:
                _, keys_same, _ = _sequences(conn, a, b, keys)
                if keys_same:
                    result.ordering, result.reason = "ties_only", "Rows differ only among ties at the LIMIT boundary, where the original is itself ambiguous"
                    return result
            if stray == 0 and not ordered:
                result.reason = "LIMIT without ORDER BY: both results are valid subsets of the unlimited result"
                return result
            if stray == 0 and same_sql:
                result.ordering, result.reason = "ties_only", "The SQL is unchanged and its ORDER BY does not define a total order"
                return result
        result.verdict = "different"
        result.reason = f"{missing:,} rows missing and {extra:,} unexpected rows, out of {n_o:,}"
        if samples:
            q = "WITH o AS MATERIALIZED ({a}), c AS MATERIALIZED ({b}) SELECT * FROM (TABLE {x} EXCEPT ALL TABLE {y}) d LIMIT {n}"
            for attr, x, y in (("missing_sample", "o", "c"), ("extra_sample", "c", "o")):
                rows = conn.execute(q.format(a=a, b=b, x=x, y=y, n=SAMPLE)).fetchall()  # type: ignore[arg-type]
                setattr(result, attr, [[v if v is None or isinstance(v, bool | int) else str(v)[:120] for v in r] for r in rows])
        return result

    if ordered:
        if n_o > MAX_ORDER_ROWS:
            result.verdict, result.ordering, result.reason = "unverifiable", "unverifiable", f"Too many rows ({n_o:,}) to compare the ordering"
            return result
        same, keys_same, _ = _sequences(conn, a, b, keys or [])
        if same:
            result.ordering = "identical"
        elif same_sql or (keys and keys_same):
            result.ordering, result.reason = "ties_only", "Order differs only between rows with equal sort keys"
        elif keys is None:
            result.verdict, result.ordering, result.reason = "unverifiable", "unverifiable", "The order differs and the sort key is not part of the output"
        else:
            result.verdict, result.ordering, result.reason = "different", "different", "The same rows come back in a different order"
    return result

