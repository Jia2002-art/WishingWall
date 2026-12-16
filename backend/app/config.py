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
    write_rate_limit: int = 30
    write_rate_window: int = 10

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
