"""Developer helpers: validate_sql, compare_table_schemas, generate_test_data, reset_table."""
from __future__ import annotations

import difflib
import random
import re
import string
from typing import Any

from mariadb_mcp.db import Pool, execute, fetch_all
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations.schema import describe_table, get_table_schema
from mariadb_mcp.operations.write_dml import insert_row


def _safe_ident(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise MCPError(ErrorCode.INVALID_ARG, "identifier must be a non-empty string")
    if "`" in name or "\x00" in name:
        raise MCPError(ErrorCode.INVALID_ARG, f"identifier contains forbidden character: {name!r}")
    return f"`{name}`"


def _require_confirm(name: str, confirm: str | None, kind: str) -> None:
    if confirm is None:
        raise MCPError(
            ErrorCode.CONFIRM_REQUIRED,
            f"{kind} requires confirm argument equal to {name!r}.",
        )
    if confirm != name:
        raise MCPError(
            ErrorCode.CONFIRM_MISMATCH,
            f"confirm={confirm!r} does not match {kind.lower()} name {name!r}.",
        )


def validate_sql(pool: Pool, sql: str) -> dict:
    """Parse-check SQL by asking the server to EXPLAIN it (does not execute)."""
    try:
        fetch_all(pool, f"EXPLAIN {sql}")
        return {"valid": True, "error": None}
    except MCPError as e:
        return {"valid": False, "error": str(e)}


def _normalize_ddl(ddl: str) -> str:
    # Replace the leading "CREATE TABLE `db`.`name`" (or just "`name`") so only the body differs.
    return re.sub(
        r"CREATE TABLE\s+`?[\w.]+`?(?:\.`?[\w.]+`?)?",
        "CREATE TABLE T",
        ddl,
        count=1,
    )


def compare_table_schemas(
    pool: Pool, db_a: str, table_a: str, db_b: str, table_b: str
) -> dict:
    """Unified diff of two tables' DDL."""
    ddl_a = get_table_schema(pool, db_a, table_a)["ddl"] or ""
    ddl_b = get_table_schema(pool, db_b, table_b)["ddl"] or ""
    norm_a = _normalize_ddl(ddl_a)
    norm_b = _normalize_ddl(ddl_b)
    identical = norm_a == norm_b
    diff = (
        "\n".join(
            difflib.unified_diff(
                norm_a.splitlines(),
                norm_b.splitlines(),
                fromfile=f"{db_a}.{table_a}",
                tofile=f"{db_b}.{table_b}",
                lineterm="",
            )
        )
        if not identical
        else ""
    )
    return {"identical": identical, "diff": diff}


_TYPE_GENERATORS = {
    "int": lambda i: i + 1,
    "bigint": lambda i: i + 1,
    "smallint": lambda i: (i + 1) % 32000,
    "tinyint": lambda i: (i + 1) % 127,
    "decimal": lambda i: float(i) + 0.5,
    "float": lambda i: float(i) + 0.5,
    "double": lambda i: float(i) + 0.5,
    "date": lambda i: "2026-01-01",
    "datetime": lambda i: "2026-01-01 00:00:00",
    "timestamp": lambda i: "2026-01-01 00:00:00",
    "time": lambda i: "00:00:00",
}


def _fake_value(col_type: str, idx: int) -> Any:
    t = col_type.lower().split("(")[0].strip()
    gen = _TYPE_GENERATORS.get(t)
    if gen:
        return gen(idx)
    if "char" in t or "text" in t:
        return "".join(random.choices(string.ascii_lowercase, k=8)) + str(idx)
    if "json" in t:
        return '{"i": ' + str(idx) + "}"
    if "blob" in t or "binary" in t:
        return b"x" * 8
    return f"v{idx}"


def generate_test_data(
    pool: Pool,
    database: str,
    table: str,
    *,
    count: int = 100,
    overrides: dict[str, Any] | None = None,
) -> dict:
    """Bulk-insert plausible fake rows. Skips AUTO_INCREMENT columns. `overrides`
    pins specific column values for all rows."""
    if count < 1:
        raise MCPError(ErrorCode.INVALID_ARG, "count must be >= 1")
    overrides = overrides or {}
    cols = describe_table(pool, database, table)
    target_cols = [
        c for c in cols
        if "auto_increment" not in (c.get("extra") or "").lower()
    ]
    inserted = 0
    for i in range(count):
        values = {}
        for c in target_cols:
            name = c["name"]
            if name in overrides:
                values[name] = overrides[name]
            else:
                values[name] = _fake_value(c["type"], i)
        insert_row(pool, database, table, values)
        inserted += 1
    return {"inserted": inserted, "table": table}


def reset_table(
    pool: Pool,
    database: str,
    table: str,
    *,
    confirm: str | None,
    seed_count: int = 0,
) -> dict:
    """TRUNCATE + optional reseed with N fake rows. `confirm` must equal `table`."""
    _require_confirm(table, confirm, "RESET TABLE")
    execute(pool, f"TRUNCATE TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    reseeded = 0
    if seed_count > 0:
        out = generate_test_data(pool, database, table, count=seed_count)
        reseeded = out["inserted"]
    return {"truncated": True, "reseeded": reseeded, "table": table}
