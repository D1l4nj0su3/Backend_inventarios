from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.empresa import Empresa
from app.services.email_service import send_email


def hoy_local() -> date:
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.TIMEZONE)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).date()


def _requiere_aviso(
    empresa: Empresa,
    dias: int,
    hoy: date,
    dias_antes: int,
    cada_dias_mora: int,
) -> bool:
    if empresa.ultimo_recordatorio_enviado_en is not None:
        enviado = empresa.ultimo_recordatorio_enviado_en
        if enviado.tzinfo is None:
            enviado = enviado.replace(tzinfo=timezone.utc)
        if enviado.date() >= hoy:
            return False

    if dias == dias_antes or dias == 0:
        return True
    if dias < 0:
        if empresa.ultimo_recordatorio_enviado_en is None:
            return True
        dias_desde_ultimo = (hoy - empresa.ultimo_recordatorio_enviado_en.date()).days
        return dias_desde_ultimo >= max(1, cada_dias_mora)
    return False


async def ejecutar_recordatorios_diarios(
    db: AsyncSession,
    hoy: date | None = None,
    forzar_envio: bool = False,
) -> dict:
    settings = get_settings()
    fecha_hoy = hoy or hoy_local()
    ahora = datetime.now(timezone.utc)

    result = await db.execute(
        select(Empresa).where(
            Empresa.activa.is_(True),
            Empresa.estado_suscripcion != "suspendida",
        )
    )
    empresas = list(result.scalars().all())

    vencidas: list[tuple[Empresa, int]] = []
    vencen_hoy: list[Empresa] = []
    por_vencer: list[tuple[Empresa, int]] = []
    incluidas: list[Empresa] = []

    for emp in empresas:
        dias = (emp.fecha_vencimiento - fecha_hoy).days

        if dias < 0:
            emp.estado_suscripcion = "vencida"
            if forzar_envio or _requiere_aviso(
                emp, dias, fecha_hoy, settings.RECORDATORIO_DIAS_ANTES, settings.MORA_RECORDATORIO_CADA_DIAS
            ):
                vencidas.append((emp, abs(dias)))
                incluidas.append(emp)
        elif dias == 0:
            emp.estado_suscripcion = "por_vencer"
            if forzar_envio or _requiere_aviso(
                emp, dias, fecha_hoy, settings.RECORDATORIO_DIAS_ANTES, settings.MORA_RECORDATORIO_CADA_DIAS
            ):
                vencen_hoy.append(emp)
                incluidas.append(emp)
        elif 0 < dias <= settings.RECORDATORIO_DIAS_ANTES:
            emp.estado_suscripcion = "por_vencer"
            if forzar_envio or _requiere_aviso(
                emp, dias, fecha_hoy, settings.RECORDATORIO_DIAS_ANTES, settings.MORA_RECORDATORIO_CADA_DIAS
            ):
                por_vencer.append((emp, dias))
                incluidas.append(emp)

    correo_enviado = False
    asunto = ""

    if incluidas:
        asunto = (
            f"[POS SaaS] Cobros del dia: {len(vencidas)} vencidas, "
            f"{len(vencen_hoy)} vencen hoy, {len(por_vencer)} por vencer"
        )
        panel_url = f"{settings.FRONTEND_URL.rstrip('/')}/admin"

        def fila_texto(emp: Empresa, nota_dias: str) -> str:
            return (
                f"- {emp.nombre} | RIF: {emp.rif_cedula} | Plan: {emp.plan} | "
                f"Mensualidad: ${emp.precio_mensual_usd} | Corte: {emp.fecha_vencimiento} ({nota_dias})"
            )

        lineas = [f"Resumen de cobros ({fecha_hoy.isoformat()}):", ""]
        if vencidas:
            lineas.append("VENCIDAS (EN MORA):")
            lineas.extend(fila_texto(e, f"{mora} dia(s) de mora") for e, mora in vencidas)
            lineas.append("")
        if vencen_hoy:
            lineas.append("VENCEN HOY:")
            lineas.extend(fila_texto(e, "vence hoy") for e in vencen_hoy)
            lineas.append("")
        if por_vencer:
            lineas.append("POR VENCER:")
            lineas.extend(fila_texto(e, f"faltan {d} dia(s)") for e, d in por_vencer)
            lineas.append("")
        lineas.append(f"Panel Superadmin: {panel_url}")

        texto = "\n".join(lineas)
        html_filas = "".join(
            f"<tr><td>{e.nombre}</td><td>{e.rif_cedula}</td><td>{e.plan}</td>"
            f"<td>${e.precio_mensual_usd}</td><td>{e.fecha_vencimiento}</td><td>{estado}</td></tr>"
            for e, estado in (
                [(e, f"Mora {d}d") for e, d in vencidas]
                + [(e, "Vence hoy") for e in vencen_hoy]
                + [(e, f"Faltan {d}d") for e, d in por_vencer]
            )
        )
        html = (
            f"<h2>{asunto}</h2>"
            f"<table border='1' cellpadding='6' cellspacing='0'>"
            f"<thead><tr><th>Comercio</th><th>RIF</th><th>Plan</th><th>USD</th><th>Corte</th><th>Estado</th></tr></thead>"
            f"<tbody>{html_filas}</tbody></table>"
            f"<p><a href='{panel_url}'>Ir al Panel Superadmin</a></p>"
        )

        correo_enviado = await send_email(settings.SUPERADMIN_EMAIL, asunto, html, texto)
        if correo_enviado:
            for emp in incluidas:
                emp.ultimo_recordatorio_enviado_en = ahora

    await db.commit()
    return {
        "fecha": fecha_hoy.isoformat(),
        "vencidas": len(vencidas),
        "vencen_hoy": len(vencen_hoy),
        "por_vencer": len(por_vencer),
        "total_alertas": len(incluidas),
        "correo_enviado": correo_enviado,
        "asunto": asunto,
    }
