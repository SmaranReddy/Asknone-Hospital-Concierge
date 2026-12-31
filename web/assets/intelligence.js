// AskNone Intelligence: overview, questions, own reports, saved reports. The server decides what a person may count; this page only shows what it was given.
import { api, bare, busy, day, dialog, download, empty, failure, field, get, h, icon, inIndia, loading, options, post, put, rupees, session, toast, when, words } from "./lib.js";
import { bars, donut, legend, overTime } from "./charts.js";

const BASE = "/intelligence", TABS = [["overview", "Overview", "chart"], ["ask", "Ask", "chat"], ["build", "Build a report", "edit"], ["saved", "Saved and history", "save"]];
const PEOPLE = ["employee", "doctor"];                                  // listed by name, never ranked
const KIND = { request: ["request", "requests"], appointment: ["appointment", "appointments"], bill: ["bill", "bills"] };
let ui, book, owner = "", asked = null;                                  // book: the catalogue as this person may use it; asked: the last question of this session

export async function intelligence(ctx, parts, q, current) {
  ui = ctx;
  const who = `${session.token}/${ctx.me.hospital_id}`;
  if (owner !== who) { owner = who; book = asked = null; }
  const tab = parts[0] || "overview";
  book ||= await get(`${BASE}/catalogue`);
  if (!current()) return null;
  const body = { overview, ask: askPage, build, saved, report: stored }[tab];
  if (!body) return [ui.title("AskNone Intelligence"), empty("This page does not exist.", "info", h("a.btn", { href: "#/intelligence" }, "Go to the overview"))];
  const out = await body(q, current, parts[1]);
  return out && h("div.intel", {}, ui.title("AskNone Intelligence"), h("nav.tablist.panel", { "aria-label": "Intelligence" }, TABS.map(([key, text, ic]) => h("a", { href: `#/intelligence/${key}`, "aria-current": key === tab && "page", class: key === tab ? "on" : "" }, icon(ic, 18), text))), out);
}

// ---------------------------------------------------------------- one report, drawn the same way everywhere
const span = (p) => p.first === p.last ? day(p.first) : `${day(p.first)} to ${day(p.last)}`;
const facts = (doc) => { const p = doc.sections[0]?.result.period; return h("p.muted.meta", {}, p && `${doc.sections.every((x) => x.result.period.key === p.key) ? `${p.label}, ` : ""}${span(p)}${p.running ? ", still running" : ""} · `, `Counted for ${doc.scope_text || "you"} · Updated ${doc.as_of_text} (India time)`); };

function exports(doc) {
  if (!doc.can_export) return null;
  return h("div.exports", { role: "group", "aria-label": "Download" }, h("span", {}, icon("download", 18), "Download"), [["pdf", "PDF"], ["xlsx", "Excel"], ["csv", "CSV"]].map(([f, text]) => { const b = h("button.btn.small.quiet", { type: "button", onclick: () => busy(b, async () => { await download(`${BASE}/reports/${doc.id}/file?format=${f}`, `asknone-report-${doc.as_of.slice(0, 10)}-${doc.id.slice(-6).toLowerCase()}.${f}`); toast(`The ${text} file holds exactly the figures shown here.`); }) }, text); return b; }));
}

function about(metrics, result) {
  dialog("How this is calculated", [metrics.map((m) => h("section.about", {}, h("h3", {}, m.name), h("p", {}, m.about.definition), h("dl", {},
    [["Calculation", m.about.formula], ["Counted by", m.about.period_by], ["Department", m.about.department], ["Period", `${span(result.period)}, ${result.period.time_zone}`], result.comparison && m.basis !== "now" && ["Compared with", `${span(result.comparison)}${result.period.running ? ", up to the same time" : ""}`],
      ["Filters", result.filters.map((f) => `${f.name}: ${f.values.join(", ")}`).join("; ") || "None"], m.average && ["Shown as", "Average. The median is in the table"], ["Left out", m.left_out.map((x) => `${x.n} ${x.why}`).join(", ") || "Nothing"], ["Source", m.domain === "finance" ? "Bills of the hospital, read only" : "AskNone's own records of this hospital"], ["Availability", m.about.availability]]
      .filter((x) => x && x[1]).map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])), m.about.limits.length > 0 && h("p.muted", {}, `Limits: ${m.about.limits.join(" ")}`))), h("p.muted", {}, "The figures are calculated by fixed rules from recorded data, never by AI.")], true);
}

function delta(m) {
  const c = m.change;
  if (!c) return null;
  if (!c.text) return h("small.delta", {}, m.basis === "now" ? "Present situation" : "No earlier figure");
  const arrow = c.difference > 0 ? "▲" : c.difference < 0 ? "▼" : "", tone = c.small || c.good === undefined ? "" : c.good ? "good" : "bad";
  return h("small.delta", { class: tone, title: c.note || (m.previous && `Before: ${m.previous.text}`) }, arrow && h("span", { "aria-hidden": "true" }, arrow), h("span.sr", {}, c.difference > 0 ? "Up:" : c.difference < 0 ? "Down:" : ""), h("b", {}, c.text.replace(/^[+-]/, "")), h("span", {}, c.small ? "few cases" : `before: ${m.previous.text}`));
}
function basis(m, running) {
  if (m.unit === "percent" && m.total.n) return `${m.total.numerator} of ${m.total.denominator}`;
  if (m.unit === "minutes" && m.total.n) return `Average of ${m.total.n}. Median ${m.total.median < 60 ? `${m.total.median} min` : `${Math.floor(m.total.median / 60)} h ${Math.round(m.total.median % 60)} min`}`;
  if (m.unit === "inr" && m.total.n) return `${m.total.n} ${m.total.n === 1 ? "bill" : "bills"}`;
  return m.basis === "now" || (m.basis === "as_of" && running) ? "Now" : m.basis === "as_of" ? "At the end of the period" : "";
}
function tiles(result, drill) {
  return h("div.kpis", {}, result.metrics.map((m) => { const open = m.record && m.total.n > 0; return h(open ? "button.kpi" : "div.kpi", { type: open && "button", onclick: open ? () => drill(m, null) : null, "aria-describedby": null },
    h("span.kpi-name", {}, m.name), h("strong", { class: m.total.value === null ? "none" : "" }, m.total.text), h("small", {}, basis(m, result.period.running)), delta(m), open && h("span.sr", {}, "Show the records")); }));
}

// Sorting and pages in the browser: the figures are all here already.
function dataTable(result, drill) {
  const many = result.metrics, dim = result.group_by, value = (g) => g?.text || "No data", cell = (m, g) => m.record && g?.n > 0 ? h("button.link", { type: "button", "aria-label": `${value(g)}, ${m.name}, ${g.label ?? "total"}. Show the records`, onclick: () => drill(m, g.key === undefined ? null : g) }, value(g)) : value(g);
  if (!dim) return h("div.panel.table", {}, h("table", {}, h("thead", {}, h("tr", {}, ["Figure", "Value", "Based on", ...(result.comparison ? ["Period before", "Change"] : []), "Left out"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, many.map((m) => h("tr", {}, [["Figure", m.name], ["Value", cell(m, m.total)], ["Based on", basis(m, result.period.running) || "-"],
    ...(result.comparison ? [["Period before", m.previous?.text || "-"], ["Change", [m.change?.text || "-", m.change?.note && h("small.muted.block", {}, m.change.note)]]] : []), ["Left out", m.left_out.map((x) => `${x.n} ${x.why}`).join(", ") || "-"]].map(([k, v]) => h("td", { "data-label": k }, v)))))));
  const rows = many[0].groups.map((g) => ({ g, all: many.map((m) => m.groups.find((x) => x.key === g.key)) })), size = 25, fixed = PEOPLE.includes(dim);
  let sort = -1, up = true, page = 0, find = "";
  const box = h("div"), search = rows.length > 10 && h("input", { type: "search", "aria-label": `Find in ${result.group_name}`, placeholder: `Find ${result.group_name.toLowerCase()}`, oninput: (e) => { find = e.target.value.trim().toLowerCase(); page = 0; draw(); } });
  const by = (i) => { if (sort === i) up = !up; else { sort = i; up = i === 0; } page = 0; draw(); };
  const draw = () => {
    let list = rows.filter((r) => r.g.label.toLowerCase().includes(find));
    if (sort === 0) list = [...list].sort((a, b) => (["day", "week", "month"].includes(dim) ? a.g.key.localeCompare(b.g.key) : a.g.label.localeCompare(b.g.label)) * (up ? 1 : -1));
    if (sort > 0) list = [...list].sort((a, b) => ((a.all[sort - 1]?.value ?? -1) - (b.all[sort - 1]?.value ?? -1)) * (up ? 1 : -1));
    const pages = Math.max(1, Math.ceil(list.length / size)), heads = [result.group_name, ...many.map((m) => m.name)];
    put(box, h("div.panel.table", {}, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x, i) => h("th", { scope: "col", class: i ? "num" : "", "aria-sort": sort === i ? (up ? "ascending" : "descending") : null }, fixed && i ? x : h("button.sort", { type: "button", onclick: () => by(i) }, x, h("span", { "aria-hidden": "true" }, sort === i ? (up ? "▲" : "▼") : "↕")))))),
      h("tbody", {}, list.length ? list.slice(page * size, (page + 1) * size).map((r) => h("tr", {}, h("td", { "data-label": heads[0] }, r.g.label), many.map((m, i) => h("td.num", { "data-label": m.name }, cell(m, r.all[i]), r.all[i]?.previous && h("small.muted.block", {}, `before: ${r.all[i].previous.text}${r.all[i].change.text && r.all[i].change.difference ? ` (${r.all[i].change.text})` : ""}${r.all[i].change.small ? ", few cases" : ""}`), m.unit === "percent" && r.all[i]?.n > 0 && h("small.muted", {}, ` ${r.all[i].numerator} of ${r.all[i].denominator}`), m.unit === "minutes" && r.all[i]?.n > 0 && h("small.muted", {}, ` of ${r.all[i].n}`))))) : h("tr", {}, h("td", { colspan: heads.length }, "Nothing found."))),
      h("tfoot", {}, h("tr", {}, h("td", { "data-label": "" }, h("b", {}, "All together")), many.map((m) => h("td.num", { "data-label": m.name }, cell(m, m.total), delta(m))))))),
      pages > 1 && h("div.pages", {}, h("button.btn.small.quiet", { type: "button", disabled: !page, onclick: () => { page--; draw(); } }, "Back"), `Page ${page + 1} of ${pages}`, h("button.btn.small.quiet", { type: "button", disabled: page + 1 >= pages, onclick: () => { page++; draw(); } }, "Next")));
  };
  draw();
  const over = many.filter((m) => !m.adds_up && (m.unit === "count" || m.unit === "inr"));
  return h("div.stack", {}, search && h("div.filters", {}, search), box, over.length > 0 && h("p.muted.small-note", {}, `${over.map((m) => m.name).join(", ")}: the groups do not add up to the total, because ${["day", "week", "month"].includes(dim) ? "each one shows a situation at its own end or the same record can count in several" : "one record can belong to several"}.`));
}

function chart(section, drill) {
  const { result, title } = section, series = result.metrics.map((m, i) => ({ ...m, slot: i })), time = ["day", "week", "month"].includes(result.group_by);
  if (result.chart === "kpi") return tiles(result, drill);
  if (result.chart === "table") return dataTable(result, drill);
  if (series.every((m) => m.groups.every((g) => !g.n && !g.previous?.n))) return series.some((m) => m.total.text === "Not shown" || m.groups.some((g) => g.text === "Not shown")) ? empty("There are figures for this period that your role cannot be shown, because they would point to single bills.", "lock") : empty("Nothing was recorded for this period and these filters.", "chart");
  if (result.chart === "donut") return h("div.multiples", {}, series.map((m) => h("figure", {}, series.length > 1 && h("figcaption", {}, m.name), donut(m, { pick: drill }))));
  const sets = [];                                                      // one unit per axis, and never more than three metrics in one picture
  for (const m of series) { const set = sets.find((x) => x[0].unit === m.unit && series.filter((y) => y.unit === m.unit).length <= 3); if (set) set.push(m); else sets.push([m]); }
  return h("div", { class: sets.length > 1 ? "multiples" : "" }, sets.map((set) => {
    if (sets.length > 1 && set.length === 1) set = [{ ...set[0], slot: 0 }];
    const o = { unit: set[0].unit, pick: set.some((m) => m.record) ? (m, g) => drill(m, g) : null, label: set.map((m) => m.name).join(" and ") };
    return h("figure", {}, (sets.length > 1 || (set.length === 1 && set[0].name !== title && !title.startsWith(set[0].name))) && h("figcaption", {}, set.length === 1 ? set[0].name : ""), legend(set), time ? overTime(set, { ...o, pick: o.pick && ((list) => which(list, drill)), columns: result.chart === "bar" }) : bars(set, o));
  }));
}

// A point in time can belong to several lines: ask which records are meant.
function which(list, drill) {
  const full = list.filter(([m, g]) => m.record && g.n > 0);
  if (full.length === 1) return drill(...full[0]);
  if (!full.length) return void toast("There are no records behind this point.");
  const d = dialog(full[0][1].label, [h("p", {}, "Which records do you want to see?"), full.map(([m, g]) => h("button.btn.quiet", { type: "button", onclick: () => { d.close(); drill(m, g); } }, `${m.name}: ${g.text}`))]);
}

function sectionView(doc, section, n, single) {
  const drill = (m, g) => records(doc, n, m, g), result = section.result, picture = () => [single && result.group_by && result.comparison && result.chart !== "table" && h("div.totals", {}, tiles(result, drill)), chart(section, drill)], body = h("div.section-body", {}, picture()), plain = result.chart === "kpi" && !single;
  let table = false;
  const flip = result.chart !== "table" && h("button.icon", { type: "button", "aria-label": `Show ${section.title} as a table`, title: "Show as a table", "aria-pressed": "false", onclick: () => { table = !table; flip.setAttribute("aria-pressed", String(table)); put(body, table ? dataTable(result, drill) : picture()); } }, icon("table", 19));
  const small = result.metrics.filter((m) => m.change?.small).length;
  const left = result.metrics.filter((m) => m.left_out.length);
  return h("section.panel.section", { class: plain ? "wide" : "", "aria-label": section.title }, h("header", {}, h("h2", {}, section.title), h("div", {}, flip, h("button.icon", { type: "button", "aria-label": `How ${section.title} is calculated`, title: "How this is calculated", onclick: () => about(result.metrics, result) }, icon("info", 19)))),
    section.note && h("p.muted.small-note", {}, section.note), body, (left.length > 0 || small > 0) && h("p.muted.small-note", {}, [leftOut(left, result.metrics.length), small > 0 && "Few cases: too few to speak of a trend."].filter(Boolean).join(" ")));
}

function leftOut(metrics, all) {                                       // the same reason for several figures is said once
  const said = new Map();
  for (const m of metrics) { const text = m.left_out.map((x) => `${x.n} ${x.why}`).join(", "); said.set(text, [...(said.get(text) || []), m.name]); }
  return [...said].map(([text, names]) => `${names.length === all ? "Not counted" : `Not counted in ${names.join(", ")}`}: ${text}.`).join(" ");
}

function reportView(doc, ...actions) {
  const { result } = doc.sections[0], filters = result.filters.map((f) => `${f.name}: ${f.values.join(", ")}`);
  return h("article.stack.report", { id: "report", tabindex: "-1" }, h("div.report-head", {}, h("div", {}, h("h2", {}, doc.title), facts(doc), filters.length > 0 && h("p.muted.meta", {}, `Filters: ${filters.join(" · ")}`), result.comparison && h("p.muted.meta", {}, `Compared with ${span(result.comparison)}${result.period.running ? ", up to the same time" : ""}`)), h("div.report-tools", {}, actions, exports(doc))),
    doc.notes.length > 0 && h("div.hint", { role: "note" }, icon("info", 18), doc.notes.join(" ")), doc.sections.map((s, i) => sectionView(doc, { ...s, title: doc.title === s.title ? "Result" : s.title }, i, true)));
}

// ---------------------------------------------------------------- the records behind a figure
function records(doc, n, m, g) {
  if (!m.record) return;
  const total = g ? g.n : m.total.n;
  if (!total) return void toast("There is nothing behind this figure.", "bad");
  const body = h("div.stack", {}, loading()), d = dialog(`${m.name}${g ? `: ${g.label}` : ""}`, body, true);
  const link = (href, text) => h("a", { href, onclick: () => d.close() }, text), load = async (page) => {
    put(body, loading());
    try {
      const r = await get(`${BASE}/reports/${doc.id}/records?section=${n}&metric=${m.id}&group=${encodeURIComponent(g?.key ?? "")}&page=${page}`), [one, some] = KIND[r.kind];
      const heads = { request: ["Raised", "Request", "Department", "Status", "Patient"], appointment: ["Time", "Doctor", "Status", "Patient"], bill: ["Issued", "Total", "Paid", "To pay", "Patient"] }[r.kind];
      const row = { request: (x) => [(({ date, time }) => `${day(date)}, ${time}`)(inIndia(x.created_at)), ui.can("handoff.view_team", "handoff.view_all", "handoff.act") ? link(`#/requests/${x.id}`, words(x.type)) : words(x.type), x.department, words(x.status), x.patient || "Not shown"],
        appointment: (x) => [when(x.start_at), bare(x.doctor), words(x.status), x.patient || "Not shown"], bill: (x) => [day(x.issued_on), rupees(x.total), rupees(x.paid), rupees(x.due), x.patient || "Not shown"] }[r.kind];
      put(body, h("p", {}, r.shown ? `${r.shown} of ${r.total} ${r.total === 1 ? one : some}.` : `${r.total} ${r.total === 1 ? one : some} behind this figure.`, r.withheld > 0 && ` ${r.shown ? r.withheld : "They"} cannot be listed: your role shows the figure, not ${r.withheld === 1 && r.shown ? "that record" : "these records"}.`),
        r.rows.length > 0 && h("div.panel.table", {}, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, r.rows.map((x) => h("tr", {}, row(x).map((c, i) => h("td", { "data-label": heads[i] }, c))))))),
        r.pages > 1 && h("div.pages", {}, h("button.btn.small.quiet", { type: "button", disabled: page === 1, onclick: () => load(page - 1) }, "Back"), `Page ${page} of ${r.pages}`, h("button.btn.small.quiet", { type: "button", disabled: page === r.pages, onclick: () => load(page + 1) }, "Next")), r.shown > 0 && h("p.muted", {}, r.note));
    } catch (e) { put(body, failure(e, () => load(page))); }
  };
  load(1);
}

// ---------------------------------------------------------------- overview
function board(doc) {                                                  // two columns; a panel that would stand alone takes the row
  const out = doc.sections.map((s, i) => sectionView(doc, s, i));
  let half = 0;
  out.forEach((el, i) => { if (!el.classList.contains("wide")) half++; if ((i + 1 === out.length || out[i + 1].classList.contains("wide")) && half % 2) el.classList.add("wide"); if (el.classList.contains("wide")) half = 0; });
  return out;
}
const RANGES = ["today", "yesterday", "last_7_days", "last_30_days", "last_90_days", "this_week", "last_week", "this_month", "last_month"];
async function overview(q) {
  const range = RANGES.includes(q.get("range")) ? q.get("range") : "last_30_days", dep = q.get("department") || "";
  const set = (k, v) => { q.set(k, v); if (!v) q.delete(k); ui.open("intelligence/overview", q); };
  const doc = await get(`${BASE}/overview?range=${range}${dep ? `&department=${encodeURIComponent(dep)}` : ""}`);
  const again = h("button.btn.quiet", { type: "button", onclick: () => busy(again, async () => ui.refresh()) }, icon("again", 18), "Refresh");
  return h("div.stack", {}, h("div.filters.intel-filters", {}, field("Period", h("select", { onchange: (e) => set("range", e.target.value) }, options(RANGES.map((k) => [k, book.ranges[k]]), range))),
    doc.departments.length > 1 && field("Department", h("select", { onchange: (e) => set("department", e.target.value) }, options([["", doc.scope_text.includes("whole hospital") ? "All departments" : "All my departments"], ...doc.departments.map((x) => [x, x])], dep))), again, exports(doc)),
  facts(doc), doc.notes.length > 0 && h("div.hint", { role: "note" }, icon("info", 18), doc.notes.join(" ")),
  doc.sections.length ? h("div.board", {}, board(doc)) : empty("There are no figures for your role and this selection.", "chart"),
  h("p.muted.small-note", {}, "Select a figure or a bar to see the records behind it, as far as your role may open them."));
}

// ---------------------------------------------------------------- asking
function askPage(q) {
  const input = h("textarea.ask-input", { rows: 1, maxlength: 400, required: true, placeholder: "Ask anything about your hospital's operations.", "aria-label": "Your question about the hospital's operations" }), go = h("button.btn.primary", {}, icon("send", 18), "Ask"), out = h("div.stack", { "aria-live": "polite" });
  const send = (text) => busy(go, async () => {
    input.value = text; put(out, loading("Reading the question and calculating…"));
    try { asked = { text, got: await post(`${BASE}/ask`, { question: text }) }; answer(out, asked.got, send); } catch (e) { put(out, failure(e, () => send(text))); }
  });
  const form = h("form.ask-box.panel", { onsubmit: (e) => { e.preventDefault(); const t = input.value.trim(); if (t) send(t); } }, h("label.ask-label", { for: "ask" }, "Ask anything about your hospital's operations."), h("div.ask-line", {}, input, go), h("p.muted.small-note", {}, "Ask about numbers, times, departments and periods. Please leave out names and record numbers of patients."));
  input.id = "ask"; input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
  if (asked && !q.get("q")) { input.value = asked.text; answer(out, asked.got, send); }
  const ideas = book.questions.length > 0 && h("section", {}, h("h2.side-title", {}, "You could ask"), h("div.chips", {}, book.questions.map((x) => h("button.chip", { type: "button", onclick: () => send(x) }, x))));
  return h("div.stack", {}, form, out, ideas);
}
function answer(out, got, send) {
  const chips = got.choices.length > 0 && h("div.chips", {}, got.choices.map((x) => h("button.chip", { type: "button", onclick: () => send(x) }, x)));
  if (got.status !== "report") {
    const [head, ic] = { clarify: ["One question first", "help"], unavailable: ["This figure is not available", "info"], no_access: ["Not part of your role", "lock"], refused: ["This cannot be answered here", "shield"] }[got.status];
    return void put(out, h("section.panel.reply", {}, h("h2", {}, icon(ic, 22), head), h("p", {}, got.message), chips));
  }
  const doc = got.report;
  put(out, h("section.panel.reply", {}, h("p.reply-text", {}, got.answer), h("p.muted.small-note", {}, h("span.tag", { class: got.wording === "ai" ? "violet" : "" }, got.wording === "ai" ? "Wording by AI" : "Calculated"), got.wording === "ai" ? " The sentence was written by AI from the figures below. The figures are calculated by fixed rules." : " Figures and sentence come from fixed rules, not from AI."),
    h("p.read-as", {}, h("b", {}, "How the question was read: "), got.read_as), got.unused.length > 0 && h("div.hint", { role: "note" }, icon("alert", 18), `Not used in this report: ${got.unused.map((x) => `"${x}"`).join(", ")}. Please rephrase the question if that matters.`), chips),
  reportView(doc, keep(doc), change(doc)));
}
const keep = (doc) => h("button.btn.small", { type: "button", onclick: () => saveForm(doc.sections[0].result.spec, doc.title) }, icon("save", 17), "Save");
const change = (doc) => h("a.btn.small.quiet", { href: `#/intelligence/build?from=${doc.id}` }, icon("edit", 17), "Change");

// ---------------------------------------------------------------- building
const known = (id) => book.metrics.find((m) => m.id === id), both = (ids, key) => ids.length ? known(ids[0])[key].filter((d) => ids.every((i) => known(i)[key].includes(d))) : [];
async function build(q, current) {
  let from = null, editing = null;
  if (q.get("saved")) { editing = (await get(`${BASE}/saved`)).find((r) => r.id === q.get("saved")); if (!editing) return empty("This saved report no longer exists.", "info", h("a.btn", { href: "#/intelligence/saved" }, "Saved reports")); from = editing.spec; }
  else if (q.get("from")) from = (await get(`${BASE}/reports/${q.get("from")}`)).sections[0].result.spec;
  if (!current()) return null;
  const now = inIndia(new Date().toISOString()).date, gone = from ? from.metrics.filter((i) => !known(i)) : [];
  const s = from ? { metrics: from.metrics.filter(known), range: from.date_range.key, first: from.date_range.first || "", last: from.date_range.last || "", group: from.group_by || "", filters: structuredClone(from.filters), compare: !!from.comparison, chart: from.visualization, sort: from.sort }
    : { metrics: [], range: "last_30_days", first: "", last: "", group: "", filters: {}, compare: false, chart: "auto", sort: "auto" };
  const box = h("div.build-form.panel"), out = h("div.build-out", { "aria-live": "polite" }), error = h("p.error", { role: "alert" });
  const spec = () => ({ metrics: s.metrics, date_range: { key: s.range, ...(s.range === "custom" ? { first: s.first, last: s.last } : {}) }, group_by: s.group || null, filters: s.filters, comparison: s.compare ? "previous" : null, visualization: s.chart, sort: s.sort });
  const start = () => empty(s.metrics.length ? "Press \"Show report\" to see the figures." : "Choose at least one figure. The report appears here.", "chart");
  const fit = () => {                                                   // what no longer fits is taken back before it can be sent
    const groups = both(s.metrics, "group_by"), filters = both(s.metrics, "filter_by"), time = ["day", "week", "month"].includes(s.group), picked = s.metrics.map(known);
    if (!groups.includes(s.group)) s.group = "";
    for (const k of Object.keys(s.filters)) if (!filters.includes(k)) delete s.filters[k];
    if (picked.length && picked.every((m) => m.basis === "now")) s.compare = false;
    const parts = s.group && !time && picked.every((m) => ["count", "inr"].includes(m.unit) && !m.overlapping.includes(s.group));
    const charts = [["auto", "Automatic"], !s.group && ["kpi", "Key figures"], s.group && ["bar", "Bars"], time && ["line", "Lines"], parts && ["donut", "Donut"], ["table", "Table"]].filter(Boolean);
    if (!charts.some(([k]) => k === s.chart)) s.chart = "auto";
    const sorts = [["auto", "Usual order"], ["name", "By name"], !PEOPLE.includes(s.group) && ["highest", "Highest first"], !PEOPLE.includes(s.group) && ["lowest", "Lowest first"]].filter(Boolean);
    if (!s.group || time || !sorts.some(([k]) => k === s.sort)) s.sort = "auto";
    const months = picked.some((m) => m.months_only), ranges = Object.entries(book.ranges).filter(([k]) => !months || k === "last_month" || k === "custom");
    if (!ranges.some(([k]) => k === s.range)) s.range = "last_month";
    return { groups, filters, charts, sorts, months, ranges, time, picked };
  };
  const choose = (key, value) => { s[key] = value; draw(key); };
  const find = h("input", { type: "search", placeholder: "Find a figure", "aria-label": "Find a figure", oninput: () => list() }), picks = h("div.picks"), count = h("small.muted");
  const list = () => {
    const text = find.value.trim().toLowerCase(), left = [...new Set(book.metrics.map((m) => m.domain))];
    put(count, `${s.metrics.length} of at most ${book.max_metrics} chosen`);
    put(picks, left.map((d) => { const mine = book.metrics.filter((m) => m.domain === d && `${m.name} ${m.definition}`.toLowerCase().includes(text)), on = mine.filter((m) => s.metrics.includes(m.id)).length; return mine.length > 0 && h("details", { open: !!text || on > 0 || (d === left[0] && !s.metrics.length) }, h("summary", {}, mine[0].domain_name, on > 0 && h("span.tag", {}, on)), mine.map((m) => {
      const c = h("input", { type: "checkbox", checked: s.metrics.includes(m.id), disabled: !s.metrics.includes(m.id) && s.metrics.length >= book.max_metrics, onchange: () => { s.metrics = c.checked ? [...s.metrics, m.id] : s.metrics.filter((x) => x !== m.id); const open = [...picks.querySelectorAll("details")].map((x) => x.open); draw("metrics"); picks.querySelectorAll("details").forEach((x, i) => { x.open ||= open[i]; }); picks.querySelector(`[data-id="${m.id}"]`)?.focus(); }, "data-id": m.id });
      return h("label.pick-row", { title: m.definition }, c, h("span", {}, m.name, h("small", {}, m.definition)));
    })); }), h("details.missing", {}, h("summary", {}, "Not available"), book.unavailable.map((u) => h("p", {}, h("b", {}, u.name), h("small", {}, `${u.why}${u.instead.length ? ` Instead: ${u.instead.join(", ")}.` : ""}`)))));
  };
  const choice = (dim) => {
    const values = book.options[dim] || [], on = s.filters[dim] || [], mine = on[0] === "me", name = book.dimensions[dim];
    if (!values.length) return null;
    const keepOn = (v, yes) => { const next = yes ? [...(s.filters[dim] || []).filter((x) => x !== "me"), v] : (s.filters[dim] || []).filter((x) => x !== v); if (next.length) s.filters[dim] = next; else delete s.filters[dim]; put(sum, name, h("span.muted", {}, next.length ? ` ${next.length} chosen` : " all")); };
    const sum = h("summary", {}, name, h("span.muted", {}, mine ? " your own" : on.length ? ` ${on.length} chosen` : " all"));
    return h("details.filter", {}, sum, h("div", {}, values.map((v) => { const c = h("input", { type: "checkbox", checked: on.includes(v.value), onchange: () => keepOn(v.value, c.checked) }); return h("label.pick-row", {}, c, h("span", {}, v.name)); })));
  };
  const rest = h("div.stack"), draw = (what) => {
    const f = fit(), active = document.activeElement?.id;
    if (what === "metrics" || !what) list();
    const pickOne = (id, label, key, values, hint) => field(label, h("select", { id: `b-${id}`, onchange: (e) => choose(key, e.target.value) }, options(values, s[key])), hint);
    put(rest, h("h3", {}, "Period and grouping"), h("div.form-grid", {}, pickOne("range", "Period", "range", f.ranges, f.months && "Billing is shown to you for complete calendar months."),
      s.range === "custom" && ["first", "last"].map((k) => field(k === "first" ? "From" : "To", h("input", { type: "date", id: `b-${k}`, value: s[k], max: now, required: true, onchange: (e) => { s[k] = e.target.value; } }))),
      pickOne("group", "Group by", "group", [["", "No grouping"], ...f.groups.map((g) => [g, book.dimensions[g]])], s.metrics.length > 1 && !f.groups.length ? "These figures have no grouping in common." : ""), pickOne("chart", "Show as", "chart", f.charts), s.group && !f.time && pickOne("sort", "Order", "sort", f.sorts, s.group === "employee" ? "Employees are listed by name, never ranked." : "")),
    h("label.pick-row", {}, (() => { const c = h("input", { type: "checkbox", checked: s.compare, disabled: f.picked.length > 0 && f.picked.every((m) => m.basis === "now"), onchange: () => { s.compare = c.checked; } }); return c; })(), h("span", {}, "Compare with the period before", h("small", {}, "A period that is still running is compared up to the same time."))),
    f.filters.some((d) => (book.options[d] || []).length) && [h("h3", {}, "Filters"), h("div.filter-list", {}, f.filters.map(choice))]);
    if (active) document.getElementById(active)?.focus();
  };
  const missing = () => !s.metrics.length ? "Choose at least one figure." : s.range === "custom" && !(s.first && s.last) ? "Choose the first and the last day." : s.range === "custom" && s.first > s.last ? "The first day has to be before the last day." : "";
  const go = h("button.btn.primary", { type: "button", onclick: () => missing() ? put(error, missing()) : busy(go, async () => { put(error); put(out, loading("Calculating…")); const doc = await post(`${BASE}/reports`, { spec: spec(), title: null }); put(out, reportView(doc)); if (innerWidth < 1100) out.scrollIntoView({ block: "start" }); }, (e) => { put(error, e.message); put(out, start()); }) }, "Show report");
  const save = h("button.btn", { type: "button", onclick: () => { put(error); if (missing()) return void put(error, missing()); saveForm(spec(), editing?.name || "", editing); } }, icon("save", 18), editing ? "Save changes" : "Save");
  put(box, h("h2", {}, editing ? `Change "${editing.name}"` : "Build a report"), gone.length > 0 && h("div.hint", {}, icon("alert", 18), "Some figures of this report are no longer available to you and were left out."), h("h3", {}, "Figures ", count), find, picks, rest, error, h("div.actions.stick", {}, save, go));
  put(out, start()); draw();
  return h("div.build", {}, box, out);
}
function saveForm(spec, name, old) {
  const title = h("input", { value: name.slice(0, 80), maxlength: 80, required: true }), text = h("textarea", { maxlength: 300 }, old?.description || "");
  ui.form(old ? "Save the changes" : "Save this report", "Save", [h("p", {}, "The question is saved, not the figures: each time you run it, it is calculated anew and with your permissions of that day."), field("Name", title), field("Description (optional)", text)], async () => {
    await (old ? api("PUT", `${BASE}/saved/${old.id}`, { name: title.value, description: text.value, spec }) : post(`${BASE}/saved`, { name: title.value, description: text.value, spec })); toast("Saved. You find it under \"Saved and history\".");
  });
}

// ---------------------------------------------------------------- saved and history
async function saved() {
  const [mine, past] = await Promise.all([get(`${BASE}/saved`), get(`${BASE}/reports?limit=100`)]);
  const remove = (what, path) => ui.sure("Delete?", `"${what}" will be removed from your list. This cannot be undone.`, "Delete", async () => { await api("DELETE", path, undefined, true); toast("Deleted."); ui.refresh(); });
  const drop = (what, path) => h("button.icon", { type: "button", "aria-label": `Delete ${what}`, title: "Delete", onclick: () => remove(what, path) }, icon("trash", 19));
  const run = (r) => ui.small("Run", async () => { const doc = await post(`${BASE}/saved/${r.id}/run`); ui.goto(`intelligence/report/${doc.id}`); }, "primary");
  const at = (iso) => { const t = inIndia(iso); return `${day(t.date)}, ${t.time}`; };
  return h("div.stack", {}, h("h2.side-title", {}, "Saved reports"), mine.length ? h("div.cards", {}, mine.map((r) => h("section.panel.saved", {}, h("h3", {}, r.name), r.description && h("p", {}, r.description), h("p.muted", {}, `${r.metrics.join(", ")} · ${book.ranges[r.spec.date_range.key]}${r.spec.group_by ? ` · by ${book.dimensions[r.spec.group_by].toLowerCase()}` : ""}`), h("small.muted", {}, `Changed ${at(r.updated_at)}`),
    r.opens ? h("div.actions", {}, drop(r.name, `${BASE}/saved/${r.id}`), h("a.btn.small.quiet", { href: `#/intelligence/build?saved=${r.id}`, "aria-label": `Change ${r.name}` }, "Change"), run(r)) : h("div.actions", {}, h("span.tag.grey", {}, "Beyond your present permissions"), drop(r.name, `${BASE}/saved/${r.id}`))))) : h("div.panel", {}, empty("Nothing saved yet. Build a report or ask a question, then press \"Save\".", "save", h("a.btn", { href: "#/intelligence/build" }, "Build a report"))),
  h("h2.side-title", {}, "Report history"), h("p.muted.small-note", {}, "Each report keeps the figures of its moment. Only you can see this list."), past.length ? h("div.panel.table", {}, h("table", {}, h("thead", {}, h("tr", {}, ["Made", "Report", "Question"].map((x) => h("th", { scope: "col" }, x)), h("th", { scope: "col" }, h("span.sr", {}, "Actions")))), h("tbody", {}, past.map((r) => h("tr", {}, h("td", { "data-label": "Made" }, at(r.created_at)), h("td", { "data-label": "Report" }, r.opens ? h("a", { href: `#/intelligence/report/${r.id}` }, r.title) : r.title), h("td", { "data-label": "Question" }, r.question || "-"),
    h("td.acts", {}, !r.opens && h("span.tag.grey", {}, "Beyond your present permissions"), drop(r.title, `${BASE}/reports/${r.id}`))))))) : h("div.panel", {}, empty("No reports yet.", "chart")));
}
async function stored(q, current, id) {
  const doc = await get(`${BASE}/reports/${encodeURIComponent(id || "")}`), again = h("button.btn.small", { type: "button", onclick: () => busy(again, async () => { const next = await post(`${BASE}/reports`, { spec: doc.sections[0].result.spec, title: doc.title }); ui.goto(`intelligence/report/${next.id}`); }) }, icon("again", 17), "Run again");
  return h("div.stack", {}, h("a.link", { href: "#/intelligence/saved" }, "Back to saved and history"), doc.question && h("p.read-as", {}, h("b", {}, "Question: "), doc.question), reportView(doc, again, keep(doc), change(doc)));
}
