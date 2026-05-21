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


def test_query_timeout_parsed_as_int(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_QUERY_TIMEOUT_SEC", "45")
    cfg = load_config()
    assert cfg.query_timeout_sec == 45


def test_query_timeout_defaults_when_unset(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    cfg = load_config()
    assert cfg.query_timeout_sec == 30


def test_log_level_uppercased(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    monkeypatch.setenv("MCP_LOG_LEVEL", "debug")
    cfg = load_config()
    assert cfg.log_level == "DEBUG"


def test_log_level_defaults_to_info(monkeypatch):
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")
    cfg = load_config()
    assert cfg.log_level == "INFO"
