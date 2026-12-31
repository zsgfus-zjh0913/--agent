"""全局配置：从 .env 读取 DeepSeek 与数据源参数。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # DeepSeek
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_temperature: float = 0.2
    deepseek_timeout: int = 60

    # 数据源
    db_path: str = "data/retail.db"

    # 查询限制
    max_rows: int = 500
    max_sql_attempts: int = 3

    app_title: str = "零售访店数据 Agent"

    # 运行环境与安全：production 下强制 Secure Cookie 并校验会话密钥
    app_env: str = "dev"
    cookie_secure: bool | None = None
    sql_timeout_seconds: int = 5
    daily_ask_limit: int = 200
    login_max_failures: int = 5
    login_window_minutes: int = 10

    # 登录鉴权（用户存独立库，业务库保持只读）
    auth_db_path: str = "data/app.db"
    session_secret: str = ""
    session_ttl_hours: int = 12

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in ("prod", "production")

    @property
    def secure_cookie(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production

    @property
    def db_file(self) -> Path:
        path = Path(self.db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def auth_db_file(self) -> Path:
        path = Path(self.auth_db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache
def get_settings() -> Settings:
    return Settings()
