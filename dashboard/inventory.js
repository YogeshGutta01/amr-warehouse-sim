// Step 10: location numbers on the map, the inventory list, live tasks (from → to) and
// "no pallet found" exceptions. Uses the dashboard's globals: state, layout, cell, focusCell, focusUntil.
(function () {
  const $ = id => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const ago = s => s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  const key = c => c[0] + "," + c[1];
  const nameOf = c => (layout && layout.names[key(c)]) || `(${c[0]}, ${c[1]})`;
  const ROLE = { putaway: "AP bot", picker: "L bot", wrap: "H bot" };
  const KIND = { putaway: "Put away", empty: "Extract empty pallet", pick: "Pick", wrap: "Wrap", unwrap: "Unload wrapper" };
  let selRobot = null, selUntil = 0;
  const show = (c, robot) => {
    focusCell = c; focusUntil = performance.now() + 4000;
    if (robot) { selRobot = robot; selUntil = performance.now() + 6000; }
    const box = $("mapBox"), cx = (c[1] + .5) * cell, cy = (c[0] + .5) * cell;
    box.scrollTo({ left: cx - box.clientWidth / 2, top: cy - box.clientHeight / 2 });
    box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  window.showOnMap = show;

  // ---------- map controls ----------
  $("zoomSel").onchange = () => {
    sizeCanvas();
    if (+$("zoomSel").value >= 3 && !$("numChk").dataset.touched) $("numChk").checked = true;
  };
  $("numChk").onchange = () => {
    $("numChk").dataset.touched = 1;
    if ($("numChk").checked && $("zoomSel").value === "1") { $("zoomSel").value = "3"; sizeCanvas(); }
  };

  // ---------- drawing ----------
  window.drawStep10 = ctx => {
    if (!state || !layout) return;
    // places where a robot found no pallet: a red ring and "!"
    for (const f of state.flagged || []) {
      const x = (f.cell[1] + .5) * cell, y = (f.cell[0] + .5) * cell;
      ctx.strokeStyle = "#dc3c3d"; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.arc(x, y, cell * .55, 0, 7); ctx.stroke();
      ctx.fillStyle = "#dc3c3d"; ctx.font = `700 ${Math.max(9, cell * .5)}px sans-serif`; ctx.fillText("!", x, y);
    }
    // task destinations: a hollow square on where each robot takes its pallet (no lines:
    // the robot's real path is already drawn). A robot picked in Live tasks gets its label.
    const now = performance.now(), picked = selRobot && now < selUntil;
    for (const r of state.robots) {
      if (!r.task || !(($("routeChk").checked) || (picked && r.name === selRobot))) continue;
      const dest = r.task.cells[r.task.cells.length - 1]; if (!dest) continue;
      const [ty, tx] = dest, hi = picked && r.name === selRobot;
      ctx.save(); ctx.strokeStyle = r.color; ctx.lineWidth = hi ? 3 : 1.5; ctx.globalAlpha = picked && !hi ? .3 : 1;
      ctx.strokeRect(tx * cell + cell * .12, ty * cell + cell * .12, cell * .76, cell * .76);
      if (hi) { ctx.fillStyle = "#e6edf3"; ctx.font = `600 ${Math.max(10, cell * .3)}px sans-serif`;
        ctx.fillText(`${r.name} → ${r.task.to}`, tx * cell + cell / 2, ty * cell - cell * .3); }
      ctx.restore();
    }
    // location numbers
    if ($("numChk").checked) {
      const fs = Math.max(6, Math.min(cell * .26, 12));
      ctx.save(); ctx.font = `${fs}px ui-monospace, monospace`; ctx.fillStyle = "#e6edf3";
      ctx.shadowColor = "#000"; ctx.shadowBlur = 3;
      const rack = (r, c) => layout.map[r] && layout.map[r][c] === "#" && !used.has(r + "," + c);
      const used = new Set();
      for (const [k, n] of Object.entries(layout.names)) {
        let [r, c] = k.split(",").map(Number);
        // a storage location is the aisle cell in front of a rack: write its number on the rack, not on the path
        const onRack = [[0, -1], [0, 1], [-1, 0], [1, 0]].find(([dr, dc]) => rack(r + dr, c + dc));
        if (onRack && !"IBWXYZCMEukrDP".includes(layout.map[r][c])) {
          r += onRack[0]; c += onRack[1]; used.add(r + "," + c);
          ctx.fillStyle = "rgba(0,0,0,.35)"; ctx.fillRect(c * cell + 1, (r + .3) * cell, cell - 2, cell * .4);
          ctx.fillStyle = "#f3e6d0"; ctx.fillText(n, (c + .5) * cell, (r + .5) * cell, cell * .96);
        } else {
          ctx.fillStyle = "#e6edf3"; ctx.fillText(n, (c + .5) * cell, (r + .82) * cell, cell * .98);
        }
      }
      ctx.restore();
    }
  };

  // ---------- hover: what is at this cell ----------
  const tip = $("mapTip");
  $("map").addEventListener("pointermove", e => {
    if (!state || !layout) return;
    const b = $("map").getBoundingClientRect(), r = Math.floor((e.clientY - b.top) / cell), c = Math.floor((e.clientX - b.left) / cell);
    const info = describe([r, c]);
    if (!info) { tip.style.display = "none"; return; }
    tip.replaceChildren(...info.map((t, i) => { const d = el("div", null, t); if (!i) d.style.fontWeight = 700; return d; }));
    const box = $("mapBox");
    tip.style.left = (e.clientX - box.getBoundingClientRect().left + box.scrollLeft + 14) + "px";
    tip.style.top = (e.clientY - box.getBoundingClientRect().top + box.scrollTop + 14) + "px";
    tip.style.display = "block";
  });
  $("map").addEventListener("pointerleave", () => tip.style.display = "none");
  function describe(c) {
    const k = key(c), name = layout.names[k];
    const going = state.robots.filter(r => r.task && r.task.cells.some((x, i) => x && i >= r.task.index && key(x) === k));
    const lines = [];
    const row = rowsByKey()[k];
    if (!name && !going.length) return null;
    lines.push(name || `cell ${c[0]}, ${c[1]}`);
    if (row) {
      lines.push(row.area + (row.sku ? " · " + row.sku : ""));
      lines.push(row.status + (row.cases != null ? ` · ${row.cases} cases` : "") + (row.pallet ? ` · pallet #${row.pallet}` : ""));
    }
    for (const r of going) lines.push(`${r.name} on its way (${KIND[r.task.kind] || r.task.kind}: ${r.task.from} → ${r.task.to})`);
    const f = (state.flagged || []).find(x => key(x.cell) === k);
    if (f) lines.push(`⚠ ${f.robot} found no pallet here ${ago(f.age)} ago`);
    return lines;
  }

  // ---------- inventory rows ----------
  let cache = { t: -1, rows: [], byKey: {} };
  function rowsByKey() { build(); return cache.byKey; }
  function build() {
    if (cache.t === state.time && cache.rows.length) return cache.rows;
    const rows = [], cpp = state.cases_per_pallet || 1;
    const flagged = new Set((state.flagged || []).map(f => key(f.cell)));
    const empties = new Set((state.palomat && state.palomat.empties || []).map(key));
    const reserved = Object.fromEntries((state.reserved || []).map(([r, c, n]) => [r + "," + c, n]));
    const coming = {};
    for (const r of state.robots) if (r.task) r.task.cells.forEach((x, i) => { if (x && i >= r.task.index) coming[key(x)] = r.name; });
    const add = (c, area, p, extra = {}) => {
      const k = key(c), heading = coming[k];
      let status = extra.status || (p ? (p.wrapped ? "wrapped pallet" : p.kind === "order" ? "order pallet" : p.kind === "empty" ? "empty pallet" : "full pallet") : "free");
      if (heading) status += ` · ${heading} coming`;
      if (flagged.has(k)) status = "⚠ no pallet found · " + status;
      rows.push({ k, cell: c, name: nameOf(c), area, pallet: p ? p.id : null, sku: extra.sku || "", cases: p ? p.cases : extra.cases,
        status, kind: extra.kind, flagged: flagged.has(k), removable: extra.removable && !!p });
    };
    for (const [r, c, frac] of state.stock) {
      const k = r + "," + c, cases = Math.round(frac * cpp), sku = layout.sku ? layout.sku[k] : "";
      const emp = empties.has(k);
      const status = emp ? "empty pallet, waiting for extraction" : cases === 0 ? "free" : cases >= cpp ? "full" : "part-picked";
      add([r, c], "Storage", null, { sku, cases: emp ? 0 : cases, status: status + (reserved[k] ? ` · ${reserved[k]} cases reserved for picks` : ""),
        kind: emp ? "emptypal" : cases ? "full" : "free", removable: false });
      if (emp) rows[rows.length - 1].removable = true;
    }
    for (const [c, p] of state.docks) add(c, "Inbound dock", p, { kind: "inbound", removable: true });
    for (const [c, p] of state.buffer) add(c, "Buffer", p, { kind: "buffer", removable: true });
    for (const [c, p] of state.prewrap) add(c, "Pre-wrap STP", p, { kind: "stp" });
    for (const [c, p] of state.postwrap) add(c, "Post-wrap STP", p, { kind: "stp" });
    for (const r of state.robots) if (r.carrying) {
      const c = [Math.round(r.y), Math.round(r.x)];
      rows.push({ k: "robot " + r.name, cell: c, name: r.name, area: "On a robot", pallet: r.carrying.id, sku: "", cases: r.carrying.cases,
        status: r.task ? `${KIND[r.task.kind] || r.task.kind}: ${r.task.from} → ${r.task.to}` : r.label, kind: "robot" });
    }
    cache = { t: state.time, rows, byKey: Object.fromEntries(rows.map(x => [x.k, x])) };
    return rows;
  }
  const match = (x, f, q) => {
    if (f === "storage" && x.area !== "Storage") return false;
    if (["full", "free", "emptypal", "inbound", "buffer", "stp", "robot"].includes(f) && x.kind !== f) return false;
    if (f === "flagged" && !x.flagged) return false;
    if (!q) return true;
    const hay = `${x.name} ${x.sku} ${x.area} ${x.pallet ? "#" + x.pallet : ""} ${x.status}`.toLowerCase();
    return q.split(/\s+/).every(w => hay.includes(w));
  };
  const say = (t, bad) => { $("invMsg").textContent = t; $("invMsg").style.color = bad ? "var(--bad)" : "var(--good)"; };
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", body: JSON.stringify(body) }); const d = await r.json(); return [r.ok, d];
  }
  let lastSig = "";
  function renderInventory() {
    if (!state || !layout) return;
    if ($("invCard").contains(document.activeElement) && document.activeElement.tagName === "BUTTON") return;
    const rows = build(), q = $("invSearch").value.trim().toLowerCase(), f = $("invFilter").value;
    const hits = rows.filter(x => match(x, f, q)), shown = hits.slice(0, 150);
    const sig = q + f + JSON.stringify(shown.map(x => [x.k, x.cases, x.status, x.pallet]));
    const st = rows.filter(x => x.area === "Storage");
    $("invCount").textContent = `${st.length} storage locations · ${st.filter(x => x.kind === "full").length} holding stock · ` +
      `${st.filter(x => x.kind === "free").length} free · ${st.filter(x => x.kind === "emptypal").length} empty pallets · ` +
      `${rows.filter(x => x.area !== "Storage" && x.pallet).length} pallets elsewhere`;
    $("invMore").textContent = hits.length > shown.length ? `Showing ${shown.length} of ${hits.length}. Search or filter to narrow it down.` : `${hits.length} shown.`;
    if (sig === lastSig) return;
    lastSig = sig;
    $("invRows").replaceChildren(...shown.map(x => {
      const tr = el("tr"); tr.style.cursor = "pointer"; tr.title = "Show on the map";
      tr.onclick = ev => { if (ev.target.tagName !== "BUTTON") show(x.cell); };
      const st = el("td", null, x.status); if (x.flagged) st.style.color = "var(--bad)";
      const act = el("td");
      if (x.flagged) {
        const b = el("button", "small", "Clear flag"); b.title = "The location was checked: remove the exception";
        b.onclick = () => post("/api/flag/clear", { place: x.name }).then(([ok, d]) => ok ? say(`Flag on ${x.name} cleared`) : say(d.error, true));
        act.append(b);
      }
      if (x.removable) {
        const b = el("button", "small", "Remove pallet");
        b.title = "Take this pallet away by hand, to test what a robot does when it finds nothing here";
        b.onclick = () => post("/api/pallet/remove", { place: x.name }).then(([ok, d]) => ok ? say(`Pallet removed from ${x.name}. A robot sent there will find nothing, end its task and flag the location.`) : say(d.error, true));
        act.append(b);
      }
      tr.append(el("td", "mono", x.name), el("td", null, x.area), el("td", "mono", x.pallet ? "#" + x.pallet : "–"),
        el("td", "mono", x.sku || "–"), el("td", "n", x.cases != null ? String(x.cases) : "–"), st, act);
      return tr;
    }));
  }
  $("invSearch").oninput = () => { lastSig = ""; renderInventory(); };
  $("invFilter").onchange = () => { lastSig = ""; renderInventory(); };

  // ---------- live tasks ----------
  let taskSig = "";
  function renderTasks() {
    if (!state) return;
    const busy = state.robots.filter(r => r.task);
    $("tkCount").textContent = `${busy.length} of ${state.robots.length} robots on a task`;
    const sig = JSON.stringify(state.robots.map(r => [r.name, r.task && [r.task.from, r.task.to, r.task.index, r.task.stops], r.label]));
    if (sig !== taskSig) {
      taskSig = sig;
      $("tkRows").replaceChildren(...state.robots.map(r => {
        const t = r.task, tr = el("tr"); tr.style.cursor = "pointer"; tr.title = "Show this robot and its route on the map";
        tr.onclick = () => show([Math.round(r.y), Math.round(r.x)], r.name);
        const who = el("td"); const dot = el("span"); dot.style.cssText = `display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px;background:${r.color}`;
        who.append(dot, el("b", null, r.name), el("span", "hint", " " + ROLE[r.role]));
        if (!t) {
          const td = el("td", "hint", r.label); td.colSpan = 6; tr.append(who, td); return tr;
        }
        const stops = el("td", "hint");
        t.stops.forEach((s, i) => {
          const sp = el("span", null, s); if (i < t.index) sp.style.opacity = .45; if (i === t.index) sp.style.fontWeight = 700;
          stops.append(sp); if (i < t.stops.length - 1) stops.append(" › ");
        });
        tr.append(who, el("td", null, KIND[t.kind] + (t.manual ? " (by hand)" : "")), el("td", "mono", t.from), el("td", null, "→"),
          el("td", "mono", t.to), el("td", null, r.label), stops);
        return tr;
      }));
    }
    // exceptions: robots that found no pallet
    const ex = state.exceptions || [];
    const exSig = JSON.stringify(ex.map(e => [e.time, e.place])) + JSON.stringify((state.flagged || []).map(f => f.place));
    if ($("exBox").dataset.sig !== exSig) {
      $("exBox").dataset.sig = exSig;
      const flagged = new Set((state.flagged || []).map(f => f.place));
      $("exBox").replaceChildren(...(ex.length ? [el("h2", null, "Exceptions: no pallet found")] : []), ...ex.map(e => {
        const d = el("div"); d.style.cssText = "font-size:12px;margin:3px 0;display:flex;gap:8px;align-items:center";
        const b = el("button", "small", "📍 " + e.place); b.onclick = () => show(e.cell);
        d.append(b, `${e.robot} found no pallet at ${e.place}, ended its ${e.task} task and took the next one · ${ago(e.age)} ago`);
        if (flagged.has(e.place)) {
          const c = el("button", "small", "Clear flag");
          c.onclick = () => post("/api/flag/clear", { place: e.place });
          d.append(c);
        } else d.append(el("span", "hint", "(cleared)"));
        return d;
      }));
    }
  }
  setInterval(() => { renderTasks(); renderInventory(); }, 700);
})();
