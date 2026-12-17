// Shift manager card (Step 11): the shift plan, breaks, handover note and KPIs per shift.
(function () {
  const $ = id => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const say = (t, bad) => { $("shMsg").textContent = t; $("shMsg").style.color = bad ? "var(--bad)" : "var(--good)"; };
  const post = (url, body) => fetch(url, { method: "POST", body: JSON.stringify(body) }).then(r => r.json().then(d => [r.ok, d]));
  let plan = null, planDirty = false;

  function drawPlan() {
    $("shPlan").replaceChildren(...plan.map((s, i) => {
      const tr = el("tr");
      const inp = (k, type, w) => { const x = el("input"); x.type = type; x.value = s[k]; x.style.width = w;
        x.oninput = () => { s[k] = type === "number" ? +x.value : x.value; planDirty = true; }; const td = el("td"); td.append(x); return td; };
      const del = el("button", "small", "✕"); del.title = "Remove this shift";
      del.onclick = () => { plan.splice(i, 1); planDirty = true; drawPlan(); };
      const td = el("td"); td.append(del);
      tr.append(inp("name", "text", "90px"), inp("start", "time", "92px"), inp("end", "time", "92px"), inp("break_start", "time", "92px"), inp("break_min", "number", "50px"), td);
      return tr;
    }));
  }
  $("shAdd").onclick = () => { plan.push({ name: "Shift " + (plan.length + 1), start: "06:00", end: "14:00", break_start: "10:00", break_min: 30 }); planDirty = true; drawPlan(); };
  $("shSave").onclick = () => post("/api/shifts", { shifts: plan }).then(([ok, d]) => { if (ok) { planDirty = false; say("Shift plan saved"); } else say(d.error, true); });
  $("shBreak").onclick = () => post("/api/shifts/break", { minutes: 15 }).then(() => say("Break called: robots finish their task, then charge"));
  $("shEndBreak").onclick = () => post("/api/shifts/break", { minutes: 0 }).then(() => say("Break ended"));
  let noteTimer = null;
  $("shNote").oninput = () => { clearTimeout(noteTimer); noteTimer = setTimeout(() => post("/api/shifts/note", { note: $("shNote").value }), 600); };

  let lastKpi = "", lastShift = null;
  function render() {
    if (!state || !state.shifts) return;
    const sh = state.shifts;
    if (!plan || (!planDirty && !$("shiftCard").contains(document.activeElement))) {
      const sig = JSON.stringify(sh.shifts);
      if (!plan || sig !== JSON.stringify(plan)) { plan = JSON.parse(sig); drawPlan(); }
    }
    const brk = sh.break ? (sh.on_break ? `on break until ${sh.break.to}` : `break ${sh.break.from}–${sh.break.to}`) : "";
    $("shNow").textContent = sh.shift ? `Day ${sh.day}, ${sh.clock} · ${sh.shift} shift until ${sh.ends} (${Math.floor(sh.left_min / 60)}h ${sh.left_min % 60}m left) · ${sh.on_break ? "BREAK: robots charging" : brk} · all ${sh.robots} robots on shift`
      : `Day ${sh.day}, ${sh.clock} · no shift planned now: the fleet rests and charges`;
    $("shNow").style.color = sh.on_break ? "var(--warn, #fbb315)" : "var(--muted)";
    $("shBreak").hidden = sh.on_break; $("shEndBreak").hidden = !sh.forced_break;
    if (lastShift !== sh.live.name + sh.live.day) { lastShift = sh.live.name + sh.live.day; if (document.activeElement !== $("shNote")) $("shNote").value = sh.live.note || ""; }
    const rows = [sh.live, ...sh.reports];
    const sig = JSON.stringify(rows);
    if (sig === lastKpi) return;
    lastKpi = sig;
    const n = (v, rate) => { const td = el("td", "n", String(v)); if (rate != null) td.title = `${rate} per hour`; return td; };
    $("shKpi").replaceChildren(...rows.map(r => {
      const tr = el("tr");
      const name = el("td"); name.append(el("b", null, r.name), el("span", "hint", ` day ${r.day}`));
      if (r.live) name.append(el("span", "hint", " · now"));
      if (r.note) name.title = "Handover: " + r.note;
      tr.append(name, el("td", "hint", `${r.from}–${r.to}`), n(r.received), n(r.stored, r.stored_per_h), n(r.pick_tasks, r.pick_tasks_per_h),
        n(r.orders_picked, r.orders_per_h), n(r.wrapped), n(r.shipped),
        el("td", "n", `${r.busy.putaway ?? 0}% / ${r.busy.picker ?? 0}% / ${r.busy.wrap ?? 0}%`), n(r.charges), n(r.no_pallet));
      if (r.live) tr.style.background = "rgba(63,193,201,.06)";
      return tr;
    }));
  }
  setInterval(render, 800);
})();
