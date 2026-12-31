// The clickable data-model map. Adapted from the ring drawing of the earlier screening studio.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const FIRST = 150, PITCH = 76, WIDTH = 62;
  const make = (tag, attrs, parent, text) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    parent?.append(el);
    return el;
  };

  async function start(root) {
    const base = root.querySelector("img").src.replace(/map\.svg.*$/, "");
    const data = await (await fetch(`${base}map.json`)).json();
    const tables = new Map(data.tables.map((t) => [t.name, { ...t, feeds: [] }]));
    for (const t of tables.values()) for (const s of t.reads) tables.get(s).feeds.push(t.name);
    const levels = [...new Set(data.tables.map((t) => t.level))].sort((a, b) => a - b);
    const mid = FIRST + PITCH * levels.length + 20;
    const at = (r, a) => [mid + r * Math.cos(a), mid + r * Math.sin(a)];

    root.innerHTML = `<div class="map-bar"><input type="search" list="map-names" placeholder="Find a table or field" aria-label="Find a table or field"><datalist id="map-names"></datalist>
      <span><button type="button" data-zoom="0.8" aria-label="Zoom out">−</button><button type="button" data-zoom="0">Reset</button><button type="button" data-zoom="1.25" aria-label="Zoom in">+</button></span></div>
      <div class="map-body"><div class="map-draw"></div><aside class="map-panel" aria-live="polite"></aside></div>`;
    const svg = make("svg", { role: "group", "aria-label": "Data model map" }, root.querySelector(".map-draw"));
    const panel = root.querySelector(".map-panel");
    make("circle", { cx: mid, cy: mid, r: mid - 4, class: "map-bed" }, svg);
    const wedges = new Map();

    for (const level of levels) {
      const names = data.tables.filter((t) => t.level === level).map((t) => t.name);
      const inner = FIRST + PITCH * level, outer = inner + WIDTH, step = (2 * Math.PI) / names.length;
      const color = data.colors[level % data.colors.length];
      names.forEach((name, i) => {
        const a = -Math.PI / 2 + step * i + 0.006, b = -Math.PI / 2 + step * (i + 1) - 0.006;
        const big = b - a > Math.PI ? 1 : 0, angle = (a + b) / 2, radius = (inner + outer) / 2;
        const g = make("g", { class: "map-table", tabindex: 0, role: "button", "aria-label": `${name}, level ${level}` }, svg);
        g.style.setProperty("--c", color);
        make("path", { d: `M${at(outer, a)}A${outer} ${outer} 0 ${big} 1 ${at(outer, b)}L${at(inner, b)}A${inner} ${inner} 0 ${big} 0 ${at(inner, a)}Z` }, g);
        const count = tables.get(name).fields.length;
        for (let f = 1; f < count; f++) {
          const angleF = a + ((b - a) * f) / count, [x1, y1] = at(outer - 9, angleF), [x2, y2] = at(outer, angleF);
          make("line", { x1, y1, x2, y2 }, g);
        }
        let turn = ((angle * 180) / Math.PI + 450) % 360;
        if (turn > 90 && turn < 270) turn += 180;
        const [x, y] = at(radius - 3, angle);
        make("text", { x, y, transform: `rotate(${turn} ${x} ${y})`, "font-size": Math.min(15, ((b - a) * radius) / (name.length * 0.6)) }, g, name);
        make("title", {}, g, `${name}: L${level}, ${count} fields`);
        g.addEventListener("click", () => !dragged && choose(name));
        g.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), choose(name)));
        wedges.set(name, { g, angle, radius });
      });
    }
    const lines = make("g", { class: "map-lines" }, svg);
    make("text", { x: mid, y: mid, class: "map-core" }, svg, "SigmaRail");

    const reach = (name, side) => {
      const seen = new Set(), todo = [...tables.get(name)[side]];
      while (todo.length) { const n = todo.pop(); if (!seen.has(n)) { seen.add(n); todo.push(...tables.get(n)[side]); } }
      return seen;
    };
    const page = (name) => new URL(`${base}tables/${name}/`, location.href).href;

    function clear() {
      svg.classList.remove("chosen");
      lines.replaceChildren();
      for (const { g } of wedges.values()) g.classList.remove("is-this", "is-up", "is-down");
      panel.innerHTML = "<p>Select a table to see what feeds it and what it feeds.</p><p>The middle ring is loaded data. The marks along the outer edge of a table are its fields.</p>";
      history.replaceState(null, "", location.pathname);
    }

    function choose(name) {
      const t = tables.get(name), up = reach(name, "reads"), down = reach(name, "feeds");
      svg.classList.add("chosen");
      for (const [n, { g }] of wedges) {
        g.classList.toggle("is-this", n === name);
        g.classList.toggle("is-up", up.has(n));
        g.classList.toggle("is-down", down.has(n));
      }
      lines.replaceChildren();
      const here = wedges.get(name), from = at(here.radius, here.angle);
      for (const [side, names] of [["up", t.reads], ["down", t.feeds]]) for (const n of names) {
        const w = wedges.get(n), to = at(w.radius, w.angle);
        make("path", { d: `M${from}Q${mid} ${mid} ${to}`, class: side }, lines);
      }
      const buttons = (names) => names.length
        ? `<ul>${[...names].sort((a, b) => tables.get(a).level - tables.get(b).level || a.localeCompare(b)).map((n) => `<li><button type="button" data-table="${n}">${n}</button> L${tables.get(n).level}</li>`).join("")}</ul>` : "<p>None.</p>";
      panel.innerHTML = `<h2>${name}</h2><p>L${t.level} · ${t.fields.length} fields</p><p></p><p><a href="${page(name)}">Open the table's page</a></p>
        <h3 class="up">Reads from</h3>${buttons(t.reads)}<h3 class="down">Feeds</h3>${buttons(t.feeds)}
        <p>In all, ${up.size} tables lead to this one, and ${down.size} depend on it.</p><button type="button" data-clear>Clear</button>`;
      panel.querySelectorAll("p")[1].textContent = t.purpose;
      history.replaceState(null, "", `#${name}`);
    }
    panel.addEventListener("click", (e) => {
      if (e.target.dataset.table) choose(e.target.dataset.table);
      else if ("clear" in e.target.dataset) clear();
    });

    // Search: a table name, or table.field.
    const list = root.querySelector("datalist"), input = root.querySelector("input");
    for (const t of tables.values()) {
      list.append(new Option("", t.name));
      for (const f of t.fields) list.append(new Option("", `${t.name}.${f}`));
    }
    input.addEventListener("input", () => {
      const name = input.value.trim().split(".")[0];
      if (tables.has(name)) choose(name);
    });

    // Zoom and drag.
    let view = [0, 0, 2 * mid], dragged = false, down = null;
    const show = () => svg.setAttribute("viewBox", `${view[0]} ${view[1]} ${view[2]} ${view[2]}`);
    root.querySelector(".map-bar").addEventListener("click", (e) => {
      const by = e.target.dataset.zoom;
      if (by === undefined) return;
      if (by === "0") view = [0, 0, 2 * mid];
      else {
        const size = Math.min(2 * mid, Math.max(mid / 3, view[2] / Number(by)));
        view = [view[0] + (view[2] - size) / 2, view[1] + (view[2] - size) / 2, size];
      }
      show();
    });
    svg.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY, ...view]; dragged = false; });
    window.addEventListener("pointerup", () => { down = null; });
    svg.addEventListener("pointermove", (e) => {
      if (!down) return;
      const dx = e.clientX - down[0], dy = e.clientY - down[1], scale = view[2] / svg.clientWidth;
      if (Math.abs(dx) + Math.abs(dy) > 5) dragged = true;
      if (dragged) { view = [down[2] - dx * scale, down[3] - dy * scale, view[2]]; show(); }
    });
    show();
    const wanted = location.hash.slice(1);
    if (tables.has(wanted)) choose(wanted); else clear();
    window.addEventListener("hashchange", () => tables.has(location.hash.slice(1)) && choose(location.hash.slice(1)));
  }

  const root = document.getElementById("model-map");
  if (root) start(root).catch((error) => { root.insertAdjacentHTML("beforeend", "<p>The clickable map could not load. This is the still picture.</p>"); console.error(error); });
})();
