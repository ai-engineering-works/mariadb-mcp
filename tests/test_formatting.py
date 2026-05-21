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
