import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.security import (
    create_token_pair,
    decode_token,
    hash_password,
    hash_pin_turno,
    verify_password,
)
from app.models.empresa import Empresa
from app.models.usuario import Sucursal, Usuario
from app.schemas import GoogleAuthRequest, LoginRequest, RegistroRequest
from app.services.billing_job import hoy_local
from app.services.email_service import notify_new_tenant_signup


def serializar_usuario(u: Usuario) -> dict:
    # password_hash jamas se serializa.
    return {
        "id": str(u.id),
        "empresa_id": str(u.empresa_id) if u.empresa_id else None,
        "sucursal_id": str(u.sucursal_id) if u.sucursal_id else None,
        "nombre": u.nombre,
        "email": u.email,
        "username": u.username,
        "rol": u.rol,
        "activo": u.activo,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


def serializar_empresa(e: Empresa, sedes: list[Sucursal] | None = None) -> dict:
    datos = {
        "id": str(e.id),
        "nombre": e.nombre,
        "rif_cedula": e.rif_cedula,
        "moneda_base": e.moneda_base,
        "color_primario": e.color_primario,
        "logo_url": e.logo_url,
        "max_sucursales": e.max_sucursales,
        "email_reportes": e.email_reportes or "",
        "plan": e.plan,
        "precio_mensual_usd": float(e.precio_mensual_usd or 0),
        "estado_suscripcion": e.estado_suscripcion,
        "fecha_vencimiento": e.fecha_vencimiento.isoformat(),
        "onboarding_completado": e.onboarding_completado,
        "notas_admin": e.notas_admin or "",
        "activa": e.activa,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }
    if sedes is not None:
        datos["sedes"] = [s.nombre for s in sedes if s.activa]
        datos["sucursales"] = [
            {"id": str(s.id), "nombre": s.nombre, "activa": s.activa} for s in sedes
        ]
    return datos


async def _generar_username_unico(db: AsyncSession, email: str) -> str:
    base = re.sub(r"[^a-z0-9_]", "", email.split("@")[0].lower()) or "usuario"
    candidato = base[:80]
    res = await db.execute(select(Usuario).where(Usuario.username == candidato))
    if not res.scalar_one_or_none():
        return candidato
    return f"{base[:65]}_{uuid.uuid4().hex[:6]}"


async def registrar_comercio(db: AsyncSession, body: RegistroRequest) -> dict:
    settings = get_settings()
    email = body.email.strip().lower()
    existe = await db.execute(select(Usuario).where(Usuario.email == email))
    if existe.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMAIL_DUPLICADO", "message": "Ya existe una cuenta registrada con ese correo."},
        )

    hoy = hoy_local()
    fecha_corte = hoy + timedelta(days=settings.TRIAL_DIAS_DEFAULT)
    rif_temporal = f"PEND-{uuid.uuid4().hex[:10].upper()}"

    empresa = Empresa(
        nombre=body.nombre_empresa.strip(),
        rif_cedula=rif_temporal,
        moneda_base="USD",
        color_primario="#047857",
        max_sucursales=2,
        email_reportes=email,
        plan="trial",
        precio_mensual_usd=Decimal("15.00"),
        estado_suscripcion="trial",
        fecha_vencimiento=fecha_corte,
        onboarding_completado=False,
        notas_admin=f"Prueba gratis de {settings.TRIAL_DIAS_DEFAULT} dias iniciada el {hoy.isoformat()}.",
        activa=True,
    )
    db.add(empresa)
    await db.flush()

    sede_inicial = Sucursal(empresa_id=empresa.id, nombre="Sede Principal", activa=True)
    db.add(sede_inicial)
    await db.flush()

    username = await _generar_username_unico(db, email)
    usuario = Usuario(
        empresa_id=empresa.id,
        sucursal_id=None,
        nombre=body.nombre_dueno.strip(),
        email=email,
        username=username,
        password_hash=hash_password(body.password),
        pin_turno_hash=hash_pin_turno("0000"),
        rol="admin",
        sesion_activa_id=uuid.uuid4(),
        ultimo_dispositivo_id=body.dispositivo_id,
        activo=True,
    )
    db.add(usuario)
    await db.commit()
    await db.refresh(empresa)
    await db.refresh(usuario)

    await notify_new_tenant_signup(
        empresa.nombre, usuario.nombre, usuario.email, empresa.fecha_vencimiento.isoformat()
    )

    tokens = create_token_pair(usuario)
    return {
        **tokens,
        "usuario": serializar_usuario(usuario),
        "empresa": serializar_empresa(empresa, [sede_inicial]),
    }


async def login_comercio(db: AsyncSession, body: LoginRequest) -> dict:
    identificador = body.email.strip().lower()
    res = await db.execute(
        select(Usuario).where(
            or_(Usuario.email == identificador, Usuario.username == identificador),
            Usuario.rol != "superadmin",
        )
    )
    usuario = res.scalar_one_or_none()
    if not usuario or not verify_password(body.password, usuario.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "CREDENCIALES_INVALIDAS", "message": "Correo o contrasena incorrectos."},
        )

    if not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "USUARIO_INACTIVO", "message": "Esta cuenta se encuentra desactivada."},
        )

    emp_res = await db.execute(select(Empresa).where(Empresa.id == usuario.empresa_id))
    empresa = emp_res.scalar_one_or_none()
    if not empresa or not empresa.activa or empresa.estado_suscripcion == "suspendida":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "SUSCRIPCION_SUSPENDIDA",
                "message": "El acceso de este comercio esta suspendido temporalmente por mensualidad. Tus datos siguen intactos.",
            },
        )

    usuario.sesion_activa_id = uuid.uuid4()
    if body.dispositivo_id:
        usuario.ultimo_dispositivo_id = body.dispositivo_id
    await db.commit()

    sedes = list(
        (await db.execute(select(Sucursal).where(Sucursal.empresa_id == empresa.id))).scalars().all()
    )
    tokens = create_token_pair(usuario)
    return {
        **tokens,
        "usuario": serializar_usuario(usuario),
        "empresa": serializar_empresa(empresa, sedes),
    }


async def login_superadmin_clave(db: AsyncSession, body: LoginRequest) -> dict:
    identificador = body.email.strip().lower()
    res = await db.execute(
        select(Usuario).where(
            or_(Usuario.email == identificador, Usuario.username == identificador),
            Usuario.rol == "superadmin",
            Usuario.empresa_id.is_(None),
        )
    )
    usuario = res.scalar_one_or_none()
    if not usuario or not usuario.activo or not verify_password(body.password, usuario.password_hash):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ACCESO_DENEGADO", "message": "Credenciales de administrador no validas."},
        )

    usuario.sesion_activa_id = uuid.uuid4()
    await db.commit()
    tokens = create_token_pair(usuario)
    return {**tokens, "usuario": serializar_usuario(usuario), "empresa": None}


def verify_google_id_token(token: str) -> dict:
    settings = get_settings()
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "GOOGLE_NO_CONFIGURADO", "message": "GOOGLE_CLIENT_ID no configurado en el servidor."},
        )
    try:
        info = google_id_token.verify_oauth2_token(
            token, google_requests.Request(), settings.GOOGLE_CLIENT_ID
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "GOOGLE_TOKEN_INVALIDO", "message": "Token de Google invalido o expirado."},
        ) from exc

    if not info.get("email_verified") or not info.get("email"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "EMAIL_NO_VERIFICADO", "message": "La cuenta de Google debe tener correo verificado."},
        )
    return info


async def login_google_comercio(db: AsyncSession, body: GoogleAuthRequest) -> dict:
    info = verify_google_id_token(body.id_token)
    email = info["email"].strip().lower()
    google_sub = info.get("sub")
    nombre = info.get("name") or email.split("@")[0]

    res = await db.execute(
        select(Usuario).where(or_(Usuario.google_sub == google_sub, Usuario.email == email))
    )
    usuario = res.scalar_one_or_none()
    if usuario:
        if usuario.rol == "superadmin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "ACCESO_DENEGADO", "message": "Usa la consola privada de Superadmin."},
            )
        if not usuario.activo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "USUARIO_INACTIVO", "message": "Cuenta desactivada."},
            )
        emp = (await db.execute(select(Empresa).where(Empresa.id == usuario.empresa_id))).scalar_one_or_none()
        if not emp or not emp.activa or emp.estado_suscripcion == "suspendida":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "SUSCRIPCION_SUSPENDIDA", "message": "Comercio suspendido."},
            )
        if google_sub and not usuario.google_sub:
            usuario.google_sub = google_sub
        usuario.sesion_activa_id = uuid.uuid4()
        if body.dispositivo_id:
            usuario.ultimo_dispositivo_id = body.dispositivo_id
        await db.commit()
        sedes = list((await db.execute(select(Sucursal).where(Sucursal.empresa_id == emp.id))).scalars().all())
        return {
            **create_token_pair(usuario),
            "usuario": serializar_usuario(usuario),
            "empresa": serializar_empresa(emp, sedes),
        }

    # Alta automatica con prueba gratis de 30 dias y redireccion a /onboarding.
    settings = get_settings()
    hoy = hoy_local()
    empresa = Empresa(
        nombre=f"Comercio de {nombre}",
        rif_cedula=f"PEND-{uuid.uuid4().hex[:10].upper()}",
        moneda_base="USD",
        color_primario="#047857",
        max_sucursales=2,
        email_reportes=email,
        plan="trial",
        precio_mensual_usd=Decimal("15.00"),
        estado_suscripcion="trial",
        fecha_vencimiento=hoy + timedelta(days=settings.TRIAL_DIAS_DEFAULT),
        onboarding_completado=False,
        activa=True,
    )
    db.add(empresa)
    await db.flush()
    sede = Sucursal(empresa_id=empresa.id, nombre="Sede Principal", activa=True)
    db.add(sede)
    await db.flush()

    usuario = Usuario(
        empresa_id=empresa.id,
        sucursal_id=None,
        nombre=nombre,
        email=email,
        username=await _generar_username_unico(db, email),
        google_sub=google_sub,
        password_hash=None,
        pin_turno_hash=hash_pin_turno("0000"),
        rol="admin",
        sesion_activa_id=uuid.uuid4(),
        ultimo_dispositivo_id=body.dispositivo_id,
        activo=True,
    )
    db.add(usuario)
    await db.commit()
    await notify_new_tenant_signup(
        empresa.nombre, usuario.nombre, usuario.email, empresa.fecha_vencimiento.isoformat()
    )
    return {
        **create_token_pair(usuario),
        "usuario": serializar_usuario(usuario),
        "empresa": serializar_empresa(empresa, [sede]),
    }


async def login_google_superadmin(db: AsyncSession, body: GoogleAuthRequest) -> dict:
    settings = get_settings()
    info = verify_google_id_token(body.id_token)
    email = info["email"].strip().lower()
    if email != settings.SUPERADMIN_EMAIL.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SUPERADMIN_NO_AUTORIZADO", "message": "Cuenta de Google no autorizada."},
        )

    res = await db.execute(
        select(Usuario).where(Usuario.email == email, Usuario.rol == "superadmin")
    )
    usuario = res.scalar_one_or_none()
    if not usuario or not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SUPERADMIN_NO_AUTORIZADO", "message": "Superadmin no registrado o inactivo."},
        )

    if info.get("sub") and not usuario.google_sub:
        usuario.google_sub = info["sub"]
    usuario.sesion_activa_id = uuid.uuid4()
    await db.commit()
    return {**create_token_pair(usuario), "usuario": serializar_usuario(usuario), "empresa": None}


async def refrescar_token(db: AsyncSession, refresh_token: str) -> dict:
    payload = decode_token(refresh_token, expected_type="refresh")
    user_id = uuid.UUID(payload["sub"])
    usuario = (await db.execute(select(Usuario).where(Usuario.id == user_id))).scalar_one_or_none()
    if not usuario or not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "USUARIO_INACTIVO", "message": "Cuenta inactiva."},
        )
    if not usuario.sesion_activa_id or str(usuario.sesion_activa_id) != str(payload.get("sid")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "SESION_REEMPLAZADA", "message": "La sesion fue reemplazada en otro equipo."},
        )
    return create_token_pair(usuario)


async def cerrar_sesion(db: AsyncSession, usuario: Usuario) -> None:
    usuario.sesion_activa_id = None
    await db.commit()
