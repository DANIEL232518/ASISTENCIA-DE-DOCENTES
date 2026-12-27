"""Autenticación: hash bcrypt + JWT (PyJWT) y dependencias de rol."""

from __future__ import annotations

import os
import time as time_mod
from collections import deque
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .database import get_db
from .models import (
    PROGRAMA_NEUROKIDS,
    ROL_ADMIN,
    ROL_DIRECTORA,
    ROL_DOCENTE,
    Docente,
    Usuario,
)

MSG_COACH_SIN_PORTAL = (
    "Los Coachs de Neurokids no tienen acceso al Portal Docente; solo registran asistencia con su QR."
)

JWT_SECRET = os.getenv("JWT_SECRET", "clave-secreta-cambiar-en-produccion")
JWT_ALGO = "HS256"
JWT_MINUTOS = int(os.getenv("JWT_MINUTOS", "720"))
COOKIE_NAME = "asistencia_token"

# bcrypt trunca a 72 bytes: recortamos la contraseña codificada en UTF-8.
_MAX_PW = 72
DUMMY_PASSWORD_HASH = bcrypt.hashpw(b" dummy-timing-guard ", bcrypt.gensalt(rounds=12)).decode("utf-8")

# Protección ligera en memoria contra fuerza bruta en /api/auth/login
_LOGIN_WINDOW_SEG = 300.0
_LOGIN_MAX_FALLOS = int(os.getenv("LOGIN_MAX_FALLOS", "12"))
_LOGIN_FALLOS: dict[str, deque[float]] = {}


def ip_cliente(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()[:64] or "unknown"
    return (request.client.host if request.client else "unknown")[:64]


def es_peticion_segura(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def verificar_limite_login(ip: str) -> None:
    ahora_ts = time_mod.monotonic()
    cola = _LOGIN_FALLOS.get(ip)
    if not cola:
        return
    while cola and (ahora_ts - cola[0]) > _LOGIN_WINDOW_SEG:
        cola.popleft()
    if not cola:
        _LOGIN_FALLOS.pop(ip, None)
        return
    if len(cola) >= _LOGIN_MAX_FALLOS:
        espera = max(1, int(_LOGIN_WINDOW_SEG - (ahora_ts - cola[0])))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos fallidos. Espera unos minutos antes de volver a intentar.",
            headers={"Retry-After": str(espera)},
        )


def registrar_fallo_login(ip: str) -> None:
    ahora_ts = time_mod.monotonic()
    if len(_LOGIN_FALLOS) > 512:
        expiradas = [
            k for k, q in _LOGIN_FALLOS.items() if not q or (ahora_ts - q[-1]) > _LOGIN_WINDOW_SEG
        ]
        for k in expiradas:
            _LOGIN_FALLOS.pop(k, None)
    cola = _LOGIN_FALLOS.setdefault(ip, deque())
    while cola and (ahora_ts - cola[0]) > _LOGIN_WINDOW_SEG:
        cola.popleft()
    cola.append(ahora_ts)


def limpiar_fallos_login(ip: str) -> None:
    _LOGIN_FALLOS.pop(ip, None)


def _clave_bcrypt(password: str) -> bytes:
    return password.encode("utf-8")[:_MAX_PW]


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(_clave_bcrypt(password), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_clave_bcrypt(password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def crear_token(sujeto: Usuario | Docente) -> str:
    rol = getattr(sujeto, "rol", ROL_ADMIN)
    payload = {
        "sub": str(sujeto.id),
        "email": sujeto.email,
        "rol": rol,
        "nombre": sujeto.nombre,
        "docente_id": sujeto.id if rol == ROL_DOCENTE else None,
        "exp": datetime.utcnow() + timedelta(minutes=JWT_MINUTOS),
        "iat": datetime.utcnow(),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


def decodificar_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
    except jwt.PyJWTError:
        return None


def _token_de_peticion(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization")
    if auth and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if request.cookies.get(COOKIE_NAME):
        return request.cookies.get(COOKIE_NAME)
    # Permite enlaces con ?access_token= (imágenes, descargas directas)
    qp = request.query_params.get("access_token")
    if qp:
        return qp
    return None


async def get_usuario_actual(
    request: Request, db: AsyncSession = Depends(get_db)
) -> Usuario | Docente:
    token = _token_de_peticion(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión no encontrada. Inicia sesión nuevamente.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    datos = decodificar_token(token)
    if not datos:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tu sesión expiró. Inicia sesión nuevamente.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    rol = datos.get("rol")
    if rol == ROL_DOCENTE:
        docente = await db.get(Docente, int(datos["sub"]))
        if docente is None or not docente.activo:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="La cuenta del docente está desactivada o sin acceso.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not docente.acceso_portal or docente.programa_docente == PROGRAMA_NEUROKIDS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=MSG_COACH_SIN_PORTAL,
            )
        if not docente.email or not docente.password_hash:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="La cuenta del docente está desactivada o sin acceso.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return docente

    usuario = await db.get(Usuario, int(datos["sub"]))
    if usuario is None or not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="La cuenta está desactivada.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return usuario


async def get_usuario_opcional(
    request: Request, db: AsyncSession = Depends(get_db)
) -> Optional[Usuario | Docente]:
    """Para páginas públicas que solo decoran con el usuario si existe sesión."""
    try:
        return await get_usuario_actual(request, db)
    except HTTPException:
        return None


async def requiere_directora(
    usuario: Usuario | Docente = Depends(get_usuario_actual),
) -> Usuario:
    if usuario.rol != ROL_DIRECTORA or not isinstance(usuario, Usuario):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta acción está reservada a la Directora.",
        )
    return usuario


async def requiere_direccion_o_admin(
    usuario: Usuario | Docente = Depends(get_usuario_actual),
) -> Usuario:
    if usuario.rol not in (ROL_DIRECTORA, ROL_ADMIN) or not isinstance(usuario, Usuario):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta acción está reservada a Dirección o Secretaría.",
        )
    return usuario


async def requiere_docente(
    usuario: Usuario | Docente = Depends(get_usuario_actual),
) -> Docente:
    if usuario.rol != ROL_DOCENTE or not isinstance(usuario, Docente):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta sección pertenece al Portal del Docente.",
        )
    if not usuario.acceso_portal or usuario.programa_docente == PROGRAMA_NEUROKIDS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=MSG_COACH_SIN_PORTAL,
        )
    return usuario


async def requiere_cualquier_usuario(
    usuario: Usuario | Docente = Depends(get_usuario_actual),
) -> Usuario | Docente:
    """Permite acceso a Dirección, Secretaría (ADMIN) y Coach/Docente (DOCENTE)."""
    if usuario.rol not in (ROL_DIRECTORA, ROL_ADMIN, ROL_DOCENTE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No cuentas con permisos para esta acción.",
        )
    return usuario
