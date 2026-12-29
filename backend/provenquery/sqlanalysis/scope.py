"""Column resolution within one SELECT."""

from collections.abc import Iterator
from dataclasses import dataclass

from sqlglot import exp

from provenquery.inspection.catalog import Catalog, Column, Table


@dataclass
class Scope:
    select: exp.Select
    catalog: Catalog

    @property
    def sources(self) -> list[exp.Expr]:
        frm = self.select.args.get("from_")
        joins = self.select.args.get("joins") or []
        return ([frm.this] if frm else []) + [j.this for j in joins]

    @property
    def tables(self) -> dict[str, Table]:
        """alias -> catalog table, for plain table sources only."""
        return {s.alias_or_name: self.catalog.tables[s.name] for s in self.sources if isinstance(s, exp.Table) and s.name in self.catalog.tables and not self._is_cte(s.name)}

    def _is_cte(self, name: str) -> bool:
        root = self.select.root()
        return any(c.alias_or_name == name for c in root.find_all(exp.CTE))

    def alias_of(self, col: exp.Column) -> str | None:
        """Alias of the local table a column belongs to, or None for outer and derived columns."""
        if col.table:
            return col.table if col.table in self.tables else None
        owners = [a for a, t in self.tables.items() if t.column(col.name)]
        return owners[0] if len(owners) == 1 else None

    def column(self, col: exp.Expr | None) -> tuple[str, Table, Column] | None:
        if not isinstance(col, exp.Column) or (a := self.alias_of(col)) is None:
            return None
        t = self.tables[a]
        c = t.column(col.name)
        return (a, t, c) if c else None

    def local(self, node_type: type[exp.Expr]) -> Iterator[exp.Expr]:
        """Nodes of this SELECT that are not inside a nested query."""
        for n in self.select.find_all(node_type):
            if n.find_ancestor(exp.Select) is self.select and n is not self.select:
                yield n

    def conjuncts(self) -> list[exp.Expr]:
        where = self.select.args.get("where")
        return list(where.this.flatten()) if where and isinstance(where.this, exp.And) else [where.this] if where else []

    def join_conjuncts(self) -> list[exp.Expr]:
        out: list[exp.Expr] = []
        for j in self.select.args.get("joins") or []:
            on = j.args.get("on")
            if on is not None:
                out.extend(on.flatten() if isinstance(on, exp.And) else [on])
        return out

    def unique_key_in(self, alias: str, names: set[str]) -> bool:
        return any(u <= names and all((c := self.tables[alias].column(n)) and not c.nullable for n in u) for u in self.tables[alias].unique_sets())


def scopes(tree: exp.Expr, catalog: Catalog) -> list[Scope]:
    return [Scope(s, catalog) for s in tree.find_all(exp.Select)]


def has_aggregate(e: exp.Expr) -> bool:
    return any(a.find_ancestor(exp.Window) is None and a.find_ancestor(exp.Select) is e.find_ancestor(exp.Select) for a in e.find_all(exp.AggFunc))


def set_where(select: exp.Select, conds: list[exp.Expr]) -> None:
    select.set("where", exp.Where(this=exp.and_(*[c.copy() for c in conds], copy=False)) if conds else None)
