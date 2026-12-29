"""Statement allowlisting on the SQL AST.

This is the first of three layers. The others are database roles (read-only source role, unprivileged
sandbox role) and a physically separate, disposable sandbox server. A query that slipped past this module
could still not modify a source database.
"""

import sqlglot
from sqlglot import exp

from provenquery.errors import UnsafeSQL

MAX_SQL_LENGTH = 50_000

FORBIDDEN_NODES: tuple[type[exp.Expr], ...] = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Drop, exp.Create, exp.Alter, exp.TruncateTable, exp.Command,
    exp.Copy, exp.Grant, exp.Set, exp.Transaction, exp.Commit, exp.Rollback, exp.Into, exp.Lock, exp.Use, exp.Analyze,
    exp.Parameter, exp.Placeholder,
)  # fmt: skip

# Functions sqlglot has no dedicated node for. Anything not listed here is refused, which keeps out
# pg_read_file, dblink, lo_import, pg_sleep, set_config, pg_terminate_backend and whatever comes next.
SAFE_FUNCTIONS = {
    "abs", "age", "array_agg", "array_length", "array_position", "array_to_string", "bool_and", "bool_or", "bit_and", "bit_or",
    "btrim", "cardinality", "char_length", "chr", "clock_timestamp", "concat", "concat_ws", "corr", "covar_pop", "date", "date_part", "date_trunc", "dense_rank",
    "every", "first_value", "format", "gcd", "generate_series", "greatest", "hashtext", "initcap", "isfinite", "json_agg", "json_build_object",
    "json_object_agg", "jsonb_agg", "jsonb_array_elements", "jsonb_array_elements_text", "jsonb_build_object", "jsonb_each", "jsonb_each_text",
    "jsonb_extract_path", "jsonb_extract_path_text", "jsonb_object_agg", "jsonb_object_keys", "jsonb_typeof", "justify_interval", "lag", "last_value", "lead", "least", "left", "length", "lower",
    "lpad", "ltrim", "make_date", "make_interval", "make_timestamptz", "md5", "mod", "mode", "now", "nth_value", "ntile", "nullif", "percent_rank", "percentile_cont",
    "percentile_disc", "position", "power", "rank", "regexp_match", "regexp_matches", "regexp_replace", "repeat", "replace", "reverse",
    "right", "round", "row_number", "row_to_json", "rpad", "rtrim", "sign", "similarity", "split_part", "sqrt", "starts_with", "statement_timestamp", "stddev", "stddev_pop", "stddev_samp",
    "string_agg", "string_to_array", "strpos", "substr", "substring", "to_char", "to_date", "to_json", "to_jsonb", "to_number", "to_timestamp",
    "transaction_timestamp", "translate", "trunc", "unnest", "upper", "var_pop", "var_samp", "variance", "width_bucket",
}  # fmt: skip

# Results of these change between two runs, so equivalence can never be established.
VOLATILE = {"random", "clock_timestamp", "uuid_generate_v4", "gen_random_uuid", "timeofday"}


def parse_one(sql: str) -> exp.Expr:
    if not sql or not sql.strip():
        raise UnsafeSQL("The query is empty")
    if len(sql) > MAX_SQL_LENGTH:
        raise UnsafeSQL(f"The query is longer than {MAX_SQL_LENGTH} characters")
    if "\x00" in sql:
        raise UnsafeSQL("The query contains a NUL byte")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None and not isinstance(s, exp.Semicolon)]
    except sqlglot.errors.SqlglotError as e:
        raise UnsafeSQL(f"The SQL could not be parsed: {str(e).splitlines()[0]}") from e
    if len(statements) != 1:
        raise UnsafeSQL("Submit exactly one statement", statements=len(statements))
    return statements[0]


def _check_functions(tree: exp.Expr) -> None:
    for fn in tree.find_all(exp.Anonymous):
        name = str(fn.this).lower()
        if name not in SAFE_FUNCTIONS:
            raise UnsafeSQL(f"Function {name}() is not on the allowlist", function=name)


def validate_select(sql: str) -> exp.Expr:
    """Return the parsed tree of a single read-only SELECT, or raise UnsafeSQL."""
    tree = parse_one(sql)
    if not isinstance(tree, exp.Query) or isinstance(tree, exp.Table):
        raise UnsafeSQL(f"Only SELECT statements are accepted, got {tree.key.upper()}")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise UnsafeSQL(f"{node.key.upper()} is not allowed in an analysed query", node=node.key)
    _check_functions(tree)
    for table in tree.find_all(exp.Table):
        schema = (table.db or "").lower()
        name = (table.name or "").lower()
        if table.catalog or schema in {"pg_catalog", "information_schema", "pg_toast"} or (not schema and name.startswith("pg_")):
            raise UnsafeSQL(f"System relation {table.sql(dialect='postgres')} is not allowed")
    return tree


def volatile_functions(tree: exp.Expr) -> list[str]:
    names = {str(f.this).lower() for f in tree.find_all(exp.Anonymous)}
    if tree.find(exp.Rand):
        names.add("random")
    if tree.find(exp.Uuid):
        names.add("gen_random_uuid")
    return sorted(names & VOLATILE)


def validate_ddl(ddl: str, known_tables: set[str] | None = None) -> exp.Expr:
    """Only CREATE INDEX on a known table (plus the pg_trgm extension) can ever reach a sandbox."""
    tree = parse_one(ddl)
    if (isinstance(tree, exp.Create) and (tree.kind or "").upper() == "EXTENSION") or ddl.strip().rstrip(";").lower() == "create extension if not exists pg_trgm":
        if ddl.strip().rstrip(";").lower() != "create extension if not exists pg_trgm":
            raise UnsafeSQL("Only the pg_trgm extension is allowed")
        return tree
    if not isinstance(tree, exp.Create) or (tree.kind or "").upper() != "INDEX":
        raise UnsafeSQL("A candidate may only contain CREATE INDEX statements")
    if tree.args.get("concurrently"):
        raise UnsafeSQL("CONCURRENTLY is added to the implementation script, not to experiments")
    if tree.args.get("unique"):
        raise UnsafeSQL("A UNIQUE index changes the schema contract and is not an optimization")
    if any(isinstance(n, exp.Query) for n in tree.walk() if n is not tree):
        raise UnsafeSQL("Subqueries are not allowed in an index definition")
    _check_functions(tree)
    table = tree.find(exp.Table)
    if table is None or table.catalog or table.db.lower() not in {"", "public"}:
        raise UnsafeSQL("The index must be on a table in the public schema")
    if known_tables is not None and table.name not in known_tables:
        raise UnsafeSQL(f"Unknown table {table.name}", table=table.name)
    return tree
