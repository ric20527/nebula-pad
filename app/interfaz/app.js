"use strict";
const { invoke } = window.__TAURI__.core;
const pedir = (que, datos = {}) => invoke("pedir", { que, datos });
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const copia = (v) => JSON.parse(JSON.stringify(v));

const INDICADORES = {
  cpu: "Procesador", gpu: "Placa de video", ram: "Memoria RAM", vram: "Memoria de video",
  cpu_t: "Temperatura del procesador", gpu_t: "Temperatura de la placa", gpu_w: "Consumo de la placa",
  fan: "Ventiladores", disco: "Disco del sistema",
};
const BLOQUES = {
  red: "Red", discos: "Discos", curvas: "Uso de CPU y GPU",
  programas: "Programas que más usan", calendario: "Próximos eventos", nada: "Vacío",
};
const ROTACIONES = [
  [0, "Apagada"], [10, "{} segundos", 10], [15, "{} segundos", 15],
  [30, "{} segundos", 30], [60, "1 minuto"], [120, "{} minutos", 2], [300, "{} minutos", 5],
];

/* --- idioma: en el código los textos están en español --- */
let idioma = "es";
const t = (texto, dato = "") => ((idioma === "en" && INGLES[texto]) || texto).replace("{}", () => dato);
const fijos = [];               // [cómo ponerlo, texto en español] de lo que ya viene escrito en la página
for (const n of $$("body *")) {
  for (const h of n.childNodes) if (h.nodeType === 3 && h.data.trim()) { const [, a, x, b] = h.data.match(/^(\s*)([^]*?)(\s*)$/); fijos.push([(v) => (h.data = a + v + b), x]); }
  for (const k of ["aria-label", "placeholder", "alt"]) if (n.getAttribute(k)) fijos.push([(v) => n.setAttribute(k, v), n.getAttribute(k)]);
}

let info, guardada, c;          // lo que ofrece el panel, lo aplicado y lo que se está editando
let orden = [];                 // todas las pantallas, también las apagadas
let pagina = "computadora", seccion = "apariencia", hueco = null, hojaBotones = 0, tipoBoton = "app", programas = null;

function nodo(tipo, clase, texto) {
  const n = document.createElement(tipo);
  if (clase) n.className = clase;
  if (texto !== undefined) n.textContent = texto;
  return n;
}

function avisar(texto, mal = false) {
  sinAplicar = false;
  $("#aviso").textContent = texto;
  $("#aviso").classList.toggle("mal", mal);
}

/* --- vista previa: siempre la última pedida, y después las miniaturas de a una --- */
let sinAplicar = false;         // está a la vista el aviso de cambios
let dibujando = false, falta = false;
const hechas = new Map();       // miniaturas ya dibujadas
let cola = [];

function redibujar() {
  falta = true;
  cola = [];
  const base = { ...c, paginas: guardada.paginas };
  if (seccion === "apariencia") {
    for (const f of info.formatos) cola.push(["formatos", f.id, { ...base, ...conFormato(f) }]);
    for (const tm of [...info.temas, { id: "propio" }]) cola.push(["temas", tm.id, { ...base, tema: tm.id }]);
  }
  trabajar();
}

async function trabajar() {
  if (dibujando) return;
  dibujando = true;
  try {
    while (falta || cola.length) {
      if (falta) {
        falta = false;
        $("#vista").src = await pedir("vista", { config: c, pagina, hoja: hojaBotones });
        continue;
      }
      const [grupo, id, config] = cola.shift();
      const clave = JSON.stringify([config.idioma, config.tema, config.formato, config.tema === "propio" && config.propio, config.indicadores, config.izquierda, config.derecha]);
      if (!hechas.has(clave)) {
        if (hechas.size > 200) hechas.clear();
        hechas.set(clave, await pedir("miniatura", { config, pagina: "computadora" }));
      }
      const im = $(`#${grupo} [data-id="${id}"] img`);
      if (im && im.src !== hechas.get(clave)) im.src = hechas.get(clave);
    }
  } catch (e) {
    avisar(t("No pude dibujar la vista previa. {}", e), true);
  } finally {
    dibujando = false;
  }
}

/* --- estado general --- */
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const hex = (v) => "#" + v.map((x) => Math.round(x).toString(16).padStart(2, "0")).join("");
const mezcla = (a, b, q) => a.map((x, i) => x + (b[i] - x) * q);
function luz(v) {
  const [r, g, b] = v.map((x) => (x /= 255) <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** La ventana toma el color de la plantilla elegida, siempre en versión oscura. */
function teñir() {
  const tema = info.temas.find((x) => x.id === c.tema);
  let [fondo, acento] = tema ? [rgb(tema.colores[0]), rgb(tema.colores[3])] : [rgb(c.propio.fondo), rgb(c.propio.acento)];
  while (luz(fondo) > 0.012) fondo = mezcla(fondo, [0, 0, 0], 0.15);
  while (luz(acento) < 0.3) acento = mezcla(acento, [255, 255, 255], 0.12);
  const claro = (q) => hex(mezcla(fondo, [225, 235, 255], q));
  const e = document.documentElement.style;
  for (const [k, v] of [["fondo", claro(0)], ["panel", claro(0.045)], ["alto", claro(0.105)], ["borde", claro(0.18)], ["acento", hex(acento)]]) e.setProperty("--" + k, v);
}

const visibles = () => [...c.paginas, ...(c.juego ? ["juego"] : [])];
const nombrePagina = (id) => id === "juego" ? info.juego : info.paginas.find((p) => p.id === id).nombre;

function cambio() {
  if (!visibles().includes(pagina)) pagina = c.paginas[0];
  $("#cual").textContent = nombrePagina(pagina);
  const igual = JSON.stringify(c) === JSON.stringify(guardada);
  $("#aplicar").disabled = $("#deshacer").disabled = igual;
  if (!igual) { avisar(t("Hay cambios sin aplicar.")); sinAplicar = true; }
  else if (sinAplicar) avisar("");
  teñir();
  redibujar();
}

function pasar(k) {
  const v = visibles();
  pagina = v[(v.indexOf(pagina) + k + v.length) % v.length];
  cambio();
}

function ir(s) {
  seccion = s;
  for (const x of $$("main section")) x.hidden = x.id !== s;
  for (const b of $$("[data-ir]")) b.dataset.ir === s ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  $("main").scrollTop = 0;
  const muestra = { datos: "computadora", botones: "botones", pad: "reloj" }[s];
  if (muestra && visibles().includes(muestra)) pagina = muestra;
  if (s === "botones") cargarProgramas();
  cambio();
}

/* --- apariencia --- */
const conFormato = (f) => ({ formato: f.id, tema: f.tema && c.formato !== f.id ? f.tema : c.tema });

function tarjetas(id, lista, campo) {
  $(id).replaceChildren(...lista.map((x) => {
    const b = nodo("button", "tarjeta"), im = nodo("img");
    b.dataset.id = x.id;
    b.setAttribute("role", "radio");
    im.alt = "";
    im.draggable = false;
    b.append(im, nodo("b", "", x.nombre));
    if (x.detalle) b.append(nodo("small", "", x.detalle));
    b.onclick = () => { campo === "formato" ? Object.assign(c, conFormato(x)) : (c.tema = x.id); marcar(); cambio(); };
    return b;
  }));
}

function marcar() {
  for (const [id, campo] of [["#formatos", "formato"], ["#temas", "tema"]])
    for (const b of $(id).children) b.setAttribute("aria-checked", b.dataset.id === c[campo]);
  $("#propio").hidden = c.tema !== "propio";
  $("#fondo").value = c.propio.fondo;
  $("#acento").value = c.propio.acento;
}

/* --- arrastrar: sirve para la lista de pantallas y para los botones --- */
function arrastrable(el, alSoltar) {
  el.addEventListener("pointerdown", (e) => {
    if (e.button || e.target.closest(".interruptor, .mover")) return;
    const x0 = e.clientX, y0 = e.clientY;
    let moviendo = false, destino = null;
    const mover = (m) => {
      const dx = m.clientX - x0, dy = m.clientY - y0;
      if (!moviendo && Math.hypot(dx, dy) < 6) return;
      if (!moviendo) { moviendo = true; el.setPointerCapture(e.pointerId); el.classList.add("arrastrado"); }
      el.style.transform = `translate(${el.tagName === "LI" ? 0 : dx}px, ${dy}px)`;
      el.style.pointerEvents = "none";
      const otro = document.elementFromPoint(m.clientX, m.clientY)?.closest(el.tagName === "LI" ? "#paginas li" : ".hueco");
      destino?.classList.remove("destino");
      destino = otro && otro !== el ? otro : null;
      destino?.classList.add("destino");
    };
    const fin = (ev) => {
      removeEventListener("pointermove", mover);
      removeEventListener("pointerup", fin);
      removeEventListener("pointercancel", fin);
      el.classList.remove("arrastrado");
      destino?.classList.remove("destino");
      el.style.transform = el.style.pointerEvents = "";
      if (!moviendo) return;
      addEventListener("click", (q) => { q.stopPropagation(); q.preventDefault(); }, { capture: true, once: true });
      setTimeout(() => dispatchEvent(new MouseEvent("click")), 0);
      if (destino && ev.type === "pointerup") alSoltar(Number(el.dataset.i), Number(destino.dataset.i));
    };
    addEventListener("pointermove", mover);
    addEventListener("pointerup", fin);
    addEventListener("pointercancel", fin);
  });
}

/* --- pantallas --- */
function moverPagina(a, b) {
  if (b < 0 || b >= orden.length) return;
  orden.splice(b, 0, ...orden.splice(a, 1));
  c.paginas = orden.filter((p) => c.paginas.includes(p));
  pintarPaginas();
  cambio();
}

function pintarPaginas() {
  $("#paginas").replaceChildren(...orden.map((id, i) => {
    const li = nodo("li"), puesta = c.paginas.includes(id), nombre = nombrePagina(id);
    li.dataset.i = i;
    li.classList.toggle("apagada", !puesta);
    const l = nodo("label", "interruptor"), q = nodo("input");
    q.type = "checkbox";
    q.checked = puesta;
    q.setAttribute("aria-label", t("Mostrar {}", nombre));
    q.disabled = puesta && c.paginas.length === 1;
    q.onchange = () => {
      c.paginas = orden.filter((p) => p === id ? q.checked : c.paginas.includes(p));
      if (q.checked) pagina = id;
      pintarPaginas();
      cambio();
    };
    l.append(q, nodo("span"));
    li.append(nodo("span", "asa", "⋮⋮"), nodo("span", "titulo", nombre));
    for (const [k, flecha, que] of [[-1, "↑", "Subir {}"], [1, "↓", "Bajar {}"]]) {
      const b = nodo("button", "mover", flecha);
      b.setAttribute("aria-label", t(que, nombre));
      b.disabled = i + k < 0 || i + k >= orden.length;
      b.onclick = () => moverPagina(i, i + k);
      li.append(b);
    }
    li.append(l);
    arrastrable(li, moverPagina);
    return li;
  }));
}

/* --- botones (2 hojas de 6 + 4 tipos) --- */
const iconos = new Map();
function icono(acceso, nombre) {
  const caja = nodo("div", "icono letra", nombre[0]);
  if (!iconos.has(acceso)) iconos.set(acceso, pedir("icono", { acceso }).catch(() => null));
  iconos.get(acceso).then((src) => {
    if (!src) return;
    const im = nodo("img", "icono");
    im.alt = "";
    im.draggable = false;
    im.src = src;
    caja.replaceWith(im);
  });
  return caja;
}

const SIMBOLOS = {
  micro: "🎙", salida: "🔊", bloquear: "🔒", suspender: "🌙", captura: "📷", nomolestar: "🔕", tema_pc: "◐",
  comando: ">_", webhook: "⚡",
};

function iconoBoton(b) {
  if ((b.tipo || "app") === "app") return icono(b.acceso, b.nombre);
  const s = b.tipo === "accion" ? SIMBOLOS[b.accion] : SIMBOLOS[b.tipo];
  return nodo("div", "icono letra", s || b.nombre[0]);
}

function pintarHuecos() {
  const base = hojaBotones * 6;
  for (const tab of $$("#hojas-botones button")) tab.setAttribute("aria-selected", Number(tab.dataset.hoja) === hojaBotones);
  $("#huecos").replaceChildren(...c.botones.slice(base, base + 6).map((b, rel) => {
    const idx = base + rel;
    const n = nodo("button", b ? "hueco" : "hueco vacio");
    n.dataset.i = idx;
    n.setAttribute("aria-pressed", hueco === idx);
    b ? n.append(iconoBoton(b), nodo("span", "", b.nombre)) : n.append(nodo("span", "", t("Agregar")));
    n.onclick = () => {
      hueco = idx;
      tipoBoton = c.botones[idx]?.tipo || "app";
      $("#buscar").value = "";
      pintarHuecos();
      editar();
    };
    if (b) arrastrable(n, (x, y) => {
      [c.botones[x], c.botones[y]] = [c.botones[y], c.botones[x]];
      hueco = null;
      pintarHuecos();
      editar();
      cambio();
    });
    return n;
  }));
}

function mostrarTipoBoton() {
  for (const tab of $$("#tipos-boton button")) tab.setAttribute("aria-selected", tab.dataset.tipo === tipoBoton);
  for (const k of ["app", "accion", "comando", "webhook"]) $("#panel-" + k).hidden = k !== tipoBoton;
}

function pintarAcciones() {
  const b = hueco !== null ? c.botones[hueco] : null;
  $("#acciones-lista").replaceChildren(...(info.acciones || []).map((a) => {
    const n = nodo("button", "", `${SIMBOLOS[a.id] || ""} ${a.nombre}`.trim());
    n.setAttribute("aria-pressed", b?.tipo === "accion" && b.accion === a.id);
    n.onclick = () => {
      c.botones[hueco] = { tipo: "accion", accion: a.id, nombre: a.nombre.slice(0, 40) };
      pintarHuecos();
      editar();
      cambio();
    };
    return n;
  }));
}

function editar() {
  $("#editor").hidden = hueco === null;
  if (hueco === null) return;
  const b = c.botones[hueco];
  $("#nombre").value = b ? b.nombre : "";
  $("#nombre").disabled = $("#quitar").disabled = !b;
  $("#btn-comando").value = b?.tipo === "comando" ? b.comando : "";
  $("#btn-url").value = b?.tipo === "webhook" ? b.url : "";
  $("#btn-metodo").value = b?.tipo === "webhook" ? (b.metodo || "POST") : "POST";
  mostrarTipoBoton();
  pintarAcciones();
  pintarProgramas();
}

async function cargarProgramas() {
  if (programas) return;
  try {
    programas = await pedir("programas");
    pintarProgramas();
  } catch (e) {
    avisar(t("No pude leer los programas instalados. {}", e), true);
  }
}

const llano = (x) => x.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const alVer = new IntersectionObserver((vistos) => {
  for (const v of vistos) if (v.isIntersecting) {
    alVer.unobserve(v.target);
    v.target.firstChild.replaceWith(icono(v.target.dataset.acceso, v.target.textContent));
  }
});

function pintarProgramas() {
  if (hueco === null) return;
  alVer.disconnect();
  const que = llano($("#buscar").value.trim()), hay = (programas || []).filter((p) => llano(p.nombre).includes(que));
  $("#programas").replaceChildren(...hay.map((p) => {
    const n = nodo("button");
    n.dataset.acceso = p.acceso;
    n.setAttribute("aria-pressed", (c.botones[hueco]?.tipo || "app") === "app" && c.botones[hueco]?.acceso === p.acceso);
    n.append(nodo("div", "icono"), nodo("span", "", p.nombre));
    n.onclick = () => { c.botones[hueco] = { tipo: "app", acceso: p.acceso, nombre: p.nombre.slice(0, 40) }; pintarHuecos(); editar(); cambio(); };
    alVer.observe(n);
    return n;
  }));
  if (!hay.length) $("#programas").append(nodo("p", "", t(programas ? "Ningún programa coincide." : "Buscando programas")));
}

/* --- todo junto --- */
function opciones(sel, lista) {
  sel.replaceChildren(...lista.map(([v, nombre]) => new Option(nombre, v)));
}

async function mostrarTodo() {
  if (c.idioma !== info.idioma) {
    const nuevo = await pedir("info", { idioma: c.idioma });
    if (nuevo.idioma !== c.idioma) return;
    info = nuevo;
    traducir();
  }
  orden = [...c.paginas, ...info.paginas.map((p) => p.id).filter((p) => !c.paginas.includes(p))];
  hueco = null;
  marcar();
  pintarPaginas();
  pintarHuecos();
  editar();
  $("#juego").checked = c.juego;
  $("#rotacion").value = String(c.rotacion || 0);
  $("#pomo-trabajo").value = c.pomodoro.trabajo;
  $("#pomo-descanso").value = c.pomodoro.descanso;
  $("#pomo-largo").value = c.pomodoro.largo;
  $("#pad-ip").value = c.pad.ip;
  $("#pad-mac").value = c.pad.mac;
  $("#pad-ciudad").value = c.pad.ciudad;
  $("#pad-lat").value = c.pad.lat;
  $("#pad-lon").value = c.pad.lon;
  $("#avisos-escritorio").checked = c.avisos_escritorio;
  $("#calendario-ruta").value = c.calendario;
  for (const s of $$("[data-ind]")) s.value = c.indicadores[s.dataset.ind];
  for (const s of $$("[data-bloque]")) s.value = c[s.dataset.bloque];
  for (const s of $$("[data-hora]")) s.value = c.brillo[s.dataset.hora];
  for (const s of $$("[data-brillo]")) { s.value = c.brillo[s.dataset.brillo]; s.nextElementSibling.value = s.value + " %"; }
  cambio();
}

async function verEstado() {
  const n = $("#estado");
  try {
    const e = await invoke("estado");
    n.className = e.conectado ? "bien" : e.servicio ? "" : "mal";
    n.textContent = t(e.conectado ? "Pad conectado" : e.servicio ? "Buscando el Pad" : "Panel apagado");
    $("#encender").hidden = e.servicio;
  } catch {
    n.className = "mal";
    n.textContent = t("Sin datos del panel");
  }
}

/** Escribe toda la ventana en el idioma elegido. */
function traducir() {
  idioma = c.idioma;
  document.documentElement.lang = idioma;
  for (const [poner, texto] of fijos) poner(t(texto));
  const foco = $("#idiomas").contains(document.activeElement);
  $("#idiomas").replaceChildren(...info.idiomas.map((x) => {
    const b = nodo("button", "", x.nombre);
    b.lang = x.id;
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", x.id === idioma);
    b.onclick = () => { c.idioma = x.id; mostrarTodo(); };
    return b;
  }));
  if (foco) $("#idiomas [aria-checked=true]").focus();
  tarjetas("#formatos", info.formatos, "formato");
  tarjetas("#temas", [...info.temas, { id: "propio", nombre: t("A tu gusto") }], "tema");
  for (const s of $$("[data-ind]")) opciones(s, Object.entries(INDICADORES).map(([k, x]) => [k, t(x)]));
  for (const s of $$("[data-bloque]")) opciones(s, Object.entries(BLOQUES).map(([k, x]) => [k, t(x)]));
  opciones($("#rotacion"), ROTACIONES.map(([v, txt, n]) => [String(v), t(txt, n ?? "")]));
  verEstado();
}

function guardarCampoBotonEspecial() {
  if (hueco === null) return;
  const actual = c.botones[hueco];
  if (tipoBoton === "comando") {
    const cmd = $("#btn-comando").value.trim();
    if (!cmd) return;
    const nom = (actual?.nombre || cmd.split(/\s+/)[0]).slice(0, 40);
    c.botones[hueco] = { tipo: "comando", comando: cmd, nombre: nom };
  } else if (tipoBoton === "webhook") {
    const url = $("#btn-url").value.trim();
    if (!url.startsWith("http://") && !url.startsWith("https://")) return;
    const nom = (actual?.nombre || "Webhook").slice(0, 40);
    c.botones[hueco] = { tipo: "webhook", url, metodo: $("#btn-metodo").value, nombre: nom };
  }
  $("#nombre").value = c.botones[hueco].nombre;
  $("#nombre").disabled = $("#quitar").disabled = false;
  pintarHuecos();
  cambio();
}

async function empezar() {
  info = await pedir("info");
  guardada = info.config;
  c = copia(guardada);
  for (const s of $$("[data-ind]")) { s.onchange = () => { c.indicadores[s.dataset.ind] = s.value; cambio(); }; }
  for (const s of $$("[data-bloque]")) { s.onchange = () => { c[s.dataset.bloque] = s.value; cambio(); }; }
  for (const s of $$("[data-hora]")) { opciones(s, [...Array(24).keys()].map((h) => [h, `${h}:00`])); s.onchange = () => { c.brillo[s.dataset.hora] = Number(s.value); cambio(); }; }
  for (const s of $$("[data-brillo]")) s.oninput = () => { c.brillo[s.dataset.brillo] = Number(s.value); s.nextElementSibling.value = s.value + " %"; cambio(); };
  for (const k of ["fondo", "acento"]) $("#" + k).oninput = (e) => { c.propio[k] = e.target.value; cambio(); };
  $("#juego").onchange = (e) => { c.juego = e.target.checked; cambio(); };
  $("#rotacion").onchange = (e) => { c.rotacion = Number(e.target.value); cambio(); };
  for (const [id, k] of [["#pomo-trabajo", "trabajo"], ["#pomo-descanso", "descanso"], ["#pomo-largo", "largo"]]) {
    $(id).oninput = (e) => {
      const n = Math.max(1, Math.min(180, Number(e.target.value) || 1));
      c.pomodoro[k] = n;
      cambio();
    };
  }
  for (const tab of $$("#hojas-botones button")) {
    tab.onclick = () => {
      hojaBotones = Number(tab.dataset.hoja);
      hueco = null;
      pintarHuecos();
      editar();
      redibujar();
    };
  }
  for (const tab of $$("#tipos-boton button")) {
    tab.onclick = () => {
      tipoBoton = tab.dataset.tipo;
      mostrarTipoBoton();
    };
  }
  $("#btn-comando").oninput = guardarCampoBotonEspecial;
  $("#btn-url").oninput = guardarCampoBotonEspecial;
  $("#btn-metodo").onchange = guardarCampoBotonEspecial;
  $("#nombre").oninput = (e) => {
    if (hueco === null || !c.botones[hueco] || !e.target.value.trim()) return;
    c.botones[hueco].nombre = e.target.value;
    const rel = hueco - hojaBotones * 6;
    if (rel >= 0 && rel < 6) $("#huecos").children[rel].querySelector("span").textContent = e.target.value;
    cambio();
  };
  $("#quitar").onclick = () => { c.botones[hueco] = null; pintarHuecos(); editar(); cambio(); };
  $("#buscar").oninput = pintarProgramas;

  // Pad, ciudad, WoL, avisos y calendario
  $("#pad-ip").oninput = (e) => { c.pad.ip = e.target.value.trim(); cambio(); };
  $("#pad-mac").oninput = (e) => { c.pad.mac = e.target.value.trim().toUpperCase(); cambio(); };
  $("#pad-ciudad").oninput = (e) => { c.pad.ciudad = e.target.value; cambio(); };
  $("#pad-lat").oninput = (e) => { const v = parseFloat(e.target.value); if (!Number.isNaN(v)) { c.pad.lat = v; cambio(); } };
  $("#pad-lon").oninput = (e) => { const v = parseFloat(e.target.value); if (!Number.isNaN(v)) { c.pad.lon = v; cambio(); } };
  $("#avisos-escritorio").onchange = (e) => { c.avisos_escritorio = e.target.checked; cambio(); };
  $("#calendario-ruta").oninput = (e) => { c.calendario = e.target.value.trim(); cambio(); };
  $("#detectar-mac").onclick = async () => {
    try {
      const mac = await pedir("detectar_mac");
      if (mac) { c.pad.mac = mac; $("#pad-mac").value = mac; cambio(); }
      else avisar(t("No se encontró la dirección MAC."), true);
    } catch (e) { avisar(String(e), true); }
  };
  const buscarCiudad = async () => {
    const q = $("#buscar-ciudad").value.trim();
    if (q.length < 2) return;
    const caja = $("#ciudades");
    caja.hidden = false;
    caja.replaceChildren(nodo("p", "", "…"));
    try {
      const lista = await pedir("buscar_ciudad", { texto: q });
      if (!lista.length) { caja.replaceChildren(nodo("p", "", t("No se encontraron ciudades."))); return; }
      caja.replaceChildren(...lista.map((x) => {
        const b = nodo("button", "", `${x.detalle} (${x.lat}, ${x.lon})`);
        b.onclick = () => {
          c.pad.ciudad = x.ciudad;
          c.pad.lat = x.lat;
          c.pad.lon = x.lon;
          $("#pad-ciudad").value = x.ciudad;
          $("#pad-lat").value = x.lat;
          $("#pad-lon").value = x.lon;
          caja.hidden = true;
          cambio();
        };
        return b;
      }));
    } catch (e) {
      caja.replaceChildren(nodo("p", "", String(e)));
    }
  };
  $("#btn-buscar-ciudad").onclick = buscarCiudad;
  $("#buscar-ciudad").onkeydown = (e) => { if (e.key === "Enter") buscarCiudad(); };
  $("#probar-aviso").onclick = async () => {
    const ok = await pedir("probar_aviso", { texto: "Nebula Pad" });
    avisar(t(ok ? "Aviso enviado al Pad." : "El panel no está activo."), !ok);
  };
  $("#mostrar-pad").onclick = async () => {
    const ok = await pedir("ir_pagina", { pagina });
    avisar(t(ok ? "Pantalla cambiada en el Pad." : "El panel no está activo."), !ok);
  };

  $("#antes").onclick = () => pasar(-1);
  $("#despues").onclick = $(".pad").onclick = () => pasar(1);
  $("#deshacer").onclick = () => { c = copia(guardada); mostrarTodo(); };
  $("#fabrica").onclick = () => { c = { ...copia(info.defecto), idioma: c.idioma }; mostrarTodo(); };
  $("#aplicar").onclick = async () => {
    $("#aplicar").disabled = true;
    try {
      guardada = await pedir("guardar", { config: c });
      c = copia(guardada);
      await mostrarTodo();
      const e = await invoke("estado");
      avisar(t(e.conectado ? "Listo, ya está en el Pad." : "Guardado. El Pad lo toma cuando se conecte."));
    } catch (e) {
      cambio();
      avisar(t("No se pudo guardar. {}", e), true);
    }
  };
  $("#encender").onclick = async () => {
    try { await invoke("encender"); } catch (e) { avisar(t("No se pudo encender. {}", e), true); }
    verEstado();
  };
  for (const b of $$("[data-ir]")) b.onclick = () => ir(b.dataset.ir);
  addEventListener("contextmenu", (e) => { if (!e.target.closest("input")) e.preventDefault(); });
  await mostrarTodo();
  ir("apariencia");
  setInterval(verEstado, 5000);
}

empezar().catch((e) => avisar(t("No pude abrir la configuración. {}", e), true));
