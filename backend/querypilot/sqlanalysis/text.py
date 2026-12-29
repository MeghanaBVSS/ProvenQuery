"""Small helpers for handling SQL text and trees."""

import hashlib

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType


def clean(sql: str) -> str:
    """The statement without trailing semicolons or comments, safe to embed in parentheses."""
    tokens = [t for t in sqlglot.tokenize(sql, read="postgres") if t.token_type != TokenType.SEMICOLON]
    return sql[tokens[0].start : tokens[-1].end + 1] if tokens else sql


def render(tree: exp.Expr, pretty: bool = True) -> str:
    return tree.sql(dialect="postgres", pretty=pretty)


def normalise(sql: str) -> str:
    """Canonical form with literals replaced, so queries that differ only in constants match."""
    tree = sqlglot.parse_one(sql, read="postgres")

    def strip(n: exp.Expr) -> exp.Expr:
        if isinstance(n, exp.Literal):
            return exp.Placeholder()
        return n

    return tree.transform(strip).sql(dialect="postgres", normalize=True, comments=False)


def fingerprint(sql: str) -> str:
    return hashlib.sha256(normalise(sql).encode()).hexdigest()[:16]


def base_tables(tree: exp.Expr) -> list[str]:
    """Tables referenced anywhere in the query, minus CTE names, in first-use order."""
    ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    return list(dict.fromkeys(t.name for t in tree.find_all(exp.Table) if t.name and t.name not in ctes))


def equal(a: str, b: str) -> bool:
    return sqlglot.parse_one(a, read="postgres") == sqlglot.parse_one(b, read="postgres")
