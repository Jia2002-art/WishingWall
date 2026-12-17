from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "wishing-wall"
    app_env: str = "development"
    log_level: str = "INFO"

    mysql_host: str = "mysql"
    mysql_port: int = 3306
    mysql_user: str = "wishingwall"
    mysql_password: str = "wishingwall_dev_pw"
    mysql_db: str = "wishingwall"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0

    web_origin: str = "http://localhost:8088"
    cookie_name: str = "ww_session"
    cookie_secure: bool = False
    session_ttl_remember: int = 30 * 24 * 3600
    session_ttl_default: int = 24 * 3600

    login_rate_limit: int = 5
    login_rate_window: int = 60

    card_max_chars: int = 500
    avatar_max_bytes: int = 2 * 1024 * 1024
    write_rate_limit: int = 30
    write_rate_window: int = 10

    # Emotion engine (SPEC §6.1): "model" = packaged char n-gram linear model
    # (default); "rule" = lexicon rules kept as an emergency fallback.
    emotion_engine: str = "model"
    # Rule engine only: |score| must exceed the threshold to be polar.
    emotion_threshold: float = 0.5

    # WebSocket / realtime
    ws_ping_interval: float = 15.0
    ws_pong_timeout: float = 60.0
    ws_presence_ttl: int = 30
    ws_presence_refresh: float = 10.0
    ws_presence_reconcile: float = 5.0
    ws_presence_debounce: float = 0.2
    # Per-connection outbound queue / pre-snapshot buffer cap. A client that
    # falls this far behind is closed with 1013 so it reconnects and catches
    # up from a fresh snapshot instead of growing stale state without bound.
    ws_outbox_max: int = 4096
    # Outbound batching: the writer coalesces payloads already waiting in its
    # queue into one JSON array frame, bounded by item count and byte size.
    # No delay is introduced — a single queued payload is still sent alone.
    ws_batch_max: int = 64
    ws_batch_max_bytes: int = 262144
    # Extra allowed Origin values besides WEB_ORIGIN (comma separated; local dev server + 127.0.0.1 alias).
    ws_extra_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8088"

    @property
    def allowed_origins(self) -> set[str]:
        origins = {self.web_origin.rstrip("/")}
        for item in self.ws_extra_origins.split(","):
            value = item.strip().rstrip("/")
            if value:
                origins.add(value)
        return origins

    @property
    def database_url(self) -> str:
        return (
            f"mysql+aiomysql://{quote_plus(self.mysql_user)}:{quote_plus(self.mysql_password)}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )

    @property
    def database_url_sync(self) -> str:
        return (
            f"mysql+pymysql://{quote_plus(self.mysql_user)}:{quote_plus(self.mysql_password)}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
