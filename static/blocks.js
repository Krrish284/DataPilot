// Shared renderer for result blocks. Used by the app and by exported dashboards.
// All file- and AI-derived text goes through textContent, never innerHTML.
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (["value", "checked", "disabled", "selected"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter(k => k !== null && k !== undefined && k !== false));
  return el;
}

// Checked with a colour-blindness validator against the dark card colour. Scatter groups also get distinct marker shapes.
const SERIES = ["#e8468f", "#c99400", "#1f7a3d", "#a640a8", "#e8641f", "#b8333f"];
const SHAPES = ["circle", "rect", "triangle", "rectRot", "star", "crossRot"];
let liveCharts = [];

function fmt(v) {
  if (v === null || v === undefined) return "–";
  if (typeof v !== "number") return String(v);
  if (Number.isInteger(v)) return Math.abs(v) < 10000 ? String(v) : v.toLocaleString("en-US");
  return v.toLocaleString("en-US", { maximumFractionDigits: Math.abs(v) < 1 ? 4 : 2 });
}

function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map(p =>
    p.startsWith("**") && p.endsWith("**") && p.length > 4 ? h("strong", {}, p.slice(2, -2)) :
    p.startsWith("`") && p.endsWith("`") && p.length > 2 ? h("code", {}, p.slice(1, -1)) : p);
}

function markdown(src) {
  const root = h("div", { class: "md" });
  let list = null, code = null;
  const rows = [];
  const flushTable = () => {
    if (!rows.length) return;
    const cells = rows.filter(r => !/^\|[\s:|-]+\|?$/.test(r)).map(r => r.replace(/^\||\|$/g, "").split("|"));
    root.append(h("div", { class: "scroll" }, h("table", {},
      cells.map((r, i) => h("tr", {}, r.map(c => h(i ? "td" : "th", {}, inline(c.trim()))))))));
    rows.length = 0;
  };
  for (const line of String(src).split("\n")) {
    if (line.startsWith("```")) { if (code) { root.append(code); code = null; } else code = h("pre", {}); continue; }
    if (code) { code.append(line + "\n"); continue; }
    if (line.trim().startsWith("|")) { rows.push(line.trim()); list = null; continue; }
    flushTable();
    let m;
    if ((m = line.match(/^(#{1,6})\s+(.*)/))) { root.append(h(m[1].length < 3 ? "h3" : "h4", {}, inline(m[2]))); list = null; }
    else if ((m = line.match(/^\s*(?:([-*•])|\d+[.)])\s+(.*)/))) {
      const type = m[1] ? "UL" : "OL";
      if (!list || list.tagName !== type) { list = h(type.toLowerCase(), {}); root.append(list); }
      list.append(h("li", {}, inline(m[2])));
    } else if (line.trim()) { root.append(h("p", {}, inline(line))); list = null; }
    else list = null;
  }
  flushTable();
  if (code) root.append(code);
  return root;
}

function drawChart(canvas, b) {
  const scatter = b.kind === "scatter", line = b.kind === "line", many = b.series.length > 1;
  const band = n => n.startsWith("Likely");
  const datasets = b.series.map((s, i) => {
    const color = band(s.name) ? "#9d8793" : SERIES[i % SERIES.length];
    return {
      label: s.name, data: s.data, borderColor: color, backgroundColor: color,
      borderWidth: line ? (band(s.name) ? 1 : 2) : 0, borderDash: band(s.name) ? [4, 4] : [],
      pointRadius: scatter ? 4 : line && b.labels.length < 2 ? 4 : 0, pointHoverRadius: 6, pointHitRadius: 10,
      borderRadius: 8, maxBarThickness: 28, tension: 0, pointStyle: scatter ? SHAPES[i % SHAPES.length] : "circle",
    };
  });
  const axis = (title, extra) => Object.assign({
    title: { display: !!title, text: title, color: "#c9b2bd" }, grid: { color: "#3a2b37" },
    ticks: { color: "#c9b2bd", maxRotation: 0, autoSkip: true,
      callback(v) { const s = this.type === "category" ? String(this.getLabelForValue(v)) : fmt(v); return s.length > 20 ? s.slice(0, 19) + "…" : s; } },
  }, extra);
  liveCharts.push(new Chart(canvas, {
    type: scatter ? "scatter" : b.kind,
    data: { labels: b.labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      indexAxis: b.horizontal ? "y" : "x",
      interaction: line ? { mode: "index", intersect: false } : { mode: "nearest", intersect: true },
      plugins: { legend: { display: many, labels: { color: "#fff3ea", boxWidth: 12 } },
        tooltip: { backgroundColor: "#0a0608", borderColor: "#ff5ca8", borderWidth: 2, titleColor: "#ffd84a", bodyColor: "#fff3ea", cornerRadius: 12, padding: 11 } },
      scales: {
        x: axis(b.x, scatter ? { type: "linear" } : { beginAtZero: !!b.horizontal }),
        y: axis(b.y, scatter || line ? {} : { beginAtZero: true }),
      },
    },
  }));
}

function dataTable(columns, rows) {
  const numeric = columns.map((_, i) => rows.some(r => typeof r[i] === "number") && rows.every(r => r[i] === null || typeof r[i] === "number"));
  return h("div", { class: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, columns.map((c, i) => h("th", { class: numeric[i] ? "num" : null }, c)))),
    h("tbody", {}, rows.map(r => h("tr", {}, r.map((v, i) => h("td", { class: numeric[i] ? "num" : null, title: String(v ?? "") }, fmt(v))))))));
}

function heatmap(b) {
  const color = v => v === null ? "transparent" : `rgba(${v >= 0 ? "232,70,143" : "201,148,0"},${Math.abs(v) * 0.85})`;
  const body = b.matrix.map((r, i) => h("tr", {}, h("th", {}, b.labels[i]), r.map(v => {
    const td = h("td", { class: "num" }, v === null ? "–" : v.toFixed(2));
    td.style.background = color(v);
    return td;
  })));
  return h("div", { class: "scroll" }, h("table", {}, h("tr", {}, h("th", {}), b.labels.map(l => h("th", {}, l))), body));
}

function renderBlock(b, env) {
  const card = (title, ...kids) => h("div", { class: "card" }, title ? h("h3", {}, title) : null, kids);
  switch (b.type) {
    case "markdown": return card(null, markdown(b.text));
    case "metrics": return h("div", { class: "metrics" }, b.items.map(m => h("div", { class: "metric" }, h("span", {}, m.label), h("b", {}, fmt(m.value)))));
    case "notes": return card(b.title, h("div", { class: "md" }, h("ul", {}, b.items.map(i => h("li", {}, i)))));
    case "table": return card(b.title, dataTable(b.columns, b.rows),
      b.total > b.rows.length ? h("p", { class: "muted small" }, `Showing ${b.rows.length} of ${b.total.toLocaleString("en-US")} rows.`) : null);
    case "heatmap": return card(b.title, heatmap(b));
    case "chart": {
      const canvas = h("canvas", { role: "img", "aria-label": b.title });
      const el = card(b.title, h("div", { class: "plot" }, canvas));
      if (b.kind === "line") el.classList.add("wide");
      if (b.kind !== "scatter") el.append(h("details", {}, h("summary", {}, "View as table"),
        dataTable([b.x || b.y || "Label", ...b.series.map(s => s.name)], b.labels.map((l, i) => [l, ...b.series.map(s => s.data[i])]))));
      requestAnimationFrame(() => drawChart(canvas, b));
      return el;
    }
    case "code": return card(b.title, h("pre", {}, b.text));
    case "passages": return card(b.title, b.items.map(p => h("div", { class: "passage" }, h("strong", {}, p.label + "  "), p.text)));
    case "pages": return card("Document text", b.pages.map((p, i) => h("details", { open: i === 0 }, h("summary", {}, p.label), h("pre", {}, p.text))),
      b.total > b.pages.length ? h("p", { class: "muted small" }, `Showing ${b.pages.length} of ${b.total}. Download the text file for the rest.`) : null);
    case "files": return h("div", { class: "row" }, b.items.map(f =>
      env && env.fileUrl ? h("a", { class: "btn download", href: env.fileUrl(f.name), download: f.name }, "Download " + f.name) : null));
    case "group": { const box = h("div", {}); renderBlocks(box, b.blocks, env); return box; }
    case "filters": return env && env.filters ? env.filters(b) : h("div", {});
    default: return h("div", {});
  }
}

// Consecutive charts share a responsive grid.
function renderBlocks(target, blocks, env) {
  const wrap = h("div", { class: "blocks" });
  let grid = null;
  for (const b of blocks) {
    if (b.type === "chart") {
      if (!grid) { grid = h("div", { class: "charts" }); wrap.append(grid); }
      grid.append(renderBlock(b, env));
    } else { grid = null; wrap.append(renderBlock(b, env)); }
  }
  target.append(wrap);
}
