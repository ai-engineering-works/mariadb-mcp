"""DDL operations (create/alter/drop/truncate/rename, indexes, databases)."""
from __future__ import annotations

from typing import Any

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.errors import ErrorCode, MCPError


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


def _column_def(c: dict[str, Any]) -> str:
    if "name" not in c or "type" not in c:
        raise MCPError(ErrorCode.INVALID_ARG, f"column requires 'name' and 'type': {c!r}")
    type_str = c["type"]
    if not isinstance(type_str, str) or not type_str.strip():
        raise MCPError(ErrorCode.INVALID_ARG, f"column 'type' must be a non-empty string: {c!r}")
    # Forbid characters that cannot appear in a legitimate column type string.
    # This is defensive — the real safety boundary is the DB user's GRANTs.
    forbidden = (";", "--", "/*", "\x00", "\n", "\r")
    for token in forbidden:
        if token in type_str:
            raise MCPError(
                ErrorCode.INVALID_ARG,
                f"column 'type' contains forbidden character/sequence {token!r}: {type_str!r}",
            )
    parts = [_safe_ident(c["name"]), type_str]
    if c.get("nullable") is False:
        parts.append("NOT NULL")
    if c.get("default") is not None:
        # Default value is interpolated as repr() — this is intentional for now;
        # safer than blindly trusting the caller string. Numeric defaults work too.
        parts.append(f"DEFAULT {c['default']!r}")
    if c.get("auto_increment"):
        parts.append("AUTO_INCREMENT")
    if c.get("comment"):
        parts.append(f"COMMENT {c['comment']!r}")
    return " ".join(parts)


def create_database(pool: Pool, database: str) -> dict:
    """CREATE DATABASE IF NOT EXISTS."""
    execute(pool, f"CREATE DATABASE IF NOT EXISTS {_safe_ident(database)}")
    return {"created_database": database}


def drop_database(pool: Pool, database: str, *, confirm: str | None) -> dict:
    """DROP DATABASE; confirm must equal database name."""
    _require_confirm(database, confirm, "DROP DATABASE")
    execute(pool, f"DROP DATABASE {_safe_ident(database)}")
    return {"dropped_database": database}


def create_table(
    pool: Pool,
    database: str,
    table: str,
    *,
    columns: list[dict[str, Any]],
    primary_key: list[str] | None = None,
    indexes: list[dict[str, Any]] | None = None,
) -> dict:
    """Build CREATE TABLE from column spec dicts."""
    if not columns:
        raise MCPError(ErrorCode.INVALID_ARG, "columns must be non-empty")
    col_defs = [_column_def(c) for c in columns]
    if primary_key:
        pk_cols = ", ".join(_safe_ident(c) for c in primary_key)
        col_defs.append(f"PRIMARY KEY ({pk_cols})")
    if indexes:
        for ix in indexes:
            if not isinstance(ix, dict) or "name" not in ix or "columns" not in ix:
                raise MCPError(
                    ErrorCode.INVALID_ARG,
                    f"index spec requires 'name' and 'columns': {ix!r}",
                )
            if not ix["columns"]:
                raise MCPError(ErrorCode.INVALID_ARG, f"index 'columns' must be non-empty: {ix!r}")
            unique = "UNIQUE " if ix.get("unique") else ""
            cols = ", ".join(_safe_ident(c) for c in ix["columns"])
            col_defs.append(f"{unique}KEY {_safe_ident(ix['name'])} ({cols})")
    sql = (
        f"CREATE TABLE {_safe_ident(database)}.{_safe_ident(table)} "
        f"({', '.join(col_defs)})"
    )
    execute(pool, sql)
    return {"created_table": table, "database": database}


def alter_table(
    pool: Pool,
    database: str,
    table: str,
    *,
    add: list[dict[str, Any]] | None = None,
    modify: list[dict[str, Any]] | None = None,
    drop: list[str] | None = None,
) -> dict:
    """ALTER TABLE with any of add/modify/drop column lists."""
    actions: list[str] = []
    for c in add or []:
        actions.append(f"ADD COLUMN {_column_def(c)}")
    for c in modify or []:
        actions.append(f"MODIFY COLUMN {_column_def(c)}")
    for col in drop or []:
        actions.append(f"DROP COLUMN {_safe_ident(col)}")
    if not actions:
        raise MCPError(ErrorCode.INVALID_ARG, "alter_table needs at least one of add/modify/drop")
    sql = (
        f"ALTER TABLE {_safe_ident(database)}.{_safe_ident(table)} "
        f"{', '.join(actions)}"
    )
    execute(pool, sql)
    return {"altered_table": table, "actions": actions}


def drop_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict:
    """DROP TABLE; confirm must equal table name."""
    _require_confirm(table, confirm, "DROP TABLE")
    execute(pool, f"DROP TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    return {"dropped_table": table, "database": database}


def truncate_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict:
    """TRUNCATE TABLE; confirm must equal table name."""
    _require_confirm(table, confirm, "TRUNCATE TABLE")
    execute(pool, f"TRUNCATE TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    return {"truncated_table": table, "database": database}


def create_index(
    pool: Pool,
    database: str,
    table: str,
    *,
    name: str,
    columns: list[str],
    unique: bool = False,
) -> dict:
    """CREATE [UNIQUE] INDEX."""
    if not columns:
        raise MCPError(ErrorCode.INVALID_ARG, "columns must be non-empty")
    unique_kw = "UNIQUE " if unique else ""
    col_list = ", ".join(_safe_ident(c) for c in columns)
    execute(
        pool,
        f"CREATE {unique_kw}INDEX {_safe_ident(name)} "
        f"ON {_safe_ident(database)}.{_safe_ident(table)} ({col_list})",
    )
    return {"created_index": name, "table": table}


def drop_index(pool: Pool, database: str, table: str, *, name: str) -> dict:
    """DROP INDEX."""
    execute(
        pool,
        f"DROP INDEX {_safe_ident(name)} ON {_safe_ident(database)}.{_safe_ident(table)}",
    )
    return {"dropped_index": name, "table": table}


def rename_table(pool: Pool, database: str, old_name: str, new_name: str) -> dict:
    """RENAME TABLE within the same database."""
    execute(
        pool,
        f"RENAME TABLE {_safe_ident(database)}.{_safe_ident(old_name)} "
        f"TO {_safe_ident(database)}.{_safe_ident(new_name)}",
    )
    return {"renamed_from": old_name, "renamed_to": new_name}
