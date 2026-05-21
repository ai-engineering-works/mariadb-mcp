"""Unit-test that tool registration respects MCP_MODE."""
import asyncio

import pytest

from mariadb_mcp.server import build_app


@pytest.fixture
def cfg_factory(db_params, test_schema, monkeypatch):
    def make(mode: str):
        monkeypatch.setenv("DB_HOST", str(db_params["host"]))
        monkeypatch.setenv("DB_PORT", str(db_params["port"]))
        monkeypatch.setenv("DB_USER", str(db_params["user"]))
        monkeypatch.setenv("DB_PASSWORD", str(db_params["password"]))
        monkeypatch.setenv("DB_NAME", test_schema)
        monkeypatch.setenv("MCP_MODE", mode)
        from mariadb_mcp.config import load_config
        return load_config(env_file=None)
    return make


def _tool_names(app):
    """Enumerate registered FastMCP tools. Handles FastMCP 2.x and 3.x APIs."""
    # FastMCP 2.x path
    if hasattr(app, "_tool_manager") and hasattr(app._tool_manager, "_tools"):
        return set(app._tool_manager._tools.keys())
    # FastMCP 3.x newer attr name
    if hasattr(app, "_tool_manager") and hasattr(app._tool_manager, "tools"):
        return set(app._tool_manager.tools.keys())
    # Direct dict attrs
    for attr in ("tools", "_tools"):
        val = getattr(app, attr, None)
        if isinstance(val, dict):
            return set(val.keys())
    # FastMCP 3.x async list_tools() — returns list of FunctionTool with .name
    if hasattr(app, "list_tools"):
        result = asyncio.run(app.list_tools())
        return {t.name for t in result}
    raise AssertionError(
        f"Could not enumerate FastMCP tools (FastMCP version: {type(app).__module__})\n"
        f"Available attrs: {[a for a in dir(app) if not a.startswith('__')]}"
    )


def test_read_only_mode_omits_writes(cfg_factory):
    app, pool = build_app(cfg_factory("read_only"))
    try:
        names = _tool_names(app)
        assert "list_databases" in names
        assert "execute_sql" in names
        assert "insert_row" not in names
        assert "drop_table" not in names
        assert "create_database" not in names
        assert "kill_query" not in names
    finally:
        pool.close()


def test_read_write_mode_adds_dml(cfg_factory):
    app, pool = build_app(cfg_factory("read_write"))
    try:
        names = _tool_names(app)
        assert "insert_row" in names
        assert "update_rows" in names
        assert "delete_rows" in names
        assert "create_database" in names
        assert "kill_query" in names
        assert "generate_test_data" in names
        assert "drop_table" not in names
        assert "create_table" not in names
    finally:
        pool.close()


def test_admin_mode_adds_ddl(cfg_factory):
    app, pool = build_app(cfg_factory("admin"))
    try:
        names = _tool_names(app)
        assert "create_table" in names
        assert "alter_table" in names
        assert "drop_table" in names
        assert "truncate_table" in names
        assert "drop_database" in names
        assert "create_index" in names
        assert "drop_index" in names
        assert "rename_table" in names
        assert "reset_table" in names
    finally:
        pool.close()
