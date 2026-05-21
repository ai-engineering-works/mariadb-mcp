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


def test_enforce_drop_table_confirm_is_case_sensitive():
    info = classify("DROP TABLE MyUsers")
    # exact case passes
    enforce(info, mode=Mode.ADMIN, confirm="MyUsers")
    # wrong case fails
    with pytest.raises(MCPError) as exc:
        enforce(info, mode=Mode.ADMIN, confirm="myusers")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_enforce_drop_database_confirm_is_case_sensitive():
    info = classify("DROP DATABASE FooDB")
    enforce(info, mode=Mode.ADMIN, confirm="FooDB")
    with pytest.raises(MCPError) as exc:
        enforce(info, mode=Mode.ADMIN, confirm="foodb")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_classify_multi_table_drop_rejected():
    with pytest.raises(MCPError) as exc:
        classify("DROP TABLE t1, t2, t3")
    assert exc.value.code is ErrorCode.SAFETY_BLOCKED


def test_classify_drop_table_hyphenated_identifier():
    info = classify("DROP TABLE `my-table`")
    assert info.target_name == "my-table"


def test_enforce_drop_table_hyphenated_confirm():
    info = classify("DROP TABLE `my-table`")
    enforce(info, mode=Mode.ADMIN, confirm="my-table")
    with pytest.raises(MCPError) as exc:
        enforce(info, mode=Mode.ADMIN, confirm="my")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_classify_revoke():
    assert classify("REVOKE SELECT ON *.* FROM u").cls is StmtClass.DDL


def test_enforce_drop_view_does_not_require_confirm():
    # Policy: only DROP DATABASE, DROP TABLE, TRUNCATE require confirm.
    # DROP VIEW is admin-gated but does not need confirm.
    info = classify("DROP VIEW myview")
    enforce(info, mode=Mode.ADMIN)  # must not raise


def test_stmt_info_is_frozen():
    from dataclasses import FrozenInstanceError
    info = classify("SELECT 1")
    with pytest.raises(FrozenInstanceError):
        info.cls = StmtClass.WRITE  # type: ignore[misc]
