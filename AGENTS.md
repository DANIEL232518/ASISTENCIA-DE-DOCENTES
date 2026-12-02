# Instrucciones para agentes de código

Proyecto: PWA de control de asistencia docente (FastAPI + PostgreSQL + Docker).
Lee esto **antes** de tocar código o datos.

---

## 1. Dónde está el sistema desplegado (producción)

| | |
|---|---|
| **URL de producción (la que usa el usuario)** | **https://asistencia.jdanielpv.qd.je** |
| URL técnica (Fly.io) | https://asistencias-de-docentes-con-qr.fly.dev |
| Plataforma | Fly.io, app `asistencias-de-docentes-con-qr`, región `gru` |
| Dominio propio | `asistencia.jdanielpv.qd.je` → mismo app (contenidos idénticos) |
| Base de datos | cluster Fly Postgres separado → `asistencia-docente-db` |
| Último deploy conocido | 2026-11-22 (commit `500a643`) |

**Los cambios hechos en este repo llegan a producción solo si se hace `git push` a la rama
`main`**: el workflow `.github/workflows/fly-deploy.yml` ejecuta `flyctl deploy` en cada push.
No hay deploy manual — si el usuario pide "subirlo al desplegado", es commit + push.

Verificación rápida de qué versión está en producción:

```bash
# debe coincidir con el hash de git show HEAD:app/static/js/app.js
python -c "import httpx,hashlib; print(hashlib.md5(httpx.get('https://asistencia.jdanielpv.qd.je/static/js/app.js',timeout=30).content).hexdigest())"
```

---

## 2. REGLA SAGRADA: no borrar datos de producción

**NUNCA** hacer nada que elimine o reemplace docentes, usuarios, eventos o asistencias
almacenados. Específicamente prohibido:

- `flyctl postgres connect` con sentencias `DELETE`, `TRUNCATE`, `DROP` o `ALTER`.
- `docker compose down -v` contra cualquier stack que tenga datos reales.
- Regenerar la base con seeds sobre una tabla que ya tiene datos.
- Cambiar o resetear contraseñas de usuarios existentes sin pedirlo explícitamente.

La suite `test_docker.py` está diseñada para ser **no destructiva**: crea datos con sufijo
único por corrida y borra al final **solo lo que creó**. Así se prueba sin tocar lo real.

Si hace falta inspeccionar la base de producción, solo **lectura** (`SELECT`), por ejemplo:

```bash
"select id, email, rol, activo from usuarios order by id;" | flyctl postgres connect -a asistencia-docente-db
```

o desde la app (con una cuenta DIRECTORA):

```bash
flyctl ssh console -a asistencias-de-docentes-con-qr -C "python -"   # y pasar el script por stdin
```

---

## 3. Desarrollo local (un solo Docker)

Hay **un único** stack: `docker-compose.yml` (app en `:8000` + PostgreSQL 16).
No existe `compose_prueba.yml` ni ningún segundo compose — no recrearlo.

```bash
docker compose up -d --build     # levantar / reconstruir tras cambios
python test_docker.py            # suite de integración contra ese mismo stack
docker compose down              # detener (conserva datos)
docker compose down -v           # ⚠️ SOLO si se quiere vaciar la base local
```

- `BASE` (env) cambia la URL del test; por defecto `http://localhost:8000`.
- El test reporta `SALTA` para checks no aplicables a la base (p. ej. cuenta admin
  inexistente en instalaciones viejas) en vez de fallar.

---

## 4. Cuentas y roles

| Rol | Permisos | Cómo se crea |
|---|---|---|
| `DIRECTORA` | Acceso total (pagos, crear docentes, usuarios) | Solo seeding en instalación nueva; única e intransferible |
| `ADMIN` (Secretaría) | Escaneo, docentes y horarios; **no** ve pagos | `POST /api/usuarios` siempre fuerza `rol=ADMIN` |

- En **local**: `directora@academia.pe / Directora123` y `admin@academia.pe / Admin123`
  (el seed solo crea cuentas si la tabla `usuarios` está vacía).
- En **producción** existen otras cuentas (no usar las credenciales de local ahí).
- Crear una segunda cuenta `DIRECTORA` exige modificar el backend
  (`app/main.py::crear_usuario` fuerza `ROL_ADMIN`); no hacerlo sin pedirlo.

---

## 5. Convenciones del código

- Backend: FastAPI + SQLAlchemy async, Python 3.11, horarios naive en `America/Lima`
  (`TZ = ZoneInfo("America/Lima")`).
- Frontend: SPA en `app/templates/index.html` + `app/static/js/app.js` (sin framework).
- Idioma de UI, mensajes de error y commits: **español**.
- Validación de eventos duplicados: `_clave_evento()` / `evento_duplicado()` en
  `app/main.py` → 409 con mensaje descriptivo. El **solape de horarios está permitido**
  (eventos en paralelo son un caso de uso válido).
- **Registro solo en eventos abiertos**: una vez pasada `hora_fin`, el evento cerró y el
  backend responde `409`. El selector del escáner muestra únicamente los eventos que
  faltan por cerrarse (desde el primero del día); si todos cerraron, no se registran
  ingresos nuevos. Si el docente ya asistió a un evento que se cruza con la opción
  elegida, la opción se marca con **aviso** pero se permite (decisión del usuario:
  "permitir, pero avisar").
- **Pagos**: `app/pagos.py` calcula `bruto/descuento/neto`; al pagar se congela el neto
  en `asistencias.monto_pagado` (cambios posteriores de tarifa u horario no reescriben
  lo pagado); el saldo total nunca es negativo; la lista de pagos registrados se filtra
  por el **periodo cubierto**, no por la fecha de registro.
- Límite: `MAX_DOCENTES = 40` docentes activos (env en compose y `fly.toml`).

---

## 6. Git

- Rama principal: `main`. Push a `main` = deploy automático a producción.
- Mantener fuera del repo: `credenciales_20261122.zip` y cualquier material con datos
  personales.
