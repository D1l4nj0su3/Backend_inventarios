import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.core.security import hash_password
from app.database import Base, SessionLocal, engine
from app.models.usuario import Usuario


async def seed_superadmin() -> None:
    settings = get_settings()
    email = settings.SUPERADMIN_EMAIL.strip().lower()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as db:
        result = await db.execute(select(Usuario).where(Usuario.email == email))
        existente = result.scalar_one_or_none()
        pwd_hash = hash_password(settings.SUPERADMIN_PASSWORD)

        if existente:
            existente.nombre = settings.SUPERADMIN_NOMBRE
            existente.rol = "superadmin"
            existente.empresa_id = None
            existente.sucursal_id = None
            existente.password_hash = pwd_hash
            existente.activo = True
        else:
            db.add(
                Usuario(
                    empresa_id=None,
                    sucursal_id=None,
                    nombre=settings.SUPERADMIN_NOMBRE,
                    email=email,
                    username=email.split("@")[0] + "_superadmin",
                    password_hash=pwd_hash,
                    rol="superadmin",
                    activo=True,
                )
            )
        await db.commit()
    print(f"Superadmin listo: {email}")


if __name__ == "__main__":
    asyncio.run(seed_superadmin())
