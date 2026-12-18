"""Design tokens and the scoped stylesheet for the patient/family concierge.

Every rule is scoped to the patient container (``.st-key-concierge``), the brand bar or the sidebar, so the staff console,
journey and audit tabs keep their existing look. The app stays on Streamlit's dark base theme (see .streamlit/config.toml).

The patient experience is light. While the patient tab is the active (non-inert) tab panel, ``body:has(...)`` swaps in
``LIGHT`` tokens for the whole page, including the sidebar, brand bar and native widgets. When the staff, journey or audit
tab is shown, the patient panel is inert, so the page keeps the dark ``TOKENS`` and the original dark styling untouched.
"""
import streamlit as st

TOKENS = {
    # surfaces (ink, layered by lightness, never by heavy shadow)
    "bg": "#0e1117",
    "surface": "#13181d",
    "surface-2": "#181e24",
    "surface-3": "#1f262d",
    "line": "rgba(236, 232, 225, 0.08)",
    "line-strong": "rgba(236, 232, 225, 0.14)",
    # text (warm off-white, never pure white)
    "text": "#ece8e1",
    "text-2": "#b9b5ad",
    "muted": "#8d8a84",
    "faint": "#66645f",
    # one restrained accent (sage) + semantic hues used sparingly
    "accent": "#93c9b1",
    "accent-soft": "rgba(147, 201, 177, 0.12)",
    "accent-line": "rgba(147, 201, 177, 0.32)",
    "human": "#e0b57c",
    "human-soft": "rgba(224, 181, 124, 0.10)",
    "human-line": "rgba(224, 181, 124, 0.34)",
    "urgent": "#e58f84",
    "urgent-soft": "rgba(229, 143, 132, 0.10)",
    "info": "#9db4d6",
    "info-line": "rgba(157, 180, 214, 0.35)",
    "urgent-line": "rgba(229, 143, 132, 0.40)",
    "strong": "#fff8ee",
    "notice": "#d9bd84",
    # type
    "font-display": "'Fraunces', 'Iowan Old Style', Georgia, 'Noto Serif Devanagari', serif",
    "font-body": "'Inter', 'Noto Sans Devanagari', system-ui, -apple-system, 'Segoe UI', sans-serif",
    # shape and motion
    "radius-sm": "8px",
    "radius": "12px",
    "radius-lg": "16px",
    "ease": "cubic-bezier(.2, .7, .2, 1)",
}


# Light palette for the patient experience: warm paper, white cards, ink text; accents deepened for contrast on light.
LIGHT = {
    "bg": "#f6f4ef",
    "surface": "#ffffff",
    "surface-2": "#fbfaf7",
    "surface-3": "#e9f1ec",
    "line": "rgba(30, 38, 34, 0.09)",
    "line-strong": "rgba(30, 38, 34, 0.16)",
    "text": "#1d2420",
    "text-2": "#454d48",
    "muted": "#646b66",
    "faint": "#80867f",
    "accent": "#2d7558",
    "accent-soft": "rgba(45, 117, 88, 0.09)",
    "accent-line": "rgba(45, 117, 88, 0.34)",
    "human": "#94601d",
    "human-soft": "rgba(214, 160, 82, 0.13)",
    "human-line": "rgba(170, 115, 40, 0.38)",
    "urgent": "#b04436",
    "urgent-soft": "rgba(176, 68, 54, 0.08)",
    "info": "#3d6394",
    "info-line": "rgba(61, 99, 148, 0.32)",
    "urgent-line": "rgba(176, 68, 54, 0.38)",
    "strong": "#111714",
    "notice": "#8a6418",
}

# The patient tab is open when its panel (the one holding the concierge or its empty state) is not inert. Streamlit keeps
# a visited tab mounted but marks it inert while another tab is shown.
LIGHT_SCOPE = ('body:has(:is([data-testid="stTabPanel"]:not([inert]) :is(.st-key-concierge, .an-welcome), '
               ':is(.an-glass, .an-landing, .st-key-insights)))')   # 2nd form: the simple glass view (or the light Insights page) is on screen


def _vars(tokens: dict) -> str:
    return "".join(f"--an-{k}: {v};" for k, v in tokens.items())


CSS = """
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,300;9..144,400;9..144,500&family=Inter:wght@400;500;600&family=Noto+Sans+Devanagari:wght@400;500;600&display=swap');

:root { %(vars)s }
%(L)s { %(light)s }

/* ---------- brand bar (top of the app) ---------- */
.an-brandbar { display:flex; align-items:center; justify-content:space-between; gap:1rem; padding:1.6rem 0 .9rem 0;
  border-bottom:1px solid var(--an-line); margin-bottom:.6rem; font-family:var(--an-font-body); }
.an-brand { display:flex; align-items:center; gap:.7rem; }
.an-mark { width:30px; height:30px; border-radius:9px; display:grid; place-items:center; background:var(--an-accent-soft);
  border:1px solid var(--an-accent-line); color:var(--an-accent); font-family:var(--an-font-display); font-size:1.05rem; font-weight:500; }
.an-wordmark { font-family:var(--an-font-display); font-size:1.32rem; letter-spacing:-.01em; color:var(--an-text); font-weight:400; line-height:1; }
.an-wordmark span { color:var(--an-muted); font-family:var(--an-font-body); font-size:.8rem; letter-spacing:.02em; margin-left:.55rem; font-weight:400; }
.an-demo { font-family:var(--an-font-body); font-size:.72rem; color:var(--an-muted); max-width:640px; text-align:right; line-height:1.45; }
.an-demo b { color:var(--an-notice); font-weight:600; letter-spacing:.04em; }

/* ---------- sidebar ---------- */
section[data-testid="stSidebar"] { background:var(--an-surface); }
section[data-testid="stSidebar"] .an-side-title { font-family:var(--an-font-display); font-size:1.15rem; color:var(--an-text); margin:.2rem 0 .1rem 0; }
section[data-testid="stSidebar"] .an-side-label { font-family:var(--an-font-body); text-transform:uppercase; letter-spacing:.11em; font-size:.66rem;
  color:var(--an-muted); font-weight:600; margin:1.1rem 0 .35rem 0; }
section[data-testid="stSidebar"] .an-side-card { border:1px solid var(--an-line); border-radius:var(--an-radius); padding:.75rem .85rem;
  background:var(--an-surface-2); font-family:var(--an-font-body); }
section[data-testid="stSidebar"] .an-side-card .n { color:var(--an-text); font-weight:600; font-size:.95rem; }
section[data-testid="stSidebar"] .an-side-card .s { color:var(--an-muted); font-size:.78rem; margin-top:.15rem; }

/* ---------- concierge shell ---------- */
.st-key-concierge { font-family:var(--an-font-body); color:var(--an-text); }
.st-key-concierge p, .st-key-concierge li { font-family:var(--an-font-body); }
.st-key-concierge .greeting { font-family:var(--an-font-display); font-weight:300; font-size:clamp(1.75rem, 2.6vw + .6rem, 2.55rem);
  line-height:1.12; letter-spacing:-.018em; color:var(--an-text); margin:.35rem 0 .35rem 0; animation:an-rise .5s var(--an-ease) both; }
.an-greet-sub { color:var(--an-text-2); font-size:.93rem; margin:0 0 1rem 0; max-width:46rem; line-height:1.55; }
.an-eyebrow { text-transform:uppercase; letter-spacing:.13em; font-size:.68rem; color:var(--an-accent); font-weight:600; }

/* identity strip */
.an-ident { display:flex; flex-wrap:wrap; border-top:1px solid var(--an-line); border-bottom:1px solid var(--an-line); margin:.2rem 0 1rem 0; }
.an-ident > div { padding:.6rem 1.15rem .62rem 0; margin-right:1.15rem; border-right:1px solid var(--an-line); min-width:0; }
.an-ident > div:last-child { border-right:none; margin-right:0; }
.an-ident .k { font-size:.64rem; text-transform:uppercase; letter-spacing:.11em; color:var(--an-muted); font-weight:600; }
.an-ident .v { font-size:.88rem; color:var(--an-text); margin-top:.12rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.an-ident .v small { color:var(--an-muted); font-size:.74rem; }

/* status line */
.an-status { display:inline-flex; align-items:center; gap:.55rem; padding:.42rem .8rem; border-radius:999px; font-size:.8rem;
  border:1px solid var(--an-line-strong); color:var(--an-text-2); background:var(--an-surface); }
.an-status .dot { width:7px; height:7px; border-radius:50%%; background:var(--an-accent); box-shadow:0 0 0 3px var(--an-accent-soft); }
.an-status.human { border-color:var(--an-human-line); background:var(--an-human-soft); color:var(--an-text); }
.an-status.human .dot { background:var(--an-human); box-shadow:0 0 0 3px var(--an-human-soft); animation:an-pulse 1.8s ease-in-out infinite; }
.an-status.pending .dot { background:var(--an-info); box-shadow:none; animation:an-pulse 1.8s ease-in-out infinite; }
.an-status-row { display:flex; justify-content:space-between; align-items:center; gap:.8rem; flex-wrap:wrap; margin-bottom:.4rem; }

/* handoff card */
.an-handoff { border:1px solid var(--an-line-strong); border-radius:var(--an-radius-lg); background:var(--an-surface); padding:1rem 1.15rem;
  margin:.2rem 0 .9rem 0; animation:an-rise .45s var(--an-ease) both; }
.an-handoff.human { border-color:var(--an-human-line); background:linear-gradient(0deg, var(--an-human-soft), var(--an-human-soft)), var(--an-surface); }
.an-handoff.urgent { border-color:var(--an-urgent-line); }
.an-handoff .top { display:flex; justify-content:space-between; gap:1rem; align-items:baseline; flex-wrap:wrap; }
.an-handoff .title { font-family:var(--an-font-display); font-size:1.12rem; font-weight:400; color:var(--an-text); }
.an-handoff .ref { font-size:.74rem; color:var(--an-muted); font-variant-numeric:tabular-nums; }
.an-handoff .body { color:var(--an-text-2); font-size:.88rem; line-height:1.55; margin:.35rem 0 .2rem 0; }
.an-handoff .who { display:flex; flex-wrap:wrap; gap:.35rem 1.4rem; font-size:.8rem; color:var(--an-muted); margin-top:.5rem; }
.an-handoff .who b { color:var(--an-text); font-weight:500; }
.an-steps { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:.5rem; margin-top:.85rem; }
.an-step { border-top:2px solid var(--an-line-strong); padding-top:.45rem; font-size:.74rem; color:var(--an-faint); line-height:1.35; }
.an-step .t { display:block; color:var(--an-faint); font-variant-numeric:tabular-nums; font-size:.7rem; margin-top:.1rem; }
.an-step.done { border-top-color:var(--an-accent); color:var(--an-text-2); }
.an-step.done .t { color:var(--an-muted); }
.an-step.now { border-top-color:var(--an-human); color:var(--an-text); }
.an-tag { display:inline-block; font-size:.66rem; letter-spacing:.08em; text-transform:uppercase; font-weight:600; padding:.12rem .45rem;
  border-radius:6px; border:1px solid var(--an-line-strong); color:var(--an-text-2); vertical-align:middle; }
.an-tag.urgent { color:var(--an-urgent); border-color:var(--an-urgent-line); }

/* ---------- conversation ---------- */
.st-key-concierge [data-testid="stChatMessage"] { background:transparent; padding:.15rem 0; gap:.7rem; animation:an-rise .35s var(--an-ease) both; }
.st-key-concierge [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { background:var(--an-surface); border:1px solid var(--an-line);
  border-radius:4px var(--an-radius-lg) var(--an-radius-lg) var(--an-radius-lg); padding:.7rem .95rem .55rem .95rem; max-width:44rem; }
.st-key-concierge [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] p { line-height:1.6; font-size:.94rem; color:var(--an-text); }
.st-key-concierge [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] p:last-child { margin-bottom:.15rem; }
.st-key-concierge [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] strong { color:var(--an-strong); font-weight:600; }
/* Streamlit gives markdown blocks a -1rem bottom margin; inside a bordered bubble that clips the last line */
.st-key-concierge [data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] { margin-bottom:0; }
.st-key-concierge [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] { gap:.1rem; }
/* patient: right aligned, no avatar */
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-patient) { flex-direction:row-reverse; }
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-patient) > div:first-child:not([data-testid="stChatMessageContent"]) { display:none; }
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] { background:var(--an-surface-3);
  border-color:var(--an-line-strong); border-radius:var(--an-radius-lg) 4px var(--an-radius-lg) var(--an-radius-lg); flex:0 1 auto; margin-left:auto !important; margin-right:0 !important; max-width:min(36rem, 86%%); }
/* hospital staff: warm accent so a human voice is unmistakable */
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-human) [data-testid="stChatMessageContent"] { background:linear-gradient(0deg, var(--an-human-soft), var(--an-human-soft)), var(--an-surface);
  border-color:var(--an-human-line); }
/* system events: centred, quiet */
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-system) > div:first-child:not([data-testid="stChatMessageContent"]) { display:none; }
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-system) [data-testid="stChatMessageContent"] { background:transparent; border:1px dashed var(--an-line-strong);
  border-radius:var(--an-radius); margin:0 auto; max-width:38rem; text-align:center; }
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-system) [data-testid="stChatMessageContent"] p { color:var(--an-text-2); font-size:.84rem; }
/* avatars */
.st-key-concierge [data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] { background:var(--an-accent-soft); border:1px solid var(--an-accent-line);
  color:var(--an-accent); border-radius:10px; }
.st-key-concierge [data-testid="stChatMessage"]:has(.an-m-human) [data-testid^="stChatMessageAvatar"] { background:var(--an-human-soft); border-color:var(--an-human-line); color:var(--an-human); }

.an-meta { font-size:.72rem; color:var(--an-muted); margin-bottom:.2rem; letter-spacing:.01em; font-variant-numeric:tabular-nums; }
.an-meta b { color:var(--an-text-2); font-weight:600; }
.an-meta.an-m-human b { color:var(--an-human); }
.an-meta.an-m-patient { text-align:right; }
.an-meta.an-m-system { text-align:center; }
.an-day { display:flex; align-items:center; gap:.8rem; color:var(--an-faint); font-size:.7rem; letter-spacing:.1em; text-transform:uppercase; margin:.9rem 0 .5rem 0; }
.an-day::before, .an-day::after { content:""; flex:1; height:1px; background:var(--an-line); }

/* typing indicator (shown while a reply is actually being generated) */
.an-typing { display:inline-flex; gap:5px; align-items:center; padding:.75rem .95rem; border:1px solid var(--an-line); background:var(--an-surface);
  border-radius:4px var(--an-radius-lg) var(--an-radius-lg) var(--an-radius-lg); }
.an-typing i { width:6px; height:6px; border-radius:50%%; background:var(--an-muted); animation:an-bounce 1.2s infinite ease-in-out; }
.an-typing i:nth-child(2) { animation-delay:.15s; } .an-typing i:nth-child(3) { animation-delay:.3s; }
.an-typing-label { font-size:.72rem; color:var(--an-muted); margin-left:.55rem; }
.an-delivered { font-size:.74rem; color:var(--an-muted); text-align:right; margin-top:-.2rem; }

/* empty state */
.an-empty { border:1px solid var(--an-line); border-radius:var(--an-radius-lg); padding:1.2rem 1.3rem; background:var(--an-surface); margin:.2rem 0 .8rem 0; }
.an-empty .h { font-family:var(--an-font-display); font-size:1.15rem; color:var(--an-text); margin-bottom:.35rem; }
.an-empty .p { color:var(--an-text-2); font-size:.9rem; line-height:1.6; }
.an-empty ul { margin:.6rem 0 0 0; padding:0; list-style:none; display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:.35rem 1.2rem; }
.an-empty li { color:var(--an-text-2); font-size:.84rem; padding-left:1rem; position:relative; }
.an-empty li::before { content:""; position:absolute; left:0; top:.55em; width:5px; height:5px; border-radius:50%%; background:var(--an-accent); }

/* suggestion chips (real buttons) */
.an-suggest-label { font-size:.68rem; text-transform:uppercase; letter-spacing:.11em; color:var(--an-muted); font-weight:600; margin:.6rem 0 .1rem 0; }
.st-key-concierge .st-key-suggestions [data-testid="stHorizontalBlock"] { flex-wrap:wrap; gap:.45rem; }
.st-key-concierge .st-key-suggestions [data-testid="stColumn"] { width:auto !important; flex:0 1 auto !important; min-width:0 !important; }
.st-key-concierge [class*="st-key-chip_"] button, .st-key-concierge [class*="st-key-confirm_"] button {
  border-radius:999px; border:1px solid var(--an-line-strong); background:var(--an-surface); color:var(--an-text-2); padding:.3rem .85rem;
  min-height:0; font-size:.82rem; transition:border-color .2s var(--an-ease), color .2s var(--an-ease), background .2s var(--an-ease); }
.st-key-concierge [class*="st-key-chip_"] button p, .st-key-concierge [class*="st-key-confirm_"] button p { font-size:.82rem; }
.st-key-concierge [class*="st-key-chip_"] button:hover, .st-key-concierge [class*="st-key-confirm_"] button:hover { border-color:var(--an-accent-line); color:var(--an-text); background:var(--an-surface-2); }
.st-key-concierge [class*="st-key-chip_"] button:focus-visible, .st-key-concierge [class*="st-key-confirm_"] button:focus-visible { outline:2px solid var(--an-accent); outline-offset:2px; }
.st-key-concierge .st-key-confirm_yes button { border-color:var(--an-accent-line); color:var(--an-accent); }

/* composer */
.st-key-concierge [data-testid="stChatInput"] { border-radius:var(--an-radius-lg); }
.st-key-concierge [data-testid="stChatInput"] > div { background:var(--an-surface-2); border:1px solid var(--an-line-strong); border-radius:var(--an-radius-lg); }
.st-key-concierge [data-testid="stChatInput"] > div:focus-within { border-color:var(--an-accent-line); box-shadow:0 0 0 4px var(--an-accent-soft); }
.st-key-concierge [data-testid="stChatInput"] textarea { font-family:var(--an-font-body); font-size:.95rem; }
.an-composer-note { font-size:.72rem; color:var(--an-faint); margin-top:.35rem; }
.an-composer-note.human { color:var(--an-human); }

/* ---------- context rail ---------- */
.an-rail-h { font-family:var(--an-font-display); font-size:1.08rem; color:var(--an-text); margin:.2rem 0 .1rem 0; font-weight:400; }
.an-rail-sub { font-size:.78rem; color:var(--an-muted); margin-bottom:.7rem; line-height:1.5; }
.an-journey { list-style:none; margin:0; padding:0; position:relative; }
.an-journey li { position:relative; padding:0 0 .78rem 1.9rem; }
.an-journey li::before { content:""; position:absolute; left:.42rem; top:1.15rem; bottom:-.05rem; width:1px; background:var(--an-line-strong); }
.an-journey li:last-child::before { display:none; }
.an-journey .n { position:absolute; left:0; top:.08rem; width:.9rem; height:.9rem; border-radius:50%%; border:1px solid var(--an-line-strong);
  background:var(--an-bg); }
.an-journey .s { font-size:.84rem; color:var(--an-faint); line-height:1.35; }
.an-journey .k { font-size:.64rem; letter-spacing:.1em; text-transform:uppercase; color:var(--an-faint); }
.an-journey li.earlier .n { background:var(--an-surface-3); border-color:var(--an-line-strong); }
.an-journey li.earlier .s { color:var(--an-muted); }
.an-journey li.current .n { border-color:var(--an-accent); background:var(--an-accent); box-shadow:0 0 0 4px var(--an-accent-soft); }
.an-journey li.current .s { color:var(--an-text); font-weight:500; font-size:.9rem; }
.an-journey li.current .k { color:var(--an-accent); }
.an-now { margin:.25rem 0 .1rem 0; border:1px solid var(--an-line); background:var(--an-surface); border-radius:var(--an-radius); padding:.65rem .75rem; }
.an-now dt { font-size:.64rem; letter-spacing:.1em; text-transform:uppercase; color:var(--an-muted); margin-top:.45rem; }
.an-now dt:first-child { margin-top:0; }
.an-now dd { margin:.1rem 0 0 0; font-size:.82rem; color:var(--an-text-2); line-height:1.45; }
.an-helps { margin:.6rem 0 0 0; padding:0; list-style:none; }
.an-helps li { font-size:.8rem; color:var(--an-text-2); padding:.28rem 0 .28rem 1rem; position:relative; border-top:1px solid var(--an-line); }
.an-helps li::before { content:""; position:absolute; left:0; top:.78em; width:5px; height:5px; border-radius:50%%; border:1px solid var(--an-accent); }

.an-sec { margin:0 0 1.05rem 0; }
.an-sec-h { font-size:.66rem; letter-spacing:.11em; text-transform:uppercase; color:var(--an-muted); font-weight:600; padding-bottom:.35rem;
  border-bottom:1px solid var(--an-line); margin-bottom:.15rem; }
.an-row { display:flex; justify-content:space-between; align-items:flex-start; gap:.8rem; padding:.48rem 0; border-bottom:1px solid var(--an-line); }
.an-row:last-child { border-bottom:none; }
.an-row .l { font-size:.76rem; color:var(--an-muted); flex:0 0 42%%; line-height:1.4; }
.an-row .r { font-size:.84rem; color:var(--an-text); text-align:right; line-height:1.4; min-width:0; overflow-wrap:anywhere; }
.an-row .r .d { display:block; font-size:.74rem; color:var(--an-muted); margin-top:.18rem; text-align:right; line-height:1.45; }
.an-src { display:inline-block; margin-left:.4rem; vertical-align:1px; font-size:.58rem; letter-spacing:.06em; text-transform:uppercase; font-weight:600; padding:.06rem .38rem;
  border-radius:5px; border:1px solid var(--an-line-strong); color:var(--an-muted); white-space:nowrap; }
.an-src.verified { color:var(--an-accent); border-color:var(--an-accent-line); }
.an-src.staff { color:var(--an-info); border-color:var(--an-info-line); }
.an-src.reported { color:var(--an-human); border-color:var(--an-human-line); }
.an-legend { display:flex; flex-wrap:wrap; gap:.4rem .9rem; font-size:.72rem; color:var(--an-muted); margin:.1rem 0 .9rem 0; align-items:center; }
.an-none { font-size:.8rem; color:var(--an-faint); padding:.45rem 0; }

/* native widgets inside the concierge */
.st-key-concierge [data-testid="stExpander"] details { border:1px solid var(--an-line); border-radius:var(--an-radius); background:transparent; }
.st-key-concierge [data-testid="stExpander"] summary p { font-size:.82rem; color:var(--an-text-2); }
.st-key-concierge [data-testid="stButtonGroup"] button p { font-size:.8rem; }
.st-key-concierge .st-key-rail { border-left:1px solid var(--an-line); padding-left:1.4rem; }


/* accent for selection controls inside the concierge and sidebar (instead of the theme's default red) */
.st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"] { background:transparent; border-color:var(--an-line-strong); color:var(--an-text-2); }
.st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"][aria-checked="true"] { background:var(--an-accent-soft);
  border-color:var(--an-accent-line); color:var(--an-accent); z-index:1; }
.st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"][aria-checked="true"] p { color:var(--an-accent); }
.st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"]:focus-visible { outline:2px solid var(--an-accent); outline-offset:1px; }
section[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child { background-color:var(--an-accent) !important; border-color:var(--an-accent) !important; }
section[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child > div { background-color:var(--an-bg) !important; }
.st-key-concierge p.an-greet-sub, .st-key-concierge [data-testid="stMarkdownContainer"] p.an-greet-sub { font-size:.95rem; line-height:1.6; }

/* ---------- light patient experience: page chrome and native widgets (only while the patient tab is open) ---------- */
%(L)s .stApp, %(L)s [data-testid="stHeader"] { background:var(--an-bg); color:var(--an-text); }

/* ---------- simple chat board: glassmorphism + new-chat layout (only when the minimal patient view is shown) ---------- */
%(L)s .stApp:has(.an-glass):not(:has(.an-landing)) { background:
  radial-gradient(circle at 12%% 8%%, rgba(126,200,178,.55), transparent 40%%),
  radial-gradient(circle at 92%% 14%%, rgba(150,170,240,.50), transparent 38%%),
  radial-gradient(circle at 78%% 92%%, rgba(246,196,160,.50), transparent 42%%),
  linear-gradient(135deg, #f4f1ea, #ebeff6); background-attachment:fixed; }
%(L)s .stApp:has(.an-glass) [data-testid="stHeader"] { background:transparent; }
.st-key-an-newchat { min-height:58vh; justify-content:center; max-width:760px; margin:0 auto; gap:.9rem; }
.st-key-an-chat { max-width:820px; margin:0 auto; }
.an-glass-greeting { font-family:var(--an-font-display); color:var(--an-strong); }
.an-glass-greeting.fresh { text-align:center; font-size:2.35rem; line-height:1.2; margin:0 0 .6rem 0; letter-spacing:-.01em; }
.an-glass-greeting .sub { font-family:var(--an-font-body); font-size:1.05rem; color:var(--an-text-2); margin-top:.35rem; letter-spacing:0; }
/* "Previous conversation": a small icon button inside the composer, bottom-left, the same size as the send arrow */
.st-key-an-composer { position:relative; }
.st-key-an-composer [class*="st-key-continue_previous"] { position:absolute; left:.75rem; bottom:10px; z-index:5; width:auto !important; }
.st-key-an-composer [class*="st-key-continue_previous"] button { width:40px; height:40px; min-height:40px; padding:0; border-radius:50%%; display:flex; align-items:center; justify-content:center; gap:0;
  background:rgba(255,255,255,.55); border:1px solid rgba(255,255,255,.9); color:var(--an-muted); box-shadow:inset 0 1px 0 rgba(255,255,255,.9), 0 2px 8px rgba(60,70,120,.12); }
.st-key-an-composer [class*="st-key-continue_previous"] button:hover { background:#fff; color:var(--an-accent); }
.st-key-an-composer [class*="st-key-continue_previous"] button [data-testid="stMarkdownContainer"] { display:none; }   /* no label: it only leaves an empty grid cell that pushes the icon off-centre */
.st-key-an-composer [class*="st-key-continue_previous"] button > span { margin:0 !important; }
.st-key-an-composer [class*="st-key-continue_previous"] button [data-testid="stIconMaterial"] { font-size:1.3rem; margin:0; }
.st-key-an-composer .st-key-continue_previous_open button::after { content:""; position:absolute; top:.2rem; right:.2rem; width:.5rem; height:.5rem; border-radius:50%%;
  background:var(--an-human); box-shadow:0 0 0 2px #fff; }
.st-key-an-chat .an-glass-greeting { font-size:1.25rem; margin:.2rem 0 .9rem 0; padding:.8rem 1.1rem; border-radius:20px;
  background:rgba(255,255,255,.42); border:1px solid rgba(255,255,255,.8); box-shadow:inset 0 1px 0 rgba(255,255,255,.85), 0 8px 30px rgba(60,70,120,.10);
  backdrop-filter:blur(18px) saturate(170%%); -webkit-backdrop-filter:blur(18px) saturate(170%%); }
/* message bubbles: lighter glass than the composer, so the composer reads as the primary surface */
.st-key-concierge:has(.an-glass) [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { background:rgba(255,255,255,.46);
  border:1px solid rgba(255,255,255,.8); border-radius:20px; box-shadow:inset 0 1px 0 rgba(255,255,255,.85), 0 8px 28px rgba(60,70,120,.10);
  backdrop-filter:blur(16px) saturate(160%%); -webkit-backdrop-filter:blur(16px) saturate(160%%); }
.st-key-concierge:has(.an-glass) [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] { background:rgba(45,117,88,.17);
  border-color:rgba(255,255,255,.7); }
/* composer: squircle glass, tall like Claude web's new-chat box */
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] { border-radius:28px; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] > div { background:rgba(255,255,255,.66) !important; border:1px solid rgba(255,255,255,.9) !important;
  border-radius:28px; padding:.35rem .6rem; height:auto !important; min-height:60px; align-items:flex-end;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.95), 0 20px 56px rgba(60,70,120,.17), 0 2px 8px rgba(60,70,120,.07) !important;
  backdrop-filter:blur(26px) saturate(180%%); -webkit-backdrop-filter:blur(26px) saturate(180%%); }
.st-key-concierge .st-key-an-newchat [data-testid="stChatInput"] > div { min-height:116px !important; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] textarea::placeholder { color:var(--an-faint); opacity:1; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] > div:focus-within { border-color:rgba(45,117,88,.55) !important;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.95), 0 0 0 4px rgba(45,117,88,.14), 0 20px 56px rgba(60,70,120,.17) !important; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] [data-baseweb="textarea"], .st-key-concierge:has(.an-glass) [data-testid="stChatInput"] [data-baseweb="base-input"] { height:auto !important; }
.st-key-an-newchat [data-testid="stChatInput"] [data-baseweb="textarea"], .st-key-an-newchat [data-testid="stChatInput"] [data-baseweb="base-input"] { min-height:84px; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInputSubmitButton"] { align-self:flex-end; margin-bottom:.25rem; }
.st-key-concierge:has(.an-glass) [data-testid="stChatInput"] [data-baseweb], .st-key-concierge:has(.an-glass) [data-testid="stChatInput"] textarea {
  background:transparent !important; border:0 !important; box-shadow:none !important; }
.st-key-an-newchat [data-testid="stChatInput"] textarea { min-height:84px; padding-top:.6rem; font-size:1.02rem; }
/* suggestion chips: glass pills that wrap */
.st-key-concierge:has(.an-glass) .st-key-suggestions [data-testid="stHorizontalBlock"] { flex-wrap:wrap; gap:.5rem; }
.st-key-concierge:has(.an-glass) .st-key-suggestions [data-testid="stColumn"] { flex:0 1 auto !important; width:auto !important; min-width:0 !important; }
.st-key-concierge:has(.an-glass) .st-key-suggestions button { background:rgba(255,255,255,.5); border:1px solid rgba(255,255,255,.85); border-radius:16px;
  color:var(--an-text); box-shadow:inset 0 1px 0 rgba(255,255,255,.9), 0 4px 16px rgba(60,70,120,.08);
  backdrop-filter:blur(14px); -webkit-backdrop-filter:blur(14px); transition:transform .15s ease, background .15s ease; }
.st-key-concierge:has(.an-glass) .st-key-suggestions button:hover { background:rgba(255,255,255,.78); transform:translateY(-1px); }
.st-key-an-newchat .an-suggest-label { text-align:center; }
/* sidebar "Detailed view" switch: its off-state track was white on the light sidebar */
%(L)s [data-testid="stSidebar"] label[data-baseweb="checkbox"]:has(input:not(:checked)) > div:first-child { background-color:rgba(60,70,100,.28) !important; }
@supports (corner-shape: squircle) {
  .st-key-concierge:has(.an-glass) [data-testid="stChatInput"] > div { corner-shape:squircle; border-radius:44px; }
  .st-key-concierge:has(.an-glass) .st-key-suggestions button { corner-shape:squircle; border-radius:26px; }
}
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .an-glass-greeting, .st-key-concierge:has(.an-glass) [data-testid="stChatMessageContent"], .st-key-concierge:has(.an-glass) [data-testid="stChatInput"] > div,
  .st-key-concierge:has(.an-glass) .st-key-suggestions button { background:rgba(255,255,255,.92) !important; }
}
@media (prefers-reduced-transparency: reduce) {
  .st-key-an-chat .an-glass-greeting, .st-key-concierge:has(.an-glass) [data-testid="stChatMessageContent"], .st-key-concierge:has(.an-glass) [data-testid="stChatInput"] > div,
  .st-key-concierge:has(.an-glass) .st-key-suggestions button { background:#fff !important; backdrop-filter:none !important; -webkit-backdrop-filter:none !important; }
}
%(L)s [data-testid="stToolbar"] *, %(L)s [data-testid="stSidebarCollapseButton"] *, %(L)s [data-testid="stExpandSidebarButton"] * { color:var(--an-text-2); }
%(L)s section[data-testid="stSidebar"] { background:var(--an-surface-2); border-right:1px solid var(--an-line); }
%(L)s .stApp [data-testid="stMarkdownContainer"], %(L)s .stApp [data-testid="stWidgetLabel"] p, %(L)s .stApp label { color:var(--an-text); }
%(L)s .stApp [data-testid="stCaptionContainer"], %(L)s .stApp [data-testid="stCaptionContainer"] p { color:var(--an-muted); }
%(L)s .stApp hr { border-color:var(--an-line); background:var(--an-line); }
%(L)s .stApp [role="tab"] p { color:var(--an-muted); }
%(L)s .stApp [role="tab"][aria-selected="true"] p { color:var(--an-text); }
%(L)s .stApp [role="tablist"] { border-bottom-color:var(--an-line); box-shadow:inset 0 -1px 0 var(--an-line); }
/* inputs and selects (the open dropdown lives in a portal outside .stApp, hence the body-level scope) */
%(L)s .stApp [data-baseweb="select"] > div, %(L)s .stApp [data-baseweb="input"], %(L)s .stApp [data-baseweb="base-input"] {
  background:var(--an-surface); border-color:var(--an-line-strong); color:var(--an-text); }
%(L)s .stApp [data-baseweb="select"] *, %(L)s .stApp input { color:var(--an-text); -webkit-text-fill-color:var(--an-text); }
%(L)s .stApp input::placeholder, %(L)s .stApp textarea::placeholder { color:var(--an-faint); -webkit-text-fill-color:var(--an-faint); }
%(L)s .stApp [data-baseweb="select"] svg { color:var(--an-muted); fill:var(--an-muted); }
%(L)s .stApp [data-testid="stSelectbox"] [role="group"] { background:var(--an-surface); border:1px solid var(--an-line-strong); }
%(L)s .stApp [data-testid="stSelectbox"] [role="group"]:focus-within { border-color:var(--an-accent); box-shadow:0 0 0 3px var(--an-accent-soft); }
%(L)s .stApp [data-testid="stSelectbox"] button { color:var(--an-muted); }
%(L)s [data-testid="stSelectboxVirtualDropdown"] { background:var(--an-surface); border:1px solid var(--an-line-strong); box-shadow:0 8px 24px rgba(30,38,34,.10); }
%(L)s [data-testid="stSelectboxVirtualDropdown"] [role="option"], %(L)s [data-testid="stSelectboxVirtualDropdown"] [role="option"] * { color:var(--an-text); }
%(L)s [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-hovered], %(L)s [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused],
%(L)s [data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] { background:var(--an-accent-soft); }
%(L)s [data-baseweb="popover"] ul, %(L)s [data-baseweb="popover"] [role="listbox"] { background:var(--an-surface); }
%(L)s [data-baseweb="popover"] li, %(L)s [data-baseweb="popover"] [role="option"] { color:var(--an-text); background:var(--an-surface); }
%(L)s [data-baseweb="popover"] li:hover, %(L)s [data-baseweb="popover"] [aria-selected="true"] { background:var(--an-accent-soft); }
/* radio */
%(L)s section[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child { border-color:var(--an-line-strong); background-color:var(--an-surface); }
%(L)s section[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child > div { background-color:var(--an-surface) !important; }
/* plain buttons (New conversation, staff-tools save) */
%(L)s .stApp [data-testid^="stBaseButton-secondary"] { background:var(--an-surface); border:1px solid var(--an-line-strong); color:var(--an-text); }
%(L)s .stApp [data-testid^="stBaseButton-secondary"] p { color:var(--an-text); }
%(L)s .stApp [data-testid^="stBaseButton-secondary"]:hover { border-color:var(--an-accent-line); color:var(--an-accent); background:var(--an-surface-2); }
%(L)s .stApp [data-testid^="stBaseButton-secondary"]:hover p { color:var(--an-accent); }
/* chat composer */
%(L)s .st-key-concierge [data-testid="stChatInput"] > div { background:var(--an-surface); box-shadow:0 1px 2px rgba(30,38,34,.04); }
%(L)s .st-key-concierge [data-testid="stChatInput"] textarea { color:var(--an-text); -webkit-text-fill-color:var(--an-text); background:transparent; caret-color:var(--an-accent); }
%(L)s .st-key-concierge [data-testid="stChatInputSubmitButton"] { color:var(--an-accent); background:transparent; }
%(L)s .st-key-concierge [data-testid="stChatInputSubmitButton"]:disabled { color:var(--an-faint); }
/* segmented controls, expander, form, alerts */
%(L)s .st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"] p { color:var(--an-text-2); }
%(L)s .st-key-concierge [data-testid="stButtonGroup"] button[data-variant="segmented_control"][aria-checked="true"] p { color:var(--an-accent); }
%(L)s .st-key-concierge [data-testid="stExpander"] details { background:var(--an-surface); }
%(L)s .st-key-concierge [data-testid="stExpander"] summary, %(L)s .st-key-concierge [data-testid="stExpander"] summary * { color:var(--an-text-2); }
%(L)s .st-key-concierge [data-testid="stForm"] { border-color:var(--an-line); }
%(L)s .st-key-concierge [data-testid="stAlert"] [data-testid="stMarkdownContainer"] { color:var(--an-text); }
/* cards read as cards on paper: a hairline shadow instead of a darker fill */
%(L)s .an-handoff, %(L)s .an-empty, %(L)s .an-now { box-shadow:0 1px 2px rgba(30,38,34,.04); }
%(L)s .st-key-concierge [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { box-shadow:0 1px 2px rgba(30,38,34,.035); }
%(L)s .st-key-concierge [data-testid="stChatMessage"]:has(.an-m-system) [data-testid="stChatMessageContent"] { box-shadow:none; }
%(L)s .st-key-concierge [data-testid^="stChatMessageAvatar"] * { color:var(--an-accent) !important; }
%(L)s .st-key-concierge [data-testid="stChatMessage"]:has(.an-m-human) [data-testid^="stChatMessageAvatar"] * { color:var(--an-human) !important; }
%(L)s .an-mark { background:var(--an-accent); color:#fff; border-color:var(--an-accent); }

@keyframes an-rise { from { opacity:0; transform:translateY(4px); } to { opacity:1; transform:none; } }
@keyframes an-bounce { 0%%, 80%%, 100%% { transform:translateY(0); opacity:.45; } 40%% { transform:translateY(-4px); opacity:1; } }
@keyframes an-pulse { 0%%, 100%% { opacity:1; } 50%% { opacity:.45; } }
@media (prefers-reduced-motion: reduce) {
  .st-key-concierge *, .an-brandbar * { animation:none !important; transition:none !important; }
}

/* ---------- small screens ---------- */
@media (max-width: 760px) {
  .an-brandbar { flex-direction:column; align-items:flex-start; gap:.45rem; }
  .an-demo { text-align:left; }
  .st-key-concierge .st-key-rail { border-left:none; padding-left:0; border-top:1px solid var(--an-line); padding-top:1rem; margin-top:.5rem; }
  .an-ident > div { padding-right:.8rem; margin-right:.8rem; }
  .an-steps { grid-template-columns:repeat(2, minmax(0,1fr)); }
  .an-empty ul { grid-template-columns:1fr; }
  .st-key-concierge [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] { max-width:92%%; }
}
"""


def inject_css() -> None:
    st.markdown(f"<style>{CSS % {'vars': _vars(TOKENS), 'light': _vars(LIGHT), 'L': LIGHT_SCOPE}}</style>", unsafe_allow_html=True)
