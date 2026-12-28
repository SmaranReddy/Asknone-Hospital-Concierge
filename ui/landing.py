"""The AskNone landing page: a product page (video hero, customers, insights) with the floating AskNone chat window over it.

Same Streamlit app as the full-screen model website: the expand icon switches view in-session, so the conversation carries over.
All content is fictional demo content. The widget preview is built from the patient's RECORD (open request, appointment status,
next update), never from the wording of earlier messages, and never names a clinical problem.
"""
import html

import streamlit.components.v1 as components

import streamlit as st

from asknone_hospital import scheduling
from asknone_hospital.auth import settings as auth_settings
from asknone_hospital.constants import OPEN_STATUSES
from asknone_hospital.journey_trace import build_visitor_trace
from . import concierge, feedback, journey_panel, visitor_widget



def serve_video_with_real_mime_types() -> None:
    """Streamlit's static server sends every file whose extension is not on its allow-list as `text/plain` + `nosniff`, which
    includes .mp4/.webm. Browsers may refuse (or be slow) to play media labelled text/plain, so add the two video types; the
    handler looks the tuple up on every request, and Tornado then sends video/mp4 and video/webm."""
    try:
        from streamlit.web.server import app_static_file_handler as h
        missing = tuple(e for e in (".mp4", ".webm") if e not in h.SAFE_APP_STATIC_FILE_EXTENSIONS)
        if missing:
            h.SAFE_APP_STATIC_FILE_EXTENSIONS = tuple(h.SAFE_APP_STATIC_FILE_EXTENSIONS) + missing
    except Exception:  # a future Streamlit may move this; the video still works as text/plain in Chromium and WebKit
        pass


serve_video_with_real_mime_types()

STATUS_WORDS = {"PENDING": "waiting to be picked up", "HUMAN_ACTIVE": "being handled by a staff member",
                "RESOLVED": "waiting for your confirmation", "REOPENED": "reopened"}


def first_name(patient) -> str:
    return patient["name"].split()[0]


def _short(text: str, n: int = 120) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def preview_line(store, patient) -> str:
    """One line for the collapsed widget, from the record only. Priority: open request, then appointment status, then next update."""
    booked = store.patient_bookings(patient["id"])
    if booked:
        b = booked[0]
        return _short(f"You have an appointment with {b['doctor'].replace(' (demo)', '')} ({b['specialty']}) on {scheduling.fmt_when(b)}.")
    open_h = [h for h in store.list_handoffs(patient_id=patient["id"]) if h["status"] in OPEN_STATUSES]
    if open_h:
        h = open_h[0]
        team = (h["assigned_to"] or "hospital team").split(" / ")[0]
        return _short(f"Your request to the {team} is still open ({STATUS_WORDS.get(h['status'], h['status'].lower())}).")
    status = (patient.get("appointment_status") or "").replace(" (demo record)", "").strip()
    if status:
        line = f"{patient['specialty'].split(' (')[0]}: {status}."
        if patient.get("next_update"):
            line += f" Next: {patient['next_update']}."
        return _short(line)
    return "Ask me anything about your care or the hospital."


VISITOR_LINES = ["Welcome to AskNone. How can I help you today?"]
# last intent answered -> plain-words topic, so the card can offer to pick the conversation back up (fixed text, never the patient's own words)
RESUME_TOPICS = {
    "appointment": "your appointment booking", "specialty_unclear": "your appointment booking", "insurance": "your insurance status",
    "cost": "your bill", "afford": "your bill", "waiting": "how long the doctor will take", "discharge": "your discharge",
    "followup": "your next check-in", "plan_summary": "your plan summary",
}


def widget_lines(store, patient, limit: int = 3) -> list:
    """What the collapsed widget says after the greeting: where the last conversation stopped, then the record status.
    Fixed templates plus the record only (never the patient's own words), and no suggestions."""
    if not patient:
        return VISITOR_LINES
    lines = []
    prev = store.previous_conversation(patient["id"], "")      # most recent conversation that has messages
    for intent in (store.recent_intents(prev["id"]) if prev else []):
        if intent in RESUME_TOPICS:
            lines.append(f"Welcome back. Last time we were on {RESUME_TOPICS[intent]}. Shall we pick it up?")
            break
    status = preview_line(store, patient)
    if status != "Ask me anything about your care or the hospital." or not lines:
        lines.append(status)
    return lines[:limit]


def tips_html(tips, greeting: str = "") -> str:
    """CSS-only 'model speaking' card content (no JS, no reruns): an orb, then each line is typed word by word (spoken words bright,
    upcoming words dim) and crossfades to the next line, with a soft light that pulses along the bottom edge. The greeting is the first line."""
    lines_in = ([greeting] if greeting else []) + list(tips)
    n, slot, step = len(lines_in), 5.0, 0.17
    lines = ""
    for i, t in enumerate(lines_in):
        words = "".join(f"<b style='animation-delay:{i * slot + 0.35 + j * step:.2f}s'>{html.escape(w)} </b>" for j, w in enumerate(t.split()))
        lines += f"<span style='animation-delay:{i * slot:.1f}s'>{words}</span>"
    lo, hi = 3, 100 / n
    keyframes = (f"@keyframes an-tip{{0%{{opacity:0;transform:translateY(6px)}}{lo}%,{hi - 3:.1f}%{{opacity:1;transform:none}}{hi:.1f}%,100%{{opacity:0}}}}"
                 "@keyframes an-word{0%{color:rgba(255,255,255,.38)}1.2%,96%{color:#fff}98%,100%{color:rgba(255,255,255,.38)}}")
    orb = ("<div class='an-orb' aria-hidden='true'><span class='an-orb-core'>Ax</span><span class='an-orb-badge'>"
           "<svg viewBox='0 0 24 24' width='13' height='13' fill='none' stroke='currentColor' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'>"
           "<path d='M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z'/></svg></span></div>")
    return (f"<style>{keyframes} .an-tips span{{animation-duration:{n * slot:g}s}} .an-tips b{{animation-duration:{n * slot:g}s}}</style>"
            f"{orb}<div class='an-tips'>{lines}</div><div class='an-viz' aria-hidden='true'>" + "<i></i>" * 5 + "</div>")


CSS = """
.stApp:has(.an-landing) [data-testid="stSidebar"], .stApp:has(.an-landing) [data-testid="stSidebarCollapsedControl"],
.stApp:has(.an-landing) [data-testid="stHeader"], .stApp:has(.an-landing) [data-testid="stToolbar"] { display:none !important; }
.stApp:has(.an-landing) { background:#f7faf8 !important; }
.stApp:has(.an-landing) .block-container, .stApp:has(.an-landing) [data-testid="stMainBlockContainer"] { max-width:none !important; padding:0 0 4rem 0 !important; }
.stApp:has(.an-landing) [data-testid="stAppViewContainer"] > section, .stApp:has(.an-landing) [data-testid="stMain"] { padding-top:0 !important; }
.st-key-demo-bar { padding:.45rem 1.6rem; background:#fff; border-bottom:1px solid #e5ebe8; }
.an-lp { font-family:'Poppins', system-ui, sans-serif; color:#14231d; }
.an-lp * { box-sizing:border-box; }
.an-lp h1, .an-lp h2, .an-lp h3, .an-lp h4, .an-lp h5 { font-family:'Poppins', system-ui, sans-serif !important; padding:0 !important; }   /* Streamlit restyles headings in markdown */
.an-lp [data-testid="stHeaderActionElements"], .an-lp .stMarkdown a.anchor { display:none !important; }
.an-lp-nav { display:flex; align-items:center; justify-content:space-between; padding:0 3rem; height:83px; background:#fff; border-bottom:1px solid #edf1ef; position:relative; z-index:3; }
.an-lp-brand { display:flex; align-items:center; gap:.75rem; font-weight:600; font-size:1.2rem; letter-spacing:-.01em; color:#14231d; }
.an-ax, .an-lp-mark { width:42px; height:42px; border-radius:13px; display:grid; place-items:center; color:#fff; font-weight:700; font-size:1.05rem; letter-spacing:-.04em;
  background:linear-gradient(140deg,#2d7558,#1f5d6e); box-shadow:0 6px 16px rgba(31,93,110,.28); }
.an-lp-links { display:flex; gap:2rem; font-size:.9rem; font-weight:500; color:#3f4f49; }
.an-lp-navr { display:flex; align-items:center; gap:1.2rem; font-size:.9rem; font-weight:500; color:#3f4f49; }
.an-btn { display:inline-block; padding:.7rem 1.35rem; border-radius:999px; font-weight:500; font-size:.92rem; background:#14231d; color:#fff; }
.an-btn.light { background:rgba(255,255,255,.16); color:#fff; border:1px solid rgba(255,255,255,.55); backdrop-filter:blur(8px); }
.an-btn.green { background:#2d7558; }
.an-lp-hero { position:relative; z-index:0; min-height:clamp(520px, calc(100vh - 140px), 960px); overflow:hidden; display:flex; align-items:center; background:#0f1d18 url('/app/static/asknone-hero-poster.jpg') center/cover no-repeat; }   /* still frame shows if a browser refuses to autoplay */
.an-lp-video { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; z-index:0; pointer-events:none; }
.an-lp-scrim { position:absolute; inset:0; z-index:1; background:linear-gradient(90deg, rgba(8,22,17,.62) 0%, rgba(8,22,17,.26) 42%, rgba(8,22,17,0) 70%); pointer-events:none; }
.an-lp-hero-inner { position:relative; z-index:2; padding:2.5rem 3rem; max-width:640px; color:#fff; }
.an-lp-eyebrow { display:inline-block; margin-bottom:1rem; padding:.3rem .85rem; border-radius:999px; background:rgba(255,255,255,.18); border:1px solid rgba(255,255,255,.4);
  font-size:.8rem; font-weight:500; backdrop-filter:blur(8px); }
.an-lp-hero h1 { font-weight:600; font-size:3rem; line-height:1.12; letter-spacing:-.025em; margin:0 0 1rem 0; color:#fff; }
.an-lp-hero p { font-size:1.02rem; line-height:1.65; font-weight:300; color:rgba(255,255,255,.92); margin:0 0 1.6rem 0; max-width:520px; }
.an-lp-cta { display:flex; gap:.8rem; flex-wrap:wrap; }
.an-lp-logos { padding:2.2rem 3rem 1.2rem 3rem; background:#fff; text-align:center; }
.an-lp-logos small { display:block; font-size:.78rem; letter-spacing:.14em; text-transform:uppercase; color:#7a8882; margin-bottom:1.1rem; font-weight:500; }
.an-lp-logorow { display:flex; flex-wrap:wrap; justify-content:center; gap:.8rem 2.6rem; }
.an-lp-logorow span { font-size:1.08rem; font-weight:600; color:#8b9993; letter-spacing:-.01em; }
.an-lp-logorow span:nth-child(3n) { font-weight:300; letter-spacing:.06em; text-transform:uppercase; font-size:.95rem; }
.an-lp-logorow span:nth-child(3n+1) { font-style:italic; }
.an-lp-mock { text-align:center; font-size:.72rem; color:#a2ada8; padding:.3rem 0 1.8rem 0; background:#fff; }
.an-lp-sec { padding:4rem 3rem; max-width:1240px; margin:0 auto; }
.an-lp-sec h2 { font-weight:600; font-size:2rem; letter-spacing:-.02em; line-height:1.2; margin:0 0 .6rem 0; }
.an-lp-sec .lead { color:#53635d; max-width:640px; line-height:1.7; font-weight:300; margin:0 0 2rem 0; }
.an-lp-band { background:#0f1d18; color:#fff; }
.an-lp-band .an-lp-sec h2 { color:#fff; } .an-lp-band .lead { color:rgba(255,255,255,.72); }
.an-lp-stats { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:1.2rem; }
.an-lp-stat { padding:1.4rem 1.3rem; border-radius:20px; background:rgba(255,255,255,.07); border:1px solid rgba(255,255,255,.14); }
.an-lp-stat b { display:block; font-size:2.4rem; font-weight:600; letter-spacing:-.03em; color:#8fe0bf; line-height:1.1; }
.an-lp-stat span { font-size:.85rem; font-weight:300; color:rgba(255,255,255,.78); }
.an-lp-two { display:grid; grid-template-columns:1.1fr 1fr; gap:2.4rem; align-items:center; margin-top:2.4rem; }
.an-lp-bars { background:#fff; color:#14231d; border-radius:22px; padding:1.5rem 1.6rem; box-shadow:0 14px 40px rgba(0,0,0,.25); }
.an-lp-bars h4 { margin:0 0 1rem 0; font-size:.95rem; font-weight:600; }
.an-lp-barrow { display:grid; grid-template-columns:120px 1fr 44px; align-items:center; gap:.8rem; font-size:.82rem; margin:.55rem 0; color:#3f4f49; }
.an-lp-bar { height:10px; border-radius:99px; background:#e7eeeb; overflow:hidden; } .an-lp-bar i { display:block; height:100%; border-radius:99px; background:linear-gradient(90deg,#2d7558,#3aa17a); }
.an-lp-note { font-size:.72rem; color:rgba(255,255,255,.55); margin-top:1rem; }
.an-lp-grid4 { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:1.2rem; }
.an-lp-card { background:#fff; border:1px solid #e6edea; border-radius:22px; padding:1.5rem 1.6rem; box-shadow:0 8px 28px rgba(30,70,55,.06); }
.an-lp-card .ic { width:40px; height:40px; border-radius:12px; display:grid; place-items:center; background:rgba(45,117,88,.12); color:#2d7558; font-weight:600; margin-bottom:.9rem; }
.an-lp-card h3 { margin:0 0 .4rem 0; font-size:1.08rem; font-weight:600; }
.an-lp-card p { margin:0; font-size:.9rem; line-height:1.65; color:#53635d; font-weight:300; }
.an-lp-mockchat { margin-top:1rem; padding:.7rem .9rem; border-radius:14px; background:#f3f7f5; font-size:.8rem; color:#3f4f49; line-height:1.5; }
.an-lp-mockchat b { color:#14231d; font-weight:600; }
.an-lp-quotes { display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:1.2rem; }
.an-lp-quote { background:#f6f9f8; border-radius:22px; padding:1.6rem; }
.an-lp-quote p { font-size:.95rem; line-height:1.7; margin:0 0 1.2rem 0; font-weight:400; color:#24352e; }
.an-lp-quote cite { font-style:normal; font-size:.82rem; color:#53635d; line-height:1.5; display:block; } .an-lp-quote cite b { color:#14231d; font-weight:600; display:block; }
.an-lp-safe { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:1rem; }
.an-lp-safe div { border-top:2px solid #2d7558; padding-top:.9rem; font-size:.88rem; color:#53635d; line-height:1.6; font-weight:300; } .an-lp-safe b { display:block; color:#14231d; font-weight:600; margin-bottom:.2rem; font-size:.95rem; }
.an-lp-final { margin:0 auto; width:calc(100% - 6rem); max-width:1180px; border-radius:28px; padding:3rem; background:linear-gradient(135deg,#2d7558,#1f5d6e); color:#fff; text-align:center; }
.an-lp-final h2 { margin:0 0 .6rem 0; font-weight:600; font-size:2rem; color:#fff; } .an-lp-final p { margin:0 0 1.4rem 0; font-weight:300; opacity:.92; }
.an-lp-final .an-btn { background:#fff; color:#14231d; }
.an-lp-foot { padding:3rem 3rem 2rem 3rem; display:grid; grid-template-columns:1.5fr repeat(3, 1fr); gap:2rem; font-size:.86rem; color:#53635d; }
.an-lp-foot h5 { margin:0 0 .7rem 0 !important; font-size:.85rem; font-weight:600; color:#14231d; } .an-lp-foot span { display:block; margin:.35rem 0; font-weight:300; }
.an-lp-legal { padding:0 3rem 2.5rem 3rem; font-size:.74rem; color:#8b9993; }
@media (max-width: 900px) { .an-lp-stats, .an-lp-quotes, .an-lp-safe, .an-lp-grid4, .an-lp-two, .an-lp-foot { grid-template-columns:1fr 1fr; } .an-lp-hero h1 { font-size:2.2rem; } .an-lp-links { display:none; } }
/* phones: one column, the demo buttons side by side, and room under the hero text for the chat card */
@media (max-width: 640px) {
  .st-key-demo-bar { padding:.45rem 1.2rem; } .st-key-demo-bar [data-testid="stMarkdownContainer"] { margin-bottom:0; }
  .st-key-demo-bar [data-testid="stHorizontalBlock"] { flex-direction:row; flex-wrap:wrap; gap:.5rem; }
  .st-key-demo-bar [data-testid="stColumn"] { flex:1 1 0; min-width:0; width:auto; }
  .st-key-demo-bar [data-testid="stColumn"]:first-child { flex:1 1 100%; }
  .an-lp-nav { padding:0 1.2rem; height:68px; } .an-lp-user { display:none; } .an-lp-nav .an-btn { white-space:nowrap; padding:.6rem 1.1rem; }
  .an-lp-hero-inner { padding:2rem 1.2rem 17rem 1.2rem; } .an-lp-hero h1 { font-size:2rem; }
  .st-key-model-widget-collapsed { left:16px; right:16px; width:auto; }
  .st-key-model-widget [data-testid="stHorizontalBlock"]:has(.an-wtitle) { flex-direction:row; flex-wrap:nowrap; gap:.4rem; align-items:center; }
  .st-key-model-widget [data-testid="stHorizontalBlock"]:has(.an-wtitle) > [data-testid="stColumn"] { min-width:0; width:auto; flex:0 0 auto; }
  .st-key-model-widget [data-testid="stHorizontalBlock"]:has(.an-wtitle) > [data-testid="stColumn"]:first-child { flex:1 1 auto; }
  .an-lp-two, .an-lp-grid4, .an-lp-quotes, .an-lp-safe { grid-template-columns:minmax(0,1fr); }
  .an-lp-sec { padding:2.5rem 1.2rem; } .an-lp-sec h2 { font-size:1.6rem; }
  .an-lp-logos { padding-left:1.2rem; padding-right:1.2rem; } .an-lp-mock { padding-left:1.2rem; padding-right:1.2rem; }
  .an-lp-final { width:calc(100% - 2.4rem); padding:2rem 1.2rem; } .an-lp-final h2 { font-size:1.6rem; }
  .an-lp-foot { padding:2.5rem 1.2rem 1.5rem 1.2rem; } .an-lp-legal { padding:0 1.2rem 2.5rem 1.2rem; }
}

/* customer picker (first screen) */
.st-key-pick-card { max-width:520px; margin:12vh auto 0 auto; padding:2rem 2rem 1.6rem 2rem; background:#fff; border:1px solid #e3ebe7; border-radius:28px;
  box-shadow:0 24px 70px rgba(40,70,60,.14); }
.an-pick-brand { display:flex; align-items:center; gap:.7rem; font-family:var(--an-font-display); font-size:1.35rem; margin-bottom:1.1rem; color:#1d2a25; }
.an-pick-h { font-family:var(--an-font-display); font-size:1.7rem; line-height:1.2; margin:0 0 .4rem 0; color:#14231d; }
.an-pick-p { color:#4a5a54; font-size:.93rem; line-height:1.55; margin:0 0 1rem 0; }
.an-lp-welcome { display:inline-block; margin-bottom:.9rem; padding:.3rem .8rem; border-radius:999px; background:rgba(45,117,88,.12); color:#2d7558; font-size:.85rem; font-weight:500; }
.an-lp-signed { display:flex; align-items:center; gap:.5rem; font-size:.88rem; color:#4a5a54; }
.an-lp-signed b { color:#1d2a25; }
/* chat window. Collapsed preview card sits in the hero (over the hospital image) and scrolls with the page;
   the opened window is fixed to the viewport so it stays in reach (keep its ancestors free of transform/filter). */
.st-key-lp-top { position:relative; gap:0 !important; }
.st-key-lp-top [data-testid="stMarkdownContainer"] { margin-bottom:0 !important; }   /* Streamlit's -1rem would let the next block cover the hero's bottom edge */
.stApp:has(.an-landing) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] { gap:0 !important; }
.st-key-model-widget-collapsed { position:absolute !important; bottom:24px; right:36px; width:340px; height:216px; z-index:50; }   /* compact card, bottom-right of the hero image */
.st-key-model-widget-collapsed > div, .st-key-model-widget-collapsed [data-testid="stElementContainer"], .st-key-model-widget-collapsed [data-testid="stButton"] { height:100%; width:100%; }
.st-key-model-widget-collapsed button { position:relative; width:100%; height:100%; align-items:flex-start; justify-content:flex-start; text-align:left; padding:1.3rem; border-radius:28px; font-size:0 !important;
  background:linear-gradient(150deg, rgba(14,34,28,.46), rgba(14,34,28,.22)) !important; border:1px solid rgba(255,255,255,.55) !important;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.7), 0 18px 50px rgba(30,60,90,.2);
  backdrop-filter:blur(14px) saturate(170%); -webkit-backdrop-filter:blur(14px) saturate(170%); }
.st-key-model-widget-collapsed button > div { width:100%; }
.st-key-model-widget-collapsed button p { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); white-space:nowrap; }   /* label stays for screen readers; the card shows the typed greeting */

.st-key-model-widget-collapsed button::after { content:"Chat with us →"; position:absolute; left:1.3rem; bottom:1.1rem; font-size:.85rem; font-weight:600; color:#c9f5df; text-shadow:0 1px 6px rgba(0,0,0,.5); }
.st-key-model-widget-collapsed [data-testid="stElementContainer"]:has(.an-tips) { position:absolute !important; inset:0; height:auto !important; pointer-events:none; border-radius:28px; overflow:hidden; }   /* overlay sits on the card, not below it */
.st-key-model-widget-collapsed .an-orb { position:absolute; left:50%; top:1rem; width:58px; height:58px; margin-left:-29px; }
.st-key-model-widget-collapsed .an-orb-core { width:100%; height:100%; border-radius:50%; display:grid; place-items:center; color:#fff; font-weight:700; font-size:1.05rem; letter-spacing:-.04em;
  background:radial-gradient(circle at 35% 30%, rgba(255,255,255,.35), rgba(255,255,255,.08)); border:1px solid rgba(255,255,255,.55); box-shadow:inset 0 1px 0 rgba(255,255,255,.6), 0 0 0 6px rgba(255,255,255,.08); animation:an-orb 2.6s ease-in-out infinite; }
.st-key-model-widget-collapsed .an-orb-badge { position:absolute; right:-10px; bottom:-4px; width:24px; height:24px; border-radius:50%; display:grid; place-items:center; color:#fff;
  background:rgba(255,255,255,.28); border:1px solid rgba(255,255,255,.5); backdrop-filter:blur(6px); }
@keyframes an-orb { 0%,100% { box-shadow:inset 0 1px 0 rgba(255,255,255,.6), 0 0 0 4px rgba(255,255,255,.08); } 50% { box-shadow:inset 0 1px 0 rgba(255,255,255,.6), 0 0 0 10px rgba(255,255,255,.14); } }
.st-key-model-widget-collapsed .an-tips { position:absolute; left:1.6rem; right:1.6rem; top:5.4rem; height:4.6rem; }
.st-key-model-widget-collapsed .an-tips span { position:absolute; inset:0; opacity:0; font-size:1.12rem; line-height:1.4; text-shadow:0 1px 6px rgba(0,0,0,.45);
  animation-name:an-tip; animation-iteration-count:infinite; animation-timing-function:ease-in-out; animation-fill-mode:backwards; overflow:hidden; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; }
.st-key-model-widget-collapsed .an-tips b { font-weight:400; color:rgba(255,255,255,.38); animation-name:an-word; animation-iteration-count:infinite; animation-fill-mode:backwards; }
.st-key-model-widget-collapsed .an-viz { position:absolute; left:0; right:0; bottom:0; height:78px; pointer-events:none; }
.st-key-model-widget-collapsed .an-viz i { position:absolute; bottom:-34px; width:46%; height:70px; border-radius:50%; filter:blur(18px); transform-origin:50% 100%; animation:an-viz 2.6s ease-in-out infinite; }
.st-key-model-widget-collapsed .an-viz i:nth-child(1) { left:-8%; background:rgba(201,245,223,.55); }
.st-key-model-widget-collapsed .an-viz i:nth-child(2) { left:18%; background:rgba(170,225,255,.45); animation-duration:3.3s; animation-delay:-.9s; }
.st-key-model-widget-collapsed .an-viz i:nth-child(3) { left:40%; background:rgba(255,255,255,.4); animation-duration:2.2s; animation-delay:-1.4s; }
.st-key-model-widget-collapsed .an-viz i:nth-child(4) { left:60%; background:rgba(190,240,215,.5); animation-duration:3s; animation-delay:-.4s; }
.st-key-model-widget-collapsed .an-viz i:nth-child(5) { left:80%; background:rgba(170,225,255,.4); animation-duration:2.8s; animation-delay:-1.8s; }
@keyframes an-viz { 0%,100% { transform:scale(.8,.55); opacity:.45; } 50% { transform:scale(1.1,1.2); opacity:1; } }
.st-key-model-widget-collapsed button:hover { background:linear-gradient(150deg, rgba(14,34,28,.58), rgba(14,34,28,.32)) !important; transform:translateY(-2px); }
.st-key-model-widget { position:fixed !important; right:24px; bottom:24px; z-index:1000; width:min(460px, calc(100vw - 32px));
  min-height:min(600px, calc(100vh - 48px)); max-height:min(800px, calc(100vh - 48px)); overflow-y:auto; padding:.8rem 1.1rem 1.1rem 1.1rem; border-radius:24px; gap:.5rem;
  background:rgba(255,255,255,.94); border:1px solid rgba(20,35,29,.08);
  box-shadow:0 24px 64px rgba(12,28,22,.30), 0 2px 8px rgba(12,28,22,.08);
  backdrop-filter:blur(24px) saturate(160%); -webkit-backdrop-filter:blur(24px) saturate(160%);
  animation:an-wopen .22s cubic-bezier(.2,.8,.2,1) both; transform-origin:bottom right; }
@keyframes an-wopen { from { opacity:0; transform:translateY(12px) scale(.98); } to { opacity:1; transform:none; } }
.st-key-model-widget .an-wtitle { display:flex; align-items:center; gap:.6rem; font-family:'Poppins', system-ui, sans-serif; font-weight:600; font-size:1.25rem; letter-spacing:-.01em; color:#14231d; padding:.2rem 0 0 .1rem; }
.st-key-model-widget .an-wmark { width:30px; height:30px; border-radius:9px; display:grid; place-items:center; flex:none; color:#fff; font-size:.78rem; font-weight:700; letter-spacing:-.04em;
  background:linear-gradient(140deg,#2d7558,#1f5d6e); }
.st-key-widget_expand button, .st-key-widget_close button, .st-key-widget_journey_toggle button { width:34px; height:34px; min-height:34px; padding:0; border-radius:10px; display:flex; align-items:center; justify-content:center;
  background:transparent !important; border:0 !important; box-shadow:none !important; color:#5b6a64 !important; transition:background .15s ease, color .15s ease; }
.st-key-widget_expand button:hover, .st-key-widget_close button:hover, .st-key-widget_journey_toggle button:hover { background:#eef2f0 !important; color:#14231d !important; }
.st-key-widget_expand button:focus-visible, .st-key-widget_close button:focus-visible, .st-key-widget_journey_toggle button:focus-visible { box-shadow:0 0 0 2px #fff, 0 0 0 4px rgba(45,117,88,.5) !important; }
.st-key-model-widget:has(.st-key-journey-panel) .st-key-widget_journey_toggle button { background:rgba(45,117,88,.10) !important; color:#2d7558 !important; }   /* on-state of the panel toggle */
.st-key-widget_expand button [data-testid="stMarkdownContainer"], .st-key-widget_close button [data-testid="stMarkdownContainer"], .st-key-widget_journey_toggle button [data-testid="stMarkdownContainer"] { display:none; }
.st-key-widget_expand button > span, .st-key-widget_close button > span, .st-key-widget_journey_toggle button > span { margin:0 !important; }
.st-key-widget_expand button [data-testid="stIconMaterial"], .st-key-widget_close button [data-testid="stIconMaterial"], .st-key-widget_journey_toggle button [data-testid="stIconMaterial"] { font-size:1.2rem; }
/* visitor (not signed in) version of the widget */
.an-vgreet { font-family:var(--an-font-display); font-size:1.95rem; line-height:1.25; text-align:center; color:#14231d; padding:.1rem 0 .1rem 0; }
.an-vgreet .sub { font-family:var(--an-font-body); font-size:.92rem; color:#4a5a54; margin-top:.3rem; }
.an-vnote { font-size:.82rem; line-height:1.45; color:#7a3b1d; background:rgba(255,244,238,.8); border:1px solid #f0cdb8; border-radius:14px; padding:.55rem .8rem; }
.st-key-model-widget .st-key-visitor-chips [data-testid="stHorizontalBlock"] { flex-wrap:wrap; gap:.4rem; }
.st-key-model-widget .st-key-visitor-chips [data-testid="stColumn"] { flex:0 1 auto !important; width:auto !important; min-width:0 !important; }
.st-key-model-widget .st-key-visitor-chips button { font-size:.88rem; padding:.25rem .8rem; border-radius:16px; white-space:nowrap; background:rgba(255,255,255,.55);
  border:1px solid rgba(255,255,255,.9); color:#1d2a25; box-shadow:inset 0 1px 0 #fff, 0 4px 14px rgba(60,70,120,.08); }
.st-key-model-widget .st-key-visitor-chips button:hover { background:#fff; }
.st-key-visitor-compact [data-testid="stChatInput"] { border-radius:28px; }
.st-key-visitor-compact [data-testid="stChatInput"] > div { background:rgba(255,255,255,.66) !important; border:1px solid rgba(255,255,255,.9) !important; border-radius:28px;
  min-height:120px; padding:.35rem .6rem; align-items:flex-start; box-shadow:inset 0 1px 0 #fff, 0 16px 44px rgba(60,70,120,.16) !important; backdrop-filter:blur(22px); -webkit-backdrop-filter:blur(22px); }
.st-key-visitor-compact [data-testid="stChatInput"] [data-baseweb], .st-key-visitor-compact [data-testid="stChatInput"] textarea { background:transparent !important; border:0 !important; box-shadow:none !important; color:#1d2a25 !important; }
.st-key-visitor-compact [data-testid="stChatInput"] [data-baseweb="base-input"], .st-key-visitor-compact [data-testid="stChatInput"] [data-baseweb="textarea"] { min-height:84px; height:auto !important; }
.st-key-visitor-compact [data-testid="stChatInput"] textarea { min-height:84px; padding-top:.5rem; font-size:1rem; }
.st-key-visitor-compact [data-testid="stChatInputSubmitButton"] { align-self:flex-end; }
.st-key-visitor-compact [data-testid="stChatMessage"] { background:transparent; padding:.15rem 0; }
.st-key-visitor-compact [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { background:rgba(255,255,255,.55); border:1px solid rgba(255,255,255,.9); border-radius:16px; padding:.5rem .8rem; }
.st-key-visitor-compact [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) { flex-direction:row-reverse; }
.st-key-visitor-compact [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] { background:rgba(45,117,88,.17); }
.st-key-visitor-compact [data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] { background:rgba(45,117,88,.1); color:#2d7558; border:1px solid rgba(45,117,88,.3); }
.st-key-visitor-compact [data-testid="stCaptionContainer"] p { font-size:.74rem; line-height:1.4; }
/* signed-in widget: fixed-height window; header, then chat column (scrolling messages + composer pinned at the bottom) and,
   optionally, the Service Journey panel. Everything is scoped to keyed containers so nothing leaks onto other columns. */
.st-key-model-widget:has(.st-key-an-split-chat) { --wh:min(760px, calc(100vh - 48px)); --hh:64px; width:min(460px, calc(100vw - 32px)); height:var(--wh);
  min-height:0; max-height:none; overflow:hidden; padding:0; gap:0; }
.st-key-model-widget:has(.st-key-journey-panel) { width:min(1040px, calc(100vw - 32px)); }
.st-key-model-widget:has(.st-key-an-split-chat) > [data-testid="stElementContainer"]:has(iframe) { position:absolute; width:0; height:0; overflow:hidden; }   /* scroll helper */
.st-key-an-split-head { flex:none !important; height:var(--hh); justify-content:center; padding:0 .9rem 0 1.25rem; border-bottom:1px solid #e7ecea; }
.st-key-an-split-head [data-testid="stHorizontalBlock"] { gap:.25rem; }
.st-key-model-widget [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-journey-panel) { gap:0; }
.st-key-an-split-chat { flex:none !important; height:calc(var(--wh) - var(--hh)) !important; display:flex; flex-direction:column; overflow:hidden; gap:0; padding:0; }
.st-key-an-split-chat div:has(.st-key-an-msgs) { display:flex !important; flex-direction:column !important; flex:1 1 0 !important; min-height:0 !important; gap:0 !important; max-width:none !important; margin:0 !important; }
.st-key-an-split-chat .st-key-an-chat > [data-testid="stElementContainer"]:has(.an-glass) { display:none; }
/* message list */
.st-key-model-widget .st-key-an-msgs { flex:1 1 0 !important; min-height:0; overflow-y:auto; overscroll-behavior:contain; padding:1.25rem 1.25rem .75rem 1.25rem; gap:.85rem;
  scrollbar-width:thin; scrollbar-color:rgba(20,35,29,.18) transparent; }
.st-key-model-widget .st-key-an-msgs .an-glass-greeting { background:none; border:0; box-shadow:none; backdrop-filter:none; -webkit-backdrop-filter:none; padding:0; margin:0 0 .15rem 0;
  font-family:'Poppins', system-ui, sans-serif; font-size:1.25rem; font-weight:600; letter-spacing:-.01em; color:#14231d; }
.st-key-model-widget .st-key-an-msgs .an-glass-greeting .sub { font-size:1rem; font-weight:400; color:#5b6a64; margin-top:.2rem; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] { padding:0; gap:.55rem; align-items:flex-start; background:transparent; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { flex:0 1 auto; width:auto; max-width:82%; padding:.6rem .9rem .55rem .9rem;
  background:#f1f4f3 !important; border:0 !important; box-shadow:none !important; backdrop-filter:none !important; -webkit-backdrop-filter:none !important; border-radius:18px 18px 18px 6px; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] p,
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] li { font-size:1rem; line-height:1.55; color:#1b2a24; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:not(:has(.an-m-patient)) [data-testid="stChatMessageContent"] { margin-left:0 !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] { background:#2d7558 !important; border-radius:18px 18px 6px 18px; max-width:78%; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] p { color:#fff; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) .an-meta, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) .an-meta b { color:rgba(255,255,255,.78); }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) [data-testid="stChatMessageContent"] { background:#fbf1e8 !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-system) [data-testid="stChatMessageContent"] { background:transparent !important; border:1px dashed #d5ddd9 !important; margin:0 auto; max-width:90%; border-radius:12px; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] { width:28px; height:28px; min-width:28px; border-radius:50%; border:0; background:rgba(45,117,88,.12); margin-top:2px; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] [data-testid="stIconMaterial"] { font-size:1rem; }
.st-key-model-widget .st-key-an-msgs .an-meta { font-size:.75rem; margin-bottom:.15rem; }
.st-key-model-widget .st-key-an-msgs .an-typing { min-height:1.4rem; }
/* composer: one rounded field with the send button inside; the history icon (empty chat only) sits inside it, bottom-left */
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer { flex:none !important; position:relative; padding:.6rem 1rem 1rem 1rem; gap:0; background:transparent; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] { background:transparent !important; border:0 !important; box-shadow:none !important; border-radius:24px; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] > div { background:#fff !important; border:1px solid #d9e1dd !important; border-radius:24px !important; corner-shape:round !important;
  min-height:54px !important; height:auto !important; padding:.35rem 3.4rem .35rem 1rem !important; align-items:flex-end;
  box-shadow:0 1px 2px rgba(20,35,29,.05), 0 6px 18px rgba(20,35,29,.06) !important; backdrop-filter:none !important; -webkit-backdrop-filter:none !important;
  transition:border-color .15s ease, box-shadow .15s ease; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] > div:focus-within { border-color:#2d7558 !important;
  box-shadow:0 0 0 3px rgba(45,117,88,.16), 0 6px 18px rgba(20,35,29,.06) !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer:has([class*="st-key-continue_previous"]) [data-testid="stChatInput"] > div { padding-left:2.85rem !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] textarea { font-size:1rem !important; line-height:1.5; min-height:0; padding:.55rem 0 .5rem 0 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] > div > div:has(> [data-testid="stChatInputSubmitButton"]) { position:absolute !important; right:8px !important; bottom:8px !important; top:auto !important; height:36px !important; width:36px; margin:0 !important; padding:0 !important; display:flex; align-items:center; justify-content:center; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"] { width:36px; height:36px; min-width:36px; border-radius:50%; margin:0 !important; padding:0 !important;
  align-self:center; background:#2d7558 !important; color:#fff !important; transition:background .15s ease; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"]:hover:not(:disabled) { background:#245f47 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"]:disabled { background:#e9eeec !important; color:#9aa7a1 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"] svg { width:18px; height:18px; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [class*="st-key-continue_previous"] { position:absolute; left:calc(1rem + 9px); bottom:calc(1rem + 10px); width:auto !important; z-index:5; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [class*="st-key-continue_previous"] button { width:34px; height:34px; min-height:34px; border-radius:50%;
  background:transparent !important; border:0 !important; box-shadow:none !important; color:#7a8882 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [class*="st-key-continue_previous"] button:hover { background:#eef2f0 !important; color:#2d7558 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [class*="st-key-continue_previous"] button [data-testid="stIconMaterial"] { font-size:1.2rem; }
/* Service Journey panel */
.st-key-journey-panel { flex:none !important; height:calc(var(--wh) - var(--hh)) !important; overflow-y:auto; overscroll-behavior:contain; background:#f6f8f7; border-left:1px solid #e7ecea;
  padding:1.25rem 1.4rem 1.5rem 1.4rem; scrollbar-width:thin; scrollbar-color:rgba(20,35,29,.18) transparent; }
.an-anchor { display:none; }
.an-jp-item.go { cursor:pointer; border-radius:10px; margin-left:-.5rem; margin-right:-.5rem; padding:.2rem .5rem; transition:background .15s ease; outline:none; }
.an-jp-item.go::before { left:calc(-1.35rem - 6px + .5rem); top:.5rem; }
.an-jp-item.go:hover, .an-jp-item.go:focus-visible { background:rgba(45,117,88,.1); }
.an-jp-item.go:hover .an-jp-name { color:#2d7558; }
[data-testid="stChatMessage"].an-flash { background:rgba(45,117,88,.12) !important; border-radius:16px; transition:background .4s ease; }
.an-jp-h { font-family:'Poppins', system-ui, sans-serif; font-size:1rem; font-weight:600; color:#14231d; margin:0 0 1.1rem 0; letter-spacing:-.005em; }
.an-jp { position:relative; margin-left:.45rem; padding-left:1.35rem; border-left:2px solid #dfe6e2; }
.an-jp-item { position:relative; margin-bottom:1rem; animation:an-jpin .25s ease both; }
@keyframes an-jpin { from { opacity:0; transform:translateY(4px); } to { opacity:1; transform:none; } }
.an-jp-item:last-child { margin-bottom:0; }
.an-jp-item::before { content:""; position:absolute; left:calc(-1.35rem - 6px); top:.3rem; width:10px; height:10px; border-radius:50%; background:#c5cfca; border:2px solid #f6f8f7; }
.an-jp-item.step { margin-left:.9rem; margin-bottom:.8rem; }
.an-jp-item.step::before { left:calc(-2.25rem - 4px); top:1.55rem; width:6px; height:6px; border:0; background:#d1d9d5; }
.an-jp-item.current::before { background:#2d7558; box-shadow:0 0 0 4px rgba(45,117,88,.18); }
.an-jp-kind { font-size:.7rem; font-weight:600; text-transform:uppercase; letter-spacing:.06em; color:#8a9791; line-height:1.2; margin-bottom:.2rem; }
.an-jp-name { font-size:1rem; color:#14231d; font-weight:600; display:flex; align-items:center; gap:.5rem; line-height:1.35; }
.an-jp-item.step .an-jp-name { font-size:.94rem; font-weight:400; color:#2a3631; }
.an-jp-name svg { flex:none; width:24px; height:24px; padding:4px; border-radius:7px; background:#fff; border:1px solid #e1e8e4; color:#4a5a54; }
.an-jp-empty { font-size:.85rem; color:#8a9791; margin-top:.4rem; }
"""


BRANDS = ["Alder Valley Health", "Kestrel Medical", "Brightwater Hospitals", "Sunridge Care", "Maple & Finch Clinics", "Cobalt Children's",
          "Riverbend Health", "Orchard Heart Institute"]
STATS = [("2.4M", "patient conversations handled"), ("8 sec", "median first response"), ("62%", "fewer repeat-the-story calls"), ("91%", "handoffs resolved the same day")]
TOPICS = [("Appointments", 34), ("Billing", 22), ("Insurance", 18), ("Reports and tests", 14), ("Discharge and follow-up", 12)]
FEATURES = [("1", "One point of contact", "Patients and families ask once, in English or Hindi. AskNone answers from the record or brings in the right person.",
             "<b>Patient:</b> Is the insurance approved yet?<br><b>AskNone:</b> Still pending. The insurance desk expects an update by 12:30 PM."),
            ("2", "Remembers, so nobody repeats themselves", "Appointments, documents and preferences carry from one conversation to the next, without keeping clinical details.",
             "<b>AskNone:</b> Hey Aditi, I can see your cardiology appointment on Monday. Want to move it?"),
            ("3", "Hands over with the full story", "When a person needs to step in, they get the summary and the whole conversation, and the patient never has to start again.",
             "<b>Handoff:</b> Billing team · full transcript attached · reply due today"),
            ("4", "Books against real availability", "Offers a free slot with the right doctor and books it when the patient says yes, with no double booking.",
             "<b>AskNone:</b> Dr. Rao has Mon 9:00 AM free. Shall I book it?")]
QUOTES = [("We stopped hearing \u201cI already told your colleague\u201d. Families feel looked after from the first message.", "Maya Collins", "Head of Patient Experience, Alder Valley Health"),
          ("The handoff summary alone saved our billing desk hours every week. Staff start every call with the context.", "Daniel Osei", "Revenue Cycle Lead, Kestrel Medical"),
          ("It says plainly what it can't do and sends those questions to a person. That honesty is why our doctors trusted it.", "Dr. Priya Nambiar", "Medical Director, Brightwater Hospitals")]
SAFETY = [("No medical advice", "Clinical questions always go to a doctor or nurse."), ("Emergency first", "Danger signs get an instruction before anything else."),
          ("People stay accountable", "Every handoff has a named owner and an audit trail."), ("Only approved content", "Plans and instructions are shown after a doctor approves them.")]


def _lp_html(name: str = "", full_name: str = "") -> tuple:
    """(top, rest): top = nav + video hero (the collapsed chat card is placed over it, so it scrolls with the hero); rest = the sections below."""
    logos = "".join(f"<span>{html.escape(b)}</span>" for b in BRANDS)
    stats = "".join(f"<div class='an-lp-stat'><b>{n}</b><span>{html.escape(t)}</span></div>" for n, t in STATS)
    bars = "".join(f"<div class='an-lp-barrow'><span>{html.escape(t)}</span><div class='an-lp-bar'><i style='width:{v * 2.6:.0f}%'></i></div><span>{v}%</span></div>" for t, v in TOPICS)
    feats = "".join(f"<div class='an-lp-card'><div class='ic'>{i}</div><h3>{html.escape(t)}</h3><p>{html.escape(d)}</p><div class='an-lp-mockchat'>{m}</div></div>" for i, t, d, m in FEATURES)
    quotes = "".join(f"<div class='an-lp-quote'><p>\u201c{html.escape(q)}\u201d</p><cite><b>{html.escape(n)}</b>{html.escape(r)}</cite></div>" for q, n, r in QUOTES)
    safe = "".join(f"<div><b>{html.escape(t)}</b>{html.escape(d)}</div>" for t, d in SAFETY)
    video = ("<video class='an-lp-video' autoplay muted loop playsinline preload='auto' disablepictureinpicture poster='/app/static/asknone-hero-poster.jpg'>"
             "<source src='/app/static/asknone-hero.mp4?v=mime2' type='video/mp4'><source src='/app/static/asknone-hero.webm?v=mime2' type='video/webm'></video>")
    welcome = f"<div class='an-lp-eyebrow'>Welcome back, {html.escape(name)}</div>" if name else "<div class='an-lp-eyebrow'>AI concierge for hospitals</div>"
    return ("<div class='an-landing'></div><div class='an-lp'>"
            "<div class='an-lp-nav'><div class='an-lp-brand'><div class='an-ax'>Ax</div>AskNone</div>"
            "<div class='an-lp-links'><span>Product</span><span>Industries</span><span>Customers</span><span>Company</span></div>"
            f"<div class='an-lp-navr'><span class='an-lp-user'>{html.escape(full_name) if full_name else 'Sign in'}</span><span class='an-btn'>Book a demo</span></div></div>"
            f"<div class='an-lp-hero'>{video}<div class='an-lp-scrim'></div><div class='an-lp-hero-inner'>{welcome}"
            "<h1>One point of contact for every patient</h1>"
            "<p>AskNone is the AI concierge hospitals use to answer patients and families, remember where they left off, and hand over to the right person with the full story.</p>"
            "<div class='an-lp-cta'><span class='an-btn green'>Book a demo</span><span class='an-btn light'>See how it works</span></div></div></div></div>",
            "<div class='an-lp'>"
            f"<div class='an-lp-logos'><small>Trusted by care teams at</small><div class='an-lp-logorow'>{logos}</div></div>"
            "<div class='an-lp-mock'>Mock customers and figures for this demonstration.</div>"
            f"<div class='an-lp-band'><div class='an-lp-sec' id='insights'><h2>What care teams see with AskNone</h2>"
            "<p class='lead'>Faster first answers, fewer repeated stories, and handoffs that land with the context attached.</p>"
            f"<div class='an-lp-stats'>{stats}</div>"
            f"<div class='an-lp-two'><div><h2 style='font-size:1.5rem'>What patients ask about</h2><p class='lead' style='margin:0'>Most messages are about practical questions that a coordinator can answer from the record, so doctors and nurses are asked only what needs them.</p></div>"
            f"<div class='an-lp-bars'><h4>Share of patient messages (sample deployment)</h4>{bars}</div></div>"
            "<div class='an-lp-note'>Illustrative figures from a mock deployment, not real customer data.</div></div></div>"
            f"<div class='an-lp-sec'><h2>How AskNone works</h2><p class='lead'>Four ideas that make a hospital feel like it has one memory.</p><div class='an-lp-grid4'>{feats}</div></div>"
            f"<div class='an-lp-sec' style='padding-top:1rem'><h2>What hospitals say</h2><p class='lead'>Fictional quotes for this demo.</p><div class='an-lp-quotes'>{quotes}</div></div>"
            f"<div class='an-lp-sec' style='padding-top:1rem'><h2>Safe by design</h2><p class='lead'>AskNone coordinates. It never replaces a clinician.</p><div class='an-lp-safe'>{safe}</div></div>"
            "<div class='an-lp-final'><h2>Give every patient one place to start</h2><p>See AskNone with your own appointments, billing and discharge flows.</p><span class='an-btn'>Book a demo</span></div>"
            "<div class='an-lp-foot'><div><div class='an-lp-brand' style='margin-bottom:.8rem'><div class='an-ax'>Ax</div>AskNone</div>The AI concierge for hospitals.</div>"
            "<div><h5>Product</h5><span>Concierge</span><span>Handoffs</span><span>Scheduling</span></div>"
            "<div><h5>Industries</h5><span>Hospitals</span><span>Clinics</span><span>Diagnostics</span></div>"
            "<div><h5>Company</h5><span>About</span><span>Customers</span><span>Contact</span></div></div>"
            "<div class='an-lp-legal'>Demo only: AskNone is a prototype. Customers, quotes and figures are fictional, patients are synthetic, and no real hospital systems are connected.</div></div>")


# Keeps the hero video playing whatever the visitor does. The zero-height components.html iframe is same-origin, so it installs
# ONE controller into the parent page (window.parent), where it lives for the whole browser session, independent of this
# iframe being re-created on reruns. The controller: forces muted/playsinline as DOM properties (React does not reflect
# `muted`, and strict autoplay policies need it), plays on load and again whenever anything pauses it, restarts the loop
# by hand if `loop` is lost, retries on the first click/key/touch if a browser insists on a gesture, re-plays when the tab
# becomes visible again, and if React ever replaces the <video> node it carries the playback position over to the new one.
VIDEO_CONTROLLER = r"""
(function (w) {
  if (w.__anHeroVideo) return; var d = w.document, S = w.__anHeroVideo = {t: 0, node: null, plays: 0};
  function play(v) { if (!v || !v.isConnected || !v.paused) return; var p; try { p = v.play(); } catch (e) {} if (p && p.then) p.then(function () { S.plays++; }, function () {}); }
  function own(v) {
    v.muted = true; v.defaultMuted = true; v.loop = true; v.autoplay = true; v.playsInline = true;
    v.setAttribute('muted', ''); v.setAttribute('playsinline', ''); v.setAttribute('webkit-playsinline', '');
    if (v.__an) return; v.__an = 1;
    if (S.node && S.node !== v && S.t > 0) {           // React replaced the node: continue where the old one was
      var t0 = S.t, seek = function () { try { if (v.currentTime < t0 && t0 < (v.duration || 1e9)) v.currentTime = t0; } catch (e) {} };
      v.readyState >= 1 ? seek() : v.addEventListener('loadedmetadata', seek, {once: true});
    }
    S.node = v;
    v.addEventListener('timeupdate', function () { if (S.node === v) S.t = v.currentTime; });
    v.addEventListener('pause', function () { if (!d.hidden) setTimeout(function () { play(v); }, 60); });
    v.addEventListener('ended', function () { try { v.currentTime = 0; } catch (e) {} play(v); });
    ['loadeddata', 'canplay', 'stalled', 'suspend'].forEach(function (ev) { v.addEventListener(ev, function () { play(v); }); });
    if (v.readyState === 0 && v.networkState !== 2) { try { v.load(); } catch (e) {} }
  }
  function tick() { var vs = d.querySelectorAll('video.an-lp-video'); for (var i = 0; i < vs.length; i++) { own(vs[i]); play(vs[i]); } }
  S.tick = tick; tick(); w.setInterval(tick, 500);
  try { new w.MutationObserver(tick).observe(d.body, {childList: true, subtree: true}); } catch (e) {}
  ['pointerdown', 'click', 'touchstart', 'keydown', 'scroll', 'wheel'].forEach(function (ev) { d.addEventListener(ev, tick, {capture: true, passive: true}); });
  d.addEventListener('visibilitychange', tick); w.addEventListener('focus', tick); w.addEventListener('pageshow', tick);
})(window);
"""
VIDEO_NUDGE = ("<script>(function () { var w; try { w = window.parent; void w.document; } catch (e) { return; }"
               " if (w.__anHeroVideo) { w.__anHeroVideo.tick(); return; }"
               " try { w.eval(" + __import__("json").dumps(VIDEO_CONTROLLER) + "); } catch (e) {} })();</script>")

# Keeps the widget's message list scrolled to the latest message. Installed ONCE into the parent page (a components.html iframe
# with unchanged content is not re-run on reruns, so a one-shot script would miss new messages). It follows new content while
# the reader is near the bottom, leaves them alone if they scrolled up to read, and always jumps down when they send.
CHAT_SCROLLER = r"""
(function (w) {
  if (w.__anChatScroll) return; var d = w.document, S = w.__anChatScroll = {el: null, h: 0, stick: true, force: false};
  function box() { return d.querySelector('.st-key-model-widget .st-key-an-msgs'); }
  function tick() {
    var e = box(); if (!e) { S.el = null; return; }
    if (e !== S.el) { S.el = e; S.stick = true; S.h = 0; e.setAttribute('role', 'log'); e.setAttribute('aria-label', 'Conversation'); e.addEventListener('scroll', function () {
      S.stick = e.scrollHeight - e.scrollTop - e.clientHeight < 120; }, {passive: true}); }
    if (e.scrollHeight !== S.h || S.force) {
      if (S.stick || S.force) e.scrollTop = e.scrollHeight;
      S.h = e.scrollHeight; S.force = false; S.stick = S.stick || e.scrollHeight - e.scrollTop - e.clientHeight < 120;
    }
  }
  function sending(ev) {
    var t = ev.target; if (!t || !t.closest || !t.closest('.st-key-model-widget .st-key-an-composer')) return;
    if (ev.type === 'click' ? t.closest('[data-testid="stChatInputSubmitButton"]') : (ev.key === 'Enter' && !ev.shiftKey)) { S.force = true; S.stick = true; }
  }
  function jump(ev) {   // a journey title in the side panel scrolls the chat back to where that topic began
    var t = ev.target, it = t && t.closest && t.closest('.an-jp-item.go'); if (!it) return;
    if (ev.type === 'keydown' && ev.key !== 'Enter' && ev.key !== ' ') return;
    var e = box(); if (!e) return; ev.preventDefault(); var id = it.getAttribute('data-mid'); S.stick = false;
    if (id === 'top') { e.scrollTo({top: 0, behavior: 'smooth'}); return; }
    var a = e.querySelector('.an-anchor[data-mid="' + id + '"]'); if (!a) return;
    var m = a.closest('[data-testid="stChatMessage"]') || a;
    e.scrollTo({top: Math.max(0, m.getBoundingClientRect().top - e.getBoundingClientRect().top + e.scrollTop - 12), behavior: 'smooth'});
    m.classList.add('an-flash'); w.setTimeout(function () { m.classList.remove('an-flash'); }, 1600);
  }
  d.addEventListener('click', jump, true); d.addEventListener('keydown', jump, true);
  d.addEventListener('keydown', sending, true); d.addEventListener('click', sending, true);
  w.setInterval(tick, 200); try { new w.MutationObserver(tick).observe(d.body, {childList: true, subtree: true}); } catch (e) {}
  tick();
})(window);
"""
CHAT_SCROLL_NUDGE = ("<script>(function () { var w; try { w = window.parent; void w.document; } catch (e) { return; }"
                     " if (!w.__anChatScroll) { try { w.eval(" + __import__("json").dumps(CHAT_SCROLLER) + "); } catch (e) {} } })();</script>")


# ?embed=true&widget=1: the chat window fills the iframe edge to edge; the host page owns open/close, so minimise and full screen go.
EMBED_CSS = """<style>
.st-key-model-widget { right:0 !important; bottom:0 !important; left:0 !important; top:0 !important; width:100vw !important; height:100vh !important;
  min-height:0 !important; max-height:none !important; border-radius:0 !important; box-shadow:none !important; animation:none !important; }
.st-key-model-widget:has(.st-key-an-split-chat) { --wh:100vh; }
.st-key-widget_expand, .st-key-widget_close { display:none !important; }
</style>"""

# ?widget=1 (not glass): the card is light but Streamlit's pinned dark theme gives white text, which vanished on it. The landing page
# colours its text through the page wrapper that the embed skips, so set dark text on the card here. No comments or blank lines inside.
EMBED_LIGHT_CSS = """<style>
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"] { display:none !important; }
.st-key-model-widget { color:#1a2e26; padding-top:1.2rem !important; }
.st-key-model-widget p, .st-key-model-widget li, .st-key-model-widget label, .st-key-model-widget textarea, .st-key-model-widget [data-testid="stCaptionContainer"] p { color:#1a2e26; }
.st-key-model-widget [data-testid="stCaptionContainer"] p { color:#5b6b64; }
.st-key-model-widget textarea::placeholder { color:#5b6b64 !important; opacity:1 !important; }
.st-key-model-widget:has(.st-key-an-split-chat) { padding-top:0 !important; }
.st-key-model-widget:has(.st-key-an-split-chat) .st-key-an-composer { padding-bottom:14px !important; }
.st-key-an-split-head .an-wtitle { transform:translateY(-7px); }
.st-key-an-split-head [data-testid="stPopover"] button { background:#fff !important; color:#1a2e26 !important; border:1px solid rgba(20,35,29,.15) !important; box-shadow:none !important; }
.st-key-an-split-head [data-testid="stPopover"] button p, .st-key-an-split-head [data-testid="stPopover"] button span { color:#1a2e26 !important; }
@media (max-width: 640px) { .st-key-an-split-head [data-testid="stHorizontalBlock"] { flex-direction:row !important; flex-wrap:nowrap !important; gap:.4rem !important; align-items:center !important; } .st-key-an-split-head [data-testid="stColumn"] { min-width:0 !important; width:auto !important; flex:0 0 auto !important; } .st-key-an-split-head [data-testid="stColumn"]:first-child { flex:1 1 auto !important; } }
</style>"""


# ?widget=glass (no /* */ comments and no blank lines in the CSS below: st.markdown mangles them): the website's panel supplies the frosted frame, header and background, so the chat draws on a transparent canvas.
# The chat + Service Journey split (signed in with &patient=, or the website's DemoPal panel as a new visitor) gets the same treatment: no header row, tinted glass surfaces.
EMBED_GLASS_CSS = """<style>
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stMainBlockContainer"], [data-testid="stHeader"] { background:transparent !important; }
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"] { display:none !important; }
.st-key-model-widget { background:transparent !important; backdrop-filter:none !important; -webkit-backdrop-filter:none !important; border:0 !important; padding:.2rem 1.1rem 1rem 1.1rem !important; }
.st-key-model-widget [data-testid="stHorizontalBlock"]:has(.an-wtitle) { display:none; }
.st-key-model-widget { gap:.35rem !important; padding-top:0 !important; }
.st-key-model-widget:has(.st-key-an-split-chat) { padding:0 !important; gap:0 !important; --hh:0px; }
.st-key-model-widget .st-key-an-split-head { display:none !important; }
.st-key-model-widget:has(.st-key-an-split-chat) p, .st-key-model-widget:has(.st-key-an-split-chat) li, .st-key-model-widget:has(.st-key-an-split-chat) textarea, .st-key-model-widget:has(.st-key-an-split-chat) .an-meta, .st-key-model-widget:has(.st-key-an-split-chat) .an-jp-name { font-family:'Helvetica Neue', Arial, sans-serif !important; }
.st-key-model-widget .st-key-an-msgs, .st-key-model-widget .st-key-journey-panel { scrollbar-color:rgba(255,255,255,.3) transparent; }
.st-key-model-widget .st-key-an-msgs .an-glass-greeting { font-family:Georgia, 'Times New Roman', serif; font-weight:400; font-size:1.7rem; letter-spacing:-.02em; color:#fff; text-shadow:0 1px 10px rgba(10,30,20,.3); }
.st-key-model-widget .st-key-an-msgs .an-glass-greeting .sub { font-family:'Helvetica Neue', Arial, sans-serif; color:rgba(255,255,255,.9); }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] { background:rgba(10,32,24,.34) !important; border:1px solid rgba(255,255,255,.2) !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] p, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] li { color:#fff; }
.st-key-model-widget .st-key-an-msgs .an-meta, .st-key-model-widget .st-key-an-msgs .an-meta b { color:rgba(255,255,255,.8); }
.st-key-model-widget .st-key-an-msgs [data-testid="stCaptionContainer"] p { color:rgba(255,255,255,.8) !important; font-size:.74rem; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] { background:rgba(255,253,254,.92) !important; border-color:rgba(255,255,255,.9) !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) [data-testid="stChatMessageContent"] { background:rgba(251,241,232,.92) !important; border-color:rgba(255,255,255,.9) !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) [data-testid="stChatMessageContent"] p, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) [data-testid="stChatMessageContent"] p, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) [data-testid="stChatMessageContent"] li { color:#1f4234; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) .an-meta, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-patient) .an-meta b, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) .an-meta, .st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-human) .an-meta b { color:#3f5a4e; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"]:has(.an-m-system) [data-testid="stChatMessageContent"] { background:rgba(10,32,24,.22) !important; border:1px dashed rgba(255,255,255,.45) !important; }
.st-key-model-widget .st-key-an-msgs [data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] { background:rgba(255,255,255,.16); border:1px solid rgba(255,255,255,.3); color:#fff; }
.st-key-model-widget .st-key-an-msgs .an-typing { background:rgba(10,32,24,.34); border-color:rgba(255,255,255,.2); }
.st-key-model-widget .st-key-an-msgs .an-typing i { background:rgba(255,255,255,.85); }
.st-key-model-widget .st-key-an-msgs .an-typing-label { color:rgba(255,255,255,.85); }
.st-key-model-widget [data-testid="stChatMessage"].an-flash { background:rgba(255,255,255,.14) !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] > div { background:rgba(255,253,254,.92) !important; border-color:rgba(255,255,255,.9) !important; box-shadow:inset 0 1px 0 #fff, 0 10px 30px rgba(10,30,20,.22) !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] > div:focus-within { border-color:#fff !important; box-shadow:0 0 0 3px rgba(201,245,223,.6), 0 10px 30px rgba(10,30,20,.22) !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] textarea { color:#1f4234 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInput"] textarea::placeholder { color:#4a5a54 !important; opacity:1 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"] { background:#3d7d65 !important; }
.st-key-model-widget .st-key-an-split-chat .st-key-an-composer [data-testid="stChatInputSubmitButton"]:hover:not(:disabled) { background:#2f6450 !important; }
.st-key-model-widget .st-key-journey-panel { background:rgba(10,32,24,.3) !important; border-left:1px solid rgba(255,255,255,.18) !important; }
.st-key-journey-panel .an-jp-h { font-family:Georgia, 'Times New Roman', serif; font-weight:400; font-size:1.3rem; letter-spacing:-.01em; color:#fff; }
.st-key-journey-panel .an-jp { border-left-color:rgba(255,255,255,.3); }
.st-key-journey-panel .an-jp-kind { color:rgba(255,255,255,.75); }
.st-key-journey-panel .an-jp-name, .st-key-journey-panel .an-jp-item.go:hover .an-jp-name { color:#fff; }
.st-key-journey-panel .an-jp-item.step .an-jp-name { color:rgba(255,255,255,.92); }
.st-key-journey-panel .an-jp-empty { color:rgba(255,255,255,.75); }
.st-key-journey-panel .an-jp-item::before { background:rgba(255,255,255,.5); border-color:transparent; }
.st-key-journey-panel .an-jp-item.step::before { background:rgba(255,255,255,.4); }
.st-key-journey-panel .an-jp-item.current::before { background:#c9f5df; box-shadow:0 0 0 4px rgba(201,245,223,.25); }
.st-key-journey-panel .an-jp-name svg { background:rgba(255,255,255,.14); border-color:rgba(255,255,255,.3); color:#fff; }
.st-key-journey-panel .an-jp-item.go:hover, .st-key-journey-panel .an-jp-item.go:focus-visible { background:rgba(255,255,255,.12); }
.st-key-journey-panel .an-jp-item.go:focus-visible { outline:2px solid #fff; outline-offset:2px; }
@media (max-width:640px) { .st-key-model-widget:has(.st-key-journey-panel) { overflow-y:auto !important; } .st-key-model-widget .st-key-an-split-chat { height:calc(100vh - 3.5rem) !important; } .st-key-model-widget .st-key-an-msgs { overscroll-behavior:auto; } .st-key-model-widget .st-key-journey-panel { height:auto !important; border-left:0 !important; border-top:1px solid rgba(255,255,255,.18) !important; } }
</style>"""

# The website's DemoPal panel shows this app in a cross-origin frame, so Escape pressed in the chat never reaches the site: pass it up.
# The listener is replaced (not added again) on every rerun.
ESC_TO_SITE = ("<script>try { var d = window.parent.document; if (d.__anEsc) d.removeEventListener('keydown', d.__anEsc);"
               " d.__anEsc = function (e) { if (e.key === 'Escape') window.top.postMessage('asknone:escape', '*'); };"
               " d.addEventListener('keydown', d.__anEsc); } catch (e) {}</script>")


def render(store, patient, ensure_conversation, send, go_fullscreen, sign_out, sign_in, embed=False, chat_first=False, on_control=None) -> None:
    """store: the signed-in patient's PatientScope (None for a visitor). patient: that patient's record, from the scope."""
    st.markdown(f"<style>@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@300;400;500;600;700&display=swap'); {CSS}</style>", unsafe_allow_html=True)
    is_open = st.session_state.get("widget_open", False)
    if embed:       # inside the company site's iframe: the chat window fills the frame; no hero, demo bar, expand or minimise
        st.markdown(EMBED_CSS + (EMBED_GLASS_CSS if embed == "glass" else EMBED_LIGHT_CSS), unsafe_allow_html=True)
        if embed == "glass":
            components.html(ESC_TO_SITE, height=0)
        is_open = True
    else:
        with st.container(key="demo-bar"):
            control = on_control if patient is None else None      # presenter only, and never inside a patient session
            c1, *c0, c2 = st.columns([4, 1, 1] if control else [5, 1], vertical_alignment="center")
            who = (f"Demo only · signed in as <b>{html.escape(patient['name'])}</b>"
                   + (f" · <b>{html.escape(auth_settings.DEMO_NOTICE)}</b>" if auth_settings.is_demo() else "") if patient
                   else "Demo only · browsing as a visitor (no patient records)")
            c1.markdown(f"<div class='an-lp-signed'>{who}</div>", unsafe_allow_html=True)
            if patient and c2.button("Sign out", key="sign_out", width="stretch"):
                sign_out()
            if not patient and c2.button("Sign in", key="sign_in", width="stretch"):
                sign_in()
            if control and c0[0].button("Demo control", key="open_demo_control", width="stretch"):
                control()
            feedback.render("landing", "landing")
        top, rest = _lp_html(first_name(patient) if patient else "", patient["name"] if patient else "")
        with st.container(key="lp-top"):          # nav + video hero; the collapsed chat card sits over the video and scrolls with it
            st.markdown(top, unsafe_allow_html=True)
            components.html(VIDEO_NUDGE, height=0)        # makes sure the hero video autoplays (muted) in strict browsers
            if not is_open:
                with st.container(key="model-widget-collapsed"):
                    label = f"**Hey {html.escape(first_name(patient))}!**" if patient else "**Hey there!**"
                    if st.button(label, key="widget_open_btn"):
                        st.session_state["widget_open"] = True
                        st.rerun()
                    st.markdown(tips_html(widget_lines(store, patient), f"Hey {first_name(patient)}!" if patient else "Hey there!"), unsafe_allow_html=True)       # rotating suggestions + speaking visualizer overlay
        st.markdown(rest, unsafe_allow_html=True)
    if not is_open:
        return

    # signed-in customers, and new visitors in the website's glass panel, get chat + service journey by default
    split_chat = bool(patient) or embed == "glass"
    split = split_chat and st.session_state.get("widget_journey", True)
    with st.container(key="model-widget"):
        # split_chat: keyed header + chat column in both layouts (with/without the journey panel), so the window has a fixed height
        # and the composer can be pinned to the bottom of the chat column. Elsewhere the visitor widget keeps its own simple layout.
        with st.container(key="an-split-head") if split_chat else st.container():
            t, b0, b1, b2 = st.columns(([24, 1.6, 1.6, 1.6] if split else [9, 1.6, 1.6, 1.6]) if split_chat else [5, 1, 1, 1],
                                       vertical_alignment="center")
            t.markdown("<div class='an-wtitle'><span class='an-wmark'>Ax</span>AskNone</div>", unsafe_allow_html=True)
            if patient and b0.button(" ", key="widget_journey_toggle", icon=":material/route:",
                                     help="Hide the service journey" if split else "Show the service journey"):
                st.session_state["widget_journey"] = not split
                st.rerun()
            if chat_first:
                with b1:
                    feedback.render("chat_first", "chat_first", compact=True)
            if chat_first:       # the pilot's chat-only page has no demo bar, so sign-out lives in the chat header (b1 is hidden in embeds)
                if patient and b2.button(" ", key="widget_signout", icon=":material/logout:", help="Sign out"):
                    sign_out()
                if not patient and b2.button(" ", key="widget_signin", icon=":material/login:", help="Sign in as a patient"):
                    sign_in()
            if b1.button(" ", key="widget_expand", icon=":material/open_in_full:", help="Open full screen"):
                go_fullscreen()
            if b2.button(" ", key="widget_close", icon=":material/remove:", help="Minimise"):
                st.session_state["widget_open"] = False
                st.rerun()
        left, right = st.columns([1.55, 1], gap="small") if split else (st.container(), None)
        with left:
            with st.container(key="an-split-chat") if split_chat else st.container():
                if patient:
                    conv_id, conv = ensure_conversation()
                    with st.container(key="concierge"):
                        concierge.render(store, patient, conv_id, conv.get("role") or "patient", conv.get("speaker_name"), send,
                                         simple=True, plain=True)
                else:       # same "concierge" wrapper as above, so the theme's glass chat rules style the visitor too
                    with st.container(key="concierge") if split_chat else st.container():
                        visitor_widget.render(compact=True, split=split_chat, on_sign_in=sign_in)
        # keep the newest message in view (only the message list scrolls; the composer stays put). A new visitor's intro is taller
        # than a phone's message list, so it starts at the greeting: the scroller is installed once that chat has begun.
        if split_chat and (patient or len(st.session_state.get(visitor_widget.KEY, [])) > 1):
            components.html(CHAT_SCROLL_NUDGE, height=0)
        if right is not None:
            with right:
                if patient:
                    journey_panel.render(store, conv_id)
                else:       # a visitor has no conversation in the store: the journey comes from this session's chat
                    journey_panel.render(store, None, build_visitor_trace(st.session_state.get(visitor_widget.KEY, [])))
