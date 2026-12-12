import os
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["MAIL_PROVIDER"] = "log"
os.environ["SUPERADMIN_EMAIL"] = "super@pos.com"
os.environ["SUPERADMIN_PASSWORD"] = "super1234"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-64-chars-long-0123456789abcdef"
os.environ["CRON_SECRET"] = "cron-test-secret-123"

from app.core.security import hash_password  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.usuario import Usuario  # noqa: E402


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        session.add(
            Usuario(
                empresa_id=None,
                sucursal_id=None,
                nombre="Dilan Superadmin",
                email="super@pos.com",
                username="super_admin",
                password_hash=hash_password("super1234"),
                rol="superadmin",
                activo=True,
            )
        )
        await session.commit()

    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
