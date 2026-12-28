// The staff dashboard. What a person sees follows their permissions, but the server decides: a screen that is not offered here is also refused there.
import { add, api, ApiError, bare, busy, clock, day, dialog, download, empty, failure, field, get, h, icon, inIndia, initials, loading, logo, mark, month, notice, onSessionEnd, options, plus, post, put, rupees, session, theme, time, toast, weekday, when, words } from "./lib.js";

session.key = "asknone.staff";
const NOTICE = "SYNTHETIC DEMO DATA — NOT REAL PATIENT RECORDS", app = document.getElementById("app");
const SEX = { female: "Female", male: "Male", other: "Other", "not recorded": "Not recorded" };
const APPT = { BOOKED: ["Booked", ""], ARRIVED: ["Arrived", "warn"], COMPLETED: ["Completed", "good"], CANCELLED: ["Cancelled", "grey"], RESCHEDULED: ["Moved", "grey"], NO_SHOW: ["Missed", "bad"], REGISTERED: ["Waiting", "warn"], IN_CONSULTATION: ["In consultation", "violet"] };
const TOKEN = { WAITING: ["Waiting", "warn"], CALLED: ["Called", ""], IN_CONSULTATION: ["In consultation", "violet"], DONE: ["Done", "good"], SKIPPED: ["Skipped", "grey"], CANCELLED: ["Cancelled", "grey"] };
const NEXT = { CALLED: "Call", IN_CONSULTATION: "Start", DONE: "Finish", SKIPPED: "Skip", WAITING: "Back to queue", CANCELLED: "Cancel" };
const REQUEST = { PENDING: ["Waiting for a person", "warn"], HUMAN_ACTIVE: ["With a person", "violet"], RETURNED_TO_AI: ["Returned to the assistant, still open", ""], RESOLVED: ["Resolved", "good"], CLOSED_LEGACY: ["Closed", "grey"] };
const VIA = { desk: "Front desk", website: "Website chat", assistant: "Assistant" };
const tag = (map, key) => h("span.tag", { class: (map[key] || [])[1] || "" }, (map[key] || [words(key)])[0]);

let me, site, main, turn = 0, timers = [], unread = 0, lastTouch = Date.now();
const can = (...p) => p.some((x) => me.permissions.includes(x));
const PAGES = [
  ["patients", "Patient Lookup", "user", () => can("patient.lookup", "patient.view_assigned", "patient.view_placed", "patient.view_all"), lookup],
  ["appointments", "Appointments", "calendar", () => can("appointments.manage", "visits.manage"), appointments],
  ["registration", "Registration", "register", () => can("patient.register"), registration],
  ["queue", "Queue & Token", "users", () => can("visits.manage"), queue],
  ["requests", "Requests", "chat", () => can("handoff.view_team", "handoff.view_all", "handoff.act"), requests],
  ["billing", "Billing", "bill", () => can("patient.view_financial"), billing],
  ["reports", "Reports", "chart", () => can("clinical.view", "ops.view", "visits.manage"), reports],
  ["settings", "Settings", "gear", () => true, settings],
];
const allowed = () => PAGES.filter((p) => p[3]());
const goto = (path) => { if (location.hash === `#/${path}`) route(); else location.hash = `#/${path}`; };

// ---------------------------------------------------------------- signing in
function signIn(message) {
  stop(); me = site = null; document.title = "Patient management";
  const login = h("input", { type: "email", autocomplete: "username", required: true, placeholder: "name@hospital.example" }), code = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6, required: true }), box = h("div");
  const fail = (e) => { box.querySelector(".error")?.remove(); box.append(h("p.error", { role: "alert" }, e.message)); };
  const first = h("form.stack", { onsubmit: (e) => { e.preventDefault(); busy(first.querySelector("button"), async () => {
    const { status } = await post("/auth/code", { login: login.value.trim() });
    if (["rate_limited", "locked"].includes(status)) throw new Error("Too many attempts. Please wait a while and try again.");
    put(box, second); if (status === "cooldown") fail(new Error("A code was made a moment ago. Enter it, or wait a minute for a new one.")); code.value = ""; code.focus();
  }, fail); } }, field("Work e-mail", login), h("button.btn.primary", {}, "Send code"));
  const second = h("form.stack", { onsubmit: (e) => { e.preventDefault(); busy(second.querySelector(".primary"), async () => {
    const got = await post("/auth/verify", { login: login.value.trim(), code: code.value.trim() });
    session.token = got.token;
    if (got.hospital_id) return start();
    chooseHospital(got.hospitals);
  }, fail); } }, h("p", {}, "If this account exists, a 6-digit code has been made."), h("p.muted", {}, "Demonstration: no e-mail is sent. The code is in the window of the demo server."), field("6-digit code", code),
  h("button.btn.primary", {}, "Sign in"), h("button.link", { type: "button", onclick: () => put(box, first) }, "Use another account"));
  put(box, message && h("p.error", { role: "status" }, message), first);
  put(app, notice(NOTICE), h("div.gate", {}, h("section.gate-card", {}, mark(54), h("h1", {}, "Patient management"), h("p.muted", {}, "For hospital staff"), box)));
  login.focus();
}
function chooseHospital(list) {
  put(app, notice(NOTICE), h("div.gate", {}, h("section.gate-card", {}, mark(54), h("h1", {}, "Choose a hospital"), list.length ? h("p.muted", {}, "You work at more than one hospital. Each one keeps its own patients.") : h("p.error", {}, "This account belongs to no active hospital."),
    list.map((x) => { const b = h("button.btn.quiet", { type: "button", onclick: () => busy(b, () => enter(x.hospital_id)) }, icon("hospital"), x.name); return b; }), h("button.link", { type: "button", onclick: signOut }, "Sign out"))));
}
async function enter(id) { const { token } = await post("/me/hospital", { hospital_id: id }); session.token = token; history.replaceState(null, "", location.pathname); await start(); }
async function signOut() { try { await post("/auth/logout"); } catch { /* it ends by itself */ } session.token = null; history.replaceState(null, "", location.pathname); signIn(); }
onSessionEnd(() => { session.token = null; document.querySelectorAll("dialog").forEach((d) => d.close()); signIn("Your session has ended. Please sign in again."); });

async function start() {
  put(app, loading());
  try {
    me = await get("/me");
    if (!me.hospital_id) return chooseHospital(me.hospitals);
    site = await get("/desk/hospital");
  } catch (e) {
    if (e.status === 401) return;
    return put(app, notice(NOTICE), failure(e, start), h("p", { class: "center" }, h("button.link", { type: "button", onclick: signOut }, "Sign out")));
  }
  theme(site.theme); document.title = `${site.brand.name}: patient management`;
  shell(); route();
}

// ---------------------------------------------------------------- the frame
const badge = h("i.badge", { hidden: true });
function shell() {
  main = h("main", { id: "main", tabindex: "-1" });
  const side = h("aside.side", { id: "side" }, h("div.side-head", {}, logo(site.brand, true, site.brand.city)), h("nav", { "aria-label": "Main" }, allowed().map(([key, text, ic]) => h("a", { href: `#/${key}`, "data-page": key }, icon(ic, 26), text))));
  const burger = h("button.icon.burger", { type: "button", "aria-label": "Menu", "aria-controls": "side", "aria-expanded": "false", onclick: () => nav(!document.body.classList.contains("nav-open")) }, icon("menu"));
  const nav = (open) => { document.body.classList.toggle("nav-open", open); burger.setAttribute("aria-expanded", String(open)); };
  nav(false); side.addEventListener("click", (e) => { if (e.target.closest("a")) nav(false); });
  const others = me.hospitals.filter((x) => x.hospital_id !== me.hospital_id);
  put(app, notice(site.notice), h("div.frame", {}, side, h("div.shade", { onclick: () => nav(false) }), h("div.body", {},
    h("header.top", {}, burger, PAGES[0][3]() ? searchBox() : h("div.search"), h("div.top-right", {},
      pop("Notifications", h("span.bell", {}, icon("bell", 26), badge), notifications), h("button.icon", { type: "button", "aria-label": "Help", onclick: help }, icon("help", 28)), h("span.rule"),
      pop("Your account", [h("span.initials", {}, initials(me.display_name)), h("span.me", {}, h("b", {}, bare(me.display_name)), h("small", {}, me.roles.join(", "))), icon("down", 18)], () => [
        h("p.pop-head", {}, h("b", {}, me.display_name), h("small", {}, me.login), h("small", {}, me.teams.length ? me.teams.join(", ") : "No team")),
        others.map((x) => { const b = h("button", { type: "button", onclick: () => busy(b, () => enter(x.hospital_id)) }, icon("hospital"), `Switch to ${x.name}`); return b; }),
        h("button", { type: "button", onclick: () => goto("settings") }, icon("gear"), "Settings"), h("button", { type: "button", onclick: signOut }, icon("logout"), "Sign out")], "account"))), main)));
  tick(); clearInterval(shell.timer); shell.timer = setInterval(tick, 15000);
}
// A button with a panel below it; its content is made when it opens.
function pop(label, face, content, cls = "") {
  const list = h("div.pop-list", { hidden: true }), b = h("button.pop-button", { type: "button", class: cls, "aria-label": label, "aria-expanded": "false", onclick: async () => {
    const open = list.hidden; shut(); if (!open) return;
    list.hidden = false; b.setAttribute("aria-expanded", "true"); put(list, loading());
    try { put(list, await content()); } catch (e) { put(list, failure(e)); }
  } }, face);
  list.addEventListener("click", (e) => { if (e.target.closest("button, a")) shut(); });
  return h("div.pop", {}, b, list);
}
function shut() { document.querySelectorAll(".pop-list").forEach((l) => { l.hidden = true; l.previousSibling.setAttribute("aria-expanded", "false"); }); }
document.addEventListener("click", (e) => { if (!e.target.closest(".pop")) shut(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { shut(); document.body.classList.remove("nav-open"); } });
for (const e of ["pointerdown", "keydown"]) document.addEventListener(e, () => { lastTouch = Date.now(); }, { passive: true });
const awake = () => !document.hidden && Date.now() - lastTouch < 600000;          // an unattended screen must let its session end

async function tick() {
  if (!me || !awake()) return;
  try { unread = (await get("/desk/notifications")).unread; badge.hidden = !unread; badge.previousSibling?.parentNode.parentNode.setAttribute("aria-label", unread ? `Notifications, ${unread} new` : "Notifications"); } catch { /* the page itself reports problems */ }
}
async function notifications() {
  const n = await get("/desk/notifications");
  if (n.items.length) post("/desk/notifications/seen", { last_id: n.items[0].id }).then(() => { badge.hidden = true; }).catch(() => {});
  return [h("p.pop-head", {}, h("b", {}, "Notifications")), n.items.length ? n.items.map((x) => { const t = inIndia(x.at); return h("a.note", { href: `#/${x.link}`, class: x.unread ? "new" : "" }, h("b", {}, x.text), h("small", {}, x.start_at ? `For ${when(x.start_at)}. ` : "", `${day(t.date)}, ${t.time}`)); }) : empty("Nothing new for you.", "bell")];
}
function help() {
  dialog("Help", [h("p", {}, "Everything here is saved in the hospital's database the moment you confirm it. Patients see their own appointments and released reports in the website chat."),
    h("ul", {}, [["patients", "Find a patient by UHID, name or mobile number, then open the overview."], ["appointments", "Book, move or cancel. A moved appointment gets a new reference; the old one stays in the history."], ["queue", "Registering a visit gives the patient a token and opens the record for the doctor they came to see."],
      ["requests", "Accepting a request makes you its owner. The assistant stays silent in that chat until you return or resolve it."], ["billing", "Bills are read-only. Questions about a bill go to the billing team as a request."], ["reports", "Only a doctor can release a report to the patient."]].filter(([k]) => allowed().some((p) => p[0] === k)).map(([, t]) => h("li", {}, t))),
    h("p", {}, "Clinical details are shown to the patient's care team only. If something is restricted, the screen says so."), h("p.muted", {}, "AskNone coordinates care. It does not diagnose, prescribe or replace the hospital's record system.")]);
}

function searchBox() {
  const input = h("input", { type: "search", placeholder: "Search by UHID / Patient Name / Mobile", "aria-label": "Search patients", autocomplete: "off", role: "combobox", "aria-expanded": "false", "aria-controls": "found" }), list = h("div.found", { id: "found", hidden: true });
  let wait, asked = 0;
  const hide = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); };
  const all = () => { const q = input.value.trim(); clearTimeout(wait); asked++; hide(); if (q) goto(`patients?q=${encodeURIComponent(q)}`); };
  input.addEventListener("input", () => { clearTimeout(wait); const q = input.value.trim(), mine = ++asked; if (q.length < 2) return hide(); wait = setTimeout(async () => {
    try { const r = await get(`/desk/patients?limit=6&q=${encodeURIComponent(q)}`); if (mine !== asked) return;
      put(list, r.patients.length ? r.patients.map((p) => h("a", { href: `#/patients/${p.id}`, onclick: () => { hide(); input.value = ""; } }, h("b", {}, p.name), h("small", {}, `${p.uhid} · ${p.age} years · ${p.mobile}`))) : h("p.muted", {}, "No patient found."), r.total > 6 && h("button.link", { type: "button", onclick: all }, `Show all ${r.total}`));
    } catch (e) { put(list, h("p.error", {}, e.message)); }
    list.hidden = false; input.setAttribute("aria-expanded", "true");
  }, 250); });
  input.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); if (e.key === "ArrowDown" && !list.hidden) { e.preventDefault(); list.querySelector("a")?.focus(); } });
  list.addEventListener("keydown", (e) => { const to = { ArrowDown: "nextElementSibling", ArrowUp: "previousElementSibling" }[e.key]; if (to) { e.preventDefault(); (document.activeElement[to] || input).focus(); } if (e.key === "Escape") { hide(); input.focus(); } });
  const form = h("form.search", { role: "search", onsubmit: (e) => { e.preventDefault(); all(); } }, input, h("button.icon", { "aria-label": "Search" }, icon("search")), list);
  form.addEventListener("focusout", (e) => { if (!form.contains(e.relatedTarget)) setTimeout(() => { if (!form.contains(document.activeElement)) hide(); }, 150); });
  return form;
}

// ---------------------------------------------------------------- pages
function stop() { timers.forEach(clearInterval); timers = []; clearInterval(shell.timer); }
async function route() {
  if (!me?.hospital_id) return;
  timers.forEach(clearInterval); timers = [];
  const mine = ++turn, [path, query] = location.hash.replace(/^#\/?/, "").split("?"), parts = path.split("/").filter(Boolean).map(decodeURIComponent), pages = allowed();
  const page = pages.find((p) => p[0] === parts[0]) || (parts.length ? null : pages[0]);
  document.querySelectorAll(".side a").forEach((a) => { if (page && a.dataset.page === page[0]) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  shut();
  if (!page) return put(main, title("Not available"), empty("This page is not part of your role.", "lock", h("a.btn", { href: `#/${pages[0][0]}` }, `Go to ${pages[0][1]}`)));
  const same = page[0] === "settings" ? "settings" : parts.slice(0, 2).join("/");      // another tab of the same record keeps the page in place
  if (route.last !== same) { put(main, loading()); window.scrollTo(0, 0); }
  route.last = same;
  try { const out = await page[4](parts.slice(1), new URLSearchParams(query), () => mine === turn); if (mine === turn && out) put(main, out); }
  catch (e) { if (mine === turn && me) put(main, title(page[1]), failure(e, route)); if (e instanceof TypeError || e instanceof ReferenceError) console.error(e); }
}
window.addEventListener("hashchange", route);
const refresh = () => route();
const every = (ms) => timers.push(setInterval(() => { if (awake() && !document.querySelector("dialog[open]") && (document.activeElement === main || !main.contains(document.activeElement))) route(); }, ms));

const title = (text, ...more) => h("div.title", {}, h("h1", {}, text), h("div.title-actions", {}, more));
const crumbs = (...list) => h("nav.crumbs", { "aria-label": "Breadcrumb" }, list.map(([text, to], i) => [i > 0 && h("span", {}, "/"), to ? h("a", { href: `#/${to}` }, text) : h("span", { "aria-current": "page" }, text)]));
function table(heads, rows, none, name = "info") {
  if (!rows.length) return h("div.panel", {}, empty(none, name));
  return h("div.panel.table", {}, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", { scope: "col" }, x || h("span.sr", {}, "Actions"))))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c, i) => h("td", { "data-label": heads[i], class: heads[i] ? "" : "acts" }, c)))))));
}
const person = (p) => !p ? "Unknown" : p.opens === false ? h("div.who", { title: "The record opens when the front desk registers the visit." }, h("b", {}, p.name), h("small", {}, p.uhid)) : h("a.who", { href: `#/patients/${p.id}` }, h("b", {}, p.name), h("small", {}, p.uhid));
const small = (text, work, kind = "") => { const b = h("button.btn.small", { type: "button", class: kind, onclick: () => busy(b, work) }, text); return b; };

async function lookup(parts, query) {
  if (parts[0]) return overview(parts[0], parts[1]);
  const q = query.get("q") || "", r = await get(`/desk/patients?limit=60&q=${encodeURIComponent(q)}`);
  return [title("Patient Lookup", can("patient.register") && h("a.btn.primary", { href: "#/registration" }, icon("register"), "Register patient")),
    h("p.lead", {}, q ? [`${r.total} ${r.total === 1 ? "patient" : "patients"} for “${q}” `, h("a", { href: "#/patients" }, "Clear search")] : [`${r.total} patients, most recently seen first`, !can("patient.lookup") && " (patients in your care)"]),
    table(["Patient", "Age and sex", "Mobile", "City", "Doctor", "Last visit", ""], r.patients.map((p) => [person(p), `${p.age ?? "?"} · ${SEX[p.sex]}`, p.mobile, p.city || "Not recorded", bare(p.doctor) || "Not assigned", p.last_visit ? day(p.last_visit) : "No visit yet", h("a.btn.small", { href: `#/patients/${p.id}` }, "Open")]), q ? "No patient matches. Check the UHID, or search by name." : "There are no patients in your care yet.", "user"),
    r.total > r.patients.length && h("p.lead", {}, `Showing the first ${r.patients.length}. Search to narrow the list.`)];
}

// ---------------------------------------------------------------- one patient
const TABS = [["summary", "Summary", "clipboard"], ["visits", "Visit History", "calendar"], ["prescriptions", "Prescriptions", "file"], ["investigations", "Investigations", "flask"], ["procedures", "Procedures", "scope"], ["documents", "Documents", "file"]];
const head = (ic, text, ...more) => h("header", {}, icon(ic), h("h2", {}, text), more);
function away(on) { const months = Math.round((Date.parse(on) - Date.parse(site.today)) / 2629800000), days = Math.round((Date.parse(on) - Date.parse(site.today)) / 86400000); return days < 0 ? "Overdue" : days === 0 ? "Today" : days < 28 ? `In ${days} ${days === 1 ? "day" : "days"}` : `In ${months} ${months === 1 ? "month" : "months"}`; }

async function overview(id, tab = "summary") {
  const o = await get(`/desk/patients/${encodeURIComponent(id)}`), p = o.patient, c = o.clinical, g = o.glance;
  const why = o.access.why === "not_your_patient" ? "This patient is not in your care, so clinical details are not shown." : "Clinical details are shown to the patient's care team only.";
  const locked = () => h("div.locked", {}, icon("lock", 20), h("p", {}, why));
  const copy = async () => {
    let done = true;
    try { await navigator.clipboard.writeText(p.uhid); } catch {        // not allowed, or an address without https: the older way
      const box = h("textarea", { class: "sr", readonly: true }, p.uhid); document.body.append(box); box.select(); done = document.execCommand("copy"); box.remove();
    }
    if (done) toast(`UHID ${p.uhid} copied`); else toast(`Copying is blocked in this browser. The UHID is ${p.uhid}`, "bad");
  };
  const last = o.visits.find((v) => v.status === "COMPLETED"), tabs = o.bills ? [...TABS, ["bills", "Bills", "bill"]] : TABS, meds = c?.medicines?.filter((m) => m.status === "ACTIVE");
  if (!tabs.some((t) => t[0] === tab)) tab = "summary";
  const recent = (v) => h("section.box", {}, head("calendar", "Recent Visit"), v ? h("div.pad", {}, h("div.visit-line", {}, h("b.date", {}, day(v.started_at)), icon("right", 16), h("div", {}, h("b", {}, v.type), h("p", {}, "Consultant: ", h("b", {}, bare(v.doctor)), `\u00a0(${v.specialty})`)), tag(APPT, v.status)), v.note && h("p.told", {}, v.note)) : empty("No completed visit yet.", "calendar"));
  const cards = {
    summary: () => h("div.grid", {},
      h("section.box", {}, head("clipboard", "Clinical Summary"), c ? c.summary[0] ? h("div.pad", {}, h("p", {}, c.summary[0].detail), h("p.muted.foot", {}, `Last Updated: ${day(c.summary[0].on_date)} by `, h("b", {}, bare(c.summary[0].doctor)))) : empty("No summary recorded.", "clipboard") : locked()),
      h("section.box", {}, head("pill", "Current Medications", meds?.length > 0 && h("span.tag.good", {}, "On Treatment")), !c ? locked() : !meds ? h("div.locked", {}, icon("lock", 20), h("p", {}, "Your role does not include prescriptions.")) : meds.length ? h("ul.meds", {}, meds.map((m) => h("li", {}, h("b", {}, m.medicine), h("span", {}, m.instructions)))) : empty("No current medicine recorded.", "pill")),
      recent(last),
      h("section.box.next", {}, head("calendar", "Next Follow-up"), o.followup ? h("div.pad.follow", {}, icon("calendar", 30), h("div", {}, h("b.date", {}, day(o.followup.on_date)), h("p", {}, o.followup.title), h("p.muted", {}, `Planned by ${bare(o.followup.doctor)}`)), h("span.tag", {}, away(o.followup.on_date))) : empty("No follow-up planned.", "calendar"),
        o.appointments.filter((a) => a.can_change).slice(0, 2).map((a) => h("p.booked", {}, h("b", {}, "Booked: "), `${when(a.start_at)}, ${bare(a.doctor)}`)))),
    visits: () => [h("h3", {}, "Appointments"), appointmentTable(o.appointments.map((a) => ({ ...a, patient: p })), false), h("h3", {}, "Visits"),
      table(["Date", "Visit", "Doctor", "Reason", ...(c ? ["Note"] : []), "Status"], o.visits.map((v) => [`${day(v.started_at)}, ${time(v.started_at)}`, h("b", {}, v.type), bare(v.doctor), v.reason || "Not recorded", ...(c ? [v.note || "None"] : []), tag(APPT, v.status)]), "No visit yet.", "calendar")],
    prescriptions: () => !c ? locked() : !c.medicines ? h("div.locked", {}, icon("lock", 20), h("p", {}, "Your role does not include prescriptions.")) : [o.can.prescribe && h("div.bar", {}, h("button.btn.small", { type: "button", onclick: () => prescribe(p) }, "Record a prescription")),
      table(["Medicine", "Instructions", "Prescribed by", "Since", "Status", ""], c.medicines.map((m) => [h("b", {}, m.medicine), m.instructions, bare(m.prescribed_by_name), day(m.prescribed_at), h("span.tag", { class: m.status === "ACTIVE" ? "good" : "grey" }, m.status === "ACTIVE" ? "Current" : "Stopped"),
        o.can.prescribe && m.status === "ACTIVE" && small("Stop", () => sure("Stop this prescription?", `${m.medicine}, ${m.instructions}, for ${p.name}. It stays in the history.`, "Stop prescription", async () => { await post(`/prescriptions/${m.id}/stop`); toast("The prescription is marked as stopped."); refresh(); }), "danger")]), "No prescription recorded.", "pill")],
    investigations: () => c ? table(["Date", "Investigation", "Recorded result", "Doctor", "Source"], c.investigation.map((x) => [day(x.on_date), h("b", {}, x.title), x.detail || "None", bare(x.doctor), x.source]), "No investigation recorded.", "flask") : locked(),
    procedures: () => c ? table(["Date", "Procedure", "Recorded finding", "Doctor", "Source"], c.procedure.map((x) => [day(x.on_date), h("b", {}, x.title), x.detail || "None", bare(x.doctor), x.source]), "No procedure recorded.", "scope") : locked(),
    documents: () => c ? reportTable(c.reports.map((r) => ({ ...r, patient: p })), o.can.release, false) : locked(),
    bills: () => billTable(o.bills.map((b) => ({ ...b, patient: p })), false),
  };
  const more = pop("More actions", icon("dots"), () => [o.can.request && h("button", { type: "button", onclick: () => raise(p, "", "", o.can.full ? [] : site.own_requests) }, icon("chat"), "Raise a request"), h("button", { type: "button", onclick: copy }, icon("copy"), "Copy UHID"), h("button", { type: "button", onclick: refresh }, icon("reschedule"), "Reload"), h("button", { type: "button", onclick: () => window.print() }, icon("file"), "Print this page")], "square");
  return [crumbs(["Patient Lookup", "patients"], ["Patient Overview"]), title("Patient Overview", o.can.book && h("button.btn", { type: "button", onclick: () => book({ patient: p, doctor: g.consultant_id }) }, icon("calendar"), "Book Appointment"), o.can.visit && h("button.btn.primary", { type: "button", onclick: () => registerVisit(p, o) }, icon("register"), "Register Visit"), more),
    h("div.columns", {}, h("div.left", {},
      h("section.panel.person", {}, h("span.face", {}, icon("user", 52)), h("div", {}, h("div.name", {}, h("h2", {}, p.name), h("span.tags", {}, (p.tags || []).map((t) => h("span.tag.violet", {}, icon("shield", 18), t)), p.specialty && h("span.tag", {}, icon("scope", 18), p.specialty))),
        h("ul.facts", {}, h("li", {}, `UHID: ${p.uhid}`, h("button.icon.tiny", { type: "button", "aria-label": "Copy UHID", onclick: copy }, icon("copy", 18))), h("li", {}, icon(p.sex === "male" ? "male" : p.sex === "female" ? "female" : "user", 18), `${p.age} Years (${day(p.birth_date)})`), h("li", {}, icon("phone", 18), p.mobile), h("li", {}, icon("pin", 18), p.city || "Not recorded")))),
      c ? h("section.panel.alerts", {}, h("div", {}, h("h3", {}, icon("heart"), "Chronic Condition"), c.condition.length ? c.condition.map((x) => h("div.condition", {}, h("b", {}, x.title), h("p", {}, h("small", {}, x.status === "Active" ? "Since" : x.status), h("b", {}, month(x.on_date))))) : h("p", {}, "None recorded")),
        h("div", {}, h("h3", {}, icon("alert"), "Allergies"), h("p.pills", {}, c.allergy.length ? c.allergy.map((x) => h("span", {}, x.title)) : "None recorded")), h("div", {}, h("h3", {}, icon("bell"), "Key Alerts"), c.alert.length ? h("ul", {}, c.alert.map((x) => h("li", {}, x.title))) : h("p", {}, "None recorded")))
        : h("section.panel.alerts.shut", {}, locked()),
      h("section.panel.tabs", {}, h("div.tablist", { role: "tablist", "aria-label": "Patient record" }, tabs.map(([key, text, ic]) => h("a", { role: "tab", href: `#/patients/${p.id}/${key}`, "aria-selected": String(key === tab), "aria-controls": "tab" }, icon(ic, 24), text))), h("div.tab", { role: "tabpanel", id: "tab" }, cards[tab]()))),
    h("div.right", {}, h("section.panel.glance", {}, head("info", "Patient at a Glance"), h("dl", {}, [c && ["Blood Group", g.blood_group || "Not recorded"], ["Primary Consultant", bare(g.consultant) || "Not assigned"], c && ["Patient Type", g.patient_type || "Not recorded"], ["Registered Since", day(g.registered_on)], ["Total Visits", g.total_visits], ["Last Visit", g.last_visit ? day(g.last_visit) : "No visit yet"]].filter(Boolean).map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))),
      h("section.panel.timeline", {}, h("header", {}, icon("calendar"), h("h2", {}, "Care Timeline ", h("small", {}, "(Last 12 Months)"))), timeline(o), h("a.link", { href: `#/patients/${p.id}/visits` }, "View Full History", icon("right", 18))),
      o.requests.length > 0 && h("section.panel.timeline", {}, head("chat", "Requests"), h("ul.reqs", {}, o.requests.slice(0, 4).map((r) => h("li", {}, h("a", { href: `#/requests/${r.id}` }, words(r.handoff_type)), h("small", {}, r.assigned_to), tag(REQUEST, r.status)))))))];
}
function timeline(o) {
  const since = plus(site.today, -365), rows = o.clinical ? o.clinical.timeline : o.visits.filter((v) => v.status === "COMPLETED" && v.started_at >= since).map((v) => ({ on: v.started_at.slice(0, 10), kind: "visit", title: "Visit", text: bare(v.doctor) }));
  const colour = (t) => /endoscop|scop/i.test(t.title) || t.kind === "procedure" ? "violet" : /CT|scan/i.test(t.title) || t.kind === "investigation" ? "blue" : "green";
  return rows.length ? h("ol", {}, rows.slice(0, 6).map((t) => h("li", { class: colour(t) }, h("i", {}, icon("clipboard", 14)), h("time", {}, day(t.on)), h("div", {}, h("b", {}, t.title), t.text && h("p", {}, t.text))))) : empty("Nothing in the last 12 months.", "calendar");
}

function sure(heading, text, button, work, ask) {
  const why = ask && h("input", { type: "text", maxlength: 300, required: true }), d = dialog(heading, h("form.stack", { onsubmit: (e) => { e.preventDefault(); busy(go, async () => { await work(why?.value.trim()); d.close(); }); } }, h("p", {}, text), why && field(ask, why), h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: () => d.close() }, "Back"))));
  const go = h("button.btn.primary", {}, button); d.querySelector(".actions").append(go); (why || go).focus();
}
function form(heading, button, fields, work) {
  const error = h("p.error", { role: "alert" }), go = h("button.btn.primary", {}, button);
  const d = dialog(heading, h("form.stack", { onsubmit: (e) => { e.preventDefault(); put(error); busy(go, async () => { await work(); d.close(); }, (x) => put(error, x.message)); } }, fields, error, h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: () => d.close() }, "Back"), go)));
  return d;
}
function prescribe(p) {
  const medicine = h("input", { required: true, maxlength: 200 }), how = h("input", { required: true, maxlength: 500 });
  form("Record a prescription", "Record", [h("p", {}, `For ${p.name}, ${p.uhid}. Your name is recorded as the prescriber.`), field("Medicine and strength", medicine), field("Instructions", how)], async () => { await post(`/patients/${p.id}/prescriptions`, { medicine: medicine.value.trim(), instructions: how.value.trim() }); toast("The prescription is recorded."); refresh(); });
}
function raise(p, type = "", note = "", closed = []) {         // closed: requests that would open this patient to the person who raises them
  const kinds = [["billing_explanation", "Question about a bill"], ["insurance_followup", "Insurance follow-up"], ["followup_scheduling", "Schedule a follow-up"], ["clinical_question", "Question for the doctor"], ["report_delay", "Report is late"], ["patient_complaint", "Complaint"], ["logistics_request", "Travel, food or other help"]].filter(([k]) => !closed.includes(k));
  const kind = h("select", {}, options(kinds, type || kinds[0][0])), text = h("textarea", { required: true, maxlength: 2000 }, note);
  form("Raise a request", "Send request", [h("p", {}, `For ${p.name}, ${p.uhid}. The responsible team gets it and must answer in time.`), field("What is it about?", kind), field("What is needed?", text)], async () => { const r = await post("/desk/requests", { patient_id: p.id, type: kind.value, note: text.value.trim() }); toast(r.created ? `Request ${r.id} is with ${r.team}.` : `An open request about this already exists: ${r.id}, ${r.team}.`); refresh(); });
}

// ---------------------------------------------------------------- appointments
// Doctor, day and time in one block. `value()` is the chosen slot.
function slotPicker(doctors, chosen) {
  const doctor = h("select", {}, options(doctors.map((d) => [d.id, `${d.name}, ${d.title}`]), chosen || doctors[0]?.id)), days = h("div.days", { role: "group", "aria-label": "Day" }), times = h("div.times", { role: "group", "aria-label": "Time" });
  let slot = null, run = 0;
  const mark_ = (box, b) => [...box.children].forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  async function pick(b, d) {
    const mine = ++run; slot = null; mark_(days, b); put(times, loading());
    try { const free = await get(`/desk/slots?doctor_id=${encodeURIComponent(doctor.value)}&day=${d}`); if (mine === run) put(times, free.length ? free.map((s) => { const t = h("button.time", { type: "button", "aria-pressed": "false", onclick: () => { slot = s; mark_(times, t); t.closest("dialog").querySelector(".error")?.replaceChildren(); } }, time(s.start_at)); return t; }) : h("p.muted", {}, "No free time on this day.")); } catch (e) { if (mine === run) put(times, h("p.error", {}, e.message)); }
  }
  async function load() {
    const mine = ++run; slot = null; put(days, loading()); put(times);
    try {
      const all = (await get(`/desk/availability?doctor_id=${encodeURIComponent(doctor.value)}`))[doctor.value]; if (mine !== run) return;
      put(days, all.map((x) => { const b = h("button.day", { type: "button", disabled: !x.free, "aria-pressed": "false", "aria-label": `${weekday(x.day)} ${day(x.day)}, ${x.free} free`, onclick: () => pick(b, x.day) }, h("small", {}, weekday(x.day)), h("b", {}, day(x.day).slice(0, 6)), h("small", {}, x.free ? `${x.free} free` : "none")); return b; }));
      const first = all.findIndex((x) => x.free); if (first >= 0) await pick(days.children[first], all[first].day); else put(times, h("p.muted", {}, "No free time in the next 14 days."));
    } catch (e) { if (mine === run) { put(days); put(times, h("p.error", {}, e.message)); } }
  }
  doctor.addEventListener("change", load); load();
  return { el: [field("Doctor", doctor), h("div.field", {}, h("b", {}, "Day"), days), h("div.field", {}, h("b", {}, "Time"), times)], value: () => { if (!slot) throw new Error("Please choose a time."); return slot; } };
}
function patientPicker(patient) {
  if (patient) return { el: h("p.chosen", {}, icon("user"), h("b", {}, patient.name), ` ${patient.uhid}`), value: () => patient };
  const input = h("input", { type: "search", placeholder: "UHID, name or mobile", autocomplete: "off" }), found = h("div.pick"); let wait, chosen = null, asked = 0;
  input.addEventListener("input", () => { clearTimeout(wait); chosen = null; const mine = ++asked, q = input.value.trim(); if (q.length < 2) return put(found); wait = setTimeout(async () => { try { const r = await get(`/desk/patients?limit=5&q=${encodeURIComponent(q)}`); if (mine === asked) put(found, r.patients.length ? r.patients.map((p) => h("button", { type: "button", onclick: () => { chosen = p; input.value = `${p.name}, ${p.uhid}`; put(found); } }, h("b", {}, p.name), ` ${p.uhid}`)) : h("p.muted", {}, "No patient found.")); } catch (e) { put(found, h("p.error", {}, e.message)); } }, 250); });
  return { el: h("div", {}, field("Patient", input), found), value: () => { if (!chosen) throw new Error("Please choose a patient from the list."); return chosen; } };
}
async function book({ patient, doctor }) {
  const doctors = await get("/desk/doctors"), who = patientPicker(patient), slots = slotPicker(doctors, doctor), type = h("select", {}, options([["followup", "Follow-up consultation"], ["new", "New consultation"]])), reason = h("input", { maxlength: 300, placeholder: "Optional" });
  form("Book Appointment", "Confirm booking", [who.el, slots.el, field("Type", type), field("Reason for the visit", reason)], async () => { const a = await post("/desk/appointments", { patient_id: who.value().id, slot_id: slots.value().id, type: type.value, reason: reason.value }); toast(`Booked: ${when(a.start_at)}, ${bare(a.doctor)}. Reference ${a.id}.`); refresh(); }).classList.add("wide");
}
async function move(a) {
  const slots = slotPicker(await get("/desk/doctors"), a.doctor_id);
  form("Reschedule appointment", "Confirm new time", [h("p", {}, h("b", {}, a.patient.name), ` now: ${when(a.start_at)}, ${bare(a.doctor)}`), slots.el], async () => { const n = await post(`/desk/appointments/${a.id}/move`, { slot_id: slots.value().id }); toast(`Moved to ${when(n.start_at)}. New reference ${n.id}.`); refresh(); }).classList.add("wide");
}
const cancelIt = (a) => sure("Cancel this appointment?", `${a.patient.name}, ${when(a.start_at)}, ${bare(a.doctor)}. The time becomes free for others.`, "Cancel appointment", async (reason) => { await post(`/desk/appointments/${a.id}/cancel`, { reason }); toast(`Appointment ${a.id} is cancelled.`); refresh(); }, "Reason");
async function arrive(a) { const t = await post("/desk/visits", { patient_id: a.patient.id, appointment_id: a.id }); token(t); refresh(); }
function token(t) { dialog("Visit registered", [h("div.token", {}, h("p.muted", {}, NOTICE), h("small", {}, "Token"), h("b", {}, t.token), h("p", {}, `${bare(t.doctor)} · ${t.room || "Room not recorded"}`), h("p", {}, `${t.patient.name}, ${t.patient.uhid}`)), h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: () => window.print() }, "Print token"), h("a.btn.primary", { href: "#/queue", onclick: (e) => e.target.closest("dialog").close() }, "Open the queue"))]); }

function appointmentTable(rows, named = true) {
  const heads = ["Time", ...(named ? ["Patient"] : []), "Doctor", "Type and reason", "Booked by", "Status", ""];
  return table(heads, rows.map((a) => [h("div", {}, h("b", {}, time(a.start_at)), h("small", {}, `${weekday(a.start_at)}, ${day(a.start_at)}`)), ...(named ? [person(a.patient)] : []), bare(a.doctor), h("div", {}, a.type_label, h("small", {}, a.reason || "No reason given")), h("div", {}, VIA[a.via] || words(a.via), h("small", {}, a.id)),
    h("div", {}, tag(APPT, a.status), a.token && h("small", {}, `Token ${a.token}`), a.replaced_by && h("small", {}, `Now ${a.replaced_by}`), a.cancel_reason && h("small", {}, a.cancel_reason)),
    a.status === "BOOKED" && [can("visits.manage") && a.start_at.slice(0, 10) === site.today && a.patient?.opens !== false && small("Register visit", () => arrive(a), "primary"), can("appointments.manage") && a.can_change && [small("Reschedule", () => move(a)), small("Cancel", async () => cancelIt(a), "danger")],
      can("appointments.manage") && !a.can_change && small("Mark as missed", async () => sure("Mark as missed?", `${a.patient.name} did not come at ${when(a.start_at)}.`, "Mark as missed", async () => { await post(`/desk/appointments/${a.id}/no-show`); toast("Marked as missed."); refresh(); }))]]), named ? "No appointment for this choice." : "No appointment yet.", "calendar");
}
const remember = (page, q) => { history.replaceState(null, "", `#/${page}?${q}`); route(); };
async function appointments(_parts, q) {
  const first = q.get("day") || site.today, span = q.get("days") || "1", doctor = q.get("doctor") || "", status = q.get("status") || "";
  const set = (k, v) => { q.set(k, v); if (!v) q.delete(k); remember("appointments", q); };
  const [rows, doctors] = await Promise.all([get(`/desk/appointments?first=${first}&last=${plus(first, +span - 1)}${doctor && `&doctor_id=${doctor}`}${status && `&status=${status}`}`), get("/desk/doctors")]);
  every(20000);
  const step = (n, text, ic) => h("button.btn.small.quiet", { type: "button", "aria-label": text, onclick: () => set("day", plus(first, n * +span)) }, ic);
  return [title("Appointments", can("appointments.manage") && h("button.btn.primary", { type: "button", onclick: () => book({}).catch((e) => toast(e.message, "bad")) }, icon("calendar"), "Book Appointment")),
    h("div.filters", {}, h("div.steps", {}, step(-1, "Earlier", "‹"), h("button.btn.small.quiet", { type: "button", onclick: () => set("day", site.today) }, "Today"), step(1, "Later", "›")), field("From", h("input", { type: "date", value: first, onchange: (e) => e.target.value && set("day", e.target.value) })), field("Show", h("select", { value: span, onchange: (e) => set("days", e.target.value) }, options([["1", "One day"], ["7", "7 days"], ["14", "14 days"]], span))),
      field("Doctor", h("select", { value: doctor, onchange: (e) => set("doctor", e.target.value) }, options([["", "All doctors"], ...doctors.map((d) => [d.id, bare(d.name)])], doctor))), field("Status", h("select", { value: status, onchange: (e) => set("status", e.target.value) }, options([["", "All"], ...["BOOKED", "ARRIVED", "COMPLETED", "CANCELLED", "RESCHEDULED", "NO_SHOW"].map((s) => [s, APPT[s][0]])], status)))),
    h("p.lead", {}, `${rows.length} ${rows.length === 1 ? "appointment" : "appointments"}, ${span === "1" ? day(first) : `${day(first)} to ${day(plus(first, +span - 1))}`}`), appointmentTable(rows)];
}

async function registerVisit(p, o) {
  const today = o.appointments.filter((a) => a.status === "BOOKED" && a.start_at.slice(0, 10) === site.today), doctors = await get("/desk/doctors");
  const which = h("select", {}, options([...today.map((a) => [a.id, `Appointment ${time(a.start_at)}, ${bare(a.doctor)}`]), ["", "Without an appointment"]])), doctor = h("select", {}, options(doctors.map((d) => [d.id, d.name]), o.glance.consultant_id)), type = h("select", {}, options([["followup", "Follow-up consultation"], ["new", "New consultation"]])), reason = h("input", { maxlength: 300, placeholder: "Optional" });
  const walk = h("div.stack", {}, field("Doctor", doctor), field("Type", type), field("Reason", reason)), show = () => { walk.hidden = !!which.value; }; which.addEventListener("change", show); show();
  form("Register Visit", "Register and give token", [h("p.chosen", {}, icon("user"), h("b", {}, p.name), ` ${p.uhid}`), field("Visit", which), walk], async () => { const t = await post("/desk/visits", which.value ? { patient_id: p.id, appointment_id: which.value } : { patient_id: p.id, doctor_id: doctor.value, type: type.value, reason: reason.value }); token(t); refresh(); });
}

async function registration() {
  const doctors = await get("/desk/doctors"), i = (o) => h("input", o);
  const f = { title: h("select", {}, options(["", "Mr.", "Mrs.", "Ms.", "Miss", "Master", "Baby", "Dr."].map((x) => [x, x || "None"]))), name: i({ required: true, maxlength: 120, autocomplete: "off" }), sex: h("select", {}, options(Object.entries(SEX))), birth_date: i({ type: "date", required: true, max: site.today }), mobile: i({ type: "tel", required: true, maxlength: 24, autocomplete: "off", placeholder: "+1 312 555 0150" }),
    city: i({ maxlength: 60, value: site.brand.city }), state: i({ maxlength: 60 }), language: h("select", {}, options(["English", "Hindi"].map((x) => [x, x]))), doctor_id: h("select", {}, options([["", "Not decided"], ...doctors.map((d) => [d.id, d.name])])) };
  const error = h("p.error", { role: "alert" }), go = h("button.btn.primary", {}, "Register patient");
  const el = h("form.panel.form", { onsubmit: (e) => { e.preventDefault(); put(error); busy(go, async () => { const body = Object.fromEntries(Object.entries(f).map(([k, x]) => [k, x.value.trim()]).filter(([, v]) => v)); const o = await post("/desk/patients", body); toast(`${o.patient.name} is registered. UHID ${o.patient.uhid}.`); goto(`patients/${o.patient.id}`); }, (x) => put(error, x.message)); } },
    h("div.form-grid", {}, field("Title", f.title), field("Full name", f.name), field("Sex", f.sex), field("Date of birth", f.birth_date), field("Mobile number", f.mobile, "Demonstration: use a fictional number, +1 NXX 555 01XX. Never a real person's."), field("City", f.city), field("State", f.state), field("Language", f.language), field("Doctor", f.doctor_id)), error, h("div.actions", {}, h("button.btn.quiet", { type: "reset", onclick: () => put(error) }, "Clear"), go));
  return [title("Registration"), h("p.lead", {}, "Demonstration: invented people only, never a real person's name or date of birth. The UHID is given automatically. Search first, so nobody is registered twice."), el];
}

// ---------------------------------------------------------------- queue
async function queue(_p, q) {
  const on = q.get("day") || site.today, doctor = q.get("doctor") || "", r = await get(`/desk/queue?day=${on}`), rows = r.tokens.filter((t) => !doctor || t.doctor_id === doctor), doctors = [...new Map(r.tokens.map((t) => [t.doctor_id, t])).values()];
  const set = (k, v) => { q.set(k, v); if (!v) q.delete(k); remember("queue", q); }, change = async (t, s) => { await post(`/desk/queue/${t.id}/status`, { status: s }); toast(`Token ${t.token}: ${TOKEN[s][0].toLowerCase()}.`); refresh(); };
  every(10000);
  return [title("Queue & Token", can("patient.lookup") && h("a.btn", { href: "#/patients" }, "Find a patient to register")), h("div.filters", {}, field("Day", h("input", { type: "date", value: on, max: site.today, onchange: (e) => e.target.value && set("day", e.target.value) })), field("Doctor", h("select", { value: doctor, onchange: (e) => set("doctor", e.target.value) }, options([["", "All doctors"], ...doctors.map((t) => [t.doctor_id, bare(t.doctor)])], doctor)))),
    h("div.tiles", {}, doctors.map((t) => { const mine = r.tokens.filter((x) => x.doctor_id === t.doctor_id), now = mine.find((x) => x.status === "IN_CONSULTATION") || mine.find((x) => x.status === "CALLED"); return h("section.panel.tile", {}, h("small", {}, `${bare(t.doctor)} · ${t.room || ""}`), h("b", {}, now ? now.token : "–"), h("p", {}, now ? TOKEN[now.status][0] : "Nobody inside"), h("p.muted", {}, `${mine.filter((x) => x.status === "WAITING").length} waiting, ${mine.filter((x) => x.status === "DONE").length} done`)); })),
    table(["Token", "Patient", "Doctor", "Visit", "Arrived", "Status", ""], rows.map((t) => [h("b.big", {}, t.token), person(t.patient), h("div", {}, bare(t.doctor), h("small", {}, t.room)), h("div", {}, t.type, h("small", {}, t.reason || "No reason given")), time(t.arrived_at), tag(TOKEN, t.status), t.next.map((s, i) => small(NEXT[s], s === "CANCELLED" ? async () => sure("Cancel this token?", `${t.token}, ${t.patient.name}. The visit is cancelled too.`, "Cancel token", () => change(t, s)) : () => change(t, s), i === 0 ? "primary" : s === "CANCELLED" ? "danger" : ""))]), "Nobody is in the queue. Register a visit from a patient's overview or from Appointments.", "users")];
}

// ---------------------------------------------------------------- requests from families
async function requests(parts, q) {
  if (parts[0]) return request(parts[0]);
  const all = await get("/requests"), show = q.get("show") || "open", rows = all.filter((r) => show === "all" || (show === "mine" ? r.accepted_by_id === me.staff_id && r.status !== "RESOLVED" : ["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"].includes(r.status)));
  every(10000);
  return [title("Requests"), h("div.filters", {}, field("Show", h("select", { value: show, onchange: (e) => { q.set("show", e.target.value); remember("requests", q); } }, options([["open", "Open"], ["mine", "Mine"], ["all", "All"]], show)))),
    table(["Request", "Patient", "Team", "Since", "Answer due", "Status", ""], rows.map((r) => { const since = inIndia(r.created_at), due = r.due_at && inIndia(r.due_at); return [h("div", {}, h("b", {}, words(r.handoff_type)), h("small", {}, r.id), r.priority !== "NORMAL" && h("span.tag.bad", {}, words(r.priority))), h("div", {}, r.patient?.name || r.patient_id), h("div", {}, r.assigned_to, h("small", {}, r.accepted_by ? `Owner: ${bare(r.accepted_by)}` : "No owner yet")), `${day(since.date)}, ${since.time}`, due ? `${day(due.date)}, ${due.time}` : "None", tag(REQUEST, r.status), h("a.btn.small", { href: `#/requests/${r.id}` }, "Open")]; }), "No request here.", "chat")];
}
async function request(id) {
  const r = await get(`/requests/${encodeURIComponent(id)}`), mine = r.accepted_by_id === me.staff_id, active = r.status === "HUMAN_ACTIVE", open = r.status !== "RESOLVED" && r.status !== "CLOSED_LEGACY", acts = can("handoff.act") && (can("handoff.act_any_team") || me.teams.includes(r.assigned_to));
  const text = h("textarea", { "aria-label": "Your reply", placeholder: "Write to the family…", maxlength: 2000 }), who = { patient: "Family", assistant: "Assistant", human: "Hospital staff", system: "Hospital update" };
  const send = small("Send reply", async () => { if (!text.value.trim()) throw new Error("Please write a message first."); await post(`/requests/${r.id}/reply`, { text: text.value.trim() }); text.value = ""; toast("Sent to the family."); await renew(); }, "primary");
  const note = (path, heading, words_, button, done) => async () => { const t = h("textarea", { maxlength: 2000 }); form(heading, button, [h("p", {}, words_), field("Note (optional)", t)], async () => { await post(`/requests/${r.id}/${path}`, { note: t.value }); toast(done); refresh(); }); };
  const lines = (list) => list.length ? list.map((m) => { const t = inIndia(m.created_at); return h("div.said", { class: m.sender }, h("small", {}, `${who[m.sender] || m.sender}, ${day(t.date)} ${t.time}`), h("p", {}, m.body)); }) : empty("No message yet.", "chat");
  const talk = h("div.talk-log", { tabindex: "0", "aria-label": "Conversation" }, lines(r.transcript)), newest = () => requestAnimationFrame(() => { talk.scrollTop = talk.scrollHeight; });
  let seen = r.transcript.length; newest();
  // Only the conversation is renewed, so a reply that is being written stays; the page is drawn again when the request itself has changed.
  async function renew() {
    try { const n = await get(`/requests/${encodeURIComponent(id)}`); if (!talk.isConnected) return; if (n.transcript.length !== seen) { seen = n.transcript.length; put(talk, lines(n.transcript)); newest(); }
      if ((n.status !== r.status || n.accepted_by_id !== r.accepted_by_id || n.assigned_to !== r.assigned_to) && !text.value.trim()) refresh(); } catch { /* the next action reports it */ }
  }
  if (open) timers.push(setInterval(() => { if (awake() && !document.querySelector("dialog[open]")) renew(); }, 5000));
  return [crumbs(["Requests", "requests"], [r.id]), title(words(r.handoff_type), tag(REQUEST, r.status)), h("div.columns", {}, h("div.left", {},
    h("section.panel.talk", {}, head("chat", "Conversation"), talk,
      active && mine ? h("div.answer", {}, text, h("div.actions", {}, small("Return to assistant", note("return", "Return to the assistant?", "The assistant answers again. The issue stays open and yours.", "Return", "Returned. The issue is still open.")), small("Resolve", note("resolve", "Resolve this request?", "The family is asked whether it is really solved. If they say no, it opens again.", "Resolve", "Resolved. The family is asked to confirm.")), send))
        : h("p.muted.pad", {}, active ? `${bare(r.accepted_by)} is answering this family.` : open ? "Accept the request to answer. Until somebody accepts, the assistant stays in the chat." : "This request is closed."))),
  h("div.right", {}, h("section.panel.glance", {}, head("info", "Request"), h("dl", {}, [["Patient", r.patient?.name || r.patient_id], ["Team", r.assigned_to], ["Owner", bare(r.accepted_by) || "Nobody yet"], ["Priority", words(r.priority)], ["Reason", r.reason || "Not recorded"], ["Suggested next step", r.next_step || "None"]].map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
    h("div.pad.stack", {}, open && !(active && mine) && acts && (!r.accepted_by_id || mine || r.status === "PENDING") && small("Accept", async () => { await post(`/requests/${r.id}/accept`); toast("You own this request now."); refresh(); }, "primary"),
      open && (can("handoff.reassign_any") || acts || mine) && small("Give to another team", async () => { const t = h("select", {}, options(site.teams.filter((x) => x !== r.assigned_to).map((x) => [x, x]))), n = h("textarea", { maxlength: 2000 }); form("Give to another team", "Give", [field("Team", t), field("Note", n)], async () => { await post(`/requests/${r.id}/reassign`, { team: t.value, note: n.value }); toast(`Given to ${t.value}.`); goto("requests"); }); }),
      can("patient.lookup", "patient.view_all", "patient.view_assigned", "patient.view_placed") && h("a.btn.small.quiet", { href: `#/patients/${r.patient_id}` }, "Open patient"))),
  h("section.panel.summary", {}, head("clipboard", "Handover summary"), h("pre", { tabindex: "0" }, r.summary))))];
}

// ---------------------------------------------------------------- bills and reports
function billTable(rows, named = true) {
  const COLOUR = { PAID: "good", "PART PAID": "warn", DUE: "bad" };
  const view = (b) => dialog(`Bill ${b.id}`, [h("p", {}, h("b", {}, b.patient.name), ` ${b.patient.uhid}, ${day(b.issued_on)}`), h("table.lines", {}, h("tbody", {}, b.lines.map((l) => h("tr", {}, h("td", {}, l.item), h("td", {}, rupees(l.amount)))), [["Total", b.total], ["Paid", b.paid], ["To pay", b.due]].map(([k, v]) => h("tr.sum", {}, h("td", {}, k), h("td", {}, rupees(v)))))), h("p.muted", {}, `Source: ${b.source}. Amounts are read-only here: nobody can change, waive or mark a bill as paid in AskNone.`),
    h("div.actions", {}, can("handoff.create") && !site.own_requests.includes("billing_explanation") && h("button.btn", { type: "button", onclick: (e) => { e.target.closest("dialog").close(); raise(b.patient, "billing_explanation", `About bill ${b.id}: `); } }, "Raise a question"), small("Download PDF", () => download(`/desk/bills/${b.id}/file`, `${b.id}.pdf`), "primary"))]);
  return table(["Bill", ...(named ? ["Patient"] : []), "Date", "Total", "Paid", "To pay", "Status", ""], rows.map((b) => [h("b", {}, b.id), ...(named ? [person(b.patient)] : []), day(b.issued_on), rupees(b.total), rupees(b.paid), rupees(b.due), h("span.tag", { class: COLOUR[b.status] }, words(b.status)), small("View", async () => view(b))]), "No bill here.", "bill");
}
async function billing(_p, q) {
  const all = await get("/desk/bills"), show = q.get("status") || "", rows = all.filter((b) => !show || (show === "open" ? b.due > 0 : b.due === 0)), sum = (k) => all.reduce((n, b) => n + b[k], 0);
  return [title("Billing"), h("div.tiles", {}, [["Billed", sum("total")], ["Paid", sum("paid")], ["To pay", sum("due")]].map(([k, v]) => h("section.panel.tile", {}, h("small", {}, k), h("b", {}, rupees(v)), h("p.muted", {}, `${all.length} bills`)))), h("div.filters", {}, field("Show", h("select", { value: show, onchange: (e) => { q.set("status", e.target.value); remember("billing", q); } }, options([["", "All bills"], ["open", "With an amount to pay"], ["paid", "Paid"]], show)))), h("p.lead", {}, "The hospital's own figures, read-only."), billTable(rows)];
}
function reportTable(rows, release, named = true) {
  const R = { RELEASED: ["Released to patient", "good"], AWAITING_RELEASE: ["Waiting for release", "warn"], IN_PROGRESS: ["In progress", ""] };
  return table(["Report", ...(named ? ["Patient"] : []), "Type", "Date", "Doctor", "Status", ""], rows.map((r) => [h("div", {}, h("b", {}, r.title), h("small", {}, r.id)), ...(named ? [person(r.patient)] : []), r.category, day(r.report_date), bare(r.doctor), h("div", {}, tag(R, r.status), r.released_by && h("small", {}, `By ${bare(r.released_by)}`)),
    [r.status === "IN_PROGRESS" ? h("small", {}, "No document yet") : small("Open", () => download(`/desk/reports/${r.id}/file`, `${r.id}.pdf`)), release && r.status === "AWAITING_RELEASE" && small("Release", async () => sure("Release this report?", `${r.title} of ${r.patient.name}. The patient can open it in the website chat at once. This cannot be taken back.`, "Release to patient", async () => { await post(`/desk/reports/${r.id}/release`); toast("The patient can see the report now."); refresh(); }), "primary")]]), "No report here.", "file");
}
async function reports(_p, q) {
  const docs = can("clinical.view") ? await get("/desk/reports") : null, counts = can("ops.view", "visits.manage") ? await get(`/desk/activity?days=${q.get("days") || 14}`) : null, top = counts && Math.max(1, ...counts.days.map((d) => Math.max(d.visits, d.appointments)));
  const bar = (n, cls) => h("span.bar-cell", {}, h("progress", { max: top, value: n, class: cls, "aria-hidden": "true" }), String(n));
  return [title("Reports"), docs && [h("h3", {}, "Patient reports"), h("p.lead", {}, "Reports of patients in your care."), reportTable(docs, can("content.review"))],
    counts && [h("h3", {}, "Front-desk activity"), h("div.filters", {}, field("Period", h("select", { value: q.get("days") || "14", onchange: (e) => { q.set("days", e.target.value); remember("reports", q); } }, options([["7", "7 days"], ["14", "14 days"], ["30", "30 days"]], q.get("days") || "14")))),
      h("div.tiles", {}, [["Visits", "visits"], ["Appointments", "appointments"], ["Cancelled", "cancelled"], ["Missed", "missed"]].map(([k, f]) => h("section.panel.tile", {}, h("small", {}, k), h("b", {}, String(counts.days.reduce((n, d) => n + d[f], 0)))))),
      table(["Day", "Visits", "Appointments", "Cancelled", "Missed"], [...counts.days].reverse().map((d) => [`${weekday(d.day)}, ${day(d.day)}`, bar(d.visits, "one"), bar(d.appointments, "two"), String(d.cancelled), String(d.missed)]), "No activity."),
      h("div.pair", {}, h("div", {}, h("h3", {}, "Visits by doctor"), table(["Doctor", "Visits"], counts.doctors.map((d) => [bare(d.doctor), String(d.visits)]), "No visit in this period.")), h("div", {}, h("h3", {}, "Where appointments were booked"), table(["Booked by", "Appointments"], counts.booked_via.map((d) => [VIA[d.via] || words(d.via), String(d.appointments)]), "No appointment in this period.")))]];
}

// ---------------------------------------------------------------- settings
async function settings(parts) {
  const tabs = [["account", "My access"], ["hospital", "Hospital"], can("staff.manage") && ["employees", "Employees"], can("audit.view") && ["audit", "Audit log"]].filter(Boolean), tab = tabs.some((t) => t[0] === parts[0]) ? parts[0] : "account";
  const views = {
    account: async () => [h("section.panel.glance", {}, head("user", "My access"), h("dl", {}, [["Name", me.display_name], ["Login", me.login], ["Employee number", me.staff_id], ["Role", me.roles.join(", ")], ["Teams", me.teams.join(", ") || "None"], ["Hospital", site.brand.name]].map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))),
      h("section.panel.text", {}, h("h2", {}, "What I may do here"), h("ul", {}, site.access.map((x) => h("li", {}, x))), h("p.muted", {}, "Access to patients is requested by an administrator and approved by a second person.")), h("p", {}, small("Sign out", signOut, "quiet"))],
    hospital: async () => [h("section.panel.glance", {}, head("hospital", "Hospital"), h("dl", {}, [["Name", site.name], ["City", site.brand.city], ["Assistant", site.brand.assistant_name], ["Today", `${weekday(site.today)}, ${day(site.today)}`]].map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))), h("h3", {}, "Doctors and clinic hours"),
      table(["Doctor", "Languages", "Hours"], site.doctors.map((d) => [h("div", {}, h("b", {}, d.name), h("small", {}, d.title)), d.languages, h("ul.plain", {}, Object.entries(d.hours).map(([k, v]) => h("li", {}, `${words(k)}: ${v.map(([a, b]) => `${clock(a)} – ${clock(b)}`).join(", ")}`)))]), "No doctor recorded."), h("p.muted", {}, "Name, colours, specialities, answers and hours come from the hospital's approved configuration. They cannot be changed on this screen.")],
    employees: async () => [h("p.lead", {}, "Roles, places and approvals are changed in the administration app."), table(["Employee", "Login", "Role", "Status", "Approval"], (await get("/hospital/employees")).map((x) => [h("div", {}, h("b", {}, x.display_name), h("small", {}, x.staff_id)), x.login, x.roles.map((r) => r.name).join(", ") || "None", h("span.tag", { class: x.status === "ACTIVE" ? "good" : "grey" }, words(x.status)), x.awaiting_approval.length ? `${x.awaiting_approval.length} waiting` : "Complete"]), "No employee.")],
    audit: async () => [h("p.lead", {}, "The last 100 events of this hospital. Patient information in them is withheld."), table(["When", "Who", "What", "Patient"], (await get("/hospital/audit?limit=100")).map((e) => { const t = inIndia(e.created_at); return [`${day(t.date)}, ${t.time}`, bare(e.actor), words(e.event_type.replaceAll(".", " ")), e.patient_id || "None"]; }), "No event.")],
  };
  return [title("Settings"), h("div.tablist.alone", { role: "tablist" }, tabs.map(([k, t]) => h("a", { role: "tab", href: `#/settings/${k}`, "aria-selected": String(k === tab) }, t))), await views[tab]()];
}

if (session.token) start(); else signIn();
