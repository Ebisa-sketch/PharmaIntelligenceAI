from typing import List, Union
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379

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
        if self.AUTO_BOOTSTRAP_DB and (
            self.INITIAL_ADMIN_PASSWORD in {"ReplaceWithStrongAdminPassword123!"}
            or self.INITIAL_ADMIN_PASSWORD.startswith("ReplaceWith")
            or len(self.INITIAL_ADMIN_PASSWORD.strip()) < 8
        ):
            raise RuntimeError(
                "Production startup blocked: replace placeholder INITIAL_ADMIN_PASSWORD before bootstrapping."
            )
        if self.DEBUG:
            raise RuntimeError("Production startup blocked: DEBUG must be False when ENVIRONMENT=production.")
        if "*" in self.BACKEND_CORS_ORIGINS:
            raise RuntimeError("Production startup blocked: wildcard '*' is forbidden in BACKEND_CORS_ORIGINS.")


settings = Settings()
