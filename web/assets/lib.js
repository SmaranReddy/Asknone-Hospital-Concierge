// Shared by both pages: elements, icons, dates, the API client, dialogs. Text always goes in as text nodes, never as markup.

export function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = `${el.className} ${v}`.trim();
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, kids);
  if (props && props.value !== undefined && name === "select") el.value = props.value;
  return el;
}

export function add(el, kids) {
  for (const kid of [kids].flat(9)) if (kid !== null && kid !== undefined && kid !== false && kid !== "") el.append(kid);
  return el;
}

export function put(el, ...kids) { el.replaceChildren(); return add(el, kids); }

// 24 px line icons, drawn for this project
const ICONS = {
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20.5a7.5 7.5 0 0 1 15 0", users: "M9 11.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14.3a6.5 6.5 0 0 1 3.5 5.7",
  calendar: "M4 6.5a1.5 1.5 0 0 1 1.5-1.5h13A1.5 1.5 0 0 1 20 6.5v12a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5zM4 9.5h16M8 3v4M16 3v4M8 13h.01M12 13h.01M16 13h.01M8 16.5h.01M12 16.5h.01",
  reschedule: "M20 10V6.5A1.5 1.5 0 0 0 18.5 5h-13A1.5 1.5 0 0 0 4 6.500v12A1.5 1.5 0 0 0 5.5 20H11M4 9.500h16M8 3v4M16 3v4M14 20l.6-2.6 5-5 2 2-5 5z",
  file: "M6 3.500h8l4.5 4.500v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-15.500a1 1 0 0 1 1-1zM14 3.500V8h4.500M8.5 13h7M8.5 16.500h5", heart: "M12 20s-8-4.8-8-10.500A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 8 2.500C20 15.2 12 20 12 20z",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9.500a2.5 2.5 0 1 1 3.6 2.200c-.700.4-1.1.900-1.1 1.800M12 17h.01", bell: "M6 16.500V11a6 6 0 1 1 12 0v5.500l1.5 1.500h-15zM10 20.500a2 2 0 0 0 4 0",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5 20.5 20.5", register: "M10 11.500a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM3 20.500a7 7 0 0 1 11-5.700M18 14.500v6M15 17.500h6", bill: "M6 3.500h12v17l-2.5-1.500L13 20.5 10.5 19 8 20.5 6 19zM9 8h6M9 11.500h6M9 15h3",
  chart: "M4 20.500h16M6 17v-5M10.5 17V8M15 17v-7M19 17V4.5", gear: "M12 15.200a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.400zM12 3v2.500M12 18.500V21M3 12h2.500M18.5 12H21M5.6 5.600l1.8 1.800M16.6 16.600l1.8 1.800M18.4 5.600l-1.8 1.800M7.4 16.600l-1.8 1.8",
  dots: "M12 5.500h.01M12 12h.01M12 18.500h.01", copy: "M8.5 8.500h11v11h-11zM5 15.500H4.500v-11h11V5", phone: "M6.5 3.5 9.5 4l1 4-2 1.500a12 12 0 0 0 6 6l1.5-2 4 1 .5 3a2 2 0 0 1-2 2.500A15.5 15.5 0 0 1 4 5.500a2 2 0 0 1 2.5-2z",
  pin: "M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11zM12 12.300a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.600z", info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.500M12 7.500h.01", alert: "M12 4 2.8 19.500h18.400zM12 10v4.500M12 17h.01",
  pill: "M5 13 13 5a4.2 4.2 0 0 1 6 6l-8 8a4.2 4.2 0 0 1-6-6zM9 9l6 6", flask: "M9.5 3.500h5M10.5 3.500v6L5 18.500a1.5 1.5 0 0 0 1.3 2.200h11.400A1.5 1.5 0 0 0 19 18.500l-5.5-9v-6M8 14.500h8", scope: "M6 3.500v5a4 4 0 0 0 8 0v-5M10 12.500V16a4.5 4.5 0 0 0 9 0v-2.500M19 13.500a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  clip: "M20.500 11.500 12 20a5.500 5.500 0 0 1-7.800-7.800l8.700-8.700a3.700 3.700 0 0 1 5.200 5.200l-8.600 8.600a1.800 1.800 0 0 1-2.600-2.600l7.900-7.900", mic: "M12 3.500a2.800 2.800 0 0 0-2.800 2.800v5a2.800 2.800 0 0 0 5.600 0v-5A2.800 2.800 0 0 0 12 3.500zM6 11a6 6 0 0 0 12 0M12 17v3.500M9 20.500h6",
  clipboard: "M8.5 5H6a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-2.500M8.5 3.500h7v3h-7zM8.5 11h7M8.5 14.500h7M8.5 18h4", right: "M5 12h14M13 6l6 6-6 6", down: "M6 9l6 6 6-6", close: "M6 6l12 12M18 6 6 18", minus: "M5 12h14", send: "M4 4.5 21 12 4 19.500l2.5-7.500zM6.5 12H21",
  menu: "M4 6.500h16M4 12h16M4 17.500h16", check: "M5 12.5 10 17.5 19.5 7", ticks: "M2 13l4 4 9-10M11 16l1.5 1.500L22 7", chat: "M4 5h16v11.500H11L6.5 20v-3.500H4zM8 9.500h8M8 12.500h5", lock: "M6 11h12v9.500H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3", download: "M12 4v11M7.5 11 12 15.5 16.5 11M5 20h14",
  shield: "M12 3.5 5 6v5.500c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6zM12 8.500v6M9 11.500h6", hospital: "M4.5 20.500v-14h15v14M2.5 20.500h19M12 9v5M9.5 11.500h5M9.5 20.500v-3h5v3", logout: "M10 4H5v16h5M14 8l4 4-4 4M18 12H9", female: "M12 13.500a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 13.500v7M9 17.500h6", male: "M10 19.500a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11zM14 10l5.5-5.500M15 4.500h4.500V9",
  ear: "M7 9.500a5.5 5.5 0 0 1 11 0c0 4-4 4.5-4 8a3 3 0 0 1-5.5 1.500M9.8 10a2.7 2.7 0 0 1 5.4 0c0 1.8-1.7 2.1-2.2 3.400M10 13.500a2 2 0 0 1 1.5 2", nose: "M12.5 3.500c-.5 4-1.5 6.5-4 10-1.3 1.8-.8 4 1.5 4.3.5 1.7 2.7 2.2 4 .700M14 18.500c1.5 1 4 .5 4-1.7", throat: "M6 20.500v-4c-2-1.5-2.5-3.5-2.5-5.500a7.5 7.5 0 0 1 15-1l1.5 4h-2v2a2 2 0 0 1-2 2h-2v2.500M11 8.500v4.500l-1.5 2v5.5",
  general: "M12 5v14M5 12h14", spark: "M4 20.500h16M7 17v-4M12 17V9.500M17 17v-6M17.500 2.500l1 2.500 2.500 1-2.500 1-1 2.500-1-2.500-2.500-1 2.500-1z", table: "M4 5h16v14H4zM4 10h16M4 14.500h16M10 10v9", save: "M6 4h12v16.500l-6-4.200-6 4.200z", trash: "M5 7h14M10 7V4.500h4V7M7 7l1 13h8l1-13M10.500 11v5.500M13.500 11v5.500", edit: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3", again: "M19 8.500A7.500 7.500 0 1 0 19.500 13M19.500 4v5h-5",
};

export function icon(name, size = 22) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": name === "dots" ? 2.6 : 1.7, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, v);
  path.setAttribute("d", ICONS[name] || ICONS.info);
  svg.append(path);
  return svg;
}

export function mark(size = 40, white = false) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 48 48"); svg.setAttribute("width", size); svg.setAttribute("height", size); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", white ? "mark white" : "mark");
  for (const [cls, d] of [["m1", "M18 4h12v14h14v12H30v14H18V30H4V18h14z"], ["m2", "M30 18h14v12H30v14H24V24z"], ["m3", "M26 13l-8 13h6l-2 10 9-14h-6z"]]) {
    const p = document.createElementNS(ns, "path"); p.setAttribute("d", d); p.setAttribute("class", cls); svg.append(p);
  }
  return svg;
}

// "North ENT Hospitals", known as "North ENT" -> two lines
export function logo(brand, white, extra) {
  const rest = brand.name.startsWith(brand.short_name) ? brand.name.slice(brand.short_name.length).trim() : "";
  return h("span.logo", {}, mark(44, white), h("span.logo-text", {}, h("b", {}, brand.short_name), rest && h("span", {}, rest), extra && h("small", {}, extra)));
}

export function theme(t) {
  for (const [k, v] of Object.entries(t || {})) if (/^#[0-9a-f]{6}$/i.test(v)) document.documentElement.style.setProperty(`--${k}`, v);
}

// ------------------------------------------------------------ words
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const day = (iso) => iso ? `${iso.slice(8, 10)} ${MONTHS[+iso.slice(5, 7) - 1]} ${iso.slice(0, 4)}` : "Not recorded";
export const month = (iso) => iso ? `${MONTHS[+iso.slice(5, 7) - 1]} ${iso.slice(0, 4)}` : "";
export const weekday = (iso) => DAYS[new Date(`${iso.slice(0, 10)}T12:00:00Z`).getUTCDay()];
export const clock = (hhmm) => { const H = +hhmm.slice(0, 2); return `${H % 12 || 12}:${hhmm.slice(3, 5)} ${H < 12 ? "AM" : "PM"}`; };
export const time = (iso) => clock(iso.slice(11, 16));                      // the hospital's local time, as stored
export const when = (iso) => `${weekday(iso)}, ${day(iso)}, ${time(iso)}`;
export const inIndia = (utc) => { const d = new Date(new Date(utc).getTime() + 330 * 60000).toISOString(); return { date: d.slice(0, 10), time: clock(d.slice(11, 16)), iso: d }; };
export const plus = (iso, n) => new Date(Date.parse(`${iso}T12:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
export const words = (s) => { const t = String(s || "").toLowerCase().replaceAll("_", " "); return t.charAt(0).toUpperCase() + t.slice(1); };
export const rupees = (n) => `₹${Number(n).toLocaleString("en-IN")}`;
export const bare = (name) => String(name || "").replace(/ \(demo\)/g, "");
export const initials = (name) => bare(name).replace(/^(Dr|Mrs|Mr|Ms|Miss|Master|Baby)\.? /, "").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();

// ------------------------------------------------------------ the API
export class ApiError extends Error { constructor(status, text) { super(text); this.status = status; } }
export const session = { key: "", get token() { return sessionStorage.getItem(this.key); }, set token(v) { if (v) sessionStorage.setItem(this.key, v); else sessionStorage.removeItem(this.key); }, cookie: false };   // cookie: the token is in a cookie no script can read, and what is kept here only says which one is this tab's
let ended = () => {};
export const onSessionEnd = (f) => { ended = f; };

export async function api(method, path, body, raw) {
  const headers = {}, sent = session.token;
  if (sent) headers[session.cookie ? "X-AskNone-Session" : "Authorization"] = session.cookie ? sent : `Bearer ${sent}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let r;
  try { r = await fetch(`/api/v1${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store" }); }
  catch { throw new ApiError(0, "The service cannot be reached. Please check the connection and try again."); }
  if (r.ok) return raw ? r : r.json();
  let detail = "";
  try { const d = (await r.json()).detail; detail = Array.isArray(d) ? d.map((x) => `${words(x.loc[x.loc.length - 1])}: ${x.msg}`).join(". ") : d; } catch { /* not JSON */ }
  if (r.status === 401 && sent && session.token === sent) ended();
  throw new ApiError(r.status, detail ? sentence(detail) : r.status >= 500 ? "Something went wrong on the server. Nothing was changed." : "That did not work.");
}
const sentence = (s) => { const t = s.charAt(0).toUpperCase() + s.slice(1); return /[.!?]$/.test(t) ? t : `${t}.`; };
export const get = (p) => api("GET", p), post = (p, b) => api("POST", p, b === undefined ? {} : b);

export async function download(path, name) {
  const url = URL.createObjectURL(await (await api("GET", path, undefined, true)).blob()), a = h("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

// ------------------------------------------------------------ feedback
export function toast(text, kind = "ok") {
  let box = document.querySelector(".toasts");
  if (!box) document.body.append(box = h("div.toasts", { role: "status", "aria-live": "polite" }));
  const t = h("div.toast", { class: kind }, icon(kind === "ok" ? "check" : "alert", 20), h("span", {}, text), h("button.icon", { "aria-label": "Dismiss", onclick: () => t.remove() }, icon("close", 16)));
  box.append(t);
  setTimeout(() => t.remove(), kind === "ok" ? 6000 : 12000);
}

// Runs an action once: the button is off while it runs, and a failure is always shown.
export async function busy(button, work, failed = (e) => toast(e.message, "bad")) {
  if (button.disabled) return;
  button.disabled = true; button.setAttribute("aria-busy", "true");
  try { return await work(); } catch (e) { failed(e); if (e instanceof TypeError || e instanceof ReferenceError) console.error(e); } finally { button.disabled = false; button.removeAttribute("aria-busy"); }
}

export function dialog(title, body, wide) {
  const d = h("dialog.dialog", { class: wide ? "wide" : "", "aria-label": title }, h("header", {}, h("h2", {}, title), h("button.icon", { type: "button", "aria-label": "Close", onclick: () => d.close() }, icon("close"))), h("div.dialog-body", {}, body));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal();
  return d;
}

export const loading = (text = "Loading…") => h("div.state", { role: "status" }, h("span.spin"), text);
export const empty = (text, name = "info", ...more) => h("div.state", {}, icon(name, 28), h("p", {}, text), more);
export const failure = (e, again) => h("div.state.bad", { role: "alert" }, icon("alert", 28), h("p", {}, e.message), again && h("button.btn", { onclick: again }, "Try again"));

let ids = 0;
export function field(label, control, hint) { const id = control.id || (control.id = `f${++ids}`); return h("div.field", {}, h("label", { for: id }, label), control, hint && h("small", {}, hint)); }
export const options = (list, chosen) => list.map(([v, t]) => h("option", { value: v, selected: v === chosen }, t));
export const notice = (text) => h("div.notice", { role: "note" }, text);
