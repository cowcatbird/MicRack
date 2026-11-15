"use strict";

/* ---------- small helpers ---------- */
const $ = (s, r = document) => r.querySelector(s);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const NS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, ...kids) {
  const n = tag.startsWith("svg:") ? document.createElementNS(NS, tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null) n.append(k);
  return n;
}

const minus = (s) => s.replace(/^-/, "−");
function fmt(p, v) {
  switch (p.unit) {
    case "Hz": return v >= 1000 ? `${(v / 1000).toFixed(v >= 10000 ? 1 : 2)} kHz` : `${Math.round(v)} Hz`;
    case "dB": return minus(`${v > 0.05 && p.lo < 0 ? "+" : ""}${v.toFixed(1)} dB`);
    case "ms": return v < 10 ? `${v.toFixed(1)} ms` : `${Math.round(v)} ms`;
    case ":1": return `${v.toFixed(1)} : 1`;
    case "%": return `${Math.round(v)}%`;
    case "st": return minus(`${v > 0.05 ? "+" : ""}${v.toFixed(1)} st`);
    default: return v.toFixed(2);
  }
}
const toNorm = (p, v) => p.log ? Math.log(v / p.lo) / Math.log(p.hi / p.lo) : (v - p.lo) / (p.hi - p.lo);
function fromNorm(p, n) {
  n = clamp(n, 0, 1);
  let v = p.log ? p.lo * Math.pow(p.hi / p.lo, n) : p.lo + n * (p.hi - p.lo);
  if (p.step) v = Math.round(v / p.step) * p.step;
  return clamp(+v.toFixed(4), p.lo, p.hi);
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}

/* ---------- state ---------- */
let api;
let S;                       // last state from Python
const views = new Map();     // fx id -> {li, update(meters)}
const collapsed = new Set();
const eqSelected = new Map();
let rackDirty = false;
const markDirty = () => { rackDirty = true; };

/* Coalesce parameter changes to at most one bridge call per frame per knob. */
const pending = new Map();
let flushing = false;
function sendParam(id, key, value) {
  pending.set(id + "\0" + key, [id, key, value]);
  markDirty();
  if (!flushing) { flushing = true; requestAnimationFrame(flush); }
}
async function flush() {
  const items = [...pending.values()];
  pending.clear();
  flushing = false;
  for (const [id, key, value] of items) {
    const display = await api.set_param(id, key, value);
    if (display) views.get(id)?.display?.(display);
  }
}

/* ---------- knob ---------- */
const A0 = 135, A1 = 405, R = 22, C = 28;
const pt = (a) => [C + R * Math.cos(a * Math.PI / 180), C + R * Math.sin(a * Math.PI / 180)];
function arc(a, b) {
  if (b < a) [a, b] = [b, a];
  if (b - a < 0.5) return "";
  const [x0, y0] = pt(a), [x1, y1] = pt(b);
  return `M${x0} ${y0}A${R} ${R} 0 ${b - a > 180 ? 1 : 0} 1 ${x1} ${y1}`;
}

function knob(p, value, onChange) {
  let v = value;
  const out = el("output");
  const val = el("svg:path", { class: "val", fill: "none", "stroke-width": 4, "stroke-linecap": "round" });
  const tick = el("svg:line", { class: "tick", x1: C, y1: C - 8, x2: C, y2: C - 15, "stroke-width": 2.4, "stroke-linecap": "round" });
  const svg = el("svg:svg", { viewBox: "0 0 56 56" },
    el("svg:path", { class: "track", d: arc(A0, A1), fill: "none", "stroke-width": 4, "stroke-linecap": "round" }),
    val,
    el("svg:circle", { class: "cap", cx: C, cy: C, r: 16 }),
    tick);
  const id = "k" + Math.random().toString(36).slice(2, 8);
  const wrap = el("div", { class: "knob", tabindex: 0, role: "slider", "aria-labelledby": id },
    svg, el("label", { id, text: p.label }), out);
  const zero = p.lo < 0 && p.hi > 0 ? toNorm(p, 0) : 0;

  const draw = () => {
    const n = clamp(toNorm(p, v), 0, 1);
    const a = A0 + n * (A1 - A0);
    val.setAttribute("d", arc(A0 + zero * (A1 - A0), a));
    tick.setAttribute("transform", `rotate(${a + 90} ${C} ${C})`);
    out.textContent = fmt(p, v);
    wrap.setAttribute("aria-valuetext", out.textContent);
  };
  const set = (nv) => {
    nv = clamp(nv, p.lo, p.hi);
    if (nv === v) return;
    v = nv; draw(); onChange(v);
  };

  let startY = 0, startN = 0;
  svg.addEventListener("pointerdown", (e) => {
    svg.setPointerCapture(e.pointerId);
    startY = e.clientY; startN = toNorm(p, v);
    wrap.focus();
  });
  svg.addEventListener("pointermove", (e) => {
    if (!svg.hasPointerCapture(e.pointerId)) return;
    set(fromNorm(p, startN + (startY - e.clientY) * (e.shiftKey ? 0.0015 : 0.006)));
  });
  wrap.addEventListener("wheel", (e) => {
    if (document.activeElement !== wrap) return;   // don't hijack page scrolling
    e.preventDefault();
    set(fromNorm(p, toNorm(p, v) - Math.sign(e.deltaY) * (e.shiftKey ? 0.005 : 0.025)));
  }, { passive: false });
  wrap.addEventListener("dblclick", () => set(p.default));
  wrap.addEventListener("keydown", (e) => {
    const d = { ArrowUp: 0.01, ArrowRight: 0.01, ArrowDown: -0.01, ArrowLeft: -0.01, PageUp: 0.1, PageDown: -0.1 }[e.key];
    if (d) { e.preventDefault(); set(fromNorm(p, toNorm(p, v) + d)); }
    if (e.key === "Home") set(p.lo);
    if (e.key === "End") set(p.hi);
  });
  wrap.setValue = (nv) => { v = nv; draw(); };
  wrap.title = "Drag up or down (Shift for fine control). Click, then scroll or use arrow keys. Double-click to reset.";
  draw();
  return wrap;
}

/* ---------- meters ---------- */
function setMeter(m, db, lo = -60, hi = 0) {
  const frac = clamp((db - lo) / (hi - lo), 0, 1);
  const i = m.firstElementChild;
  i.style.setProperty("--w", `${m.clientWidth - 4}px`);
  i.style.width = `calc(${frac * 100}% - ${frac * 4}px)`;
}

/* ---------- sidebar ---------- */
function fillSelect(sel, groups, current, noneLabel) {
  sel.replaceChildren();
  if (noneLabel) sel.append(el("option", { value: "", text: noneLabel }));
  for (const [label, names] of groups) {
    if (!names.length) continue;
    const g = el("optgroup", { label });
    for (const n of names) g.append(el("option", { value: n, text: n }));
    sel.append(g);
  }
  sel.value = current || "";
}

const ioGain = { label: "Gain", lo: -24, hi: 24, default: 0, unit: "dB", step: 0.5 };
function renderSidebar() {
  const d = S.devices;
  fillSelect($("#input-select"), [["Microphones", d.inputs.map((x) => x.name)]], S.input);
  const virt = d.outputs.filter((x) => x.virtual).map((x) => x.name);
  const real = d.outputs.filter((x) => !x.virtual).map((x) => x.name);
  fillSelect($("#output-select"), [["Virtual microphones", virt], ["Speakers and headphones", real]], S.output, "Nothing (off)");
  fillSelect($("#monitor-select"), [["Speakers and headphones", real], ["Virtual microphones", virt]], S.monitor_device);
  $("#monitor-toggle").checked = S.monitor;
  $("#mute-btn").setAttribute("aria-pressed", S.muted);
  $("#mute-btn").textContent = S.muted ? "Muted" : "Mute";

  const hint = $("#cable-hint");
  hint.className = "hint";
  if (!virt.length) {
    hint.className = "hint warn";
    hint.replaceChildren(
      S.cable_pending
        ? "Virtual mic setup isn't finished yet. MicRack will connect the cable as soon as Windows has it."
        : "Other apps can't hear your effects until you add a virtual microphone.",
      el("br"),
      el("button", { class: "pill cable-cta", style: "margin-top: 8px", onclick: () => openSetup(),
        text: S.cable_pending ? "Continue setup" : "Set up virtual mic" }));
  } else if (S.output && virt.includes(S.output)) {
    const other = S.output.replace(/Input/i, "Output");
    hint.textContent = `In Discord, Zoom or OBS, choose “${other}” as your microphone.`;
  } else {
    hint.textContent = "Pick a virtual microphone to use your effects in other apps.";
  }

  $("#in-gain").replaceChildren(knob(ioGain, S.input_gain, (v) => { api.set_gain("input", v); }));
  $("#out-gain").replaceChildren(knob(ioGain, S.output_gain, (v) => { api.set_gain("output", v); }));
  $("#term-in").textContent = S.input || "No microphone";
  $("#term-out").textContent = S.output ? `Out to ${S.output}` : "Output is off";
  renderRacks();
  showError(S.error);
}

function renderRacks() {
  const ul = $("#rack-list");
  ul.replaceChildren();
  const all = [...S.racks.builtin.map((n) => [n, false]), ...S.racks.user.map((n) => [n, true])];
  for (const [name, user] of all) {
    const li = el("li", {},
      el("button", { class: `rack-btn${user ? " user" : ""}${name === S.rack_name ? " current" : ""}`, text: name,
        onclick: () => loadRack(name) }));
    if (user) li.append(el("button", { class: "rack-del", "aria-label": `Delete ${name}`, text: "×",
      onclick: async () => {
        if (!confirm(`Delete the rack “${name}”?`)) return;
        S = await api.delete_rack(name); renderRacks(); toast(`Deleted “${name}”`);
      } }));
    ul.append(li);
  }
}

async function loadRack(name) {
  if (rackDirty && !confirm(`Load “${name}”? Changes you haven't saved as a rack will be replaced.`)) return;
  S = await api.load_rack(name);
  rackDirty = false;
  renderAll();
  toast(`Loaded “${name}”`);
}

function showError(msg) {
  const b = $("#banner");
  b.hidden = !msg;
  b.textContent = msg ? `Audio is stopped: ${msg}` : "";
}

/* ---------- chain ---------- */
function renderAll() {
  renderSidebar();
  renderChain();
}

function renderChain() {
  views.clear();
  $("#chain").replaceChildren(...S.chain.map(renderFx));
}

function renderFx(fx) {
  const li = el("li", { class: "fx", "data-id": fx.id, style: `--c: var(--c-${fx.kind})` });
  li.classList.toggle("off", !fx.enabled);
  li.classList.toggle("collapsed", collapsed.has(fx.id));
  const view = { li, update() {} };
  views.set(fx.id, view);

  const power = el("button", { class: "power", "aria-pressed": fx.enabled, "aria-label": `Turn ${fx.name} on or off`,
    title: "On / off",
    onclick: () => {
      fx.enabled = !fx.enabled;
      li.classList.toggle("off", !fx.enabled);
      power.setAttribute("aria-pressed", fx.enabled);
      api.set_enabled(fx.id, fx.enabled);
      markDirty();
    } });

  const head = el("div", { class: "fx-head" },
    el("button", { class: "grip", "aria-label": "Drag to reorder", title: "Drag to reorder",
      onpointerdown: () => { li.draggable = true; } }),
    power,
    el("div", { class: "fx-title", title: "Click to fold", onclick: () => {
      li.classList.toggle("collapsed");
      collapsed[li.classList.contains("collapsed") ? "add" : "delete"](fx.id);
    } }, el("strong", { text: fx.name }), el("span", { text: fx.blurb })));

  if (fx.presets.length) {
    const sel = el("select", { "aria-label": `${fx.name} preset` },
      el("option", { value: "", text: "Custom", disabled: true }),
      fx.presets.map((n) => el("option", { value: n, text: n })));
    sel.value = fx.preset || "";
    sel.addEventListener("change", async () => {
      const d = await api.apply_preset(fx.id, sel.value);
      Object.assign(fx, d);
      markDirty();
      const fresh = renderFx(fx);
      li.replaceWith(fresh);
    });
    view.preset = sel;
    head.append(sel);
  }
  head.append(el("button", { class: "icon-btn", "aria-label": "More", text: "⋯", onclick: (e) => openMenu(e, fx, li) }));
  li.append(head);

  const body = el("div", { class: "fx-body" });
  if (fx.kind === "eq") buildEq(fx, body, view);
  else if (fx.kind === "vst") buildVst(fx, body, view);
  else buildKnobs(fx, body, view);
  li.append(body);
  view.err = el("div", { class: "fx-error", hidden: true });
  li.append(view.err);

  setupDrag(li, fx);
  return li;
}

function changed(fx, view) {
  return (key) => (v) => {
    fx.values[key] = v;
    fx.preset = null;
    if (view.preset) view.preset.value = "";
    sendParam(fx.id, key, v);
  };
}

function buildKnobs(fx, body, view) {
  const on = changed(fx, view);
  const knobs = {};
  for (const p of fx.params) {
    knobs[p.key] = knob(p, fx.values[p.key], (v) => { on(p.key)(v); view.onParam?.(p.key, v); });
    body.append(knobs[p.key]);
  }
  const ro = el("div", { class: "readout" });
  const line = (label) => {
    const s = el("strong", { text: "–" }), l = el("span", { text: label });
    ro.append(el("p", {}, l, s));
    return [l, s];
  };
  const bar = (cls = "") => {
    const m = el("div", { class: `meter ${cls}` }, el("i"), el("b"));
    ro.append(m);
    return m;
  };

  if (["compressor", "deesser", "limiter"].includes(fx.kind)) {
    const [, txt] = line("Reducing");
    const m = bar("gr");
    view.update = (mt) => {
      const gr = Math.min(0, mt.gr ?? 0);
      txt.textContent = minus(`${gr.toFixed(1)} dB`);
      setMeter(m, -gr, 0, 24);
    };
    body.append(ro);
  } else if (fx.kind === "gate") {
    const [lamp, txt] = line("Closed");
    lamp.className = "lamp";
    const m = bar();
    const mark = () => { m.lastElementChild.style.left = `${clamp((fx.values.threshold + 80) / 80, 0, 1) * 100}%`; };
    view.onParam = (k) => { if (k === "threshold") mark(); };
    mark();
    view.update = (mt) => {
      lamp.textContent = mt.open ? "Open" : "Closed";
      lamp.classList.toggle("on", !!mt.open);
      txt.textContent = mt.level != null ? minus(`${Math.max(-99, mt.level).toFixed(0)} dB`) : "–";
      setMeter(m, mt.level ?? -120, -80, 0);
    };
    body.append(ro);
  } else if (fx.kind === "denoise") {
    const [, vtxt] = line("Voice detected");
    const m = bar();
    const [, rtxt] = line("Removing");
    view.update = (mt) => {
      const p = mt.voice ?? 0;
      vtxt.textContent = `${Math.round(p * 100)}%`;
      setMeter(m, p, 0, 1);
      rtxt.textContent = minus(`${Math.min(0, mt.gr ?? 0).toFixed(1)} dB`);
    };
    body.append(ro);
  } else if (fx.kind === "pitch") {
    body.append(el("p", { class: "note", text: "Adds about 43 ms of delay while pitch or formant is not zero. Formant at 0 keeps your natural tone." }));
  }
}

/* ---------- EQ ---------- */
const BAND_NAMES = ["Low cut", "Lows", "Low mids", "Mids", "Presence", "Air"];
const SR = 48000;
function biquad(kind, f, g, q) {
  const w = 2 * Math.PI * Math.min(f, SR * 0.49) / SR, cw = Math.cos(w), sw = Math.sin(w);
  const al = sw / (2 * q), a = Math.pow(10, g / 40);
  let b, d;
  if (kind === "lowcut") { b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]; d = [1 + al, -2 * cw, 1 - al]; }
  else if (kind === "bell") { b = [1 + al * a, -2 * cw, 1 - al * a]; d = [1 + al / a, -2 * cw, 1 - al / a]; }
  else {
    const sa = 2 * Math.sqrt(a) * al, s = kind === "lowshelf" ? -1 : 1;
    b = [a * ((a + 1) + s * (a - 1) * cw + sa), -2 * s * a * ((a - 1) + s * (a + 1) * cw), a * ((a + 1) + s * (a - 1) * cw - sa)];
    d = [(a + 1) - s * (a - 1) * cw + sa, 2 * s * ((a - 1) - s * (a + 1) * cw), (a + 1) - s * (a - 1) * cw - sa];
  }
  return [b[0] / d[0], b[1] / d[0], b[2] / d[0], d[1] / d[0], d[2] / d[0]];
}
function magDb(c, f) {
  const w = 2 * Math.PI * f / SR, c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  const nr = c[0] + c[1] * c1 + c[2] * c2, ni = -(c[1] * s1 + c[2] * s2);
  const dr = 1 + c[3] * c1 + c[4] * c2, di = -(c[3] * s1 + c[4] * s2);
  return 10 * Math.log10((nr * nr + ni * ni) / (dr * dr + di * di));
}

function buildEq(fx, body, view) {
  const v = fx.values, kinds = fx.bands;
  const P = Object.fromEntries(fx.params.map((p) => [p.key, p]));
  const on = changed(fx, view);
  if (!eqSelected.has(fx.id)) eqSelected.set(fx.id, 4);
  const canvas = el("canvas");
  const screen = el("div", { class: "eq-screen" }, canvas);
  const chips = el("div", { class: "eq-bands" });
  const controls = el("div", { class: "eq-controls" });
  body.append(screen, chips, controls);

  const F0 = 20, F1 = 20000, G = 18;
  const geo = () => ({ w: canvas.clientWidth, h: canvas.clientHeight });
  const xOf = (f, w) => Math.log(f / F0) / Math.log(F1 / F0) * w;
  const fOf = (x, w) => F0 * Math.pow(F1 / F0, clamp(x / w, 0, 1));
  const yOf = (g, h) => h / 2 - g / G * (h / 2 - 14);
  const gOf = (y, h) => (h / 2 - y) / (h / 2 - 14) * G;
  const coefs = () => kinds.map((k, i) => {
    const n = i + 1;
    if (!v[`b${n}_on`]) return null;
    return biquad(k, v[`b${n}_freq`], v[`b${n}_gain`], v[`b${n}_q`]);
  });
  const total = (cs, f) => cs.reduce((s, c) => s + (c ? magDb(c, f) : 0), v.output);
  const nodeY = (i, h, cs) => kinds[i] === "lowcut" ? yOf(clamp(total(cs, v[`b${i + 1}_freq`]), -G, G), h) : yOf(v[`b${i + 1}_gain`], h);

  function draw() {
    const { w, h } = geo();
    if (!w) return;
    const dpr = devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
    const g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const css = getComputedStyle(view.li);
    const color = css.getPropertyValue("--c-eq").trim();
    g.font = `11px ${getComputedStyle(document.body).fontFamily}`;
    g.lineWidth = 1;
    for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
      const x = Math.round(xOf(f, w)) + 0.5;
      g.strokeStyle = "#2C343C"; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke();
      g.fillStyle = "#6F7A85";
      g.fillText(f >= 1000 ? `${f / 1000}k` : `${f}`, x + 4, h - 7);
    }
    for (const db of [-12, -6, 0, 6, 12]) {
      const y = Math.round(yOf(db, h)) + 0.5;
      g.strokeStyle = db === 0 ? "#46515C" : "#2C343C";
      g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke();
      g.fillStyle = "#6F7A85";
      if (db) g.fillText(`${db > 0 ? "+" : "−"}${Math.abs(db)}`, 6, y - 4);
    }
    const cs = coefs();
    g.beginPath();
    for (let x = 0; x <= w; x += 2) {
      const y = yOf(clamp(total(cs, fOf(x, w)), -G - 2, G + 2), h);
      x ? g.lineTo(x, y) : g.moveTo(x, y);
    }
    g.strokeStyle = color; g.lineWidth = 2.2; g.stroke();
    g.lineTo(w, yOf(0, h)); g.lineTo(0, yOf(0, h)); g.closePath();
    g.fillStyle = color + "33"; g.fill();

    const sel = eqSelected.get(fx.id);
    kinds.forEach((_, i) => {
      const n = i + 1, x = xOf(v[`b${n}_freq`], w), y = nodeY(i, h, cs);
      g.beginPath(); g.arc(x, y, n === sel ? 9 : 7.5, 0, Math.PI * 2);
      g.fillStyle = v[`b${n}_on`] ? color : "#3A444E"; g.fill();
      if (n === sel) { g.lineWidth = 2; g.strokeStyle = "#fff"; g.stroke(); }
      g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle";
      g.font = `600 10px ${getComputedStyle(document.body).fontFamily}`;
      g.fillText(n, x, y + 0.5);
      g.textAlign = "start"; g.textBaseline = "alphabetic";
      g.font = `11px ${getComputedStyle(document.body).fontFamily}`;
    });
  }

  let knobs = {};
  function select(n) {
    eqSelected.set(fx.id, n);
    chips.replaceChildren(...kinds.map((_, i) => el("button", {
      class: `band-chip${v[`b${i + 1}_on`] ? " on" : ""}${i + 1 === n ? " sel" : ""}`,
      onclick: () => select(i + 1),
    }, el("span", { class: "n", text: i + 1 }), BAND_NAMES[i])));
    const sw = el("input", { type: "checkbox" });
    sw.checked = v[`b${n}_on`];
    sw.addEventListener("change", () => { on(`b${n}_on`)(sw.checked); select(n); });
    const keys = kinds[n - 1] === "lowcut" ? ["freq", "q"] : ["freq", "gain", "q"];
    knobs = {};
    for (const k of keys) {
      const key = `b${n}_${k}`;
      knobs[key] = knob(P[key], v[key], (val) => { on(key)(val); draw(); });
    }
    knobs.output = knob(P.output, v.output, (val) => { on("output")(val); draw(); });
    controls.replaceChildren(
      el("label", { class: "switch" }, sw, el("span", { class: "track" }), `${BAND_NAMES[n - 1]} on`),
      ...keys.map((k) => knobs[`b${n}_${k}`]), el("span", { class: "spacer" }), knobs.output);
    draw();
  }

  // Dragging nodes on the graph.
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    const { w, h } = geo(), r = canvas.getBoundingClientRect(), cs = coefs();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    let best = null, bd = 18;
    kinds.forEach((_, i) => {
      const d = Math.hypot(xOf(v[`b${i + 1}_freq`], w) - mx, nodeY(i, h, cs) - my);
      if (d < bd) { bd = d; best = i + 1; }
    });
    if (!best) return;
    drag = best;
    canvas.setPointerCapture(e.pointerId);
    if (!v[`b${best}_on`]) on(`b${best}_on`)(true);
    select(best);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const { w, h } = geo(), r = canvas.getBoundingClientRect(), n = drag;
    const f = +fOf(e.clientX - r.left, w).toFixed(1);
    v[`b${n}_freq`] = clamp(f, 20, 20000);
    on(`b${n}_freq`)(v[`b${n}_freq`]);
    knobs[`b${n}_freq`]?.setValue(v[`b${n}_freq`]);
    if (kinds[n - 1] !== "lowcut") {
      const gv = Math.round(clamp(gOf(e.clientY - r.top, h), -G, G) * 10) / 10;
      on(`b${n}_gain`)(gv);
      knobs[`b${n}_gain`]?.setValue(gv);
    }
    draw();
  });
  canvas.addEventListener("pointerup", () => { drag = null; });
  canvas.addEventListener("wheel", (e) => {
    const { w, h } = geo(), r = canvas.getBoundingClientRect(), n = eqSelected.get(fx.id);
    const near = Math.hypot(xOf(v[`b${n}_freq`], w) - (e.clientX - r.left), nodeY(n - 1, h, coefs()) - (e.clientY - r.top));
    if (near > 24) return;                         // only over the selected dot
    e.preventDefault();
    const key = `b${n}_q`;
    const q = clamp(+(v[key] * (e.deltaY < 0 ? 1.12 : 1 / 1.12)).toFixed(3), 0.3, 8);
    on(key)(q); knobs[key]?.setValue(q); draw();
  }, { passive: false });
  canvas.addEventListener("dblclick", () => {
    const n = eqSelected.get(fx.id);
    if (kinds[n - 1] === "lowcut") return;
    on(`b${n}_gain`)(0); knobs[`b${n}_gain`]?.setValue(0); draw();
  });
  screen.title = "Drag a dot to move a band. Scroll over the selected dot to change its width, double-click to flatten it.";

  new ResizeObserver(draw).observe(screen);
  select(eqSelected.get(fx.id));
}

/* ---------- VST ---------- */
function buildVst(fx, body, view) {
  const outs = {}, ranges = {};
  const grid = el("div", { class: "vst-params" });
  for (const p of fx.params) {
    const r = el("input", { type: "range", min: 0, max: 1, step: 0.001, "aria-label": p.label });
    r.value = fx.values[p.key];
    r.style.setProperty("--p", `${r.value * 100}%`);
    r.addEventListener("input", () => {
      r.style.setProperty("--p", `${r.value * 100}%`);
      sendParam(fx.id, p.key, +r.value);
    });
    outs[p.key] = el("output", { text: fx.display?.[p.key] ?? "" });
    ranges[p.key] = r;
    grid.append(el("div", { class: "vst-param" }, el("div", {}, el("span", { text: p.label, title: p.label }), outs[p.key]), r));
  }
  view.display = (d) => { for (const k in d) if (outs[k]) outs[k].textContent = d[k]; };
  view.sync = (s) => {
    view.display(s.display);
    for (const k in s.values) {
      const r = ranges[k];
      if (r && document.activeElement !== r) { r.value = s.values[k]; r.style.setProperty("--p", `${s.values[k] * 100}%`); }
    }
  };
  body.append(
    fx.params.length ? grid : el("p", { class: "hint", text: "This plugin has no controls MicRack can show. Open its window instead." }),
    el("div", { class: "vst-actions" },
      el("button", { class: "pill", text: "Open plugin window", onclick: () => { api.open_editor(fx.id); markDirty(); } }),
      el("span", { class: "hint", text: "Changes you make in its window apply live." })));
}

/* ---------- module menu & reordering ---------- */
function openMenu(e, fx, li) {
  e.stopPropagation();
  document.querySelector(".fx-menu")?.remove();
  const idx = S.chain.indexOf(fx);
  const menu = el("div", { class: "fx-menu", role: "menu" },
    el("button", { text: "Move up", disabled: idx === 0, onclick: () => moveFx(fx, idx - 1) }),
    el("button", { text: "Move down", disabled: idx === S.chain.length - 1, onclick: () => moveFx(fx, idx + 1) }),
    el("button", { class: "danger", text: "Remove", onclick: async () => {
      await api.remove_fx(fx.id);
      S.chain = S.chain.filter((f) => f !== fx);
      markDirty(); renderChain(); toast(`Removed ${fx.name}`);
    } }));
  li.append(menu);
  menu.querySelector("button:not([disabled])")?.focus();
  setTimeout(() => document.addEventListener("click", () => menu.remove(), { once: true }));
}

async function moveFx(fx, to) {
  to = clamp(to, 0, S.chain.length - 1);
  await api.move_fx(fx.id, to);
  S.chain.splice(S.chain.indexOf(fx), 1);
  S.chain.splice(to, 0, fx);
  markDirty();
  renderChain();
}

let dragId = null;
function setupDrag(li, fx) {
  li.addEventListener("dragstart", (e) => {
    dragId = fx.id;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", fx.id);
    li.classList.add("dragging");
  });
  li.addEventListener("dragend", () => {
    li.draggable = false;
    li.classList.remove("dragging");
    document.querySelectorAll(".drop-before,.drop-after").forEach((n) => n.classList.remove("drop-before", "drop-after"));
  });
  li.addEventListener("dragover", (e) => {
    if (!dragId || dragId === fx.id) return;
    e.preventDefault();
    const r = li.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
    li.classList.toggle("drop-after", after);
    li.classList.toggle("drop-before", !after);
  });
  li.addEventListener("dragleave", () => li.classList.remove("drop-before", "drop-after"));
  li.addEventListener("drop", (e) => {
    e.preventDefault();
    const from = S.chain.findIndex((f) => f.id === dragId);
    let to = S.chain.indexOf(fx) + (li.classList.contains("drop-after") ? 1 : 0);
    if (from < to) to -= 1;
    const moving = S.chain[from];
    dragId = null;
    if (moving && from !== to) moveFx(moving, to);
  });
}

/* ---------- add effect ---------- */
let vstCache = null;
function renderAddMenu() {
  $("#builtin-list").replaceChildren(...S.builtins.map((b) => el("li", {},
    el("button", { class: "add-item", style: `--c: var(--c-${b.kind})`, onclick: () => addFx(() => api.add_fx(b.kind)) },
      el("i"), el("strong", { text: b.name }), el("span", { text: b.blurb })))));
}
function renderVstList() {
  const q = $("#vst-filter").value.trim().toLowerCase();
  const list = (vstCache || []).filter((p) => p.name.toLowerCase().includes(q));
  $("#vst-list").replaceChildren(...(vstCache == null
    ? [el("li", { class: "empty", text: "Looking for plugins…" })]
    : list.length ? list.map((p) => el("li", {},
      el("button", { class: "add-item", style: "--c: var(--c-vst)", title: p.path, onclick: () => addFx(() => api.add_vst(p.path)) },
        el("i"), el("strong", { text: p.name }))))
      : [el("li", { class: "empty", text: q ? "No plugins match." : "No VST3 plugins found in the usual folders." })]));
}
async function toggleAddMenu(open) {
  const menu = $("#add-menu"), btn = $("#add-btn");
  open = open ?? menu.hidden;
  menu.hidden = !open;
  btn.setAttribute("aria-expanded", open);
  if (!open) return;
  renderAddMenu();
  renderVstList();
  menu.scrollIntoView({ block: "nearest", behavior: "smooth" });
  if (vstCache == null) { vstCache = await api.list_vst(); renderVstList(); }
}
async function addFx(call) {
  toast("Adding…");
  const d = await call();
  if (!d) return;
  if (d.error) { toast(d.error); return; }
  S.chain.push(d);
  markDirty();
  toggleAddMenu(false);
  const li = renderFx(d);
  $("#chain").append(li);
  li.scrollIntoView({ block: "center", behavior: "smooth" });
  toast(`Added ${d.name}`);
}

/* ---------- virtual mic setup ---------- */
const setup = { tries: 0, lastTry: 0, busy: false };

function openSetup() {
  $("#setup-steps").hidden = false;
  $("#setup-done").hidden = true;
  $("#step-download").classList.toggle("done", !!S.cable_pending);
  setWait(S.cable_pending && setup.tries >= 2 ? "restart" : "waiting");
  if (!$("#setup").open) $("#setup").showModal();
}

function setWait(mode) {
  const w = $("#setup-wait");
  w.className = `wait ${mode === "waiting" ? "" : mode}`;
  w.textContent = {
    waiting: "MicRack is watching for the cable and will connect it on its own.",
    found: "Found the cable. Connecting…",
    restart: "The driver is installed, but Windows needs a restart before apps can use it. Restart your PC and MicRack will finish setup when it opens.",
  }[mode];
}

function showSetupDone() {
  const mic = S.output.replace(/Input/i, "Output");
  $("#setup-done-text").textContent =
    `MicRack now sends your voice to “${S.output}”. In Discord, Zoom or OBS, choose “${mic}” as your microphone.`;
  $("#setup-steps").hidden = true;
  $("#setup-done").hidden = false;
  if (!$("#setup").open) $("#setup").showModal();
}

/* Polled every 2 s while setup is under way; the registry check doesn't touch audio. */
async function pollCable() {
  if (!S?.cable_pending || setup.busy) return;
  const { installed } = await api.cable_status();
  if (!installed) return;
  // Re-scanning restarts the audio streams, so don't do it more than every 10 s.
  if (setup.tries >= 2 || performance.now() - setup.lastTry < 10000) return;
  setup.busy = true;
  setup.tries += 1;
  setup.lastTry = performance.now();
  if ($("#setup").open) setWait("found");
  const fresh = await api.finish_cable_setup();
  setup.busy = false;
  if (fresh) {
    S = fresh;
    renderSidebar();
    showSetupDone();
    toast("Virtual microphone connected");
  } else if (setup.tries >= 2) {
    if ($("#setup").open) setWait("restart");
  } else if ($("#setup").open) {
    setWait("waiting");
  }
}

function wireSetup() {
  $("#setup-download").addEventListener("click", async () => {
    await api.start_cable_setup();
    S.cable_pending = true;
    $("#step-download").classList.add("done");
    renderSidebar();
  });
  $("#setup-close").addEventListener("click", () => $("#setup").close());
  $("#setup-finish").addEventListener("click", () => $("#setup").close());
  $("#setup-sound").addEventListener("click", () => api.open_sound_settings());
  $("#setup-cancel").addEventListener("click", async () => {
    await api.cancel_cable_setup();
    S.cable_pending = false;
    $("#setup").close();
    renderSidebar();
  });
  setInterval(pollCable, 2000);
}

/* ---------- live meters ---------- */
let lastSync = 0;
async function meterLoop() {
  try {
    const m = await api.get_meters();
    setMeter($("#in-meter"), m.in);
    setMeter($("#out-meter"), m.out);
    $("#cpu").textContent = `CPU ${Math.round(m.cpu * 100)}%`;
    $("#latency").textContent = `Delay about ${m.latency} ms`;
    showError(m.error);
    for (const [id, mt] of Object.entries(m.fx)) {
      const view = views.get(id);
      if (!view) continue;
      view.li.style.setProperty("--lvl", clamp((mt.level + 60) / 60, 0, 1).toFixed(2));
      view.update(mt);
      view.err.hidden = !mt.error;
      if (mt.error) view.err.textContent = `This effect stopped: ${mt.error}`;
    }
    if (performance.now() - lastSync > 1000) {
      lastSync = performance.now();
      for (const fx of S.chain) {
        if (fx.kind !== "vst") continue;
        const s = await api.get_display(fx.id);
        if (s) views.get(fx.id)?.sync?.(s);
      }
    }
  } catch (err) { /* window closing */ }
  setTimeout(() => requestAnimationFrame(meterLoop), 33);
}

/* ---------- wiring ---------- */
function wire() {
  $("#input-select").addEventListener("change", async (e) => {
    S.input = e.target.value;
    S.error = await api.set_device("input", S.input);
    renderSidebar();
  });
  $("#output-select").addEventListener("change", async (e) => {
    S.output = e.target.value || null;
    S.error = await api.set_device("output", S.output);
    renderSidebar();
  });
  $("#monitor-select").addEventListener("change", async (e) => {
    S.monitor_device = e.target.value;
    S.error = await api.set_device("monitor", S.monitor_device);
    showError(S.error);
  });
  $("#monitor-toggle").addEventListener("change", async (e) => {
    S.monitor = e.target.checked;
    S.error = await api.set_monitor(S.monitor);
    showError(S.error);
  });
  $("#mute-btn").addEventListener("click", () => {
    S.muted = !S.muted;
    api.set_muted(S.muted);
    renderSidebar();
  });
  $("#save-rack").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("#rack-name").value.trim();
    const r = await api.save_rack(name);
    if (r.error) { toast(r.error); return; }
    S = r; rackDirty = false; $("#rack-name").value = "";
    renderRacks(); toast(`Saved “${name}”`);
  });
  $("#rescan").addEventListener("click", async () => {
    toast("Rescanning devices…");
    S = await api.rescan_devices();
    renderSidebar();
  });
  $("#add-btn").addEventListener("click", () => toggleAddMenu());
  $("#vst-filter").addEventListener("input", renderVstList);
  $("#browse-vst").addEventListener("click", () => addFx(() => api.browse_vst()));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") toggleAddMenu(false); });
}

async function boot() {
  api = window.pywebview.api;
  S = await api.get_state();
  wire();
  wireSetup();
  renderAll();
  if (S.cable_just_connected) { api.ack_cable_connected(); showSetupDone(); }
  meterLoop();
}

if (window.pywebview?.api) boot();
else window.addEventListener("pywebviewready", boot, { once: true });
