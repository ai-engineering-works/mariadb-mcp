"""Schema inspection operations (all read-only)."""
from __future__ import annotations

from mariadb_mcp.db import Pool, fetch_all, fetch_one
from mariadb_mcp.errors import ErrorCode, MCPError


def _safe_ident(name: str) -> str:
    """Backtick-quote a SQL identifier; reject backticks or null bytes within."""
    if not isinstance(name, str) or not name:
        raise MCPError(ErrorCode.INVALID_ARG, "identifier must be a non-empty string")
    if "`" in name or "\x00" in name:
        raise MCPError(
            ErrorCode.INVALID_ARG,
            f"identifier contains forbidden character (backtick or null byte): {name!r}",
        )
    return f"`{name}`"


def list_databases(pool: Pool) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT SCHEMA_NAME AS name "
        "FROM information_schema.SCHEMATA "
        "ORDER BY SCHEMA_NAME",
    )
    return rows


def list_tables(pool: Pool, database: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT TABLE_NAME AS name, TABLE_TYPE AS type, "
        "       IFNULL(TABLE_ROWS, 0) AS estimated_rows "
        "FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = %s "
        "ORDER BY TABLE_NAME",
        (database,),
    )
    return rows


def describe_table(pool: Pool, database: str, table: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT COLUMN_NAME AS name, COLUMN_TYPE AS type, IS_NULLABLE AS nullable, "
        "       COLUMN_KEY AS `key`, COLUMN_DEFAULT AS `default`, EXTRA AS extra, "
        "       COLUMN_COMMENT AS comment "
        "FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
        "ORDER BY ORDINAL_POSITION",
        (database, table),
    )
    return rows


def get_table_schema(pool: Pool, database: str, table: str) -> dict:
    row = fetch_one(pool, f"SHOW CREATE TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    # Column name varies: "Create Table" for tables, "Create View" for views
    ddl = next((v for k, v in row.items() if k.lower().startswith("create")), None)
    return {"database": database, "table": table, "ddl": ddl}


def list_indexes(pool: Pool, database: str, table: str) -> list[dict]:
    rows = fetch_all(pool, f"SHOW INDEX FROM {_safe_ident(database)}.{_safe_ident(table)}")
    return [
        {
            "name": r["Key_name"],
            "column": r["Column_name"],
            "seq_in_index": r["Seq_in_index"],
            "non_unique": bool(r["Non_unique"]),
            "cardinality": r["Cardinality"],
            "index_type": r.get("Index_type"),
        }
        for r in rows
    ]


def list_foreign_keys(pool: Pool, database: str, table: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT CONSTRAINT_NAME AS name, COLUMN_NAME AS `column`, "
        "       REFERENCED_TABLE_SCHEMA AS referenced_database, "
        "       REFERENCED_TABLE_NAME AS referenced_table, "
        "       REFERENCED_COLUMN_NAME AS referenced_column "
        "FROM information_schema.KEY_COLUMN_USAGE "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND REFERENCED_TABLE_NAME IS NOT NULL "
        "ORDER BY name, ORDINAL_POSITION",
        (database, table),
    )
    return rows


def list_views(pool: Pool, database: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT TABLE_NAME AS name FROM information_schema.VIEWS "
        "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
        (database,),
    )
    return rows


def get_view_definition(pool: Pool, database: str, view: str) -> dict:
    row = fetch_one(pool, f"SHOW CREATE VIEW {_safe_ident(database)}.{_safe_ident(view)}")
    ddl = next((v for k, v in row.items() if k.lower().startswith("create")), None)
    return {"database": database, "view": view, "ddl": ddl}


def list_routines(pool: Pool, database: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT ROUTINE_NAME AS name, ROUTINE_TYPE AS type, DATA_TYPE AS returns "
        "FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA = %s ORDER BY name",
        (database,),
    )
    return rows


def get_routine_definition(pool: Pool, database: str, routine: str, routine_type: str) -> dict:
    rt = routine_type.upper()
    if rt not in {"PROCEDURE", "FUNCTION"}:
        raise MCPError(
            ErrorCode.INVALID_ARG,
            f"routine_type must be PROCEDURE or FUNCTION; got {routine_type!r}",
        )
    row = fetch_one(pool, f"SHOW CREATE {rt} {_safe_ident(database)}.{_safe_ident(routine)}")
    ddl = next((v for k, v in row.items() if k.lower().startswith("create")), None)
    return {"database": database, "routine": routine, "type": rt, "ddl": ddl}


def list_triggers(pool: Pool, database: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT TRIGGER_NAME AS name, EVENT_MANIPULATION AS event, "
        "       EVENT_OBJECT_TABLE AS `table`, ACTION_TIMING AS timing "
        "FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = %s ORDER BY name",
        (database,),
    )
    return rows


def get_trigger_definition(pool: Pool, database: str, trigger: str) -> dict:
    row = fetch_one(pool, f"SHOW CREATE TRIGGER {_safe_ident(database)}.{_safe_ident(trigger)}")
    ddl = next(
        (v for k, v in row.items() if k.lower().startswith("sql original statement") or k.lower().startswith("create")),
        None,
    )
    return {"database": database, "trigger": trigger, "ddl": ddl}


def list_events(pool: Pool, database: str) -> list[dict]:
    rows = fetch_all(
        pool,
        "SELECT EVENT_NAME AS name, EVENT_DEFINITION AS definition, STATUS AS status "
        "FROM information_schema.EVENTS WHERE EVENT_SCHEMA = %s ORDER BY name",
        (database,),
    )
    return rows


def get_table_size(pool: Pool, database: str, table: str | None) -> dict | list[dict]:
    if table is not None:
        row = fetch_one(
            pool,
            "SELECT TABLE_NAME AS `table`, "
            "       IFNULL(DATA_LENGTH, 0) AS data_bytes, "
            "       IFNULL(INDEX_LENGTH, 0) AS index_bytes, "
            "       IFNULL(DATA_LENGTH, 0) + IFNULL(INDEX_LENGTH, 0) AS total_bytes, "
            "       IFNULL(TABLE_ROWS, 0) AS estimated_rows "
            "FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (database, table),
        )
        return row or {}
    rows = fetch_all(
        pool,
        "SELECT TABLE_NAME AS `table`, "
        "       IFNULL(DATA_LENGTH, 0) AS data_bytes, "
        "       IFNULL(INDEX_LENGTH, 0) AS index_bytes, "
        "       IFNULL(DATA_LENGTH, 0) + IFNULL(INDEX_LENGTH, 0) AS total_bytes, "
        "       IFNULL(TABLE_ROWS, 0) AS estimated_rows "
        "FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = %s "
        "ORDER BY total_bytes DESC",
        (database,),
    )
    return rows
