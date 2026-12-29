"""Write-cost measurement for new indexes.

Statements are generated from the catalog, so this works for any schema. Each statement runs in a transaction
that is rolled back. The "before" side drops the new indexes inside its own transaction, which makes it
possible to alternate both sides in one database.
"""

import statistics
from collections.abc import Callable

import psycopg
from psycopg import sql

from provenquery.domain.models import Storage, WriteImpact, WriteOp
from provenquery.experiments.sandbox import Conn
from provenquery.inspection.catalog import Catalog, Table

NUMERIC = ("integer", "bigint", "smallint")


def key_column(t: Table) -> str | None:
    pk = next((i for i in t.indexes if i.primary), None)
    if pk and len(pk.columns) == 1 and (c := t.column(pk.columns[0])) and c.type in NUMERIC:
        return pk.columns[0]
    return None


def copy_rows_sql(t: Table, where: str = "true", limit: int = 1000) -> str | None:
    """INSERT that duplicates existing rows under fresh keys, or None when the schema rules that out."""
    key = key_column(t)
    if key is None:
        return None
    unique = [s for s in t.unique_sets() if s != {key}]
    if any(len(s) > 1 for s in unique):
        return None
    single = {next(iter(s)) for s in unique}
    exprs = []
    for c in t.columns:
        q = f's."{c.name}"'
        if c.name == key:
            exprs.append(f'(SELECT max("{key}") FROM "{t.name}") + s.pq_rn')
        elif c.name in single:
            if c.type in NUMERIC:
                exprs.append(f'(SELECT max("{c.name}") FROM "{t.name}") + s.pq_rn')
            elif c.type == "text" or c.type.startswith("character varying"):
                exprs.append(f"{q} || '-pq' || s.pq_rn")
            else:
                return None
        else:
            exprs.append(q)
    cols = ", ".join(f'"{c.name}"' for c in t.columns)
    return (f'INSERT INTO "{t.name}" ({cols}) OVERRIDING SYSTEM VALUE SELECT {", ".join(exprs)} '
            f'FROM (SELECT *, row_number() OVER (ORDER BY "{key}") AS pq_rn FROM "{t.name}" WHERE {where} ORDER BY "{key}" LIMIT {limit}) s')  # fmt: skip


def statements(t: Table, catalog: Catalog, touched: list[str], rows: int) -> dict[str, tuple[list[str], str]]:
    """op -> (setup statements, measured statement)."""
    key = key_column(t)
    out: dict[str, tuple[list[str], str]] = {}
    if key is None:
        return out
    insert = copy_rows_sql(t, limit=rows)
    referenced = [(o, fk) for o in catalog.tables.values() for fk in o.foreign_keys if fk.ref_table == t.name]
    if insert:
        out["insert"] = ([], insert)
        # Deleting a referenced row scans every child without an index on the key, so use fewer rows there.
        n = rows if all(o.has_index_prefix(fk.columns) for o, fk in referenced) else 10
        out["delete"] = ([insert], f'DELETE FROM "{t.name}" WHERE "{key}" > (SELECT max("{key}") - {n} FROM "{t.name}")')
    elif not referenced:
        cols = ", ".join(f'"{c.name}"' for c in t.columns)
        sample = f'CREATE TEMP TABLE pq_rows ON COMMIT DROP AS SELECT * FROM "{t.name}" ORDER BY "{key}" LIMIT {rows}'
        delete = f'DELETE FROM "{t.name}" WHERE "{key}" IN (SELECT "{key}" FROM pq_rows)'
        out["insert"] = ([sample, delete], f'INSERT INTO "{t.name}" ({cols}) OVERRIDING SYSTEM VALUE SELECT {cols} FROM pq_rows')
        out["delete"] = ([sample], delete)
    unique_cols = {c for s in t.unique_sets() for c in s}
    # Update an indexed column to a different value: the worst case, because it also rules out HOT updates.
    col = next((c for c in touched if c not in unique_cols and t.column(c)), None) or next((c.name for c in t.columns if c.name not in unique_cols), None)
    if col:
        out["update"] = ([], f'UPDATE "{t.name}" x SET "{col}" = s.v FROM (SELECT "{key}" AS k, lag("{col}", 1, "{col}") OVER (ORDER BY "{key}") AS v '
                             f'FROM "{t.name}" ORDER BY "{key}" LIMIT {rows}) s WHERE x."{key}" = s.k')  # fmt: skip
    return out


def _timed(conn: Conn, setup: list[str], stmt: str, drop: list[str]) -> tuple[float, int]:
    with conn.transaction(force_rollback=True):
        for name in drop:
            conn.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(name)))
        for s in setup:
            conn.execute(s)  # type: ignore[arg-type]
        d = conn.execute(f"EXPLAIN (ANALYZE, WAL, TIMING OFF, FORMAT JSON) {stmt}").fetchone()[0][0]  # type: ignore[arg-type, index]
    return d["Execution Time"], int(d["Plan"].get("WAL Bytes", 0))


def impact(conn: Conn, catalog: Catalog, new_indexes: dict[str, list[tuple[str, list[str]]]], check: Callable[[], None], rows: int = 1000, runs: int = 9) -> WriteImpact:
    """new_indexes maps a table to the (name, columns) of the indexes the candidate added."""
    ops: list[WriteOp] = []
    for table, indexes in new_indexes.items():
        t = catalog.tables[table]
        touched = [c for _, cols in indexes for c in cols]
        names = [n for n, _ in indexes]
        for op, (setup, stmt) in statements(t, catalog, touched, rows).items():
            before: list[tuple[float, int]] = []
            after: list[tuple[float, int]] = []
            try:
                for i in range(runs + 1):
                    check()
                    pair = [(before, names), (after, [])]
                    for bucket, drop in pair if i % 2 == 0 else reversed(pair):
                        r = _timed(conn, setup, stmt, drop)
                        if i > 0:  # the first round warms the cache
                            bucket.append(r)
            except (psycopg.errors.IntegrityError, psycopg.errors.CheckViolation):
                continue
            b, a = statistics.median(x[0] for x in before), statistics.median(x[0] for x in after)
            ops.append(WriteOp(table=table, op=op, rows=rows if "- 10 FROM" not in stmt else 10, baseline_ms=round(b, 3), candidate_ms=round(a, 3),  # type: ignore[arg-type]
                               regression_pct=round(100 * (a / b - 1), 1), baseline_wal_bytes=int(statistics.median(x[1] for x in before)),
                               candidate_wal_bytes=int(statistics.median(x[1] for x in after))))  # fmt: skip
    return WriteImpact(ops=ops, worst_regression_pct=max((o.regression_pct for o in ops), default=0.0), runs=runs)


def storage(conn: Conn, new_indexes: dict[str, list[tuple[str, list[str]]]], build_ms: float) -> Storage:
    details, total, tables = [], 0, 0
    for table, indexes in new_indexes.items():
        tables += conn.execute("SELECT pg_relation_size(%s::regclass)", (f'"{table}"',)).fetchone()[0]  # type: ignore[index]
        for name, _ in indexes:
            size, definition = conn.execute("SELECT pg_relation_size(%s::regclass), pg_get_indexdef(%s::regclass)", (f'"{name}"', f'"{name}"')).fetchone()  # type: ignore[misc]
            total += size
            details.append({"name": name, "table": table, "bytes": size, "definition": definition})
    return Storage(index_bytes=total, table_bytes=tables, overhead_pct=round(100 * total / tables, 1) if tables else 0, build_ms=round(build_ms, 1), indexes=details)
