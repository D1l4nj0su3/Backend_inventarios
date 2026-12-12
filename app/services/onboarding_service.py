import base64
import io
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException, UploadFile, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.security import hash_pin_turno
from app.models.empresa import Empresa
from app.models.usuario import Sucursal, Usuario
from app.schemas import OnboardingCompletarRequest
from app.services.auth_service import serializar_empresa, serializar_usuario

MAX_BYTES_WEBP = 150 * 1024


async def guardar_imagen_webp(
    archivo: UploadFile,
    subcarpeta: str,
    max_ancho: int = 480,
) -> str:
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Archivo de imagen vacio.")

    try:
        img = Image.open(io.BytesIO(contenido))
        img = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no es una imagen valida.",
        ) from exc

    if img.width > max_ancho:
        ratio = max_ancho / img.width
        img = img.resize((max_ancho, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)

    calidad = 82
    salida = io.BytesIO()
    while calidad >= 40:
        salida = io.BytesIO()
        img.save(salida, format="WEBP", quality=calidad, method=4)
        if salida.tell() <= MAX_BYTES_WEBP:
            break
        calidad -= 10

    datos_webp = salida.getvalue()
    settings = get_settings()

    if settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY:
        bucket = settings.SUPABASE_STORAGE_BUCKET.strip() or "pos-media"
        objeto = f"{subcarpeta}/{uuid.uuid4().hex}.webp"
        base_url = settings.SUPABASE_URL.rstrip("/")
        upload_url = f"{base_url}/storage/v1/object/{bucket}/{objeto}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(
                upload_url,
                headers={
                    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
                    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
                    "Content-Type": "image/webp",
                    "x-upsert": "true",
                },
                content=datos_webp,
            )
            if res.status_code not in (200, 201):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="No se pudo subir la imagen a Supabase Storage.",
                )
        return f"{base_url}/storage/v1/object/public/{bucket}/{objeto}"

    # Sin disco efimero en Render: devuelve DataURL WebP comprimido (<=150KB) compatible con DB e IndexedDB.
    b64 = base64.b64encode(datos_webp).decode("ascii")
    return f"data:image/webp;base64,{b64}"


async def completar_onboarding(
    db: AsyncSession,
    empresa: Empresa,
    admin: Usuario,
    body: OnboardingCompletarRequest,
) -> dict:
    if len(body.sedes) > empresa.max_sucursales:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tu plan permite maximo {empresa.max_sucursales} sucursal(es).",
        )

    rif_limpio = body.rif_cedula.strip().upper()
    rif_ocupado = await db.execute(
        select(Empresa).where(Empresa.rif_cedula == rif_limpio, Empresa.id != empresa.id)
    )
    if rif_ocupado.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "RIF_DUPLICADO", "message": "Ese RIF/Cedula ya esta registrado en otro comercio."},
        )

    empresa.nombre = body.nombre.strip()
    empresa.rif_cedula = rif_limpio
    empresa.email_reportes = str(body.email_reportes or admin.email).strip().lower()
    empresa.color_primario = body.color_primario
    if body.logo_url is not None:
        empresa.logo_url = body.logo_url
    empresa.onboarding_completado = True
    empresa.updated_at = datetime.now(timezone.utc)

    existentes = list(
        (await db.execute(select(Sucursal).where(Sucursal.empresa_id == empresa.id))).scalars().all()
    )
    por_id = {s.id: s for s in existentes}
    sedes_finales: list[Sucursal] = []
    usadas_ids: set[uuid.UUID] = set()

    for idx, sede_in in enumerate(body.sedes):
        nombre_sede = sede_in.nombre.strip()
        sede_obj = None
        if sede_in.id and sede_in.id in por_id:
            sede_obj = por_id[sede_in.id]
            sede_obj.nombre = nombre_sede
            sede_obj.activa = True
        elif idx < len(existentes) and existentes[idx].id not in usadas_ids:
            sede_obj = existentes[idx]
            sede_obj.nombre = nombre_sede
            sede_obj.activa = True
        else:
            sede_obj = Sucursal(empresa_id=empresa.id, nombre=nombre_sede, activa=True)
            db.add(sede_obj)
            await db.flush()
        usadas_ids.add(sede_obj.id)
        sedes_finales.append(sede_obj)

    for s in existentes:
        if s.id not in usadas_ids:
            s.activa = False

    admin.pin_turno_hash = hash_pin_turno(body.pin_admin)

    sede_por_nombre = {s.nombre.lower(): s for s in sedes_finales}
    for cajero_in in body.cajeros:
        email_cajero = (
            str(cajero_in.email).strip().lower()
            if cajero_in.email
            else f"cajero.{uuid.uuid4().hex[:8]}@local.pos"
        )
        existe_email = (
            await db.execute(select(Usuario).where(Usuario.email == email_cajero))
        ).scalar_one_or_none()
        if existe_email:
            continue
        sede_asignada = (
            sede_por_nombre.get((cajero_in.sucursal_nombre or "").strip().lower())
            or sedes_finales[0]
        )
        db.add(
            Usuario(
                empresa_id=empresa.id,
                sucursal_id=sede_asignada.id,
                nombre=cajero_in.nombre.strip(),
                email=email_cajero,
                username=f"caj_{uuid.uuid4().hex[:8]}",
                password_hash=None,
                pin_turno_hash=hash_pin_turno(cajero_in.pin),
                rol="cajero",
                activo=True,
            )
        )

    await db.commit()
    await db.refresh(empresa)
    return {
        "ok": True,
        "empresa": serializar_empresa(empresa, sedes_finales),
        "usuario": serializar_usuario(admin),
    }
