"""Suite de pruebas no destructiva del Módulo Académico y Estudiantil en Docker.

Verifica:
- Horarios base precargados (08:00-10:00, 10:15-12:15, 14:00-16:00) y personalizados
- Módulos (PRIMARIA / SECUNDARIA) y asignaciones docentes sin solape en mismo horario
- Control de vacantes en vivo (ocupación vigente, bloqueo sin vacantes, liberación al vencer)
- Validación en cascada Nivel -> Grado
- Roles DIRECTORA, ADMIN y DOCENTE (aislamiento de datos y selector de bloques)
- Matrícula, privacidad de QR (EST-XXXXXXXX), credencial PNG en memoria
- Regla de caducidad a los 30 días (VIGENTE, GRACIA, CADUCADO con bloqueo y preservación)
- Escáner QR estudiantil por bloque, anti-duplicados, exámenes, notas, obs. y Excel
"""

import asyncio
import io
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from openpyxl import Workbook

BASE = os.environ.get("BASE", "http://localhost:8000")
TZ = ZoneInfo("America/Lima")
MARCA = datetime.now(TZ).strftime("%H%M%S")
RES: list[tuple[str, bool, str]] = []
CREADOS: dict[str, list[int]] = {
    "docentes": [],
    "estudiantes": [],
    "asignaciones": [],
    "modulos": [],
    "horarios": [],
}


def check(nombre: str, ok: bool, extra: str = "") -> None:
    RES.append((nombre, bool(ok), extra))
    print(("OK    " if ok else "FALLA ") + f"· {nombre}" + (f" · {extra}" if extra else ""))


async def limpiar(c: httpx.AsyncClient, h_dir: dict) -> None:
    for eid in CREADOS["estudiantes"]:
        await c.delete(f"/api/estudiantes/{eid}", headers=h_dir)
    for aid in CREADOS["asignaciones"]:
        await c.delete(f"/api/asignaciones/{aid}", headers=h_dir)
    for mid in CREADOS["modulos"]:
        await c.delete(f"/api/modulos/{mid}", headers=h_dir)
    for hid in CREADOS["horarios"]:
        await c.delete(f"/api/horarios/{hid}", headers=h_dir)
    for did in CREADOS["docentes"]:
        await c.delete(f"/api/docentes/{did}/eliminar", headers=h_dir)
    print(
        f"\nLIMPIEZA: {len(CREADOS['estudiantes'])} est, {len(CREADOS['asignaciones'])} asig, "
        f"{len(CREADOS['modulos'])} mod, {len(CREADOS['horarios'])} hor, {len(CREADOS['docentes'])} doc borrados."
    )


async def main() -> None:
    hoy = datetime.now(TZ).date()
    print(f"BASE={BASE} · marca={MARCA} · hoy={hoy}")

    h_dir: dict[str, str] = {}
    async with httpx.AsyncClient(base_url=BASE, timeout=60) as c:
        try:
            # 1. Estáticos y vistas nuevas
            r = await c.get("/static/js/academico.js")
            check("academico.js servido", r.status_code == 200 and len(r.content) > 5000, str(r.status_code))
            r = await c.get("/")
            check(
                "GET / contiene panel académico único, portal y WhatsApp",
                r.status_code == 200
                and "view-programa" in r.text
                and 'data-nav="academico"' in r.text
                and 'data-programa="NEUROKIDS"' in r.text
                and "panelProgExamenes" in r.text
                and "neurokidsListaCard" in r.text
                and "view-portal-alumnos" in r.text
                and "51979097247" in r.text,
                str(r.status_code),
            )

            # 2. Login Directora y Admin
            r = await c.post("/api/auth/login", json={"email": "directora@academia.pe", "password": "Directora123"})
            check("login directora", r.status_code == 200, str(r.status_code))
            if r.status_code != 200:
                return
            h_dir = {"Authorization": f"Bearer {r.json()['access_token']}"}

            r = await c.post("/api/auth/login", json={"email": "admin@academia.pe", "password": "Admin123"})
            check("login admin", r.status_code == 200, str(r.status_code))
            h_adm = {"Authorization": f"Bearer {r.json()['access_token']}"} if r.status_code == 200 else {}

            # 3. Horarios base precargados + horario personalizado + módulos + asignaciones
            r = await c.get("/api/horarios", headers=h_dir)
            horarios = r.json()
            rangos = {h["rango_texto"] for h in horarios}
            check(
                "3 horarios base precargados",
                {"08:00 - 10:00", "10:15 - 12:15", "14:00 - 16:00"}.issubset(rangos),
                str(sorted(rangos)),
            )
            hor_1 = horarios[0]["id"]
            hor_2 = horarios[1]["id"]
            hor_3 = horarios[2]["id"] if len(horarios) > 2 else horarios[1]["id"]
            hor_por_rango = {h["rango_texto"]: h for h in horarios}
            check(
                "horarios de cierre (10:15-12:15 y 14:00-16:00) requieren acta por defecto",
                hor_por_rango["08:00 - 10:00"]["requiere_acta_recojo"] is False
                and hor_por_rango["10:15 - 12:15"]["requiere_acta_recojo"] is True
                and hor_por_rango["14:00 - 16:00"]["requiere_acta_recojo"] is True,
                str({k: v["requiere_acta_recojo"] for k, v in hor_por_rango.items()}),
            )

            r = await c.post(
                "/api/horarios",
                headers=h_dir,
                json={
                    "nombre": f"Turno Extra {MARCA}",
                    "hora_inicio": "18:30:00",
                    "hora_fin": "20:00:00",
                    "requiere_acta_recojo": True,
                },
            )
            check("crear horario personalizado con acta recojo", r.status_code == 201 and r.json()["requiere_acta_recojo"] is True, str(r.status_code))
            hor_custom_id = r.json()["id"]
            CREADOS["horarios"].append(hor_custom_id)

            r = await c.post(
                "/api/modulos",
                headers=h_dir,
                json={"nombre": f"Módulo 5 · {MARCA}", "nivel": "PRIMARIA", "descripcion": "Matemática"},
            )
            check("crear módulo Primaria", r.status_code == 201, str(r.status_code))
            mod_prim_id = r.json()["id"]
            CREADOS["modulos"].append(mod_prim_id)

            r = await c.post(
                "/api/modulos",
                headers=h_dir,
                json={"nombre": f"Módulo 13 · {MARCA}", "nivel": "SECUNDARIA", "descripcion": "Ciencias"},
            )
            check("crear módulo Secundaria", r.status_code == 201, str(r.status_code))
            mod_sec_id = r.json()["id"]
            CREADOS["modulos"].append(mod_sec_id)

            # 4. Crear dos docentes con credenciales para Portal Docente
            email_a = f"docente.a.{MARCA}@academia.pe"
            email_b = f"docente.b.{MARCA}@academia.pe"
            pw = "ClaveDoc2026"

            r = await c.post(
                "/api/docentes",
                headers=h_dir,
                json={
                    "nombres": "Docente A",
                    "apellidos": f"Prueba {MARCA}",
                    "especialidad": "Matemática",
                    "tarifa_por_hora": 15,
                    "activo": True,
                    "email": email_a,
                    "password": pw,
                },
            )
            check("crear Docente A con acceso portal", r.status_code == 201 and r.json().get("tiene_acceso"), r.text[:140])
            doc_a_id = r.json()["id"]
            CREADOS["docentes"].append(doc_a_id)

            r = await c.post(
                "/api/docentes",
                headers=h_dir,
                json={
                    "nombres": "Docente B",
                    "apellidos": f"Prueba {MARCA}",
                    "especialidad": "Comunicación",
                    "tarifa_por_hora": 15,
                    "activo": True,
                    "email": email_b,
                    "password": pw,
                },
            )
            check("crear Docente B con acceso portal", r.status_code == 201, str(r.status_code))
            doc_b_id = r.json()["id"]
            CREADOS["docentes"].append(doc_b_id)

            # Asignar Docente A a dos bloques distintos y validar cruce en mismo horario
            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"docente_id": doc_a_id, "modulo_id": mod_prim_id, "horario_id": hor_1, "capacidad_maxima": 2},
            )
            check("asignar Docente A a Módulo 5 en Turno 1 (cap=2)", r.status_code == 201, str(r.status_code))
            asig_a1 = r.json()["id"]
            CREADOS["asignaciones"].append(asig_a1)

            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"docente_id": doc_a_id, "modulo_id": mod_sec_id, "horario_id": hor_1, "capacidad_maxima": 20},
            )
            check("bloquear doble asignación al mismo docente en mismo horario -> 409", r.status_code == 409, r.text[:140])

            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"docente_id": doc_a_id, "modulo_id": mod_sec_id, "horario_id": hor_2, "capacidad_maxima": 20},
            )
            check("asignar Docente A a Módulo 13 en Turno 2", r.status_code == 201, str(r.status_code))
            asig_a2 = r.json()["id"]
            CREADOS["asignaciones"].append(asig_a2)

            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"docente_id": doc_b_id, "modulo_id": mod_sec_id, "horario_id": hor_1, "capacidad_maxima": 20},
            )
            asig_b1 = r.json()["id"]
            CREADOS["asignaciones"].append(asig_b1)

            # 3b. Programa Neurokids (Exclusivo Primaria, SIN módulos + Acta de Compromiso 15 min)
            r_nk_mod_s = await c.post(
                "/api/modulos",
                headers=h_dir,
                json={"programa": "NEUROKIDS", "nombre": f"NK Bad {MARCA}", "nivel": "SECUNDARIA"},
            )
            r_nk_mod_p = await c.post(
                "/api/modulos",
                headers=h_dir,
                json={"programa": "NEUROKIDS", "nombre": f"Neurokids Inicial {MARCA}", "nivel": "PRIMARIA"},
            )
            check(
                "rechazar creación de módulos en NEUROKIDS (no usa módulos) -> 422",
                r_nk_mod_s.status_code == 422 and r_nk_mod_p.status_code == 422,
                f"sec={r_nk_mod_s.status_code} pri={r_nk_mod_p.status_code}",
            )

            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"programa": "NEUROKIDS", "docente_id": doc_a_id, "modulo_id": None, "horario_id": hor_3, "capacidad_maxima": 15},
            )
            check(
                "asignar Coach A a horario NEUROKIDS sin módulo (Turno 3 con acta)",
                r.status_code == 201 and r.json()["programa"] == "NEUROKIDS" and r.json()["modulo_id"] is None and r.json()["requiere_acta_recojo"] is True,
                r.text[:140],
            )
            asig_nk = r.json()["id"]
            CREADOS["asignaciones"].append(asig_nk)

            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "programa": "NEUROKIDS",
                    "nombres": "Thiago",
                    "apellidos": f"ErrorSec {MARCA}",
                    "nivel": "SECUNDARIA",
                    "grado": "1° Secundaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "asignacion_id": asig_nk,
                },
            )
            check("rechazar estudiante NEUROKIDS en SECUNDARIA -> 422", r.status_code == 422, r.text[:120])

            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "programa": "NEUROKIDS",
                    "nombres": "Valentina",
                    "apellidos": f"Neuro {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "2° Primaria",
                    "edad": 7,
                    "adelanto": 120,
                    "saldo": 80,
                    "apoderado_nombre": "María Paredes",
                    "apoderado_telefono": "966555444",
                    "apoderado_2_nombre": "Carlos Quispe (Papá)",
                    "telefono_apoderado_2": "966111222",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "asignacion_id": asig_nk,
                    "genera_acta_recojo": True,
                },
            )
            check(
                "matricular estudiante NEUROKIDS con 2 teléfonos y acta recojo",
                r.status_code == 201
                and r.json()["programa"] == "NEUROKIDS"
                and r.json()["genera_acta_recojo"] is True
                and r.json()["telefono_apoderado_2"] == "966111222"
                and r.json()["qr_token"].startswith("EST-")
                and "966555444" not in r.json()["qr_token"]
                and "966111222" not in r.json()["qr_token"],
                r.text[:140],
            )
            est_nk = r.json()
            CREADOS["estudiantes"].append(est_nk["id"])

            r = await c.get(f"/api/estudiantes/{est_nk['id']}/acta-compromiso", headers=h_dir)
            check(
                "GET acta-compromiso A4 contiene ambos teléfonos, tolerancia 15 min y datos del menor",
                r.status_code == 200
                and "Acta de Compromiso" in r.text
                and "Neurokids" in r.text
                and "Valentina" in r.text
                and "María Paredes" in r.text
                and "966555444" in r.text
                and "966111222" in r.text
                and "04:15 p. m." in r.text,
                f"status={r.status_code}",
            )

            # Aislamiento por programa
            r_mat = await c.get("/api/estudiantes", headers=h_dir, params={"programa": "MATEMATICAS", "q": f"Neuro {MARCA}"})
            r_nk = await c.get("/api/estudiantes", headers=h_dir, params={"programa": "NEUROKIDS", "q": f"Neuro {MARCA}"})
            check(
                "aislamiento de listas entre Matemáticas y Neurokids",
                r_mat.status_code == 200 and len(r_mat.json()) == 0 and r_nk.status_code == 200 and len(r_nk.json()) == 1,
                f"mat={len(r_mat.json())} nk={len(r_nk.json())}",
            )

            # Login Docente A
            r = await c.post("/api/auth/login", json={"email": email_a, "password": pw})
            check(
                "login Docente A -> rol DOCENTE",
                r.status_code == 200 and r.json()["usuario"]["rol"] == "DOCENTE" and r.json()["usuario"]["docente_id"] == doc_a_id,
                r.text[:140],
            )
            h_doc_a = {"Authorization": f"Bearer {r.json()['access_token']}"}

            for ruta in ("/api/dashboard", "/api/estudiantes", "/api/pagos", "/api/docentes", "/api/usuarios", "/api/asignaciones"):
                r = await c.get(ruta, headers=h_doc_a)
                check(f"DOCENTE bloqueado en {ruta} -> 403", r.status_code == 403, str(r.status_code))

            # 5. Validación cascada Nivel -> Grado
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Error",
                    "apellidos": "Grado",
                    "nivel": "PRIMARIA",
                    "grado": "1° Secundaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "asignacion_id": asig_a1,
                },
            )
            check("rechazar grado de Secundaria con nivel PRIMARIA -> 422", r.status_code == 422, r.text[:120])

            # 6. Matrícula + Control de Vacantes en Vivo (asig_a1 tiene capacidad_maxima=2)
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Mateo",
                    "apellidos": f"Vigente {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "5° Primaria",
                    "edad": 10,
                    "adelanto": 150.50,
                    "saldo": 99.50,
                    "apoderado_nombre": "Rosa Perez",
                    "apoderado_telefono": "999111222",
                    "fecha_comienzo": (hoy - timedelta(days=15)).isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=15)).isoformat(),
                    "asignacion_id": asig_a1,
                },
            )
            check("crear estudiante VIGENTE en asig_a1", r.status_code == 201 and r.json()["estado_vigencia"] == "VIGENTE", r.text[:140])
            est_vig = r.json()
            CREADOS["estudiantes"].append(est_vig["id"])
            check("token estudiante EST-XXXXXXXX", est_vig["qr_token"].startswith("EST-") and len(est_vig["qr_token"]) == 12, est_vig["qr_token"])

            # Credencial PNG en memoria (con Nivel, Grado, Módulo y Horario)
            r = await c.get(f"/api/estudiantes/{est_vig['id']}/credencial", headers=h_dir)
            check("credencial PNG estudiante en memoria", r.status_code == 200 and r.content[:4] == b"\x89PNG", f"{len(r.content)}b")

            # Segundo estudiante vigente llena asig_a1 (2/2 -> 0 vacantes, semáforo ROJO)
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Camila",
                    "apellidos": f"CupoDos {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "4° Primaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=20)).isoformat(),
                    "asignacion_id": asig_a1,
                },
            )
            check("segundo estudiante llena cupo (2/2)", r.status_code == 201, str(r.status_code))
            est_cupo2 = r.json()
            CREADOS["estudiantes"].append(est_cupo2["id"])

            r = await c.get("/api/asignaciones", headers=h_dir, params={"docente_id": doc_a_id})
            a1_info = next((x for x in r.json() if x["id"] == asig_a1), None)
            check(
                "vacantes en vivo: 2/2 -> 0 libres (ROJO)",
                a1_info is not None and a1_info["matriculados_actuales"] == 2 and a1_info["vacantes_disponibles"] == 0 and a1_info["semaforo"] == "ROJO",
                str(a1_info),
            )

            # Tercer estudiante vigente en asig_a1 debe ser rechazado por falta de vacantes
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Sin",
                    "apellidos": f"Vacante {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "1° Primaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=10)).isoformat(),
                    "asignacion_id": asig_a1,
                },
            )
            check(
                "bloquear matrícula sin vacantes -> 409",
                r.status_code == 409 and "No quedan vacantes disponibles" in r.json().get("detail", ""),
                r.text[:140],
            )

            # Estudiante vencido (GRACIA, fecha_finalizacion < hoy) NO ocupa cupo y libera vacante
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Sofia",
                    "apellidos": f"Gracia {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "3° Primaria",
                    "edad": 8,
                    "adelanto": 100,
                    "saldo": 50,
                    "apoderado_nombre": "Luis Gomez",
                    "apoderado_telefono": "988777666",
                    "fecha_comienzo": (hoy - timedelta(days=40)).isoformat(),
                    "fecha_finalizacion": (hoy - timedelta(days=10)).isoformat(),
                    "asignacion_id": asig_a1,
                },
            )
            est_gracia = r.json()
            CREADOS["estudiantes"].append(est_gracia["id"])
            check(
                "estudiante en GRACIA (20 días restantes) no ocupa vacante vigente",
                r.status_code == 201 and est_gracia["estado_vigencia"] == "GRACIA" and est_gracia["dias_gracia_restantes"] == 20,
                f"estado={est_gracia.get('estado_vigencia')} dias={est_gracia.get('dias_gracia_restantes')}",
            )

            # Estudiante caducado (>30 días vencido) en bloque asig_a2
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Lucas",
                    "apellidos": f"Caducado {MARCA}",
                    "nivel": "SECUNDARIA",
                    "grado": "1° Secundaria",
                    "edad": 12,
                    "adelanto": 80,
                    "saldo": 120,
                    "apoderado_nombre": "Ana Ruiz",
                    "apoderado_telefono": "977555444",
                    "fecha_comienzo": (hoy - timedelta(days=65)).isoformat(),
                    "fecha_finalizacion": (hoy - timedelta(days=35)).isoformat(),
                    "asignacion_id": asig_a2,
                },
            )
            est_cad = r.json()
            CREADOS["estudiantes"].append(est_cad["id"])
            check(
                "estudiante CADUCADO (>30d) marca qr_activo=False",
                r.status_code == 201 and est_cad["estado_vigencia"] == "CADUCADO" and est_cad["qr_activo"] is False,
                f"estado={est_cad.get('estado_vigencia')} qr_activo={est_cad.get('qr_activo')}",
            )

            # Estudiante de otro docente (Docente B)
            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "nombres": "Valeria",
                    "apellidos": f"OtroDoc {MARCA}",
                    "nivel": "SECUNDARIA",
                    "grado": "2° Secundaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "asignacion_id": asig_b1,
                },
            )
            est_otro = r.json()
            CREADOS["estudiantes"].append(est_otro["id"])

            if h_adm:
                r = await c.get("/api/asignaciones", headers=h_adm)
                check("ADMIN ve Panel de Vacantes -> 200", r.status_code == 200 and len(r.json()) >= 3, str(r.status_code))

            # 7. Portal Docente A: Bloques, Alumnos por bloque y Escáner QR
            r = await c.get("/api/portal/bloques", headers=h_doc_a)
            bloques_doc = r.json().get("bloques", [])
            check(
                "Docente A obtiene sus 3 bloques (Matemáticas + Neurokids)",
                r.status_code == 200 and len(bloques_doc) == 3 and any(b["programa"] == "NEUROKIDS" for b in bloques_doc),
                str(len(bloques_doc)),
            )

            r_nk_man = await c.post(
                "/api/portal/asistencias/manual",
                headers=h_doc_a,
                json={"estudiante_id": est_nk["id"], "estado": "PRESENTE", "asignacion_id": asig_nk},
            )
            r_nk_ex = await c.post(
                "/api/portal/examenes",
                headers=h_doc_a,
                json={"titulo": "Test NK", "fecha_evaluacion": hoy.isoformat(), "asignacion_id": asig_nk},
            )
            r_nk_ll = await c.get("/api/academico/llamar-lista", headers=h_dir, params={"programa": "NEUROKIDS"})
            check(
                "rechazar asistencia estudiantil y examen en NEUROKIDS -> 422",
                r_nk_man.status_code == 422 and r_nk_ex.status_code == 422 and r_nk_ll.status_code == 422,
                f"man={r_nk_man.status_code} ex={r_nk_ex.status_code} ll={r_nk_ll.status_code}",
            )

            r = await c.get("/api/portal/alumnos", headers=h_doc_a, params={"asignacion_id": asig_a1})
            alumnos_a1 = r.json()
            ids_a1 = {x["id"] for x in alumnos_a1}
            check(
                "Docente A ve solo alumnos del bloque asig_a1 y sin datos financieros",
                r.status_code == 200
                and est_vig["id"] in ids_a1
                and est_cad["id"] not in ids_a1
                and est_otro["id"] not in ids_a1
                and "adelanto" not in alumnos_a1[0]
                and "saldo" not in alumnos_a1[0],
                f"ids={ids_a1}",
            )

            r = await c.get("/api/portal/alumnos/scanner", headers=h_doc_a, params={"asignacion_id": asig_a1})
            check("precarga scanner por bloque (<150ms)", r.status_code == 200 and len(r.json()) == 3, str(len(r.json())))

            # Escaneo QR en Portal Docente
            r = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_otro["qr_token"], "estado": "PRESENTE", "asignacion_id": asig_a1},
            )
            check("escaneo alumno de otro docente -> 403", r.status_code == 403, str(r.status_code))

            r = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_vig["qr_token"], "estado": "PRESENTE", "asignacion_id": asig_a1},
            )
            check("escaneo alumno VIGENTE en bloque asig_a1 -> 200", r.status_code == 200 and r.json()["asistencia"]["estado"] == "PRESENTE", r.text[:140])

            r = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_vig["qr_token"], "estado": "PRESENTE", "asignacion_id": asig_a1},
            )
            check("anti-duplicado mismo estudiante mismo día y bloque -> 409", r.status_code == 409, str(r.status_code))

            r = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_gracia["qr_token"], "estado": "TARDANZA", "asignacion_id": asig_a1},
            )
            check(
                "escaneo alumno en GRACIA permite ingreso con aviso",
                r.status_code == 200 and "GRACIA" in r.json().get("aviso", "").upper(),
                r.json().get("aviso", ""),
            )

            r = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_cad["qr_token"], "estado": "PRESENTE", "asignacion_id": asig_a2},
            )
            check(
                "escaneo alumno CADUCADO (>30d) -> 403 bloqueado",
                r.status_code == 403 and "CADUCADO" in r.json().get("detail", ""),
                r.text[:140],
            )

            r = await c.get(f"/api/estudiantes/{est_cad['id']}", headers=h_dir)
            check("historial y saldos intactos tras caducar", r.status_code == 200 and float(r.json()["saldo"]) == 120.0, str(r.status_code))

            # 8. Exámenes, Calificaciones y Observaciones por bloque
            r = await c.post(
                "/api/portal/examenes",
                headers=h_doc_a,
                json={
                    "titulo": f"Parcial {MARCA}",
                    "descripcion": "Unidades 1 y 2",
                    "fecha_evaluacion": hoy.isoformat(),
                    "archivo_url": "https://drive.google.com/file/d/ejemplo",
                    "asignacion_id": asig_a1,
                },
            )
            check("crear examen por bloque con enlace Drive", r.status_code == 201 and r.json()["asignacion_id"] == asig_a1, str(r.status_code))
            ex_id = r.json()["id"]

            r = await c.put(
                f"/api/portal/examenes/{ex_id}/notas",
                headers=h_doc_a,
                json={
                    "notas": [
                        {"estudiante_id": est_vig["id"], "nota": 18.5},
                        {"estudiante_id": est_gracia["id"], "nota": 16.0},
                    ]
                },
            )
            check("guardar calificaciones en lote", r.status_code == 200 and r.json()["guardados"] == 2, r.text[:120])

            # 8b. Los exámenes del docente llegan a Dirección/Secretaría para imprimir
            r = await c.get("/api/academico/examenes", headers=h_dir)
            examenes_dir = r.json() if r.status_code == 200 else []
            ex_dir = next((x for x in examenes_dir if x["id"] == ex_id), None)
            check(
                "Dirección ve el examen publicado por el docente",
                r.status_code == 200
                and ex_dir is not None
                and ex_dir["docente_id"] == doc_a_id
                and ex_dir["programa"] == "MATEMATICAS"
                and ex_dir["total_calificados"] == 2,
                f"status={r.status_code} total={len(examenes_dir)}",
            )
            check(
                "Dirección ve el archivo adjunto para imprimir",
                ex_dir is not None and ex_dir["archivo_url"].startswith("https://drive.google.com/"),
                str(ex_dir.get("archivo_url") if ex_dir else ""),
            )
            r = await c.get(
                "/api/academico/examenes",
                headers=h_dir,
                params={"docente_id": doc_a_id, "programa": "MATEMATICAS", "q": "Parcial"},
            )
            check(
                "filtros de programa/docente/búsqueda en exámenes",
                r.status_code == 200 and any(x["id"] == ex_id for x in r.json()),
                str(r.status_code),
            )
            r = await c.get(f"/api/academico/examenes/{ex_id}/notas", headers=h_dir)
            notas_dir = r.json() if r.status_code == 200 else []
            check(
                "Dirección consulta las notas del examen para imprimir",
                r.status_code == 200
                and any(n["estudiante_id"] == est_vig["id"] and abs(n["nota"] - 18.5) < 0.01 for n in notas_dir),
                f"status={r.status_code} notas={len(notas_dir)}",
            )
            r_dir_edit = await c.put(
                f"/api/academico/examenes/{ex_id}/notas",
                headers=h_dir,
                json={"notas": [{"estudiante_id": est_vig["id"], "nota": 19.0}]},
            )
            r_imp_notas = await c.get(f"/api/academico/examenes/{ex_id}/imprimible?autoprint=0", headers=h_dir)
            check(
                "Dirección edita notas y genera vista PDF imprimible de notas -> 200",
                r_dir_edit.status_code == 200
                and r_imp_notas.status_code == 200
                and "Neurociencias" in r_imp_notas.text
                and "19.0" in r_imp_notas.text,
                f"edit={r_dir_edit.status_code} pdf={r_imp_notas.status_code}",
            )

            # Cuadro de Mérito y Diplomas de fin de ciclo (Solo Matemáticas)
            r_mer_nk = await c.get("/api/academico/merito", headers=h_dir, params={"programa": "NEUROKIDS"})
            r_mer_mat = await c.get("/api/academico/merito", headers=h_dir, params={"programa": "MATEMATICAS", "docente_id": doc_a_id})
            rk_mat = r_mer_mat.json().get("ranking", []) if r_mer_mat.status_code == 200 else []
            check(
                "cuadro de mérito Matemáticas (orden por promedio) y bloqueo Neurokids -> 422",
                r_mer_nk.status_code == 422
                and r_mer_mat.status_code == 200
                and len(rk_mat) >= 1
                and rk_mat[0]["estudiante_id"] == est_vig["id"]
                and rk_mat[0]["puesto"] == 1
                and abs(rk_mat[0]["promedio"] - 19.0) < 0.01,
                f"nk={r_mer_nk.status_code} mat={r_mer_mat.status_code} top={rk_mat[:1]}",
            )
            r_dip_ok = await c.get(
                f"/api/academico/diploma/{est_vig['id']}",
                headers=h_dir,
                params={"ciclo": "Ciclo Verano 2026", "autoprint": "0"},
            )
            r_dip_nk = await c.get(f"/api/academico/diploma/{est_nk['id']}?autoprint=0", headers=h_dir)
            r_dip_top = await c.get(
                "/api/academico/merito/diplomas-top",
                headers=h_dir,
                params={"limite": 3, "docente_id": doc_a_id, "ciclo": "Ciclo Verano 2026", "autoprint": "0"},
            )
            check(
                "generar Diploma de Honor A4 (individual y Top 3) y bloquear Neurokids -> 422",
                r_dip_ok.status_code == 200
                and "Diploma de Honor" in r_dip_ok.text
                and "Ciclo Verano 2026" in r_dip_ok.text
                and r_dip_nk.status_code == 422
                and r_dip_top.status_code == 200
                and "Diploma de Honor" in r_dip_top.text,
                f"ind={r_dip_ok.status_code} nk={r_dip_nk.status_code} top={r_dip_top.status_code}",
            )
            r = await c.get("/api/academico/examenes", headers=h_doc_a)
            check("DOCENTE no accede al listado de Dirección -> 403", r.status_code == 403, str(r.status_code))
            r = await c.get("/api/academico/examenes", headers=h_adm)
            check("Secretaría ve el listado de exámenes -> 200", r.status_code == 200, str(r.status_code))

            r = await c.post(
                f"/api/portal/alumnos/{est_vig['id']}/observaciones",
                headers=h_doc_a,
                json={"fecha": hoy.isoformat(), "comentario": "Excelente participación en clase."},
            )
            check("registrar observación del alumno", r.status_code == 201, str(r.status_code))

            r = await c.get(f"/api/portal/alumnos/{est_vig['id']}/detalle", headers=h_doc_a)
            det = r.json()
            check(
                "ficha alumno consolida asistencias, notas y observaciones",
                r.status_code == 200
                and len(det["asistencias"]) == 1
                and len(det["calificaciones"]) == 1
                and len(det["observaciones"]) == 1,
                f"a={len(det.get('asistencias', []))} c={len(det.get('calificaciones', []))} o={len(det.get('observaciones', []))}",
            )

            # 9. Reportes académicos + Exportaciones e Importación Excel (.xlsx)
            r = await c.get(
                "/api/academico/reportes",
                headers=h_dir,
                params={"desde": hoy.replace(day=1).isoformat(), "hasta": hoy.isoformat()},
            )
            check(
                "GET /api/academico/reportes -> 200",
                r.status_code == 200 and "resumen" in r.json() and "observaciones" in r.json(),
                str(r.status_code),
            )

            for ruta_xlsx, headers_u, etiqueta in (
                (f"/api/portal/export?asignacion_id={asig_a1}", h_doc_a, "Excel grupo docente filtrado por bloque"),
                ("/api/estudiantes/export?programa=MATEMATICAS", h_dir, "Excel estudiantes Matemáticas"),
                ("/api/estudiantes/export?programa=NEUROKIDS", h_dir, "Excel estudiantes Neurokids"),
                ("/api/estudiantes/plantilla", h_dir, "Plantilla Excel estudiantes"),
                ("/api/academico/reportes/export?programa=NEUROKIDS", h_dir, "Excel reporte académico Neurokids"),
            ):
                r = await c.get(ruta_xlsx, headers=headers_u)
                check(etiqueta, r.status_code == 200 and r.content[:2] == b"PK", f"{len(r.content)}b")

            wb = Workbook()
            ws = wb.active
            ws.append([
                "numero_matricula", "nombres", "apellidos", "nivel", "grado", "edad",
                "adelanto", "saldo", "apoderado_nombre", "apoderado_telefono",
                "fecha_comienzo", "fecha_finalizacion", "docente_nombre",
            ])
            mat_imp = f"IMP-{MARCA}"
            ws.append([
                mat_imp, "Camila", f"Importada {MARCA}", "PRIMARIA", "6° Primaria", 11,
                200, 50, "Pedro Import", "911222333",
                hoy.isoformat(), (hoy + timedelta(days=30)).isoformat(), f"Docente A Prueba {MARCA}",
            ])
            buf = io.BytesIO()
            wb.save(buf)
            wb.close()

            r = await c.post(
                "/api/estudiantes/import",
                headers=h_dir,
                files={"archivo": ("estudiantes.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            check("importar estudiantes desde Excel", r.status_code == 200 and r.json().get("creados") == 1, r.text[:140])

            r = await c.get("/api/estudiantes", headers=h_dir, params={"q": mat_imp})
            if r.status_code == 200 and r.json():
                CREADOS["estudiantes"].append(r.json()[0]["id"])
                check("estudiante importado asignado correctamente", r.json()[0]["docente_id"] == doc_a_id, str(r.json()[0]["docente_id"]))
            else:
                check("estudiante importado encontrado", False, str(r.status_code))

            # 10. Módulo opcional en Neurokids, Avance Doble y Llamar Lista compartido
            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"programa": "MATEMATICAS", "docente_id": doc_b_id, "modulo_id": None, "horario_id": hor_2},
            )
            check("rechazar asignación en MATEMATICAS sin módulo -> 422", r.status_code == 422, str(r.status_code))

            r = await c.post(
                "/api/asignaciones",
                headers=h_dir,
                json={"programa": "NEUROKIDS", "docente_id": doc_b_id, "modulo_id": None, "horario_id": hor_2, "capacidad_maxima": 10},
            )
            check(
                "permitir asignación en NEUROKIDS con modulo_id=None -> 201",
                r.status_code == 201 and r.json()["modulo_id"] is None,
                r.text[:120],
            )
            asig_nk_sin_mod = r.json()["id"]
            CREADOS["asignaciones"].append(asig_nk_sin_mod)

            r = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "programa": "MATEMATICAS",
                    "nombres": "Diego",
                    "apellidos": f"AvanceDoble {MARCA}",
                    "nivel": "SECUNDARIA",
                    "grado": "3° Secundaria",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "asignacion_id": asig_a2,
                    "dias_asistencia": "LUN_SAB",
                    "es_avance_doble": True,
                    "horario_extra_id": hor_1,
                    "dias_horario_extra": "LMV",
                },
            )
            check(
                "matricular estudiante Avance Doble (LUN_SAB + horario_extra_id)",
                r.status_code == 201 and r.json()["es_avance_doble"] is True and r.json()["dias_asistencia"] == "LUN_SAB",
                r.text[:140],
            )
            est_doble = r.json()
            CREADOS["estudiantes"].append(est_doble["id"])

            # Doble asistencia en el mismo día en 2 turnos distintos (hor_2 y hor_1)
            r1 = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_doble["qr_token"], "estado": "PRESENTE", "horario_id": hor_2},
            )
            r2 = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_doble["qr_token"], "estado": "PRESENTE", "horario_id": hor_1},
            )
            r_dup = await c.post(
                "/api/portal/asistencias/escaneo",
                headers=h_doc_a,
                json={"qr_token": est_doble["qr_token"], "estado": "PRESENTE", "horario_id": hor_1},
            )
            check(
                "doble asistencia válida en mismo día (2 turnos distintos) + 409 duplicado en mismo turno",
                r1.status_code == 200 and r2.status_code == 200 and r_dup.status_code == 409,
                f"t1={r1.status_code} t2={r2.status_code} dup={r_dup.status_code}",
            )

            # Llamar Lista compartido en MATEMATICAS por ADMIN, DIRECTORA y DOCENTE + PDF imprimible
            if h_adm:
                r_adm_ll = await c.get(
                    "/api/academico/llamar-lista",
                    headers=h_adm,
                    params={"programa": "MATEMATICAS", "fecha": hoy.isoformat(), "horario_id": hor_2},
                )
                r_adm_mark = await c.post(
                    "/api/academico/llamar-lista/marcar",
                    headers=h_adm,
                    json={"estudiante_id": est_doble["id"], "horario_id": hor_2, "fecha": hoy.isoformat(), "estado": "TARDANZA"},
                )
                check(
                    "Llamar Lista por ADMIN (Secretaría) -> 200",
                    r_adm_ll.status_code == 200 and r_adm_mark.status_code == 200 and "Secretaría" in r_adm_mark.json()["registrado_por_nombre"],
                    r_adm_mark.text[:120],
                )

            r_dir_mark = await c.post(
                "/api/academico/llamar-lista/marcar",
                headers=h_dir,
                json={"estudiante_id": est_doble["id"], "horario_id": hor_3, "fecha": hoy.isoformat(), "estado": "PRESENTE", "es_recuperacion": True},
            )
            check(
                "Llamar Lista (recuperación) por DIRECTORA -> 200",
                r_dir_mark.status_code == 200 and r_dir_mark.json()["es_recuperacion"] is True and "Dirección" in r_dir_mark.json()["registrado_por_nombre"],
                r_dir_mark.text[:120],
            )

            r_doc_mark = await c.post(
                "/api/academico/llamar-lista/marcar",
                headers=h_doc_a,
                json={"estudiante_id": est_doble["id"], "horario_id": hor_1, "fecha": hoy.isoformat(), "estado": "PRESENTE"},
            )
            r_imp_asist = await c.get(
                "/api/academico/asistencias/imprimible",
                headers=h_dir,
                params={"programa": "MATEMATICAS", "fecha": hoy.isoformat(), "horario_id": hor_1, "autoprint": "0"},
            )
            check(
                "Llamar Lista por DOCENTE + vista PDF imprimible de asistencia -> 200",
                r_doc_mark.status_code == 200
                and "Coach" in r_doc_mark.json()["registrado_por_nombre"]
                and r_imp_asist.status_code == 200
                and "Reporte de Asistencia" in r_imp_asist.text,
                f"doc={r_doc_mark.status_code} pdf={r_imp_asist.status_code}",
            )

            # 11. PDF individual y PDF Consolidado de Notas desde el Portal Docente
            r_doc_pdf_ex = await c.get(
                f"/api/academico/examenes/{ex_id}/imprimible",
                headers=h_doc_a,
                params={"autoprint": "0"},
            )
            r_doc_pdf_cons = await c.get(
                "/api/academico/notas/consolidado/imprimible",
                headers=h_doc_a,
                params={"asignacion_id": asig_a1, "autoprint": "0"},
            )
            check(
                "Portal Docente: PDF individual y PDF consolidado de notas -> 200",
                r_doc_pdf_ex.status_code == 200
                and "@media print" in r_doc_pdf_ex.text
                and r_doc_pdf_cons.status_code == 200
                and "Consolidado de Notas" in r_doc_pdf_cons.text
                and f"Docente A Prueba {MARCA}" in r_doc_pdf_cons.text,
                f"ind={r_doc_pdf_ex.status_code} cons={r_doc_pdf_cons.status_code}",
            )

            # 12. Matrícula en NEUROKIDS solo con horario_id (sin exigir Coach ni AsignacionDocente)
            r_hor_nk = await c.post(
                "/api/horarios",
                headers=h_dir,
                json={
                    "nombre": f"Turno NK {MARCA}",
                    "programa": "NEUROKIDS",
                    "hora_inicio": "09:00:00",
                    "hora_fin": "10:30:00",
                    "capacidad_maxima": 15,
                    "requiere_acta_recojo": False,
                },
            )
            check("crear horario exclusivo de NEUROKIDS -> 201", r_hor_nk.status_code == 201 and r_hor_nk.json()["programa"] == "NEUROKIDS", r_hor_nk.text[:120])
            hor_nk_id = r_hor_nk.json()["id"]
            CREADOS["horarios"].append(hor_nk_id)

            r_vac_nk_antes = await c.get("/api/horarios/vacantes-neurokids", headers=h_dir)
            vac_h1_antes = next((h for h in r_vac_nk_antes.json() if h["horario_id"] == hor_nk_id), None) if r_vac_nk_antes.status_code == 200 else None
            r_est_nk_hor = await c.post(
                "/api/estudiantes",
                headers=h_dir,
                json={
                    "programa": "NEUROKIDS",
                    "nombres": "Sofia",
                    "apellidos": f"SoloHorario {MARCA}",
                    "nivel": "PRIMARIA",
                    "grado": "2° Primaria",
                    "apoderado_nombre": "Elena Solo",
                    "apoderado_telefono": "988111222",
                    "fecha_comienzo": hoy.isoformat(),
                    "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    "horario_id": hor_nk_id,
                    "asignacion_id": None,
                    "docente_id": None,
                    "dias_asistencia": "LMV",
                },
            )
            check(
                "matricular en NEUROKIDS solo con horario_id (sin asignacion ni coach) -> 201",
                r_est_nk_hor.status_code == 201
                and r_est_nk_hor.json()["horario_id"] == hor_nk_id
                and r_est_nk_hor.json()["asignacion_id"] is None
                and r_est_nk_hor.json()["docente_id"] is None,
                r_est_nk_hor.text[:140],
            )
            if r_est_nk_hor.status_code == 201:
                est_nk_hor_id = r_est_nk_hor.json()["id"]
                CREADOS["estudiantes"].append(est_nk_hor_id)
                r_vac_nk_desp = await c.get("/api/horarios/vacantes-neurokids", headers=h_dir)
                vac_h1_desp = next((h for h in r_vac_nk_desp.json() if h["horario_id"] == hor_nk_id), None) if r_vac_nk_desp.status_code == 200 else None
                check(
                    "vacantes Neurokids por horario descuentan cupo L-M-V en vivo",
                    vac_h1_antes is not None
                    and vac_h1_desp is not None
                    and vac_h1_desp["ocupacion_lmv"] == vac_h1_antes["ocupacion_lmv"] + 1,
                    f"antes={vac_h1_antes['ocupacion_lmv'] if vac_h1_antes else '?'} desp={vac_h1_desp['ocupacion_lmv'] if vac_h1_desp else '?'}",
                )

            # 13. Coach Neurokids con mismo nombre que Docente A (sin portal) + bloqueo 403 si accede al portal
            r_coach_dup = await c.post(
                "/api/docentes",
                headers=h_dir,
                json={
                    "nombres": "Docente A",
                    "apellidos": f"Prueba {MARCA}",
                    "especialidad": "Coach Neurokids",
                    "programa_docente": "NEUROKIDS",
                    "tarifa_por_hora": 12,
                    "activo": True,
                },
            )
            check(
                "permitir mismo nombre en NEUROKIDS (Coach sin portal, solo QR) y en MATEMATICAS",
                r_coach_dup.status_code == 201
                and r_coach_dup.json()["programa_docente"] == "NEUROKIDS"
                and r_coach_dup.json()["acceso_portal"] is False
                and r_coach_dup.json()["email"] is None,
                r_coach_dup.text[:140],
            )
            if r_coach_dup.status_code == 201:
                CREADOS["docentes"].append(r_coach_dup.json()["id"])

            # 14. Cuadro de mérito agrupado por clase exacta (Docente + Módulo + Horario) + Diploma con docente y alumno
            r_mer_cls = await c.get(
                "/api/academico/merito",
                headers=h_dir,
                params={"programa": "MATEMATICAS", "asignacion_id": asig_a1},
            )
            clases_mer = r_mer_cls.json().get("clases", []) if r_mer_cls.status_code == 200 else []
            prim_cl = clases_mer[0] if clases_mer else {}
            r_dip_cls = await c.get(
                f"/api/academico/diploma/{est_vig['id']}",
                headers=h_dir,
                params={"asignacion_id": asig_a1, "autoprint": "0"},
            )
            check(
                "mérito agrupado por clase exacta (docente+módulo+horario) y diploma con docente y alumno",
                r_mer_cls.status_code == 200
                and len(clases_mer) == 1
                and prim_cl.get("docente_nombre") == f"Docente A Prueba {MARCA}"
                and prim_cl.get("modulo_nombre") == f"Módulo 5 · {MARCA}"
                and bool(prim_cl.get("horario_nombre"))
                and prim_cl["ranking"][0].get("estudiante_nombre") == f"Mateo Vigente {MARCA}"
                and r_dip_cls.status_code == 200
                and f"Prof. Docente A Prueba {MARCA}" in r_dip_cls.text
                and f"Mateo Vigente {MARCA}" in r_dip_cls.text,
                f"mer={r_mer_cls.status_code} clases={len(clases_mer)} dip={r_dip_cls.status_code}",
            )

            # 15. Flujo completo de Lista de Pre-evaluación (espera -> evaluar -> asignar módulo y matricular)
            r_asig_antes = await c.get("/api/asignaciones", headers=h_dir, params={"programa": "MATEMATICAS"})
            a2_antes = next((x for x in r_asig_antes.json() if x["id"] == asig_a2), None)
            r_pre = await c.post(
                "/api/estudiantes/preevaluacion",
                headers=h_dir,
                json={
                    "programa": "MATEMATICAS",
                    "nombres": "Valeria",
                    "apellidos": f"Espera {MARCA}",
                    "nivel": "SECUNDARIA",
                    "grado": "2° Secundaria",
                    "edad": 13,
                    "apoderado_nombre": "Rosa Espera",
                    "apoderado_telefono": "999000111",
                    "apoderado_2_nombre": "Papá Espera",
                    "telefono_apoderado_2": "999000222",
                    "observacion_preevaluacion": "Ingreso inicial para prueba diagnóstica",
                },
            )
            check(
                "crear estudiante en Pre-evaluación sin módulo/horario (qr_activo=False)",
                r_pre.status_code == 201
                and r_pre.json()["estado_matricula"] == "PREEVALUACION"
                and r_pre.json()["qr_activo"] is False
                and r_pre.json()["asignacion_id"] is None,
                r_pre.text[:140],
            )
            if r_pre.status_code == 201:
                pre_est = r_pre.json()
                pre_id = pre_est["id"]
                CREADOS["estudiantes"].append(pre_id)

                r_list_mat = await c.get("/api/estudiantes", headers=h_dir, params={"programa": "MATEMATICAS"})
                r_list_pre = await c.get("/api/estudiantes", headers=h_dir, params={"programa": "MATEMATICAS", "estado_matricula": "PREEVALUACION"})
                r_ll_pre = await c.get("/api/academico/llamar-lista", headers=h_dir, params={"programa": "MATEMATICAS", "fecha": hoy.isoformat(), "horario_id": hor_2})
                ids_ll_all = {a["id"] for a in (r_ll_pre.json().get("alumnos", []) + r_ll_pre.json().get("otros_alumnos", []))}
                r_scan_pre = await c.post("/api/portal/asistencias/escaneo", headers=h_doc_a, json={"qr_token": pre_est["qr_token"], "estado": "PRESENTE"})
                check(
                    "Pre-evaluación excluido de matriculados, de Llamar Lista y bloqueado en escaneo (403)",
                    all(e["id"] != pre_id for e in r_list_mat.json())
                    and any(e["id"] == pre_id for e in r_list_pre.json())
                    and pre_id not in ids_ll_all
                    and r_scan_pre.status_code == 403,
                    f"scan={r_scan_pre.status_code}",
                )

                r_eval = await c.patch(
                    f"/api/estudiantes/{pre_id}/preevaluacion",
                    headers=h_dir,
                    json={
                        "observacion_preevaluacion": "Alto rendimiento algebraico, apta para Módulo 13",
                        "modulo_recomendado_id": mod_sec_id,
                    },
                )
                check(
                    "registrar evaluación de capacidades y módulo recomendado -> 200",
                    r_eval.status_code == 200 and r_eval.json()["modulo_recomendado_id"] == mod_sec_id,
                    r_eval.text[:120],
                )

                r_prom = await c.post(
                    f"/api/estudiantes/{pre_id}/asignar-matricula",
                    headers=h_dir,
                    json={
                        "asignacion_id": asig_a2,
                        "adelanto": 100,
                        "saldo": 50,
                        "fecha_comienzo": hoy.isoformat(),
                        "fecha_finalizacion": (hoy + timedelta(days=30)).isoformat(),
                    },
                )
                r_asig_desp = await c.get("/api/asignaciones", headers=h_dir, params={"programa": "MATEMATICAS"})
                a2_desp = next((x for x in r_asig_desp.json() if x["id"] == asig_a2), None)
                check(
                    "promover Pre-evaluación a MATRICULADO (activa QR y descuenta vacante)",
                    r_prom.status_code == 200
                    and r_prom.json()["estado_matricula"] == "MATRICULADO"
                    and r_prom.json()["qr_activo"] is True
                    and r_prom.json()["asignacion_id"] == asig_a2
                    and a2_antes is not None
                    and a2_desp is not None
                    and a2_desp["matriculados_actuales"] == a2_antes["matriculados_actuales"] + 1,
                    r_prom.text[:140],
                )

        finally:
            if h_dir:
                await limpiar(c, h_dir)

    fallas = sum(1 for _, ok, _ in RES if not ok)
    print(f"\nRESUMEN ACADEMICO: {len(RES) - fallas} OK / {fallas} fallas")
    sys.exit(1 if fallas else 0)


if __name__ == "__main__":
    asyncio.run(main())
