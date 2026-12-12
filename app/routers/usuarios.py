import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, hash_pin_turno
from app.core.tenant import TenantContext, require_active_admin_tenant
from app.database import get_db
from app.models.usuario import Sucursal, Usuario
from app.schemas import EmpresaConfigPatch, UsuarioCreateRequest, UsuarioPatchRequest
from app.services.auth_service import serializar_empresa, serializar_usuario

router = APIRouter(prefix="/api/v1", tags=["usuarios-empresa"])


@router.get("/usuarios")
async def get_usuarios(
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    usuarios = list(
        (await db.execute(select(Usuario).where(Usuario.empresa_id == ctx.empresa.id))).scalars().all()
    )
    return {"usuarios": [serializar_usuario(u) for u in usuarios]}


@router.post("/usuarios", status_code=201)
async def post_usuario(
    body: UsuarioCreateRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    email = body.email.strip().lower()
    dup = (await db.execute(select(Usuario).where(Usuario.email == email))).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail="Ese correo ya esta en uso.")

    if body.rol == "cajero":
        if not body.sucursal_id:
            raise HTTPException(status_code=400, detail="Un cajero debe tener una sucursal asignada.")
        sede = (
            await db.execute(
                select(Sucursal).where(
                    Sucursal.id == body.sucursal_id, Sucursal.empresa_id == ctx.empresa.id
                )
            )
        ).scalar_one_or_none()
        if not sede:
            raise HTTPException(status_code=404, detail="Sucursal no encontrada.")

    nuevo = Usuario(
        empresa_id=ctx.empresa.id,
        sucursal_id=body.sucursal_id if body.rol == "cajero" else None,
        nombre=body.nombre.strip(),
        email=email,
        username=f"usr_{uuid.uuid4().hex[:8]}",
        password_hash=hash_password(body.password) if body.password else None,
        pin_turno_hash=hash_pin_turno(body.pin_turno),
        rol=body.rol,
        activo=True,
    )
    db.add(nuevo)
    await db.commit()
    await db.refresh(nuevo)
    return {"usuario": serializar_usuario(nuevo)}


@router.patch("/usuarios/{usuario_id}")
async def patch_usuario(
    usuario_id: uuid.UUID,
    body: UsuarioPatchRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    usr = (
        await db.execute(
            select(Usuario).where(Usuario.id == usuario_id, Usuario.empresa_id == ctx.empresa.id)
        )
    ).scalar_one_or_none()
    if not usr:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    if body.nombre is not None:
        usr.nombre = body.nombre.strip()
    if body.pin_turno is not None:
        usr.pin_turno_hash = hash_pin_turno(body.pin_turno)
    if body.sucursal_id is not None:
        sede = (
            await db.execute(
                select(Sucursal).where(
                    Sucursal.id == body.sucursal_id, Sucursal.empresa_id == ctx.empresa.id
                )
            )
        ).scalar_one_or_none()
        if not sede:
            raise HTTPException(status_code=404, detail="Sucursal no encontrada.")
        usr.sucursal_id = sede.id
    if body.activo is not None:
        usr.activo = body.activo

    await db.commit()
    await db.refresh(usr)
    return {"usuario": serializar_usuario(usr)}


@router.patch("/empresa/configuracion")
async def patch_empresa_configuracion(
    body: EmpresaConfigPatch,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    emp = ctx.empresa
    if body.nombre is not None:
        emp.nombre = body.nombre.strip()
    if body.color_primario is not None:
        emp.color_primario = body.color_primario
    if body.logo_url is not None:
        emp.logo_url = body.logo_url
    if body.email_reportes is not None:
        emp.email_reportes = str(body.email_reportes).strip().lower()

    if body.sedes is not None:
        if len(body.sedes) == 0 or len(body.sedes) > emp.max_sucursales:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Debe haber entre 1 y {emp.max_sucursales} sucursal(es).",
            )
        existentes = list(
            (await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all()
        )
        por_id = {s.id: s for s in existentes}
        usadas = set()
        for sede_in in body.sedes:
            if sede_in.id and sede_in.id in por_id:
                por_id[sede_in.id].nombre = sede_in.nombre.strip()
                por_id[sede_in.id].activa = True
                usadas.add(sede_in.id)
            else:
                nueva = Sucursal(empresa_id=emp.id, nombre=sede_in.nombre.strip(), activa=True)
                db.add(nueva)
                await db.flush()
                usadas.add(nueva.id)
        for s in existentes:
            if s.id not in usadas:
                s.activa = False

    emp.updated_at = datetime.now(timezone.utc)
    await db.commit()
    sedes = list((await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all())
    return {"empresa": serializar_empresa(emp, sedes)}
