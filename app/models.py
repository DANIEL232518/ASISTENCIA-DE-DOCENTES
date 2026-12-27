"""Modelos ORM: usuarios, docentes, eventos y asistencias."""

from __future__ import annotations

import os
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

# ---------------------------------------------------------------------------
# Constantes de dominio
# ---------------------------------------------------------------------------
ROL_DIRECTORA = "DIRECTORA"
ROL_ADMIN = "ADMIN"
ROL_DOCENTE = "DOCENTE"
ROLES = (ROL_DIRECTORA, ROL_ADMIN, ROL_DOCENTE)

ESTADO_PUNTUAL = "PUNTUAL"
ESTADO_TARDANZA = "TARDANZA"
ESTADOS = (ESTADO_PUNTUAL, ESTADO_TARDANZA)

ESTADO_EST_PRESENTE = "PRESENTE"
ESTADO_EST_TARDANZA = "TARDANZA"
ESTADO_EST_FALTA = "FALTA"
ESTADOS_ESTUDIANTE = (ESTADO_EST_PRESENTE, ESTADO_EST_TARDANZA, ESTADO_EST_FALTA)

VIGENCIA_VIGENTE = "VIGENTE"
VIGENCIA_GRACIA = "GRACIA"
VIGENCIA_CADUCADO = "CADUCADO"

DIAS_LMV = "LMV"
DIAS_MJS = "MJS"
DIAS_LUN_SAB = "LUN_SAB"
DIAS_ASISTENCIA_VALIDOS = (DIAS_LMV, DIAS_MJS, DIAS_LUN_SAB)
DIAS_GRACIA_ESTUDIANTE = 30

NIVEL_PRIMARIA = "PRIMARIA"
NIVEL_SECUNDARIA = "SECUNDARIA"
NIVELES = (NIVEL_PRIMARIA, NIVEL_SECUNDARIA)

PROGRAMA_MATEMATICAS = "MATEMATICAS"
PROGRAMA_NEUROKIDS = "NEUROKIDS"
PROGRAMAS = (PROGRAMA_MATEMATICAS, PROGRAMA_NEUROKIDS)

ESTADO_MAT_MATRICULADO = "MATRICULADO"
ESTADO_MAT_PREEVALUACION = "PREEVALUACION"
ESTADOS_MATRICULA = (ESTADO_MAT_MATRICULADO, ESTADO_MAT_PREEVALUACION)

GRADOS_POR_NIVEL: dict[str, tuple[str, ...]] = {
    NIVEL_PRIMARIA: (
        "1° Primaria",
        "2° Primaria",
        "3° Primaria",
        "4° Primaria",
        "5° Primaria",
        "6° Primaria",
    ),
    NIVEL_SECUNDARIA: (
        "1° Secundaria",
        "2° Secundaria",
        "3° Secundaria",
        "4° Secundaria",
        "5° Secundaria",
    ),
}

MAX_DOCENTES_ACTIVOS = int(os.getenv("MAX_DOCENTES", "40"))


class Usuario(Base):
    """Cuenta de acceso (Directora o Administrativo)."""

    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    rol: Mapped[str] = mapped_column(String(20), nullable=False, default=ROL_ADMIN, index=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    asistencias_registradas: Mapped[list["Asistencia"]] = relationship(
        back_populates="registrado_por"
    )

    @property
    def es_directora(self) -> bool:
        return self.rol == ROL_DIRECTORA

    @property
    def es_docente(self) -> bool:
        return False

    @property
    def docente_id(self) -> int | None:
        return None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Usuario {self.email} ({self.rol})>"


class Docente(Base):
    """Docente de la academia. Máximo 40 activos."""

    __tablename__ = "docentes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombres: Mapped[str] = mapped_column(String(120), nullable=False)
    apellidos: Mapped[str] = mapped_column(String(120), nullable=False)
    especialidad: Mapped[str] = mapped_column(String(140), nullable=False, default="")
    foto_path: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    qr_token: Mapped[str] = mapped_column(
        String(40), unique=True, index=True, nullable=False
    )
    qr_vigencia: Mapped[date] = mapped_column(Date, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    credencial_path: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Credenciales de acceso para el Portal del Docente
    email: Mapped[str | None] = mapped_column(String(160), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    rol: Mapped[str] = mapped_column(String(20), nullable=False, default=ROL_DOCENTE)
    programa_docente: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PROGRAMA_MATEMATICAS, index=True
    )
    acceso_portal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Tarifa que la academia paga a este docente por cada hora de clase.
    # Se usa en el apartado "Pagos" para calcular el descuento por tardanza.
    tarifa_por_hora: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    creado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    actualizado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    asistencias: Mapped[list["Asistencia"]] = relationship(
        back_populates="docente", cascade="all, delete-orphan"
    )
    estudiantes: Mapped[list["Estudiante"]] = relationship(back_populates="docente")
    asignaciones: Mapped[list["AsignacionDocente"]] = relationship(
        back_populates="docente", cascade="all, delete-orphan"
    )
    examenes: Mapped[list["Examen"]] = relationship(
        back_populates="docente", cascade="all, delete-orphan"
    )

    @property
    def nombre_completo(self) -> str:
        return f"{self.nombres} {self.apellidos}".strip()

    @property
    def nombre(self) -> str:
        return self.nombre_completo

    @property
    def iniciales(self) -> str:
        n = (self.nombres[:1] or "").upper()
        a = (self.apellidos[:1] or "").upper()
        return (n + a) or "D"

    @property
    def es_directora(self) -> bool:
        return False

    @property
    def es_docente(self) -> bool:
        return True

    @property
    def tiene_acceso(self) -> bool:
        if not self.acceso_portal or self.programa_docente == PROGRAMA_NEUROKIDS:
            return False
        return bool(self.email and self.password_hash)

    @property
    def docente_id(self) -> int:
        return self.id

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Docente #{self.id} {self.nombre_completo} [{self.qr_token}]>"


class Evento(Base):
    """Bloque horario general de ingreso.

    Se permiten eventos en paralelo (horarios solapados en la misma fecha), pero no
    dos con el mismo nombre y hora de inicio en ese día.
    """

    __tablename__ = "eventos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    titulo: Mapped[str] = mapped_column(String(160), nullable=False)
    fecha: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    hora_inicio: Mapped[time] = mapped_column(Time, nullable=False)
    hora_fin: Mapped[time] = mapped_column(Time, nullable=False)
    tolerancia_minutos: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    es_espontaneo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    grupo_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    creado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    creado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    asistencias: Mapped[list["Asistencia"]] = relationship(
        back_populates="evento", cascade="all, delete-orphan"
    )

    @property
    def es_libre(self) -> bool:
        """Un evento desactivado funciona como día libre / feriado."""
        return not self.activo

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Evento #{self.id} {self.titulo} {self.fecha} {self.hora_inicio}-{self.hora_fin}>"


class PagoDocente(Base):
    """Pago registrado a un docente por un periodo concreto.

    Cada registro agrupa las asistencias que se pagaron en ese momento. Las
    asistencias quedan marcadas con ``pagado=True`` y el ``pago_id``
    correspondiente, de modo que dejan de contar como saldo pendiente.
    """

    __tablename__ = "pagos_docentes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    docente_id: Mapped[int] = mapped_column(
        ForeignKey("docentes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    periodo_desde: Mapped[date] = mapped_column(Date, nullable=False)
    periodo_hasta: Mapped[date] = mapped_column(Date, nullable=False)
    asistencias: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bruto: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    descuento: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    neto: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    nota: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    fecha_pago: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow, index=True
    )
    registrado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )

    docente: Mapped["Docente"] = relationship(lazy="joined")
    registrado_por: Mapped[Usuario | None] = relationship(lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PagoDocente #{self.id} docente={self.docente_id} S/ {self.neto}>"


class Asistencia(Base):
    """Registro de ingreso de un docente en un evento (único por docente+evento)."""

    __tablename__ = "asistencias"
    __table_args__ = (
        UniqueConstraint("evento_id", "docente_id", name="uq_asistencia_evento_docente"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evento_id: Mapped[int] = mapped_column(
        ForeignKey("eventos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    docente_id: Mapped[int] = mapped_column(
        ForeignKey("docentes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    registrado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    hora_escaneo_real: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    hora_computable: Mapped[time] = mapped_column(Time, nullable=False)
    hora_fin_efectiva: Mapped[time | None] = mapped_column(Time, nullable=True)
    motivo_ajuste: Mapped[str | None] = mapped_column(String(200), nullable=True)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default=ESTADO_PUNTUAL)
    detalle: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # Pago: la asistencia nace pendiente y se marca al registrar el pago del periodo.
    pagado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    pago_id: Mapped[int | None] = mapped_column(
        ForeignKey("pagos_docentes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Neto cobrado al pagar esta asistencia. Se congela en el pago para que un
    # cambio posterior de tarifa u horario no reescriba lo ya pagado.
    monto_pagado: Mapped[float | None] = mapped_column(Float, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    evento: Mapped[Evento] = relationship(back_populates="asistencias", lazy="joined")
    docente: Mapped[Docente] = relationship(back_populates="asistencias", lazy="joined")
    pago: Mapped[PagoDocente | None] = relationship(lazy="joined")
    registrado_por: Mapped[Usuario | None] = relationship(
        back_populates="asistencias_registradas", lazy="joined"
    )

    @property
    def fecha(self) -> date:
        return self.hora_escaneo_real.date()

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Asistencia #{self.id} docente={self.docente_id} {self.estado}>"


# ---------------------------------------------------------------------------
# Módulo Académico y Estudiantil
# ---------------------------------------------------------------------------
class Horario(Base):
    """Turno horario configurable (ej. Turno 1: 08:00 - 10:00)."""

    __tablename__ = "horarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(80), nullable=False)
    programa: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PROGRAMA_MATEMATICAS, index=True
    )
    hora_inicio: Mapped[time] = mapped_column(Time, nullable=False)
    hora_fin: Mapped[time] = mapped_column(Time, nullable=False)
    requiere_acta_recojo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    capacidad_maxima: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    asignaciones: Mapped[list["AsignacionDocente"]] = relationship(
        back_populates="horario", cascade="all, delete-orphan"
    )

    @property
    def rango_texto(self) -> str:
        return f"{self.hora_inicio.strftime('%H:%M')} - {self.hora_fin.strftime('%H:%M')}"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Horario #{self.id} {self.nombre} {self.rango_texto}>"


class Modulo(Base):
    """Módulo académico de Primaria o Secundaria (ej. Módulo 5, Módulo 13)."""

    __tablename__ = "modulos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    programa: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PROGRAMA_MATEMATICAS, index=True
    )
    nivel: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    descripcion: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    asignaciones: Mapped[list["AsignacionDocente"]] = relationship(
        back_populates="modulo", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Modulo #{self.id} {self.nombre} ({self.nivel})>"


class AsignacionDocente(Base):
    """Carga académica de un docente: Módulo + Horario + Capacidad máxima."""

    __tablename__ = "asignaciones_docente"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    docente_id: Mapped[int] = mapped_column(
        ForeignKey("docentes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    modulo_id: Mapped[int | None] = mapped_column(
        ForeignKey("modulos.id", ondelete="CASCADE"), nullable=True, index=True
    )
    horario_id: Mapped[int] = mapped_column(
        ForeignKey("horarios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    programa: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PROGRAMA_MATEMATICAS, index=True
    )
    capacidad_maxima: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    docente: Mapped[Docente] = relationship(back_populates="asignaciones", lazy="joined")
    modulo: Mapped[Modulo | None] = relationship(back_populates="asignaciones", lazy="joined")
    horario: Mapped[Horario] = relationship(back_populates="asignaciones", lazy="joined")
    estudiantes: Mapped[list["Estudiante"]] = relationship(back_populates="asignacion")

    @property
    def etiqueta_bloque(self) -> str:
        mod = (
            self.modulo.nombre
            if self.modulo
            else ("Neurokids" if self.programa == PROGRAMA_NEUROKIDS else "Módulo")
        )
        hor = self.horario.rango_texto if self.horario else "Horario"
        return f"{mod} | {hor}"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Asignacion #{self.id} doc={self.docente_id} mod={self.modulo_id} hor={self.horario_id}>"


class Estudiante(Base):
    """Estudiante matriculado con control de pagos y credencial QR propia."""

    __tablename__ = "estudiantes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    numero_matricula: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, nullable=False
    )
    nombres: Mapped[str] = mapped_column(String(120), nullable=False)
    apellidos: Mapped[str] = mapped_column(String(120), nullable=False)
    programa: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PROGRAMA_MATEMATICAS, index=True
    )
    nivel: Mapped[str] = mapped_column(String(20), nullable=False, default=NIVEL_PRIMARIA)
    grado: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    edad: Mapped[int | None] = mapped_column(Integer, nullable=True)
    adelanto: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    saldo: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    apoderado_nombre: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    apoderado_telefono: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    apoderado_2_nombre: Mapped[str | None] = mapped_column(String(150), nullable=True)
    telefono_apoderado_2: Mapped[str | None] = mapped_column(String(30), nullable=True)
    fecha_comienzo: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_finalizacion: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    docente_id: Mapped[int | None] = mapped_column(
        ForeignKey("docentes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    asignacion_id: Mapped[int | None] = mapped_column(
        ForeignKey("asignaciones_docente.id", ondelete="SET NULL"), nullable=True, index=True
    )
    horario_id: Mapped[int | None] = mapped_column(
        ForeignKey("horarios.id", ondelete="SET NULL"), nullable=True, index=True
    )
    estado_matricula: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ESTADO_MAT_MATRICULADO, index=True
    )
    observacion_preevaluacion: Mapped[str | None] = mapped_column(Text, nullable=True)
    fecha_preevaluacion: Mapped[date | None] = mapped_column(Date, nullable=True)
    modulo_recomendado_id: Mapped[int | None] = mapped_column(
        ForeignKey("modulos.id", ondelete="SET NULL"), nullable=True
    )
    qr_token: Mapped[str] = mapped_column(
        String(40), unique=True, index=True, nullable=False
    )
    qr_activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    genera_acta_recojo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dias_asistencia: Mapped[str] = mapped_column(String(20), nullable=False, default=DIAS_LMV)
    es_avance_doble: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    horario_extra_id: Mapped[int | None] = mapped_column(
        ForeignKey("horarios.id", ondelete="SET NULL"), nullable=True, index=True
    )
    dias_horario_extra: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    docente: Mapped[Docente | None] = relationship(back_populates="estudiantes", lazy="joined")
    asignacion: Mapped[AsignacionDocente | None] = relationship(
        back_populates="estudiantes", lazy="joined"
    )
    horario: Mapped[Horario | None] = relationship(
        foreign_keys=[horario_id], lazy="joined"
    )
    horario_extra: Mapped[Horario | None] = relationship(
        foreign_keys=[horario_extra_id], lazy="joined"
    )
    modulo_recomendado: Mapped[Modulo | None] = relationship(
        foreign_keys=[modulo_recomendado_id], lazy="joined"
    )
    asistencias: Mapped[list["AsistenciaEstudiante"]] = relationship(
        back_populates="estudiante", cascade="all, delete-orphan"
    )
    calificaciones: Mapped[list["Calificacion"]] = relationship(
        back_populates="estudiante", cascade="all, delete-orphan"
    )
    observaciones: Mapped[list["ObservacionEstudiante"]] = relationship(
        back_populates="estudiante", cascade="all, delete-orphan"
    )

    @property
    def nombre_completo(self) -> str:
        return f"{self.nombres} {self.apellidos}".strip()

    @property
    def docente_nombre(self) -> str:
        if self.docente:
            return self.docente.nombre_completo
        if self.asignacion and self.asignacion.docente:
            return self.asignacion.docente.nombre_completo
        return "Sin asignar"

    @property
    def modulo_nombre(self) -> str:
        if self.programa == PROGRAMA_NEUROKIDS or (
            self.asignacion and self.asignacion.programa == PROGRAMA_NEUROKIDS
        ):
            return "Neurokids"
        if self.asignacion and self.asignacion.modulo:
            return self.asignacion.modulo.nombre
        return "Sin módulo"

    @property
    def horario_texto(self) -> str:
        if self.horario:
            return self.horario.rango_texto
        if self.asignacion and self.asignacion.horario:
            return self.asignacion.horario.rango_texto
        return "Sin horario"

    @property
    def horario_nombre(self) -> str:
        if self.horario:
            return self.horario.nombre
        if self.asignacion and self.asignacion.horario:
            return self.asignacion.horario.nombre
        return ""

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Estudiante #{self.id} {self.nombre_completo} [{self.qr_token}]>"


class AsistenciaEstudiante(Base):
    """Registro diario de asistencia de un estudiante por bloque/día."""

    __tablename__ = "asistencias_estudiantes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    estudiante_id: Mapped[int] = mapped_column(
        ForeignKey("estudiantes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    docente_id: Mapped[int | None] = mapped_column(
        ForeignKey("docentes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    asignacion_id: Mapped[int | None] = mapped_column(
        ForeignKey("asignaciones_docente.id", ondelete="SET NULL"), nullable=True, index=True
    )
    horario_id: Mapped[int | None] = mapped_column(
        ForeignKey("horarios.id", ondelete="SET NULL"), nullable=True, index=True
    )
    registrado_por_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    registrado_por_rol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    registrado_por_nombre: Mapped[str | None] = mapped_column(String(120), nullable=True)
    es_recuperacion: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fecha: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    hora_escaneo: Mapped[time | None] = mapped_column(Time, nullable=True)
    estado: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ESTADO_EST_PRESENTE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    estudiante: Mapped[Estudiante] = relationship(back_populates="asistencias", lazy="joined")
    docente: Mapped[Docente | None] = relationship(lazy="joined")
    asignacion: Mapped[AsignacionDocente | None] = relationship(lazy="joined")
    horario: Mapped[Horario | None] = relationship(lazy="joined")


class Examen(Base):
    """Evaluación creada por un docente para un bloque o grupo."""

    __tablename__ = "examenes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    docente_id: Mapped[int] = mapped_column(
        ForeignKey("docentes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asignacion_id: Mapped[int | None] = mapped_column(
        ForeignKey("asignaciones_docente.id", ondelete="SET NULL"), nullable=True, index=True
    )
    titulo: Mapped[str] = mapped_column(String(160), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    fecha_evaluacion: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    archivo_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    docente: Mapped[Docente] = relationship(back_populates="examenes", lazy="joined")
    asignacion: Mapped[AsignacionDocente | None] = relationship(lazy="joined")
    calificaciones: Mapped[list["Calificacion"]] = relationship(
        back_populates="examen", cascade="all, delete-orphan"
    )


class Calificacion(Base):
    """Nota de un estudiante en un examen específico."""

    __tablename__ = "calificaciones"
    __table_args__ = (
        UniqueConstraint("examen_id", "estudiante_id", name="uq_calificacion_examen_estudiante"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    examen_id: Mapped[int] = mapped_column(
        ForeignKey("examenes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    estudiante_id: Mapped[int] = mapped_column(
        ForeignKey("estudiantes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    nota: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    examen: Mapped[Examen] = relationship(back_populates="calificaciones", lazy="joined")
    estudiante: Mapped[Estudiante] = relationship(back_populates="calificaciones", lazy="joined")


class ObservacionEstudiante(Base):
    """Observación pedagógica o de conducta registrada sobre un estudiante."""

    __tablename__ = "observaciones_estudiantes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    estudiante_id: Mapped[int] = mapped_column(
        ForeignKey("estudiantes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    docente_id: Mapped[int | None] = mapped_column(
        ForeignKey("docentes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    fecha: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    comentario: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    estudiante: Mapped[Estudiante] = relationship(back_populates="observaciones", lazy="joined")
    docente: Mapped[Docente | None] = relationship(lazy="joined")
