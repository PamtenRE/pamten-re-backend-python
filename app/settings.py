# app/settings.py
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    # ---- Azure ----
    AZURE_STORAGE_CONNECTION_STRING: str = Field(..., description="Azure Blob connection string")

    # ---- MSSQL ----
    MSSQL_SERVER: str = Field(..., description="host,port")
    MSSQL_DB: str = "Recruitment_Platform"
    MSSQL_USER: str = "dev-portal-admin"
    MSSQL_PASSWORD: str = Field(..., description="DB password")

    # (add anything else you need)
    # JD_TABLE: str = "JobDescriptions"
    # JD_ID_COLUMN: str = "jd_id"
    # JD_TEXT_COLUMN: str = "jd_text"

    # This tells Pydantic to optionally load a local .env if present (dev),
    # but it's NOT required in prod where real env vars are set by the platform.
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()  # will read real env vars; fallback to app/.env if it exists
