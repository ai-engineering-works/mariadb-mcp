"""
Shared DB fixture. Uses MARIADB_TEST_DSN if set (mysql://user:pass@host:port/db),
otherwise spins up a testcontainers MariaDB.

DSN env var lets you run tests against a local MariaDB without Docker.
"""
from __future__ import annotations

import os
import urllib.parse
import uuid

import pymysql
import pytest


def _parse_dsn(dsn: str) -> dict:
    p = urllib.parse.urlparse(dsn)
    if p.scheme not in ("mysql", "mariadb"):
        raise ValueError(f"DSN scheme must be mysql:// or mariadb:// (got {p.scheme})")
    db = p.path.lstrip("/") or None
    return {
        "host": p.hostname or "localhost",
        "port": p.port or 3306,
        "user": urllib.parse.unquote(p.username or ""),
        "password": urllib.parse.unquote(p.password or ""),
        "database": db,
    }


@pytest.fixture(scope="session")
def db_params():
    """Yields a dict with connection params for the normal test user.

    The dict may also contain an ``_admin_params`` key with root-level
    credentials needed to CREATE / DROP databases (used by test_schema).
    When MARIADB_TEST_DSN is set the same credentials are used for both
    (the DSN user is assumed to have sufficient privileges).
    """
    dsn = os.getenv("MARIADB_TEST_DSN")
    if dsn:
        params = _parse_dsn(dsn)
        params.pop("database", None)
        # Assume the DSN user has CREATE/DROP DATABASE rights.
        params["_admin_params"] = params.copy()
        yield params
        return

    # Fallback: testcontainers
    try:
        from testcontainers.mysql import MySqlContainer
    except ImportError:
        pytest.skip("No MARIADB_TEST_DSN set and testcontainers not installed")

    with MySqlContainer("mariadb:11") as container:
        host = container.get_container_host_ip()
        port = int(container.get_exposed_port(3306))
        user_params = {
            "host": host,
            "port": port,
            "user": container.username,
            "password": container.password,
        }
        admin_params = {
            "host": host,
            "port": port,
            "user": "root",
            "password": container.root_password,
        }
        user_params["_admin_params"] = admin_params
        yield user_params


@pytest.fixture
def test_schema(db_params):
    """Creates a fresh database per test, drops it after.

    Uses admin (root) credentials for CREATE/DROP DATABASE so that the
    normal ``test`` user — which lacks global DDL rights — can still be
    used by the Pool under test.
    """
    schema = "mcp_test_" + uuid.uuid4().hex[:8]
    admin = db_params.get("_admin_params", db_params)
    # Strip internal keys before passing to pymysql
    connect_kwargs = {k: v for k, v in admin.items() if not k.startswith("_")}
    conn = pymysql.connect(**connect_kwargs, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE `{schema}`")
            # Grant all on the new schema to the normal test user so the Pool
            # (which connects as that user) can use it.
            test_user = db_params["user"]
            cur.execute(
                f"GRANT ALL PRIVILEGES ON `{schema}`.* TO %s@'%%'",
                (test_user,),
            )
        yield schema
    finally:
        try:
            with conn.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS `{schema}`")
        finally:
            conn.close()


@pytest.fixture
def mcp_config(db_params, test_schema, monkeypatch):
    """Set env vars and return a fresh Config bound to the test schema."""
    from mariadb_mcp.config import load_config

    monkeypatch.setenv("DB_HOST", str(db_params["host"]))
    monkeypatch.setenv("DB_PORT", str(db_params["port"]))
    monkeypatch.setenv("DB_USER", str(db_params["user"]))
    monkeypatch.setenv("DB_PASSWORD", str(db_params["password"]))
    monkeypatch.setenv("DB_NAME", test_schema)
    monkeypatch.setenv("MCP_MODE", "admin")  # tests need full access
    monkeypatch.setenv("MCP_MAX_POOL_SIZE", "3")
    return load_config(env_file=None)
