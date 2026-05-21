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
