# Environment-driven configuration (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/config.py`
  - `tests/test_config.py`
  - `.env.example`
  - `README.md` — "Configuration" section

## Intent

The server is configured via environment variables (with optional `.env` file loading). Configuration is loaded once at startup into a frozen `Config` dataclass that the rest of the system reads but never mutates. The `Mode` enum (`read_only`, `read_write`, `admin`) is the policy tier that gates tool registration and per-statement enforcement.

## Acceptance criteria

- [x] `DB_USER` and `DB_PASSWORD` env vars are required; missing either raises `ValueError` mentioning the missing variable
- [x] `MCP_MODE` defaults to `read_only` when unset; valid values are `read_only`, `read_write`, `admin`; any other value raises `ValueError`
- [x] `MCP_MODE` parsing strips whitespace and lower-cases input
- [x] `DB_HOST` defaults to `localhost`, `DB_PORT` defaults to `3306`, `DB_CHARSET` defaults to `utf8mb4`
- [x] `DB_NAME` is optional; an empty string is normalised to `None`
- [x] `DB_SSL` accepts `1/true/yes/on` (case-insensitive) as truthy; default `False`
- [x] `DB_SSL_CA`, `DB_SSL_CERT`, `DB_SSL_KEY` default to `None` when unset or empty
- [x] `DB_SSL_VERIFY_CERT` defaults to `True`
- [x] `MCP_MAX_POOL_SIZE` (default `10`), `MCP_MAX_ROWS` (default `500`), `MCP_MAX_BYTES` (default `1_048_576`), `MCP_QUERY_TIMEOUT_SEC` (default `30`) are parsed as `int`; empty string is treated as unset
- [x] `MCP_LOG_LEVEL` defaults to `INFO` (uppercased)
- [x] `Config` is a frozen dataclass
- [x] `Mode.READ_ONLY.allows_read` is `True`, `allows_write` and `allows_ddl` are `False`
- [x] `Mode.READ_WRITE.allows_write` is `True`, `allows_ddl` is `False`
- [x] `Mode.ADMIN.allows_ddl` is `True`
- [x] `load_config(env_file=".env")` loads `.env` with `override=False` (existing env wins); pass `env_file=None` to skip dotenv

## Contract surface

```python
class Mode(str, Enum):
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"
    ADMIN = "admin"

    @property
    def allows_read(self) -> bool: ...   # always True
    @property
    def allows_write(self) -> bool: ...  # READ_WRITE | ADMIN
    @property
    def allows_ddl(self) -> bool: ...    # ADMIN only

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

def load_config(env_file: str | None = ".env") -> Config: ...
```

### Environment variable reference

| Variable | Default | Notes |
|---|---|---|
| `DB_USER` | *required* | raises `ValueError` if missing |
| `DB_PASSWORD` | *required* | raises `ValueError` if missing (empty string is OK) |
| `DB_HOST` | `localhost` | |
| `DB_PORT` | `3306` | |
| `DB_NAME` | `None` | empty string → `None` |
| `DB_CHARSET` | `utf8mb4` | |
| `DB_SSL` | `False` | truthy: `1/true/yes/on` |
| `DB_SSL_CA` / `DB_SSL_CERT` / `DB_SSL_KEY` | `None` | empty string → `None` |
| `DB_SSL_VERIFY_CERT` | `True` | |
| `MCP_MODE` | `read_only` | one of `read_only`, `read_write`, `admin` |
| `MCP_MAX_POOL_SIZE` | `10` | |
| `MCP_MAX_ROWS` | `500` | per-result row cap |
| `MCP_MAX_BYTES` | `1_048_576` | per-result byte cap |
| `MCP_QUERY_TIMEOUT_SEC` | `30` | |
| `MCP_LOG_LEVEL` | `INFO` | uppercased |

## Non-goals

- Dynamic reconfiguration at runtime — config is frozen at startup.
- Secret rotation, vault integration, or credential refresh.
- Per-tool overrides of `max_rows`/`max_bytes` — those are global caps.

## Files likely to change

- `src/mariadb_mcp/config.py`
- `tests/test_config.py`
- `.env.example`
- `README.md` "Configuration" section

## Tests required

The existing `tests/test_config.py` covers env-var parsing, defaults, mode validation, and the Mode helper properties. Any new env var must add at least:
- a default-value test
- a parse-and-set test
- (if it influences mode) a tier-gating test

(Resolved 2026-05-21) `tests/test_config.py` now covers `MCP_QUERY_TIMEOUT_SEC` parsing and default, and `MCP_LOG_LEVEL` uppercasing and default.

## Open questions

- Should `DB_PASSWORD=""` (empty) be permitted? Current code allows it (only checks `is None`). [needs review]
- Should `MCP_MODE` accept synonyms like `ro/rw/admin`? Currently only the canonical forms work. [needs review]

## Notes

- `load_config` is invoked from `__main__.py`; the resulting `Config` is then passed into `db.create_pool` and `server.create_app`.
- The DB user's GRANTs are the absolute backstop — `MCP_MODE` is a UX-level gate, not a security boundary. See `README.md` lines 96–105.
