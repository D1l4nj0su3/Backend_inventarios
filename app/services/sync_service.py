import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sanitizador import sanitizar_producto_por_rol, sanitizar_venta_por_rol
from app.core.security import split_pin_turno
from app.models.empresa import Empresa
from app.models.producto import InventarioSucursal, Producto
from app.models.usuario import Sucursal, Usuario
from app.models.venta import Venta
from app.schemas import VentaSyncItem
from app.services.tasas_service import obtener_tasas_activas_empresa


def serializar_producto_dexie(
    prod: Producto,
    inventario_map: dict[str, dict],
    rol: str,
) -> dict:
    crudo = {
        "id": str(prod.id),
        "sku": prod.sku,
        "nombre": prod.nombre,
        "categoria": prod.categoria,
        "tipo_producto": prod.tipo_producto,
        "unidad_venta": prod.unidad_venta,
        "moneda_precio": prod.moneda_precio,
        "referencia_tasa": prod.referencia_tasa,
        "costo_usd": float(prod.costo_usd) if prod.costo_usd is not None else 0.0,
        "costo_bs": float(prod.costo_bs) if prod.costo_bs is not None else None,
        "costo_moneda": prod.costo_moneda or "USD",
        "tasa_compra_tipo": prod.tasa_compra_tipo or "bcv",
        "tasa_compra_valor": float(prod.tasa_compra_valor) if prod.tasa_compra_valor is not None else None,
        "margen_objetivo_pct": float(prod.margen_objetivo_pct) if prod.margen_objetivo_pct is not None else None,
        "historial_costos": prod.historial_costos or [],
        "precio_usd": float(prod.precio_usd) if prod.precio_usd is not None else None,
        "precio_bs_fijo": float(prod.precio_bs_fijo) if prod.precio_bs_fijo is not None else None,
        "imagen_data": prod.imagen_url,
        "imagen_url": prod.imagen_url,
        "activo": bool(prod.activo),
        "inventario": inventario_map,
        "created_at": prod.created_at.isoformat(),
        "updated_at": prod.updated_at.isoformat(),
    }
    return sanitizar_producto_por_rol(crudo, rol)


def serializar_venta_dexie(v: Venta, rol: str) -> dict:
    cruda = {
        "id": str(v.id),
        "sucursal_id": str(v.sucursal_id),
        "usuario_id": str(v.usuario_id),
        "cajero_nombre_snapshot": v.cajero_nombre_snapshot,
        "cliente_nombre": v.cliente_nombre,
        "cliente_doc": v.cliente_doc,
        "dispositivo_id": str(v.dispositivo_id),
        "dispositivo_etiqueta": v.dispositivo_etiqueta,
        "tasa_cambio_id": str(v.tasa_cambio_id) if v.tasa_cambio_id else "bcv",
        "fecha": v.fecha.isoformat(),
        "tasa_aplicada": float(v.tasa_aplicada),
        "costo_total_usd": float(v.costo_total_usd),
        "items": v.items or [],
        "pagos": v.pagos or [],
        "total_usd": float(v.total_usd),
        "total_bs": float(v.total_bs),
        "estado": v.estado,
        "estado_sync": "sincronizado",
        "creado_en": v.fecha.isoformat(),
        "sincronizado_en": v.sincronizado_en.isoformat(),
        "anulada_en": v.anulada_en.isoformat() if v.anulada_en else None,
        "anulada_por": str(v.anulada_por) if v.anulada_por else None,
        "anulada_por_nombre": v.anulada_por_nombre,
    }
    return sanitizar_venta_por_rol(cruda, rol)


async def _construir_sesion_config(
    db: AsyncSession,
    empresa: Empresa,
    usuario: Usuario,
) -> dict:
    sedes = list(
        (
            await db.execute(
                select(Sucursal).where(Sucursal.empresa_id == empresa.id, Sucursal.activa.is_(True))
            )
        )
        .scalars()
        .all()
    )
    usuarios = list(
        (
            await db.execute(
                select(Usuario).where(Usuario.empresa_id == empresa.id, Usuario.activo.is_(True))
            )
        )
        .scalars()
        .all()
    )
    tasas = await obtener_tasas_activas_empresa(db, empresa.id)
    ahora = datetime.now(timezone.utc).isoformat()

    usuarios_pos = []
    for u in usuarios:
        pin_sal, pin_hash = split_pin_turno(u.pin_turno_hash)
        usuarios_pos.append(
            {
                "id": str(u.id),
                "nombre": u.nombre,
                "email": u.email,
                "rol": u.rol,
                "sucursal_id": str(u.sucursal_id) if u.sucursal_id else None,
                "pin_sal": pin_sal,
                "pin_hash": pin_hash,
            }
        )

    sucursal_activa = (
        str(usuario.sucursal_id)
        if usuario.rol == "cajero" and usuario.sucursal_id
        else (str(sedes[0].id) if sedes else "")
    )

    return {
        "id": "actual",
        "empresa": {
            "id": str(empresa.id),
            "nombre": empresa.nombre,
            "rif_cedula": empresa.rif_cedula,
            "moneda_base": empresa.moneda_base,
            "color_primario": empresa.color_primario,
            "logo_url": empresa.logo_url,
            "email_reportes": empresa.email_reportes or "",
            "plan": empresa.plan,
            "estado_suscripcion": empresa.estado_suscripcion,
            "fecha_vencimiento": empresa.fecha_vencimiento.isoformat(),
            "onboarding_completado": empresa.onboarding_completado,
            "max_sucursales": empresa.max_sucursales,
        },
        "usuario": {
            "id": str(usuario.id),
            "nombre": usuario.nombre,
            "email": usuario.email,
            "rol": usuario.rol,
            "sucursal_id": str(usuario.sucursal_id) if usuario.sucursal_id else None,
        },
        "usuarios": usuarios_pos,
        "sucursal_activa_id": sucursal_activa,
        "sucursales": [
            {"id": str(s.id), "nombre": s.nombre, "activa": s.activa} for s in sedes
        ],
        "tasas": tasas,
        "modo_offline_simulado": False,
        "ultima_sync": ahora,
        "creado_en": empresa.created_at.isoformat(),
    }


async def _cargar_catalogo_empresa(
    db: AsyncSession,
    empresa_id: uuid.UUID,
    rol: str,
    desde: datetime | None = None,
) -> list[dict]:
    stmt = select(Producto).where(Producto.empresa_id == empresa_id)
    if desde is not None:
        stmt = stmt.where(Producto.updated_at > desde)
    productos = list((await db.execute(stmt)).scalars().all())
    if not productos:
        return []

    prod_ids = [p.id for p in productos]
    inv_rows = list(
        (
            await db.execute(
                select(InventarioSucursal).where(
                    InventarioSucursal.empresa_id == empresa_id,
                    InventarioSucursal.producto_id.in_(prod_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    inv_por_prod: dict[uuid.UUID, dict[str, dict]] = {}
    for row in inv_rows:
        inv_por_prod.setdefault(row.producto_id, {})[str(row.sucursal_id)] = {
            "stock": float(row.stock_actual),
            "stock_minimo": float(row.stock_minimo),
        }

    return [
        serializar_producto_dexie(p, inv_por_prod.get(p.id, {}), rol) for p in productos
    ]


async def generar_bootstrap(db: AsyncSession, empresa: Empresa, usuario: Usuario) -> dict:
    sesion_config = await _construir_sesion_config(db, empresa, usuario)
    catalogo = await _cargar_catalogo_empresa(db, empresa.id, usuario.rol)

    hace_30d = datetime.now(timezone.utc) - timedelta(days=30)
    stmt_ventas = select(Venta).where(
        Venta.empresa_id == empresa.id, Venta.fecha >= hace_30d
    )
    if usuario.rol != "admin" and usuario.sucursal_id:
        stmt_ventas = stmt_ventas.where(Venta.sucursal_id == usuario.sucursal_id)
    stmt_ventas = stmt_ventas.order_by(Venta.fecha.desc())
    ventas = list((await db.execute(stmt_ventas)).scalars().all())

    return {
        "sesion_config": sesion_config,
        "catalogo_local": catalogo,
        "cola_ventas_30d": [serializar_venta_dexie(v, usuario.rol) for v in ventas],
    }


async def generar_delta(
    db: AsyncSession,
    empresa: Empresa,
    usuario: Usuario,
    desde: datetime | None,
) -> dict:
    sesion_config = await _construir_sesion_config(db, empresa, usuario)
    catalogo = await _cargar_catalogo_empresa(db, empresa.id, usuario.rol, desde=desde)

    inv_stmt = select(InventarioSucursal).where(InventarioSucursal.empresa_id == empresa.id)
    if desde is not None:
        inv_stmt = inv_stmt.where(InventarioSucursal.updated_at > desde)
    inv_rows = list((await db.execute(inv_stmt)).scalars().all())
    inventario_actualizado = [
        {
            "producto_id": str(r.producto_id),
            "sucursal_id": str(r.sucursal_id),
            "stock": float(r.stock_actual),
            "stock_minimo": float(r.stock_minimo),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in inv_rows
    ]

    return {
        "servidor_en": datetime.now(timezone.utc).isoformat(),
        "sesion_config": sesion_config,
        "productos": catalogo,
        "inventario": inventario_actualizado,
    }


async def _ajustar_stock_fila(
    db: AsyncSession,
    empresa_id: uuid.UUID,
    sucursal_id: uuid.UUID,
    producto_id: uuid.UUID,
    delta: Decimal,
) -> None:
    stmt = select(InventarioSucursal).where(
        InventarioSucursal.empresa_id == empresa_id,
        InventarioSucursal.sucursal_id == sucursal_id,
        InventarioSucursal.producto_id == producto_id,
    )
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    fila = (await db.execute(stmt)).scalar_one_or_none()
    if fila is None:
        fila = InventarioSucursal(
            empresa_id=empresa_id,
            sucursal_id=sucursal_id,
            producto_id=producto_id,
            stock_actual=Decimal("0.000"),
            stock_minimo=Decimal("0.000"),
        )
        db.add(fila)
        await db.flush()

    fila.stock_actual = Decimal(str(fila.stock_actual)) + delta
    fila.updated_at = datetime.now(timezone.utc)


async def sincronizar_ventas(
    db: AsyncSession,
    empresa: Empresa,
    usuario: Usuario,
    ventas_in: list[VentaSyncItem],
) -> dict:
    aceptadas: list[str] = []
    duplicadas: list[str] = []
    errores: list[dict] = []

    sedes_validas = {
        s.id
        for s in (
            await db.execute(select(Sucursal).where(Sucursal.empresa_id == empresa.id))
        )
        .scalars()
        .all()
    }
    ahora = datetime.now(timezone.utc)

    for v in ventas_in:
        venta_id_str = str(v.id)
        try:
            if v.sucursal_id not in sedes_validas:
                errores.append({"id": venta_id_str, "motivo": "Sucursal no pertenece a esta empresa."})
                continue

            if usuario.rol == "cajero" and usuario.sucursal_id and v.sucursal_id != usuario.sucursal_id:
                errores.append({"id": venta_id_str, "motivo": "Un cajero solo puede sincronizar ventas de su sede."})
                continue

            existente = (await db.execute(select(Venta).where(Venta.id == v.id))).scalar_one_or_none()

            if existente is not None:
                if existente.empresa_id != empresa.id:
                    errores.append({"id": venta_id_str, "motivo": "UUID pertenece a otro comercio."})
                    continue

                if existente.estado == "completada" and v.estado == "anulada":
                    existente.estado = "anulada"
                    existente.anulada_en = v.anulada_en or ahora
                    existente.anulada_por = v.anulada_por or usuario.id
                    existente.anulada_por_nombre = v.anulada_por_nombre or usuario.nombre
                    for item in existente.items or []:
                        if item.get("tipo_producto") == "servicio":
                            continue
                        try:
                            prod_uuid = uuid.UUID(str(item["producto_id"]))
                            qty = Decimal(str(item.get("cantidad", 0)))
                        except Exception:
                            continue
                        if qty > 0:
                            await _ajustar_stock_fila(db, empresa.id, existente.sucursal_id, prod_uuid, qty)
                    aceptadas.append(venta_id_str)
                else:
                    duplicadas.append(venta_id_str)
                continue

            nueva = Venta(
                id=v.id,
                empresa_id=empresa.id,
                sucursal_id=v.sucursal_id,
                usuario_id=v.usuario_id or usuario.id,
                cajero_nombre_snapshot=v.cajero_nombre_snapshot,
                cliente_nombre=v.cliente_nombre or "Consumidor Final",
                cliente_doc=v.cliente_doc or "",
                dispositivo_id=v.dispositivo_id or uuid.uuid4(),
                dispositivo_etiqueta=v.dispositivo_etiqueta or "Caja local",
                tasa_cambio_id=v.tasa_cambio_id,
                fecha=v.fecha,
                tasa_aplicada=v.tasa_aplicada,
                costo_total_usd=v.costo_total_usd,
                total_usd=v.total_usd,
                total_bs=v.total_bs,
                items=v.items,
                pagos=v.pagos,
                estado=v.estado,
                sincronizado_en=ahora,
                anulada_en=v.anulada_en if v.estado == "anulada" else None,
                anulada_por=v.anulada_por if v.estado == "anulada" else None,
                anulada_por_nombre=v.anulada_por_nombre if v.estado == "anulada" else None,
            )
            db.add(nueva)
            await db.flush()

            if v.estado == "completada":
                for item in v.items:
                    if item.get("tipo_producto") == "servicio":
                        continue
                    try:
                        prod_uuid = uuid.UUID(str(item["producto_id"]))
                        qty = Decimal(str(item.get("cantidad", 0)))
                    except Exception:
                        continue
                    if qty > 0:
                        await _ajustar_stock_fila(db, empresa.id, v.sucursal_id, prod_uuid, -qty)

            aceptadas.append(venta_id_str)
        except Exception as exc:
            errores.append({"id": venta_id_str, "motivo": str(exc)})

    await db.commit()
    return {"aceptadas": aceptadas, "duplicadas": duplicadas, "errores": errores}
