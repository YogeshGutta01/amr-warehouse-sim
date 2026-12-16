// LM & AP point map editor (Step 9). Uses the editor's globals: grid, cell, cv, draw, changed, post, $.
// LM points (landmarks) are where robots drive through; AP points (action points) are where they
// do something; paths join them, one-way or two-way, straight or curved.
(function () {
  const ACTIONS = ["pick", "inbound", "buffer", "pre-wrap", "wrapper in", "wrapper out", "post-wrap", "charge",
    "park", "palomat", "empty pallets", "pick station", "drop", "wait"];
  const ACTION_COLOR = { pick: "#b08a5c", inbound: "#3478f6", buffer: "#2b8fd6", "pre-wrap": "#9b7bff",
    "wrapper in": "#c9a227", "wrapper out": "#c9a227", "post-wrap": "#2eaa5a", charge: "#f2b632", park: "#8a96a8",
    palomat: "#b07be0", "empty pallets": "#9aa4b1", "pick station": "#4caf50", drop: "#e76624", wait: "#6a7688" };
  let points = [], paths = [], route = false, tool = "select", pending = null, selected = null, drag = null;
  let hist = [], showStorage = true, nextLM = 1, nextAP = 1;
  window.pointMode = false;
  window.badPoints = new Set();

  // ---------- panel ----------
  const tools = document.querySelector(".tools");
  const box = document.createElement("div");
  box.innerHTML = `
    <h2>Editing</h2>
    <div class="row"><button id="pmGrid" class="tool on" style="flex:1">Grid</button><button id="pmPts" class="tool" style="flex:1">LM &amp; AP points</button></div>
    <div id="pmPanel" hidden>
      <div id="pmTools"></div>
      <label class="hint" id="pmActionRow">Action point does <select id="pmAction">${ACTIONS.map(a => `<option>${a}</option>`).join("")}</select></label>
      <h2>Point map</h2>
      <div class="hint" id="pmCount"></div>
      <label class="hint" style="display:flex;gap:6px;align-items:center;margin:6px 0"><input type="checkbox" id="pmRoute"> Robots drive only on these paths</label>
      <label class="hint" style="display:flex;gap:6px;align-items:center;margin:6px 0"><input type="checkbox" id="pmShowS" checked> Show storage AP points</label>
      <div class="row"><button id="pmGen">Generate from grid</button><button id="pmClear">Clear</button></div>
      <div class="row"><button id="pmExport">Export…</button><label class="tool" style="width:auto;margin:0;cursor:pointer">Import…<input type="file" id="pmImport" accept=".json" hidden></label></div>
      <div id="pmSel"></div>
      <p class="hint"><b>Path</b>: click a point (or an empty floor cell, which adds an LM), then the next. Keep clicking to draw a chain; Esc ends it.
        <b>Curve</b>: drag the middle of a path. <b>Select</b>: click to edit, drag to move. <b>Ctrl/⌘-Z</b> undoes.</p>
    </div>`;
  tools.prepend(box);
  const TOOLS = [["select", "Select / move", "⬚"], ["lm", "Add landmark (LM)", "●"], ["ap", "Add action point (AP)", "■"],
    ["one", "Path, one-way", "→"], ["two", "Path, two-way", "↔"], ["curve", "Bend a path", "⌒"], ["del", "Delete", "✕"]];
  $("pmTools").replaceChildren(...TOOLS.map(([t, name, icon]) => {
    const b = document.createElement("button"); b.className = "tool"; b.dataset.pt = t;
    const sw = document.createElement("span"); sw.className = "sw"; sw.style.background = "#24323d"; sw.textContent = icon;
    b.append(sw, name); b.onclick = () => setTool(t); return b;
  }));
  function setTool(t) {
    tool = t; pending = null;
    document.querySelectorAll("[data-pt]").forEach(b => b.classList.toggle("on", b.dataset.pt === t));
    $("pmActionRow").style.display = t === "ap" || (selected && selected.type === "AP") ? "" : "none";
    draw();
  }
  function setMode(on) {
    window.pointMode = on;
    $("pmGrid").classList.toggle("on", !on); $("pmPts").classList.toggle("on", on);
    $("pmPanel").hidden = !on;
    $("toolList").style.opacity = on ? .35 : 1; $("toolList").style.pointerEvents = on ? "none" : "";
    setTool(tool); draw();
  }
  $("pmGrid").onclick = () => setMode(false);
  $("pmPts").onclick = () => setMode(true);
  $("pmShowS").onchange = e => { showStorage = e.target.checked; draw(); };
  $("pmRoute").onchange = e => { route = e.target.checked; changedPts(false); };

  // ---------- data ----------
  const byId = () => Object.fromEntries(points.map(p => [p.id, p]));
  const pointAt = (r, c) => points.find(p => p.cell[0] === r && p.cell[1] === c);
  function renumber() {
    nextLM = 1 + Math.max(0, ...points.filter(p => p.type === "LM").map(p => +p.id.replace(/\D/g, "") || 0));
    nextAP = 1 + Math.max(0, ...points.filter(p => p.type === "AP").map(p => +p.id.replace(/\D/g, "") || 0));
  }
  function save() { hist.push(JSON.stringify([points, paths])); if (hist.length > 60) hist.shift(); }
  function changedPts(check = true) { renumber(); updateCount(); showSelected(); if (check) changed(); else { draw(); scheduleCheck(); } }
  function updateCount() {
    const lm = points.filter(p => p.type === "LM").length;
    $("pmCount").textContent = `${lm} LM points · ${points.length - lm} AP points · ${paths.length} paths` +
      (route ? " · robots follow the paths" : " · robots use the grid lanes");
  }
  window.pointMapJSON = () => points.length
    ? { points, paths, operations: { ...meta.operations, route_on_points: route } }
    : { operations: { ...meta.operations, route_on_points: false } };
  window.loadPointMap = data => {
    points = (data.points || []).map(p => ({ ...p, cell: [...p.cell] }));
    paths = (data.paths || []).map(p => ({ ...p }));
    route = !!(data.operations && data.operations.route_on_points);
    $("pmRoute").checked = route; hist = []; selected = null; pending = null;
    renumber(); updateCount(); showSelected();
  };
  function addPoint(type, r, c) {
    const p = type === "LM" ? { id: `LM${nextLM++}`, type, cell: [r, c] }
      : { id: `AP${nextAP++}`, type, cell: [r, c], action: $("pmAction").value };
    points.push(p); return p;
  }
  function removePoint(p) {
    points = points.filter(x => x !== p);
    paths = paths.filter(x => x.from !== p.id && x.to !== p.id);
    if (selected === p) selected = null;
  }

  // ---------- geometry ----------
  const ctr = cellRC => [(cellRC[1] + .5) * cell, (cellRC[0] + .5) * cell];
  function pathGeom(path, ids) {
    const a = ids[path.from], b = ids[path.to]; if (!a || !b) return null;
    const [x1, y1] = ctr(a.cell), [x2, y2] = ctr(b.cell);
    const [cx, cy] = path.curve ? ctr(path.curve) : [(x1 + x2) / 2, (y1 + y2) / 2];
    return { x1, y1, x2, y2, cx, cy };
  }
  const bez = (g, t) => [(1 - t) ** 2 * g.x1 + 2 * (1 - t) * t * g.cx + t * t * g.x2, (1 - t) ** 2 * g.y1 + 2 * (1 - t) * t * g.cy + t * t * g.y2];
  function pathNear(x, y) {
    const ids = byId(); let best = null, bd = 6;
    for (const p of paths) {
      const g = pathGeom(p, ids); if (!g) continue;
      for (let t = 0; t <= 1; t += .05) { const [px, py] = bez(g, t); const d = Math.hypot(px - x, py - y); if (d < bd) { bd = d; best = p; } }
    }
    return best;
  }

  // ---------- drawing ----------
  window.drawPoints = ctx => {
    if (!points.length && !window.pointMode) return;
    const ids = byId(), dim = !window.pointMode;
    ctx.save(); ctx.globalAlpha = dim ? .35 : 1;
    for (const p of paths) {
      const g = pathGeom(p, ids); if (!g) continue;
      const storageOnly = !showStorage && ((ids[p.from].action === "pick") || (ids[p.to].action === "pick"));
      if (storageOnly && ids[p.from].action === "pick" && ids[p.to].action === "pick") continue;
      ctx.strokeStyle = p === selected ? "#fff" : p.two_way ? "#8fa3b8" : "#3fc1c9"; ctx.lineWidth = p === selected ? 2.5 : 1.5;
      ctx.beginPath(); ctx.moveTo(g.x1, g.y1); ctx.quadraticCurveTo(g.cx, g.cy, g.x2, g.y2); ctx.stroke();
      if (!p.two_way && cell >= 8) {  // arrow head two-thirds of the way along
        const [ax, ay] = bez(g, .66), [bx, by] = bez(g, .7), a = Math.atan2(by - ay, bx - ax), s = Math.max(3, cell * .22);
        ctx.fillStyle = ctx.strokeStyle; ctx.beginPath();
        ctx.moveTo(bx, by); ctx.lineTo(bx - s * Math.cos(a - .5), by - s * Math.sin(a - .5)); ctx.lineTo(bx - s * Math.cos(a + .5), by - s * Math.sin(a + .5)); ctx.fill();
      }
      if (window.pointMode && tool === "curve") { ctx.fillStyle = "#3fc1c9"; ctx.beginPath(); ctx.arc(...bez(g, .5), 2.5, 0, 7); ctx.fill(); }
    }
    for (const p of points) {
      if (!showStorage && p.action === "pick") continue;
      const [x, y] = ctr(p.cell), s = Math.max(3, cell * .26);
      if (p.type === "LM") { ctx.fillStyle = "#5fb4ff"; ctx.beginPath(); ctx.arc(x, y, s * .8, 0, 7); ctx.fill(); }
      else { ctx.fillStyle = ACTION_COLOR[p.action] || "#ccc"; ctx.fillRect(x - s, y - s, 2 * s, 2 * s); }
      if (window.badPoints.has(p.id)) { ctx.strokeStyle = "#dc3c3d"; ctx.lineWidth = 2; ctx.strokeRect(x - s - 2, y - s - 2, 2 * s + 4, 2 * s + 4); }
      if (p === selected || (pending && pending.id === p.id)) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.strokeRect(x - s - 3, y - s - 3, 2 * s + 6, 2 * s + 6); }
      if (cell >= 22 && window.pointMode) { ctx.fillStyle = "#e6edf3"; ctx.font = `${cell * .28}px sans-serif`; ctx.fillText(p.name || p.id, x, y - s - cell * .18); }
    }
    ctx.restore();
  };

  // ---------- mouse ----------
  const pos = e => { const b = cv.getBoundingClientRect(); const x = e.clientX - b.left, y = e.clientY - b.top; return { x, y, r: Math.floor(y / cell), c: Math.floor(x / cell) }; };
  const floorOK = (r, c) => grid[r] && grid[r][c] !== undefined && !"#=D".includes(grid[r][c]);
  cv.addEventListener("pointerdown", e => {
    if (!window.pointMode) return;
    const m = pos(e), hit = pointAt(m.r, m.c);
    if (tool === "select") {
      selected = hit || pathNear(m.x, m.y);
      if (hit) { save(); drag = { p: hit }; cv.setPointerCapture(e.pointerId); }
      setTool("select"); showSelected(); return;
    }
    if (tool === "lm" || tool === "ap") {
      if (hit || !floorOK(m.r, m.c)) return;
      save(); selected = addPoint(tool === "lm" ? "LM" : "AP", m.r, m.c); return changedPts();
    }
    if (tool === "one" || tool === "two") {
      let p = hit;
      if (!p) { if (!floorOK(m.r, m.c)) return; save(); p = addPoint("LM", m.r, m.c); }
      if (pending && pending.id !== p.id) {
        save();
        if (!paths.some(x => (x.from === pending.id && x.to === p.id) || (x.two_way && x.from === p.id && x.to === pending.id)))
          paths.push({ from: pending.id, to: p.id, two_way: tool === "two" });
        changedPts();
      }
      pending = p; draw(); return;
    }
    if (tool === "curve") {
      const p = pathNear(m.x, m.y); if (!p) return;
      save(); drag = { curve: p }; cv.setPointerCapture(e.pointerId); return;
    }
    if (tool === "del") {
      save();
      if (hit) removePoint(hit); else { const p = pathNear(m.x, m.y); if (p) paths = paths.filter(x => x !== p); else hist.pop(); }
      changedPts();
    }
  });
  cv.addEventListener("pointermove", e => {
    if (!window.pointMode || !drag) return;
    const m = pos(e);
    if (drag.p && floorOK(m.r, m.c) && !pointAt(m.r, m.c)) { drag.p.cell = [m.r, m.c]; draw(); }
    if (drag.curve) { drag.curve.curve = [m.y / cell - .5, m.x / cell - .5]; draw(); }
  });
  cv.addEventListener("pointerup", () => { if (window.pointMode && drag) { drag = null; changedPts(); } });
  cv.addEventListener("dblclick", e => {  // double-click a curved path: straighten it
    if (!window.pointMode || tool !== "curve") return;
    const m = pos(e), p = pathNear(m.x, m.y); if (p) { save(); delete p.curve; changedPts(); }
  });
  addEventListener("keydown", e => {
    if (!window.pointMode || e.target.tagName === "INPUT") return;
    if ((e.ctrlKey || e.metaKey) && e.key === "z") {
      e.preventDefault(); e.stopImmediatePropagation();
      if (hist.length) { [points, paths] = JSON.parse(hist.pop()); selected = null; changedPts(); }
    } else if (e.key === "Escape") { pending = null; selected = null; showSelected(); draw(); e.stopImmediatePropagation(); }
    else if ((e.key === "Delete" || e.key === "Backspace") && selected) {
      save(); if (selected.cell) removePoint(selected); else paths = paths.filter(x => x !== selected); selected = null; changedPts();
    }
  }, true);

  // ---------- the selected point or path ----------
  function showSelected() {
    const el = $("pmSel"); el.replaceChildren();
    if (!selected) return;
    const h = document.createElement("h2"); el.append(h);
    if (selected.cell) {
      const p = selected;
      h.textContent = `${p.type} point`;
      const row = (label, input) => { const l = document.createElement("label"); l.className = "hint"; l.style.display = "block"; l.style.margin = "4px 0"; l.append(label + " ", input); el.append(l); };
      const id = document.createElement("input"); id.value = p.id; id.size = 10;
      id.onchange = () => {
        const v = id.value.trim(); if (!v || points.some(x => x !== p && x.id === v)) { id.value = p.id; return; }
        save(); paths.forEach(x => { if (x.from === p.id) x.from = v; if (x.to === p.id) x.to = v; }); p.id = v; changedPts();
      };
      row("Id", id);
      const name = document.createElement("input"); name.value = p.name || ""; name.size = 12; name.placeholder = "e.g. S0042";
      name.onchange = () => { save(); p.name = name.value.trim() || undefined; changedPts(false); };
      row("Name", name);
      const type = document.createElement("select");
      for (const t of ["LM", "AP"]) { const o = document.createElement("option"); o.textContent = t; o.selected = t === p.type; type.append(o); }
      type.onchange = () => { save(); p.type = type.value; if (p.type === "AP" && !p.action) p.action = "wait"; if (p.type === "LM") delete p.action; changedPts(); };
      row("Type", type);
      if (p.type === "AP") {
        const act = document.createElement("select");
        for (const a of ACTIONS) { const o = document.createElement("option"); o.textContent = a; o.selected = a === p.action; act.append(o); }
        act.onchange = () => { save(); p.action = act.value; changedPts(false); };
        row("Action", act);
      }
      const n = paths.filter(x => x.from === p.id || x.to === p.id).length;
      const info = document.createElement("div"); info.className = "hint"; info.textContent = `cell row ${p.cell[0]}, col ${p.cell[1]} · ${n} paths`; el.append(info);
    } else {
      const p = selected;
      h.textContent = `Path ${p.from} → ${p.to}`;
      const r = document.createElement("div"); r.className = "row";
      const mk = (t, fn) => { const b = document.createElement("button"); b.textContent = t; b.onclick = () => { save(); fn(); changedPts(); }; r.append(b); };
      mk(p.two_way ? "Make one-way" : "Make two-way", () => p.two_way = !p.two_way);
      mk("Reverse", () => [p.from, p.to] = [p.to, p.from]);
      if (p.curve) mk("Straighten", () => delete p.curve);
      el.append(r);
    }
    const del = document.createElement("button"); del.textContent = "Delete"; del.style.marginTop = "6px";
    del.onclick = () => { save(); if (selected.cell) removePoint(selected); else paths = paths.filter(x => x !== selected); selected = null; changedPts(); };
    el.append(del);
  }

  // ---------- generate, clear, export, import ----------
  $("pmGen").onclick = async () => {
    if (points.length && !confirm("Replace the current point map with one generated from the grid?")) return;
    const res = await post("/api/points/generate", { map: grid.map(r => r.join("")) });
    save(); points = res.points; paths = res.paths; selected = null; changedPts();
  };
  $("pmClear").onclick = () => { if (!points.length || !confirm("Delete every point and path?")) return; save(); points = []; paths = []; selected = null; changedPts(); };
  $("pmExport").onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify({ points, paths, route_on_points: route }, null, 1)], { type: "application/json" }));
    a.download = ($("fileIn").value || "layout") + "-points.json"; a.click();
  };
  $("pmImport").onchange = async e => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    try {
      const d = JSON.parse(await f.text());
      if (!Array.isArray(d.points) || !Array.isArray(d.paths)) throw new Error("the file needs a points list and a paths list");
      save(); points = d.points; paths = d.paths; route = !!d.route_on_points; $("pmRoute").checked = route; selected = null; changedPts();
    } catch (err) { alert("Couldn't import: " + err.message); }
  };
  setTool("select");
})();
