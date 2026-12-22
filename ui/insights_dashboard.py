"""Insights (ADR-017): the hospital administrator's view of how well AskNone is coordinating requests.

Renders only what StaffScope.insights / StaffScope.ask_insights return (ops.view): aggregates, never patient records, message
text or individual requests. The page is light (theme.LIGHT_SCOPE swaps the tokens while `.st-key-insights` is on screen).
Tables and cards are HTML (st.dataframe draws on a canvas that ignores the light tokens); every value is escaped.
"""
import html
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from asknone_hospital import insights as ins
from asknone_hospital import insights_ask, llm_client
from asknone_hospital.insights import fmt_minutes, fmt_pct, plural

# Categorical slots 1-2 of the validated reference palette (light surface); text never wears a series colour.
SERIES = {"Requests raised": "#257de0", "Resolutions recorded": "#f47230"}
ONE = "#257de0"
INK, INK2, MUTED, LINE = "#1d2420", "#454d48", "#646b66", "rgba(30,38,34,.09)"
PRESETS = {"Last 7 days": 7, "Last 14 days": 14, "Last 30 days": 30, "Last 90 days": 90, "This month": None, "Custom range": None}
GRAN_LABEL = {"day": "Daily", "week": "Weekly", "month": "Monthly"}
NA = "Not available"

CSS = """
<style>
.st-key-insights { font-family:var(--an-font-body); color:var(--an-text); }
.st-key-insights .ins-head { margin:.2rem 0 .9rem 0; }
.st-key-insights [data-testid="stBaseButton-primaryFormSubmit"], .st-key-insights [data-testid="stBaseButton-primaryFormSubmit"] p { color:#fff !important; }
.st-key-insights :is(.st-key-ins_example, .st-key-ins_explore) button { background:var(--an-surface) !important; color:var(--an-text-2) !important; border:1px solid var(--an-line-strong) !important; }
.st-key-insights :is(.st-key-ins_example, .st-key-ins_explore) button:hover { border-color:var(--an-accent) !important; color:var(--an-text) !important; }
.st-key-insights :is(.st-key-ins_example, .st-key-ins_explore) button p { color:inherit !important; font-size:.8rem; }
.st-key-insights .st-key-ins_explore button[kind$="Active"] { background:var(--an-accent-soft, #fdecea) !important; border-color:var(--an-accent) !important; color:var(--an-text) !important; }
.st-key-insights .ins-eyebrow { text-transform:uppercase; letter-spacing:.13em; font-size:.68rem; color:var(--an-accent); font-weight:600; }
.st-key-insights .ins-title { font-family:var(--an-font-display); font-weight:400; font-size:1.9rem; letter-spacing:-.015em; margin:.1rem 0 0 0; color:var(--an-text); }
.st-key-insights .ins-meta { font-size:.78rem; color:var(--an-muted); line-height:1.5; margin-top:.45rem; }
.st-key-insights .ins-meta .ins-chip { margin-right:.5rem; }
.st-key-insights .ins-chip { display:inline-block; border:1px solid var(--an-line-strong); border-radius:999px; padding:.18rem .6rem; font-size:.75rem; color:var(--an-text-2); background:var(--an-surface); }
.st-key-insights .ins-card { background:var(--an-surface); border:1px solid var(--an-line); border-radius:14px; padding:1rem 1.15rem; box-shadow:0 1px 2px rgba(30,38,34,.04); margin-bottom:.9rem; }
.st-key-insights .ins-card h4 { font-size:.82rem; font-weight:600; color:var(--an-text-2); margin:0 0 .55rem 0; letter-spacing:.01em; font-family:var(--an-font-body); }
.st-key-insights .ins-summary p { margin:.15rem 0; color:var(--an-text); font-size:.93rem; line-height:1.55; }
.st-key-insights .ins-kpis { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:.7rem; margin-bottom:.9rem; }
.st-key-insights .ins-kpi { background:var(--an-surface); border:1px solid var(--an-line); border-radius:12px; padding:.8rem .95rem; min-height:104px; }
.st-key-insights .ins-kpi .k { font-size:.76rem; color:var(--an-muted); font-weight:500; display:flex; justify-content:space-between; gap:.4rem; }
.st-key-insights .ins-kpi .k abbr { text-decoration:none; cursor:help; border:1px solid var(--an-line-strong); border-radius:50%; width:15px; height:15px;
  display:inline-grid; place-items:center; font-size:.62rem; color:var(--an-muted); flex:none; }
.st-key-insights .ins-kpi .v { font-size:1.65rem; font-weight:500; color:var(--an-text); letter-spacing:-.01em; margin-top:.25rem; font-variant-numeric:tabular-nums; }
.st-key-insights .ins-kpi .v.na { font-size:1rem; color:var(--an-muted); font-weight:500; margin-top:.55rem; }
.st-key-insights .ins-kpi .s { font-size:.74rem; color:var(--an-muted); margin-top:.2rem; line-height:1.35; }
.st-key-insights table.ins-t { width:100%; border-collapse:collapse; font-size:.84rem; font-variant-numeric:tabular-nums; }
.st-key-insights table.ins-t th { text-align:left; font-weight:600; color:var(--an-muted); font-size:.72rem; text-transform:uppercase; letter-spacing:.06em;
  padding:.45rem .5rem; border-bottom:1px solid var(--an-line-strong); white-space:nowrap; }
.st-key-insights table.ins-t td { padding:.5rem .5rem; border-bottom:1px solid var(--an-line); color:var(--an-text); vertical-align:middle; }
.st-key-insights table.ins-t td.num, .st-key-insights table.ins-t th.num { text-align:right; }
.st-key-insights table.ins-t td small { color:var(--an-muted); font-size:.74rem; }
.st-key-insights .ins-bar { height:6px; border-radius:3px; background:var(--an-line); overflow:hidden; min-width:60px; }
.st-key-insights .ins-bar > span { display:block; height:100%; background:#257de0; border-radius:3px; }
.st-key-insights .ins-note { font-size:.78rem; color:var(--an-muted); line-height:1.5; margin:.35rem 0 0 0; }
.st-key-insights .ins-answer { border-left:3px solid var(--an-accent); padding:.15rem 0 .15rem .85rem; margin:.4rem 0 .6rem 0; font-size:.95rem; line-height:1.55; }
.st-key-insights .ins-tag { font-size:.7rem; font-weight:600; letter-spacing:.06em; text-transform:uppercase; color:var(--an-muted); }
.st-key-insights .ins-tag.ai { color:var(--an-accent); }
.st-key-insights [data-testid="stVerticalBlockBorderWrapper"] { background:var(--an-surface); border-color:var(--an-line) !important; border-radius:14px; }
.st-key-insights [data-testid="stForm"] { background:var(--an-surface); border:1px solid var(--an-line-strong); border-radius:14px; }
@media (max-width: 900px) { .st-key-insights .ins-kpis { grid-template-columns:repeat(2, minmax(0,1fr)); } }
@media (max-width: 520px) { .st-key-insights .ins-kpis { grid-template-columns:1fr; } .st-key-insights table.ins-t { font-size:.78rem; } }
</style>
"""


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def _avg(stats) -> str:
    return fmt_minutes(stats["mean_min"]) if stats["n"] else NA


# ------------------------------------------------------------------------------------------------ filters
def _filters(staff, now) -> ins.Filters:
    today = ins.local_day(now)
    teams = list(staff.hospital.teams)
    c = st.columns([1.2, 1.2, 1.2, 1.25, 1.0, 1.0])
    preset = c[0].selectbox("Reporting period", list(PRESETS), index=1, key="ins_period")
    team = c[1].selectbox("Team (first routed to)", ["All teams"] + sorted(teams), key="ins_team")
    if preset == "Custom range":
        rng = st.date_input("From – to (hospital days)", value=(today - timedelta(days=13), today), max_value=today, key="ins_range")
        start, end = (rng[0], rng[1]) if isinstance(rng, (tuple, list)) and len(rng) == 2 else (today - timedelta(days=13), today)
    elif preset == "This month":
        start, end = today.replace(day=1), today
    else:
        start, end = today - timedelta(days=PRESETS[preset] - 1), today
    cat = c[2].selectbox("Request category", ["All categories"] + list(ins.CATEGORIES), key="ins_cat")
    status = c[3].selectbox("Status (now)", list(ins.STATUS_FILTERS), format_func=ins.STATUS_FILTERS.get, key="ins_status")
    prio = c[4].selectbox("Urgency (now)", ["All", *ins.PRIORITIES], format_func=lambda p: p.title(), key="ins_prio",
                          help="The request's current priority. Escalation raises NORMAL to HIGH and a reopened request becomes HIGH.")
    days = (end - start).days + 1
    grans = [g for g, d in ins.GRANULARITIES.items() if days >= d]
    gran = c[5].selectbox("Aggregation", grans, format_func=GRAN_LABEL.get, key="ins_gran",
                          help="Weekly needs a period of at least 14 days, monthly at least 60.")
    return ins.Filters(start=start, end=end, team=None if team == "All teams" else team,
                       category=None if cat == "All categories" else cat, status=status,
                       priority=None if prio == "All" else prio, granularity=gran or "day")


# ------------------------------------------------------------------------------------------------ sections
def _header(r):
    p = r["period"]
    st.markdown(
        f"<div class='ins-head'><div><div class='ins-eyebrow'>Insights</div><div class='ins-title'>How requests are being coordinated</div></div>"
        f"<div class='ins-meta'><span class='ins-chip'>{esc(r['hospital']['name'])}</span>"
        f"{esc(p['start'])} to {esc(p['end'])} ({esc(r['display_tz'])}) · computed {esc(r['computed_at'][:16].replace('T', ' '))} UTC on the "
        f"coordination clock</div></div>", unsafe_allow_html=True)


def _ask(staff, f):
    enabled = llm_client.enabled()
    with st.form("ins_ask_form", clear_on_submit=False, border=True):
        c = st.columns([6, 1])
        q = c[0].text_input("Ask a question about these figures", key="ins_q", max_chars=insights_ask.MAX_QUESTION,
                            placeholder="e.g. Which department has the highest pending workload?", label_visibility="collapsed")
        asked = c[1].form_submit_button("Ask", type="primary", width="stretch")
    pick = st.pills("Examples", insights_ask.EXAMPLES, key="ins_example", label_visibility="collapsed")
    question = q if asked else (pick if pick and pick != st.session_state.get("ins_last_pick") else None)
    if pick:
        st.session_state["ins_last_pick"] = pick
    if question:
        with st.spinner("Reading the figures…"):
            st.session_state["ins_answer"] = staff.ask_insights(question, f)
    res = st.session_state.get("ins_answer")
    if not res:
        st.caption("Answers come from the aggregated figures on this page (no patient records or message text). "
                   + ("Claude phrases the answer; every number it uses is checked against the figures." if enabled else
                      "AI analysis is off in this deployment: answers are computed directly from the metrics."))
        return
    if res["source"] == "ai":
        tag = "<span class='ins-tag ai'>AI answer · Claude, checked against the figures below</span>"
    elif res["source"] in ("refused", "unanswerable"):
        tag = "<span class='ins-tag'>Not answered</span>"
    else:
        reason = {"off": "AI analysis is off in this deployment", "unavailable": "AI analysis is temporarily unavailable",
                  "rejected": "the AI answer did not match the figures and was discarded"}.get(res["ai"], "")
        tag = f"<span class='ins-tag'>Computed from the metrics (no AI){' · ' + esc(reason) if reason else ''}</span>"
    period = res.get("period") or {}
    ptxt = (f"{esc(period.get('label') or 'Reporting period')}: {esc(period.get('start'))} to {esc(period.get('end'))} "
            f"({esc(period.get('timezone'))})") if period else ""
    filt = res.get("filters") or {}
    st.markdown(f"<div class='ins-card'><div>{tag}</div><div style='font-size:.82rem;color:var(--an-muted);margin-top:.2rem'>"
                f"Q: {esc(res['question'])}</div><div class='ins-answer'>{esc(res['answer'])}</div>"
                f"<div class='ins-note'>{ptxt}{' · filters: ' + esc(', '.join(f'{k} = {v}' for k, v in filt.items())) if filt else ''}"
                f"{' · ' + esc(res['note']) if res.get('note') else ''}</div>"
                + (_table(["Supporting figure", "Value"], [[esc(x["label"]), esc(x["value"])] for x in res["facts"]], num=(1,))
                   if res["facts"] else "") + "</div>", unsafe_allow_html=True)


def _summary(r):
    st.markdown("<div class='ins-card ins-summary'><h4>Summary</h4>" + "".join(f"<p>{esc(s)}</p>" for s in r["summary"])
                + "<div class='ins-note'>Each statement is computed from the figures below; none states a cause.</div></div>",
                unsafe_allow_html=True)


def _kpi(label, value, sub, tip, na=False):
    return (f"<div class='ins-kpi'><div class='k'><span>{esc(label)}</span><abbr title='{esc(tip)}'>i</abbr></div>"
            f"<div class='v{' na' if na else ''}'>{esc(value)}</div><div class='s'>{esc(sub)}</div></div>")


def _kpis(r):
    k, D = r["kpis"], ins.DEFINITIONS
    ch = r["volume_change"]
    prev = r["period"]["previous"]
    vol_sub = (f"{'+' if ch >= 0 else '−'}{fmt_pct(abs(ch))} vs previous {r['period']['days']} days ({prev['requests']})" if ch is not None
               else "No comparable previous period in the record" if not prev["covered"]
               else f"Previous period too small to compare ({prev['requests']})")
    acc, frs, res = k["time_to_accept"], k["time_to_first_response"], k["time_to_resolve"]
    sla, esc_ = k["sla"], k["escalation"]
    cards = [
        _kpi("Total requests", k["total"], vol_sub, D["total"]),
        _kpi("Open requests", k["open"], f"{k['never_accepted_open']} not yet accepted by anyone", D["open"]),
        _kpi("Resolved", k["resolved"], f"{k['awaiting_confirmation']} awaiting family confirmation", D["resolved"]),
        _kpi("Avg time to staff acceptance", _avg(acc), f"median {fmt_minutes(acc['median_min'])} · {plural(acc['n'], 'request')}" if acc["n"]
             else "No request was accepted in this selection", D["time_to_accept"], na=not acc["n"]),
        _kpi("Avg time to first staff reply", _avg(frs), f"median {fmt_minutes(frs['median_min'])} · {plural(frs['n'], 'request')}" if frs["n"]
             else "No staff reply recorded in this selection", D["time_to_first_response"], na=not frs["n"]),
        _kpi("Avg resolution time", _avg(res), f"median {fmt_minutes(res['median_min'])} · {plural(res['n'], 'request')}" if res["n"]
             else "No request is resolved in this selection", D["time_to_resolve"], na=not res["n"]),
        _kpi("SLA breach rate", fmt_pct(sla["rate"]) if sla["eligible"] else NA,
             f"{sla['breached']} of {sla['eligible']} past their due time · {sla['not_yet_due']} not yet due" if sla["eligible"]
             else "No request has reached its due time yet", D["sla"], na=not sla["eligible"]),
        _kpi("Escalation rate", fmt_pct(esc_["rate"]) if esc_["of"] else NA,
             f"{esc_['escalated']} of {esc_['of']} up the chain · {esc_['backup_moves']} moved to a backup" if esc_["of"]
             else "No requests in this selection", D["escalation"], na=not esc_["of"]),
    ]
    st.markdown("<div class='ins-kpis'>" + "".join(cards) + "</div>", unsafe_allow_html=True)


def _table(head, rows, num=()) -> str:
    h = "".join(f"<th class='{'num' if i in num else ''}'>{esc(x)}</th>" for i, x in enumerate(head))
    b = "".join("<tr>" + "".join(f"<td class='{'num' if i in num else ''}'>{c}</td>" for i, c in enumerate(row)) + "</tr>" for row in rows)
    return f"<table class='ins-t'><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def _chart_frame(r) -> pd.DataFrame:
    df = pd.DataFrame(r["trends"]["rows"])
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["start"], utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["period"] = df["bucket"] + df["partial"].map({True: " (incomplete period)", False: ""})
    return df


def _solid_and_dashed(df):
    """Complete periods draw solid; the segment into an incomplete period (today, or a cut week or month) is dashed."""
    done = df[~df["partial"]]
    tail = df.iloc[max(0, len(done) - 1):] if df["partial"].any() else df.iloc[0:0]
    return done, tail


def _style(chart, title):
    return (chart.properties(title=alt.TitleParams(title, anchor="start", fontSize=13, fontWeight=600, color=INK2, offset=10))
            .configure(background="transparent", font="Inter, system-ui, sans-serif")
            .configure_view(stroke=None)
            .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=LINE, domainColor=LINE, tickColor=LINE, labelFontSize=11,
                            titleFontSize=11, titleFontWeight=500)
            .configure_legend(labelColor=INK2, titleColor=MUTED, orient="top", direction="horizontal", labelFontSize=11, symbolStrokeWidth=2))


def _x(gran):
    fmt = "%d %b" if gran == "day" else "%d %b" if gran == "week" else "%b %Y"
    return alt.X("date:T", title=None, axis=alt.Axis(format=fmt, labelAngle=0, labelOverlap="greedy", labelSeparation=10, tickCount=7))


def _lines(df, gran):
    def melt(d):
        m = d.melt(id_vars=["date", "period"], value_vars=["raised", "resolutions"], var_name="series", value_name="count")
        m["series"] = m["series"].map({"raised": "Requests raised", "resolutions": "Resolutions recorded"})
        return m
    done, tail = _solid_and_dashed(df)
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    color = alt.Color("series:N", title=None, scale=alt.Scale(domain=list(SERIES), range=list(SERIES.values())))
    y = alt.Y("count:Q", title="Requests", axis=alt.Axis(tickMinStep=1))
    lines = alt.Chart(melt(done)).mark_line(strokeWidth=2).encode(x=_x(gran), y=y, color=color)
    dashed = alt.Chart(melt(tail)).mark_line(strokeWidth=2, strokeDash=[4, 4]).encode(x=_x(gran), y=y, color=color)
    pts = alt.Chart(melt(df)).mark_point(size=60, filled=True).encode(
        x=_x(gran), y="count:Q", color=color, opacity=alt.condition(hover, alt.value(1), alt.value(0)))
    rule = alt.Chart(df).mark_rule(color=MUTED, strokeWidth=1).encode(
        x=_x(gran), opacity=alt.condition(hover, alt.value(.5), alt.value(0)),
        tooltip=[alt.Tooltip("period:N", title="Period"), alt.Tooltip("raised:Q", title="Requests raised"),
                 alt.Tooltip("resolutions:Q", title="Resolutions recorded")]).add_params(hover)
    return _style(alt.layer(lines, dashed, pts, rule).properties(height=230), "Requests raised and resolutions recorded")


def _single(df, gran, field, title, ytitle, kind="line"):
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    enc = dict(x=_x(gran), y=alt.Y(f"{field}:Q", title=ytitle, axis=alt.Axis(tickMinStep=1)),
               tooltip=[alt.Tooltip("period:N", title="Period"), alt.Tooltip(f"{field}:Q", title=ytitle)])
    if kind == "bar":                                   # an incomplete period's bar is lighter
        mark = alt.Chart(df).mark_bar(color=ONE, cornerRadiusTopLeft=3, cornerRadiusTopRight=3, size=12 if gran == "day" else 28)
        mark = mark.encode(opacity=alt.condition("datum.partial", alt.value(.4), alt.value(1)), **enc)
        return _style(mark.properties(height=200), title)
    done, tail = _solid_and_dashed(df)
    area = alt.Chart(df).mark_area(color=ONE, opacity=.10).encode(**enc)
    line = alt.Chart(done).mark_line(color=ONE, strokeWidth=2).encode(**enc)
    dashed = alt.Chart(tail).mark_line(color=ONE, strokeWidth=2, strokeDash=[4, 4]).encode(**enc)
    pts = alt.Chart(df).mark_point(color=ONE, filled=True, size=60).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)), **enc).add_params(hover)
    return _style(alt.layer(area, line, dashed, pts).properties(height=200), title)


def _trends(r):
    df = _chart_frame(r)
    gran = r["trends"]["granularity"]
    if df.empty or (df[["raised", "resolutions", "open_at_end", "first_breaches"]].sum().sum() == 0):
        st.markdown("<div class='ins-card'><h4>Trends</h4><div class='ins-note'>No request activity in this period for the selected "
                    "filters. Nothing is drawn rather than a flat line of zeros.</div></div>", unsafe_allow_html=True)
        return
    c = st.columns([1.35, 1])
    with c[0].container(border=True):
        st.altair_chart(_lines(df, gran), theme=None, width="stretch")
        partial = (" A dashed segment leads to an incomplete period (still running, or cut by the date range); its count is not "
                   "comparable with a full one.") if df["partial"].any() else ""
        st.caption(f"{GRAN_LABEL[gran]} · requests raised in each period, and resolutions recorded in it (a request resolved again after "
                   f"a reopen counts each time).{partial}")
    with c[1].container(border=True):
        st.altair_chart(_single(df, gran, "open_at_end", "Open requests at the end of each period", "Open"), theme=None, width="stretch")
        st.caption("Rebuilt from each request's history (raised, resolved, reopened); the last point is now.")
    with st.container(border=True):
        st.altair_chart(_single(df, gran, "first_breaches", "Requests first breaching an SLA", "Breached", kind="bar"), theme=None,
                        width="stretch")
        st.caption("Each request is counted once, in the period of its first breach (later escalation ticks are not counted again).")


def _spark(values, w=96, h=22) -> str:
    if not values or max(values) == 0:
        return f"<svg width='{w}' height='{h}' aria-hidden='true'></svg>"
    n, top = len(values), max(values)
    step = w / max(1, n - 1)
    pts = " ".join(f"{i * step:.1f},{h - 2 - (v / top) * (h - 4):.1f}" for i, v in enumerate(values))
    return (f"<svg width='{w}' height='{h}' viewBox='0 0 {w} {h}' role='img' aria-label='daily requests'>"
            f"<polyline points='{pts}' fill='none' stroke='{ONE}' stroke-width='1.6' stroke-linejoin='round' stroke-linecap='round'/></svg>")


def _categories(r):
    rows = r["categories"]
    if not rows:
        st.markdown("<div class='ins-card'><h4>Top request categories</h4><div class='ins-note'>No requests in this period.</div></div>",
                    unsafe_allow_html=True)
        return
    body = []
    for c in rows:
        change = ("—" if c["change"] is None else f"{'+' if c['change'] >= 0 else '−'}{fmt_pct(abs(c['change']))}")
        body.append([esc(c["category"]), f"{c['count']}", esc(fmt_pct(c["share"])), esc(change), _spark(c["daily"])])
    prev = r["period"]["previous"]
    note = ("Change compares with the previous equal period; '—' means it had fewer than "
            f"{ins.MIN_COMPARABLE} requests of that category." if prev["covered"] else
            "Change is not shown: the record does not cover the whole previous equal period.")
    st.markdown("<div class='ins-card'><h4>Top request categories</h4>"
                + _table(["Category", "Requests", "Share", "Change", "Daily"], body, num=(1, 2, 3))
                + f"<div class='ins-note'>Categories come from the request type AskNone routed, never from message text. {esc(note)}</div></div>",
                unsafe_allow_html=True)


def _teams(staff, r):
    rows = r["teams"]
    if not rows:
        st.markdown("<div class='ins-card'><h4>Department performance</h4><div class='ins-note'>No team received or holds a request "
                    "for this selection.</div></div>", unsafe_allow_html=True)
        return
    top = max(t["incoming"] for t in rows) or 1
    body = []
    for t in rows:
        acc, res = t["time_to_accept"], t["time_to_resolve"]
        body.append([
            esc(t["team"]) + (" <small>(escalation chain)</small>" if t["in_escalation_chain"] else ""),
            f"{t['incoming']}<br><small>{esc(fmt_pct(t['share']) if t['share'] is not None else '')}</small>",
            f"<div class='ins-bar' title='{t['incoming']} raised'><span style='width:{100 * t['incoming'] / top:.0f}%'></span></div>",
            f"{t['open_now']}<br><small>{t['open_unaccepted_now']} not accepted</small>" if t["open_now"] else "0",
            f"{esc(_avg(acc))}<br><small>n={acc['n']} · target {esc(t['accept_target'] or 'not set')}</small>",
            f"{esc(_avg(res))}<br><small>n={res['n']} · target {esc(t['resolve_target'] or 'not set')}</small>",
            (f"{t['sla_breached']} of {t['sla_eligible']}<br><small>{esc(fmt_pct(t['breach_rate']))}</small>" if t["sla_eligible"] else NA),
            f"{t['escalated']}",
        ])
    st.markdown("<div class='ins-card'><h4>Department performance</h4>"
                + _table(["Team", "Raised", "Workload", "Open now", "Avg acceptance", "Avg resolution", "SLA breaches", "Escalated"], body,
                         num=(1, 3, 6, 7))
                + f"<div class='ins-note'>{esc(ins.DEFINITIONS['team'])} Teams work to different SLA targets and volumes, so compare a breach "
                  "rate with its target and its number of requests. No team score or ranking is computed.</div></div>", unsafe_allow_html=True)
    names = [t["team"] for t in rows]
    pick = st.selectbox("Team detail", ["Choose a team…"] + names, key="ins_team_detail")
    if pick in names:
        t = next(x for x in rows if x["team"] == pick)
        cats = [[esc(c), f"{n}"] for c, n in t["categories"].items()] or [["No requests raised in the period", ""]]
        st.markdown(f"<div class='ins-card'><h4>{esc(pick)}: requests raised by category</h4>{_table(['Category', 'Requests'], cats, num=(1,))}"
                    f"<div class='ins-note'>Aggregated only. Individual requests are handled in the Staff console, where access follows "
                    f"the person's team and role.</div></div>", unsafe_allow_html=True)


EXPLORE = {"SLA breaches": "sla_breaches", "Escalations": "escalations", "Open requests": "open",
           "Awaiting family confirmation": "awaiting_confirmation", "Reopened": "reopened"}


def _explore(r):
    with st.container(border=True):
        st.markdown("<h4 style='font-size:.82rem;font-weight:600;color:var(--an-text-2);margin:0'>Explore a figure</h4>", unsafe_allow_html=True)
        pick = st.segmented_control("Breakdown", list(EXPLORE), default="SLA breaches", key="ins_explore", label_visibility="collapsed")
        key = EXPLORE.get(pick or "SLA breaches")
        rows = r["breakdowns"][key]
        extra = ""
        if key == "sla_breaches":
            k = r["breakdowns"]["sla_breach_kinds"]
            extra = f"{k['accept']} breached before anyone accepted; {k['resolve']} breached after acceptance (resolution SLA)."
        elif key == "open":
            extra = "Open by current status: " + (", ".join(f"{s.replace('_', ' ').lower()} {n}" for s, n in
                                                              r["breakdowns"]["open_by_status"].items()) or "none") + "."
        st.markdown((_table(["Team (first routed to)", "Category", "Requests"], [[esc(x["team"]), esc(x["category"]), f"{x['count']}"]
                                                                               for x in rows], num=(2,))
                     if rows else "<div class='ins-note'>None in this selection.</div>")
                    + (f"<div class='ins-note'>{esc(extra)}</div>" if extra else "")
                    + "<div class='ins-note'>Counts by team and category only: no patient, request or staff detail.</div>",
                    unsafe_allow_html=True)


def _outcomes(r):
    o = r["outcomes"]
    cards = [
        _kpi("Family-confirmed closures", o["family_confirmed"] if o["resolved_now"] else NA,
             f"{fmt_pct(o['confirmation_rate'])} of {o['resolved_now']} resolved" if o["resolved_now"] else "No resolved requests",
             ins.DEFINITIONS["confirmation"], na=not o["resolved_now"]),
        _kpi("Awaiting family confirmation", o["awaiting_confirmation"], "Resolved by staff, not yet confirmed by the family",
             ins.DEFINITIONS["confirmation"]),
        _kpi("Reopened by the family", o["reopened"] if o["ever_resolved"] else NA,
             f"{fmt_pct(o['reopen_rate'])} of {o['ever_resolved']} resolved at least once" if o["ever_resolved"] else "Nothing resolved yet",
             ins.DEFINITIONS["reopened"], na=not o["ever_resolved"]),
        _kpi("Repeat requests absorbed", o["repeat_requests_absorbed"], "Asked again while the issue was open; not duplicated",
             ins.DEFINITIONS["repeat"]),
    ]
    st.markdown("<div class='ins-card'><h4>Resolution and family outcomes</h4><div class='ins-kpis' style='margin-bottom:0'>" + "".join(cards)
                + "</div><div class='ins-note'>A family confirmation means the family said the issue is resolved: it closes the loop "
                  "operationally. It is not a measure of satisfaction, and no satisfaction score is collected.</div></div>",
                unsafe_allow_html=True)


def _availability(r):
    a = r["data_availability"]
    by = {d["domain"]: d["requests"] for d in a["by_domain"]}
    adapter_label = {"prototype_record": "AskNone prototype record (synthetic)", "unavailable": "Not connected", "staff_entered":
                     "Provided by staff", "synthetic_ops": "Synthetic operations feed", "synthea_fhir_r4": "Synthetic FHIR R4 feed"}
    rows = [[esc(d["label"]), esc(adapter_label.get(d["adapter"], d["adapter"])), esc(d["owner_team"]),
             esc(f"{d['max_age_minutes']} min" if d["max_age_minutes"] else "no limit"), f"{d['unavailable_requests']}"] for d in a["domains"]]
    if "doctor" in by:
        rows.append([esc(ins.INFO_DOMAIN_LABEL["doctor"]), "Not a data port", "Treating team", "—", f"{by['doctor']}"])
    health = [[esc(h["domain"]), f"{h['reads']}", f"{h['available']}", f"{h['stale']}", f"{h['unavailable'] + h['staff_task']}", f"{h['failed']}"]
              for h in a["process_reads"]]
    st.markdown(
        "<div class='ins-card'><h4>Hospital information availability</h4>"
        + f"<div class='ins-note' style='margin:0 0 .5rem 0'>{a['requests_routed']} requests in this period "
          f"({esc(fmt_pct(a['share_of_requests']))}) were routed to a person because AskNone could not read the information. "
          "AskNone says so to the family rather than guessing.</div>"
        + _table(["Information", "Source at this hospital", "Owner team", "Freshness limit", "Routed requests"], rows, num=(4,))
        + "<h4 style='margin-top:1rem'>Reads through the data ports since this app process started</h4>"
        + (_table(["Domain", "Reads", "Available", "Stale", "Unavailable / staff task", "Adapter failures"], health, num=(1, 2, 3, 4, 5))
           if health else "<div class='ins-note'>No reads in this process yet.</div>")
        + "<div class='ins-note'>Read outcomes are counted in memory by this app process only: they reset on restart, cannot be filtered "
          "by date and do not include other processes. Persisting them is planned (INSIGHTS_DASHBOARD.md). Adapter failures include "
          "integration errors and invalid responses.</div></div>", unsafe_allow_html=True)


def _definitions(r):
    with st.expander("How these figures are calculated"):
        st.markdown("\n".join(f"- **{k.replace('_', ' ').capitalize()}**: {v}" for k, v in ins.DEFINITIONS.items()))
        rec = r["record"]
        st.markdown(f"Times are shown in {r['display_tz']} (hospital time); stored times are UTC. The record holds "
                    f"{rec['requests_total']} requests" + (f", the earliest raised {rec['earliest'][:10]}" if rec["earliest"] else "") + "."
                    + (f" {rec['without_history']} older requests have no lifecycle history; their figures come from their current "
                       "state only." if rec["without_history"] else "")
                    + " There is no cancelled state in AskNone; requests closed by the first prototype version (CLOSED_LEGACY) are "
                      "neither open nor resolved. Synthetic hospitals and fabricated data only; no real patient data.")


# ------------------------------------------------------------------------------------------------ entry point
def render(staff):
    """The Insights page. Permission is enforced by StaffScope (ops.view) on every read, not by hiding this page."""
    now = staff.now()
    with st.container(key="insights"):
        st.markdown(CSS, unsafe_allow_html=True)
        f = _filters(staff, now)
        try:
            r = staff.insights(f, now)
        except ins.FilterError as exc:
            st.error(str(exc))
            return
        _header(r)
        _ask(staff, f)
        _summary(r)
        _kpis(r)
        _trends(r)
        c = st.columns([1, 1])
        with c[0]:
            _categories(r)
        with c[1]:
            _explore(r)
        _teams(staff, r)
        _outcomes(r)
        _availability(r)
        _definitions(r)
