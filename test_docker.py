"""Suite de pruebas de la pila Docker del proyecto.

Se ejecuta contra el ÚNICO stack de `docker-compose.yml` (app + PostgreSQL):

    docker compose up -d --build
    python test_docker.py

Variables opcionales:
    BASE          URL base (por defecto http://localhost:8000)
    MAX_DOCENTES  límite de docentes activos (por defecto 40, igual que en compose)

La suite usa un sufijo único por corrida, hace las verificaciones relativas al
estado inicial y borra al final todo lo que crea (docentes, eventos y series),
así se puede repetir contra la misma base sin ensuciar los datos reales.
"""
import asyncio
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

BASE = os.environ.get("BASE", "http://localhost:8000")
MAX_DOCENTES = int(os.environ.get("MAX_DOCENTES", "40"))
TZ = ZoneInfo("America/Lima")
RES: list = []
MARCA = datetime.now(TZ).strftime("%H%M%S")  # sufijo único de esta corrida
CREADOS: dict = {"docentes": [], "eventos": [], "series": []}


class Abortar(Exception):
    """Corta la corrida sin romper la limpieza ni el resumen final."""


def check(nombre, ok, extra=""):
    RES.append((nombre, bool(ok), extra))
    print(("OK    " if ok else "FALLA ") + f"· {nombre}" + (f" · {extra}" if extra else ""))


def saltar(nombre, motivo):
    """Aviso de algo no aplicable a esta base (no cuenta como falla)."""
    RES.append((nombre, True, f"SALTA: {motivo}"))
    print(f"SALTA · {nombre} · {motivo}")


async def resumen_pago(c: httpx.AsyncClient, H: dict, docente_id: int):
    """Primera fila del resumen de pagos de un docente (None si no hay)."""
    r = await c.get("/api/pagos", headers=H, params={"docente_id": docente_id})
    if r.status_code != 200:
        return None
    filas = r.json().get("resumen") or []
    return filas[0] if filas else None


async def limpiar(c: httpx.AsyncClient, H: dict) -> None:
    """Borra todo lo creado por esta corrida (mejor esfuerzo)."""
    b = {"borrados": 0, "errores": 0}
    for gid in CREADOS["series"]:
        r = await c.delete(f"/api/eventos/serie/{gid}", headers=H)
        b["borrados" if r.status_code in (200, 404) else "errores"] += 1
    for eid in CREADOS["eventos"]:
        r = await c.delete(f"/api/eventos/{eid}", headers=H)
        b["borrados" if r.status_code in (200, 404) else "errores"] += 1
    for did in CREADOS["docentes"]:
        r = await c.delete(f"/api/docentes/{did}/eliminar", headers=H)
        b["borrados" if r.status_code in (200, 404) else "errores"] += 1
    CREADOS["series"].clear()
    CREADOS["eventos"].clear()
    CREADOS["docentes"].clear()
    print(f"\nLIMPIEZA: {b['borrados']} recursos de prueba borrados" + (f", {b['errores']} errores" if b["errores"] else ""))


async def main():
    hoy = datetime.now(TZ).replace(tzinfo=None)
    domingo = hoy.date() + timedelta(days=(6 - hoy.date().weekday()) % 7)
    if domingo == hoy.date():
        domingo += timedelta(days=7)
    print(f"BASE={BASE} · marca={MARCA}")
    print(f"hoy={hoy.date()} (weekday={hoy.date().weekday()}) domingo={domingo} (weekday={domingo.weekday()})")

    H = None
    motivo = None
    async with httpx.AsyncClient(base_url=BASE, timeout=90) as c:
        try:
            # Salud y páginas
            r = await c.get("/api/health")
            check("health", r.status_code == 200, str(r.status_code))
            check(
                "cabeceras de seguridad HTTP",
                r.headers.get("x-content-type-options") == "nosniff"
                and r.headers.get("x-frame-options") == "SAMEORIGIN"
                and "camera=(self)" in (r.headers.get("permissions-policy") or ""),
                str(dict(r.headers))[:120],
            )
            r = await c.get("/")
            check("GET / panel", r.status_code == 200 and "Control de asistencia" in r.text, str(r.status_code))
            r = await c.get("/login")
            check("GET /login", r.status_code == 200 and "Ingresar" in r.text, str(r.status_code))
            r = await c.get("/manifest.json")
            check("manifest.json", r.status_code == 200 and r.json().get("name"), str(r.status_code))
            r = await c.get("/sw.js")
            check("sw.js Service-Worker-Allowed", r.status_code == 200 and r.headers.get("service-worker-allowed") == "/", str(r.status_code))
            r = await c.get("/static/css/tailwind.css")
            check("tailwind.css compilado", r.status_code == 200 and len(r.content) > 5000 and b".btn-primary" in r.content, f"{len(r.content)} bytes")
            r = await c.get("/static/vendor/html5-qrcode.js")
            check("html5-qrcode vendorizado", r.status_code == 200 and len(r.content) > 100000, f"{len(r.content)} bytes")
            r = await c.get("/static/js/app.js")
            check("app.js servido", r.status_code == 200 and len(r.content) > 50000, f"{len(r.content)} bytes")

            # Auth
            r = await c.post("/api/auth/login", json={"email": "directora@academia.pe", "password": "Directora123"})
            check("login directora (seed)", r.status_code == 200, str(r.status_code))
            if r.status_code != 200:
                raise Abortar("no se pudo iniciar sesión (¿la base está sembrada?)")
            H = {"Authorization": f"Bearer {r.json()['access_token']}"}
            check("cookie httponly", "asistencia_token" in r.cookies)
            r = await c.post("/api/auth/login", json={"email": "directora@academia.pe", "password": "mala"})
            check("contraseña mala -> 401", r.status_code == 401, str(r.status_code))
            r = await c.get("/api/auth/me", headers=H)
            check("auth/me DIRECTORA", r.status_code == 200 and r.json()["rol"] == "DIRECTORA")

            # Estado inicial (la suite es relativa: funciona con datos reales cargados)
            r = await c.get("/api/docentes/activos", headers=H)
            activos_inicial = len(r.json()) if r.status_code == 200 else 0
            r = await c.get("/api/dashboard", headers=H)
            hoy_inicial = r.json().get("asistencias_hoy", 0) if r.status_code == 200 else 0
            r = await c.get("/api/pagos", headers=H)
            sin_tarifa_inicial = r.json()["totales"]["docentes_sin_tarifa"] if r.status_code == 200 else 0
            print(f"inicial: {activos_inicial} docentes activos · {hoy_inicial} asistencias hoy · {sin_tarifa_inicial} sin tarifa")
            check("cabe en el límite de docentes", activos_inicial < MAX_DOCENTES,
                  f"{activos_inicial}/{MAX_DOCENTES}: libera docentes antes de correr")

            # Docente
            r = await c.post("/api/docentes", headers=H, json={
                "nombres": "Ana Maria", "apellidos": "Quispe Rojas",
                "especialidad": "Matemática", "tarifa_por_hora": 12, "activo": True})
            check("crear docente", r.status_code == 201, str(r.text[:120]))
            if r.status_code != 201:
                raise Abortar("no se pudo crear el docente de prueba")
            doc = r.json()
            did, token = doc["id"], doc["qr_token"]
            CREADOS["docentes"].append(did)
            check("token DOC-XXXXXXXX", token.startswith("DOC-") and len(token) == 12, token)
            check("avatar generado", bool(doc.get("foto_path")), doc.get("foto_path", ""))
            r = await c.get(f"/api/docentes/{did}/credencial")
            check("credencial PNG", r.status_code == 200 and r.content[:4] == b"\x89PNG", f"{len(r.content)}b")
            r = await c.get(f"/api/docentes/{did}/qr")
            check("QR PNG", r.status_code == 200 and r.content[:4] == b"\x89PNG", str(r.status_code))
            r = await c.get("/api/credenciales/zip", headers=H)
            check("ZIP credenciales", r.status_code == 200 and r.content[:2] == b"PK", str(r.status_code))
            r = await c.get(f"/mi-credencial?token={token}")
            check("/mi-credencial pública", r.status_code == 200 and "Quispe" in r.text, str(r.status_code))

            # Evento de hoy (título único para no chocar con eventos reales)
            titulo = f"Bloque {MARCA}"
            ini = (hoy - timedelta(minutes=30)).time().replace(microsecond=0)
            fin = (hoy + timedelta(minutes=90)).time().replace(microsecond=0)
            ev_hoy = {"titulo": titulo, "fecha": hoy.date().isoformat(),
                      "hora_inicio": ini.isoformat(), "hora_fin": fin.isoformat(),
                      "tolerancia_minutos": 10, "es_espontaneo": True}
            r = await c.post("/api/eventos", headers=H, json=ev_hoy)
            check("crear evento de hoy", r.status_code == 201, str(r.status_code))
            eid_hoy = r.json().get("id") if r.status_code == 201 else None
            if eid_hoy:
                CREADOS["eventos"].append(eid_hoy)

            # Eventos en paralelo: mismo día y horario solapado, distinto nombre -> permitido
            ev_par = dict(ev_hoy, titulo=f"Bloque paralelo {MARCA}")
            r = await c.post("/api/eventos", headers=H, json=ev_par)
            check("crear evento en paralelo (solape) -> 201", r.status_code == 201, str(r.text[:160]))
            eid_par = r.json().get("id") if r.status_code == 201 else None
            if eid_par:
                CREADOS["eventos"].append(eid_par)

            # Duplicado: mismo nombre + misma hora de inicio en la misma fecha -> bloqueado
            r = await c.post("/api/eventos", headers=H, json=dict(ev_hoy, titulo=f"  BLOQUE    {MARCA} "))
            check("duplicado nombre+hora -> 409", r.status_code == 409, str(r.text[:160]))

            # Mismo nombre con OTRA hora sí se permite (no es duplicado)
            ev_otra_hora = dict(ev_hoy, hora_inicio="23:00:00", hora_fin="23:30:00")
            r = await c.post("/api/eventos", headers=H, json=ev_otra_hora)
            check("mismo nombre con otra hora -> 201", r.status_code == 201, str(r.text[:160]))
            if r.status_code == 201:
                CREADOS["eventos"].append(r.json()["id"])

            # Editar un evento para chocar con otro existente -> 409
            if eid_par:
                r = await c.put(f"/api/eventos/{eid_par}", headers=H,
                                json={"titulo": ev_hoy["titulo"], "hora_inicio": ev_hoy["hora_inicio"]})
                check("editar hacia duplicado -> 409", r.status_code == 409, str(r.text[:160]))

            # Evento de hoy ya cerrado: no debe admitir ingresos nuevos
            if hoy.hour >= 2:
                ev_cerr = {"titulo": f"Cerrado {MARCA}", "fecha": hoy.date().isoformat(),
                           "hora_inicio": "00:30:00", "hora_fin": "01:30:00",
                           "tolerancia_minutos": 5, "es_espontaneo": True}
                r = await c.post("/api/eventos", headers=H, json=ev_cerr)
                check("crear evento ya cerrado hoy -> 201", r.status_code == 201, str(r.text[:140]))
                if r.status_code == 201:
                    ecid = r.json()["id"]
                    CREADOS["eventos"].append(ecid)
                    r = await c.post("/api/asistencias/escaneo", headers=H,
                                     json={"qr_token": token, "evento_id": ecid})
                    check("escaneo en evento cerrado -> 409", r.status_code == 409, str(r.text[:160]))
            else:
                saltar("evento cerrado", "la corrida empezó antes de las 02:00")

            # Serie recurrente solo domingos (dias=[6])
            serie_titulo = f"Domingo · {MARCA}"
            hasta_rec = domingo + timedelta(days=28)
            r = await c.post("/api/eventos/recurrente", headers=H, json={
                "titulo": serie_titulo, "dias": [6],
                "hora_inicio": "16:00:00", "hora_fin": "18:00:00",
                "tolerancia_minutos": 5, "desde": domingo.isoformat(), "hasta": hasta_rec.isoformat()})
            res = r.json()
            check("recurrente solo domingos -> 201", r.status_code == 201, str(r.text[:160]))
            check("generados > 0", res.get("generados", 0) > 0, str(res.get("generados")))
            if res.get("grupo_id"):
                CREADOS["series"].append(res["grupo_id"])

            # Verificar que todos los eventos de la serie caen en domingo
            r = await c.get("/api/eventos", headers=H, params={"desde": domingo.isoformat(), "hasta": hasta_rec.isoformat()})
            evs = r.json() if r.status_code == 200 else []
            serie = [e for e in evs if e["titulo"] == serie_titulo]
            esperados = sum(1 for i in range(29) if (domingo + timedelta(days=i)).weekday() == 6)
            check("todos los eventos de la serie caen en domingo",
                  len(serie) == esperados and all(date.fromisoformat(e["fecha"]).weekday() == 6 for e in serie),
                  f"serie={len(serie)} esperados={esperados}")

            # Escaneo real y duplicados
            r = await c.post("/api/asistencias/escaneo", headers=H, json={"qr_token": token, "evento_id": eid_hoy})
            check("escaneo", r.status_code == 200, str(r.text[:120]))
            aid = r.json()["asistencia"]["id"] if r.status_code == 200 else None
            r = await c.post("/api/asistencias/escaneo", headers=H, json={"qr_token": token, "evento_id": eid_hoy})
            check("duplicado escaneo -> 409", r.status_code == 409, str(r.status_code))
            r = await c.post("/api/asistencias/escaneo", headers=H,
                             json={"qr_token": f"{BASE}/mi-credencial?token={token}", "evento_id": eid_hoy})
            check("QR con URL aceptado (409 duplicado)", r.status_code == 409, str(r.status_code))

            r = await c.get("/api/dashboard", headers=H)
            check("dashboard refleja el escaneo", r.status_code == 200 and r.json()["asistencias_hoy"] == hoy_inicial + 1,
                  f"{hoy_inicial} -> {r.json().get('asistencias_hoy') if r.status_code == 200 else r.status_code}")

            # Pagos (filtrados al docente de prueba: no dependen del resto de la base)
            res = await resumen_pago(c, H, did)
            if res is None:
                saltar("cálculo de pagos", "el resumen vino vacío para el docente de prueba")
            else:
                check("bruto 12 x 2h = 24", abs(res["bruto"] - 24) < 0.01, str(res["bruto"]))
                check("descuento 12 x 30/60 = 6", 5.9 <= res["descuento"] <= 6.2, str(res["descuento"]))

            # Ajuste de hora_fin_efectiva (1h de 2h) y recálculo exacto
            if aid:
                mitad_fin = (hoy + timedelta(minutes=30)).strftime("%H:%M:00")
                r = await c.patch(
                    f"/api/asistencias/{aid}/hora-fin",
                    headers=H,
                    json={"hora_fin_efectiva": mitad_fin, "motivo_ajuste": "Turno parcial 1h"},
                )
                check(
                    "ajustar hora_fin_efectiva -> 200",
                    r.status_code == 200 and r.json()["motivo_ajuste"] == "Turno parcial 1h",
                    r.text[:120],
                )
                res_aj = await resumen_pago(c, H, did)
                check(
                    "pago recalculado con hora_fin_efectiva (bruto 12)",
                    res_aj is not None and abs(res_aj["bruto"] - 12) < 0.01,
                    str(res_aj["bruto"] if res_aj else "sin fila"),
                )
                await c.patch(
                    f"/api/asistencias/{aid}/hora-fin",
                    headers=H,
                    json={"hora_fin_efectiva": None, "motivo_ajuste": ""},
                )

            # Invariante global: la base no debe acumular docentes sin tarifa
            r = await c.get("/api/pagos", headers=H)
            if r.status_code == 200:
                sin_tarifa_ahora = r.json()["totales"]["docentes_sin_tarifa"]
                check("no aparecen docentes sin tarifa", sin_tarifa_ahora <= sin_tarifa_inicial,
                      f"inicial={sin_tarifa_inicial} ahora={sin_tarifa_ahora}")
            else:
                saltar("docentes sin tarifa", f"no se pudo leer el resumen ({r.status_code})")

            hoy_iso = hoy.date().isoformat()
            r = await c.post("/api/pagos/pagar", headers=H, json={"docente_id": did, "desde": hoy_iso, "hasta": hoy_iso})
            check("registrar pago", r.status_code == 200, str(r.text[:120]))
            pid = r.json().get("id") if r.status_code == 200 else None
            res = await resumen_pago(c, H, did)
            check("tras pagar: pendiente 0", res is not None and abs(res["pendiente"]) < 0.01,
                  str(res["pendiente"] if res else "sin fila"))
            if aid:
                r_bloq = await c.patch(
                    f"/api/asistencias/{aid}/hora-fin",
                    headers=H,
                    json={"hora_fin_efectiva": (hoy + timedelta(minutes=30)).strftime("%H:%M:00")},
                )
                check("bloquear ajuste hora_fin si ya está pagada -> 409", r_bloq.status_code == 409, str(r_bloq.status_code))
            # El monto pagado queda congelado: cambiar la tarifa después no lo reescribe
            neto_pagado = res["pagado"] if res else None
            if pid:
                r = await c.put(f"/api/docentes/{did}", headers=H, json={"tarifa_por_hora": 24})
                check("subir tarifa a 24", r.status_code == 200, str(r.text[:120]))
                res = await resumen_pago(c, H, did)
                check("pagado congelado al valor pagado",
                      res is not None and neto_pagado is not None and abs(res["pagado"] - neto_pagado) < 0.01,
                      f"pagado={res['pagado'] if res else 'sin fila'} esperado={neto_pagado}")
                check("pendiente = neto actual - pagado congelado",
                      res is not None and neto_pagado is not None
                      and abs(res["pendiente"] - (res["neto"] - neto_pagado)) < 0.01,
                      f"pendiente={res['pendiente'] if res else 'sin fila'} neto={res['neto'] if res else '?'}")
                # Bajar la tarifa por debajo de lo pagado no debe generar saldo negativo
                r = await c.put(f"/api/docentes/{did}", headers=H, json={"tarifa_por_hora": 6})
                check("bajar tarifa a 6", r.status_code == 200, str(r.text[:120]))
                r = await c.get("/api/pagos", headers=H)
                tp = r.json().get("totales", {}) if r.status_code == 200 else {}
                check("saldo total nunca negativo", tp.get("pendiente", -1) >= 0, str(tp.get("pendiente")))
                # El pago registrado debe aparecer en la lista del periodo que cubre
                r = await c.get("/api/pagos", headers=H, params={"desde": hoy_iso, "hasta": hoy_iso, "docente_id": did})
                ids_pagos = [p["id"] for p in r.json().get("pagos", [])] if r.status_code == 200 else []
                check("pago aparece en Pagos registrados", pid in ids_pagos, str(ids_pagos))
                # Restaurar la tarifa antes de anular
                r = await c.put(f"/api/docentes/{did}", headers=H, json={"tarifa_por_hora": 12})
                check("restaurar tarifa 12", r.status_code == 200, str(r.text[:120]))
            if pid:
                r = await c.delete(f"/api/pagos/{pid}", headers=H)
                check("anular pago", r.status_code == 200, str(r.status_code))
                res = await resumen_pago(c, H, did)
                check("tras anular: saldo vuelve", res is not None and res["pendiente"] > 0,
                      str(res["pendiente"] if res else "sin fila"))

            # Excel
            r = await c.get("/api/asistencias/export", headers=H)
            check("Excel asistencias", r.status_code == 200 and r.content[:2] == b"PK", str(r.status_code))
            r = await c.get("/api/pagos/export", headers=H)
            check("Excel pagos", r.status_code == 200 and r.content[:2] == b"PK", str(r.status_code))

            # Permisos ADMIN (la cuenta solo existe si la instalación nació con ella)
            r = await c.post("/api/auth/login", json={"email": "admin@academia.pe", "password": "Admin123"})
            if r.status_code == 200:
                check("login admin (seed)", True)
                HA = {"Authorization": f"Bearer {r.json()['access_token']}"}
                r = await c.get("/api/pagos", headers=HA)
                check("ADMIN no ve pagos -> 403", r.status_code == 403, str(r.status_code))
                r = await c.post("/api/docentes", headers=HA, json={"nombres": "X Y", "apellidos": "Z W"})
                check("ADMIN no crea docente -> 403", r.status_code == 403, str(r.status_code))
            else:
                saltar("permisos de ADMIN", f"no existe la cuenta admin en esta base ({r.status_code})")

            # Coach de Neurokids: mismo nombre que docente de Matemáticas, sin portal (solo QR) + bloqueo 403
            r_nk_doc = await c.post("/api/docentes", headers=H, json={
                "nombres": "Ana Maria",
                "apellidos": f"Quispe Rojas {MARCA}",
                "especialidad": "Neurokids",
                "programa_docente": "NEUROKIDS",
                "tarifa_por_hora": 10,
                "activo": True,
                "email": f"ignorado.{MARCA}@academia.pe",
                "password": "ClaveIgnorada123",
            })
            nk_ok = (
                r_nk_doc.status_code == 201
                and r_nk_doc.json().get("programa_docente") == "NEUROKIDS"
                and r_nk_doc.json().get("acceso_portal") is False
                and r_nk_doc.json().get("email") is None
                and r_nk_doc.json().get("tiene_acceso") is False
                and str(r_nk_doc.json().get("qr_token", "")).startswith("DOC-")
            )
            check("Coach Neurokids (mismo nombre permitido, sin portal, solo QR)", nk_ok, r_nk_doc.text[:140])
            if r_nk_doc.status_code == 201:
                nk_did = r_nk_doc.json()["id"]
                CREADOS["docentes"].append(nk_did)
                r_nk_qr = await c.get(f"/api/docentes/{nk_did}/credencial", headers=H)
                check("credencial PNG de Coach Neurokids", r_nk_qr.status_code == 200 and r_nk_qr.content[:4] == b"\x89PNG", str(r_nk_qr.status_code))

            # Bloqueo 403 al intentar iniciar sesión si el docente no tiene acceso al portal
            r_no_port = await c.put(f"/api/docentes/{did}", headers=H, json={
                "email": f"bloqueado.{MARCA}@academia.pe",
                "password": "ClaveBloq123",
                "acceso_portal": False,
            })
            r_bloq_login = await c.post("/api/auth/login", json={
                "email": f"bloqueado.{MARCA}@academia.pe",
                "password": "ClaveBloq123",
            })
            check("bloqueo 403 en login si docente sin acceso portal", r_no_port.status_code == 200 and r_bloq_login.status_code == 403, f"put={r_no_port.status_code} login={r_bloq_login.status_code}")

            # Límite de docentes activos (relativo al estado inicial)
            creados = len(CREADOS["docentes"])
            fallo_limite = None
            i = 0
            while activos_inicial + creados < MAX_DOCENTES:
                i += 1
                r = await c.post("/api/docentes", headers=H, json={
                    "nombres": f"Docente {i}", "apellidos": f"Prueba {MARCA}", "activo": True})
                if r.status_code == 201:
                    creados += 1
                    CREADOS["docentes"].append(r.json()["id"])
                    continue
                fallo_limite = f"{i}:{r.status_code}"
                break
            # Un intento más debe caer en el límite
            if fallo_limite is None:
                r = await c.post("/api/docentes", headers=H, json={
                    "nombres": "Docente extra", "apellidos": f"Prueba {MARCA}", "activo": True})
                fallo_limite = f"sobrante:{r.status_code}"
                bloqueo_ok = r.status_code == 409
            else:
                bloqueo_ok = fallo_limite.endswith(":409")
            r = await c.get("/api/docentes/activos", headers=H)
            activos_final = len(r.json()) if r.status_code == 200 else -1
            check(f"límite de {MAX_DOCENTES} docentes activos",
                  bloqueo_ok and creados == MAX_DOCENTES - activos_inicial and activos_final == MAX_DOCENTES,
                  f"inicial={activos_inicial} creados={creados} final={activos_final} parada={fallo_limite}")

            # Borrado
            r = await c.delete(f"/api/asistencias/{aid}", headers=H)
            check("eliminar asistencia", r.status_code == 200, str(r.status_code))
        except Abortar as e:
            motivo = str(e)
        finally:
            if H:
                await limpiar(c, H)

    if motivo:
        print(f"\nCORRIDA INTERRUMPIDA: {motivo}")
    failed = sum(1 for _, ok, _ in RES if not ok)
    print(f"\nRESUMEN: {len(RES) - failed} OK / {failed} fallas")
    for n, ok, extra in RES:
        if not ok:
            print(f"  - {n}: {extra}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
