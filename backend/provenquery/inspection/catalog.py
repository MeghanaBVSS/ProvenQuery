"""Schema, index and statistics snapshot of a database, read through a read-only connection."""

import hashlib
from typing import Any

import psycopg

from provenquery.domain.models import Model


class Column(Model):
    name: str
    type: str
    nullable: bool
    identity: bool = False
    n_distinct: float | None = None
    null_frac: float | None = None
    common_vals: list[str] = []
    common_freqs: list[float] = []
    avg_width: int | None = None


class Index(Model):
    name: str
    definition: str
    columns: list[str]
    unique: bool
    primary: bool
    partial: bool
    expression: bool
    bytes: int


class ForeignKey(Model):
    name: str
    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    validated: bool


class Table(Model):
    name: str
    rows: float
    bytes: int
    columns: list[Column]
    indexes: list[Index] = []
    foreign_keys: list[ForeignKey] = []

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)

    def unique_sets(self) -> list[set[str]]:
        return [set(i.columns) for i in self.indexes if i.unique and not i.partial and not i.expression]

    def has_index_prefix(self, cols: list[str]) -> bool:
        return any(not i.partial and not i.expression and i.columns[: len(cols)] == cols for i in self.indexes)


class Catalog(Model):
    tables: dict[str, Table]
    server_version: str
    fingerprint: str
    database_bytes: int


def load(conn: psycopg.Connection[Any]) -> Catalog:
    tables: dict[str, Table] = {}
    for name, rows, size in conn.execute(
        """SELECT c.relname, greatest(c.reltuples, 0), pg_relation_size(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY 1"""
    ).fetchall():
        tables[name] = Table(name=name, rows=float(rows), bytes=size, columns=[])
    for t, col, typ, nullable, identity, nd, nf, vals, freqs, width in conn.execute(
        """SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull,
                  a.attidentity <> '' OR pg_get_expr(d.adbin, d.adrelid) LIKE 'nextval(%',
                  s.n_distinct, s.null_frac, s.most_common_vals::text::text[], s.most_common_freqs, s.avg_width
           FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
           LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
           LEFT JOIN pg_stats s ON s.schemaname = 'public' AND s.tablename = c.relname AND s.attname = a.attname
           WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY c.relname, a.attnum"""
    ).fetchall():
        tables[t].columns.append(
            Column(name=col, type=typ, nullable=nullable, identity=bool(identity), n_distinct=nd, null_frac=nf,
                   common_vals=(vals or [])[:10], common_freqs=[round(f, 5) for f in (freqs or [])[:10]], avg_width=width)
        )  # fmt: skip
    for t, name, definition, cols, unique, primary, partial, expression, size in conn.execute(
        """SELECT c.relname, i.relname, pg_get_indexdef(x.indexrelid),
                  ARRAY(SELECT a.attname::text FROM unnest(x.indkey::int2[]) WITH ORDINALITY k(attnum, ord) JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
                        WHERE k.ord <= x.indnkeyatts ORDER BY k.ord),
                  x.indisunique, x.indisprimary, x.indpred IS NOT NULL, x.indexprs IS NOT NULL, pg_relation_size(i.oid)
           FROM pg_index x JOIN pg_class c ON c.oid = x.indrelid JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'public' ORDER BY 1, 2"""
    ).fetchall():
        if t in tables:
            tables[t].indexes.append(Index(name=name, definition=definition, columns=list(cols), unique=unique, primary=primary, partial=partial, expression=expression, bytes=size))
    for t, name, cols, ref, ref_cols, validated in conn.execute(
        """SELECT c.relname, k.conname, ARRAY(SELECT attname::text FROM unnest(k.conkey) WITH ORDINALITY x(n, o) JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = x.n ORDER BY o),
                  r.relname, ARRAY(SELECT attname::text FROM unnest(k.confkey) WITH ORDINALITY x(n, o) JOIN pg_attribute a ON a.attrelid = k.confrelid AND a.attnum = x.n ORDER BY o), k.convalidated
           FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_class r ON r.oid = k.confrelid JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE k.contype = 'f' AND n.nspname = 'public' ORDER BY 1, 2"""
    ).fetchall():
        if t in tables:
            tables[t].foreign_keys.append(ForeignKey(name=name, columns=list(cols), ref_table=ref, ref_columns=list(ref_cols), validated=validated))
    structure = "|".join(
        f"{t.name}({','.join(f'{c.name}:{c.type}:{c.nullable}' for c in t.columns)})[{','.join(sorted(i.definition for i in t.indexes))}]" for t in tables.values()
    )
    version, size = conn.execute("SELECT current_setting('server_version'), pg_database_size(current_database())").fetchone()  # type: ignore[misc]
    return Catalog(tables=tables, server_version=version, fingerprint=hashlib.sha256(structure.encode()).hexdigest()[:16], database_bytes=size)
