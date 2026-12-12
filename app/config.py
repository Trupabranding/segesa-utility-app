from pydantic_settings import BaseSettings
from typing import Literal
from pydantic import Field, field_validator
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    # Database
    database_url: str
    
    # Redis
    redis_url: str = "redis://localhost:6379"
    
    # JWT
    secret_key: str = Field(min_length=32)
    algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "segesa-meter-api"
    jwt_audience: str = "segesa-meter-clients"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=15)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=7)
    
    # File Upload
    upload_dir: str = "uploads"
    max_file_size: int = 10 * 1024 * 1024  # 10MB
    allowed_image_types: list = ["image/jpeg", "image/png", "image/webp"]
    
    # CORS
    cors_origins: list = ["http://localhost:3000", "http://localhost:8000"]
    
    cors_allow_credentials: bool = False
    trusted_hosts: list[str] = ["localhost", "127.0.0.1", "testserver"]
    enable_api_docs: bool = False
    enable_archived_approvals: bool = False
    enable_autolectura: bool = False

    @field_validator("cors_origins", "trusted_hosts")
    @classmethod
    def require_explicit_entries(cls, values: list[str]) -> list[str]:
        if not values or any("*" in value or not value.strip() for value in values):
            raise ValueError("Use explicit origins and hosts")
        return values

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except Exception:
            raise ValueError("Set a valid PostgreSQL DATABASE_URL") from None
        if url.drivername not in {"postgresql", "postgresql+asyncpg"} or not url.database:
            raise ValueError("Set a valid PostgreSQL DATABASE_URL")
        return value

    # Pagination
    default_page_size: int = 20
    max_page_size: int = 100
    
    # Rate Limiting
    rate_limit_per_minute: int = 100
    
    class Config:
        env_file = ".env"
        case_sensitive = False
        hide_input_in_errors = True


settings = Settings()
