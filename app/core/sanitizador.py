from typing import Any

CAMPOS_COSTO_PRODUCTO = {
    "costo_usd",
    "costo_bs",
    "costo_moneda",
    "tasa_compra_tipo",
    "tasa_compra_valor",
    "margen_objetivo_pct",
    "historial_costos",
}


def sanitizar_producto_por_rol(producto: dict[str, Any], rol: str) -> dict[str, Any]:
    if rol == "admin":
        return dict(producto)
    return {k: v for k, v in producto.items() if k not in CAMPOS_COSTO_PRODUCTO}


def sanitizar_venta_por_rol(venta: dict[str, Any], rol: str) -> dict[str, Any]:
    if rol == "admin":
        return dict(venta)
    limpia = {k: v for k, v in venta.items() if k != "costo_total_usd"}
    items = venta.get("items") or []
    limpia["items"] = [
        {k: v for k, v in item.items() if k != "costo_unit_usd_snapshot"}
        for item in items
    ]
    return limpia
