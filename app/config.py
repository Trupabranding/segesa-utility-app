from pydantic_settings import BaseSettings
from typing import Literal
import re
from ipaddress import ip_address
from urllib.parse import urlsplit
from pydantic import Field, SecretStr, field_validator, model_validator
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    # Database
    app_env: Literal["local", "staging", "production"] = "production"
    database_url: str
    
    # Redis
    redis_url: str = "redis://localhost:6379"
    enable_redis: bool = True

    # Transactional email transport. Secrets stay outside mutable policy.
    auth_smtp_host: str = ""
    auth_smtp_port: int = Field(default=465, ge=1, le=65535)
    auth_smtp_username: str = ""
    auth_smtp_password: SecretStr = SecretStr("")
    auth_email_from: str = ""
    auth_web_origin: str = ""
    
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
    forwarded_allow_ips: str = "127.0.0.1"
    pgsslrootcert: str | None = None
    enable_archived_approvals: bool = False
    enable_autolectura: bool = False

    @model_validator(mode="after")
    def restrict_local_store(self):
        if not self.enable_redis and (self.jwt_issuer != "segesa-meter-api-staging"
                                     or self.jwt_audience != "segesa-meter-clients-staging"):
            raise ValueError("ENABLE_REDIS=false is restricted to the staging JWT identity")
        return self

    @field_validator("forwarded_allow_ips")
    @classmethod
    def validate_proxy_ips(cls, value: str) -> str:
        # Uvicorn 0.24 supports exact peer addresses, not CIDR matching.
        entries = value.split(",")
        for entry in entries:
            try:
                if "%" in entry or entry.strip() != entry:
                    raise ValueError("Noncanonical address")
                ip_address(entry)
            except ValueError:
                raise ValueError("FORWARDED_ALLOW_IPS must contain exact IP addresses without spaces or wildcards") from None
        return value

    @field_validator("cors_origins", "trusted_hosts")
    @classmethod
    def require_explicit_entries(cls, values: list[str]) -> list[str]:
        if not values or any("*" in value or not value.strip() for value in values):
            raise ValueError("Use explicit origins and hosts")
        return values

    @field_validator("trusted_hosts")
    @classmethod
    def validate_trusted_hosts(cls, values: list[str]) -> list[str]:
        for value in values:
            if len(value) > 253 or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in value.split(".")
            ):
                raise ValueError("TRUSTED_HOSTS requires lowercase hostnames without schemes, ports or paths")
        if "127.0.0.1" not in values:
            raise ValueError("TRUSTED_HOSTS must permit the loopback container health check")
        return values

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            try:
                parsed = urlsplit(value)
                port = parsed.port
                valid = (
                    parsed.scheme in {"http", "https"}
                    and bool(parsed.hostname)
                    and parsed.username is None
                    and parsed.password is None
                    and not any(ch.isspace() for ch in value)
                    and not parsed.path and not parsed.query and not parsed.fragment
                    and value == f"{parsed.scheme}://{parsed.netloc}"
                    and parsed.netloc == parsed.netloc.lower()
                    and not any(ch in parsed.netloc for ch in ("\\", "%"))
                    and port != 0
                    and not parsed.netloc.endswith(":")
                    and (port is None or (parsed.scheme, port) not in {("http", 80), ("https", 443)})
                    and (all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in parsed.hostname.split("."))
                         or ":" in parsed.hostname)
                )
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("CORS_ORIGINS requires exact HTTP(S) origins without trailing slashes or paths")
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
