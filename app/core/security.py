import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models.usuario import Usuario

password_hasher = PasswordHash.recommended()
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    return password_hasher.verify(password, hashed)


def hash_pin_turno(pin: str, sal: str | None = None) -> str:
    salt = sal or str(uuid.uuid4())
    digest = hashlib.sha256(f"{salt}:{pin}".encode("utf-8")).hexdigest()
    return f"{salt}:{digest}"


def split_pin_turno(pin_turno_hash: str | None) -> tuple[str, str]:
    if not pin_turno_hash or ":" not in pin_turno_hash:
        return "", ""
    sal, digest = pin_turno_hash.split(":", 1)
    return sal, digest


def verify_pin_turno(pin: str, pin_turno_hash: str | None) -> bool:
    sal, digest = split_pin_turno(pin_turno_hash)
    if not sal or not digest:
        return False
    expected = hashlib.sha256(f"{sal}:{pin}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected, digest)


def create_token(usuario: Usuario, token_type: str, expires_delta: timedelta) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(usuario.id),
        "rol": usuario.rol,
        "empresa_id": str(usuario.empresa_id) if usuario.empresa_id else None,
        "sucursal_id": str(usuario.sucursal_id) if usuario.sucursal_id else None,
        "sid": str(usuario.sesion_activa_id) if usuario.sesion_activa_id else None,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def create_token_pair(usuario: Usuario) -> dict[str, str]:
    settings = get_settings()
    return {
        "access_token": create_token(
            usuario, "access", timedelta(minutes=settings.JWT_ACCESS_MINUTOS)
        ),
        "refresh_token": create_token(
            usuario, "refresh", timedelta(days=settings.JWT_REFRESH_DIAS)
        ),
        "token_type": "bearer",
    }


def decode_token(token: str, expected_type: str = "access") -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_EXPIRADO", "message": "La sesion ha expirado."},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_INVALIDO", "message": "Token de autenticacion invalido."},
        ) from exc

    if payload.get("type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_INVALIDO", "message": "Tipo de token invalido."},
        )
    return payload


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Usuario:
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "NO_AUTENTICADO", "message": "Se requiere autenticacion."},
        )

    payload = decode_token(credentials.credentials, expected_type="access")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_INVALIDO", "message": "Identificador de usuario invalido."},
        ) from exc

    result = await db.execute(select(Usuario).where(Usuario.id == user_id))
    usuario = result.scalar_one_or_none()
    if not usuario or not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "USUARIO_INACTIVO", "message": "Cuenta inactiva o inexistente."},
        )

    token_sid = payload.get("sid")
    if not usuario.sesion_activa_id or str(usuario.sesion_activa_id) != str(token_sid):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "SESION_REEMPLAZADA",
                "message": "Se inicio sesion en otro equipo o la sesion fue cerrada.",
            },
        )

    return usuario


async def require_superadmin(
    usuario: Annotated[Usuario, Depends(get_current_user)],
) -> Usuario:
    if usuario.rol != "superadmin" or usuario.empresa_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SOLO_SUPERADMIN", "message": "Acceso restringido a Superadmin."},
        )
    return usuario


async def require_admin(
    usuario: Annotated[Usuario, Depends(get_current_user)],
) -> Usuario:
    if usuario.rol != "admin" or usuario.empresa_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SOLO_ADMIN", "message": "Solo un administrador del comercio puede realizar esta accion."},
        )
    return usuario
