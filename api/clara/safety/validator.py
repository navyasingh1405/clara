"""AST-level SQL validation (SPEC §10, layer two).

Never regex. A regular expression over SQL text is a guess about what the
database will do; the database parses, so we parse. Every check here inspects
sqlglot's abstract syntax tree, which means comment smuggling, unusual
whitespace, nested CTEs and case tricks are all irrelevant — they do not survive
parsing.

This is defense in depth. Layer one is the `clara_readonly` Postgres role, which
would refuse a write even if every check here were deleted. These checks exist
to fail *early and legibly*, and to catch reads that are dangerous rather than
merely forbidden (a `pg_sleep` denial of service, a `pg_read_file` disclosure).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlglot import exp, parse
from sqlglot.errors import ParseError

DIALECT = "postgres"

# Anything that writes, changes structure, or reaches outside the query. If a
# node of one of these types appears ANYWHERE in the tree — including inside a
# CTE, a subquery, or a UNION arm — the statement is rejected.
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.TruncateTable,
    exp.Grant,
    exp.Merge,
    exp.Copy,
    exp.Command,  # anything sqlglot could not classify, e.g. VACUUM, CALL
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Use,
    exp.Set,
    exp.Into,  # SELECT ... INTO creates a table
    exp.Lock,  # SELECT ... FOR UPDATE takes write locks
)

# Schemas that expose the server itself rather than the business's data.
FORBIDDEN_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast", "pg_temp"}

# Functions that read files, sleep, open connections, or execute — none of which
# a question about revenue needs.
HARD_BLOCKED_FUNCTIONS = {
    "PG_SLEEP",
    "PG_READ_FILE",
    "PG_READ_BINARY_FILE",
    "PG_LS_DIR",
    "PG_STAT_FILE",
    "LO_IMPORT",
    "LO_EXPORT",
    "DBLINK",
    "DBLINK_CONNECT",
    "DBLINK_EXEC",
    "QUERY_TO_XML",
    "PG_TERMINATE_BACKEND",
    "PG_CANCEL_BACKEND",
    "PG_RELOAD_CONF",
    "SET_CONFIG",
    "PG_EXECUTE_SERVER_PROGRAM",
    "COPY_FROM_PROGRAM",
    "SYSTEM",
}

# Everything a compiled analytics query legitimately needs. An allowlist, so a
# function nobody anticipated is refused rather than waved through.
ALLOWED_FUNCTIONS = {
    # aggregates
    "SUM",
    "COUNT",
    "AVG",
    "MIN",
    "MAX",
    "STDDEV",
    "STDDEV_POP",
    "STDDEV_SAMP",
    "VARIANCE",
    "VAR_POP",
    "VAR_SAMP",
    "PERCENTILE_CONT",
    "PERCENTILE_DISC",
    "ARRAY_AGG",
    "STRING_AGG",
    "BOOL_AND",
    "BOOL_OR",
    "EVERY",
    # null handling and conditionals
    "COALESCE",
    "NULLIF",
    "GREATEST",
    "LEAST",
    "CASE",
    "IF",
    "IFNULL",
    # dates
    "DATE_TRUNC",
    "DATE_PART",
    "EXTRACT",
    "AGE",
    "NOW",
    "CURRENT_DATE",
    "CURRENT_TIMESTAMP",
    "TO_CHAR",
    "TO_DATE",
    "TO_TIMESTAMP",
    "MAKE_DATE",
    "DATE_DIFF",
    "DATEDIFF",
    "DATE_ADD",
    "TIMESTAMP",
    "DATE",
    # numbers
    "ROUND",
    "FLOOR",
    "CEIL",
    "CEILING",
    "ABS",
    "POWER",
    "SQRT",
    "MOD",
    "TRUNC",
    "DIV",
    "EXP",
    "LN",
    "LOG",
    "SIGN",
    # strings
    "LOWER",
    "UPPER",
    "INITCAP",
    "TRIM",
    "BTRIM",
    "LTRIM",
    "RTRIM",
    "LENGTH",
    "SUBSTRING",
    "SUBSTR",
    "CONCAT",
    "CONCAT_WS",
    "REPLACE",
    "SPLIT_PART",
    "LEFT",
    "RIGHT",
    "LPAD",
    "RPAD",
    "POSITION",
    "STRPOS",
    # casts and types
    "CAST",
    "TRY_CAST",
    "NUMERIC",
    "INT",
    "INTEGER",
    "TEXT",
    "FLOAT",
    "DECIMAL",
    # window functions
    "ROW_NUMBER",
    "RANK",
    "DENSE_RANK",
    "NTILE",
    "LAG",
    "LEAD",
    "FIRST_VALUE",
    "LAST_VALUE",
    "NTH_VALUE",
    "OVER",
    "CUME_DIST",
    "PERCENT_RANK",
}


@dataclass
class ValidationResult:
    ok: bool
    violations: list[str]
    tables: list[str]

    @property
    def reason(self) -> str:
        return "; ".join(self.violations)


class UnsafeSQL(Exception):
    def __init__(self, result: ValidationResult) -> None:
        self.result = result
        super().__init__(result.reason)


def _typed_function_name(node: Any) -> str | None:
    """Name of a function sqlglot recognises natively.

    Operators are excluded: sqlglot models `AND`, `OR` and the comparisons as
    Func subclasses too, and treating `AND` as an unrecognised function would
    reject every query with a WHERE clause.
    """
    if not isinstance(node, exp.Func):
        return None
    if isinstance(node, exp.Binary | exp.Unary | exp.Connector | exp.Paren):
        return None
    try:
        return node.sql_name().upper()
    except Exception:  # pragma: no cover - defensive, sqlglot internals
        return type(node).__name__.upper()


def validate_sql(
    sql: str,
    allowed_tables: set[str] | None = None,
    allowed_schema: str = "public",
) -> ValidationResult:
    """Parse and inspect. Returns every violation found, not just the first —
    a repair prompt that names one problem at a time takes three round trips."""
    violations: list[str] = []
    tables: list[str] = []

    try:
        statements = [s for s in parse(sql, dialect=DIALECT) if s is not None]
    except ParseError as exc:
        # Unparseable is unsafe: if we cannot reason about it, we do not run it.
        # This is also what catches unicode homoglyph tricks — a Cyrillic IE
        # substituted for the E in SELECT never parses as a keyword.
        return ValidationResult(False, [f"Not valid SQL: {exc}"], [])

    if not statements:
        return ValidationResult(False, ["Empty statement"], [])
    if len(statements) > 1:
        violations.append(
            f"Expected a single statement, found {len(statements)}. "
            "Stacked statements are never generated by the compiler."
        )

    root = statements[0]
    if not isinstance(root, exp.Select | exp.Union | exp.Subquery):
        violations.append(f"Root of the statement is {type(root).__name__}, not SELECT")

    for statement in statements:
        for node in statement.walk():
            if isinstance(node, FORBIDDEN_NODES):
                violations.append(
                    f"Statement contains a {type(node).__name__.upper()} node. "
                    "Only reads are permitted."
                )
                continue

            if isinstance(node, exp.Table):
                schema = node.db
                name = node.name
                if schema and schema.lower() in FORBIDDEN_SCHEMAS:
                    violations.append(f"Access to schema '{schema}' is not permitted")
                elif schema and schema.lower() != allowed_schema.lower():
                    violations.append(
                        f"Table '{schema}.{name}' is outside the '{allowed_schema}' schema"
                    )
                if name.lower().startswith("pg_"):
                    violations.append(f"Access to system table '{name}' is not permitted")
                elif name:
                    tables.append(name.lower())

            # The allowlist applies to functions sqlglot could NOT identify as
            # standard SQL. That is exactly where the danger lives: pg_sleep,
            # pg_read_file, dblink and lo_import all parse as Anonymous. Nodes
            # sqlglot recognises are standard SQL functions it models
            # explicitly, which is an allowlist maintained upstream — but they
            # are still checked against the hard blocks.
            if isinstance(node, exp.Anonymous):
                name = str(node.this).upper() if node.this else ""
                if name in HARD_BLOCKED_FUNCTIONS:
                    violations.append(f"Function {name}() is blocked")
                elif name not in ALLOWED_FUNCTIONS:
                    violations.append(
                        f"Function {name}() is not on the allowlist of functions "
                        "an analytics query needs"
                    )
            else:
                typed = _typed_function_name(node)
                if typed is not None and typed in HARD_BLOCKED_FUNCTIONS:
                    violations.append(f"Function {typed}() is blocked")

    if allowed_tables is not None:
        for table in set(tables):
            if table not in allowed_tables:
                violations.append(f"Table '{table}' is not part of the modelled schema")

    # De-duplicate while preserving order; the same violation repeated for every
    # node reads as noise in a repair prompt.
    unique: list[str] = []
    for violation in violations:
        if violation not in unique:
            unique.append(violation)

    return ValidationResult(ok=not unique, violations=unique, tables=sorted(set(tables)))


def assert_safe(
    sql: str, allowed_tables: set[str] | None = None, allowed_schema: str = "public"
) -> ValidationResult:
    result = validate_sql(sql, allowed_tables, allowed_schema)
    if not result.ok:
        raise UnsafeSQL(result)
    return result
