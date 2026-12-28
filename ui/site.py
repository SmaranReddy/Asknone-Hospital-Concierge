"""The hosted demo's front page (ADR-023): a hospital website laid out like maaent.com, with the AskNone chat in its bottom right corner.

The layout, colours and headings follow the hospital's site. The drawings and wording are ours: its logo, photos, videos and text are not copied.
The chat is the ordinary one: the messages, the sending and the rules are PatientScope's. This file only draws it, in the style of the
company site's DemoPal window (website/asknone-landing.html, `.dpw-*`).
"""
import base64
import html
import os
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

from asknone_hospital import sim_journey
from asknone_hospital.scheduling import IST, to_local
from ui import site_script

CHIP = "Need an OPD appointment"
WHO = {"assistant": "AskNone", "human": "Hospital team", "system": "Update"}

# ------------------------------------------------------------------------------------------------------------------------- the page
NAV = (("Home", "top"), ("About Us", "about"), ("Departments", "departments"), ("Services", "services"), ("Patient Info", "why"), ("Education", "videos"),
       ("Gallery", "stories"), ("Health Information", "special"), ("Publications", "about"), ("Blog", "videos"), ("Contact", "contact"))
SPECIAL = ("Cochlear implantation", "Bone anchored hearing aid", "Lateral skull surgery", "Laser stapedotomy", "Navigation sinus surgery", "Balloon sinuplasty")
VIDEOS = (("Understanding tinnitus", "#6a3bb5"), ("What is otosclerosis?", "#1668b8"), ("Living with an implant", "#c06a1f"), ("Looking after your ears", "#1f7f8c"),
          ("Dizziness and balance", "#b28a14"), ("Sinus trouble explained", "#a8324a"), ("Hearing tests for children", "#2f7d4a"), ("Using a nasal spray", "#5a3560"))

PAGE_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&display=swap');
.stApp:has(.mh-page) { background:#fff !important; color-scheme:light; }
.stApp:has(.mh-page) :is([data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stDecoration"], [data-testid="stStatusWidget"], [data-testid="stMainMenu"]) { display:none !important; }
.stApp:has(.mh-page) [data-testid="stMainBlockContainer"] { max-width:none !important; padding:0 !important; }
.stApp:has(.mh-page) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] { gap:0 !important; }
.stApp:has(.mh-page) [data-stale="true"] { opacity:1 !important; }
.mh-page, .mh-page * { box-sizing:border-box; }
.mh-page { font:16px/1.6 Lato, 'Helvetica Neue', Arial, sans-serif; color:#000; background:#fff; }
.mh-page h1, .mh-page h2, .mh-page h3, .mh-page h4, .mh-page p, .mh-page ul { margin:0; padding:0; color:inherit; font-family:inherit; letter-spacing:normal; }
.mh-page [id] { scroll-margin-top:60px; }
.mh-page a { color:inherit; text-decoration:none; }
.mh-page a:focus-visible, .mh-page label:focus-visible, .mh-page summary:focus-visible, .mh-page input:focus-visible ~ .arrows { outline:3px solid #f3b61f; outline-offset:2px; }
.mh-w { max-width:1200px; margin:0 auto; padding:0 20px; }
.mh-bar { background:#28328c; color:#fff; font-weight:700; font-size:15px; }
.mh-bar .mh-w { display:flex; justify-content:space-between; align-items:center; gap:18px; min-height:47px; }
.mh-bar span { margin-right:16px; white-space:nowrap; }
.mh-page img { max-width:none; border-radius:0; } .mh-i { width:15px; height:15px; display:inline-block; vertical-align:-2px; margin-right:7px; }
.mh-bar .demo { font-weight:400; font-size:13px; opacity:.85; margin:0; }
.mh-head .mh-w { display:flex; align-items:center; min-height:102px; }
.mh-logo { display:inline-block; text-align:center; line-height:1; }
.mh-logo b { display:block; font:900 38px/0.95 Lato, Arial, sans-serif; color:#d8322a; letter-spacing:1px; }
.mh-logo i { display:block; font:900 14.5px/1 Lato, Arial, sans-serif; color:#fff; background:#4aa646; padding:4px 7px; margin:3px 0; }
.mh-logo small { display:block; font:700 9.6px/1 Lato, Arial, sans-serif; color:#333; letter-spacing:.2px; }
.mh-nav { position:sticky; top:0; z-index:20; background:#28328c; color:#fff; box-shadow:0 2px 8px rgba(0,0,0,.12); }
.mh-nav .mh-w { display:flex; flex-wrap:wrap; }
.mh-nav a { padding:11px 13px; font-weight:700; font-size:15px; }
.mh-nav a:first-child, .mh-nav a:hover { background:#4aa646; }
.mh-menu { display:none; }
.mh-hero { position:relative; overflow:hidden; aspect-ratio:1250/470; background:#9ccdc1; border-bottom:1px solid #dee2e6; }
.mh-hero > input { position:absolute; opacity:0; width:1px; height:1px; }
.mh-slide { position:absolute; inset:0; opacity:0; transition:opacity .6s ease; }
.mh-slide img { object-fit:cover; width:100%; height:100%; display:block; }
#mh-s1:checked ~ .s1, #mh-s2:checked ~ .s2, #mh-s3:checked ~ .s3 { opacity:1; }
.mh-hero .arrows { position:absolute; inset:0; display:none; align-items:center; justify-content:space-between; pointer-events:none; }
#mh-s1:checked ~ .a1, #mh-s2:checked ~ .a2, #mh-s3:checked ~ .a3 { display:flex; }
.mh-hero label { pointer-events:auto; width:46px; height:46px; border-radius:50%; background:rgba(40,50,140,.55); color:#fff; display:flex; align-items:center; justify-content:center; cursor:pointer; font:900 26px/1 Lato, Arial; padding-bottom:4px; }
.mh-sec { padding:50px 0; }
.mh-page .mh-h2 { font-size:36px; line-height:1.2; font-weight:700; color:#222; }
.mh-rule { height:1px; background:#d8322a; width:274px; position:relative; margin:18px 0 26px; }
.mh-rule::after { content:""; position:absolute; left:0; top:-2px; width:32px; height:5px; background:#d8322a; }
.mh-c { text-align:center; } .mh-c .mh-rule { margin-left:auto; margin-right:auto; } .mh-c .mh-rule::after { left:50%; margin-left:-16px; }
.mh-page .mh-wel { font-size:28px; font-weight:700; } .mh-wel em { font-style:normal; font-size:34px; color:#d8322a; }
.mh-page .mh-sub { font-size:29px; font-weight:400; margin-top:22px; }
.mh-page p + p { margin-top:16px; }
.mh-page .mh-247 { font-size:24px; font-weight:700; text-align:center; margin-top:28px; }
.mh-page .mh-red { font-size:32px; font-weight:700; color:#d8322a; text-align:center; }
.mh-two { display:grid; grid-template-columns:1fr 1fr; gap:60px; padding:20px 30px 0; }
.mh-card { border:2px solid #777; border-radius:12px; box-shadow:3px 4px 6px rgba(0,0,0,.35); padding:26px; text-align:center; background:#fff; }
.mh-card img { display:inline-block; height:120px; } .mh-page .mh-card h3 { font-size:24px; color:#2d3663; font-weight:700; margin-top:10px; }
.mh-blue { background:linear-gradient(120deg,#1b0a6b 0%,#28148a 50%,#1d0a72 100%); color:#fff; }
.mh-page .mh-blue .mh-h2 { color:#fff; text-align:center; margin-bottom:14px; }
.mh-tiles { display:grid; grid-template-columns:repeat(6,1fr); gap:30px; margin-top:34px; }
.mh-tiles div { background:#fff; border:5px solid #dfe1ee; border-radius:6px; color:#155aa8; font-weight:900; font-size:13.5px; line-height:1.25; text-transform:uppercase; text-align:center; min-height:96px; display:flex; align-items:center; justify-content:center; padding:8px; }
.mh-grey { background:#f1f1f1; }
.mh-doc { display:grid; grid-template-columns:1fr 250px; gap:36px; align-items:start; }
.mh-face { background:#fff; border:1px solid #bbb; box-shadow:2px 3px 5px rgba(0,0,0,.3); text-align:center; padding-bottom:10px; }
.mh-face img { width:100%; display:block; background:#dfeaf1; } .mh-page .mh-face h3 { font-size:20px; font-weight:700; margin-top:6px; }
.mh-why { display:grid; grid-template-columns:1fr 2fr; gap:36px; align-items:center; }
.mh-page .mh-why ul { list-style:none; } .mh-page .mh-why li { padding:4px 0 4px 30px; position:relative; color:#000; }
.mh-why li::before { content:""; position:absolute; left:3px; top:10px; width:14px; height:14px; border-radius:50%; border:2px solid #111; background:radial-gradient(#111 0 3px, transparent 3.5px); }
.mh-vid { aspect-ratio:16/10; border-radius:2px; position:relative; display:flex; align-items:flex-start; padding:14px; color:#fff; font-weight:900; font-size:20px; line-height:1.2; overflow:hidden; }
.mh-vid::after { content:""; position:absolute; left:50%; top:58%; width:58px; height:40px; margin:-20px 0 0 -29px; border-radius:10px; background:#e52d27; }
.mh-vid::before { content:""; position:absolute; z-index:1; left:50%; top:58%; margin:-9px 0 0 -6px; border-left:16px solid #fff; border-top:9px solid transparent; border-bottom:9px solid transparent; }
.mh-g4 { display:grid; grid-template-columns:repeat(4,1fr); gap:16px 30px; } .mh-g3 { display:grid; grid-template-columns:repeat(3,1fr); gap:16px 30px; }
.mh-count { display:grid; grid-template-columns:repeat(4,1fr); text-align:center; font-weight:700; }
.mh-count div { border-right:5px solid #fff; padding:6px 12px; } .mh-count div:last-child { border:0; }
.mh-count b { display:block; font-size:32px; line-height:1.5; } .mh-count span { font-size:18px; }
.mh-wave { display:block; width:100%; height:60px; margin-bottom:-1px; }
.mh-foot { background:#28328c; color:#fff; padding:34px 0 16px; font-size:15px; }
.mh-fg { display:grid; grid-template-columns:1.35fr 1fr 1fr 1.2fr; gap:36px; }
.mh-page .mh-foot h3 { font-size:20px; font-weight:700; margin-bottom:14px; padding-bottom:12px; border-bottom:1px solid rgba(255,255,255,.35); }
.mh-page .mh-foot ul { list-style:none; } .mh-page .mh-foot li { color:#fff; padding:4px 0; }
.mh-foot .mh-logo { background:#fff; padding:8px 10px; margin-bottom:12px; }
.mh-copy { text-align:center; font-size:14px; margin-top:28px; opacity:.95; }
@media (max-width:1000px) { .mh-tiles { grid-template-columns:repeat(3,1fr); } .mh-g4 { grid-template-columns:1fr 1fr; } .mh-fg { grid-template-columns:1fr 1fr; } }
@media (max-width:700px) {
  .mh-bar, .mh-nav { display:none; }
  .mh-head { position:sticky; top:0; z-index:20; background:#28328c; } .mh-head .mh-w { justify-content:space-between; min-height:78px; }
  .mh-head .mh-logo { background:#fff; padding:6px 9px; } .mh-head .mh-logo b { font-size:26px; } .mh-head .mh-logo i { font-size:10.5px; } .mh-head .mh-logo small { font-size:7px; }
  .mh-menu { display:block; color:#fff; } .mh-menu summary { list-style:none; cursor:pointer; padding:12px; font-size:30px; line-height:1; } .mh-menu summary::-webkit-details-marker { display:none; }
  .mh-menu nav { position:absolute; left:0; right:0; top:100%; background:#28328c; padding:6px 0 12px; } .mh-menu nav a { display:block; padding:11px 24px; font-weight:700; border-top:1px solid rgba(255,255,255,.18); }
  .mh-sec { padding:34px 0; } .mh-page .mh-h2 { font-size:27px; } .mh-page .mh-sub { font-size:23px; }
  .mh-two, .mh-doc, .mh-why, .mh-g3, .mh-fg { grid-template-columns:1fr; gap:24px; } .mh-two { padding:16px 0 0; } .mh-face { max-width:250px; margin:0 auto; }
  .mh-tiles, .mh-count { grid-template-columns:1fr 1fr; gap:16px; } .mh-count div { border:0; } .mh-g4 { gap:12px; } .mh-vid { font-size:16px; padding:10px; } .mh-g4 .mh-vid::after, .mh-g4 .mh-vid::before { transform:scale(.75); }
}
@media (prefers-reduced-motion:reduce) { .mh-slide { transition:none; } }
</style>"""



def _img(svg: str, alt: str = "", cls: str = "") -> str:
    """A drawing as an image: st.html removes <svg> elements."""
    data = base64.b64encode(svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1).encode()).decode()
    return f'<img class="{cls}" alt="{html.escape(alt)}" src="data:image/svg+xml;base64,{data}">'


def _icon(path: str) -> str:
    return _img(f'<svg viewBox="0 0 24 24"><path fill="#fff" d="{path}"/></svg>', cls="mh-i")


PIN = _icon("M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5z")
PHONE = _icon("M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.5 11.5 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.6a1 1 0 0 1-.25 1z")
MAIL = _icon("M3 5h18a1 1 0 0 1 1 1v.6l-10 6.2L2 6.6V6a1 1 0 0 1 1-1zm19 4v9a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V9l10 6.2z")
LOGO = '<span class="mh-logo" role="img" aria-label="MAA E.N.T. Hospitals, Speech and Hearing Centre"><b>MAA</b><i>E.N.T. HOSPITALS</i><small>SPEECH &amp; HEARING CENTRE</small></span>'


def _building(x, y, w, h, wall, glass, floors, sign=""):
    """One drawn hospital block for the banner."""
    step = (h - 40) / floors
    rows = "".join(f'<rect x="{x + 14}" y="{y + 22 + i * step:.0f}" width="{w - 28}" height="{step * .56:.0f}" fill="{glass}"/>'
                   f'<path d="M{x + 14 + (w - 28) / 3:.0f} {y + 22 + i * step:.0f}v{step * .56:.0f}M{x + 14 + (w - 28) * 2 / 3:.0f} {y + 22 + i * step:.0f}v{step * .56:.0f}" stroke="{wall}" stroke-width="4"/>'
                   for i in range(floors))
    board = f'<rect x="{x + w / 2 - 34:.0f}" y="{y - 18}" width="68" height="28" fill="#fff" stroke="#ccc"/><text x="{x + w / 2:.0f}" y="{y + 3}" fill="#d8322a" font-size="19">{sign}</text>' if sign else ""
    return (f'<path d="M{x + w} {y + 10}l26 16v{h - 16}h-26z" fill="#000" opacity=".22"/><rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{wall}"/>{rows}'
            f'<rect x="{x + w / 2 - 20:.0f}" y="{y + h - 30}" width="40" height="30" fill="#33506b"/>{board}')


def _slide(n, inner):
    alt = ("Hospitals in Kolkata, Hyderabad and Navi Mumbai", "Open day and night", "Speech and hearing centre")[n - 1]
    svg = ('<svg viewBox="0 0 1250 470" preserveAspectRatio="xMidYMid slice">'
            '<rect width="1250" height="470" fill="#9ccdc1"/><path d="M80 470V140Q80 42 190 42H1068Q1178 42 1178 140V470z" fill="#fffdf8" stroke="#fbe3ae" stroke-width="14"/>'
            f'<g font-family="Lato, Arial, sans-serif" font-weight="900" text-anchor="middle">{inner}</g></svg>')
    return f'<div class="mh-slide s{n}">{_img(svg, alt)}</div>'


TITLE = ('<text x="225" y="98" font-size="17" fill="#28508c">EAR · NOSE · THROAT</text><text x="225" y="138" font-size="42" fill="#8a5a1e">E.N.T</text>'
         '<text x="225" y="162" font-size="17" fill="#28508c">HOSPITALS</text>')
SLIDES = (
    _slide(1, TITLE + '<circle cx="1040" cy="116" r="40" fill="none" stroke="#7fb0d8" stroke-width="4" stroke-dasharray="14 8"/><text x="1040" y="112" font-size="17" fill="#d8322a">SINCE</text><text x="1040" y="134" font-size="21" fill="#4aa646">2001</text>'
           + _building(300, 200, 150, 212, "#d9643a", "#8fc3e8", 5, "MAA") + _building(505, 120, 210, 292, "#f1f3f5", "#4d8fc4", 6, "MAA") + _building(775, 190, 230, 222, "#5f8fc6", "#dceaf6", 4, "MAA")
           + '<rect x="110" y="410" width="1038" height="46" fill="#fadfb4"/><g font-size="30" fill="#8a6a3a"><text x="375" y="444">KOLKATA</text><text x="610" y="444">HYDERABAD</text><text x="890" y="444">NAVI MUMBAI</text></g>'),
    _slide(2, TITLE + '<circle cx="850" cy="258" r="138" fill="#e6f2ee"/><circle cx="850" cy="258" r="104" fill="#fff" stroke="#28328c" stroke-width="10"/><path d="M850 190v70l46 30" stroke="#d8322a" stroke-width="12" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
           '<text x="420" y="270" font-size="68" fill="#28328c">24 × 7</text><text x="420" y="322" font-size="28" fill="#d8322a">We are here, day and night</text><text x="420" y="362" font-size="20" fill="#555" font-weight="700">Emergency · Outpatient · Inpatient</text>'),
    _slide(3, TITLE + '<circle cx="850" cy="258" r="138" fill="#e6f2ee"/><path d="M800 270c-14-70 20-104 60-104 46 0 70 34 62 76-8 38-40 44-44 78-3 28-30 38-50 22" stroke="#d8322a" stroke-width="13" fill="none" stroke-linecap="round"/><path d="M832 262c0-34 14-52 32-52 20 0 30 18 24 36" stroke="#d8322a" stroke-width="10" fill="none" stroke-linecap="round"/>'
           '<path d="M948 214q26 44 0 88M976 196q40 62 0 124" stroke="#4aa646" stroke-width="10" fill="none" stroke-linecap="round"/><text x="420" y="262" font-size="44" fill="#28328c">Speech &amp; Hearing</text><text x="420" y="312" font-size="44" fill="#d8322a">Centre</text>'
           '<text x="420" y="356" font-size="20" fill="#555" font-weight="700">Hearing tests, hearing aids and speech therapy</text>'),
)
FACE = _img('<svg viewBox="0 0 200 190"><path d="M20 190q6-62 80-62t80 62z" fill="#26324f"/><path d="M78 130l22 30 22-30v60H78z" fill="#fff"/><path d="M96 150h8l5 40H91z" fill="#a8324a"/>'
        '<circle cx="100" cy="78" r="42" fill="#c98f68"/><path d="M57 74q-2-50 43-50t43 50q-8-26-43-26T57 74z" fill="#1d1a19"/><path d="M62 146q-6 40 18 40M138 146q6 40-18 40" stroke="#5c6b7a" stroke-width="5" fill="none"/></svg>')
ORTHO = _img('<svg viewBox="0 0 200 110"><circle cx="34" cy="46" r="28" fill="#e8872c"/><path d="M22 60l24-28" stroke="#fff" stroke-width="9" stroke-linecap="round"/><text x="70" y="62" font-family="Lato,Arial" font-weight="900" font-size="46" fill="#d8322a">MAA</text>'
         '<rect x="4" y="74" width="190" height="28" fill="#eea23c"/><text x="99" y="95" text-anchor="middle" font-family="Lato,Arial" font-weight="900" font-size="20" fill="#fff">ORTHOPAEDICS</text></svg>')
DENTAL = _img('<svg viewBox="0 0 200 110"><path d="M12 26q10-14 22-6 12-8 22 6 6 16-6 30-2 18-8 18t-8-16q-2 16-8 16t-8-18Q6 42 12 26z" fill="none" stroke="#28508c" stroke-width="5"/><text x="70" y="62" font-family="Lato,Arial" font-weight="900" font-size="46" fill="#d8322a">MAA</text>'
          '<rect x="4" y="80" width="190" height="28" fill="#2d4a86"/><text x="99" y="101" text-anchor="middle" font-family="Lato,Arial" font-weight="900" font-size="20" fill="#fff">DENTAL CARE</text></svg>')

WAVE = _img('<svg viewBox="0 0 1200 60" preserveAspectRatio="none"><path d="M0 20Q300 70 620 34T1200 24V60H0z" fill="#e6ebf7"/></svg>', cls="mh-wave")


def page_html(today: datetime) -> str:
    links = "".join(f'<a href="#mh-{to}">{html.escape(name)}</a>' for name, to in NAV)
    arrows = "".join(f'<div class="arrows a{n}"><label for="mh-s{(n + 1) % 3 + 1}" aria-label="Previous banner">‹</label><label for="mh-s{n % 3 + 1}" aria-label="Next banner">›</label></div>' for n in (1, 2, 3))
    radios = "".join(f'<input type="radio" name="mh-slide" id="mh-s{n}" aria-label="Banner {n}"{" checked" if n == 1 else ""}>' for n in (1, 2, 3))
    tile = "".join(f"<div>{html.escape(x)}</div>" for x in SPECIAL)
    video = "".join(f'<div class="mh-vid" style="background:linear-gradient(135deg,{c},#161616)">{html.escape(t)}</div>' for t, c in VIDEOS)
    story = "".join(f'<div class="mh-vid" style="background:linear-gradient(135deg,{c},#d7e3dc)">{t}</div>' for t, c in (("Patient story 1", "#3e7f5f"), ("Patient story 2", "#4a6fa0"), ("Patient story 3", "#a0744a")))
    li = lambda *xs: "<ul>" + "".join(f"<li>{x}</li>" for x in xs) + "</ul>"
    return f"""<div class="mh-page" id="mh-top">
<div class="mh-bar"><div class="mh-w"><div><span>{PIN}Jubilee Hills, Road No:36</span><span>{PHONE}+91 9000 185 185</span></div><span class="demo">Demonstration website</span></div></div>
<div class="mh-head"><div class="mh-w">{LOGO}<details class="mh-menu"><summary aria-label="Menu">☰</summary><nav>{links}</nav></details></div></div>
<nav class="mh-nav" aria-label="Main"><div class="mh-w">{links}</div></nav>
<div class="mh-hero">{radios}{"".join(SLIDES)}{arrows}</div>
<div class="mh-sec"><div class="mh-w"><div class="mh-c"><h1 class="mh-wel">Welcome to <em>MAA E.N.T.</em></h1><p class="mh-sub">E.N.T. Super Speciality Hospital in Hyderabad</p><div class="mh-rule"></div></div>
<p>Since 2001 this hospital has looked after one thing: the ear, the nose, the throat, and the head and neck around them. Outpatient visits, hearing and speech services, surgery, intensive care and emergency care are all under one roof.</p>
<p>Surgeons, audiologists, speech therapists and sleep specialists work as one team, so a family can have a problem looked at, tested and treated without going from place to place. Patients come from Hyderabad, from other cities and from abroad.</p>
<h3 class="mh-247">“We are at your service 24/7”</h3></div></div>
<div id="mh-services" style="padding-bottom:44px"><div class="mh-w"><h2 class="mh-red">Other Services</h2><div class="mh-two"><div class="mh-card">{ORTHO}<h3>Orthopaedics</h3></div><div class="mh-card">{DENTAL}<h3>Dental Care</h3></div></div></div></div>
<div class="mh-sec mh-blue" id="mh-special"><div class="mh-w"><h2 class="mh-h2">Our Specializations</h2><p>From newborn hearing checks to complex ear and skull base surgery, with digital hearing aids fitted for children and adults.</p><div class="mh-tiles">{tile}</div></div></div>
<div class="mh-sec mh-grey" id="mh-about"><div class="mh-w mh-doc"><div><h2 class="mh-h2">About Dr. K. R. Meghanadh</h2><div class="mh-rule"></div>
<p>Dr. K. R. Meghanadh leads the hospital as Director and Head of Department. He trained in E.N.T. surgery at the Postgraduate Institute in Chandigarh and practises at the Jubilee Hills hospital.</p>
<p>His work covers sinus and skull base surgery, middle ear surgery and cochlear implants, and he teaches other E.N.T. surgeons through workshops.</p></div>
<div class="mh-face">{FACE}<h3>Dr. K. R. Meghanadh</h3><p>Director &amp; HOD<br>MS(ENT), PGI (Chandigarh)</p></div></div></div>
<div class="mh-sec" id="mh-why"><div class="mh-w mh-why"><div class="mh-vid" style="background:linear-gradient(135deg,#28328c,#4aa646)">A look inside the hospital</div><div><h2 class="mh-h2">Why families choose MAA E.N.T.</h2><div class="mh-rule"></div>
{li("One hospital for ear, nose, throat, head and neck care", "A cochlear implant programme, from the first test to speech therapy", "Navigation and laser equipment for sinus and ear surgery", "A hearing and speech centre for children and adults", "Regular workshops where E.N.T. doctors come to train", "Emergency care at any hour")}</div></div></div>
<div class="mh-sec mh-blue"><div class="mh-w mh-count"><div><b>2001</b><span>Established</span></div><div><b>100</b><span>Beds</span></div><div><b>3</b><span>Cities</span></div><div><b>24×7</b><span>Emergency Care</span></div></div></div>
<div class="mh-sec" id="mh-videos"><div class="mh-w"><div class="mh-c"><h2 class="mh-h2">What Our Specialists Say</h2><div class="mh-rule"></div></div><div class="mh-g4">{video}</div></div></div>
<div class="mh-sec" id="mh-stories" style="padding-top:0"><div class="mh-w"><div class="mh-c"><h2 class="mh-h2">Patient Testimonials</h2><div class="mh-rule"></div></div><div class="mh-g3">{story}</div></div></div>
{WAVE}
<div class="mh-foot" id="mh-contact"><div class="mh-w"><div class="mh-fg"><div>{LOGO}<p>An E.N.T. super speciality hospital in Jubilee Hills, Hyderabad, open since 2001.</p></div>
<div id="mh-departments"><h3>Departments</h3>{li("Pulmonology", "Dental Care", "Cochlear Implantation", "Otolaryngology", "Audiology Services")}</div>
<div><h3>Quick Links</h3><ul>{"".join(f'<li><a href="#mh-{to}">{html.escape(n)}</a></li>' for n, to in NAV[1:7])}</ul></div>
<div><h3>Contact Us</h3>{li(PHONE + "24x7 Available<br>+91 9000 185 185", PIN + "Plot no. 1266, Near Checkpost, Road No.36, Jubilee Hills, Hyderabad, Telangana, India – 500 033.", MAIL + "info@maaent.com")}</div></div>
<div class="mh-copy">Demonstration by AskNone. This is not the official MAA E.N.T. website. Demo date: {today:%a %d %b %Y}.</div></div></div>
</div>"""


# ------------------------------------------------------------------------------------------------------------------------- the chat window
MARK = "/app/static/site/asknone-mark.png"
ORB = f'<span class="dpw-orb"><img class="em" src="{MARK}" alt=""><span class="dpw-call" aria-hidden="true">{PHONE}</span></span>'
CHAT_CSS = """<style>
@keyframes dpwIn { from { opacity:0; transform:translateY(8px) } to { opacity:1; transform:none } }
@keyframes dpwDrift { 0%,100% { transform:translate(0,0) } 50% { transform:translate(26px,-20px) } }
.st-key-dpw-launch { position:fixed !important; right:22px; bottom:calc(22px + env(safe-area-inset-bottom,0px)); z-index:1000; width:62px !important; }
.st-key-dpw-launch button { width:62px !important; height:62px !important; min-height:62px !important; padding:0 !important; border-radius:50% !important; border:2px solid #fffdfe !important; background:#3d7d65 url('/app/static/site/asknone-mark.png') center/54% no-repeat !important; box-shadow:0 10px 30px rgba(10,30,20,.35) !important; }
.st-key-dpw-launch button p { font-size:0 !important; }
.st-key-dpw-panel { position:fixed !important; right:20px; bottom:calc(96px + env(safe-area-inset-bottom,0px)); z-index:1001; width:min(400px,calc(100vw - 32px)) !important; height:min(600px,calc(100dvh - 120px)) !important; border-radius:30px; overflow:hidden; background:#5f8f80; box-shadow:0 24px 70px rgba(10,30,20,.38); animation:dpwIn .3s ease; gap:0 !important; }
.st-key-dpw-panel, .st-key-dpw-panel * { box-sizing:border-box; font-family:"Helvetica Neue", Arial, sans-serif; }
.st-key-dpw-panel > [data-testid="stElementContainer"]:first-child { position:absolute !important; inset:0; width:100% !important; }
.dpw-bg { position:absolute; inset:0; overflow:hidden; }
.st-key-dpw-panel > [data-testid="stElementContainer"]:first-child :is(.stHtml, [data-testid="stHtml"]) { position:absolute; inset:0; }
.dpw-bg i { position:absolute; border-radius:50%; filter:blur(46px); animation:dpwDrift 16s ease-in-out infinite; }
.dpw-bg i:nth-child(1) { width:300px; height:300px; left:-90px; top:-80px; background:#86ad9f; }
.dpw-bg i:nth-child(2) { width:280px; height:280px; right:-110px; top:170px; background:#7fa3b5; animation-delay:-6s; }
.dpw-bg i:nth-child(3) { width:280px; height:260px; left:30px; bottom:-140px; background:#c4b48f; animation-delay:-11s; }
.st-key-dpw-card { position:absolute !important; inset:12px; width:auto !important; height:auto !important; display:flex !important; flex-direction:column; flex-wrap:nowrap !important; gap:0 !important; border-radius:24px; background:rgba(255,255,255,.13); border:1px solid rgba(255,255,255,.36); -webkit-backdrop-filter:blur(20px); backdrop-filter:blur(20px); overflow:hidden; color:#fff; }
.st-key-dpw-card > * { flex:0 0 auto; width:100% !important; }
.st-key-dpw-card > :has(> .st-key-dpw-log) { flex:1 1 0; min-height:0; display:flex; flex-direction:column; }
.st-key-dpw-top { display:flex !important; flex-direction:row !important; flex-wrap:nowrap !important; justify-content:space-between !important; align-items:center !important; padding:12px 12px 0; }
.st-key-dpw-top > * { width:auto !important; flex:0 0 auto !important; }
.st-key-dpw-panel button { min-width:0 !important; box-shadow:none !important; cursor:pointer; color:#fff !important; }
.st-key-dpw-panel button * { font-size:inherit !important; font-weight:inherit !important; line-height:1.2 !important; color:inherit !important; }
.st-key-dpw-top button { background:rgba(255,255,255,.14) !important; border:1px solid rgba(255,255,255,.35) !important; border-radius:999px !important; font-size:12px !important; font-weight:600 !important; min-height:32px !important; height:32px !important; padding:0 12px !important; }
.st-key-dpw_close button { width:32px !important; padding:0 !important; font-size:20px !important; }
.st-key-dpw-top .st-key-dpw_transcript_on button { background:#fff !important; color:#1f4234 !important; }
.dpw-head { display:flex; flex-direction:column; align-items:center; gap:8px; padding:4px 20px 6px; text-align:center; color:#fff; }
.dpw-orb { position:relative; display:flex; align-items:center; justify-content:center; border-radius:50%; width:76px; height:76px; background:#3d7d65; border:1.5px solid rgba(255,255,255,.55); }
.dpw-orb .em { width:54%; height:54%; object-fit:contain; display:block; }
.dpw-call { position:absolute; right:-5px; bottom:-3px; width:38%; height:38%; border-radius:50%; background:rgba(40,62,55,.78); border:1.5px solid rgba(255,255,255,.6); display:flex; align-items:center; justify-content:center; color:#fff; }
.dpw-call img { width:52%; height:52%; margin:0; }
.dpw-head b { font:400 20px Georgia, "Times New Roman", serif !important; letter-spacing:-.2px; }
.dpw-head .sub { font-size:12px; opacity:.9; }
.st-key-dpw-log { flex:1 1 0 !important; min-height:0; overflow-y:auto; display:flex !important; flex-direction:column-reverse !important; justify-content:flex-start !important; padding:8px 22px; scrollbar-color:rgba(255,255,255,.35) transparent; overscroll-behavior:contain; }
.st-key-dpw-log > * { margin:auto 0; width:100% !important; flex:0 0 auto; }
.dpw-log { display:flex; flex-direction:column; gap:16px; text-align:center; color:#fff; }
.dpw-m { overflow-wrap:anywhere; font-size:16px; line-height:1.5; font-weight:400; text-shadow:0 1px 10px rgba(20,50,40,.25); animation:dpwIn .35s ease; }
.dpw-m .who { display:block; font-size:11px; font-weight:700; letter-spacing:1.4px; text-transform:uppercase; opacity:.9; margin-bottom:8px; }
.dpw-m.human .who { color:#ffe0ad; opacity:1; }
.dpw-log.all { text-align:left; gap:10px; }
.dpw-log.all .dpw-m { font-size:14px; text-shadow:none; animation:none; padding:10px 13px; border-radius:14px; background:rgba(20,50,40,.2); max-width:88%; align-self:flex-start; }
.dpw-log.all .dpw-m.me { align-self:flex-end; background:rgba(31,66,52,.5); }
.dpw-log.all .dpw-m.human { background:rgba(120,84,20,.35); }
.dpw-log.all .dpw-m .who { margin-bottom:3px; font-size:10px; }
.st-key-dpw-chip { padding:10px 16px 6px; display:flex !important; flex-direction:row !important; flex-wrap:wrap !important; justify-content:center !important; align-items:center !important; gap:8px !important; }
.st-key-dpw-chip > * { width:auto !important; }
.st-key-dpw-chip button { font-size:13px !important; font-weight:600 !important; padding:9px 14px !important; min-height:36px !important; border-radius:999px !important; border:1px solid rgba(255,255,255,.5) !important; background:rgba(255,255,255,.16) !important; }
.st-key-dpw-chip button:hover, .st-key-dpw-top button:hover { background:rgba(255,255,255,.3) !important; }
.st-key-dpw-panel [data-testid="stForm"] { padding:8px 14px 14px !important; border:0 !important; }
.st-key-dpw-form { display:flex !important; flex-direction:row !important; flex-wrap:nowrap !important; gap:8px !important; align-items:center !important; }
.st-key-dpw-form > * { width:auto !important; flex:0 0 auto !important; } .st-key-dpw-form > :first-child { flex:1 1 0 !important; min-width:0 !important; }
.st-key-dpw-form [data-testid="stTextInputRootElement"] { height:42px !important; min-height:42px !important; border:1px solid rgba(255,255,255,.45) !important; border-radius:999px !important; background:rgba(255,255,255,.16) !important; overflow:hidden; }
.st-key-dpw-form [data-testid="stTextInputRootElement"] * { background:transparent !important; border:0 !important; }
.st-key-dpw-form [data-testid="stTextInputRootElement"]:focus-within { outline:3px solid #fff; outline-offset:1px; }
.st-key-dpw-form input { font-size:16px !important; color:#fff !important; caret-color:#fff; -webkit-text-fill-color:#fff; padding:0 16px !important; }
.st-key-dpw-form input::placeholder { color:rgba(255,255,255,.85) !important; -webkit-text-fill-color:rgba(255,255,255,.85); opacity:1; }
.st-key-dpw-form [data-testid="InputInstructions"] { display:none !important; }
.st-key-dpw-form button { background:#fff !important; color:#1f4234 !important; border:0 !important; border-radius:999px !important; font-size:14px !important; font-weight:600 !important; padding:0 18px !important; height:42px !important; min-height:42px !important; }
.st-key-dpw-panel button:focus-visible, .st-key-dpw-launch button:focus-visible { outline:3px solid #fff !important; outline-offset:2px; }
@media (max-width:520px) { .st-key-dpw-panel { right:16px; } }
@media (max-height:560px) { .st-key-dpw-panel { bottom:8px; height:calc(100dvh - 16px) !important; z-index:1002; } .dpw-head .dpw-orb { width:44px; height:44px; } }
@media (prefers-reduced-motion:reduce) { .dpw-bg i, .dpw-m, .st-key-dpw-panel { animation:none; } }
</style>"""


def _body(text: str) -> str:
    """A message as safe HTML: everything is escaped first, then the assistant's **bold**, "- " lists and line breaks are drawn."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text.strip()))
    return re.sub(r"(?m)^- ", "• ", text).replace("\n", "<br>")


def log_html(messages, transcript=False) -> str:
    """The chat. Closed transcript: everything said since the patient's last message, so a notice can never cover an urgent instruction."""
    if not transcript:
        last = max((i for i, m in enumerate(messages) if m["sender"] == "patient"), default=-1)
        messages = messages[last + 1:] or messages[last:]
    items = "".join(f'<div class="dpw-m {"me" if m["sender"] == "patient" else m["sender"]}"><span class="who">{WHO.get(m["sender"], "You")}</span>{_body(m["body"])}</div>' for m in messages)
    return f'<div class="dpw-log{" all" if transcript else ""}" role="log" aria-live="polite" aria-label="Conversation">{items}</div>'


def conversation(scope) -> str:
    """This session's own chat (ADR-025): every opening of the page starts a new one, from the recorded visit and not from old chats."""
    ref = scope.principal.session_ref
    if st.session_state.get("site_chat", ("",))[0] != ref:
        conv_id = scope.conversation_to_open(reuse_empty=False)      # two pages opened at the same moment must not share one chat
        scope.greet(conv_id)
        st.session_state["site_chat"] = (ref, conv_id)
    return st.session_state["site_chat"][1]


def render(scope, patient, send, now):
    """The page and, when open, the chat. Returns the conversation (None while closed), so the caller can watch it for staff replies."""
    st.set_page_config(page_title="MAA E.N.T. Hospitals (demonstration)")
    if os.environ.get("ASKNONE_SITE_CHAT") == "script":
        return _scripted()
    st.html(PAGE_CSS + CHAT_CSS)
    st.html(page_html(to_local(now)))
    is_open = st.session_state.get("widget_open", False)
    conv_id = conversation(scope) if is_open else None
    with st.container(key="dpw-launch"):
        if st.button("Close the chat" if is_open else "Chat with AskNone", key="dpw_toggle"):
            st.session_state["widget_open"] = not is_open
            st.rerun()
    if is_open:
        _chat(scope, patient, send, conv_id)
    return conv_id


def _heard():
    """What was tapped or typed in the scripted chat, answered before the page is drawn again."""
    got, now = st.session_state["site_widget"].say or {}, datetime.now(IST)
    if got.get("reset"):
        st.session_state["site_script"] = site_script.new(now)
    elif isinstance(got.get("text"), str):
        site_script.respond(st.session_state["site_script"], got["text"], now, [f for f in got.get("files") or [] if f in site_script.DOCS])


def _scripted():
    """The rich chat on its fixed script (ADR-027): no model, no saved conversation, real time instead of the demo clock."""
    now = datetime.now(IST)
    st.html(PAGE_CSS)
    st.html(page_html(now))
    state = st.session_state.setdefault("site_script", site_script.new(now))
    here = Path(__file__).parent
    widget = st.components.v2.component("asknone_site_chat", css=(here / "site_widget.css").read_text("utf-8"), js=(here / "site_widget.js").read_text("utf-8"))
    widget(key="site_widget", data={"id": state["id"], "msgs": state["msgs"], "hint": site_script.hint(state)}, on_say_change=_heard, height=1)


def _chat(scope, patient, send, conv_id):
    transcript = st.session_state.get("site_transcript", False)
    with st.container(key="dpw-panel"):
        st.html('<div class="dpw-bg" aria-hidden="true"><i></i><i></i><i></i></div>')
        with st.container(key="dpw-card"):
            with st.container(key="dpw-top"):
                if st.button("Transcript", key="dpw_transcript_on" if transcript else "dpw_transcript"):
                    st.session_state["site_transcript"] = not transcript
                    st.rerun()
                if st.button("×", key="dpw_close"):
                    st.session_state["widget_open"] = False
                    st.rerun()
            st.html(f'<div class="dpw-head">{ORB}<b>AskNone</b><span class="sub">AI assistant · a person from our team can join</span></div>')
            messages = scope.list_messages(conv_id)
            with st.container(key="dpw-log"):
                log = st.empty()
                log.html(log_html(messages, transcript))
            with st.container(key="dpw-chip"):
                steps = sim_journey.chips(scope.get_context(conv_id).get("journey"))      # what the patient would say next in the simulated story
                text = CHIP if not steps and st.button(CHIP, key="dpw_chip_opd") else None
                for i, step in enumerate(steps):
                    text = step if st.button(step, key=f"dpw_chip_step{i}") else text
            with st.form("dpw_form", clear_on_submit=True, border=False), st.container(key="dpw-form"):
                typed = st.text_input("Message AskNone", key="dpw_input", placeholder="Type your message", max_chars=1000, label_visibility="collapsed", autocomplete="off")
                if st.form_submit_button("Send"):
                    text = typed.strip()
            if text:
                log.html(log_html([*(messages if transcript else []), {"sender": "patient", "body": text}], transcript))
                result = send(patient, conv_id, text, None, None)
                if result:                                     # on a failure send() has shown why, and the message stays in view
                    if result.get("notice"):
                        st.toast(result["notice"])
                    st.rerun()
