"""Exportación de asistencias a Excel (.xlsx) con openpyxl, lista para enviar."""

from __future__ import annotations

import io
from collections import OrderedDict
from datetime import date, datetime, time
from typing import Iterable

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

COLUMNAS = [
    "N° Llegada",
    "Fecha",
    "Evento",
    "Docente",
    "Hora Real",
    "Hora Computable",
    "Estado",
    "Registrado Por",
]

_ANCHO = [12, 13, 34, 40, 13, 18, 13, 26]

_CABECERA_FILL = PatternFill("solid", fgColor="0F172A")
_CABECERA_FONT = Font(color="FFFFFF", bold=True, size=11, name="Calibri")
_PUNTUAL_FILL = PatternFill("solid", fgColor="D1FAE5")
_PUNTUAL_FONT = Font(color="065F46", bold=True, size=11)
_TARDE_FILL = PatternFill("solid", fgColor="FEF3C7")
_TARDE_FONT = Font(color="92400E", bold=True, size=11)
_ZEBRA = PatternFill("solid", fgColor="F1F5F9")
_THIN = Side(style="thin", color="CBD5E1")
_BORDE = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _fmt(valor, tipo: str) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        if tipo == "fecha":
            return valor.strftime("%d/%m/%Y")
        if tipo == "fecha_hora":
            return valor.strftime("%d/%m/%Y %H:%M")
        return valor.strftime("%H:%M:%S")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, time):
        return valor.strftime("%H:%M:%S")
    return str(valor)


def _agrupar(filas: list[dict]) -> tuple[OrderedDict, OrderedDict]:
    """Agrupa los registros por docente y por día contando puntuales/tardanzas."""
    por_docente: OrderedDict = OrderedDict()
    por_dia: OrderedDict = OrderedDict()

    for fila in filas:
        tardanza = str(fila.get("estado", "")).upper() == "TARDANZA"
        clave = "TARDANZA" if tardanza else "PUNTUAL"

        docente = str(fila.get("docente") or "—")
        por_docente.setdefault(docente, {"PUNTUAL": 0, "TARDANZA": 0})[clave] += 1

        fecha = fila.get("fecha")
        if isinstance(fecha, datetime):
            fecha = fecha.date()
        dia = fecha.strftime("%d/%m/%Y") if isinstance(fecha, date) else str(fecha or "—")
        por_dia.setdefault(dia, {"PUNTUAL": 0, "TARDANZA": 0})[clave] += 1

    return por_docente, por_dia


def _tabla_resumen(ws, fila_inicio: int, etiqueta: str, datos: OrderedDict) -> tuple[int, int, int]:
    """Escribe una tabla (Nombre | Puntuales | Tardanzas | Total | % Puntualidad) y
    devuelve (primera_fila_datos, ultima_fila_datos, fila_total)."""
    # Título de sección
    ws.cell(row=fila_inicio, column=1, value=etiqueta).font = Font(bold=True, size=13, color="FFFFFF")
    for c in range(1, 6):
        ws.cell(row=fila_inicio, column=c).fill = PatternFill("solid", fgColor="1E3A8A")
    ws.merge_cells(start_row=fila_inicio, start_column=1, end_row=fila_inicio, end_column=5)
    ws.row_dimensions[fila_inicio].height = 22

    cab = fila_inicio + 1
    headers = ("Nombre", "Puntuales", "Tardanzas", "Total", "% Puntualidad")
    for col, nombre in enumerate(headers, start=1):
        celda = ws.cell(row=cab, column=col, value=nombre)
        celda.fill = _CABECERA_FILL
        celda.font = _CABECERA_FONT
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = _BORDE
    ws.row_dimensions[cab].height = 20

    ordenado = sorted(
        datos.items(), key=lambda kv: (-(kv[1]["PUNTUAL"] + kv[1]["TARDANZA"]), kv[0].lower())
    )
    fila = cab
    total_p = total_t = 0
    for nombre, d in ordenado:
        fila += 1
        p, t = d["PUNTUAL"], d["TARDANZA"]
        tot = p + t
        total_p += p
        total_t += t
        valores = [nombre, p, t, tot, (p / tot if tot else 0)]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=fila, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="center" if col > 1 else "left", vertical="center"
            )
            if col == 5:
                celda.number_format = "0.0%"
        if (fila - cab) % 2 == 0:
            for col in range(1, 6):
                ws.cell(row=fila, column=col).fill = _ZEBRA

    # Fila TOTAL
    fila += 1
    tot = total_p + total_t
    valores = ["TOTAL", total_p, total_t, tot, (total_p / tot if tot else 0)]
    for col, valor in enumerate(valores, start=1):
        celda = ws.cell(row=fila, column=col, value=valor)
        celda.font = Font(bold=True, size=11, color="0F172A")
        celda.fill = PatternFill("solid", fgColor="E2E8F0")
        celda.border = _BORDE
        celda.alignment = Alignment(horizontal="center" if col > 1 else "left", vertical="center")
        if col == 5:
            celda.number_format = "0.0%"

    return cab + 1, fila - 1, fila


def _grafico_barras(ws, titulo: str, primera: int, ultima: int, ancla: str) -> None:
    """Inserta un gráfico de barras agrupado (Puntuales vs Tardanzas)."""
    if ultima < primera:
        return
    grafico = BarChart()
    grafico.type = "col"
    grafico.grouping = "clustered"
    grafico.overlap = -10
    grafico.style = 10
    grafico.title = titulo
    grafico.y_axis.title = "Registros"
    grafico.x_axis.title = None
    grafico.gapWidth = 60
    grafico.dLbls = DataLabelList()
    grafico.dLbls.showVal = True

    datos = Reference(ws, min_col=2, max_col=3, min_row=primera - 1, max_row=ultima)
    categorias = Reference(ws, min_col=1, min_row=primera, max_row=ultima)
    grafico.add_data(datos, titles_from_data=True)
    grafico.set_categories(categorias)

    colores = ["10B981", "F59E0B"]
    for serie, color in zip(grafico.series, colores):
        serie.graphicalProperties.solidFill = color
        serie.graphicalProperties.line.solidFill = color

    grafico.height = 9.5
    grafico.width = 19
    ws.add_chart(grafico, ancla)


def _hoja_resumen(wb: Workbook, filas: list[dict], periodo: str) -> None:
    """Crea la hoja 'Resumen' con KPIs, tablas y gráficos de barras."""
    ws = wb.create_sheet("Resumen")
    ws.sheet_view.showGridLines = False

    ws["A1"] = "RESUMEN DE ASISTENCIAS"
    ws["A1"].font = Font(bold=True, size=17, color="0F172A")
    ws["A2"] = periodo or ""
    ws["A2"].font = Font(size=11, color="64748B", italic=True)

    # --- KPIs --------------------------------------------------------------
    total = len(filas)
    puntuales = sum(1 for f in filas if str(f.get("estado", "")).upper() != "TARDANZA")
    tardanzas = total - puntuales
    pct = (puntuales / total) if total else 0

    kpi_fila = 4
    kpis = [
        ("Total registros", total, "0", "0F172A"),
        ("Puntuales", puntuales, "0", "065F46"),
        ("Tardanzas", tardanzas, "0", "92400E"),
        ("% Puntualidad", pct, "0.0%", "1E3A8A"),
    ]
    for i, (nombre, valor, fmt, color) in enumerate(kpis):
        col = 1 + i * 2
        ws.cell(row=kpi_fila, column=col, value=nombre).font = Font(bold=True, size=10, color="64748B")
        c = ws.cell(row=kpi_fila + 1, column=col, value=valor)
        c.font = Font(bold=True, size=16, color=color)
        c.number_format = fmt
        ws.merge_cells(start_row=kpi_fila, start_column=col, end_row=kpi_fila, end_column=col + 1)
        ws.merge_cells(start_row=kpi_fila + 1, start_column=col, end_row=kpi_fila + 1, end_column=col + 1)

    por_docente, por_dia = _agrupar(filas)

    # --- POR DOCENTE --------------------------------------------------------
    fila = 7
    prim_doc, ult_doc, _ = _tabla_resumen(ws, fila, "POR DOCENTE", por_docente)
    # El gráfico va a la derecha de la tabla (columna G) para no solaparse.
    _grafico_barras(ws, "Asistencias por docente", prim_doc, ult_doc, f"G{fila}")

    # Siguiente sección: debajo del bloque más alto (tabla o gráfico ~18 filas)
    fila_dia = max(ult_doc, fila + 18) + 3
    prim_dia, ult_dia, _ = _tabla_resumen(ws, fila_dia, "POR DÍA", por_dia)
    _grafico_barras(ws, "Asistencias por día", prim_dia, ult_dia, f"G{fila_dia}")

    for col, ancho in zip("ABCDEFG", (30, 12, 12, 10, 14, 3, 3)):
        ws.column_dimensions[col].width = ancho


def exportar_asistencias(
    filas: Iterable[dict],
    titulo: str = "Asistencias",
    periodo: str = "",
) -> bytes:
    """Devuelve el contenido binario de un .xlsx formateado.

    Cada fila debe traer: n_llegada, fecha, evento, docente, hora_real,
    hora_computable, estado, registrado_por.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Asistencias"[:31]

    # --- Encabezado decorativo ---------------------------------------------
    ws.merge_cells("A1:H1")
    t = ws["A1"]
    t.value = "NEUROCIENCIAS · CONTROL DE ASISTENCIA DOCENTE"
    t.font = Font(bold=True, size=16, color="0F172A")
    t.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:H2")
    s = ws["A2"]
    s.value = f"{titulo}" + (f"  ·  {periodo}" if periodo else "")
    s.font = Font(size=11, color="64748B", italic=True)
    s.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 18

    fila_cabecera = 4
    for col, nombre in enumerate(COLUMNAS, start=1):
        celda = ws.cell(row=fila_cabecera, column=col, value=nombre)
        celda.fill = _CABECERA_FILL
        celda.font = _CABECERA_FONT
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = _BORDE
    ws.row_dimensions[fila_cabecera].height = 22

    filas = list(filas)
    for i, fila in enumerate(filas):
        r = fila_cabecera + 1 + i
        valores = [
            fila.get("n_llegada", i + 1),
            _fmt(fila.get("fecha"), "fecha"),
            fila.get("evento", ""),
            fila.get("docente", ""),
            _fmt(fila.get("hora_real"), "hora"),
            _fmt(fila.get("hora_computable"), "hora"),
            fila.get("estado", ""),
            fila.get("registrado_por", ""),
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="center" if col in (1, 2, 5, 6, 7) else "left",
                vertical="center",
            )
            if i % 2 == 1 and col != 7:
                celda.fill = _ZEBRA
        estado_cell = ws.cell(row=r, column=7)
        if str(fila.get("estado", "")).upper() == "TARDANZA":
            estado_cell.fill = _TARDE_FILL
            estado_cell.font = _TARDE_FONT
        else:
            estado_cell.fill = _PUNTUAL_FILL
            estado_cell.font = _PUNTUAL_FONT
        ws.row_dimensions[r].height = 20

    # Fila de totales
    if filas:
        r = fila_cabecera + 1 + len(filas)
        tardanzas = sum(1 for f in filas if str(f.get("estado", "")).upper() == "TARDANZA")
        puntuales = len(filas) - tardanzas
        celda = ws.cell(row=r, column=4, value=f"TOTAL: {len(filas)} registros")
        celda.font = Font(bold=True, size=11, color="0F172A")
        ws.cell(row=r, column=7, value=f"P:{puntuales} / T:{tardanzas}").font = Font(
            bold=True, size=11, color="0F172A"
        )

    # Pie: credito del desarrollador (discreto, al final de la hoja)
    r_pie = fila_cabecera + len(filas) + 3
    pie = ws.cell(row=r_pie, column=1, value="© 2026 Neurociencias · Todos los derechos reservados")
    pie.font = Font(size=9, color="94A3B8", italic=True)
    pie.alignment = Alignment(horizontal="left", vertical="center")
    pie2 = ws.cell(row=r_pie + 1, column=1, value="Desarrollado por Jhon Daniel Pari Valencia · Contacto 900717074")
    pie2.font = Font(size=9, color="94A3B8", italic=True)
    pie2.alignment = Alignment(horizontal="left", vertical="center")

    for i, ancho in enumerate(_ANCHO, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho

    ws.freeze_panes = ws.cell(row=fila_cabecera + 1, column=1)
    ws.auto_filter.ref = (
        f"A{fila_cabecera}:H{fila_cabecera + max(len(filas), 1)}"
    )

    # Hoja de resumen con gráficos de barras (solo si hay datos)
    if filas:
        _hoja_resumen(wb, filas, periodo)

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Estudiantes y Portal Académico (openpyxl en memoria, sin pandas)
# ---------------------------------------------------------------------------
_EST_ANCHO = [14, 15, 22, 22, 13, 16, 8, 13, 13, 24, 16, 14, 14, 22, 20, 18, 16, 13, 14]
_VIG_FILL = {
    "VIGENTE": PatternFill("solid", fgColor="D1FAE5"),
    "GRACIA": PatternFill("solid", fgColor="FEF3C7"),
    "CADUCADO": PatternFill("solid", fgColor="FEE2E2"),
}
_VIG_FONT = {
    "VIGENTE": Font(color="065F46", bold=True, size=11),
    "GRACIA": Font(color="92400E", bold=True, size=11),
    "CADUCADO": Font(color="991B1B", bold=True, size=11),
}


def exportar_estudiantes(filas: Iterable[dict], periodo: str = "") -> bytes:
    """Exporta la matrícula de estudiantes, saldos, vigencia y apoderados."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Estudiantes"
    ws.sheet_view.showGridLines = False
    cab = _encabezado_hoja(
        ws,
        "MATRÍCULA Y SALDOS DE ESTUDIANTES · NEUROCIENCIAS",
        periodo or "Listado general de estudiantes",
        19,
    )
    columnas = [
        "Matrícula",
        "Programa",
        "Nombres",
        "Apellidos",
        "Nivel",
        "Grado",
        "Edad",
        "Adelanto",
        "Saldo",
        "Apoderado",
        "Tel. Apoderado",
        "Comienzo",
        "Finalización",
        "Docente",
        "Módulo",
        "Horario",
        "Estado QR",
        "Acta Recojo",
        "Token QR",
    ]
    _cabecera(ws, cab, columnas)

    lista = list(filas)
    for i, f in enumerate(lista):
        r = cab + 1 + i
        vig = str(f.get("estado_vigencia") or "VIGENTE").upper()
        dias_g = f.get("dias_gracia_restantes")
        etiqueta_vig = (
            "VIGENTE"
            if vig == "VIGENTE"
            else (f"GRACIA ({dias_g}d)" if vig == "GRACIA" and dias_g is not None else "QR CADUCADO")
        )
        prog = "Neurokids" if str(f.get("programa") or "").upper() == "NEUROKIDS" else "Matemáticas"
        valores = [
            f.get("numero_matricula", ""),
            prog,
            f.get("nombres", ""),
            f.get("apellidos", ""),
            f.get("nivel", "PRIMARIA"),
            f.get("grado", ""),
            f.get("edad") if f.get("edad") is not None else "",
            float(f.get("adelanto", 0) or 0),
            float(f.get("saldo", 0) or 0),
            f.get("apoderado_nombre", ""),
            f.get("apoderado_telefono", ""),
            _fmt(f.get("fecha_comienzo"), "fecha"),
            _fmt(f.get("fecha_finalizacion"), "fecha"),
            f.get("docente_nombre", "Sin asignar"),
            f.get("modulo_nombre", "Sin módulo"),
            f.get("horario_texto", "Sin horario"),
            etiqueta_vig,
            "Sí" if f.get("genera_acta_recojo") else "No",
            f.get("qr_token", ""),
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="center" if col in (1, 2, 5, 7, 11, 12, 13, 16, 17, 18, 19) else "left",
                vertical="center",
            )
            if i % 2 == 1 and col != 17:
                celda.fill = _ZEBRA
            if col in (8, 9):
                celda.number_format = _PAGO_MONEY
                celda.alignment = Alignment(horizontal="right", vertical="center")
        c_vig = ws.cell(row=r, column=17)
        c_vig.fill = _VIG_FILL.get(vig, _ZEBRA)
        c_vig.font = _VIG_FONT.get(vig, Font(size=11))
        ws.row_dimensions[r].height = 20

    if lista:
        r = cab + 1 + len(lista)
        total_adelanto = sum(float(x.get("adelanto", 0) or 0) for x in lista)
        total_saldo = sum(float(x.get("saldo", 0) or 0) for x in lista)
        for col in range(1, 20):
            celda = ws.cell(row=r, column=col)
            celda.fill = PatternFill("solid", fgColor="E2E8F0")
            celda.border = _BORDE
            celda.font = Font(bold=True, size=11, color="0F172A")
        ws.cell(row=r, column=1, value=f"TOTAL ({len(lista)})")
        c_ad = ws.cell(row=r, column=8, value=total_adelanto)
        c_ad.number_format = _PAGO_MONEY
        c_ad.alignment = Alignment(horizontal="right", vertical="center")
        c_sa = ws.cell(row=r, column=9, value=total_saldo)
        c_sa.number_format = _PAGO_MONEY
        c_sa.alignment = Alignment(horizontal="right", vertical="center")

    for i, ancho in enumerate(_EST_ANCHO, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    if lista:
        ws.auto_filter.ref = f"A{cab}:S{cab + len(lista)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


def plantilla_importar_estudiantes() -> bytes:
    """Plantilla .xlsx para importación masiva de estudiantes."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Plantilla"
    columnas = [
        "numero_matricula",
        "programa",
        "nombres",
        "apellidos",
        "nivel",
        "grado",
        "edad",
        "adelanto",
        "saldo",
        "apoderado_nombre",
        "apoderado_telefono",
        "fecha_comienzo",
        "fecha_finalizacion",
        "docente_nombre",
    ]
    _cabecera(ws, 1, columnas)
    ejemplo = [
        "MAT-0001",
        "MATEMATICAS",
        "Lucia Fernanda",
        "Torres Vega",
        "PRIMARIA",
        "4° Primaria",
        10,
        150.00,
        100.00,
        "Carlos Torres",
        "987654321",
        date.today().strftime("%Y-%m-%d"),
        date.today().replace(day=28).strftime("%Y-%m-%d"),
        "",
    ]
    for col, val in enumerate(ejemplo, start=1):
        c = ws.cell(row=2, column=col, value=val)
        c.border = _BORDE
    for i in range(1, 15):
        ws.column_dimensions[get_column_letter(i)].width = 20
    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


def _normalizar_col(texto) -> str:
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(texto or ""))
    raw = "".join(c for c in raw if not unicodedata.combining(c))
    return "_".join(raw.lower().strip().replace(".", "").replace("/", "_").split())


def leer_estudiantes_excel(contenido: bytes) -> list[dict]:
    """Lee un .xlsx en modo read_only (bajo consumo de RAM) y devuelve filas dict."""
    wb = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    try:
        ws = wb.active
        filas_iter = ws.iter_rows(values_only=True)
        try:
            primera = next(filas_iter)
        except StopIteration:
            return []

        # Detectar si la fila 1 es título decorativo y buscar cabecera real
        headers_raw = [_normalizar_col(c) for c in primera]
        if "nombres" not in headers_raw and "apellidos" not in headers_raw:
            encontrada = None
            for _ in range(5):
                try:
                    cand = next(filas_iter)
                except StopIteration:
                    break
                cand_norm = [_normalizar_col(c) for c in cand]
                if "nombres" in cand_norm or "apellidos" in cand_norm:
                    encontrada = cand_norm
                    break
            if encontrada is None:
                raise ValueError(
                    "El archivo Excel debe incluir encabezados con 'nombres' y 'apellidos'."
                )
            headers = encontrada
        else:
            headers = headers_raw

        alias = {
            "matricula": "numero_matricula",
            "n_matricula": "numero_matricula",
            "nro_matricula": "numero_matricula",
            "numero": "numero_matricula",
            "codigo": "numero_matricula",
            "apoderado": "apoderado_nombre",
            "telefono": "apoderado_telefono",
            "tel_apoderado": "apoderado_telefono",
            "telefono_apoderado": "apoderado_telefono",
            "comienzo": "fecha_comienzo",
            "inicio": "fecha_comienzo",
            "fecha_inicio": "fecha_comienzo",
            "finalizacion": "fecha_finalizacion",
            "fin": "fecha_finalizacion",
            "fecha_fin": "fecha_finalizacion",
            "docente": "docente_nombre",
            "docente_asignado": "docente_nombre",
            "profesor": "docente_nombre",
            "programa_academico": "programa",
            "acta_recojo": "genera_acta_recojo",
            "acta_de_recojo": "genera_acta_recojo",
        }
        cols = [alias.get(h, h) for h in headers]

        resultados: list[dict] = []
        for idx, row in enumerate(filas_iter, start=2):
            if not row or all(v is None or str(v).strip() == "" for v in row):
                continue
            item: dict = {"_fila": idx}
            for col_name, val in zip(cols, row):
                if col_name:
                    item[col_name] = val
            if str(item.get("numero_matricula") or "").upper().startswith("TOTAL"):
                continue
            if item.get("nombres") or item.get("apellidos"):
                resultados.append(item)
        return resultados
    finally:
        wb.close()


def exportar_grupo_docente(
    docente_nombre: str,
    estudiantes: list[dict],
    asistencias: list[dict],
    examenes: list[dict],
    calificaciones: list[dict],
    periodo: str = "",
) -> bytes:
    """Exporta lista de alumnos, asistencias y notas del grupo a un .xlsx."""
    wb = Workbook()

    # --- Hoja 1: Asistencias de Alumnos ---
    ws1 = wb.active
    ws1.title = "Asistencias"
    ws1.sheet_view.showGridLines = False
    cab1 = _encabezado_hoja(
        ws1,
        f"ASISTENCIA DE ALUMNOS · {docente_nombre.upper()}",
        periodo or "Registro del grupo",
        6,
    )
    _cabecera(ws1, cab1, ["Fecha", "Matrícula", "Estudiante", "Grado", "Hora Escaneo", "Estado"])
    for i, a in enumerate(asistencias):
        r = cab1 + 1 + i
        est = str(a.get("estado") or "").upper()
        valores = [
            _fmt(a.get("fecha"), "fecha"),
            a.get("numero_matricula", ""),
            a.get("estudiante_nombre", ""),
            a.get("estudiante_grado", ""),
            _fmt(a.get("hora_escaneo"), "hora") or "—",
            est,
        ]
        for col, val in enumerate(valores, start=1):
            c = ws1.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(
                horizontal="center" if col in (1, 2, 5, 6) else "left", vertical="center"
            )
            if i % 2 == 1 and col != 6:
                c.fill = _ZEBRA
        c_est = ws1.cell(row=r, column=6)
        if est == "PRESENTE":
            c_est.fill = _PUNTUAL_FILL
            c_est.font = _PUNTUAL_FONT
        elif est == "TARDANZA":
            c_est.fill = _TARDE_FILL
            c_est.font = _TARDE_FONT
        else:
            c_est.fill = _VIG_FILL["CADUCADO"]
            c_est.font = _VIG_FONT["CADUCADO"]
        ws1.row_dimensions[r].height = 20
    for i, w in enumerate((14, 14, 34, 16, 15, 14), start=1):
        ws1.column_dimensions[get_column_letter(i)].width = w
    ws1.freeze_panes = ws1.cell(row=cab1 + 1, column=1)

    # --- Hoja 2: Calificaciones ---
    ws2 = wb.create_sheet("Calificaciones")
    ws2.sheet_view.showGridLines = False
    total_cols = 4 + len(examenes)
    cab2 = _encabezado_hoja(
        ws2,
        f"CALIFICACIONES · {docente_nombre.upper()}",
        periodo or "Notas por evaluación",
        max(total_cols, 4),
    )
    headers_notas = ["Matrícula", "Estudiante", "Grado"] + [
        f"{ex.get('titulo', 'Examen')} ({_fmt(ex.get('fecha_evaluacion'), 'fecha')})"
        for ex in examenes
    ] + ["Promedio"]
    _cabecera(ws2, cab2, headers_notas)

    notas_map: dict[tuple[int, int], float] = {}
    for cal in calificaciones:
        if cal.get("nota") is not None:
            notas_map[(int(cal["estudiante_id"]), int(cal["examen_id"]))] = float(cal["nota"])

    for i, est in enumerate(estudiantes):
        r = cab2 + 1 + i
        eid = int(est["id"])
        notas_fila = []
        row_vals = [est.get("numero_matricula", ""), est.get("nombre_completo", ""), est.get("grado", "")]
        for ex in examenes:
            val = notas_map.get((eid, int(ex["id"])))
            if val is not None:
                notas_fila.append(val)
                row_vals.append(val)
            else:
                row_vals.append("—")
        prom = round(sum(notas_fila) / len(notas_fila), 2) if notas_fila else "—"
        row_vals.append(prom)
        for col, val in enumerate(row_vals, start=1):
            c = ws2.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(
                horizontal="left" if col == 2 else "center", vertical="center"
            )
            if isinstance(val, float):
                c.number_format = "0.00"
            if i % 2 == 1:
                c.fill = _ZEBRA
        ws2.row_dimensions[r].height = 20

    ws2.column_dimensions["A"].width = 14
    ws2.column_dimensions["B"].width = 34
    ws2.column_dimensions["C"].width = 16
    for idx_ex in range(4, 4 + len(examenes) + 1):
        ws2.column_dimensions[get_column_letter(idx_ex)].width = 20
    ws2.freeze_panes = ws2.cell(row=cab2 + 1, column=1)

    # --- Hoja 3: Alumnos del grupo ---
    ws3 = wb.create_sheet("Alumnos")
    ws3.sheet_view.showGridLines = False
    cab3 = _encabezado_hoja(ws3, f"MIS ALUMNOS · {docente_nombre.upper()}", "Listado asignado", 6)
    _cabecera(ws3, cab3, ["Matrícula", "Estudiante", "Grado", "Comienzo", "Finalización", "Vigencia QR"])
    for i, est in enumerate(estudiantes):
        r = cab3 + 1 + i
        vig = str(est.get("estado_vigencia") or "VIGENTE").upper()
        valores = [
            est.get("numero_matricula", ""),
            est.get("nombre_completo", ""),
            est.get("grado", ""),
            _fmt(est.get("fecha_comienzo"), "fecha"),
            _fmt(est.get("fecha_finalizacion"), "fecha"),
            vig,
        ]
        for col, val in enumerate(valores, start=1):
            c = ws3.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(horizontal="left" if col == 2 else "center", vertical="center")
            if i % 2 == 1 and col != 6:
                c.fill = _ZEBRA
        c_v = ws3.cell(row=r, column=6)
        c_v.fill = _VIG_FILL.get(vig, _ZEBRA)
        c_v.font = _VIG_FONT.get(vig, Font(size=11))
        ws3.row_dimensions[r].height = 20
    for i, w in enumerate((14, 34, 16, 14, 14, 15), start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w
    ws3.freeze_panes = ws3.cell(row=cab3 + 1, column=1)

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Pagos
# ---------------------------------------------------------------------------
_PAGO_MONEY = '"S/" #,##0.00'
_PAGO_PCT = '0.0%'
_PAGO_ANCHO_RESUMEN = [38, 14, 12, 12, 12, 13, 15, 15, 14, 15, 14, 14, 22]
_PAGO_ANCHO_DETALLE = [12, 34, 38, 13, 13, 13, 13, 14, 12, 14, 15, 15, 14, 15, 13, 18]
_PAGO_ANCHO_PAGOS = [20, 38, 14, 14, 12, 15, 15, 16, 28]


def _encabezado_hoja(ws, titulo: str, periodo: str, columnas: int) -> int:
    """Escribe el título y devuelve la fila donde va la cabecera de la tabla."""
    ultima = get_column_letter(columnas)
    ws.merge_cells(f"A1:{ultima}1")
    t = ws["A1"]
    t.value = titulo
    t.font = Font(bold=True, size=16, color="0F172A")
    t.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells(f"A2:{ultima}2")
    s = ws["A2"]
    s.value = periodo
    s.font = Font(size=11, color="64748B", italic=True)
    s.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 18
    return 4


def _cabecera(ws, fila: int, columnas: list[str]) -> None:
    for col, nombre in enumerate(columnas, start=1):
        celda = ws.cell(row=fila, column=col, value=nombre)
        celda.fill = _CABECERA_FILL
        celda.font = _CABECERA_FONT
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = _BORDE
    ws.row_dimensions[fila].height = 24


def exportar_pagos(
    resumen: Iterable[dict],
    detalle: Iterable[dict],
    periodo: str = "",
    pagos: Iterable[dict] | None = None,
) -> bytes:
    """Devuelve un .xlsx con tres hojas: resumen, detalle y pagos registrados."""
    wb = Workbook()
    filas_resumen = list(resumen)
    filas_detalle = list(detalle)
    filas_pagos = list(pagos or [])

    # Fechas de pago por docente (una o varias si pagó en días distintos).
    fechas_por_docente: dict[int, list[str]] = {}
    for fila in filas_detalle:
        if fila.get("pagado") and fila.get("fecha_pago"):
            etiqueta = _fmt(fila.get("fecha_pago"), "fecha_hora")
            lista = fechas_por_docente.setdefault(fila.get("docente_id"), [])
            if etiqueta not in lista:
                lista.append(etiqueta)

    # --- Hoja 1: resumen por docente --------------------------------------
    ws = wb.active
    ws.title = "Resumen"
    ws.sheet_view.showGridLines = False
    cabecera_filas = _encabezado_hoja(ws, "PAGO DE DOCENTES · NEUROCIENCIAS", periodo, 13)
    _cabecera(
        ws,
        cabecera_filas,
        [
            "Docente",
            "Tarifa/h",
            "Asistencias",
            "Puntuales",
            "Tardanzas",
            "Min. tarde",
            "Bruto",
            "Descuento",
            "% Descuento",
            "Neto a pagar",
            "Pagado",
            "Pendiente",
            "Fecha de pago",
        ],
    )

    r = cabecera_filas
    for i, fila in enumerate(filas_resumen):
        r += 1
        fechas = fechas_por_docente.get(fila.get("docente_id"), [])
        valores = [
            fila.get("nombre", ""),
            fila.get("tarifa_por_hora", 0),
            fila.get("asistencias", 0),
            fila.get("puntuales", 0),
            fila.get("tardanzas", 0),
            fila.get("minutos_tarde", 0),
            fila.get("bruto", 0),
            fila.get("descuento", 0),
            (fila.get("descuento", 0) / fila.get("bruto", 0)) if fila.get("bruto", 0) else 0,
            fila.get("neto", 0),
            fila.get("pagado", 0),
            fila.get("pendiente", 0),
            ", ".join(fechas) if fechas else "—",
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="left" if col in (1, 13) else "center", vertical="center"
            )
            if i % 2 == 1:
                celda.fill = _ZEBRA
            if col in (2, 7, 8, 10, 11, 12):
                celda.number_format = _PAGO_MONEY
            if col == 9:
                celda.number_format = _PAGO_PCT
        if fila.get("tardanzas", 0):
            ws.cell(row=r, column=8).fill = _TARDE_FILL
            ws.cell(row=r, column=8).font = _TARDE_FONT
        ws.row_dimensions[r].height = 20

    # Fila de totales
    if filas_resumen:
        r += 1
        total_bruto = sum(float(f.get("bruto", 0) or 0) for f in filas_resumen)
        total_descuento = sum(float(f.get("descuento", 0) or 0) for f in filas_resumen)
        total_neto = sum(float(f.get("neto", 0) or 0) for f in filas_resumen)
        total_pagado = sum(float(f.get("pagado", 0) or 0) for f in filas_resumen)
        total_pendiente = sum(float(f.get("pendiente", 0) or 0) for f in filas_resumen)
        total_asistencias = sum(int(f.get("asistencias", 0) or 0) for f in filas_resumen)
        total_puntuales = sum(int(f.get("puntuales", 0) or 0) for f in filas_resumen)
        total_tardanzas = sum(int(f.get("tardanzas", 0) or 0) for f in filas_resumen)
        total_minutos = sum(int(f.get("minutos_tarde", 0) or 0) for f in filas_resumen)
        valores = [
            "TOTAL",
            "",
            total_asistencias,
            total_puntuales,
            total_tardanzas,
            total_minutos,
            total_bruto,
            total_descuento,
            (total_descuento / total_bruto) if total_bruto else 0,
            total_neto,
            total_pagado,
            total_pendiente,
            "",
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=r, column=col, value=valor)
            celda.font = Font(bold=True, size=11, color="0F172A")
            celda.fill = PatternFill("solid", fgColor="E2E8F0")
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="left" if col == 1 else "center", vertical="center"
            )
            if col in (2, 7, 8, 10, 11, 12):
                celda.number_format = _PAGO_MONEY
            if col == 9:
                celda.number_format = _PAGO_PCT

    # Pie: credito del desarrollador (discreto, al final de la hoja)
    r_pie = cabecera_filas + len(filas_resumen) + 3
    pie = ws.cell(row=r_pie, column=1, value="© 2026 Neurociencias · Todos los derechos reservados")
    pie.font = Font(size=9, color="94A3B8", italic=True)
    pie.alignment = Alignment(horizontal="left", vertical="center")
    pie2 = ws.cell(row=r_pie + 1, column=1, value="Desarrollado por Jhon Daniel Pari Valencia · Contacto 900717074")
    pie2.font = Font(size=9, color="94A3B8", italic=True)
    pie2.alignment = Alignment(horizontal="left", vertical="center")

    for i, ancho in enumerate(_PAGO_ANCHO_RESUMEN, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=cabecera_filas + 1, column=1)
    if filas_resumen:
        ws.auto_filter.ref = (
            f"A{cabecera_filas}:M{cabecera_filas + len(filas_resumen)}"
        )

        # Gráfico: neto a pagar por docente
        grafico = BarChart()
        grafico.type = "col"
        grafico.style = 10
        grafico.title = "Neto a pagar por docente"
        grafico.y_axis.title = "Soles"
        grafico.x_axis.title = None
        grafico.legend = None
        grafico.dLbls = DataLabelList()
        grafico.dLbls.showVal = True
        datos = Reference(ws, min_col=10, min_row=cabecera_filas, max_row=cabecera_filas + len(filas_resumen))
        categorias = Reference(ws, min_col=1, min_row=cabecera_filas + 1, max_row=cabecera_filas + len(filas_resumen))
        grafico.add_data(datos, titles_from_data=True)
        grafico.set_categories(categorias)
        grafico.height = 9
        grafico.width = 20
        ws.add_chart(grafico, f"A{cabecera_filas + len(filas_resumen) + 4}")

    # --- Hoja 2: detalle por asistencia -----------------------------------
    ws2 = wb.create_sheet("Detalle")
    ws2.sheet_view.showGridLines = False
    cab2 = _encabezado_hoja(ws2, "DETALLE DE PAGOS POR ASISTENCIA", periodo, 16)
    _cabecera(
        ws2,
        cab2,
        [
            "Fecha",
            "Evento",
            "Docente",
            "Hora inicio",
            "Hora fin",
            "Duración (min)",
            "Hora real",
            "Estado",
            "Min. tarde",
            "Tarifa/h",
            "Bruto",
            "Descuento",
            "% Descuento",
            "Neto a pagar",
            "Pago",
            "Fecha de pago",
        ],
    )

    for i, fila in enumerate(filas_detalle):
        r = cab2 + 1 + i
        bruto = float(fila.get("bruto", 0) or 0)
        descuento = float(fila.get("descuento", 0) or 0)
        valores = [
            _fmt(fila.get("fecha"), "fecha"),
            fila.get("evento_titulo", ""),
            fila.get("docente_nombre", ""),
            _fmt(fila.get("hora_inicio"), "hora"),
            _fmt(fila.get("hora_fin"), "hora"),
            fila.get("duracion_minutos", 0),
            _fmt(fila.get("hora_escaneo_real"), "hora"),
            fila.get("estado", ""),
            fila.get("minutos_tarde", 0),
            fila.get("tarifa_por_hora", 0),
            bruto,
            descuento,
            (descuento / bruto) if bruto else 0,
            fila.get("neto", 0),
            "Pagado" if fila.get("pagado") else "Pendiente",
            _fmt(fila.get("fecha_pago"), "fecha_hora") if fila.get("pagado") else "",
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws2.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="left" if col in (2, 3, 16) else "center", vertical="center"
            )
            if i % 2 == 1:
                celda.fill = _ZEBRA
            if col in (10, 11, 12, 14):
                celda.number_format = _PAGO_MONEY
            if col == 13:
                celda.number_format = _PAGO_PCT
        estado_cell = ws2.cell(row=r, column=8)
        if str(fila.get("estado", "")).upper() == "TARDANZA":
            estado_cell.fill = _TARDE_FILL
            estado_cell.font = _TARDE_FONT
        else:
            estado_cell.fill = _PUNTUAL_FILL
            estado_cell.font = _PUNTUAL_FONT
        ws2.row_dimensions[r].height = 20

    for i, ancho in enumerate(_PAGO_ANCHO_DETALLE, start=1):
        ws2.column_dimensions[get_column_letter(i)].width = ancho
    ws2.freeze_panes = ws2.cell(row=cab2 + 1, column=1)
    if filas_detalle:
        ws2.auto_filter.ref = f"A{cab2}:P{cab2 + len(filas_detalle)}"

    # --- Hoja 3: pagos registrados ----------------------------------------
    ws3 = wb.create_sheet("Pagos")
    ws3.sheet_view.showGridLines = False
    cab3 = _encabezado_hoja(ws3, "PAGOS REGISTRADOS A DOCENTES", periodo, 9)
    _cabecera(
        ws3,
        cab3,
        [
            "Fecha de pago",
            "Docente",
            "Periodo desde",
            "Periodo hasta",
            "Asistencias",
            "Bruto",
            "Descuento",
            "Neto pagado",
            "Registrado por",
        ],
    )

    for i, fila in enumerate(filas_pagos):
        r = cab3 + 1 + i
        valores = [
            _fmt(fila.get("fecha_pago"), "fecha_hora"),
            fila.get("docente_nombre", ""),
            _fmt(fila.get("periodo_desde"), "fecha"),
            _fmt(fila.get("periodo_hasta"), "fecha"),
            fila.get("asistencias", 0),
            float(fila.get("bruto", 0) or 0),
            float(fila.get("descuento", 0) or 0),
            float(fila.get("neto", 0) or 0),
            fila.get("registrado_por", "") or "—",
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws3.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="left" if col in (1, 2, 9) else "center", vertical="center"
            )
            if i % 2 == 1:
                celda.fill = _ZEBRA
            if col in (6, 7, 8):
                celda.number_format = _PAGO_MONEY
        ws3.row_dimensions[r].height = 20

    if filas_pagos:
        r = cab3 + len(filas_pagos) + 1
        total_pagado = sum(float(f.get("neto", 0) or 0) for f in filas_pagos)
        valores = [
            "TOTAL",
            "",
            "",
            "",
            sum(int(f.get("asistencias", 0) or 0) for f in filas_pagos),
            sum(float(f.get("bruto", 0) or 0) for f in filas_pagos),
            sum(float(f.get("descuento", 0) or 0) for f in filas_pagos),
            total_pagado,
            "",
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws3.cell(row=r, column=col, value=valor)
            celda.font = Font(bold=True, size=11, color="0F172A")
            celda.fill = PatternFill("solid", fgColor="E2E8F0")
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="left" if col == 1 else "center", vertical="center"
            )
            if col in (6, 7, 8):
                celda.number_format = _PAGO_MONEY

    # Pie: credito del desarrollador
    r_pie = cab3 + len(filas_pagos) + 3
    pie = ws3.cell(row=r_pie, column=1, value="© 2026 Neurociencias · Todos los derechos reservados")
    pie.font = Font(size=9, color="94A3B8", italic=True)
    pie2 = ws3.cell(
        row=r_pie + 1,
        column=1,
        value="Desarrollado por Jhon Daniel Pari Valencia · Contacto 900717074",
    )
    pie2.font = Font(size=9, color="94A3B8", italic=True)

    for i, ancho in enumerate(_PAGO_ANCHO_PAGOS, start=1):
        ws3.column_dimensions[get_column_letter(i)].width = ancho
    ws3.freeze_panes = ws3.cell(row=cab3 + 1, column=1)
    if filas_pagos:
        ws3.auto_filter.ref = f"A{cab3}:I{cab3 + len(filas_pagos)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Estudiantes y Portal Académico (openpyxl en memoria, sin pandas)
# ---------------------------------------------------------------------------
_EST_ANCHO = [14, 15, 22, 22, 13, 16, 8, 13, 13, 24, 16, 14, 14, 22, 20, 18, 16, 13, 14]
_VIG_FILL = {
    "VIGENTE": PatternFill("solid", fgColor="D1FAE5"),
    "GRACIA": PatternFill("solid", fgColor="FEF3C7"),
    "CADUCADO": PatternFill("solid", fgColor="FEE2E2"),
}
_VIG_FONT = {
    "VIGENTE": Font(color="065F46", bold=True, size=11),
    "GRACIA": Font(color="92400E", bold=True, size=11),
    "CADUCADO": Font(color="991B1B", bold=True, size=11),
}


def exportar_estudiantes(filas: Iterable[dict], periodo: str = "") -> bytes:
    """Exporta la matrícula de estudiantes, saldos, vigencia y apoderados."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Estudiantes"
    ws.sheet_view.showGridLines = False
    cab = _encabezado_hoja(
        ws,
        "MATRÍCULA Y SALDOS DE ESTUDIANTES · NEUROCIENCIAS",
        periodo or "Listado general de estudiantes",
        19,
    )
    columnas = [
        "Matrícula",
        "Programa",
        "Nombres",
        "Apellidos",
        "Nivel",
        "Grado",
        "Edad",
        "Adelanto",
        "Saldo",
        "Apoderado",
        "Tel. Apoderado",
        "Comienzo",
        "Finalización",
        "Docente",
        "Módulo",
        "Horario",
        "Estado QR",
        "Acta Recojo",
        "Token QR",
    ]
    _cabecera(ws, cab, columnas)

    lista = list(filas)
    for i, f in enumerate(lista):
        r = cab + 1 + i
        vig = str(f.get("estado_vigencia") or "VIGENTE").upper()
        dias_g = f.get("dias_gracia_restantes")
        etiqueta_vig = (
            "VIGENTE"
            if vig == "VIGENTE"
            else (f"GRACIA ({dias_g}d)" if vig == "GRACIA" and dias_g is not None else "QR CADUCADO")
        )
        prog = "Neurokids" if str(f.get("programa") or "").upper() == "NEUROKIDS" else "Matemáticas"
        valores = [
            f.get("numero_matricula", ""),
            prog,
            f.get("nombres", ""),
            f.get("apellidos", ""),
            f.get("nivel", "PRIMARIA"),
            f.get("grado", ""),
            f.get("edad") if f.get("edad") is not None else "",
            float(f.get("adelanto", 0) or 0),
            float(f.get("saldo", 0) or 0),
            f.get("apoderado_nombre", ""),
            f.get("apoderado_telefono", ""),
            _fmt(f.get("fecha_comienzo"), "fecha"),
            _fmt(f.get("fecha_finalizacion"), "fecha"),
            f.get("docente_nombre", "Sin asignar"),
            f.get("modulo_nombre", "Sin módulo"),
            f.get("horario_texto", "Sin horario"),
            etiqueta_vig,
            "Sí" if f.get("genera_acta_recojo") else "No",
            f.get("qr_token", ""),
        ]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(row=r, column=col, value=valor)
            celda.border = _BORDE
            celda.alignment = Alignment(
                horizontal="center" if col in (1, 2, 5, 7, 11, 12, 13, 16, 17, 18, 19) else "left",
                vertical="center",
            )
            if i % 2 == 1 and col != 17:
                celda.fill = _ZEBRA
            if col in (8, 9):
                celda.number_format = _PAGO_MONEY
                celda.alignment = Alignment(horizontal="right", vertical="center")
        c_vig = ws.cell(row=r, column=17)
        c_vig.fill = _VIG_FILL.get(vig, _ZEBRA)
        c_vig.font = _VIG_FONT.get(vig, Font(size=11))
        ws.row_dimensions[r].height = 20

    if lista:
        r = cab + 1 + len(lista)
        total_adelanto = sum(float(x.get("adelanto", 0) or 0) for x in lista)
        total_saldo = sum(float(x.get("saldo", 0) or 0) for x in lista)
        for col in range(1, 20):
            celda = ws.cell(row=r, column=col)
            celda.fill = PatternFill("solid", fgColor="E2E8F0")
            celda.border = _BORDE
            celda.font = Font(bold=True, size=11, color="0F172A")
        ws.cell(row=r, column=1, value=f"TOTAL ({len(lista)})")
        c_ad = ws.cell(row=r, column=8, value=total_adelanto)
        c_ad.number_format = _PAGO_MONEY
        c_ad.alignment = Alignment(horizontal="right", vertical="center")
        c_sa = ws.cell(row=r, column=9, value=total_saldo)
        c_sa.number_format = _PAGO_MONEY
        c_sa.alignment = Alignment(horizontal="right", vertical="center")

    for i, ancho in enumerate(_EST_ANCHO, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=cab + 1, column=1)
    if lista:
        ws.auto_filter.ref = f"A{cab}:S{cab + len(lista)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


def plantilla_importar_estudiantes() -> bytes:
    """Plantilla .xlsx para importación masiva de estudiantes."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Plantilla"
    columnas = [
        "numero_matricula",
        "programa",
        "nombres",
        "apellidos",
        "nivel",
        "grado",
        "edad",
        "adelanto",
        "saldo",
        "apoderado_nombre",
        "apoderado_telefono",
        "fecha_comienzo",
        "fecha_finalizacion",
        "docente_nombre",
    ]
    _cabecera(ws, 1, columnas)
    ejemplo = [
        "MAT-0001",
        "MATEMATICAS",
        "Lucia Fernanda",
        "Torres Vega",
        "PRIMARIA",
        "4° Primaria",
        10,
        150.00,
        100.00,
        "Carlos Torres",
        "987654321",
        date.today().strftime("%Y-%m-%d"),
        date.today().replace(day=28).strftime("%Y-%m-%d"),
        "",
    ]
    for col, val in enumerate(ejemplo, start=1):
        c = ws.cell(row=2, column=col, value=val)
        c.border = _BORDE
    for i in range(1, 15):
        ws.column_dimensions[get_column_letter(i)].width = 20
    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


def _normalizar_col(texto) -> str:
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(texto or ""))
    raw = "".join(c for c in raw if not unicodedata.combining(c))
    return "_".join(raw.lower().strip().replace(".", "").replace("/", "_").split())


def leer_estudiantes_excel(contenido: bytes) -> list[dict]:
    """Lee un .xlsx en modo read_only (bajo consumo de RAM) y devuelve filas dict."""
    wb = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    try:
        ws = wb.active
        filas_iter = ws.iter_rows(values_only=True)
        try:
            primera = next(filas_iter)
        except StopIteration:
            return []

        # Detectar si la fila 1 es título decorativo y buscar cabecera real
        headers_raw = [_normalizar_col(c) for c in primera]
        if "nombres" not in headers_raw and "apellidos" not in headers_raw:
            encontrada = None
            for _ in range(5):
                try:
                    cand = next(filas_iter)
                except StopIteration:
                    break
                cand_norm = [_normalizar_col(c) for c in cand]
                if "nombres" in cand_norm or "apellidos" in cand_norm:
                    encontrada = cand_norm
                    break
            if encontrada is None:
                raise ValueError(
                    "El archivo Excel debe incluir encabezados con 'nombres' y 'apellidos'."
                )
            headers = encontrada
        else:
            headers = headers_raw

        alias = {
            "matricula": "numero_matricula",
            "n_matricula": "numero_matricula",
            "nro_matricula": "numero_matricula",
            "numero": "numero_matricula",
            "codigo": "numero_matricula",
            "apoderado": "apoderado_nombre",
            "telefono": "apoderado_telefono",
            "tel_apoderado": "apoderado_telefono",
            "telefono_apoderado": "apoderado_telefono",
            "comienzo": "fecha_comienzo",
            "inicio": "fecha_comienzo",
            "fecha_inicio": "fecha_comienzo",
            "finalizacion": "fecha_finalizacion",
            "fin": "fecha_finalizacion",
            "fecha_fin": "fecha_finalizacion",
            "docente": "docente_nombre",
            "docente_asignado": "docente_nombre",
            "profesor": "docente_nombre",
            "programa_academico": "programa",
            "acta_recojo": "genera_acta_recojo",
            "acta_de_recojo": "genera_acta_recojo",
        }
        cols = [alias.get(h, h) for h in headers]

        resultados: list[dict] = []
        for idx, row in enumerate(filas_iter, start=2):
            if not row or all(v is None or str(v).strip() == "" for v in row):
                continue
            item: dict = {"_fila": idx}
            for col_name, val in zip(cols, row):
                if col_name:
                    item[col_name] = val
            if str(item.get("numero_matricula") or "").upper().startswith("TOTAL"):
                continue
            if item.get("nombres") or item.get("apellidos"):
                resultados.append(item)
        return resultados
    finally:
        wb.close()


def exportar_grupo_docente(
    docente_nombre: str,
    estudiantes: list[dict],
    asistencias: list[dict],
    examenes: list[dict],
    calificaciones: list[dict],
    periodo: str = "",
) -> bytes:
    """Exporta lista de alumnos, asistencias y notas del grupo a un .xlsx."""
    wb = Workbook()

    # --- Hoja 1: Asistencias de Alumnos ---
    ws1 = wb.active
    ws1.title = "Asistencias"
    ws1.sheet_view.showGridLines = False
    cab1 = _encabezado_hoja(
        ws1,
        f"ASISTENCIA DE ALUMNOS · {docente_nombre.upper()}",
        periodo or "Registro del grupo",
        6,
    )
    _cabecera(ws1, cab1, ["Fecha", "Matrícula", "Estudiante", "Grado", "Hora Escaneo", "Estado"])
    for i, a in enumerate(asistencias):
        r = cab1 + 1 + i
        est = str(a.get("estado") or "").upper()
        valores = [
            _fmt(a.get("fecha"), "fecha"),
            a.get("numero_matricula", ""),
            a.get("estudiante_nombre", ""),
            a.get("estudiante_grado", ""),
            _fmt(a.get("hora_escaneo"), "hora") or "—",
            est,
        ]
        for col, val in enumerate(valores, start=1):
            c = ws1.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(
                horizontal="center" if col in (1, 2, 5, 6) else "left", vertical="center"
            )
            if i % 2 == 1 and col != 6:
                c.fill = _ZEBRA
        c_est = ws1.cell(row=r, column=6)
        if est == "PRESENTE":
            c_est.fill = _PUNTUAL_FILL
            c_est.font = _PUNTUAL_FONT
        elif est == "TARDANZA":
            c_est.fill = _TARDE_FILL
            c_est.font = _TARDE_FONT
        else:
            c_est.fill = _VIG_FILL["CADUCADO"]
            c_est.font = _VIG_FONT["CADUCADO"]
        ws1.row_dimensions[r].height = 20
    for i, w in enumerate((14, 14, 34, 16, 15, 14), start=1):
        ws1.column_dimensions[get_column_letter(i)].width = w
    ws1.freeze_panes = ws1.cell(row=cab1 + 1, column=1)

    # --- Hoja 2: Calificaciones ---
    ws2 = wb.create_sheet("Calificaciones")
    ws2.sheet_view.showGridLines = False
    total_cols = 4 + len(examenes)
    cab2 = _encabezado_hoja(
        ws2,
        f"CALIFICACIONES · {docente_nombre.upper()}",
        periodo or "Notas por evaluación",
        max(total_cols, 4),
    )
    headers_notas = ["Matrícula", "Estudiante", "Grado"] + [
        f"{ex.get('titulo', 'Examen')} ({_fmt(ex.get('fecha_evaluacion'), 'fecha')})"
        for ex in examenes
    ] + ["Promedio"]
    _cabecera(ws2, cab2, headers_notas)

    notas_map: dict[tuple[int, int], float] = {}
    for cal in calificaciones:
        if cal.get("nota") is not None:
            notas_map[(int(cal["estudiante_id"]), int(cal["examen_id"]))] = float(cal["nota"])

    for i, est in enumerate(estudiantes):
        r = cab2 + 1 + i
        eid = int(est["id"])
        notas_fila = []
        row_vals = [est.get("numero_matricula", ""), est.get("nombre_completo", ""), est.get("grado", "")]
        for ex in examenes:
            val = notas_map.get((eid, int(ex["id"])))
            if val is not None:
                notas_fila.append(val)
                row_vals.append(val)
            else:
                row_vals.append("—")
        prom = round(sum(notas_fila) / len(notas_fila), 2) if notas_fila else "—"
        row_vals.append(prom)
        for col, val in enumerate(row_vals, start=1):
            c = ws2.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(
                horizontal="left" if col == 2 else "center", vertical="center"
            )
            if isinstance(val, float):
                c.number_format = "0.00"
            if i % 2 == 1:
                c.fill = _ZEBRA
        ws2.row_dimensions[r].height = 20

    ws2.column_dimensions["A"].width = 14
    ws2.column_dimensions["B"].width = 34
    ws2.column_dimensions["C"].width = 16
    for idx_ex in range(4, 4 + len(examenes) + 1):
        ws2.column_dimensions[get_column_letter(idx_ex)].width = 20
    ws2.freeze_panes = ws2.cell(row=cab2 + 1, column=1)

    # --- Hoja 3: Alumnos del grupo ---
    ws3 = wb.create_sheet("Alumnos")
    ws3.sheet_view.showGridLines = False
    cab3 = _encabezado_hoja(ws3, f"MIS ALUMNOS · {docente_nombre.upper()}", "Listado asignado", 6)
    _cabecera(ws3, cab3, ["Matrícula", "Estudiante", "Grado", "Comienzo", "Finalización", "Vigencia QR"])
    for i, est in enumerate(estudiantes):
        r = cab3 + 1 + i
        vig = str(est.get("estado_vigencia") or "VIGENTE").upper()
        valores = [
            est.get("numero_matricula", ""),
            est.get("nombre_completo", ""),
            est.get("grado", ""),
            _fmt(est.get("fecha_comienzo"), "fecha"),
            _fmt(est.get("fecha_finalizacion"), "fecha"),
            vig,
        ]
        for col, val in enumerate(valores, start=1):
            c = ws3.cell(row=r, column=col, value=val)
            c.border = _BORDE
            c.alignment = Alignment(horizontal="left" if col == 2 else "center", vertical="center")
            if i % 2 == 1 and col != 6:
                c.fill = _ZEBRA
        c_v = ws3.cell(row=r, column=6)
        c_v.fill = _VIG_FILL.get(vig, _ZEBRA)
        c_v.font = _VIG_FONT.get(vig, Font(size=11))
        ws3.row_dimensions[r].height = 20
    for i, w in enumerate((14, 34, 16, 14, 14, 15), start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w
    ws3.freeze_panes = ws3.cell(row=cab3 + 1, column=1)

    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()
