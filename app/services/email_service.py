import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.config import get_settings

logger = logging.getLogger("pos.email")


async def send_email(to_email: str, subject: str, html: str, text: str) -> bool:
    settings = get_settings()
    if not to_email:
        return False

    provider = settings.MAIL_PROVIDER.lower().strip()

    if provider == "resend" and settings.RESEND_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
                    json={
                        "from": settings.MAIL_FROM,
                        "to": [to_email],
                        "subject": subject,
                        "html": html,
                        "text": text,
                    },
                )
                return res.status_code in (200, 201)
        except Exception as exc:
            logger.warning("Fallo envio Resend: %s", exc)
            return False

    if provider == "smtp" and settings.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = settings.MAIL_FROM
            msg["To"] = to_email
            msg.set_content(text)
            msg.add_alternative(html, subtype="html")
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
                smtp.starttls()
                if settings.SMTP_USER and settings.SMTP_PASSWORD:
                    smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                smtp.send_message(msg)
            return True
        except Exception as exc:
            logger.warning("Fallo envio SMTP: %s", exc)
            return False

    # Modo desarrollo/log: registra el correo sin bloquear la operacion.
    logger.info("[MAIL:%s] To=%s | Subject=%s\n%s", provider, to_email, subject, text)
    return True


async def notify_new_tenant_signup(
    empresa_nombre: str,
    dueno_nombre: str,
    dueno_email: str,
    fecha_vencimiento: str,
) -> bool:
    settings = get_settings()
    subject = f"[POS SaaS] Nuevo comercio registrado: {empresa_nombre}"
    panel_url = f"{settings.FRONTEND_URL.rstrip('/')}/admin"
    text = (
        f"Se registro un nuevo comercio en prueba gratis ({settings.TRIAL_DIAS_DEFAULT} dias).\n"
        f"Comercio: {empresa_nombre}\n"
        f"Dueno: {dueno_nombre} ({dueno_email})\n"
        f"Corte trial: {fecha_vencimiento}\n"
        f"Panel Superadmin: {panel_url}\n"
    )
    html = (
        f"<h2>Nuevo comercio registrado</h2>"
        f"<p><strong>Comercio:</strong> {empresa_nombre}</p>"
        f"<p><strong>Dueno:</strong> {dueno_nombre} ({dueno_email})</p>"
        f"<p><strong>Vencimiento trial:</strong> {fecha_vencimiento}</p>"
        f"<p><a href='{panel_url}'>Abrir panel Superadmin</a></p>"
    )
    return await send_email(settings.SUPERADMIN_EMAIL, subject, html, text)
