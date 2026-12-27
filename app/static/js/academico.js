/* =========================================================================
 *  Módulo Académico y Estudiantil · PWA
 *  - Dirección/Admin: niveles/grados en cascada, horarios, módulos, carga
 *    académica, vacantes en vivo, matrícula, saldos, vigencia 30d, Excel.
 *  - Portal Docente: selector de bloque/horario, mis alumnos, escáner QR
 *    optimista (<150 ms), exámenes, calificaciones y observaciones.
 * ========================================================================= */
'use strict';

(function () {
  const GRADOS_POR_NIVEL = {
    PRIMARIA: [
      '1° Primaria',
      '2° Primaria',
      '3° Primaria',
      '4° Primaria',
      '5° Primaria',
      '6° Primaria',
    ],
    SECUNDARIA: [
      '1° Secundaria',
      '2° Secundaria',
      '3° Secundaria',
      '4° Secundaria',
      '5° Secundaria',
    ],
  };

  const acadState = {
    programaActivo: 'MATEMATICAS',
    subtabPrograma: 'estudiantes',
    estudiantes: [],
    preevaluaciones: [],
    vacantesNeurokids: [],
    docentesSelect: [],
    horarios: [],
    modulos: [],
    asignaciones: [],
    portalBloques: [],
    portalBloqueId: '',
    portalAlumnos: [],
    scannerAlumnos: [],
    escaneadosHoy: new Map(),
    escaneosSesion: [],
    examenes: [],
    modoEscaneo: 'PRESENTE',
    escaneando: false,
  };

  const nombrePrograma = (p) =>
    String(p || '').toUpperCase() === 'NEUROKIDS' ? 'Neurokids' : 'Matemáticas';

  function aplicarProgramaUI() {
    const esNeuro = acadState.programaActivo === 'NEUROKIDS';
    const badge = $('#progBadge');
    if (badge) {
      badge.textContent = esNeuro ? 'PROGRAMA NEUROKIDS' : 'PROGRAMA MATEMÁTICAS';
      badge.className = esNeuro
        ? 'badge mb-1 bg-sky-100 text-sky-800 dark:bg-sky-900/50 dark:text-sky-300'
        : 'badge-puntual mb-1';
    }
    if ($('#progTitulo')) {
      $('#progTitulo').textContent = esNeuro ? 'Programa Neurokids' : 'Programa Matemáticas';
    }
    if ($('#progSub')) {
      $('#progSub').textContent = esNeuro
        ? 'Exclusivo Primaria (1° a 6° Primaria) · Horarios, vacantes por coach, matrícula y actas de recojo.'
        : 'Primaria y Secundaria · Módulos, vacantes en vivo, matrícula, asistencias, exámenes y diplomas de mérito.';
    }
    if ($('#estFiltroNivelWrap')) {
      $('#estFiltroNivelWrap').hidden = esNeuro;
      if (esNeuro && $('#estFiltroNivel')) $('#estFiltroNivel').value = '';
    }
    if ($('#vacFiltroNivelWrap')) {
      $('#vacFiltroNivelWrap').hidden = esNeuro;
      if (esNeuro && $('#vacFiltroNivel')) $('#vacFiltroNivel').value = '';
    }
    if ($('#btnTabProgVacantes')) {
      $('#btnTabProgVacantes').textContent = esNeuro ? 'Vacantes y Horarios' : 'Vacantes y Módulos';
    }
    if ($('#vacSubtitulo')) {
      $('#vacSubtitulo').textContent = esNeuro
        ? 'Control de aforo por horario y días (L-M-V / M-J-S) sin exigir asignar Coach. Los alumnos vencidos liberan cupo.'
        : 'Control de aforo por módulo, horario y docente. Los alumnos vencidos liberan su cupo automáticamente.';
    }
    if ($('#btnNuevoModulo')) $('#btnNuevoModulo').hidden = esNeuro;
    if ($('#cardModulosVacantes')) $('#cardModulosVacantes').hidden = esNeuro;
    if ($('#modTituloCard')) {
      $('#modTituloCard').textContent = 'Módulos de Matemáticas (Primaria y Secundaria)';
    }
    if ($('#btnNuevaAsignacion')) {
      $('#btnNuevaAsignacion').hidden = esNeuro;
      $('#btnNuevaAsignacion').textContent = 'Asignar docente a módulo';
    }
    if ($('#vacFiltroDocenteWrap')) $('#vacFiltroDocenteWrap').hidden = esNeuro;
    const lblVacDoc = $('label[for="vacFiltroDocente"]');
    if (lblVacDoc) lblVacDoc.textContent = esNeuro ? 'Coach' : 'Docente';
    const lblEstDoc = $('label[for="estFiltroDocente"]');
    if (lblEstDoc) lblEstDoc.textContent = esNeuro ? 'Coach asignado' : 'Docente asignado';
    const optTodosTxt = esNeuro ? 'Todos los coachs' : 'Todos los docentes';
    ['#vacFiltroDocente', '#estFiltroDocente'].forEach((idSel) => {
      const opt = $(`${idSel} option[value=""]`);
      if (opt) opt.textContent = optTodosTxt;
    });

    if ($('#btnTabProgExamenes')) $('#btnTabProgExamenes').hidden = esNeuro;
    if ($('#btnTabProgLlamarLista')) $('#btnTabProgLlamarLista').hidden = esNeuro;
    if ($('#btnTabProgMerito')) $('#btnTabProgMerito').hidden = esNeuro;
    if (esNeuro && ['examenes', 'llamar-lista', 'merito'].includes(acadState.subtabPrograma)) {
      acadState.subtabPrograma = 'estudiantes';
    }

    const sub = acadState.subtabPrograma;
    if ($('#panelProgEstudiantes')) $('#panelProgEstudiantes').hidden = sub !== 'estudiantes';
    if ($('#panelProgPreevaluacion')) $('#panelProgPreevaluacion').hidden = sub !== 'preevaluacion';
    if ($('#panelProgVacantes')) $('#panelProgVacantes').hidden = sub !== 'vacantes';
    if ($('#panelProgExamenes')) $('#panelProgExamenes').hidden = sub !== 'examenes';
    if ($('#panelProgLlamarLista')) $('#panelProgLlamarLista').hidden = sub !== 'llamar-lista';
    if ($('#panelProgMerito')) $('#panelProgMerito').hidden = sub !== 'merito';
    [
      ['#btnTabProgEstudiantes', 'estudiantes'],
      ['#btnTabProgPreevaluacion', 'preevaluacion'],
      ['#btnTabProgVacantes', 'vacantes'],
      ['#btnTabProgExamenes', 'examenes'],
      ['#btnTabProgLlamarLista', 'llamar-lista'],
      ['#btnTabProgMerito', 'merito'],
    ].forEach(
      ([sel, nombre]) => {
        const boton = $(sel);
        if (boton) boton.className = sub === nombre ? 'tab-item tab-item-active' : 'tab-item';
      }
    );
    $$('#programaSwitch [data-programa]').forEach((boton) => {
      boton.className = boton.dataset.programa === acadState.programaActivo
        ? 'seg-btn seg-btn-active'
        : 'seg-btn';
    });
  }

  async function actualizarBadgePreEval() {
    try {
      const lista = await api(
        `/api/estudiantes?estado_matricula=PREEVALUACION&programa=${encodeURIComponent(acadState.programaActivo)}`
      );
      const badge = $('#badgePreEvalCount');
      if (badge) {
        badge.textContent = String(lista.length);
        badge.hidden = lista.length === 0;
      }
    } catch (_) {}
  }

  async function cambiarSubtabPrograma(subtab) {
    const esNeuro = acadState.programaActivo === 'NEUROKIDS';
    let destino = ['preevaluacion', 'vacantes', 'examenes', 'llamar-lista', 'merito'].includes(subtab)
      ? subtab
      : 'estudiantes';
    if (esNeuro && ['examenes', 'llamar-lista', 'merito'].includes(destino)) destino = 'estudiantes';
    acadState.subtabPrograma = destino;
    aplicarProgramaUI();
    actualizarBadgePreEval();
    if (acadState.subtabPrograma === 'preevaluacion') await cargarPreevaluacion();
    else if (acadState.subtabPrograma === 'vacantes') await cargarVacantes();
    else if (acadState.subtabPrograma === 'examenes') await cargarExamenesDireccion();
    else if (acadState.subtabPrograma === 'llamar-lista') await cargarLlamarListaDireccion();
    else if (acadState.subtabPrograma === 'merito') await cargarCuadroMerito();
    else await cargarEstudiantes();
  }

  /** Cambia el programa activo dentro del panel único (botones y enlaces antiguos). */
  async function setPrograma(programa) {
    acadState.programaActivo = String(programa).toUpperCase() === 'NEUROKIDS' ? 'NEUROKIDS' : 'MATEMATICAS';
    aplicarProgramaUI();
    if (state.vista === 'academico') await cambiarSubtabPrograma(acadState.subtabPrograma);
  }

  /** Selecciona una pestaña del panel único (accesos rápidos y enlaces antiguos). */
  async function setSubtab(subtab) {
    await cambiarSubtabPrograma(subtab);
  }

  function abrirActaEstudiante(id) {
    const qToken = encodeURIComponent(TOKEN || '');
    window.open(`/api/estudiantes/${id}/acta-compromiso?access_token=${qToken}`, '_blank', 'noopener');
  }

  const ETIQ_DIAS = { LMV: 'L-M-V', MJS: 'M-J-S', LUN_SAB: 'Lun–Sáb' };

  function badgeDiasHorarioHTML(e) {
    const esNeuro = String(e.programa || acadState.programaActivo || 'MATEMATICAS').toUpperCase() === 'NEUROKIDS';
    const horTxt = e.horario_texto || '';
    const dobleBadge = e.es_avance_doble
      ? '<span class="badge bg-indigo-100 text-indigo-800 dark:bg-indigo-900/50 dark:text-indigo-200">Avance Doble</span>'
      : '';
    if (!esNeuro) {
      const extraMat = e.horario_extra_texto ? ` + ${e.horario_extra_texto}` : '';
      return `<div class="mt-0.5 flex flex-wrap items-center gap-1">
        ${horTxt ? `<span class="badge-neutral">${esc(horTxt)}</span>` : ''}
        ${dobleBadge}
        ${extraMat ? `<span class="text-[11px] font-semibold text-indigo-600 dark:text-indigo-300">${esc(extraMat)}</span>` : ''}
      </div>`;
    }
    const diasTxt = ETIQ_DIAS[e.dias_asistencia || 'LMV'] || 'L-M-V';
    const extraTxt = e.horario_extra_texto
      ? ` + ${ETIQ_DIAS[e.dias_horario_extra || e.dias_asistencia || 'LMV'] || ''} · ${e.horario_extra_texto}`
      : '';
    return `<div class="mt-0.5 flex flex-wrap items-center gap-1">
      <span class="badge-neutral">${esc(diasTxt)}${horTxt ? ` · ${esc(horTxt)}` : ''}</span>
      ${dobleBadge}
      ${extraTxt ? `<span class="text-[11px] font-semibold text-indigo-600 dark:text-indigo-300">${esc(extraTxt)}</span>` : ''}
    </div>`;
  }

  function badgeVigenciaHTML(item) {
    if (item.estado_vigencia === 'CADUCADO' || !item.permite_escaneo) {
      return '<span class="badge bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300">QR Caducado</span>';
    }
    if (item.estado_vigencia === 'GRACIA') {
      const dias = item.dias_gracia_restantes ?? 0;
      return `<span class="badge-tardanza">En gracia (${dias}d)</span>`;
    }
    return '<span class="badge-puntual">Vigente</span>';
  }

  function badgeAsistenciaEstHTML(estado) {
    if (!estado) return '<span class="badge-neutral">Sin registro</span>';
    if (estado === 'PRESENTE') return '<span class="badge-puntual">PRESENTE</span>';
    if (estado === 'TARDANZA') return '<span class="badge-tardanza">TARDANZA</span>';
    return '<span class="badge bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300">FALTA</span>';
  }

  function extraerTokenEstudiante(texto) {
    const txt = String(texto || '').trim().toUpperCase();
    const m = txt.match(/TOKEN=([A-Z0-9-]+)/);
    if (m) return m[1];
    const est = txt.match(/(EST-[A-Z0-9]+)/);
    if (est) return est[1];
    return txt;
  }

  async function descargarBlob(url, filename, mensajeOk) {
    const blob = await api(url, { blob: true });
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 4000);
    if (mensajeOk) toast(mensajeOk, 'ok');
  }

  function abrirCredencialEstudiante(id, nombre, qrToken) {
    const qToken = encodeURIComponent(TOKEN || '');
    const src = `/api/estudiantes/${id}/credencial?t=${Date.now()}&access_token=${qToken}`;
    const dl = `/api/estudiantes/${id}/credencial?access_token=${qToken}`;
    $('#credEstNombre').textContent = nombre || 'Credencial Estudiantil';
    $('#credEstImg').src = src;
    $('#credEstDescargar').href = dl;
    $('#credEstDescargar').setAttribute('download', `credencial_${qrToken || id}.png`);
    abrirModal('modalCredencialEstudiante');
  }

  function poblarGradosCascada(nivel, gradoActual = '') {
    const sel = $('#estGrado');
    if (!sel) return;
    const lista = GRADOS_POR_NIVEL[nivel] || GRADOS_POR_NIVEL.PRIMARIA;
    sel.innerHTML = lista.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`).join('');
    if (gradoActual && lista.includes(gradoActual)) {
      sel.value = gradoActual;
    } else {
      sel.value = lista[0];
    }
  }

  async function llenarSelectDocentesEstudiantes() {
    try {
      const docentes = await api('/api/docentes');
      acadState.docentesSelect = docentes;
      const opciones = docentes
        .map((d) => `<option value="${d.id}">${esc(d.nombre_completo)}</option>`)
        .join('');

      const esNeuro = acadState.programaActivo === 'NEUROKIDS';
      ['#estFiltroDocente', '#repAcadDocente', '#vacFiltroDocente'].forEach((idSel) => {
        const el = $(idSel);
        if (!el) return;
        const val = el.value;
        const todosLbl = esNeuro && idSel !== '#repAcadDocente' ? 'Todos los coachs' : 'Todos los docentes';
        el.innerHTML = `<option value="">${todosLbl}</option>` + opciones;
        if (val) el.value = val;
      });
      const asigDoc = $('#asigDocente');
      if (asigDoc) {
        const val = asigDoc.value;
        asigDoc.innerHTML = opciones;
        if (val) asigDoc.value = val;
      }
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* DIRECCIÓN / ADMIN: Panel de Vacantes, Módulos, Horarios y Carga     */
  /* ------------------------------------------------------------------ */
  async function cargarVacantes() {
    aplicarProgramaUI();
    await llenarSelectDocentesEstudiantes();
    const esNeuro = acadState.programaActivo === 'NEUROKIDS';
    if (esNeuro) {
      const [vacHorarios, horarios] = await Promise.all([
        api('/api/horarios/vacantes-neurokids?solo_activos=false'),
        api('/api/horarios?programa=NEUROKIDS'),
      ]);
      acadState.vacantesNeurokids = vacHorarios;
      acadState.horarios = horarios;
      pintarTarjetasVacantesNeurokids(vacHorarios);
      if (esDirectora()) {
        pintarHorarios(horarios);
      }
      return;
    }

    const params = new URLSearchParams();
    params.set('programa', 'MATEMATICAS');
    const nivel = $('#vacFiltroNivel') ? $('#vacFiltroNivel').value : '';
    const docId = $('#vacFiltroDocente') ? $('#vacFiltroDocente').value : '';
    if (nivel) params.set('nivel', nivel);
    if (docId) params.set('docente_id', docId);

    const [asignaciones, modulos, horarios] = await Promise.all([
      api(`/api/asignaciones?${params.toString()}`),
      api('/api/modulos?programa=MATEMATICAS'),
      api('/api/horarios?programa=MATEMATICAS'),
    ]);
    acadState.asignaciones = asignaciones;
    acadState.modulos = modulos;
    acadState.horarios = horarios;

    pintarTarjetasVacantes(asignaciones);
    if (esDirectora()) {
      pintarModulos(modulos);
      pintarHorarios(horarios);
    }
  }

  function pintarTarjetasVacantesNeurokids(vacantes) {
    const cont = $('#listaVacantes');
    const vacio = $('#vacVacio');
    vacio.hidden = vacantes.length > 0;
    cont.innerHTML = vacantes
      .map((h) => {
        const pct = h.capacidad_maxima
          ? Math.min(100, Math.round((h.matriculados_actuales / h.capacidad_maxima) * 100))
          : 100;
        const lleno = h.vacantes_disponibles <= 0;
        const badgeCls =
          h.semaforo === 'ROJO'
            ? 'badge bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300'
            : h.semaforo === 'AMBAR'
            ? 'badge-tardanza'
            : 'badge-puntual';
        const barCls =
          h.semaforo === 'ROJO'
            ? 'bg-rose-500'
            : h.semaforo === 'AMBAR'
            ? 'bg-amber-500'
            : 'bg-emerald-500';
        const estadoTxt = lleno
          ? 'SIN VACANTES / LLENO'
          : `${h.vacantes_disponibles} vacante${h.vacantes_disponibles === 1 ? '' : 's'} libre${h.vacantes_disponibles === 1 ? '' : 's'}`;
        return `
        <div class="card p-4 ${h.activo ? '' : 'opacity-60'}">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="mb-1 flex flex-wrap gap-1">
                <span class="badge-neutral">PRIMARIA · SOLO HORARIO</span>
                ${h.requiere_acta_recojo ? '<span class="badge-tardanza">Acta 15m</span>' : ''}
              </div>
              <p class="truncate text-base font-bold text-slate-900 dark:text-white">${esc(h.nombre)}</p>
              <p class="text-xs font-semibold text-emerald-600 dark:text-emerald-400">${esc(h.rango_texto)}</p>
              <p class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                L-M-V: ${h.ocupacion_lmv}/${h.capacidad_maxima} (${h.vacantes_lmv} libres) · M-J-S: ${h.ocupacion_mjs}/${h.capacidad_maxima} (${h.vacantes_mjs} libres)
              </p>
            </div>
            <span class="${badgeCls}">${estadoTxt}</span>
          </div>
          <div class="mt-3">
            <div class="mb-1 flex justify-between text-xs font-semibold text-slate-600 dark:text-slate-300">
              <span>${h.matriculados_actuales} / ${h.capacidad_maxima} alumnos</span>
              <span>${pct}%</span>
            </div>
            <div class="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div class="h-full rounded-full ${barCls} transition-all" style="width:${pct}%"></div>
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
            <button type="button" class="btn-primary flex-1 !py-1.5 text-xs"
                    data-matricular-hor="${h.horario_id}" ${lleno || !h.activo ? 'disabled' : ''}>
              ${lleno ? 'Cupo lleno' : 'Matricular en este horario'}
            </button>
            ${
              esDirectora()
                ? `<button type="button" class="btn-soft !px-2.5 !py-1.5 text-xs" data-edit-hor-vac="${h.horario_id}">Aforo</button>`
                : ''
            }
          </div>
        </div>`;
      })
      .join('');

    $$('[data-matricular-hor]', cont).forEach((btn) => {
      btn.addEventListener('click', () => {
        abrirFormEstudiante(null, null, 'PRIMARIA', 'NEUROKIDS', Number(btn.dataset.matricularHor));
      });
    });
    $$('[data-edit-hor-vac]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormHorario(Number(btn.dataset.editHorVac)));
    });
  }

  function pintarTarjetasVacantes(asignaciones) {
    const cont = $('#listaVacantes');
    const vacio = $('#vacVacio');
    vacio.hidden = asignaciones.length > 0;
    cont.innerHTML = asignaciones
      .map((a) => {
        const pct = a.capacidad_maxima
          ? Math.min(100, Math.round((a.matriculados_actuales / a.capacidad_maxima) * 100))
          : 100;
        const lleno = a.vacantes_disponibles <= 0;
        const badgeCls =
          a.semaforo === 'ROJO'
            ? 'badge bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300'
            : a.semaforo === 'AMBAR'
            ? 'badge-tardanza'
            : 'badge-puntual';
        const barCls =
          a.semaforo === 'ROJO'
            ? 'bg-rose-500'
            : a.semaforo === 'AMBAR'
            ? 'bg-amber-500'
            : 'bg-emerald-500';
        const estadoTxt = lleno
          ? 'SIN VACANTES / LLENO'
          : `${a.vacantes_disponibles} vacante${a.vacantes_disponibles === 1 ? '' : 's'} libre${a.vacantes_disponibles === 1 ? '' : 's'}`;

        return `
        <div class="card p-4 ${a.activo ? '' : 'opacity-60'}">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="mb-1 flex flex-wrap gap-1">
                <span class="badge-neutral">${esc(a.nivel)}</span>
                ${a.requiere_acta_recojo ? '<span class="badge-tardanza">Acta 15m</span>' : ''}
              </div>
              <p class="truncate text-base font-bold text-slate-900 dark:text-white">${esc(a.programa === 'NEUROKIDS' ? `Neurokids · ${a.horario_nombre}` : a.modulo_nombre)}</p>
              <p class="text-xs font-semibold text-emerald-600 dark:text-emerald-400">${esc(a.horario_nombre)} · ${esc(a.horario_texto)}</p>
              <p class="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">${a.programa === 'NEUROKIDS' ? 'Coach' : 'Docente'}: ${esc(a.docente_nombre)}</p>
            </div>
            <span class="${badgeCls}">${estadoTxt}</span>
          </div>
          <div class="mt-3">
            <div class="mb-1 flex justify-between text-xs font-semibold text-slate-600 dark:text-slate-300">
              <span>${a.matriculados_actuales} / ${a.capacidad_maxima} alumnos${
                a.programa === 'NEUROKIDS'
                  ? ` (LMV: ${a.ocupacion_lmv ?? a.matriculados_actuales} · MJS: ${a.ocupacion_mjs ?? a.matriculados_actuales})`
                  : ''
              }</span>
              <span>${pct}%</span>
            </div>
            <div class="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div class="h-full rounded-full ${barCls} transition-all" style="width:${pct}%"></div>
            </div>
          </div>
          <div class="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
            <button type="button" class="btn-primary flex-1 !py-1.5 text-xs"
                    data-matricular-asig="${a.id}" data-nivel="${esc(a.nivel)}" data-programa="${esc(a.programa || acadState.programaActivo)}" ${lleno || !a.activo ? 'disabled' : ''}>
              ${lleno ? 'Cupo lleno' : 'Matricular aquí'}
            </button>
            ${
              esDirectora()
                ? `<button type="button" class="btn-soft !px-2.5 !py-1.5 text-xs" data-edit-asig="${a.id}">Editar</button>
                   <button type="button" class="btn-soft !px-2.5 !py-1.5 text-xs !text-rose-600" data-del-asig="${a.id}">Quitar</button>`
                : ''
            }
          </div>
        </div>`;
      })
      .join('');

    $$('[data-matricular-asig]', cont).forEach((btn) => {
      btn.addEventListener('click', () => {
        abrirFormEstudiante(
          null,
          Number(btn.dataset.matricularAsig),
          btn.dataset.nivel,
          btn.dataset.programa || acadState.programaActivo
        );
      });
    });
    $$('[data-edit-asig]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormAsignacion(Number(btn.dataset.editAsig)));
    });
    $$('[data-del-asig]', cont).forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('¿Eliminar esta asignación de carga académica?')) return;
        try {
          await api(`/api/asignaciones/${btn.dataset.delAsig}`, { method: 'DELETE' });
          toast('Asignación eliminada.', 'ok');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  function pintarModulos(modulos) {
    const cont = $('#listaModulos');
    $('#modVacio').hidden = modulos.length > 0;
    cont.innerHTML = modulos
      .map(
        (m) => `
      <div class="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-800">
        <div class="min-w-0">
          <p class="truncate text-sm font-bold text-slate-800 dark:text-slate-100">${esc(m.nombre)}
            <span class="ml-1 badge-neutral">${esc(m.nivel)}</span>
          </p>
          ${m.descripcion ? `<p class="truncate text-xs text-slate-400">${esc(m.descripcion)}</p>` : ''}
        </div>
        <div class="flex shrink-0 gap-1.5">
          <button type="button" class="btn-soft !px-2 !py-1 text-xs" data-edit-mod="${m.id}">Editar</button>
          <button type="button" class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-del-mod="${m.id}">Eliminar</button>
        </div>
      </div>`
      )
      .join('');

    $$('[data-edit-mod]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormModulo(Number(btn.dataset.editMod)));
    });
    $$('[data-del-mod]', cont).forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('¿Eliminar este módulo? Se quitarán sus asignaciones asociadas.')) return;
        try {
          await api(`/api/modulos/${btn.dataset.delMod}`, { method: 'DELETE' });
          toast('Módulo eliminado.', 'ok');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  function pintarHorarios(horarios) {
    const cont = $('#listaHorarios');
    $('#horVacio').hidden = horarios.length > 0;
    cont.innerHTML = horarios
      .map(
        (h) => `
      <div class="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2 dark:border-slate-800">
        <div class="min-w-0">
          <p class="truncate text-sm font-bold text-slate-800 dark:text-slate-100">${esc(h.nombre)}
            ${h.requiere_acta_recojo ? '<span class="ml-1 badge-tardanza">Acta 15 min</span>' : ''}
          </p>
          <p class="text-xs font-semibold text-emerald-600 dark:text-emerald-400">${esc(h.rango_texto)}</p>
        </div>
        <div class="flex shrink-0 gap-1.5">
          <button type="button" class="btn-soft !px-2 !py-1 text-xs" data-edit-hor="${h.id}">Editar</button>
          <button type="button" class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-del-hor="${h.id}">Eliminar</button>
        </div>
      </div>`
      )
      .join('');

    $$('[data-edit-hor]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormHorario(Number(btn.dataset.editHor)));
    });
    $$('[data-del-hor]', cont).forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('¿Eliminar este horario?')) return;
        try {
          await api(`/api/horarios/${btn.dataset.delHor}`, { method: 'DELETE' });
          toast('Horario eliminado.', 'ok');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  function abrirFormHorario(id = null) {
    $('#formHorario').reset();
    $('#horId').value = id || '';
    if (id) {
      const h = acadState.horarios.find((x) => x.id === id);
      if (h) {
        $('#modalHorarioTitulo').textContent = `Editar ${h.nombre}`;
        $('#horNombre').value = h.nombre;
        $('#horInicio').value = hhmm(h.hora_inicio);
        $('#horFin').value = hhmm(h.hora_fin);
        if ($('#horCapacidad')) $('#horCapacidad').value = h.capacidad_maxima ?? 20;
        $('#horActivo').checked = !!h.activo;
        if ($('#horRequiereActa')) $('#horRequiereActa').checked = !!h.requiere_acta_recojo;
      }
    } else {
      $('#modalHorarioTitulo').textContent = 'Nuevo horario';
      if ($('#horCapacidad')) $('#horCapacidad').value = 20;
      $('#horActivo').checked = true;
      if ($('#horRequiereActa')) $('#horRequiereActa').checked = false;
    }
    abrirModal('modalHorario');
  }

  function sincronizarProgramaModulo() {
    const selProg = $('#modPrograma');
    const selNivel = $('#modNivel');
    if (!selProg || !selNivel) return;
    const esNeuro = selProg.value === 'NEUROKIDS';
    const optSec = selNivel.querySelector('option[value="SECUNDARIA"]');
    if (optSec) optSec.disabled = esNeuro;
    if (esNeuro) selNivel.value = 'PRIMARIA';
  }

  function abrirFormModulo(id = null) {
    $('#formModulo').reset();
    $('#modId').value = id || '';
    if (id) {
      const m = acadState.modulos.find((x) => x.id === id);
      if (m) {
        $('#modalModuloTitulo').textContent = `Editar ${m.nombre}`;
        if ($('#modPrograma')) $('#modPrograma').value = m.programa || acadState.programaActivo;
        $('#modNombre').value = m.nombre;
        $('#modNivel').value = m.nivel;
        $('#modDesc').value = m.descripcion || '';
        $('#modActivo').checked = !!m.activo;
      }
    } else {
      $('#modalModuloTitulo').textContent = `Nuevo módulo (${nombrePrograma(acadState.programaActivo)})`;
      if ($('#modPrograma')) $('#modPrograma').value = acadState.programaActivo;
      $('#modNivel').value = 'PRIMARIA';
      $('#modActivo').checked = true;
    }
    sincronizarProgramaModulo();
    abrirModal('modalModulo');
  }

  function sincronizarProgramaAsignacion() {
    const prog = $('#asigPrograma') ? $('#asigPrograma').value : acadState.programaActivo;
    const esNeuro = prog === 'NEUROKIDS';
    if ($('#asigModuloWrap')) $('#asigModuloWrap').hidden = esNeuro;
    if ($('#asigModulo')) $('#asigModulo').required = !esNeuro;
    const lblDoc = $('label[for="asigDocente"]');
    if (lblDoc) lblDoc.textContent = esNeuro ? 'Coach' : 'Docente';
  }

  async function abrirFormAsignacion(id = null) {
    await llenarSelectDocentesEstudiantes();
    const prog = acadState.programaActivo;
    const [mods, hors] = await Promise.all([
      api(`/api/modulos?programa=${encodeURIComponent(prog)}`),
      api('/api/horarios'),
    ]);
    acadState.modulos = mods;
    acadState.horarios = hors;

    $('#asigModulo').innerHTML = mods
      .filter((m) => m.activo)
      .map((m) => `<option value="${m.id}">${esc(m.nombre)} (${nombrePrograma(m.programa)} · ${esc(m.nivel)})</option>`)
      .join('');
    $('#asigHorario').innerHTML = hors
      .filter((h) => h.activo)
      .map(
        (h) =>
          `<option value="${h.id}">${esc(h.nombre)} · ${esc(h.rango_texto)}${h.requiere_acta_recojo ? ' [Acta 15m]' : ''}</option>`
      )
      .join('');

    $('#formAsignacion').reset();
    $('#asigId').value = id || '';
    if (id) {
      const a = acadState.asignaciones.find((x) => x.id === id);
      if (a) {
        if ($('#asigPrograma')) $('#asigPrograma').value = a.programa || prog;
        $('#modalAsigTitulo').textContent = a.programa === 'NEUROKIDS' ? 'Editar asignación de coach' : 'Editar asignación';
        $('#asigDocente').value = String(a.docente_id);
        $('#asigModulo').value = a.modulo_id ? String(a.modulo_id) : '';
        $('#asigHorario').value = String(a.horario_id);
        $('#asigCapacidad').value = a.capacidad_maxima;
        $('#asigActivo').checked = !!a.activo;
      }
    } else {
      if ($('#asigPrograma')) $('#asigPrograma').value = prog;
      $('#modalAsigTitulo').textContent = prog === 'NEUROKIDS' ? 'Asignar coach a horario' : 'Asignar docente a módulo y horario';
      $('#asigCapacidad').value = 20;
      $('#asigActivo').checked = true;
    }
    sincronizarProgramaAsignacion();
    abrirModal('modalAsignacion');
  }

  /* ------------------------------------------------------------------ */
  /* DIRECCIÓN / ADMIN: Estudiantes                                      */
  /* ------------------------------------------------------------------ */
  async function llenarSelectAsignacionesMatricula(
    nivelFiltro = '',
    asignacionActualId = null,
    programaFiltro = null
  ) {
    const prog = programaFiltro || ($('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo);
    const asignaciones = await api('/api/asignaciones?solo_activos=true');
    acadState.asignaciones = asignaciones;
    const sel = $('#estAsignacion');
    if (!sel) return;

    const delPrograma = asignaciones.filter(
      (a) => (a.programa || 'MATEMATICAS') === prog || a.id === Number(asignacionActualId)
    );
    const filtradas = nivelFiltro
      ? delPrograma.filter((a) => a.nivel === nivelFiltro || a.id === Number(asignacionActualId))
      : delPrograma;
    const listaFinal = filtradas.length ? filtradas : delPrograma;

    sel.innerHTML =
      '<option value="">Selecciona un módulo y horario...</option>' +
      listaFinal
        .map((a) => {
          const lleno = a.vacantes_disponibles <= 0 && a.id !== Number(asignacionActualId);
          const cupoTxt =
            a.vacantes_disponibles <= 0
              ? 'SIN VACANTES / LLENO'
              : `${a.vacantes_disponibles} vacante${a.vacantes_disponibles === 1 ? '' : 's'}`;
          return `<option value="${a.id}" data-vacantes="${a.vacantes_disponibles}" data-requiere-acta="${
            a.requiere_acta_recojo ? '1' : '0'
          }" ${lleno ? 'disabled' : ''}>${esc(
            a.modulo_nombre
          )} | ${esc(a.horario_texto)} — ${esc(a.docente_nombre)} (${cupoTxt})${
            a.requiere_acta_recojo ? ' [Acta 15m]' : ''
          }</option>`;
        })
        .join('');

    if (asignacionActualId) {
      sel.value = String(asignacionActualId);
    }
    verificarVacanteSeleccionada(asignacionActualId);
  }

  async function llenarSelectHorariosNeurokids(horarioActualId = null, targetSel = '#estHorarioNeuro') {
    const vacs = await api('/api/horarios/vacantes-neurokids?solo_activos=true');
    acadState.vacantesNeurokids = vacs;
    const sel = $(targetSel);
    if (!sel) return vacs;
    sel.innerHTML =
      '<option value="">Selecciona un horario...</option>' +
      vacs
        .map((h) => {
          const lleno = h.vacantes_disponibles <= 0 && h.horario_id !== Number(horarioActualId);
          const cupoTxt =
            h.vacantes_disponibles <= 0
              ? 'SIN VACANTES / LLENO'
              : `${h.vacantes_disponibles} vacante${h.vacantes_disponibles === 1 ? '' : 's'} (LMV:${h.vacantes_lmv} / MJS:${h.vacantes_mjs})`;
          return `<option value="${h.horario_id}" data-vacantes="${h.vacantes_disponibles}" data-requiere-acta="${
            h.requiere_acta_recojo ? '1' : '0'
          }" ${lleno ? 'disabled' : ''}>${esc(h.nombre)} | ${esc(h.rango_texto)} — ${cupoTxt}${
            h.requiere_acta_recojo ? ' [Acta 15m]' : ''
          }</option>`;
        })
        .join('');
    if (horarioActualId) sel.value = String(horarioActualId);
    return vacs;
  }

  function actualizarCheckActaPorAsignacion(mantenerActual = false) {
    const prog = $('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo;
    const chk = $('#estGeneraActa');
    const hint = $('#estActaHint');
    if (!chk) return;
    let requiere = false;
    if (prog === 'NEUROKIDS') {
      const val = Number($('#estHorarioNeuro')?.value || 0);
      const hor = acadState.vacantesNeurokids.find((h) => h.horario_id === val);
      requiere = !!(hor && hor.requiere_acta_recojo);
    } else {
      const val = Number($('#estAsignacion')?.value || 0);
      const asig = acadState.asignaciones.find((a) => a.id === val);
      requiere = !!(asig && asig.requiere_acta_recojo);
    }
    if (!mantenerActual) {
      chk.checked = requiere;
    }
    if (hint) {
      hint.textContent = requiere
        ? 'Horario de cierre detectado: el Acta de Compromiso (15 min) se marcó automáticamente.'
        : 'Opcional en este horario: puedes marcarlo manualmente si el apoderado solicita el acta.';
    }
  }

  function sincronizarProgramaEstudiante(programa, gradoActual = '') {
    const selNivel = $('#estNivel');
    if (!selNivel) return;
    const esNeuro = programa === 'NEUROKIDS';
    if ($('#estAsignacionWrap')) $('#estAsignacionWrap').hidden = esNeuro;
    if ($('#estAsignacion')) $('#estAsignacion').required = !esNeuro;
    if ($('#estHorarioNeuroWrap')) $('#estHorarioNeuroWrap').hidden = !esNeuro;
    if ($('#estHorarioNeuro')) $('#estHorarioNeuro').required = esNeuro;
    if ($('#estInterdiarioWrap')) $('#estInterdiarioWrap').hidden = !esNeuro;
    if (!esNeuro && $('#estDiasAsistencia')) $('#estDiasAsistencia').value = 'LUN_SAB';
    if ($('#estDiasExtraWrap')) {
      $('#estDiasExtraWrap').hidden = !esNeuro || !($('#estHorarioExtra')?.value);
    }
    const optSec = selNivel.querySelector('option[value="SECUNDARIA"]');
    if (optSec) optSec.disabled = esNeuro;
    if (esNeuro) {
      selNivel.value = 'PRIMARIA';
      poblarGradosCascada('PRIMARIA', gradoActual);
    } else {
      poblarGradosCascada(selNivel.value || 'PRIMARIA', gradoActual);
    }
  }

  function verificarVacanteSeleccionada(asignacionOriginalId = null) {
    const prog = $('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo;
    const btn = $('#btnGuardarEstudiante');
    if (!btn) return;
    if (prog === 'NEUROKIDS') {
      const sel = $('#estHorarioNeuro');
      const aviso = $('#estVacanteNeuroAviso');
      if (!sel || !aviso) return;
      const val = Number(sel.value || 0);
      const origHor = Number(sel.dataset.originalId || 0);
      const hor = acadState.vacantesNeurokids.find((h) => h.horario_id === val);
      if (hor && hor.vacantes_disponibles <= 0 && val !== origHor) {
        aviso.textContent = 'No quedan vacantes disponibles en este horario';
        aviso.classList.remove('hidden');
        btn.disabled = true;
      } else {
        aviso.classList.add('hidden');
        btn.disabled = false;
      }
      return;
    }
    const sel = $('#estAsignacion');
    const aviso = $('#estVacanteAviso');
    if (!sel || !aviso) return;
    const val = Number(sel.value || 0);
    if (!val) {
      aviso.classList.add('hidden');
      btn.disabled = false;
      return;
    }
    const asig = acadState.asignaciones.find((a) => a.id === val);
    if (asig && asig.vacantes_disponibles <= 0 && val !== Number(asignacionOriginalId)) {
      aviso.textContent = 'No quedan vacantes disponibles en este módulo y horario';
      aviso.classList.remove('hidden');
      btn.disabled = true;
    } else {
      aviso.classList.add('hidden');
      btn.disabled = false;
    }
  }

  async function cargarEstudiantes() {
    aplicarProgramaUI();
    await llenarSelectDocentesEstudiantes();
    const params = new URLSearchParams();
    params.set('programa', acadState.programaActivo);
    const q = ($('#estBuscar') ? $('#estBuscar').value : '').trim();
    const nivel = $('#estFiltroNivel') ? $('#estFiltroNivel').value : '';
    const docId = $('#estFiltroDocente') ? $('#estFiltroDocente').value : '';
    const vig = $('#estFiltroVigencia') ? $('#estFiltroVigencia').value : '';
    if (q) params.set('q', q);
    if (nivel && acadState.programaActivo !== 'NEUROKIDS') params.set('nivel', nivel);
    if (docId) params.set('docente_id', docId);
    if (vig) params.set('vigencia', vig);

    const lista = await api(`/api/estudiantes?${params.toString()}`);
    acadState.estudiantes = lista;

    $('#estStatTotal').textContent = lista.length;
    $('#estStatVigentes').textContent = lista.filter((x) => x.estado_vigencia === 'VIGENTE').length;
    $('#estStatGracia').textContent = lista.filter((x) => x.estado_vigencia === 'GRACIA').length;
    $('#estStatCaducados').textContent = lista.filter((x) => x.estado_vigencia === 'CADUCADO').length;
    $('#estStatAdelanto').textContent = soles(lista.reduce((s, x) => s + Number(x.adelanto || 0), 0));
    $('#estStatSaldo').textContent = soles(lista.reduce((s, x) => s + Number(x.saldo || 0), 0));

    const tbody = $('#listaEstudiantes');
    $('#estVacio').hidden = lista.length > 0;
    tbody.innerHTML = lista
      .map(
        (e) => `
      <tr class="${e.estado_vigencia === 'CADUCADO' ? 'opacity-70' : ''}">
        <td class="td whitespace-nowrap">
          <p class="font-mono text-xs font-bold text-slate-900 dark:text-white">${esc(e.numero_matricula)}</p>
          <p class="font-mono text-[11px] font-semibold text-emerald-600 dark:text-emerald-400">${esc(e.qr_token)}</p>
        </td>
        <td class="td">
          <p class="font-semibold text-slate-900 dark:text-white">${esc(e.nombre_completo)}</p>
          <p class="text-xs text-slate-500 dark:text-slate-400">${esc(e.nivel)} · ${esc(e.grado)}${e.edad ? ` · ${e.edad} años` : ''}</p>
        </td>
        <td class="td">
          <p class="text-xs font-medium text-slate-800 dark:text-slate-200">${esc(e.apoderado_nombre || '—')}</p>
          ${
            e.apoderado_telefono
              ? `<p class="text-[11px] text-slate-500 dark:text-slate-400">
                   <a href="tel:${esc(e.apoderado_telefono)}" class="hover:underline">${esc(e.apoderado_telefono)}</a>
                   · <a href="https://wa.me/${encodeURIComponent(e.apoderado_telefono.replace(/\\D/g, ''))}" target="_blank" rel="noopener" class="text-emerald-600 hover:underline dark:text-emerald-400">WA</a>
                 </p>`
              : ''
          }
          ${
            e.telefono_apoderado_2 || e.apoderado_2_nombre
              ? `<p class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                   Resp. 2: ${esc(e.apoderado_2_nombre || '')}
                   ${
                     e.telefono_apoderado_2
                       ? `<a href="tel:${esc(e.telefono_apoderado_2)}" class="hover:underline">${esc(e.telefono_apoderado_2)}</a> · <a href="https://wa.me/${encodeURIComponent(e.telefono_apoderado_2.replace(/\\D/g, ''))}" target="_blank" rel="noopener" class="text-emerald-600 hover:underline dark:text-emerald-400">WA</a>`
                       : ''
                   }
                 </p>`
              : ''
          }
        </td>
        <td class="td whitespace-nowrap text-xs">
          <p class="font-medium text-emerald-600 dark:text-emerald-400">Adelanto: ${soles(e.adelanto)}</p>
          <p class="font-bold ${Number(e.saldo) > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-slate-400'}">Saldo: ${soles(e.saldo)}</p>
        </td>
        <td class="td text-xs">
          <p class="font-semibold text-slate-800 dark:text-slate-100">${esc(e.modulo_nombre || 'Sin módulo')}</p>
          ${badgeDiasHorarioHTML(e)}
          ${
            e.programa === 'NEUROKIDS' && !e.docente_id
              ? ''
              : `<p class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">${e.programa === 'NEUROKIDS' ? 'Coach' : 'Docente'}: ${esc(e.docente_nombre || 'Sin asignar')}</p>`
          }
        </td>
        <td class="td whitespace-nowrap text-xs">
          <p>${fechaCorta(e.fecha_comienzo)}</p>
          <p class="text-slate-400">al ${fechaCorta(e.fecha_finalizacion)}</p>
          ${e.genera_acta_recojo ? '<span class="badge-tardanza mt-0.5 inline-block">Acta 15m</span>' : ''}
        </td>
        <td class="td whitespace-nowrap">${badgeVigenciaHTML(e)}</td>
        <td class="td text-right whitespace-nowrap">
          <div class="inline-flex items-center gap-1.5">
            <button type="button" class="btn-soft !px-2.5 !py-1.5 text-xs" data-est-edit="${e.id}">Editar</button>
            <details class="menu-dropdown">
              <summary class="btn-soft !px-2.5 !py-1.5 text-xs cursor-pointer">
                <span>Opciones</span>
                <svg class="h-3.5 w-3.5 opacity-60" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 0 1 1.06.02L10 11.17l3.71-3.94a.75.75 0 1 1 1.08 1.04l-4.25 4.5a.75.75 0 0 1-1.08 0l-4.25-4.5a.75.75 0 0 1 .02-1.06Z" clip-rule="evenodd" /></svg>
              </summary>
              <div class="menu-dropdown-panel">
                <button type="button" class="menu-item" data-est-cred="${e.id}">Ver credencial QR</button>
                ${
                  e.genera_acta_recojo
                    ? `<button type="button" class="menu-item" data-est-acta="${e.id}">Imprimir Acta A4</button>`
                    : ''
                }
                <button type="button" class="menu-item-danger" data-est-del="${e.id}">Eliminar estudiante</button>
              </div>
            </details>
          </div>
        </td>
      </tr>`
      )
      .join('');

    $$('[data-est-acta]', tbody).forEach((btn) => {
      btn.addEventListener('click', () => abrirActaEstudiante(Number(btn.dataset.estActa)));
    });

    $$('[data-est-cred]', tbody).forEach((btn) => {
      btn.addEventListener('click', () => {
        const est = acadState.estudiantes.find((x) => x.id === Number(btn.dataset.estCred));
        if (est) abrirCredencialEstudiante(est.id, est.nombre_completo, est.qr_token);
      });
    });

    $$('[data-est-edit]', tbody).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormEstudiante(Number(btn.dataset.estEdit)));
    });

    $$('[data-est-del]', tbody).forEach((btn) => {
      btn.addEventListener('click', async () => {
        const est = acadState.estudiantes.find((x) => x.id === Number(btn.dataset.estDel));
        if (!est) return;
        if (!confirm(`¿Eliminar al estudiante ${est.nombre_completo}? Se perderán sus asistencias y notas.`)) return;
        try {
          await api(`/api/estudiantes/${est.id}`, { method: 'DELETE' });
          toast('Estudiante eliminado.', 'ok');
          cargarEstudiantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  async function llenarHorariosExtraSelect(horarioExtraActual = null, programa = null) {
    const prog = programa || ($('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo) || 'MATEMATICAS';
    let lista = [];
    try {
      lista = await api(`/api/horarios?programa=${encodeURIComponent(prog)}`);
    } catch (_) {}
    const sel = $('#estHorarioExtra');
    if (!sel) return;
    sel.innerHTML =
      '<option value="">Sin segundo turno</option>' +
      lista
        .filter((h) => h.activo)
        .map((h) => `<option value="${h.id}">${esc(h.nombre)} · ${esc(h.rango_texto)}</option>`)
        .join('');
    if (horarioExtraActual) sel.value = String(horarioExtraActual);
    if ($('#estDiasExtraWrap')) $('#estDiasExtraWrap').hidden = !sel.value;
  }

  function sincronizarAvanceDobleForm() {
    const esNeuro = ($('#estPrograma')?.value || acadState.programaActivo) === 'NEUROKIDS';
    const dias = $('#estDiasAsistencia')?.value || 'LMV';
    const extra = $('#estHorarioExtra')?.value || '';
    if ($('#estInterdiarioWrap')) $('#estInterdiarioWrap').hidden = !esNeuro;
    if ($('#estDiasExtraWrap')) $('#estDiasExtraWrap').hidden = !esNeuro || !extra;
    if ($('#estAvanceDoble')) {
      if ((esNeuro && dias === 'LUN_SAB') || !!extra) {
        $('#estAvanceDoble').checked = true;
      }
    }
  }

  async function abrirFormEstudiante(
    id = null,
    presetAsignacionId = null,
    presetNivel = null,
    presetPrograma = null,
    presetHorarioId = null
  ) {
    const form = $('#formEstudiante');
    form.reset();
    $('#estId').value = id || '';

    let programa = presetPrograma || acadState.programaActivo || 'MATEMATICAS';
    let nivel = presetNivel || 'PRIMARIA';
    let grado = '';
    let asigId = presetAsignacionId || null;
    let horId = presetHorarioId || null;
    let generaActa = false;
    let diasAsist = 'LMV';
    let esAvanceDoble = false;
    let horarioExtraId = null;
    let diasExtra = 'LMV';

    if (id) {
      const e = acadState.estudiantes.find((x) => x.id === id);
      if (e) {
        programa = e.programa || programa;
        nivel = e.nivel || 'PRIMARIA';
        grado = e.grado || '';
        asigId = e.asignacion_id || null;
        horId = e.horario_id || null;
        generaActa = !!e.genera_acta_recojo;
        diasAsist = e.dias_asistencia || 'LMV';
        esAvanceDoble = !!e.es_avance_doble;
        horarioExtraId = e.horario_extra_id || null;
        diasExtra = e.dias_horario_extra || 'LMV';
        $('#modalEstudianteTitulo').textContent = `Editar a ${e.nombre_completo}`;
        $('#estMatricula').value = e.numero_matricula || '';
        $('#estNombres').value = e.nombres || '';
        $('#estApellidos').value = e.apellidos || '';
        $('#estEdad').value = e.edad ?? '';
        $('#estAdelanto').value = Number(e.adelanto || 0).toFixed(2);
        $('#estSaldo').value = Number(e.saldo || 0).toFixed(2);
        $('#estApoderado').value = e.apoderado_nombre || '';
        $('#estApoderadoTel').value = e.apoderado_telefono || '';
        if ($('#estApoderado2')) $('#estApoderado2').value = e.apoderado_2_nombre || '';
        if ($('#estApoderadoTel2')) $('#estApoderadoTel2').value = e.telefono_apoderado_2 || '';
        $('#estFechaInicio').value = e.fecha_comienzo;
        $('#estFechaFin').value = e.fecha_finalizacion;
      }
    } else {
      $('#modalEstudianteTitulo').textContent = `Matricular en ${nombrePrograma(programa)}`;
      $('#estFechaInicio').value = hoyISO();
      $('#estFechaFin').value = sumarDias(hoyISO(), 30);
      $('#estAdelanto').value = '0.00';
      $('#estSaldo').value = '0.00';
    }

    if (programa === 'NEUROKIDS') nivel = 'PRIMARIA';
    if ($('#estPrograma')) $('#estPrograma').value = programa;
    $('#estNivel').value = nivel;
    sincronizarProgramaEstudiante(programa, grado);
    $('#estAsignacion').dataset.originalId = asigId ? String(asigId) : '';
    if ($('#estHorarioNeuro')) $('#estHorarioNeuro').dataset.originalId = horId ? String(horId) : '';
    await Promise.all([
      programa === 'NEUROKIDS'
        ? llenarSelectHorariosNeurokids(horId, '#estHorarioNeuro')
        : llenarSelectAsignacionesMatricula(nivel, asigId, programa),
      llenarHorariosExtraSelect(horarioExtraId, programa),
    ]);
    if ($('#estDiasAsistencia')) $('#estDiasAsistencia').value = diasAsist;
    if ($('#estDiasExtra')) $('#estDiasExtra').value = diasExtra;
    if ($('#estAvanceDoble')) $('#estAvanceDoble').checked = esAvanceDoble;
    sincronizarAvanceDobleForm();
    verificarVacanteSeleccionada(asigId);
    if (id) {
      if ($('#estGeneraActa')) $('#estGeneraActa').checked = generaActa;
      actualizarCheckActaPorAsignacion(true);
    } else {
      actualizarCheckActaPorAsignacion(false);
    }
    abrirModal('modalEstudiante');
  }

  /* ------------------------------------------------------------------ */
  /* DIRECCIÓN / ADMIN: Lista de Pre-evaluación (Lista de Espera)        */
  /* ------------------------------------------------------------------ */
  function poblarGradosEnSelect(selectSel, nivel, gradoActual = '') {
    const sel = $(selectSel);
    if (!sel) return;
    const lista = GRADOS_POR_NIVEL[nivel] || GRADOS_POR_NIVEL.PRIMARIA;
    sel.innerHTML = lista.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`).join('');
    sel.value = gradoActual && lista.includes(gradoActual) ? gradoActual : lista[0];
  }

  async function cargarPreevaluacion() {
    aplicarProgramaUI();
    const params = new URLSearchParams({
      estado_matricula: 'PREEVALUACION',
      programa: acadState.programaActivo,
    });
    const q = ($('#preEvalBuscar')?.value || '').trim();
    if (q) params.set('q', q);

    const lista = await api(`/api/estudiantes?${params.toString()}`);
    acadState.preevaluaciones = lista;
    if ($('#preEvalResumen')) {
      $('#preEvalResumen').textContent = `${lista.length} estudiante(s) en lista de espera`;
    }
    const badge = $('#badgePreEvalCount');
    if (badge && !q) {
      badge.textContent = String(lista.length);
      badge.hidden = lista.length === 0;
    }

    const tbody = $('#listaPreevaluacion');
    if ($('#preEvalVacio')) $('#preEvalVacio').hidden = lista.length > 0;
    if (!tbody) return;

    tbody.innerHTML = lista
      .map(
        (e) => `
      <tr>
        <td class="td whitespace-nowrap text-xs">
          <p class="font-semibold">${fechaCorta(e.fecha_preevaluacion || e.created_at)}</p>
          <p class="font-mono text-[11px] text-slate-400">${esc(e.numero_matricula)}</p>
        </td>
        <td class="td">
          <p class="font-semibold text-slate-900 dark:text-white">${esc(e.nombre_completo)}</p>
          <span class="badge-tardanza mt-0.5">Pendiente matrícula</span>
        </td>
        <td class="td text-xs">
          <p class="font-semibold">${esc(e.nivel)} · ${esc(e.grado)}</p>
          ${e.edad ? `<p class="text-slate-400">${e.edad} años</p>` : ''}
        </td>
        <td class="td text-xs">
          <p class="font-medium text-slate-800 dark:text-slate-200">${esc(e.apoderado_nombre || '—')}</p>
          ${
            e.apoderado_telefono
              ? `<p class="text-[11px] text-slate-500"><a href="tel:${esc(e.apoderado_telefono)}" class="hover:underline">${esc(e.apoderado_telefono)}</a> · <a href="https://wa.me/${encodeURIComponent(e.apoderado_telefono.replace(/\\D/g, ''))}" target="_blank" rel="noopener" class="text-emerald-600 hover:underline">WA</a></p>`
              : ''
          }
          ${
            e.telefono_apoderado_2 || e.apoderado_2_nombre
              ? `<p class="text-[11px] text-slate-500">Resp. 2: ${esc(e.apoderado_2_nombre || '')} ${
                  e.telefono_apoderado_2
                    ? `<a href="tel:${esc(e.telefono_apoderado_2)}" class="hover:underline">${esc(e.telefono_apoderado_2)}</a>`
                    : ''
                }</p>`
              : ''
          }
        </td>
        <td class="td text-xs max-w-[260px]">
          ${
            e.modulo_recomendado_nombre
              ? `<span class="badge-puntual mb-1 inline-block">Sugerido: ${esc(e.modulo_recomendado_nombre)}</span>`
              : ''
          }
          <p class="text-slate-600 dark:text-slate-300">${esc(e.observacion_preevaluacion || 'Aún sin evaluación registrada.')}</p>
        </td>
        <td class="td text-right whitespace-nowrap">
          <div class="inline-flex items-center gap-1.5">
            <button type="button" class="btn-soft !px-2.5 !py-1.5 text-xs" data-pre-eval="${e.id}">Evaluar</button>
            <button type="button" class="btn-primary !px-2.5 !py-1.5 text-xs" data-pre-matricular="${e.id}">Asignar y Matricular</button>
            <button type="button" class="btn-soft !px-2 !py-1.5 text-xs !text-rose-600" data-pre-del="${e.id}">Eliminar</button>
          </div>
        </td>
      </tr>`
      )
      .join('');

    $$('[data-pre-eval]', tbody).forEach((btn) => {
      btn.addEventListener('click', () => {
        const est = acadState.preevaluaciones.find((x) => x.id === Number(btn.dataset.preEval));
        if (est) abrirRegistrarEvaluacion(est);
      });
    });
    $$('[data-pre-matricular]', tbody).forEach((btn) => {
      btn.addEventListener('click', () => {
        const est = acadState.preevaluaciones.find((x) => x.id === Number(btn.dataset.preMatricular));
        if (est) abrirAsignarMatricula(est);
      });
    });
    $$('[data-pre-del]', tbody).forEach((btn) => {
      btn.addEventListener('click', async () => {
        const est = acadState.preevaluaciones.find((x) => x.id === Number(btn.dataset.preDel));
        if (!est) return;
        if (!confirm(`¿Quitar a ${est.nombre_completo} de la lista de Pre-evaluación?`)) return;
        try {
          await api(`/api/estudiantes/${est.id}`, { method: 'DELETE' });
          toast('Registro eliminado de Pre-evaluación.', 'ok');
          cargarPreevaluacion();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  async function llenarModulosRecomendados(selectSel, nivelFiltro = '', selectedId = null) {
    const sel = $(selectSel);
    if (!sel) return;
    try {
      const mods = await api('/api/modulos?programa=MATEMATICAS&solo_activos=true');
      const filtrados = nivelFiltro ? mods.filter((m) => m.nivel === nivelFiltro) : mods;
      const lista = filtrados.length ? filtrados : mods;
      sel.innerHTML =
        '<option value="">Por definir tras la evaluación</option>' +
        lista.map((m) => `<option value="${m.id}">${esc(m.nombre)} (${esc(m.nivel)})</option>`).join('');
      if (selectedId) sel.value = String(selectedId);
    } catch (_) {}
  }

  function sincronizarProgramaPreEval() {
    const prog = $('#prePrograma')?.value || acadState.programaActivo;
    const esNeuro = prog === 'NEUROKIDS';
    if ($('#preModRecWrap')) $('#preModRecWrap').hidden = esNeuro;
    const selNivel = $('#preNivel');
    if (selNivel) {
      const optSec = selNivel.querySelector('option[value="SECUNDARIA"]');
      if (optSec) optSec.disabled = esNeuro;
      if (esNeuro) selNivel.value = 'PRIMARIA';
      poblarGradosEnSelect('#preGrado', selNivel.value || 'PRIMARIA');
      if (!esNeuro) llenarModulosRecomendados('#preModRec', selNivel.value || 'PRIMARIA');
    }
  }

  async function abrirFormPreevaluacion() {
    const form = $('#formPreevaluacion');
    if (!form) return;
    form.reset();
    if ($('#prePrograma')) $('#prePrograma').value = acadState.programaActivo || 'MATEMATICAS';
    if ($('#preFecha')) $('#preFecha').value = hoyISO();
    sincronizarProgramaPreEval();
    abrirModal('modalPreevaluacion');
  }

  async function abrirRegistrarEvaluacion(est) {
    $('#formRegistrarEvaluacion').reset();
    $('#evalEstId').value = est.id;
    $('#evalAlumnoMeta').textContent = `${est.nombre_completo} · ${nombrePrograma(est.programa)} · ${est.grado}`;
    $('#evalFecha').value = est.fecha_preevaluacion || hoyISO();
    $('#evalObs').value = est.observacion_preevaluacion || '';
    const esNeuro = est.programa === 'NEUROKIDS';
    if ($('#evalModRecWrap')) $('#evalModRecWrap').hidden = esNeuro;
    if (!esNeuro) {
      await llenarModulosRecomendados('#evalModRec', est.nivel, est.modulo_recomendado_id);
    }
    abrirModal('modalRegistrarEvaluacion');
  }

  async function abrirAsignarMatricula(est) {
    $('#formAsignarMatricula').reset();
    const esNeuro = est.programa === 'NEUROKIDS';
    $('#asigMatEstId').value = est.id;
    $('#asigMatPrograma').value = est.programa;
    $('#asigMatAlumnoMeta').textContent = `${est.nombre_completo} · ${nombrePrograma(est.programa)} · ${est.nivel} · ${est.grado}`;
    $('#asigMatInicio').value = hoyISO();
    $('#asigMatFin').value = sumarDias(hoyISO(), 30);
    $('#asigMatAdelanto').value = '0.00';
    $('#asigMatSaldo').value = '0.00';
    $('#asigMatObs').value = est.observacion_preevaluacion || '';

    const evalBox = $('#asigMatEvalBox');
    if (evalBox) {
      const partes = [];
      if (est.modulo_recomendado_nombre) partes.push(`Módulo recomendado: ${est.modulo_recomendado_nombre}`);
      if (est.observacion_preevaluacion) partes.push(est.observacion_preevaluacion);
      evalBox.textContent = partes.join(' · ');
      evalBox.hidden = !partes.length;
    }

    if ($('#asigMatClaseWrap')) $('#asigMatClaseWrap').hidden = esNeuro;
    if ($('#asigMatAsignacion')) $('#asigMatAsignacion').required = !esNeuro;
    if ($('#asigMatHorarioWrap')) $('#asigMatHorarioWrap').hidden = !esNeuro;
    if ($('#asigMatHorario')) $('#asigMatHorario').required = esNeuro;
    if ($('#asigMatDiasWrap')) $('#asigMatDiasWrap').hidden = !esNeuro;

    if (esNeuro) {
      const vacs = await llenarSelectHorariosNeurokids(null, '#asigMatHorario');
      const selExtra = $('#asigMatHorarioExtra');
      if (selExtra) {
        selExtra.innerHTML =
          '<option value="">Sin segundo turno</option>' +
          vacs.map((h) => `<option value="${h.horario_id}">${esc(h.nombre)} · ${esc(h.rango_texto)}</option>`).join('');
      }
    } else {
      const asigs = await api('/api/asignaciones?programa=MATEMATICAS&solo_activos=true');
      acadState.asignaciones = asigs;
      const filtradas = asigs.filter((a) => a.nivel === est.nivel);
      const lista = filtradas.length ? filtradas : asigs;
      const sel = $('#asigMatAsignacion');
      if (sel) {
        sel.innerHTML =
          '<option value="">Selecciona una clase (Módulo · Horario · Docente)...</option>' +
          lista
            .map((a) => {
              const lleno = a.vacantes_disponibles <= 0;
              const recTag = est.modulo_recomendado_id && a.modulo_id === est.modulo_recomendado_id ? ' [Recomendado]' : '';
              const cupoTxt = lleno ? 'SIN VACANTES' : `${a.vacantes_disponibles} vacantes`;
              return `<option value="${a.id}" data-requiere-acta="${a.requiere_acta_recojo ? '1' : '0'}" ${lleno ? 'disabled' : ''}>${esc(a.modulo_nombre)}${recTag} | ${esc(a.horario_texto)} — ${esc(a.docente_nombre)} (${cupoTxt})</option>`;
            })
            .join('');
      }
    }
    abrirModal('modalAsignarMatricula');
  }

  /* ------------------------------------------------------------------ */
  /* DIRECCIÓN / ADMIN: Reportes Académicos                              */
  /* ------------------------------------------------------------------ */
  async function cargarReportesAcademicos() {
    await llenarSelectDocentesEstudiantes();
    if (!$('#repAcadDesde').value) $('#repAcadDesde').value = `${hoyISO().slice(0, 7)}-01`;
    if (!$('#repAcadHasta').value) $('#repAcadHasta').value = hoyISO();

    const params = new URLSearchParams({
      desde: $('#repAcadDesde').value,
      hasta: $('#repAcadHasta').value,
    });
    if ($('#repAcadPrograma') && $('#repAcadPrograma').value) {
      params.set('programa', $('#repAcadPrograma').value);
    }
    if ($('#repAcadDocente').value) params.set('docente_id', $('#repAcadDocente').value);

    const data = await api(`/api/academico/reportes?${params.toString()}`);
    const r = data.resumen || {};
    $('#repAcadTotalEst').textContent = r.total_estudiantes ?? 0;
    $('#repAcadAsist').textContent = r.asistencias_periodo ?? 0;
    $('#repAcadEx').textContent = r.examenes ?? 0;
    $('#repAcadSaldo').textContent = soles(r.total_saldo);

    const asists = data.asistencias || [];
    $('#repAcadAsistVacio').hidden = asists.length > 0;
    $('#repAcadTablaAsist').innerHTML = asists
      .map(
        (a) => `
      <tr>
        <td class="td whitespace-nowrap text-xs">${fechaCorta(a.fecha)} ${a.hora_escaneo ? hhmm(a.hora_escaneo) : ''}</td>
        <td class="td text-xs">
          <p class="font-semibold">${esc(a.estudiante_nombre)}</p>
          <p class="text-[11px] text-slate-400">${esc(a.estudiante_grado)} ${a.modulo_nombre ? '· ' + esc(a.modulo_nombre) : ''}</p>
        </td>
        <td class="td text-xs">${esc(a.docente_nombre || '—')}</td>
        <td class="td">${badgeAsistenciaEstHTML(a.estado)}</td>
      </tr>`
      )
      .join('');

    const obs = data.observaciones || [];
    $('#repAcadObsVacio').hidden = obs.length > 0;
    $('#repAcadListaObs').innerHTML = obs
      .map(
        (o) => `
      <div class="p-3">
        <div class="flex items-center justify-between gap-2 text-xs">
          <span class="font-bold text-slate-800 dark:text-slate-100">${esc(o.estudiante_nombre)}</span>
          <span class="text-slate-400">${fechaCorta(o.fecha)} · ${esc(o.docente_nombre)}</span>
        </div>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-300">${esc(o.comentario)}</p>
      </div>`
      )
      .join('');
  }

  /* ------------------------------------------------------------------ */
  /* PORTAL DOCENTE: Selector de Bloque y Mis Alumnos                    */
  /* ------------------------------------------------------------------ */
  async function cargarBloquesPortal() {
    const data = await api('/api/portal/bloques');
    const todos = data.bloques || [];
    acadState.portalBloques = todos.filter((b) => String(b.programa || 'MATEMATICAS').toUpperCase() === 'MATEMATICAS');
    const sel = $('#portalBloqueSelect');
    const badge = $('#portalBloqueBadge');
    if (!sel) return;

    const prev = acadState.portalBloqueId;
    sel.innerHTML = acadState.portalBloques.length
      ? acadState.portalBloques
          .map(
            (b) =>
              `<option value="${b.id}">[Matemáticas] ${esc(b.modulo_nombre)} | ${esc(b.horario_texto)} (${b.matriculados_actuales} activos)</option>`
          )
          .join('') + '<option value="">Todos mis bloques de Matemáticas</option>'
      : '<option value="">Sin bloques de Matemáticas</option>';

    if (prev !== undefined && prev !== '' && acadState.portalBloques.some((b) => String(b.id) === String(prev))) {
      sel.value = String(prev);
    } else if (data.bloque_actual_id && acadState.portalBloques.some((b) => String(b.id) === String(data.bloque_actual_id))) {
      sel.value = String(data.bloque_actual_id);
    } else if (acadState.portalBloques.length) {
      sel.value = String(acadState.portalBloques[0].id);
    } else {
      sel.value = '';
    }
    acadState.portalBloqueId = sel.value;

    const activo = acadState.portalBloques.find((b) => String(b.id) === String(sel.value));
    if (badge) {
      badge.textContent = activo
        ? `Matemáticas · ${activo.nivel} · Aforo ${activo.matriculados_actuales}/${activo.capacidad_maxima}`
        : `${acadState.portalBloques.length} bloque(s) de Matemáticas (Neurokids solo gestiona matrículas)`;
    }
  }

  function bloqueParam() {
    return acadState.portalBloqueId ? `asignacion_id=${encodeURIComponent(acadState.portalBloqueId)}` : '';
  }

  function solicitarConfirmacionManual(est, estadoInicial) {
    abrirConfirmacionAsistenciaEst({
      est,
      estadoInicial,
      esEscaneo: false,
      onConfirm: async (estadoElegido) => {
        try {
          await api('/api/portal/asistencias/manual', {
            method: 'POST',
            body: {
              estudiante_id: est.id,
              estado: estadoElegido,
              asignacion_id: acadState.portalBloqueId ? Number(acadState.portalBloqueId) : null,
            },
          });
          toast(`Asistencia confirmada como ${estadoElegido} para ${est.nombre_completo}.`, 'ok');
          cargarPortalAlumnos();
        } catch (err) {
          toast(err.message, 'error');
        }
      },
    });
  }

  function pintarChecklistNeurokids() {
    const card = $('#neurokidsListaCard');
    const body = $('#neurokidsListaBody');
    if (card) card.hidden = true;
    if (body) body.innerHTML = '';
  }

  async function cargarPortalAlumnos() {
    await cargarBloquesPortal();
    const q = ($('#portalBuscarAlumno') ? $('#portalBuscarAlumno').value : '').trim();
    const qp = new URLSearchParams();
    if (acadState.portalBloqueId) qp.set('asignacion_id', acadState.portalBloqueId);
    const qpAl = new URLSearchParams(qp);
    if (q) qpAl.set('q', q);

    const [resumen, alumnos] = await Promise.all([
      api(`/api/portal/resumen?${qp.toString()}`),
      api(`/api/portal/alumnos?${qpAl.toString()}`),
    ]);
    acadState.portalAlumnos = alumnos;

    const nom = (resumen.docente && resumen.docente.nombre) || (USER && USER.nombre) || 'Docente';
    $('#portalSaludo').textContent = `Portal Docente · ${nom}`;
    $('#pStatTotal').textContent = resumen.total_alumnos ?? 0;
    $('#pStatVigentes').textContent = resumen.vigentes ?? 0;
    $('#pStatGracia').textContent = resumen.en_gracia ?? 0;
    $('#pStatAsistHoy').textContent = resumen.asistencias_hoy ?? 0;
    $('#pStatExamenes').textContent = resumen.total_examenes ?? 0;

    pintarChecklistNeurokids(alumnos);

    const cont = $('#portalListaAlumnos');
    $('#portalAlumnosVacio').hidden = alumnos.length > 0;
    cont.innerHTML = alumnos
      .map(
        (a) => `
      <div class="card card-hover p-4">
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400">[${esc(nombrePrograma(a.programa))}] ${esc(a.numero_matricula)} · ${esc(a.qr_token)}</p>
            <p class="truncate text-base font-bold text-slate-900 dark:text-white">${esc(a.nombre_completo)}</p>
            <p class="text-xs font-medium text-slate-500 dark:text-slate-400">${esc(a.nivel)} · ${esc(a.grado)}${a.edad ? ` · ${a.edad} años` : ''}</p>
            <p class="text-[11px] font-semibold text-slate-500 dark:text-slate-400">${esc(a.modulo_nombre)} · ${esc(a.horario_texto)}</p>
          </div>
          ${badgeVigenciaHTML(a)}
        </div>
        <p class="mt-2 text-xs text-slate-500 dark:text-slate-400">
          Periodo: ${fechaCorta(a.fecha_comienzo)} al ${fechaCorta(a.fecha_finalizacion)}
        </p>
        <div class="mt-2 flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-slate-500 dark:text-slate-400">Hoy:</span>
          ${badgeAsistenciaEstHTML(a.asistencia_hoy)}
        </div>
        <div class="mt-3 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3 dark:border-slate-800">
          <button type="button" class="btn-soft !px-2 !py-1 text-xs" data-asist-manual="${a.id}" data-estado="PRESENTE" ${!a.permite_escaneo ? 'disabled' : ''}>Presente</button>
          <button type="button" class="btn-soft !px-2 !py-1 text-xs" data-asist-manual="${a.id}" data-estado="TARDANZA" ${!a.permite_escaneo ? 'disabled' : ''}>Tardanza</button>
          <button type="button" class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-asist-manual="${a.id}" data-estado="FALTA">Falta</button>
        </div>
        <div class="mt-2 flex gap-2">
          <button type="button" class="btn-primary flex-1 !py-2 text-xs" data-ver-detalle="${a.id}">
            Notas y Obs. (${a.total_observaciones || 0})
          </button>
          <button type="button" class="btn-soft !px-3 !py-2 text-xs" data-portal-cred="${a.id}">QR</button>
        </div>
      </div>`
      )
      .join('');

    $$('[data-asist-manual]', cont).forEach((btn) => {
      btn.addEventListener('click', () => {
        const est = acadState.portalAlumnos.find((x) => x.id === Number(btn.dataset.asistManual));
        if (est) solicitarConfirmacionManual(est, btn.dataset.estado);
      });
    });

    $$('[data-ver-detalle]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirDetalleAlumno(Number(btn.dataset.verDetalle)));
    });

    $$('[data-portal-cred]', cont).forEach((btn) => {
      btn.addEventListener('click', () => {
        const est = acadState.portalAlumnos.find((x) => x.id === Number(btn.dataset.portalCred));
        if (est) abrirCredencialEstudiante(est.id, est.nombre_completo, est.qr_token);
      });
    });
  }

  async function abrirDetalleAlumno(estudianteId) {
    const data = await api(`/api/portal/alumnos/${estudianteId}/detalle`);
    const est = data.estudiante;
    $('#obsEstudianteId').value = est.id;
    $('#obsFecha').value = hoyISO();
    $('#obsComentario').value = '';
    $('#detAlumnoNombre').textContent = est.nombre_completo;
    $('#detAlumnoMeta').textContent = `${est.numero_matricula} · ${est.nivel} · ${est.grado} · ${est.modulo_nombre} (${est.horario_texto})`;

    const notasBox = $('#detAlumnoNotas');
    const cals = data.calificaciones || [];
    notasBox.innerHTML = cals.length
      ? cals
          .map(
            (c) => `
          <div class="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-800">
            <div>
              <p class="font-semibold text-slate-800 dark:text-slate-100">${esc(c.examen_titulo)}</p>
              <p class="text-[11px] text-slate-400">${c.fecha_evaluacion ? fechaCorta(c.fecha_evaluacion) : ''}</p>
            </div>
            <span class="font-mono text-sm font-extrabold text-emerald-600 dark:text-emerald-400">${Number(c.nota).toFixed(2)}</span>
          </div>`
          )
          .join('')
      : '<p class="text-xs text-slate-400">Sin calificaciones registradas.</p>';

    const asistBox = $('#detAlumnoAsistencias');
    const asists = data.asistencias || [];
    asistBox.innerHTML = asists.length
      ? asists
          .slice(0, 8)
          .map(
            (a) => `
          <div class="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-800">
            <span>${fechaCorta(a.fecha)}${a.hora_escaneo ? ' · ' + hhmm(a.hora_escaneo) : ''}</span>
            ${badgeAsistenciaEstHTML(a.estado)}
          </div>`
          )
          .join('')
      : '<p class="text-xs text-slate-400">Sin asistencias registradas.</p>';

    const obsBox = $('#detAlumnoObservaciones');
    const obs = data.observaciones || [];
    obsBox.innerHTML = obs.length
      ? obs
          .map(
            (o) => `
          <div class="flex items-start justify-between gap-2 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
            <div>
              <p class="text-xs font-bold text-slate-500 dark:text-slate-400">${fechaCorta(o.fecha)}</p>
              <p class="mt-0.5 text-sm text-slate-800 dark:text-slate-100">${esc(o.comentario)}</p>
            </div>
            <button type="button" class="btn-soft !px-2 !py-1 text-xs !text-rose-600" data-del-obs="${o.id}">Eliminar</button>
          </div>`
          )
          .join('')
      : '<p class="text-xs text-slate-400">No hay observaciones registradas.</p>';

    $$('[data-del-obs]', obsBox).forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await api(`/api/portal/observaciones/${btn.dataset.delObs}`, { method: 'DELETE' });
          toast('Observación eliminada.', 'ok');
          await abrirDetalleAlumno(est.id);
          cargarPortalAlumnos();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });

    abrirModal('modalAlumnoDetalle');
  }

  /* ------------------------------------------------------------------ */
  /* PORTAL DOCENTE: Escáner QR de Alumnos (Optimistic UI < 150 ms)      */
  /* ------------------------------------------------------------------ */
  async function cargarPortalEscaner() {
    await cargarBloquesPortal();
    const bp = bloqueParam();
    const [alumnos, asistsHoy] = await Promise.all([
      api(`/api/portal/alumnos/scanner${bp ? '?' + bp : ''}`),
      api(`/api/portal/asistencias?desde=${hoyISO()}&hasta=${hoyISO()}${bp ? '&' + bp : ''}`),
    ]);
    acadState.scannerAlumnos = alumnos;
    acadState.escaneadosHoy.clear();
    (asistsHoy || []).forEach((a) => {
      const est = alumnos.find((x) => x.id === a.estudiante_id);
      if (est) acadState.escaneadosHoy.set(est.qr_token, a);
    });
    const activo = acadState.portalBloques.find((b) => String(b.id) === String(acadState.portalBloqueId));
    $('#portalScanInfo').textContent = activo
      ? `${activo.modulo_nombre} (${activo.horario_texto}): ${alumnos.length} alumno(s) precargados en memoria.`
      : `${alumnos.length} alumno(s) precargados en memoria para respuesta instantánea.`;
    pintarRecientesPortal();
  }

  function pintarRecientesPortal() {
    const caja = $('#portalScanRecientes');
    const vacio = $('#portalScanRecientesVacio');
    const lista = acadState.escaneosSesion;
    $('#portalScanContador').textContent = `${lista.length} registro${lista.length === 1 ? '' : 's'}`;
    vacio.hidden = lista.length > 0;
    if (!lista.length) {
      caja.innerHTML = '';
      return;
    }
    caja.innerHTML = lista
      .slice(0, 10)
      .map(
        (r) => `
      <div class="flex items-center justify-between gap-2 rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
        <div class="min-w-0">
          <p class="truncate text-sm font-semibold text-slate-800 dark:text-slate-100">${esc(r.nombre)}</p>
          <p class="text-xs text-slate-500 dark:text-slate-400">${esc(r.grado)} · ${esc(r.hora)}</p>
        </div>
        <div class="flex shrink-0 flex-col items-end gap-1">
          ${badgeAsistenciaEstHTML(r.estado)}
          ${r.vigenciaHtml || ''}
        </div>
      </div>`
      )
      .join('');
  }

  function mostrarTarjetaAlumno({ est, estadoReg, tipoTarjeta, mensajePie }) {
    const caja = $('#portalScanResultado');
    const borde =
      tipoTarjeta === 'caducado' || tipoTarjeta === 'error'
        ? 'border-rose-500 bg-rose-50 dark:bg-rose-950/90'
        : tipoTarjeta === 'gracia' || tipoTarjeta === 'duplicado'
        ? 'border-amber-400 bg-amber-50 dark:bg-amber-950/90'
        : 'border-emerald-500 bg-white/95 dark:bg-slate-900/95';

    caja.className = `absolute inset-x-3 bottom-3 z-20 animate-pop rounded-2xl border-2 ${borde} p-4 shadow-2xl`;
    caja.classList.remove('hidden');
    caja.innerHTML = `
      <div class="space-y-1.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-mono text-xs font-bold text-slate-500 dark:text-slate-400">${esc(est.numero_matricula || '')} · ${esc(est.qr_token || '')}</span>
          ${badgeVigenciaHTML(est)}
        </div>
        <p class="text-lg font-extrabold text-slate-900 dark:text-white">${esc(est.nombre_completo)}</p>
        <p class="text-sm font-semibold text-slate-600 dark:text-slate-300">
          ${esc(est.nivel || '')} · ${esc(est.grado || '—')}
          ${est.modulo_nombre ? ` · ${esc(est.modulo_nombre)}` : ''}
        </p>
        <p class="text-xs font-medium text-slate-500 dark:text-slate-400">
          Comienzo: <strong>${est.fecha_comienzo ? fechaCorta(est.fecha_comienzo) : '—'}</strong> ·
          Finalización: <strong>${est.fecha_finalizacion ? fechaCorta(est.fecha_finalizacion) : '—'}</strong>
        </p>
        <div class="flex flex-wrap items-center gap-2 pt-1">
          ${estadoReg ? badgeAsistenciaEstHTML(estadoReg) : ''}
          <span class="text-xs font-semibold ${
            tipoTarjeta === 'caducado' || tipoTarjeta === 'error'
              ? 'text-rose-700 dark:text-rose-300'
              : tipoTarjeta === 'gracia' || tipoTarjeta === 'duplicado'
              ? 'text-amber-700 dark:text-amber-300'
              : 'text-emerald-700 dark:text-emerald-300'
          }">${esc(mensajePie)}</span>
        </div>
      </div>`;

    clearTimeout(mostrarTarjetaAlumno._t);
    mostrarTarjetaAlumno._t = setTimeout(() => {
      caja.classList.add('hidden');
    }, 5200);
  }

  function abrirConfirmacionAsistenciaEst({ est, estadoInicial = 'PRESENTE', esEscaneo = true, onConfirm }) {
    const modal = $('#modalConfirmarAsistenciaEst');
    if (!modal) return;

    $('#confEstCodigo').textContent = `${est.numero_matricula || ''} · ${est.qr_token || ''}`;
    $('#confEstVigencia').innerHTML = badgeVigenciaHTML(est);
    $('#confEstNombre').textContent = est.nombre_completo || 'Estudiante';
    $('#confEstGrado').textContent = `${est.nivel || ''} · ${est.grado || '—'}`;
    $('#confEstBloque').textContent = est.modulo_nombre
      ? `${est.modulo_nombre}${est.horario_texto ? ' · ' + est.horario_texto : ''}`
      : '';
    $('#confEstFechas').textContent = est.fecha_comienzo && est.fecha_finalizacion
      ? `Vigencia: ${fechaCorta(est.fecha_comienzo)} al ${fechaCorta(est.fecha_finalizacion)}`
      : '';

    const avisoGracia = $('#confEstAvisoGracia');
    if (est.estado_vigencia === 'GRACIA') {
      avisoGracia.textContent = `Periodo de gracia: quedan ${est.dias_gracia_restantes ?? 0} día(s) antes de la baja del QR. Avisar a Dirección.`;
      avisoGracia.classList.remove('hidden');
    } else {
      avisoGracia.classList.add('hidden');
      avisoGracia.textContent = '';
    }

    const selEstado = $('#confEstEstado');
    // En escaneo QR solo permitimos PRESENTE o TARDANZA; en registro manual también FALTA.
    const optFalta = selEstado.querySelector('option[value="FALTA"]');
    if (optFalta) optFalta.hidden = esEscaneo;
    selEstado.value = estadoInicial || 'PRESENTE';

    const btnOk = $('#btnConfirmarAsistEst');
    btnOk.onclick = async () => {
      const estadoElegido = selEstado.value || estadoInicial;
      cerrarModal('modalConfirmarAsistenciaEst');
      await onConfirm(estadoElegido);
    };

    abrirModal('modalConfirmarAsistenciaEst');
  }

  async function registrarEscaneoConfirmado(est, modo) {
    const esGracia = est.estado_vigencia === 'GRACIA';
    const avisoLocal = esGracia
      ? `Vencido en periodo de gracia (${est.dias_gracia_restantes}d restantes). Avisar a Dirección. Guardando...`
      : 'Registrando asistencia en segundo plano...';

    beep(true);
    mostrarTarjetaAlumno({
      est,
      estadoReg: modo,
      tipoTarjeta: esGracia ? 'gracia' : 'ok',
      mensajePie: avisoLocal,
    });
    acadState.escaneadosHoy.set(est.qr_token, { estado: modo });

    try {
      const res = await api('/api/portal/asistencias/escaneo', {
        method: 'POST',
        body: {
          qr_token: est.qr_token,
          estado: modo,
          asignacion_id: acadState.portalBloqueId ? Number(acadState.portalBloqueId) : null,
        },
      });
      const a = res.asistencia;
      acadState.escaneadosHoy.set(est.qr_token, a);
      mostrarTarjetaAlumno({
        est: res.estudiante,
        estadoReg: a.estado,
        tipoTarjeta: res.aviso ? 'gracia' : 'ok',
        mensajePie: res.aviso || 'Asistencia confirmada correctamente.',
      });
      acadState.escaneosSesion.unshift({
        nombre: res.estudiante.nombre_completo,
        grado: res.estudiante.grado,
        hora: a.hora_escaneo ? hhmmss(a.hora_escaneo) : hhmmss(new Date().toISOString()),
        estado: a.estado,
        vigenciaHtml: badgeVigenciaHTML(res.estudiante),
      });
      pintarRecientesPortal();
    } catch (err) {
      if (err.status !== 409) {
        acadState.escaneadosHoy.delete(est.qr_token);
      }
      beep(false);
      mostrarTarjetaAlumno({
        est,
        estadoReg: null,
        tipoTarjeta: err.status === 409 ? 'duplicado' : 'caducado',
        mensajePie: err.message,
      });
      toast(err.message, err.status === 409 ? 'warn' : 'error');
    }
  }

  async function procesarEscaneoAlumno(texto) {
    const modalConf = $('#modalConfirmarAsistenciaEst');
    if (modalConf && !modalConf.classList.contains('hidden')) return;

    const token = extraerTokenEstudiante(texto);
    if (!token) return;

    const ahoraMs = Date.now();
    if (procesarEscaneoAlumno._ultimo === token && ahoraMs - (procesarEscaneoAlumno._t || 0) < 2500) return;
    procesarEscaneoAlumno._ultimo = token;
    procesarEscaneoAlumno._t = ahoraMs;

    const est = acadState.scannerAlumnos.find((x) => x.qr_token.toUpperCase() === token);
    if (!est) {
      beep(false);
      mostrarTarjetaAlumno({
        est: {
          nombre_completo: 'Estudiante no asignado a este bloque o QR inválido',
          grado: 'Verifica el bloque seleccionado o con Dirección',
          qr_token: token,
          estado_vigencia: 'CADUCADO',
          permite_escaneo: false,
        },
        estadoReg: null,
        tipoTarjeta: 'error',
        mensajePie: 'El código escaneado no pertenece a los alumnos de este bloque.',
      });
      return;
    }

    if (!est.permite_escaneo || est.estado_vigencia === 'CADUCADO') {
      beep(false);
      mostrarTarjetaAlumno({
        est,
        estadoReg: null,
        tipoTarjeta: 'caducado',
        mensajePie: 'QR CADUCADO / INACTIVO: superó los 30 días de gracia. Registro bloqueado.',
      });
      toast(`QR CADUCADO: ${est.nombre_completo}`, 'error');
      return;
    }

    if (acadState.escaneadosHoy.has(est.qr_token)) {
      const previo = acadState.escaneadosHoy.get(est.qr_token);
      beep(false);
      mostrarTarjetaAlumno({
        est,
        estadoReg: previo.estado,
        tipoTarjeta: 'duplicado',
        mensajePie: `Ya registró ${previo.estado} hoy en este bloque.`,
      });
      return;
    }

    abrirConfirmacionAsistenciaEst({
      est,
      estadoInicial: acadState.modoEscaneo,
      esEscaneo: true,
      onConfirm: (estadoElegido) => registrarEscaneoConfirmado(est, estadoElegido),
    });
  }

  const PortalScanner = {
    modo: null,
    stream: null,
    video: null,
    detector: null,
    html5: null,
    raf: null,
    ultimoFrame: 0,
    intervalo: 66,

    async iniciar() {
      if (acadState.escaneando) return;
      const viewport = $('#portalScanViewport');
      $('#portalScanPlaceholder').hidden = true;
      audioCtx();

      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        toast('Este navegador no permite acceder a la cámara. Usa HTTPS o localhost.', 'error');
        $('#portalScanPlaceholder').hidden = false;
        return;
      }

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
        } catch (_) {
          this.limpiarStream();
        }
      }

      try {
        if (typeof Html5Qrcode === 'undefined') {
          throw new Error('La librería del escáner no está disponible.');
        }
        viewport.innerHTML = '';
        const cont = document.createElement('div');
        cont.id = 'portal-qr-reader';
        cont.className = 'h-full w-full';
        viewport.appendChild(cont);
        this.html5 = new Html5Qrcode('portal-qr-reader', {
          verbose: false,
          experimentalFeatures: { useBarCodeDetectorIfSupported: true },
        });
        await this.html5.start(
          { facingMode: 'environment' },
          { fps: 15, qrbox: { width: 250, height: 250 }, aspectRatio: 1.0 },
          (texto) => procesarEscaneoAlumno(texto),
          () => {}
        );
        this.modo = 'html5';
        this.activarUI(true, 'Escaneando');
      } catch (e) {
        this.modo = null;
        $('#portalScanPlaceholder').hidden = false;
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
            if (valor) procesarEscaneoAlumno(valor);
          }
        } catch (_) {}
      };
      this.raf = requestAnimationFrame(paso);
    },

    async detener() {
      if (!acadState.escaneando) return;
      if (this.raf) {
        cancelAnimationFrame(this.raf);
        this.raf = null;
      }
      if (this.html5) {
        try {
          await this.html5.stop();
          await this.html5.clear();
        } catch (_) {}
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
      const viewport = $('#portalScanViewport');
      if (viewport) viewport.innerHTML = '';
    },

    activarUI(activo, etiqueta) {
      acadState.escaneando = activo;
      const badge = $('#portalScanEstado');
      if (badge) {
        badge.textContent = etiqueta;
        badge.className = activo ? 'badge-puntual' : 'badge-neutral';
      }
      if ($('#portalScanStart')) $('#portalScanStart').disabled = activo;
      if ($('#portalScanStop')) $('#portalScanStop').disabled = !activo;
      if ($('#portalScanPlaceholder')) $('#portalScanPlaceholder').hidden = activo;
    },
  };

  /* ------------------------------------------------------------------ */
  /* PORTAL DOCENTE: Exámenes y Calificaciones                           */
  /* ------------------------------------------------------------------ */
  async function cargarPortalExamenes() {
    await cargarBloquesPortal();
    const bp = bloqueParam();
    const examenes = await api(`/api/portal/examenes${bp ? '?' + bp : ''}`);
    acadState.examenes = examenes;
    const cont = $('#portalListaExamenes');
    $('#portalExamenesVacio').hidden = examenes.length > 0;
    cont.innerHTML = examenes
      .map(
        (ex) => `
      <div class="card card-hover p-4">
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="truncate text-base font-bold text-slate-900 dark:text-white">${esc(ex.titulo)}</p>
            <p class="text-xs font-medium text-slate-500 dark:text-slate-400">Fecha: ${fechaCorta(ex.fecha_evaluacion)}</p>
            ${ex.modulo_nombre ? `<p class="text-[11px] font-semibold text-emerald-600 dark:text-emerald-400">${esc(ex.modulo_nombre)} · ${esc(ex.horario_texto)}</p>` : ''}
          </div>
          <span class="badge-neutral">${ex.total_calificados} notas</span>
        </div>
        ${ex.descripcion ? `<p class="mt-2 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">${esc(ex.descripcion)}</p>` : ''}
        ${
          ex.archivo_url
            ? `<a href="${esc(ex.archivo_url)}" target="_blank" rel="noopener" class="mt-2 inline-block text-xs font-semibold text-emerald-600 hover:underline dark:text-emerald-400">Ver material adjunto</a>`
            : ''
        }
        <div class="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
          <button type="button" class="btn-primary flex-1 !py-2 text-xs" data-calificar-ex="${ex.id}">Calificar</button>
          <button type="button" class="btn-dark !px-3 !py-2 text-xs" data-pdf-ex="${ex.id}">Exportar PDF</button>
          <button type="button" class="btn-soft !px-3 !py-2 text-xs" data-editar-ex="${ex.id}">Editar</button>
          <button type="button" class="btn-soft !px-3 !py-2 text-xs !text-rose-600" data-borrar-ex="${ex.id}">Eliminar</button>
        </div>
      </div>`
      )
      .join('');

    $$('[data-calificar-ex]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirNotasExamen(Number(btn.dataset.calificarEx)));
    });
    $$('[data-pdf-ex]', cont).forEach((btn) => {
      btn.addEventListener('click', () => {
        const qToken = encodeURIComponent(TOKEN || '');
        window.open(`/api/academico/examenes/${btn.dataset.pdfEx}/imprimible?autoprint=1&access_token=${qToken}`, '_blank', 'noopener');
      });
    });
    $$('[data-editar-ex]', cont).forEach((btn) => {
      btn.addEventListener('click', () => abrirFormExamen(Number(btn.dataset.editarEx)));
    });
    $$('[data-borrar-ex]', cont).forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('¿Eliminar este examen y todas sus calificaciones?')) return;
        try {
          await api(`/api/portal/examenes/${btn.dataset.borrarEx}`, { method: 'DELETE' });
          toast('Examen eliminado.', 'ok');
          cargarPortalExamenes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    });
  }

  function abrirFormExamen(id = null) {
    const form = $('#formExamen');
    form.reset();
    $('#exId').value = id || '';
    if (id) {
      const ex = acadState.examenes.find((x) => x.id === id);
      if (ex) {
        $('#modalExamenTitulo').textContent = 'Editar examen';
        $('#exTitulo').value = ex.titulo;
        $('#exFecha').value = ex.fecha_evaluacion;
        $('#exDescripcion').value = ex.descripcion || '';
        $('#exUrl').value = ex.archivo_url || '';
      }
    } else {
      $('#modalExamenTitulo').textContent = 'Nuevo examen';
      $('#exFecha').value = hoyISO();
    }
    abrirModal('modalExamen');
  }

  function textoWhatsAppAsistencia(data, horarioTexto, docenteNombre) {
    const lista = data.alumnos || [];
    const pres = lista.filter((x) => x.estado_hoy === 'PRESENTE').length;
    const tard = lista.filter((x) => x.estado_hoy === 'TARDANZA').length;
    const falt = lista.filter((x) => x.estado_hoy === 'FALTA').length;
    const fechaTxt = fechaCorta(data.fecha);
    const lineas = [
      '*NEUROCIENCIAS — REPORTE DE ASISTENCIA*',
      `Programa: Matemáticas | Horario: ${horarioTexto}`,
      `Fecha: ${fechaTxt} | Docente: ${docenteNombre}`,
      `Resumen: ${pres} Presentes | ${tard} Tardanzas | ${falt} Faltas`,
      '',
    ];
    lista.forEach((a) => {
      const ico = a.estado_hoy === 'PRESENTE' ? '✅' : a.estado_hoy === 'TARDANZA' ? '⏰' : a.estado_hoy === 'FALTA' ? '❌' : '•';
      const est = a.estado_hoy === 'PRESENTE' ? 'Presente' : a.estado_hoy === 'TARDANZA' ? 'Tardanza' : a.estado_hoy === 'FALTA' ? 'Falta' : 'Sin marcar';
      lineas.push(`${ico} ${a.nombre_completo} — ${est}`);
    });
    return lineas.join('\n');
  }

  function textoWhatsAppNotas(ex, notas) {
    const fechaTxt = fechaCorta(ex.fecha_evaluacion);
    const horTxt = ex.horario_texto || 'General';
    const docTxt = ex.docente_nombre || (USER && USER.nombre) || 'Docente';
    const lineas = [
      '*NEUROCIENCIAS — REPORTE DE NOTAS*',
      `Examen: ${ex.titulo} | Fecha: ${fechaTxt}`,
      `Programa: Matemáticas | Horario: ${horTxt} | Docente: ${docTxt}`,
      '',
    ];
    (notas || []).forEach((n) => {
      const val = n.nota !== null && n.nota !== undefined ? Number(n.nota).toFixed(1).replace(/\.0$/, '') : 'Sin nota';
      lineas.push(`• ${n.estudiante_nombre}: ${val}`);
    });
    return lineas.join('\n');
  }

  async function copiarTextoPortapapeles(texto) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(texto);
      } else {
        const ta = document.createElement('textarea');
        ta.value = texto;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      toast('Texto copiado al portapapeles.', 'ok');
    } catch {
      toast('No se pudo copiar automáticamente.', 'warn');
    }
  }

  function abrirWhatsAppTexto(texto) {
    window.open(`https://wa.me/?text=${encodeURIComponent(texto)}`, '_blank', 'noopener');
  }

  async function abrirNotasExamen(examenId) {
    const ex = acadState.examenes.find((x) => x.id === examenId);
    const notas = await api(`/api/portal/examenes/${examenId}/notas`);
    $('#notasExId').value = examenId;
    $('#notasExTitulo').textContent = ex ? ex.titulo : 'Calificaciones';
    $('#notasExSub').textContent = ex ? `Evaluación del ${fechaCorta(ex.fecha_evaluacion)}` : '';
    acadState._portalNotasActual = { ex: ex || { id: examenId, titulo: 'Examen', fecha_evaluacion: hoyISO() }, notas };

    const tbody = $('#notasTablaBody');
    tbody.innerHTML = notas.length
      ? notas
          .map(
            (n) => `
          <tr>
            <td class="td font-mono text-xs font-semibold">${esc(n.numero_matricula)}</td>
            <td class="td font-semibold">${esc(n.estudiante_nombre)}</td>
            <td class="td text-xs">${esc(n.estudiante_grado)}</td>
            <td class="td text-right">
              <input type="number" step="0.01" min="0" max="100"
                     class="input !py-1.5 text-right font-mono"
                     data-nota-est="${n.estudiante_id}"
                     value="${n.nota !== null && n.nota !== undefined ? Number(n.nota).toFixed(2) : ''}"
                     placeholder="—" />
            </td>
          </tr>`
          )
          .join('')
      : '<tr><td colspan="4" class="py-6 text-center text-sm text-slate-400">No tienes alumnos asignados en este bloque.</td></tr>';

    abrirModal('modalNotasExamen');
  }

  /* ------------------------------------------------------------------ */
  /* DIRECCIÓN: Exámenes publicados por docentes (solo lectura/impresión) */
  /* ------------------------------------------------------------------ */
  function paramsExamenesDireccion() {
    const p = new URLSearchParams();
    const desde = $('#exDirDesde') ? $('#exDirDesde').value : '';
    const hasta = $('#exDirHasta') ? $('#exDirHasta').value : '';
    const prog = $('#exDirPrograma') ? $('#exDirPrograma').value : '';
    const doc = $('#exDirDocente') ? $('#exDirDocente').value : '';
    const q = $('#exDirBuscar') ? $('#exDirBuscar').value.trim() : '';
    if (desde) p.set('desde', desde);
    if (hasta) p.set('hasta', hasta);
    if (prog) p.set('programa', prog);
    if (doc) p.set('docente_id', doc);
    if (q) p.set('q', q);
    return p;
  }

  async function cargarExamenesDireccion() {
    const tabla = $('#exDirTabla');
    if (!tabla) return;
    try {
      const examenes = await api(`/api/academico/examenes?${paramsExamenesDireccion().toString()}`);
      $('#exDirTotal').textContent = examenes.length;
      $('#exDirConArchivo').textContent = examenes.filter((x) => !!x.archivo_url).length;
      $('#exDirSinNotas').textContent = examenes.filter((x) => !x.total_calificados).length;
      $('#exDirDocentes').textContent = new Set(examenes.map((x) => x.docente_id)).size;
      $('#exDirPeriodo').textContent = `${examenes.length} evaluación(es) en el filtro`;
      $('#exDirVacio').hidden = examenes.length > 0;

      tabla.innerHTML = examenes
        .map(
          (ex) => `
        <tr>
          <td class="td whitespace-nowrap text-xs">${fechaCorta(ex.fecha_evaluacion)}</td>
          <td class="td text-xs">
            <p class="font-semibold text-slate-900 dark:text-white">${esc(ex.titulo)}</p>
            <p class="mt-0.5 line-clamp-2 text-slate-500 dark:text-slate-400">${esc(ex.descripcion || 'Sin descripción')}</p>
          </td>
          <td class="td text-xs">
            <p class="font-semibold">${esc(nombrePrograma(ex.programa))}</p>
            <p class="text-slate-500 dark:text-slate-400">${esc(ex.modulo_nombre || 'Sin bloque')} ${ex.horario_texto ? '· ' + esc(ex.horario_texto) : ''}</p>
          </td>
          <td class="td text-xs">${esc(ex.docente_nombre || '—')}</td>
          <td class="td text-xs"><span class="${ex.total_calificados ? 'badge-puntual' : 'badge-tardanza'}">${ex.total_calificados} nota(s)</span></td>
          <td class="td text-xs">${ex.archivo_url ? '<span class="badge-puntual">Adjunto</span>' : '<span class="badge-neutral">Solo enlace</span>'}</td>
          <td class="td text-right whitespace-nowrap">
            <button type="button" class="btn-soft !px-2 !py-1 text-xs" data-ex-dir-notas="${ex.id}">Ver notas</button>
            ${ex.archivo_url ? `<a href="${esc(ex.archivo_url)}" target="_blank" rel="noopener" class="btn-primary !px-2 !py-1 text-xs">Abrir / imprimir</a>` : ''}
          </td>
        </tr>`
        )
        .join('');

      $$('[data-ex-dir-notas]', tabla).forEach((boton) => {
        boton.addEventListener('click', () => abrirNotasExamenDireccion(Number(boton.dataset.exDirNotas), examenes));
      });
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function abrirNotasExamenDireccion(examenId, examenes) {
    const ex = (examenes || []).find((x) => x.id === examenId);
    if (!ex) return;
    try {
      const notas = await api(`/api/academico/examenes/${examenId}/notas`);
      acadState._dirNotasActual = { ex, notas };
      $('#exDirModalTitulo').textContent = ex.titulo;
      $('#exDirModalMeta').textContent = `${nombrePrograma(ex.programa)} · ${fechaCorta(ex.fecha_evaluacion)} · ${ex.docente_nombre}`;
      $('#exDirModalDesc').textContent = ex.descripcion || 'Sin descripción registrada.';
      const archivo = $('#exDirModalArchivo');
      archivo.hidden = !ex.archivo_url;
      archivo.href = ex.archivo_url || '#';
      const esDirectora = USER && USER.rol === 'DIRECTORA';
      if ($('#btnExDirGuardarNotas')) $('#btnExDirGuardarNotas').hidden = !esDirectora || !notas.length;
      $('#exDirNotasBody').innerHTML = notas.length
        ? notas
            .map(
              (n) => `
          <tr>
            <td class="td font-mono text-xs">${esc(n.numero_matricula)}</td>
            <td class="td text-xs font-semibold">${esc(n.estudiante_nombre)}</td>
            <td class="td text-xs">${esc(n.estudiante_grado)}</td>
            <td class="td text-right text-xs font-bold">${
              esDirectora
                ? `<input type="number" step="0.01" min="0" max="100" class="input !py-1 text-right font-mono text-xs" data-dir-nota-est="${n.estudiante_id}" value="${n.nota !== null && n.nota !== undefined ? Number(n.nota).toFixed(2) : ''}" placeholder="—" />`
                : n.nota !== null && n.nota !== undefined
                ? Number(n.nota).toFixed(2)
                : '—'
            }</td>
          </tr>`
            )
            .join('')
        : '<tr><td colspan="4" class="py-6 text-center text-sm text-slate-400">El docente aún no registró calificaciones.</td></tr>';
      abrirModal('modalExamenDireccion');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  /* ------------------------------------------------------------------ */
  /* Llamar Lista compartido (Dirección, Secretaría y Coachs)            */
  /* ------------------------------------------------------------------ */
  async function cargarYRenderizarLlamarLista(cfg) {
    const fechaEl = $(cfg.fechaSel);
    const horEl = $(cfg.horarioSel);
    const diaEl = $(cfg.diaSel);
    const bodyEl = $(cfg.bodySel);
    const vacioEl = $(cfg.vacioSel);
    const resumenEl = cfg.resumenSel ? $(cfg.resumenSel) : null;
    const recupEl = $(cfg.recupSel);

    if (fechaEl && !fechaEl.value) fechaEl.value = hoyISO();
    const docEl = cfg.docenteSel ? $(cfg.docenteSel) : null;
    const asigEl = cfg.asignacionSel ? $(cfg.asignacionSel) : null;
    const params = new URLSearchParams({
      programa: 'MATEMATICAS',
      fecha: fechaEl ? fechaEl.value : hoyISO(),
    });
    if (horEl && horEl.value) params.set('horario_id', horEl.value);
    if (docEl && docEl.value) params.set('docente_id', docEl.value);
    if (asigEl && asigEl.value) params.set('asignacion_id', asigEl.value);

    const data = await api(`/api/academico/llamar-lista?${params.toString()}`);
    cfg._lastData = data;
    cfg._lastParams = params;
    if (diaEl) diaEl.textContent = data.dia_semana;

    if (docEl) {
      const prevD = docEl.value;
      docEl.innerHTML =
        '<option value="">Todos los docentes</option>' +
        (data.docentes || []).map((d) => `<option value="${d.id}">${esc(d.nombre_completo)}</option>`).join('');
      if (prevD) docEl.value = prevD;
    }
    if (asigEl) {
      const prevA = asigEl.value;
      asigEl.innerHTML =
        '<option value="">Todos los bloques</option>' +
        (data.asignaciones || []).map((a) => `<option value="${a.id}">${esc(a.etiqueta)}</option>`).join('');
      if (prevA) asigEl.value = prevA;
    }

    if (horEl) {
      const prev = horEl.value || String(data.horario_id || '');
      horEl.innerHTML = (data.horarios || [])
        .map((h) => `<option value="${h.id}">${esc(h.nombre)} · ${esc(h.rango_texto)}</option>`)
        .join('');
      if (prev && (data.horarios || []).some((h) => String(h.id) === prev)) horEl.value = prev;
      else if (data.horario_id) horEl.value = String(data.horario_id);
    }

    if (recupEl) {
      recupEl.innerHTML =
        '<option value="">Selecciona un alumno de otro turno...</option>' +
        (data.otros_alumnos || [])
          .map(
            (o) =>
              `<option value="${o.id}">${esc(o.nombre_completo)} (${esc(o.grado)} · ${esc(o.horario_texto)})</option>`
          )
          .join('');
    }

    const lista = data.alumnos || [];
    if (vacioEl) vacioEl.hidden = lista.length > 0;
    if (resumenEl) {
      const presentes = lista.filter((x) => x.estado_hoy === 'PRESENTE' || x.estado_hoy === 'TARDANZA').length;
      resumenEl.textContent = `${lista.length} alumno(s) en turno · ${presentes} marcado(s)`;
    }

    const marcar = async (estudianteId, estado, esRecuperacion = false) => {
      try {
        await api('/api/academico/llamar-lista/marcar', {
          method: 'POST',
          body: {
            estudiante_id: Number(estudianteId),
            horario_id: Number(horEl ? horEl.value : data.horario_id),
            fecha: fechaEl ? fechaEl.value : hoyISO(),
            estado,
            es_recuperacion: !!esRecuperacion,
          },
        });
        toast(`Asistencia (${estado}) registrada.`, 'ok');
        await cargarYRenderizarLlamarLista(cfg);
      } catch (err) {
        toast(err.message, 'error');
      }
    };

    if (bodyEl) {
      bodyEl.innerHTML = lista
        .map((a) => {
          const estHoy = a.estado_hoy || '';
          const btnCls = (val, base) =>
            estHoy === val
              ? val === 'FALTA'
                ? 'rounded-lg bg-rose-600 px-2.5 py-1.5 text-xs font-bold text-white'
                : val === 'TARDANZA'
                ? 'rounded-lg bg-amber-500 px-2.5 py-1.5 text-xs font-bold text-white'
                : 'rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-bold text-white'
              : base;
          return `
          <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="text-sm font-bold text-slate-900 dark:text-white">${esc(a.nombre_completo)}</span>
                ${badgeVigenciaHTML(a)}
                ${a.es_recuperacion ? '<span class="badge-tardanza">Recuperación</span>' : ''}
                <span class="badge-neutral">Semana: ${a.asistencias_semana}/${a.meta_semana}</span>
              </div>
              <p class="text-xs text-slate-500 dark:text-slate-400">
                ${esc(a.nivel)} · ${esc(a.grado)}${a.modulo_nombre ? ' · ' + esc(a.modulo_nombre) : ''}
              </p>
              ${badgeDiasHorarioHTML(a)}
              ${
                a.registrado_por_nombre
                  ? `<p class="mt-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">Registrado por: ${esc(
                      a.registrado_por_nombre
                    )}${a.hora_escaneo ? ' · ' + esc(a.hora_escaneo) : ''}</p>`
                  : ''
              }
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <button type="button" class="${btnCls('PRESENTE', 'btn-soft !px-2.5 !py-1.5 text-xs')}"
                      data-ll-id="${a.id}" data-ll-est="PRESENTE" data-ll-recup="${a.es_recuperacion ? '1' : '0'}" ${!a.permite_escaneo ? 'disabled' : ''}>Presente</button>
              <button type="button" class="${btnCls('TARDANZA', 'btn-soft !px-2.5 !py-1.5 text-xs')}"
                      data-ll-id="${a.id}" data-ll-est="TARDANZA" data-ll-recup="${a.es_recuperacion ? '1' : '0'}" ${!a.permite_escaneo ? 'disabled' : ''}>Tardanza</button>
              <button type="button" class="${btnCls('FALTA', 'btn-soft !px-2.5 !py-1.5 text-xs !text-rose-600')}"
                      data-ll-id="${a.id}" data-ll-est="FALTA" data-ll-recup="${a.es_recuperacion ? '1' : '0'}">Falta</button>
            </div>
          </div>`;
        })
        .join('');

      $$('[data-ll-id]', bodyEl).forEach((btn) => {
        btn.addEventListener('click', () =>
          marcar(btn.dataset.llId, btn.dataset.llEst, btn.dataset.llRecup === '1')
        );
      });
    }
    cfg._marcar = marcar;
  }

  const CFG_LL_DIRECCION = {
    programa: () => 'MATEMATICAS',
    fechaSel: '#llFecha',
    diaSel: '#llDiaLabel',
    horarioSel: '#llHorario',
    docenteSel: '#llDocente',
    asignacionSel: '#llAsignacion',
    recupSel: '#llRecupSelect',
    bodySel: '#llListaBody',
    vacioSel: '#llVacio',
    resumenSel: '#llResumenLista',
  };

  const CFG_LL_PORTAL = {
    programa: () => 'MATEMATICAS',
    fechaSel: '#ptFecha',
    diaSel: '#ptDiaLabel',
    horarioSel: '#ptHorario',
    recupSel: '#ptRecupSelect',
    bodySel: '#ptListaBody',
    vacioSel: '#ptVacio',
    resumenSel: null,
  };

  function compartirLlamarLista(cfg, modo) {
    const data = cfg._lastData;
    if (!data) {
      toast('Carga primero la lista del turno.', 'warn');
      return;
    }
    const horSel = $(cfg.horarioSel);
    const horOpt = horSel && horSel.selectedOptions && horSel.selectedOptions[0] ? horSel.selectedOptions[0].textContent : 'Turno';
    const docSel = cfg.docenteSel ? $(cfg.docenteSel) : null;
    const docTxt = docSel && docSel.value && docSel.selectedOptions[0]
      ? `Prof. ${docSel.selectedOptions[0].textContent}`
      : (USER && USER.rol === 'DOCENTE' ? `Prof. ${USER.nombre}` : 'Todos los docentes');
    if (modo === 'pdf') {
      const p = new URLSearchParams(cfg._lastParams ? cfg._lastParams.toString() : '');
      p.set('autoprint', '1');
      p.set('access_token', TOKEN || '');
      window.open(`/api/academico/asistencias/imprimible?${p.toString()}`, '_blank', 'noopener');
      return;
    }
    const txt = textoWhatsAppAsistencia(data, horOpt, docTxt);
    if (modo === 'wa') abrirWhatsAppTexto(txt);
    else copiarTextoPortapapeles(txt);
  }

  async function cargarLlamarListaDireccion() {
    await cargarYRenderizarLlamarLista(CFG_LL_DIRECCION);
  }

  async function cargarLlamarListaPortalTurnos() {
    await cargarYRenderizarLlamarLista(CFG_LL_PORTAL);
  }

  /* ------------------------------------------------------------------ */
  /* Orden de Mérito y Diplomas por Clase Exacta (Solo Matemáticas)      */
  /* ------------------------------------------------------------------ */
  function paramsCuadroMerito() {
    const p = new URLSearchParams({ programa: 'MATEMATICAS' });
    const clase = $('#meritoClase') ? $('#meritoClase').value : '';
    const doc = $('#meritoDocente') ? $('#meritoDocente').value : '';
    const mod = $('#meritoModulo') ? $('#meritoModulo').value : '';
    const hor = $('#meritoHorario') ? $('#meritoHorario').value : '';
    const nivel = $('#meritoNivel') ? $('#meritoNivel').value : '';
    const desde = $('#meritoDesde') ? $('#meritoDesde').value : '';
    const hasta = $('#meritoHasta') ? $('#meritoHasta').value : '';
    if (clase) p.set('asignacion_id', clase);
    if (doc) p.set('docente_id', doc);
    if (mod) p.set('modulo_id', mod);
    if (hor) p.set('horario_id', hor);
    if (nivel) p.set('nivel', nivel);
    if (desde) p.set('desde', desde);
    if (hasta) p.set('hasta', hasta);
    return p;
  }

  function textoWhatsAppMerito(clases) {
    const ciclo = ($('#meritoCiclo')?.value || 'Ciclo Académico 2026').trim();
    const lineas = [
      '*NEUROCIENCIAS — CUADRO DE MÉRITO POR CLASE*',
      `Programa: Matemáticas | ${ciclo}`,
      '',
    ];
    (clases || []).forEach((cl) => {
      lineas.push(`*${cl.clase_titulo}*`);
      (cl.ranking || []).slice(0, 5).forEach((r) => {
        lineas.push(`  ${r.puesto_etiqueta}: ${r.nombre_completo} (${r.grado}) — Promedio: ${Number(r.promedio).toFixed(2)}`);
      });
      lineas.push('');
    });
    return lineas.join('\n').trim();
  }

  function abrirDiplomaEstudiante(estudianteId, puesto, asignacionId = null) {
    const ciclo = ($('#meritoCiclo')?.value || 'Ciclo Académico 2026').trim();
    const p = new URLSearchParams({
      puesto: String(puesto),
      ciclo,
      autoprint: '1',
      access_token: TOKEN || '',
    });
    if (asignacionId) p.set('asignacion_id', String(asignacionId));
    if ($('#meritoDesde')?.value) p.set('desde', $('#meritoDesde').value);
    if ($('#meritoHasta')?.value) p.set('hasta', $('#meritoHasta').value);
    window.open(`/api/academico/diploma/${estudianteId}?${p.toString()}`, '_blank', 'noopener');
  }

  function imprimirDiplomasClase(asignacionId) {
    const p = paramsCuadroMerito();
    if (asignacionId) p.set('asignacion_id', String(asignacionId));
    p.set('limite', '3');
    p.set('ciclo', ($('#meritoCiclo')?.value || 'Ciclo Académico 2026').trim());
    p.set('autoprint', '1');
    p.set('access_token', TOKEN || '');
    window.open(`/api/academico/merito/diplomas-top?${p.toString()}`, '_blank', 'noopener');
  }

  function poblarFiltroMerito(selId, opciones, placeholder, labelKey = 'nombre') {
    const sel = $(selId);
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML =
      `<option value="">${placeholder}</option>` +
      (opciones || []).map((o) => `<option value="${o.id}">${esc(o[labelKey])}</option>`).join('');
    if (prev && (opciones || []).some((o) => String(o.id) === String(prev))) sel.value = prev;
  }

  async function cargarCuadroMerito() {
    const clasesCont = $('#meritoClasesCont');
    if (!clasesCont) return;
    try {
      const data = await api(`/api/academico/merito?${paramsCuadroMerito().toString()}`);
      const clases = data.clases || [];
      const ranking = data.ranking || [];
      acadState._meritoClases = clases;
      acadState._meritoRanking = ranking;

      if (data.filtros) {
        poblarFiltroMerito('#meritoClase', data.filtros.clases, 'Todas las clases (agrupadas)', 'etiqueta');
        poblarFiltroMerito('#meritoDocente', data.filtros.docentes, 'Todos los docentes', 'nombre');
        poblarFiltroMerito('#meritoModulo', data.filtros.modulos, 'Todos los módulos', 'nombre');
        poblarFiltroMerito('#meritoHorario', data.filtros.horarios, 'Todos los horarios', 'nombre');
      }

      if ($('#meritoResumen')) {
        $('#meritoResumen').textContent = `${clases.length} clase(s) · ${ranking.length} estudiante(s) evaluado(s)`;
      }
      if ($('#meritoVacio')) $('#meritoVacio').hidden = clases.length > 0;

      clasesCont.innerHTML = clases
        .map(
          (cl) => `
        <div class="card overflow-hidden">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/80 px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
            <div>
              <p class="text-sm font-extrabold text-slate-900 dark:text-white">${esc(cl.clase_titulo)}</p>
              <p class="text-xs text-slate-500 dark:text-slate-400">
                ${esc(cl.nivel)} · ${cl.total_evaluados} estudiante(s) evaluado(s) · Docente: Prof. ${esc(cl.docente_nombre)}
              </p>
            </div>
            <button type="button" class="btn-primary !py-1.5 !px-3 text-xs"
                    data-diplomas-clase="${cl.asignacion_id || ''}">
              Imprimir Diplomas de esta Clase
            </button>
          </div>
          <div class="overflow-x-auto">
            <table class="min-w-full table-zebra">
              <thead class="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950/40">
                <tr>
                  <th class="th">Puesto</th>
                  <th class="th">Estudiante</th>
                  <th class="th">Grado</th>
                  <th class="th text-center">Exámenes</th>
                  <th class="th text-right">Promedio</th>
                  <th class="th text-right">Diploma</th>
                </tr>
              </thead>
              <tbody>
                ${(cl.ranking || [])
                  .map(
                    (r) => `
                  <tr>
                    <td class="td whitespace-nowrap font-bold">
                      <span class="${r.puesto <= 3 ? 'badge-puntual' : 'badge-neutral'}">${esc(r.puesto_etiqueta)}</span>
                    </td>
                    <td class="td">
                      <p class="font-semibold text-slate-900 dark:text-white">${esc(r.nombre_completo)}</p>
                      <p class="font-mono text-[11px] text-slate-400">${esc(r.numero_matricula)}</p>
                    </td>
                    <td class="td text-xs">${esc(r.grado)}</td>
                    <td class="td text-center text-xs font-semibold">${r.cantidad_examenes}</td>
                    <td class="td text-right font-mono text-sm font-extrabold text-emerald-700 dark:text-emerald-400">${Number(r.promedio).toFixed(2)}</td>
                    <td class="td text-right whitespace-nowrap">
                      <button type="button" class="btn-soft !px-2.5 !py-1 text-xs"
                              data-diploma-est="${r.estudiante_id}"
                              data-diploma-puesto="${r.puesto}"
                              data-diploma-asig="${cl.asignacion_id || ''}">
                        Diploma A4
                      </button>
                    </td>
                  </tr>`
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </div>`
        )
        .join('');

      $$('[data-diplomas-clase]', clasesCont).forEach((btn) => {
        btn.addEventListener('click', () => {
          const aid = btn.dataset.diplomasClase ? Number(btn.dataset.diplomasClase) : null;
          imprimirDiplomasClase(aid);
        });
      });
      $$('[data-diploma-est]', clasesCont).forEach((btn) => {
        btn.addEventListener('click', () =>
          abrirDiplomaEstudiante(
            Number(btn.dataset.diplomaEst),
            Number(btn.dataset.diplomaPuesto),
            btn.dataset.diplomaAsig ? Number(btn.dataset.diplomaAsig) : null
          )
        );
      });
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  /* ------------------------------------------------------------------ */
  /* Enlazado de eventos                                                 */
  /* ------------------------------------------------------------------ */
  function enlazar() {
    // Selector de programa (un solo panel Académico)
    $$('#programaSwitch [data-programa]').forEach((boton) => {
      boton.addEventListener('click', () => setPrograma(boton.dataset.programa));
    });

    // Pestañas del panel académico
    if ($('#btnTabProgEstudiantes')) {
      $('#btnTabProgEstudiantes').addEventListener('click', () => cambiarSubtabPrograma('estudiantes'));
    }
    if ($('#btnTabProgPreevaluacion')) {
      $('#btnTabProgPreevaluacion').addEventListener('click', () => cambiarSubtabPrograma('preevaluacion'));
    }
    if ($('#btnTabProgVacantes')) {
      $('#btnTabProgVacantes').addEventListener('click', () => cambiarSubtabPrograma('vacantes'));
    }
    if ($('#btnTabProgExamenes')) {
      $('#btnTabProgExamenes').addEventListener('click', () => cambiarSubtabPrograma('examenes'));
    }
    if ($('#btnTabProgLlamarLista')) {
      $('#btnTabProgLlamarLista').addEventListener('click', () => cambiarSubtabPrograma('llamar-lista'));
    }
    if ($('#btnTabProgMerito')) {
      $('#btnTabProgMerito').addEventListener('click', () => cambiarSubtabPrograma('merito'));
    }
    ['#meritoClase', '#meritoDocente', '#meritoModulo', '#meritoHorario', '#meritoNivel', '#meritoDesde', '#meritoHasta'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarCuadroMerito());
    });
    if ($('#btnMeritoDiplomasTop')) {
      $('#btnMeritoDiplomasTop').addEventListener('click', () => imprimirDiplomasClase(null));
    }
    if ($('#btnMeritoWhatsApp')) {
      $('#btnMeritoWhatsApp').addEventListener('click', () => {
        const cls = acadState._meritoClases || [];
        if (!cls.length) return toast('No hay estudiantes calificados en el cuadro de mérito.', 'warn');
        abrirWhatsAppTexto(textoWhatsAppMerito(cls));
      });
    }
    if ($('#btnMeritoCopiar')) {
      $('#btnMeritoCopiar').addEventListener('click', () => {
        const cls = acadState._meritoClases || [];
        if (!cls.length) return toast('No hay estudiantes calificados en el cuadro de mérito.', 'warn');
        copiarTextoPortapapeles(textoWhatsAppMerito(cls));
      });
    }

    // Lista de Pre-evaluación (eventos)
    if ($('#btnNuevoPreevaluacion')) {
      $('#btnNuevoPreevaluacion').addEventListener('click', () => abrirFormPreevaluacion());
    }
    if ($('#preEvalBuscar')) {
      $('#preEvalBuscar').addEventListener('input', debounce(() => cargarPreevaluacion(), 300));
    }
    if ($('#prePrograma')) {
      $('#prePrograma').addEventListener('change', sincronizarProgramaPreEval);
    }
    if ($('#preNivel')) {
      $('#preNivel').addEventListener('change', () => {
        const nivel = $('#preNivel').value;
        poblarGradosEnSelect('#preGrado', nivel);
        if (($('#prePrograma')?.value || 'MATEMATICAS') === 'MATEMATICAS') {
          llenarModulosRecomendados('#preModRec', nivel);
        }
      });
    }
    if ($('#formPreevaluacion')) {
      $('#formPreevaluacion').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const prog = $('#prePrograma').value;
        const edadVal = $('#preEdad').value;
        const modVal = $('#preModRec')?.value || '';
        const payload = {
          programa: prog,
          nivel: prog === 'NEUROKIDS' ? 'PRIMARIA' : $('#preNivel').value,
          grado: $('#preGrado').value,
          edad: edadVal ? Number(edadVal) : null,
          nombres: $('#preNombres').value.trim(),
          apellidos: $('#preApellidos').value.trim(),
          apoderado_nombre: $('#preApoderado').value.trim(),
          apoderado_telefono: $('#preTel1').value.trim(),
          apoderado_2_nombre: $('#preApoderado2').value.trim(),
          telefono_apoderado_2: $('#preTel2').value.trim(),
          fecha_preevaluacion: $('#preFecha').value || null,
          observacion_preevaluacion: $('#preObs').value.trim(),
          modulo_recomendado_id: prog === 'MATEMATICAS' && modVal ? Number(modVal) : null,
        };
        try {
          await api('/api/estudiantes/preevaluacion', { method: 'POST', body: payload });
          toast('Estudiante registrado en Pre-evaluación.', 'ok');
          cerrarModal('modalPreevaluacion');
          cargarPreevaluacion();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }
    if ($('#formRegistrarEvaluacion')) {
      $('#formRegistrarEvaluacion').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#evalEstId').value;
        const modVal = $('#evalModRec')?.value || '';
        try {
          await api(`/api/estudiantes/${id}/preevaluacion`, {
            method: 'PATCH',
            body: {
              observacion_preevaluacion: $('#evalObs').value.trim(),
              modulo_recomendado_id: modVal ? Number(modVal) : null,
              fecha_preevaluacion: $('#evalFecha').value || null,
            },
          });
          toast('Evaluación registrada correctamente.', 'ok');
          cerrarModal('modalRegistrarEvaluacion');
          cargarPreevaluacion();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }
    if ($('#asigMatAsignacion')) {
      $('#asigMatAsignacion').addEventListener('change', () => {
        const opt = $('#asigMatAsignacion').selectedOptions[0];
        if ($('#asigMatActa')) $('#asigMatActa').checked = !!(opt && opt.dataset.requiereActa === '1');
      });
    }
    if ($('#asigMatHorario')) {
      $('#asigMatHorario').addEventListener('change', () => {
        const opt = $('#asigMatHorario').selectedOptions[0];
        if ($('#asigMatActa')) $('#asigMatActa').checked = !!(opt && opt.dataset.requiereActa === '1');
      });
    }
    if ($('#formAsignarMatricula')) {
      $('#formAsignarMatricula').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#asigMatEstId').value;
        const prog = $('#asigMatPrograma').value;
        const esNeuro = prog === 'NEUROKIDS';
        const extraVal = $('#asigMatHorarioExtra')?.value || '';
        const diasVal = esNeuro ? ($('#asigMatDias')?.value || 'LMV') : 'LUN_SAB';
        const payload = {
          asignacion_id: esNeuro ? null : Number($('#asigMatAsignacion').value || 0) || null,
          horario_id: esNeuro ? Number($('#asigMatHorario').value || 0) || null : null,
          dias_asistencia: diasVal,
          es_avance_doble: esNeuro && (diasVal === 'LUN_SAB' || !!extraVal),
          horario_extra_id: esNeuro && extraVal ? Number(extraVal) : null,
          dias_horario_extra: esNeuro && extraVal ? diasVal : null,
          adelanto: Number($('#asigMatAdelanto').value || 0),
          saldo: Number($('#asigMatSaldo').value || 0),
          fecha_comienzo: $('#asigMatInicio').value,
          fecha_finalizacion: $('#asigMatFin').value,
          observacion_preevaluacion: $('#asigMatObs').value.trim(),
          genera_acta_recojo: $('#asigMatActa').checked,
        };
        try {
          await api(`/api/estudiantes/${id}/asignar-matricula`, { method: 'POST', body: payload });
          toast('Matrícula formalizada con éxito. QR y Acta listos.', 'ok');
          cerrarModal('modalAsignarMatricula');
          await cambiarSubtabPrograma('estudiantes');
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    // Filtros del listado de exámenes para Dirección
    ['#exDirBuscar', '#exDirPrograma', '#exDirDocente', '#exDirDesde', '#exDirHasta'].forEach((sel) => {
      const el = $(sel);
      if (!el) return;
      const actualizar = sel === '#exDirBuscar' ? debounce(() => cargarExamenesDireccion(), 300) : () => cargarExamenesDireccion();
      el.addEventListener(sel === '#exDirBuscar' ? 'input' : 'change', actualizar);
    });

    // Vacantes, Horarios, Módulos y Asignaciones
    if ($('#btnNuevoHorario')) $('#btnNuevoHorario').addEventListener('click', () => abrirFormHorario(null));
    if ($('#btnNuevoModulo')) $('#btnNuevoModulo').addEventListener('click', () => abrirFormModulo(null));
    if ($('#btnNuevaAsignacion')) $('#btnNuevaAsignacion').addEventListener('click', () => abrirFormAsignacion(null));
    ['#vacFiltroNivel', '#vacFiltroDocente'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarVacantes());
    });

    if ($('#formHorario')) {
      $('#formHorario').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#horId').value;
        const payload = {
          nombre: $('#horNombre').value.trim(),
          programa: acadState.programaActivo || 'MATEMATICAS',
          hora_inicio: `${valorHora('#horInicio')}:00`,
          hora_fin: `${valorHora('#horFin')}:00`,
          capacidad_maxima: Number($('#horCapacidad') ? $('#horCapacidad').value : 20) || 20,
          requiere_acta_recojo: $('#horRequiereActa') ? $('#horRequiereActa').checked : false,
          activo: $('#horActivo').checked,
        };
        try {
          if (id) await api(`/api/horarios/${id}`, { method: 'PUT', body: payload });
          else await api('/api/horarios', { method: 'POST', body: payload });
          toast('Horario guardado.', 'ok');
          cerrarModal('modalHorario');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    if ($('#modPrograma')) {
      $('#modPrograma').addEventListener('change', sincronizarProgramaModulo);
    }
    if ($('#formModulo')) {
      $('#formModulo').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#modId').value;
        const programa = $('#modPrograma') ? $('#modPrograma').value : acadState.programaActivo;
        const payload = {
          programa,
          nombre: $('#modNombre').value.trim(),
          nivel: programa === 'NEUROKIDS' ? 'PRIMARIA' : $('#modNivel').value,
          descripcion: $('#modDesc').value.trim(),
          activo: $('#modActivo').checked,
        };
        try {
          if (id) await api(`/api/modulos/${id}`, { method: 'PUT', body: payload });
          else await api('/api/modulos', { method: 'POST', body: payload });
          toast('Módulo guardado.', 'ok');
          cerrarModal('modalModulo');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    if ($('#asigPrograma')) {
      $('#asigPrograma').addEventListener('change', sincronizarProgramaAsignacion);
    }
    if ($('#formAsignacion')) {
      $('#formAsignacion').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#asigId').value;
        const programa = $('#asigPrograma') ? $('#asigPrograma').value : acadState.programaActivo;
        const modVal = $('#asigModulo') ? $('#asigModulo').value : '';
        const payload = {
          programa,
          docente_id: Number($('#asigDocente').value),
          modulo_id: programa === 'NEUROKIDS' ? (modVal ? Number(modVal) : null) : Number(modVal),
          horario_id: Number($('#asigHorario').value),
          capacidad_maxima: Number($('#asigCapacidad').value || 20),
          activo: $('#asigActivo').checked,
        };
        try {
          if (id) await api(`/api/asignaciones/${id}`, { method: 'PUT', body: payload });
          else await api('/api/asignaciones', { method: 'POST', body: payload });
          toast('Asignación guardada.', 'ok');
          cerrarModal('modalAsignacion');
          cargarVacantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    // Dirección: Estudiantes (con programa, cascada Nivel -> Grado, acta 15 min y control de vacantes)
    if ($('#estPrograma')) {
      $('#estPrograma').addEventListener('change', () => {
        const programa = $('#estPrograma').value;
        sincronizarProgramaEstudiante(programa);
        const nivel = $('#estNivel').value;
        const orig = $('#estAsignacion').dataset.originalId || null;
        const origHor = $('#estHorarioNeuro')?.dataset.originalId || null;
        const promesa =
          programa === 'NEUROKIDS'
            ? llenarSelectHorariosNeurokids(origHor, '#estHorarioNeuro')
            : llenarSelectAsignacionesMatricula(nivel, orig, programa);
        promesa.then(() => {
          verificarVacanteSeleccionada(orig);
          actualizarCheckActaPorAsignacion(false);
        });
      });
    }
    if ($('#estHorarioNeuro')) {
      $('#estHorarioNeuro').addEventListener('change', () => {
        verificarVacanteSeleccionada(null);
        actualizarCheckActaPorAsignacion(false);
      });
    }
    if ($('#estNivel')) {
      $('#estNivel').addEventListener('change', () => {
        const nivel = $('#estNivel').value;
        const programa = $('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo;
        poblarGradosCascada(nivel);
        const orig = $('#estAsignacion').dataset.originalId || null;
        llenarSelectAsignacionesMatricula(nivel, orig, programa).then(() => {
          if (!$('#estId').value) actualizarCheckActaPorAsignacion(false);
        });
      });
    }
    if ($('#estAsignacion')) {
      $('#estAsignacion').addEventListener('change', () => {
        verificarVacanteSeleccionada($('#estAsignacion').dataset.originalId || null);
        actualizarCheckActaPorAsignacion(false);
      });
    }
    if ($('#estDiasAsistencia')) {
      $('#estDiasAsistencia').addEventListener('change', sincronizarAvanceDobleForm);
    }
    if ($('#estHorarioExtra')) {
      $('#estHorarioExtra').addEventListener('change', sincronizarAvanceDobleForm);
    }
    if ($('#btnNuevoEstudiante')) {
      $('#btnNuevoEstudiante').addEventListener('click', () => abrirFormEstudiante(null));
    }
    if ($('#estBuscar')) {
      $('#estBuscar').addEventListener('input', debounce(() => cargarEstudiantes(), 300));
    }
    ['#estFiltroNivel', '#estFiltroDocente', '#estFiltroVigencia'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarEstudiantes());
    });
    if ($('#btnExportarEstudiantes')) {
      $('#btnExportarEstudiantes').addEventListener('click', () => {
        const params = new URLSearchParams();
        params.set('programa', acadState.programaActivo);
        if ($('#estFiltroDocente').value) params.set('docente_id', $('#estFiltroDocente').value);
        if ($('#estFiltroVigencia').value) params.set('vigencia', $('#estFiltroVigencia').value);
        descargarBlob(
          `/api/estudiantes/export?${params.toString()}`,
          `estudiantes_${acadState.programaActivo.toLowerCase()}_${hoyISO()}.xlsx`,
          'Excel de estudiantes generado.'
        ).catch((e) => toast(e.message, 'error'));
      });
    }
    if ($('#btnImportarEstudiantes') && $('#inputImportEstudiantes')) {
      $('#btnImportarEstudiantes').addEventListener('click', () => $('#inputImportEstudiantes').click());
      $('#inputImportEstudiantes').addEventListener('change', async (ev) => {
        const file = ev.target.files[0];
        if (!file) return;
        const fd = new FormData();
        fd.append('archivo', file);
        try {
          const res = await api('/api/estudiantes/import', { method: 'POST', form: fd });
          toast(res.mensaje || 'Importación completada.', 'ok');
          if (res.errores && res.errores.length) {
            toast(`Avisos: ${res.errores.slice(0, 3).join(' | ')}`, 'warn', 6000);
          }
          cargarEstudiantes();
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          ev.target.value = '';
        }
      });
    }

    if ($('#formEstudiante')) {
      $('#formEstudiante').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#estId').value;
        const programa = $('#estPrograma') ? $('#estPrograma').value : acadState.programaActivo;
        const esNeuro = programa === 'NEUROKIDS';
        const asigVal = esNeuro ? '' : $('#estAsignacion').value;
        const horNeuroVal = esNeuro && $('#estHorarioNeuro') ? $('#estHorarioNeuro').value : '';
        const origId = $('#estAsignacion').dataset.originalId || '';
        const origHorId = $('#estHorarioNeuro')?.dataset.originalId || '';
        if (esNeuro) {
          const horObj = acadState.vacantesNeurokids.find((h) => String(h.horario_id) === String(horNeuroVal));
          if (!horNeuroVal) {
            toast('Selecciona un horario para matricular en Neurokids.', 'error');
            return;
          }
          if (horObj && horObj.vacantes_disponibles <= 0 && String(horNeuroVal) !== String(origHorId)) {
            toast('No quedan vacantes disponibles en este horario', 'error');
            return;
          }
        } else {
          const asigObj = acadState.asignaciones.find((a) => String(a.id) === String(asigVal));
          if (asigObj && asigObj.vacantes_disponibles <= 0 && String(asigVal) !== String(origId)) {
            toast('No quedan vacantes disponibles en este módulo y horario', 'error');
            return;
          }
        }
        const edadVal = $('#estEdad').value;
        const matVal = $('#estMatricula').value.trim().toUpperCase();
        const horExtraVal = $('#estHorarioExtra') ? $('#estHorarioExtra').value : '';
        const payload = {
          numero_matricula: matVal || null,
          programa,
          nombres: $('#estNombres').value.trim(),
          apellidos: $('#estApellidos').value.trim(),
          nivel: esNeuro ? 'PRIMARIA' : $('#estNivel').value,
          grado: $('#estGrado').value,
          edad: edadVal ? Number(edadVal) : null,
          adelanto: Number($('#estAdelanto').value || 0),
          saldo: Number($('#estSaldo').value || 0),
          apoderado_nombre: $('#estApoderado').value.trim(),
          apoderado_telefono: $('#estApoderadoTel').value.trim(),
          apoderado_2_nombre: $('#estApoderado2') ? $('#estApoderado2').value.trim() : '',
          telefono_apoderado_2: $('#estApoderadoTel2') ? $('#estApoderadoTel2').value.trim() : '',
          fecha_comienzo: $('#estFechaInicio').value,
          fecha_finalizacion: $('#estFechaFin').value,
          asignacion_id: esNeuro ? null : asigVal ? Number(asigVal) : null,
          horario_id: esNeuro && horNeuroVal ? Number(horNeuroVal) : null,
          genera_acta_recojo: $('#estGeneraActa') ? $('#estGeneraActa').checked : false,
          dias_asistencia:
            programa === 'MATEMATICAS'
              ? 'LUN_SAB'
              : $('#estDiasAsistencia')
              ? $('#estDiasAsistencia').value
              : 'LMV',
          es_avance_doble: $('#estAvanceDoble') ? $('#estAvanceDoble').checked : false,
          horario_extra_id: horExtraVal ? Number(horExtraVal) : null,
          dias_horario_extra:
            horExtraVal
              ? programa === 'MATEMATICAS'
                ? 'LUN_SAB'
                : $('#estDiasExtra')
                ? $('#estDiasExtra').value
                : 'LMV'
              : null,
        };
        try {
          if (id) {
            await api(`/api/estudiantes/${id}`, { method: 'PUT', body: payload });
            toast('Matrícula actualizada.', 'ok');
          } else {
            await api('/api/estudiantes', { method: 'POST', body: payload });
            toast('Estudiante matriculado correctamente.', 'ok');
          }
          cerrarModal('modalEstudiante');
          if (acadState.subtabPrograma === 'vacantes') await cargarVacantes();
          else await cargarEstudiantes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    // Dirección: Reportes Académicos
    ['#repAcadPrograma', '#repAcadDesde', '#repAcadHasta', '#repAcadDocente'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarReportesAcademicos());
    });
    if ($('#btnExportarRepAcad')) {
      $('#btnExportarRepAcad').addEventListener('click', () => {
        const params = new URLSearchParams({
          desde: $('#repAcadDesde').value || hoyISO(),
          hasta: $('#repAcadHasta').value || hoyISO(),
        });
        if ($('#repAcadPrograma') && $('#repAcadPrograma').value) {
          params.set('programa', $('#repAcadPrograma').value);
        }
        if ($('#repAcadDocente').value) params.set('docente_id', $('#repAcadDocente').value);
        descargarBlob(
          `/api/academico/reportes/export?${params.toString()}`,
          `reporte_academico_${hoyISO()}.xlsx`,
          'Reporte académico descargado.'
        ).catch((e) => toast(e.message, 'error'));
      });
    }

    // Portal Docente: Selector de bloque
    if ($('#portalBloqueSelect')) {
      $('#portalBloqueSelect').addEventListener('change', () => {
        acadState.portalBloqueId = $('#portalBloqueSelect').value;
        if (state.vista === 'portal-alumnos') cargarPortalAlumnos();
        else if (state.vista === 'portal-escanear') cargarPortalEscaner();
        else if (state.vista === 'portal-examenes') cargarPortalExamenes();
      });
    }

    if ($('#portalBuscarAlumno')) {
      $('#portalBuscarAlumno').addEventListener('input', debounce(() => cargarPortalAlumnos(), 300));
    }
    const exportarGrupo = () => {
      const bp = bloqueParam();
      return descargarBlob(
        `/api/portal/export${bp ? '?' + bp : ''}`,
        `mi_grupo_${hoyISO()}.xlsx`,
        'Excel del grupo descargado.'
      ).catch((e) => toast(e.message, 'error'));
    };
    if ($('#btnPortalExportar')) $('#btnPortalExportar').addEventListener('click', exportarGrupo);
    if ($('#btnPortalExportarNotas')) $('#btnPortalExportarNotas').addEventListener('click', exportarGrupo);
    if ($('#btnPortalPdfConsolidado')) {
      $('#btnPortalPdfConsolidado').addEventListener('click', () => {
        const p = new URLSearchParams({ autoprint: '1', access_token: TOKEN || '' });
        if (acadState.portalBloqueId) p.set('asignacion_id', acadState.portalBloqueId);
        window.open(`/api/academico/notas/consolidado/imprimible?${p.toString()}`, '_blank', 'noopener');
      });
    }

    if ($('#modoPresente') && $('#modoTardanza')) {
      $('#modoPresente').addEventListener('click', () => {
        acadState.modoEscaneo = 'PRESENTE';
        $('#modoPresente').className = 'btn-primary !py-2 text-xs';
        $('#modoTardanza').className = 'btn-soft !py-2 text-xs';
      });
      $('#modoTardanza').addEventListener('click', () => {
        acadState.modoEscaneo = 'TARDANZA';
        $('#modoTardanza').className = 'btn-primary !py-2 text-xs';
        $('#modoPresente').className = 'btn-soft !py-2 text-xs';
      });
    }

    if ($('#portalScanStart')) $('#portalScanStart').addEventListener('click', () => PortalScanner.iniciar());
    if ($('#portalScanStop')) $('#portalScanStop').addEventListener('click', () => PortalScanner.detener());
    if ($('#btnPortalLimpiarRecientes')) {
      $('#btnPortalLimpiarRecientes').addEventListener('click', () => {
        acadState.escaneosSesion = [];
        pintarRecientesPortal();
      });
    }
    if ($('#btnPortalManual')) {
      $('#btnPortalManual').addEventListener('click', () => {
        const val = $('#portalScanManual').value.trim();
        if (!val) return;
        procesarEscaneoAlumno(val);
        $('#portalScanManual').value = '';
      });
    }
    if ($('#portalScanManual')) {
      $('#portalScanManual').addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          $('#btnPortalManual').click();
        }
      });
    }

    if ($('#btnNuevoExamen')) {
      $('#btnNuevoExamen').addEventListener('click', () => abrirFormExamen(null));
    }
    if ($('#formExamen')) {
      $('#formExamen').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const id = $('#exId').value;
        const payload = {
          titulo: $('#exTitulo').value.trim(),
          fecha_evaluacion: $('#exFecha').value,
          descripcion: $('#exDescripcion').value.trim(),
          archivo_url: $('#exUrl').value.trim(),
          asignacion_id: acadState.portalBloqueId ? Number(acadState.portalBloqueId) : null,
        };
        const archivo = $('#exArchivo').files[0];
        try {
          let exId = id;
          if (id) {
            await api(`/api/portal/examenes/${id}`, { method: 'PUT', body: payload });
          } else {
            const creado = await api('/api/portal/examenes', { method: 'POST', body: payload });
            exId = creado.id;
          }
          if (archivo) {
            const fd = new FormData();
            fd.append('archivo', archivo);
            await api(`/api/portal/examenes/${exId}/archivo`, { method: 'POST', form: fd });
          }
          toast(id ? 'Examen actualizado.' : 'Examen creado.', 'ok');
          cerrarModal('modalExamen');
          cargarPortalExamenes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    if ($('#formNotasExamen')) {
      $('#formNotasExamen').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const examenId = $('#notasExId').value;
        const notas = [];
        $$('[data-nota-est]', $('#notasTablaBody')).forEach((inp) => {
          const val = String(inp.value || '').trim();
          if (val !== '') {
            notas.push({
              estudiante_id: Number(inp.dataset.notaEst),
              nota: Number(val),
            });
          }
        });
        if (!notas.length) {
          toast('Ingresa al menos una calificación para guardar.', 'warn');
          return;
        }
        try {
          const res = await api(`/api/portal/examenes/${examenId}/notas`, {
            method: 'PUT',
            body: { notas },
          });
          toast(res.mensaje || 'Notas guardadas.', 'ok');
          cerrarModal('modalNotasExamen');
          cargarPortalExamenes();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    if ($('#formObservacion')) {
      $('#formObservacion').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const estId = $('#obsEstudianteId').value;
        if (!estId) return;
        try {
          await api(`/api/portal/alumnos/${estId}/observaciones`, {
            method: 'POST',
            body: {
              fecha: $('#obsFecha').value,
              comentario: $('#obsComentario').value.trim(),
            },
          });
          toast('Observación registrada.', 'ok');
          await abrirDetalleAlumno(Number(estId));
          cargarPortalAlumnos();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }

    // Llamar Lista compartido (Dirección / Secretaría)
    ['#llFecha', '#llHorario', '#llDocente', '#llAsignacion'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarLlamarListaDireccion());
    });
    if ($('#btnLlWhatsApp')) $('#btnLlWhatsApp').addEventListener('click', () => compartirLlamarLista(CFG_LL_DIRECCION, 'wa'));
    if ($('#btnLlCopiar')) $('#btnLlCopiar').addEventListener('click', () => compartirLlamarLista(CFG_LL_DIRECCION, 'copy'));
    if ($('#btnLlPdf')) $('#btnLlPdf').addEventListener('click', () => compartirLlamarLista(CFG_LL_DIRECCION, 'pdf'));

    // Compartir notas y guardar notas (Dirección y Portal Docente)
    if ($('#btnExDirGuardarNotas')) {
      $('#btnExDirGuardarNotas').addEventListener('click', async () => {
        const cur = acadState._dirNotasActual;
        if (!cur || !cur.ex) return;
        const notas = $$('[data-dir-nota-est]', $('#exDirNotasBody'))
          .filter((inp) => inp.value !== '')
          .map((inp) => ({ estudiante_id: Number(inp.dataset.dirNotaEst), nota: Number(inp.value) }));
        try {
          const res = await api(`/api/academico/examenes/${cur.ex.id}/notas`, { method: 'PUT', body: { notas } });
          toast(res.mensaje || 'Notas guardadas.', 'ok');
          const nuevas = await api(`/api/academico/examenes/${cur.ex.id}/notas`);
          acadState._dirNotasActual.notas = nuevas;
          cargarExamenesDireccion();
        } catch (err) {
          toast(err.message, 'error');
        }
      });
    }
    const compartirNotasModal = (srcKey, modo) => {
      const cur = acadState[srcKey];
      if (!cur || !cur.ex) return;
      if (modo === 'pdf') {
        const qToken = encodeURIComponent(TOKEN || '');
        window.open(`/api/academico/examenes/${cur.ex.id}/imprimible?autoprint=1&access_token=${qToken}`, '_blank', 'noopener');
        return;
      }
      const txt = textoWhatsAppNotas(cur.ex, cur.notas);
      if (modo === 'wa') abrirWhatsAppTexto(txt);
      else copiarTextoPortapapeles(txt);
    };
    if ($('#btnExDirWhatsApp')) $('#btnExDirWhatsApp').addEventListener('click', () => compartirNotasModal('_dirNotasActual', 'wa'));
    if ($('#btnExDirCopiar')) $('#btnExDirCopiar').addEventListener('click', () => compartirNotasModal('_dirNotasActual', 'copy'));
    if ($('#btnExDirPdf')) $('#btnExDirPdf').addEventListener('click', () => compartirNotasModal('_dirNotasActual', 'pdf'));
    if ($('#btnPortalNotasWhatsApp')) $('#btnPortalNotasWhatsApp').addEventListener('click', () => compartirNotasModal('_portalNotasActual', 'wa'));
    if ($('#btnPortalNotasCopiar')) $('#btnPortalNotasCopiar').addEventListener('click', () => compartirNotasModal('_portalNotasActual', 'copy'));
    if ($('#btnPortalNotasPdf')) $('#btnPortalNotasPdf').addEventListener('click', () => compartirNotasModal('_portalNotasActual', 'pdf'));

    if ($('#btnPtWhatsApp')) $('#btnPtWhatsApp').addEventListener('click', () => compartirLlamarLista(CFG_LL_PORTAL, 'wa'));
    if ($('#btnPtCopiar')) $('#btnPtCopiar').addEventListener('click', () => compartirLlamarLista(CFG_LL_PORTAL, 'copy'));
    if ($('#btnPtPdf')) $('#btnPtPdf').addEventListener('click', () => compartirLlamarLista(CFG_LL_PORTAL, 'pdf'));
    if ($('#btnLlAgregarRecup') && $('#llRecupBox')) {
      $('#btnLlAgregarRecup').addEventListener('click', () => {
        $('#llRecupBox').hidden = !$('#llRecupBox').hidden;
      });
    }
    if ($('#btnLlRecupMarcar')) {
      $('#btnLlRecupMarcar').addEventListener('click', () => {
        const estId = $('#llRecupSelect')?.value;
        if (!estId) {
          toast('Selecciona un alumno para registrar recuperación.', 'warn');
          return;
        }
        if (CFG_LL_DIRECCION._marcar) CFG_LL_DIRECCION._marcar(estId, 'PRESENTE', true);
      });
    }

    // Llamar Lista por Turnos (Coachs en Portal Docente)
    if ($('#btnPortalLlamarTurnos') && $('#panelPortalTurnos')) {
      $('#btnPortalLlamarTurnos').addEventListener('click', async () => {
        $('#panelPortalTurnos').hidden = false;
        await cargarLlamarListaPortalTurnos();
      });
    }
    if ($('#btnPortalTurnosCerrar') && $('#panelPortalTurnos')) {
      $('#btnPortalTurnosCerrar').addEventListener('click', () => {
        $('#panelPortalTurnos').hidden = true;
      });
    }
    ['#ptPrograma', '#ptFecha', '#ptHorario'].forEach((sel) => {
      if ($(sel)) $(sel).addEventListener('change', () => cargarLlamarListaPortalTurnos());
    });
    if ($('#btnPtRecupMarcar')) {
      $('#btnPtRecupMarcar').addEventListener('click', () => {
        const estId = $('#ptRecupSelect')?.value;
        if (!estId) {
          toast('Selecciona un alumno para registrar recuperación.', 'warn');
          return;
        }
        if (CFG_LL_PORTAL._marcar) CFG_LL_PORTAL._marcar(estId, 'PRESENTE', true);
      });
    }
  }

  window.Academico = {
    enlazar,
    getPrograma: () => acadState.programaActivo,
    setPrograma,
    setSubtab,
    detenerEscaner: () => PortalScanner.detener(),
    alCerrarConfirmacion: () => {
      procesarEscaneoAlumno._ultimo = null;
      procesarEscaneoAlumno._t = 0;
    },
    enrutar: async (destino) => {
      if (destino === 'academico') {
        await cambiarSubtabPrograma(acadState.subtabPrograma || 'estudiantes');
      } else if (destino === 'matematicas') {
        await setPrograma('MATEMATICAS');
      } else if (destino === 'neurokids') {
        await setPrograma('NEUROKIDS');
      } else if (destino === 'vacantes') {
        await cambiarSubtabPrograma('vacantes');
      } else if (destino === 'estudiantes') {
        await cambiarSubtabPrograma('estudiantes');
      } else if (destino === 'examenes') {
        await cambiarSubtabPrograma('examenes');
      } else if (destino === 'reportes-academicos') await cargarReportesAcademicos();
      else if (destino === 'portal-alumnos') await cargarPortalAlumnos();
      else if (destino === 'portal-escanear') await cargarPortalEscaner();
      else if (destino === 'portal-examenes') await cargarPortalExamenes();
    },
  };
})();
