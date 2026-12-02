# Manual para el siguiente chat (nuevos cambios)

> Pega esto (o dime "lee CHAT_SIGUIENTE.md") al abrir una conversación nueva para que
> el agente conozca el sistema completo y se comporte como debe.
> Última actualización: **2026-12-02** · commit en producción: **`78eaf69`**

---

## 1. Qué es el sistema

PWA de **control de asistencia docente con QR**:

- **Backend**: FastAPI + SQLAlchemy async, Python 3.11, horarios naive en `America/Lima`.
- **Frontend**: SPA sin framework → `app/templates/index.html` + `app/static/js/app.js` (+ `app/static/sw.js` Service Worker).
- **BD**: PostgreSQL 16.
- **Docker**: **un solo** stack → `docker-compose.yml` (app `:8000` + `asistencia_db`).
  No existe `compose_prueba.yml`; **no recrear un segundo compose**.
- Idioma de UI, mensajes de error y commits: **español**.

### Estructura clave

| Archivo | Qué contiene |
|---|---|
| `app/main.py` | Todo el backend: endpoints, validaciones, pagos, migraciones |
| `app/models.py` | Modelos SQLAlchemy (incl. `Asistencia.monto_pagado`) |
| `app/schemas.py` | Pydantic in/out |
| `app/pagos.py` | Cálculo `bruto / descuento / neto` |
| `app/static/js/app.js` | Toda la lógica de la SPA (escáner, selector, pagos, etc.) |
| `app/templates/index.html` | Markup + modales (`modalSelectorEvento`, etc.) |
| `test_docker.py` | Suite de integración **no destructiva** (baseline: **55 OK**) |
| `AGENTS.md` / `CLAUDE.md` | Instrucciones para agentes (mantener sincronizadas) |

---

## 2. Producción (dato crítico)

| | |
|---|---|
| **URL del usuario** | **https://asistencia.jdanielpv.qd.je** |
| URL técnica (Fly.io) | https://asistencias-de-docentes-con-qr.fly.dev |
| App Fly | `asistencias-de-docentes-con-qr`, región `gru` |
| BD Fly | cluster `asistencia-docente-db` |
| Último deploy | 2026-12-02, commit `78eaf69` |

### Cómo se despliega

1. `git commit` + `git push origin main` (el workflow `fly-deploy.yml` *debería* desplegar solo,
   pero **no tiene el secreto `FLY_API_TOKEN`** → hoy **no funciona**).
2. **Deploy manual** (lo que se ha usado siempre):
   ```powershell
   flyctl deploy --remote-only --app asistencias-de-docentes-con-qr --image-label asistencia-<commit>
   ```
3. **Verificar** que producción sirva el archivo nuevo:
   ```powershell
   python -c "import httpx,hashlib; c=httpx.get('https://asistencia.jdanielpv.qd.je/static/js/app.js',timeout=30).content; print(hashlib.md5(c.replace(b'\r\n',b'\n')).hexdigest())"
   # debe coincidir con: git show HEAD:app/static/js/app.js (md5 ignorando CRLF)
   ```
4. **Verificar datos intactos** (solo lectura):
   ```powershell
   python -c "
   import httpx
   B='https://asistencia.jdanielpv.qd.je'
   c=httpx.Client(base_url=B,timeout=30)
   r=c.post('/api/auth/login',json={'email':'direccion@academia.pe','password':'Directora123'})
   H={'Authorization':'Bearer '+r.json()['access_token']}
   print('docentes:',len(c.get('/api/docentes/activos',headers=H).json()))
   print('eventos:',len(c.get('/api/eventos',headers=H).json()))
   print('health:',c.get('/api/health').status_code)"
   ```
   **Baseline producción (2026-12-02): 12 docentes activos · 80 eventos · 44 asistencias 2026.**

---

## 3. ⚠️ REGLA SAGRADA: NO BORRAR NADA

**NUNCA** eliminar o reemplazar docentes, usuarios, eventos o asistencias existentes
(local ni producción). Prohibido explícitamente:

- `flyctl postgres connect` con `DELETE / TRUNCATE / DROP / ALTER`.
- `docker compose down -v` sobre stack con datos reales.
- Seeds sobre tablas que ya tienen datos.
- Resetear contraseñas sin que lo pidan expresamente.

`test_docker.py` es **no destructiva**: crea datos con sufijo único por corrida y borra
**solo lo que creó**. Inspección de producción: solo `SELECT` o login con cuenta DIRECTORA.

---

## 4. Cuentas y roles

| Rol | Permisos | Credenciales |
|---|---|---|
| `DIRECTORA` | Acceso total (pagos, docentes, usuarios) | local: `directora@academia.pe / Directora123` · prod: `direccion@academia.pe / Directora123` |
| `ADMIN` (Secretaría) | Escaneo, docentes, horarios; **no** ve pagos | local: `admin@academia.pe / Admin123` · prod: `rosa@gmail.com` |

- `POST /api/usuarios` siempre fuerza `rol=ADMIN`; crear otra `DIRECTORA` exige tocar el backend (no hacer sin pedirlo).

---

## 5. Comportamiento funcional vigente (decidido por el usuario)

Estas reglas ya están implementadas y **no se deben romper ni "mejorar" sin preguntar**:

### Eventos paralelos y escaneo QR
- **El solape de horarios está permitido** (eventos en paralelo es caso de uso válido).
- Duplicado = mismo nombre **normalizado** + misma fecha + misma hora inicio → **409** con mensaje claro.
  Serie recurrente: los duplicados se omiten en `omitidos_por_duplicado`, no rompen todo.
- Al escanear con varios eventos del día → **selector** de evento:
  - Lista **solo eventos abiertos** (desde el primero del día; incluye los que **aún no inician**, con etiqueta "Aún no inicia").
  - **Nunca** mostrar opciones "finalizado/terminado/cerrado".
  - Si **todos** los eventos del día cerraron → aviso *"Eventos cerrados"* y **no** se registra.
  - Registro permitido **1–2 horas antes del inicio** (llegada anticipada → computa **PUNTUAL** a la hora de inicio).
  - Docente ya registrado en un evento que se cruza con la opción → opción marcada
    *"⚠ Cruza con otro evento donde ya asistió"* — **permitido, pero avisado** (decisión del usuario).
  - Mismo evento ya registrado → opción deshabilitada "Ya registrado".
- El escáner **refresca la lista de eventos del día en CADA escaneo**
  (`procesarEscaneo` → `GET /api/eventos?fecha=…`), así los eventos paralelos creados
  después de abrir la página aparecen al instante.
- Una vez pasada `hora_fin` el backend responde **409**.

### Pagos
- `app/pagos.py` calcula `bruto/descuento/neto`.
- Al pagar se **congela el neto** en `asistencias.monto_pagado` (cambiar tarifa u horario
  después **no** reescribe lo pagado); `anular_pago` lo limpia.
- Saldo total **nunca** negativo (`max(0, …)`).
- Lista de pagos registrados se filtra por el **periodo cubierto**, no por fecha de registro.

### Otros
- Límite `MAX_DOCENTES = 40` docentes activos (env en compose y `fly.toml`).
- Validación de duplicados: `_clave_evento()` / `evento_duplicado()` en `app/main.py`.

---

## 6. Flujo que DEBE seguir el chat para hacer cambios

1. **Leer primero** `AGENTS.md` (y este archivo) antes de tocar código o datos.
2. **Preguntar** si la petición es ambigua; no inventar funcionalidades.
3. **No tocar datos**: solo código. Si hay que inspeccionar BD → `SELECT` nada más.
4. Editar (`app/main.py`, `app/static/js/app.js`, `app/templates/index.html`, etc.).
5. **Validar antes de commitear**:
   ```powershell
   node --check app/static/js/app.js
   python -m py_compile app/main.py
   docker compose up -d --build      # si cambió backend/compose
   python test_docker.py             # debe dar 55 OK / 0 fallas (o más, si se agregaron tests)
   ```
   Ojo: si quedaron docentes de prueba de una corrida interrumpida, la suite puede fallar
   en el check de límite; verificar baseline local (3 docentes, 0 asistencias) antes de re-ejecutar.
6. **Commit en español**, convención: frase en imperativo, sin datos personales.
7. **Push a `main`** → luego **deploy manual** con `flyctl deploy --remote-only …` (ver §2).
8. **Verificar en producción**: md5 del `app.js` == HEAD + datos intactos (12 docentes / 80 eventos).
9. Recordar al usuario: **recargar la página una vez** para que el Service Worker
   (`sw.js`, `VERSION = 'asistencia-v1.3.0'`) entregue el JS nuevo.
10. **Nunca** subir `credenciales_20261122.zip` ni archivos con datos personales al repo.

---

## 7. Git

- Rama `main`; push a `main` = intento de deploy automático (hoy roto por `FLY_API_TOKEN`).
- HEAD actual: **`78eaf69`** — *"Refresca eventos del dia en cada escaneo para ver los paralelos recien creados"*.
- Historial reciente relevante:
  - `78eaf69` refresh por escaneo (solo `app.js`, +10)
  - `3918cfb` selector solo abiertos + avisos de cruce; pagos con monto congelado; un solo Docker
  - `500a643` selector de evento con eventos en paralelos; sin validación de solapamiento
- Único archivo sin trackear permitido: `credenciales_20261122.zip` (mantenerlo fuera).

---

## 8. Pendientes conocidos

- **`FLY_API_TOKEN`** como secreto en GitHub → para que los deploys automáticos funcionen
  (token de 1 año entregado en un chat anterior; el usuario aún no lo ha agregado).
- Desconteo observado (solo lectura): producción tiene **80 eventos** (15/11→26/12) frente a
  los 127 de un deploy anterior. No hay ruta de borrado masivo en el código; probable
  limpieza manual de fechas pasadas desde la UI. Si el usuario lo niega → investigar
  solo con `SELECT`.
