// Charts without a library. Every chart is one unit on one axis; a colour belongs to a metric and never to a rank. Text is added as text nodes only.
import { h, put } from "./lib.js";

const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  el.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}
export const swatch = (i) => h("i.swatch", { class: `s${i + 1}`, "aria-hidden": "true" });
export const legend = (series) => series.length > 1 && h("ul.legend", {}, series.map((m) => h("li", {}, swatch(m.slot), m.name)));

// ------------------------------------------------------------ one tooltip for the page; it only repeats what the table and the labels say
let tip;
function show(x, y, head, rows) {
  if (!tip?.isConnected) document.body.append(tip = h("div.tip", { "aria-hidden": "true" }));
  put(tip, h("b", {}, head), rows.map((r) => h("span", {}, r.slot !== undefined && swatch(r.slot), r.name && h("em", {}, r.name), h("strong", {}, r.text))));
  tip.hidden = false;
  const box = tip.getBoundingClientRect(), left = x + 14 + box.width > innerWidth - 8 ? x - 14 - box.width : x + 14;
  tip.style.left = `${Math.max(8, left)}px`; tip.style.top = `${Math.max(8, Math.min(y - box.height / 2, innerHeight - box.height - 8))}px`;
}
export const hide = () => { if (tip) tip.hidden = true; };
addEventListener("scroll", hide, { passive: true, capture: true }); addEventListener("hashchange", hide);

// ------------------------------------------------------------ axis
function nice(max, unit) {
  if (unit === "percent") return [0, 25, 50, 75, 100];
  if (unit === "minutes" && max > 90) {                                                     // whole hours read better than 200 minutes
    const hours = max / 60, step = [1, 2, 3, 4, 6, 12, 24, 48, 72, 120, 240, 480].find((x) => hours / x <= 5) || Math.ceil(hours / 5 / 240) * 240;
    return Array.from({ length: Math.ceil(hours / step) + 1 }, (_, i) => i * step * 60);
  }
  if (!max) return [0, 1];
  const raw = max / 4, power = 10 ** Math.floor(Math.log10(raw)), step = Math.max([1, 2, 2.5, 5, 10].map((x) => x * power).find((x) => x >= raw), unit === "count" ? 1 : 0), whole = unit === "count" ? Math.ceil(step) : step;
  return Array.from({ length: Math.ceil(max / whole) + 1 }, (_, i) => i * whole);
}
function short(v, unit) {
  if (unit === "percent") return `${v}%`;
  if (unit === "minutes") return v === 0 ? "0" : v % 60 || v < 60 ? `${v} min` : v >= 2880 && v % 1440 === 0 ? `${v / 1440} d` : `${v / 60} h`;
  const n = unit === "inr" && v >= 1e7 ? `${+(v / 1e7).toFixed(1)} Cr` : unit === "inr" && v >= 1e5 ? `${+(v / 1e5).toFixed(1)} L` : v.toLocaleString("en-IN");
  return unit === "inr" ? `₹${n}` : n;
}

// ------------------------------------------------------------ over time: lines or columns
export function overTime(series, { unit, columns, pick, label }) {
  const box = h("div.plot"), groups = series[0].groups, n = groups.length;
  let width = 0, at = -1;
  const draw = () => {
    const W = width, H = 236, top = 14, bottom = 28, values = series.flatMap((m) => m.groups.map((g) => g.value)).filter((v) => v !== null), ticks = nice(Math.max(0, ...values), unit), max = ticks[ticks.length - 1];
    const left = 14 + 7 * Math.max(...ticks.map((t) => short(t, unit).length)), right = 14, slot = (W - left - right) / n, x = (i) => left + slot * (i + 0.5), y = (v) => top + (H - top - bottom) * (1 - v / max);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "group", tabindex: "0", "aria-label": `${label}. ${n} points. Use the arrow keys to read them; the table shows all values.`, class: "chart" });
    for (const t of ticks) svg.append(s("line", { x1: left, x2: W - right, y1: y(t), y2: y(t), class: t ? "grid" : "base" }), s("text", { x: left - 8, y: y(t) + 4, "text-anchor": "end", class: "tick" }, short(t, unit)));
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((W - left) / 74))));
    groups.forEach((g, i) => { if (i % every === 0) svg.append(s("text", { x: x(i), y: H - 8, "text-anchor": "middle", class: "tick" }, `${g.tick || g.label}${g.part ? "*" : ""}`)); });
    const cross = s("line", { y1: top, y2: H - bottom, class: "cross", visibility: "hidden" });
    svg.append(cross);
    if (columns) {
      const wide = Math.min(24, (slot * 0.72 - 2 * (series.length - 1)) / series.length), all = wide * series.length + 2 * (series.length - 1);
      series.forEach((m, k) => m.groups.forEach((g, i) => {
        if (!g.value) return;
        const X = x(i) - all / 2 + k * (wide + 2), Y = y(g.value), r = Math.min(4, wide / 2, H - bottom - Y), low = H - bottom;
        svg.append(s("path", { d: `M${X} ${low}V${Y + r}q0 ${-r} ${r} ${-r}h${wide - 2 * r}q${r} 0 ${r} ${r}V${low}z`, class: `fill s${m.slot + 1}` }));
      }));
    } else for (const m of series) {
      const parts = []; let part = [];
      m.groups.forEach((g, i) => { if (g.value === null) { if (part.length) parts.push(part); part = []; } else part.push([x(i), y(g.value)]); });
      if (part.length) parts.push(part);
      for (const p of parts) {
        const d = `M${p.map((q) => q.map((v) => v.toFixed(1)).join(" ")).join("L")}`;
        if (series.length === 1 && p.length > 1) svg.append(s("path", { d: `${d}V${H - bottom}H${p[0][0]}z`, class: `wash s${m.slot + 1}` }));
        svg.append(s("path", { d, class: `line s${m.slot + 1}` }));
        if (p.length === 1 || n <= 14) for (const [cx, cy] of p) svg.append(s("circle", { cx, cy, r: 4, class: `dot s${m.slot + 1}` }));
      }
    }
    const read = (i, px, py) => {
      at = i; const r = svg.getBoundingClientRect();
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      show(px ?? r.left + x(i) * r.width / W, py ?? r.top + H / 2, groups[i].label, series.map((m) => ({ slot: series.length > 1 ? m.slot : undefined, name: series.length > 1 ? m.name : "", text: `${m.groups[i].text}${m.unit === "count" || m.unit === "inr" ? "" : ` (${m.groups[i].n})`}` })));
      live.textContent = `${groups[i].label}: ${series.map((m) => `${m.name} ${m.groups[i].text}`).join(", ")}`;
    };
    const leave = () => { cross.setAttribute("visibility", "hidden"); hide(); }, where = (e) => { const r = svg.getBoundingClientRect(); return Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) * W / r.width - left) / slot))); };
    svg.addEventListener("pointermove", (e) => read(where(e), e.clientX, e.clientY)); svg.addEventListener("pointerleave", leave); svg.addEventListener("blur", leave);
    if (pick) { svg.classList.add("picks"); svg.addEventListener("click", (e) => { hide(); pick(series.map((m) => [m, m.groups[where(e)]])); }); }
    svg.addEventListener("keydown", (e) => {
      const next = { ArrowRight: Math.min(n - 1, at + 1), ArrowLeft: Math.max(0, at < 0 ? n - 1 : at - 1), Home: 0, End: n - 1 }[e.key];
      if (next !== undefined) { e.preventDefault(); read(next); } else if (e.key === "Escape") leave(); else if (e.key === "Enter" && pick && at >= 0) pick(series.map((m) => [m, m.groups[at]]));
    });
    put(box, svg, live);
  };
  const live = h("span.sr", { "aria-live": "polite" });
  const cut = groups.filter((g) => g.part);
  new ResizeObserver(([e]) => { const w = Math.floor(e.contentRect.width); if (w > 40 && Math.abs(w - width) > 1) { width = w; draw(); } }).observe(box);
  return h("div", {}, box, cut.length > 0 && h("p.muted.small-note", {}, `* Not whole: ${cut.map((g) => g.label).join(", ")}. A lower figure there is not a drop.`));
}

// ------------------------------------------------------------ by group: horizontal bars, so that long names stay readable
const MOST = 12;
export function bars(series, { unit, pick }) {
  const rows = series[0].groups, max = unit === "percent" ? 100 : Math.max(1, ...series.flatMap((m) => m.groups.map((g) => g.value || 0))), list = h("ul.bars", { class: series.some((m) => m.groups.some((g) => g.previous)) ? "with-before" : "" }), one = series.length === 1;
  const line = (i) => h("li", {}, h("span.bar-name", { title: rows[i].label }, rows[i].label), h("div.bar-set", {}, series.map((m) => {
    const g = m.groups.find((x) => x.key === rows[i].key) || { value: null, text: "No data", n: 0 }, open = pick && m.record && g.n > 0;
    const fill = h("i.bar-fill", { class: `s${m.slot + 1}`, "aria-hidden": "true" }); fill.style.setProperty("--share", g.value ? Math.max(0.006, g.value / max) : 0);
    const say = `${rows[i].label}, ${m.name}: ${g.text}${unit === "percent" && g.n ? ` (${g.numerator} of ${g.denominator})` : unit === "minutes" && g.n ? ` (${g.n})` : ""}${g.previous ? `, before: ${g.previous.text}` : ""}`;
    const row = h(open ? "button.bar-row" : "div.bar-row", { type: open && "button", "aria-label": open ? `${say}. Show the records` : say, role: open ? null : "img", onclick: open ? () => pick(m, g) : null }, fill, h("span.bar-value", { class: g.value === null ? "none" : "" }, g.text, (unit === "percent" || unit === "minutes") && g.n > 0 && g.n < 5 && h("small", {}, " few cases"), g.previous && h("small", {}, ` before: ${g.previous.text}`)));
    row.addEventListener("pointermove", (e) => show(e.clientX, e.clientY, rows[i].label, [{ slot: one ? undefined : m.slot, name: one ? "" : m.name, text: say.split(": ").pop() }])); row.addEventListener("pointerleave", hide);
    return row;
  })));
  const fill = (n) => put(list, rows.slice(0, n).map((_, i) => line(i)));
  fill(MOST);
  const more = rows.length > MOST && h("button.link", { type: "button", onclick: () => { fill(rows.length); more.remove(); } }, `Show all ${rows.length}`);
  return h("div", {}, list, more);
}

// ------------------------------------------------------------ parts of a whole: at most six, checked by the server
export function donut(m, { pick }) {
  const parts = m.groups.filter((g) => g.value > 0), total = parts.reduce((a, g) => a + g.value, 0), R = 78, r = 50, C = 90, svg = s("svg", { viewBox: "0 0 180 180", width: 180, height: 180, role: "img", "aria-label": `${m.name}: ${parts.map((g) => `${g.label} ${g.text}`).join(", ")}`, class: "chart" });
  const slotOf = (g) => m.groups.indexOf(g), share = (g) => `${Math.round(100 * g.value / total)}%`, point = (a, q) => `${(C + q * Math.sin(a)).toFixed(2)} ${(C - q * Math.cos(a)).toFixed(2)}`;
  let from = 0;
  for (const g of parts) {
    const to = from + 2 * Math.PI * g.value / total, big = to - from > Math.PI ? 1 : 0, end = Math.min(to, from + 2 * Math.PI - 0.0001);
    svg.append(s("path", { d: `M${point(from, R)}A${R} ${R} 0 ${big} 1 ${point(end, R)}L${point(end, r)}A${r} ${r} 0 ${big} 0 ${point(from, r)}z`, class: `slice s${slotOf(g) + 1}`,
      onpointermove: (e) => show(e.clientX, e.clientY, g.label, [{ text: `${g.text} (${share(g)})` }]), onpointerleave: hide, onclick: pick && m.record ? () => pick(m, g) : undefined }));
    from = to;
  }
  svg.append(s("text", { x: C, y: C + 7, "text-anchor": "middle", class: "middle" }, m.total.text));
  return h("div.donut", {}, svg, h("ul", {}, m.groups.map((g, i) => h("li", {}, swatch(i), h("span", {}, g.label), pick && m.record && g.n ? h("button.link", { type: "button", "aria-label": `${g.label}: ${g.text}. Show the records`, onclick: () => pick(m, g) }, g.text) : h("b", {}, g.text), h("small", {}, total && g.value ? share(g) : "")))));
}
