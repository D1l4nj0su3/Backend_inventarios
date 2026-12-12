import csv
import io
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.venta import Venta


async def generar_csv_mensual(
    db: AsyncSession,
    empresa_id,
    rol: str,
    mes: str,
    sucursal_id=None,
) -> tuple[str, str]:
    try:
        anio, num_mes = map(int, mes.split("-"))
        inicio = datetime(anio, num_mes, 1, tzinfo=timezone.utc)
        if num_mes == 12:
            fin = datetime(anio + 1, 1, 1, tzinfo=timezone.utc)
        else:
            fin = datetime(anio, num_mes + 1, 1, tzinfo=timezone.utc)
    except Exception:
        hoy = datetime.now(timezone.utc)
        mes = hoy.strftime("%Y-%m")
        inicio = datetime(hoy.year, hoy.month, 1, tzinfo=timezone.utc)
        fin = (
            datetime(hoy.year + 1, 1, 1, tzinfo=timezone.utc)
            if hoy.month == 12
            else datetime(hoy.year, hoy.month + 1, 1, tzinfo=timezone.utc)
        )

    stmt = select(Venta).where(
        Venta.empresa_id == empresa_id,
        Venta.fecha >= inicio,
        Venta.fecha < fin,
    )
    if rol != "admin" and sucursal_id is not None:
        stmt = stmt.where(Venta.sucursal_id == sucursal_id)
    stmt = stmt.order_by(Venta.fecha.desc())

    ventas = list((await db.execute(stmt)).scalars().all())
    es_admin = rol == "admin"

    buf = io.StringIO()
    writer = csv.writer(buf)
    encabezados = [
        "Venta ID",
        "Fecha",
        "Sede ID",
        "Cajero",
        "Cliente",
        "Documento",
        "Estado",
        "Tasa Aplicada",
        "Total REF",
        "Total Bs",
    ]
    if es_admin:
        encabezados.extend(["Costo Total USD", "Ganancia Bruta USD"])
    writer.writerow(encabezados)

    for v in ventas:
        fila = [
            str(v.id),
            v.fecha.isoformat(),
            str(v.sucursal_id),
            v.cajero_nombre_snapshot,
            v.cliente_nombre,
            v.cliente_doc,
            v.estado,
            f"{float(v.tasa_aplicada):.2f}",
            f"{float(v.total_usd):.2f}",
            f"{float(v.total_bs):.2f}",
        ]
        if es_admin:
            ganancia = float(v.total_usd) - float(v.costo_total_usd)
            fila.extend([f"{float(v.costo_total_usd):.2f}", f"{ganancia:.2f}"])
        writer.writerow(fila)

    nombre = f"reporte-ventas-{mes}.csv"
    return nombre, buf.getvalue()
