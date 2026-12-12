from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database import get_db
from app.models.empresa import Empresa
from app.models.usuario import Sucursal, Usuario
from app.schemas import GoogleAuthRequest, LoginRequest, RefreshRequest, RegistroRequest
from app.services.auth_service import (
    cerrar_sesion,
    login_comercio,
    login_google_comercio,
    login_google_superadmin,
    login_superadmin_clave,
    refrescar_token,
    registrar_comercio,
    serializar_empresa,
    serializar_usuario,
)

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.post("/auth/registro", status_code=201)
async def post_registro(
    body: RegistroRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await registrar_comercio(db, body)


@router.post("/auth/login")
async def post_login(
    body: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await login_comercio(db, body)


@router.post("/auth/google")
async def post_login_google(
    body: GoogleAuthRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await login_google_comercio(db, body)


@router.post("/admin/auth/google")
async def post_admin_google(
    body: GoogleAuthRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await login_google_superadmin(db, body)


@router.post("/admin/auth/login")
async def post_admin_login(
    body: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await login_superadmin_clave(db, body)


@router.post("/auth/refresh")
async def post_refresh(
    body: RefreshRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await refrescar_token(db, body.refresh_token)


@router.post("/auth/logout")
async def post_logout(
    usuario: Annotated[Usuario, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await cerrar_sesion(db, usuario)
    return {"ok": True}


@router.get("/auth/me")
async def get_me(
    usuario: Annotated[Usuario, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    empresa_data = None
    if usuario.empresa_id:
        emp = (
            await db.execute(select(Empresa).where(Empresa.id == usuario.empresa_id))
        ).scalar_one_or_none()
        if emp:
            sedes = list(
                (await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all()
            )
            empresa_data = serializar_empresa(emp, sedes)
    return {"usuario": serializar_usuario(usuario), "empresa": empresa_data}
