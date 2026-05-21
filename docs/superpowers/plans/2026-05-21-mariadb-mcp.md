# mariadb-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python MCP server for MariaDB exposing ~40 tools for developing, testing, and investigating against a MariaDB database, gated by a 3-tier safety mode (`read_only` / `read_write` / `admin`).

**Architecture:** Three layers — FastMCP tools (server.py, thin wiring) → pure operation functions (`operations/*.py`) → DB pool + safety classifier + formatters. Tools register conditionally based on `MCP_MODE` env var; an LLM literally cannot call a tool that isn't registered.

**Tech Stack:** Python 3.11+, `fastmcp>=2`, `PyMySQL` (pure-Python MariaDB driver), `sqlparse`, `pydantic`, `python-dotenv`. Tested with `pytest` + `testcontainers[mariadb]`. pip + venv (no uv).

**Reference spec:** `docs/superpowers/specs/2026-05-21-mariadb-mcp-design.md`

---

## Task 1: Project scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `requirements.txt`
- Create: `requirements-dev.txt`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `src/mariadb_mcp/__init__.py`
- Create: `src/mariadb_mcp/__main__.py`
- Create: `src/mariadb_mcp/operations/__init__.py`
- Create: `tests/__init__.py`

- [ ] **Step 1: Create `.gitignore`**

```gitignore
__pycache__/
*.pyc
*.pyo
*.egg-info/
.venv/
venv/
.env
.pytest_cache/
.mypy_cache/
.coverage
htmlcov/
dist/
build/
```

- [ ] **Step 2: Create `requirements.txt`**

```
fastmcp>=2.0
PyMySQL>=1.1.0
sqlparse>=0.5.0
pydantic>=2.5
python-dotenv>=1.0.0
```

- [ ] **Step 3: Create `requirements-dev.txt`**

```
-r requirements.txt
pytest>=8.0
pytest-asyncio>=0.23
testcontainers[mariadb]>=4.0
```

- [ ] **Step 4: Create `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "mariadb-mcp"
version = "0.1.0"
description = "Comprehensive Python MCP server for MariaDB development, testing, and investigation"
requires-python = ">=3.11"
readme = "README.md"
dependencies = [
    "fastmcp>=2.0",
    "PyMySQL>=1.1.0",
    "sqlparse>=0.5.0",
    "pydantic>=2.5",
    "python-dotenv>=1.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-asyncio>=0.23",
    "testcontainers[mariadb]>=4.0",
]

[project.scripts]
mariadb-mcp = "mariadb_mcp.__main__:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
```

- [ ] **Step 5: Create `.env.example`**

```dotenv
# Required
DB_HOST=localhost
DB_PORT=3306
DB_USER=mcp_readonly_user
DB_PASSWORD=changeme
DB_NAME=

# Optional
DB_CHARSET=utf8mb4
DB_SSL=false
# DB_SSL_CA=/path/to/ca.pem
# DB_SSL_CERT=/path/to/client-cert.pem
# DB_SSL_KEY=/path/to/client-key.pem
DB_SSL_VERIFY_CERT=true

# Safety mode: read_only | read_write | admin
MCP_MODE=read_only

# Limits
MCP_MAX_POOL_SIZE=10
MCP_MAX_ROWS=500
MCP_MAX_BYTES=1048576
MCP_QUERY_TIMEOUT_SEC=30
MCP_LOG_LEVEL=INFO
```

- [ ] **Step 6: Create empty package files**

`src/mariadb_mcp/__init__.py`:
```python
"""mariadb-mcp — Python MCP server for MariaDB."""
__version__ = "0.1.0"
```

`src/mariadb_mcp/__main__.py`:
```python
"""Entry point: `python -m mariadb_mcp` or `mariadb-mcp` console script."""
from mariadb_mcp.server import main

if __name__ == "__main__":
    main()
```

`src/mariadb_mcp/operations/__init__.py`: empty file
`tests/__init__.py`: empty file

- [ ] **Step 7: Set up venv and install**

Run:
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Expected: installs successfully, `pip show mariadb-mcp` shows the package.

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml requirements.txt requirements-dev.txt .env.example .gitignore src/ tests/
git commit -m "chore: scaffold mariadb-mcp package"
```

---

## Task 2: errors module

**Files:**
- Create: `src/mariadb_mcp/errors.py`
- Test: `tests/test_errors.py`

- [ ] **Step 1: Write the failing test**

`tests/test_errors.py`:
```python
from mariadb_mcp.errors import (
    ErrorCode,
    err,
    ok,
    MCPError,
)


def test_ok_wraps_data():
    assert ok({"x": 1}) == {"ok": True, "data": {"x": 1}}


def test_err_basic():
    result = err(ErrorCode.SAFETY_BLOCKED, "nope")
    assert result == {
        "ok": False,
        "error": {
            "code": "SAFETY_BLOCKED",
            "message": "nope",
            "sql_state": None,
            "hint": None,
        },
    }


def test_err_with_hint_and_sqlstate():
    result = err(
        ErrorCode.DB_ERROR,
        "syntax error",
        sql_state="42000",
        hint="check your quoting",
    )
    assert result["error"]["sql_state"] == "42000"
    assert result["error"]["hint"] == "check your quoting"


def test_mcp_error_carries_code():
    exc = MCPError(ErrorCode.CONFIRM_REQUIRED, "need confirm")
    assert exc.code is ErrorCode.CONFIRM_REQUIRED
    assert str(exc) == "need confirm"


def test_all_error_codes_have_string_value():
    for code in ErrorCode:
        assert isinstance(code.value, str)
        assert code.value == code.name
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_errors.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement errors module**

`src/mariadb_mcp/errors.py`:
```python
"""Uniform error codes and response envelope helpers."""
from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    MODE_FORBIDDEN = "MODE_FORBIDDEN"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    CONFIRM_MISMATCH = "CONFIRM_MISMATCH"
    MULTI_STATEMENT = "MULTI_STATEMENT"
    UNBOUNDED_WRITE = "UNBOUNDED_WRITE"
    DB_ERROR = "DB_ERROR"
    POOL_TIMEOUT = "POOL_TIMEOUT"
    TRUNCATED_RESULT = "TRUNCATED_RESULT"
    TRANSACTION_ALREADY_OPEN = "TRANSACTION_ALREADY_OPEN"
    NO_TRANSACTION = "NO_TRANSACTION"
    INVALID_ARG = "INVALID_ARG"


class MCPError(Exception):
    def __init__(self, code: ErrorCode, message: str, *, sql_state: str | None = None, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.sql_state = sql_state
        self.hint = hint


def ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def err(code: ErrorCode, message: str, *, sql_state: str | None = None, hint: str | None = None) -> dict:
    return {
        "ok": False,
        "error": {
            "code": code.value,
            "message": message,
            "sql_state": sql_state,
            "hint": hint,
        },
    }
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_errors.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/errors.py tests/test_errors.py
git commit -m "feat(errors): add error codes, MCPError, ok/err response envelopes"
```

---

## Task 3: formatting module

**Files:**
- Create: `src/mariadb_mcp/formatting.py`
- Test: `tests/test_formatting.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_formatting.py`:
```python
import base64
from datetime import date, datetime
from decimal import Decimal

from mariadb_mcp.formatting import (
    json_safe,
    truncate_rows,
)


def test_json_safe_decimal_to_string():
    assert json_safe(Decimal("1.23")) == "1.23"


def test_json_safe_datetime_to_iso():
    dt = datetime(2026, 5, 21, 14, 30, 0)
    assert json_safe(dt) == "2026-05-21T14:30:00"


def test_json_safe_date_to_iso():
    assert json_safe(date(2026, 5, 21)) == "2026-05-21"


def test_json_safe_bytes_to_base64_marker():
    result = json_safe(b"hello")
    assert result == {"__bytes__": True, "b64": base64.b64encode(b"hello").decode()}


def test_json_safe_bytearray_same_as_bytes():
    result = json_safe(bytearray(b"hi"))
    assert result == {"__bytes__": True, "b64": base64.b64encode(b"hi").decode()}


def test_json_safe_passthrough_primitives():
    assert json_safe(1) == 1
    assert json_safe("a") == "a"
    assert json_safe(None) is None
    assert json_safe(True) is True


def test_json_safe_nested_dict_and_list():
    d = {"a": Decimal("1"), "b": [date(2026, 1, 1), b"x"]}
    out = json_safe(d)
    assert out["a"] == "1"
    assert out["b"][0] == "2026-01-01"
    assert out["b"][1]["__bytes__"] is True


def test_truncate_rows_under_limit_not_truncated():
    rows = [{"a": i} for i in range(5)]
    result = truncate_rows(rows, max_rows=10, max_bytes=10_000)
    assert result.rows == rows
    assert result.truncated is False
    assert result.truncation_reason is None


def test_truncate_rows_row_cap():
    rows = [{"a": i} for i in range(20)]
    result = truncate_rows(rows, max_rows=5, max_bytes=10_000)
    assert len(result.rows) == 5
    assert result.truncated is True
    assert result.truncation_reason == "rows"


def test_truncate_rows_byte_cap():
    rows = [{"a": "x" * 1000} for _ in range(10)]
    result = truncate_rows(rows, max_rows=100, max_bytes=2000)
    assert len(result.rows) < 10
    assert result.truncated is True
    assert result.truncation_reason == "bytes"
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_formatting.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement formatting module**

`src/mariadb_mcp/formatting.py`:
```python
"""JSON-safe converters and output truncation."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any


def json_safe(value: Any) -> Any:
    """Recursively convert DB types to JSON-serializable values."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, (bytes, bytearray)):
        return {"__bytes__": True, "b64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    return str(value)


@dataclass
class TruncationResult:
    rows: list[dict]
    truncated: bool
    truncation_reason: str | None  # "rows" | "bytes" | None
    original_count: int


def truncate_rows(rows: list[dict], *, max_rows: int, max_bytes: int) -> TruncationResult:
    """Cap rows by count first, then by serialized JSON byte size."""
    original = len(rows)

    # Row cap
    if original > max_rows:
        return TruncationResult(
            rows=rows[:max_rows],
            truncated=True,
            truncation_reason="rows",
            original_count=original,
        )

    # Byte cap — accumulate until we'd exceed
    kept: list[dict] = []
    running = 2  # for surrounding []
    for row in rows:
        encoded = json.dumps(json_safe(row), ensure_ascii=False, separators=(",", ":"))
        if running + len(encoded) + 1 > max_bytes and kept:
            return TruncationResult(
                rows=kept,
                truncated=True,
                truncation_reason="bytes",
                original_count=original,
            )
        kept.append(row)
        running += len(encoded) + 1  # +1 for comma

    return TruncationResult(
        rows=kept,
        truncated=False,
        truncation_reason=None,
        original_count=original,
    )
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_formatting.py -v`
Expected: PASS (10 tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/formatting.py tests/test_formatting.py
git commit -m "feat(formatting): add JSON-safe converters and row/byte truncation"
```

---

## Task 4: config module

**Files:**
- Create: `src/mariadb_mcp/config.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_config.py`:
```python
import os

import pytest

from mariadb_mcp.config import Config, Mode, load_config


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(("DB_", "MCP_")):
            monkeypatch.delenv(k, raising=False)


def test_required_fields(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    cfg = load_config()
    assert isinstance(cfg, Config)
    assert cfg.db_user == "u"
    assert cfg.db_password == "p"
    assert cfg.db_host == "localhost"
    assert cfg.db_port == 3306


def test_missing_user_raises(monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "p")
    with pytest.raises(ValueError, match="DB_USER"):
        load_config()


def test_missing_password_raises(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    with pytest.raises(ValueError, match="DB_PASSWORD"):
        load_config()


def test_mode_default_is_read_only(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    cfg = load_config()
    assert cfg.mode is Mode.READ_ONLY


def test_mode_read_write(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_MODE", "read_write")
    cfg = load_config()
    assert cfg.mode is Mode.READ_WRITE


def test_mode_admin(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_MODE", "admin")
    cfg = load_config()
    assert cfg.mode is Mode.ADMIN


def test_mode_invalid_raises(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_MODE", "yolo")
    with pytest.raises(ValueError, match="MCP_MODE"):
        load_config()


def test_limits_parsed_as_int(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_MAX_ROWS", "100")
    monkeypatch.setenv("MCP_MAX_BYTES", "2048")
    monkeypatch.setenv("MCP_MAX_POOL_SIZE", "5")
    cfg = load_config()
    assert cfg.max_rows == 100
    assert cfg.max_bytes == 2048
    assert cfg.max_pool_size == 5


def test_ssl_parsing(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("DB_SSL", "true")
    monkeypatch.setenv("DB_SSL_CA", "/tmp/ca.pem")
    monkeypatch.setenv("DB_SSL_VERIFY_CERT", "false")
    cfg = load_config()
    assert cfg.db_ssl is True
    assert cfg.db_ssl_ca == "/tmp/ca.pem"
    assert cfg.db_ssl_verify_cert is False


def test_mode_includes_helpers():
    assert Mode.READ_ONLY.allows_read is True
    assert Mode.READ_ONLY.allows_write is False
    assert Mode.READ_ONLY.allows_ddl is False
    assert Mode.READ_WRITE.allows_write is True
    assert Mode.READ_WRITE.allows_ddl is False
    assert Mode.ADMIN.allows_ddl is True
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_config.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement config module**

`src/mariadb_mcp/config.py`:
```python
"""Environment-driven configuration."""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from dotenv import load_dotenv


def _to_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _to_int(value: str | None, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


class Mode(str, Enum):
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"
    ADMIN = "admin"

    @property
    def allows_read(self) -> bool:
        return True

    @property
    def allows_write(self) -> bool:
        return self in (Mode.READ_WRITE, Mode.ADMIN)

    @property
    def allows_ddl(self) -> bool:
        return self is Mode.ADMIN


@dataclass(frozen=True)
class Config:
    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str | None
    db_charset: str
    db_ssl: bool
    db_ssl_ca: str | None
    db_ssl_cert: str | None
    db_ssl_key: str | None
    db_ssl_verify_cert: bool
    mode: Mode
    max_pool_size: int
    max_rows: int
    max_bytes: int
    query_timeout_sec: int
    log_level: str


def load_config(env_file: str | None = ".env") -> Config:
    if env_file:
        load_dotenv(env_file, override=False)

    user = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")
    if not user:
        raise ValueError("DB_USER environment variable is required")
    if password is None:
        raise ValueError("DB_PASSWORD environment variable is required")

    mode_str = os.getenv("MCP_MODE", "read_only").strip().lower()
    try:
        mode = Mode(mode_str)
    except ValueError as e:
        raise ValueError(
            f"MCP_MODE must be one of read_only, read_write, admin (got {mode_str!r})"
        ) from e

    name = os.getenv("DB_NAME") or None

    return Config(
        db_host=os.getenv("DB_HOST", "localhost"),
        db_port=_to_int(os.getenv("DB_PORT"), 3306),
        db_user=user,
        db_password=password,
        db_name=name,
        db_charset=os.getenv("DB_CHARSET", "utf8mb4"),
        db_ssl=_to_bool(os.getenv("DB_SSL"), False),
        db_ssl_ca=os.getenv("DB_SSL_CA") or None,
        db_ssl_cert=os.getenv("DB_SSL_CERT") or None,
        db_ssl_key=os.getenv("DB_SSL_KEY") or None,
        db_ssl_verify_cert=_to_bool(os.getenv("DB_SSL_VERIFY_CERT"), True),
        mode=mode,
        max_pool_size=_to_int(os.getenv("MCP_MAX_POOL_SIZE"), 10),
        max_rows=_to_int(os.getenv("MCP_MAX_ROWS"), 500),
        max_bytes=_to_int(os.getenv("MCP_MAX_BYTES"), 1_048_576),
        query_timeout_sec=_to_int(os.getenv("MCP_QUERY_TIMEOUT_SEC"), 30),
        log_level=os.getenv("MCP_LOG_LEVEL", "INFO").upper(),
    )
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_config.py -v`
Expected: PASS (10 tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/config.py tests/test_config.py
git commit -m "feat(config): env-driven config with Mode enum and helpers"
```

---

## Task 5: safety classifier

**Files:**
- Create: `src/mariadb_mcp/safety.py`
- Test: `tests/test_safety.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_safety.py`:
```python
import pytest

from mariadb_mcp.config import Mode
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.safety import (
    StmtClass,
    classify,
    enforce,
)


# --- classify() ---

def test_classify_select():
    r = classify("SELECT * FROM t")
    assert r.cls is StmtClass.READ
    assert r.first_keyword == "SELECT"


def test_classify_show():
    assert classify("SHOW TABLES").cls is StmtClass.READ


def test_classify_describe():
    assert classify("DESCRIBE t").cls is StmtClass.READ
    assert classify("DESC t").cls is StmtClass.READ


def test_classify_explain():
    assert classify("EXPLAIN SELECT 1").cls is StmtClass.READ


def test_classify_with_cte():
    assert classify("WITH x AS (SELECT 1) SELECT * FROM x").cls is StmtClass.READ


def test_classify_use():
    assert classify("USE mydb").cls is StmtClass.READ


def test_classify_insert():
    assert classify("INSERT INTO t VALUES (1)").cls is StmtClass.WRITE


def test_classify_update():
    assert classify("UPDATE t SET x=1 WHERE id=1").cls is StmtClass.WRITE


def test_classify_delete():
    assert classify("DELETE FROM t WHERE id=1").cls is StmtClass.WRITE


def test_classify_replace():
    assert classify("REPLACE INTO t VALUES (1)").cls is StmtClass.WRITE


def test_classify_create():
    assert classify("CREATE TABLE t (id INT)").cls is StmtClass.DDL


def test_classify_alter():
    assert classify("ALTER TABLE t ADD c INT").cls is StmtClass.DDL


def test_classify_drop():
    assert classify("DROP TABLE t").cls is StmtClass.DDL


def test_classify_truncate():
    assert classify("TRUNCATE TABLE t").cls is StmtClass.DDL


def test_classify_grant():
    assert classify("GRANT SELECT ON *.* TO u").cls is StmtClass.DDL


def test_classify_strips_comments():
    r = classify("/* hi */ -- comment\nSELECT 1")
    assert r.cls is StmtClass.READ


def test_classify_empty_raises():
    with pytest.raises(MCPError) as exc:
        classify("")
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_classify_unknown_keyword_raises():
    with pytest.raises(MCPError) as exc:
        classify("FROBNICATE x")
    assert exc.value.code is ErrorCode.SAFETY_BLOCKED


# --- multi-statement reject ---

def test_classify_multi_statement_rejected():
    with pytest.raises(MCPError) as exc:
        classify("SELECT 1; SELECT 2")
    assert exc.value.code is ErrorCode.MULTI_STATEMENT


def test_classify_trailing_semicolon_allowed():
    # one statement plus optional trailing ; is fine
    assert classify("SELECT 1;").cls is StmtClass.READ


# --- WHERE clause check ---

def test_classify_update_without_where_flagged():
    r = classify("UPDATE t SET x=1")
    assert r.cls is StmtClass.WRITE
    assert r.unbounded_write is True


def test_classify_delete_without_where_flagged():
    r = classify("DELETE FROM t")
    assert r.unbounded_write is True


def test_classify_update_with_where_not_unbounded():
    r = classify("UPDATE t SET x=1 WHERE id=1")
    assert r.unbounded_write is False


# --- enforce() — mode + special rules ---

def test_enforce_read_in_read_only_passes():
    enforce(classify("SELECT 1"), mode=Mode.READ_ONLY)


def test_enforce_write_in_read_only_rejected():
    with pytest.raises(MCPError) as exc:
        enforce(classify("INSERT INTO t VALUES (1)"), mode=Mode.READ_ONLY)
    assert exc.value.code is ErrorCode.MODE_FORBIDDEN


def test_enforce_write_in_read_write_passes():
    enforce(classify("INSERT INTO t VALUES (1)"), mode=Mode.READ_WRITE)


def test_enforce_ddl_in_read_write_rejected():
    with pytest.raises(MCPError) as exc:
        enforce(classify("DROP TABLE t"), mode=Mode.READ_WRITE)
    assert exc.value.code is ErrorCode.MODE_FORBIDDEN


def test_enforce_ddl_in_admin_passes_with_confirm():
    info = classify("DROP TABLE mydb.users")
    enforce(info, mode=Mode.ADMIN, confirm="users")


def test_enforce_drop_table_needs_confirm():
    with pytest.raises(MCPError) as exc:
        enforce(classify("DROP TABLE mydb.users"), mode=Mode.ADMIN)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED


def test_enforce_drop_table_confirm_mismatch():
    with pytest.raises(MCPError) as exc:
        enforce(classify("DROP TABLE mydb.users"), mode=Mode.ADMIN, confirm="wrong")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_enforce_truncate_needs_confirm():
    with pytest.raises(MCPError) as exc:
        enforce(classify("TRUNCATE TABLE t"), mode=Mode.ADMIN)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED


def test_enforce_drop_database_needs_confirm():
    with pytest.raises(MCPError) as exc:
        enforce(classify("DROP DATABASE foo"), mode=Mode.ADMIN)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED


def test_enforce_drop_database_confirm_matches():
    enforce(classify("DROP DATABASE foo"), mode=Mode.ADMIN, confirm="foo")


def test_enforce_unbounded_delete_rejected_by_default():
    with pytest.raises(MCPError) as exc:
        enforce(classify("DELETE FROM t"), mode=Mode.READ_WRITE)
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_enforce_unbounded_delete_allowed_with_flag():
    enforce(classify("DELETE FROM t"), mode=Mode.READ_WRITE, allow_unbounded=True)


def test_enforce_unbounded_update_rejected_by_default():
    with pytest.raises(MCPError) as exc:
        enforce(classify("UPDATE t SET x=1"), mode=Mode.READ_WRITE)
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_safety.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement safety module**

`src/mariadb_mcp/safety.py`:
```python
"""SQL classifier and mode/confirmation gate."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

import sqlparse

from mariadb_mcp.config import Mode
from mariadb_mcp.errors import ErrorCode, MCPError

READ_KEYWORDS = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "USE", "WITH"}
WRITE_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "REPLACE"}
DDL_KEYWORDS = {
    "CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "GRANT", "REVOKE",
}


class StmtClass(str, Enum):
    READ = "read"
    WRITE = "write"
    DDL = "ddl"


@dataclass
class StmtInfo:
    first_keyword: str
    cls: StmtClass
    unbounded_write: bool   # UPDATE/DELETE without WHERE
    is_drop_database: bool
    is_drop_table: bool
    is_truncate: bool
    target_name: str | None  # bare table/db name from DROP/TRUNCATE if extractable
    normalized_sql: str      # comments stripped


_WS = re.compile(r"\s+")


def _strip_comments_and_normalize(sql: str) -> str:
    # sqlparse.format gives us comment-stripped, whitespace-normalized output
    cleaned = sqlparse.format(sql, strip_comments=True).strip()
    return _WS.sub(" ", cleaned)


def _extract_target_name(stmt_upper: str) -> str | None:
    # Handles "DROP TABLE [IF EXISTS] [db.]name", "TRUNCATE [TABLE] [db.]name",
    # "DROP DATABASE [IF EXISTS] name". Returns the bare object name (last segment).
    m = re.match(
        r"^(?:DROP\s+(?:TABLE|DATABASE)|TRUNCATE(?:\s+TABLE)?)\s+(?:IF\s+EXISTS\s+)?([`\"\w.]+)",
        stmt_upper,
    )
    if not m:
        return None
    raw = m.group(1).replace("`", "").replace('"', "")
    return raw.split(".")[-1]


def classify(sql: str) -> StmtInfo:
    if sql is None or not sql.strip():
        raise MCPError(ErrorCode.INVALID_ARG, "sql is empty")

    normalized = _strip_comments_and_normalize(sql)
    if not normalized:
        raise MCPError(ErrorCode.INVALID_ARG, "sql is empty after stripping comments")

    # Multi-statement: split, count non-empty
    parsed = sqlparse.parse(normalized)
    non_empty = [p for p in parsed if str(p).strip().rstrip(";").strip()]
    if len(non_empty) > 1:
        raise MCPError(
            ErrorCode.MULTI_STATEMENT,
            "Multi-statement SQL not allowed; submit one statement at a time.",
        )

    # First keyword
    stripped = normalized.rstrip(";").strip()
    upper = stripped.upper()
    first_word_match = re.match(r"^(\w+)", upper)
    if not first_word_match:
        raise MCPError(ErrorCode.SAFETY_BLOCKED, "Could not identify SQL statement type.")
    first_keyword = first_word_match.group(1)

    if first_keyword in READ_KEYWORDS:
        cls = StmtClass.READ
    elif first_keyword in WRITE_KEYWORDS:
        cls = StmtClass.WRITE
    elif first_keyword in DDL_KEYWORDS:
        cls = StmtClass.DDL
    else:
        raise MCPError(
            ErrorCode.SAFETY_BLOCKED,
            f"Unsupported SQL statement type: {first_keyword}",
        )

    unbounded = False
    if first_keyword in {"UPDATE", "DELETE"}:
        # naive but effective: WHERE keyword must appear as a token
        if not re.search(r"\bWHERE\b", upper):
            unbounded = True

    is_drop_table = first_keyword == "DROP" and re.match(r"^DROP\s+TABLE\b", upper) is not None
    is_drop_db = first_keyword == "DROP" and re.match(r"^DROP\s+DATABASE\b", upper) is not None
    is_truncate = first_keyword == "TRUNCATE"
    target = _extract_target_name(upper) if (is_drop_table or is_drop_db or is_truncate) else None

    return StmtInfo(
        first_keyword=first_keyword,
        cls=cls,
        unbounded_write=unbounded,
        is_drop_database=is_drop_db,
        is_drop_table=is_drop_table,
        is_truncate=is_truncate,
        target_name=target,
        normalized_sql=stripped,
    )


def enforce(
    info: StmtInfo,
    *,
    mode: Mode,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> None:
    """Raise MCPError if the statement is not permitted under the given mode."""
    if info.cls is StmtClass.READ:
        return
    if info.cls is StmtClass.WRITE:
        if not mode.allows_write:
            raise MCPError(
                ErrorCode.MODE_FORBIDDEN,
                f"Write operations require MCP_MODE=read_write or admin (current: {mode.value}).",
                hint="Set MCP_MODE=read_write and restart the server.",
            )
        if info.unbounded_write and not allow_unbounded:
            raise MCPError(
                ErrorCode.UNBOUNDED_WRITE,
                f"{info.first_keyword} without WHERE rejected. "
                "Add a WHERE clause or pass allow_unbounded=true.",
            )
        return

    # DDL
    if not mode.allows_ddl:
        raise MCPError(
            ErrorCode.MODE_FORBIDDEN,
            f"DDL operations require MCP_MODE=admin (current: {mode.value}).",
            hint="Set MCP_MODE=admin and restart the server.",
        )
    if info.is_drop_database or info.is_drop_table or info.is_truncate:
        if confirm is None:
            raise MCPError(
                ErrorCode.CONFIRM_REQUIRED,
                f"{info.first_keyword} requires confirm argument matching the target name "
                f"({info.target_name!r}).",
            )
        if info.target_name is None or confirm != info.target_name:
            raise MCPError(
                ErrorCode.CONFIRM_MISMATCH,
                f"confirm={confirm!r} does not match target {info.target_name!r}.",
            )
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_safety.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/safety.py tests/test_safety.py
git commit -m "feat(safety): SQL classifier + mode/confirm enforcement"
```

---

## Task 6: DB connection pool

**Files:**
- Create: `src/mariadb_mcp/db.py`
- Create: `tests/conftest.py`
- Test: `tests/test_db.py`

- [ ] **Step 1: Write the conftest with DB fixture**

`tests/conftest.py`:
```python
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
    dsn = os.getenv("MARIADB_TEST_DSN")
    if dsn:
        params = _parse_dsn(dsn)
        # Drop the database name; tests create their own schema
        params.pop("database", None)
        yield params
        return

    # Fallback: testcontainers
    try:
        from testcontainers.mysql import MySqlContainer
    except ImportError:
        pytest.skip("No MARIADB_TEST_DSN set and testcontainers not installed")

    with MySqlContainer("mariadb:11") as container:
        yield {
            "host": container.get_container_host_ip(),
            "port": int(container.get_exposed_port(3306)),
            "user": container.username,
            "password": container.password,
        }


@pytest.fixture
def test_schema(db_params):
    """Creates a fresh database per test, drops it after."""
    schema = "mcp_test_" + uuid.uuid4().hex[:8]
    conn = pymysql.connect(**db_params, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE `{schema}`")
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

    monkeypatch.setenv("DB_HOST", db_params["host"])
    monkeypatch.setenv("DB_PORT", str(db_params["port"]))
    monkeypatch.setenv("DB_USER", db_params["user"])
    monkeypatch.setenv("DB_PASSWORD", db_params["password"])
    monkeypatch.setenv("DB_NAME", test_schema)
    monkeypatch.setenv("MCP_MODE", "admin")  # tests need full access
    monkeypatch.setenv("MCP_MAX_POOL_SIZE", "3")
    return load_config(env_file=None)
```

- [ ] **Step 2: Write the failing DB tests**

`tests/test_db.py`:
```python
import threading
import time

import pytest

from mariadb_mcp.db import Pool, fetch_all, fetch_one, execute
from mariadb_mcp.errors import ErrorCode, MCPError


def test_pool_execute_select_1(mcp_config):
    pool = Pool(mcp_config)
    try:
        rows = fetch_all(pool, "SELECT 1 AS x")
        assert rows == [{"x": 1}]
    finally:
        pool.close()


def test_pool_fetch_one(mcp_config):
    pool = Pool(mcp_config)
    try:
        row = fetch_one(pool, "SELECT 1 AS x, 'hi' AS y")
        assert row == {"x": 1, "y": "hi"}
    finally:
        pool.close()


def test_pool_execute_with_params(mcp_config):
    pool = Pool(mcp_config)
    try:
        rows = fetch_all(pool, "SELECT %s AS a, %s AS b", (42, "x"))
        assert rows == [{"a": 42, "b": "x"}]
    finally:
        pool.close()


def test_pool_execute_returns_rowcount(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        result = execute(pool, f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1), (2)")
        assert result.rowcount == 2
    finally:
        pool.close()


def test_pool_db_error_maps(mcp_config):
    pool = Pool(mcp_config)
    try:
        with pytest.raises(MCPError) as exc:
            fetch_all(pool, "SELECT * FROM nonexistent_table_xyz")
        assert exc.value.code is ErrorCode.DB_ERROR
        assert exc.value.sql_state is not None
    finally:
        pool.close()


def test_pool_bounded_by_max_size(mcp_config):
    """Pool size = 3; 5 concurrent queries should still all succeed (queued)."""
    pool = Pool(mcp_config)
    results = []
    errors = []

    def worker():
        try:
            row = fetch_one(pool, "SELECT SLEEP(0.1), 1 AS x")
            results.append(row["x"])
        except Exception as e:
            errors.append(e)

    try:
        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert not errors
        assert results == [1] * 5
    finally:
        pool.close()


def test_transaction_commit(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        with pool.transaction() as tx:
            tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1)")
            tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (2)")
        rows = fetch_all(pool, f"SELECT * FROM `{mcp_config.db_name}`.t ORDER BY id")
        assert rows == [{"id": 1}, {"id": 2}]
    finally:
        pool.close()


def test_transaction_rollback_on_exception(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        with pytest.raises(RuntimeError):
            with pool.transaction() as tx:
                tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1)")
                raise RuntimeError("boom")
        rows = fetch_all(pool, f"SELECT * FROM `{mcp_config.db_name}`.t")
        assert rows == []
    finally:
        pool.close()
```

- [ ] **Step 3: Run tests to verify failure**

Run: `pytest tests/test_db.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 4: Implement DB module**

`src/mariadb_mcp/db.py`:
```python
"""PyMySQL-based connection pool + execute helpers."""
from __future__ import annotations

import contextlib
import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any, Iterator, Sequence

import pymysql
import pymysql.cursors
from pymysql.connections import Connection

from mariadb_mcp.config import Config
from mariadb_mcp.errors import ErrorCode, MCPError

log = logging.getLogger(__name__)

DEFAULT_ACQUIRE_TIMEOUT = 30.0


@dataclass
class ExecuteResult:
    rowcount: int
    lastrowid: int | None


def _build_connect_kwargs(cfg: Config) -> dict:
    kwargs: dict[str, Any] = {
        "host": cfg.db_host,
        "port": cfg.db_port,
        "user": cfg.db_user,
        "password": cfg.db_password,
        "charset": cfg.db_charset,
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": True,
        "connect_timeout": 10,
        "read_timeout": cfg.query_timeout_sec,
        "write_timeout": cfg.query_timeout_sec,
    }
    if cfg.db_name:
        kwargs["database"] = cfg.db_name
    if cfg.db_ssl:
        ssl_args: dict[str, Any] = {}
        if cfg.db_ssl_ca:
            ssl_args["ca"] = cfg.db_ssl_ca
        if cfg.db_ssl_cert:
            ssl_args["cert"] = cfg.db_ssl_cert
        if cfg.db_ssl_key:
            ssl_args["key"] = cfg.db_ssl_key
        ssl_args["check_hostname"] = cfg.db_ssl_verify_cert
        kwargs["ssl"] = ssl_args
    return kwargs


class Pool:
    """Bounded blocking connection pool. Thread-safe."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._connect_kwargs = _build_connect_kwargs(cfg)
        self._pool: queue.LifoQueue[Connection] = queue.LifoQueue(maxsize=cfg.max_pool_size)
        self._created = 0
        self._lock = threading.Lock()
        self._tx_lock = threading.Lock()
        self._tx_conn: Connection | None = None
        self._closed = False

    def _new_connection(self) -> Connection:
        return pymysql.connect(**self._connect_kwargs)

    def _acquire(self, timeout: float = DEFAULT_ACQUIRE_TIMEOUT) -> Connection:
        # Fast path: existing idle conn
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            pass

        # Slow path: create if under cap, else wait
        with self._lock:
            if self._created < self.cfg.max_pool_size:
                conn = self._new_connection()
                self._created += 1
                return conn

        try:
            return self._pool.get(timeout=timeout)
        except queue.Empty as e:
            raise MCPError(
                ErrorCode.POOL_TIMEOUT,
                f"Could not acquire a connection within {timeout}s "
                f"(pool size {self.cfg.max_pool_size}).",
            ) from e

    def _release(self, conn: Connection) -> None:
        if self._closed:
            try:
                conn.close()
            finally:
                with self._lock:
                    self._created -= 1
            return
        try:
            conn.ping(reconnect=True)
            self._pool.put_nowait(conn)
        except Exception:
            try:
                conn.close()
            finally:
                with self._lock:
                    self._created -= 1

    @contextlib.contextmanager
    def connection(self) -> Iterator[Connection]:
        conn = self._acquire()
        try:
            yield conn
        finally:
            self._release(conn)

    @contextlib.contextmanager
    def transaction(self) -> Iterator["TxCursor"]:
        with self._tx_lock:
            if self._tx_conn is not None:
                raise MCPError(
                    ErrorCode.TRANSACTION_ALREADY_OPEN,
                    "Another transaction is already in progress; commit or rollback first.",
                )
            conn = self._acquire()
            conn.autocommit(False)
            self._tx_conn = conn
        try:
            cur = conn.cursor()
            yield TxCursor(cur)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            with self._tx_lock:
                self._tx_conn = None
            conn.autocommit(True)
            self._release(conn)

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                conn = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                conn.close()
            except Exception:
                pass


class TxCursor:
    """Thin wrapper around a PyMySQL cursor used inside Pool.transaction()."""

    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> ExecuteResult:
        try:
            self._cur.execute(sql, params)
        except pymysql.MySQLError as e:
            _raise_db(e)
        return ExecuteResult(rowcount=self._cur.rowcount, lastrowid=self._cur.lastrowid)

    def fetch_all(self) -> list[dict]:
        return list(self._cur.fetchall())


def _raise_db(e: pymysql.MySQLError) -> None:
    args = e.args
    code = args[0] if args else None
    msg = args[1] if len(args) > 1 else str(e)
    sql_state = None
    if hasattr(e, "sqlstate"):
        sql_state = e.sqlstate  # type: ignore[attr-defined]
    raise MCPError(
        ErrorCode.DB_ERROR,
        f"{msg} (MySQL error {code})",
        sql_state=sql_state,
    ) from e


def fetch_all(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        except pymysql.MySQLError as e:
            _raise_db(e)


def fetch_one(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> dict | None:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
                return row
        except pymysql.MySQLError as e:
            _raise_db(e)


def execute(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> ExecuteResult:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return ExecuteResult(rowcount=cur.rowcount, lastrowid=cur.lastrowid)
        except pymysql.MySQLError as e:
            _raise_db(e)
```

- [ ] **Step 5: Run DB tests**

Run: `pytest tests/test_db.py -v`
Expected: PASS (8 tests). Requires either `MARIADB_TEST_DSN` env var pointing to a MariaDB, or Docker (testcontainers).

- [ ] **Step 6: Commit**

```bash
git add src/mariadb_mcp/db.py tests/test_db.py tests/conftest.py
git commit -m "feat(db): connection pool, fetch/execute helpers, transactions"
```

---

## Task 7: operations/schema.py

**Files:**
- Create: `src/mariadb_mcp/operations/schema.py`
- Test: `tests/test_schema.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_schema.py`:
```python
import pytest

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.operations import schema as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.users (id INT PRIMARY KEY, name VARCHAR(50), email VARCHAR(100) UNIQUE)")
    execute(pool, f"CREATE TABLE `{db}`.orders (id INT PRIMARY KEY, user_id INT, total DECIMAL(10,2), FOREIGN KEY (user_id) REFERENCES `{db}`.users(id))")
    execute(pool, f"CREATE INDEX idx_orders_total ON `{db}`.orders (total)")
    execute(pool, f"CREATE VIEW `{db}`.big_orders AS SELECT * FROM `{db}`.orders WHERE total > 100")
    return db


def test_list_databases(pool, mcp_config):
    out = ops.list_databases(pool)
    names = [r["name"] for r in out]
    assert mcp_config.db_name in names


def test_list_tables_includes_seeded(pool, seeded):
    out = ops.list_tables(pool, seeded)
    names = {r["name"] for r in out}
    assert "users" in names
    assert "orders" in names
    assert "big_orders" in names  # view shows up too


def test_describe_table(pool, seeded):
    cols = ops.describe_table(pool, seeded, "users")
    names = [c["name"] for c in cols]
    assert names == ["id", "name", "email"]
    id_col = next(c for c in cols if c["name"] == "id")
    assert id_col["key"] == "PRI"


def test_get_table_schema_returns_ddl(pool, seeded):
    out = ops.get_table_schema(pool, seeded, "users")
    assert "CREATE TABLE" in out["ddl"]
    assert "users" in out["ddl"]


def test_list_indexes(pool, seeded):
    idx = ops.list_indexes(pool, seeded, "orders")
    names = {i["name"] for i in idx}
    assert "PRIMARY" in names
    assert "idx_orders_total" in names


def test_list_foreign_keys(pool, seeded):
    fks = ops.list_foreign_keys(pool, seeded, "orders")
    assert any(f["column"] == "user_id" and f["referenced_table"] == "users" for f in fks)


def test_list_views(pool, seeded):
    views = ops.list_views(pool, seeded)
    assert any(v["name"] == "big_orders" for v in views)


def test_get_view_definition(pool, seeded):
    out = ops.get_view_definition(pool, seeded, "big_orders")
    assert "SELECT" in out["ddl"].upper()


def test_list_triggers_empty_by_default(pool, seeded):
    assert ops.list_triggers(pool, seeded) == []


def test_get_table_size(pool, seeded):
    out = ops.get_table_size(pool, seeded, "users")
    assert "data_bytes" in out
    assert "index_bytes" in out
    assert "total_bytes" in out
    assert out["table"] == "users"


def test_get_table_size_all(pool, seeded):
    out = ops.get_table_size(pool, seeded, None)
    assert isinstance(out, list)
    assert any(r["table"] == "users" for r in out)


def test_list_routines_empty(pool, seeded):
    assert ops.list_routines(pool, seeded) == []


def test_list_events_empty(pool, seeded):
    assert ops.list_events(pool, seeded) == []
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_schema.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement schema operations**

`src/mariadb_mcp/operations/schema.py`:
```python
"""Schema inspection operations (all read-only)."""
from __future__ import annotations

from mariadb_mcp.db import Pool, fetch_all, fetch_one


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
    row = fetch_one(pool, f"SHOW CREATE TABLE `{database}`.`{table}`")
    # Column name varies: "Create Table" for tables, "Create View" for views
    ddl = next((v for k, v in row.items() if k.lower().startswith("create")), None)
    return {"database": database, "table": table, "ddl": ddl}


def list_indexes(pool: Pool, database: str, table: str) -> list[dict]:
    rows = fetch_all(pool, f"SHOW INDEX FROM `{database}`.`{table}`")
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
    row = fetch_one(pool, f"SHOW CREATE VIEW `{database}`.`{view}`")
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
        raise ValueError("routine_type must be PROCEDURE or FUNCTION")
    row = fetch_one(pool, f"SHOW CREATE {rt} `{database}`.`{routine}`")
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
    row = fetch_one(pool, f"SHOW CREATE TRIGGER `{database}`.`{trigger}`")
    ddl = next((v for k, v in row.items() if k.lower().startswith("sql original statement") or k.lower().startswith("create")), None)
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
```

- [ ] **Step 4: Run schema tests**

Run: `pytest tests/test_schema.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/schema.py tests/test_schema.py
git commit -m "feat(ops/schema): inspection tools for databases, tables, indexes, FKs, views, routines, triggers, events, sizes"
```

---

## Task 8: operations/data.py

**Files:**
- Create: `src/mariadb_mcp/operations/data.py`
- Test: `tests/test_data.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_data.py`:
```python
import pytest

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.operations import data as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.items (id INT PRIMARY KEY, category VARCHAR(20), price DECIMAL(8,2))")
    for i in range(1, 11):
        cat = "a" if i % 2 == 0 else "b"
        execute(pool, f"INSERT INTO `{db}`.items VALUES (%s, %s, %s)", (i, cat, i * 1.5))
    # add a duplicate row for find_duplicates
    execute(pool, f"INSERT INTO `{db}`.items VALUES (11, 'a', 3.00)")
    return db


def test_sample_rows_default_limit(pool, seeded, mcp_config):
    out = ops.sample_rows(pool, seeded, "items", limit=5)
    assert len(out["rows"]) == 5
    assert out["truncated"] is False


def test_sample_rows_with_where(pool, seeded):
    out = ops.sample_rows(pool, seeded, "items", limit=100, where="category = 'a'")
    assert all(r["category"] == "a" for r in out["rows"])


def test_count_rows_exact(pool, seeded):
    out = ops.count_rows(pool, seeded, "items")
    assert out["count"] == 11
    assert out["exact"] is True


def test_count_rows_with_where(pool, seeded):
    out = ops.count_rows(pool, seeded, "items", where="category = 'b'")
    assert out["count"] == 5


def test_count_rows_estimate(pool, seeded):
    out = ops.count_rows(pool, seeded, "items", estimate=True)
    assert "count" in out
    assert out["exact"] is False


def test_column_stats(pool, seeded):
    s = ops.column_stats(pool, seeded, "items", "price")
    assert s["min"] is not None
    assert s["max"] is not None
    assert s["null_count"] == 0
    assert s["distinct_count"] >= 10


def test_top_values(pool, seeded):
    out = ops.top_values(pool, seeded, "items", "category", k=2)
    assert len(out) <= 2
    cats = {r["value"] for r in out}
    assert cats.issubset({"a", "b"})


def test_find_duplicates(pool, seeded):
    out = ops.find_duplicates(pool, seeded, "items", ["category", "price"])
    # Row id=2 (category=a, price=3.00) duplicates row id=11
    matching = [r for r in out if r["category"] == "a" and float(r["price"]) == 3.00]
    assert matching, f"expected duplicate group, got {out!r}"
    assert matching[0]["dup_count"] >= 2
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_data.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement data operations**

`src/mariadb_mcp/operations/data.py`:
```python
"""Data exploration operations (all read-only)."""
from __future__ import annotations

from mariadb_mcp.db import Pool, fetch_all, fetch_one
from mariadb_mcp.formatting import truncate_rows


def _safe_ident(name: str) -> str:
    """Backtick-quote a SQL identifier; reject backticks within."""
    if "`" in name:
        raise ValueError(f"Identifier contains backtick: {name!r}")
    return f"`{name}`"


def sample_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    limit: int = 10,
    where: str | None = None,
    max_rows: int = 500,
    max_bytes: int = 1_048_576,
) -> dict:
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if limit > max_rows:
        limit = max_rows
    sql = f"SELECT * FROM {_safe_ident(database)}.{_safe_ident(table)}"
    if where:
        sql += f" WHERE {where}"
    sql += f" LIMIT {int(limit)}"
    rows = fetch_all(pool, sql)
    result = truncate_rows(rows, max_rows=max_rows, max_bytes=max_bytes)
    return {
        "rows": result.rows,
        "truncated": result.truncated,
        "truncation_reason": result.truncation_reason,
        "original_count": result.original_count,
    }


def count_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    where: str | None = None,
    estimate: bool = False,
) -> dict:
    if estimate and not where:
        row = fetch_one(
            pool,
            "SELECT IFNULL(TABLE_ROWS, 0) AS estimated_rows "
            "FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (database, table),
        )
        return {"count": int(row["estimated_rows"]) if row else 0, "exact": False}

    sql = f"SELECT COUNT(*) AS c FROM {_safe_ident(database)}.{_safe_ident(table)}"
    if where:
        sql += f" WHERE {where}"
    row = fetch_one(pool, sql)
    return {"count": int(row["c"]), "exact": True}


def column_stats(pool: Pool, database: str, table: str, column: str) -> dict:
    col = _safe_ident(column)
    sql = (
        f"SELECT MIN({col}) AS mn, MAX({col}) AS mx, AVG({col}+0) AS avg_val, "
        f"       COUNT(*) AS total, "
        f"       SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) AS null_count, "
        f"       COUNT(DISTINCT {col}) AS distinct_count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)}"
    )
    row = fetch_one(pool, sql)
    return {
        "column": column,
        "min": row["mn"],
        "max": row["mx"],
        "avg": float(row["avg_val"]) if row["avg_val"] is not None else None,
        "total": int(row["total"]),
        "null_count": int(row["null_count"]),
        "distinct_count": int(row["distinct_count"]),
    }


def top_values(
    pool: Pool, database: str, table: str, column: str, *, k: int = 10
) -> list[dict]:
    col = _safe_ident(column)
    sql = (
        f"SELECT {col} AS value, COUNT(*) AS count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)} "
        f"WHERE {col} IS NOT NULL "
        f"GROUP BY {col} ORDER BY count DESC LIMIT {int(k)}"
    )
    return fetch_all(pool, sql)


def find_duplicates(
    pool: Pool, database: str, table: str, columns: list[str], *, limit: int = 100
) -> list[dict]:
    if not columns:
        raise ValueError("columns must be non-empty")
    cols = ", ".join(_safe_ident(c) for c in columns)
    sql = (
        f"SELECT {cols}, COUNT(*) AS dup_count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)} "
        f"GROUP BY {cols} HAVING COUNT(*) > 1 "
        f"ORDER BY dup_count DESC LIMIT {int(limit)}"
    )
    return fetch_all(pool, sql)
```

- [ ] **Step 4: Run data tests**

Run: `pytest tests/test_data.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/data.py tests/test_data.py
git commit -m "feat(ops/data): sample_rows, count_rows, column_stats, top_values, find_duplicates"
```

---

## Task 9: operations/query.py

**Files:**
- Create: `src/mariadb_mcp/operations/query.py`
- Test: `tests/test_query.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_query.py`:
```python
import pytest

from mariadb_mcp.config import Mode
from mariadb_mcp.db import Pool, execute
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import query as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY, val VARCHAR(20))")
    for i in range(1, 6):
        execute(pool, f"INSERT INTO `{db}`.t VALUES (%s, %s)", (i, f"v{i}"))
    return db


def test_execute_sql_select_read_only(pool, seeded, mcp_config):
    out = ops.execute_sql(pool, mcp_config, f"SELECT * FROM `{seeded}`.t ORDER BY id")
    assert len(out["rows"]) == 5
    assert out["columns"] == ["id", "val"]


def test_execute_sql_with_params(pool, seeded, mcp_config):
    out = ops.execute_sql(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = %s", params=[3])
    assert out["rows"] == [{"id": 3, "val": "v3"}]


def test_execute_sql_blocks_write_in_read_only(pool, seeded, mcp_config, monkeypatch):
    monkeypatch.setattr(mcp_config, "mode", Mode.READ_ONLY)
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, mcp_config, f"INSERT INTO `{seeded}`.t VALUES (99, 'x')")
    assert exc.value.code is ErrorCode.MODE_FORBIDDEN


def test_execute_sql_blocks_multi_statement(pool, seeded, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, mcp_config, f"SELECT 1; SELECT 2")
    assert exc.value.code is ErrorCode.MULTI_STATEMENT


def test_execute_sql_unbounded_delete_rejected(pool, seeded, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, mcp_config, f"DELETE FROM `{seeded}`.t")
    assert exc.value.code in (ErrorCode.UNBOUNDED_WRITE, ErrorCode.MODE_FORBIDDEN)


def test_execute_sql_truncates(pool, seeded, mcp_config, monkeypatch):
    monkeypatch.setattr(mcp_config, "max_rows", 2)
    out = ops.execute_sql(pool, mcp_config, f"SELECT * FROM `{seeded}`.t ORDER BY id")
    assert len(out["rows"]) == 2
    assert out["truncated"] is True


def test_explain_query(pool, seeded, mcp_config):
    out = ops.explain_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "plan" in out


def test_explain_analyze_query(pool, seeded, mcp_config):
    out = ops.explain_analyze_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "plan" in out


def test_profile_query(pool, seeded, mcp_config):
    out = ops.profile_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "steps" in out
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_query.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement query operations**

`src/mariadb_mcp/operations/query.py`:
```python
"""Query execution operations (gated by safety classifier)."""
from __future__ import annotations

from typing import Any, Sequence

from mariadb_mcp.config import Config
from mariadb_mcp.db import Pool, fetch_all
from mariadb_mcp.formatting import truncate_rows
from mariadb_mcp.safety import StmtClass, classify, enforce


def execute_sql(
    pool: Pool,
    cfg: Config,
    sql: str,
    *,
    params: Sequence[Any] | None = None,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> dict:
    info = classify(sql)
    enforce(info, mode=cfg.mode, confirm=confirm, allow_unbounded=allow_unbounded)

    if info.cls is StmtClass.READ:
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(info.normalized_sql, params)
            rows = list(cur.fetchall())
            cols = [d[0] for d in cur.description] if cur.description else []
        result = truncate_rows(rows, max_rows=cfg.max_rows, max_bytes=cfg.max_bytes)
        return {
            "type": "read",
            "columns": cols,
            "rows": result.rows,
            "truncated": result.truncated,
            "truncation_reason": result.truncation_reason,
            "original_count": result.original_count,
        }

    # WRITE or DDL
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(info.normalized_sql, params)
        return {
            "type": info.cls.value,
            "rowcount": cur.rowcount,
            "lastrowid": cur.lastrowid,
        }


def explain_query(pool: Pool, cfg: Config, sql: str) -> dict:
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise ValueError("explain_query only supports read queries")
    rows = fetch_all(pool, f"EXPLAIN FORMAT=JSON {info.normalized_sql}")
    plan = rows[0] if rows else None
    return {"plan": plan}


def explain_analyze_query(pool: Pool, cfg: Config, sql: str) -> dict:
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise ValueError("explain_analyze_query only supports read queries")
    rows = fetch_all(pool, f"ANALYZE FORMAT=JSON {info.normalized_sql}")
    plan = rows[0] if rows else None
    return {"plan": plan}


def profile_query(pool: Pool, cfg: Config, sql: str) -> dict:
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise ValueError("profile_query only supports read queries")
    # Profiling needs a sticky connection so SHOW PROFILE sees the same session.
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SET profiling = 1")
        cur.execute(info.normalized_sql)
        cur.fetchall()
        cur.execute("SHOW PROFILE")
        steps = list(cur.fetchall())
        cur.execute("SET profiling = 0")
    return {"steps": steps}
```

- [ ] **Step 4: Run query tests**

Run: `pytest tests/test_query.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/query.py tests/test_query.py
git commit -m "feat(ops/query): execute_sql with safety gate, explain, explain analyze, profile"
```

---

## Task 10: operations/diagnostics.py

**Files:**
- Create: `src/mariadb_mcp/operations/diagnostics.py`
- Test: `tests/test_diagnostics.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_diagnostics.py`:
```python
import pytest

from mariadb_mcp.db import Pool
from mariadb_mcp.operations import diagnostics as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


def test_show_processlist(pool):
    out = ops.show_processlist(pool)
    assert isinstance(out, list)
    # there is always at least the current connection
    assert any(r.get("Command") is not None for r in out)


def test_show_status_filtered(pool):
    out = ops.show_status(pool, pattern="Threads_%")
    names = [r["Variable_name"] for r in out]
    assert any(n.startswith("Threads_") for n in names)


def test_show_variables_filtered(pool):
    out = ops.show_variables(pool, pattern="version")
    assert any("version" in r["Variable_name"].lower() for r in out)


def test_show_engine_innodb_status(pool):
    out = ops.show_engine_innodb_status(pool)
    assert "status" in out
    assert isinstance(out["status"], str)


def test_show_open_tables(pool):
    out = ops.show_open_tables(pool)
    assert isinstance(out, list)


def test_list_locks_returns_list(pool):
    out = ops.list_locks(pool)
    assert isinstance(out, list)


def test_list_long_running_queries_above_threshold(pool):
    out = ops.list_long_running_queries(pool, min_seconds=999999)
    assert out == []  # nothing this long


def test_server_info(pool):
    out = ops.server_info(pool)
    assert "version" in out
    assert "uptime_sec" in out
    assert "current_user" in out


def test_replication_status_returns_dict_or_none(pool):
    out = ops.replication_status(pool)
    assert out is None or isinstance(out, dict)


def test_get_slow_queries_handles_missing_log(pool):
    # On a fresh server slow log usually isn't enabled; should return either
    # an empty list or a structured "not enabled" notice — never raise.
    out = ops.get_slow_queries(pool, limit=5)
    assert "rows" in out or "notice" in out


def test_kill_query_requires_confirm(pool):
    # Just sanity-check the validation path. We don't actually kill our own.
    with pytest.raises(ValueError):
        ops.kill_query(pool, process_id=1, confirm=2)
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_diagnostics.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement diagnostics operations**

`src/mariadb_mcp/operations/diagnostics.py`:
```python
"""Diagnostics and investigation operations."""
from __future__ import annotations

from mariadb_mcp.db import Pool, execute, fetch_all, fetch_one


def show_processlist(pool: Pool) -> list[dict]:
    return fetch_all(pool, "SHOW FULL PROCESSLIST")


def kill_query(pool: Pool, process_id: int, *, confirm: int) -> dict:
    if confirm != process_id:
        raise ValueError(f"confirm ({confirm}) must equal process_id ({process_id})")
    execute(pool, f"KILL QUERY {int(process_id)}")
    return {"killed_process_id": int(process_id)}


def show_status(pool: Pool, *, pattern: str | None = None) -> list[dict]:
    if pattern:
        return fetch_all(pool, "SHOW GLOBAL STATUS LIKE %s", (pattern,))
    return fetch_all(pool, "SHOW GLOBAL STATUS")


def show_variables(pool: Pool, *, pattern: str | None = None) -> list[dict]:
    if pattern:
        return fetch_all(pool, "SHOW GLOBAL VARIABLES LIKE %s", (pattern,))
    return fetch_all(pool, "SHOW GLOBAL VARIABLES")


def show_engine_innodb_status(pool: Pool) -> dict:
    row = fetch_one(pool, "SHOW ENGINE INNODB STATUS")
    status = row.get("Status") if row else None
    return {"status": status or ""}


def show_open_tables(pool: Pool, *, database: str | None = None) -> list[dict]:
    if database:
        return fetch_all(pool, f"SHOW OPEN TABLES FROM `{database}`")
    return fetch_all(pool, "SHOW OPEN TABLES")


def list_locks(pool: Pool) -> list[dict]:
    # Try performance_schema.data_locks first (MariaDB 10.5+ / 11+)
    try:
        return fetch_all(
            pool,
            "SELECT engine, lock_type, lock_mode, lock_status, "
            "       object_schema, object_name, index_name "
            "FROM performance_schema.data_locks",
        )
    except Exception:
        pass
    try:
        return fetch_all(
            pool,
            "SELECT * FROM information_schema.INNODB_LOCKS",
        )
    except Exception:
        return []


def list_long_running_queries(pool: Pool, *, min_seconds: int = 10) -> list[dict]:
    return fetch_all(
        pool,
        "SELECT ID AS id, USER AS user, HOST AS host, DB AS db, "
        "       COMMAND AS command, TIME AS time_sec, STATE AS state, INFO AS query "
        "FROM information_schema.PROCESSLIST "
        "WHERE COMMAND != 'Sleep' AND TIME >= %s "
        "ORDER BY TIME DESC",
        (int(min_seconds),),
    )


def get_slow_queries(pool: Pool, *, limit: int = 20) -> dict:
    try:
        rows = fetch_all(
            pool,
            "SELECT start_time, user_host, query_time, lock_time, rows_sent, rows_examined, "
            "       db, sql_text "
            "FROM mysql.slow_log ORDER BY start_time DESC LIMIT %s",
            (int(limit),),
        )
        return {"rows": rows}
    except Exception as e:
        return {
            "notice": f"slow_log table not accessible ({e}). "
            "Enable with: SET GLOBAL slow_query_log=ON; "
            "SET GLOBAL log_output='TABLE'; SET GLOBAL long_query_time=1;"
        }


def replication_status(pool: Pool) -> dict | None:
    for sql in ("SHOW REPLICA STATUS", "SHOW SLAVE STATUS"):
        try:
            row = fetch_one(pool, sql)
            if row is None:
                return None
            return row
        except Exception:
            continue
    return None


def server_info(pool: Pool) -> dict:
    row = fetch_one(
        pool,
        "SELECT VERSION() AS version, @@hostname AS hostname, "
        "       @@version_compile_os AS os, @@character_set_server AS charset, "
        "       @@sql_mode AS sql_mode, @@time_zone AS time_zone, "
        "       CURRENT_USER() AS current_user, "
        "       (SELECT VARIABLE_VALUE FROM information_schema.GLOBAL_STATUS "
        "        WHERE VARIABLE_NAME = 'Uptime') AS uptime_sec",
    )
    if row and row.get("uptime_sec") is not None:
        row["uptime_sec"] = int(row["uptime_sec"])
    return row or {}
```

- [ ] **Step 4: Run diagnostics tests**

Run: `pytest tests/test_diagnostics.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/diagnostics.py tests/test_diagnostics.py
git commit -m "feat(ops/diagnostics): processlist, status, variables, innodb status, locks, slow queries, replication, server info"
```

---

## Task 11: operations/write_dml.py

**Files:**
- Create: `src/mariadb_mcp/operations/write_dml.py`
- Test: `tests/test_write_dml.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_write_dml.py`:
```python
import pytest

from mariadb_mcp.db import Pool, execute, fetch_all
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import write_dml as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def table(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), value INT)")
    return db


def test_insert_row(pool, table):
    out = ops.insert_row(pool, table, "t", {"name": "alice", "value": 42})
    assert out["rowcount"] == 1
    assert out["lastrowid"] is not None
    rows = fetch_all(pool, f"SELECT * FROM `{table}`.t")
    assert rows == [{"id": out["lastrowid"], "name": "alice", "value": 42}]


def test_update_rows_with_where(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.update_rows(pool, table, "t", values={"value": 99}, where={"name": "a"})
    assert out["rowcount"] == 1
    rows = fetch_all(pool, f"SELECT name, value FROM `{table}`.t ORDER BY name")
    assert {"name": "a", "value": 99} in rows


def test_update_rows_without_where_rejected(pool, table):
    with pytest.raises(MCPError) as exc:
        ops.update_rows(pool, table, "t", values={"value": 1}, where={})
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_update_rows_unbounded_allowed_with_flag(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.update_rows(pool, table, "t", values={"value": 0}, where={}, allow_unbounded=True)
    assert out["rowcount"] == 2


def test_delete_rows_with_where(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.delete_rows(pool, table, "t", where={"name": "a"})
    assert out["rowcount"] == 1
    assert len(fetch_all(pool, f"SELECT * FROM `{table}`.t")) == 1


def test_delete_rows_without_where_rejected(pool, table):
    with pytest.raises(MCPError) as exc:
        ops.delete_rows(pool, table, "t", where={})
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_transaction_commit(pool, table):
    txid = ops.begin_transaction(pool)["transaction_id"]
    assert txid
    ops.insert_row(pool, table, "t", {"name": "x", "value": 1})  # auto-commit; not in tx
    # Run something in the tx via execute_sql is the contract; here we just commit.
    ops.commit(pool)
    rows = fetch_all(pool, f"SELECT * FROM `{table}`.t")
    assert any(r["name"] == "x" for r in rows)


def test_transaction_already_open(pool, table):
    ops.begin_transaction(pool)
    try:
        with pytest.raises(MCPError) as exc:
            ops.begin_transaction(pool)
        assert exc.value.code is ErrorCode.TRANSACTION_ALREADY_OPEN
    finally:
        ops.rollback(pool)


def test_commit_without_open_transaction(pool):
    with pytest.raises(MCPError) as exc:
        ops.commit(pool)
    assert exc.value.code is ErrorCode.NO_TRANSACTION


def test_rollback_without_open_transaction(pool):
    with pytest.raises(MCPError) as exc:
        ops.rollback(pool)
    assert exc.value.code is ErrorCode.NO_TRANSACTION
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_write_dml.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement write_dml operations**

`src/mariadb_mcp/operations/write_dml.py`:
```python
"""DML write operations (insert/update/delete) and transaction control.

Transactions are MCP-session-scoped (one per server process). begin_transaction
checks out a sticky connection; commit/rollback returns it to the pool.
"""
from __future__ import annotations

import threading
import uuid
from typing import Any

import pymysql

from mariadb_mcp.db import Pool
from mariadb_mcp.errors import ErrorCode, MCPError


def _safe_ident(name: str) -> str:
    if "`" in name:
        raise ValueError(f"Identifier contains backtick: {name!r}")
    return f"`{name}`"


def insert_row(pool: Pool, database: str, table: str, values: dict[str, Any]) -> dict:
    if not values:
        raise ValueError("values must be non-empty")
    cols = ", ".join(_safe_ident(c) for c in values.keys())
    placeholders = ", ".join(["%s"] * len(values))
    sql = (
        f"INSERT INTO {_safe_ident(database)}.{_safe_ident(table)} "
        f"({cols}) VALUES ({placeholders})"
    )
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(sql, list(values.values()))
        return {"rowcount": cur.rowcount, "lastrowid": cur.lastrowid}


def _build_where(where: dict[str, Any]) -> tuple[str, list]:
    clauses = []
    params: list[Any] = []
    for k, v in where.items():
        if v is None:
            clauses.append(f"{_safe_ident(k)} IS NULL")
        else:
            clauses.append(f"{_safe_ident(k)} = %s")
            params.append(v)
    return " AND ".join(clauses), params


def update_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    values: dict[str, Any],
    where: dict[str, Any],
    allow_unbounded: bool = False,
) -> dict:
    if not values:
        raise ValueError("values must be non-empty")
    if not where and not allow_unbounded:
        raise MCPError(
            ErrorCode.UNBOUNDED_WRITE,
            "UPDATE without where rejected. Provide where dict or pass allow_unbounded=True.",
        )

    set_clause = ", ".join(f"{_safe_ident(k)} = %s" for k in values.keys())
    params: list[Any] = list(values.values())
    sql = f"UPDATE {_safe_ident(database)}.{_safe_ident(table)} SET {set_clause}"
    if where:
        where_sql, where_params = _build_where(where)
        sql += f" WHERE {where_sql}"
        params.extend(where_params)

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return {"rowcount": cur.rowcount}


def delete_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    where: dict[str, Any],
    allow_unbounded: bool = False,
) -> dict:
    if not where and not allow_unbounded:
        raise MCPError(
            ErrorCode.UNBOUNDED_WRITE,
            "DELETE without where rejected. Provide where dict or pass allow_unbounded=True.",
        )

    sql = f"DELETE FROM {_safe_ident(database)}.{_safe_ident(table)}"
    params: list[Any] = []
    if where:
        where_sql, where_params = _build_where(where)
        sql += f" WHERE {where_sql}"
        params.extend(where_params)

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return {"rowcount": cur.rowcount}


# --- Transaction control ---

_tx_state_lock = threading.Lock()
_tx_id: str | None = None
_tx_conn = None


def begin_transaction(pool: Pool) -> dict:
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is not None:
            raise MCPError(
                ErrorCode.TRANSACTION_ALREADY_OPEN,
                "Another transaction is already open; commit or rollback first.",
            )
        conn = pool._acquire()  # noqa: SLF001 — intentional
        conn.autocommit(False)
        _tx_conn = conn
        _tx_id = uuid.uuid4().hex[:12]
        return {"transaction_id": _tx_id}


def commit(pool: Pool) -> dict:
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is None:
            raise MCPError(ErrorCode.NO_TRANSACTION, "No transaction in progress.")
        txid = _tx_id
        conn = _tx_conn
        try:
            conn.commit()
        finally:
            conn.autocommit(True)
            pool._release(conn)  # noqa: SLF001
            _tx_conn = None
            _tx_id = None
    return {"committed_transaction_id": txid}


def rollback(pool: Pool) -> dict:
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is None:
            raise MCPError(ErrorCode.NO_TRANSACTION, "No transaction in progress.")
        txid = _tx_id
        conn = _tx_conn
        try:
            conn.rollback()
        finally:
            conn.autocommit(True)
            pool._release(conn)  # noqa: SLF001
            _tx_conn = None
            _tx_id = None
    return {"rolled_back_transaction_id": txid}
```

- [ ] **Step 4: Run write_dml tests**

Run: `pytest tests/test_write_dml.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/write_dml.py tests/test_write_dml.py
git commit -m "feat(ops/write_dml): insert/update/delete with WHERE guard, transaction control"
```

---

## Task 12: operations/write_ddl.py

**Files:**
- Create: `src/mariadb_mcp/operations/write_ddl.py`
- Test: `tests/test_write_ddl.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_write_ddl.py`:
```python
import pytest

from mariadb_mcp.db import Pool, fetch_all, fetch_one
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import write_ddl as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


def test_create_and_drop_database(pool):
    name = "mcp_ddl_test_db"
    ops.create_database(pool, name)
    dbs = [r["SCHEMA_NAME"] for r in fetch_all(pool, "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA")]
    assert name in dbs
    ops.drop_database(pool, name, confirm=name)
    dbs2 = [r["SCHEMA_NAME"] for r in fetch_all(pool, "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA")]
    assert name not in dbs2


def test_drop_database_confirm_required(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.drop_database(pool, mcp_config.db_name, confirm=None)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED


def test_drop_database_confirm_mismatch(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.drop_database(pool, mcp_config.db_name, confirm="wrong")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_create_table_simple(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(
        pool, db, "things",
        columns=[
            {"name": "id", "type": "INT", "nullable": False, "auto_increment": True},
            {"name": "label", "type": "VARCHAR(50)", "nullable": True},
        ],
        primary_key=["id"],
    )
    row = fetch_one(pool, f"SHOW CREATE TABLE `{db}`.things")
    assert row is not None


def test_alter_table_add_and_drop(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "tbl", columns=[{"name": "id", "type": "INT"}])
    ops.alter_table(pool, db, "tbl", add=[{"name": "extra", "type": "VARCHAR(10)"}])
    cols = fetch_all(
        pool,
        "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'tbl'",
        (db,),
    )
    assert {"name": "id"} in cols and {"name": "extra"} in cols
    ops.alter_table(pool, db, "tbl", drop=["extra"])
    cols2 = fetch_all(
        pool,
        "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'tbl'",
        (db,),
    )
    assert {"name": "extra"} not in cols2


def test_drop_table_with_confirm(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "doomed", columns=[{"name": "id", "type": "INT"}])
    ops.drop_table(pool, db, "doomed", confirm="doomed")


def test_drop_table_confirm_mismatch(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "doomed2", columns=[{"name": "id", "type": "INT"}])
    with pytest.raises(MCPError) as exc:
        ops.drop_table(pool, db, "doomed2", confirm="wrong")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_truncate_table(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "tt", columns=[{"name": "id", "type": "INT"}])
    from mariadb_mcp.db import execute
    execute(pool, f"INSERT INTO `{db}`.tt VALUES (1), (2)")
    ops.truncate_table(pool, db, "tt", confirm="tt")
    assert fetch_all(pool, f"SELECT * FROM `{db}`.tt") == []


def test_create_and_drop_index(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "idx_test", columns=[
        {"name": "id", "type": "INT"},
        {"name": "name", "type": "VARCHAR(20)"},
    ])
    ops.create_index(pool, db, "idx_test", name="idx_name", columns=["name"], unique=False)
    idx = fetch_all(pool, f"SHOW INDEX FROM `{db}`.idx_test")
    assert any(i["Key_name"] == "idx_name" for i in idx)
    ops.drop_index(pool, db, "idx_test", name="idx_name")
    idx2 = fetch_all(pool, f"SHOW INDEX FROM `{db}`.idx_test")
    assert not any(i["Key_name"] == "idx_name" for i in idx2)


def test_rename_table(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "old_name", columns=[{"name": "id", "type": "INT"}])
    ops.rename_table(pool, db, "old_name", "new_name")
    tables = fetch_all(
        pool,
        "SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s",
        (db,),
    )
    names = {t["name"] for t in tables}
    assert "new_name" in names and "old_name" not in names
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_write_ddl.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement write_ddl operations**

`src/mariadb_mcp/operations/write_ddl.py`:
```python
"""DDL operations (create/alter/drop/truncate/rename, indexes, databases)."""
from __future__ import annotations

from typing import Any

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.errors import ErrorCode, MCPError


def _safe_ident(name: str) -> str:
    if "`" in name:
        raise ValueError(f"Identifier contains backtick: {name!r}")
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
        raise ValueError(f"column requires 'name' and 'type': {c!r}")
    parts = [_safe_ident(c["name"]), c["type"]]
    if c.get("nullable") is False:
        parts.append("NOT NULL")
    if c.get("default") is not None:
        parts.append(f"DEFAULT {c['default']!r}")
    if c.get("auto_increment"):
        parts.append("AUTO_INCREMENT")
    if c.get("comment"):
        parts.append(f"COMMENT {c['comment']!r}")
    return " ".join(parts)


def create_database(pool: Pool, database: str) -> dict:
    execute(pool, f"CREATE DATABASE IF NOT EXISTS {_safe_ident(database)}")
    return {"created_database": database}


def drop_database(pool: Pool, database: str, *, confirm: str | None) -> dict:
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
    if not columns:
        raise ValueError("columns must be non-empty")
    col_defs = [_column_def(c) for c in columns]
    if primary_key:
        pk_cols = ", ".join(_safe_ident(c) for c in primary_key)
        col_defs.append(f"PRIMARY KEY ({pk_cols})")
    if indexes:
        for ix in indexes:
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
    actions: list[str] = []
    for c in add or []:
        actions.append(f"ADD COLUMN {_column_def(c)}")
    for c in modify or []:
        actions.append(f"MODIFY COLUMN {_column_def(c)}")
    for col in drop or []:
        actions.append(f"DROP COLUMN {_safe_ident(col)}")
    if not actions:
        raise ValueError("alter_table needs at least one of add/modify/drop")
    sql = (
        f"ALTER TABLE {_safe_ident(database)}.{_safe_ident(table)} "
        f"{', '.join(actions)}"
    )
    execute(pool, sql)
    return {"altered_table": table, "actions": actions}


def drop_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict:
    _require_confirm(table, confirm, "DROP TABLE")
    execute(pool, f"DROP TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    return {"dropped_table": table, "database": database}


def truncate_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict:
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
    if not columns:
        raise ValueError("columns must be non-empty")
    unique_kw = "UNIQUE " if unique else ""
    col_list = ", ".join(_safe_ident(c) for c in columns)
    execute(
        pool,
        f"CREATE {unique_kw}INDEX {_safe_ident(name)} "
        f"ON {_safe_ident(database)}.{_safe_ident(table)} ({col_list})",
    )
    return {"created_index": name, "table": table}


def drop_index(pool: Pool, database: str, table: str, *, name: str) -> dict:
    execute(
        pool,
        f"DROP INDEX {_safe_ident(name)} ON {_safe_ident(database)}.{_safe_ident(table)}",
    )
    return {"dropped_index": name, "table": table}


def rename_table(pool: Pool, database: str, old_name: str, new_name: str) -> dict:
    execute(
        pool,
        f"RENAME TABLE {_safe_ident(database)}.{_safe_ident(old_name)} "
        f"TO {_safe_ident(database)}.{_safe_ident(new_name)}",
    )
    return {"renamed_from": old_name, "renamed_to": new_name}
```

- [ ] **Step 4: Run write_ddl tests**

Run: `pytest tests/test_write_ddl.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/write_ddl.py tests/test_write_ddl.py
git commit -m "feat(ops/write_ddl): create/drop database, create/alter/drop/truncate/rename table, create/drop index"
```

---

## Task 13: operations/devhelpers.py

**Files:**
- Create: `src/mariadb_mcp/operations/devhelpers.py`
- Test: `tests/test_devhelpers.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_devhelpers.py`:
```python
import pytest

from mariadb_mcp.db import Pool, execute, fetch_all
from mariadb_mcp.operations import devhelpers as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


def test_validate_sql_valid(pool):
    out = ops.validate_sql(pool, "SELECT 1")
    assert out["valid"] is True
    assert out["error"] is None


def test_validate_sql_invalid(pool):
    out = ops.validate_sql(pool, "SELECT * FROM table_that_does_not_exist_xyz_123")
    assert out["valid"] is False
    assert out["error"] is not None


def test_compare_table_schemas_identical(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.a (id INT)")
    execute(pool, f"CREATE TABLE `{db}`.b (id INT)")
    out = ops.compare_table_schemas(pool, db, "a", db, "b")
    assert out["identical"] is True


def test_compare_table_schemas_different(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.x (id INT)")
    execute(pool, f"CREATE TABLE `{db}`.y (id INT, extra VARCHAR(10))")
    out = ops.compare_table_schemas(pool, db, "x", db, "y")
    assert out["identical"] is False
    assert out["diff"]


def test_generate_test_data(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.users (id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), age INT)")
    out = ops.generate_test_data(pool, db, "users", count=10)
    assert out["inserted"] == 10
    rows = fetch_all(pool, f"SELECT * FROM `{db}`.users")
    assert len(rows) == 10


def test_generate_test_data_with_overrides(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY AUTO_INCREMENT, label VARCHAR(50))")
    out = ops.generate_test_data(pool, db, "t", count=3, overrides={"label": "fixed"})
    assert out["inserted"] == 3
    rows = fetch_all(pool, f"SELECT label FROM `{db}`.t")
    assert all(r["label"] == "fixed" for r in rows)


def test_reset_table(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.tt (id INT)")
    execute(pool, f"INSERT INTO `{db}`.tt VALUES (1), (2), (3)")
    out = ops.reset_table(pool, db, "tt", confirm="tt")
    assert out["reseeded"] == 0
    assert fetch_all(pool, f"SELECT * FROM `{db}`.tt") == []


def test_reset_table_with_seed_count(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.tt (id INT PRIMARY KEY AUTO_INCREMENT, label VARCHAR(20))")
    execute(pool, f"INSERT INTO `{db}`.tt (label) VALUES ('old')")
    out = ops.reset_table(pool, db, "tt", confirm="tt", seed_count=5)
    assert out["reseeded"] == 5
    assert len(fetch_all(pool, f"SELECT * FROM `{db}`.tt")) == 5
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_devhelpers.py -v`
Expected: FAIL — module does not exist.

- [ ] **Step 3: Implement devhelpers operations**

`src/mariadb_mcp/operations/devhelpers.py`:
```python
"""Developer helpers: validate_sql, compare_table_schemas, generate_test_data, reset_table."""
from __future__ import annotations

import difflib
import random
import string
from typing import Any

import pymysql

from mariadb_mcp.db import Pool, execute, fetch_all, fetch_one
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations.schema import describe_table, get_table_schema
from mariadb_mcp.operations.write_dml import insert_row


def _safe_ident(name: str) -> str:
    if "`" in name:
        raise ValueError(f"Identifier contains backtick: {name!r}")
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
    """Parse-check SQL by asking the server to EXPLAIN it (does not run)."""
    try:
        fetch_all(pool, f"EXPLAIN {sql}")
        return {"valid": True, "error": None}
    except MCPError as e:
        return {"valid": False, "error": e.args[0] if e.args else str(e)}


def compare_table_schemas(
    pool: Pool, db_a: str, table_a: str, db_b: str, table_b: str
) -> dict:
    ddl_a = get_table_schema(pool, db_a, table_a)["ddl"] or ""
    ddl_b = get_table_schema(pool, db_b, table_b)["ddl"] or ""
    # Normalize the leading "CREATE TABLE `db`.`name`" so only structure differs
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


def _normalize_ddl(ddl: str) -> str:
    import re
    return re.sub(r"CREATE TABLE\s+`?\w+`?\.?`?\w+`?", "CREATE TABLE T", ddl, count=1)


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
    # default to a short string
    return f"v{idx}"


def generate_test_data(
    pool: Pool,
    database: str,
    table: str,
    *,
    count: int = 100,
    overrides: dict[str, Any] | None = None,
) -> dict:
    if count < 1:
        raise ValueError("count must be >= 1")
    overrides = overrides or {}
    cols = describe_table(pool, database, table)
    # Skip auto_increment columns and any without a way to generate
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
    _require_confirm(table, confirm, "RESET TABLE")
    execute(pool, f"TRUNCATE TABLE {_safe_ident(database)}.{_safe_ident(table)}")
    reseeded = 0
    if seed_count > 0:
        out = generate_test_data(pool, database, table, count=seed_count)
        reseeded = out["inserted"]
    return {"truncated": True, "reseeded": reseeded, "table": table}
```

- [ ] **Step 4: Run devhelpers tests**

Run: `pytest tests/test_devhelpers.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/operations/devhelpers.py tests/test_devhelpers.py
git commit -m "feat(ops/devhelpers): validate_sql, compare_table_schemas, generate_test_data, reset_table"
```

---

## Task 14: server.py — FastMCP wiring

**Files:**
- Create: `src/mariadb_mcp/server.py`
- Test: `tests/test_server_registration.py`

- [ ] **Step 1: Write the failing test**

`tests/test_server_registration.py`:
```python
"""
Unit-test that tool registration respects MCP_MODE without actually starting MCP.
"""
import pytest

from mariadb_mcp.config import Mode
from mariadb_mcp.server import build_app


@pytest.fixture
def cfg_factory(db_params, test_schema, monkeypatch):
    def make(mode: str):
        monkeypatch.setenv("DB_HOST", db_params["host"])
        monkeypatch.setenv("DB_PORT", str(db_params["port"]))
        monkeypatch.setenv("DB_USER", db_params["user"])
        monkeypatch.setenv("DB_PASSWORD", db_params["password"])
        monkeypatch.setenv("DB_NAME", test_schema)
        monkeypatch.setenv("MCP_MODE", mode)
        from mariadb_mcp.config import load_config
        return load_config(env_file=None)
    return make


def _tool_names(app):
    # FastMCP exposes registered tools; the attr name has varied — try both.
    if hasattr(app, "_tool_manager"):
        return set(app._tool_manager._tools.keys())
    if hasattr(app, "tools"):
        return set(app.tools.keys())
    raise AssertionError("Could not enumerate FastMCP tools")


def test_read_only_mode_omits_writes(cfg_factory):
    app, pool = build_app(cfg_factory("read_only"))
    try:
        names = _tool_names(app)
        # always present
        assert "list_databases" in names
        assert "execute_sql" in names
        # not present in read_only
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
        # still no DDL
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
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_server_registration.py -v`
Expected: FAIL — server module does not exist.

- [ ] **Step 3: Implement server module**

`src/mariadb_mcp/server.py`:
```python
"""FastMCP app: tool registration gated by MCP_MODE."""
from __future__ import annotations

import logging
from typing import Any

from fastmcp import FastMCP

from mariadb_mcp.config import Config, Mode, load_config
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
    """Wrap an operation: catch MCPError, return uniform envelope, json_safe data."""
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
    app = FastMCP(name="mariadb-mcp")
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

    # --- Dev helpers — validate_sql + compare_table_schemas (always, read-only) ---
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
        app.run()  # FastMCP defaults to stdio
    finally:
        pool.close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run server registration tests**

Run: `pytest tests/test_server_registration.py -v`
Expected: PASS (3 tests). Tool count should be ~21 in read_only, ~29 in read_write, ~38 in admin (exact numbers depend on FastMCP internals; the test only asserts presence/absence of specific names).

- [ ] **Step 5: Commit**

```bash
git add src/mariadb_mcp/server.py tests/test_server_registration.py
git commit -m "feat(server): FastMCP app with mode-gated tool registration"
```

---

## Task 15: End-to-end stdio test

**Files:**
- Test: `tests/test_e2e.py`

- [ ] **Step 1: Write the failing test**

`tests/test_e2e.py`:
```python
"""
End-to-end: launch the server as a subprocess over stdio using FastMCP's in-process client.
Verifies that tools/list and a few tools/call requests work end-to-end in admin mode.
"""
import asyncio
import os

import pytest


@pytest.mark.asyncio
async def test_stdio_roundtrip(db_params, test_schema):
    from fastmcp import Client

    env = {
        **os.environ,
        "DB_HOST": db_params["host"],
        "DB_PORT": str(db_params["port"]),
        "DB_USER": db_params["user"],
        "DB_PASSWORD": db_params["password"],
        "DB_NAME": test_schema,
        "MCP_MODE": "admin",
    }

    from fastmcp.client.transports import PythonStdioTransport
    transport = PythonStdioTransport(
        script_path="src/mariadb_mcp/__main__.py",
        env=env,
    )

    async with Client(transport) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        assert "list_databases" in names
        assert "create_table" in names  # admin

        result = await client.call_tool("list_databases", {})
        # FastMCP returns the dict-typed return value via .data
        assert result.data["ok"] is True
        db_names = [r["name"] for r in result.data["data"]]
        assert test_schema in db_names

        # round-trip a write
        await client.call_tool("create_table", {
            "database": test_schema,
            "table": "e2e",
            "columns": [{"name": "id", "type": "INT"}],
        })
        sample = await client.call_tool("sample_rows", {
            "database": test_schema, "table": "e2e", "limit": 5,
        })
        assert sample.data["ok"] is True
        assert sample.data["data"]["rows"] == []
```

- [ ] **Step 2: Run e2e test to verify failure or pass**

Run: `pytest tests/test_e2e.py -v -s`
Expected: PASS. If `PythonStdioTransport` API differs in the installed FastMCP version, adjust the import — the FastMCP client API is the documented entry point.

- [ ] **Step 3: Commit**

```bash
git add tests/test_e2e.py
git commit -m "test(e2e): stdio roundtrip — tools/list and a write+read flow"
```

---

## Task 16: README — user manual

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write README.md**

`README.md`:
````markdown
# mariadb-mcp

Comprehensive Python MCP server for MariaDB. Gives an AI coding assistant ~40 tools to **develop, test, and investigate** against a MariaDB (or MySQL) database — safely gated by a 3-tier mode system.

> **Reference:** Inspired by the official [`mariadb/mcp`](https://github.com/mariadb/mcp) server, which is read-only-focused. This project adds write DML, DDL, diagnostics, and dev helpers while keeping the safety model explicit.

---

## Table of contents

1. [Quickstart](#quickstart)
2. [Install](#install)
3. [Configure](#configure)
4. [Connect your AI assistant](#connect-your-ai-assistant)
5. [Safety model](#safety-model)
6. [Tool reference](#tool-reference)
7. [Common workflows](#common-workflows)
8. [Troubleshooting](#troubleshooting)
9. [Development](#development)

---

## Quickstart

```bash
# Clone
git clone <your-fork> mariadb-mcp && cd mariadb-mcp

# Venv + install
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .

# Configure (edit .env)
cp .env.example .env
$EDITOR .env

# Run
python -m mariadb_mcp
```

Then add the snippet from [Connect your AI assistant](#connect-your-ai-assistant) to your client.

---

## Install

**Requirements:** Python 3.11+, a reachable MariaDB or MySQL server (5.7+, 10.x, or 11.x).

```bash
python3.11 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -e .                    # production deps
pip install -e ".[dev]"             # + dev/test deps
```

The package installs a console script `mariadb-mcp` that's equivalent to `python -m mariadb_mcp`.

---

## Configure

All configuration is environment-driven. Copy `.env.example` to `.env` and edit:

| Variable | Description | Default |
|---|---|---|
| `DB_HOST` | MariaDB host | `localhost` |
| `DB_PORT` | MariaDB port | `3306` |
| `DB_USER` | DB username (**required**) | — |
| `DB_PASSWORD` | DB password (**required**) | — |
| `DB_NAME` | Default schema (optional) | — |
| `DB_CHARSET` | Charset | `utf8mb4` |
| `DB_SSL` | Enable TLS | `false` |
| `DB_SSL_CA` | CA cert path | — |
| `DB_SSL_CERT` | Client cert | — |
| `DB_SSL_KEY` | Client key | — |
| `DB_SSL_VERIFY_CERT` | Verify server cert | `true` |
| `MCP_MODE` | `read_only` / `read_write` / `admin` | `read_only` |
| `MCP_MAX_POOL_SIZE` | Max DB connections | `10` |
| `MCP_MAX_ROWS` | Row cap on results | `500` |
| `MCP_MAX_BYTES` | Byte cap on results | `1048576` |
| `MCP_QUERY_TIMEOUT_SEC` | Per-query timeout | `30` |
| `MCP_LOG_LEVEL` | Log level | `INFO` |

### MCP_MODE — pick your safety tier

| Mode | What's exposed |
|---|---|
| `read_only` (default) | Inspection, data exploration, `execute_sql` (SELECT/SHOW/etc.), diagnostics, `validate_sql`, `compare_table_schemas` |
| `read_write` | Above + DML (`insert_row`, `update_rows`, `delete_rows`, transactions), `kill_query`, `generate_test_data`, `create_database` |
| `admin` | Above + DDL (`create_table`, `alter_table`, `drop_table`, `truncate_table`, `drop_database`, `create_index`, `drop_index`, `rename_table`, `reset_table`) |

Switch by setting `MCP_MODE` and restarting the server. Tools that aren't allowed simply aren't registered — your assistant can't call them.

### Recommended DB users

The mode flag is best-effort; the only **absolute** guarantee is the DB user's GRANTs. Create dedicated users:

```sql
-- read_only
CREATE USER 'mcp_readonly'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_readonly'@'%';

-- read_write (replace mydb)
CREATE USER 'mcp_dev'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_dev'@'%';
GRANT INSERT, UPDATE, DELETE, EXECUTE, CREATE TEMPORARY TABLES, LOCK TABLES ON mydb.* TO 'mcp_dev'@'%';

-- admin (replace mydb)
CREATE USER 'mcp_admin'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_admin'@'%';
GRANT ALL PRIVILEGES ON mydb.* TO 'mcp_admin'@'%';

FLUSH PRIVILEGES;
```

---

## Connect your AI assistant

### Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or the equivalent on Windows/Linux:

```json
{
  "mcpServers": {
    "mariadb": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "mariadb_mcp"],
      "env": {
        "DB_HOST": "localhost",
        "DB_PORT": "3306",
        "DB_USER": "mcp_readonly",
        "DB_PASSWORD": "...",
        "DB_NAME": "mydb",
        "MCP_MODE": "read_only"
      }
    }
  }
}
```

### Claude Code

Add to `.claude/mcp.json` in your project:

```json
{
  "mcpServers": {
    "mariadb": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "mariadb_mcp"],
      "env": { "DB_USER": "mcp_dev", "DB_PASSWORD": "...", "DB_NAME": "mydb", "MCP_MODE": "read_write" }
    }
  }
}
```

### Cursor

`~/.cursor/mcp.json` — same shape as Claude Desktop.

### Windsurf

`~/.codeium/windsurf/mcp_config.json` — same shape.

---

## Safety model

Two layers of defense:

1. **Tool registration by mode** (`MCP_MODE`). Write/DDL tools simply aren't registered when the mode doesn't allow them. The LLM cannot call a tool it can't see.
2. **SQL classifier on `execute_sql`.** Since this tool accepts arbitrary SQL, every call is parsed and checked:
   - Multi-statement input (`SELECT 1; DROP TABLE x`) is rejected (`MULTI_STATEMENT`)
   - Statement is classified as read/write/DDL and matched against the current mode (`MODE_FORBIDDEN`)
   - `UPDATE`/`DELETE` without a `WHERE` are rejected (`UNBOUNDED_WRITE`) unless `allow_unbounded=true` is explicitly passed
   - `DROP DATABASE`/`DROP TABLE`/`TRUNCATE` require a `confirm` argument that exactly matches the target name (`CONFIRM_REQUIRED` / `CONFIRM_MISMATCH`)

> **Critical caveat:** The classifier is best-effort. An adversarial query author can probably find ways around regex-based classification (creative comments, obscure dialect features). **The only absolute guarantee is the DB user's GRANTs.** Use the SQL snippets above to create properly-scoped users.

All tools return a uniform envelope:

```json
{ "ok": true,  "data": { ... } }
{ "ok": false, "error": { "code": "...", "message": "...", "sql_state": null, "hint": null } }
```

Error codes: `SAFETY_BLOCKED`, `MODE_FORBIDDEN`, `CONFIRM_REQUIRED`, `CONFIRM_MISMATCH`, `MULTI_STATEMENT`, `UNBOUNDED_WRITE`, `DB_ERROR`, `POOL_TIMEOUT`, `TRUNCATED_RESULT`, `TRANSACTION_ALREADY_OPEN`, `NO_TRANSACTION`, `INVALID_ARG`.

---

## Tool reference

All ~40 tools. Tools register only when the mode allows them — the **Mode** column shows the minimum.

### Schema inspection — read_only

| Tool | Params | Description |
|---|---|---|
| `list_databases` | — | All databases visible to the connected user |
| `list_tables` | `database` | Tables + views in a schema with estimated row counts |
| `describe_table` | `database, table` | Columns (name, type, nullable, key, default) |
| `get_table_schema` | `database, table` | Full `SHOW CREATE TABLE` |
| `list_indexes` | `database, table` | Indexes with cardinality |
| `list_foreign_keys` | `database, table` | FKs in/out |
| `list_views` | `database` | Views in schema |
| `get_view_definition` | `database, view` | View DDL |
| `list_routines` | `database` | Procs + functions |
| `get_routine_definition` | `database, routine, routine_type` | `routine_type` = `PROCEDURE` or `FUNCTION` |
| `list_triggers` | `database` | Triggers in schema |
| `get_trigger_definition` | `database, trigger` | Trigger DDL |
| `list_events` | `database` | Scheduled events |
| `get_table_size` | `database, table?` | Bytes + estimated rows (all tables if `table` omitted) |

### Data exploration — read_only

| Tool | Params | Description |
|---|---|---|
| `sample_rows` | `database, table, limit=10, where=None` | `SELECT *` with optional WHERE; capped by `MCP_MAX_ROWS` |
| `count_rows` | `database, table, where=None, estimate=False` | Exact `COUNT(*)` or estimated (`TABLE_ROWS`) when no WHERE |
| `column_stats` | `database, table, column` | min/max/avg/total/null_count/distinct_count |
| `top_values` | `database, table, column, k=10` | Top-K most frequent values |
| `find_duplicates` | `database, table, columns, limit=100` | Duplicate groups by column set |

### Query execution — read_only (writes need higher mode)

| Tool | Params | Description |
|---|---|---|
| `execute_sql` | `sql, params=None, confirm=None, allow_unbounded=False` | Parameterized SQL; passed through the safety classifier |
| `explain_query` | `sql` | `EXPLAIN FORMAT=JSON` — does not run the query |
| `explain_analyze_query` | `sql` | `ANALYZE FORMAT=JSON` — runs the query, returns actuals |
| `profile_query` | `sql` | Runs with `SET profiling=1`, returns timing breakdown |

### Diagnostics — read_only (except `kill_query`)

| Tool | Params | Description |
|---|---|---|
| `show_processlist` | — | All current connections + queries |
| `show_status` | `pattern=None` | Global status vars (LIKE pattern) |
| `show_variables` | `pattern=None` | Global system variables |
| `show_engine_innodb_status` | — | Full InnoDB status dump |
| `show_open_tables` | `database=None` | Currently-open table cache |
| `list_locks` | — | Current locks (uses `performance_schema.data_locks`) |
| `list_long_running_queries` | `min_seconds=10` | Processlist filtered by `TIME >= min_seconds` |
| `get_slow_queries` | `limit=20` | Recent rows from `mysql.slow_log` if enabled |
| `replication_status` | — | `SHOW REPLICA STATUS` (or `SHOW SLAVE STATUS`) |
| `server_info` | — | Version, hostname, charset, sql_mode, uptime, current_user |
| `kill_query` | `process_id, confirm` | **read_write** — kills a single query; `confirm` must equal `process_id` |

### Dev helpers — mode varies

| Tool | Mode | Description |
|---|---|---|
| `validate_sql` | read_only | EXPLAINs the SQL without running it |
| `compare_table_schemas` | read_only | Unified diff of two tables' DDL |
| `generate_test_data` | read_write | Inserts N rows of plausible fakes from column types |
| `reset_table` | admin | TRUNCATE + optional reseed; requires `confirm` |

### Write — DML (read_write)

| Tool | Params | Description |
|---|---|---|
| `insert_row` | `database, table, values: dict` | Returns `lastrowid` |
| `update_rows` | `database, table, values: dict, where: dict, allow_unbounded=False` | Rejects empty `where` unless flagged |
| `delete_rows` | `database, table, where: dict, allow_unbounded=False` | Same rule |
| `begin_transaction` | — | Pins a connection process-wide; returns `transaction_id` |
| `commit` | — | Commits and returns the pinned connection |
| `rollback` | — | Rolls back and returns the pinned connection |
| `create_database` | `database` | `CREATE DATABASE IF NOT EXISTS` |

### Write — DDL (admin)

| Tool | Params | Description |
|---|---|---|
| `drop_database` | `database, confirm` | `confirm` must equal `database` |
| `create_table` | `database, table, columns, primary_key?, indexes?` | See column-spec example below |
| `alter_table` | `database, table, add?, modify?, drop?` | At least one of add/modify/drop required |
| `drop_table` | `database, table, confirm` | `confirm` must equal `table` |
| `truncate_table` | `database, table, confirm` | `confirm` must equal `table` |
| `create_index` | `database, table, name, columns, unique=False` | |
| `drop_index` | `database, table, name` | |
| `rename_table` | `database, old_name, new_name` | |

### Column spec format (used by `create_table` and `alter_table`)

```json
{
  "name": "email",
  "type": "VARCHAR(255)",
  "nullable": false,
  "default": "unknown@example.com",
  "auto_increment": false,
  "comment": "user email"
}
```

---

## Common workflows

### 1. Investigate a slow query

Ask your assistant:
> "The orders dashboard is slow. Run `show_processlist` and `list_long_running_queries`. For the slowest, get the EXPLAIN plan and check `list_indexes` on the joined tables — recommend missing indexes."

The assistant chains: `list_long_running_queries` → `explain_query` → `list_indexes` → suggests `CREATE INDEX`.

### 2. Find missing indexes

> "Which tables in `mydb` have queries with `Using filesort` or `Using temporary` in their EXPLAIN? Check the largest 5 tables by `get_table_size`."

### 3. Seed dev data

```text
"Reset the `users` table and seed it with 200 fake rows."
```
→ `reset_table("mydb", "users", confirm="users", seed_count=200)` (requires `admin` mode)

### 4. Diff staging vs prod schema

```text
"Compare `prod.users` to `staging.users`."
```
→ `compare_table_schemas("prod", "users", "staging", "users")`

### 5. Debug a deadlock

```text
"Run `show_engine_innodb_status` and `list_locks`, then summarize what's holding what."
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Tool 'insert_row' not found` | `MCP_MODE=read_only` | Set `MCP_MODE=read_write` and restart |
| `MODE_FORBIDDEN` on a DDL call | Mode mismatch | Set `MCP_MODE=admin` and restart |
| `CONFIRM_REQUIRED` on drop/truncate | Missing `confirm` arg | Pass `confirm=<exact target name>` |
| `MULTI_STATEMENT` | `;`-separated SQL | Submit one statement per call |
| `UNBOUNDED_WRITE` | `UPDATE`/`DELETE` without `WHERE` | Add a `WHERE` clause, or pass `allow_unbounded=true` (use sparingly) |
| `POOL_TIMEOUT` | All connections in use | Increase `MCP_MAX_POOL_SIZE` |
| Result shows `truncated: true` | Hit `MCP_MAX_ROWS` or `MCP_MAX_BYTES` | Add `LIMIT`/`WHERE`, or raise the cap |
| `Can't connect to MySQL server` | DB unreachable | Check `DB_HOST`, network, MariaDB is running |
| Tools execute but `kill_query` does nothing | DB user lacks `PROCESS` | Grant `PROCESS` privilege |

---

## Development

```bash
# Install dev deps
pip install -e ".[dev]"

# Run unit tests (no DB)
pytest tests/test_errors.py tests/test_formatting.py tests/test_config.py tests/test_safety.py -v

# Run integration tests (needs MariaDB)
export MARIADB_TEST_DSN="mysql://root:rootpw@localhost:3306"
pytest -v

# Or with Docker / testcontainers (no DSN needed; pytest will spin one up)
pytest -v
```

### Project layout

```
src/mariadb_mcp/
  server.py        FastMCP app; mode-based tool registration
  config.py        env vars → Config
  db.py            connection pool + execute helpers
  safety.py        SQL classifier + mode/confirm enforcement
  formatting.py    truncation + JSON converters
  errors.py        error codes + envelopes
  operations/      pure functions per tool category
    schema.py data.py query.py diagnostics.py
    write_dml.py write_ddl.py devhelpers.py
tests/             unit + integration + e2e
```

### Contributing

- New tools live in `operations/<category>.py` as pure functions taking a `Pool`
- Wire them up in `server.py` under the right mode gate
- Add integration tests using the `pool` + `mcp_config` fixtures from `conftest.py`
- Add safety classifier rules for new SQL statement types in `safety.py`

### License

MIT.
````

- [ ] **Step 2: Commit README**

```bash
git add README.md
git commit -m "docs: comprehensive README user manual"
```

---

## Task 17: Final smoke test and acceptance verification

**Files:**
- None — verification only.

- [ ] **Step 1: Run full test suite**

```bash
pytest -v
```

Expected: all tests pass. If integration tests need a DB and none is configured, set `MARIADB_TEST_DSN` or let testcontainers spin one up.

- [ ] **Step 2: Smoke test the entry point**

In one terminal:
```bash
DB_USER=test DB_PASSWORD=test MCP_MODE=read_only python -m mariadb_mcp
```

Expected: server boots and waits on stdin (since stdio transport). Press Ctrl+C to exit. If you don't have a DB available the server will still boot — connection attempts happen lazily on first tool call.

- [ ] **Step 3: Smoke test via FastMCP CLI**

```bash
fastmcp dev src/mariadb_mcp/__main__.py
```

Expected: opens FastMCP's inspector showing the registered tools. Verify the tool count matches the mode you set.

- [ ] **Step 4: Verify package install metadata**

```bash
pip show mariadb-mcp
which mariadb-mcp
mariadb-mcp --help   # may not have a --help flag; just verify the script entry exists
```

- [ ] **Step 5: Tag v0.1**

```bash
git tag -a v0.1.0 -m "v0.1.0 — initial release"
```

(Do NOT push the tag unless asked.)

---

## Self-review notes

**Spec coverage check:**
- §2 Architecture three-layer split → Tasks 6 (db), 5 (safety), 7-13 (operations), 14 (server)
- §3 Tech stack → Task 1 (requirements.txt) — pip + venv as user requested
- §4 Safety model → Task 5 (safety classifier), Task 14 (mode-based registration)
- §5 Tool catalog (40 tools) → Tasks 7-13 cover all categories
- §6 Error handling → Task 2 (errors module), Task 14 (`_wrap` helper)
- §7 Output truncation → Task 3 (formatting), used in Tasks 8, 9
- §8 Connection pool → Task 6
- §9 Configuration → Task 4
- §10 Project layout → Task 1 scaffolds it
- §11 User docs → Task 16
- §12 Testing strategy → Tasks 2, 3, 4, 5 (unit, no DB); Tasks 6-13 (integration); Task 15 (e2e)
- §13 Acceptance criteria → Task 17

**Type consistency:**
- `Pool` taken by every operation as first arg ✓
- `cfg` taken by `query.execute_sql` and consulted in `server.py` ✓
- `confirm` is `str | None` everywhere except `kill_query` where it's `int` ✓ (intentional — process IDs are ints)
- `where` is `dict[str, Any]` in `update_rows`/`delete_rows` (typed); `where` is `str | None` in `sample_rows`/`count_rows` (free-form WHERE clause) — distinct semantics, naming is the same but type signatures differ; this is documented in the README tool reference.
- Mode helper names: `allows_read`, `allows_write`, `allows_ddl` — consistent across `config.py`, `safety.py`, `server.py` ✓
- Error codes added to `errors.py` (Task 2) and used by name in `safety.py` (Task 5), `db.py` (Task 6), `write_dml.py` (Task 11), `write_ddl.py` (Task 12), `devhelpers.py` (Task 13), `server.py` (Task 14) ✓

No placeholders, all tasks fully specified.

---

**Plan complete and saved to `docs/superpowers/plans/2026-05-21-mariadb-mcp.md`.**
