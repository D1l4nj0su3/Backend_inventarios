import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext, get_active_tenant, require_active_admin_tenant
from app.database import get_db
from app.models.producto import InventarioSucursal, Producto
from app.models.usuario import Sucursal
from app.schemas import ProductoUpsertRequest, ReponerStockRequest
from app.services.onboarding_service import guardar_imagen_webp
from app.services.sync_service import _cargar_catalogo_empresa, serializar_producto_dexie
from app.services.tasas_service import obtener_tasas_activas_empresa

router = APIRouter(prefix="/api/v1/productos", tags=["productos"])
MAX_HISTORIAL_COSTOS = 30


def _entrada_costo(
    moneda_factura: str,
    costo_usd: float,
    costo_bs: float,
    tasa_tipo: str,
    tasa_valor: float,
    motivo: str,
    cantidad: float | None = None,
) -> dict:
    return {
        "fecha": datetime.now(timezone.utc).isoformat(),
        "motivo": motivo,
        "moneda_factura": "BS" if moneda_factura == "BS" else "USD",
        "costo_usd": round(costo_usd, 2),
        "costo_bs": round(costo_bs, 2),
        "tasa_compra_tipo": tasa_tipo if tasa_tipo in ("bcv", "ref", "manual") else "bcv",
        "tasa_compra_valor": round(tasa_valor, 4),
        "cantidad_comprada": round(cantidad, 3) if cantidad and cantidad > 0 else None,
    }


async def _cargar_inventario_producto(
    db: AsyncSession, empresa_id: uuid.UUID, producto_id: uuid.UUID
) -> dict[str, dict]:
    rows = list(
        (
            await db.execute(
                select(InventarioSucursal).where(
                    InventarioSucursal.empresa_id == empresa_id,
                    InventarioSucursal.producto_id == producto_id,
                )
            )
        )
        .scalars()
        .all()
    )
    return {
        str(r.sucursal_id): {"stock": float(r.stock_actual), "stock_minimo": float(r.stock_minimo)}
        for r in rows
    }


@router.get("")
async def get_productos(
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    productos = await _cargar_catalogo_empresa(db, ctx.empresa.id, ctx.usuario.rol)
    return {"productos": productos}


@router.post("", status_code=201)
async def post_producto(
    body: ProductoUpsertRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sku = body.sku.strip().upper()
    dup = (
        await db.execute(
            select(Producto).where(Producto.empresa_id == ctx.empresa.id, Producto.sku == sku)
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"El SKU {sku} ya existe."
        )

    historial = []
    if body.costo_usd and body.costo_usd > 0:
        tasa_val = float(body.tasa_compra_valor or 0)
        c_usd = float(body.costo_usd)
        c_bs = float(body.costo_bs) if body.costo_bs else round(c_usd * tasa_val, 2)
        historial.append(
            _entrada_costo(
                body.costo_moneda, c_usd, c_bs, body.tasa_compra_tipo or "bcv", tasa_val, "creacion"
            )
        )

    prod = Producto(
        id=body.id or uuid.uuid4(),
        empresa_id=ctx.empresa.id,
        sku=sku,
        nombre=body.nombre.strip(),
        categoria=body.categoria.strip() or "General",
        tipo_producto=body.tipo_producto,
        unidad_venta=body.unidad_venta.strip() or "und",
        moneda_precio=body.moneda_precio,
        referencia_tasa="bcv" if body.moneda_precio == "BS" else body.referencia_tasa,
        costo_usd=body.costo_usd,
        costo_bs=body.costo_bs,
        costo_moneda=body.costo_moneda,
        tasa_compra_tipo=body.tasa_compra_tipo,
        tasa_compra_valor=body.tasa_compra_valor,
        margen_objetivo_pct=body.margen_objetivo_pct,
        historial_costos=historial,
        precio_usd=None if body.moneda_precio == "BS" else body.precio_usd,
        precio_bs_fijo=body.precio_bs_fijo if body.moneda_precio == "BS" else None,
        imagen_url=body.imagen_url,
        activo=body.activo,
    )
    db.add(prod)
    await db.flush()

    sedes = list(
        (await db.execute(select(Sucursal).where(Sucursal.empresa_id == ctx.empresa.id))).scalars().all()
    )
    for sede in sedes:
        item_inv = body.inventario.get(str(sede.id))
        db.add(
            InventarioSucursal(
                empresa_id=ctx.empresa.id,
                sucursal_id=sede.id,
                producto_id=prod.id,
                stock_actual=item_inv.stock if item_inv else Decimal("0"),
                stock_minimo=item_inv.stock_minimo if item_inv else Decimal("0"),
            )
        )

    await db.commit()
    await db.refresh(prod)
    inv_map = await _cargar_inventario_producto(db, ctx.empresa.id, prod.id)
    return {"producto": serializar_producto_dexie(prod, inv_map, ctx.usuario.rol)}


@router.put("/{producto_id}")
async def put_producto(
    producto_id: uuid.UUID,
    body: ProductoUpsertRequest,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    prod = (
        await db.execute(
            select(Producto).where(Producto.id == producto_id, Producto.empresa_id == ctx.empresa.id)
        )
    ).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Producto no encontrado.")

    sku = body.sku.strip().upper()
    if sku != prod.sku:
        dup = (
            await db.execute(
                select(Producto).where(
                    Producto.empresa_id == ctx.empresa.id,
                    Producto.sku == sku,
                    Producto.id != producto_id,
                )
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"El SKU {sku} ya existe.")

    historial = list(prod.historial_costos or [])
    if body.costo_usd and body.costo_usd > 0 and body.costo_usd != prod.costo_usd:
        tasa_val = float(body.tasa_compra_valor or prod.tasa_compra_valor or 0)
        c_usd = float(body.costo_usd)
        c_bs = float(body.costo_bs) if body.costo_bs else round(c_usd * tasa_val, 2)
        historial = [
            _entrada_costo(
                body.costo_moneda, c_usd, c_bs, body.tasa_compra_tipo or "bcv", tasa_val, "edicion"
            ),
            *historial,
        ][:MAX_HISTORIAL_COSTOS]

    prod.sku = sku
    prod.nombre = body.nombre.strip()
    prod.categoria = body.categoria.strip() or "General"
    prod.tipo_producto = body.tipo_producto
    prod.unidad_venta = body.unidad_venta.strip() or "und"
    prod.moneda_precio = body.moneda_precio
    prod.referencia_tasa = "bcv" if body.moneda_precio == "BS" else body.referencia_tasa
    prod.costo_usd = body.costo_usd
    prod.costo_bs = body.costo_bs
    prod.costo_moneda = body.costo_moneda
    prod.tasa_compra_tipo = body.tasa_compra_tipo
    prod.tasa_compra_valor = body.tasa_compra_valor
    prod.margen_objetivo_pct = body.margen_objetivo_pct
    prod.historial_costos = historial
    prod.precio_usd = None if body.moneda_precio == "BS" else body.precio_usd
    prod.precio_bs_fijo = body.precio_bs_fijo if body.moneda_precio == "BS" else None
    if body.imagen_url is not None:
        prod.imagen_url = body.imagen_url
    prod.activo = body.activo
    prod.updated_at = datetime.now(timezone.utc)

    for sede_str, item_inv in body.inventario.items():
        try:
            sede_uuid = uuid.UUID(sede_str)
        except ValueError:
            continue
        inv_row = (
            await db.execute(
                select(InventarioSucursal).where(
                    InventarioSucursal.empresa_id == ctx.empresa.id,
                    InventarioSucursal.sucursal_id == sede_uuid,
                    InventarioSucursal.producto_id == prod.id,
                )
            )
        ).scalar_one_or_none()
        if inv_row:
            inv_row.stock_actual = item_inv.stock
            inv_row.stock_minimo = item_inv.stock_minimo
            inv_row.updated_at = datetime.now(timezone.utc)
        else:
            db.add(
                InventarioSucursal(
                    empresa_id=ctx.empresa.id,
                    sucursal_id=sede_uuid,
                    producto_id=prod.id,
                    stock_actual=item_inv.stock,
                    stock_minimo=item_inv.stock_minimo,
                )
            )

    await db.commit()
    await db.refresh(prod)
    inv_map = await _cargar_inventario_producto(db, ctx.empresa.id, prod.id)
    return {"producto": serializar_producto_dexie(prod, inv_map, ctx.usuario.rol)}


@router.post("/{producto_id}/reponer")
async def post_reponer_stock(
    producto_id: uuid.UUID,
    body: ReponerStockRequest,
    ctx: Annotated[TenantContext, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if body.delta == 0:
        raise HTTPException(status_code=400, detail="El ajuste de stock debe ser distinto de cero.")

    if ctx.usuario.rol != "admin" and ctx.usuario.sucursal_id != body.sucursal_id:
        raise HTTPException(status_code=403, detail="Un cajero solo puede reponer stock en su sede.")

    prod = (
        await db.execute(
            select(Producto).where(Producto.id == producto_id, Producto.empresa_id == ctx.empresa.id)
        )
    ).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=404, detail="Producto no encontrado.")
    if prod.tipo_producto == "servicio":
        raise HTTPException(status_code=400, detail="Los servicios no manejan stock.")

    sede = (
        await db.execute(
            select(Sucursal).where(Sucursal.id == body.sucursal_id, Sucursal.empresa_id == ctx.empresa.id)
        )
    ).scalar_one_or_none()
    if not sede:
        raise HTTPException(status_code=404, detail="Sucursal no encontrada.")

    inv_row = (
        await db.execute(
            select(InventarioSucursal).where(
                InventarioSucursal.empresa_id == ctx.empresa.id,
                InventarioSucursal.sucursal_id == body.sucursal_id,
                InventarioSucursal.producto_id == prod.id,
            )
        )
    ).scalar_one_or_none()
    if not inv_row:
        inv_row = InventarioSucursal(
            empresa_id=ctx.empresa.id,
            sucursal_id=body.sucursal_id,
            producto_id=prod.id,
            stock_actual=Decimal("0"),
            stock_minimo=Decimal("0"),
        )
        db.add(inv_row)
        await db.flush()

    nuevo_stock = Decimal(str(inv_row.stock_actual)) + body.delta
    if nuevo_stock < 0:
        raise HTTPException(status_code=400, detail="El ajuste deja el stock en negativo.")
    inv_row.stock_actual = nuevo_stock
    inv_row.updated_at = datetime.now(timezone.utc)

    if ctx.usuario.rol == "admin" and body.costo_ingresado and body.costo_ingresado > 0:
        tasas = await obtener_tasas_activas_empresa(db, ctx.empresa.id)
        tasa_bcv = float(tasas["global"]["valor"])
        tasa_ref = float(tasas["paralela"]["valor"])
        tasa_compra = (
            tasa_bcv
            if body.tasa_compra_tipo == "bcv"
            else (tasa_ref if body.tasa_compra_tipo == "ref" else float(body.tasa_compra_valor or tasa_bcv))
        )
        moneda = body.moneda_factura or "USD"
        ingresado = float(body.costo_ingresado)
        if tasa_compra > 0:
            costo_bs = round(ingresado, 2) if moneda == "BS" else round(ingresado * tasa_compra, 2)
            costo_usd = round(ingresado, 2) if moneda == "USD" else round(ingresado / tasa_compra, 2)
            entrada = _entrada_costo(
                moneda, costo_usd, costo_bs, body.tasa_compra_tipo, tasa_compra, "reposicion", float(body.delta)
            )
            prod.historial_costos = [entrada, *(prod.historial_costos or [])][:MAX_HISTORIAL_COSTOS]
            if body.actualizar_costo:
                prod.costo_usd = Decimal(str(costo_usd))
                prod.costo_bs = Decimal(str(costo_bs))
                prod.costo_moneda = moneda
                prod.tasa_compra_tipo = body.tasa_compra_tipo
                prod.tasa_compra_valor = Decimal(str(round(tasa_compra, 4)))
                if body.recalcular_precio and prod.moneda_precio != "BS" and prod.margen_objetivo_pct is not None:
                    nuevo_p = round(costo_usd * (1 + float(prod.margen_objetivo_pct) / 100), 2)
                    prod.precio_usd = Decimal(str(nuevo_p))

    prod.updated_at = datetime.now(timezone.utc)
    await db.commit()
    inv_map = await _cargar_inventario_producto(db, ctx.empresa.id, prod.id)
    return {
        "producto": serializar_producto_dexie(prod, inv_map, ctx.usuario.rol),
        "stock_actual": float(inv_row.stock_actual),
    }


@router.post("/{producto_id}/imagen")
async def post_imagen_producto(
    producto_id: uuid.UUID,
    ctx: Annotated[TenantContext, Depends(require_active_admin_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
    archivo: UploadFile = File(...),
):
    prod = (
        await db.execute(
            select(Producto).where(Producto.id == producto_id, Producto.empresa_id == ctx.empresa.id)
        )
    ).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=404, detail="Producto no encontrado.")

    url = await guardar_imagen_webp(archivo, f"productos/{ctx.empresa.id}", max_ancho=480)
    prod.imagen_url = url
    prod.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {"imagen_url": url}
