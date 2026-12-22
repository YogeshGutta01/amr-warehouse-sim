// Live issues (Step 11b): robot faults with timers, what to check and who owns them;
// callouts on the map, problem hotspots, and a replay slider for the last 3 hours.
(function () {
  const $ = id => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const dur = s => s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
  const SEV = { down: "#dc3c3d", warning: "#fbb315" };
  const KIND_COLOR = { estop: "#dc3c3d", wifi: "#9b7bff", sensor: "#e76624", stuck: "#fbb315", noplan: "#3fc1c9", battery: "#f2b632", load: "#b08a5c" };
  const say = (t, bad) => { $("isMsg").textContent = t; $("isMsg").style.color = bad ? "var(--bad)" : "var(--good)"; };
  const post = (url, body) => fetch(url, { method: "POST", body: JSON.stringify(body) }).then(r => r.json().then(d => [r.ok, d]));
  const act = (id, action, extra = {}) => post("/api/issues/update", { id, action, ...extra }).then(([ok, d]) => ok || say(d.error, true));

  // ---------- the issues card ----------
  let sig = "", setup = false;
  function render() {
    if (!state || !state.issues) return;
    const is = state.issues;
    if (!setup) {
      setup = true;
      $("isRobot").replaceChildren(...state.robots.map(r => { const o = el("option", null, r.name); return o; }));
      $("isKind").replaceChildren(...Object.entries(is.types).filter(([, t]) => t.injected).map(([k, t]) => { const o = el("option", null, t.label); o.value = k; return o; }));
    }
    if (document.activeElement !== $("isRate")) $("isRate").value = String(is.fault_rate);
    const st = is.status;
    const chip = (n, label, color) => { const c = el("span", null, `${n} ${label}`);
      c.style.cssText = `font-size:12px;padding:2px 8px;border-radius:10px;border:1px solid ${color};color:${n ? color : "var(--muted)"};opacity:${n ? 1 : .6}`; return c; };
    $("isChips").replaceChildren(chip(st.down, "down", SEV.down), chip(st.warning, "warning", SEV.warning),
      chip(st.busy, "working", "#00a888"), chip(st.charging, "charging", "#f2b632"), chip(st.idle, "idle", "#8a96a8"));
    const card = $("issuesCard");
    if (card.contains(document.activeElement) && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;
    const s = JSON.stringify([is.open.map(i => [i.id, i.status, i.owner, i.notes.length, Math.floor(i.for_s / 10)]), is.closed.map(i => i.id)]);
    if (s === sig) return;
    sig = s;
    $("isList").replaceChildren(...(is.open.length ? is.open.map(row) : [el("div", "hint", "No open issues: every robot is running.")]));
    $("isClosed").replaceChildren(...(is.closed.length ? is.closed.map(i => {
      const d = el("div", "hint", `#${i.id} ${i.robot} · ${i.label} at ${i.place} · down ${dur(i.for_s)}${i.owner ? " · " + i.owner : ""}${i.notes.length ? " · " + i.notes[i.notes.length - 1] : ""}`);
      d.style.margin = "2px 0"; return d;
    }) : [el("div", "hint", "Nothing resolved yet.")]));
  }
  function row(i) {
    const box = el("div"); box.style.cssText = `display:grid;grid-template-columns:auto 1fr auto;gap:4px 12px;padding:8px 10px;margin:6px 0;border-radius:8px;border-left:4px solid ${SEV[i.severity]};background:rgba(255,255,255,.03)`;
    const head = el("div"); head.style.gridColumn = "1 / 3";
    const name = el("b", null, i.robot); name.style.marginRight = "8px";
    const state_ = el("span", null, `${i.severity === "down" ? "down" : "warning"} ${dur(i.for_s)}`); state_.style.color = SEV[i.severity];
    head.append(name, state_, el("span", "hint", `  ·  ${i.label} (${i.code})  ·  ${i.place}  ·  ${i.category}`));
    if (i.status === "acknowledged") head.append(el("span", "hint", "  ·  acknowledged"));
    const btns = el("div"); btns.style.cssText = "grid-row:1 / 3;grid-column:3;display:flex;gap:6px;align-items:start;flex-wrap:wrap;justify-content:end";
    const b = (t, fn, title) => { const x = el("button", "small", t); if (title) x.title = title; x.onclick = fn; btns.append(x); };
    b("📍 Map", () => window.showOnMap && window.showOnMap(i.cell, i.robot));
    if (i.status === "open") b("Acknowledge", () => act(i.id, "ack"), "I've seen it and someone is going");
    b(i.can_release ? "Release robot" : "Resolve", () => act(i.id, "resolve"), i.can_release ? "The cause is fixed: the robot carries on" : "Mark it as fixed");
    const owner = el("select"); owner.title = "Who is on it";
    for (const o of state.issues.owners) { const op = el("option", null, o || "Owner…"); op.value = o; op.selected = o === i.owner; owner.append(op); }
    owner.onchange = () => act(i.id, "owner", { owner: owner.value });
    btns.append(owner);
    const body = el("div"); body.style.gridColumn = "1 / 3"; body.style.fontSize = "12px";
    body.append(el("div", null, "Check: " + i.check), el("div", "hint", "Was doing: " + i.context));
    if (i.notes.length) body.append(el("div", "hint", "Notes: " + i.notes.join(" · ")));
    const note = el("input"); note.placeholder = "Add a note and press Enter"; note.style.cssText = "width:100%;margin-top:4px;font-size:12px";
    note.onkeydown = e => { if (e.key === "Enter" && note.value.trim()) { act(i.id, "note", { note: note.value.trim() }); note.value = ""; note.blur(); } };
    body.append(note);
    box.append(head, btns, body);
    return box;
  }
  $("isInject").onclick = () => post("/api/issues/inject", { robot: $("isRobot").value, kind: $("isKind").value })
    .then(([ok, d]) => ok ? say(`Test fault on ${$("isRobot").value}: it stopped where it was`) : say(d.error, true));
  $("isRate").onchange = () => post("/api/issues/rate", { rate: +$("isRate").value });

  // ---------- map: callouts on robots with an open issue, and hotspots ----------
  let hot = null;
  window.drawIssues = ctx => {
    if (!state || !state.issues) return;
    if ($("heatSel").value === "hotspots" && hot) {
      const filter = $("hotBar").dataset.kind || "";
      const max = Math.max(1, ...hot.spots.map(s => s[3]));
      for (const [r, c, k, n] of hot.spots) {
        if (filter && k !== filter) continue;
        ctx.fillStyle = KIND_COLOR[k] || "#fff"; ctx.globalAlpha = .35 + .5 * n / max;
        ctx.beginPath(); ctx.arc((c + .5) * cell, (r + .5) * cell, cell * (.45 + .9 * Math.sqrt(n / max)), 0, 7); ctx.fill();
        ctx.globalAlpha = 1; ctx.fillStyle = "#fff"; ctx.font = `700 ${Math.max(9, cell * .4)}px sans-serif`;
        if (n > 1) ctx.fillText(n, (c + .5) * cell, (r + .5) * cell);
      }
    }
    if (window.replayRobots) return;
    const pos = Object.fromEntries(state.robots.map(r => [r.name, r]));
    for (const i of state.issues.open) {
      const r = pos[i.robot]; if (!r) continue;
      const x = (r.x + .5) * cell, y = (r.y + .5) * cell, color = SEV[i.severity];
      ctx.strokeStyle = color; ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(x, y, cell * (.62 + .08 * Math.sin(performance.now() / 200)), 0, 7); ctx.stroke();
      const text = `${i.robot} ${i.severity === "down" ? "down" : ""} ${dur(i.for_s)} · ${i.label}`;
      ctx.font = `600 ${Math.max(10, Math.min(13, cell * .45))}px sans-serif`;
      const w = ctx.measureText(text).width + 12, h = Math.max(16, Math.min(20, cell * .7)), bx = x + cell * .7, by = y - cell * .7 - h;
      ctx.fillStyle = "rgba(11,16,22,.92)"; ctx.fillRect(bx, by, w, h);
      ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.strokeRect(bx, by, w, h);
      ctx.beginPath(); ctx.moveTo(x + cell * .4, y - cell * .4); ctx.lineTo(bx, by + h); ctx.stroke();
      ctx.fillStyle = "#e6edf3"; ctx.textAlign = "left"; ctx.fillText(text, bx + 6, by + h / 2); ctx.textAlign = "center";
    }
  };
  async function pollHot() {
    if ($("heatSel").value !== "hotspots") { $("hotBar").hidden = true; return; }
    try { hot = await (await fetch("/api/hotspots?hours=3")).json(); } catch { return; }
    const bar = $("hotBar"); bar.hidden = false; bar.style.display = "flex";
    const kinds = state.issues.types, total = Object.values(hot.counts).reduce((a, b) => a + b, 0);
    const btn = (k, label, n) => { const x = el("button", "small", `${label} ${n}`);
      if ((bar.dataset.kind || "") === k) x.style.outline = "2px solid var(--accent, #3fc1c9)";
      x.onclick = () => { bar.dataset.kind = k; pollHot(); }; return x; };
    bar.replaceChildren(el("span", "hint", "Hotspots, last 3 h:"), btn("", "All", total),
      ...Object.keys(kinds).filter(k => hot.counts[k]).map(k => btn(k, kinds[k].label, hot.counts[k])));
  }
  $("heatSel").addEventListener("change", pollHot);
  setInterval(pollHot, 4000);

  // ---------- replay ----------
  const ROLE_COLOR = { AP: "#338ced", L: "#00a888", H: "#e76624" };
  async function loadReplay() {
    const ago = +$("replayIn").value;
    if (!ago) { window.replayRobots = null; $("replayLbl").textContent = "live"; $("replayLive").hidden = true; return; }
    try {
      const d = await (await fetch("/api/replay?ago=" + ago)).json();
      if (!d) return;
      window.replayRobots = d.robots.map(([name, x, y, kind]) => ({ name, x, y, path: [], carrying: null, paused: !!kind,
        color: (state.robots.find(r => r.name === name) || {}).color || ROLE_COLOR[name.split("-")[0]] }));
      const clockMin = state.shifts ? (+state.shifts.clock.slice(0, 2) * 60 + +state.shifts.clock.slice(3)) - d.ago / 60 : 0;
      const hh = String(Math.floor(((clockMin % 1440) + 1440) % 1440 / 60)).padStart(2, "0"), mm = String(Math.floor(((clockMin % 60) + 60) % 60)).padStart(2, "0");
      $("replayLbl").textContent = `${dur(d.ago)} ago (${hh}:${mm})` + (d.ago < ago - 30 ? " · oldest kept" : "");
      $("replayLive").hidden = false;
    } catch {}
  }
  $("replayIn").oninput = loadReplay;
  $("replayLive").onclick = () => { $("replayIn").value = 0; loadReplay(); };
  setInterval(() => { if (+$("replayIn").value) loadReplay(); }, 2000);

  setInterval(render, 800);
})();
