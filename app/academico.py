"""Rutas del Módulo Académico y Estudiantil (Dirección + Portal del Docente)."""

from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from starlette.concurrency import run_in_threadpool

from . import schemas, utils_excel, utils_qr
from .auth import (
    get_usuario_actual,
    requiere_cualquier_usuario,
    requiere_direccion_o_admin,
    requiere_directora,
    requiere_docente,
)
from .database import get_db
from .models import (
    DIAS_GRACIA_ESTUDIANTE,
    DIAS_LMV,
    DIAS_LUN_SAB,
    DIAS_MJS,
    ESTADO_EST_FALTA,
    ESTADO_EST_PRESENTE,
    ESTADO_EST_TARDANZA,
    ESTADO_MAT_MATRICULADO,
    ESTADO_MAT_PREEVALUACION,
    GRADOS_POR_NIVEL,
    NIVEL_PRIMARIA,
    NIVEL_SECUNDARIA,
    PROGRAMA_MATEMATICAS,
    PROGRAMA_NEUROKIDS,
    ROL_ADMIN,
    ROL_DIRECTORA,
    ROL_DOCENTE,
    VIGENCIA_CADUCADO,
    VIGENCIA_GRACIA,
    VIGENCIA_VIGENTE,
    AsignacionDocente,
    AsistenciaEstudiante,
    Calificacion,
    Docente,
    Estudiante,
    Examen,
    Horario,
    Modulo,
    ObservacionEstudiante,
    Usuario,
)

logger = logging.getLogger("asistencia.academico")
TZ = ZoneInfo(os.getenv("TZ_NAME", "America/Lima"))
BASE_DIR = Path(__file__).resolve().parent
EXAMENES_UPLOAD_DIR = BASE_DIR / "static" / "uploads" / "examenes"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

MSG_NEUROKIDS_SOLO_MATRICULA = (
    "El programa Neurokids solo gestiona matrículas; no registra asistencias ni exámenes de alumnos."
)
MSG_NEUROKIDS_SIN_MODULO = (
    "El programa Neurokids no utiliza módulos; asigna directamente al coach y horario."
)


def _asegurar_programa_matematicas(programa: str | None) -> None:
    if (programa or PROGRAMA_MATEMATICAS).strip().upper() == PROGRAMA_NEUROKIDS:
        raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SOLO_MATRICULA)


def _firma_archivo_valida(ext: str, cabecera: bytes) -> bool:
    """Verifica la firma mágica real del archivo subido para evitar ejecutables renombrados."""
    if ext == ".pdf":
        return cabecera.startswith(b"%PDF-")
    if ext in {".xlsx", ".docx"}:
        return cabecera.startswith(b"PK\x03\x04")
    if ext == ".doc":
        return cabecera.startswith(b"\xd0\xcf\x11\xe0")
    if ext == ".png":
        return cabecera.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return cabecera.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(cabecera) >= 12 and cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP"
    return False


router = APIRouter(tags=["academico"])


def ahora_lima() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None)


def hoy_lima() -> date:
    return ahora_lima().date()


# ---------------------------------------------------------------------------
# Regla de caducidad a los 30 días (expiración lógica, sin borrar historial)
# ---------------------------------------------------------------------------
def evaluar_vigencia(
    estudiante: Estudiante, fecha_ref: date | None = None
) -> tuple[str, int | None, bool]:
    """Devuelve (estado_vigencia, dias_gracia_restantes, permite_escaneo)."""
    ref = fecha_ref or hoy_lima()
    limite_gracia = estudiante.fecha_finalizacion + timedelta(days=DIAS_GRACIA_ESTUDIANTE)

    if ref > limite_gracia or not estudiante.qr_activo:
        return VIGENCIA_CADUCADO, 0, False
    if ref <= estudiante.fecha_finalizacion:
        return VIGENCIA_VIGENTE, None, True

    restantes = max(0, (limite_gracia - ref).days)
    return VIGENCIA_GRACIA, restantes, True


async def sincronizar_vigencia_estudiantes(db: AsyncSession) -> int:
    """Marca automáticamente qr_activo=False a quienes superaron los 30 días de gracia."""
    limite = hoy_lima() - timedelta(days=DIAS_GRACIA_ESTUDIANTE)
    res = await db.execute(
        update(Estudiante)
        .where(Estudiante.qr_activo.is_(True), Estudiante.fecha_finalizacion < limite)
        .values(qr_activo=False)
    )
    if res.rowcount:
        await db.commit()
    return int(res.rowcount or 0)


# ---------------------------------------------------------------------------
# Helpers de Vacantes en Vivo y Serializadores
# ---------------------------------------------------------------------------
def _grupos_de_dias(dias: str | None) -> tuple[bool, bool]:
    d = (dias or DIAS_LMV).upper()
    if d == DIAS_LUN_SAB:
        return True, True
    if d == DIAS_MJS:
        return False, True
    return True, False


async def _contar_ocupacion_asignaciones(
    db: AsyncSession, asignaciones: list[AsignacionDocente], fecha_ref: date | None = None
) -> dict[int, tuple[int, int]]:
    """Calcula (ocupacion_lmv, ocupacion_mjs) por asignación considerando LUN_SAB y horario_extra_id."""
    if not asignaciones:
        return {}
    ref = fecha_ref or hoy_lima()
    asig_ids = {a.id for a in asignaciones}
    hor_ids = {a.horario_id for a in asignaciones}

    estudiantes = (
        await db.scalars(
            select(Estudiante).where(
                Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
                Estudiante.fecha_finalizacion >= ref,
                Estudiante.qr_activo.is_(True),
                or_(
                    Estudiante.asignacion_id.in_(asig_ids),
                    Estudiante.horario_extra_id.in_(hor_ids),
                ),
            )
        )
    ).all()

    mapa: dict[int, list[int]] = {aid: [0, 0] for aid in asig_ids}
    por_hor_prog: dict[tuple[int, str], list[AsignacionDocente]] = {}
    for a in asignaciones:
        por_hor_prog.setdefault((a.horario_id, a.programa or PROGRAMA_MATEMATICAS), []).append(a)

    for est in estudiantes:
        if est.asignacion_id in mapa:
            lmv, mjs = _grupos_de_dias(est.dias_asistencia)
            if lmv:
                mapa[est.asignacion_id][0] += 1
            if mjs:
                mapa[est.asignacion_id][1] += 1

        if est.horario_extra_id is not None:
            cands = por_hor_prog.get(
                (est.horario_extra_id, est.programa or PROGRAMA_MATEMATICAS), []
            )
            destino = None
            for cand in cands:
                if cand.docente_id == est.docente_id and cand.id != est.asignacion_id:
                    destino = cand
                    break
            if destino is None:
                for cand in cands:
                    if cand.id != est.asignacion_id:
                        destino = cand
                        break
            if destino is not None and destino.id in mapa:
                lmv_e, mjs_e = _grupos_de_dias(est.dias_horario_extra or est.dias_asistencia)
                if lmv_e:
                    mapa[destino.id][0] += 1
                if mjs_e:
                    mapa[destino.id][1] += 1

    return {aid: (vals[0], vals[1]) for aid, vals in mapa.items()}


async def _contar_matriculados_activos(
    db: AsyncSession, asignacion_ids: list[int], fecha_ref: date | None = None
) -> dict[int, int]:
    """Un estudiante ocupa vacante solo si fecha_finalizacion >= hoy y qr_activo=True."""
    if not asignacion_ids:
        return {}
    asigs = (
        await db.scalars(select(AsignacionDocente).where(AsignacionDocente.id.in_(asignacion_ids)))
    ).all()
    ocup = await _contar_ocupacion_asignaciones(db, list(asigs), fecha_ref)
    return {aid: max(lmv, mjs) for aid, (lmv, mjs) in ocup.items()}


def _asignacion_out(
    asig: AsignacionDocente,
    matriculados: int,
    ocupacion_dias: tuple[int, int] | None = None,
) -> schemas.AsignacionOut:
    capacidad = int(asig.capacidad_maxima or 0)
    if ocupacion_dias is not None:
        oc_lmv, oc_mjs = ocupacion_dias
        matriculados = max(oc_lmv, oc_mjs)
    else:
        oc_lmv = oc_mjs = matriculados
    vacantes = max(0, capacidad - matriculados)
    vac_lmv = max(0, capacidad - oc_lmv)
    vac_mjs = max(0, capacidad - oc_mjs)
    if vacantes <= 0:
        semaforo = "ROJO"
    elif vacantes <= 3:
        semaforo = "AMBAR"
    else:
        semaforo = "VERDE"

    prog = asig.programa or (asig.modulo.programa if asig.modulo else PROGRAMA_MATEMATICAS)
    mod_nombre = (
        "Neurokids"
        if prog == PROGRAMA_NEUROKIDS
        else (asig.modulo.nombre if asig.modulo else "Sin módulo")
    )

    return schemas.AsignacionOut(
        id=asig.id,
        docente_id=asig.docente_id,
        docente_nombre=asig.docente.nombre_completo if asig.docente else "Sin docente",
        modulo_id=asig.modulo_id,
        modulo_nombre=mod_nombre,
        programa=prog,  # type: ignore[arg-type]
        nivel=asig.modulo.nivel if asig.modulo else NIVEL_PRIMARIA,  # type: ignore[arg-type]
        horario_id=asig.horario_id,
        horario_nombre=asig.horario.nombre if asig.horario else "",
        hora_inicio=asig.horario.hora_inicio if asig.horario else time(0, 0),
        hora_fin=asig.horario.hora_fin if asig.horario else time(0, 0),
        horario_texto=asig.horario.rango_texto if asig.horario else "",
        requiere_acta_recojo=bool(asig.horario.requiere_acta_recojo) if asig.horario else False,
        capacidad_maxima=capacidad,
        matriculados_actuales=matriculados,
        vacantes_disponibles=vacantes,
        ocupacion_lmv=oc_lmv,
        ocupacion_mjs=oc_mjs,
        vacantes_lmv=vac_lmv,
        vacantes_mjs=vac_mjs,
        semaforo=semaforo,  # type: ignore[arg-type]
        activo=bool(asig.activo),
    )


async def _contar_ocupacion_horarios_neurokids(
    db: AsyncSession, horarios: list[Horario], fecha_ref: date | None = None
) -> dict[int, tuple[int, int]]:
    """Calcula (ocupacion_lmv, ocupacion_mjs) de Neurokids directamente por horario_id."""
    if not horarios:
        return {}
    ref = fecha_ref or hoy_lima()
    hor_ids = {h.id for h in horarios}
    estudiantes = (
        await db.scalars(
            select(Estudiante).where(
                Estudiante.programa == PROGRAMA_NEUROKIDS,
                Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
                Estudiante.fecha_finalizacion >= ref,
                Estudiante.qr_activo.is_(True),
            )
        )
    ).all()
    mapa: dict[int, list[int]] = {hid: [0, 0] for hid in hor_ids}
    for est in estudiantes:
        prim_hid = est.horario_id or (est.asignacion.horario_id if est.asignacion else None)
        if prim_hid in mapa:
            lmv, mjs = _grupos_de_dias(est.dias_asistencia)
            if lmv:
                mapa[prim_hid][0] += 1
            if mjs:
                mapa[prim_hid][1] += 1
        if est.horario_extra_id in mapa:
            lmv_e, mjs_e = _grupos_de_dias(est.dias_horario_extra or est.dias_asistencia)
            if lmv_e:
                mapa[est.horario_extra_id][0] += 1
            if mjs_e:
                mapa[est.horario_extra_id][1] += 1
    return {hid: (v[0], v[1]) for hid, v in mapa.items()}


async def _validar_cupo_horario_neurokids(
    db: AsyncSession,
    horario_id: int,
    estudiante_actual: Estudiante | None = None,
    fecha_fin_objetivo: date | None = None,
    qr_activo_objetivo: bool = True,
    dias_objetivo: str = DIAS_LMV,
) -> Horario:
    hor = await db.get(Horario, horario_id)
    if hor is None or not hor.activo:
        raise HTTPException(
            status_code=404,
            detail="El horario seleccionado no existe o está inactivo.",
        )
    hoy_ref = hoy_lima()
    ocupara_cupo = bool(
        qr_activo_objetivo and (fecha_fin_objetivo is None or fecha_fin_objetivo >= hoy_ref)
    )
    if not ocupara_cupo:
        return hor

    ocup = await _contar_ocupacion_horarios_neurokids(db, [hor], hoy_ref)
    oc_lmv, oc_mjs = ocup.get(hor.id, (0, 0))
    if (
        estudiante_actual is not None
        and estudiante_actual.estado_matricula == ESTADO_MAT_MATRICULADO
        and (estudiante_actual.horario_id == horario_id or (estudiante_actual.asignacion and estudiante_actual.asignacion.horario_id == horario_id))
        and estudiante_actual.fecha_finalizacion >= hoy_ref
        and estudiante_actual.qr_activo
    ):
        prev_lmv, prev_mjs = _grupos_de_dias(estudiante_actual.dias_asistencia)
        if prev_lmv:
            oc_lmv = max(0, oc_lmv - 1)
        if prev_mjs:
            oc_mjs = max(0, oc_mjs - 1)

    cap = int(hor.capacidad_maxima or 20)
    req_lmv, req_mjs = _grupos_de_dias(dias_objetivo)
    if (req_lmv and oc_lmv >= cap) or (req_mjs and oc_mjs >= cap):
        raise HTTPException(
            status_code=409,
            detail="No quedan vacantes disponibles en este horario",
        )
    return hor


async def _validar_cupo_asignacion(
    db: AsyncSession,
    asignacion_id: int,
    estudiante_actual: Estudiante | None = None,
    fecha_fin_objetivo: date | None = None,
    qr_activo_objetivo: bool = True,
    dias_objetivo: str = DIAS_LMV,
) -> AsignacionDocente:
    asig = await db.get(AsignacionDocente, asignacion_id)
    if asig is None or not asig.activo:
        raise HTTPException(
            status_code=404,
            detail="La asignación de módulo y horario seleccionada no existe o está inactiva.",
        )

    hoy_ref = hoy_lima()
    ocupara_cupo = bool(
        qr_activo_objetivo and (fecha_fin_objetivo is None or fecha_fin_objetivo >= hoy_ref)
    )
    if not ocupara_cupo:
        return asig

    ocup = await _contar_ocupacion_asignaciones(db, [asig], hoy_ref)
    oc_lmv, oc_mjs = ocup.get(asig.id, (0, 0))
    if (
        estudiante_actual is not None
        and estudiante_actual.estado_matricula == ESTADO_MAT_MATRICULADO
        and estudiante_actual.asignacion_id == asignacion_id
        and estudiante_actual.fecha_finalizacion >= hoy_ref
        and estudiante_actual.qr_activo
    ):
        prev_lmv, prev_mjs = _grupos_de_dias(estudiante_actual.dias_asistencia)
        if prev_lmv:
            oc_lmv = max(0, oc_lmv - 1)
        if prev_mjs:
            oc_mjs = max(0, oc_mjs - 1)

    req_lmv, req_mjs = _grupos_de_dias(dias_objetivo)
    if (req_lmv and oc_lmv >= asig.capacidad_maxima) or (
        req_mjs and oc_mjs >= asig.capacidad_maxima
    ):
        raise HTTPException(
            status_code=409,
            detail="No quedan vacantes disponibles en este módulo y horario",
        )
    return asig


def _dias_asistencia_est(est: Estudiante) -> str:
    if (est.programa or PROGRAMA_MATEMATICAS) == PROGRAMA_MATEMATICAS:
        return DIAS_LUN_SAB
    return est.dias_asistencia or DIAS_LMV


def _es_avance_doble_est(est: Estudiante) -> bool:
    if est.es_avance_doble or est.horario_extra_id is not None:
        return True
    return (est.programa or PROGRAMA_MATEMATICAS) == PROGRAMA_NEUROKIDS and (
        est.dias_asistencia == DIAS_LUN_SAB
    )


def _estudiante_out(est: Estudiante, fecha_ref: date | None = None) -> schemas.EstudianteOut:
    vigencia, dias_restantes, permite = evaluar_vigencia(est, fecha_ref)
    horario_id_res = est.horario_id or (est.asignacion.horario_id if est.asignacion else None)
    estado_mat = est.estado_matricula or ESTADO_MAT_MATRICULADO
    if estado_mat == ESTADO_MAT_PREEVALUACION:
        permite = False
    return schemas.EstudianteOut(
        id=est.id,
        numero_matricula=est.numero_matricula,
        nombres=est.nombres,
        apellidos=est.apellidos,
        nombre_completo=est.nombre_completo,
        programa=(est.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
        nivel=(est.nivel or NIVEL_PRIMARIA),  # type: ignore[arg-type]
        grado=est.grado,
        edad=est.edad,
        adelanto=float(est.adelanto or 0),
        saldo=float(est.saldo or 0),
        apoderado_nombre=est.apoderado_nombre or "",
        apoderado_telefono=est.apoderado_telefono or "",
        apoderado_2_nombre=est.apoderado_2_nombre or "",
        telefono_apoderado_2=est.telefono_apoderado_2 or "",
        fecha_comienzo=est.fecha_comienzo,
        fecha_finalizacion=est.fecha_finalizacion,
        docente_id=est.docente_id,
        docente_nombre=est.docente_nombre,
        asignacion_id=est.asignacion_id,
        horario_id=horario_id_res,
        modulo_nombre=est.modulo_nombre,
        horario_texto=est.horario_texto,
        estado_matricula=estado_mat,  # type: ignore[arg-type]
        observacion_preevaluacion=est.observacion_preevaluacion or "",
        fecha_preevaluacion=est.fecha_preevaluacion,
        modulo_recomendado_id=est.modulo_recomendado_id,
        modulo_recomendado_nombre=est.modulo_recomendado.nombre if est.modulo_recomendado else "",
        qr_token=est.qr_token,
        qr_activo=bool(est.qr_activo),
        genera_acta_recojo=bool(est.genera_acta_recojo),
        dias_asistencia=_dias_asistencia_est(est),  # type: ignore[arg-type]
        es_avance_doble=_es_avance_doble_est(est),
        horario_extra_id=est.horario_extra_id,
        horario_extra_texto=est.horario_extra.rango_texto if est.horario_extra else "",
        dias_horario_extra=est.dias_horario_extra,  # type: ignore[arg-type]
        estado_vigencia=vigencia,  # type: ignore[arg-type]
        dias_gracia_restantes=dias_restantes,
        permite_escaneo=permite,
        created_at=est.created_at,
    )


def _estudiante_scanner_out(
    est: Estudiante, fecha_ref: date | None = None
) -> schemas.EstudianteScannerOut:
    vigencia, dias_restantes, permite = evaluar_vigencia(est, fecha_ref)
    return schemas.EstudianteScannerOut(
        id=est.id,
        numero_matricula=est.numero_matricula,
        nombre_completo=est.nombre_completo,
        programa=(est.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
        nivel=(est.nivel or NIVEL_PRIMARIA),  # type: ignore[arg-type]
        grado=est.grado,
        fecha_comienzo=est.fecha_comienzo,
        fecha_finalizacion=est.fecha_finalizacion,
        docente_id=est.docente_id,
        asignacion_id=est.asignacion_id,
        modulo_nombre=est.modulo_nombre,
        horario_texto=est.horario_texto,
        qr_token=est.qr_token,
        qr_activo=bool(est.qr_activo),
        genera_acta_recojo=bool(est.genera_acta_recojo),
        dias_asistencia=_dias_asistencia_est(est),  # type: ignore[arg-type]
        es_avance_doble=_es_avance_doble_est(est),
        horario_extra_id=est.horario_extra_id,
        horario_extra_texto=est.horario_extra.rango_texto if est.horario_extra else "",
        dias_horario_extra=est.dias_horario_extra,  # type: ignore[arg-type]
        estado_vigencia=vigencia,  # type: ignore[arg-type]
        dias_gracia_restantes=dias_restantes,
        permite_escaneo=permite,
    )


async def _recargar_asistencia_est(db: AsyncSession, asist_id: int) -> AsistenciaEstudiante:
    res = await db.scalar(
        select(AsistenciaEstudiante)
        .options(
            joinedload(AsistenciaEstudiante.estudiante),
            joinedload(AsistenciaEstudiante.docente),
            joinedload(AsistenciaEstudiante.asignacion),
            joinedload(AsistenciaEstudiante.horario),
        )
        .where(AsistenciaEstudiante.id == asist_id)
    )
    assert res is not None
    return res


def _asistencia_est_out(a: AsistenciaEstudiante) -> schemas.AsistenciaEstudianteOut:
    est = a.estudiante
    vigencia, dias_restantes, _ = evaluar_vigencia(est) if est else (VIGENCIA_VIGENTE, None, True)
    asig = a.asignacion or (est.asignacion if est else None)
    hor_txt = (
        a.horario.rango_texto
        if a.horario
        else (asig.horario.rango_texto if (asig and asig.horario) else "")
    )
    mod_txt = (
        asig.modulo.nombre
        if (asig and asig.modulo)
        else ("Neurokids" if (est and est.programa == PROGRAMA_NEUROKIDS) else "")
    )
    return schemas.AsistenciaEstudianteOut(
        id=a.id,
        estudiante_id=a.estudiante_id,
        numero_matricula=est.numero_matricula if est else "",
        estudiante_nombre=est.nombre_completo if est else "",
        estudiante_nivel=(est.nivel or NIVEL_PRIMARIA) if est else NIVEL_PRIMARIA,
        estudiante_grado=est.grado if est else "",
        docente_id=a.docente_id,
        docente_nombre=a.docente.nombre_completo if a.docente else (est.docente_nombre if est else ""),
        asignacion_id=a.asignacion_id,
        horario_id=a.horario_id or (asig.horario_id if asig else None),
        modulo_nombre=mod_txt,
        horario_texto=hor_txt,
        registrado_por_id=a.registrado_por_id,
        registrado_por_rol=a.registrado_por_rol or "",
        registrado_por_nombre=a.registrado_por_nombre or "",
        es_recuperacion=bool(a.es_recuperacion),
        fecha=a.fecha,
        hora_escaneo=a.hora_escaneo,
        estado=a.estado,  # type: ignore[arg-type]
        estado_vigencia=vigencia,  # type: ignore[arg-type]
        dias_gracia_restantes=dias_restantes,
    )


async def _generar_numero_matricula(db: AsyncSession) -> str:
    siguiente = ((await db.scalar(select(func.max(Estudiante.id)))) or 0) + 1
    for offset in range(100):
        cand = f"MAT-{siguiente + offset:04d}"
        existe = await db.scalar(select(Estudiante.id).where(Estudiante.numero_matricula == cand))
        if not existe:
            return cand
    return utils_qr.nuevo_qr_token_estudiante().replace("EST-", "MAT-")


async def _generar_qr_unico_estudiante(db: AsyncSession) -> str:
    token = utils_qr.nuevo_qr_token_estudiante()
    for _ in range(15):
        existe = await db.scalar(select(Estudiante.id).where(Estudiante.qr_token == token))
        if not existe:
            return token
        token = utils_qr.nuevo_qr_token_estudiante()
    return token


# ===========================================================================
# 0. HORARIOS, MÓDULOS Y ASIGNACIONES DOCENTE (CARGA ACADÉMICA + VACANTES)
# ===========================================================================
@router.get("/api/horarios", response_model=list[schemas.HorarioOut])
async def listar_horarios(
    programa: Optional[str] = Query(None),
    solo_activos: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.HorarioOut]:
    stmt = select(Horario).order_by(Horario.hora_inicio.asc(), Horario.id.asc())
    if programa:
        stmt = stmt.where(Horario.programa == programa.strip().upper())
    if solo_activos:
        stmt = stmt.where(Horario.activo.is_(True))
    filas = (await db.scalars(stmt)).all()
    return [
        schemas.HorarioOut(
            id=h.id,
            nombre=h.nombre,
            programa=(h.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
            hora_inicio=h.hora_inicio,
            hora_fin=h.hora_fin,
            requiere_acta_recojo=bool(h.requiere_acta_recojo),
            capacidad_maxima=int(h.capacidad_maxima or 20),
            activo=h.activo,
            rango_texto=h.rango_texto,
        )
        for h in filas
    ]


@router.get("/api/horarios/vacantes-neurokids", response_model=list[schemas.VacanteHorarioNeurokidsOut])
async def vacantes_horarios_neurokids(
    solo_activos: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.VacanteHorarioNeurokidsOut]:
    """Vacantes en vivo de Neurokids calculadas directamente por Horario de Neurokids + Días."""
    await sincronizar_vigencia_estudiantes(db)
    stmt = (
        select(Horario)
        .where(Horario.programa == PROGRAMA_NEUROKIDS)
        .order_by(Horario.hora_inicio.asc(), Horario.id.asc())
    )
    if solo_activos:
        stmt = stmt.where(Horario.activo.is_(True))
    horarios = list((await db.scalars(stmt)).all())
    ocup = await _contar_ocupacion_horarios_neurokids(db, horarios)
    salida: list[schemas.VacanteHorarioNeurokidsOut] = []
    for h in horarios:
        cap = int(h.capacidad_maxima or 20)
        oc_lmv, oc_mjs = ocup.get(h.id, (0, 0))
        mat = max(oc_lmv, oc_mjs)
        vac = max(0, cap - mat)
        vac_lmv = max(0, cap - oc_lmv)
        vac_mjs = max(0, cap - oc_mjs)
        semaforo = "ROJO" if vac <= 0 else ("AMBAR" if vac <= 3 else "VERDE")
        salida.append(
            schemas.VacanteHorarioNeurokidsOut(
                horario_id=h.id,
                nombre=h.nombre,
                hora_inicio=h.hora_inicio,
                hora_fin=h.hora_fin,
                rango_texto=h.rango_texto,
                requiere_acta_recojo=bool(h.requiere_acta_recojo),
                capacidad_maxima=cap,
                matriculados_actuales=mat,
                vacantes_disponibles=vac,
                ocupacion_lmv=oc_lmv,
                ocupacion_mjs=oc_mjs,
                vacantes_lmv=vac_lmv,
                vacantes_mjs=vac_mjs,
                semaforo=semaforo,  # type: ignore[arg-type]
                activo=bool(h.activo),
            )
        )
    return salida


@router.post("/api/horarios", response_model=schemas.HorarioOut, status_code=201)
async def crear_horario(
    datos: schemas.HorarioCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.HorarioOut:
    h = Horario(
        nombre=datos.nombre.strip(),
        programa=datos.programa,
        hora_inicio=datos.hora_inicio,
        hora_fin=datos.hora_fin,
        requiere_acta_recojo=datos.requiere_acta_recojo,
        capacidad_maxima=datos.capacidad_maxima,
        activo=datos.activo,
        created_at=ahora_lima(),
    )
    db.add(h)
    await db.commit()
    await db.refresh(h)
    return schemas.HorarioOut(
        id=h.id,
        nombre=h.nombre,
        programa=(h.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
        hora_inicio=h.hora_inicio,
        hora_fin=h.hora_fin,
        requiere_acta_recojo=bool(h.requiere_acta_recojo),
        capacidad_maxima=int(h.capacidad_maxima or 20),
        activo=h.activo,
        rango_texto=h.rango_texto,
    )


@router.put("/api/horarios/{horario_id}", response_model=schemas.HorarioOut)
async def editar_horario(
    horario_id: int,
    datos: schemas.HorarioUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.HorarioOut:
    h = await db.get(Horario, horario_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Horario no encontrado.")
    cambios = datos.model_dump(exclude_unset=True)
    hi = cambios.get("hora_inicio", h.hora_inicio)
    hf = cambios.get("hora_fin", h.hora_fin)
    if hf <= hi:
        raise HTTPException(status_code=400, detail="La hora de fin debe ser posterior al inicio.")
    for k, v in cambios.items():
        setattr(h, k, v.strip() if isinstance(v, str) else v)
    await db.commit()
    await db.refresh(h)
    return schemas.HorarioOut(
        id=h.id,
        nombre=h.nombre,
        programa=(h.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
        hora_inicio=h.hora_inicio,
        hora_fin=h.hora_fin,
        requiere_acta_recojo=bool(h.requiere_acta_recojo),
        capacidad_maxima=int(h.capacidad_maxima or 20),
        activo=h.activo,
        rango_texto=h.rango_texto,
    )


@router.delete("/api/horarios/{horario_id}")
async def eliminar_horario(
    horario_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    h = await db.get(Horario, horario_id)
    if h is None:
        raise HTTPException(status_code=404, detail="Horario no encontrado.")
    await db.delete(h)
    await db.commit()
    return {"ok": True, "mensaje": "Horario eliminado."}


@router.get("/api/modulos", response_model=list[schemas.ModuloOut])
async def listar_modulos(
    programa: Optional[str] = Query(None),
    nivel: Optional[str] = Query(None),
    solo_activos: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.ModuloOut]:
    stmt = select(Modulo).order_by(Modulo.programa.asc(), Modulo.nivel.asc(), Modulo.nombre.asc())
    if programa:
        stmt = stmt.where(Modulo.programa == programa.strip().upper())
    if nivel:
        stmt = stmt.where(Modulo.nivel == nivel.strip().upper())
    if solo_activos:
        stmt = stmt.where(Modulo.activo.is_(True))
    filas = (await db.scalars(stmt)).all()
    return [schemas.ModuloOut.model_validate(m) for m in filas]


@router.post("/api/modulos", response_model=schemas.ModuloOut, status_code=201)
async def crear_modulo(
    datos: schemas.ModuloCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.ModuloOut:
    if datos.programa == PROGRAMA_NEUROKIDS:
        raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SIN_MODULO)
    m = Modulo(
        nombre=datos.nombre.strip(),
        programa=datos.programa,
        nivel=datos.nivel,
        descripcion=datos.descripcion.strip(),
        activo=datos.activo,
        created_at=ahora_lima(),
    )
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return schemas.ModuloOut.model_validate(m)


@router.put("/api/modulos/{modulo_id}", response_model=schemas.ModuloOut)
async def editar_modulo(
    modulo_id: int,
    datos: schemas.ModuloUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.ModuloOut:
    m = await db.get(Modulo, modulo_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Módulo no encontrado.")
    cambios = datos.model_dump(exclude_unset=True)
    nuevo_prog = cambios.get("programa", m.programa)
    if nuevo_prog == PROGRAMA_NEUROKIDS:
        raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SIN_MODULO)
    for k, v in cambios.items():
        setattr(m, k, v.strip() if isinstance(v, str) else v)
    await db.commit()
    await db.refresh(m)
    return schemas.ModuloOut.model_validate(m)


@router.delete("/api/modulos/{modulo_id}")
async def eliminar_modulo(
    modulo_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    m = await db.get(Modulo, modulo_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Módulo no encontrado.")
    await db.delete(m)
    await db.commit()
    return {"ok": True, "mensaje": "Módulo eliminado."}


async def _validar_cruce_docente(
    db: AsyncSession,
    docente_id: int,
    horario_id: int,
    ignorar_id: int | None = None,
) -> None:
    horario = await db.get(Horario, horario_id)
    if horario is None:
        raise HTTPException(status_code=404, detail="Horario no encontrado.")

    stmt = select(AsignacionDocente).where(
        AsignacionDocente.docente_id == docente_id,
        AsignacionDocente.activo.is_(True),
    )
    if ignorar_id is not None:
        stmt = stmt.where(AsignacionDocente.id != ignorar_id)
    existentes = (await db.scalars(stmt)).all()
    for a in existentes:
        if a.horario_id == horario_id:
            mod = a.modulo.nombre if a.modulo else ("Neurokids" if a.programa == PROGRAMA_NEUROKIDS else "otro módulo")
            raise HTTPException(
                status_code=409,
                detail=f"El docente ya tiene asignado «{mod}» exactamente en este mismo horario ({horario.rango_texto}).",
            )
        if a.horario and (
            horario.hora_inicio < a.horario.hora_fin and a.horario.hora_inicio < horario.hora_fin
        ):
            mod = a.modulo.nombre if a.modulo else ("Neurokids" if a.programa == PROGRAMA_NEUROKIDS else "otro módulo")
            raise HTTPException(
                status_code=409,
                detail=f"El horario {horario.rango_texto} se superpone con «{mod}» ({a.horario.rango_texto}) del mismo docente.",
            )


@router.get("/api/asignaciones", response_model=list[schemas.AsignacionOut])
async def listar_asignaciones(
    programa: Optional[str] = Query(None),
    nivel: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    solo_activos: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.AsignacionOut]:
    await sincronizar_vigencia_estudiantes(db)
    stmt = (
        select(AsignacionDocente)
        .join(Horario, AsignacionDocente.horario_id == Horario.id)
        .outerjoin(Modulo, AsignacionDocente.modulo_id == Modulo.id)
        .order_by(Horario.hora_inicio.asc(), AsignacionDocente.id.asc())
    )
    if programa:
        stmt = stmt.where(AsignacionDocente.programa == programa.strip().upper())
    if nivel:
        stmt = stmt.where(Modulo.nivel == nivel.strip().upper())
    if docente_id:
        stmt = stmt.where(AsignacionDocente.docente_id == docente_id)
    if solo_activos:
        stmt = stmt.where(AsignacionDocente.activo.is_(True))

    filas = (await db.scalars(stmt)).all()
    ocup_mapa = await _contar_ocupacion_asignaciones(db, list(filas))
    return [
        _asignacion_out(a, max(ocup_mapa.get(a.id, (0, 0))), ocup_mapa.get(a.id, (0, 0)))
        for a in filas
    ]


@router.post("/api/asignaciones", response_model=schemas.AsignacionOut, status_code=201)
async def crear_asignacion(
    datos: schemas.AsignacionCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.AsignacionOut:
    doc = await db.get(Docente, datos.docente_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Docente no encontrado.")

    programa = datos.programa or PROGRAMA_MATEMATICAS
    mod: Modulo | None = None
    modulo_id_final = datos.modulo_id
    if programa == PROGRAMA_NEUROKIDS:
        if modulo_id_final is not None:
            raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SIN_MODULO)
    elif modulo_id_final is not None:
        mod = await db.get(Modulo, modulo_id_final)
        if mod is None:
            raise HTTPException(status_code=404, detail="Módulo no encontrado.")
        programa = mod.programa or programa
        if programa == PROGRAMA_NEUROKIDS:
            raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SIN_MODULO)
    else:
        raise HTTPException(
            status_code=422,
            detail="En el programa Matemáticas es obligatorio seleccionar un módulo.",
        )

    if datos.activo:
        await _validar_cruce_docente(db, datos.docente_id, datos.horario_id)

    asig = AsignacionDocente(
        docente_id=datos.docente_id,
        modulo_id=modulo_id_final,
        horario_id=datos.horario_id,
        programa=programa,
        capacidad_maxima=datos.capacidad_maxima,
        activo=datos.activo,
        created_at=ahora_lima(),
    )
    db.add(asig)
    await db.commit()
    await db.refresh(asig)
    return _asignacion_out(asig, 0, (0, 0))


@router.put("/api/asignaciones/{asignacion_id}", response_model=schemas.AsignacionOut)
async def editar_asignacion(
    asignacion_id: int,
    datos: schemas.AsignacionUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> schemas.AsignacionOut:
    asig = await db.get(AsignacionDocente, asignacion_id)
    if asig is None:
        raise HTTPException(status_code=404, detail="Asignación no encontrada.")

    cambios = datos.model_dump(exclude_unset=True)
    nuevo_doc = cambios.get("docente_id", asig.docente_id)
    nuevo_hor = cambios.get("horario_id", asig.horario_id)
    nuevo_act = cambios.get("activo", asig.activo)

    prog_obj = cambios.get("programa", asig.programa or PROGRAMA_MATEMATICAS)
    if prog_obj == PROGRAMA_NEUROKIDS:
        if cambios.get("modulo_id") is not None:
            raise HTTPException(status_code=422, detail=MSG_NEUROKIDS_SIN_MODULO)
        cambios["modulo_id"] = None
    elif "modulo_id" in cambios:
        if cambios["modulo_id"] is not None:
            mod = await db.get(Modulo, cambios["modulo_id"])
            if mod is None:
                raise HTTPException(status_code=404, detail="Módulo no encontrado.")
            cambios["programa"] = mod.programa
        else:
            raise HTTPException(
                status_code=422,
                detail="En el programa Matemáticas es obligatorio seleccionar un módulo.",
            )

    if nuevo_act:
        await _validar_cruce_docente(db, nuevo_doc, nuevo_hor, ignorar_id=asig.id)

    for k, v in cambios.items():
        setattr(asig, k, v)
    await db.commit()
    await db.refresh(asig)

    ocup_mapa = await _contar_ocupacion_asignaciones(db, [asig])
    oc = ocup_mapa.get(asig.id, (0, 0))
    return _asignacion_out(asig, max(oc), oc)


@router.delete("/api/asignaciones/{asignacion_id}")
async def eliminar_asignacion(
    asignacion_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    asig = await db.get(AsignacionDocente, asignacion_id)
    if asig is None:
        raise HTTPException(status_code=404, detail="Asignación no encontrada.")
    await db.delete(asig)
    await db.commit()
    return {"ok": True, "mensaje": "Asignación eliminada."}


# ===========================================================================
# 1. GESTIÓN DE ESTUDIANTES (DIRECTORA y ADMIN)
# ===========================================================================
@router.get("/api/estudiantes", response_model=list[schemas.EstudianteOut])
async def listar_estudiantes(
    q: str = Query("", max_length=80),
    programa: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    horario_id: Optional[int] = Query(None),
    nivel: Optional[str] = Query(None),
    vigencia: Optional[str] = Query(None),
    estado_matricula: str = Query(ESTADO_MAT_MATRICULADO),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.EstudianteOut]:
    await sincronizar_vigencia_estudiantes(db)
    stmt = select(Estudiante).order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    est_mat = (estado_matricula or ESTADO_MAT_MATRICULADO).strip().upper()
    if est_mat in (ESTADO_MAT_MATRICULADO, ESTADO_MAT_PREEVALUACION):
        stmt = stmt.where(Estudiante.estado_matricula == est_mat)
    if programa:
        stmt = stmt.where(Estudiante.programa == programa.strip().upper())
    if docente_id:
        stmt = stmt.where(Estudiante.docente_id == docente_id)
    if asignacion_id:
        stmt = stmt.where(Estudiante.asignacion_id == asignacion_id)
    if horario_id:
        stmt = stmt.where(Estudiante.horario_id == horario_id)
    if nivel:
        stmt = stmt.where(Estudiante.nivel == nivel.strip().upper())
    if q.strip():
        patron = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Estudiante.numero_matricula).like(patron),
                func.lower(Estudiante.nombres).like(patron),
                func.lower(Estudiante.apellidos).like(patron),
                func.lower(Estudiante.grado).like(patron),
                func.lower(Estudiante.apoderado_nombre).like(patron),
                func.lower(Estudiante.qr_token).like(patron),
            )
        )
    filas = (await db.scalars(stmt)).all()
    fecha_actual = hoy_lima()
    salida = [_estudiante_out(e, fecha_actual) for e in filas]
    if vigencia:
        v = vigencia.strip().upper()
        salida = [x for x in salida if x.estado_vigencia == v]
    return salida


@router.post("/api/estudiantes/preevaluacion", response_model=schemas.EstudianteOut, status_code=201)
async def crear_estudiante_preevaluacion(
    datos: schemas.EstudiantePreevaluacionCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    """Registra un estudiante en Lista de Pre-evaluación (sin módulo ni horario, sin ocupar vacante)."""
    hoy_f = hoy_lima()
    if datos.modulo_recomendado_id is not None:
        mod_rec = await db.get(Modulo, datos.modulo_recomendado_id)
        if mod_rec is None:
            raise HTTPException(status_code=404, detail="El módulo recomendado no existe.")
    matricula = await _generar_numero_matricula(db)
    token = await _generar_qr_unico_estudiante(db)
    est = Estudiante(
        numero_matricula=matricula,
        nombres=datos.nombres,
        apellidos=datos.apellidos,
        programa=datos.programa,
        nivel=NIVEL_PRIMARIA if datos.programa == PROGRAMA_NEUROKIDS else datos.nivel,
        grado=datos.grado,
        edad=datos.edad,
        adelanto=Decimal("0.00"),
        saldo=Decimal("0.00"),
        apoderado_nombre=datos.apoderado_nombre,
        apoderado_telefono=datos.apoderado_telefono,
        apoderado_2_nombre=datos.apoderado_2_nombre or "",
        telefono_apoderado_2=datos.telefono_apoderado_2 or "",
        fecha_comienzo=hoy_f,
        fecha_finalizacion=hoy_f,
        docente_id=None,
        asignacion_id=None,
        horario_id=None,
        estado_matricula=ESTADO_MAT_PREEVALUACION,
        observacion_preevaluacion=datos.observacion_preevaluacion or "",
        fecha_preevaluacion=datos.fecha_preevaluacion or hoy_f,
        modulo_recomendado_id=datos.modulo_recomendado_id if datos.programa == PROGRAMA_MATEMATICAS else None,
        qr_token=token,
        qr_activo=False,
        genera_acta_recojo=False,
        dias_asistencia=DIAS_LUN_SAB if datos.programa == PROGRAMA_MATEMATICAS else DIAS_LMV,
        es_avance_doble=False,
        created_at=ahora_lima(),
    )
    db.add(est)
    await db.commit()
    await db.refresh(est)
    return _estudiante_out(est)


@router.patch("/api/estudiantes/{estudiante_id}/preevaluacion", response_model=schemas.EstudianteOut)
async def registrar_evaluacion_espera(
    estudiante_id: int,
    datos: schemas.EstudiantePreevaluacionUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    """Guarda el resultado de la pre-evaluación de capacidades y módulo recomendado."""
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    if datos.modulo_recomendado_id is not None:
        mod_rec = await db.get(Modulo, datos.modulo_recomendado_id)
        if mod_rec is None:
            raise HTTPException(status_code=404, detail="El módulo recomendado no existe.")
    est.observacion_preevaluacion = datos.observacion_preevaluacion
    est.modulo_recomendado_id = (
        datos.modulo_recomendado_id if est.programa == PROGRAMA_MATEMATICAS else None
    )
    est.fecha_preevaluacion = datos.fecha_preevaluacion or est.fecha_preevaluacion or hoy_lima()
    await db.commit()
    await db.refresh(est)
    return _estudiante_out(est)


@router.post("/api/estudiantes/{estudiante_id}/asignar-matricula", response_model=schemas.EstudianteOut)
async def asignar_matricula_desde_preevaluacion(
    estudiante_id: int,
    datos: schemas.AsignarMatriculaIn,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    """Promueve un alumno de Pre-evaluación a MATRICULADO asignando módulo/horario y activando QR."""
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    prog = est.programa or PROGRAMA_MATEMATICAS
    limite = hoy_lima() - timedelta(days=DIAS_GRACIA_ESTUDIANTE)
    qr_activo = datos.fecha_finalizacion >= limite
    genera_acta = bool(datos.genera_acta_recojo) if datos.genera_acta_recojo is not None else False
    dias_final = DIAS_LUN_SAB if prog == PROGRAMA_MATEMATICAS else datos.dias_asistencia

    if prog == PROGRAMA_MATEMATICAS:
        if datos.asignacion_id is None:
            raise HTTPException(
                status_code=422,
                detail="En Matemáticas debes seleccionar un módulo, horario y docente para matricular.",
            )
        asig = await _validar_cupo_asignacion(
            db,
            datos.asignacion_id,
            estudiante_actual=est,
            fecha_fin_objetivo=datos.fecha_finalizacion,
            qr_activo_objetivo=qr_activo,
            dias_objetivo=dias_final,
        )
        if (asig.programa or PROGRAMA_MATEMATICAS) != PROGRAMA_MATEMATICAS:
            raise HTTPException(status_code=422, detail="La asignación seleccionada no pertenece a Matemáticas.")
        est.asignacion_id = asig.id
        est.docente_id = asig.docente_id
        est.horario_id = asig.horario_id
        if datos.genera_acta_recojo is None:
            genera_acta = bool(asig.horario and asig.horario.requiere_acta_recojo)
    else:
        # NEUROKIDS: solo requiere horario_id (sin exigir Coach ni AsignacionDocente)
        if datos.asignacion_id is not None:
            asig = await _validar_cupo_asignacion(
                db,
                datos.asignacion_id,
                estudiante_actual=est,
                fecha_fin_objetivo=datos.fecha_finalizacion,
                qr_activo_objetivo=qr_activo,
                dias_objetivo=dias_final,
            )
            est.asignacion_id = asig.id
            est.docente_id = asig.docente_id
            est.horario_id = asig.horario_id
            if datos.genera_acta_recojo is None:
                genera_acta = bool(asig.horario and asig.horario.requiere_acta_recojo)
        elif datos.horario_id is not None:
            hor = await _validar_cupo_horario_neurokids(
                db,
                datos.horario_id,
                estudiante_actual=est,
                fecha_fin_objetivo=datos.fecha_finalizacion,
                qr_activo_objetivo=qr_activo,
                dias_objetivo=dias_final,
            )
            est.horario_id = hor.id
            est.asignacion_id = None
            est.docente_id = None
            if datos.genera_acta_recojo is None:
                genera_acta = bool(hor.requiere_acta_recojo)
        else:
            raise HTTPException(
                status_code=422,
                detail="En Neurokids debes seleccionar un horario para formalizar la matrícula.",
            )

    if datos.horario_extra_id is not None:
        hor_ex = await db.get(Horario, datos.horario_extra_id)
        if hor_ex is None:
            raise HTTPException(status_code=404, detail="El horario adicional seleccionado no existe.")

    if datos.observacion_preevaluacion is not None:
        est.observacion_preevaluacion = " ".join(datos.observacion_preevaluacion.split())
    if datos.modulo_recomendado_id is not None and prog == PROGRAMA_MATEMATICAS:
        est.modulo_recomendado_id = datos.modulo_recomendado_id

    est.adelanto = datos.adelanto
    est.saldo = datos.saldo
    est.fecha_comienzo = datos.fecha_comienzo
    est.fecha_finalizacion = datos.fecha_finalizacion
    est.genera_acta_recojo = genera_acta
    est.dias_asistencia = dias_final
    est.horario_extra_id = datos.horario_extra_id
    est.dias_horario_extra = (
        (DIAS_LUN_SAB if prog == PROGRAMA_MATEMATICAS else (datos.dias_horario_extra or dias_final))
        if datos.horario_extra_id
        else None
    )
    est.es_avance_doble = bool(
        datos.es_avance_doble
        or datos.horario_extra_id is not None
        or (prog == PROGRAMA_NEUROKIDS and dias_final == DIAS_LUN_SAB)
    )
    est.estado_matricula = ESTADO_MAT_MATRICULADO
    est.qr_activo = qr_activo

    await db.commit()
    await db.refresh(est)
    return _estudiante_out(est)


@router.post("/api/estudiantes", response_model=schemas.EstudianteOut, status_code=201)
async def crear_estudiante(
    datos: schemas.EstudianteCreate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    hoy_f = hoy_lima()
    es_preeval = datos.estado_matricula == ESTADO_MAT_PREEVALUACION
    programa = datos.programa
    docente_id = datos.docente_id
    asignacion_id = datos.asignacion_id
    horario_id = datos.horario_id
    genera_acta = bool(datos.genera_acta_recojo) if datos.genera_acta_recojo is not None else False
    f_com = datos.fecha_comienzo or hoy_f
    f_fin = datos.fecha_finalizacion or hoy_f
    limite = hoy_f - timedelta(days=DIAS_GRACIA_ESTUDIANTE)
    qr_activo = False if es_preeval else (f_fin >= limite)

    if es_preeval:
        docente_id = None
        asignacion_id = None
        horario_id = None
        genera_acta = False
    elif asignacion_id is not None:
        asig = await _validar_cupo_asignacion(
            db,
            asignacion_id,
            estudiante_actual=None,
            fecha_fin_objetivo=f_fin,
            qr_activo_objetivo=qr_activo,
            dias_objetivo=datos.dias_asistencia,
        )
        docente_id = asig.docente_id
        horario_id = asig.horario_id
        programa = asig.programa or programa
        if programa == PROGRAMA_NEUROKIDS and datos.nivel != NIVEL_PRIMARIA:
            raise HTTPException(
                status_code=422, detail="El programa Neurokids es exclusivo para nivel Primaria."
            )
        if datos.genera_acta_recojo is None:
            genera_acta = bool(asig.horario and asig.horario.requiere_acta_recojo)
    elif programa == PROGRAMA_NEUROKIDS:
        # En Neurokids basta con seleccionar horario_id (sin exigir Coach ni AsignacionDocente)
        if horario_id is None and docente_id is None:
            raise HTTPException(
                status_code=422,
                detail="En Neurokids debes seleccionar un horario para matricular.",
            )
        if horario_id is not None:
            hor = await _validar_cupo_horario_neurokids(
                db,
                horario_id,
                estudiante_actual=None,
                fecha_fin_objetivo=f_fin,
                qr_activo_objetivo=qr_activo,
                dias_objetivo=datos.dias_asistencia,
            )
            docente_id = None
            if datos.genera_acta_recojo is None:
                genera_acta = bool(hor.requiere_acta_recojo)
    elif docente_id is not None:
        doc = await db.get(Docente, docente_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="El docente seleccionado no existe.")

    if not es_preeval and datos.horario_extra_id is not None:
        hor_ex = await db.get(Horario, datos.horario_extra_id)
        if hor_ex is None:
            raise HTTPException(status_code=404, detail="El horario adicional seleccionado no existe.")

    dias_final = DIAS_LUN_SAB if programa == PROGRAMA_MATEMATICAS else datos.dias_asistencia
    es_avance_doble = False if es_preeval else bool(
        datos.es_avance_doble
        or datos.horario_extra_id is not None
        or (programa == PROGRAMA_NEUROKIDS and dias_final == DIAS_LUN_SAB)
    )

    matricula = datos.numero_matricula or await _generar_numero_matricula(db)
    dup_mat = await db.scalar(
        select(Estudiante.id).where(func.upper(Estudiante.numero_matricula) == matricula.upper())
    )
    if dup_mat:
        raise HTTPException(status_code=409, detail=f"La matrícula {matricula} ya existe.")

    token = await _generar_qr_unico_estudiante(db)

    est = Estudiante(
        numero_matricula=matricula,
        nombres=datos.nombres,
        apellidos=datos.apellidos,
        programa=programa,
        nivel=NIVEL_PRIMARIA if programa == PROGRAMA_NEUROKIDS else datos.nivel,
        grado=datos.grado,
        edad=datos.edad,
        adelanto=Decimal("0.00") if es_preeval else datos.adelanto,
        saldo=Decimal("0.00") if es_preeval else datos.saldo,
        apoderado_nombre=datos.apoderado_nombre,
        apoderado_telefono=datos.apoderado_telefono,
        apoderado_2_nombre=datos.apoderado_2_nombre or "",
        telefono_apoderado_2=datos.telefono_apoderado_2 or "",
        fecha_comienzo=f_com,
        fecha_finalizacion=f_fin,
        docente_id=docente_id,
        asignacion_id=asignacion_id,
        horario_id=horario_id,
        estado_matricula=datos.estado_matricula,
        observacion_preevaluacion=datos.observacion_preevaluacion or "",
        fecha_preevaluacion=datos.fecha_preevaluacion or (hoy_f if es_preeval else None),
        modulo_recomendado_id=datos.modulo_recomendado_id if programa == PROGRAMA_MATEMATICAS else None,
        qr_token=token,
        qr_activo=qr_activo,
        genera_acta_recojo=genera_acta,
        dias_asistencia=dias_final,
        es_avance_doble=es_avance_doble,
        horario_extra_id=None if es_preeval else datos.horario_extra_id,
        dias_horario_extra=(
            (DIAS_LUN_SAB if programa == PROGRAMA_MATEMATICAS else datos.dias_horario_extra)
            if (not es_preeval and datos.horario_extra_id)
            else None
        ),
        created_at=ahora_lima(),
    )
    db.add(est)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="No se pudo registrar el estudiante (datos duplicados).")
    await db.refresh(est)
    return _estudiante_out(est)


@router.get("/api/estudiantes/plantilla")
async def descargar_plantilla_estudiantes(
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> Response:
    contenido = await run_in_threadpool(utils_excel.plantilla_importar_estudiantes)
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="plantilla_estudiantes.xlsx"',
            "Content-Length": str(len(contenido)),
        },
    )


@router.get("/api/estudiantes/export")
async def exportar_estudiantes_excel(
    programa: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    vigencia: Optional[str] = Query(None),
    estado_matricula: str = Query(ESTADO_MAT_MATRICULADO),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> Response:
    await sincronizar_vigencia_estudiantes(db)
    stmt = select(Estudiante).order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    est_mat = (estado_matricula or ESTADO_MAT_MATRICULADO).strip().upper()
    if est_mat in (ESTADO_MAT_MATRICULADO, ESTADO_MAT_PREEVALUACION):
        stmt = stmt.where(Estudiante.estado_matricula == est_mat)
    if programa:
        stmt = stmt.where(Estudiante.programa == programa.strip().upper())
    if docente_id:
        stmt = stmt.where(Estudiante.docente_id == docente_id)
    if asignacion_id:
        stmt = stmt.where(Estudiante.asignacion_id == asignacion_id)
    filas_orm = (await db.scalars(stmt)).all()
    fecha_actual = hoy_lima()
    items = [_estudiante_out(e, fecha_actual).model_dump() for e in filas_orm]
    if vigencia:
        v = vigencia.strip().upper()
        items = [x for x in items if x["estado_vigencia"] == v]

    contenido = await run_in_threadpool(
        utils_excel.exportar_estudiantes,
        items,
        f"Generado el {fecha_actual.strftime('%d/%m/%Y')}",
    )
    nombre = f"estudiantes_{fecha_actual.strftime('%Y%m%d')}.xlsx"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
        },
    )


def _parse_fecha_excel(valor, por_defecto: date) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor or "").strip()
    if not txt:
        return por_defecto
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt[:10], fmt).date()
        except ValueError:
            continue
    return por_defecto


def _parse_decimal_excel(valor) -> Decimal:
    if valor is None or str(valor).strip() == "":
        return Decimal("0.00")
    limpio = re.sub(r"[^\d.\-]", "", str(valor).replace(",", "."))
    try:
        d = Decimal(limpio)
        return d if d >= 0 else Decimal("0.00")
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _normalizar_nivel_grado(nivel_raw, grado_raw) -> tuple[str, str]:
    g_str = " ".join(str(grado_raw or "").split())
    n_str = str(nivel_raw or "").strip().upper()
    if not n_str:
        n_str = NIVEL_SECUNDARIA if "sec" in g_str.lower() else NIVEL_PRIMARIA
    if n_str not in (NIVEL_PRIMARIA, NIVEL_SECUNDARIA):
        n_str = NIVEL_PRIMARIA
    m = re.search(r"([1-6])", g_str)
    if m:
        num = int(m.group(1))
        if n_str == NIVEL_SECUNDARIA and num > 5:
            num = 5
        return n_str, f"{num}° {'Secundaria' if n_str == NIVEL_SECUNDARIA else 'Primaria'}"
    return n_str, GRADOS_POR_NIVEL[n_str][0]


@router.post("/api/estudiantes/import")
async def importar_estudiantes_excel(
    archivo: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> dict:
    nombre_archivo = (archivo.filename or "").lower()
    if not nombre_archivo.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="El archivo debe tener formato .xlsx.")
    contenido = await archivo.read()
    if len(contenido) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="El archivo Excel no debe superar 5 MB.")
    if not _firma_archivo_valida(".xlsx", contenido[:16]):
        raise HTTPException(status_code=400, detail="El archivo enviado no es un libro Excel (.xlsx) válido.")

    try:
        filas = await run_in_threadpool(utils_excel.leer_estudiantes_excel, contenido)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"No se pudo leer el Excel: {exc}")

    if not filas:
        raise HTTPException(status_code=400, detail="El archivo Excel no contiene registros válidos.")

    docentes = (await db.scalars(select(Docente))).all()
    mapa_docentes = {d.nombre_completo.strip().lower(): d.id for d in docentes}
    mapa_docentes_email = {d.email.strip().lower(): d.id for d in docentes if d.email}

    hoy_actual = hoy_lima()
    creados = 0
    actualizados = 0
    errores: list[str] = []

    for f in filas:
        n_fila = f.get("_fila", "?")
        nombres = " ".join(str(f.get("nombres") or "").split())
        apellidos = " ".join(str(f.get("apellidos") or "").split())
        if len(nombres) < 2 or len(apellidos) < 2:
            errores.append(f"Fila {n_fila}: nombres y apellidos son obligatorios.")
            continue

        programa_raw = str(f.get("programa") or "").strip().upper()
        programa = PROGRAMA_NEUROKIDS if "KIDS" in programa_raw else PROGRAMA_MATEMATICAS
        nivel_in = NIVEL_PRIMARIA if programa == PROGRAMA_NEUROKIDS else f.get("nivel")
        nivel, grado = _normalizar_nivel_grado(nivel_in, f.get("grado"))
        if programa == PROGRAMA_NEUROKIDS:
            nivel = NIVEL_PRIMARIA
            if "Secundaria" in grado:
                grado = GRADOS_POR_NIVEL[NIVEL_PRIMARIA][0]
        edad_raw = f.get("edad")
        edad = None
        if edad_raw is not None and str(edad_raw).strip() != "":
            try:
                edad_int = int(float(str(edad_raw)))
                if 1 <= edad_int <= 99:
                    edad = edad_int
            except ValueError:
                pass

        adelanto = _parse_decimal_excel(f.get("adelanto"))
        saldo = _parse_decimal_excel(f.get("saldo"))
        apoderado_nombre = " ".join(str(f.get("apoderado_nombre") or "").split())
        apoderado_telefono = " ".join(str(f.get("apoderado_telefono") or "").split())
        apoderado_2_nombre = " ".join(str(f.get("apoderado_2_nombre") or "").split())
        telefono_apoderado_2 = " ".join(str(f.get("telefono_apoderado_2") or "").split())
        fecha_comienzo = _parse_fecha_excel(f.get("fecha_comienzo"), hoy_actual)
        fecha_finalizacion = _parse_fecha_excel(
            f.get("fecha_finalizacion"), fecha_comienzo + timedelta(days=30)
        )
        if fecha_finalizacion < fecha_comienzo:
            fecha_finalizacion = fecha_comienzo

        docente_id = None
        doc_ref = str(f.get("docente_nombre") or "").strip().lower()
        if doc_ref:
            docente_id = mapa_docentes.get(doc_ref) or mapa_docentes_email.get(doc_ref)
            if docente_id is None:
                for nombre_doc, did in mapa_docentes.items():
                    if doc_ref in nombre_doc:
                        docente_id = did
                        break

        mat = str(f.get("numero_matricula") or "").strip().upper()
        existente = None
        if mat:
            existente = await db.scalar(
                select(Estudiante).where(func.upper(Estudiante.numero_matricula) == mat)
            )
        else:
            mat = await _generar_numero_matricula(db)

        limite = hoy_actual - timedelta(days=DIAS_GRACIA_ESTUDIANTE)
        qr_activo = fecha_finalizacion >= limite

        if existente is not None:
            existente.nombres = nombres
            existente.apellidos = apellidos
            existente.programa = programa
            existente.nivel = nivel
            existente.grado = grado
            existente.edad = edad
            existente.adelanto = adelanto
            existente.saldo = saldo
            existente.apoderado_nombre = apoderado_nombre
            existente.apoderado_telefono = apoderado_telefono
            existente.apoderado_2_nombre = apoderado_2_nombre
            existente.telefono_apoderado_2 = telefono_apoderado_2
            existente.fecha_comienzo = fecha_comienzo
            existente.fecha_finalizacion = fecha_finalizacion
            if docente_id is not None:
                existente.docente_id = docente_id
            existente.qr_activo = qr_activo
            actualizados += 1
        else:
            token = await _generar_qr_unico_estudiante(db)
            nuevo = Estudiante(
                numero_matricula=mat,
                nombres=nombres,
                apellidos=apellidos,
                programa=programa,
                nivel=nivel,
                grado=grado,
                edad=edad,
                adelanto=adelanto,
                saldo=saldo,
                apoderado_nombre=apoderado_nombre,
                apoderado_telefono=apoderado_telefono,
                apoderado_2_nombre=apoderado_2_nombre,
                telefono_apoderado_2=telefono_apoderado_2,
                fecha_comienzo=fecha_comienzo,
                fecha_finalizacion=fecha_finalizacion,
                docente_id=docente_id,
                qr_token=token,
                qr_activo=qr_activo,
                created_at=ahora_lima(),
            )
            db.add(nuevo)
            await db.flush()
            creados += 1

    await db.commit()
    return {
        "ok": True,
        "creados": creados,
        "actualizados": actualizados,
        "errores": errores[:20],
        "mensaje": f"Importación completada: {creados} creados, {actualizados} actualizados.",
    }


@router.get("/api/estudiantes/{estudiante_id}", response_model=schemas.EstudianteOut)
async def obtener_estudiante(
    estudiante_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    vig, _, _ = evaluar_vigencia(est)
    if vig == VIGENCIA_CADUCADO and est.qr_activo:
        est.qr_activo = False
        await db.commit()
    return _estudiante_out(est)


@router.put("/api/estudiantes/{estudiante_id}", response_model=schemas.EstudianteOut)
async def editar_estudiante(
    estudiante_id: int,
    datos: schemas.EstudianteUpdate,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> schemas.EstudianteOut:
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    cambios = datos.model_dump(exclude_unset=True)
    if "numero_matricula" in cambios:
        if not cambios["numero_matricula"]:
            cambios.pop("numero_matricula")
        else:
            otro = await db.scalar(
                select(Estudiante.id).where(
                    func.upper(Estudiante.numero_matricula) == cambios["numero_matricula"].upper(),
                    Estudiante.id != est.id,
                )
            )
            if otro:
                raise HTTPException(status_code=409, detail="Ese número de matrícula ya está en uso.")

    f_com = cambios.get("fecha_comienzo", est.fecha_comienzo)
    f_fin = cambios.get("fecha_finalizacion", est.fecha_finalizacion)
    if f_fin < f_com:
        raise HTTPException(
            status_code=400,
            detail="La fecha de finalización no puede ser anterior a la fecha de comienzo.",
        )

    nuevo_prog = cambios.get("programa", est.programa or PROGRAMA_MATEMATICAS)
    nuevo_nivel = cambios.get("nivel", est.nivel or NIVEL_PRIMARIA)
    nuevo_grado = cambios.get("grado", est.grado)

    nuevo_estado_mat = cambios.get("estado_matricula", est.estado_matricula or ESTADO_MAT_MATRICULADO)
    limite = hoy_lima() - timedelta(days=DIAS_GRACIA_ESTUDIANTE)
    if nuevo_estado_mat == ESTADO_MAT_PREEVALUACION:
        nuevo_qr_activo = False
    elif "fecha_finalizacion" in cambios and "qr_activo" not in cambios:
        nuevo_qr_activo = f_fin >= limite
    else:
        nuevo_qr_activo = cambios.get("qr_activo", est.qr_activo) and (f_fin >= limite)

    dias_obj = cambios.get("dias_asistencia", est.dias_asistencia or DIAS_LMV)
    if nuevo_estado_mat != ESTADO_MAT_PREEVALUACION:
        if "asignacion_id" in cambios and cambios["asignacion_id"] is not None:
            asig = await _validar_cupo_asignacion(
                db,
                cambios["asignacion_id"],
                estudiante_actual=est,
                fecha_fin_objetivo=f_fin,
                qr_activo_objetivo=nuevo_qr_activo,
                dias_objetivo=dias_obj,
            )
            cambios["docente_id"] = asig.docente_id
            cambios["horario_id"] = asig.horario_id
            nuevo_prog = asig.programa or nuevo_prog
            cambios["programa"] = nuevo_prog
        elif nuevo_prog == PROGRAMA_NEUROKIDS and "horario_id" in cambios and cambios["horario_id"] is not None:
            hor = await _validar_cupo_horario_neurokids(
                db,
                cambios["horario_id"],
                estudiante_actual=est,
                fecha_fin_objetivo=f_fin,
                qr_activo_objetivo=nuevo_qr_activo,
                dias_objetivo=dias_obj,
            )
            cambios["horario_id"] = hor.id
            cambios["asignacion_id"] = None
            cambios["docente_id"] = None
        elif "asignacion_id" not in cambios and est.asignacion_id is not None and nuevo_qr_activo:
            await _validar_cupo_asignacion(
                db,
                est.asignacion_id,
                estudiante_actual=est,
                fecha_fin_objetivo=f_fin,
                qr_activo_objetivo=nuevo_qr_activo,
                dias_objetivo=dias_obj,
            )
        elif (
            nuevo_prog == PROGRAMA_NEUROKIDS
            and est.horario_id is not None
            and est.asignacion_id is None
            and nuevo_qr_activo
        ):
            await _validar_cupo_horario_neurokids(
                db,
                est.horario_id,
                estudiante_actual=est,
                fecha_fin_objetivo=f_fin,
                qr_activo_objetivo=nuevo_qr_activo,
                dias_objetivo=dias_obj,
            )
        elif "docente_id" in cambios and cambios["docente_id"] is not None:
            doc = await db.get(Docente, cambios["docente_id"])
            if doc is None:
                raise HTTPException(status_code=404, detail="El docente seleccionado no existe.")

    if "horario_extra_id" in cambios and cambios["horario_extra_id"] is not None:
        hor_ex = await db.get(Horario, cambios["horario_extra_id"])
        if hor_ex is None:
            raise HTTPException(status_code=404, detail="El horario adicional seleccionado no existe.")

    if nuevo_prog == PROGRAMA_NEUROKIDS and nuevo_nivel != NIVEL_PRIMARIA:
        raise HTTPException(
            status_code=422, detail="El programa Neurokids es exclusivo para nivel Primaria."
        )
    if "nivel" in cambios or "grado" in cambios or "programa" in cambios:
        permitidos = GRADOS_POR_NIVEL.get(nuevo_nivel, ())
        if nuevo_grado not in permitidos:
            raise HTTPException(
                status_code=400,
                detail=f"El grado '{nuevo_grado}' no corresponde al nivel {nuevo_nivel}.",
            )

    for campo, valor in cambios.items():
        setattr(est, campo, valor)
    est.qr_activo = nuevo_qr_activo
    if (est.programa or PROGRAMA_MATEMATICAS) == PROGRAMA_MATEMATICAS:
        est.dias_asistencia = DIAS_LUN_SAB
    if est.horario_extra_id is None:
        est.dias_horario_extra = None
    elif (est.programa or PROGRAMA_MATEMATICAS) == PROGRAMA_MATEMATICAS:
        est.dias_horario_extra = DIAS_LUN_SAB
    est.es_avance_doble = _es_avance_doble_est(est)

    await db.commit()
    await db.refresh(est)
    return _estudiante_out(est)


@router.delete("/api/estudiantes/{estudiante_id}")
async def eliminar_estudiante(
    estudiante_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> dict:
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    nombre = est.nombre_completo
    await db.delete(est)
    await db.commit()
    return {"ok": True, "mensaje": f"Estudiante {nombre} eliminado."}


@router.get("/api/estudiantes/{estudiante_id}/credencial")
async def credencial_estudiante_png(
    estudiante_id: int,
    db: AsyncSession = Depends(get_db),
    usuario: Usuario | Docente = Depends(get_usuario_actual),
) -> Response:
    """Genera al vuelo en memoria la credencial PNG del estudiante."""
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    if usuario.rol == ROL_DOCENTE and est.docente_id != usuario.id:
        raise HTTPException(status_code=403, detail="Este estudiante no está asignado a tu grupo.")

    vigencia, dias_restantes, _ = evaluar_vigencia(est)
    if vigencia == VIGENCIA_CADUCADO and est.qr_activo:
        est.qr_activo = False
        await db.commit()

    png_bytes = await run_in_threadpool(
        utils_qr.generar_credencial_estudiante_bytes,
        est,
        vigencia,
        dias_restantes,
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": f'inline; filename="credencial_{est.qr_token}.png"',
            "Cache-Control": "no-store",
        },
    )


def _fmt_hora_ampm(t: time) -> str:
    h = t.hour
    suf = "a. m." if h < 12 else "p. m."
    h12 = h % 12 or 12
    return f"{h12:02d}:{t.minute:02d} {suf}"


@router.get("/api/estudiantes/{estudiante_id}/acta-compromiso", response_class=HTMLResponse)
async def acta_compromiso_estudiante(
    estudiante_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> HTMLResponse:
    """Renderiza el Acta de Compromiso de Recojo (A4 imprimible con @media print)."""
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    horario = est.horario or (est.asignacion.horario if est.asignacion else None)
    if horario is not None:
        dt_fin = datetime.combine(hoy_lima(), horario.hora_fin)
        dt_limite = dt_fin + timedelta(minutes=15)
        hora_salida = _fmt_hora_ampm(horario.hora_fin)
        hora_limite_recojo = _fmt_hora_ampm(dt_limite.time())
        horario_texto = horario.rango_texto
    else:
        hora_salida = "Hora de salida del turno"
        hora_limite_recojo = "15 minutos después de culminar la clase"
        horario_texto = "Sin horario asignado"

    programa_etiqueta = "Neurokids" if est.programa == PROGRAMA_NEUROKIDS else "Matemáticas"
    respuesta = templates.TemplateResponse(
        "acta_compromiso.html",
        {
            "request": request,
            "estudiante": est,
            "programa_etiqueta": programa_etiqueta,
            "modulo_nombre": est.modulo_nombre,
            "docente_nombre": est.docente_nombre,
            "horario_texto": horario_texto,
            "hora_salida": hora_salida,
            "hora_limite_recojo": hora_limite_recojo,
            "apoderado_nombre": est.apoderado_nombre or "Padre / Apoderado",
            "apoderado_telefono": est.apoderado_telefono or "No registrado",
            "apoderado_2_nombre": est.apoderado_2_nombre or "",
            "telefono_apoderado_2": est.telefono_apoderado_2 or "",
            "fecha_matricula": est.created_at.strftime("%d/%m/%Y") if est.created_at else hoy_lima().strftime("%d/%m/%Y"),
            "fecha_emision": hoy_lima().strftime("%d/%m/%Y"),
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


# ===========================================================================
# 2. EXÁMENES PUBLICADOS POR DOCENTES (DIRECCIÓN / SECRETARÍA · IMPRESIÓN)
# ===========================================================================
async def _notas_examen_out(db: AsyncSession, ex: Examen) -> list[schemas.CalificacionOut]:
    """Notas de un examen en orden de alumno (compartido por portal y Dirección)."""
    stmt_est = (
        select(Estudiante)
        .where(
            Estudiante.docente_id == ex.docente_id,
            Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
        )
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if ex.asignacion_id is not None:
        stmt_est = stmt_est.where(Estudiante.asignacion_id == ex.asignacion_id)
    alumnos = (await db.scalars(stmt_est)).all()
    cals = (
        await db.scalars(select(Calificacion).where(Calificacion.examen_id == ex.id))
    ).all()
    mapa = {c.estudiante_id: c for c in cals}

    return [
        schemas.CalificacionOut(
            id=mapa[est.id].id if est.id in mapa else None,
            examen_id=ex.id,
            estudiante_id=est.id,
            numero_matricula=est.numero_matricula,
            estudiante_nombre=est.nombre_completo,
            estudiante_grado=est.grado,
            nota=float(mapa[est.id].nota) if est.id in mapa else None,
            created_at=mapa[est.id].created_at if est.id in mapa else None,
        )
        for est in alumnos
    ]


@router.get("/api/academico/examenes", response_model=list[schemas.ExamenDireccionOut])
async def listar_examenes_direccion(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    programa: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    q: str = Query("", max_length=80),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.ExamenDireccionOut]:
    """Todos los exámenes de Matemáticas que los docentes publicaron, para Dirección."""
    if programa:
        _asegurar_programa_matematicas(programa)
    stmt = select(Examen).order_by(Examen.fecha_evaluacion.desc(), Examen.id.desc())
    if desde:
        stmt = stmt.where(Examen.fecha_evaluacion >= desde)
    if hasta:
        stmt = stmt.where(Examen.fecha_evaluacion <= hasta)
    if docente_id:
        stmt = stmt.where(Examen.docente_id == docente_id)
    examenes = (await db.scalars(stmt)).all()
    conteos_cal = await _contar_calificaciones_lote(db, [ex.id for ex in examenes])

    prog = programa.strip().upper() if programa else ""
    texto = q.strip().casefold()
    salida: list[schemas.ExamenDireccionOut] = []
    for ex in examenes:
        datos = _serializar_examen(ex, conteos_cal.get(ex.id, 0)).model_dump()
        datos["programa"] = (
            ex.asignacion.programa
            if ex.asignacion is not None and ex.asignacion.programa
            else PROGRAMA_MATEMATICAS
        )
        if prog and datos["programa"] != prog:
            continue
        if texto and not any(
            texto in str(datos.get(campo) or "").casefold()
            for campo in ("titulo", "descripcion", "docente_nombre", "modulo_nombre")
        ):
            continue
        salida.append(schemas.ExamenDireccionOut(**datos))
    return salida


@router.get(
    "/api/academico/examenes/{examen_id}/notas",
    response_model=list[schemas.CalificacionOut],
)
async def notas_examen_direccion(
    examen_id: int,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> list[schemas.CalificacionOut]:
    """Notas del examen para Dirección (solo Matemáticas)."""
    ex = await db.get(Examen, examen_id)
    if ex is None:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)
    return await _notas_examen_out(db, ex)


@router.put("/api/academico/examenes/{examen_id}/notas")
async def guardar_notas_examen_direccion(
    examen_id: int,
    datos: schemas.CalificacionesLoteIn,
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_directora),
) -> dict:
    """Permite a Dirección consultar y editar calificaciones de cualquier examen de Matemáticas."""
    ex = await db.get(Examen, examen_id)
    if ex is None:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)

    stmt_ids = select(Estudiante.id).where(
        Estudiante.docente_id == ex.docente_id,
        Estudiante.programa == PROGRAMA_MATEMATICAS,
    )
    if ex.asignacion_id is not None:
        stmt_ids = stmt_ids.where(Estudiante.asignacion_id == ex.asignacion_id)
    alumnos_ids = set((await db.scalars(stmt_ids)).all())

    existentes = {
        c.estudiante_id: c
        for c in (
            await db.scalars(select(Calificacion).where(Calificacion.examen_id == ex.id))
        ).all()
    }
    guardados = 0
    for item in datos.notas:
        if item.estudiante_id not in alumnos_ids:
            continue
        actual = existentes.get(item.estudiante_id)
        if actual is not None:
            actual.nota = item.nota
        else:
            db.add(
                Calificacion(
                    examen_id=ex.id,
                    estudiante_id=item.estudiante_id,
                    nota=item.nota,
                    created_at=ahora_lima(),
                )
            )
        guardados += 1
    await db.commit()
    return {"ok": True, "guardados": guardados, "mensaje": f"Se guardaron {guardados} calificación(es)."}


# ===========================================================================
# 3. REPORTES ACADÉMICOS PARA DIRECCIÓN / ADMIN
# ===========================================================================
@router.get("/api/academico/reportes")
async def reportes_academicos_direccion(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    programa: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> dict:
    await sincronizar_vigencia_estudiantes(db)
    fecha_desde = desde or hoy_lima().replace(day=1)
    fecha_hasta = hasta or hoy_lima()
    prog_filtro = programa.strip().upper() if programa else None

    stmt_est = (
        select(Estudiante)
        .where(Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO)
        .order_by(Estudiante.apellidos.asc())
    )
    if prog_filtro:
        stmt_est = stmt_est.where(Estudiante.programa == prog_filtro)
    if docente_id:
        stmt_est = stmt_est.where(Estudiante.docente_id == docente_id)
    estudiantes = (await db.scalars(stmt_est)).all()

    stmt_asist = (
        select(AsistenciaEstudiante)
        .join(Estudiante, AsistenciaEstudiante.estudiante_id == Estudiante.id)
        .where(
            AsistenciaEstudiante.fecha >= fecha_desde,
            AsistenciaEstudiante.fecha <= fecha_hasta,
        )
        .order_by(AsistenciaEstudiante.fecha.desc(), AsistenciaEstudiante.id.desc())
    )
    if prog_filtro:
        stmt_asist = stmt_asist.where(Estudiante.programa == prog_filtro)
    if docente_id:
        stmt_asist = stmt_asist.where(AsistenciaEstudiante.docente_id == docente_id)
    asistencias = (await db.scalars(stmt_asist)).all()

    stmt_ex = select(Examen).order_by(Examen.fecha_evaluacion.desc())
    if docente_id:
        stmt_ex = stmt_ex.where(Examen.docente_id == docente_id)
    if prog_filtro:
        stmt_ex = stmt_ex.join(AsignacionDocente, Examen.asignacion_id == AsignacionDocente.id).where(
            AsignacionDocente.programa == prog_filtro
        )
    examenes = (await db.scalars(stmt_ex)).all()

    stmt_obs = (
        select(ObservacionEstudiante)
        .join(Estudiante, ObservacionEstudiante.estudiante_id == Estudiante.id)
        .order_by(ObservacionEstudiante.fecha.desc(), ObservacionEstudiante.id.desc())
    )
    if prog_filtro:
        stmt_obs = stmt_obs.where(Estudiante.programa == prog_filtro)
    if docente_id:
        stmt_obs = stmt_obs.where(ObservacionEstudiante.docente_id == docente_id)
    observaciones = (await db.scalars(stmt_obs.limit(100))).all()

    fecha_ref = hoy_lima()
    vigentes = sum(1 for e in estudiantes if evaluar_vigencia(e, fecha_ref)[0] == VIGENCIA_VIGENTE)
    gracia = sum(1 for e in estudiantes if evaluar_vigencia(e, fecha_ref)[0] == VIGENCIA_GRACIA)
    caducados = len(estudiantes) - vigentes - gracia

    return {
        "resumen": {
            "total_estudiantes": len(estudiantes),
            "vigentes": vigentes,
            "en_gracia": gracia,
            "caducados": caducados,
            "total_adelanto": float(sum((Decimal(e.adelanto or 0) for e in estudiantes), Decimal("0"))),
            "total_saldo": float(sum((Decimal(e.saldo or 0) for e in estudiantes), Decimal("0"))),
            "asistencias_periodo": len(asistencias),
            "examenes": len(examenes),
        },
        "asistencias": [_asistencia_est_out(a).model_dump() for a in asistencias[:200]],
        "observaciones": [
            schemas.ObservacionOut(
                id=o.id,
                estudiante_id=o.estudiante_id,
                estudiante_nombre=o.estudiante.nombre_completo if o.estudiante else "",
                docente_id=o.docente_id,
                docente_nombre=o.docente.nombre_completo if o.docente else "",
                fecha=o.fecha,
                comentario=o.comentario,
                created_at=o.created_at,
            ).model_dump()
            for o in observaciones
        ],
    }


@router.get("/api/academico/reportes/export")
async def exportar_reporte_academico_direccion(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    programa: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    _u: Usuario = Depends(requiere_direccion_o_admin),
) -> Response:
    await sincronizar_vigencia_estudiantes(db)
    fecha_desde = desde or hoy_lima().replace(day=1)
    fecha_hasta = hasta or hoy_lima()
    prog_filtro = programa.strip().upper() if programa else None

    stmt_est = (
        select(Estudiante)
        .where(Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO)
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if prog_filtro:
        stmt_est = stmt_est.where(Estudiante.programa == prog_filtro)
    if docente_id:
        stmt_est = stmt_est.where(Estudiante.docente_id == docente_id)
    estudiantes = (await db.scalars(stmt_est)).all()

    stmt_asist = (
        select(AsistenciaEstudiante)
        .join(Estudiante, AsistenciaEstudiante.estudiante_id == Estudiante.id)
        .where(
            AsistenciaEstudiante.fecha >= fecha_desde,
            AsistenciaEstudiante.fecha <= fecha_hasta,
        )
        .order_by(AsistenciaEstudiante.fecha.desc(), AsistenciaEstudiante.id.desc())
    )
    if prog_filtro:
        stmt_asist = stmt_asist.where(Estudiante.programa == prog_filtro)
    if docente_id:
        stmt_asist = stmt_asist.where(AsistenciaEstudiante.docente_id == docente_id)
    asistencias = (await db.scalars(stmt_asist)).all()

    stmt_ex = select(Examen).order_by(Examen.fecha_evaluacion.asc(), Examen.id.asc())
    if docente_id:
        stmt_ex = stmt_ex.where(Examen.docente_id == docente_id)
    if prog_filtro:
        stmt_ex = stmt_ex.join(AsignacionDocente, Examen.asignacion_id == AsignacionDocente.id).where(
            AsignacionDocente.programa == prog_filtro
        )
    examenes = (await db.scalars(stmt_ex)).all()

    ex_ids = [e.id for e in examenes]
    calificaciones = (
        await db.scalars(select(Calificacion).where(Calificacion.examen_id.in_(ex_ids)))
    ).all() if ex_ids else []

    etiqueta = "Dirección General"
    if docente_id:
        doc = await db.get(Docente, docente_id)
        if doc:
            etiqueta = doc.nombre_completo

    contenido = await run_in_threadpool(
        utils_excel.exportar_grupo_docente,
        etiqueta,
        [_estudiante_out(e).model_dump() for e in estudiantes],
        [_asistencia_est_out(a).model_dump() for a in asistencias],
        [{"id": ex.id, "titulo": ex.titulo, "fecha_evaluacion": ex.fecha_evaluacion} for ex in examenes],
        [{"estudiante_id": c.estudiante_id, "examen_id": c.examen_id, "nota": float(c.nota)} for c in calificaciones],
        f"{fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}",
    )
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="reporte_academico_{hoy_lima().strftime("%Y%m%d")}.xlsx"',
            "Content-Length": str(len(contenido)),
        },
    )


# ===========================================================================
# 4. PORTAL DEL DOCENTE (Bloques, Alumnos, Escáner QR, Exámenes, Notas, Obs.)
# ===========================================================================
async def _validar_bloque_docente(
    db: AsyncSession, docente_id: int, asignacion_id: int | None
) -> AsignacionDocente | None:
    if asignacion_id is None:
        return None
    asig = await db.get(AsignacionDocente, asignacion_id)
    if asig is None or asig.docente_id != docente_id:
        raise HTTPException(
            status_code=403, detail="El bloque académico seleccionado no pertenece a tu carga."
        )
    return asig


@router.get("/api/portal/bloques")
async def portal_bloques_docente(
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    await sincronizar_vigencia_estudiantes(db)
    asigs = (
        await db.scalars(
            select(AsignacionDocente)
            .join(Horario, AsignacionDocente.horario_id == Horario.id)
            .where(AsignacionDocente.docente_id == docente.id, AsignacionDocente.activo.is_(True))
            .order_by(Horario.hora_inicio.asc(), AsignacionDocente.id.asc())
        )
    ).all()
    conteos = await _contar_matriculados_activos(db, [a.id for a in asigs])
    bloques = [_asignacion_out(a, conteos.get(a.id, 0)).model_dump() for a in asigs]

    hora_actual = ahora_lima().time()
    bloque_actual_id = None
    for a in asigs:
        if a.horario and a.horario.hora_inicio <= hora_actual < a.horario.hora_fin:
            bloque_actual_id = a.id
            break
    if bloque_actual_id is None:
        for a in asigs:
            if a.horario and a.horario.hora_inicio > hora_actual:
                bloque_actual_id = a.id
                break
    if bloque_actual_id is None and asigs:
        bloque_actual_id = asigs[0].id

    return {"bloques": bloques, "bloque_actual_id": bloque_actual_id}


@router.get("/api/portal/resumen")
async def portal_docente_resumen(
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    await sincronizar_vigencia_estudiantes(db)
    await _validar_bloque_docente(db, docente.id, asignacion_id)

    stmt_est = select(Estudiante).where(
        Estudiante.docente_id == docente.id,
        Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
    )
    if asignacion_id is not None:
        stmt_est = stmt_est.where(Estudiante.asignacion_id == asignacion_id)
    alumnos = (await db.scalars(stmt_est)).all()

    hoy_f = hoy_lima()
    vigentes = gracia = caducados = 0
    for a in alumnos:
        vig, _, _ = evaluar_vigencia(a, hoy_f)
        if vig == VIGENCIA_VIGENTE:
            vigentes += 1
        elif vig == VIGENCIA_GRACIA:
            gracia += 1
        else:
            caducados += 1

    stmt_asist = select(AsistenciaEstudiante).where(
        AsistenciaEstudiante.docente_id == docente.id,
        AsistenciaEstudiante.fecha == hoy_f,
    )
    if asignacion_id is not None:
        stmt_asist = stmt_asist.where(AsistenciaEstudiante.asignacion_id == asignacion_id)
    asist_hoy = (await db.scalars(stmt_asist)).all()

    stmt_ex = select(func.count()).select_from(Examen).where(Examen.docente_id == docente.id)
    if asignacion_id is not None:
        stmt_ex = stmt_ex.where(Examen.asignacion_id == asignacion_id)
    total_examenes = (await db.scalar(stmt_ex)) or 0

    return {
        "docente": {
            "id": docente.id,
            "nombre": docente.nombre_completo,
            "especialidad": docente.especialidad,
            "email": docente.email,
        },
        "fecha": hoy_f,
        "asignacion_id": asignacion_id,
        "total_alumnos": len(alumnos),
        "vigentes": vigentes,
        "en_gracia": gracia,
        "caducados": caducados,
        "asistencias_hoy": len(asist_hoy),
        "presentes_hoy": sum(1 for x in asist_hoy if x.estado == ESTADO_EST_PRESENTE),
        "tardanzas_hoy": sum(1 for x in asist_hoy if x.estado == ESTADO_EST_TARDANZA),
        "faltas_hoy": sum(1 for x in asist_hoy if x.estado == ESTADO_EST_FALTA),
        "total_examenes": total_examenes,
    }


@router.get("/api/portal/alumnos", response_model=list[schemas.EstudiantePortalOut])
async def portal_mis_alumnos(
    q: str = Query("", max_length=80),
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.EstudiantePortalOut]:
    await sincronizar_vigencia_estudiantes(db)
    await _validar_bloque_docente(db, docente.id, asignacion_id)

    stmt = (
        select(Estudiante)
        .where(
            Estudiante.docente_id == docente.id,
            Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
        )
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if asignacion_id is not None:
        stmt = stmt.where(Estudiante.asignacion_id == asignacion_id)
    if q.strip():
        patron = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Estudiante.nombres).like(patron),
                func.lower(Estudiante.apellidos).like(patron),
                func.lower(Estudiante.grado).like(patron),
                func.lower(Estudiante.numero_matricula).like(patron),
                func.lower(Estudiante.qr_token).like(patron),
            )
        )
    alumnos = (await db.scalars(stmt)).all()
    hoy_f = hoy_lima()
    ids = [a.id for a in alumnos]

    asist_map: dict[int, str] = {}
    obs_map: dict[int, int] = {}
    if ids:
        stmt_a = select(AsistenciaEstudiante).where(
            AsistenciaEstudiante.estudiante_id.in_(ids),
            AsistenciaEstudiante.fecha == hoy_f,
        )
        if asignacion_id is not None:
            stmt_a = stmt_a.where(AsistenciaEstudiante.asignacion_id == asignacion_id)
        asist_hoy = (await db.scalars(stmt_a)).all()
        asist_map = {a.estudiante_id: a.estado for a in asist_hoy}

        obs_counts = (
            await db.execute(
                select(ObservacionEstudiante.estudiante_id, func.count())
                .where(ObservacionEstudiante.estudiante_id.in_(ids))
                .group_by(ObservacionEstudiante.estudiante_id)
            )
        ).all()
        obs_map = {eid: int(cnt) for eid, cnt in obs_counts}

    resultado: list[schemas.EstudiantePortalOut] = []
    for e in alumnos:
        vig, dias_rest, permite = evaluar_vigencia(e, hoy_f)
        resultado.append(
            schemas.EstudiantePortalOut(
                id=e.id,
                numero_matricula=e.numero_matricula,
                nombres=e.nombres,
                apellidos=e.apellidos,
                nombre_completo=e.nombre_completo,
                programa=(e.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
                nivel=(e.nivel or NIVEL_PRIMARIA),  # type: ignore[arg-type]
                grado=e.grado,
                edad=e.edad,
                fecha_comienzo=e.fecha_comienzo,
                fecha_finalizacion=e.fecha_finalizacion,
                docente_id=e.docente_id,
                asignacion_id=e.asignacion_id,
                modulo_nombre=e.modulo_nombre,
                horario_texto=e.horario_texto,
                qr_token=e.qr_token,
                qr_activo=bool(e.qr_activo),
                dias_asistencia=_dias_asistencia_est(e),  # type: ignore[arg-type]
                es_avance_doble=_es_avance_doble_est(e),
                horario_extra_id=e.horario_extra_id,
                horario_extra_texto=e.horario_extra.rango_texto if e.horario_extra else "",
                dias_horario_extra=e.dias_horario_extra,  # type: ignore[arg-type]
                estado_vigencia=vig,  # type: ignore[arg-type]
                dias_gracia_restantes=dias_rest,
                permite_escaneo=permite,
                asistencia_hoy=asist_map.get(e.id),  # type: ignore[arg-type]
                total_observaciones=obs_map.get(e.id, 0),
            )
        )
    return resultado


@router.get("/api/portal/alumnos/scanner", response_model=list[schemas.EstudianteScannerOut])
async def portal_alumnos_scanner(
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.EstudianteScannerOut]:
    """Lista mínima precargada en JS para respuesta instantánea (< 150 ms)."""
    await sincronizar_vigencia_estudiantes(db)
    asig_b = await _validar_bloque_docente(db, docente.id, asignacion_id)
    if asig_b is not None:
        _asegurar_programa_matematicas(asig_b.programa)

    if asignacion_id is not None:
        stmt = (
            select(Estudiante)
            .where(
                Estudiante.docente_id == docente.id,
                Estudiante.asignacion_id == asignacion_id,
                Estudiante.programa == PROGRAMA_MATEMATICAS,
                Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
            )
            .order_by(Estudiante.apellidos.asc())
        )
    else:
        stmt = (
            select(Estudiante)
            .where(
                Estudiante.docente_id == docente.id,
                Estudiante.programa == PROGRAMA_MATEMATICAS,
                Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
            )
            .order_by(Estudiante.apellidos.asc())
        )
    alumnos = (await db.scalars(stmt)).all()
    hoy_f = hoy_lima()
    return [_estudiante_scanner_out(e, hoy_f) for e in alumnos]


@router.post("/api/portal/asistencias/escaneo", response_model=schemas.EscaneoEstudianteOut)
async def portal_escanear_estudiante(
    datos: schemas.EscaneoEstudianteIn,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> schemas.EscaneoEstudianteOut:
    token = datos.qr_token.strip().upper()
    if "TOKEN=" in token:
        token = token.split("TOKEN=")[-1].split("&")[0].strip()

    est = await db.scalar(select(Estudiante).where(func.upper(Estudiante.qr_token) == token))
    if est is None:
        raise HTTPException(status_code=404, detail="Código QR estudiantil no reconocido.")
    if est.estado_matricula == ESTADO_MAT_PREEVALUACION:
        raise HTTPException(
            status_code=403,
            detail="El estudiante está en lista de Pre-evaluación y aún no ha sido matriculado.",
        )
    _asegurar_programa_matematicas(est.programa)
    if est.docente_id != docente.id:
        raise HTTPException(
            status_code=403,
            detail="Este estudiante no está asignado a tu grupo.",
        )

    asig_id = datos.asignacion_id if datos.asignacion_id is not None else est.asignacion_id
    horario_id = datos.horario_id
    if datos.asignacion_id is not None:
        asig_b = await _validar_bloque_docente(db, docente.id, datos.asignacion_id)
        if asig_b is not None:
            _asegurar_programa_matematicas(asig_b.programa)
        if horario_id is None and asig_b is not None:
            horario_id = asig_b.horario_id
        if est.asignacion_id != datos.asignacion_id and est.horario_extra_id != horario_id:
            raise HTTPException(
                status_code=403,
                detail=f"{est.nombre_completo} pertenece a otro módulo/horario ({est.modulo_nombre} · {est.horario_texto}).",
            )
    if horario_id is None and est.asignacion is not None:
        horario_id = est.asignacion.horario_id

    momento = ahora_lima()
    fecha_actual = momento.date()
    vigencia, dias_rest, permite = evaluar_vigencia(est, fecha_actual)

    if not permite or vigencia == VIGENCIA_CADUCADO:
        if est.qr_activo:
            est.qr_activo = False
            await db.commit()
        raise HTTPException(
            status_code=403,
            detail=(
                f"QR CADUCADO / INACTIVO: {est.nombre_completo} venció el "
                f"{est.fecha_finalizacion.strftime('%d/%m/%Y')} y superó los 30 días de gracia. "
                "Solicita renovación en Dirección."
            ),
        )

    stmt_dup = select(AsistenciaEstudiante).where(
        AsistenciaEstudiante.estudiante_id == est.id,
        AsistenciaEstudiante.fecha == fecha_actual,
    )
    if horario_id is not None:
        stmt_dup = stmt_dup.where(AsistenciaEstudiante.horario_id == horario_id)
    elif asig_id is not None:
        stmt_dup = stmt_dup.where(AsistenciaEstudiante.asignacion_id == asig_id)
    else:
        stmt_dup = stmt_dup.where(AsistenciaEstudiante.horario_id.is_(None))
    existente = await db.scalar(stmt_dup)

    if existente is not None:
        hora_txt = existente.hora_escaneo.strftime("%H:%M:%S") if existente.hora_escaneo else "hoy"
        raise HTTPException(
            status_code=409,
            detail=f"{est.nombre_completo} ya registró {existente.estado} hoy en este turno ({hora_txt}).",
        )

    asistencia = AsistenciaEstudiante(
        estudiante_id=est.id,
        docente_id=docente.id,
        asignacion_id=asig_id,
        horario_id=horario_id,
        registrado_por_id=docente.id,
        registrado_por_rol=ROL_DOCENTE,
        registrado_por_nombre=f"Coach {docente.nombre_completo}",
        es_recuperacion=False,
        fecha=fecha_actual,
        hora_escaneo=momento.time().replace(microsecond=0),
        estado=datos.estado,
        created_at=momento,
    )
    nombre_est = est.nombre_completo
    db.add(asistencia)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"{nombre_est} ya cuenta con asistencia registrada hoy en este turno.",
        )
    asistencia = await _recargar_asistencia_est(db, asistencia.id)

    aviso = ""
    if vigencia == VIGENCIA_GRACIA:
        aviso = (
            f"PERIODO DE GRACIA: quedan {dias_rest} día(s) antes de la baja del QR. "
            "Informar a Dirección."
        )

    return schemas.EscaneoEstudianteOut(
        ok=True,
        mensaje=f"Asistencia ({datos.estado}) registrada correctamente.",
        aviso=aviso,
        asistencia=_asistencia_est_out(asistencia),
        estudiante=_estudiante_scanner_out(est, fecha_actual),
    )


@router.post("/api/portal/asistencias/manual", response_model=schemas.AsistenciaEstudianteOut)
async def portal_asistencia_manual(
    datos: schemas.AsistenciaEstudianteManualIn,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> schemas.AsistenciaEstudianteOut:
    est = await db.get(Estudiante, datos.estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    if est.estado_matricula == ESTADO_MAT_PREEVALUACION:
        raise HTTPException(
            status_code=403,
            detail="El estudiante está en lista de Pre-evaluación y aún no ha sido matriculado.",
        )
    _asegurar_programa_matematicas(est.programa)
    if est.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado en tu grupo.")

    asig_id = datos.asignacion_id if datos.asignacion_id is not None else est.asignacion_id
    horario_id = datos.horario_id
    if asig_id is not None:
        asig_obj = await db.get(AsignacionDocente, asig_id)
        if asig_obj is not None:
            _asegurar_programa_matematicas(asig_obj.programa)
            if horario_id is None:
                horario_id = asig_obj.horario_id
    if horario_id is None and est.asignacion is not None:
        horario_id = est.asignacion.horario_id

    fecha_obj = datos.fecha or hoy_lima()
    vigencia, _, permite = evaluar_vigencia(est, fecha_obj)
    if datos.estado != ESTADO_EST_FALTA and not permite:
        if est.qr_activo:
            est.qr_activo = False
            await db.commit()
        raise HTTPException(
            status_code=403,
            detail="QR CADUCADO / INACTIVO: el estudiante superó los 30 días de gracia.",
        )

    stmt_ex = select(AsistenciaEstudiante).where(
        AsistenciaEstudiante.estudiante_id == est.id,
        AsistenciaEstudiante.fecha == fecha_obj,
    )
    if horario_id is not None:
        stmt_ex = stmt_ex.where(AsistenciaEstudiante.horario_id == horario_id)
    elif asig_id is not None:
        stmt_ex = stmt_ex.where(AsistenciaEstudiante.asignacion_id == asig_id)
    else:
        stmt_ex = stmt_ex.where(AsistenciaEstudiante.horario_id.is_(None))
    existente = await db.scalar(stmt_ex)

    hora_actual = ahora_lima().time().replace(microsecond=0)
    if existente is not None:
        existente.estado = datos.estado
        existente.registrado_por_id = docente.id
        existente.registrado_por_rol = ROL_DOCENTE
        existente.registrado_por_nombre = f"Coach {docente.nombre_completo}"
        if datos.es_recuperacion:
            existente.es_recuperacion = True
        if datos.estado != ESTADO_EST_FALTA and existente.hora_escaneo is None:
            existente.hora_escaneo = hora_actual
        await db.commit()
        existente = await _recargar_asistencia_est(db, existente.id)
        return _asistencia_est_out(existente)

    nueva = AsistenciaEstudiante(
        estudiante_id=est.id,
        docente_id=docente.id,
        asignacion_id=asig_id,
        horario_id=horario_id,
        registrado_por_id=docente.id,
        registrado_por_rol=ROL_DOCENTE,
        registrado_por_nombre=f"Coach {docente.nombre_completo}",
        es_recuperacion=bool(datos.es_recuperacion),
        fecha=fecha_obj,
        hora_escaneo=hora_actual if datos.estado != ESTADO_EST_FALTA else None,
        estado=datos.estado,
        created_at=ahora_lima(),
    )
    db.add(nueva)
    await db.commit()
    nueva = await _recargar_asistencia_est(db, nueva.id)
    return _asistencia_est_out(nueva)


@router.get("/api/portal/asistencias", response_model=list[schemas.AsistenciaEstudianteOut])
async def portal_listar_asistencias(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    estudiante_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.AsistenciaEstudianteOut]:
    asig_b = await _validar_bloque_docente(db, docente.id, asignacion_id)
    if asig_b is not None:
        _asegurar_programa_matematicas(asig_b.programa)
    fecha_desde = desde or hoy_lima()
    fecha_hasta = hasta or hoy_lima()
    stmt = (
        select(AsistenciaEstudiante)
        .join(Estudiante, AsistenciaEstudiante.estudiante_id == Estudiante.id)
        .where(
            Estudiante.docente_id == docente.id,
            Estudiante.programa == PROGRAMA_MATEMATICAS,
            AsistenciaEstudiante.fecha >= fecha_desde,
            AsistenciaEstudiante.fecha <= fecha_hasta,
        )
        .order_by(AsistenciaEstudiante.fecha.desc(), AsistenciaEstudiante.id.desc())
    )
    if estudiante_id:
        stmt = stmt.where(AsistenciaEstudiante.estudiante_id == estudiante_id)
    if asignacion_id is not None:
        stmt = stmt.where(AsistenciaEstudiante.asignacion_id == asignacion_id)
    filas = (await db.scalars(stmt)).all()
    return [_asistencia_est_out(a) for a in filas]


# ---------------------------------------------------------------------------
# Exámenes y Calificaciones (Docente)
# ---------------------------------------------------------------------------
def _serializar_examen(ex: Examen, total_calificados: int) -> schemas.ExamenOut:
    return schemas.ExamenOut(
        id=ex.id,
        docente_id=ex.docente_id,
        docente_nombre=ex.docente.nombre_completo if ex.docente else "",
        asignacion_id=ex.asignacion_id,
        modulo_nombre=ex.asignacion.modulo.nombre if (ex.asignacion and ex.asignacion.modulo) else "",
        horario_texto=ex.asignacion.horario.rango_texto if (ex.asignacion and ex.asignacion.horario) else "",
        titulo=ex.titulo,
        descripcion=ex.descripcion or "",
        fecha_evaluacion=ex.fecha_evaluacion,
        archivo_url=ex.archivo_url or "",
        created_at=ex.created_at,
        total_calificados=int(total_calificados),
    )


async def _contar_calificaciones_lote(db: AsyncSession, examen_ids: list[int]) -> dict[int, int]:
    if not examen_ids:
        return {}
    filas = (
        await db.execute(
            select(Calificacion.examen_id, func.count())
            .where(Calificacion.examen_id.in_(examen_ids))
            .group_by(Calificacion.examen_id)
        )
    ).all()
    return {int(eid): int(cnt) for eid, cnt in filas}


async def _examen_out(db: AsyncSession, ex: Examen) -> schemas.ExamenOut:
    cnt = (
        await db.scalar(
            select(func.count()).select_from(Calificacion).where(Calificacion.examen_id == ex.id)
        )
    ) or 0
    return _serializar_examen(ex, int(cnt))


@router.get("/api/portal/examenes", response_model=list[schemas.ExamenOut])
async def portal_listar_examenes(
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.ExamenOut]:
    asig_b = await _validar_bloque_docente(db, docente.id, asignacion_id)
    if asig_b is not None:
        _asegurar_programa_matematicas(asig_b.programa)
    stmt = (
        select(Examen)
        .where(Examen.docente_id == docente.id)
        .order_by(Examen.fecha_evaluacion.desc(), Examen.id.desc())
    )
    if asignacion_id is not None:
        stmt = stmt.where(Examen.asignacion_id == asignacion_id)
    examenes = [
        ex
        for ex in (await db.scalars(stmt)).all()
        if not (ex.asignacion is not None and ex.asignacion.programa == PROGRAMA_NEUROKIDS)
    ]
    conteos = await _contar_calificaciones_lote(db, [ex.id for ex in examenes])
    return [_serializar_examen(ex, conteos.get(ex.id, 0)) for ex in examenes]


@router.post("/api/portal/examenes", response_model=schemas.ExamenOut, status_code=201)
async def portal_crear_examen(
    datos: schemas.ExamenCreate,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> schemas.ExamenOut:
    asig_b = await _validar_bloque_docente(db, docente.id, datos.asignacion_id)
    if asig_b is not None:
        _asegurar_programa_matematicas(asig_b.programa)
    ex = Examen(
        docente_id=docente.id,
        asignacion_id=datos.asignacion_id,
        titulo=datos.titulo,
        descripcion=datos.descripcion,
        fecha_evaluacion=datos.fecha_evaluacion,
        archivo_url=datos.archivo_url,
        created_at=ahora_lima(),
    )
    db.add(ex)
    await db.commit()
    await db.refresh(ex)
    return await _examen_out(db, ex)


@router.put("/api/portal/examenes/{examen_id}", response_model=schemas.ExamenOut)
async def portal_editar_examen(
    examen_id: int,
    datos: schemas.ExamenUpdate,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> schemas.ExamenOut:
    ex = await db.get(Examen, examen_id)
    if ex is None or ex.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    cambios = datos.model_dump(exclude_unset=True)
    if "asignacion_id" in cambios:
        asig_b = await _validar_bloque_docente(db, docente.id, cambios["asignacion_id"])
        if asig_b is not None:
            _asegurar_programa_matematicas(asig_b.programa)
    for campo, valor in cambios.items():
        setattr(ex, campo, valor)
    await db.commit()
    await db.refresh(ex)
    return await _examen_out(db, ex)


@router.delete("/api/portal/examenes/{examen_id}")
async def portal_eliminar_examen(
    examen_id: int,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    ex = await db.get(Examen, examen_id)
    if ex is None or ex.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    await db.delete(ex)
    await db.commit()
    return {"ok": True, "mensaje": "Examen eliminado."}


@router.post("/api/portal/examenes/{examen_id}/archivo")
async def portal_subir_archivo_examen(
    examen_id: int,
    archivo: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    ex = await db.get(Examen, examen_id)
    if ex is None or ex.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)
    contenido = await archivo.read()
    if len(contenido) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="El archivo no debe superar 5 MB.")
    ext = Path(archivo.filename or "adjunto.pdf").suffix.lower()
    if ext not in {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(
            status_code=400,
            detail="Formato no permitido. Usa PDF, Word o imagen (JPG/PNG).",
        )
    if not _firma_archivo_valida(ext, contenido[:16]):
        raise HTTPException(
            status_code=400,
            detail="El contenido del archivo no coincide con su extensión.",
        )
    EXAMENES_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    nombre_seguro = f"examen_{ex.id}{ext}"
    destino = EXAMENES_UPLOAD_DIR / nombre_seguro
    await run_in_threadpool(destino.write_bytes, contenido)
    ex.archivo_url = f"/static/uploads/examenes/{nombre_seguro}"
    await db.commit()
    return {"ok": True, "archivo_url": ex.archivo_url}


@router.get("/api/portal/examenes/{examen_id}/notas", response_model=list[schemas.CalificacionOut])
async def portal_listar_notas_examen(
    examen_id: int,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.CalificacionOut]:
    ex = await db.get(Examen, examen_id)
    if ex is None or ex.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)
    return await _notas_examen_out(db, ex)


@router.put("/api/portal/examenes/{examen_id}/notas")
async def portal_guardar_notas_lote(
    examen_id: int,
    datos: schemas.CalificacionesLoteIn,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    ex = await db.get(Examen, examen_id)
    if ex is None or ex.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)

    stmt_ids = select(Estudiante.id).where(Estudiante.docente_id == docente.id)
    if ex.asignacion_id is not None:
        stmt_ids = stmt_ids.where(Estudiante.asignacion_id == ex.asignacion_id)
    alumnos_ids = set((await db.scalars(stmt_ids)).all())

    existentes = {
        c.estudiante_id: c
        for c in (
            await db.scalars(select(Calificacion).where(Calificacion.examen_id == ex.id))
        ).all()
    }

    guardados = 0
    for item in datos.notas:
        if item.estudiante_id not in alumnos_ids:
            continue
        actual = existentes.get(item.estudiante_id)
        if actual is not None:
            actual.nota = item.nota
        else:
            db.add(
                Calificacion(
                    examen_id=ex.id,
                    estudiante_id=item.estudiante_id,
                    nota=item.nota,
                    created_at=ahora_lima(),
                )
            )
        guardados += 1

    await db.commit()
    return {"ok": True, "guardados": guardados, "mensaje": f"Se guardaron {guardados} calificación(es)."}


# ---------------------------------------------------------------------------
# Detalle de Alumno y Observaciones (Docente)
# ---------------------------------------------------------------------------
@router.get("/api/portal/alumnos/{estudiante_id}/detalle")
async def portal_detalle_alumno(
    estudiante_id: int,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    est = await db.get(Estudiante, estudiante_id)
    if est is None or est.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado en tu grupo.")

    asistencias = (
        await db.scalars(
            select(AsistenciaEstudiante)
            .where(AsistenciaEstudiante.estudiante_id == est.id)
            .order_by(AsistenciaEstudiante.fecha.desc())
            .limit(30)
        )
    ).all()
    cals = (
        await db.scalars(
            select(Calificacion)
            .join(Examen, Calificacion.examen_id == Examen.id)
            .where(Calificacion.estudiante_id == est.id, Examen.docente_id == docente.id)
            .order_by(Examen.fecha_evaluacion.desc())
        )
    ).all()
    obs = (
        await db.scalars(
            select(ObservacionEstudiante)
            .where(ObservacionEstudiante.estudiante_id == est.id)
            .order_by(ObservacionEstudiante.fecha.desc(), ObservacionEstudiante.id.desc())
        )
    ).all()

    vig, dias_rest, permite = evaluar_vigencia(est)
    return {
        "estudiante": schemas.EstudiantePortalOut(
            id=est.id,
            numero_matricula=est.numero_matricula,
            nombres=est.nombres,
            apellidos=est.apellidos,
            nombre_completo=est.nombre_completo,
            programa=(est.programa or PROGRAMA_MATEMATICAS),  # type: ignore[arg-type]
            nivel=(est.nivel or NIVEL_PRIMARIA),  # type: ignore[arg-type]
            grado=est.grado,
            edad=est.edad,
            fecha_comienzo=est.fecha_comienzo,
            fecha_finalizacion=est.fecha_finalizacion,
            docente_id=est.docente_id,
            asignacion_id=est.asignacion_id,
            modulo_nombre=est.modulo_nombre,
            horario_texto=est.horario_texto,
            qr_token=est.qr_token,
            qr_activo=bool(est.qr_activo),
            estado_vigencia=vig,  # type: ignore[arg-type]
            dias_gracia_restantes=dias_rest,
            permite_escaneo=permite,
            total_observaciones=len(obs),
        ).model_dump(),
        "asistencias": [_asistencia_est_out(a).model_dump() for a in asistencias],
        "calificaciones": [
            {
                "examen_id": c.examen_id,
                "examen_titulo": c.examen.titulo if c.examen else "",
                "fecha_evaluacion": c.examen.fecha_evaluacion if c.examen else None,
                "nota": float(c.nota),
            }
            for c in cals
        ],
        "observaciones": [
            schemas.ObservacionOut(
                id=o.id,
                estudiante_id=o.estudiante_id,
                estudiante_nombre=est.nombre_completo,
                docente_id=o.docente_id,
                docente_nombre=o.docente.nombre_completo if o.docente else "",
                fecha=o.fecha,
                comentario=o.comentario,
                created_at=o.created_at,
            ).model_dump()
            for o in obs
        ],
    }


@router.get(
    "/api/portal/alumnos/{estudiante_id}/observaciones",
    response_model=list[schemas.ObservacionOut],
)
async def portal_listar_observaciones(
    estudiante_id: int,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> list[schemas.ObservacionOut]:
    est = await db.get(Estudiante, estudiante_id)
    if est is None or est.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado en tu grupo.")
    obs = (
        await db.scalars(
            select(ObservacionEstudiante)
            .where(ObservacionEstudiante.estudiante_id == est.id)
            .order_by(ObservacionEstudiante.fecha.desc(), ObservacionEstudiante.id.desc())
        )
    ).all()
    return [
        schemas.ObservacionOut(
            id=o.id,
            estudiante_id=o.estudiante_id,
            estudiante_nombre=est.nombre_completo,
            docente_id=o.docente_id,
            docente_nombre=o.docente.nombre_completo if o.docente else "",
            fecha=o.fecha,
            comentario=o.comentario,
            created_at=o.created_at,
        )
        for o in obs
    ]


@router.post(
    "/api/portal/alumnos/{estudiante_id}/observaciones",
    response_model=schemas.ObservacionOut,
    status_code=201,
)
async def portal_crear_observacion(
    estudiante_id: int,
    datos: schemas.ObservacionCreate,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> schemas.ObservacionOut:
    est = await db.get(Estudiante, estudiante_id)
    if est is None or est.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado en tu grupo.")
    obs = ObservacionEstudiante(
        estudiante_id=est.id,
        docente_id=docente.id,
        fecha=datos.fecha or hoy_lima(),
        comentario=datos.comentario,
        created_at=ahora_lima(),
    )
    db.add(obs)
    await db.commit()
    await db.refresh(obs)
    return schemas.ObservacionOut(
        id=obs.id,
        estudiante_id=obs.estudiante_id,
        estudiante_nombre=est.nombre_completo,
        docente_id=obs.docente_id,
        docente_nombre=docente.nombre_completo,
        fecha=obs.fecha,
        comentario=obs.comentario,
        created_at=obs.created_at,
    )


@router.delete("/api/portal/observaciones/{obs_id}")
async def portal_eliminar_observacion(
    obs_id: int,
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> dict:
    obs = await db.get(ObservacionEstudiante, obs_id)
    if obs is None or obs.docente_id != docente.id:
        raise HTTPException(status_code=404, detail="Observación no encontrada.")
    await db.delete(obs)
    await db.commit()
    return {"ok": True, "mensaje": "Observación eliminada."}


@router.get("/api/portal/export")
async def portal_exportar_grupo(
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    docente: Docente = Depends(requiere_docente),
) -> Response:
    await sincronizar_vigencia_estudiantes(db)
    asig = await _validar_bloque_docente(db, docente.id, asignacion_id)
    fecha_desde = desde or hoy_lima().replace(day=1)
    fecha_hasta = hasta or hoy_lima()

    stmt_est = (
        select(Estudiante)
        .where(Estudiante.docente_id == docente.id)
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if asignacion_id is not None:
        stmt_est = stmt_est.where(Estudiante.asignacion_id == asignacion_id)
    alumnos = (await db.scalars(stmt_est)).all()

    stmt_a = (
        select(AsistenciaEstudiante)
        .join(Estudiante, AsistenciaEstudiante.estudiante_id == Estudiante.id)
        .where(
            Estudiante.docente_id == docente.id,
            AsistenciaEstudiante.fecha >= fecha_desde,
            AsistenciaEstudiante.fecha <= fecha_hasta,
        )
        .order_by(AsistenciaEstudiante.fecha.desc(), AsistenciaEstudiante.id.desc())
    )
    if asignacion_id is not None:
        stmt_a = stmt_a.where(AsistenciaEstudiante.asignacion_id == asignacion_id)
    asistencias = (await db.scalars(stmt_a)).all()

    stmt_ex = (
        select(Examen)
        .where(Examen.docente_id == docente.id)
        .order_by(Examen.fecha_evaluacion.asc(), Examen.id.asc())
    )
    if asignacion_id is not None:
        stmt_ex = stmt_ex.where(Examen.asignacion_id == asignacion_id)
    examenes = (await db.scalars(stmt_ex)).all()

    ex_ids = [e.id for e in examenes]
    calificaciones = (
        await db.scalars(select(Calificacion).where(Calificacion.examen_id.in_(ex_ids)))
    ).all() if ex_ids else []

    etiqueta = docente.nombre_completo
    if asig is not None:
        etiqueta = f"{docente.nombre_completo} · {asig.etiqueta_bloque}"

    contenido = await run_in_threadpool(
        utils_excel.exportar_grupo_docente,
        etiqueta,
        [_estudiante_scanner_out(e).model_dump() for e in alumnos],
        [_asistencia_est_out(a).model_dump() for a in asistencias],
        [{"id": ex.id, "titulo": ex.titulo, "fecha_evaluacion": ex.fecha_evaluacion} for ex in examenes],
        [{"estudiante_id": c.estudiante_id, "examen_id": c.examen_id, "nota": float(c.nota)} for c in calificaciones],
        f"{fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}",
    )
    nombre = f"grupo_{docente.qr_token}_{hoy_lima().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
        },
    )


# ===========================================================================
# 5. LLAMAR LISTA COMPARTIDO (COACHS, SECRETARÍA Y DIRECCIÓN)
# ===========================================================================
_DIAS_SEMANA_ES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


def _grupo_dia_fecha(f: date) -> str:
    wd = f.weekday()
    if wd in (0, 2, 4):
        return DIAS_LMV
    if wd in (1, 3, 5):
        return DIAS_MJS
    return "DOM"


def _etiqueta_actor(actor: Usuario | Docente) -> str:
    if actor.rol == ROL_DOCENTE:
        return f"Coach {actor.nombre_completo}"
    if actor.rol == ROL_ADMIN:
        return f"Secretaría ({actor.nombre})"
    return f"Dirección ({actor.nombre})"


@router.get("/api/academico/llamar-lista")
async def llamar_lista_obtener(
    programa: schemas.Programa = Query(PROGRAMA_MATEMATICAS),
    fecha: Optional[date] = Query(None),
    horario_id: Optional[int] = Query(None),
    docente_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> dict:
    _asegurar_programa_matematicas(programa)
    await sincronizar_vigencia_estudiantes(db)
    fecha_obj = fecha or hoy_lima()
    dia_semana = _DIAS_SEMANA_ES[fecha_obj.weekday()]
    grupo_dia = _grupo_dia_fecha(fecha_obj)

    horarios = (
        await db.scalars(
            select(Horario)
            .where(Horario.activo.is_(True), Horario.programa == PROGRAMA_MATEMATICAS)
            .order_by(Horario.hora_inicio.asc())
        )
    ).all()
    if horario_id is None and horarios:
        horario_id = horarios[0].id

    asigs_mat = (
        await db.scalars(
            select(AsignacionDocente)
            .where(
                AsignacionDocente.activo.is_(True),
                AsignacionDocente.programa == PROGRAMA_MATEMATICAS,
            )
            .order_by(AsignacionDocente.id.asc())
        )
    ).all()
    docentes_opciones = sorted(
        {(a.docente_id, a.docente_nombre if hasattr(a, "docente_nombre") else (a.docente.nombre_completo if a.docente else f"Docente {a.docente_id}")) for a in asigs_mat},
        key=lambda x: x[1],
    )
    asignaciones_opciones = [
        {
            "id": a.id,
            "docente_id": a.docente_id,
            "docente_nombre": a.docente.nombre_completo if a.docente else "",
            "horario_id": a.horario_id,
            "etiqueta": f"{a.etiqueta_bloque} — {a.docente.nombre_completo if a.docente else ''}",
        }
        for a in asigs_mat
    ]

    stmt_est = (
        select(Estudiante)
        .where(
            Estudiante.programa == PROGRAMA_MATEMATICAS,
            Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
        )
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if actor.rol == ROL_DOCENTE:
        stmt_est = stmt_est.where(Estudiante.docente_id == actor.id)
    elif docente_id is not None:
        stmt_est = stmt_est.where(Estudiante.docente_id == docente_id)
    if asignacion_id is not None:
        stmt_est = stmt_est.where(Estudiante.asignacion_id == asignacion_id)

    estudiantes = (await db.scalars(stmt_est)).all()

    est_ids = [e.id for e in estudiantes]
    asist_map: dict[int, AsistenciaEstudiante] = {}
    sem_counts: dict[int, int] = {}

    if est_ids:
        if horario_id is not None:
            asist_dia = (
                await db.scalars(
                    select(AsistenciaEstudiante).where(
                        AsistenciaEstudiante.estudiante_id.in_(est_ids),
                        AsistenciaEstudiante.fecha == fecha_obj,
                        AsistenciaEstudiante.horario_id == horario_id,
                    )
                )
            ).all()
            asist_map = {a.estudiante_id: a for a in asist_dia}

        lunes_sem = fecha_obj - timedelta(days=fecha_obj.weekday())
        sabado_sem = lunes_sem + timedelta(days=5)
        sem_rows = (
            await db.execute(
                select(AsistenciaEstudiante.estudiante_id, func.count())
                .where(
                    AsistenciaEstudiante.estudiante_id.in_(est_ids),
                    AsistenciaEstudiante.fecha >= lunes_sem,
                    AsistenciaEstudiante.fecha <= sabado_sem,
                    AsistenciaEstudiante.estado.in_([ESTADO_EST_PRESENTE, ESTADO_EST_TARDANZA]),
                )
                .group_by(AsistenciaEstudiante.estudiante_id)
            )
        ).all()
        sem_counts = {int(eid): int(cnt) for eid, cnt in sem_rows}

    alumnos: list[dict] = []
    otros_alumnos: list[dict] = []

    for e in estudiantes:
        vig, dias_rest, permite = evaluar_vigencia(e, fecha_obj)
        if not permite and e.id not in asist_map:
            continue

        # Matemáticas es toda la semana (no interdiario): todos los alumnos del turno asisten Lun–Sáb
        en_principal = bool(
            horario_id is not None
            and e.asignacion
            and e.asignacion.horario_id == horario_id
        )
        en_extra = bool(
            horario_id is not None
            and e.horario_extra_id == horario_id
        )
        asig_hoy = asist_map.get(e.id)

        meta_sem = 6 + (6 if e.horario_extra_id is not None else 0)
        es_doble = _es_avance_doble_est(e)
        item = {
            "id": e.id,
            "numero_matricula": e.numero_matricula,
            "nombre_completo": e.nombre_completo,
            "programa": e.programa or PROGRAMA_MATEMATICAS,
            "nivel": e.nivel or NIVEL_PRIMARIA,
            "grado": e.grado,
            "docente_id": e.docente_id,
            "docente_nombre": e.docente_nombre,
            "modulo_nombre": e.modulo_nombre,
            "horario_texto": e.horario_texto,
            "dias_asistencia": DIAS_LUN_SAB,
            "es_avance_doble": es_doble,
            "horario_extra_id": e.horario_extra_id,
            "horario_extra_texto": e.horario_extra.rango_texto if e.horario_extra else "",
            "dias_horario_extra": e.dias_horario_extra,
            "estado_vigencia": vig,
            "dias_gracia_restantes": dias_rest,
            "permite_escaneo": permite,
            "asistencias_semana": sem_counts.get(e.id, 0),
            "meta_semana": meta_sem,
            "estado_hoy": asig_hoy.estado if asig_hoy else None,
            "hora_escaneo": asig_hoy.hora_escaneo.strftime("%H:%M") if (asig_hoy and asig_hoy.hora_escaneo) else "",
            "registrado_por_nombre": asig_hoy.registrado_por_nombre if asig_hoy else "",
            "registrado_por_rol": asig_hoy.registrado_por_rol if asig_hoy else "",
            "es_recuperacion": bool(asig_hoy.es_recuperacion) if asig_hoy else False,
        }

        if en_principal or en_extra or asig_hoy is not None:
            alumnos.append(item)
        else:
            otros_alumnos.append(item)

    return {
        "programa": programa,
        "fecha": fecha_obj.isoformat(),
        "dia_semana": dia_semana,
        "grupo_dia": grupo_dia,
        "horario_id": horario_id,
        "horarios": [schemas.HorarioOut.model_validate(h).model_dump() for h in horarios],
        "docentes": [{"id": d_id, "nombre_completo": d_nom} for d_id, d_nom in docentes_opciones],
        "asignaciones": asignaciones_opciones,
        "alumnos": alumnos,
        "otros_alumnos": otros_alumnos,
    }


@router.post("/api/academico/llamar-lista/marcar", response_model=schemas.AsistenciaEstudianteOut)
async def llamar_lista_marcar(
    datos: schemas.LlamarListaMarcarIn,
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> schemas.AsistenciaEstudianteOut:
    est = await db.get(Estudiante, datos.estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    if est.estado_matricula == ESTADO_MAT_PREEVALUACION:
        raise HTTPException(
            status_code=403,
            detail="El estudiante está en lista de Pre-evaluación y aún no ha sido matriculado.",
        )
    _asegurar_programa_matematicas(est.programa)
    hor = await db.get(Horario, datos.horario_id)
    if hor is None:
        raise HTTPException(status_code=404, detail="Horario no encontrado.")

    fecha_obj = datos.fecha or hoy_lima()
    vig, _, permite = evaluar_vigencia(est, fecha_obj)
    if datos.estado != ESTADO_EST_FALTA and not permite:
        if est.qr_activo:
            est.qr_activo = False
            await db.commit()
        raise HTTPException(
            status_code=403,
            detail="QR CADUCADO / INACTIVO: el estudiante superó los 30 días de gracia.",
        )

    existente = await db.scalar(
        select(AsistenciaEstudiante).where(
            AsistenciaEstudiante.estudiante_id == est.id,
            AsistenciaEstudiante.fecha == fecha_obj,
            AsistenciaEstudiante.horario_id == datos.horario_id,
        )
    )
    hora_actual = ahora_lima().time().replace(microsecond=0)
    etiqueta_reg = _etiqueta_actor(actor)
    doc_id = actor.id if actor.rol == ROL_DOCENTE else est.docente_id

    if existente is not None:
        existente.estado = datos.estado
        existente.registrado_por_id = actor.id
        existente.registrado_por_rol = actor.rol
        existente.registrado_por_nombre = etiqueta_reg
        if datos.es_recuperacion:
            existente.es_recuperacion = True
        if datos.estado != ESTADO_EST_FALTA and existente.hora_escaneo is None:
            existente.hora_escaneo = hora_actual
        await db.commit()
        existente = await _recargar_asistencia_est(db, existente.id)
        return _asistencia_est_out(existente)

    nueva = AsistenciaEstudiante(
        estudiante_id=est.id,
        docente_id=doc_id,
        asignacion_id=est.asignacion_id,
        horario_id=datos.horario_id,
        registrado_por_id=actor.id,
        registrado_por_rol=actor.rol,
        registrado_por_nombre=etiqueta_reg,
        es_recuperacion=bool(datos.es_recuperacion),
        fecha=fecha_obj,
        hora_escaneo=hora_actual if datos.estado != ESTADO_EST_FALTA else None,
        estado=datos.estado,
        created_at=ahora_lima(),
    )
    db.add(nueva)
    await db.commit()
    nueva = await _recargar_asistencia_est(db, nueva.id)
    return _asistencia_est_out(nueva)


@router.get("/api/academico/asistencias/imprimible", response_class=HTMLResponse)
async def reporte_asistencias_imprimible(
    request: Request,
    programa: schemas.Programa = Query(PROGRAMA_MATEMATICAS),
    fecha: Optional[date] = Query(None),
    horario_id: Optional[int] = Query(None),
    docente_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    autoprint: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> HTMLResponse:
    """Vista HTML A4 limpia con @media print para guardar como PDF y compartir en WhatsApp."""
    _asegurar_programa_matematicas(programa)
    data = await llamar_lista_obtener(
        programa=programa,
        fecha=fecha,
        horario_id=horario_id,
        docente_id=docente_id,
        asignacion_id=asignacion_id,
        db=db,
        actor=actor,
    )
    hor_obj = await db.get(Horario, data["horario_id"]) if data.get("horario_id") else None
    horario_texto = hor_obj.rango_texto if hor_obj else "Todos los turnos"
    doc_nombre = "Todos los docentes"
    if actor.rol == ROL_DOCENTE:
        doc_nombre = f"Prof. {actor.nombre_completo}"
    elif docente_id:
        doc_obj = await db.get(Docente, docente_id)
        if doc_obj:
            doc_nombre = f"Prof. {doc_obj.nombre_completo}"
    elif asignacion_id:
        asig_obj = await db.get(AsignacionDocente, asignacion_id)
        if asig_obj and asig_obj.docente:
            doc_nombre = f"Prof. {asig_obj.docente.nombre_completo}"

    alumnos = data.get("alumnos", [])
    presentes = sum(1 for a in alumnos if a.get("estado_hoy") == ESTADO_EST_PRESENTE)
    tardanzas = sum(1 for a in alumnos if a.get("estado_hoy") == ESTADO_EST_TARDANZA)
    faltas = sum(1 for a in alumnos if a.get("estado_hoy") == ESTADO_EST_FALTA)
    sin_marcar = sum(1 for a in alumnos if not a.get("estado_hoy"))

    fecha_obj = date.fromisoformat(data["fecha"])
    respuesta = templates.TemplateResponse(
        "reporte_asistencia_print.html",
        {
            "request": request,
            "fecha_texto": fecha_obj.strftime("%d/%m/%Y"),
            "dia_semana": data.get("dia_semana", ""),
            "grupo_dia": data.get("grupo_dia", ""),
            "horario_texto": horario_texto,
            "docente_nombre": doc_nombre,
            "alumnos": alumnos,
            "presentes": presentes,
            "tardanzas": tardanzas,
            "faltas": faltas,
            "sin_marcar": sin_marcar,
            "autoprint": autoprint,
            "fecha_emision": ahora_lima().strftime("%d/%m/%Y %H:%M"),
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@router.get("/api/academico/examenes/{examen_id}/imprimible", response_class=HTMLResponse)
async def reporte_notas_imprimible(
    examen_id: int,
    request: Request,
    autoprint: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> HTMLResponse:
    """Vista HTML A4 limpia con @media print de notas del examen para guardar como PDF."""
    ex = await db.get(Examen, examen_id)
    if ex is None:
        raise HTTPException(status_code=404, detail="Examen no encontrado.")
    if ex.asignacion is not None:
        _asegurar_programa_matematicas(ex.asignacion.programa)
    if actor.rol == ROL_DOCENTE and ex.docente_id != actor.id:
        raise HTTPException(status_code=403, detail="Este examen pertenece a otro docente.")

    notas = await _notas_examen_out(db, ex)
    est_ids = [n.estudiante_id for n in notas]
    obs_map: dict[int, str] = {}
    if est_ids:
        obs_rows = (
            await db.scalars(
                select(ObservacionEstudiante)
                .where(ObservacionEstudiante.estudiante_id.in_(est_ids))
                .order_by(ObservacionEstudiante.fecha.desc(), ObservacionEstudiante.id.desc())
            )
        ).all()
        for o in obs_rows:
            if o.estudiante_id not in obs_map and (o.comentario or "").strip():
                obs_map[o.estudiante_id] = o.comentario.strip()

    filas = [
        {
            "numero_matricula": n.numero_matricula,
            "estudiante_nombre": n.estudiante_nombre,
            "estudiante_grado": n.estudiante_grado,
            "nota": n.nota,
            "observacion": obs_map.get(n.estudiante_id, ""),
        }
        for n in notas
    ]
    calificadas = [n.nota for n in notas if n.nota is not None]
    promedio = round(sum(calificadas) / len(calificadas), 2) if calificadas else None

    respuesta = templates.TemplateResponse(
        "reporte_notas_print.html",
        {
            "request": request,
            "examen": ex,
            "docente_nombre": ex.docente.nombre_completo if ex.docente else "Sin asignar",
            "modulo_nombre": ex.asignacion.modulo.nombre if (ex.asignacion and ex.asignacion.modulo) else "Matemáticas",
            "horario_texto": ex.asignacion.horario.rango_texto if (ex.asignacion and ex.asignacion.horario) else "General",
            "fecha_texto": ex.fecha_evaluacion.strftime("%d/%m/%Y"),
            "filas": filas,
            "total_alumnos": len(filas),
            "total_calificados": len(calificadas),
            "promedio": promedio,
            "autoprint": autoprint,
            "fecha_emision": ahora_lima().strftime("%d/%m/%Y %H:%M"),
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@router.get("/api/academico/notas/consolidado/imprimible", response_class=HTMLResponse)
async def reporte_notas_consolidado_imprimible(
    request: Request,
    asignacion_id: Optional[int] = Query(None),
    docente_id: Optional[int] = Query(None),
    autoprint: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> HTMLResponse:
    """Sábana imprimible (PDF vía @media print) con todos los exámenes y promedio final del bloque."""
    doc_id_obj = actor.id if actor.rol == ROL_DOCENTE else docente_id
    asig_obj: AsignacionDocente | None = None
    if asignacion_id is not None:
        asig_obj = await db.get(AsignacionDocente, asignacion_id)
        if asig_obj is None:
            raise HTTPException(status_code=404, detail="Bloque académico no encontrado.")
        _asegurar_programa_matematicas(asig_obj.programa)
        if actor.rol == ROL_DOCENTE and asig_obj.docente_id != actor.id:
            raise HTTPException(status_code=403, detail="Este bloque pertenece a otro docente.")
        doc_id_obj = asig_obj.docente_id

    stmt_est = (
        select(Estudiante)
        .where(
            Estudiante.programa == PROGRAMA_MATEMATICAS,
            Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
        )
        .order_by(Estudiante.apellidos.asc(), Estudiante.nombres.asc())
    )
    if asig_obj is not None:
        stmt_est = stmt_est.where(Estudiante.asignacion_id == asig_obj.id)
    elif doc_id_obj is not None:
        stmt_est = stmt_est.where(Estudiante.docente_id == doc_id_obj)
    alumnos = list((await db.scalars(stmt_est)).all())

    stmt_ex = select(Examen).order_by(Examen.fecha_evaluacion.asc(), Examen.id.asc())
    if asig_obj is not None:
        stmt_ex = stmt_ex.where(Examen.asignacion_id == asig_obj.id)
    elif doc_id_obj is not None:
        stmt_ex = stmt_ex.where(Examen.docente_id == doc_id_obj)
    examenes = [
        ex
        for ex in (await db.scalars(stmt_ex)).all()
        if not (ex.asignacion is not None and ex.asignacion.programa == PROGRAMA_NEUROKIDS)
    ]

    ex_ids = [ex.id for ex in examenes]
    est_ids = [a.id for a in alumnos]
    notas_map: dict[tuple[int, int], float] = {}
    if ex_ids and est_ids:
        cals = (
            await db.scalars(
                select(Calificacion).where(
                    Calificacion.examen_id.in_(ex_ids),
                    Calificacion.estudiante_id.in_(est_ids),
                )
            )
        ).all()
        notas_map = {(c.estudiante_id, c.examen_id): float(c.nota) for c in cals}

    filas: list[dict] = []
    promedios_grupo: list[float] = []
    for a in alumnos:
        notas_fila = [notas_map.get((a.id, ex.id)) for ex in examenes]
        validas = [n for n in notas_fila if n is not None]
        prom = round(sum(validas) / len(validas), 2) if validas else None
        if prom is not None:
            promedios_grupo.append(prom)
        filas.append(
            {
                "numero_matricula": a.numero_matricula,
                "estudiante_nombre": a.nombre_completo,
                "estudiante_grado": a.grado,
                "notas": notas_fila,
                "promedio": prom,
            }
        )

    promedio_general = round(sum(promedios_grupo) / len(promedios_grupo), 2) if promedios_grupo else None
    doc_nombre = (
        asig_obj.docente.nombre_completo
        if (asig_obj and asig_obj.docente)
        else (actor.nombre_completo if actor.rol == ROL_DOCENTE else "Todos los docentes")
    )
    if doc_nombre == "Todos los docentes" and doc_id_obj:
        doc_row = await db.get(Docente, doc_id_obj)
        if doc_row:
            doc_nombre = doc_row.nombre_completo

    orientacion = "landscape" if len(examenes) >= 4 else "portrait"
    max_ancho = "277mm" if orientacion == "landscape" else "210mm"
    respuesta = templates.TemplateResponse(
        "reporte_notas_consolidado_print.html",
        {
            "request": request,
            "modulo_nombre": asig_obj.modulo.nombre if (asig_obj and asig_obj.modulo) else "Matemáticas (Todos los bloques)",
            "horario_texto": asig_obj.horario.rango_texto if (asig_obj and asig_obj.horario) else "General",
            "docente_nombre": doc_nombre,
            "examenes": [
                {"id": ex.id, "titulo": ex.titulo, "fecha_texto": ex.fecha_evaluacion.strftime("%d/%m/%Y")}
                for ex in examenes
            ],
            "filas": filas,
            "promedio_general": promedio_general,
            "orientacion": orientacion,
            "max_ancho": max_ancho,
            "autoprint": autoprint,
            "fecha_emision": ahora_lima().strftime("%d/%m/%Y %H:%M"),
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


# ===========================================================================
# 5. ORDEN DE MÉRITO Y DIPLOMAS DE FIN DE CICLO (POR CLASE · SOLO MATEMÁTICAS)
# ===========================================================================
def _etiqueta_puesto(puesto: int) -> str:
    especiales = {1: "1er Puesto", 2: "2do Puesto", 3: "3er Puesto"}
    return especiales.get(puesto, f"{puesto}° Puesto")


async def _calcular_cuadro_merito_por_clases(
    db: AsyncSession,
    desde: Optional[date] = None,
    hasta: Optional[date] = None,
    nivel: Optional[str] = None,
    grado: Optional[str] = None,
    docente_id: Optional[int] = None,
    modulo_id: Optional[int] = None,
    horario_id: Optional[int] = None,
    asignacion_id: Optional[int] = None,
) -> tuple[list[dict], list[dict]]:
    """Devuelve (clases_agrupadas, ranking_plano) agrupando estrictamente por Clase (Horario + Módulo + Docente)."""
    stmt = (
        select(
            Calificacion.estudiante_id,
            Calificacion.nota,
            Examen.fecha_evaluacion,
            Examen.asignacion_id.label("ex_asig_id"),
            Examen.docente_id.label("ex_doc_id"),
        )
        .join(Estudiante, Calificacion.estudiante_id == Estudiante.id)
        .join(Examen, Calificacion.examen_id == Examen.id)
        .where(
            Estudiante.programa == PROGRAMA_MATEMATICAS,
            Estudiante.estado_matricula == ESTADO_MAT_MATRICULADO,
        )
    )
    if desde:
        stmt = stmt.where(Examen.fecha_evaluacion >= desde)
    if hasta:
        stmt = stmt.where(Examen.fecha_evaluacion <= hasta)
    if nivel:
        stmt = stmt.where(Estudiante.nivel == nivel.strip().upper())
    if grado:
        stmt = stmt.where(Estudiante.grado == grado.strip())

    filas_raw = (await db.execute(stmt)).all()
    if not filas_raw:
        return [], []

    est_ids = {int(r.estudiante_id) for r in filas_raw}
    estudiantes_map = {
        e.id: e
        for e in (await db.scalars(select(Estudiante).where(Estudiante.id.in_(est_ids)))).all()
    }
    asig_ids_extra = {int(r.ex_asig_id) for r in filas_raw if r.ex_asig_id is not None}
    asig_ids_est = {e.asignacion_id for e in estudiantes_map.values() if e.asignacion_id is not None}
    todas_asig_ids = asig_ids_extra | asig_ids_est
    asigs_map = (
        {
            a.id: a
            for a in (
                await db.scalars(select(AsignacionDocente).where(AsignacionDocente.id.in_(todas_asig_ids)))
            ).all()
        }
        if todas_asig_ids
        else {}
    )

    # Agrupar notas por (clase_asig_id, estudiante_id)
    acum: dict[tuple[int | None, int], list[tuple[float, date]]] = {}
    for r in filas_raw:
        est = estudiantes_map.get(int(r.estudiante_id))
        if est is None:
            continue
        clase_id = int(r.ex_asig_id) if r.ex_asig_id is not None else est.asignacion_id
        asig = asigs_map.get(clase_id) if clase_id is not None else None
        if asig is not None and (asig.programa or PROGRAMA_MATEMATICAS) == PROGRAMA_NEUROKIDS:
            continue

        # Aplicar filtros por clase exacta (Docente + Módulo + Horario + Asignación)
        c_doc_id = asig.docente_id if asig else est.docente_id
        c_mod_id = asig.modulo_id if asig else None
        c_hor_id = asig.horario_id if asig else est.horario_id
        if asignacion_id is not None and clase_id != asignacion_id:
            continue
        if docente_id is not None and c_doc_id != docente_id:
            continue
        if modulo_id is not None and c_mod_id != modulo_id:
            continue
        if horario_id is not None and c_hor_id != horario_id:
            continue

        acum.setdefault((clase_id, est.id), []).append((float(r.nota), r.fecha_evaluacion))

    if not acum:
        return [], []

    por_clase: dict[int | None, list[dict]] = {}
    for (clase_id, eid), notas_list in acum.items():
        est = estudiantes_map[eid]
        asig = asigs_map.get(clase_id) if clase_id is not None else None
        valores = [n for n, _ in notas_list]
        ultima = max(f for _, f in notas_list)
        prom = round(sum(valores) / len(valores), 2)
        doc_nom = (
            asig.docente.nombre_completo
            if (asig and asig.docente)
            else est.docente_nombre
        )
        mod_nom = (
            asig.modulo.nombre
            if (asig and asig.modulo)
            else est.modulo_nombre
        )
        hor_nom = (
            asig.horario.nombre
            if (asig and asig.horario)
            else est.horario_nombre
        )
        hor_txt = (
            asig.horario.rango_texto
            if (asig and asig.horario)
            else est.horario_texto
        )
        por_clase.setdefault(clase_id, []).append(
            {
                "asignacion_id": clase_id,
                "estudiante_id": est.id,
                "numero_matricula": est.numero_matricula,
                "estudiante_nombre": est.nombre_completo,
                "nombre_completo": est.nombre_completo,
                "nivel": est.nivel or NIVEL_PRIMARIA,
                "grado": est.grado,
                "modulo_id": asig.modulo_id if asig else None,
                "modulo_nombre": mod_nom,
                "horario_id": asig.horario_id if asig else est.horario_id,
                "horario_nombre": hor_nom or hor_txt,
                "horario_texto": hor_txt,
                "docente_id": asig.docente_id if asig else est.docente_id,
                "docente_nombre": doc_nom,
                "cantidad_examenes": len(valores),
                "promedio": prom,
                "nota_maxima": round(max(valores), 2),
                "ultima_evaluacion": ultima.isoformat(),
            }
        )

    clases_salida: list[dict] = []
    ranking_plano: list[dict] = []
    for clase_id, items in por_clase.items():
        items.sort(
            key=lambda x: (-x["promedio"], -x["cantidad_examenes"], -x["nota_maxima"], x["nombre_completo"].casefold())
        )
        for idx, item in enumerate(items, start=1):
            item["puesto"] = idx
            item["puesto_etiqueta"] = _etiqueta_puesto(idx)
            item["califica_diploma"] = idx <= 3
        ref = items[0]
        asig = asigs_map.get(clase_id) if clase_id is not None else None
        clases_salida.append(
            {
                "asignacion_id": clase_id,
                "clase_titulo": f"Prof. {ref['docente_nombre']} · {ref['modulo_nombre']} · {ref['horario_texto']}",
                "docente_id": ref["docente_id"],
                "docente_nombre": ref["docente_nombre"],
                "modulo_id": ref["modulo_id"],
                "modulo_nombre": ref["modulo_nombre"],
                "horario_id": ref["horario_id"],
                "horario_nombre": ref["horario_nombre"],
                "horario_texto": ref["horario_texto"],
                "nivel": asig.modulo.nivel if (asig and asig.modulo) else ref["nivel"],
                "total_evaluados": len(items),
                "podio": items[:3],
                "ranking": items,
            }
        )
        ranking_plano.extend(items)

    clases_salida.sort(key=lambda c: (c["docente_nombre"].casefold(), c["horario_texto"], c["modulo_nombre"].casefold()))
    if asignacion_id is None and len(clases_salida) > 1:
        ranking_plano.sort(
            key=lambda x: (-x["promedio"], -x["cantidad_examenes"], -x["nota_maxima"], x["nombre_completo"].casefold())
        )
    return clases_salida, ranking_plano


@router.get("/api/academico/merito")
async def cuadro_merito_matematicas(
    programa: schemas.Programa = Query(PROGRAMA_MATEMATICAS),
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    nivel: Optional[str] = Query(None),
    grado: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    modulo_id: Optional[int] = Query(None),
    horario_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> dict:
    """Cuadro de mérito agrupado por clase exacta (Docente + Módulo + Horario) en Matemáticas."""
    _asegurar_programa_matematicas(programa)
    doc_filtro = actor.id if actor.rol == ROL_DOCENTE else docente_id
    clases, ranking = await _calcular_cuadro_merito_por_clases(
        db,
        desde=desde,
        hasta=hasta,
        nivel=nivel,
        grado=grado,
        docente_id=doc_filtro,
        modulo_id=modulo_id,
        horario_id=horario_id,
        asignacion_id=asignacion_id,
    )

    # Opciones de filtros (clases activas de Matemáticas)
    stmt_asigs = (
        select(AsignacionDocente)
        .join(Horario, AsignacionDocente.horario_id == Horario.id)
        .where(AsignacionDocente.programa == PROGRAMA_MATEMATICAS, AsignacionDocente.activo.is_(True))
        .order_by(Horario.hora_inicio.asc(), AsignacionDocente.id.asc())
    )
    if actor.rol == ROL_DOCENTE:
        stmt_asigs = stmt_asigs.where(AsignacionDocente.docente_id == actor.id)
    asigs_mat = (await db.scalars(stmt_asigs)).all()
    docentes_opts = sorted(
        {(a.docente_id, a.docente.nombre_completo) for a in asigs_mat if a.docente},
        key=lambda x: x[1].casefold(),
    )
    modulos_opts = sorted(
        {(a.modulo_id, a.modulo.nombre) for a in asigs_mat if a.modulo},
        key=lambda x: x[1].casefold(),
    )
    horarios_opts = sorted(
        {(a.horario_id, f"{a.horario.nombre} · {a.horario.rango_texto}") for a in asigs_mat if a.horario},
        key=lambda x: x[1],
    )
    clases_opts = [
        {
            "id": a.id,
            "etiqueta": f"Prof. {a.docente.nombre_completo if a.docente else ''} · {a.modulo.nombre if a.modulo else ''} · {a.horario.rango_texto if a.horario else ''}",
        }
        for a in asigs_mat
    ]

    anio = hoy_lima().year
    return {
        "programa": PROGRAMA_MATEMATICAS,
        "ciclo_sugerido": f"Ciclo Académico {anio}",
        "total_evaluados": len(ranking),
        "total_clases": len(clases),
        "clases": clases,
        "filtros": {
            "docentes": [{"id": i, "nombre": n} for i, n in docentes_opts],
            "modulos": [{"id": i, "nombre": n} for i, n in modulos_opts],
            "horarios": [{"id": i, "nombre": n} for i, n in horarios_opts],
            "clases": clases_opts,
        },
        "podio": ranking[:3],
        "ranking": ranking,
    }


@router.get("/api/academico/diploma/{estudiante_id}", response_class=HTMLResponse)
async def diploma_merito_estudiante(
    estudiante_id: int,
    request: Request,
    puesto: Optional[int] = Query(None, ge=1, le=500),
    asignacion_id: Optional[int] = Query(None),
    ciclo: Optional[str] = Query(None, max_length=120),
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    autoprint: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> HTMLResponse:
    """Genera Diploma de Honor A4 horizontal con alumno, clase exacta y docente a cargo."""
    est = await db.get(Estudiante, estudiante_id)
    if est is None:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    _asegurar_programa_matematicas(est.programa)
    if actor.rol == ROL_DOCENTE and est.docente_id != actor.id:
        raise HTTPException(status_code=403, detail="Este estudiante pertenece a otro docente.")

    clase_objetivo = asignacion_id if asignacion_id is not None else est.asignacion_id
    _, ranking = await _calcular_cuadro_merito_por_clases(
        db,
        desde=desde,
        hasta=hasta,
        docente_id=actor.id if actor.rol == ROL_DOCENTE else None,
        asignacion_id=clase_objetivo,
    )
    fila = next((x for x in ranking if x["estudiante_id"] == est.id), None)
    if fila is None and clase_objetivo is not None:
        _, ranking = await _calcular_cuadro_merito_por_clases(
            db,
            desde=desde,
            hasta=hasta,
            docente_id=actor.id if actor.rol == ROL_DOCENTE else None,
        )
        fila = next((x for x in ranking if x["estudiante_id"] == est.id), None)
    if fila is None:
        raise HTTPException(
            status_code=400,
            detail="El estudiante aún no registra notas calificadas para emitir un diploma de mérito.",
        )

    puesto_final = puesto or fila["puesto"]
    datos_diploma = dict(fila)
    datos_diploma["puesto"] = puesto_final
    datos_diploma["puesto_etiqueta"] = _etiqueta_puesto(puesto_final)
    ciclo_txt = (ciclo or "").strip() or f"Ciclo Académico {hoy_lima().year}"

    respuesta = templates.TemplateResponse(
        "diploma_merito.html",
        {
            "request": request,
            "titulo_pagina": f"Diploma de Honor · {est.nombre_completo}",
            "diplomas": [datos_diploma],
            "ciclo": ciclo_txt,
            "fecha_emision": hoy_lima().strftime("%d/%m/%Y"),
            "autoprint": autoprint,
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@router.get("/api/academico/merito/diplomas-top", response_class=HTMLResponse)
async def diplomas_top_merito(
    request: Request,
    limite: int = Query(3, ge=1, le=20),
    ciclo: Optional[str] = Query(None, max_length=120),
    desde: Optional[date] = Query(None),
    hasta: Optional[date] = Query(None),
    nivel: Optional[str] = Query(None),
    grado: Optional[str] = Query(None),
    docente_id: Optional[int] = Query(None),
    modulo_id: Optional[int] = Query(None),
    horario_id: Optional[int] = Query(None),
    asignacion_id: Optional[int] = Query(None),
    autoprint: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    actor: Usuario | Docente = Depends(requiere_cualquier_usuario),
) -> HTMLResponse:
    """Imprime en un solo documento A4 horizontal los diplomas de los primeros puestos por clase."""
    doc_filtro = actor.id if actor.rol == ROL_DOCENTE else docente_id
    clases, _ = await _calcular_cuadro_merito_por_clases(
        db,
        desde=desde,
        hasta=hasta,
        nivel=nivel,
        grado=grado,
        docente_id=doc_filtro,
        modulo_id=modulo_id,
        horario_id=horario_id,
        asignacion_id=asignacion_id,
    )
    seleccion: list[dict] = []
    for cl in clases:
        seleccion.extend(cl["ranking"][:limite])
    if not seleccion:
        raise HTTPException(
            status_code=404,
            detail="No existen estudiantes con notas en este filtro para emitir diplomas.",
        )
    ciclo_txt = (ciclo or "").strip() or f"Ciclo Académico {hoy_lima().year}"
    respuesta = templates.TemplateResponse(
        "diploma_merito.html",
        {
            "request": request,
            "titulo_pagina": f"Diplomas Orden de Mérito ({len(seleccion)} diploma(s))",
            "diplomas": seleccion,
            "ciclo": ciclo_txt,
            "fecha_emision": hoy_lima().strftime("%d/%m/%Y"),
            "autoprint": autoprint,
        },
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta
