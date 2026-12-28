// Draws the scripted front-page chat (ADR-027). Python (ui/site_script.py) decides every word; this file only shows it and sends back what is tapped or typed.
// Every text is set as text, never as markup: only the icons below are HTML.
const P = {
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 2.8v4M16 2.8v4M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01"/>',
  edit: '<path d="M20.500 9V7.500A2.500 2.500 0 0 0 18 5H6a2.500 2.500 0 0 0-2.500 2.500V18A2.500 2.500 0 0 0 6 20.500h5M3.500 10H15M8 2.800v4M16 2.800v4M14.500 20.500l.6-2.700 5-5 2.100 2.100-5 5z"/>',
  report: '<path d="M14 2.800H7A2.200 2.200 0 0 0 4.800 5v14A2.200 2.200 0 0 0 7 21.200h10a2.200 2.200 0 0 0 2.200-2.200V8zM14 2.800V8h5.200M8.500 13h7M8.500 17h5"/>',
  heart: '<path d="M12 20.500S3.200 15.600 3.200 9.300A4.700 4.700 0 0 1 12 7a4.700 4.700 0 0 1 8.800 2.300c0 6.300-8.800 11.200-8.800 11.200z"/>',
  people: '<circle cx="9" cy="8" r="3.600"/><path d="M2.500 20a6.500 6.500 0 0 1 13 0M16 4.800a3.500 3.500 0 0 1 0 6.500M18 14.300A6.300 6.300 0 0 1 21.500 20"/>',
  help: '<circle cx="12" cy="12" r="9.200"/><path d="M9.300 9.300a2.800 2.800 0 1 1 4 2.700c-.9.500-1.300 1-1.300 2M12 17h.01"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4.500 20.500a7.500 7.500 0 0 1 15 0"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.300 2"/>',
  pin: '<path d="M12 21.500s7-6.200 7-11.500a7 7 0 0 0-14 0c0 5.300 7 11.500 7 11.500z"/><circle cx="12" cy="10" r="2.500"/>', pill: '<rect x="2.500" y="8" width="19" height="8" rx="4" transform="rotate(-45 12 12)"/><path d="M9.200 9.200l5.600 5.600"/>',
  rupee: '<path d="M7 4h10M7 8.500h10M7 4h3a4.500 4.500 0 0 1 0 9H7l7.500 7"/>', shield: '<path d="M12 2.800l7.500 2.700v6c0 4.600-3.200 8-7.500 9.700-4.300-1.700-7.500-5.100-7.500-9.700v-6zM8.800 12l2.300 2.300 4.200-4.500"/>',
  card: '<rect x="2.800" y="5" width="18.400" height="14" rx="2.500"/><path d="M2.800 10h18.400M6.500 15h4"/>', bed: '<path d="M3 18.500V6M3 15.500h18v3M21 15.500v-2a3.500 3.500 0 0 0-3.500-3.500H11v5.500"/><circle cx="7" cy="11.500" r="1.800"/>',
  check: '<path d="M5 12.500l4.500 4.500L19 7.500"/>', ticks: '<path d="M2 12.800l4.200 4.200L15 8M11 16l1 1 9.500-9.500"/>', right: '<path d="M9 5l7 7-7 7"/>', bell: '<path d="M6 10a6 6 0 0 1 12 0c0 6 2.500 7 2.500 7h-17S6 16 6 10M10 20.500a2.200 2.200 0 0 0 4 0"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M5.300 18.700l1.400-1.400M17.300 6.700l1.400-1.400"/>', moon: '<path d="M20 14.500A8.500 8.500 0 1 1 9.500 4a7 7 0 0 0 10.500 10.500z"/>',
  star: '<path d="M12 3l2.800 5.800 6.200.9-4.500 4.400 1.100 6.300L12 17.400l-5.600 3 1.100-6.300L3 9.700l6.200-.9z"/>', alert: '<path d="M12 3L2.200 20h19.600zM12 9.500v5M12 17.300h.01"/>', minus: '<path d="M5 12h14"/>', close: '<path d="M6 6l12 12M18 6L6 18"/>',
  clip: '<path d="M20.500 11.500l-8.300 8.300a5.300 5.300 0 0 1-7.500-7.500l8.600-8.600a3.500 3.500 0 0 1 5 5l-8.600 8.600a1.800 1.800 0 0 1-2.500-2.500l7.700-7.700"/>', mic: '<rect x="9" y="2.800" width="6" height="11.500" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3.200"/>', send: '<path d="M3.500 11.500L21 3.500l-6 17.500-3.500-7.500zM11.500 13.500L21 3.500"/>',
  scan: '<ellipse cx="12" cy="12" rx="9" ry="10"/><path d="M12 4v16"/><ellipse cx="8.3" cy="8" rx="2" ry="1.6"/><ellipse cx="15.7" cy="8" rx="2" ry="1.6"/><path d="M10.500 11c-1.500 1.500-1.500 4-3.800 4.500S5.500 12 7 11.500zM13.500 11c1.500 1.500 1.500 4 3.800 4.500S18.500 12 17 11.500z"/>',
  ear: '<path d="M6.500 9.500a5.500 5.500 0 1 1 11 0c0 4.500-3.800 4.700-3.800 8.300a3 3 0 0 1-5.700 1.300M9.500 9.700a2.600 2.600 0 1 1 4.500 1.800c-1 .8-1.700 1.300-1.700 2.700"/>', nose: '<path d="M13 3c0 5-5.500 8-5.500 12.500 0 2 1.500 3 3 2.500M10.500 18c1 2.500 5 2.500 5.500-.5"/>',
  stomach: '<path d="M9 3v4c0 2-1 3-2.500 4.200C4.700 12.700 4 14.300 4 16v5h3v-3.500c1 1.700 2.800 2.500 5 2.500 5 0 8-3.500 8-8.200C20 8.200 18.200 6 15.800 6 14 6 13 7 13 7V3"/>',
  throat: '<path d="M7 3v5c0 3-2.500 4-2.500 7v6M17 3v5c0 3 2.500 4 2.500 7v6M10 9.500h4M10 13h4M10 16.500h4"/>', hearing: '<path d="M3 10v4M7 7v10M11 3.500v17M15 7v10M19 10v4"/>',
};
const DOCS = ['Insurance card', 'Aarogyasri card', 'Photo ID', 'Old report'];
const MARK = '/app/static/site/asknone-mark.png';

const el = (tag, cls = '', ...kids) => { const n = document.createElement(tag); if (cls) n.className = cls; n.append(...kids.filter((k) => k != null)); return n; };
const icon = (name) => { const s = el('span'); s.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${P[name] || P.report}</svg>`; return s.firstChild; };
const rich = (text) => text.split('\n').flatMap((line, i) => [i ? el('br') : null, ...line.split('**').map((x, n) => (n % 2 ? el('b', '', x) : x))]).filter((x) => x != null && x !== '');
const btn = (cls, act, ...kids) => { const b = el('button', cls, ...kids); b.type = 'button'; b.onclick = act; return b; };
const labelled = (b, text) => { b.setAttribute('aria-label', text); return b; };
const mark = () => { const i = el('img'); i.src = MARK; i.alt = ''; return i; };
const initials = (name) => name.replace('Dr. ', '').split(/[ ,]+/).slice(0, 2).map((w) => w[0]).join('');

export default function (component) {
  const root = component.parentElement;
  const ui = (root._asknone ||= build(root));
  ui.post = (value) => component.setTriggerValue('say', value);
  ui.update(component.data);
}

function build(root) {
  const ui = { data: null, shown: 0, queue: [], timer: null, sent: 0 };
  const log = el('div', 'log'), input = el('input'), field = el('div', 'field'), tray = el('div', 'tray'), form = el('form');
  log.setAttribute('role', 'log'); log.setAttribute('aria-live', 'polite'); log.setAttribute('aria-label', 'Conversation'); log.tabIndex = 0;
  const panel = el('section', 'panel'), launch = labelled(btn('launch', () => open(true), mark()), 'Chat with AskNone');
  panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Chat with AskNone'); panel.hidden = true; tray.hidden = true;
  input.placeholder = 'Type your message...'; input.setAttribute('aria-label', 'Type your message'); input.maxLength = 1000; input.autocomplete = 'off'; input.enterKeyHint = 'send';
  panel.append(
    el('header', '', el('div', 'mark', el('i', '', mark())), el('div', '', el('b', '', 'MAA ENT Hospitals'), el('span', '', 'AskNone Virtual Assistant', el('em', '', 'Online'))),
      el('div', 'tools', labelled(btn('', () => open(false), icon('minus')), 'Minimise the chat'), labelled(btn('', () => { open(false); flush(); log.replaceChildren(); ui.post({ reset: true, n: ++ui.sent }); }, icon('close')), 'End the chat'))),
    log, tray, form);
  const mic = labelled(btn('', listen, icon('mic')), 'Speak your message');
  field.append(input, mic);
  const sendButton = labelled(el('button', 'send', icon('send')), 'Send');
  form.append(labelled(btn('', () => { tray.hidden = !tray.hidden; }, icon('clip')), 'Attach a document'), field, sendButton);
  form.onsubmit = (e) => { e.preventDefault(); say(input.value); };
  tray.append(el('p', '', 'Choose a document to share'), ...DOCS.map((d) => { const b = btn('up', () => say(`Here is my ${d[0] === 'A' ? d : d[0].toLowerCase() + d.slice(1)}`, [d]), icon(d === 'Old report' ? 'report' : 'card'), d); return b; }));
  root.append(launch, panel);

  function open(yes) {
    panel.hidden = !yes; launch.hidden = yes; tray.hidden = true;
    if (!yes) return launch.focus({ preventScroll: true });
    log.scrollTop = log.scrollHeight;
    if (matchMedia('(hover:hover)').matches) input.focus({ preventScroll: true });
  }
  function say(text, files = []) {
    text = text.trim();
    if (!text) return;
    flush();
    input.value = ''; tray.hidden = true;
    retire();
    // shown at once; Python's own copy of it is skipped when it arrives
    draw({ who: 'patient', body: text, at: new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }), files, chips: [] });
    ui.echo = true;
    typing(true);
    ui.post({ text, files, n: ++ui.sent });
  }
  function listen() {                                     // simulated: no microphone and no speech service, it "hears" the next line of the script
    if (field.classList.contains('hear')) return;
    field.classList.add('hear'); input.value = ''; input.placeholder = 'Listening...';
    setTimeout(() => { field.classList.remove('hear'); input.placeholder = 'Type your message...'; input.value = ui.data.hint; }, 1500);
  }
  function toast(text) { const t = el('div', 'toast', text); t.setAttribute('role', 'status'); panel.append(t); setTimeout(() => t.remove(), 2600); }
  const retire = () => log.querySelectorAll('.m:not(.old)').forEach((m) => m.classList.add('old'));
  const bottom = () => { log.scrollTop = log.scrollHeight; };
  function typing(on) {
    log.querySelector('.wait')?.remove();
    if (on) { log.append(el('div', 'm wait', el('div', 'av', mark()), el('div', 'typing b', el('i'), el('i'), el('i')))); bottom(); }
  }
  function flush() { clearTimeout(ui.timer); ui.timer = null; typing(false); ui.queue.splice(0).forEach(draw); }
  function play() {
    if (ui.timer || !ui.queue.length) return;
    const next = ui.queue[0], quick = next.who === 'system';
    if (!quick) typing(true);
    ui.timer = setTimeout(() => { ui.timer = null; typing(false); draw(ui.queue.shift()); play(); }, quick ? 500 : next.who === 'human' ? 1300 : 850);
  }
  function draw(m) {
    const row = el('div', `m ${m.who}`);
    if (m.who === 'system') { row.append(m.body); log.append(row); return bottom(); }
    const col = el('div', 'col'), bubble = el('div', 'b', ...rich(m.body)), kind = m.card?.k;
    if (m.who === 'assistant') row.append(el('div', 'av', mark()));
    if (m.who === 'human') { row.append(el('div', 'av', initials(m.name))); col.append(el('div', 'at', m.name)); }
    col.append(bubble);
    (m.files || []).forEach((f) => col.append(el('div', 'file', icon('card'), f)));
    if (kind === 'confirm') { bubble.classList.add('wide'); bubble.append(CARDS.confirm(m.card)); }
    const at = el('div', 'at', m.at);
    if (m.who === 'patient') at.append(icon('ticks'));
    if (kind && kind !== 'confirm') { if (kind === 'tiles') col.append(at); col.append(CARDS[kind](m.card)); }
    if (kind !== 'tiles') col.append(at);
    if (m.chips?.length) col.append(el('div', 'chips', ...m.chips.map((c) => btn('', () => say(c), c))));
    row.append(col); log.append(row);
    // a long answer starts at its first line; a short one sits at the bottom
    if (m.who !== 'patient' && row.offsetHeight > log.clientHeight - 30) log.scrollTop = row.offsetTop - log.offsetTop - 8; else bottom();
  }

  const head = (c, name = 'report') => (c.title ? el('h4', '', icon(name), c.title) : null);
  const person = (p, extra) => el('div', 'person', p.doctor ? el('i', 'dr', initials(p.name)) : el('i', '', icon('user')), el('div', '', el('b', '', p.name), el('small', '', p.sub)), extra);
  const rows = (list) => list.map(([i, label, value]) => el('div', 'row', icon(i), el('span', '', label), el('b', '', value)));
  const buttons = (list) => (list?.length ? el('div', 'btns', ...list.map(([label, line], i) => btn(`btn${i || list.length === 1 ? ' line' : ''}`, () => say(line), label))) : null);
  const split = (c) => { const fill = el('i'); fill.style.width = `${c.part}%`; return [el('div', 'total', c.total[0], el('b', '', c.total[1])), el('div', 'bar', fill), el('div', 'parts', el('div', '', c.a[0], el('b', '', c.a[1])), el('div', '', c.b[0], el('b', '', c.b[1])))]; };
  const CARDS = {
    tiles: (c) => el('div', 'tiles', ...c.items.map(([i, label, line]) => btn('live', () => say(line), icon(i), label))),
    confirm: (c) => el('div', '', el('div', 'card', person(c.person, btn('link', () => say(c.change), c.change))), Object.assign(btn('btn', () => say(c.button[1]), c.button[0]), { style: 'margin-top:10px' })),
    rows: (c) => el('div', 'card', head(c), ...rows(c.rows), buttons(c.buttons)),
    ticket: (c) => el('div', 'card ticket', head(c, 'check'), el('div', 'in', ...rows(c.rows)), el('div', 'ref', c.ref, c.buttons?.length ? btn('link', () => say(c.buttons[0][1]), c.buttons[0][0]) : null)),
    options: (c) => el('div', c.items.length > 3 ? 'opts2' : 'card', ...c.items.map(([i, label, sub, line]) => btn('opt', () => say(line), icon(i), el('div', '', el('b', '', label), sub ? el('small', '', sub) : null), icon('right')))),
    slots: (c) => {
      const times = el('div', 'times'), days = el('div', 'days');
      const show = (n) => { [...days.children].forEach((b, i) => b.setAttribute('aria-pressed', i === n)); times.replaceChildren(...c.days[n][2].map(([label, line]) => { const b = btn('slot', () => say(line), label); b.setAttribute('aria-pressed', line === c.picked); return b; })); };
      days.append(...c.days.map(([d, date], n) => btn('live', () => show(n), el('b', '', d), date)));
      show(Math.max(0, c.days.findIndex((d) => d[2].some((x) => x[1] === c.picked))));
      return el('div', 'card', person(c.doctor), days, times);
    },
    doctors: (c) => el('div', 'card', ...c.items.map(([name, what, next, line]) => person({ name, sub: `${what} · Next: ${next}`, doctor: true }, btn('link live', () => say(line), 'Book')))),
    meds: (c) => el('div', 'card', head(c, 'pill'), ...c.items.map(([name, how, on]) => el('div', 'med', el('i', '', icon('pill')), el('div', '', el('b', '', name), el('small', '', how),
      el('div', 'dose', ...[['sun', 'Morning'], ['clock', 'Noon'], ['moon', 'Night']].map(([i, label], n) => el('span', on[n] ? 'on' : '', icon(i), label)))),
      c.remind ? labelled(btn('bell', () => say(`Remind me about my ${name[0].toLowerCase()}${name.slice(1)}`), icon('bell')), `Remind me about ${name}`) : null)),
      c.total ? el('div', 'total', c.total[0], el('b', '', c.total[1])) : null, ...(c.split ? split(c.split) : [])),
    visit: (c) => el('div', 'visit', ...c.parts.map((x) => CARDS[x.k](x))),
    split: (c) => el('div', 'card', head(c, 'shield'), ...split(c)),
    steps: (c) => el('div', 'card', head(c, 'shield'), ...c.items.map(([label, sub, state]) => el('div', `step ${state}`, el('i', '', state === 'done' ? icon('check') : null), el('div', '', el('b', '', label), el('small', '', sub))))),
    checks: (c) => el('div', 'card', head(c), ...c.items.map((x) => el('div', 'row', icon('check'), x)), c.foot ? el('div', 'total', 'When', el('b', '', c.foot)) : null),
    files: (c) => {
      const box = el('div', 'card', head(c, 'shield')), need = c.items.filter((x) => !x[1]).map((x) => x[0]);
      c.items.forEach(([name, done]) => {
        const state = el('span', '', done ? 'Shared' : 'Add'), b = btn(`up${done ? ' on' : ''}`, () => {
          if (!need.includes(name)) return;
          need.splice(need.indexOf(name), 1); b.classList.add('on'); state.textContent = 'Added';
          if (!need.length) setTimeout(() => say("I've shared my documents", c.items.filter((x) => !x[1]).map((x) => x[0])), 450);
        }, icon('card'), name, state);
        box.append(b);
      });
      return box;
    },
    reports: (c) => el('div', 'card', ...c.items.map(([name, day, line]) => btn('opt live', () => say(line), icon('report'), el('div', '', el('b', '', name), el('small', '', `${day} · Ready`)), icon('right')))),
    report: (c) => el('div', 'card', head(c), el('small', 'soft', c.sub), el('div', 'sheet', el('div', 'scan', icon('scan')), ...['92%', '78%', '85%'].map((w) => Object.assign(el('i'), { style: `width:${w}` })))),
    faq: (c) => el('div', 'card faq', ...c.items.map(([q, a]) => el('details', '', el('summary', '', q, icon('right')), el('p', '', a)))),
    stars: (c) => { const line = el('div', 'stars'); line.append(...[1, 2, 3, 4, 5].map((n) => labelled(btn('', () => { [...line.children].forEach((b, i) => b.classList.toggle('on', i < n)); setTimeout(() => say(`${n} star${n > 1 ? 's' : ''}`), 350); }, icon('star')), `${n} star${n > 1 ? 's' : ''}`))); return el('div', 'card', el('b', '', c.title), line); },
    alert: (c) => el('div', 'card alert', head(c, 'alert'), el('div', '', c.sub), btn('btn live', () => toast('Prototype: this would call 108'), c.button)),
  };

  ui.update = (data) => {
    if (!data) return;
    if (!ui.data || ui.data.id !== data.id) { clearTimeout(ui.timer); ui.timer = null; ui.queue = []; ui.shown = 0; ui.echo = false; log.replaceChildren(); }
    const first = !ui.shown;
    ui.data = data;
    let fresh = data.msgs.slice(ui.shown);
    ui.shown = data.msgs.length;
    if (!fresh.length) return;
    if (ui.echo && fresh[0].who === 'patient') fresh = fresh.slice(1);
    ui.echo = false;
    typing(false);
    if (first) return fresh.forEach(draw);
    ui.queue.push(...fresh);
    play();
  };
  return ui;
}
