from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, require_active_admin_tenant
from app.database import get_db
from app.schemas import OnboardingCompletarRequest
from app.services.onboarding_service import completar_onboarding, guardar_imagen_webp

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])


@router.post("/completar")
async def post_completar_onboarding(
    body: OnboardingCompletarRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await completar_onboarding(db, ctx.empresa, ctx.usuario, body)


@router.post("/logo")
async def post_subir_logo(
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    archivo: UploadFile = File(...),
):
    logo_url = await guardar_imagen_webp(archivo, f"logos/{ctx.empresa.id}", max_ancho=240)
    return {"logo_url": logo_url}
