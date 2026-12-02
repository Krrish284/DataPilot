"use strict";
const S = { user: null, config: {}, providers: [], conns: [], datasets: [], catalog: [], view: "work",
  datasetId: null, connId: null, useAi: true, purpose: "", plan: null, run: null, busy: "" };
const root = document.getElementById("app");

async function api(path, opts = {}) {
  const headers = { "X-Requested-With": "datapilot" };
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  let res;
  try { res = await fetch("/api" + path, { method: opts.method || "GET", headers, body, credentials: "same-origin" }); }
  catch { throw new Error("Can't reach the server. Check that it's running."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && S.user) { S.user = null; render(); }
    throw new Error(typeof data.detail === "string" ? data.detail : "The request failed. Check the fields and try again.");
  }
  return data;
}

let toastTimer;
function toast(msg, bad) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = bad ? "bad" : "";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.textContent = ""), bad ? 8000 : 3500);
}
const guard = fn => async (...a) => { try { await fn(...a); } catch (e) { S.busy = ""; toast(e.message, true); render(); } };
const savePrefs = () => api("/prefs", { method: "PUT", body: {
  connection_id: S.connId, dataset_id: S.datasetId, purpose: S.purpose, use_ai: S.useAi, run_id: S.run ? S.run.id : null } }).catch(() => {});
const store = {
  get(k) { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
  set(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} },
};

const option = (value, label, current) => h("option", { value, selected: String(value) === String(current ?? "") }, label);
const field = (label, control) => h("label", { class: "field" }, label, control);
const brand = () => h("div", { class: "brand" }, h("i", {}), "DataPilot");
const tint = (el, color) => (el.style.setProperty("--c", `var(--${color})`), el);
const HUES = ["pink", "orange", "lemon", "lime", "orchid", "mango"];
const STEP_HUE = { read_document: "lemon", extract_tables: "lemon", clean: "lime", profile: "lemon", statistics: "orchid", dashboard: "pink",
  predict: "orchid", forecast: "mango", cluster: "orange", anomaly: "orange", text_analysis: "pink", summarize: "mango",
  document_qa: "orchid", ask_data: "orchid", convert: "lime" };
const EXT_HUE = { pdf: "pink", csv: "lime", tsv: "lime", xlsx: "lemon", xls: "lemon", docx: "orchid", pptx: "orange", json: "mango" };
const fileTag = name => { const ext = (name.includes(".") ? name.split(".").pop() : "file").toLowerCase();
  return tint(h("span", { class: "tag" }, ext.slice(0, 7).toUpperCase()), EXT_HUE[ext] || "orchid"); };

const ICONS = {
  explore: "M10 4a6 6 0 1 0 0 12a6 6 0 0 0 0-12M15 15l5 5", clean: "M4 20l9-9M14 4l1.5 4.5L20 10l-4.500 1.500L14 16l-1.5-4.5L8 10l4.500-1.500z",
  dash: "M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z", predict: "M12 3a9 9 0 1 0 9 9M12 8a4 4 0 1 0 4 4M12 12l8-8",
  forecast: "M3 17l6-6l4 4l8-9M15 6h6v6", segment: "M7 4a3 3 0 1 0 0 6a3 3 0 0 0 0-6M17 6a3 3 0 1 0 0 6a3 3 0 0 0 0-6M9 14a3 3 0 1 0 0 6a3 3 0 0 0 0-6",
  alert: "M12 4l9 16H3zM12 10v4M12 17v.5", stats: "M5 20v-7M12 20V4M19 20v-11", read: "M6 3h9l4 4v14H6zM9 11h7M9 15h7",
  short: "M4 6h16M4 12h11M4 18h7", table: "M4 5h16v14H4zM4 10h16M10 10v9", ask: "M4 5h16v11H10l-5 4v-4H4zM10 9a2 2 0 1 1 2 2v1",
};
function svg(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  el.append(...kids.flat(2));
  return el;
}
const icon = name => svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, svg("path", { d: ICONS[name] }));

function celebrate() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  for (let i = 0; i < 60; i++) {
    const bit = h("i", { class: "confetti", "aria-hidden": "true" });
    bit.style.left = Math.random() * 100 + "vw";
    bit.style.background = `var(--${HUES[i % HUES.length]})`;
    bit.style.animationDelay = Math.random() * 0.35 + "s";
    bit.style.setProperty("--dx", (Math.random() * 160 - 80) + "px");
    bit.style.setProperty("--turn", (Math.random() * 900 - 450) + "deg");
    document.body.append(bit);
    setTimeout(() => bit.remove(), 2300);
  }
}

// Interactive example pipelines on the sign-in page.
const DEMOS = [
  ["Clean and forecast", "lemon", [["Upload", "sales.xlsx"], ["Clean", "fix the gaps"], ["Forecast", "next 6 months"], ["Done", "chart and CSV"]]],
  ["Build a dashboard", "pink", [["Upload", "orders.csv"], ["Explore", "check columns"], ["Dashboard", "charts, filters"], ["Done", "HTML export"]]],
  ["Ask my PDF", "mango", [["Upload", "policy.pdf"], ["Read", "page by page"], ["Search", "find passages"], ["Done", "cited answer"]]],
];
function playground() {
  const stage = h("div", {});
  const buttons = DEMOS.map(([label], i) => h("button", { type: "button", class: "chip", onclick: () => show(i) }, label));
  const show = n => {
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(i === n)));
    const [label, hue, stops] = DEMOS[n], at = [[70, 60], [250, 150], [430, 60], [590, 150]];
    const line = "M70 60 H130 L190 150 H310 L370 60 H490 L550 150 H590";
    const map = svg("svg", { class: "metro", viewBox: "0 0 660 215", role: "img", "aria-label": `Example pipeline: ${label}` },
      svg("path", { class: "track", d: line }), svg("path", { class: "flow", d: line }),
      stops.map(([name, detail], i) => {
        const [x, y] = at[i], top = y < 100;
        const a = svg("text", { x, y: top ? y - 38 : y + 38 }), b = svg("text", { class: "sub", x, y: top ? y - 20 : y + 57 });
        a.textContent = name; b.textContent = detail;
        return [svg("circle", { cx: x, cy: y, r: 13 }), a, b];
      }));
    stage.replaceChildren(tint(map, hue));
  };
  show(0);
  return h("div", { class: "playground" }, h("div", { class: "chips" }, buttons), stage);
}

// ---------- sign in ----------
function authView(mode = "login") {
  const email = h("input", { type: "email", name: "email", autocomplete: "username", required: true, value: store.get("dp_email") });
  const name = h("input", { name: "name", autocomplete: "name" });
  const pass = h("input", { type: "password", name: "password", required: true, minlength: mode === "login" ? null : 8,
    autocomplete: mode === "login" ? "current-password" : "new-password" });
  const remember = h("input", { type: "checkbox", checked: true });
  const err = h("p", { class: "error", role: "alert" });
  const submit = h("button", { class: "btn primary big", type: "submit" }, mode === "login" ? "Sign in" : "Create account");
  const form = h("form", { class: "stack panel", onsubmit: async e => {
    e.preventDefault(); submit.disabled = true; err.textContent = "";
    try {
      await api("/auth/" + (mode === "login" ? "login" : "register"), { method: "POST",
        body: { email: email.value, password: pass.value, name: name.value, remember: remember.checked } });
      store.set("dp_email", remember.checked ? email.value : "");
      await boot();
    } catch (ex) { err.textContent = ex.message; submit.disabled = false; }
  } },
    brand(), h("h2", {}, mode === "login" ? "Sign in" : "Create your account"),
    mode === "register" ? field("Name", name) : null,
    field("Email", email), field(mode === "login" ? "Password" : "Password (8 or more characters)", pass),
    h("label", { class: "check" }, remember, "Keep me signed in on this device"),
    err, submit,
    S.config.signup === false ? null : h("button", { type: "button", class: "btn quiet", onclick: () => root.replaceChildren(authView(mode === "login" ? "register" : "login")) },
      mode === "login" ? "New here? Create an account" : "Have an account? Sign in"));
  return h("div", { class: "auth" },
    h("section", { class: "auth-story" }, h("h1", {}, h("span", {}, "Messy data in."), h("span", {}, "Answers out.")),
      h("p", {}, "Drop in a file and say what you need. DataPilot picks the steps, runs them and shows its working. Try an example:"),
      playground()),
    h("section", { class: "auth-form" }, form));
}

// ---------- shell ----------
function render() {
  liveCharts.forEach(c => c.destroy()); liveCharts = [];
  if (!S.user) return root.replaceChildren(authView());
  const nav = [["work", "Analysis", "mango"], ["history", "History", "lemon"], ["files", "My files", "lime"], ["ai", "AI providers", "pink"], ["account", "Account", "orchid"]];
  const views = { work: workView, history: historyView, files: filesView, ai: aiView, account: accountView };
  root.replaceChildren(h("div", { class: "shell" },
    h("nav", { class: "side" }, brand(),
      nav.map(([id, label, hue]) => tint(h("button", { class: "nav", "aria-current": S.view === id ? "page" : null, onclick: () => go(id) }, h("i", {}), label), hue)),
      h("div", { class: "who" }, h("div", { class: "small muted" }, S.user.email),
        h("button", { class: "btn quiet", onclick: guard(async () => { await api("/auth/logout", { method: "POST" }); location.reload(); }) }, "Sign out"))),
    h("main", {}, views[S.view]())));
}
const go = guard(async view => {
  S.view = view;
  if (view === "history") S.history = await api("/runs");
  render(); window.scrollTo(0, 0);
});
const header = (title, sub) => h("header", {}, h("h1", {}, title), h("p", {}, sub));

// ---------- analysis ----------
const currentDataset = () => S.datasets.find(d => d.id === S.datasetId);
const aiConn = () => (S.useAi ? S.connId : null);

const uploadFile = guard(async file => {
  if (!file) return;
  if (file.size > S.config.max_upload_mb * 1048576) throw new Error(`The file is over the ${S.config.max_upload_mb} MB limit.`);
  S.busy = "upload"; render();
  const form = new FormData(); form.append("file", file);
  const d = await api("/datasets", { method: "POST", body: form });
  S.datasets.unshift(d); S.datasetId = d.id; S.plan = null; S.run = null; S.busy = "";
  savePrefs(); render();
});

function dropZone() {
  const input = h("input", { type: "file", id: "file", onchange: e => uploadFile(e.target.files[0]) });
  return h("label", { class: "drop",
    ondragover: e => { e.preventDefault(); e.currentTarget.classList.add("over"); },
    ondragleave: e => e.currentTarget.classList.remove("over"),
    ondrop: e => { e.preventDefault(); uploadFile(e.dataTransfer.files[0]); } },
    input, S.busy === "upload" ? h("div", {}, h("span", { class: "spinner" }), " Reading your file. Scanned documents take longer.") :
    h("div", {}, h("div", { class: "stickers", "aria-hidden": "true" },
        [["CSV", "lime"], ["PDF", "pink"], ["XLSX", "lemon"], ["JSON", "mango"], ["DOCX", "orchid"], ["ZIP", "orange"]].map(([t, c]) => tint(h("span", { class: "tag" }, t), c))),
      h("h3", {}, "Drop a file here, or click to choose"),
      h("div", { class: "muted small" }, `CSV, Excel, PDF, Word, PowerPoint, JSON, Parquet, XML, SQLite, text, HTML, images or ZIP. Up to ${S.config.max_upload_mb} MB.`)));
}

function datasetSummary(d) {
  const s = d.summary;
  const parts = [];
  if (s.tables.length) parts.push(`${s.tables.length} table(s)`);
  if (s.pages) parts.push(`${s.pages} page(s) of text`);
  return h("div", { class: "panel stack" },
    h("div", { class: "row spread" }, h("div", { class: "row" }, fileTag(d.name), h("div", {}, h("h3", {}, d.name), h("div", { class: "muted small" }, parts.join(", ")))),
      h("button", { class: "btn", onclick: () => { S.datasetId = null; S.plan = null; S.run = null; savePrefs(); render(); } }, "Use another file")),
    s.notes.map(n => h("div", { class: "small muted" }, n)),
    s.tables.slice(0, 20).map((t, i) => h("details", { open: i === 0 && !s.pages },
      h("summary", {}, `${t.name}: ${t.rows.toLocaleString("en-US")} rows, ${t.columns.length} columns`),
      dataTable(t.columns.map(c => c.name), t.preview))),
    s.excerpt ? h("details", {}, h("summary", {}, "Text preview"), h("pre", {}, s.excerpt)) : null);
}

function suggestions(d) {
  const out = [];
  if (d.summary.tables.length) out.push(["Analyse the data", "Explore and analyse this data", "explore", "lemon"], ["Clean it", "Clean this data", "clean", "lime"],
    ["Build a dashboard", "Build a dashboard", "dash", "pink"], ["Predict a column", "Predict ", "predict", "orchid"], ["Forecast", "Forecast the next 6 periods", "forecast", "mango"],
    ["Find segments", "Segment similar rows into groups", "segment", "orange"], ["Spot anomalies", "Find anomalies and unusual rows", "alert", "pink"], ["Run statistics", "Run statistical tests for correlations and group differences", "stats", "lemon"]);
  if (d.summary.pages) out.push(["Read the document", "Read this document and extract the text", "read", "lemon"], ["Summarise it", "Summarise this document", "short", "mango"],
    ["Extract tables", "Extract tables to Excel", "table", "lime"], ["Ask a question", "What ", "ask", "orchid"]);
  return out;
}

function aiPicker() {
  if (!S.conns.length) return h("div", { class: "small muted" }, "No AI provider connected. Steps are picked by keyword rules, and core analysis still works. ",
    h("button", { class: "btn", onclick: () => go("ai") }, "Connect an AI provider"));
  const use = h("input", { type: "checkbox", checked: S.useAi, onchange: e => { S.useAi = e.target.checked; S.plan = null; savePrefs(); render(); } });
  return h("div", { class: "stack" }, h("label", { class: "check" }, use, "Use AI to choose steps and explain results"),
    S.useAi ? [field("AI connection", h("select", { onchange: e => { S.connId = Number(e.target.value); savePrefs(); } },
      S.conns.map(c => option(c.id, `${c.label}: ${c.model || "no model picked"}`, S.connId)))),
      h("div", { class: "small muted" }, "Your provider receives your purpose, column names, a few sample values, computed results and, for document or text steps, parts of the text. Provider charges may apply.")] : null);
}

const makePlan = guard(async () => {
  if (!S.purpose.trim()) throw new Error("Describe what you want to do with this file.");
  S.busy = "plan"; S.plan = null; S.run = null; render();
  S.plan = await api("/plan", { method: "POST", body: { dataset_id: S.datasetId, purpose: S.purpose, connection_id: aiConn() } });
  S.busy = ""; savePrefs(); render();
});

const runPlan = guard(async () => {
  S.busy = "run"; S.run = null; render();
  S.run = await api("/run", { method: "POST", body: { dataset_id: S.datasetId, purpose: S.purpose, connection_id: aiConn(), steps: S.plan.steps } });
  S.busy = ""; savePrefs(); render();
  document.getElementById("results")?.scrollIntoView();
  if (S.run.sections.some(s => s.ok)) celebrate();
});

function paramControl(step, p, ds) {
  const set = v => { v === "" ? delete step.params[p.key] : (step.params[p.key] = v); };
  const value = step.params[p.key] ?? "";
  const tables = ds.summary.tables;
  if (p.type === "table") {
    if (tables.length < 2) return null;
    return field(p.label, h("select", { onchange: e => { set(e.target.value); for (const q of S.catalog.find(c => c.id === step.id).params) if (q.type === "column") delete step.params[q.key]; render(); } },
      option("", "Automatic (largest)", value), tables.map(t => option(t.name, t.name, value))));
  }
  if (p.type === "column") {
    const main = tables.find(t => t.name === step.params.table) || tables.reduce((a, b) => (!a || b.rows * b.columns.length > a.rows * a.columns.length ? b : a), null);
    return field(p.label, h("select", { onchange: e => set(e.target.value) }, option("", "Automatic", value),
      (main ? main.columns : []).map(c => option(c.name, c.name, value))));
  }
  if (p.type === "select") return field(p.label, h("select", { onchange: e => set(e.target.value) },
    p.options.map(o => option(o, ({ "": "Automatic", fill: "Fill them", keep: "Keep", drop: "Drop those rows", remove: "Remove", flag: "Flag only", cap: "Cap to normal range",
      sum: "Total", mean: "Average", classification: "Classification", regression: "Regression", xlsx: "Excel", csv: "CSV", json: "JSON", parquet: "Parquet", D: "Daily", W: "Weekly", MS: "Monthly", QS: "Quarterly", YS: "Yearly" })[o] || o, value || p.default))));
  return field(p.label, h("input", { type: p.type === "number" ? "number" : "text", min: p.type === "number" ? "0" : null, step: "any",
    value: value || p.default, oninput: e => set(e.target.value) }));
}

function planEditor(ds) {
  const has = { table: ds.summary.tables.length > 0, text: ds.summary.pages > 0 };
  has.any = has.table || has.text;
  const used = new Set(S.plan.steps.map(s => s.id));
  const order = S.catalog.map(c => c.id);
  const add = h("select", { "aria-label": "Add a step", onchange: e => {
    S.plan.steps.push({ id: e.target.value, params: ["ask_data", "document_qa"].includes(e.target.value) ? { question: S.purpose } : {}, reason: "Added by you." });
    S.plan.steps.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id)); render();
  } }, option("", "Add another step…"), S.catalog.filter(c => has[c.needs] && !used.has(c.id)).map(c => option(c.id, `${c.name}: ${c.does}`)));
  const flowmap = h("div", { class: "flowmap", "aria-hidden": "true" }, S.plan.steps.map((step, i) =>
    [i ? h("b", {}) : null, tint(h("span", {}, S.catalog.find(c => c.id === step.id).name), STEP_HUE[step.id])]));
  return h("div", { class: "stack" + (S.busy === "run" ? " running" : "") },
    flowmap,
    S.plan.warning ? h("div", { class: "warnbox" }, S.plan.warning) : null,
    h("div", { class: "small muted" }, (S.plan.planner === "ai" ? "Chosen by your AI model." : "Chosen by keyword rules.") + " Check the steps and settings before running."),
    h("div", {}, S.plan.steps.map((step, i) => {
      const spec = S.catalog.find(c => c.id === step.id);
      const controls = spec.params.map(p => paramControl(step, p, ds)).filter(Boolean);
      return tint(h("div", { class: "node" }, h("div", { class: "row spread" }, h("h3", {}, spec.name),
        h("button", { class: "btn quiet danger", onclick: () => { S.plan.steps.splice(i, 1); render(); } }, "Remove")),
        h("div", { class: "muted small" }, spec.does + (S.plan.planner === "ai" && step.reason ? " Why: " + step.reason : "")),
        controls.length ? h("div", { class: "params" }, controls) : null), STEP_HUE[step.id]);
    })),
    add,
    S.busy === "run" ? h("div", { class: "running-card", role: "status" }, h("h3", {}, "Running your pipeline"), h("div", { class: "runbar" }, h("i", {})),
      h("div", { class: "small muted" }, "Model training and AI replies can take a few minutes.")) :
      h("div", {}, h("button", { class: "btn primary big", disabled: !S.plan.steps.length || !!S.busy, onclick: runPlan }, "Run pipeline")));
}

function resultsView(run) {
  const env = {
    fileUrl: name => `/api/runs/${run.id}/files/${encodeURIComponent(name)}`,
    filters: b => {
      const chosen = {};
      const bar = h("div", { class: "filters card" }, Object.entries(b.options).map(([col, vals]) =>
        field(col, h("select", { onchange: guard(async e => {
          chosen[col] = e.target.value;
          const blocks = await api("/dashboard", { method: "POST", body: { dataset_id: run.dataset_id, table: b.table, params: b.params, filters: chosen } });
          const group = bar.nextElementSibling;
          liveCharts = liveCharts.filter(c => group.contains(c.canvas) ? (c.destroy(), false) : true);
          group.replaceChildren(); renderBlocks(group, blocks, env);
        }) }, option("", "All"), vals.map(v => option(v, v))))));
      return bar;
    },
  };
  const box = h("div", { id: "results", class: "results-head" }, h("h1", {}, "Your results"));
  if (run.sections.length > 1) box.append(h("nav", { class: "jump", "aria-label": "Jump to a result" }, run.sections.map((s, i) =>
    h("button", { type: "button", class: "chip", onclick: () => document.getElementById("sec-" + i).scrollIntoView({ behavior: "smooth" }) }, s.name))));
  if (run.warning) box.append(h("div", { class: "warnbox" }, run.warning));
  if (run.insight) box.append(h("div", { class: "section" }, h("h2", {}, "What the results mean"),
    h("div", { class: "card insight" }, markdown(run.insight), h("p", { class: "muted small" }, "Written by AI from the results below. Check important figures against them."))));
  for (const [i, s] of run.sections.entries()) {
    const sec = tint(h("div", { class: "section", id: "sec-" + i }, h("h2", {}, s.name)), STEP_HUE[s.id] || "orchid");
    if (s.ok) renderBlocks(sec, s.blocks, env); else sec.append(h("div", { class: "warnbox" }, s.error));
    box.append(sec);
  }
  const ds = currentDataset();
  if (ds) {
    const ask = h("input", { placeholder: "Ask a follow-up question about this file", "aria-label": "Follow-up question" });
    box.append(h("form", { class: "panel row askbar", onsubmit: guard(async e => {
      e.preventDefault(); const q = ask.value.trim(); if (!q) return;
      const id = ds.summary.pages ? "document_qa" : "ask_data";
      if (id === "ask_data" && !aiConn()) throw new Error("Questions about table data need an AI provider. Connect one and turn AI on.");
      S.purpose = q; S.plan = { planner: "rules", warning: "", steps: [{ id, params: { question: q } }] };
      await runPlan();
    }) }, h("div", { style: "flex:1 1 260px" }, ask), h("button", { class: "btn primary", disabled: !!S.busy }, "Ask")));
  }
  return box;
}

function workView() {
  const ds = currentDataset();
  const purpose = h("textarea", { id: "purpose", maxlength: 3000, "aria-label": "Your purpose",
    placeholder: "For example: clean this sales data, build a dashboard and forecast revenue for the next 6 months",
    oninput: e => { S.purpose = e.target.value; if (S.plan) { S.plan = null; S.run = null; document.getElementById("planStage")?.replaceChildren(h("h2", {}, "Review the pipeline"), h("p", { class: "muted" }, "Your purpose changed. Choose the steps again.")); document.getElementById("results")?.remove(); } } });
  purpose.value = S.purpose;
  const stage = (n, title, state, ...kids) => h("li", { class: "stage " + state, "data-n": n }, h("h2", {}, title), kids);
  const planStage = stage(3, "Review the pipeline", !S.plan ? "locked" : S.run ? "done" : "active",
    S.plan && ds ? planEditor(ds) : h("p", { class: "muted" }, "The suggested steps appear here."));
  planStage.id = "planStage";
  return h("div", {}, header(`Hey ${S.user.name}, what are we solving?`, "Add a file, say what you want, then check the plan and run it."),
    h("ol", { class: "rail" },
      stage(1, "Add your data", ds ? "done" : "active", ds ? datasetSummary(ds) : [dropZone(),
        S.datasets.length ? h("div", { style: "margin-top:12px" }, field("Or reuse a saved file", h("select", { onchange: e => { S.datasetId = e.target.value; S.plan = null; S.run = null; savePrefs(); render(); } },
          option("", "Choose a file…"), S.datasets.map(d => option(d.id, d.name))))) : null]),
      stage(2, "Describe your purpose", !ds ? "locked" : S.plan ? "done" : "active",
        ds ? h("div", { class: "stack" }, purpose,
          h("div", { class: "missions" }, suggestions(ds).map(([label, text, art, hue]) => tint(h("button", { type: "button", class: "mission", "aria-pressed": String(S.purpose === text),
            onclick: () => { S.purpose = text; S.plan = null; S.run = null; render(); document.getElementById("purpose").focus({ preventScroll: true }); } }, icon(art), label), hue))),
          aiPicker(),
          h("div", { class: "row" }, h("button", { class: "btn primary big", disabled: !!S.busy, onclick: makePlan }, "Choose steps"),
            S.busy === "plan" ? h("span", { class: "spinner" }) : null)) : h("p", { class: "muted" }, "Add a file first.")),
      planStage),
    S.run ? resultsView(S.run) : null);
}

// ---------- history and files ----------
const when = s => new Date(s.replace(" ", "T") + "Z").toLocaleString();
const openRun = guard(async id => {
  const r = await api("/runs/" + id);
  S.run = r; S.datasetId = r.dataset_id; S.purpose = r.purpose; S.plan = { planner: "rules", warning: "", steps: r.plan };
  S.view = "work"; savePrefs(); render(); document.getElementById("results")?.scrollIntoView();
});

function historyView() {
  const list = S.history || [];
  return h("div", {}, header("History", "Every analysis you run is saved to your account."),
    list.length ? h("div", { class: "list" }, list.map(r => h("div", { class: "item" },
      fileTag(r.dataset), h("div", { class: "info" }, h("strong", {}, r.purpose), h("div", { class: "muted small" }, `${r.dataset}, ${when(r.created)}`)),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: () => openRun(r.id) }, "Open"),
        h("button", { class: "btn quiet danger", onclick: guard(async () => {
          if (!await ask("Delete this result and its downloads?", "Delete result")) return;
          await api("/runs/" + r.id, { method: "DELETE" }); if (S.run?.id === r.id) { S.run = null; S.plan = null; } await go("history");
        }) }, "Delete")))))
      : h("div", { class: "panel empty" }, h("p", { class: "muted" }, "No analyses yet. Your finished runs will show up here."), h("button", { class: "btn primary", onclick: () => go("work") }, "Go to Analysis")));
}

function filesView() {
  return h("div", {}, header("My files", "Uploads stay in your account until you delete them."),
    S.datasets.length ? h("div", { class: "list" }, S.datasets.map(d => h("div", { class: "item" },
      fileTag(d.name), h("div", { class: "info" }, h("strong", {}, d.name), h("div", { class: "muted small" }, `${(d.size / 1024).toLocaleString("en-US", { maximumFractionDigits: 1 })} KB, ${when(d.created)}`)),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: () => { S.datasetId = d.id; S.plan = null; S.run = null; savePrefs(); go("work"); } }, "Analyse"),
        h("button", { class: "btn quiet danger", onclick: guard(async () => {
          if (!await ask(`Delete ${d.name} and all results made from it?`, "Delete file")) return;
          await api("/datasets/" + d.id, { method: "DELETE" }); S.datasets = S.datasets.filter(x => x.id !== d.id);
          if (S.datasetId === d.id) { S.datasetId = null; S.plan = null; S.run = null; } savePrefs(); render();
        }) }, "Delete")))))
      : h("div", { class: "panel empty" }, h("p", { class: "muted" }, "No files yet. Upload your first one."), h("button", { class: "btn primary", onclick: () => go("work") }, "Go to Analysis")));
}

// ---------- AI providers ----------
const modelCache = {};
function connectionItem(c) {
  const listId = "models-" + c.id;
  const options = h("datalist", { id: listId }, (modelCache[c.id] || []).map(m => h("option", { value: m })));
  const model = h("input", { list: listId, value: c.model, placeholder: "Model name", "aria-label": `Model for ${c.label}`, onchange: guard(async () => {
    Object.assign(c, await api("/connections/" + c.id, { method: "PUT", body: { model: model.value } })); toast("Model saved.");
  }) });
  return h("div", { class: "item" + (S.connId === c.id ? " selected" : "") },
    h("div", { class: "info" }, h("strong", {}, c.label), h("div", { class: "muted small" }, `Key ${c.key_hint}, ${c.base_url}`)),
    h("div", { style: "flex:1 1 220px" }, model, options),
    h("div", { class: "row" },
      h("button", { class: "btn", onclick: guard(async () => {
        modelCache[c.id] = await api(`/connections/${c.id}/models`);
        options.replaceChildren(...modelCache[c.id].map(m => h("option", { value: m })));
        toast(`${modelCache[c.id].length} models loaded. Clear the model box to see them all.`);
      }) }, "Load models"),
      h("button", { class: "btn", onclick: guard(async () => {
        await api("/connections/" + c.id, { method: "PUT", body: { model: model.value } }); c.model = model.value;
        toast("Testing…"); const r = await api(`/connections/${c.id}/test`, { method: "POST" }); toast("Connection works. Model replied: " + r.reply);
      }) }, "Test"),
      S.connId === c.id ? h("span", { class: "small", style: "color:var(--lime);font-weight:700" }, "In use") :
        h("button", { class: "btn", onclick: () => { S.connId = c.id; S.useAi = true; savePrefs(); render(); } }, "Use this"),
      h("button", { class: "btn quiet danger", onclick: guard(async () => {
        if (!await ask(`Remove ${c.label} and its saved key?`, "Remove provider")) return;
        await api("/connections/" + c.id, { method: "DELETE" }); S.conns = S.conns.filter(x => x.id !== c.id);
        if (S.connId === c.id) S.connId = S.conns[0]?.id ?? null; savePrefs(); render();
      }) }, "Remove")));
}

const MONO = { openai: "OA", anthropic: "AN", gemini: "GE", xai: "xA", groq: "GQ", openrouter: "OR", mistral: "MI", deepseek: "DS", together: "TG",
  fireworks: "FW", cerebras: "CB", sambanova: "SN", deepinfra: "DI", nvidia: "NV", huggingface: "HF", moonshot: "MS", qwen: "QW", zai: "ZA",
  minimax: "MM", azure: "AZ", bedrock: "BR", ollama: "OL", lmstudio: "LM", custom: "+", cohere: "CO", perplexity: "PX" };
function aiView() {
  let chosen = "openai";
  const tiles = S.providers.map((p, i) => tint(h("button", { type: "button", class: "tile", "data-id": p.id, onclick: () => { chosen = p.id; key.value = ""; label.value = ""; model.value = ""; sync(); } },
    h("span", { class: "mono", "aria-hidden": "true" }, MONO[p.id] || p.name.slice(0, 2)), h("span", {}, p.name)), HUES[i % HUES.length]));
  const search = h("input", { type: "search", placeholder: "Search providers", "aria-label": "Search providers", oninput: () => {
    const q = search.value.trim().toLowerCase();
    tiles.forEach((t, i) => (t.hidden = q && !S.providers[i].name.toLowerCase().includes(q) && S.providers[i].id !== "custom"));
  }, onkeydown: e => { if (e.key === "Enter") e.preventDefault(); } });
  const picked = h("h3", {});
  const key = h("input", { type: "password", autocomplete: "off", placeholder: "Paste your key" });
  const base = h("input", { type: "url" }), model = h("input", { placeholder: "Optional: pick after connecting" }), label = h("input", { placeholder: "Optional" });
  const note = h("div", { class: "small muted" });
  const sync = () => { const p = S.providers.find(x => x.id === chosen); base.value = p.base_url; key.required = p.needs_key; note.textContent = p.note;
    picked.textContent = "Set up " + p.name; tiles.forEach(t => t.setAttribute("aria-pressed", String(t.dataset.id === chosen))); };
  sync();
  const button = h("button", { class: "btn primary big" }, "Connect");
  const form = h("form", { class: "panel stack", onsubmit: guard(async e => {
    e.preventDefault(); button.disabled = true;
    try {
      const r = await api("/connections", { method: "POST", body: { provider: chosen, api_key: key.value, base_url: base.value, model: model.value, label: label.value } });
      S.conns.push(r.connection); modelCache[r.connection.id] = r.models; S.connId = r.connection.id; S.useAi = true; savePrefs(); render();
      toast(r.warning || (r.connection.model ? "Connected." : "Connected. Now pick a model below."), !!r.warning);
    } finally { button.disabled = false; }
  }) }, h("h2", {}, "Add a provider"),
    search, h("div", { class: "tiles" }, tiles), picked,
    h("div", { class: "grid2" }, field("API key", key), field("Base URL", base), field("Model", model), field("Name for this connection", label)),
    note, h("div", { class: "small muted" }, "Keys are encrypted on the server and never sent back to your browser."), h("div", {}, button));
  return h("div", { class: "stack" }, header("AI providers", "Use your own API key. Anything with an OpenAI-compatible API works through “Custom”."),
    S.conns.length ? h("div", { class: "list" }, S.conns.map(connectionItem)) : null, form);
}

// ---------- account ----------
function accountView() {
  const cur = h("input", { type: "password", autocomplete: "current-password", required: true });
  const next = h("input", { type: "password", autocomplete: "new-password", minlength: 8, required: true });
  const del = h("input", { type: "password", autocomplete: "current-password", required: true });
  return h("div", {}, header("Account", S.user.email), h("div", { class: "grid2" },
    h("form", { class: "panel stack", onsubmit: guard(async e => {
      e.preventDefault(); await api("/account/password", { method: "POST", body: { current: cur.value, new: next.value } });
      cur.value = next.value = ""; toast("Password changed. Other devices were signed out.");
    }) }, h("h2", {}, "Change password"), field("Current password", cur), field("New password", next), h("div", {}, h("button", { class: "btn" }, "Change password"))),
    h("form", { class: "panel stack", onsubmit: guard(async e => {
      e.preventDefault(); if (!await ask("Delete your account, files, results and saved keys? This can't be undone.", "Delete account")) return;
      await api("/account/delete", { method: "POST", body: { password: del.value } }); store.set("dp_email", ""); location.reload();
    }) }, h("h2", {}, "Delete account"), h("p", { class: "muted small" }, "Removes your files, results and saved API keys."), field("Password", del), h("div", {}, h("button", { class: "btn danger" }, "Delete account")))));
}


// Own dropdown and dialog, so system highlight colours never appear.
function dress(select) {
  if (select.parentElement.classList.contains("dd")) return;
  const name = select.getAttribute("aria-label") || select.closest("label")?.firstChild?.textContent || "Choose";
  const text = h("span", {}), list = h("div", { class: "dd-list", role: "listbox", hidden: true });
  const button = h("button", { type: "button", class: "dd-btn", "aria-haspopup": "listbox", "aria-expanded": "false" }, text);
  const wrap = h("span", { class: "dd" });
  const sync = () => { text.textContent = select.options[select.selectedIndex]?.text || ""; button.setAttribute("aria-label", `${name}: ${text.textContent}`); };
  const close = () => { list.hidden = true; wrap.classList.remove("open"); button.setAttribute("aria-expanded", "false"); };
  button.addEventListener("click", e => {
    e.preventDefault();
    if (!list.hidden) return close();
    list.replaceChildren(...[...select.options].map((o, i) => h("button", { type: "button", role: "option", "aria-selected": String(i === select.selectedIndex),
      onclick: ev => { ev.preventDefault(); select.selectedIndex = i; close(); sync(); button.focus(); select.dispatchEvent(new Event("change")); } }, o.text)));
    list.hidden = false; wrap.classList.add("open"); button.setAttribute("aria-expanded", "true");
    (list.querySelector("[aria-selected=true]") || list.firstChild)?.focus({ preventScroll: true });
  });
  wrap.addEventListener("keydown", e => {
    if (e.key === "Escape") { close(); button.focus(); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (list.hidden) return button.click();
      const items = [...list.children], at = items.indexOf(document.activeElement);
      items[(at + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
    }
  });
  wrap.addEventListener("focusout", e => { if (!wrap.contains(e.relatedTarget)) setTimeout(() => { if (!wrap.contains(document.activeElement)) close(); }, 150); });
  document.addEventListener("pointerdown", e => { if (!wrap.contains(e.target)) close(); });
  select.addEventListener("change", sync);
  select.tabIndex = -1; select.setAttribute("aria-hidden", "true");
  select.replaceWith(wrap); wrap.append(button, list, select); sync();
}
new MutationObserver(() => document.querySelectorAll("select").forEach(dress)).observe(document.body, { childList: true, subtree: true });

function ask(message, action) {
  return new Promise(resolve => {
    const done = ok => { box.close(); box.remove(); resolve(ok); };
    const box = h("dialog", { oncancel: e => { e.preventDefault(); done(false); } }, h("div", { class: "stack" }, h("h2", {}, "Are you sure?"), h("p", {}, message),
      h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => done(true) }, action), h("button", { class: "btn quiet", autofocus: true, onclick: () => done(false) }, "Cancel"))));
    document.body.append(box); box.showModal();
  });
}

// ---------- start: restore the user's last workspace ----------
async function boot() {
  S.config = await api("/config");
  try { S.user = await api("/me"); } catch { S.user = null; return render(); }
  [S.providers, S.conns, S.datasets, S.catalog] = await Promise.all(["/providers", "/connections", "/datasets", "/pipelines"].map(p => api(p)));
  const p = S.user.prefs;
  S.connId = S.conns.some(c => c.id === p.connection_id) ? p.connection_id : S.conns[0]?.id ?? null;
  S.datasetId = S.datasets.some(d => d.id === p.dataset_id) ? p.dataset_id : null;
  S.purpose = p.purpose || ""; S.useAi = p.use_ai !== false;
  if (p.run_id && S.datasetId) {
    try { const r = await api("/runs/" + p.run_id); if (r.dataset_id === S.datasetId) { S.run = r; S.plan = { planner: "rules", warning: "", steps: r.plan }; } } catch {}
  }
  render();
}
boot().catch(e => toast(e.message, true));
