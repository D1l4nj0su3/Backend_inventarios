from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database import get_db
from app.models.empresa import Empresa
from app.models.usuario import Usuario


@dataclass
class TenantContext:
    usuario: Usuario
    empresa: Empresa


async def get_active_tenant(
    usuario: Annotated[Usuario, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TenantContext:
    if usuario.rol not in ("admin", "cajero") or usuario.empresa_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SOLO_COMERCIO", "message": "Esta ruta requiere una cuenta de comercio."},
        )

    result = await db.execute(select(Empresa).where(Empresa.id == usuario.empresa_id))
    empresa = result.scalar_one_or_none()
    if not empresa or not empresa.activa or empresa.estado_suscripcion == "suspendida":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "SUSCRIPCION_SUSPENDIDA",
                "message": "El acceso de este comercio esta suspendido temporalmente por mensualidad. Tus datos siguen intactos.",
            },
        )
    return TenantContext(usuario=usuario, empresa=empresa)


async def require_active_admin_tenant(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
) -> TenantContext:
    if ctx.usuario.rol != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SOLO_ADMIN", "message": "Solo un administrador puede realizar esta accion."},
        )
    return ctx
