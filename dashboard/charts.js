// KPI charts for the fleet manager dashboard (Step 5). Plain canvas, no libraries.
// Reads /api/history every 2 s: one point per 10 s of simulated time.
//
// Colours: robot types use the same blue / aqua / orange as the rest of the
// dashboard; the four staging areas use four more hues. Both sets were checked
// to stay tellable-apart for colour-blind viewers on the dark background.
(() => {  // wrapped so nothing here clashes with names in the main dashboard script
const ROLE_SERIES = [["putaway", "AP bots", "#338ced"], ["picker", "L bots", "#00a888"], ["wrap", "H bots", "#e76624"]];
const AREA_SERIES = [["inbound", "Inbound locations", "#d28e05"], ["buffer", "Buffer", "#e24d8b"],
                     ["prewrap", "Pre-wrap STP", "#0aac23"], ["postwrap", "Post-wrap STP", "#9887ef"]];
const CHARTS = [
  { title: "Orders picked per hour", unit: "/h", series: [["orders_h", "Orders per hour", "#338ced"]], get: (p, k) => p[k] },
  { title: "Robot utilization by type", unit: "%", max: 100, series: ROLE_SERIES, get: (p, k) => p.util[k] },
  { title: "Average battery by type", unit: "%", max: 100, series: ROLE_SERIES, get: (p, k) => p.battery[k] },
  { title: "Wrapper throughput, pallets per hour", unit: "/h", series: [["wrapped_h", "Pallets wrapped per hour", "#e76624"]], get: (p, k) => p[k] },
  { title: "Staging areas, % full", unit: "%", max: 100, series: AREA_SERIES, get: (p, k) => p.occupancy[k] },
];

let history = [], tableView = false;
const chartsEl = document.getElementById("charts");
const fmtT = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const fmtV = (c, v) => v == null ? "–" : v + c.unit;
const el = (tag, cls, text) => {  // text goes in as textContent, never as HTML
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

for (const c of CHARTS) {
  c.box = el("div", "chart");
  c.box.append(el("h3", null, c.title));
  c.nowEl = el("div", "now");
  c.box.append(c.nowEl);
  if (c.series.length > 1) {  // legend for 2+ series (they are also labelled at the line ends)
    const lg = el("div", "legend");
    for (const [, name, color] of c.series) {
      const s = el("span"), i = el("i");
      i.style.background = color;
      s.append(i, name);
      lg.append(s);
    }
    c.box.append(lg);
  }
  c.canvas = el("canvas");
  c.canvas.setAttribute("role", "img");
  c.canvas.setAttribute("aria-label", c.title);
  c.tbl = el("div", "tbl");
  c.tbl.hidden = true;
  c.tip = el("div", "tip");
  c.box.append(c.canvas, c.tbl, c.tip);
  chartsEl.append(c.box);
  c.canvas.addEventListener("pointermove", e => hover(c, e));
  c.canvas.addEventListener("pointerleave", () => { c.hoverI = null; c.tip.style.display = "none"; draw(c); });
}

function niceMax(v) {
  const p = 10 ** Math.floor(Math.log10(v));
  return Math.ceil(v * 1.1 / p) * p;
}

function geom(c) {
  const w = c.canvas.clientWidth, h = c.canvas.clientHeight;
  const vals = history.flatMap(p => c.series.map(([k]) => c.get(p, k))).filter(v => v != null);
  const top = c.max ?? niceMax(Math.max(10, ...vals));
  const L = 40, R = c.series.length > 1 ? 104 : 10, T = 8, B = 18;
  const t0 = history.length ? history[0].t : 0;
  const t1 = history.length ? Math.max(history.at(-1).t, t0 + 60) : 60;
  return { w, h, top, L, R, T, B, t0, t1,
           x: t => L + (t - t0) / (t1 - t0) * (w - L - R),
           y: v => T + (1 - v / top) * (h - T - B) };
}

function draw(c) {
  const dpr = devicePixelRatio || 1, cv = c.canvas;
  cv.width = cv.clientWidth * dpr;
  cv.height = cv.clientHeight * dpr;
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const g = geom(c);
  ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";

  // quiet grid and axis labels
  ctx.textBaseline = "middle";
  for (let i = 0; i <= 4; i++) {
    const v = g.top * i / 4, y = Math.round(g.y(v)) + .5;
    ctx.strokeStyle = i ? "#2a344288" : "#3a4655";
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(g.L, y); ctx.lineTo(g.w - g.R, y); ctx.stroke();
    ctx.fillStyle = "#8b98a8"; ctx.textAlign = "right";
    ctx.fillText(Math.round(v) + (c.unit === "%" ? "%" : ""), g.L - 6, y);
  }
  ctx.textAlign = "center"; ctx.textBaseline = "top";
  const span = g.t1 - g.t0;
  const stepS = [60, 120, 300, 600, 1200, 1800].find(s => span / s <= 6) || 3600;
  for (let t = Math.ceil(g.t0 / stepS) * stepS; t <= g.t1; t += stepS) ctx.fillText(fmtT(t), g.x(t), g.h - g.B + 4);
  if (!history.length) {
    ctx.textAlign = "left"; ctx.fillText("collecting data…", g.L + 8, g.T + 8);
    return;
  }

  // the lines: 2px, round joins; a gap where there is no value yet
  const ends = [];
  for (const [k, name, color] of c.series) {
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = ctx.lineCap = "round";
    ctx.beginPath();
    let on = false, last = null;
    for (const p of history) {
      const v = c.get(p, k);
      if (v == null) { on = false; continue; }
      const X = g.x(p.t), Y = g.y(v);
      on ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y);
      on = true; last = [X, Y];
    }
    ctx.stroke();
    if (last) ends.push({ name, y: last[1] });
  }

  // name each line at its end, nudged apart so labels never overlap
  if (c.series.length > 1 && ends.length) {
    ends.sort((a, b) => a.y - b.y);
    ends[0].ly = ends[0].y;
    for (let i = 1; i < ends.length; i++) ends[i].ly = Math.max(ends[i].y, ends[i - 1].ly + 13);
    const over = ends.at(-1).ly - (g.h - g.B);
    if (over > 0) ends.forEach(e => e.ly -= over);
    ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillStyle = "#c9d4e0";
    for (const e of ends) ctx.fillText(e.name, g.w - g.R + 8, e.ly);
  }

  // crosshair at the hovered time, with a dot on each line
  if (c.hoverI != null && history[c.hoverI]) {
    const p = history[c.hoverI], X = Math.round(g.x(p.t)) + .5;
    ctx.strokeStyle = "#8b98a8"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(X, g.T); ctx.lineTo(X, g.h - g.B); ctx.stroke();
    for (const [k, , color] of c.series) {
      const v = c.get(p, k);
      if (v == null) continue;
      ctx.fillStyle = color; ctx.strokeStyle = "#1c2530"; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(X, g.y(v), 4.5, 0, 7); ctx.fill(); ctx.stroke();
    }
  }
}

function hover(c, e) {
  if (!history.length) return;
  const g = geom(c), mx = e.clientX - c.canvas.getBoundingClientRect().left;
  let best = 0;
  history.forEach((p, i) => { if (Math.abs(g.x(p.t) - mx) < Math.abs(g.x(history[best].t) - mx)) best = i; });
  c.hoverI = best;
  draw(c);
  const p = history[best];
  c.tip.replaceChildren(el("div", "tt", "t = " + fmtT(p.t)));
  for (const [k, name, color] of c.series) {  // every series at this time: value first, then name
    const row = el("div", "row"), i = el("i");
    i.style.background = color;
    row.append(i, el("b", null, fmtV(c, c.get(p, k))), el("span", null, name));
    c.tip.append(row);
  }
  c.tip.style.display = "block";
  const X = g.x(p.t) + c.canvas.offsetLeft;
  const flip = X + 14 + c.tip.offsetWidth > c.box.clientWidth;
  c.tip.style.left = (flip ? X - c.tip.offsetWidth - 14 : X + 14) + "px";
  c.tip.style.top = (c.canvas.offsetTop + 6) + "px";
}

function table(c) {  // the same numbers as a table: one row per minute, newest first
  const rows = history.filter((p, i) => (history.length - 1 - i) % 6 === 0).slice(-30).reverse();
  const t = el("table"), thead = el("thead"), head = el("tr"), body = el("tbody");
  head.append(el("th", null, "Time"), ...c.series.map(([, name]) => el("th", null, name)));
  thead.append(head);
  for (const p of rows) {
    const tr = el("tr");
    tr.append(el("td", null, fmtT(p.t)), ...c.series.map(([k]) => el("td", null, fmtV(c, c.get(p, k)))));
    body.append(tr);
  }
  t.append(thead, body);
  c.tbl.replaceChildren(t);
}

function renderCharts() {
  const p = history.at(-1);
  for (const c of CHARTS) {
    c.nowEl.textContent = p ? "Now: " + c.series.map(([k, name]) =>
      (c.series.length > 1 ? name + " " : "") + fmtV(c, c.get(p, k))).join(" · ") : "";
    c.canvas.hidden = tableView;
    c.tbl.hidden = !tableView;
    tableView ? table(c) : draw(c);
  }
}

document.getElementById("tableBtn").onclick = e => {
  tableView = !tableView;
  e.target.textContent = tableView ? "Show as charts" : "Show as table";
  e.target.setAttribute("aria-pressed", String(tableView));
  renderCharts();
};

async function pollHistory() {
  try {
    history = await (await fetch("/api/history")).json();
    renderCharts();
  } catch { /* server not running: the main script shows that */ }
}
pollHistory();
setInterval(pollHistory, 2000);
addEventListener("resize", renderCharts);
})();
