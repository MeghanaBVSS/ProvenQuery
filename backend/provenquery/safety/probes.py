"""Adversarial equivalence probes.

Two different queries often agree on the data at hand: NOT IN and NOT EXISTS match until the first NULL shows
up. Each probe moves the sandbox to another state that the schema allows, compares the queries there and rolls
back. Since constraints stay in force, a mismatch is a true counterexample and not an artefact.
"""

from collections.abc import Callable

import psycopg
import sqlglot
from sqlglot import exp

from provenquery.domain.models import ProbeResult
from provenquery.experiments.sandbox import Conn
from provenquery.experiments.writes import copy_rows_sql
from provenquery.inspection.catalog import Catalog
from provenquery.safety.equivalence import compare
from provenquery.sqlanalysis.text import base_tables

COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)


def _literal(e: exp.Expr | None) -> str | None:
    if isinstance(e, exp.Cast):
        return _literal(e.this)
    if isinstance(e, exp.Literal):
        return e.sql(dialect="postgres")
    return None


def _comparisons(trees: list[exp.Expr], catalog: Catalog, tables: list[str]) -> list[tuple[str, str, str, bool]]:
    """(table, column, literal, is_equality) for every column compared with a constant."""
    out: list[tuple[str, str, str, bool]] = []
    for tree in trees:
        for node in tree.find_all(*COMPARISONS, exp.Between, exp.In):
            col = node.this
            if isinstance(node, exp.Between):
                lits = [_literal(node.args.get("low")), _literal(node.args.get("high"))]
            elif isinstance(node, exp.In):
                lits = [_literal(node.expressions[0])] if node.expressions else []
            else:
                lits = [_literal(node.expression)]
                if not isinstance(col, exp.Column):
                    col, lits = node.expression, [_literal(node.this)]
            if not isinstance(col, exp.Column):
                continue
            alias = {t.alias_or_name: t.name for t in tree.find_all(exp.Table)}
            owners = [alias[col.table]] if col.table in alias else [t for t in tables if catalog.tables.get(t) and catalog.tables[t].column(col.name)]
            for t in owners:
                if t in catalog.tables and catalog.tables[t].column(col.name):
                    out.extend((t, col.name, v, isinstance(node, exp.EQ | exp.In)) for v in lits if v)
    return list(dict.fromkeys(out))


class Prober:
    def __init__(self, conn: Conn, catalog: Catalog, original: str, candidate: str, check: Callable[[], None]) -> None:
        self.conn, self.catalog, self.original, self.candidate, self.check = conn, catalog, original, candidate, check
        trees = [sqlglot.parse_one(q, read="postgres") for q in (original, candidate)]
        self.tables = [t for t in dict.fromkeys(base_tables(trees[0]) + base_tables(trees[1])) if t in catalog.tables]
        self.columns = {c.name for tree in trees for c in tree.find_all(exp.Column)}
        self.star = any(tree.find(exp.Star) for tree in trees)
        self.comparisons = _comparisons(trees, catalog, self.tables)

    def _sample(self, table: str, salt: str, skip: str | None = None) -> str:
        """ctids of a deterministic sample, half of it aimed at rows the query's constants select."""
        n = int(max(50, min(2000, self.catalog.tables[table].rows * 0.01)))
        focus = [f'"{c}" = {v}' for t, c, v, eq in self.comparisons if t == table and eq and c != skip]
        rnd = f"SELECT ctid FROM \"{table}\" {{w}} ORDER BY hashtext(ctid::text || '{salt}') LIMIT {n // 2}"
        parts = [f"({rnd.format(w='')})"]
        parts += [f"({rnd.format(w=f'WHERE {p}')})" for p in focus[:2]]
        return " UNION ".join(parts)

    def _apply(self, stmts: list[tuple[str, str]]) -> list[str]:
        """Run each mutation in its own savepoint. One that a constraint rejects is skipped: that state is impossible."""
        done = []
        for label, stmt in stmts:
            self.check()
            try:
                with self.conn.transaction():
                    n = self.conn.execute(stmt).rowcount  # type: ignore[arg-type]
                if n:
                    done.append(f"{label} ({n:,} rows)" if n > 0 else label)
            except (psycopg.errors.IntegrityError, psycopg.errors.DataError, psycopg.errors.UndefinedFunction, psycopg.errors.DatatypeMismatch):
                continue
        return done

    def null_injection(self) -> list[tuple[str, str]]:
        return [
            (f"{t}.{c.name} = NULL", f'UPDATE "{t}" SET "{c.name}" = NULL WHERE ctid IN ({self._sample(t, c.name, c.name)})')
            for t in self.tables for c in self.catalog.tables[t].columns if c.nullable and (c.name in self.columns or self.star)
        ][:8]  # fmt: skip

    def duplicate_rows(self) -> list[tuple[str, str]]:
        out = []
        for t in self.tables:
            focus = next((f'"{c}" = {v}' for tt, c, v, eq in self.comparisons if tt == t and eq), "true")
            for where in dict.fromkeys(["true", focus]):
                if stmt := copy_rows_sql(self.catalog.tables[t], where, 300):
                    out.append((f"duplicate {t}", stmt))
        return out

    def missing_children(self) -> list[tuple[str, str]]:
        referenced = {fk.ref_table for t in self.catalog.tables.values() for fk in t.foreign_keys}
        return [
            (f"delete {t} of sampled {fk.ref_table}", f'DELETE FROM "{t}" WHERE "{fk.columns[0]}" IN (SELECT "{fk.columns[0]}" FROM "{t}" WHERE ctid IN ({self._sample(t, "del")}))')
            for t in self.tables if t not in referenced for fk in self.catalog.tables[t].foreign_keys if len(fk.columns) == 1
        ][:3]  # fmt: skip

    def boundary_values(self) -> list[tuple[str, str]]:
        return [(f"{t}.{c} = {v}", f'UPDATE "{t}" SET "{c}" = {v} WHERE ctid IN ({self._sample(t, c + v[:20].replace(chr(39), ""), c)})') for t, c, v, _ in self.comparisons][:8]

    def _run(self, name: str, description: str, stmts: list[tuple[str, str]]) -> ProbeResult | None:
        if not stmts:
            return None
        with self.conn.transaction(force_rollback=True):
            applied = self._apply(stmts)
            if not applied:
                return None
            try:
                with self.conn.transaction():
                    r = compare(self.conn, self.original, self.candidate, samples=False)
            except psycopg.errors.QueryCanceled:
                self.check()
                return ProbeResult(name=name, description=description, applied=applied, passed=False, error="timed out")
            except psycopg.Error as e:
                return ProbeResult(name=name, description=description, applied=applied, passed=False, error=str(e).splitlines()[0])
        return ProbeResult(name=name, description=description, applied=applied, passed=r.verdict == "equivalent", orig_rows=r.orig_rows, cand_rows=r.cand_rows,
                           missing=r.missing_rows, extra=r.extra_rows, error=r.reason if r.verdict != "equivalent" and not (r.missing_rows or r.extra_rows) else None)  # fmt: skip

    def run(self) -> list[ProbeResult]:
        plan: list[tuple[str, str, list[tuple[str, str]]]] = [
            ("null_injection", "Sets nullable columns the query uses to NULL on a sample of rows", self.null_injection()),
            ("duplicate_rows", "Adds copies of existing rows under new keys", self.duplicate_rows()),
            ("missing_children", "Deletes child rows so that some parents have none", self.missing_children()),
            ("boundary_values", "Moves columns onto the exact constants the query compares with", self.boundary_values()),
        ]
        plan += [(f"empty_{t}", f"Empties {t} and everything that references it", [(f"truncate {t}", f'TRUNCATE "{t}" CASCADE')]) for t in self.tables[:4]]
        out = []
        for name, desc, stmts in plan:
            self.check()
            if (r := self._run(name, desc, stmts)) is not None:
                out.append(r)
                if not r.passed and not r.error:
                    break  # one counterexample is enough
        return out
