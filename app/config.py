from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    TIMEZONE: str = "America/Caracas"
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173"
    CORS_ORIGIN_REGEX: str = ""

    # Acepta URL directa de Supabase (postgresql://... o pooler :6543) y se normaliza a asyncpg.
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"

    JWT_SECRET: str = "dev-only-secret-change-in-production-64-chars-minimum-value-123456"
    JWT_ACCESS_MINUTOS: int = 60
    JWT_REFRESH_DIAS: int = 30

    TRIAL_DIAS_DEFAULT: int = 30
    RECORDATORIO_DIAS_ANTES: int = 3
    MORA_RECORDATORIO_CADA_DIAS: int = 2

    SUPERADMIN_EMAIL: str = "admin@pos.com"
    SUPERADMIN_NOMBRE: str = "Dilan"
    SUPERADMIN_PASSWORD: str = "admin1234"
    GOOGLE_CLIENT_ID: str = ""

    # Secreto para disparar POST /api/v1/cron/recordatorios desde cron externo (Render free/Vercel).
    CRON_SECRET: str = ""
    ENABLE_SCHEDULER: bool = False

    # Supabase Storage opcional para logos/fotos; si se dejan vacios se guardan como DataURL WebP <=150KB.
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "pos-media"

    MAIL_PROVIDER: str = "log"
    RESEND_API_KEY: str = ""
    MAIL_FROM: str = "alertas@pos.local"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
