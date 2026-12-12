from collections.abc import AsyncGenerator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import get_settings

# Usa JSONB en PostgreSQL/Supabase y JSON estandar en SQLite para tests locales.
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def build_async_engine_config(raw_url: str) -> tuple[str, dict]:
    """Normaliza DATABASE_URL (incluyendo Supabase Transaction Pooler :6543 + SSL) para asyncpg."""
    url = (raw_url or "").strip()
    if url.startswith("sqlite"):
        return url, {}

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    puerto = partes.port
    params = dict(parse_qsl(partes.query, keep_blank_values=True))

    sslmode = params.pop("sslmode", "").lower()
    usa_pgbouncer_param = params.pop("pgbouncer", "").lower() in ("1", "true", "yes")
    url_limpia = urlunsplit(
        (partes.scheme, partes.netloc, partes.path, urlencode(params), partes.fragment)
    )

    es_remoto = host not in ("", "localhost", "127.0.0.1")
    usa_pooler = usa_pgbouncer_param or puerto == 6543 or "pooler.supabase.com" in host

    connect_args: dict = {}
    if sslmode in ("require", "verify-ca", "verify-full") or (es_remoto and sslmode != "disable"):
        connect_args["ssl"] = "require"

    engine_kwargs: dict = {"future": True}
    if usa_pooler:
        # PgBouncer en modo transaction no soporta prepared statements de asyncpg ni doble pool.
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["pool_pre_ping"] = True

    if connect_args:
        engine_kwargs["connect_args"] = connect_args

    return url_limpia, engine_kwargs


settings = get_settings()
_db_url, _engine_kwargs = build_async_engine_config(settings.DATABASE_URL)
engine = create_async_engine(_db_url, **_engine_kwargs)
SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session
