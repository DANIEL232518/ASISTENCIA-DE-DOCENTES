/* =========================================================================
 *  Control de Asistencia Docente · PWA (Vanilla ES6+)
 *  - Dashboard, escaneo QR (Optimistic UI), historial, programación,
 *    docentes, administrativos y exportación a Excel.
 * ========================================================================= */
'use strict';

/* ------------------------------------------------------------------ */
/* Utilidades                                                          */
/* ------------------------------------------------------------------ */
const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));

function esc(texto) {
  return String(texto ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[c]);
}

function hhmmss(valor) {
  // "2026-11-13T15:30:12.345" -> "15:30:12"  |  "16:00:00" -> "16:00:00"
  if (!valor) return '';
  const s = String(valor);
  if (s.includes('T')) return s.slice(11, 19);
  return s.length >= 8 ? s.slice(0, 8) : s.slice(0, 5);
}

function hhmm(iso) {
  if (!iso) return '';
  return String(iso).slice(0, 5);
}

function fechaLarga(iso) {
  const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  return dt.toLocaleDateString('es-PE', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
}

function fechaCorta(iso) {
  const [y, m, d] = String(iso).slice(0, 10).split('-');
  return `${d}/${m}/${y}`;
}

function hoyISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function sumarDias(iso, dias) {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  dt.setDate(dt.getDate() + dias);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

function finDeMes(iso) {
  const [y, m] = iso.split('-').map(Number);
  return `${y}-${String(m).padStart(2, '0')}-${String(new Date(y, m, 0).getDate()).padStart(2, '0')}`;
}

function minutosDe(hhmmStr) {
  const [h, m] = String(hhmmStr).split(':').map(Number);
  return (h || 0) * 60 + (m || 0);
}

/** Valor de un <input type="time"> normalizado a "HH:MM" (algunos navegadores
 *  devuelven "HH:MM:SS" y al concatenar ":00" se generaría un valor inválido). */
function valorHora(sel) {
  const v = String($(sel).value || '').trim();
  return v.length >= 5 ? v.slice(0, 5) : v;
}

function toast(mensaje, tipo = 'info', ms = 3800) {
  const cont = $('#toasts');
  if (!cont) return;
  const estilos = {
    info: 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900',
    ok: 'bg-emerald-600 text-white',
    error: 'bg-rose-600 text-white',
    warn: 'bg-amber-500 text-slate-900',
  }[tipo] || 'bg-slate-900 text-white';
  const el = document.createElement('div');
  el.className = `pointer-events-auto max-w-md animate-pop rounded-xl px-4 py-3 text-sm font-semibold shadow-lg ${estilos}`;
  el.textContent = mensaje;
  cont.appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .3s, transform .3s';
    el.style.opacity = '0';
    el.style.transform = 'translateY(-8px)';
    setTimeout(() => el.remove(), 320);
  }, ms);
}

/* ------------------------------------------------------------------ */
/* Cliente HTTP                                                        */
/* ------------------------------------------------------------------ */
const SESION_KEY = 'asistencia_sesion';
let TOKEN = null;
let USER = null;

function leerSesion() {
  try {
    const raw = localStorage.getItem(SESION_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || !data.token) return null;
    return data;
  } catch (e) {
    return null;
  }
}

function guardarSesion(token, usuario) {
  TOKEN = token;
  USER = usuario;
  try {
    localStorage.setItem(SESION_KEY, JSON.stringify({ token, usuario }));
  } catch (e) {
    /* Navegación privada / almacenamiento bloqueado: la sesión vive en memoria. */
  }
}

function cerrarSesion(redirigir = true) {
  TOKEN = null;
  USER = null;
  try {
    localStorage.removeItem(SESION_KEY);
  } catch (e) {}
  if (redirigir) window.location.href = '/logout';
}

async function api(ruta, opciones = {}) {
  const headers = {};
  if (TOKEN) headers.Authorization = `Bearer ${TOKEN}`;
  let body;
  if (opciones.form) {
    body = opciones.form;
  } else if (opciones.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opciones.body);
  }
  const resp = await fetch(ruta, { method: opciones.method || 'GET', headers, body });
  const tipo = resp.headers.get('content-type') || '';
  let data = null;
  if (tipo.includes('application/json')) {
    data = await resp.json().catch(() => null);
  } else if (opciones.blob) {
    data = await resp.blob();
  } else {
    data = await resp.text();
  }
  if (!resp.ok) {
    let detalle = (data && (data.detail || data.message)) || `Error ${resp.status}`;
    if (Array.isArray(detalle)) {
      // Errores de validación de FastAPI: se aplanan a texto legible.
      detalle = detalle
        .map((d) => (d && d.msg ? String(d.msg).replace(/^Value error,\s*/, '') : ''))
        .filter(Boolean)
        .join(' · ') || 'Solicitud rechazada';
    }
    // Un 401 en el propio login NO es una sesión expirada: es una contraseña
    // incorrecta y la pantalla de login debe mostrar el mensaje, no redirigir.
    const esLogin = ruta === '/api/auth/login';
    if (resp.status === 401 && !esLogin && location.pathname !== '/login') {
      cerrarSesion();
    }
    const err = new Error(typeof detalle === 'string' ? detalle : 'Solicitud rechazada');
    err.status = resp.status;
    throw err;
  }
  return data;
}

/* ------------------------------------------------------------------ */
/* Tema claro / oscuro                                                 */
/* ------------------------------------------------------------------ */
function pintarTema(oscuro) {
  document.documentElement.classList.toggle('dark', oscuro);
  // La barra del navegador/PWA también sigue al tema
  const meta = $('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', oscuro ? '#0f172a' : '#ffffff');
  const btn = $('#temaToggle');
  if (btn) {
    btn.setAttribute('aria-pressed', oscuro ? 'true' : 'false');
    btn.title = oscuro ? 'Cambiar a tema claro' : 'Cambiar a tema oscuro';
  }
}

function temaGuardado() {
  // Claro (verde) por defecto: el oscuro solo se respeta si fue elegido explícitamente.
  try {
    const t = localStorage.getItem('tema');
    if (t === 'dark') return true;
    if (t === 'light') return false;
  } catch (e) {}
  return false;
}

let _temaListo = false;

function iniciarTema() {
  // Idempotente: solo engancha el botón una vez por carga.
  if (_temaListo) return;
  const btn = $('#temaToggle');
  if (!btn) return;
  _temaListo = true;

  pintarTema(document.documentElement.classList.contains('dark'));
  btn.addEventListener('click', () => {
    const oscuro = !document.documentElement.classList.contains('dark');
    pintarTema(oscuro);
    try { localStorage.setItem('tema', oscuro ? 'dark' : 'light'); } catch (e) {}
  });
}

/* ------------------------------------------------------------------ */
/* Sonido de confirmación                                              */
/* ------------------------------------------------------------------ */
let _audioCtx = null;
function audioCtx() {
  if (!_audioCtx) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    _audioCtx = new Ctx();
  }
  if (_audioCtx.state === 'suspended') _audioCtx.resume().catch(() => {});
  return _audioCtx;
}

function beep(ok = true) {
  const ctx = audioCtx();
  if (!ctx) return;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = 'sine';
  osc.frequency.value = ok ? 988 : 240;
  const t = ctx.currentTime;
  gain.gain.setValueAtTime(0.0001, t);
  gain.gain.exponentialRampToValueAtTime(ok ? 0.18 : 0.22, t + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, t + (ok ? 0.20 : 0.42));
  osc.connect(gain).connect(ctx.destination);
  osc.start(t);
  osc.stop(t + (ok ? 0.24 : 0.46));
}

/* ------------------------------------------------------------------ */
/* Página de LOGIN                                                     */
/* ------------------------------------------------------------------ */
function iniciarLogin() {
  const form = $('#formLogin');
  if (!form) return;
  const existente = leerSesion();
  if (existente) {
    window.location.href = '/';
    return;
  }

  $('#verPassword').addEventListener('click', () => {
    const inp = $('#password');
    inp.type = inp.type === 'password' ? 'text' : 'password';
    $('#verPassword').textContent = inp.type === 'password' ? 'Ver' : 'Ocultar';
  });

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const btn = $('#btnLogin');
    const errBox = $('#loginError');
    errBox.classList.add('hidden');
    btn.disabled = true;
    btn.textContent = 'Ingresando…';
    try {
      const data = await api('/api/auth/login', {
        method: 'POST',
        body: { email: $('#email').value.trim(), password: $('#password').value },
      });
      guardarSesion(data.access_token, data.usuario);
      window.location.href = '/';
    } catch (e) {
      errBox.textContent = e.message;
      errBox.classList.remove('hidden');
      beep(false);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Ingresar';
    }
  });
}

/* ==================================================================== */
/* APP                                                                  */
/* ==================================================================== */
const state = {
  docentes: [],
  docentesTodos: [],
  credenciales: [],
  eventoActivo: null,
  eventosHoy: [],
  escaneosSesion: [],
  escaneados: new Set(),
  vista: 'dashboard',
  escaneando: false,
  docentesTab: 'fichas',
};

const VISTAS = [
  'dashboard',
  'escanear',
  'historial',
  'pagos',
  'programar',
  'docentes',
  'usuarios',
  'academico',
  'reportes-academicos',
  'portal-alumnos',
  'portal-escanear',
  'portal-examenes',
];

// Un solo panel académico: el programa se elige dentro de la vista.
const ES_VISTA_PROGRAMA = (v) => v === 'academico';

// Límite de docentes activos. Debe coincidir con MAX_DOCENTES_ACTIVOS del backend
// (app/models.py). Se centraliza aquí para no repetir el número en la UI.
const MAX_DOCENTES = 40;

const esDirectora = () => !!USER && USER.rol === 'DIRECTORA';
const esDocente = () => !!USER && USER.rol === 'DOCENTE';
const esDireccionOAdmin = () => !!USER && (USER.rol === 'DIRECTORA' || USER.rol === 'ADMIN');

function iniciarApp() {
  const shell = $('#view-dashboard');
  if (!shell) return;

  const sesion = leerSesion();
  if (!sesion) {
    window.location.href = '/login';
    return;
  }
  TOKEN = sesion.token;
  USER = sesion.usuario || { nombre: 'Usuario', rol: 'ADMIN' };

  pintarUsuario();
  aplicarPermisos();
  enlazarNavegacion();
  enlazarAcciones();

  api('/api/auth/me')
    .then((u) => {
      const cambioRol = !USER || USER.rol !== u.rol;
      USER = u;
      guardarSesion(TOKEN, u);
      pintarUsuario();
      aplicarPermisos();
      if (cambioRol) enrutar();
    })
    .catch(() => {});

  enrutar();
}

const ETIQUETAS_ROL = { DIRECTORA: 'Dirección', ADMIN: 'Secretaría', DOCENTE: 'Docente' };

function etiquetaRol(rol) {
  return ETIQUETAS_ROL[rol] || rol || '—';
}

function pintarUsuario() {
  $('#userNombre').textContent = USER.nombre || '—';
  $('#userRol').textContent = etiquetaRol(USER.rol);
  $('#userAvatar').textContent = (USER.nombre || 'U').trim().slice(0, 1).toUpperCase();
}

function aplicarPermisos() {
  const directora = esDirectora();
  const dirOAdmin = esDireccionOAdmin();
  const docente = esDocente();
  $$('[data-solo-directora]').forEach((el) => {
    if (directora) el.removeAttribute('hidden');
    else el.setAttribute('hidden', 'hidden');
  });
  $$('[data-solo-direccion-admin]').forEach((el) => {
    if (dirOAdmin) el.removeAttribute('hidden');
    else el.setAttribute('hidden', 'hidden');
  });
  $$('[data-solo-docente]').forEach((el) => {
    if (docente) el.removeAttribute('hidden');
    else el.setAttribute('hidden', 'hidden');
  });
}

const NAV_GRUPOS = {
  asistencia: ['escanear', 'historial', 'programar'],
  gestion: ['docentes', 'pagos', 'usuarios'],
};

function cerrarTodosMenus(excepto = null) {
  $$('details.menu-dropdown[open]').forEach((d) => {
    if (d !== excepto) d.removeAttribute('open');
  });
}

function posicionarMenuDesplegable(detailsEl) {
  const summary = detailsEl.querySelector('summary');
  const panel = detailsEl.querySelector('.menu-dropdown-panel');
  if (!summary || !panel) return;
  panel.style.position = 'fixed';
  panel.style.left = '0px';
  panel.style.top = '0px';
  const origin = panel.getBoundingClientRect();
  const rect = summary.getBoundingClientRect();
  const pw = panel.offsetWidth || 200;
  const ph = panel.offsetHeight || 120;
  let left = rect.right - pw;
  if (left < 8) left = Math.max(8, rect.left);
  if (left + pw > window.innerWidth - 8) left = Math.max(8, window.innerWidth - pw - 8);
  let top = rect.bottom + 6;
  if (top + ph > window.innerHeight - 10 && rect.top - ph - 6 > 8) {
    top = rect.top - ph - 6;
  }
  panel.style.left = `${Math.round(left - origin.left)}px`;
  panel.style.top = `${Math.round(top - origin.top)}px`;
}

function inicializarMenusDesplegables() {
  document.addEventListener(
    'toggle',
    (ev) => {
      const target = ev.target;
      if (!target || !target.matches || !target.matches('details.menu-dropdown')) return;
      if (target.open) {
        cerrarTodosMenus(target);
        requestAnimationFrame(() => posicionarMenuDesplegable(target));
      }
    },
    true
  );
  document.addEventListener('click', (ev) => {
    const item = ev.target.closest('details.menu-dropdown .menu-item, details.menu-dropdown .menu-item-danger');
    if (item) {
      const parent = item.closest('details.menu-dropdown');
      if (parent) parent.removeAttribute('open');
      return;
    }
    if (!ev.target.closest('details.menu-dropdown')) {
      cerrarTodosMenus();
    }
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') cerrarTodosMenus();
  });
  window.addEventListener('scroll', () => cerrarTodosMenus(), true);
  window.addEventListener('resize', () => cerrarTodosMenus());
}

function enlazarNavegacion() {
  $$('[data-nav]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const destino = btn.dataset.nav;
      if (location.hash === `#/${destino}`) enrutar();
      else location.hash = `#/${destino}`;
    });
  });
  $$('[data-nav-group]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const grupo = btn.dataset.navGroup;
      const vistas = NAV_GRUPOS[grupo] || [];
      const destino = vistas.includes(state.vista) ? state.vista : vistas[0];
      if (!destino) return;
      if (location.hash === `#/${destino}`) enrutar();
      else location.hash = `#/${destino}`;
    });
  });
  inicializarMenusDesplegables();
  window.addEventListener('hashchange', enrutar);
  $('#btnSalir').addEventListener('click', () => cerrarSesion());
}

function mostrarVista(vista) {
  cerrarTodosMenus();
  const secObjetivo = ES_VISTA_PROGRAMA(vista) ? 'programa' : vista;
  const vistos = new Set();
  VISTAS.forEach((v) => {
    const id = ES_VISTA_PROGRAMA(v) ? 'programa' : v;
    if (vistos.has(id)) return;
    vistos.add(id);
    const sec = $(`#view-${id}`);
    if (!sec) return;
    const activa = id === secObjetivo;
    sec.classList.toggle('view-active', activa);
    sec.classList.toggle('view', !activa);
  });
  const navActivo = vista;
  $$('[data-nav]').forEach((btn) => {
    const activo = btn.dataset.nav === navActivo;
    if (btn.classList.contains('nav-pill')) {
      btn.classList.toggle('nav-pill-active', activo);
    } else if (btn.classList.contains('subnav-link')) {
      btn.classList.toggle('subnav-link-active', activo);
    }
  });
  $$('[data-nav-group]').forEach((btn) => {
    const vistas = NAV_GRUPOS[btn.dataset.navGroup] || [];
    btn.classList.toggle('nav-pill-active', vistas.includes(navActivo));
  });
  const subAsist = $('#subnavAsistencia');
  if (subAsist) {
    const mostrar = !esDocente() && NAV_GRUPOS.asistencia.includes(navActivo);
    if (mostrar) subAsist.removeAttribute('hidden');
    else subAsist.setAttribute('hidden', 'hidden');
  }
  const subGest = $('#subnavGestion');
  if (subGest) {
    const mostrar = esDirectora() && NAV_GRUPOS.gestion.includes(navActivo);
    if (mostrar) subGest.removeAttribute('hidden');
    else subGest.setAttribute('hidden', 'hidden');
  }
  state.vista = vista;
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function enrutar() {
  const vista = (location.hash.replace('#/', '') || (esDocente() ? 'portal-alumnos' : 'dashboard')).split('?')[0];
  // Enlaces históricos (#/matematicas, #/neurokids) siguen funcionando: ahora
  // abren el único panel académico con el programa elegido.
  let destino;
  if (vista === 'matematicas' || vista === 'neurokids') {
    if (window.Academico && window.Academico.setPrograma) {
      window.Academico.setPrograma(vista.toUpperCase());
    }
    destino = 'academico';
  } else if (vista === 'credenciales') {
    // Legacy: las credenciales ahora son una pestaña dentro de Docentes.
    destino = 'docentes';
    state.docentesTab = 'credenciales';
  } else if (vista === 'vacantes' || vista === 'estudiantes') {
    destino = 'academico';
    if (window.Academico && window.Academico.setSubtab) window.Academico.setSubtab(vista);
  } else {
    destino = VISTAS.includes(vista) ? vista : (esDocente() ? 'portal-alumnos' : 'dashboard');
  }

  if (esDocente() && !destino.startsWith('portal-')) {
    destino = 'portal-alumnos';
  } else if (!esDocente() && destino.startsWith('portal-')) {
    destino = 'dashboard';
  }

  if (destino !== 'escanear') Scanner.detener();
  if (destino !== 'portal-escanear' && window.Academico && window.Academico.detenerEscaner) {
    window.Academico.detenerEscaner();
  }

  mostrarVista(destino);
  try {
    if (destino === 'dashboard') await cargarDashboard();
    else if (destino === 'escanear') await cargarEscaner();
    else if (destino === 'historial') await cargarHistorial();
    else if (destino === 'pagos') await cargarPagos();
    else if (destino === 'programar') await cargarProgramacion();
    else if (destino === 'docentes') await cargarDocentes();
    else if (destino === 'academico' && window.Academico && window.Academico.enrutar) {
      await window.Academico.enrutar('academico');
    }
    else if (destino === 'usuarios') await cargarUsuarios();
    else if (window.Academico && window.Academico.enrutar) await window.Academico.enrutar(destino);
  } catch (e) {
    toast(e.message, 'error');
  }
}

/* ------------------------------------------------------------------ */
/* Dashboard                                                           */
/* ------------------------------------------------------------------ */
async function cargarDashboard() {
  const d = await api('/api/dashboard');
  state.eventoActivo = d.evento_activo;
  state.eventosHoy = d.eventos_hoy || [];

  $('#dashSaludo').textContent = `Hola, ${(d.usuario.nombre || '').split(' ')[0] || 'bienvenido'}`;
  $('#dashFecha').textContent = fechaLarga(d.fecha);
  $('#statDocentes').textContent = d.total_docentes_activos;
  $('#statAsistencias').textContent = d.asistencias_hoy;
  $('#statPuntuales').textContent = d.puntuales_hoy;
  $('#statTardanzas').textContent = d.tardanzas_hoy;

  const caja = $('#dashEventoActivo');
  const badge = $('#dashEventoBadge');

  if (d.evento_activo) {
    const ev = d.evento_activo;
    badge.textContent = 'En curso';
    badge.className = 'badge-puntual';
    caja.innerHTML = `
      <p class="text-lg font-bold text-slate-900 dark:text-white">${esc(ev.titulo)}</p>
      <p class="text-sm font-medium text-slate-500 dark:text-slate-400">
        ${hhmm(ev.hora_inicio)} – ${hhmm(ev.hora_fin)} · tolerancia ${ev.tolerancia_minutos} min
      </p>
      <div class="flex flex-wrap gap-2 pt-1">
        <span class="badge-neutral">${esc(ev.es_espontaneo ? 'Espontáneo' : 'Programado')}</span>
        <span class="badge-neutral">${d.asistencias_hoy} registros hoy</span>
      </div>`;
  } else if (d.proximo_evento) {
    const ev = d.proximo_evento;
    badge.textContent = 'Próximo';
    badge.className = 'badge-tardanza';
    caja.innerHTML = `
      <p class="text-lg font-bold text-slate-900 dark:text-white">${esc(ev.titulo)}</p>
      <p class="text-sm font-medium text-slate-500 dark:text-slate-400">
        Inicia a las ${hhmm(ev.hora_inicio)} · tolerancia ${ev.tolerancia_minutos} min
      </p>
      <p class="text-xs font-medium text-amber-600 dark:text-amber-400">
        Los docentes que lleguen antes se computan como PUNTUALES a la hora de inicio.
      </p>`;
  } else {
    badge.textContent = 'Sin evento';
    badge.className = 'badge-neutral';
    caja.innerHTML = `
      <p class="text-sm font-medium text-slate-500 dark:text-slate-400">
        No hay bloques horarios activos ni programados para hoy.
      </p>
      <button data-nav="programar" class="btn-soft mt-2 w-full">Programar un horario</button>`;
    $$('[data-nav]', caja).forEach((b) => b.addEventListener('click', () => (location.hash = `#/${b.dataset.nav}`)));
  }

  const lista = $('#dashEventosHoy');
  if (!state.eventosHoy.length) {
    lista.innerHTML = `<p class="text-sm text-slate-400">Sin programación para hoy.</p>`;
  } else {
    lista.innerHTML = state.eventosHoy
      .map(
        (ev) => `
      <div class="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-800">
        <div class="min-w-0">
          <p class="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">${esc(ev.titulo)}</p>
          <p class="text-xs text-slate-500 dark:text-slate-400">${hhmm(ev.hora_inicio)} – ${hhmm(ev.hora_fin)} · tol. ${ev.tolerancia_minutos} min</p>
        </div>
        <span class="${ev.es_espontaneo ? 'badge-tardanza' : 'badge-neutral'}">${ev.es_espontaneo ? 'Espontáneo' : 'Programado'}</span>
      </div>`
      )
      .join('');
  }
}

/* ------------------------------------------------------------------ */
/* Escaneo QR                                                          */
/* ------------------------------------------------------------------ */
async function cargarEscaner() {
  const [docentes, evento, eventosHoy] = await Promise.all([
    api('/api/docentes/activos'),
    api('/api/eventos/activo').catch(() => null),
    api(`/api/eventos?fecha=${hoyISO()}`).catch(() => []),
  ]);
  state.docentes = docentes;
  state.eventoActivo = evento;
  state.eventosHoy = Array.isArray(eventosHoy) ? eventosHoy : [];
  pintarBarraEvento();
  pintarRecientes();
}

/** Eventos activos de hoy cuyo bloque horario contiene el momento actual. */
function eventosEnCurso() {
  const ahora = new Date();
  const minAhora = ahora.getHours() * 60 + ahora.getMinutes();
  return (state.eventosHoy || []).filter((ev) => {
    const ini = minutosDe(hhmm(ev.hora_inicio));
    const fin = minutosDe(hhmm(ev.hora_fin));
    return minAhora >= ini && minAhora < fin;
  });
}

/** Eventos de hoy, ordenados desde el primero del día (el que aún no inicia incluido). */
function eventosDelDia() {
  const enCursoIds = new Set(eventosEnCurso().map((e) => e.id));
  const minAhora = new Date().getHours() * 60 + new Date().getMinutes();
  return [...(state.eventosHoy || [])]
    .sort((a, b) => {
      const cmp = minutosDe(hhmm(a.hora_inicio)) - minutosDe(hhmm(b.hora_inicio));
      return cmp !== 0 ? cmp : a.id - b.id;
    })
    .map((ev) => ({
      ...ev,
      _enCurso: enCursoIds.has(ev.id),
      _cerrado: minAhora >= minutosDe(hhmm(ev.hora_fin)),
    }));
}

/** Eventos de hoy que faltan por cerrarse (incluye los que aún no inician). */
function eventosAbiertos() {
  return eventosDelDia().filter((ev) => !ev._cerrado);
}

function pintarBarraEvento() {
  const caja = $('#scanEventoInfo');
  const ev = state.eventoActivo;
  const enCurso = eventosEnCurso();
  const delDia = eventosDelDia();
  if (delDia.length > 1) {
    const abiertos = delDia.filter((x) => !x._cerrado).length;
    caja.innerHTML = `
      <span class="badge-tardanza">${delDia.length} eventos hoy${
        abiertos < delDia.length ? ` · ${abiertos} abiertos` : ''
      }</span>
      <span class="ml-2 text-xs font-medium">Al escanear se te pedirá elegir en cuál registrar.</span>`;
    return;
  }
  if (enCurso.length > 1) {
    caja.innerHTML = `
      <span class="badge-tardanza">${enCurso.length} eventos en paralelo</span>
      <span class="ml-2 text-xs font-medium">Al escanear podrás elegir en cuál registrar.</span>`;
    return;
  }
  if (delDia.length === 1 && delDia[0]._cerrado) {
    const e = delDia[0];
    caja.innerHTML = `
      <span class="font-bold text-slate-800 dark:text-slate-100">${esc(e.titulo)}</span>
      <span class="ml-1">· ${hhmm(e.hora_inicio)}–${hhmm(e.hora_fin)}</span>
      <span class="ml-2 badge-neutral">Cerrado</span>
      <span class="ml-2 text-xs font-medium">Ya no admite ingresos.</span>`;
    return;
  }
  if (!ev) {
    caja.innerHTML = `
      <span class="badge-tardanza">Sin bloque activo</span>
      <span class="ml-2 text-xs font-medium">Programa un horario antes de escanear.</span>`;
    return;
  }
  caja.innerHTML = `
    <span class="font-bold text-slate-800 dark:text-slate-100">${esc(ev.titulo)}</span>
    <span class="ml-1">· ${hhmm(ev.hora_inicio)}–${hhmm(ev.hora_fin)} · tol. ${ev.tolerancia_minutos} min</span>
    <span class="ml-2 badge-neutral">${state.docentes.length} docentes en memoria</span>`;
}

function pintarRecientes() {
  const caja = $('#scanRecientes');
  const vacio = $('#scanRecientesVacio');
  const total = state.escaneosSesion.length;
  $('#scanContador').textContent = `${total} registro${total === 1 ? '' : 's'}`;
  if (!total) {
    caja.innerHTML = '';
    vacio.hidden = false;
    return;
  }
  vacio.hidden = true;
  caja.innerHTML = state.escaneosSesion
    .slice(0, 8)
    .map(
      (r) => `
    <div class="flex items-center gap-3 rounded-xl border border-slate-200 p-2 dark:border-slate-800">
      <img src="${esc(r.foto || '/static/img/icon-192.png')}" alt="" class="h-10 w-10 rounded-lg object-cover" onerror="this.style.visibility='hidden'" />
      <div class="min-w-0 flex-1">
        <p class="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">${esc(r.nombre)}</p>
        <p class="text-xs text-slate-500 dark:text-slate-400">${esc(r.hora)} · computable ${esc(r.computable)}</p>
      </div>
      <span class="${r.estado === 'TARDANZA' ? 'badge-tardanza' : 'badge-puntual'}">${esc(r.estado)}</span>
    </div>`
    )
    .join('');
}

function extraerToken(texto) {
  const txt = String(texto || '').trim();
  const m = txt.match(/token=([A-Za-z0-9-]+)/i);
  if (m) return m[1].toUpperCase();
  const solo = txt.match(/(DOC-[A-Z0-9]+)/i);
  if (solo) return solo[1].toUpperCase();
  return txt.toUpperCase();
}

/** Cálculo local (Optimistic UI): idéntico a la regla del backend. */
function calcularLocal(evento, ahora = new Date()) {
  const ahoraSeg = ahora.getHours() * 3600 + ahora.getMinutes() * 60 + ahora.getSeconds();
  const iniSeg = minutosDe(hhmm(evento.hora_inicio)) * 60;
  const tol = Number(evento.tolerancia_minutos || 0) * 60;
  const reloj = `${String(ahora.getHours()).padStart(2, '0')}:${String(ahora.getMinutes()).padStart(2, '0')}:${String(
    ahora.getSeconds()
  ).padStart(2, '0')}`;
  if (ahoraSeg < iniSeg) {
    return { computable: `${hhmm(evento.hora_inicio)}:00`, estado: 'PUNTUAL', anticipado: true };
  }
  if (ahoraSeg <= iniSeg + tol) {
    return { computable: reloj, estado: 'PUNTUAL', anticipado: false };
  }
  return { computable: reloj, estado: 'TARDANZA', anticipado: false };
}

function mostrarTarjetaEscaneo({ docente, calculo, extra = null, estadoTarjeta = 'optimista' }) {
  const caja = $('#scanResultado');
  const foto = extra?.docente_foto || docente.foto_path || '/static/img/icon-192.png';
  const badge = calculo.estado === 'TARDANZA' ? 'badge-tardanza' : 'badge-puntual';
  const borde =
    estadoTarjeta === 'error'
      ? 'border-rose-400 bg-rose-50 dark:bg-rose-950/80'
      : estadoTarjeta === 'duplicado'
      ? 'border-amber-400 bg-amber-50 dark:bg-amber-950/80'
      : 'border-emerald-400 bg-white/95 dark:bg-slate-900/95';

  caja.className = `absolute inset-x-3 bottom-3 z-20 animate-pop rounded-2xl border-2 ${borde} p-3 shadow-2xl`;
  caja.classList.remove('hidden');
  caja.innerHTML = `
    <div class="flex items-center gap-3">
      <img src="${esc(foto)}" alt="" class="h-20 w-20 shrink-0 rounded-xl object-cover ring-2 ring-emerald-500/40"
           onerror="this.src='/static/img/icon-192.png'" />
      <div class="min-w-0 flex-1">
        <p class="truncate text-base font-extrabold text-slate-900 dark:text-white">${esc(docente.nombre_completo)}</p>
        <p class="truncate text-xs font-medium text-slate-500 dark:text-slate-400">${esc(docente.especialidad || 'Docente')}</p>
        <div class="mt-1 flex flex-wrap items-center gap-2">
          <span class="${badge}">${esc(calculo.estado)}</span>
          <span class="text-xs font-semibold text-slate-600 dark:text-slate-300">Computable ${esc(calculo.computable)}</span>
        </div>
        <p class="mt-1 text-[11px] font-medium ${
          estadoTarjeta === 'error' ? 'text-rose-600 dark:text-rose-300' : 'text-slate-500 dark:text-slate-400'
        }">${esc(
          estadoTarjeta === 'optimista'
            ? calculo.anticipado
              ? 'Llegada anticipada: se computa a la hora de inicio. Registrando…'
              : 'Registrando en el servidor…'
            : estadoTarjeta === 'ok'
            ? '✔ Asistencia registrada correctamente.'
            : ''
        )}</p>
      </div>
    </div>`;

  clearTimeout(mostrarTarjetaEscaneo._t);
  mostrarTarjetaEscaneo._t = setTimeout(() => {
    caja.classList.add('hidden');
  }, estadoTarjeta === 'optimista' ? 6000 : 4200);
}

/**
 * Selector de evento: siempre que el día tiene más de un bloque, se elige en
 * cuál registrar. La lista contiene solo los eventos que faltan por cerrarse,
 * ordenados desde el primero del día (aunque aún no hayan iniciado).
 *
 * @param {Array} eventos   eventos abiertos a elegir
 * @param {object} docente  docente que se está registrando
 * @param {Function} callback  al confirmar: callback(eventoElegido)
 * @param {Array} registrados  ids de eventos donde el docente ya asistió hoy
 */
function mostrarSelectorEvento(eventos, docente, callback, registrados = []) {
  const modal = $('#modalSelectorEvento');
  const lista = $('#selectorEventoLista');
  const btnOk = $('#btnConfirmarEvento');
  const sub = $('#selectorEventoSub');
  if (!modal || !lista || !btnOk) return;

  const idsReg = new Set(registrados || []);
  const yaRegistrados = eventos.filter((ev) => idsReg.has(ev.id)).length;
  sub.textContent =
    `Hay ${eventos.length} evento${eventos.length === 1 ? '' : 's'} abierto${eventos.length === 1 ? '' : 's'} hoy. ` +
    `¿En cuál registrar el ingreso de ${docente.nombre_completo}?` +
    (yaRegistrados === eventos.length
      ? ' Ya está registrado en todos: solo puedes corregir desde Historial.'
      : '');
  let elegido = null;

  lista.innerHTML = eventos
    .map((ev) => {
      const minAhora = new Date().getHours() * 60 + new Date().getMinutes();
      const ini = minutosDe(hhmm(ev.hora_inicio));
      const fin = minutosDe(hhmm(ev.hora_fin));
      const estado = ev._enCurso
        ? '<span class="badge-tardanza">En curso</span>'
        : minAhora < ini
        ? '<span class="badge-neutral">Aún no inicia</span>'
        : '<span class="badge-neutral">Programado</span>';
      // ¿Ya asistió a este evento, o a otro que se cruza con este?
      const yaEste = idsReg.has(ev.id);
      const cruza = !yaEste && [...idsReg].some((id) => {
        const otro = (state.eventosHoy || []).find((e) => e.id === id);
        if (!otro) return false;
        const oIni = minutosDe(hhmm(otro.hora_inicio));
        const oFin = minutosDe(hhmm(otro.hora_fin));
        return ini < oFin && oIni < fin;
      });
      const aviso = yaEste
        ? '<span class="badge-neutral">Ya registrado</span>'
        : cruza
        ? '<span class="badge-tardanza" title="Ya asistió a otro evento que se cruza con este; el pago sumaría ambas horas.">⚠ Cruza con otro evento donde ya asistió</span>'
        : '';
      return `
    <label class="flex ${yaEste ? 'cursor-not-allowed opacity-50' : 'cursor-pointer'} items-start gap-3 rounded-xl border border-slate-200 p-3 ${
        yaEste ? '' : 'hover:border-emerald-500 hover:bg-emerald-50/50'
      } dark:border-slate-800 ${yaEste ? '' : 'dark:hover:border-emerald-700 dark:hover:bg-emerald-950/30'}">
      <input type="radio" name="selectorEvento" value="${ev.id}" class="mt-1 h-4 w-4 shrink-0 accent-emerald-600" ${
        yaEste ? 'disabled' : ''
      } />
      <span class="min-w-0 flex-1">
        <span class="block truncate text-sm font-bold text-slate-800 dark:text-slate-100">${esc(ev.titulo)}</span>
        <span class="mt-0.5 block text-xs font-medium text-slate-500 dark:text-slate-400">
          ${hhmm(ev.hora_inicio)} – ${hhmm(ev.hora_fin)} · tolerancia ${ev.tolerancia_minutos} min
        </span>
        <span class="mt-1 inline-flex flex-wrap gap-1">${estado}<span class="badge-neutral">${ev.es_espontaneo ? 'Espontáneo' : 'Programado'}</span>${aviso}</span>
      </span>
    </label>`;
    })
    .join('');

  btnOk.disabled = true;
  elegido = null;

  lista.querySelectorAll('input[name="selectorEvento"]').forEach((r) => {
    r.addEventListener('change', () => {
      elegido = eventos.find((e) => e.id === Number(r.value)) || null;
      btnOk.disabled = !elegido;
    });
  });

  btnOk.onclick = () => {
    if (!elegido) return;
    cerrarModal('modalSelectorEvento');
    toast(`Ingresaste a: ${elegido.titulo}`, 'ok');
    callback(elegido);
  };

  const btnCancelar = $('#btnCancelarEvento');
  // Al cancelar, `cerrarModal` libera el anti-duplicado para poder re-escanear.
  if (btnCancelar) btnCancelar.onclick = () => cerrarModal('modalSelectorEvento');

  abrirModal('modalSelectorEvento');
}

/** Aviso claro en la zona de resultado cuando el escaneo no puede continuar. */
function avisarEscaneo(titulo, detalle) {
  beep(false);
  const caja = $('#scanResultado');
  if (!caja) return;
  caja.innerHTML = `
    <div class="flex items-center gap-3">
      <div class="flex h-16 w-16 shrink-0 items-center justify-center rounded-xl bg-amber-500 text-2xl font-black text-white">!</div>
      <div class="min-w-0">
        <p class="text-base font-extrabold text-amber-700 dark:text-amber-200">${esc(titulo)}</p>
        <p class="text-xs font-medium text-amber-600 dark:text-amber-300">${esc(detalle)}</p>
      </div>
    </div>`;
}

async function procesarEscaneo(texto) {
  const token = extraerToken(texto);
  if (!token) return;

  const ahora = Date.now();
  if (procesarEscaneo._ultimo === token && ahora - (procesarEscaneo._t || 0) < 2500) return;
  procesarEscaneo._ultimo = token;
  procesarEscaneo._t = ahora;

  const docente = state.docentes.find((d) => d.qr_token === token);
  if (!docente) {
    beep(false);
    mostrarTarjetaEscaneo({
      docente: { nombre_completo: 'Código no reconocido', especialidad: token, foto_path: '' },
      calculo: { estado: 'TARDANZA', computable: hhmmss(new Date().toISOString()) },
      estadoTarjeta: 'error',
    });
    $('#scanResultado').innerHTML = `
      <div class="flex items-center gap-3">
        <div class="flex h-20 w-20 shrink-0 items-center justify-center rounded-xl bg-rose-600 text-2xl font-black text-white">!</div>
        <div class="min-w-0">
          <p class="text-base font-extrabold text-rose-700 dark:text-rose-200">Credencial no válida</p>
          <p class="text-xs font-medium text-rose-600 dark:text-rose-300">Código leído: ${esc(token)}</p>
          <p class="mt-1 text-[11px] text-rose-500">Verifica con Dirección o usa el ingreso manual.</p>
        </div>
      </div>`;
    return;
  }

  // ---- Refrescar eventos de hoy en cada escaneo: el escáner puede estar
  // abierto toda la jornada y deben verse los eventos creados/modificados
  // después de cargar la página. Solo se piden los que faltan por cerrar.
  try {
    const hoy = await api(`/api/eventos?fecha=${hoyISO()}`);
    if (Array.isArray(hoy)) state.eventosHoy = hoy;
  } catch (_) {
    // Sin red seguimos con la última lista cargada.
  }

  // ---- Varias eventos hoy → siempre preguntar, solo entre los que faltan por cerrar ----
  const delDia = eventosDelDia();
  if (delDia.length > 1) {
    // Mientras el selector esté abierto no se procesan nuevos escaneos.
    const sel = $('#modalSelectorEvento');
    if (sel && !sel.classList.contains('hidden')) return;
    const abiertos = delDia.filter((ev) => !ev._cerrado);
    if (!abiertos.length) {
      avisarEscaneo('Eventos cerrados', 'Todos los eventos de hoy ya cerraron y ya no admiten ingresos.');
      return;
    }
    // Asistencias del docente hoy: para marcar los ya registrados y los cruces.
    let registrados = [];
    try {
      const r = await api(`/api/asistencias?desde=${hoyISO()}&hasta=${hoyISO()}&docente_id=${docente.id}`);
      if (Array.isArray(r)) registrados = r.map((a) => a.evento_id);
    } catch (_) {
      registrados = [];
    }
    mostrarSelectorEvento(
      abiertos,
      docente,
      (eventoSel) => registrarEscaneo(docente, eventoSel),
      registrados
    );
    return;
  }

  // Un solo evento hoy: solo se registra si aún no ha cerrado.
  if (delDia.length === 1) {
    const ev = delDia[0];
    if (ev._cerrado) {
      avisarEscaneo('Evento cerrado', `«${ev.titulo}» cerró a las ${hhmm(ev.hora_fin)} y ya no admite ingresos.`);
      return;
    }
    await registrarEscaneo(docente, ev);
    return;
  }

  // Sin eventos hoy no hay dónde registrar.
  avisarEscaneo('Sin eventos hoy', 'No hay bloques horarios para hoy. Programa uno antes de escanear.');
}

/** Clave de duplicado por (evento, docente): permite asistir a dos eventos paralelos. */
function claveEscaneo(docente, evento) {
  return `${evento ? evento.id : 'sin-evento'}:${docente.qr_token}`;
}

/** Registro optimista + POST al servidor para un evento ya elegido. */
async function registrarEscaneo(docente, evento) {
  const token = docente.qr_token;
  const clave = claveEscaneo(docente, evento);

  // Duplicado en memoria por este evento (el servidor también lo valida).
  if (state.escaneados.has(clave)) {
    beep(false);
    mostrarTarjetaEscaneo({
      docente,
      calculo: { estado: 'PUNTUAL', computable: '—' },
      estadoTarjeta: 'duplicado',
    });
    $('#scanResultado').innerHTML = `
      <div class="flex items-center gap-3">
        <img src="${esc(docente.foto_path)}" alt="" class="h-20 w-20 shrink-0 rounded-xl object-cover opacity-60" />
        <div class="min-w-0">
          <p class="truncate text-base font-extrabold text-amber-700 dark:text-amber-200">${esc(docente.nombre_completo)}</p>
          <p class="text-xs font-bold text-amber-700 dark:text-amber-300">Ya registró su ingreso en este bloque horario.</p>
          <p class="mt-1 text-[11px] text-amber-600 dark:text-amber-300">El servidor validará el duplicado de todas formas.</p>
        </div>
      </div>`;
    return;
  }

  const calculo = evento
    ? calcularLocal(evento)
    : { computable: hhmmss(new Date().toISOString()), estado: 'PUNTUAL', anticipado: false };

  mostrarTarjetaEscaneo({ docente, calculo, estadoTarjeta: 'optimista' });
  beep(true);
  state.escaneados.add(clave);

  // ---- POST en segundo plano ----
  try {
    const res = await api('/api/asistencias/escaneo', {
      method: 'POST',
      body: { qr_token: token, evento_id: evento ? evento.id : null },
    });
    const a = res.asistencia;
    mostrarTarjetaEscaneo({
      docente: res.docente,
      calculo: { estado: a.estado, computable: hhmmss(a.hora_computable), anticipado: false },
      extra: a,
      estadoTarjeta: 'ok',
    });
    state.escaneosSesion.unshift({
      nombre: a.docente_nombre,
      foto: a.docente_foto || res.docente.foto_path,
      hora: hhmmss(a.hora_escaneo_real),
      computable: hhmmss(a.hora_computable),
      estado: a.estado,
    });
    pintarRecientes();
    mostrarAccesoAjusteSalida(a, res.evento);
  } catch (e) {
    state.escaneados.delete(clave);
    beep(false);
    if (e.status === 409) {
      mostrarTarjetaEscaneo({
        docente,
        calculo: { estado: 'PUNTUAL', computable: '—' },
        estadoTarjeta: 'duplicado',
      });
      $('#scanResultado').innerHTML = `
        <div class="flex items-center gap-3">
          <img src="${esc(docente.foto_path)}" alt="" class="h-20 w-20 shrink-0 rounded-xl object-cover opacity-60" />
          <div class="min-w-0">
            <p class="truncate text-base font-extrabold text-amber-700 dark:text-amber-200">${esc(docente.nombre_completo)}</p>
            <p class="text-xs font-bold text-amber-700 dark:text-amber-300">${esc(e.message)}</p>
          </div>
        </div>`;
      state.escaneados.add(clave);
      toast(e.message, 'warn');
    } else {
      $('#scanResultado').innerHTML = `
        <div class="flex items-center gap-3">
          <div class="flex h-20 w-20 shrink-0 items-center justify-center rounded-xl bg-rose-600 text-2xl font-black text-white">!</div>
          <div class="min-w-0">
            <p class="text-base font-extrabold text-rose-700 dark:text-rose-200">No se pudo registrar</p>
            <p class="text-xs font-medium text-rose-600 dark:text-rose-300">${esc(e.message)}</p>
          </div>
        </div>`;
      toast(e.message, 'error');
    }
  }
}

/* --------------------------- Scanner ------------------------------ */
const Scanner = {
  modo: null,
  stream: null,
  video: null,
  detector: null,
  html5: null,
  raf: null,
  ultimoFrame: 0,
  intervalo: 66, // ~15 fps

  async iniciar() {
    if (state.escaneando) return;
    const viewport = $('#scanViewport');
    $('#scanPlaceholder').hidden = true;
    audioCtx(); // desbloquea el audio en móviles

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast('Este navegador no permite acceder a la cámara. Usa HTTPS o localhost.', 'error');
      $('#scanPlaceholder').hidden = false;
      return;
    }

    // 1) Vía preferente: BarcodeDetector nativo (máxima velocidad)
    if ('BarcodeDetector' in window) {
      try {
        const soportados = await window.BarcodeDetector.getSupportedFormats();
        if (soportados.includes('qr_code')) {
          this.detector = new window.BarcodeDetector({ formats: ['qr_code'] });
          this.stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
            audio: false,
          });
          viewport.innerHTML = '';
          const video = document.createElement('video');
          video.setAttribute('playsinline', 'true');
          video.setAttribute('muted', 'true');
          video.autoplay = true;
          video.className = 'h-full w-full object-cover';
          viewport.appendChild(video);
          video.srcObject = this.stream;
          await video.play();
          this.video = video;
          this.modo = 'nativo';
          this.loopNativo();
          this.activarUI(true, 'Escaneando (nativo)');
          return;
        }
      } catch (e) {
        this.limpiarStream();
      }
    }

    // 2) Respaldo: html5-qrcode con fps 15 y qrbox 250x250
    try {
      if (typeof Html5Qrcode === 'undefined') {
        throw new Error('La librería del escáner no está disponible.');
      }
      viewport.innerHTML = '';
      const cont = document.createElement('div');
      cont.id = 'qr-reader';
      cont.className = 'h-full w-full';
      viewport.appendChild(cont);
      this.html5 = new Html5Qrcode('qr-reader', {
        verbose: false,
        experimentalFeatures: { useBarCodeDetectorIfSupported: true },
      });
      await this.html5.start(
        { facingMode: 'environment' },
        { fps: 15, qrbox: { width: 250, height: 250 }, aspectRatio: 1.0 },
        (texto) => procesarEscaneo(texto),
        () => {}
      );
      this.modo = 'html5';
      this.activarUI(true, 'Escaneando');
    } catch (e) {
      this.modo = null;
      $('#scanPlaceholder').hidden = false;
      viewport.innerHTML = '';
      this.activarUI(false, 'Detenido');
      toast('No se pudo iniciar la cámara: ' + (e.message || e), 'error');
    }
  },

  loopNativo() {
    const paso = async (ts) => {
      if (this.modo !== 'nativo') return;
      this.raf = requestAnimationFrame(paso);
      if (ts - this.ultimoFrame < this.intervalo) return;
      this.ultimoFrame = ts;
      try {
        const codigos = await this.detector.detect(this.video);
        if (codigos && codigos.length) {
          const valor = codigos[0].rawValue || '';
          if (valor) procesarEscaneo(valor);
        }
      } catch (e) {
        /* frame no válido: se ignora */
      }
    };
    this.raf = requestAnimationFrame(paso);
  },

  async detener() {
    if (!state.escaneando) return;
    if (this.raf) {
      cancelAnimationFrame(this.raf);
      this.raf = null;
    }
    if (this.html5) {
      try {
        await this.html5.stop();
        await this.html5.clear();
      } catch (e) {}
      this.html5 = null;
    }
    this.limpiarStream();
    this.modo = null;
    this.activarUI(false, 'Detenido');
  },

  limpiarStream() {
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.video) {
      this.video.srcObject = null;
      this.video = null;
    }
    const viewport = $('#scanViewport');
    if (viewport) viewport.innerHTML = '';
  },

  activarUI(activo, etiqueta) {
    state.escaneando = activo;
    $('#scanEstado').textContent = etiqueta;
    $('#scanEstado').className = activo ? 'badge-puntual' : 'badge-neutral';
    $('#scanStart').disabled = activo;
    $('#scanStop').disabled = !activo;
    $('#scanPlaceholder').hidden = activo;
  },
};

/* ------------------------------------------------------------------ */
/* Historial                                                           */
/* ------------------------------------------------------------------ */
function rangoActivo() {
  return { desde: $('#fDesde').value, hasta: $('#fHasta').value };
}

async function cargarHistorial() {
  if (!$('#fDesde').value) {
    $('#fDesde').value = hoyISO();
    $('#fHasta').value = hoyISO();
  }
  await llenarSelectDocentes();
  await consultarHistorial();
}

async function llenarSelectDocentes() {
  const select = $('#fDocente');
  if (!select) return;
  const seleccionado = select.value;
  try {
    const docentes = await api('/api/docentes?incluir_inactivos=true');
    state.docentesTodos = docentes;
    select.innerHTML =
      '<option value="">Todos los docentes</option>' +
      docentes
        .map((d) => `<option value="${d.id}">${esc(d.nombre_completo || `${d.apellidos}, ${d.nombres}`)}</option>`)
        .join('');
    // Si el filtro aplicado apuntaba a un docente que sigue existiendo, se conserva.
    if (seleccionado && docentes.some((d) => String(d.id) === String(seleccionado))) {
      select.value = seleccionado;
    }
    select.dataset.listado = '1';
  } catch (e) {
    /* silencioso: se reintenta en la siguiente consulta */
  }
}

async function consultarHistorial() {
  const { desde, hasta } = rangoActivo();
  const params = new URLSearchParams();
  if (desde) params.set('desde', desde);
  if (hasta) params.set('hasta', hasta);
  if ($('#fDocente').value) params.set('docente_id', $('#fDocente').value);

  const registros = await api(`/api/asistencias?${params.toString()}`);
  const tbody = $('#histTabla');
  $('#histVacio').hidden = registros.length > 0;
  $('#hTotal').textContent = registros.length;
  $('#hPuntuales').textContent = registros.filter((r) => r.estado === 'PUNTUAL').length;
  $('#hTardanzas').textContent = registros.filter((r) => r.estado === 'TARDANZA').length;

  tbody.innerHTML = registros
    .map(
      (r) => `
    <tr>
      <td class="td font-bold tabular-nums">${r.n_llegada}</td>
      <td class="td whitespace-nowrap">${fechaCorta(r.fecha)}</td>
      <td class="td">${esc(r.evento_titulo)}</td>
      <td class="td">
        <div class="flex items-center gap-2">
          <img src="${esc(r.docente_foto)}" alt="" class="h-8 w-8 rounded-lg object-cover"
               onerror="this.style.visibility='hidden'" />
          <div class="min-w-0">
            <p class="truncate font-semibold text-slate-800 dark:text-slate-100">${esc(r.docente_nombre)}</p>
            <p class="truncate text-xs text-slate-400">${esc(r.docente_especialidad || '')}</p>
          </div>
        </div>
      </td>
      <td class="td tabular-nums">${hhmmss(r.hora_escaneo_real)}</td>
      <td class="td tabular-nums">
        <span class="font-semibold">${hhmmss(r.hora_computable)}</span>
        ${
          r.hora_fin_efectiva
            ? `<p class="mt-0.5 text-[11px] font-semibold text-amber-700 dark:text-amber-300" title="${esc(
                r.motivo_ajuste || 'Hora de salida ajustada'
              )}">${hhmm(r.evento_hora_inicio)}–${hhmm(r.hora_fin_efectiva)} · ajustado de ${hhmm(
                r.evento_hora_fin
              )}${r.motivo_ajuste ? ` (${esc(r.motivo_ajuste)})` : ''}</p>`
            : ''
        }
      </td>
      <td class="td"><span class="${r.estado === 'TARDANZA' ? 'badge-tardanza' : 'badge-puntual'}">${esc(r.estado)}</span></td>
      <td class="td text-xs">${esc(r.registrado_por)}</td>
      <td class="td text-right whitespace-nowrap">
        ${
          !r.pagado
            ? `<button class="btn-soft !px-2 !py-1 text-xs" data-ajustar-salida="${r.id}">Salida</button>`
            : ''
        }
        ${
          esDirectora()
            ? `<button class="btn-soft !px-2 !py-1 text-xs" data-eliminar-asistencia="${r.id}">Eliminar</button>`
            : ''
        }
      </td>
    </tr>`
    )
    .join('');

  $$('[data-ajustar-salida]', tbody).forEach((btn) => {
    btn.addEventListener('click', () => {
      const reg = registros.find((x) => x.id === Number(btn.dataset.ajustarSalida));
      if (reg) abrirModalHoraFin(reg);
    });
  });

  $$('[data-eliminar-asistencia]', tbody).forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('¿Eliminar este registro de asistencia? Se eliminará de forma permanente.')) return;
      try {
        await api(`/api/asistencias/${btn.dataset.eliminarAsistencia}`, { method: 'DELETE' });
        toast('Registro eliminado.', 'ok');
        consultarHistorial();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });
}

async function descargarExcel() {
  const { desde, hasta } = rangoActivo();
  const params = new URLSearchParams();
  if (desde) params.set('desde', desde);
  if (hasta) params.set('hasta', hasta);
  if ($('#fDocente').value) params.set('docente_id', $('#fDocente').value);
  try {
    const blob = await api(`/api/asistencias/export?${params.toString()}`, { blob: true });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `asistencias_${desde || hoyISO()}${hasta && hasta !== desde ? '_a_' + hasta : ''}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    toast('Excel generado correctamente.', 'ok');
  } catch (e) {
    toast(e.message, 'error');
  }
}

/* ------------------------------------------------------------------ */
/* Pagos                                                               */
/* ------------------------------------------------------------------ */
function soles(valor) {
  return `S/ ${Number(valor || 0).toFixed(2)}`;
}

async function cargarPagos() {
  if (!$('#pagoDesde').value) $('#pagoDesde').value = `${hoyISO().slice(0, 7)}-01`;
  if (!$('#pagoHasta').value) $('#pagoHasta').value = hoyISO();

  const params = new URLSearchParams({
    desde: $('#pagoDesde').value,
    hasta: $('#pagoHasta').value,
  });
  if ($('#pagoDocente').value) params.set('docente_id', $('#pagoDocente').value);

  const [datos, docentes] = await Promise.all([
    api(`/api/pagos?${params.toString()}`),
    llenarSelectPagos(),
  ]);
  pintarPagos(datos, docentes);
}

async function llenarSelectPagos() {
  const select = $('#pagoDocente');
  if (!select) return [];
  const actual = select.value;
  const docentes = await api('/api/docentes?incluir_inactivos=true');
  select.innerHTML =
    '<option value="">Todos los docentes</option>' +
    docentes
      .map(
        (d) =>
          `<option value="${d.id}" ${String(d.id) === actual ? 'selected' : ''}>${esc(
            d.nombre_completo
          )}</option>`
      )
      .join('');
  return docentes;
}

function pintarPagos(datos, docentes = []) {
  const t = datos.totales || {};
  $('#pagoPendiente').textContent = soles(t.pendiente);
  $('#pagoPagado').textContent = soles(t.pagado);
  $('#pagoBruto').textContent = soles(t.bruto);
  $('#pagoDescuento').textContent = soles(t.descuento);
  $('#pagoAsistencias').textContent = `${t.asistencias || 0} / ${t.docentes || 0}`;
  $('#pagoPeriodo').textContent = `${fechaCorta(datos.desde)} – ${fechaCorta(datos.hasta)}`;

  const aviso = $('#pagoAvisoTarifa');
  const sinTarifa = docentes.filter((d) => Number(d.tarifa_por_hora || 0) <= 0);
  if (sinTarifa.length) {
    aviso.classList.remove('hidden');
    aviso.innerHTML = `⚠️ <strong>${sinTarifa.length}</strong> docente(s) no tienen tarifa por hora configurada. Escribe su tarifa en <strong>Docentes → Editar</strong> o usa el botón <strong>Tarifa</strong> de la tabla para que el cálculo sea correcto.`;
  } else {
    aviso.classList.add('hidden');
    aviso.innerHTML = '';
  }

  const tbody = $('#pagoResumen');
  const resumen = datos.resumen || [];
  $('#pagoResumenVacio').hidden = resumen.length > 0;
  tbody.innerHTML = resumen
    .map(
      (r) => `
    <tr>
      <td class="td">
        <div class="flex items-center gap-2">
          <img src="${esc(r.foto_path || '/static/img/icon-192.png')}" alt="" class="h-9 w-9 shrink-0 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-slate-800"
               onerror="this.style.visibility='hidden'" />
          <div class="min-w-0">
            <p class="truncate font-semibold text-slate-900 dark:text-white">${esc(r.nombre)}</p>
            <p class="truncate text-xs text-slate-500 dark:text-slate-400">${esc(r.especialidad || 'Sin especialidad')}</p>
          </div>
        </div>
      </td>
      <td class="td whitespace-nowrap text-xs font-semibold ${r.tarifa_por_hora > 0 ? '' : 'text-rose-500'}">${
        r.tarifa_por_hora > 0 ? soles(r.tarifa_por_hora) : 'Sin tarifa'
      }</td>
      <td class="td text-xs">${r.asistencias} <span class="text-slate-400">(${r.puntuales}P / ${r.tardanzas}T)</span></td>
      <td class="td text-xs ${r.tardanzas ? 'text-amber-600 dark:text-amber-400' : ''}">${r.tardanzas}</td>
      <td class="td text-xs">${r.minutos_tarde}</td>
      <td class="td whitespace-nowrap text-xs">${soles(r.bruto)}</td>
      <td class="td whitespace-nowrap text-xs font-semibold ${
        r.descuento > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-slate-400'
      }">
        ${soles(r.descuento)}
        ${r.bruto > 0 ? `<span class="text-[10px] text-slate-400">(${r.descuento_porcentaje.toFixed(1)}%)</span>` : ''}
      </td>
      <td class="td whitespace-nowrap text-xs font-bold text-emerald-600 dark:text-emerald-400">${soles(r.neto)}</td>
      <td class="td whitespace-nowrap">
        ${
          r.todo_pagado
            ? '<span class="badge-puntual">Pagado</span>'
            : r.pagado > 0
              ? `<span class="badge-tardanza">Parcial</span> <span class="text-[10px] text-slate-400">${soles(r.pendiente)}</span>`
              : '<span class="badge-neutral">Pendiente</span>'
        }
      </td>
      <td class="td text-right whitespace-nowrap">
        <button class="btn-soft !px-2 !py-1 text-xs" data-editar-tarifa="${r.docente_id}"
                data-nombre="${esc(r.nombre)}" data-tarifa="${r.tarifa_por_hora}">Tarifa</button>
        ${
          r.pendiente > 0
            ? `<button class="btn-primary !px-2 !py-1 text-xs" data-pagar-docente="${r.docente_id}"
                      data-nombre="${esc(r.nombre)}" data-pendiente="${r.pendiente}">Pagar</button>`
            : ''
        }
      </td>
    </tr>`
    )
    .join('');

  $$('[data-editar-tarifa]', tbody).forEach((btn) => {
    btn.addEventListener('click', () =>
      abrirModalTarifa(
        Number(btn.dataset.editarTarifa),
        btn.dataset.nombre,
        Number(btn.dataset.tarifa || 0)
      )
    );
  });

  $$('[data-pagar-docente]', tbody).forEach((btn) => {
    btn.addEventListener('click', () =>
      registrarPago(
        Number(btn.dataset.pagarDocente),
        btn.dataset.nombre,
        Number(btn.dataset.pendiente || 0)
      )
    );
  });

  const tbodyRegistros = $('#pagoRegistros');
  const registros = datos.pagos || [];
  if (tbodyRegistros) {
    $('#pagoRegistrosVacio').hidden = registros.length > 0;
    tbodyRegistros.innerHTML = registros
      .map(
        (p) => `
    <tr>
      <td class="td whitespace-nowrap text-xs">${hhmmss(p.fecha_pago)} ${fechaCorta(p.fecha_pago)}</td>
      <td class="td max-w-[200px] truncate text-xs font-medium">${esc(p.docente_nombre)}</td>
      <td class="td whitespace-nowrap text-xs">${fechaCorta(p.periodo_desde)} – ${fechaCorta(p.periodo_hasta)}</td>
      <td class="td text-xs">${p.asistencias}</td>
      <td class="td whitespace-nowrap text-xs font-bold text-emerald-600 dark:text-emerald-400">${soles(p.neto)}</td>
      <td class="td text-right whitespace-nowrap">
        <button class="btn-soft !px-2 !py-1 text-xs" data-anular-pago="${p.id}"
                data-nombre="${esc(p.docente_nombre)}" data-neto="${p.neto}">Anular</button>
      </td>
    </tr>`
      )
      .join('');

    $$('[data-anular-pago]', tbodyRegistros).forEach((btn) => {
      btn.addEventListener('click', () =>
        anularPago(Number(btn.dataset.anularPago), btn.dataset.nombre, Number(btn.dataset.neto || 0))
      );
    });
  }

  const tbodyDetalle = $('#pagoDetalle');
  const detalle = datos.detalle || [];
  $('#pagoDetalleVacio').hidden = detalle.length > 0;
  tbodyDetalle.innerHTML = detalle
    .map(
      (f) => `
    <tr>
      <td class="td whitespace-nowrap text-xs">${fechaCorta(f.fecha)}</td>
      <td class="td max-w-[180px] truncate text-xs">${esc(f.evento_titulo)}</td>
      <td class="td max-w-[200px] truncate text-xs font-medium">${esc(f.docente_nombre)}</td>
      <td class="td whitespace-nowrap text-xs">
        <span>${hhmm(f.hora_inicio)}</span>
        ${
          f.hora_fin_efectiva
            ? `<p class="text-[10px] font-semibold text-amber-700 dark:text-amber-300" title="${esc(
                f.motivo_ajuste || ''
              )}">${hhmm(f.hora_inicio)}–${hhmm(f.hora_fin_efectiva)} · ajustado de ${hhmm(f.hora_fin)}${
                f.motivo_ajuste ? ` (${esc(f.motivo_ajuste)})` : ''
              }</p>`
            : ''
        }
      </td>
      <td class="td whitespace-nowrap text-xs">${hhmmss(f.hora_escaneo_real)}</td>
      <td class="td"><span class="${f.estado === 'TARDANZA' ? 'badge-tardanza' : 'badge-puntual'}">${esc(
        f.estado
      )}</span></td>
      <td class="td text-xs">${f.minutos_tarde}</td>
      <td class="td whitespace-nowrap text-xs">${soles(f.tarifa_por_hora)}</td>
      <td class="td whitespace-nowrap text-xs">${soles(f.bruto)}</td>
      <td class="td whitespace-nowrap text-xs font-semibold ${
        f.descuento > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-slate-400'
      }">
        ${soles(f.descuento)}
        ${f.bruto > 0 ? `<span class="text-[10px] text-slate-400">(${f.descuento_porcentaje.toFixed(1)}%)</span>` : ''}
      </td>
      <td class="td whitespace-nowrap text-xs font-bold text-emerald-600 dark:text-emerald-400">${soles(f.neto)}</td>
      <td class="td whitespace-nowrap">${
        f.pagado ? '<span class="badge-puntual">Pagado</span>' : '<span class="badge-neutral">Pendiente</span>'
      }</td>
    </tr>`
    )
    .join('');
}

async function registrarPago(docenteId, nombre, pendiente) {
  const desde = $('#pagoDesde').value;
  const hasta = $('#pagoHasta').value;
  if (!desde || !hasta) {
    toast('Selecciona el rango de fechas antes de pagar.', 'warn');
    return;
  }
  if (
    !confirm(
      `¿Registrar el pago de ${soles(pendiente)} a ${nombre}?\n\n` +
        `Periodo: ${fechaCorta(desde)} – ${fechaCorta(hasta)}\n` +
        'Las asistencias pendientes de ese rango quedarán como pagadas y dejarán de contar como saldo.'
    )
  ) {
    return;
  }
  try {
    const pago = await api('/api/pagos/pagar', {
      method: 'POST',
      body: { docente_id: docenteId, desde, hasta },
    });
    toast(`Pago registrado: ${soles(pago.neto)} a ${nombre}.`, 'ok');
    cargarPagos();
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function anularPago(pagoId, nombre, neto) {
  if (
    !confirm(
      `¿Anular el pago de ${soles(neto)} a ${nombre}?\n\n` +
        'Sus asistencias volverán a quedar como pendientes de pago.'
    )
  ) {
    return;
  }
  try {
    const r = await api(`/api/pagos/${pagoId}`, { method: 'DELETE' });
    toast(r.mensaje || 'Pago anulado.', 'ok');
    cargarPagos();
  } catch (e) {
    toast(e.message, 'error');
  }
}

function abrirModalTarifa(id, nombre, tarifa) {
  $('#tarifaDocenteId').value = id;
  $('#tarifaDocenteNombre').textContent = nombre;
  $('#tarifaValor').value = Number(tarifa || 0).toFixed(2);
  abrirModal('modalTarifa');
  setTimeout(() => $('#tarifaValor').focus(), 60);
}

async function descargarExcelPagos() {
  const params = new URLSearchParams({
    desde: $('#pagoDesde').value,
    hasta: $('#pagoHasta').value,
  });
  if ($('#pagoDocente').value) params.set('docente_id', $('#pagoDocente').value);
  try {
    const blob = await api(`/api/pagos/export?${params.toString()}`, { blob: true });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const desde = $('#pagoDesde').value || hoyISO();
    const hasta = $('#pagoHasta').value || desde;
    a.download = `pagos_${desde}${hasta !== desde ? '_a_' + hasta : ''}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    toast('Excel de pagos generado correctamente.', 'ok');
  } catch (e) {
    toast(e.message, 'error');
  }
}

function enlazarPagos() {
  if (!$('#btnExportarPagos')) return;
  $('#btnExportarPagos').addEventListener('click', descargarExcelPagos);
  ['#pagoDesde', '#pagoHasta', '#pagoDocente'].forEach((sel) => {
    $(sel).addEventListener('change', () => cargarPagos());
  });
  $('#pagoHoy').addEventListener('click', () => {
    $('#pagoDesde').value = hoyISO();
    $('#pagoHasta').value = hoyISO();
    cargarPagos();
  });
  $('#pagoSemana').addEventListener('click', () => {
    const hoy = hoyISO();
    const dow = (new Date().getDay() + 6) % 7;
    $('#pagoDesde').value = sumarDias(hoy, -dow);
    $('#pagoHasta').value = sumarDias(hoy, 6 - dow);
    cargarPagos();
  });
  $('#pagoMes').addEventListener('click', () => {
    const hoy = hoyISO();
    $('#pagoDesde').value = `${hoy.slice(0, 7)}-01`;
    $('#pagoHasta').value = finDeMes(hoy);
    cargarPagos();
  });

  $('#formTarifa').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const id = $('#tarifaDocenteId').value;
    const tarifa = Number($('#tarifaValor').value || 0);
    if (!id) return;
    try {
      await api(`/api/docentes/${id}`, {
        method: 'PUT',
        body: { tarifa_por_hora: tarifa },
      });
      toast('Tarifa actualizada.', 'ok');
      cerrarModal('modalTarifa');
      cargarPagos();
    } catch (e) {
      toast(e.message, 'error');
    }
  });
}

/* ------------------------------------------------------------------ */
/* Programación                                                        */
/* ------------------------------------------------------------------ */
async function cargarProgramacion() {
  if (!$('#evFecha').value) $('#evFecha').value = hoyISO();
  if (!$('#recDesde').value) $('#recDesde').value = hoyISO();
  if (!$('#recHasta').value) $('#recHasta').value = finDeMes(hoyISO());
  if (!$('#progDesde').value) $('#progDesde').value = hoyISO();
  await listarEventos();
}

async function listarEventos() {
  const desde = $('#progDesde').value || hoyISO();
  const eventos = await api(`/api/eventos?desde=${desde}&solo_activos=false`);
  const caja = $('#listaEventos');
  const vacio = $('#listaEventosVacio');
  vacio.hidden = eventos.length > 0;
  caja.innerHTML = eventos
    .map(
      (ev) => `
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border ${
      ev.activo ? 'border-slate-200 dark:border-slate-800' : 'border-dashed border-rose-300 dark:border-rose-900'
    } px-3 py-2">
      <div class="min-w-0">
        <p class="truncate text-sm font-semibold ${ev.activo ? 'text-slate-800 dark:text-slate-100' : 'text-slate-400 line-through'}">
          ${esc(ev.titulo)}
        </p>
        <p class="text-xs text-slate-500 dark:text-slate-400">
          ${fechaCorta(ev.fecha)} · ${hhmm(ev.hora_inicio)}–${hhmm(ev.hora_fin)} · tol. ${ev.tolerancia_minutos} min
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span class="${ev.es_espontaneo ? 'badge-tardanza' : 'badge-neutral'}">${ev.es_espontaneo ? 'Espontáneo' : 'Programado'}</span>
        ${
          esDirectora()
            ? `<button class="btn-soft !px-2 !py-1 text-xs" data-toggle-evento="${ev.id}" data-activo="${ev.activo}">
                 ${ev.activo ? 'Día libre' : 'Reactivar'}
               </button>
               <button class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-borrar-evento="${ev.id}">Eliminar</button>
               ${
                 ev.grupo_id
                   ? `<button class="btn-soft !px-2 !py-1 text-xs" data-borrar-serie="${esc(ev.grupo_id)}">Borrar serie</button>`
                   : ''
               }`
            : ''
        }
      </div>
    </div>`
    )
    .join('');

  $$('[data-toggle-evento]', caja).forEach((btn) => {
    btn.addEventListener('click', async () => {
      const activo = btn.dataset.activo === 'true';
      try {
        await api(`/api/eventos/${btn.dataset.toggleEvento}/estado`, {
          method: 'PUT',
          body: { activo: !activo },
        });
        toast(activo ? 'Fecha marcada como día libre.' : 'Evento reactivado.', 'ok');
        listarEventos();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });

  $$('[data-borrar-evento]', caja).forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('¿Eliminar este evento? Se borrarán también sus asistencias.')) return;
      try {
        await api(`/api/eventos/${btn.dataset.borrarEvento}`, { method: 'DELETE' });
        toast('Evento eliminado.', 'ok');
        listarEventos();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });

  $$('[data-borrar-serie]', caja).forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('¿Eliminar TODA la serie recurrente (todas las fechas generadas)?')) return;
      try {
        const r = await api(`/api/eventos/serie/${btn.dataset.borrarSerie}`, { method: 'DELETE' });
        toast(r.mensaje || 'Serie eliminada.', 'ok');
        listarEventos();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });
}

function enlazarProgramacion() {
  const formEvento = $('#formEvento');
  if (formEvento) {
    formEvento.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const titulo = $('#evTitulo').value.trim();
      const fecha = $('#evFecha').value;
      const inicio = valorHora('#evInicio');
      const fin = valorHora('#evFin');
      const tolerancia = Number($('#evTolerancia').value || 5);

      // Validación en el cliente: evita el 422 del servidor y explica el problema.
      if (titulo.length < 3) {
        toast('El título debe tener al menos 3 caracteres.', 'warn');
        $('#evTitulo').focus();
        return;
      }
      if (!fecha) {
        toast('Selecciona la fecha del evento.', 'warn');
        $('#evFecha').focus();
        return;
      }
      if (!inicio || !fin) {
        toast('Completa la hora de inicio y la hora de fin.', 'warn');
        return;
      }
      if (fin <= inicio) {
        toast('La hora de fin debe ser posterior a la hora de inicio.', 'warn');
        $('#evFin').focus();
        return;
      }
      if (!Number.isFinite(tolerancia) || tolerancia < 0 || tolerancia > 120) {
        toast('La tolerancia debe estar entre 0 y 120 minutos.', 'warn');
        return;
      }

      // Pre-validación (solo para hoy): evita el viaje si ya existe un evento
      // con el mismo nombre y hora. El servidor igual lo verifica (409).
      if (fecha === hoyISO()) {
        const clave = (s) =>
          String(s)
            .normalize('NFKD')
            .replace(/[\u0300-\u036f]/g, '')
            .replace(/\s+/g, ' ')
            .trim()
            .toLowerCase();
        const choque = (state.eventosHoy || []).some(
          (e) => hhmm(e.hora_inicio) === inicio && clave(e.titulo) === clave(titulo)
        );
        if (choque) {
          toast(`Ya existe «${titulo}» a las ${inicio} en esa fecha.`, 'warn');
          return;
        }
      }

      try {
        await api('/api/eventos', {
          method: 'POST',
          body: {
            titulo,
            fecha,
            hora_inicio: `${inicio}:00`,
            hora_fin: `${fin}:00`,
            tolerancia_minutos: tolerancia,
            es_espontaneo: $('#evEspontaneo').checked,
          },
        });
        toast('Evento creado.', 'ok');
        // Se limpian los campos, pero se conservan fecha y horas para poder
        // registrar otro bloque sin volver a digitarlos.
        formEvento.reset();
        $('#evFecha').value = fecha;
        $('#evTolerancia').value = 5;
        $('#evInicio').value = inicio;
        $('#evFin').value = fin;
        listarEventos();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }

  const chips = $$('#recDias [data-dia]');
  chips.forEach((chip) => {
    chip.addEventListener('click', () => {
      chip.dataset.on = chip.dataset.on === '1' ? '0' : '1';
      chip.className = chip.dataset.on === '1'
        ? 'btn !px-3 !py-2 text-xs bg-emerald-600 text-white'
        : 'btn-soft !px-3 !py-2 text-xs';
    });
  });

  const alcance = $('#recAlcance');
  if (alcance) {
    alcance.addEventListener('change', () => {
      const base = $('#recDesde').value || hoyISO();
      if (alcance.value === 'mes') {
        $('#recDesde').value = base;
        $('#recHasta').value = finDeMes(base);
      } else if (alcance.value === 'anual') {
        $('#recDesde').value = base;
        $('#recHasta').value = sumarDias(base, 365);
      }
      $('#recDesde').disabled = alcance.value !== 'manual';
      $('#recHasta').disabled = alcance.value !== 'manual';
    });
    alcance.dispatchEvent(new Event('change'));
  }

  const formRec = $('#formRecurrente');
  if (formRec) {
    formRec.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const dias = chips.filter((c) => c.dataset.on === '1').map((c) => Number(c.dataset.dia));
      if (!dias.length) {
        toast('Selecciona al menos un día de la semana.', 'warn');
        return;
      }
      const titulo = $('#recTitulo').value.trim();
      const inicio = valorHora('#recInicio');
      const fin = valorHora('#recFin');
      if (titulo.length < 3) {
        toast('El título debe tener al menos 3 caracteres.', 'warn');
        $('#recTitulo').focus();
        return;
      }
      if (!inicio || !fin) {
        toast('Completa la hora de inicio y la hora de fin.', 'warn');
        return;
      }
      if (fin <= inicio) {
        toast('La hora de fin debe ser posterior a la hora de inicio.', 'warn');
        $('#recFin').focus();
        return;
      }
      try {
        const r = await api('/api/eventos/recurrente', {
          method: 'POST',
          body: {
            titulo,
            dias,
            hora_inicio: `${inicio}:00`,
            hora_fin: `${fin}:00`,
            tolerancia_minutos: Number($('#recTolerancia').value || 5),
            desde: $('#recDesde').value,
            hasta: $('#recHasta').value,
          },
        });
        toast(r.mensaje || 'Programación generada.', 'ok');
        listarEventos();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }

  const btnProg = $('#btnProgCargar');
  if (btnProg) btnProg.addEventListener('click', () => listarEventos());
}

/* ------------------------------------------------------------------ */
/* Docentes                                                            */
/* ------------------------------------------------------------------ */
async function cargarDocentes() {
  cambiarTabDocentes(state.docentesTab || 'fichas');
  const incluir = $('#docInactivos').checked;
  const q = $('#docBuscar').value.trim();
  const prog = $('#docFiltroPrograma') ? $('#docFiltroPrograma').value : '';
  const params = new URLSearchParams();
  if (incluir) params.set('incluir_inactivos', 'true');
  if (q) params.set('q', q);
  if (prog) params.set('programa', prog);

  const docentes = await api(`/api/docentes?${params.toString()}`);
  state.docentesTodos = docentes;
  const activos = docentes.filter((d) => d.activo).length;

  // Contador global de activos (independiente del filtro)
  let totalActivos = activos;
  if (q || incluir || prog) {
    const todos = await api('/api/docentes');
    totalActivos = todos.length;
  }
  $('#docContador').textContent = `${totalActivos} / ${MAX_DOCENTES} docentes activos`;
  const pct = Math.min(100, Math.round((totalActivos / MAX_DOCENTES) * 100));
  $('#docBarra').style.width = `${pct}%`;
  $('#docBarra').className =
    'h-full rounded-full transition-all duration-500 ' +
    (pct >= 100 ? 'bg-rose-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500');
  $('#docPorcentaje').textContent = `${pct}%`;
  $('#btnNuevoDocente').disabled = totalActivos >= MAX_DOCENTES;

  const lista = $('#listaDocentes');
  $('#docVacio').hidden = docentes.length > 0;
  lista.innerHTML = docentes
    .map((d) => {
      const esNeuro = (d.programa_docente || 'MATEMATICAS') === 'NEUROKIDS';
      const progBadge = esNeuro
        ? '<span class="badge bg-sky-100 text-sky-800 dark:bg-sky-900/50 dark:text-sky-200">Neurokids · Solo QR</span>'
        : '<span class="badge-neutral">Matemáticas</span>';
      return `
    <div class="card card-hover p-4 ${d.activo ? '' : 'opacity-60'}">
      <div class="flex items-start gap-3">
        <img src="${esc(d.foto_path)}" alt="" class="h-16 w-16 shrink-0 rounded-xl object-cover ring-2 ring-slate-200 dark:ring-slate-800"
             onerror="this.src='/static/img/icon-192.png'" />
        <div class="min-w-0 flex-1">
          <div class="mb-1 flex flex-wrap items-center gap-1.5">
            ${progBadge}
          </div>
          <p class="truncate font-bold text-slate-900 dark:text-white">${esc(d.nombre_completo)}</p>
          <p class="truncate text-xs font-medium text-slate-500 dark:text-slate-400">${esc(d.especialidad || (esNeuro ? 'Coach Neurokids' : 'Sin especialidad'))}</p>
          <p class="mt-1 font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">${esc(d.qr_token)}</p>
          <p class="mt-1 text-xs font-semibold ${d.tarifa_por_hora > 0 ? 'text-slate-600 dark:text-slate-300' : 'text-rose-500'}">
            ${d.tarifa_por_hora > 0 ? `Tarifa: ${soles(d.tarifa_por_hora)} / hora` : 'Sin tarifa por hora'}
          </p>
          <p class="mt-0.5 truncate text-[11px] font-medium ${d.tiene_acceso ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}">
            ${esNeuro ? 'Solo asistencia QR (sin panel)' : d.tiene_acceso ? `Portal: ${esc(d.email)}` : 'Sin acceso al portal'}
          </p>
        </div>
        <span class="${d.activo ? 'badge-puntual' : 'badge-neutral'}">${d.activo ? 'Activo' : 'Inactivo'}</span>
      </div>
      <div class="mt-3 flex flex-wrap items-center gap-2">
        <button class="btn-soft !px-3 !py-1.5 text-xs" data-credencial="${d.id}" data-nombre="${esc(d.nombre_completo)}">Credencial</button>
        ${
          esDirectora()
            ? `<button class="btn-soft !px-3 !py-1.5 text-xs" data-editar-docente="${d.id}">Editar</button>
               <details class="menu-dropdown ml-auto">
                 <summary class="btn-soft !px-2.5 !py-1.5 text-xs cursor-pointer">
                   <span>Más</span>
                   <svg class="h-3.5 w-3.5 opacity-60" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 0 1 1.06.02L10 11.17l3.71-3.94a.75.75 0 1 1 1.08 1.04l-4.25 4.5a.75.75 0 0 1-1.08 0l-4.25-4.5a.75.75 0 0 1 .02-1.06Z" clip-rule="evenodd" /></svg>
                 </summary>
                 <div class="menu-dropdown-panel">
                   ${
                     d.activo
                       ? `<button type="button" class="menu-item" data-baja-docente="${d.id}">Desactivar docente</button>`
                       : `<button type="button" class="menu-item !text-emerald-700 dark:!text-emerald-400" data-alta-docente="${d.id}">Reactivar docente</button>`
                   }
                   <button type="button" class="menu-item-danger" data-eliminar-docente="${d.id}" data-nombre="${esc(d.nombre_completo)}">Eliminar permanentemente</button>
                 </div>
               </details>`
            : ''
        }
      </div>
    </div>`;
    })
    .join('');

  $$('[data-credencial]', lista).forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.credencial;
      $('#credNombre').textContent = btn.dataset.nombre;
      $('#credImg').src = `/api/docentes/${id}/credencial?t=${Date.now()}`;
      $('#credDescargar').href = `/api/docentes/${id}/credencial`;
      $('#credDescargar').setAttribute('download', `credencial_${id}.png`);
      abrirModal('modalCredencial');
    });
  });

  $$('[data-editar-docente]', lista).forEach((btn) => {
    btn.addEventListener('click', () => abrirFormDocente(Number(btn.dataset.editarDocente)));
  });

  $$('[data-baja-docente]', lista).forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('¿Desactivar a este docente? Ya no aparecerá en el escáner.')) return;
      try {
        const r = await api(`/api/docentes/${btn.dataset.bajaDocente}`, { method: 'DELETE' });
        toast(r.mensaje, 'ok');
        cargarDocentes();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });

  $$('[data-alta-docente]', lista).forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        await api(`/api/docentes/${btn.dataset.altaDocente}`, { method: 'PUT', body: { activo: true } });
        toast('Docente reactivado.', 'ok');
        cargarDocentes();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });

  $$('[data-eliminar-docente]', lista).forEach((btn) => {
    btn.addEventListener('click', async () => {
      const nombre = btn.dataset.nombre || 'este docente';
      if (!confirm(`¿Eliminar permanentemente a ${nombre}? Se borrarán también sus asistencias y credenciales.`)) return;
      try {
        const r = await api(`/api/docentes/${btn.dataset.eliminarDocente}/eliminar`, { method: 'DELETE' });
        toast(r.mensaje, 'ok');
        cargarDocentes();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });
}

function sincronizarProgramaDocente() {
  const prog = $('#docPrograma') ? $('#docPrograma').value : 'MATEMATICAS';
  const esNeuro = prog === 'NEUROKIDS';
  if ($('#docPortalWrap')) $('#docPortalWrap').hidden = esNeuro;
  if ($('#docNeurokidsAviso')) $('#docNeurokidsAviso').hidden = !esNeuro;
  if (esNeuro) {
    if ($('#docEmail')) $('#docEmail').value = '';
    if ($('#docPassword')) $('#docPassword').value = '';
  }
}

function abrirFormDocente(id = null) {
  const form = $('#formDocente');
  form.reset();
  $('#docId').value = id || '';
  if (id) {
    const d = state.docentesTodos.find((x) => x.id === id);
    if (d) {
      $('#modalDocenteTitulo').textContent = `Editar a ${d.nombre_completo}`;
      $('#docNombres').value = d.nombres;
      $('#docApellidos').value = d.apellidos;
      if ($('#docPrograma')) $('#docPrograma').value = d.programa_docente || 'MATEMATICAS';
      $('#docEspecialidad').value = d.especialidad || '';
      $('#docTarifa').value = Number(d.tarifa_por_hora || 0).toFixed(2);
      $('#docEmail').value = d.email || '';
      $('#docPassword').value = '';
      $('#docActivo').checked = !!d.activo;
    }
  } else {
    $('#modalDocenteTitulo').textContent = 'Nuevo docente / coach';
    if ($('#docPrograma')) $('#docPrograma').value = 'MATEMATICAS';
    $('#docEmail').value = '';
    $('#docPassword').value = '';
    $('#docActivo').checked = true;
  }
  sincronizarProgramaDocente();
  abrirModal('modalDocente');
}

function cambiarTabDocentes(tab) {
  state.docentesTab = tab === 'credenciales' ? 'credenciales' : 'fichas';
  const cred = state.docentesTab === 'credenciales';
  $('#panelDocFichas').hidden = cred;
  $('#panelDocCredenciales').hidden = !cred;
  $('#btnTabDocFichas').className = cred ? 'tab-item' : 'tab-item tab-item-active';
  $('#btnTabDocCredenciales').className = cred ? 'tab-item tab-item-active' : 'tab-item';
  if (cred) cargarCredenciales();
}

function enlazarDocentes() {
  const form = $('#formDocente');
  if (!form) return;
  const tabFichas = $('#btnTabDocFichas');
  const tabCred = $('#btnTabDocCredenciales');
  if (tabFichas) tabFichas.addEventListener('click', () => cambiarTabDocentes('fichas'));
  if (tabCred) tabCred.addEventListener('click', () => cambiarTabDocentes('credenciales'));
  $('#btnNuevoDocente').addEventListener('click', () => abrirFormDocente(null));
  $('#docBuscar').addEventListener('input', debounce(() => cargarDocentes(), 350));
  $('#docInactivos').addEventListener('change', () => cargarDocentes());
  if ($('#docFiltroPrograma')) $('#docFiltroPrograma').addEventListener('change', () => cargarDocentes());
  if ($('#credFiltroPrograma')) {
    $('#credFiltroPrograma').addEventListener('change', () =>
      pintarCredenciales($('#credBuscar') ? $('#credBuscar').value : '')
    );
  }
  if ($('#docPrograma')) $('#docPrograma').addEventListener('change', sincronizarProgramaDocente);

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const id = $('#docId').value;
    const programa_docente = $('#docPrograma') ? $('#docPrograma').value : 'MATEMATICAS';
    const esNeuro = programa_docente === 'NEUROKIDS';
    const emailVal = esNeuro ? '' : ($('#docEmail') ? $('#docEmail').value : '').trim();
    const passVal = esNeuro ? '' : ($('#docPassword') ? $('#docPassword').value : '');
    const payload = {
      nombres: $('#docNombres').value.trim(),
      apellidos: $('#docApellidos').value.trim(),
      programa_docente,
      acceso_portal: !esNeuro,
      especialidad: $('#docEspecialidad').value.trim(),
      tarifa_por_hora: Number($('#docTarifa').value || 0),
      activo: $('#docActivo').checked,
      email: emailVal || null,
    };
    if (passVal) payload.password = passVal;
    const archivo = $('#docFoto').files[0];
    try {
      let docenteId = id;
      if (id) {
        await api(`/api/docentes/${id}`, { method: 'PUT', body: payload });
      } else {
        const creado = await api('/api/docentes', { method: 'POST', body: payload });
        docenteId = creado.id;
      }
      if (archivo) {
        const fd = new FormData();
        fd.append('archivo', archivo);
        await api(`/api/docentes/${docenteId}/foto`, { method: 'PUT', form: fd });
      }
      toast(id ? 'Docente actualizado y credencial regenerada.' : 'Docente creado con su credencial.', 'ok');
      cerrarModal('modalDocente');
      cargarDocentes();
    } catch (e) {
      toast(e.message, 'error');
    }
  });
}

/* ------------------------------------------------------------------ */
/* Credenciales de docentes                                            */
/* ------------------------------------------------------------------ */
async function cargarCredenciales() {
  // Se incluyen también los inactivos: la tabla tiene columna "Estado" y el
  // docente puede necesitar descargar su credencial aunque esté desactivado.
  const docentes = await api('/api/docentes?incluir_inactivos=true');
  state.credenciales = docentes
    .slice()
    .sort((a, b) => Number(b.activo) - Number(a.activo));
  pintarCredenciales($('#credBuscar') ? $('#credBuscar').value : '');
}

function pintarCredenciales(filtro = '') {
  const texto = (filtro || '').trim().toLowerCase();
  const progFiltro = $('#credFiltroPrograma') ? $('#credFiltroPrograma').value : '';
  const docentes = state.credenciales.filter((d) => {
    if (progFiltro && (d.programa_docente || 'MATEMATICAS') !== progFiltro) return false;
    if (!texto) return true;
    return (
      (d.nombre_completo || '').toLowerCase().includes(texto) ||
      (d.qr_token || '').toLowerCase().includes(texto) ||
      (d.especialidad || '').toLowerCase().includes(texto)
    );
  });
  const tbody = $('#listaCredenciales');
  $('#credVacio').hidden = state.credenciales.length > 0;
  if (docentes.length === 0 && state.credenciales.length > 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="py-8 text-center text-sm text-slate-400">Sin resultados para el filtro actual.</td></tr>`;
    return;
  }
  tbody.innerHTML = docentes
    .map((d, i) => {
      const esNeuro = (d.programa_docente || 'MATEMATICAS') === 'NEUROKIDS';
      return `
    <tr class="${d.activo ? '' : 'opacity-60'}">
      <td class="td tabular-nums text-xs font-bold text-slate-400">${i + 1}</td>
      <td class="td">
        <div class="flex items-center gap-2">
          <img src="${esc(d.foto_path)}" alt="" class="h-9 w-9 shrink-0 rounded-lg object-cover ring-1 ring-slate-200 dark:ring-slate-800"
               onerror="this.src='/static/img/icon-192.png'" />
          <div class="min-w-0">
            <p class="truncate font-semibold text-slate-900 dark:text-white">${esc(d.nombre_completo)}</p>
            <span class="${esNeuro ? 'badge bg-sky-100 text-sky-800 dark:bg-sky-900/50 dark:text-sky-200' : 'badge-neutral'} mt-0.5 text-[10px]">
              ${esNeuro ? 'Neurokids · Solo QR' : 'Matemáticas'}
            </span>
          </div>
        </div>
      </td>
      <td class="td text-xs">${esc(d.especialidad || (esNeuro ? 'Coach Neurokids' : 'Sin especialidad'))}</td>
      <td class="td font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">${esc(d.qr_token)}</td>
      <td class="td whitespace-nowrap text-xs">${d.qr_vigencia ? fechaCorta(d.qr_vigencia) : '—'}</td>
      <td class="td"><span class="${d.activo ? 'badge-puntual' : 'badge-tardanza'}">${d.activo ? 'Activo' : 'Inactivo'}</span></td>
      <td class="td text-right whitespace-nowrap">
        <button class="btn-soft !px-2 !py-1 text-xs" data-ver-credencial="${d.id}" data-nombre="${esc(d.nombre_completo)}">Ver</button>
        <a href="/api/docentes/${d.id}/credencial" download="credencial_${esc(d.qr_token)}.png"
           class="btn-soft !px-2 !py-1 text-xs">Descargar</a>
      </td>
    </tr>`;
    })
    .join('');

  $$('[data-ver-credencial]', tbody).forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.verCredencial;
      $('#credNombre').textContent = btn.dataset.nombre;
      $('#credImg').src = `/api/docentes/${id}/credencial?t=${Date.now()}`;
      $('#credDescargar').href = `/api/docentes/${id}/credencial`;
      $('#credDescargar').setAttribute('download', `credencial_${id}.png`);
      abrirModal('modalCredencial');
    });
  });
}

/* ------------------------------------------------------------------ */
/* Usuarios administrativos                                            */
/* ------------------------------------------------------------------ */
async function cargarUsuarios() {
  const usuarios = await api('/api/usuarios');
  const tbody = $('#listaUsuarios');
  tbody.innerHTML = usuarios
    .map((u) => {
      const esDireccion = u.rol === 'DIRECTORA';
      const acciones = esDireccion
        ? `<span class="text-xs font-semibold text-slate-400" title="La cuenta de Dirección no se puede eliminar ni desactivar">Protegida</span>`
        : `<button class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-eliminar-usuario="${u.id}" data-nombre="${esc(u.nombre)}">Eliminar</button>
           ${u.activo
             ? `<button class="btn-soft !px-2 !py-1 text-xs !text-rose-500" data-baja-usuario="${u.id}">Desactivar</button>`
             : `<button class="btn-soft !px-2 !py-1 text-xs !text-emerald-600" data-alta-usuario="${u.id}">Activar</button>`}`;
      return `
    <tr>
      <td class="td font-semibold">${esc(u.nombre)}</td>
      <td class="td text-xs">${esc(u.email)}</td>
      <td class="td"><span class="${esDireccion ? 'badge-puntual' : 'badge-neutral'}">${esc(etiquetaRol(u.rol))}</span></td>
      <td class="td"><span class="${u.activo ? 'badge-puntual' : 'badge-tardanza'}">${u.activo ? 'Activo' : 'Inactivo'}</span></td>
      <td class="td text-right whitespace-nowrap">
        <button class="btn-soft !px-2 !py-1 text-xs" data-editar-usuario="${u.id}">Editar</button>
        ${acciones}
      </td>
    </tr>`;
    })
    .join('');

  $$('[data-editar-usuario]', tbody).forEach((btn) =>
    btn.addEventListener('click', () => {
      const u = usuarios.find((x) => x.id === Number(btn.dataset.editarUsuario));
      if (!u) return;
      $('#modalUsuarioTitulo').textContent = `Editar ${u.nombre}`;
      $('#usrId').value = u.id;
      $('#usrNombre').value = u.nombre;
      $('#usrEmail').value = u.email;
      $('#usrPassword').value = '';
      $('#usrActivo').checked = !!u.activo;
      const esDireccion = u.rol === 'DIRECTORA';
      $('#usrActivo').disabled = esDireccion;
      $('#usrRolTexto').textContent = esDireccion
        ? 'Dirección · cuenta protegida'
        : 'Secretaría / Administrativo';
      const aviso = $('#usrAviso');
      aviso.hidden = !esDireccion;
      aviso.textContent = esDireccion
        ? 'La cuenta de Dirección no se puede eliminar, desactivar ni cambiar de rol.'
        : '';
      $('#grupoPassword').hidden = false;
      abrirModal('modalUsuario');
    })
  );

  const cambiarEstado = async (id, activo) => {
    try {
      await api(`/api/usuarios/${id}`, { method: 'PUT', body: { activo } });
      toast(activo ? 'Cuenta activada.' : 'Cuenta desactivada.', 'ok');
      cargarUsuarios();
    } catch (e) {
      toast(e.message, 'error');
    }
  };
  $$('[data-baja-usuario]', tbody).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (confirm('¿Desactivar esta cuenta?')) cambiarEstado(btn.dataset.bajaUsuario, false);
    })
  );
  $$('[data-alta-usuario]', tbody).forEach((btn) =>
    btn.addEventListener('click', () => cambiarEstado(btn.dataset.altaUsuario, true))
  );
  $$('[data-eliminar-usuario]', tbody).forEach((btn) => {
    btn.addEventListener('click', async () => {
      const nombre = btn.dataset.nombre || 'esta cuenta';
      if (!confirm(`¿Eliminar permanentemente la cuenta de ${nombre}?`)) return;
      try {
        await api(`/api/usuarios/${btn.dataset.eliminarUsuario}/eliminar`, { method: 'DELETE' });
        toast('Cuenta eliminada.', 'ok');
        cargarUsuarios();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  });
}

function enlazarUsuarios() {
  const form = $('#formUsuario');
  if (!form) return;
  $('#btnNuevoUsuario').addEventListener('click', () => {
    form.reset();
    $('#usrId').value = '';
    $('#usrActivo').checked = true;
    $('#usrActivo').disabled = false;
    $('#usrRolTexto').textContent = 'Secretaría / Administrativo';
    $('#usrAviso').hidden = true;
    $('#grupoPassword').hidden = false;
    $('#modalUsuarioTitulo').textContent = 'Nueva cuenta';
    abrirModal('modalUsuario');
  });

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const id = $('#usrId').value;
    const payload = {
      nombre: $('#usrNombre').value.trim(),
      email: $('#usrEmail').value.trim(),
      activo: $('#usrActivo').checked,
    };
    const password = $('#usrPassword').value;
    if (password) payload.password = password;
    try {
      if (id) {
        await api(`/api/usuarios/${id}`, { method: 'PUT', body: payload });
        toast('Cuenta actualizada.', 'ok');
      } else {
        if (!password) {
          toast('Define una contraseña inicial.', 'warn');
          return;
        }
        await api('/api/usuarios', { method: 'POST', body: payload });
        toast('Cuenta creada.', 'ok');
      }
      cerrarModal('modalUsuario');
      cargarUsuarios();
    } catch (e) {
      toast(e.message, 'error');
    }
  });
}

/* ------------------------------------------------------------------ */
/* Modales y utilidades de UI                                          */
/* ------------------------------------------------------------------ */
function abrirModal(id) {
  const m = document.getElementById(id);
  if (!m) return;
  m.classList.remove('hidden');
  m.classList.add('flex');
}
function cerrarModal(id) {
  const m = document.getElementById(id);
  if (!m) return;
  m.classList.add('hidden');
  m.classList.remove('flex');
  // Al cerrar el selector de evento se permite volver a leer el mismo QR.
  if (id === 'modalSelectorEvento') {
    procesarEscaneo._ultimo = null;
    procesarEscaneo._t = 0;
  }
  if (id === 'modalConfirmarAsistenciaEst' && window.Academico && window.Academico.alCerrarConfirmacion) {
    window.Academico.alCerrarConfirmacion();
  }
}

function sumarHorasHHMM(hhmmStr, horas) {
  const [h, m] = String(hhmmStr || '08:00').slice(0, 5).split(':').map(Number);
  const total = Math.min(23 * 60 + 59, (h || 0) * 60 + (m || 0) + Math.round(horas * 60));
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}

function mostrarAccesoAjusteSalida(asist, evento) {
  const card = $('#scanAjusteCard');
  if (!card || !asist) return;
  const ini = hhmm((evento && evento.hora_inicio) || asist.evento_hora_inicio || asist.hora_computable);
  const fin = hhmm((evento && evento.hora_fin) || asist.evento_hora_fin);
  card.hidden = false;
  card.dataset.asistId = String(asist.id);
  card.dataset.inicio = ini;
  card.dataset.fin = fin;
  $('#scanAjusteMeta').textContent = `${asist.docente_nombre} · ${ini}–${fin}`;
  $('#scanAjusteHoraFin').value = asist.hora_fin_efectiva ? hhmm(asist.hora_fin_efectiva) : fin;
  $('#scanAjusteMotivo').value = asist.motivo_ajuste || '';
}

function abrirModalHoraFin(reg) {
  $('#hfAsistId').value = String(reg.id);
  const ini = hhmm(reg.evento_hora_inicio || reg.hora_computable);
  const fin = hhmm(reg.evento_hora_fin);
  $('#hfMeta').textContent = `${reg.docente_nombre} · ${reg.evento_titulo} (${ini}–${fin})`;
  $('#hfHoraFin').value = reg.hora_fin_efectiva ? hhmm(reg.hora_fin_efectiva) : fin;
  $('#hfMotivo').value = reg.motivo_ajuste || '';
  abrirModal('modalHoraFin');
}

function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

/* ------------------------------------------------------------------ */
/* Enlazado general de la app                                          */
/* ------------------------------------------------------------------ */
function enlazarAcciones() {
  if ($('#btnScanAjuste2h')) {
    $('#btnScanAjuste2h').addEventListener('click', () => {
      const card = $('#scanAjusteCard');
      if (!card) return;
      const sugerida = sumarHorasHHMM(card.dataset.inicio || '08:00', 2);
      const fin = card.dataset.fin || '23:59';
      $('#scanAjusteHoraFin').value = sugerida <= fin ? sugerida : fin;
      if (!$('#scanAjusteMotivo').value.trim()) $('#scanAjusteMotivo').value = 'Turno parcial 2h';
    });
  }
  if ($('#btnScanAjusteGuardar')) {
    $('#btnScanAjusteGuardar').addEventListener('click', async () => {
      const id = $('#scanAjusteCard')?.dataset.asistId;
      const hora = $('#scanAjusteHoraFin')?.value;
      if (!id || !hora) return;
      try {
        await api(`/api/asistencias/${id}/hora-fin`, {
          method: 'PATCH',
          body: {
            hora_fin_efectiva: `${hora.slice(0, 5)}:00`,
            motivo_ajuste: ($('#scanAjusteMotivo')?.value || '').trim(),
          },
        });
        toast('Hora de salida ajustada.', 'ok');
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }
  if ($('#btnScanAjusteReset')) {
    $('#btnScanAjusteReset').addEventListener('click', async () => {
      const id = $('#scanAjusteCard')?.dataset.asistId;
      if (!id) return;
      try {
        await api(`/api/asistencias/${id}/hora-fin`, {
          method: 'PATCH',
          body: { hora_fin_efectiva: null, motivo_ajuste: '' },
        });
        $('#scanAjusteHoraFin').value = $('#scanAjusteCard')?.dataset.fin || '';
        $('#scanAjusteMotivo').value = '';
        toast('Se restauró la hora fin del evento.', 'ok');
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }
  if ($('#formHoraFin')) {
    $('#formHoraFin').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const id = $('#hfAsistId').value;
      const hora = $('#hfHoraFin').value;
      if (!id || !hora) return;
      try {
        await api(`/api/asistencias/${id}/hora-fin`, {
          method: 'PATCH',
          body: {
            hora_fin_efectiva: `${hora.slice(0, 5)}:00`,
            motivo_ajuste: ($('#hfMotivo').value || '').trim(),
          },
        });
        toast('Hora de salida actualizada.', 'ok');
        cerrarModal('modalHoraFin');
        consultarHistorial();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }
  if ($('#btnHfReset')) {
    $('#btnHfReset').addEventListener('click', async () => {
      const id = $('#hfAsistId').value;
      if (!id) return;
      try {
        await api(`/api/asistencias/${id}/hora-fin`, {
          method: 'PATCH',
          body: { hora_fin_efectiva: null, motivo_ajuste: '' },
        });
        toast('Hora de salida restaurada.', 'ok');
        cerrarModal('modalHoraFin');
        consultarHistorial();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }

  $('#btnEscanearGrande').addEventListener('click', () => {
    location.hash = '#/escanear';
  });
  $('#scanStart').addEventListener('click', () => Scanner.iniciar());
  $('#scanStop').addEventListener('click', () => Scanner.detener());
  $('#btnLimpiarRecientes').addEventListener('click', () => {
    state.escaneosSesion = [];
    state.escaneados.clear();
    pintarRecientes();
  });
  $('#btnManual').addEventListener('click', () => {
    const valor = $('#scanManual').value.trim();
    if (!valor) return;
    procesarEscaneo(valor);
    $('#scanManual').value = '';
  });
  $('#scanManual').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      $('#btnManual').click();
    }
  });

  const irExamenes = $('#btnIrExamenes');
  if (irExamenes) {
    irExamenes.addEventListener('click', () => {
      if (window.Academico && window.Academico.setSubtab) window.Academico.setSubtab('examenes');
      if (location.hash === '#/academico') enrutar();
      else location.hash = '#/academico';
    });
  }

  $('#btnExportar').addEventListener('click', descargarExcel);
  ['#fDesde', '#fHasta', '#fDocente'].forEach((sel) => {
    $(sel).addEventListener('change', () => consultarHistorial());
  });
  $('#btnHoy').addEventListener('click', () => {
    $('#fDesde').value = hoyISO();
    $('#fHasta').value = hoyISO();
    consultarHistorial();
  });
  $('#btnSemana').addEventListener('click', () => {
    const hoy = hoyISO();
    const dow = (new Date().getDay() + 6) % 7; // 0 = lunes
    $('#fDesde').value = sumarDias(hoy, -dow);
    $('#fHasta').value = sumarDias(hoy, 6 - dow);
    consultarHistorial();
  });
  $('#btnMes').addEventListener('click', () => {
    const hoy = hoyISO();
    $('#fDesde').value = `${hoy.slice(0, 7)}-01`;
    $('#fHasta').value = finDeMes(hoy);
    consultarHistorial();
  });

  $$('[data-cerrar]').forEach((btn) => {
    btn.addEventListener('click', () => cerrarModal(btn.dataset.cerrar));
  });

  // Botones de calendario (⬜) junto a los inputs type="date": abren el
  // selector nativo del navegador en el input asociado (btn-cal-<idInput>).
  $$('button[id^="btn-cal-"]').forEach((btn) => {
    const input = document.getElementById(btn.id.replace('btn-cal-', ''));
    if (!input) return;
    btn.addEventListener('click', () => {
      if (typeof input.showPicker === 'function') {
        try {
          input.showPicker();
          return;
        } catch (e) {
          /* Safari antiguo: fallback abajo */
        }
      }
      input.focus();
      if (typeof input.click === 'function') input.click();
    });
  });
  const todosModales = [
    'modalDocente',
    'modalTarifa',
    'modalUsuario',
    'modalCredencial',
    'modalSelectorEvento',
    'modalEstudiante',
    'modalCredencialEstudiante',
    'modalExamen',
    'modalNotasExamen',
    'modalExamenDireccion',
    'modalAlumnoDetalle',
    'modalHorario',
    'modalModulo',
    'modalAsignacion',
    'modalConfirmarAsistenciaEst',
    'modalHoraFin',
    'modalPreevaluacion',
    'modalRegistrarEvaluacion',
    'modalAsignarMatricula',
  ];
  todosModales.forEach((id) => {
    const m = document.getElementById(id);
    if (!m) return;
    m.addEventListener('click', (ev) => {
      if (ev.target === m) cerrarModal(id);
    });
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') todosModales.forEach(cerrarModal);
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      Scanner.detener();
      if (window.Academico && window.Academico.detenerEscaner) window.Academico.detenerEscaner();
    }
  });

  const credBuscar = $('#credBuscar');
  if (credBuscar) {
    credBuscar.addEventListener('input', () => pintarCredenciales(credBuscar.value));
  }

  enlazarProgramacion();
  enlazarDocentes();
  enlazarPagos();
  enlazarUsuarios();
  if (window.Academico && window.Academico.enlazar) window.Academico.enlazar();
}

/* ------------------------------------------------------------------ */
/* Arranque                                                            */
/* ------------------------------------------------------------------ */
document.addEventListener('DOMContentLoaded', () => {
  iniciarTema();
  if ($('#formLogin')) {
    iniciarLogin();
  } else if ($('#view-dashboard')) {
    iniciarApp();
  }
});
