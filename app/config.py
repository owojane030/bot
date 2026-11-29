"""應用程式設定管理。"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """從環境變數與 .env 載入設定。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    line_channel_secret: str = ""
    line_channel_access_token: str = ""
    storage_backend: Literal["gsheets", "memory"] = "gsheets"
    google_sheet_id: str = ""
    google_credentials_file: str = "credentials.json"
    google_credentials_json: str = ""


@lru_cache
def get_settings() -> Settings:
    """取得快取的設定實例。"""
    return Settings()
