import hmac
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.security import require_superadmin
from app.database import get_db
from app.models.empresa import Empresa, PagoSuscripcion
from app.models.usuario import Sucursal, Usuario
from app.models.venta import Venta
from app.schemas import EmpresaSuperadminPatch, PagoSuscripcionCreate
from app.services.auth_service import serializar_empresa
from app.services.billing_job import ejecutar_recordatorios_diarios, hoy_local

router = APIRouter(prefix="/api/v1/superadmin", tags=["superadmin"])


def _serializar_pago(p: PagoSuscripcion) -> dict:
    return {
        "id": str(p.id),
        "empresa_id": str(p.empresa_id),
        "registrado_por": str(p.registrado_por),
        "monto_usd": float(p.monto_usd),
        "metodo_pago": p.metodo_pago,
        "referencia": p.referencia or "",
        "dias_agregados": p.dias_agregados,
        "periodo_desde": p.periodo_desde.isoformat(),
        "periodo_hasta": p.periodo_hasta.isoformat(),
        "notas": p.notas or "",
        "created_at": p.created_at.isoformat(),
    }


@router.get("/resumen")
async def get_resumen(
    _: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    empresas = list((await db.execute(select(Empresa))).scalars().all())
    hoy = hoy_local()
    total = len(empresas)
    activos = 0
    en_trial = 0
    por_vencer = 0
    vencidos = 0
    suspendidos = 0
    ingreso_mensual = 0.0

    for e in empresas:
        if not e.activa or e.estado_suscripcion == "suspendida":
            suspendidos += 1
            continue
        ingreso_mensual += float(e.precio_mensual_usd or 0)
        dias = (e.fecha_vencimiento - hoy).days
        if dias < 0:
            vencidos += 1
        elif dias <= 3:
            por_vencer += 1
        elif e.plan == "trial":
            en_trial += 1
            activos += 1
        else:
            activos += 1

    return {
        "total_comercios": total,
        "activos": activos,
        "en_trial": en_trial,
        "por_vencer": por_vencer,
        "vencidos": vencidos,
        "suspendidos": suspendidos,
        "ingreso_mensual_usd": round(ingreso_mensual, 2),
    }


@router.get("/empresas")
async def get_empresas(
    _: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    estado_suscripcion: str | None = None,
    activa: bool | None = None,
    buscar: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    stmt = select(Empresa)
    if estado_suscripcion:
        stmt = stmt.where(Empresa.estado_suscripcion == estado_suscripcion)
    if activa is not None:
        stmt = stmt.where(Empresa.activa.is_(activa))
    if buscar:
        patron = f"%{buscar.strip()}%"
        stmt = stmt.where(
            or_(
                Empresa.nombre.ilike(patron),
                Empresa.rif_cedula.ilike(patron),
                Empresa.email_reportes.ilike(patron),
            )
        )
    stmt = stmt.order_by(Empresa.fecha_vencimiento.asc()).limit(limit).offset(offset)
    empresas = list((await db.execute(stmt)).scalars().all())

    sedes_rows = list(
        (
            await db.execute(
                select(Sucursal).where(Sucursal.empresa_id.in_([e.id for e in empresas]))
            )
        )
        .scalars()
        .all()
    ) if empresas else []
    sedes_por_emp: dict[uuid.UUID, list[Sucursal]] = {}
    for s in sedes_rows:
        sedes_por_emp.setdefault(s.empresa_id, []).append(s)

    pagos_rows = list(
        (
            await db.execute(
                select(PagoSuscripcion)
                .where(PagoSuscripcion.empresa_id.in_([e.id for e in empresas]))
                .order_by(PagoSuscripcion.created_at.desc())
            )
        )
        .scalars()
        .all()
    ) if empresas else []

    return {
        "empresas": [serializar_empresa(e, sedes_por_emp.get(e.id, [])) for e in empresas],
        "pagos": [_serializar_pago(p) for p in pagos_rows],
    }


@router.get("/empresas/{empresa_id}")
async def get_empresa_detalle(
    empresa_id: uuid.UUID,
    _: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    emp = (await db.execute(select(Empresa).where(Empresa.id == empresa_id))).scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comercio no encontrado.")

    sedes = list((await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all())
    total_usuarios = (
        await db.execute(select(func.count(Usuario.id)).where(Usuario.empresa_id == emp.id))
    ).scalar_one()

    ahora = datetime.now(timezone.utc)
    inicio_mes = datetime(ahora.year, ahora.month, 1, tzinfo=timezone.utc)
    ventas_mes = (
        await db.execute(
            select(func.count(Venta.id)).where(Venta.empresa_id == emp.id, Venta.fecha >= inicio_mes)
        )
    ).scalar_one()

    pagos = list(
        (
            await db.execute(
                select(PagoSuscripcion)
                .where(PagoSuscripcion.empresa_id == emp.id)
                .order_by(PagoSuscripcion.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    return {
        "empresa": serializar_empresa(emp, sedes),
        "conteo_sedes": len(sedes),
        "conteo_usuarios": total_usuarios,
        "ventas_mes": ventas_mes,
        "pagos": [_serializar_pago(p) for p in pagos],
    }


@router.patch("/empresas/{empresa_id}")
async def patch_empresa(
    empresa_id: uuid.UUID,
    body: EmpresaSuperadminPatch,
    _: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    emp = (await db.execute(select(Empresa).where(Empresa.id == empresa_id))).scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comercio no encontrado.")

    datos = body.model_dump(exclude_unset=True)
    for campo, valor in datos.items():
        setattr(emp, campo, valor)

    if "activa" in datos and datos["activa"] is False:
        emp.estado_suscripcion = "suspendida"
    elif "activa" in datos and datos["activa"] is True and emp.estado_suscripcion == "suspendida":
        hoy = hoy_local()
        dias = (emp.fecha_vencimiento - hoy).days
        if dias < 0:
            emp.estado_suscripcion = "vencida"
        elif dias <= 3:
            emp.estado_suscripcion = "por_vencer"
        else:
            emp.estado_suscripcion = "trial" if emp.plan == "trial" else "activa"

    emp.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(emp)
    sedes = list((await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all())
    return {"empresa": serializar_empresa(emp, sedes)}


@router.post("/empresas/{empresa_id}/pagos", status_code=201)
async def post_registrar_pago(
    empresa_id: uuid.UUID,
    body: PagoSuscripcionCreate,
    superadmin: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    emp = (await db.execute(select(Empresa).where(Empresa.id == empresa_id))).scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comercio no encontrado.")

    hoy = hoy_local()
    base = emp.fecha_vencimiento if emp.fecha_vencimiento > hoy else hoy
    nuevo_corte = base + timedelta(days=body.dias_agregados)

    pago = PagoSuscripcion(
        empresa_id=emp.id,
        registrado_por=superadmin.id,
        monto_usd=body.monto_usd,
        metodo_pago=body.metodo_pago,
        referencia=body.referencia or "",
        dias_agregados=body.dias_agregados,
        periodo_desde=base,
        periodo_hasta=nuevo_corte,
        notas=body.notas or "",
    )
    db.add(pago)

    emp.fecha_vencimiento = nuevo_corte
    emp.activa = True
    emp.estado_suscripcion = "activa"
    if emp.plan == "trial":
        emp.plan = "basico"
    emp.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(pago)
    await db.refresh(emp)
    sedes = list((await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all())
    return {"pago": _serializar_pago(pago), "empresa": serializar_empresa(emp, sedes)}


@router.post("/recordatorios/ejecutar")
async def post_ejecutar_recordatorios(
    _: Annotated[Usuario, Depends(require_superadmin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    forzar: bool = False,
):
    return await ejecutar_recordatorios_diarios(db, forzar_envio=forzar)


cron_router = APIRouter(prefix="/api/v1/cron", tags=["cron"])


@cron_router.post("/recordatorios")
async def post_cron_recordatorios(
    db: Annotated[AsyncSession, Depends(get_db)],
    x_cron_secret: Annotated[str | None, Header(alias="X-Cron-Secret")] = None,
):
    settings = get_settings()
    if not settings.CRON_SECRET or not x_cron_secret:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cron no autorizado.")
    if not hmac.compare_digest(x_cron_secret, settings.CRON_SECRET):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cron no autorizado.")
    return await ejecutar_recordatorios_diarios(db, forzar_envio=False)
