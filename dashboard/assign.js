// "Assign a task" card (Step 7): give putaway, wrap and pick work to a robot you choose,
// and see / reorder / remove the hand-assigned tasks. Uses `state` and `layout` from the main script.
(function () {
  const $ = id => document.getElementById(id);
  const say = (text, bad) => { $("formMsg").textContent = text; $("formMsg").style.color = bad ? "var(--bad)" : "var(--good)"; };
  async function post(path, body) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || res.statusText);
    return out;
  }
  const nameOf = c => layout.names[c[0] + "," + c[1]] || `(${c[0]}, ${c[1]})`;
  let tab = "pick", picking = null;

  // ---------- tabs ----------
  function showTab(t) {
    tab = t;
    document.querySelectorAll("#asTabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === t));
    document.querySelectorAll("#assignCard [data-pane]").forEach(p => p.hidden = !p.dataset.pane.split(" ").includes(t));
    refresh(true);
  }
  $("asTabs").onclick = e => { const b = e.target.closest("button"); if (b) showTab(b.dataset.tab); };
  window.assignTo = (role, robot) => {  // from a robot card's "Give task" button
    showTab(role);
    if (robot) ({ putaway: $("asPutRobot"), wrap: $("asWrapRobot") })[role].value = robot;
    $("assignCard").scrollIntoView({ block: "center", behavior: "smooth" });
    if (robot) say(`${robot} selected. Choose what it should do, then press Assign.`);
  };

  // ---------- filling the selects (only when their choices change, so they don't jump under the mouse) ----------
  function fill(sel, options, keepExtra = true) {  // options: [[value, text], ...]
    const sig = JSON.stringify(options);
    if (sel.dataset.sig === sig) return;
    sel.dataset.sig = sig;
    const old = sel.value, extra = keepExtra ? [...sel.options].filter(o => o.dataset.extra) : [];
    sel.replaceChildren(...options.map(([v, t]) => { const o = document.createElement("option"); o.value = v; o.textContent = t; return o; }), ...extra);
    if ([...sel.options].some(o => o.value === old)) sel.value = old;
  }
  const robots = role => [["", `Any free ${({ putaway: "AP", picker: "L", wrap: "H" })[role]} bot`], ...state.robots.filter(r => r.role === role).map(r => [r.name, r.name])];
  // places a robot is already heading to are left out of the lists
  const taken = () => new Set(state.claimed || []);
  const full = places => { const t = taken(); return places.filter(([c, p]) => p && !t.has(nameOf(c))).map(([c]) => [nameOf(c), nameOf(c)]); };
  const free = places => { const t = taken(); return places.filter(([c, p]) => !p && !t.has(nameOf(c))).map(([c]) => [nameOf(c), nameOf(c)]); };
  function refresh() {
    if (!state || !layout) return;
    fill($("asPutRobot"), robots("putaway"));
    fill($("asWrapRobot"), robots("wrap"));
    const from = [...full(state.docks).map(([v, t]) => [v, `${t}  (inbound)`]), ...full(state.buffer).map(([v, t]) => [v, `${t}  (buffer)`])];
    fill($("asPutFrom"), from.length ? from : [["", "No pallets waiting"]]);
    fill($("asPutTo"), [["auto", "Nearest empty storage location (auto)"], ...free(state.buffer).map(([v, t]) => [v, `${t}  (free buffer spot)`])]);
    const unwrap = $("asWrapKind").value === "unwrap";
    $("asWrapLbl").textContent = unwrap ? "Post-wrap STP" : "Pre-wrap STP";
    fill($("asWrapPlace"), unwrap ? [["auto", "First free post-wrap STP"], ...free(state.postwrap)]
      : (full(state.prewrap).length ? full(state.prewrap) : [["", "No pallets on pre-wrap STPs"]]));
    const waiting = state.tasks.filter(t => t.status === "waiting");
    fill($("asPickTask"), waiting.length ? waiting.map(t => [t.id, `#${t.id} (${t.orders.length} orders${t.requested ? ", for " + t.requested : ""})`]) : [["", "No waiting pick tasks"]]);
    fill($("asPickRobot"), [["", "Any picker"], ...state.robots.filter(r => r.role === "picker").map(r => [r.name, r.name])]);
    renderQueue();
  }
  $("asWrapKind").onchange = refresh;

  // ---------- choosing a place by clicking the map ----------
  document.querySelectorAll("[data-pickmap]").forEach(b => b.onclick = () => {
    picking = b.dataset.pickmap;
    $("map").classList.add("picking");
    say("Click a place on the live map…");
    $("map").scrollIntoView({ block: "center", behavior: "smooth" });
  });
  $("map").addEventListener("click", e => {
    if (!picking) return;
    const r = Math.floor(e.offsetY / cell), c = Math.floor(e.offsetX / cell);
    const name = layout.names[r + "," + c];
    const sel = $(picking);
    picking = null; $("map").classList.remove("picking");
    if (!name) return say("That's not a place a pallet can go: try again with 📍.", true);
    if (![...sel.options].some(o => o.value === name)) {
      const o = document.createElement("option"); o.value = name; o.textContent = name + "  (from map)"; o.dataset.extra = "1"; sel.append(o);
    }
    sel.value = name;
    say(`${name} chosen.`);
    $("assignCard").scrollIntoView({ block: "center", behavior: "smooth" });
  });

  // ---------- assigning ----------
  $("asGo").onclick = async () => {
    const body = tab === "putaway"
      ? { kind: "putaway", robot: $("asPutRobot").value, source: $("asPutFrom").value, dest: $("asPutTo").value }
      : { kind: $("asWrapKind").value, robot: $("asWrapRobot").value,
          source: $("asWrapKind").value === "wrap" ? $("asWrapPlace").value : null,
          dest: $("asWrapKind").value === "unwrap" ? $("asWrapPlace").value : null };
    body.first = $("asFirst").checked;
    try {
      const t = await post("/api/assign", body);
      say(`Task ${t.id}: ${t.what} ${t.source} → ${t.dest}, ${t.robot || "next free robot"}`);
    } catch (e) { say(e.message, true); }
  };
  $("asPickGo").onclick = async () => {
    if (!$("asPickTask").value) return say("There's no waiting pick task to give.", true);
    try {
      await post("/api/assign/pick", { id: +$("asPickTask").value, robot: $("asPickRobot").value });
      say(`Pick task #${$("asPickTask").value} given to ${$("asPickRobot").value || "any picker"}`);
    } catch (e) { say(e.message, true); }
  };

  // ---------- the queue of hand-assigned tasks ----------
  function renderQueue() {
    const list = (state.manual || []).slice().sort((a, b) => ({ running: 0, waiting: 1, done: 2 }[a.status] - { running: 0, waiting: 1, done: 2 }[b.status]));
    const box = $("asQueue"), sig = JSON.stringify(list.map(t => [t.id, t.status, t.note, t.ran_on, t.dest]));
    $("asCount").textContent = list.filter(t => t.status !== "done").length ? `(${list.filter(t => t.status !== "done").length} open)` : "";
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    if (!list.length) { box.innerHTML = `<div class="hintline">Nothing assigned by hand yet.</div>`; return; }
    box.replaceChildren(...list.map(t => {
      const d = document.createElement("div"); d.className = "aq " + t.status;
      const top = document.createElement("div"); top.textContent = `${t.id}. ${t.what}: ${t.source} → ${t.dest}`;
      const btns = document.createElement("div"); btns.className = "btns";
      if (t.status === "waiting") for (const [label, title, act] of [["↑", "Earlier in the queue", "up"], ["↓", "Later in the queue", "down"], ["✕", "Remove", "cancel"]]) {
        const b = document.createElement("button"); b.className = "small"; b.textContent = label; b.title = title;
        b.onclick = () => post(act === "cancel" ? "/api/assign/cancel" : "/api/assign/move", { id: t.id, up: act === "up" })
          .then(() => say(act === "cancel" ? `Task ${t.id} removed` : `Task ${t.id} moved`)).catch(e => say(e.message, true));
        btns.append(b);
      }
      const who = document.createElement("div"); who.className = "w";
      who.textContent = t.status === "waiting" ? `${t.robot || "any free robot"} · ${t.note || "waiting"}`
        : t.status === "running" ? `${t.ran_on} is doing it now` : `done by ${t.ran_on}`;
      d.append(top, btns, who);
      return d;
    }));
  }

  setInterval(refresh, 500);
})();
