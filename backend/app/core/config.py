import json
from typing import Annotated, List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "PharmaIntelligence AI"
    VERSION: str = "0.1.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Security & Tokens
    SECRET_KEY: str = "default-insecure-secret-key-change-in-production-32-bytes"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day
    JWT_ISSUER: str = "pharmaintelligence-api"
    JWT_AUDIENCE: str = "pharmaintelligence-web"
    BCRYPT_ROUNDS: int = 12

    # Initial Bootstrap Credentials (used only when users table is empty)
    INITIAL_ADMIN_EMAIL: str = "admin@pharmaintelligence.et"
    INITIAL_ADMIN_PASSWORD: str = "Admin123!Secure"
    AUTO_BOOTSTRAP_DB: bool = True

    # Database Configuration
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "pharmaintelligence_db"
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/pharmaintelligence_db"

    # CORS
    BACKEND_CORS_ORIGINS: Annotated[List[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            stripped = v.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [i.strip() for i in stripped.split(",") if i.strip()]
        raise ValueError(v)

    # Redis & Rate Limiting
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_URL: str = ""
    RATE_LIMIT_ENABLED: bool = True
    REDIS_FAIL_CLOSED: bool = True
    AUTH_RATE_LIMIT_MAX_ATTEMPTS: int = 10
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = 300
    ACCOUNT_LOCKOUT_MAX_ATTEMPTS: int = 5
    ACCOUNT_LOCKOUT_WINDOW_SECONDS: int = 900
    API_RATE_LIMIT_PER_MINUTE: int = 120
    TRUSTED_PROXIES: Annotated[List[str], NoDecode] = [
        "127.0.0.1/32",
        "::1/128",
        "172.16.0.0/12",
    ]

    @field_validator("TRUSTED_PROXIES", mode="before")
    @classmethod
    def assemble_trusted_proxies(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            stripped = v.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [i.strip() for i in stripped.split(",") if i.strip()]
        raise ValueError(v)

    # SMTP & Outbound Notifications
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str = "noreply@pharmaintelligence.et"
    FRONTEND_BASE_URL: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )

    def validate_production_security(self) -> None:
        """Fail fast if production starts with insecure placeholder secrets."""
        if self.ENVIRONMENT.lower() != "production":
            return
        insecure_keys = {
            "default-insecure-secret-key-change-in-production-32-bytes",
            "replace-with-generated-random-secret-before-production",
            "replace-with-at-least-32-chars-random-secret-key",
        }
        secret_stripped = self.SECRET_KEY.strip()
        if (
            secret_stripped in insecure_keys
            or secret_stripped.lower().startswith(("replace-with-", "default-insecure-", "change-me"))
            or len(secret_stripped) < 32
        ):
            raise RuntimeError(
                "Production startup blocked: configure a strong SECRET_KEY (>= 32 chars) in environment variables."
            )
        insecure_admin_passwords = {
            "admin123!secure",
            "replacewithstrongadminpassword123!",
            "admin123",
            "admin123!",
            "password",
            "password123!",
            "changeme",
            "change-me",
            "change-me-in-production",
        }
        if self.AUTO_BOOTSTRAP_DB:
            admin_pw = (self.INITIAL_ADMIN_PASSWORD or "").strip()
            admin_pw_lower = admin_pw.lower()
            has_letter = any(ch.isalpha() for ch in admin_pw)
            has_digit = any(ch.isdigit() for ch in admin_pw)
            if (
                admin_pw_lower in insecure_admin_passwords
                or admin_pw_lower.startswith(("replacewith", "replace-with", "default-", "change-me"))
                or len(admin_pw) < 12
                or not (has_letter and has_digit)
            ):
                raise RuntimeError(
                    "Production startup blocked: configure a strong non-default INITIAL_ADMIN_PASSWORD (>= 12 chars with letters and digits)."
                )
            if not (self.INITIAL_ADMIN_EMAIL or "").strip() or "@" not in self.INITIAL_ADMIN_EMAIL:
                raise RuntimeError(
                    "Production startup blocked: configure a valid INITIAL_ADMIN_EMAIL before bootstrapping."
                )
        if self.DEBUG:
            raise RuntimeError("Production startup blocked: DEBUG must be False when ENVIRONMENT=production.")
        if "*" in self.BACKEND_CORS_ORIGINS:
            raise RuntimeError("Production startup blocked: wildcard '*' is forbidden in BACKEND_CORS_ORIGINS.")
        if any(origin.startswith("http://") and "localhost" not in origin and "127.0.0.1" not in origin for origin in self.BACKEND_CORS_ORIGINS):
            raise RuntimeError("Production startup blocked: non-local BACKEND_CORS_ORIGINS must use https://.")


settings = Settings()
