// Orders panel (Step 6, feature D): import, add, prioritise and follow customer orders.
// Wrapped in a function so its names never clash with the main dashboard script.
(function () {
  const $ = id => document.getElementById(id);
  const STAGES = ["waiting", "queued", "picking", "on pre-wrap STP", "wrapping", "waiting for truck", "shipped"];
  const STAGE_SHORT = ["Waiting", "Queued", "Picking", "Pre-wrap", "Wrapping", "At post-wrap", "Shipped"];
  const PRIOS = ["urgent", "high", "normal", "low"];
  let data = null;

  async function call(path, body) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || res.statusText);
    return out;
  }
  function say(text, bad) { const m = $("ordMsg"); m.textContent = text; m.style.color = bad ? "var(--bad)" : "var(--good)"; }
  const mmss = s => { s = Math.round(Math.abs(s)); return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m`
    : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`; };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ---------- summary tiles ----------
  function renderSummary(sum) {
    const open = sum.total - sum.by_status.shipped - sum.by_status.cancelled;
    const tiles = [["Open orders", open, ""], ["Shipped", sum.by_status.shipped, ""],
      ["On time", sum.on_time_pct == null ? "–" : sum.on_time_pct + "%", sum.on_time_pct != null && sum.on_time_pct < 90 ? "warn" : ""],
      ["Due in 10 min", sum.at_risk, sum.at_risk ? "warn" : ""], ["Late", sum.late, sum.late ? "bad" : ""]];
    $("ordTiles").replaceChildren(...tiles.map(([k, v, cls]) => {
      const d = el("div", "ordTile " + cls); d.append(el("div", "n", String(v)), el("div", "t", k)); return d; }));
    // how many orders sit at each stage right now
    $("ordStages").replaceChildren(...STAGES.slice(0, 6).map((s, i) => {
      const d = el("div", "ordStage"); d.append(el("b", null, String(sum.by_status[s])), el("span", null, STAGE_SHORT[i])); return d; }));
  }

  // ---------- table ----------
  function stepper(o) {
    const d = el("div", "stepper");
    const at = STAGES.indexOf(o.status);
    STAGES.forEach((s, i) => {
      const dot = el("i", i < at || o.status === "shipped" ? "done" : i === at ? "now" : "");
      dot.title = STAGE_SHORT[i] + (o.times[s] != null ? ` at ${mmss(o.times[s])}` : "");
      d.append(dot);
    });
    d.append(el("span", null, o.status === "cancelled" ? "Cancelled" : STAGE_SHORT[at] + (o.note ? ` (${o.note})` : "")));
    return d;
  }
  function dueCell(o, now) {
    const td = el("td", "n");
    if (o.status === "shipped") {
      const early = o.due - o.times.shipped;
      td.textContent = early >= 0 ? `shipped ${mmss(early)} early` : `shipped ${mmss(early)} late`;
      td.className = "n " + (early >= 0 ? "ok" : "late");
    } else if (o.status !== "cancelled") {
      const left = o.due - now;
      td.textContent = left >= 0 ? `in ${mmss(left)}` : `${mmss(left)} late`;
      td.className = "n " + (o.late ? "late" : o.at_risk ? "risk" : "");
    }
    return td;
  }
  function render() {
    if (!data) return;
    if (document.activeElement && document.activeElement.closest && document.activeElement.closest("#ordRows")) return;  // don't redraw under an open menu
    const now = window.__simTime ?? 0;
    const f = $("ordFilter").value, q = $("ordSearch").value.trim().toUpperCase();
    let rows = data.orders.slice().reverse();
    rows = rows.filter(o => f === "all" ? true : f === "open" ? !["shipped", "cancelled"].includes(o.status)
      : f === "late" ? o.late : f === "risk" ? o.at_risk : o.status === f);
    if (q) rows = rows.filter(o => (o.id + " " + o.customer + " " + o.lines.map(l => l[0]).join(" ")).toUpperCase().includes(q));
    // the order most in need of attention first: late, then at risk, then priority, then due time
    rows.sort((a, b) => (b.late - a.late) || (b.at_risk - a.at_risk) ||
      (PRIOS.indexOf(a.priority) - PRIOS.indexOf(b.priority)) || (a.due - b.due));
    $("ordCount").textContent = `${rows.length} shown`;
    $("ordRows").replaceChildren(...rows.slice(0, 60).map(o => {
      const tr = el("tr");
      tr.append(el("td", "mono", o.id), el("td", null, o.customer));
      const pt = el("td");
      if (o.status === "waiting") {
        const sel = el("select", "small");
        for (const p of PRIOS) { const op = el("option", null, p); op.selected = p === o.priority; sel.append(op); }
        sel.onchange = () => call("/api/orders/priority", { id: o.id, priority: sel.value })
          .then(() => say(`${o.id} is now ${sel.value}`)).catch(e => say(e.message, true));
        pt.append(sel);
      } else pt.append(el("span", "prio " + o.priority, o.priority));
      tr.append(pt);
      const items = el("td", "items", o.lines.map(([s, n]) => `${s} ×${n}`).join(", "));
      tr.append(items, el("td", null, null));
      tr.lastChild.append(stepper(o));
      tr.append(dueCell(o, now), el("td", "n", o.task ? "#" + o.task : "–"));
      const act = el("td");
      if (o.status === "waiting") {
        const as = el("select", "small");
        as.append(el("option", null, "Assign to…"));
        for (const [v, t] of [["", "next free picker"], ...(state ? state.robots : []).filter(r => r.role === "picker").map(r => [r.name, r.name])]) {
          const op = el("option", null, t); op.value = v; as.append(op);
        }
        as.title = "Pick this order now, on its own pallet, with this picker";
        as.onchange = () => call("/api/orders/assign", { id: o.id, robot: as.value })
          .then(t => { say(`${o.id} → pick task #${t.id}` + (as.value ? ` for ${as.value}` : "")); as.blur(); refresh(); })
          .catch(e => { say(e.message, true); as.blur(); });
        act.append(as, " ");
        const b = el("button", "small", "Cancel");
        b.onclick = () => call("/api/orders/cancel", { id: o.id }).then(() => { say(`${o.id} cancelled`); refresh(); })
          .catch(e => say(e.message, true));
        act.append(b);
      }
      tr.append(act);
      return tr;
    }));
  }

  async function refresh() {
    try { data = await (await fetch("/api/orders")).json(); } catch { return; }
    renderSummary(data.summary); render();
  }

  // ---------- adding orders ----------
  $("ordAdd").onclick = async () => {
    try {
      const o = await call("/api/orders/new", { items: $("ordItems").value, customer: $("ordCust").value,
        priority: $("ordPrio").value, due_min: $("ordDue").value });
      say(`Order ${o.id} added`); $("ordItems").value = ""; refresh();
    } catch (e) { say(e.message, true); }
  };
  async function importText(text) {
    try {
      const res = await call("/api/orders/import", { csv: text });
      say(`Imported ${res.added.length} orders` + (res.problems.length ? `. Skipped: ${res.problems.join("; ")}` : ""), res.problems.length > 0);
      refresh();
    } catch (e) { say(e.message, true); }
  }
  $("ordFile").onchange = async e => { const f = e.target.files[0]; if (f) importText(await f.text()); e.target.value = ""; };
  $("ordSample").onclick = () => {  // a small example the user can open and copy
    const rows = ["order_id,customer,sku,qty,priority,due_min", "A1001,Acme,SKU-0042,3,urgent,15",
      "A1001,Acme,SKU-0107,1,urgent,15", "A1002,Globex,SKU-0300,2,high,30", "A1003,Initech,SKU-0555,4,normal,60",
      "A1003,Initech,SKU-0012,1,normal,60", "A1004,Stark,SKU-0890,2,low,120"];
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([rows.join("\n") + "\n"], { type: "text/csv" }));
    a.download = "orders-example.csv"; a.click();
  };
  $("ordFilter").onchange = render;
  $("ordSearch").oninput = render;

  refresh();
  setInterval(refresh, 2000);
})();
