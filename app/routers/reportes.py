from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, get_active_tenant
from app.database import get_db
from app.services.reportes_service import generar_csv_mensual

router = APIRouter(prefix="/api/v1/reportes", tags=["reportes"])


@router.get("/mensual")
async def get_reporte_mensual(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
    mes: str | None = Query(default=None),
):
    mes_objetivo = mes or datetime.now(timezone.utc).strftime("%Y-%m")
    nombre, contenido = await generar_csv_mensual(
        db,
        empresa_id=ctx.empresa.id,
        rol=ctx.usuario.rol,
        mes=mes_objetivo,
        sucursal_id=ctx.usuario.sucursal_id,
    )
    return Response(
        content=contenido,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )
