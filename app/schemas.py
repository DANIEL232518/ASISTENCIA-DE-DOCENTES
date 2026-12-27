"""Esquemas Pydantic v2 (validación de entrada/salida de la API)."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Rol = Literal["DIRECTORA", "ADMIN", "DOCENTE"]
Estado = Literal["PUNTUAL", "TARDANZA"]
EstadoEstudiante = Literal["PRESENTE", "TARDANZA", "FALTA"]
VigenciaQR = Literal["VIGENTE", "GRACIA", "CADUCADO"]
Nivel = Literal["PRIMARIA", "SECUNDARIA"]
Programa = Literal["MATEMATICAS", "NEUROKIDS"]
EstadoMatricula = Literal["MATRICULADO", "PREEVALUACION"]
SemaforoVacante = Literal["VERDE", "AMBAR", "ROJO"]
DiasAsistencia = Literal["LMV", "MJS", "LUN_SAB"]

GRADOS_VALIDOS: dict[str, tuple[str, ...]] = {
    "PRIMARIA": (
        "1° Primaria",
        "2° Primaria",
        "3° Primaria",
        "4° Primaria",
        "5° Primaria",
        "6° Primaria",
    ),
    "SECUNDARIA": (
        "1° Secundaria",
        "2° Secundaria",
        "3° Secundaria",
        "4° Secundaria",
        "5° Secundaria",
    ),
}


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=4, max_length=128)


class UsuarioOut(ORMModel):
    id: int
    nombre: str
    email: str
    rol: Rol
    activo: bool
    docente_id: Optional[int] = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    usuario: UsuarioOut


class UsuarioCreate(BaseModel):
    nombre: str = Field(min_length=3, max_length=120)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    rol: Rol = "ADMIN"
    activo: bool = True


class UsuarioUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, min_length=3, max_length=120)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    rol: Optional[Rol] = None
    activo: Optional[bool] = None


# ---------------------------------------------------------------------------
# Docentes
# ---------------------------------------------------------------------------
class DocenteCreate(BaseModel):
    nombres: str = Field(min_length=2, max_length=120)
    apellidos: str = Field(min_length=2, max_length=120)
    especialidad: str = Field(default="", max_length=140)
    tarifa_por_hora: float = Field(default=0.0, ge=0, le=100000)
    activo: bool = True
    programa_docente: Programa = "MATEMATICAS"
    acceso_portal: bool = True
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)

    @field_validator("email", "password", mode="before")
    @classmethod
    def _vacio_a_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("nombres", "apellidos")
    @classmethod
    def _sin_espacios_extremos(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("El campo no puede estar vacío")
        return v


class DocenteUpdate(BaseModel):
    nombres: Optional[str] = Field(default=None, min_length=2, max_length=120)
    apellidos: Optional[str] = Field(default=None, min_length=2, max_length=120)
    especialidad: Optional[str] = Field(default=None, max_length=140)
    tarifa_por_hora: Optional[float] = Field(default=None, ge=0, le=100000)
    activo: Optional[bool] = None
    programa_docente: Optional[Programa] = None
    acceso_portal: Optional[bool] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)

    @field_validator("email", "password", mode="before")
    @classmethod
    def _vacio_a_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("nombres", "apellidos")
    @classmethod
    def _sin_espacios_extremos(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = " ".join(v.split())
        if not v:
            raise ValueError("El campo no puede estar vacío")
        return v


class DocenteOut(ORMModel):
    id: int
    nombres: str
    apellidos: str
    especialidad: str
    foto_path: str
    qr_token: str
    qr_vigencia: date
    activo: bool
    tarifa_por_hora: float
    nombre_completo: str
    iniciales: str
    email: Optional[str] = None
    rol: str = "DOCENTE"
    programa_docente: Programa = "MATEMATICAS"
    acceso_portal: bool = True
    tiene_acceso: bool = False


class DocenteScanner(ORMModel):
    """Versión ligera que se precarga en memoria en la pantalla de escaneo."""

    id: int
    nombre_completo: str
    iniciales: str
    especialidad: str
    foto_path: str
    qr_token: str
    activo: bool


# ---------------------------------------------------------------------------
# Eventos
# ---------------------------------------------------------------------------
class EventoCreate(BaseModel):
    titulo: str = Field(min_length=3, max_length=160)
    fecha: date
    hora_inicio: time
    hora_fin: time
    tolerancia_minutos: int = Field(default=5, ge=0, le=120)
    es_espontaneo: bool = False
    activo: bool = True

    @model_validator(mode="after")
    def _orden_correcto(self):
        if self.hora_fin <= self.hora_inicio:
            raise ValueError("La hora de fin debe ser posterior a la hora de inicio")
        return self


class EventoRecurrente(BaseModel):
    """Generación estilo Google Calendar: días de la semana + rango de fechas."""

    titulo: str = Field(min_length=3, max_length=160)
    dias: list[int] = Field(min_length=1, max_length=7, description="0=Lunes .. 6=Domingo")
    hora_inicio: time
    hora_fin: time
    tolerancia_minutos: int = Field(default=5, ge=0, le=120)
    desde: date
    hasta: date

    @field_validator("dias")
    @classmethod
    def _dias_validos(cls, v: list[int]) -> list[int]:
        limpio = sorted({d for d in v if 0 <= d <= 6})
        if not limpio:
            raise ValueError("Selecciona al menos un día de la semana")
        return limpio

    @model_validator(mode="after")
    def _rangos(self):
        if self.hora_fin <= self.hora_inicio:
            raise ValueError("La hora de fin debe ser posterior a la hora de inicio")
        if self.hasta < self.desde:
            raise ValueError("La fecha final debe ser posterior a la inicial")
        dias_entre = (self.hasta - self.desde).days
        if dias_entre > 800:
            raise ValueError("El rango máximo de generación es de 800 días")
        return self


class EventoUpdate(BaseModel):
    titulo: Optional[str] = Field(default=None, min_length=3, max_length=160)
    fecha: Optional[date] = None
    hora_inicio: Optional[time] = None
    hora_fin: Optional[time] = None
    tolerancia_minutos: Optional[int] = Field(default=None, ge=0, le=120)
    activo: Optional[bool] = None


class EventoOut(ORMModel):
    id: int
    titulo: str
    fecha: date
    hora_inicio: time
    hora_fin: time
    tolerancia_minutos: int
    es_espontaneo: bool
    activo: bool
    grupo_id: Optional[str] = None


class EventoEstadoIn(BaseModel):
    activo: bool


# ---------------------------------------------------------------------------
# Asistencias
# ---------------------------------------------------------------------------
class EscaneoIn(BaseModel):
    # El escáner envía el token crudo ("DOC-XXXXXXXX"), pero también aceptamos la
    # URL pública completa que va codificada en el QR (.../mi-credencial?token=...),
    # por eso el límite es holgado.
    qr_token: str = Field(min_length=4, max_length=512)
    evento_id: Optional[int] = None


class AsistenciaHoraFinIn(BaseModel):
    hora_fin_efectiva: Optional[time] = None
    motivo_ajuste: str = Field(default="", max_length=200)

    @field_validator("motivo_ajuste", mode="before")
    @classmethod
    def _limpiar_motivo(cls, v):
        return " ".join(str(v or "").split())


class AsistenciaOut(ORMModel):
    id: int
    evento_id: int
    docente_id: int
    hora_escaneo_real: datetime
    hora_computable: time
    hora_fin_efectiva: Optional[time] = None
    motivo_ajuste: str = ""
    evento_hora_inicio: Optional[time] = None
    evento_hora_fin: Optional[time] = None
    pagado: bool = False
    estado: Estado
    n_llegada: int = 0
    fecha: date
    evento_titulo: str = ""
    docente_nombre: str = ""
    docente_foto: str = ""
    docente_especialidad: str = ""
    registrado_por: str = ""


class EscaneoOut(BaseModel):
    ok: bool = True
    mensaje: str
    asistencia: AsistenciaOut
    docente: DocenteOut
    evento: EventoOut


# ---------------------------------------------------------------------------
# Dashboard / reportes
# ---------------------------------------------------------------------------
class DashboardOut(BaseModel):
    usuario: UsuarioOut
    fecha: date
    hora_actual: time
    evento_activo: Optional[EventoOut] = None
    proximo_evento: Optional[EventoOut] = None
    eventos_hoy: list[EventoOut] = []
    total_docentes_activos: int = 0
    asistencias_hoy: int = 0
    puntuales_hoy: int = 0
    tardanzas_hoy: int = 0


# ---------------------------------------------------------------------------
# Pagos
# ---------------------------------------------------------------------------
class PagoTotalesOut(BaseModel):
    asistencias: int = 0
    docentes: int = 0
    docentes_sin_tarifa: int = 0
    bruto: float = 0.0
    descuento: float = 0.0
    neto: float = 0.0
    pagado: float = 0.0
    pendiente: float = 0.0


class PagoDocenteOut(BaseModel):
    docente_id: int
    nombre: str
    especialidad: str = ""
    foto_path: str = ""
    tarifa_por_hora: float = 0.0
    asistencias: int = 0
    puntuales: int = 0
    tardanzas: int = 0
    minutos_tarde: int = 0
    bruto: float = 0.0
    descuento: float = 0.0
    descuento_porcentaje: float = 0.0
    neto: float = 0.0
    pagado: float = 0.0
    pendiente: float = 0.0
    todo_pagado: bool = False
    fecha_pago: datetime | None = None


class PagoDetalleOut(BaseModel):
    asistencia_id: int
    fecha: date
    evento_id: int
    evento_titulo: str
    hora_inicio: time
    hora_fin: time
    hora_fin_efectiva: Optional[time] = None
    motivo_ajuste: str = ""
    duracion_minutos: int
    tolerancia_minutos: int
    hora_escaneo_real: datetime
    estado: Estado
    minutos_tarde: int
    tarifa_por_hora: float
    bruto: float
    descuento: float
    descuento_porcentaje: float
    neto: float
    docente_id: int
    docente_nombre: str
    docente_foto: str = ""
    pagado: bool = False
    pago_id: int | None = None
    fecha_pago: datetime | None = None


class PagoRegistroOut(BaseModel):
    id: int
    docente_id: int
    docente_nombre: str = ""
    periodo_desde: date
    periodo_hasta: date
    asistencias: int = 0
    bruto: float = 0.0
    descuento: float = 0.0
    neto: float = 0.0
    fecha_pago: datetime
    nota: str = ""
    registrado_por: str = ""


class PagoIn(BaseModel):
    docente_id: int = Field(gt=0)
    desde: date
    hasta: date

    @model_validator(mode="after")
    def _rango_valido(self) -> "PagoIn":
        if self.desde > self.hasta:
            raise ValueError("La fecha inicial no puede ser posterior a la fecha final.")
        return self


class PagoOut(BaseModel):
    desde: date
    hasta: date
    totales: PagoTotalesOut
    resumen: list[PagoDocenteOut] = []
    detalle: list[PagoDetalleOut] = []
    pagos: list[PagoRegistroOut] = []


# ---------------------------------------------------------------------------
# Horarios, Módulos y Asignaciones Docente (Carga Académica y Vacantes)
# ---------------------------------------------------------------------------
class HorarioCreate(BaseModel):
    nombre: str = Field(min_length=2, max_length=80)
    programa: Programa = "MATEMATICAS"
    hora_inicio: time
    hora_fin: time
    requiere_acta_recojo: bool = False
    capacidad_maxima: int = Field(default=20, ge=1, le=200)
    activo: bool = True

    @model_validator(mode="after")
    def _orden(self):
        if self.hora_fin <= self.hora_inicio:
            raise ValueError("La hora de fin debe ser posterior a la hora de inicio.")
        return self


class HorarioUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, min_length=2, max_length=80)
    programa: Optional[Programa] = None
    hora_inicio: Optional[time] = None
    hora_fin: Optional[time] = None
    requiere_acta_recojo: Optional[bool] = None
    capacidad_maxima: Optional[int] = Field(default=None, ge=1, le=200)
    activo: Optional[bool] = None


class HorarioOut(ORMModel):
    id: int
    nombre: str
    programa: Programa = "MATEMATICAS"
    hora_inicio: time
    hora_fin: time
    requiere_acta_recojo: bool = False
    capacidad_maxima: int = 20
    activo: bool
    rango_texto: str = ""


class VacanteHorarioNeurokidsOut(BaseModel):
    horario_id: int
    nombre: str
    hora_inicio: time
    hora_fin: time
    rango_texto: str
    requiere_acta_recojo: bool = False
    capacidad_maxima: int = 20
    matriculados_actuales: int = 0
    vacantes_disponibles: int = 20
    ocupacion_lmv: int = 0
    ocupacion_mjs: int = 0
    vacantes_lmv: int = 20
    vacantes_mjs: int = 20
    semaforo: SemaforoVacante = "VERDE"
    activo: bool = True


class ModuloCreate(BaseModel):
    nombre: str = Field(min_length=2, max_length=100)
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    descripcion: str = Field(default="", max_length=255)
    activo: bool = True

    @model_validator(mode="after")
    def _nivel_neurokids(self):
        if self.programa == "NEUROKIDS":
            raise ValueError("El programa Neurokids no utiliza módulos; asigna directamente al coach y horario.")
        return self


class ModuloUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, min_length=2, max_length=100)
    programa: Optional[Programa] = None
    nivel: Optional[Nivel] = None
    descripcion: Optional[str] = Field(default=None, max_length=255)
    activo: Optional[bool] = None


class ModuloOut(ORMModel):
    id: int
    nombre: str
    programa: Programa = "MATEMATICAS"
    nivel: Nivel
    descripcion: str
    activo: bool


class AsignacionCreate(BaseModel):
    docente_id: int = Field(gt=0)
    modulo_id: Optional[int] = Field(default=None, gt=0)
    horario_id: int = Field(gt=0)
    programa: Programa = "MATEMATICAS"
    capacidad_maxima: int = Field(default=20, ge=1, le=200)
    activo: bool = True


class AsignacionUpdate(BaseModel):
    docente_id: Optional[int] = Field(default=None, gt=0)
    modulo_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)
    programa: Optional[Programa] = None
    capacidad_maxima: Optional[int] = Field(default=None, ge=1, le=200)
    activo: Optional[bool] = None


class AsignacionOut(ORMModel):
    id: int
    docente_id: int
    docente_nombre: str = ""
    modulo_id: Optional[int] = None
    modulo_nombre: str = ""
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    horario_id: int
    horario_nombre: str = ""
    hora_inicio: time
    hora_fin: time
    horario_texto: str = ""
    requiere_acta_recojo: bool = False
    capacidad_maxima: int
    matriculados_actuales: int = 0
    vacantes_disponibles: int = 0
    ocupacion_lmv: int = 0
    ocupacion_mjs: int = 0
    vacantes_lmv: int = 0
    vacantes_mjs: int = 0
    semaforo: SemaforoVacante = "VERDE"
    activo: bool


# ---------------------------------------------------------------------------
# Estudiantes (Matrícula y Control de Pagos)
# ---------------------------------------------------------------------------
class EstudianteBase(BaseModel):
    numero_matricula: Optional[str] = Field(default=None, max_length=32)
    nombres: str = Field(min_length=2, max_length=120)
    apellidos: str = Field(min_length=2, max_length=120)
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    grado: str = Field(min_length=1, max_length=80)
    edad: Optional[int] = Field(default=None, ge=1, le=99)
    adelanto: Decimal = Field(default=Decimal("0.00"), ge=0, le=1000000)
    saldo: Decimal = Field(default=Decimal("0.00"), ge=0, le=1000000)
    apoderado_nombre: str = Field(default="", max_length=160)
    apoderado_telefono: str = Field(default="", max_length=40)
    apoderado_2_nombre: Optional[str] = Field(default="", max_length=150)
    telefono_apoderado_2: Optional[str] = Field(default="", max_length=30)
    fecha_comienzo: Optional[date] = None
    fecha_finalizacion: Optional[date] = None
    docente_id: Optional[int] = Field(default=None, gt=0)
    asignacion_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)
    estado_matricula: EstadoMatricula = "MATRICULADO"
    observacion_preevaluacion: Optional[str] = Field(default="", max_length=2000)
    fecha_preevaluacion: Optional[date] = None
    modulo_recomendado_id: Optional[int] = Field(default=None, gt=0)
    genera_acta_recojo: Optional[bool] = None
    dias_asistencia: DiasAsistencia = "LMV"
    es_avance_doble: bool = False
    horario_extra_id: Optional[int] = Field(default=None, gt=0)
    dias_horario_extra: Optional[DiasAsistencia] = None

    @field_validator("numero_matricula", mode="before")
    @classmethod
    def _mat_limpio(cls, v):
        if isinstance(v, str):
            v = v.strip().upper()
            return v or None
        return v

    @field_validator(
        "nombres",
        "apellidos",
        "grado",
        "apoderado_nombre",
        "apoderado_telefono",
        "apoderado_2_nombre",
        "telefono_apoderado_2",
        "observacion_preevaluacion",
        mode="before",
    )
    @classmethod
    def _texto_limpio(cls, v) -> str:
        return " ".join(str(v or "").split())

    @model_validator(mode="after")
    def _fechas_y_grado_validos(self):
        if self.estado_matricula == "MATRICULADO":
            if self.fecha_comienzo is None or self.fecha_finalizacion is None:
                raise ValueError("Debes indicar fecha de comienzo y fecha de finalización.")
            if self.fecha_finalizacion < self.fecha_comienzo:
                raise ValueError("La fecha de finalización no puede ser anterior a la fecha de comienzo.")
        elif self.fecha_comienzo and self.fecha_finalizacion and self.fecha_finalizacion < self.fecha_comienzo:
            raise ValueError("La fecha de finalización no puede ser anterior a la fecha de comienzo.")
        if self.programa == "NEUROKIDS" and self.nivel != "PRIMARIA":
            raise ValueError("El programa Neurokids es exclusivo para nivel Primaria.")
        permitidos = GRADOS_VALIDOS.get(self.nivel, ())
        if self.grado not in permitidos:
            raise ValueError(
                f"El grado '{self.grado}' no corresponde al nivel {self.nivel}."
            )
        return self


class EstudianteCreate(EstudianteBase):
    pass


class EstudiantePreevaluacionCreate(BaseModel):
    nombres: str = Field(min_length=2, max_length=120)
    apellidos: str = Field(min_length=2, max_length=120)
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    grado: str = Field(min_length=1, max_length=80)
    edad: Optional[int] = Field(default=None, ge=1, le=99)
    apoderado_nombre: str = Field(default="", max_length=160)
    apoderado_telefono: str = Field(default="", max_length=40)
    apoderado_2_nombre: Optional[str] = Field(default="", max_length=150)
    telefono_apoderado_2: Optional[str] = Field(default="", max_length=30)
    observacion_preevaluacion: str = Field(default="", max_length=2000)
    fecha_preevaluacion: Optional[date] = None
    modulo_recomendado_id: Optional[int] = Field(default=None, gt=0)

    @field_validator(
        "nombres",
        "apellidos",
        "grado",
        "apoderado_nombre",
        "apoderado_telefono",
        "apoderado_2_nombre",
        "telefono_apoderado_2",
        "observacion_preevaluacion",
        mode="before",
    )
    @classmethod
    def _texto_limpio(cls, v) -> str:
        return " ".join(str(v or "").split())

    @model_validator(mode="after")
    def _validar_programa_grado(self):
        if self.programa == "NEUROKIDS" and self.nivel != "PRIMARIA":
            raise ValueError("El programa Neurokids es exclusivo para nivel Primaria.")
        permitidos = GRADOS_VALIDOS.get(self.nivel, ())
        if self.grado not in permitidos:
            raise ValueError(f"El grado '{self.grado}' no corresponde al nivel {self.nivel}.")
        return self


class EstudiantePreevaluacionUpdate(BaseModel):
    observacion_preevaluacion: str = Field(default="", max_length=2000)
    modulo_recomendado_id: Optional[int] = Field(default=None, gt=0)
    fecha_preevaluacion: Optional[date] = None

    @field_validator("observacion_preevaluacion", mode="before")
    @classmethod
    def _limpiar_obs(cls, v) -> str:
        return " ".join(str(v or "").split())


class AsignarMatriculaIn(BaseModel):
    observacion_preevaluacion: Optional[str] = Field(default=None, max_length=2000)
    modulo_recomendado_id: Optional[int] = Field(default=None, gt=0)
    asignacion_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)
    dias_asistencia: DiasAsistencia = "LMV"
    es_avance_doble: bool = False
    horario_extra_id: Optional[int] = Field(default=None, gt=0)
    dias_horario_extra: Optional[DiasAsistencia] = None
    adelanto: Decimal = Field(default=Decimal("0.00"), ge=0, le=1000000)
    saldo: Decimal = Field(default=Decimal("0.00"), ge=0, le=1000000)
    fecha_comienzo: date
    fecha_finalizacion: date
    genera_acta_recojo: Optional[bool] = None

    @model_validator(mode="after")
    def _validar_fechas(self):
        if self.fecha_finalizacion < self.fecha_comienzo:
            raise ValueError("La fecha de finalización no puede ser anterior a la fecha de comienzo.")
        return self


class EstudianteUpdate(BaseModel):
    numero_matricula: Optional[str] = Field(default=None, max_length=32)
    nombres: Optional[str] = Field(default=None, min_length=2, max_length=120)
    apellidos: Optional[str] = Field(default=None, min_length=2, max_length=120)
    programa: Optional[Programa] = None
    nivel: Optional[Nivel] = None
    grado: Optional[str] = Field(default=None, min_length=1, max_length=80)
    edad: Optional[int] = Field(default=None, ge=1, le=99)
    adelanto: Optional[Decimal] = Field(default=None, ge=0, le=1000000)
    saldo: Optional[Decimal] = Field(default=None, ge=0, le=1000000)
    apoderado_nombre: Optional[str] = Field(default=None, max_length=160)
    apoderado_telefono: Optional[str] = Field(default=None, max_length=40)
    apoderado_2_nombre: Optional[str] = Field(default=None, max_length=150)
    telefono_apoderado_2: Optional[str] = Field(default=None, max_length=30)
    fecha_comienzo: Optional[date] = None
    fecha_finalizacion: Optional[date] = None
    docente_id: Optional[int] = Field(default=None, gt=0)
    asignacion_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)
    estado_matricula: Optional[EstadoMatricula] = None
    observacion_preevaluacion: Optional[str] = Field(default=None, max_length=2000)
    fecha_preevaluacion: Optional[date] = None
    modulo_recomendado_id: Optional[int] = Field(default=None, gt=0)
    qr_activo: Optional[bool] = None
    genera_acta_recojo: Optional[bool] = None
    dias_asistencia: Optional[DiasAsistencia] = None
    es_avance_doble: Optional[bool] = None
    horario_extra_id: Optional[int] = Field(default=None, gt=0)
    dias_horario_extra: Optional[DiasAsistencia] = None

    @field_validator("numero_matricula", mode="before")
    @classmethod
    def _mat_limpio(cls, v):
        if isinstance(v, str):
            v = v.strip().upper()
            return v or None
        return v


class EstudianteOut(ORMModel):
    id: int
    numero_matricula: str
    nombres: str
    apellidos: str
    nombre_completo: str
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    grado: str
    edad: Optional[int] = None
    adelanto: float
    saldo: float
    apoderado_nombre: str
    apoderado_telefono: str
    apoderado_2_nombre: str = ""
    telefono_apoderado_2: str = ""
    fecha_comienzo: date
    fecha_finalizacion: date
    docente_id: Optional[int] = None
    docente_nombre: str = "Sin asignar"
    asignacion_id: Optional[int] = None
    horario_id: Optional[int] = None
    modulo_nombre: str = "Sin módulo"
    horario_texto: str = "Sin horario"
    estado_matricula: EstadoMatricula = "MATRICULADO"
    observacion_preevaluacion: str = ""
    fecha_preevaluacion: Optional[date] = None
    modulo_recomendado_id: Optional[int] = None
    modulo_recomendado_nombre: str = ""
    qr_token: str
    qr_activo: bool
    genera_acta_recojo: bool = False
    dias_asistencia: DiasAsistencia = "LMV"
    es_avance_doble: bool = False
    horario_extra_id: Optional[int] = None
    horario_extra_texto: str = ""
    dias_horario_extra: Optional[DiasAsistencia] = None
    estado_vigencia: VigenciaQR
    dias_gracia_restantes: Optional[int] = None
    permite_escaneo: bool
    created_at: datetime


class EstudiantePortalOut(ORMModel):
    """Vista del estudiante para el docente (sin datos financieros)."""

    id: int
    numero_matricula: str
    nombres: str
    apellidos: str
    nombre_completo: str
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    grado: str
    edad: Optional[int] = None
    fecha_comienzo: date
    fecha_finalizacion: date
    docente_id: Optional[int] = None
    asignacion_id: Optional[int] = None
    modulo_nombre: str = "Sin módulo"
    horario_texto: str = "Sin horario"
    qr_token: str
    qr_activo: bool
    dias_asistencia: DiasAsistencia = "LMV"
    es_avance_doble: bool = False
    horario_extra_id: Optional[int] = None
    horario_extra_texto: str = ""
    dias_horario_extra: Optional[DiasAsistencia] = None
    estado_vigencia: VigenciaQR
    dias_gracia_restantes: Optional[int] = None
    permite_escaneo: bool
    asistencia_hoy: Optional[EstadoEstudiante] = None
    total_observaciones: int = 0


class EstudianteScannerOut(ORMModel):
    """Payload mínimo precargado en JS para respuesta < 150 ms."""

    id: int
    numero_matricula: str
    nombre_completo: str
    programa: Programa = "MATEMATICAS"
    nivel: Nivel = "PRIMARIA"
    grado: str
    fecha_comienzo: date
    fecha_finalizacion: date
    docente_id: Optional[int] = None
    asignacion_id: Optional[int] = None
    modulo_nombre: str = "Sin módulo"
    horario_texto: str = "Sin horario"
    qr_token: str
    qr_activo: bool
    dias_asistencia: DiasAsistencia = "LMV"
    es_avance_doble: bool = False
    horario_extra_id: Optional[int] = None
    horario_extra_texto: str = ""
    dias_horario_extra: Optional[DiasAsistencia] = None
    estado_vigencia: VigenciaQR
    dias_gracia_restantes: Optional[int] = None
    permite_escaneo: bool


# ---------------------------------------------------------------------------
# Asistencia de Estudiantes
# ---------------------------------------------------------------------------
class EscaneoEstudianteIn(BaseModel):
    qr_token: str = Field(min_length=4, max_length=120)
    estado: Literal["PRESENTE", "TARDANZA"] = "PRESENTE"
    asignacion_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)


class AsistenciaEstudianteManualIn(BaseModel):
    estudiante_id: int = Field(gt=0)
    fecha: Optional[date] = None
    estado: EstadoEstudiante = "PRESENTE"
    asignacion_id: Optional[int] = Field(default=None, gt=0)
    horario_id: Optional[int] = Field(default=None, gt=0)
    es_recuperacion: bool = False


class LlamarListaMarcarIn(BaseModel):
    estudiante_id: int = Field(gt=0)
    horario_id: int = Field(gt=0)
    fecha: Optional[date] = None
    estado: EstadoEstudiante = "PRESENTE"
    es_recuperacion: bool = False


class AsistenciaEstudianteOut(ORMModel):
    id: int
    estudiante_id: int
    numero_matricula: str = ""
    estudiante_nombre: str = ""
    estudiante_nivel: str = "PRIMARIA"
    estudiante_grado: str = ""
    docente_id: Optional[int] = None
    docente_nombre: str = ""
    asignacion_id: Optional[int] = None
    horario_id: Optional[int] = None
    modulo_nombre: str = ""
    horario_texto: str = ""
    registrado_por_id: Optional[int] = None
    registrado_por_rol: str = ""
    registrado_por_nombre: str = ""
    es_recuperacion: bool = False
    fecha: date
    hora_escaneo: Optional[time] = None
    estado: EstadoEstudiante
    estado_vigencia: VigenciaQR = "VIGENTE"
    dias_gracia_restantes: Optional[int] = None


class EscaneoEstudianteOut(BaseModel):
    ok: bool = True
    mensaje: str
    aviso: str = ""
    asistencia: AsistenciaEstudianteOut
    estudiante: EstudianteScannerOut


# ---------------------------------------------------------------------------
# Exámenes, Calificaciones y Observaciones
# ---------------------------------------------------------------------------
class ExamenCreate(BaseModel):
    titulo: str = Field(min_length=2, max_length=160)
    descripcion: str = Field(default="", max_length=1000)
    fecha_evaluacion: date
    archivo_url: str = Field(default="", max_length=500)
    asignacion_id: Optional[int] = Field(default=None, gt=0)

    @field_validator("titulo", "descripcion", "archivo_url")
    @classmethod
    def _limpiar(cls, v: str) -> str:
        return str(v or "").strip()


class ExamenUpdate(BaseModel):
    titulo: Optional[str] = Field(default=None, min_length=2, max_length=160)
    descripcion: Optional[str] = Field(default=None, max_length=1000)
    fecha_evaluacion: Optional[date] = None
    archivo_url: Optional[str] = Field(default=None, max_length=500)
    asignacion_id: Optional[int] = Field(default=None, gt=0)


class ExamenOut(ORMModel):
    id: int
    docente_id: int
    docente_nombre: str = ""
    asignacion_id: Optional[int] = None
    modulo_nombre: str = ""
    horario_texto: str = ""
    titulo: str
    descripcion: str
    fecha_evaluacion: date
    archivo_url: str
    created_at: datetime
    total_calificados: int = 0


class ExamenDireccionOut(ExamenOut):
    """Examen subido por un docente, visible para Dirección/Secretaría (impresión)."""

    programa: Programa = "MATEMATICAS"


class NotaItemIn(BaseModel):
    estudiante_id: int = Field(gt=0)
    nota: Decimal = Field(ge=0, le=100)


class CalificacionesLoteIn(BaseModel):
    notas: list[NotaItemIn] = Field(min_length=1, max_length=200)


class CalificacionOut(ORMModel):
    id: Optional[int] = None
    examen_id: int
    estudiante_id: int
    numero_matricula: str = ""
    estudiante_nombre: str = ""
    estudiante_grado: str = ""
    nota: Optional[float] = None
    created_at: Optional[datetime] = None


class ObservacionCreate(BaseModel):
    fecha: Optional[date] = None
    comentario: str = Field(min_length=2, max_length=2000)

    @field_validator("comentario")
    @classmethod
    def _limpiar(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("El comentario es demasiado corto.")
        return v


class ObservacionOut(ORMModel):
    id: int
    estudiante_id: int
    estudiante_nombre: str = ""
    docente_id: Optional[int] = None
    docente_nombre: str = ""
    fecha: date
    comentario: str
    created_at: datetime
