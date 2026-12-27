"""API y páginas de la PWA de control de asistencia docente (FastAPI)."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import unicodedata
import zipfile
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from starlette.concurrency import run_in_threadpool

from . import academico, schemas, utils_excel, utils_qr
from . import pagos as pagos_calc
from .auth import (
    COOKIE_NAME,
    DUMMY_PASSWORD_HASH,
    JWT_MINUTOS,
    MSG_COACH_SIN_PORTAL,
    crear_token,
    es_peticion_segura,
    get_usuario_actual,
    hash_password,
    ip_cliente,
    limpiar_fallos_login,
    registrar_fallo_login,
    requiere_direccion_o_admin,
    requiere_directora,
    verificar_limite_login,
    verify_password,
)
from .database import Base, SessionLocal, engine, esperar_base_de_datos, get_db
from .models import (
    ESTADO_PUNTUAL,
    ESTADO_TARDANZA,
    MAX_DOCENTES_ACTIVOS,
    PROGRAMA_MATEMATICAS,
    PROGRAMA_NEUROKIDS,
    ROL_ADMIN,
    ROL_DIRECTORA,
    ROL_DOCENTE,
    Asistencia,
    Docente,
    Evento,
    PagoDocente,
    Usuario,
)
from .seed import seed

_NIVEL_LOG = os.getenv("LOG_LEVEL", "INFO").strip().upper()
if _NIVEL_LOG not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}:
    _NIVEL_LOG = "INFO"
logging.basicConfig(
    level=_NIVEL_LOG,
    format="%(asctime)s · %(levelname)s · %(name)s · %(message)s",
)
logger = logging.getLogger("asistencia")

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

TZ = ZoneInfo(os.getenv("TZ_NAME", "America/Lima"))

app = FastAPI(
    title="Control de Asistencia Docente",
    description="PWA de escaneo QR de ingreso docente con reportes y credenciales.",
    version="1.6.1",
    docs_url=None if os.getenv("DISABLE_DOCS") == "1" else "/docs",
    redoc_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def cabeceras_seguridad_y_cache(request: Request, call_next):
    respuesta = await call_next(request)
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    respuesta.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    respuesta.headers.setdefault(
        "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
    )
    if request.url.path.startswith("/static/") and "v" in request.query_params:
        respuesta.headers.setdefault("Cache-Control", "public, max-age=86400")
    return respuesta

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(academico.router)
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


def _version_assets() -> str:
    """Huella corta de los estáticos clave para invalidar la caché al cambiarlos.

    Se añade como `?v=` a los <link>/<script> del HTML (que va con network-first),
    de modo que cada despliegue fuerza la descarga del JS/CSS nuevos aunque el
    Service Worker tenga copias antiguas.
    """
    h = hashlib.md5()
    for rel in ("js/app.js", "js/academico.js", "css/tailwind.css", "vendor/html5-qrcode.js"):
        ruta = STATIC_DIR / rel
        try:
            h.update(ruta.read_bytes())
        except OSError:
            h.update(rel.encode("utf-8"))
    return h.hexdigest()[:10]


ASSET_V = _version_assets()
templates.env.globals["asset_v"] = ASSET_V


# ===========================================================================
# Utilidades de tiempo / eventos
# ===========================================================================
def ahora() -> datetime:
    """Hora local de Lima sin zona horaria (se almacena naive en PostgreSQL)."""
    return datetime.now(TZ).replace(tzinfo=None)


def hoy() -> date:
    return ahora().date()


def _clave_evento(titulo: str) -> str:
    """Título normalizado para detectar eventos repetidos.

    Quita acentos, colapsa espacios y pasa a minúsculas, de modo que
    "Jornada de Reforzamiento" y "jornada  de reforzamiento" cuenten igual.
    """
    base = unicodedata.normalize("NFKD", titulo or "")
    base = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(base.split()).casefold()


async def evento_duplicado(
    db: AsyncSession,
    fecha: date,
    titulo: str,
    inicio: time,
    ignorar_id: int | None = None,
) -> Optional[Evento]:
    """Evento existente con el mismo nombre y la misma hora en esa fecha.

    Los eventos en paralelo están permitidos (horarios que se solapan), pero no
    se aceptan dos eventos idénticos: mismo nombre + misma hora de inicio en el
    mismo día. Se compara por fecha completa, así que una serie recurrente puede
    repetir el título en fechas distintas.
    """
    clave = _clave_evento(titulo)
    stmt = select(Evento).where(Evento.fecha == fecha)
    if ignorar_id is not None:
        stmt = stmt.where(Evento.id != ignorar_id)
    for ev in (await db.scalars(stmt)).all():
        if ev.hora_inicio == inicio and _clave_evento(ev.titulo) == clave:
            return ev
    return None


def _mensaje_duplicado(ev: Evento) -> str:
    return (
        f"Ya existe «{ev.titulo}» el {ev.fecha.strftime('%d/%m/%Y')} de "
        f"{ev.hora_inicio.strftime('%H:%M')} a {ev.hora_fin.strftime('%H:%M')}. "
        "No se permiten dos eventos con el mismo nombre y hora."
    )


async def evento_en_bloque(
    db: AsyncSession, momento: datetime, incluir_terminados: bool = False
) -> Optional[Evento]:
    """Evento activo del bloque horario actual (o el próximo de la jornada)."""
    fecha = momento.date()
    hora = momento.time()
    stmt = (
        select(Evento)
        .where(Evento.fecha == fecha, Evento.activo.is_(True))
        .order_by(Evento.hora_inicio.asc())
    )
    eventos = (await db.scalars(stmt)).all()
    if not eventos:
        return None
    for ev in eventos:
        if ev.hora_inicio <= hora < ev.hora_fin:
            return ev
    if not incluir_terminados:
        futuros = [e for e in eventos if e.hora_fin > hora]
        if futuros:
            return futuros[0]
    return None


# ===========================================================================
# Ciclo de vida
# ===========================================================================
@app.on_event("startup")
async def arrancar() -> None:
    await esperar_base_de_datos()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Migración ligera: create_all no altera tablas existentes. Estas columnas
        # se añadieron después de la primera versión de la app. Se ejecutan de
        # forma tolerante a fallos porque algunos dialectos (p. ej. SQLite, usado
        # en pruebas locales con aiosqlite) no soportan "ADD COLUMN IF NOT
        # EXISTS"; en una BD nueva create_all ya las creó, así que un fallo aquí
        # es inocuo y no debe tumbar el arranque.
        migraciones = (
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS tarifa_por_hora FLOAT NOT NULL DEFAULT 0",
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS email VARCHAR(160)",
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS password_hash VARCHAR(200)",
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS rol VARCHAR(20) NOT NULL DEFAULT 'DOCENTE'",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_docentes_email ON docentes (email)",
            "ALTER TABLE asistencias "
            "ADD COLUMN IF NOT EXISTS pagado BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE asistencias "
            "ADD COLUMN IF NOT EXISTS pago_id INTEGER "
            "REFERENCES pagos_docentes(id) ON DELETE SET NULL",
            "ALTER TABLE asistencias "
            "ADD COLUMN IF NOT EXISTS monto_pagado FLOAT",
            "CREATE INDEX IF NOT EXISTS ix_asistencias_pagado ON asistencias (pagado)",
            "CREATE INDEX IF NOT EXISTS ix_asistencias_pago_id ON asistencias (pago_id)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS nivel VARCHAR(20) NOT NULL DEFAULT 'PRIMARIA'",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS asignacion_id INTEGER "
            "REFERENCES asignaciones_docente(id) ON DELETE SET NULL",
            "CREATE INDEX IF NOT EXISTS ix_estudiantes_asignacion_id ON estudiantes (asignacion_id)",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS asignacion_id INTEGER "
            "REFERENCES asignaciones_docente(id) ON DELETE SET NULL",
            "CREATE INDEX IF NOT EXISTS ix_asistencias_est_asignacion_id ON asistencias_estudiantes (asignacion_id)",
            "ALTER TABLE asistencias_estudiantes DROP CONSTRAINT IF EXISTS uq_asistencia_estudiante_fecha",
            "DROP INDEX IF EXISTS uq_asistencia_est_fecha_asig",
            "ALTER TABLE examenes "
            "ADD COLUMN IF NOT EXISTS asignacion_id INTEGER "
            "REFERENCES asignaciones_docente(id) ON DELETE SET NULL",
            "CREATE INDEX IF NOT EXISTS ix_examenes_asignacion_id ON examenes (asignacion_id)",
            "ALTER TABLE modulos "
            "ADD COLUMN IF NOT EXISTS programa VARCHAR(20) NOT NULL DEFAULT 'MATEMATICAS'",
            "CREATE INDEX IF NOT EXISTS ix_modulos_programa ON modulos (programa)",
            "ALTER TABLE asignaciones_docente "
            "ADD COLUMN IF NOT EXISTS programa VARCHAR(20) NOT NULL DEFAULT 'MATEMATICAS'",
            "CREATE INDEX IF NOT EXISTS ix_asignaciones_programa ON asignaciones_docente (programa)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS programa VARCHAR(20) NOT NULL DEFAULT 'MATEMATICAS'",
            "CREATE INDEX IF NOT EXISTS ix_estudiantes_programa ON estudiantes (programa)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS genera_acta_recojo BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE asistencias "
            "ADD COLUMN IF NOT EXISTS hora_fin_efectiva TIME NULL",
            "ALTER TABLE asistencias "
            "ADD COLUMN IF NOT EXISTS motivo_ajuste VARCHAR(200) NULL",
            "ALTER TABLE asignaciones_docente "
            "ALTER COLUMN modulo_id DROP NOT NULL",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS dias_asistencia VARCHAR(20) NOT NULL DEFAULT 'LMV'",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS es_avance_doble BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS horario_extra_id INTEGER "
            "REFERENCES horarios(id) ON DELETE SET NULL",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS dias_horario_extra VARCHAR(20) NULL",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS horario_id INTEGER "
            "REFERENCES horarios(id) ON DELETE SET NULL",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS registrado_por_id INTEGER NULL",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS registrado_por_rol VARCHAR(20) NULL",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS registrado_por_nombre VARCHAR(120) NULL",
            "ALTER TABLE asistencias_estudiantes "
            "ADD COLUMN IF NOT EXISTS es_recuperacion BOOLEAN NOT NULL DEFAULT FALSE",
            "CREATE INDEX IF NOT EXISTS ix_asistencias_est_fecha_hor "
            "ON asistencias_estudiantes (estudiante_id, fecha, horario_id)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_asistencia_est_fecha_turno "
            "ON asistencias_estudiantes (estudiante_id, fecha, COALESCE(horario_id, -asignacion_id, 0))",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS apoderado_2_nombre VARCHAR(150) NULL",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS telefono_apoderado_2 VARCHAR(30) NULL",
            "CREATE INDEX IF NOT EXISTS ix_calificaciones_examen_id ON calificaciones (examen_id)",
            "CREATE INDEX IF NOT EXISTS ix_observaciones_est_fecha "
            "ON observaciones_estudiantes (estudiante_id, fecha DESC)",
            "CREATE INDEX IF NOT EXISTS ix_eventos_fecha_activo ON eventos (fecha, activo)",
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS programa_docente VARCHAR(20) NOT NULL DEFAULT 'MATEMATICAS'",
            "ALTER TABLE docentes "
            "ADD COLUMN IF NOT EXISTS acceso_portal BOOLEAN NOT NULL DEFAULT TRUE",
            "CREATE INDEX IF NOT EXISTS ix_docentes_programa ON docentes (programa_docente)",
            "ALTER TABLE horarios "
            "ADD COLUMN IF NOT EXISTS capacidad_maxima INTEGER NOT NULL DEFAULT 20",
            "ALTER TABLE horarios "
            "ADD COLUMN IF NOT EXISTS programa VARCHAR(20) NOT NULL DEFAULT 'MATEMATICAS'",
            "CREATE INDEX IF NOT EXISTS ix_horarios_programa ON horarios (programa)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS horario_id INTEGER "
            "REFERENCES horarios(id) ON DELETE SET NULL",
            "CREATE INDEX IF NOT EXISTS ix_estudiantes_horario_id ON estudiantes (horario_id)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS estado_matricula VARCHAR(20) NOT NULL DEFAULT 'MATRICULADO'",
            "CREATE INDEX IF NOT EXISTS ix_estudiantes_estado_mat ON estudiantes (estado_matricula)",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS observacion_preevaluacion TEXT NULL",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS fecha_preevaluacion DATE NULL",
            "ALTER TABLE estudiantes "
            "ADD COLUMN IF NOT EXISTS modulo_recomendado_id INTEGER "
            "REFERENCES modulos(id) ON DELETE SET NULL",
            "UPDATE estudiantes e SET horario_id = a.horario_id "
            "FROM asignaciones_docente a "
            "WHERE e.asignacion_id = a.id AND e.horario_id IS NULL",
        )
        tenia_acta_col = True
        try:
            col_res = await conn.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'horarios' AND column_name = 'requiere_acta_recojo'"
                )
            )
            tenia_acta_col = col_res.first() is not None
        except Exception:  # noqa: BLE001
            pass

        for sql in migraciones:
            try:
                await conn.execute(text(sql))
            except Exception:  # noqa: BLE001 - columna ya existente o dialecto sin soporte
                logger.debug("Migración omitida (ya aplicada o no soportada): %s", sql)

        try:
            await conn.execute(
                text(
                    "ALTER TABLE horarios "
                    "ADD COLUMN IF NOT EXISTS requiere_acta_recojo BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
            if not tenia_acta_col:
                await conn.execute(
                    text(
                        "UPDATE horarios SET requiere_acta_recojo = TRUE "
                        "WHERE (hora_inicio = '10:15:00' AND hora_fin = '12:15:00') "
                        "OR (hora_inicio = '14:00:00' AND hora_fin = '16:00:00')"
                    )
                )
        except Exception:  # noqa: BLE001
            logger.debug("Migración requiere_acta_recojo omitida")
    await seed()
    async with SessionLocal() as db:
        await academico.sincronizar_vigencia_estudiantes(db)
    logger.info("Aplicación lista en %s", os.getenv("BASE_URL", "http://localhost:8000"))


@app.on_event("shutdown")
async def apagar() -> None:
    await engine.dispose()


# ===========================================================================
# Salud
# ===========================================================================
@app.get("/api/health", tags=["sistema"])
async def health(db: AsyncSession = Depends(get_db)) -> dict:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "hora": ahora().isoformat(timespec="seconds")}


# ===========================================================================
# Auth
# ===========================================================================
@app.post("/api/auth/login", response_model=schemas.TokenOut, tags=["auth"])
async def login(
    datos: schemas.LoginIn, request: Request, db: AsyncSession = Depends(get_db)
) -> schemas.TokenOut:
    ip = ip_cliente(request)
    verificar_limite_login(ip)

    email = datos.email.lower().strip()
    sujeto: Usuario | Docente | None = await db.scalar(
        select(Usuario).where(func.lower(Usuario.email) == email)
    )
    if sujeto is None:
        sujeto = await db.scalar(
            select(Docente).where(func.lower(Docente.email) == email)
        )
    if isinstance(sujeto, Docente) and (
        not sujeto.acceso_portal or sujeto.programa_docente == PROGRAMA_NEUROKIDS
    ):
        raise HTTPException(status_code=403, detail=MSG_COACH_SIN_PORTAL)
    hash_objetivo = (sujeto.password_hash if (sujeto and sujeto.password_hash) else DUMMY_PASSWORD_HASH)
    clave_ok = await run_in_threadpool(verify_password, datos.password, hash_objetivo)
    if sujeto is None or not sujeto.password_hash or not clave_ok:
        registrar_fallo_login(ip)
        raise HTTPException(status_code=401, detail="Email o contraseña incorrectos.")
    if not sujeto.activo:
        raise HTTPException(
            status_code=403, detail="Tu cuenta está desactivada. Contacta a la Directora."
        )
    limpiar_fallos_login(ip)
    token = crear_token(sujeto)
    usuario_out = schemas.UsuarioOut(
        id=sujeto.id,
        nombre=sujeto.nombre,
        email=sujeto.email or "",
        rol=sujeto.rol,  # type: ignore[arg-type]
        activo=sujeto.activo,
        docente_id=sujeto.docente_id,
    )
    respuesta = JSONResponse(
        {
            "access_token": token,
            "token_type": "bearer",
            "usuario": usuario_out.model_dump(),
        }
    )
    respuesta.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=es_peticion_segura(request),
        samesite="lax",
        max_age=JWT_MINUTOS * 60,
    )
    return respuesta


@app.get("/api/auth/me", response_model=schemas.UsuarioOut, tags=["auth"])
async def me(usuario: Usuario | Docente = Depends(get_usuario_actual)) -> schemas.UsuarioOut:
    return schemas.UsuarioOut(
        id=usuario.id,
        nombre=usuario.nombre,
        email=usuario.email or "",
        rol=usuario.rol,  # type: ignore[arg-type]
        activo=usuario.activo,
        docente_id=usuario.docente_id,
    )


# ===========================================================================
# Dashboard
# ===========================================================================
@app.get("/api/dashboard", response_model=schemas.DashboardOut, tags=["dashboard"])
async def dashboard(
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.DashboardOut:
    ahora_dt = ahora()
    eventos_hoy = (
        await db.scalars(
            select(Evento)
            .where(Evento.fecha == hoy(), Evento.activo.is_(True))
            .order_by(Evento.hora_inicio.asc())
        )
    ).all()

    activo = None
    proximo = None
    hora = ahora_dt.time()
    for ev in eventos_hoy:
        if ev.hora_inicio <= hora < ev.hora_fin:
            activo = ev
        elif ev.hora_inicio > hora and proximo is None:
            proximo = ev

    total_docentes = (await db.scalar(
        select(func.count()).select_from(Docente).where(Docente.activo.is_(True))
    )) or 0

    conteos_hoy = dict(
        (
            await db.execute(
                select(Asistencia.estado, func.count())
                .join(Evento, Asistencia.evento_id == Evento.id)
                .where(Evento.fecha == hoy())
                .group_by(Asistencia.estado)
            )
        ).all()
    )
    puntuales = int(conteos_hoy.get(ESTADO_PUNTUAL, 0))
    tardanzas = int(conteos_hoy.get(ESTADO_TARDANZA, 0))
    asistencias_hoy = int(sum(conteos_hoy.values()))

    return schemas.DashboardOut(
        usuario=schemas.UsuarioOut.model_validate(usuario),
        fecha=hoy(),
        hora_actual=ahora_dt.time(),
        evento_activo=schemas.EventoOut.model_validate(activo) if activo else None,
        proximo_evento=schemas.EventoOut.model_validate(proximo) if proximo else None,
        eventos_hoy=[schemas.EventoOut.model_validate(e) for e in eventos_hoy],
        total_docentes_activos=total_docentes,
        asistencias_hoy=asistencias_hoy,
        puntuales_hoy=puntuales,
        tardanzas_hoy=tardanzas,
    )


# ===========================================================================
# Docentes
# ===========================================================================
def _docente_out(d: Docente) -> dict:
    return schemas.DocenteOut.model_validate(d).model_dump(mode="json")


@app.get("/api/docentes", response_model=list[schemas.DocenteOut], tags=["docentes"])
async def listar_docentes(
    incluir_inactivos: bool = Query(False),
    programa: Optional[str] = Query(None),
    q: str = Query("", max_length=80),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.DocenteOut]:
    stmt = select(Docente)
    if not incluir_inactivos:
        stmt = stmt.where(Docente.activo.is_(True))
    if programa:
        stmt = stmt.where(Docente.programa_docente == programa.strip().upper())
    if q:
        patron = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Docente.nombres).like(patron),
                func.lower(Docente.apellidos).like(patron),
                func.lower(Docente.especialidad).like(patron),
                func.lower(Docente.qr_token).like(patron),
            )
        )
    stmt = stmt.order_by(Docente.apellidos.asc(), Docente.nombres.asc())
    docentes = (await db.scalars(stmt)).all()
    return [schemas.DocenteOut.model_validate(d) for d in docentes]


@app.get(
    "/api/docentes/activos",
    response_model=list[schemas.DocenteScanner],
    tags=["docentes"],
)
async def docentes_para_escaneo(
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.DocenteScanner]:
    """Precarga en memoria de la pantalla de escaneo (hasta 40 registros)."""
    docentes = (
        await db.scalars(
            select(Docente)
            .where(Docente.activo.is_(True))
            .order_by(Docente.apellidos.asc())
        )
    ).all()
    return [schemas.DocenteScanner.model_validate(d) for d in docentes]


async def _contar_activos(db: AsyncSession, excluir_id: int | None = None) -> int:
    stmt = select(func.count()).select_from(Docente).where(Docente.activo.is_(True))
    if excluir_id is not None:
        stmt = stmt.where(Docente.id != excluir_id)
    return (await db.scalar(stmt)) or 0


async def _generar_credencial(db: AsyncSession, docente: Docente) -> None:
    ruta = await run_in_threadpool(utils_qr.generar_credencial, docente)
    docente.credencial_path = f"/static/credenciales/credencial_{docente.id}.png"
    docente.actualizado_en = ahora()
    await db.commit()


async def _email_disponible(
    db: AsyncSession, email: str, ignorar_docente_id: int | None = None, ignorar_usuario_id: int | None = None
) -> bool:
    limpio = email.lower().strip()
    stmt_u = select(Usuario.id).where(func.lower(Usuario.email) == limpio)
    if ignorar_usuario_id is not None:
        stmt_u = stmt_u.where(Usuario.id != ignorar_usuario_id)
    if await db.scalar(stmt_u):
        return False

    stmt_d = select(Docente.id).where(func.lower(Docente.email) == limpio)
    if ignorar_docente_id is not None:
        stmt_d = stmt_d.where(Docente.id != ignorar_docente_id)
    if await db.scalar(stmt_d):
        return False
    return True


@app.post("/api/docentes", response_model=schemas.DocenteOut, status_code=201, tags=["docentes"])
async def crear_docente(
    datos: schemas.DocenteCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.DocenteOut:
    activos = await _contar_activos(db)
    if activos >= MAX_DOCENTES_ACTIVOS and datos.activo:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Se alcanzó el límite de {MAX_DOCENTES_ACTIVOS} docentes activos. "
                "Desactiva a alguno antes de registrar uno nuevo."
            ),
        )

    programa_doc = datos.programa_docente or PROGRAMA_MATEMATICAS
    if programa_doc == PROGRAMA_NEUROKIDS:
        acceso_portal = False
        email_norm = None
        pw_hash = None
    else:
        acceso_portal = bool(datos.acceso_portal)
        email_norm = datos.email.lower().strip() if datos.email else None
        if email_norm:
            if not await _email_disponible(db, email_norm):
                raise HTTPException(status_code=409, detail="Ese email ya está registrado en el sistema.")
        if datos.password and not email_norm:
            raise HTTPException(status_code=400, detail="Para asignar contraseña debes indicar un correo electrónico.")
        pw_hash = (await run_in_threadpool(hash_password, datos.password)) if datos.password else None

    # Token único (reintenta ante la remota posibilidad de colisión)
    token = utils_qr.nuevo_qr_token()
    for _ in range(12):
        existe = await db.scalar(select(Docente.id).where(Docente.qr_token == token))
        if not existe:
            break
        token = utils_qr.nuevo_qr_token()

    docente = Docente(
        nombres=datos.nombres,
        apellidos=datos.apellidos,
        especialidad=datos.especialidad,
        qr_token=token,
        qr_vigencia=utils_qr.vigencia_qr(),
        activo=datos.activo,
        tarifa_por_hora=datos.tarifa_por_hora,
        programa_docente=programa_doc,
        acceso_portal=acceso_portal,
        email=email_norm,
        password_hash=pw_hash,
        rol=ROL_DOCENTE,
        foto_path="",
        credencial_path="",
        creado_en=ahora(),
    )
    db.add(docente)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="No se pudo crear el docente (token duplicado).")
    await db.refresh(docente)

    # Avatar de reemplazo (en el volumen persistente) + fotocheck PNG
    try:
        docente.foto_path = await run_in_threadpool(utils_qr.asegurar_avatar, docente)
        await db.commit()
        await _generar_credencial(db, docente)
    except Exception:  # noqa: BLE001
        logger.exception("No se pudo generar la credencial del docente %s", docente.id)

    await db.refresh(docente)
    return schemas.DocenteOut.model_validate(docente)


@app.get("/api/docentes/{docente_id}", response_model=schemas.DocenteOut, tags=["docentes"])
async def obtener_docente(
    docente_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.DocenteOut:
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")
    return schemas.DocenteOut.model_validate(docente)


@app.put("/api/docentes/{docente_id}", response_model=schemas.DocenteOut, tags=["docentes"])
async def editar_docente(
    docente_id: int,
    datos: schemas.DocenteUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.DocenteOut:
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    cambios = datos.model_dump(exclude_unset=True)
    if cambios.get("activo") is True and not docente.activo:
        activos = await _contar_activos(db, excluir_id=docente.id)
        if activos >= MAX_DOCENTES_ACTIVOS:
            raise HTTPException(
                status_code=409,
                detail=f"Ya hay {MAX_DOCENTES_ACTIVOS} docentes activos.",
            )
    # Un PUT que no toca la tarifa no debe ponerla en NULL.
    if "tarifa_por_hora" in cambios and cambios["tarifa_por_hora"] is None:
        cambios.pop("tarifa_por_hora")

    password_nueva = cambios.pop("password", None)
    prog_objetivo = cambios.get("programa_docente", docente.programa_docente or PROGRAMA_MATEMATICAS)

    if prog_objetivo == PROGRAMA_NEUROKIDS:
        cambios["programa_docente"] = PROGRAMA_NEUROKIDS
        cambios["acceso_portal"] = False
        cambios["email"] = None
        docente.password_hash = None
    else:
        if "email" in cambios:
            nuevo_email = cambios["email"].lower().strip() if cambios["email"] else None
            if nuevo_email:
                if not await _email_disponible(db, nuevo_email, ignorar_docente_id=docente.id):
                    raise HTTPException(status_code=409, detail="Ese email ya está registrado en el sistema.")
            cambios["email"] = nuevo_email

        if password_nueva:
            email_final = cambios.get("email", docente.email)
            if not email_final:
                raise HTTPException(
                    status_code=400,
                    detail="Asigna un correo electrónico al docente antes de definir su contraseña.",
                )
            docente.password_hash = await run_in_threadpool(hash_password, password_nueva)

    for campo, valor in cambios.items():
        setattr(docente, campo, valor)

    await db.commit()
    await db.refresh(docente)

    # Toda edición regenera la fotocheck
    try:
        await _generar_credencial(db, docente)
    except Exception:  # noqa: BLE001
        logger.exception("No se pudo regenerar la credencial %s", docente.id)
    await db.refresh(docente)
    return schemas.DocenteOut.model_validate(docente)


@app.delete("/api/docentes/{docente_id}", tags=["docentes"])
async def desactivar_docente(
    docente_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")
    docente.activo = False
    docente.actualizado_en = ahora()
    await db.commit()
    return {"ok": True, "mensaje": f"{docente.nombre_completo} quedó desactivado."}


@app.delete("/api/docentes/{docente_id}/eliminar", tags=["docentes"])
async def eliminar_docente(
    docente_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    """Eliminación permanente del docente (y de sus asistencias)."""
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    nombre = docente.nombre_completo
    # Limpieza de archivos en disco (best-effort)
    for rel in (
        docente.foto_path,
        f"/static/uploads/avatares/avatar_{docente.id}.png",
        f"/static/credenciales/credencial_{docente.id}.png",
        f"/static/credenciales/qr_{docente.id}.png",
    ):
        if not rel:
            continue
        try:
            ruta = BASE_DIR / rel.lstrip("/").replace("/", os.sep)
            if ruta.exists():
                ruta.unlink()
        except OSError:
            logger.warning("No se pudo borrar el archivo %s", rel)

    await db.delete(docente)
    await db.commit()
    return {"ok": True, "mensaje": f"{nombre} fue eliminado permanentemente."}


@app.put("/api/docentes/{docente_id}/foto", tags=["docentes"])
async def subir_foto(
    docente_id: int,
    archivo: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    contenido = await archivo.read()
    if len(contenido) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="La imagen no puede superar 5 MB.")
    if not (archivo.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Debes enviar una imagen (JPG/PNG).")

    def _procesar() -> str:
        from io import BytesIO

        from PIL import Image, ImageOps, UnidentifiedImageError

        try:
            from pillow_heif import register_heif_opener

            register_heif_opener()
        except Exception:  # noqa: BLE001 - opcional, no rompe si no está disponible
            pass

        try:
            img = Image.open(BytesIO(contenido))
        except UnidentifiedImageError:
            raise HTTPException(
                status_code=400,
                detail="El archivo no es una imagen válida. Usa JPG o PNG (las fotos HEIC de iPhone también se aceptan).",
            )
        try:
            # Las fotos del celular traen la orientación en EXIF: sin esto quedan
            # giradas al guardarlas y en la credencial.
            img = ImageOps.exif_transpose(img).convert("RGB")
            # Recorte cuadrado centrado + reescalado (máx 900px)
            lado = min(img.size)
            izq = (img.width - lado) // 2
            top = (img.height - lado) // 2
            img = img.crop((izq, top, izq + lado, top + lado))
            if lado > 900:
                img = img.resize((900, 900), Image.LANCZOS)
            destino = utils_qr.UPLOAD_DIR / f"{docente.id}.jpg"
            destino.parent.mkdir(parents=True, exist_ok=True)
            img.save(destino, format="JPEG", quality=88, optimize=True)
            return f"/static/uploads/docentes/{docente.id}.jpg"
        except Exception as exc:  # noqa: BLE001 - cualquier fallo de imagen -> 400 amigable
            logger.warning("No se pudo procesar la imagen del docente %s: %s", docente.id, exc)
            raise HTTPException(
                status_code=400,
                detail="No se pudo procesar la imagen. Asegúrate de enviar una foto válida en JPG o PNG.",
            )

    docente.foto_path = await run_in_threadpool(_procesar)
    await db.commit()
    try:
        await _generar_credencial(db, docente)
    except Exception:  # noqa: BLE001
        logger.exception("No se pudo regenerar la credencial tras subir foto")
    return {"ok": True, "foto_path": docente.foto_path}


@app.get("/api/docentes/{docente_id}/credencial", tags=["docentes"])
async def credencial_png(
    docente_id: int,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Fotocheck PNG. Es pública porque también la usa /mi-credencial."""
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    ruta = utils_qr.CREDENCIALES_DIR / f"credencial_{docente.id}.png"
    if not ruta.exists():
        ruta = await run_in_threadpool(utils_qr.generar_credencial, docente)
    return FileResponse(
        ruta,
        media_type="image/png",
        filename=f"credencial_{docente.qr_token}.png",
        headers={"Cache-Control": "public, max-age=60"},
    )


@app.get("/api/credenciales/zip", tags=["docentes"])
async def descargar_credenciales_zip(
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> Response:
    """Descarga un .zip con la credencial PNG de todos los docentes activos."""
    docentes = (
        await db.scalars(
            select(Docente).where(Docente.activo.is_(True)).order_by(Docente.id.asc())
        )
    ).all()
    if not docentes:
        raise HTTPException(status_code=404, detail="No hay docentes activos.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archivo:
        for docente in docentes:
            ruta = utils_qr.CREDENCIALES_DIR / f"credencial_{docente.id}.png"
            if not ruta.exists():
                ruta = await run_in_threadpool(utils_qr.generar_credencial, docente)
            archivo.write(ruta, arcname=f"credencial_{docente.qr_token}.png")
    buffer.seek(0)

    nombre = f"credenciales_{ahora().strftime('%Y%m%d')}.zip"
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename=\"{nombre}\"'},
    )


@app.get("/api/docentes/{docente_id}/qr", tags=["docentes"])
async def qr_png(docente_id: int, db: AsyncSession = Depends(get_db)) -> FileResponse:
    docente = await db.get(Docente, docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")
    ruta = utils_qr.CREDENCIALES_DIR / f"qr_{docente.id}.png"
    if not ruta.exists():
        await run_in_threadpool(
            utils_qr.crear_qr_png,
            utils_qr.url_credencial(docente.qr_token),
            ruta,
        )
    return FileResponse(ruta, media_type="image/png")


# ===========================================================================
# Eventos (programación)
# ===========================================================================
def _evento_out(e: Evento) -> dict:
    return schemas.EventoOut.model_validate(e).model_dump(mode="json")


@app.get("/api/eventos", response_model=list[schemas.EventoOut], tags=["eventos"])
async def listar_eventos(
    fecha: Optional[date] = Query(None),
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    solo_activos: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.EventoOut]:
    stmt = select(Evento)
    if fecha:
        stmt = stmt.where(Evento.fecha == fecha)
    if desde:
        stmt = stmt.where(Evento.fecha >= desde)
    if hasta:
        stmt = stmt.where(Evento.fecha <= hasta)
    if solo_activos:
        stmt = stmt.where(Evento.activo.is_(True))
    stmt = stmt.order_by(Evento.fecha.asc(), Evento.hora_inicio.asc()).limit(400)
    eventos = (await db.scalars(stmt)).all()
    return [schemas.EventoOut.model_validate(e) for e in eventos]


@app.get("/api/eventos/activo", response_model=Optional[schemas.EventoOut], tags=["eventos"])
async def evento_activo(
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> Optional[schemas.EventoOut]:
    ev = await evento_en_bloque(db, ahora())
    return schemas.EventoOut.model_validate(ev) if ev else None


@app.post("/api/eventos", response_model=schemas.EventoOut, status_code=201, tags=["eventos"])
async def crear_evento(
    datos: schemas.EventoCreate,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EventoOut:
    if usuario.rol != ROL_DIRECTORA:
        if not datos.es_espontaneo:
            raise HTTPException(
                status_code=403,
                detail="Los administrativos solo pueden crear eventos espontáneos.",
            )
        if datos.fecha != hoy():
            raise HTTPException(
                status_code=403,
                detail="Un administrativo solo puede crear eventos espontáneos para hoy.",
            )

    repetido = await evento_duplicado(db, datos.fecha, datos.titulo, datos.hora_inicio)
    if repetido is not None:
        raise HTTPException(status_code=409, detail=_mensaje_duplicado(repetido))

    evento = Evento(
        titulo=datos.titulo,
        fecha=datos.fecha,
        hora_inicio=datos.hora_inicio,
        hora_fin=datos.hora_fin,
        tolerancia_minutos=datos.tolerancia_minutos,
        es_espontaneo=datos.es_espontaneo,
        activo=datos.activo,
        creado_por_id=usuario.id,
        creado_en=ahora(),
    )
    db.add(evento)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        # Si fue el duplicado (nombre + hora), se avisa con el evento encontrado.
        repetido = await evento_duplicado(db, datos.fecha, datos.titulo, datos.hora_inicio)
        if repetido is not None:
            raise HTTPException(status_code=409, detail=_mensaje_duplicado(repetido))
        raise HTTPException(status_code=409, detail="No se pudo crear el evento.")
    await db.refresh(evento)
    return schemas.EventoOut.model_validate(evento)


@app.post(
    "/api/eventos/recurrente",
    response_model=dict,
    status_code=201,
    tags=["eventos"],
)
async def crear_eventos_recurrentes(
    datos: schemas.EventoRecurrente,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_directora),
) -> dict:
    """Genera una instancia por cada día seleccionado dentro del rango."""
    grupo_id = utils_qr.nuevo_qr_token().replace("DOC-", "SER-")
    creados: list[int] = []
    # Se permite solapamiento con otros horarios (eventos en paralelo), pero no
    # repetir un evento con el mismo nombre y hora en la misma fecha.
    omitidos = 0

    actual = datos.desde
    while actual <= datos.hasta:
        if actual.weekday() in datos.dias:
            repetido = await evento_duplicado(db, actual, datos.titulo, datos.hora_inicio)
            if repetido is not None:
                omitidos += 1
                actual += timedelta(days=1)
                continue
            evento = Evento(
                titulo=datos.titulo,
                fecha=actual,
                hora_inicio=datos.hora_inicio,
                hora_fin=datos.hora_fin,
                tolerancia_minutos=datos.tolerancia_minutos,
                es_espontaneo=False,
                activo=True,
                grupo_id=grupo_id,
                creado_por_id=usuario.id,
                creado_en=ahora(),
            )
            db.add(evento)
            creados.append(1)
        actual += timedelta(days=1)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Error al generar la programación.")

    return {
        "ok": True,
        "grupo_id": grupo_id,
        "generados": len(creados),
        "omitidos_por_duplicado": omitidos,
        "mensaje": (
            f"Se generaron {len(creados)} eventos."
            + (
                f" {omitidos} fechas omitidas por ya existir un evento con el mismo nombre y hora."
                if omitidos
                else ""
            )
        ),
    }


@app.put("/api/eventos/{evento_id}", response_model=schemas.EventoOut, tags=["eventos"])
async def editar_evento(
    evento_id: int,
    datos: schemas.EventoUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.EventoOut:
    evento = await db.get(Evento, evento_id)
    if evento is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado.")

    cambios = datos.model_dump(exclude_unset=True)
    nueva_fecha = cambios.get("fecha", evento.fecha)
    nuevo_inicio = cambios.get("hora_inicio", evento.hora_inicio)
    nuevo_fin = cambios.get("hora_fin", evento.hora_fin)
    if nuevo_fin <= nuevo_inicio:
        raise HTTPException(status_code=400, detail="La hora de fin debe ser posterior al inicio.")

    nuevo_titulo = cambios.get("titulo", evento.titulo)
    repetido = await evento_duplicado(
        db, nueva_fecha, nuevo_titulo, nuevo_inicio, ignorar_id=evento.id
    )
    if repetido is not None:
        raise HTTPException(status_code=409, detail=_mensaje_duplicado(repetido))

    for campo, valor in cambios.items():
        setattr(evento, campo, valor)
    await db.commit()
    await db.refresh(evento)
    return schemas.EventoOut.model_validate(evento)


@app.put("/api/eventos/{evento_id}/estado", response_model=schemas.EventoOut, tags=["eventos"])
async def alternar_evento(
    evento_id: int,
    datos: schemas.EventoEstadoIn,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.EventoOut:
    """Desactivar una fecha concreta = día libre / feriado (se puede reactivar)."""
    evento = await db.get(Evento, evento_id)
    if evento is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado.")
    evento.activo = datos.activo
    await db.commit()
    await db.refresh(evento)
    return schemas.EventoOut.model_validate(evento)


@app.delete("/api/eventos/{evento_id}", tags=["eventos"])
async def eliminar_evento(
    evento_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    evento = await db.get(Evento, evento_id)
    if evento is None:
        raise HTTPException(status_code=404, detail="Evento no encontrado.")
    await db.delete(evento)
    await db.commit()
    return {"ok": True, "mensaje": "Evento eliminado."}


@app.delete("/api/eventos/serie/{grupo_id}", tags=["eventos"])
async def eliminar_serie(
    grupo_id: str,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    eventos = (
        await db.scalars(select(Evento).where(Evento.grupo_id == grupo_id))
    ).all()
    if not eventos:
        raise HTTPException(status_code=404, detail="Programación no encontrada.")
    for ev in eventos:
        await db.delete(ev)
    await db.commit()
    return {"ok": True, "mensaje": f"Se eliminaron {len(eventos)} eventos de la serie."}


@app.delete("/api/eventos/fecha/{fecha}", tags=["eventos"])
async def liberar_fecha(
    fecha: date,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    """Marca todos los eventos de una fecha como inactivos (feriado / día libre)."""
    eventos = (
        await db.scalars(select(Evento).where(Evento.fecha == fecha, Evento.activo.is_(True)))
    ).all()
    for ev in eventos:
        ev.activo = False
    await db.commit()
    return {
        "ok": True,
        "mensaje": f"Se liberaron {len(eventos)} eventos del {fecha.strftime('%d/%m/%Y')}.",
    }


# ===========================================================================
# Asistencias
# ===========================================================================
def _calcular_llegada(momento: datetime, evento: Evento) -> tuple[time, str, str]:
    """Reglas de negocio de la llegada.

    1. Antes de hora_inicio  -> hora_computable = hora_inicio  · PUNTUAL
    2. Entre inicio e inicio+tolerancia -> hora_computable = real · PUNTUAL
    3. Después de la tolerancia -> hora_computable = real · TARDANZA
    """
    momento = momento.replace(microsecond=0)
    inicio_dt = datetime.combine(momento.date(), evento.hora_inicio)
    limite_dt = inicio_dt + timedelta(minutes=evento.tolerancia_minutos or 0)

    if momento < inicio_dt:
        return evento.hora_inicio, ESTADO_PUNTUAL, "Ingreso anticipado: se computa como hora de inicio."
    if momento <= limite_dt:
        return momento.time(), ESTADO_PUNTUAL, "Dentro de la tolerancia."
    return momento.time(), ESTADO_TARDANZA, (
        f"Superó la tolerancia de {evento.tolerancia_minutos} minutos."
    )


async def _fila_asistencia(a: Asistencia, n: int) -> schemas.AsistenciaOut:
    out = schemas.AsistenciaOut(
        id=a.id,
        evento_id=a.evento_id,
        docente_id=a.docente_id,
        hora_escaneo_real=a.hora_escaneo_real,
        hora_computable=a.hora_computable,
        hora_fin_efectiva=a.hora_fin_efectiva,
        motivo_ajuste=a.motivo_ajuste or "",
        evento_hora_inicio=a.evento.hora_inicio if a.evento else None,
        evento_hora_fin=a.evento.hora_fin if a.evento else None,
        pagado=bool(a.pagado),
        estado=a.estado,  # type: ignore[arg-type]
        n_llegada=n,
        fecha=a.hora_escaneo_real.date(),
        evento_titulo=a.evento.titulo if a.evento else "",
        docente_nombre=a.docente.nombre_completo if a.docente else "",
        docente_foto=a.docente.foto_path if a.docente else "",
        docente_especialidad=a.docente.especialidad if a.docente else "",
        registrado_por=a.registrado_por.nombre if a.registrado_por else "—",
    )
    return out


@app.post("/api/asistencias/escaneo", response_model=schemas.EscaneoOut, tags=["asistencias"])
async def escanear_qr(
    datos: schemas.EscaneoIn,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EscaneoOut:
    token = datos.qr_token.strip()
    # Acepta el token crudo o la URL pública codificada en el QR
    if "token=" in token:
        token = token.split("token=")[-1].split("&")[0].strip()
    token = token.upper()

    docente = await db.scalar(select(Docente).where(Docente.qr_token == token))
    if docente is None or not docente.activo:
        raise HTTPException(
            status_code=404,
            detail="Código QR no reconocido o docente inactivo. Verifica con Dirección.",
        )

    momento = ahora()
    if datos.evento_id:
        evento = await db.get(Evento, datos.evento_id)
        if evento is None or not evento.activo:
            raise HTTPException(status_code=404, detail="El evento seleccionado ya no está disponible.")
        # Solo se registra en eventos que aún no han cerrado: una vez pasada la
        # hora de fin el bloque queda cerrado y no admite ingresos nuevos.
        cierre = datetime.combine(evento.fecha, evento.hora_fin)
        if momento >= cierre:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"«{evento.titulo}» cerró a las {evento.hora_fin.strftime('%H:%M')} "
                    "y ya no admite ingresos."
                ),
            )
    else:
        evento = await evento_en_bloque(db, momento)
        if evento is None:
            raise HTTPException(
                status_code=400,
                detail="No hay un bloque horario activo en este momento.",
            )

    # Anti-duplicado por (evento, docente)
    existente = await db.scalar(
        select(Asistencia).where(
            Asistencia.evento_id == evento.id,
            Asistencia.docente_id == docente.id,
        )
    )
    if existente is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{docente.nombre_completo} ya registró su ingreso a las "
                f"{existente.hora_escaneo_real.strftime('%H:%M:%S')} "
                f"({existente.estado.lower()})."
            ),
        )

    computable, estado, detalle = _calcular_llegada(momento, evento)
    asistencia = Asistencia(
        evento_id=evento.id,
        docente_id=docente.id,
        registrado_por_id=usuario.id,
        hora_escaneo_real=momento,
        hora_computable=computable,
        estado=estado,
        detalle=detalle,
        creado_en=ahora(),
    )
    db.add(asistencia)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        # Carrera entre dos escaneos simultáneos: volvemos a consultar
        existente = await db.scalar(
            select(Asistencia).where(
                Asistencia.evento_id == evento.id,
                Asistencia.docente_id == docente.id,
            )
        )
        if existente is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{docente.nombre_completo} ya registró su ingreso a las "
                    f"{existente.hora_escaneo_real.strftime('%H:%M:%S')}."
                ),
            )
        raise HTTPException(status_code=500, detail="No se pudo registrar la asistencia.")

    # Recarga explícita con sus relaciones (evita lazy-load en contexto async)
    asistencia = await db.scalar(
        select(Asistencia)
        .options(
            joinedload(Asistencia.docente),
            joinedload(Asistencia.evento),
            joinedload(Asistencia.registrado_por),
        )
        .where(Asistencia.id == asistencia.id)
    )
    n = await _contar_llegadas(db, evento.id, asistencia.hora_escaneo_real)

    mensaje = (
        "Registro PUNTUAL"
        if estado == ESTADO_PUNTUAL
        else f"Registro con TARDANZA ({detalle})"
    )
    return schemas.EscaneoOut(
        ok=True,
        mensaje=mensaje,
        asistencia=await _fila_asistencia(asistencia, n),
        docente=schemas.DocenteOut.model_validate(docente),
        evento=schemas.EventoOut.model_validate(evento),
    )


async def _contar_llegadas(db: AsyncSession, evento_id: int, hasta: datetime) -> int:
    total = (
        await db.scalar(
            select(func.count())
            .select_from(Asistencia)
            .where(
                Asistencia.evento_id == evento_id,
                Asistencia.hora_escaneo_real <= hasta,
            )
        )
    ) or 0
    return total


async def _consultar_asistencias(
    db: AsyncSession,
    desde: date,
    hasta: date,
    docente_id: int | None,
    evento_id: int | None,
) -> list[Asistencia]:
    stmt = (
        select(Asistencia)
        .join(Evento, Asistencia.evento_id == Evento.id)
        .where(Evento.fecha >= desde, Evento.fecha <= hasta)
        .order_by(Asistencia.hora_escaneo_real.asc(), Asistencia.id.asc())
    )
    if docente_id:
        stmt = stmt.where(Asistencia.docente_id == docente_id)
    if evento_id:
        stmt = stmt.where(Asistencia.evento_id == evento_id)
    return list((await db.scalars(stmt)).all())


@app.get("/api/asistencias", response_model=list[schemas.AsistenciaOut], tags=["asistencias"])
async def listar_asistencias(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    docente_id: Optional[int] = Query(None),
    evento_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.AsistenciaOut]:
    fecha_desde = desde or hoy()
    fecha_hasta = hasta or hoy()
    # El administrativo solo consulta el día en curso
    if usuario.rol != ROL_DIRECTORA:
        fecha_desde = fecha_hasta = hoy()

    registros = await _consultar_asistencias(
        db, fecha_desde, fecha_hasta, docente_id, evento_id
    )
    return [await _fila_asistencia(a, i + 1) for i, a in enumerate(registros)]


@app.get("/api/asistencias/export", tags=["asistencias"])
async def exportar_excel(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    docente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> Response:
    fecha_desde = desde or hoy()
    fecha_hasta = hasta or hoy()
    if usuario.rol != ROL_DIRECTORA:
        fecha_desde = fecha_hasta = hoy()

    registros = await _consultar_asistencias(db, fecha_desde, fecha_hasta, docente_id, None)

    filas = []
    for i, a in enumerate(registros):
        filas.append(
            {
                "n_llegada": i + 1,
                "fecha": a.hora_escaneo_real.date(),
                "evento": a.evento.titulo if a.evento else "",
                "docente": a.docente.nombre_completo if a.docente else "",
                "hora_real": a.hora_escaneo_real,
                "hora_computable": a.hora_computable,
                "estado": a.estado,
                "registrado_por": a.registrado_por.nombre if a.registrado_por else "—",
            }
        )

    periodo = (
        "Todo el histórico"
        if (desde or hasta)
        else f"Día {fecha_desde.strftime('%d/%m/%Y')}"
    )
    contenido = await run_in_threadpool(
        utils_excel.exportar_asistencias, filas, "Asistencias docentes", periodo
    )
    nombre = f"asistencias_{fecha_desde.strftime('%Y%m%d')}"
    if fecha_hasta != fecha_desde:
        nombre += f"_a_{fecha_hasta.strftime('%Y%m%d')}"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}.xlsx"',
            "Content-Length": str(len(contenido)),
        },
    )


@app.patch("/api/asistencias/{asistencia_id}/hora-fin", response_model=schemas.AsistenciaOut, tags=["asistencias"])
async def ajustar_hora_fin_asistencia(
    asistencia_id: int,
    datos: schemas.AsistenciaHoraFinIn,
    db: AsyncSession = Depends(get_db),
    _usuario: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.AsistenciaOut:
    asistencia = await db.scalar(
        select(Asistencia)
        .options(
            joinedload(Asistencia.docente),
            joinedload(Asistencia.evento),
            joinedload(Asistencia.registrado_por),
        )
        .where(Asistencia.id == asistencia_id)
    )
    if asistencia is None:
        raise HTTPException(status_code=404, detail="Registro de asistencia no encontrado.")
    if asistencia.pagado:
        raise HTTPException(
            status_code=409,
            detail="No se puede modificar la hora de salida de una asistencia que ya fue pagada.",
        )

    evento = asistencia.evento
    if evento is None:
        raise HTTPException(status_code=404, detail="Evento asociado no encontrado.")

    if datos.hora_fin_efectiva is not None:
        if not (evento.hora_inicio < datos.hora_fin_efectiva <= evento.hora_fin):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"La hora de salida efectiva debe ser mayor que el inicio "
                    f"({evento.hora_inicio.strftime('%H:%M')}) y no superar el fin "
                    f"({evento.hora_fin.strftime('%H:%M')})."
                ),
            )
        if datos.hora_fin_efectiva <= asistencia.hora_computable:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"La hora de salida efectiva debe ser posterior a la hora computable de ingreso "
                    f"({asistencia.hora_computable.strftime('%H:%M')})."
                ),
            )
        asistencia.hora_fin_efectiva = datos.hora_fin_efectiva
        asistencia.motivo_ajuste = datos.motivo_ajuste.strip() or None
    else:
        asistencia.hora_fin_efectiva = None
        asistencia.motivo_ajuste = None

    await db.commit()
    await db.refresh(asistencia)
    n = await _contar_llegadas(db, evento.id, asistencia.hora_escaneo_real)
    return await _fila_asistencia(asistencia, n)


@app.delete("/api/asistencias/{asistencia_id}", tags=["asistencias"])
async def eliminar_asistencia(
    asistencia_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    asistencia = await db.get(Asistencia, asistencia_id)
    if asistencia is None:
        raise HTTPException(status_code=404, detail="Registro no encontrado.")
    await db.delete(asistencia)
    await db.commit()
    return {"ok": True, "mensaje": "Registro eliminado."}


# ===========================================================================
# Pagos de docentes
# ===========================================================================
async def _calcular_pagos(
    db: AsyncSession,
    fecha_desde: date,
    fecha_hasta: date,
    docente_id: int | None = None,
) -> dict:
    """Calcula el detalle y el resumen de pagos del rango indicado."""
    stmt = (
        select(Asistencia)
        .join(Evento, Asistencia.evento_id == Evento.id)
        .where(Evento.fecha >= fecha_desde, Evento.fecha <= fecha_hasta)
        .order_by(
            Evento.fecha.asc(),
            Evento.hora_inicio.asc(),
            Asistencia.hora_escaneo_real.asc(),
        )
    )
    if docente_id:
        stmt = stmt.where(Asistencia.docente_id == docente_id)
    asistencias = (await db.scalars(stmt)).all()

    detalle: list[dict] = []
    resumen: dict[int, dict] = {}

    for a in asistencias:
        evento = a.evento
        docente = a.docente
        if evento is None or docente is None:
            continue

        pago = pagos_calc.calcular_pago(
            docente.tarifa_por_hora,
            evento,
            a.hora_escaneo_real,
            hora_fin_efectiva=a.hora_fin_efectiva,
        )
        porcentaje = float(pago.descuento_porcentaje)

        detalle.append(
            {
                "asistencia_id": a.id,
                "fecha": evento.fecha,
                "evento_id": evento.id,
                "evento_titulo": evento.titulo,
                "hora_inicio": evento.hora_inicio,
                "hora_fin": evento.hora_fin,
                "hora_fin_efectiva": a.hora_fin_efectiva,
                "motivo_ajuste": a.motivo_ajuste or "",
                "duracion_minutos": pago.duracion_minutos,
                "tolerancia_minutos": evento.tolerancia_minutos or 0,
                "hora_escaneo_real": a.hora_escaneo_real,
                "estado": a.estado,
                "minutos_tarde": pago.minutos_tarde,
                "tarifa_por_hora": float(docente.tarifa_por_hora or 0),
                "bruto": float(pago.bruto),
                "descuento": float(pago.descuento),
                "descuento_porcentaje": porcentaje,
                "neto": float(pago.neto),
                "docente_id": docente.id,
                "docente_nombre": docente.nombre_completo,
                "docente_foto": docente.foto_path,
                "pagado": bool(a.pagado),
                "pago_id": a.pago_id,
                "fecha_pago": a.pago.fecha_pago if a.pago else None,
            }
        )

        r = resumen.setdefault(
            docente.id,
            {
                "docente_id": docente.id,
                "nombre": docente.nombre_completo,
                "especialidad": docente.especialidad,
                "foto_path": docente.foto_path,
                "tarifa_por_hora": float(docente.tarifa_por_hora or 0),
                "asistencias": 0,
                "puntuales": 0,
                "tardanzas": 0,
                "minutos_tarde": 0,
                "bruto": Decimal("0"),
                "descuento": Decimal("0"),
                "neto": Decimal("0"),
                "pagado": Decimal("0"),
                "fecha_pago": None,
            },
        )
        r["asistencias"] += 1
        if a.estado == ESTADO_PUNTUAL:
            r["puntuales"] += 1
        else:
            r["tardanzas"] += 1
        r["minutos_tarde"] += pago.minutos_tarde
        r["bruto"] += pago.bruto
        r["descuento"] += pago.descuento
        r["neto"] += pago.neto
        if a.pagado:
            # El monto se congela al momento de pagar: si después cambia la
            # tarifa o el horario del evento, lo ya pagado no se reescribe.
            r["pagado"] += (
                Decimal(str(a.monto_pagado)) if a.monto_pagado is not None else pago.neto
            )
            if a.pago and (r["fecha_pago"] is None or a.pago.fecha_pago > r["fecha_pago"]):
                r["fecha_pago"] = a.pago.fecha_pago

    filas_resumen: list[dict] = []
    for r in resumen.values():
        bruto = r["bruto"]
        descuento = r["descuento"]
        neto = float(r["neto"])
        pagado = float(r["pagado"])
        r["bruto"] = float(bruto)
        r["descuento"] = float(descuento)
        r["neto"] = neto
        r["pagado"] = pagado
        # Lo que aún no se ha pagado es el saldo pendiente del docente.
        r["pendiente"] = round(max(0.0, neto - pagado), 2)
        r["todo_pagado"] = neto > 0 and r["pendiente"] <= 0
        r["descuento_porcentaje"] = (
            round(float(descuento / bruto * Decimal(100)), 2) if bruto > 0 else 0.0
        )
        filas_resumen.append(r)

    filas_resumen.sort(key=lambda x: x["nombre"].lower())

    total_bruto = sum((Decimal(str(x["bruto"])) for x in filas_resumen), Decimal("0"))
    total_descuento = sum((Decimal(str(x["descuento"])) for x in filas_resumen), Decimal("0"))
    total_neto = sum((Decimal(str(x["neto"])) for x in filas_resumen), Decimal("0"))
    total_pagado = sum((Decimal(str(x["pagado"])) for x in filas_resumen), Decimal("0"))

    totales = {
        "asistencias": len(detalle),
        "docentes": len(filas_resumen),
        "docentes_sin_tarifa": sum(1 for x in filas_resumen if x["tarifa_por_hora"] <= 0),
        "bruto": float(total_bruto),
        "descuento": float(total_descuento),
        "neto": float(total_neto),
        "pagado": float(total_pagado),
        # Nunca negativo: si la tarifa bajó después de pagar, el excedente no es
        # un saldo a favor que deba mostrarse como negativo.
        "pendiente": round(max(0.0, float(total_neto - total_pagado)), 2),
    }

    # Pagos registrados cuyo periodo se cruce con el rango consultado. Se filtra
    # por el periodo que cubren (no por la fecha en que se registraron): pagar
    # noviembre el 2 de diciembre debe seguir viéndose al consultar noviembre.
    stmt_pagos = (
        select(PagoDocente)
        .where(
            PagoDocente.periodo_desde <= fecha_hasta,
            PagoDocente.periodo_hasta >= fecha_desde,
        )
        .order_by(PagoDocente.fecha_pago.desc())
    )
    if docente_id:
        stmt_pagos = stmt_pagos.where(PagoDocente.docente_id == docente_id)
    pagos = (await db.scalars(stmt_pagos)).unique().all()
    registros = [
        {
            "id": p.id,
            "docente_id": p.docente_id,
            "docente_nombre": p.docente.nombre_completo if p.docente else "",
            "periodo_desde": p.periodo_desde,
            "periodo_hasta": p.periodo_hasta,
            "asistencias": p.asistencias,
            "bruto": float(p.bruto or 0),
            "descuento": float(p.descuento or 0),
            "neto": float(p.neto or 0),
            "fecha_pago": p.fecha_pago,
            "nota": p.nota or "",
            "registrado_por": p.registrado_por.nombre if p.registrado_por else "",
        }
        for p in pagos
    ]

    return {
        "detalle": detalle,
        "resumen": filas_resumen,
        "totales": totales,
        "pagos": registros,
    }


def _rango_de_pagos(desde: Optional[date], hasta: Optional[date]) -> tuple[date, date]:
    fecha_desde = desde or hoy().replace(day=1)
    fecha_hasta = hasta or hoy()
    if fecha_desde > fecha_hasta:
        raise HTTPException(
            status_code=400,
            detail="La fecha inicial no puede ser posterior a la fecha final.",
        )
    return fecha_desde, fecha_hasta


@app.get("/api/pagos", response_model=schemas.PagoOut, tags=["pagos"])
async def obtener_pagos(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    docente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.PagoOut:
    """Pago de docentes según asistencia, tarifa por hora y tardanza.

    Por defecto calcula el mes en curso. Solo la Dirección puede consultarlo.
    """
    fecha_desde, fecha_hasta = _rango_de_pagos(desde, hasta)
    datos = await _calcular_pagos(db, fecha_desde, fecha_hasta, docente_id)
    return schemas.PagoOut(
        desde=fecha_desde,
        hasta=fecha_hasta,
        totales=schemas.PagoTotalesOut(**datos["totales"]),
        resumen=[schemas.PagoDocenteOut(**f) for f in datos["resumen"]],
        detalle=[schemas.PagoDetalleOut(**f) for f in datos["detalle"]],
        pagos=[schemas.PagoRegistroOut(**p) for p in datos["pagos"]],
    )


@app.post("/api/pagos/pagar", response_model=schemas.PagoRegistroOut, tags=["pagos"])
async def registrar_pago(
    datos: schemas.PagoIn,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_directora),
) -> schemas.PagoRegistroOut:
    """Registra el pago de las asistencias pendientes de un docente en un rango.

    Las asistencias incluidas quedan marcadas como pagadas y dejan de sumar al
    saldo pendiente. Si el docente ya no tiene asistencias sin pagar en el rango,
    la API responde 400.
    """
    docente = await db.get(Docente, datos.docente_id)
    if docente is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    calculo = await _calcular_pagos(db, datos.desde, datos.hasta, datos.docente_id)
    pendientes = [d for d in calculo["detalle"] if not d["pagado"]]
    if not pendientes:
        raise HTTPException(
            status_code=400,
            detail="No hay asistencias pendientes de pago en ese rango para este docente.",
        )

    bruto = sum((Decimal(str(d["bruto"])) for d in pendientes), Decimal("0"))
    descuento = sum((Decimal(str(d["descuento"])) for d in pendientes), Decimal("0"))
    neto = sum((Decimal(str(d["neto"])) for d in pendientes), Decimal("0"))

    pago = PagoDocente(
        docente_id=datos.docente_id,
        periodo_desde=datos.desde,
        periodo_hasta=datos.hasta,
        asistencias=len(pendientes),
        bruto=float(round(bruto, 2)),
        descuento=float(round(descuento, 2)),
        neto=float(round(neto, 2)),
        fecha_pago=ahora(),
        registrado_por_id=usuario.id,
    )
    db.add(pago)
    await db.flush()

    ids = [d["asistencia_id"] for d in pendientes]
    # Neto calculado hoy por cada asistencia: queda congelado en ella.
    montos = {d["asistencia_id"]: d["neto"] for d in pendientes}
    asistencias = (await db.scalars(select(Asistencia).where(Asistencia.id.in_(ids)))).all()
    for a in asistencias:
        a.pagado = True
        a.pago_id = pago.id
        a.monto_pagado = montos.get(a.id)

    await db.commit()
    await db.refresh(pago)

    return schemas.PagoRegistroOut(
        id=pago.id,
        docente_id=pago.docente_id,
        docente_nombre=docente.nombre_completo,
        periodo_desde=pago.periodo_desde,
        periodo_hasta=pago.periodo_hasta,
        asistencias=pago.asistencias,
        bruto=float(pago.bruto or 0),
        descuento=float(pago.descuento or 0),
        neto=float(pago.neto or 0),
        fecha_pago=pago.fecha_pago,
        nota=pago.nota or "",
    )


@app.delete("/api/pagos/{pago_id}", tags=["pagos"])
async def anular_pago(
    pago_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    """Anula un pago: sus asistencias vuelven a quedar como pendientes."""
    pago = await db.get(PagoDocente, pago_id)
    if pago is None:
        raise HTTPException(status_code=404, detail="Pago no encontrado.")

    asistencias = (
        await db.scalars(select(Asistencia).where(Asistencia.pago_id == pago_id))
    ).all()
    for a in asistencias:
        a.pagado = False
        a.pago_id = None
        a.monto_pagado = None

    await db.delete(pago)
    await db.commit()
    return {
        "ok": True,
        "mensaje": f"Pago anulado. {len(asistencias)} asistencia(s) vuelven a estar pendientes.",
    }


@app.get("/api/pagos/export", tags=["pagos"])
async def exportar_pagos_excel(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    docente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> Response:
    """Exporta el cálculo de pagos a un .xlsx con resumen por docente y detalle."""
    fecha_desde, fecha_hasta = _rango_de_pagos(desde, hasta)
    datos = await _calcular_pagos(db, fecha_desde, fecha_hasta, docente_id)

    periodo = f"{fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}"
    contenido = await run_in_threadpool(
        utils_excel.exportar_pagos,
        datos["resumen"],
        datos["detalle"],
        periodo,
        datos["pagos"],
    )
    nombre = f"pagos_{fecha_desde.strftime('%Y%m%d')}"
    if fecha_hasta != fecha_desde:
        nombre += f"_a_{fecha_hasta.strftime('%Y%m%d')}"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}.xlsx"',
            "Content-Length": str(len(contenido)),
        },
    )


# ===========================================================================
# Usuarios (solo Directora)
# ===========================================================================
@app.get("/api/usuarios", response_model=list[schemas.UsuarioOut], tags=["usuarios"])
async def listar_usuarios(
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> list[schemas.UsuarioOut]:
    usuarios = (await db.scalars(select(Usuario).order_by(Usuario.id.asc()))).all()
    return [schemas.UsuarioOut.model_validate(u) for u in usuarios]


@app.post("/api/usuarios", response_model=schemas.UsuarioOut, status_code=201, tags=["usuarios"])
async def crear_usuario(
    datos: schemas.UsuarioCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.UsuarioOut:
    email = datos.email.lower().strip()
    if not await _email_disponible(db, email):
        raise HTTPException(status_code=409, detail="Ese email ya está registrado.")
    usuario = Usuario(
        nombre=datos.nombre.strip(),
        email=email,
        password_hash=await run_in_threadpool(hash_password, datos.password),
        # La única cuenta con acceso total es la de Dirección: las demás son
        # siempre Secretaría/Administrativo.
        rol=ROL_ADMIN,
        activo=datos.activo,
        creado_en=ahora(),
    )
    db.add(usuario)
    await db.commit()
    await db.refresh(usuario)
    return schemas.UsuarioOut.model_validate(usuario)


@app.put("/api/usuarios/{usuario_id}", response_model=schemas.UsuarioOut, tags=["usuarios"])
async def editar_usuario(
    usuario_id: int,
    datos: schemas.UsuarioUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.UsuarioOut:
    usuario = await db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    cambios = datos.model_dump(exclude_unset=True)
    # El rol no se edita: solo la cuenta de Dirección tiene acceso total y las
    # demás son siempre Secretaría/Administrativo.
    cambios.pop("rol", None)
    if usuario.rol == ROL_DIRECTORA and cambios.get("activo") is False:
        raise HTTPException(
            status_code=409,
            detail="La cuenta de Dirección no se puede desactivar.",
        )
    if "email" in cambios and cambios["email"]:
        email = str(cambios["email"]).lower().strip()
        if not await _email_disponible(db, email, ignorar_usuario_id=usuario_id):
            raise HTTPException(status_code=409, detail="Ese email ya está registrado.")
        cambios["email"] = email
    password = cambios.pop("password", None)
    for campo, valor in cambios.items():
        setattr(usuario, campo, valor)
    if password:
        usuario.password_hash = await run_in_threadpool(hash_password, password)
    await db.commit()
    await db.refresh(usuario)
    return schemas.UsuarioOut.model_validate(usuario)


@app.delete("/api/usuarios/{usuario_id}", tags=["usuarios"])
async def desactivar_usuario(
    usuario_id: int,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_directora),
) -> dict:
    objetivo = await db.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    if objetivo.rol == ROL_DIRECTORA:
        raise HTTPException(
            status_code=409,
            detail="La cuenta de Dirección no se puede eliminar ni desactivar.",
        )
    if objetivo.id == usuario.id:
        raise HTTPException(status_code=400, detail="No puedes desactivar tu propia cuenta.")
    objetivo.activo = False
    await db.commit()
    return {"ok": True, "mensaje": f"{objetivo.nombre} quedó desactivado."}


@app.delete("/api/usuarios/{usuario_id}/eliminar", tags=["usuarios"])
async def eliminar_usuario(
    usuario_id: int,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario = Depends(requiere_directora),
) -> dict:
    """Eliminación permanente de una cuenta (solo Secretaría/Administrativo)."""
    objetivo = await db.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    if objetivo.rol == ROL_DIRECTORA:
        raise HTTPException(
            status_code=409,
            detail="La cuenta de Dirección no se puede eliminar.",
        )
    if objetivo.id == usuario.id:
        raise HTTPException(status_code=400, detail="No puedes eliminar tu propia cuenta.")
    nombre = objetivo.nombre
    await db.delete(objetivo)
    await db.commit()
    return {"ok": True, "mensaje": f"{nombre} fue eliminado permanentemente."}


# ===========================================================================
# Páginas
# ===========================================================================
@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def pagina_login(request: Request) -> HTMLResponse:
    respuesta = templates.TemplateResponse(
        "login.html", {"request": request, "title": "Iniciar sesión"}
    )
    respuesta.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    respuesta.headers["Pragma"] = "no-cache"
    respuesta.headers["Expires"] = "0"
    return respuesta


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def pagina_principal(request: Request) -> HTMLResponse:
    respuesta = templates.TemplateResponse(
        "index.html", {"request": request, "title": "Panel"}
    )
    respuesta.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    respuesta.headers["Pragma"] = "no-cache"
    respuesta.headers["Expires"] = "0"
    return respuesta


@app.get("/mi-credencial", response_class=HTMLResponse, include_in_schema=False)
async def pagina_credencial(
    request: Request,
    token: str = Query("", max_length=40),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Vista pública de consulta de credencial (la usan los docentes)."""
    docente = None
    if token:
        docente = await db.scalar(
            select(Docente).where(func.upper(Docente.qr_token) == token.strip().upper())
        )
    respuesta = templates.TemplateResponse(
        "credencial.html",
        {
            "request": request,
            "title": "Mi credencial",
            "token": token,
            "docente": docente,
            "encontrado": docente is not None,
        },
    )
    respuesta.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    respuesta.headers["Pragma"] = "no-cache"
    respuesta.headers["Expires"] = "0"
    return respuesta


@app.get("/manifest.json", include_in_schema=False)
async def manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
async def service_worker() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/logout", include_in_schema=False)
async def logout() -> RedirectResponse:
    respuesta = RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    respuesta.delete_cookie(COOKIE_NAME)
    return respuesta


# ===========================================================================
# Manejadores de error
# ===========================================================================
_ETIQUETAS_VALIDACION = {
    "missing": "falta este campo",
    "string_too_short": "es demasiado corto",
    "string_too_long": "es demasiado largo",
    "string_type": "debe ser texto",
    "int_parsing": "debe ser un número entero",
    "int_type": "debe ser un número entero",
    "int_parsing_size": "debe ser un número entero",
    "float_parsing": "debe ser un número",
    "bool_type": "debe ser verdadero o falso",
    "time_parsing": "no es una hora válida",
    "date_parsing": "no es una fecha válida",
    "datetime_parsing": "no es una fecha/hora válida",
    "date_from_datetime_parsing": "no es una fecha válida",
    "time_from_datetime_parsing": "no es una hora válida",
    "datetime_from_date_parsing": "no es una fecha/hora válida",
    "value_error": "el valor no es válido",
}


def _texto_validacion(errores: list[dict]) -> str:
    """Convierte los errores de Pydantic en un mensaje legible en español."""
    partes: list[str] = []
    for err in errores:
        loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query", "path")]
        campo = ".".join(loc) or "datos"
        tipo = str(err.get("type", ""))
        msg = str(err.get("msg", ""))
        # Los errores de nuestros validadores ya traen el texto en español.
        if tipo == "value_error" and msg:
            partes.append(msg.replace("Value error, ", ""))
            continue
        etiqueta = _ETIQUETAS_VALIDACION.get(tipo)
        if etiqueta is None:
            if str(msg).startswith("Input should be"):
                etiqueta = "no es un valor válido"
            else:
                partes.append(f"{campo}: {msg}")
                continue
        ctx = err.get("ctx") or {}
        if tipo == "string_too_short" and ctx.get("min_length"):
            etiqueta = f"debe tener al menos {ctx['min_length']} caracteres"
        elif tipo == "string_too_long" and ctx.get("max_length"):
            etiqueta = f"no puede superar {ctx['max_length']} caracteres"
        partes.append(f"{campo}: {etiqueta}")
    return "; ".join(partes) or "Los datos enviados no son válidos."


@app.exception_handler(RequestValidationError)
async def manejar_validacion(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """422 con un mensaje entendible + registro del cuerpo recibido (diagnóstico)."""
    texto = _texto_validacion(exc.errors())
    try:
        cuerpo = (await request.body()).decode("utf-8", "ignore")[:600]
        cuerpo = re.sub(r'("password"\s*:\s*)"[^"]*"', r'\1"***"', cuerpo, flags=re.IGNORECASE)
    except Exception:  # noqa: BLE001
        cuerpo = ""
    logger.warning(
        "Validación fallida en %s %s -> %s | body: %s",
        request.method,
        request.url.path,
        texto,
        cuerpo,
    )
    return JSONResponse(status_code=422, content={"detail": texto})


@app.exception_handler(HTTPException)
async def manejar_http(request: Request, exc: HTTPException) -> JSONResponse:
    acepta_html = "text/html" in request.headers.get("accept", "")
    if exc.status_code == 401 and acepta_html and not request.url.path.startswith("/api"):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=getattr(exc, "headers", None),
    )
