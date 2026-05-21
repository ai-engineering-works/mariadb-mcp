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
