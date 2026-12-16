// "Empty pallets in storage" card (Step 8): every storage location that holds an empty
// pallet, the extraction task that will take it away, and a button to assign one by hand.
(function () {
  const $ = id => document.getElementById(id);
  const card = $("emptiesCard");
  const say = (t, bad) => { $("emMsg").textContent = t; $("emMsg").style.color = bad ? "var(--bad)" : "var(--good)"; };
  const ago = s => s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function render() {
    if (!state || !state.palomat || !state.palomat.cell) { card.hidden = true; return; }
    card.hidden = false;
    if (card.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;  // menu open
    const ex = state.palomat.extract;
    const sig = JSON.stringify(ex);
    if (card.dataset.sig === sig) return;
    card.dataset.sig = sig;
    const onWay = ex.open.filter(e => e.robot && !e.can_assign).length;
    $("emCount").textContent = `${ex.open.length} in storage · ${onWay} being extracted · ${state.palomat.drops.reduce((a, d) => a + d[1], 0)} stacked on drops`;
    const putaways = state.robots.filter(r => r.role === "putaway").map(r => r.name);
    $("emRows").replaceChildren(...(ex.open.length ? ex.open.map(e => {
      const tr = el("tr");
      const loc = el("td"); const show = el("button", "small", "📍 " + e.loc); show.title = "Show on the map";
      show.onclick = () => { focusCell = e.cell; focusUntil = performance.now() + 4000; $("map").scrollIntoView({ block: "center", behavior: "smooth" }); };
      loc.append(show);
      const st = el("td", e.can_assign ? "wait" : "busy", e.status + (e.drop ? ` → ${e.drop}` : "") + (e.manual ? " (assigned by hand)" : ""));
      const act = el("td");
      if (e.can_assign) {
        const sel = el("select", "small");
        for (const [v, t] of [["", "any free putaway robot"], ...putaways.map(n => [n, n])]) { const o = el("option", null, t); o.value = v; sel.append(o); }
        const b = el("button", "small", "Extract now");
        b.onclick = () => fetch("/api/assign", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: "extract", source: e.loc, robot: sel.value, first: true }) })
          .then(r => r.json().then(d => r.ok ? say(`Extraction of ${e.loc} given to ${sel.value || "the next free putaway robot"}`) : say(d.error, true)));
        act.append(sel, " ", b);
      }
      tr.append(loc, el("td", "n", ago(e.age)), st, el("td", null, e.robot || "–"), act);
      return tr;
    }) : [(() => { const tr = el("tr"); const td = el("td", "hint", "No empty pallets in storage right now."); td.colSpan = 5; tr.append(td); return tr; })()]));
    $("emDone").replaceChildren(...ex.done.map(d =>
      el("div", null, `${d.loc} → ${d.drop} by ${d.robot}${d.manual ? " (by hand)" : ""}, ${ago(d.took)} after it was emptied · ${ago(d.ago)} ago`)));
  }
  setInterval(render, 700);
})();
