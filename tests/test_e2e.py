"""
End-to-end test: launch the server as a subprocess over stdio and round-trip
tools/list + a couple of tools/call requests.

Uses FastMCP's Python client. If the import paths differ in your FastMCP version,
adapt the imports — the goal is to exercise the same path Claude Desktop would.
"""
import json
import os
import sys

import pytest


@pytest.mark.asyncio
async def test_stdio_roundtrip(db_params, test_schema):
    env = {
        **os.environ,
        "DB_HOST": str(db_params["host"]),
        "DB_PORT": str(db_params["port"]),
        "DB_USER": str(db_params["user"]),
        "DB_PASSWORD": str(db_params["password"]),
        "DB_NAME": test_schema,
        "MCP_MODE": "admin",
    }

    try:
        from fastmcp import Client
        from fastmcp.client.transports import PythonStdioTransport
    except ImportError as e:
        pytest.skip(f"FastMCP client/transport not importable: {e}")

    # PythonStdioTransport(script_path, ...) — FastMCP 3.x signature
    script_path = (
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "src",
            "mariadb_mcp",
            "__main__.py",
        )
    )
    script_path = os.path.normpath(script_path)

    transport = PythonStdioTransport(
        script_path=script_path,
        env=env,
        python_cmd=sys.executable,
    )

    async with Client(transport) as client:
        # 1) tools/list — verify expected tool names are present
        tools = await client.list_tools()
        names = {t.name for t in tools}
        assert "list_databases" in names, f"list_databases missing; got {names}"
        assert "create_table" in names, f"create_table missing; got {names}"
        assert "drop_database" in names, f"drop_database missing; got {names}"

        # 2) call list_databases — our test schema should be visible
        result = await client.call_tool("list_databases", {})
        data = _extract_data(result)
        assert data["ok"] is True, f"list_databases not ok: {data}"
        db_names = [r["name"] for r in data["data"]]
        assert test_schema in db_names, (
            f"test schema {test_schema!r} not found in {db_names}"
        )

        # 3) write: create a table
        create_result = await client.call_tool(
            "create_table",
            {
                "database": test_schema,
                "table": "e2e",
                "columns": [{"name": "id", "type": "INT"}],
            },
        )
        cdata = _extract_data(create_result)
        assert cdata["ok"] is True, f"create_table not ok: {cdata}"

        # 4) read: sample rows from the new (empty) table
        sample = await client.call_tool(
            "sample_rows",
            {
                "database": test_schema,
                "table": "e2e",
                "limit": 5,
            },
        )
        sdata = _extract_data(sample)
        assert sdata["ok"] is True, f"sample_rows not ok: {sdata}"
        assert sdata["data"]["rows"] == [], (
            f"Expected empty rows, got: {sdata['data']['rows']}"
        )


def _extract_data(result) -> dict:
    """Extract the uniform envelope dict from a CallToolResult.

    FastMCP 3.x CallToolResult has:
      .data           — structured output (dict/Any) when output_schema is set
      .structured_content — raw structured_content from the protocol
      .content        — list[ContentBlock] (TextContent, etc.)

    Our tools return plain dicts (no output_schema), so the server serialises
    them to JSON text inside .content[0].text.
    """
    # Path A: structured data field (populated when server declares output_schema)
    data_field = getattr(result, "data", None)
    if isinstance(data_field, dict):
        return data_field

    # Path B: content blocks — tools return JSON-serialised dicts as text
    content = getattr(result, "content", None)
    if content:
        first = content[0]
        text = getattr(first, "text", None)
        if text:
            return json.loads(text)

    raise AssertionError(f"Could not extract data from result: {result!r}")
