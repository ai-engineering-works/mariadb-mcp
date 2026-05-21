"""FastMCP app: tool registration gated by MCP_MODE."""
from __future__ import annotations

import logging
from typing import Any

from fastmcp import FastMCP

from mariadb_mcp.config import Config, load_config
from mariadb_mcp.db import Pool
from mariadb_mcp.errors import ErrorCode, MCPError, err, ok
from mariadb_mcp.formatting import json_safe
from mariadb_mcp.operations import (
    data,
    devhelpers,
    diagnostics,
    query,
    schema,
    write_ddl,
    write_dml,
)


def _wrap(fn):
    """Wrap an op function: catch MCPError, return uniform envelope, json_safe data."""
    def wrapped(**kwargs):
        try:
            result = fn(**kwargs)
            return ok(json_safe(result))
        except MCPError as e:
            return err(e.code, str(e), sql_state=e.sql_state, hint=e.hint)
        except ValueError as e:
            return err(ErrorCode.INVALID_ARG, str(e))
    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


def build_app(cfg: Config) -> tuple[FastMCP, Pool]:
    logging.basicConfig(level=cfg.log_level)
    # Try FastMCP(name=...) first; fall back to positional if TypeError
    try:
        app = FastMCP(name="mariadb-mcp")
    except TypeError:
        app = FastMCP("mariadb-mcp")
    pool = Pool(cfg)

    # --- Schema inspection (always) ---
    @app.tool()
    def list_databases() -> dict:
        return _wrap(schema.list_databases)(pool=pool)

    @app.tool()
    def list_tables(database: str) -> dict:
        return _wrap(schema.list_tables)(pool=pool, database=database)

    @app.tool()
    def describe_table(database: str, table: str) -> dict:
        return _wrap(schema.describe_table)(pool=pool, database=database, table=table)

    @app.tool()
    def get_table_schema(database: str, table: str) -> dict:
        return _wrap(schema.get_table_schema)(pool=pool, database=database, table=table)

    @app.tool()
    def list_indexes(database: str, table: str) -> dict:
        return _wrap(schema.list_indexes)(pool=pool, database=database, table=table)

    @app.tool()
    def list_foreign_keys(database: str, table: str) -> dict:
        return _wrap(schema.list_foreign_keys)(pool=pool, database=database, table=table)

    @app.tool()
    def list_views(database: str) -> dict:
        return _wrap(schema.list_views)(pool=pool, database=database)

    @app.tool()
    def get_view_definition(database: str, view: str) -> dict:
        return _wrap(schema.get_view_definition)(pool=pool, database=database, view=view)

    @app.tool()
    def list_routines(database: str) -> dict:
        return _wrap(schema.list_routines)(pool=pool, database=database)

    @app.tool()
    def get_routine_definition(database: str, routine: str, routine_type: str) -> dict:
        return _wrap(schema.get_routine_definition)(
            pool=pool, database=database, routine=routine, routine_type=routine_type
        )

    @app.tool()
    def list_triggers(database: str) -> dict:
        return _wrap(schema.list_triggers)(pool=pool, database=database)

    @app.tool()
    def get_trigger_definition(database: str, trigger: str) -> dict:
        return _wrap(schema.get_trigger_definition)(pool=pool, database=database, trigger=trigger)

    @app.tool()
    def list_events(database: str) -> dict:
        return _wrap(schema.list_events)(pool=pool, database=database)

    @app.tool()
    def get_table_size(database: str, table: str | None = None) -> dict:
        return _wrap(schema.get_table_size)(pool=pool, database=database, table=table)

    # --- Data exploration (always) ---
    @app.tool()
    def sample_rows(database: str, table: str, limit: int = 10, where: str | None = None) -> dict:
        return _wrap(data.sample_rows)(
            pool=pool, database=database, table=table, limit=limit, where=where,
            max_rows=cfg.max_rows, max_bytes=cfg.max_bytes,
        )

    @app.tool()
    def count_rows(database: str, table: str, where: str | None = None, estimate: bool = False) -> dict:
        return _wrap(data.count_rows)(
            pool=pool, database=database, table=table, where=where, estimate=estimate,
        )

    @app.tool()
    def column_stats(database: str, table: str, column: str) -> dict:
        return _wrap(data.column_stats)(pool=pool, database=database, table=table, column=column)

    @app.tool()
    def top_values(database: str, table: str, column: str, k: int = 10) -> dict:
        return _wrap(data.top_values)(pool=pool, database=database, table=table, column=column, k=k)

    @app.tool()
    def find_duplicates(database: str, table: str, columns: list[str], limit: int = 100) -> dict:
        return _wrap(data.find_duplicates)(
            pool=pool, database=database, table=table, columns=columns, limit=limit,
        )

    # --- Query execution (always — internally safety-gated) ---
    @app.tool()
    def execute_sql(
        sql: str,
        params: list[Any] | None = None,
        confirm: str | None = None,
        allow_unbounded: bool = False,
    ) -> dict:
        return _wrap(query.execute_sql)(
            pool=pool, cfg=cfg, sql=sql, params=params,
            confirm=confirm, allow_unbounded=allow_unbounded,
        )

    @app.tool()
    def explain_query(sql: str) -> dict:
        return _wrap(query.explain_query)(pool=pool, cfg=cfg, sql=sql)

    @app.tool()
    def explain_analyze_query(sql: str) -> dict:
        return _wrap(query.explain_analyze_query)(pool=pool, cfg=cfg, sql=sql)

    @app.tool()
    def profile_query(sql: str) -> dict:
        return _wrap(query.profile_query)(pool=pool, cfg=cfg, sql=sql)

    # --- Diagnostics (always) except kill_query ---
    @app.tool()
    def show_processlist() -> dict:
        return _wrap(diagnostics.show_processlist)(pool=pool)

    @app.tool()
    def show_status(pattern: str | None = None) -> dict:
        return _wrap(diagnostics.show_status)(pool=pool, pattern=pattern)

    @app.tool()
    def show_variables(pattern: str | None = None) -> dict:
        return _wrap(diagnostics.show_variables)(pool=pool, pattern=pattern)

    @app.tool()
    def show_engine_innodb_status() -> dict:
        return _wrap(diagnostics.show_engine_innodb_status)(pool=pool)

    @app.tool()
    def show_open_tables(database: str | None = None) -> dict:
        return _wrap(diagnostics.show_open_tables)(pool=pool, database=database)

    @app.tool()
    def list_locks() -> dict:
        return _wrap(diagnostics.list_locks)(pool=pool)

    @app.tool()
    def list_long_running_queries(min_seconds: int = 10) -> dict:
        return _wrap(diagnostics.list_long_running_queries)(pool=pool, min_seconds=min_seconds)

    @app.tool()
    def get_slow_queries(limit: int = 20) -> dict:
        return _wrap(diagnostics.get_slow_queries)(pool=pool, limit=limit)

    @app.tool()
    def replication_status() -> dict:
        return _wrap(diagnostics.replication_status)(pool=pool)

    @app.tool()
    def server_info() -> dict:
        return _wrap(diagnostics.server_info)(pool=pool)

    # --- Dev helpers (always, read-only) ---
    @app.tool()
    def validate_sql(sql: str) -> dict:
        return _wrap(devhelpers.validate_sql)(pool=pool, sql=sql)

    @app.tool()
    def compare_table_schemas(db_a: str, table_a: str, db_b: str, table_b: str) -> dict:
        return _wrap(devhelpers.compare_table_schemas)(
            pool=pool, db_a=db_a, table_a=table_a, db_b=db_b, table_b=table_b,
        )

    # --- read_write tools ---
    if cfg.mode.allows_write:
        @app.tool()
        def insert_row(database: str, table: str, values: dict[str, Any]) -> dict:
            return _wrap(write_dml.insert_row)(
                pool=pool, database=database, table=table, values=values,
            )

        @app.tool()
        def update_rows(
            database: str, table: str, values: dict[str, Any],
            where: dict[str, Any], allow_unbounded: bool = False,
        ) -> dict:
            return _wrap(write_dml.update_rows)(
                pool=pool, database=database, table=table,
                values=values, where=where, allow_unbounded=allow_unbounded,
            )

        @app.tool()
        def delete_rows(
            database: str, table: str, where: dict[str, Any], allow_unbounded: bool = False,
        ) -> dict:
            return _wrap(write_dml.delete_rows)(
                pool=pool, database=database, table=table,
                where=where, allow_unbounded=allow_unbounded,
            )

        @app.tool()
        def begin_transaction() -> dict:
            return _wrap(write_dml.begin_transaction)(pool=pool)

        @app.tool()
        def commit() -> dict:
            return _wrap(write_dml.commit)(pool=pool)

        @app.tool()
        def rollback() -> dict:
            return _wrap(write_dml.rollback)(pool=pool)

        @app.tool()
        def kill_query(process_id: int, confirm: int) -> dict:
            return _wrap(diagnostics.kill_query)(pool=pool, process_id=process_id, confirm=confirm)

        @app.tool()
        def generate_test_data(
            database: str, table: str, count: int = 100,
            overrides: dict[str, Any] | None = None,
        ) -> dict:
            return _wrap(devhelpers.generate_test_data)(
                pool=pool, database=database, table=table, count=count, overrides=overrides,
            )

        @app.tool()
        def create_database(database: str) -> dict:
            return _wrap(write_ddl.create_database)(pool=pool, database=database)

    # --- admin tools ---
    if cfg.mode.allows_ddl:
        @app.tool()
        def drop_database(database: str, confirm: str) -> dict:
            return _wrap(write_ddl.drop_database)(pool=pool, database=database, confirm=confirm)

        @app.tool()
        def create_table(
            database: str, table: str, columns: list[dict],
            primary_key: list[str] | None = None,
            indexes: list[dict] | None = None,
        ) -> dict:
            return _wrap(write_ddl.create_table)(
                pool=pool, database=database, table=table,
                columns=columns, primary_key=primary_key, indexes=indexes,
            )

        @app.tool()
        def alter_table(
            database: str, table: str,
            add: list[dict] | None = None,
            modify: list[dict] | None = None,
            drop: list[str] | None = None,
        ) -> dict:
            return _wrap(write_ddl.alter_table)(
                pool=pool, database=database, table=table, add=add, modify=modify, drop=drop,
            )

        @app.tool()
        def drop_table(database: str, table: str, confirm: str) -> dict:
            return _wrap(write_ddl.drop_table)(pool=pool, database=database, table=table, confirm=confirm)

        @app.tool()
        def truncate_table(database: str, table: str, confirm: str) -> dict:
            return _wrap(write_ddl.truncate_table)(
                pool=pool, database=database, table=table, confirm=confirm,
            )

        @app.tool()
        def create_index(
            database: str, table: str, name: str, columns: list[str], unique: bool = False,
        ) -> dict:
            return _wrap(write_ddl.create_index)(
                pool=pool, database=database, table=table, name=name, columns=columns, unique=unique,
            )

        @app.tool()
        def drop_index(database: str, table: str, name: str) -> dict:
            return _wrap(write_ddl.drop_index)(pool=pool, database=database, table=table, name=name)

        @app.tool()
        def rename_table(database: str, old_name: str, new_name: str) -> dict:
            return _wrap(write_ddl.rename_table)(
                pool=pool, database=database, old_name=old_name, new_name=new_name,
            )

        @app.tool()
        def reset_table(database: str, table: str, confirm: str, seed_count: int = 0) -> dict:
            return _wrap(devhelpers.reset_table)(
                pool=pool, database=database, table=table, confirm=confirm, seed_count=seed_count,
            )

    return app, pool


def main() -> None:
    cfg = load_config()
    app, pool = build_app(cfg)
    try:
        # FastMCP defaults to stdio
        app.run()
    finally:
        pool.close()


if __name__ == "__main__":
    main()
