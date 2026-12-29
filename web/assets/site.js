// The hospital's website and its chat. The hospital in the address decides which public text is shown; a patient is only ever the signed-in one.
import { add, bare, busy, clock, day, download, failure, get, h, icon, inIndia, loading, logo, mark, notice, onSessionEnd, post, put, session, theme, time, toast, weekday, when, field } from "./lib.js";

const hospital = location.pathname.split("/").filter(Boolean)[1], base = `/h/${hospital}`, door = `${base}/patient`;
session.key = `asknone.patient.${hospital}`;
const ASK = { book: "I want to book an appointment", manage: "I want to reschedule or cancel my appointment", reports: "I want to check my reports", followup: "I want to book a follow-up", doctors: "Which doctors are available?" };
const NEEDS_YOU = ["book", "manage", "reports", "followup"];
const HOURS = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };

let site, me = null, chat = null, earlier = null, messages = [], pending = null, online = true, lastTouch = Date.now(), ahead = 0;
const hospitalNow = () => Date.now() + ahead;                       // the hospital's clock: a demonstration may run on a simulated one
let guest = [];                                                    // what was said before signing in: this browser tab only
try { guest = JSON.parse(sessionStorage.getItem(`${session.key}.guest`)) || []; } catch { guest = []; }

const go = (id) => document.getElementById(id).scrollIntoView({ behavior: "smooth" });

// ---------------------------------------------------------------- the page
function menu(label, items) {
  const box = h("details.menu", {}, h("summary", {}, label, icon("down", 16)), h("div.menu-list", {}, items.map(([text, act]) => h("button", { type: "button", onclick: () => { box.open = false; closeNav(); act(); } }, text))));
  return box;
}
function closeNav() { document.querySelector(".site-nav")?.classList.remove("open"); document.querySelector(".nav-button")?.setAttribute("aria-expanded", "false"); }
const link = (text, id) => h("button.nav-link", { type: "button", onclick: () => { closeNav(); go(id); } }, text);

function hours(d) {
  const rows = [];
  for (const [key, label] of Object.entries(HOURS)) {
    const text = (d.hours[key] || []).map(([a, b]) => `${clock(a)} – ${clock(b)}`).join(", "), last = rows[rows.length - 1];
    if (!text) continue;
    if (last && last.text === text) last.to = label; else rows.push({ from: label, to: null, text });
  }
  return rows.map((r) => h("li", {}, h("b", {}, r.to ? `${r.from}–${r.to}` : r.from), h("span", {}, r.text)));
}
const nextFree = (d) => d.days.find((x) => x.free);

function page() {
  const w = site;
  const nav = h("nav.site-nav", { "aria-label": "Main" }, link("Home", "home"), link("Doctors", "doctors"),
    menu("Specialities", w.specialities.map((s) => [s.name, () => { go("specialities"); document.getElementById(`sp-${s.id}`).focus(); }])),
    menu("Patients", [["Book an appointment", () => step("book")], ["Reschedule or cancel", () => step("manage")], ["Check reports", () => step("reports")], ["Questions and answers", () => go("faqs")]]));
  const burger = h("button.icon.nav-button", { type: "button", "aria-label": "Menu", "aria-expanded": "false", onclick: () => burger.setAttribute("aria-expanded", String(nav.classList.toggle("open"))) }, icon("menu"));
  put(document.getElementById("app"), notice(w.notice),
    h("div.page", {},
      h("header.site-head", {}, h("button.brand", { type: "button", "aria-label": `${w.brand.name}, to the top`, onclick: () => go("home") }, logo(w.brand)), nav, burger),
      h("main", {},
        h("section.hero", { id: "home" }, h("h1", {}, w.hero.title), h("p", {}, w.hero.text), h("button.btn.primary", { type: "button", onclick: () => step("book") }, "Book Appointment")),
        h("section.cards", { id: "specialities", "aria-label": "Specialities" }, w.specialities.map((s) => h("article.card", { id: `sp-${s.id}`, tabindex: "-1" }, h("span.round", {}, icon(s.icon, 38)), h("h3", {}, s.name), h("p", {}, s.text),
          h("button.link", { type: "button", onclick: () => step("book", { focus: s.id }) }, "Book", icon("right", 16))))),
        h("section.block", { id: "doctors" }, h("h2", {}, "Our doctors"), h("div.doctors", {}, w.doctors.map((d) => h("article.card.doctor", {}, h("span.avatar", {}, icon("scope", 30)), h("h3", {}, d.name), h("p.role", {}, d.title), h("p", {}, d.about),
          h("p.small", {}, `Speaks ${d.languages}`), h("ul.hours", {}, hours(d)), h("p.small", {}, nextFree(d) ? `Next free day: ${weekday(nextFree(d).day)}, ${day(nextFree(d).day)}` : "No free times in the next 14 days"),
          h("button.btn.small", { type: "button", disabled: !nextFree(d), onclick: () => step("book", { doctor: d.id }) }, "Book with this doctor"))))),
        h("section.block", { id: "faqs" }, h("h2", {}, "Questions and answers"), w.faqs.map((f) => h("details.faq", {}, h("summary", {}, f.question, icon("down", 18)), h("p", {}, f.answer))))),
      h("footer", {}, logo(w.brand, true, w.brand.city), h("p", {}, "This is a demonstration with invented patients, doctors and answers. It is not a real hospital's website and gives no medical advice. In an emergency call your local emergency number."),
        h("p", {}, h("a", { href: "/staff" }, "Hospital staff sign-in")))),
    h("div.scrim"), panel, launcher);
  document.addEventListener("click", (e) => document.querySelectorAll("details.menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; }));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { document.querySelectorAll("details.menu[open]").forEach((m) => { m.open = false; }); closeNav(); } });
}

// ---------------------------------------------------------------- the chat window
const log = h("div.log", { role: "log", "aria-live": "polite", tabindex: "0", "aria-label": "Conversation" }), said = h("div.said"), area = h("div.step"), status = h("span.status"), who = h("div.who"), panel = h("section.chat", { "aria-label": "Chat", hidden: true });
const input = h("input", { type: "text", maxlength: 2000, placeholder: "Type your message...", "aria-label": "Your message", autocomplete: "off" }), send = h("button.send", { type: "submit", "aria-label": "Send" }, icon("send", 24));
const notYet = (what) => place(h("p", {}, `${what} are not part of this demonstration. Please type your message.`));
const clip = h("button.tool", { type: "button", "aria-label": "Attach a file", title: "Attach a file", onclick: () => notYet("File uploads") }, icon("clip", 28)), mic = h("button.tool", { type: "button", "aria-label": "Speak", title: "Speak", onclick: () => notYet("Voice messages") }, icon("mic", 24));
const launcher = h("button.launcher", { type: "button", hidden: true, onclick: () => show(true) }, icon("chat", 26), h("span", {}, "Chat with us"));

function buildPanel() {
  const quick = (name, text, act, wide) => h("button.quick", { type: "button", class: wide ? "wide" : "", onclick: act }, icon(name, 32), h("span", {}, text));
  put(log, bubble("assistant", `👋 Hello! I'm your ${site.brand.assistant_name}.\nHow can I help you today?`, inIndia(hospitalNow()).time),
    h("div.quicks", {}, quick("calendar", "Book an Appointment", () => step("book")), quick("reschedule", "Reschedule / Cancel", () => step("manage")), quick("file", "Check\nReports", () => step("reports")), quick("heart", "Follow-up\nCare", () => step("followup")),
      quick("users", "Doctor Availability", () => step("doctors"), true), quick("help", "Ask a Question (FAQs)", () => step("faq"), true)), said, area);
  put(panel, h("header", {}, h("span.chat-mark", {}, mark(38)), h("div.chat-title", {}, h("h2", {}, site.brand.name), h("p", {}, "Virtual Assistant", status)),
    h("button.round-button", { type: "button", "aria-label": "Minimise chat", onclick: () => show(false) }, icon("minus")), h("button.round-button", { type: "button", "aria-label": "Close chat and sign out", title: "Close and sign out", onclick: close }, icon("close"))),
  who, log, h("form.write", { onsubmit: (e) => { e.preventDefault(); const text = input.value.trim(); if (text) busy(send, () => typed(text)); else input.focus(); } }, clip, h("div.entry", {}, input, mic), send));
  drawWho();
}

function show(open) {
  panel.hidden = !open; launcher.hidden = open; document.body.classList.toggle("with-chat", open);
  sessionStorage.setItem(`${session.key}.open`, open ? "1" : "0");
  if (open) { down(); if (matchMedia("(min-width: 900px)").matches) input.focus({ preventScroll: true }); }
}
async function close() {
  const was = me;
  await signOut();
  guest = []; keep(); draw(); put(area); show(false);
  if (was) toast("You are signed out. Your conversation is kept for your next visit.");
}

function drawWho() {
  put(who, me && [icon("user", 18), h("span", {}, `Signed in: ${me.patient.name}`), earlier && h("button.link", { type: "button", onclick: () => run(goBack) }, "Earlier conversation"), h("button.link", { type: "button", onclick: async () => { await signOut(); draw(); put(area); } }, "Sign out")]);
  who.hidden = !me || site.open_demo;                 // the demonstration signs nobody in on the screen
}
async function goBack() {
  messages = await get(`${door}/conversations/${earlier}/messages`); chat = earlier; earlier = null;
  sessionStorage.setItem(`${session.key}.chat`, chat); drawWho(); put(area); draw();
}
const down = () => requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
const keep = () => sessionStorage.setItem(`${session.key}.guest`, JSON.stringify(guest.slice(-30)));

function bubble(sender, text, at, label) {
  const mine = sender === "patient";
  return h("div.line", { class: mine ? "mine" : sender }, !mine && h("span.from", {}, sender === "human" ? icon("user", 24) : mark(28)),
    h("div.said-one", {}, label && h("p.label", {}, label), h("p.bubble", {}, text), at && h("p.at", {}, at, mine && icon("ticks", 18), mine && h("span.sr", {}, "Received"))));
}
const LABEL = { human: "Hospital staff", system: "Hospital update" };
function draw() {
  put(said, guest.map((g) => bubble(g.sender, g.body, g.at)), messages.map((m) => bubble(m.sender, m.body, stamp(m.created_at), LABEL[m.sender])));
  if (area.querySelector(".asks") && confirms()) said.lastElementChild.remove();       // the patient card below says it
  down();
}
function stamp(utc) { const t = inIndia(utc), now = inIndia(hospitalNow()); return t.date === now.date ? t.time : `${day(t.date)}, ${t.time}`; }
const unsaid = (n) => { guest.splice(n); keep(); draw(); };                // said before signing in, now said again on the record
function local(sender, body) { guest.push({ sender, body, at: inIndia(hospitalNow()).time }); keep(); draw(); }

// The guided step sits at the end of the conversation. Its result comes back from the server as a message.
const confirms = () => messages.at(-1)?.sender === "assistant" && /confirm the patient details/.test(messages.at(-1).body);
function place(...kids) { const merged = area.querySelector(".asks"); put(area, h("div.line.assistant", {}, h("span.from", {}, mark(28)), h("div.bubble.form", {}, kids))); if (merged || area.querySelector(".asks")) draw(); down(); }
const stepError = (e) => { area.querySelector(".error")?.remove(); (area.querySelector(".form") || area).append(h("p.error", { role: "alert" }, e.message)); down(); };
const act = (button, work) => busy(button, () => { area.querySelector(".error")?.remove(); return work(); }, stepError);
const button = (text, work, kind = "primary") => { const b = h("button.btn", { type: "button", class: kind, onclick: () => act(b, work) }, text); return b; };

// ---------------------------------------------------------------- signing in
async function signOut() { if (session.token) try { await post(`${door}/auth/logout`); } catch { /* it ends by itself */ } forget(); }
function forget() { session.token = null; sessionStorage.removeItem(`${session.key}.chat`); me = chat = pending = earlier = null; messages = []; guest = []; keep(); if (site) drawWho(); }
onSessionEnd(() => { forget(); draw(); put(area); toast("Your session has ended. Please sign in again.", "bad"); });

async function restore() {
  if (!session.token) return;
  try { await enter(); } catch { forget(); }
}
async function enter() {
  me = await get(`${door}/home`);
  const mine = sessionStorage.getItem(`${session.key}.chat`);         // a reload continues the thread of this sign-in
  if (mine) try { messages = await get(`${door}/conversations/${mine}/messages`); chat = mine; return drawWho(); } catch { /* it is no longer ours */ }
  const opened = await post(`${door}/chat`);
  chat = opened.id; messages = opened.messages; earlier = opened.previous;
  sessionStorage.setItem(`${session.key}.chat`, chat);
  drawWho();
}

async function openDemo(who) {                                      // presenting only: the server decides whether this exists
  const { token } = await post(`${door}/auth/demo`, { who });
  session.token = token;
  await enter(); put(area); draw();
  const next = pending; pending = null;
  if (next) await next();
}

async function signIn(then, another = false) {
  pending = then;
  if (site.open_demo && !another) return openDemo("");
  if (site.open_demo) {
    const other = h("input", { type: "text", autocomplete: "off", maxlength: 24, required: true, placeholder: "e.g. +1 312 555 0102" });
    const form = h("form.stack", { onsubmit: (e) => { e.preventDefault(); act(form.lastChild, () => openDemo(other.value.trim())); } }, h("p", {}, "Which patient is it for?"), field("Registered mobile number or UHID", other), h("button.btn.primary", {}, "Continue"));
    place(form); return other.focus();
  }
  const phone = h("input", { type: "text", autocomplete: "off", maxlength: 24, placeholder: "e.g. +1 312 555 0101" }), code = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6 });
  const ask = h("form.stack", { onsubmit: (e) => { e.preventDefault(); act(ask.lastChild, sendCode); } }, h("p", {}, "To protect patient information, please sign in first."),
    field("Registered mobile number or UHID", phone), h("button.btn.primary", {}, "Send code"));
  async function sendCode() {
    const { status: s } = await post(`${door}/auth/code`, { phone: phone.value.trim() });
    if (s === "invalid_phone") throw new Error("Please check the number. Include the country code, or type the UHID.");
    if (["rate_limited", "locked"].includes(s)) throw new Error("Too many attempts. Please wait a while and try again.");
    if (s === "unavailable" || s === "send_failed") throw new Error("A code cannot be sent right now. Please try again later.");
    const check = h("form.stack", { onsubmit: (e) => { e.preventDefault(); act(check.querySelector(".primary"), verify); } },
      h("p", {}, s === "cooldown" ? "A code was sent a moment ago. Please enter it, or wait a minute for a new one." : "If this number is registered, a 6-digit code is on its way."),
      site.synthetic && h("p.small", {}, "Demonstration: no message is sent. The code is in the window of the demo server."),
      field("6-digit code", code), h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: () => signIn(pending) }, "Use another number"), h("button.btn.primary", {}, "Verify")));
    place(check); code.focus();
  }
  async function verify() {
    const { token } = await post(`${door}/auth/verify`, { phone: phone.value.trim(), code: code.value.trim() });
    session.token = token;
    await enter(); put(area); draw();
    const next = pending; pending = null;
    if (next) await next();
  }
  place(ask);
  if (!panel.hidden) phone.focus();
}

// ---------------------------------------------------------------- messages
async function typed(text) {
  try {
    if (me) {
      const out = await post(`${door}/chat/${chat}`, { text });
      input.value = ""; messages = out.messages; put(area); draw();
      if (out.action) await open(out.action);
    } else {
      const out = await post(`${base}/ask`, { text }), n = guest.length, again = () => { unsaid(n); return typed(text); };
      input.value = ""; put(area); local("patient", text); local("assistant", out.reply);
      if (out.kind === "unknown") place(h("p", {}, "Shall I pass your question to the hospital?"), button(site.open_demo ? "Yes, send it" : "Sign in and send it", async () => signIn(again)));
      else if (out.action && NEEDS_YOU.includes(out.action)) await signIn(again);
      else if (out.action) await open(out.action);
    }
  } catch (e) { place(h("p.error", { role: "alert" }, e.message)); }
}

// A button of the page or of the chat
async function step(name, chosen = {}) {
  show(true);
  try {
    if (name === "faq") return faqs();
    if (me) { put(area, loading()); const out = await post(`${door}/chat/${chat}`, { text: ASK[name] }); messages = out.messages; put(area); draw(); return await open(name, chosen); }
    const n = guest.length;
    local("patient", ASK[name]);
    if (!NEEDS_YOU.includes(name)) return await open(name, chosen);
    await signIn(() => { unsaid(n); return step(name, chosen); });
  } catch (e) { place(h("p.error", { role: "alert" }, e.message)); }
}
async function open(name, chosen = {}) {
  if (name === "doctors") return availability();
  if (name === "faq") return faqs();
  me = await get(`${door}/home`); drawWho();
  return { book: () => patientCard("new", chosen), followup: () => patientCard("followup", chosen), manage: manage, reports: reports }[name]();
}

function patientCard(kind, chosen) {
  const p = me.patient;
  place(h("div.asks", {}, (confirms() ? messages.at(-1).body : "Please confirm the patient details.").split("\n").map((x) => h("p", {}, x))),
    h("div.person", {}, h("span.avatar", {}, icon("user", 30)), h("div", {}, h("b", {}, p.name), h("p", {}, `UHID: ${p.uhid}`, h("i", {}, "|"), `${p.age} Years`)), h("button.link", { type: "button", onclick: async () => { await signOut(); draw(); signIn(() => step(kind === "new" ? "book" : "followup", chosen), true); } }, "Change")),
    button("Confirm & Proceed", async () => (kind === "followup" ? followUp() : choose({ kind, ...chosen }))));
}

function followUp() {
  const f = me.followup, last = site.doctors[0]?.days.at(-1)?.day, chosen = { kind: "followup", doctor: f?.doctor_id || me.usual_doctor };
  if (!f) return choose(chosen);
  const far = f.on_date > last;
  place(h("p", {}, `Your next review with ${bare(f.doctor)} is planned for ${day(f.on_date)}.`), far && h("p.small", {}, `Online booking is open until ${day(last)}. For a later day I can pass a request to the team that schedules follow-ups.`),
    me.followup_request ? h("p", {}, h("b", {}, `Your request ${me.followup_request} is already with the hospital.`))
      : far && button("Request this follow-up", async () => { await post(`${door}/followup-requests`, { conversation: chat, day: f.on_date }); await refresh(); }),
    button(far ? "Book an earlier visit" : "Choose a time", async () => choose(chosen), far ? "quiet" : "primary"));
}

// Doctor, day, time, then one confirmation. `moving` is the appointment that is being moved.
async function choose({ kind, doctor, focus, moving }) {
  site.doctors = await get(`${base}/doctors`);
  let d = site.doctors.find((x) => x.id === doctor) || null;
  if (!d) {
    const group = site.specialities.find((s) => s.id === focus);
    if (!group && focus !== "*" && site.specialities.length > 1) return place(h("p", {}, "What is the visit about?"), h("div.choices", {}, site.specialities.map((s) => h("button.choice", { type: "button", onclick: () => run(() => choose({ kind, focus: s.id })) }, icon(s.icon, 26), h("b", {}, s.name)))),
      h("button.link", { type: "button", onclick: () => run(() => choose({ kind, focus: "*", doctor: null })) }, "I'm not sure: show all doctors"));
    const list = site.doctors.filter((x) => !group || x.focus.includes(group.id));
    return place(h("p", {}, "Please choose a doctor."), list.length ? h("div.choices.tall", {}, list.map((x) => h("button.choice", { type: "button", disabled: !nextFree(x), onclick: () => run(() => choose({ kind, doctor: x.id })) }, icon("scope", 26), h("span", {}, h("b", {}, x.name), h("small", {}, x.title), h("small", {}, nextFree(x) ? `Next free: ${weekday(nextFree(x).day)}, ${day(nextFree(x).day)}` : "No free times in the next 14 days"))))) : h("p", {}, "No doctor is recorded for this speciality."),
      h("button.link", { type: "button", onclick: () => run(() => choose({ kind })) }, "Back"));
  }
  const times = h("div.times"), days = h("div.days", { role: "group", "aria-label": "Day" });
  async function pick(x) {
    for (const b of days.children) b.setAttribute("aria-pressed", String(b.dataset.day === x));
    put(times, loading());
    try {
      const free = await get(`${base}/slots?doctor_id=${encodeURIComponent(d.id)}&day=${x}`);
      put(times, free.length ? free.map((s) => h("button.time", { type: "button", onclick: () => confirm(s) }, time(s.start_at))) : h("p", {}, "This day has just filled up. Please choose another one."));
    } catch (e) { put(times); stepError(e); }
    down();
  }
  add(days, d.days.filter((x) => x.free).map((x) => h("button.day", { type: "button", "data-day": x.day, onclick: () => pick(x.day) }, h("small", {}, weekday(x.day)), h("b", {}, day(x.day).slice(0, 6)))));
  function confirm(s) {
    const why = h("input", { type: "text", maxlength: 200, placeholder: "Optional, for the front desk" });
    place(h("p", {}, moving ? "Move your appointment to this time?" : "Please check and confirm."), h("dl.sum", {}, h("dt", {}, "Patient"), h("dd", {}, me.patient.name), h("dt", {}, "Doctor"), h("dd", {}, d.name), h("dt", {}, "When"), h("dd", {}, when(s.start_at)), moving && [h("dt", {}, "Instead of"), h("dd", {}, when(moving.start_at))]),
      !moving && field("Reason for the visit", why), h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: () => run(() => choose({ kind, doctor: d.id, moving })) }, "Back"),
        button(moving ? "Confirm new time" : "Confirm booking", async () => {
          const a = moving ? await post(`${door}/appointments/${moving.id}/move`, { conversation: chat, slot_id: s.id }) : await post(`${door}/appointments`, { conversation: chat, slot_id: s.id, type: kind, reason: why.value });
          await refresh(); me = await get(`${door}/home`); if (!a.emergency) booked(a);
        })));
  }
  const first = nextFree(d);
  place(h("p", {}, h("b", {}, d.name), `: choose a day and a time.`), first ? [days, times] : h("p", {}, "There are no free times in the next 14 days."),
    !moving && h("button.link", { type: "button", onclick: () => run(() => choose({ kind })) }, "Choose another doctor"));
  if (first) await pick(first.day);
}
const run = async (work) => { try { await work(); } catch (e) { place(h("p.error", { role: "alert" }, e.message)); } };
async function refresh() { messages = await get(`${door}/conversations/${chat}/messages`); put(area); draw(); }

const STATUS = { BOOKED: ["Booked", ""], ARRIVED: ["At the hospital", "good"], COMPLETED: ["Completed", "good"], CANCELLED: ["Cancelled", "grey"], RESCHEDULED: ["Moved", "grey"], NO_SHOW: ["Missed", "warn"] };
const QUEUE = { WAITING: "waiting", CALLED: "please go in now", IN_CONSULTATION: "with the doctor", DONE: "finished", SKIPPED: "skipped, please speak to the front desk", CANCELLED: "cancelled" };
const visit = (a, ...more) => h("div.visit", {}, h("div", {}, h("b", {}, when(a.start_at)), h("p", {}, `${bare(a.doctor)} · ${a.type_label}`), h("p.small", {}, `Reference ${a.id}`), a.token && h("p", {}, h("b", {}, `Token ${a.token}`), `: ${QUEUE[a.token_status]}`)), h("span.tag", { class: STATUS[a.status][1] }, STATUS[a.status][0]), more);
function booked(a) { put(area, h("div.line.assistant", {}, h("span.from"), h("div.bubble.form", {}, visit(a), h("button.link", { type: "button", onclick: () => run(() => open("manage")) }, "See all my appointments")))); down(); }

function manage() {
  const list = me.appointments, ask = (a) => place(h("p", {}, "Cancel this appointment?"), visit(a), h("div.actions", {}, h("button.btn.quiet", { type: "button", onclick: manage }, "Keep it"),
    button("Yes, cancel it", async () => { await post(`${door}/appointments/${a.id}/cancel`, { conversation: chat }); await refresh(); me = await get(`${door}/home`); }, "danger")));
  place(h("p", {}, list.length ? "Your appointments" : "You have no appointments here."), list.slice(0, 5).map((a) => visit(a, a.can_change && h("div.row", {}, h("button.btn.small", { type: "button", onclick: () => run(() => choose({ kind: a.type, doctor: a.doctor_id, moving: a })) }, "Reschedule"), h("button.btn.small.danger", { type: "button", onclick: () => ask(a) }, "Cancel")))),
    h("button.link", { type: "button", onclick: () => run(() => choose({ kind: "followup" })) }, "Book a new appointment"));
}
function reports() {
  const list = me.reports, n = me.reports_not_released;
  place(h("p", {}, list.length ? "Reports your doctor has released" : "There is no released report for you."), list.map((r) => h("div.visit", {}, h("div", {}, h("b", {}, r.title), h("p", {}, `${r.category} · ${day(r.report_date)} · ${bare(r.doctor)}`)), button("Open", () => download(`${door}/reports/${r.id}/file`, `${r.id}.pdf`), "small"))),
    n > 0 && h("p.small", {}, `${n === 1 ? "One report is" : `${n} reports are`} not released yet. Your doctor decides when it can be shown.`), h("p.small", {}, "Your doctor can explain what a report means."));
}
async function availability() {
  site.doctors = await get(`${base}/doctors`);
  place(h("p", {}, "Free times in the next 14 days"), site.doctors.map((d) => h("div.visit", {}, h("div", {}, h("b", {}, d.name), h("p", {}, d.title), h("ul.hours", {}, hours(d)), h("p.small", {}, nextFree(d) ? `Next free day: ${weekday(nextFree(d).day)}, ${day(nextFree(d).day)} (${nextFree(d).free} times)` : "No free times")),
    h("button.btn.small", { type: "button", disabled: !nextFree(d), onclick: () => step("book", { doctor: d.id }) }, "Book"))));
}
function faqs() {
  place(h("p", {}, "Choose a question, or type your own."), h("div.stack", {}, site.faqs.map((f) => h("button.choice.plain", { type: "button", onclick: () => typed(f.question) }, f.question))));
}

// ---------------------------------------------------------------- live
async function health() {
  try { online = (await fetch("/healthz", { cache: "no-store" })).ok; } catch { online = false; }
  put(status, h("i.dot", { class: online ? "on" : "" }), online ? "Online" : "Offline"); send.disabled = input.disabled = !online;
}
async function poll() {                                             // a reply from the hospital's staff arrives by itself
  if (!me || panel.hidden || document.hidden || Date.now() - lastTouch > 600000) return;
  try { const now = await get(`${door}/conversations/${chat}/messages`); if (now.length !== messages.length) { messages = now; draw(); } } catch { /* shown by the next action */ }
}
for (const e of ["pointerdown", "keydown"]) document.addEventListener(e, () => { lastTouch = Date.now(); }, { passive: true });

(async function start() {
  const app = document.getElementById("app");
  try { site = await get(`${base}/site`); ahead = Date.parse(site.now) - Date.now(); if (Math.abs(ahead) < 60000) ahead = 0; } catch (e) { return put(app, failure(e, () => location.reload())); }
  document.title = `${site.brand.name} (demonstration)`; theme(site.theme);
  await restore(); buildPanel(); page(); draw(); await health();
  const kept = sessionStorage.getItem(`${session.key}.open`);
  show(kept ? kept === "1" : matchMedia("(min-width: 1100px)").matches);
  setInterval(health, 20000); setInterval(poll, 4000);
})();
