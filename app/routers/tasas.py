from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, get_active_tenant, require_active_admin_tenant
from app.database import get_db
from app.schemas import TasasPutRequest
from app.services.tasas_service import (
    guardar_tasa_empresa,
    obtener_tasas_activas_empresa,
    obtener_tasas_externas,
)

router = APIRouter(prefix="/api/v1/tasas", tags=["tasas"])


@router.get("")
async def get_tasas(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
    forzar: bool = Query(default=False),
):
    externas = await obtener_tasas_externas(forzar=forzar)
    guardadas = await obtener_tasas_activas_empresa(db, ctx.empresa.id)
    return {**externas, "guardadas": guardadas}


@router.put("")
async def put_tasas(
    body: TasasPutRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if body.bcv is None and body.paralela is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes enviar al menos una tasa (bcv o paralela).",
        )

    if body.bcv is not None:
        await guardar_tasa_empresa(
            db, ctx.empresa.id, body.bcv, body.bcv_fuente, es_paralela=False, metadata=body.bcv_metadata
        )
    if body.paralela is not None:
        await guardar_tasa_empresa(
            db,
            ctx.empresa.id,
            body.paralela,
            body.paralela_fuente,
            es_paralela=True,
            metadata=body.paralela_metadata,
        )
    await db.commit()
    tasas = await obtener_tasas_activas_empresa(db, ctx.empresa.id)
    return {"ok": True, "tasas": tasas}
