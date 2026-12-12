from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, get_active_tenant
from app.database import get_db
from app.schemas import SyncVentasRequest
from app.services.sync_service import generar_bootstrap, generar_delta, sincronizar_ventas

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])


@router.get("/bootstrap")
async def get_bootstrap(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await generar_bootstrap(db, ctx.empresa, ctx.usuario)


@router.get("/delta")
async def get_delta(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
    desde: datetime | None = Query(default=None),
):
    return await generar_delta(db, ctx.empresa, ctx.usuario, desde)


@router.post("/ventas")
async def post_sync_ventas(
    body: SyncVentasRequest,
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await sincronizar_ventas(db, ctx.empresa, ctx.usuario, body.ventas)
