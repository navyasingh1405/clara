"""CSV upload: from a file a customer drags in, to a table they can ask about.

This is the one place where user-supplied strings reach DDL, so identifiers get
treated with the same suspicion as SQL from a model:

* Column and table names are **rebuilt**, not escaped — reduced to
  `[a-z0-9_]`, forced to start with a letter, truncated, and de-duplicated. The
  original name is kept as a label for display, so nothing is lost to the user.
* The result is checked against a strict pattern before it is interpolated,
  and quoted on top of that. Two independent guards, because a single
  regex is one typo away from being no guard at all.
* Values are inserted with COPY, never string-formatted into an INSERT.

Type inference is deliberately conservative: a column becomes numeric only if
every non-empty value parses, otherwise it stays text. Guessing wrong and
silently dropping rows would be exactly the kind of quiet wrongness this whole
product exists to avoid.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

ColumnType = Literal["numeric", "integer", "boolean", "timestamp", "date", "text"]

SAFE_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{0,58}$")
MAX_PREVIEW_ROWS = 20
MAX_COLUMNS = 120

RESERVED = {
    "select",
    "from",
    "where",
    "table",
    "user",
    "order",
    "group",
    "index",
    "column",
    "default",
    "check",
    "primary",
    "foreign",
    "references",
    "grant",
}

TRUE_VALUES = {"true", "t", "yes", "y", "1"}
FALSE_VALUES = {"false", "f", "no", "n", "0"}


class IngestError(Exception):
    """Something about the file means we should not create a table from it."""


@dataclass
class Column:
    name: str  # sanitized, safe to put in DDL
    label: str  # what the customer wrote, for display
    type: ColumnType
    nullable: bool
    sample: list[str]

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "type": self.type,
            "nullable": self.nullable,
            "sample": self.sample[:3],
        }


@dataclass
class Dataset:
    table_name: str
    display_name: str
    columns: list[Column]
    rows: list[list[Any]]
    skipped_rows: int

    @property
    def row_count(self) -> int:
        return len(self.rows)


def sanitize_identifier(raw: str, fallback: str, taken: set[str]) -> str:
    """Rebuild an identifier from scratch rather than trying to escape it."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"{fallback}_{cleaned}".strip("_")
    cleaned = cleaned[:58] or fallback
    if cleaned in RESERVED:
        cleaned = f"{cleaned}_col"

    candidate = cleaned
    suffix = 2
    while candidate in taken:
        candidate = f"{cleaned[:54]}_{suffix}"
        suffix += 1

    if not SAFE_IDENTIFIER.match(candidate):
        raise IngestError(f"Could not derive a safe column name from {raw!r}")
    taken.add(candidate)
    return candidate


def _looks_boolean(values: list[str]) -> bool:
    lowered = {v.lower() for v in values}
    return bool(lowered) and lowered <= (TRUE_VALUES | FALSE_VALUES)


def _looks_integer(values: list[str]) -> bool:
    try:
        return all(int(v.replace(",", "")) is not None for v in values)
    except (ValueError, AttributeError):
        return False


def _looks_numeric(values: list[str]) -> bool:
    try:
        for value in values:
            Decimal(value.replace(",", "").replace("$", "").strip())
        return True
    except (InvalidOperation, ValueError, AttributeError):
        return False


def _parse_temporal(value: str) -> datetime | date | None:
    text = value.strip().replace("Z", "+00:00")

    # Date before datetime, deliberately. On Python 3.11+ `datetime.fromisoformat`
    # happily parses "2026-01-15" into a midnight datetime, so trying it first
    # turns every plain date column into a timestamptz — and then a question
    # about "orders on the 15th" starts depending on a timezone the data never
    # had.
    if "T" not in text and ":" not in text:
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for pattern in ("%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def infer_type(values: list[str]) -> ColumnType:
    """Only claim a type when EVERY non-empty value fits it."""
    present = [v for v in values if v.strip() != ""]
    if not present:
        return "text"
    if _looks_boolean(present):
        return "boolean"
    if _looks_integer(present):
        return "integer"
    if _looks_numeric(present):
        return "numeric"

    parsed = [_parse_temporal(v) for v in present]
    if all(p is not None for p in parsed):
        return "timestamp" if any(isinstance(p, datetime) for p in parsed) else "date"
    return "text"


def coerce(value: str, column_type: ColumnType) -> Any:
    text = value.strip()
    if text == "":
        return None
    if column_type == "boolean":
        return text.lower() in TRUE_VALUES
    if column_type == "integer":
        return int(text.replace(",", ""))
    if column_type == "numeric":
        return Decimal(text.replace(",", "").replace("$", "").strip())
    if column_type in {"timestamp", "date"}:
        return _parse_temporal(text)
    return text


PG_TYPES: dict[ColumnType, str] = {
    "integer": "BIGINT",
    "numeric": "NUMERIC",
    "boolean": "BOOLEAN",
    "timestamp": "TIMESTAMPTZ",
    "date": "DATE",
    "text": "TEXT",
}


def parse_csv(content: bytes, filename: str) -> Dataset:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("latin-1")
        except UnicodeDecodeError:
            raise IngestError(
                "That file is not text we can read. Save it as UTF-8 CSV and try again."
            ) from None

    if not text.strip():
        raise IngestError("That file is empty.")

    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel  # type: ignore[assignment]

    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = next(reader)
    except StopIteration:
        raise IngestError("That file has no header row.") from None

    if len(header) > MAX_COLUMNS:
        raise IngestError(f"That file has {len(header)} columns; the limit is {MAX_COLUMNS}.")

    taken: set[str] = set()
    names = [
        sanitize_identifier(raw, f"column_{index + 1}", taken) for index, raw in enumerate(header)
    ]

    raw_rows: list[list[str]] = []
    skipped = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            # A ragged row means the file is not what it claims. Counting them
            # and telling the user beats silently padding with nulls.
            skipped += 1
            continue
        raw_rows.append(row)

    if not raw_rows:
        raise IngestError("That file has a header but no usable rows.")

    columns: list[Column] = []
    for index, name in enumerate(names):
        values = [row[index] for row in raw_rows]
        column_type = infer_type(values)
        columns.append(
            Column(
                name=name,
                label=header[index].strip() or name,
                type=column_type,
                nullable=any(v.strip() == "" for v in values),
                sample=[v for v in values if v.strip()][:3],
            )
        )

    typed_rows: list[list[Any]] = []
    for row in raw_rows:
        typed_rows.append([coerce(row[i], columns[i].type) for i in range(len(columns))])

    table_name = sanitize_identifier(
        re.sub(r"\.csv$", "", filename, flags=re.IGNORECASE), "dataset", set()
    )

    return Dataset(
        table_name=table_name,
        display_name=re.sub(r"\.csv$", "", filename, flags=re.IGNORECASE) or table_name,
        columns=columns,
        rows=typed_rows,
        skipped_rows=skipped,
    )


def create_table_sql(schema: str, dataset: Dataset) -> str:
    """Build the DDL.

    Every identifier has already been rebuilt by `sanitize_identifier` and
    matches SAFE_IDENTIFIER; they are quoted here as well. Belt and braces,
    because this is the one string in the codebase that becomes DDL.
    """
    if not SAFE_IDENTIFIER.match(dataset.table_name):
        raise IngestError(f"Unsafe table name: {dataset.table_name!r}")

    definitions = []
    for column in dataset.columns:
        if not SAFE_IDENTIFIER.match(column.name):
            raise IngestError(f"Unsafe column name: {column.name!r}")
        definitions.append(f'    "{column.name}" {PG_TYPES[column.type]}')

    body = ",\n".join(definitions)
    return f'CREATE TABLE "{schema}"."{dataset.table_name}" (\n{body}\n)'
