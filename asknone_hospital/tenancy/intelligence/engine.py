"""A report specification -> a checked report -> a result. The only way to a figure, for the dashboard, the builder and a question alike.

    {"metrics": [...], "date_range": {"key", "first", "last"}, "group_by": ..., "filters": {dimension: [values]}, "comparison": "previous" or None,
     "visualization": ..., "sort": ...}

`validate` refuses what the catalogue does not know and what does not fit: it never drops a filter or replaces a metric. `Access` limits every metric to the
whole hospital, the person's departments, or the person's own work BEFORE anything is counted; no limit is ever taken from the specification.
"""
from collections import Counter, defaultdict
from datetime import date

from ...insights import CATEGORIES, PRIORITIES
from . import metrics, periods
from .metrics import METRICS, SMALL, TIME, UNAVAILABLE, figure

HOSPITAL, TEAM, OWN = "hospital", "team", "own"
RANK = {OWN: 1, TEAM: 2, HOSPITAL: 3}
CHARTS = ("auto", "kpi", "bar", "line", "donut", "table")
SORTS = ("auto", "name", "highest", "lowest")
MAX_METRICS, MAX_DAYS_BY_DAY, MAX_DONUT = 6, 92, 6
FILTERS = ("department", "category", "priority", "status", "employee", "doctor", "booked_via", "deadline")
PEOPLE = ("employee", "doctor")                                  # listed by name, never ranked, and their names never reach a model
KEYS = {"metrics", "date_range", "group_by", "filters", "comparison", "visualization", "sort"}
ME = "me"
TOO_FEW_BILLS = "month(s) with too few bills to show without pointing to one of them"
NOT_SHOWN = {"value": None, "n": 0, "text": "Not shown"}       # hidden is not zero


class ReportError(ValueError):
    """The specification cannot be run; the text says why, for the person who asked."""


class NoAccess(PermissionError):
    """A known metric that this person may not see."""


class Access:
    """What one signed-in person may count. Built from the server-side session only."""

    def __init__(self, principal, facts):
        can = principal.can
        self.staff_id, self.teams, self.can = principal.staff_id, frozenset(principal.teams or ()), can
        self.own = can("reports.own")
        self.workforce = can("reports.workforce")
        self.all_bills = can("patient.view_financial") and (can("patient.lookup") or can("patient.view_all"))      # as at the patient desk: who can open every bill
        self.my_doctors = frozenset(d["id"] for d in facts.doctors.values() if d["staff_id"] == self.staff_id) if self.own else frozenset()
        self.team_doctors = facts.doctors_of(self.staff_id) if can("reports.team") else frozenset()

    def level(self, m, by_employee=False, only_me=False):
        """HOSPITAL, TEAM, OWN or None. `by_employee`: the report names employees; `only_me`: it is filtered to this person."""
        can, d = self.can, m.domain
        mine = OWN if self.own and ("employee" in m.dims or ("doctor" in m.dims and self.my_doctors)) else None
        if d == "finance":
            return HOSPITAL if can("reports.finance") else None
        if d in ("staffing", "admin"):
            return HOSPITAL if can(f"reports.{d}") else None
        if d == "flow":
            return HOSPITAL if can("reports.flow") else TEAM if self.team_doctors and "doctor" in m.dims else mine
        if only_me or ((by_employee or d == "workforce") and not self.workforce):
            return mine
        return HOSPITAL if can("reports.hospital") else TEAM if can("reports.team") and self.teams and "department" in m.dims else mine

    @property
    def any(self):
        return any(self.level(m) for m in METRICS.values())

    def keep(self, m, level, item):
        """The item as this person may count it, or None."""
        if level == HOSPITAL:
            return item
        if level == TEAM:
            return item if (item.dims["doctor"] in self.team_doctors if m.domain == "flow" else item.dims["department"] in self.teams) else None
        if m.domain == "flow":
            return item if item.dims["doctor"] in self.my_doctors else None
        return item if item.dims["employee"] == self.staff_id else None

    def scope_of(self, m, spec):
        by, me = names_employees(spec), only_me(spec)
        level = self.level(m, by, me)
        return {"metric": m.id, "level": level, "teams": sorted(self.teams) if level == TEAM else [],
                "doctors": sorted(self.team_doctors) if level == TEAM and m.domain == "flow" else [], "employees": by and level != OWN, "bills": self.all_bills if m.domain == "finance" else None}

    def covers(self, stored):
        """Whether a result made under `stored` is still within what this person may see today."""
        for s in stored:
            m = METRICS.get(s["metric"])
            level = m and self.level(m, s["employees"], s["level"] == OWN)
            if not level or RANK[level] < RANK[s["level"]] or (s["level"] == TEAM and level == TEAM and not (set(s["teams"]) <= self.teams and set(s["doctors"]) <= self.team_doctors)) or (s["bills"] and not self.all_bills):
                return False
        return True


def only_me(spec):
    return spec["filters"].get("employee") == [ME]


def names_employees(spec):
    return (spec["group_by"] == "employee" or "employee" in spec["filters"]) and not only_me(spec)


# ---------------------------------------------------------------------------------------------------------------- checking
def _strings(value, what, most):
    if not isinstance(value, list) or not value or len(value) > most or not all(isinstance(v, str) and 0 < len(v) <= 120 for v in value) or len(set(value)) != len(value):
        raise ReportError(f"{what}: choose between 1 and {most} different entries")
    return list(value)


def _date(text):
    try:
        return date.fromisoformat(text) if isinstance(text, str) and len(text) == 10 else None
    except ValueError:
        return None


def options(facts, hospital):
    """The values a filter may have, {dimension: {value: name}}."""
    return {"department": {t: t for t in hospital.teams}, "category": {c: c for c in CATEGORIES}, "priority": {p: p.capitalize() for p in PRIORITIES},
            "status": {v: v for v in metrics.STATUS.values()}, "employee": {e["staff_id"]: e["display_name"] for e in facts.employees} | {metrics.NOBODY: metrics.NOBODY},
            "doctor": {d["id"]: d["name"] for d in facts.doctors.values()}, "booked_via": {v: v for v in metrics.VIA.values()}, "deadline": {v: v for v in metrics.GOALS.values()}}


def validate(spec, access, facts, hospital):
    """The specification in its one complete form, with the period resolved. Raises ReportError or NoAccess."""
    if not isinstance(spec, dict) or set(spec) - KEYS:
        raise ReportError("this is not a report specification")
    ids = _strings(spec.get("metrics"), "Metrics", MAX_METRICS)
    for i in ids:
        if i in UNAVAILABLE:
            raise ReportError(f"{UNAVAILABLE[i].name} is not available. {UNAVAILABLE[i].why}")
        if i not in METRICS:
            raise ReportError("one of the metrics does not exist")
    chosen = [METRICS[i] for i in ids]
    out = {"metrics": ids, "group_by": spec.get("group_by") or None, "comparison": spec.get("comparison") or None, "visualization": spec.get("visualization") or "auto",
           "sort": spec.get("sort") or "auto", "filters": {}}
    span = spec.get("date_range") or {}
    if not isinstance(span, dict) or set(span) - {"key", "first", "last"} or not isinstance(span.get("key"), str):
        raise ReportError("choose a period")
    try:
        period = periods.resolve(span["key"], facts.now, _date(span.get("first")), _date(span.get("last")))
    except periods.PeriodError as exc:
        raise ReportError(str(exc)) from None
    out["date_range"] = {"key": period.key, **({"first": period.first.isoformat(), "last": period.last.isoformat()} if period.key == "custom" else {})}

    dim = out["group_by"]
    if dim is not None:
        if not isinstance(dim, str) or dim not in metrics.DIMENSIONS:
            raise ReportError("unknown grouping")
        _applies(chosen, dim, "grouped by")
        if dim == "day" and period.days > MAX_DAYS_BY_DAY:
            raise ReportError(f"group by week or month for more than {MAX_DAYS_BY_DAY} days")
    filters = spec.get("filters") or {}
    if not isinstance(filters, dict):
        raise ReportError("unknown filter")
    known = options(facts, hospital) if filters else {}
    for key, values in filters.items():
        if key not in FILTERS:
            raise ReportError("unknown filter")
        values = _strings(values, metrics.DIMENSIONS[key][0], 30)
        if values != [ME] or key != "employee":
            if set(values) - set(known[key]):
                raise ReportError(f"{metrics.DIMENSIONS[key][0]}: one of the entries does not exist in this hospital")
        _applies(chosen, key, "filtered by")
        out["filters"][key] = sorted(values)
    if out["comparison"] not in (None, "previous"):
        raise ReportError("a report can be compared with the period before it")
    if out["comparison"] and all(m.basis == "now" for m in chosen):
        raise ReportError("only the present situation is recorded for this, so there is no earlier period to compare with")
    if out["visualization"] not in CHARTS or out["sort"] not in SORTS:
        raise ReportError("unknown chart or order")
    _chart_fits(out, chosen)
    if dim in PEOPLE and out["sort"] in ("highest", "lowest"):
        raise ReportError("people are listed by name: these figures are not a ranking")
    for m in chosen:
        level = access.level(m, names_employees(out), only_me(out))
        if level is None:
            if access.can("reports.team") and not access.teams and "department" in m.dims and m.domain != "staffing":
                raise NoAccess("You are not placed in a department that handles requests, or the placement is not approved yet, so there is nothing to count.")
            raise NoAccess(f"You do not have access to '{m.name}'" + (" by employee." if names_employees(out) and access.level(m) else "."))
        if level == TEAM and set(out["filters"].get("department", ())) - access.teams:
            raise NoAccess("You can see your own departments only.")
        if m.domain == "flow" and "doctor" in out["filters"] and level != HOSPITAL and set(out["filters"]["doctor"]) - (access.team_doctors if level == TEAM else access.my_doctors):
            raise NoAccess("You can see the doctors of your own departments only." if level == TEAM else "You can see your own appointments and visits only.")
        if m.domain == "finance" and not access.all_bills:        # totals of any two overlapping periods would give away the bills between them
            if not period.whole_months:
                raise ReportError("without access to single bills, billing is shown for complete calendar months only, for example last month")
            if dim not in (None, "month"):
                raise ReportError("without access to single bills, billing can be grouped by month only")
    return out, period


def _applies(chosen, dim, how):
    wrong = [m.name for m in chosen if dim not in m.dims]
    if wrong:
        raise ReportError(f"{', '.join(wrong)} cannot be {how} {metrics.DIMENSIONS[dim][0].lower()}")


def _chart_fits(spec, chosen):
    chart, dim = spec["visualization"], spec["group_by"]
    if chart == "kpi" and dim:
        raise ReportError("key figures have no grouping")
    if chart in ("bar", "line", "donut") and not dim:
        raise ReportError("choose a grouping for this chart")
    if chart == "line" and dim not in TIME:
        raise ReportError("a line chart needs a grouping by day, week or month")
    if chart == "donut" and (dim in TIME or any(m.unit not in ("count", "inr") or dim in m.overlapping for m in chosen)):
        raise ReportError("a donut chart shows parts of a whole: use it for a number or an amount in groups that do not overlap")


# ---------------------------------------------------------------------------------------------------------------- running
def _bills_ok(facts, month):
    mine = [b for b in facts.invoices if b["day"] and b["day"].replace(day=1) == month]
    few = [sum(1 for b in mine if test(b)) for test in (lambda b: b["total_inr"] > b["paid_inr"], lambda b: b["paid_inr"] > 0)]
    return len(mine) >= SMALL and not any(0 < n < SMALL for n in few)


def _count(m, p, spec, access, facts):
    """(items this person may count, what was left out)."""
    level = access.level(m, names_employees(spec), only_me(spec))
    wanted = {dim: {access.staff_id} if v == [ME] else set(v) for dim, v in spec["filters"].items()}

    def mine(i):
        return access.keep(m, level, i) is not None and all(set(i.dims[d]) & v if isinstance(i.dims[d], list) else i.dims[d] in v for d, v in wanted.items())
    found = m.find(facts, p)
    items, left = [i for i in found.items if mine(i)], Counter(why for why, i in found.left if mine(i))
    if m.domain == "finance" and not access.all_bills:
        months = {i.at.replace(day=1) for i in items}
        hidden = {x for x in months if not _bills_ok(facts, x)}
        items = [i for i in items if i.at.replace(day=1) not in hidden]
        left = left + Counter({TOO_FEW_BILLS: len(hidden)})
    return items, {k: n for k, n in left.items() if n}


def _shown(m, items, left):
    """The figure; where every bill of the period had to be hidden there is none, and that is not a zero."""
    return dict(NOT_SHOWN) if not items and left.get(TOO_FEW_BILLS) else figure(m, items)


def _align(rows, spec, earlier=()):
    """Every figure of a report has the same groups in the same order: what one of them has and another has not is 0 there, or no value for a share or an average."""
    dim, names, order = spec["group_by"], {}, metrics.DIMENSIONS[spec["group_by"]][1]
    for r in rows:
        for g in r["groups"]:
            names.setdefault(g["key"], g["label"])
    for key, label in earlier:                            # there before and gone now: a zero worth seeing
        names.setdefault(key, label)
    keys = list(names)
    if dim in PEOPLE or spec["sort"] == "name":
        keys.sort(key=lambda k: str(names[k]).lower())
    elif order and spec["sort"] == "auto":
        keys.sort(key=lambda k: order.index(k) if k in order else 99)
    elif spec["sort"] == "lowest":
        first = {g["key"]: g["value"] or 0 for g in rows[0]["groups"]}
        keys.sort(key=lambda k: first.get(k, 0))
    for r in rows:
        have = {g["key"]: g for g in r["groups"]}
        r["groups"] = [have.get(k) or {"key": k, "label": names[k], **figure(METRICS[r["id"]], [])} for k in keys]


def _slot(at, p, unit):
    d = at if isinstance(at, date) and not hasattr(at, "hour") else p.day_of(at)
    first = d if unit == "day" else d.replace(day=1) if unit == "month" else d - d.weekday() * periods.DAY
    return max(first, p.first).isoformat()


def _groups(m, p, spec, access, facts, items, names):
    """[(key, name, items)], one entry per group. A situation (basis as_of) is looked up again at the end of every day, week or month."""
    dim = spec["group_by"]
    if dim in TIME:
        out = []
        by = defaultdict(list)
        if m.basis == "period":
            for i in items:
                by[_slot(i.at, p, dim)].append(i)
        for key, label, start, stop in periods.buckets(p, dim):
            if m.basis == "as_of":
                part = periods.Period("part", p.first, p.last, start, stop, stop, p.tz)
                mine = _count(m, part, spec, access, facts)[0]
            else:
                mine = by[key]
            out.append((key, label, mine))
        return out
    by = defaultdict(list)
    for i in items:
        for key in i.dims[dim] if isinstance(i.dims[dim], list) else [i.dims[dim]]:
            by[key].append(i)
    wanted = spec["filters"].get(dim)
    if wanted and wanted != [ME]:
        by = {k: v for k, v in by.items() if k in wanted}
    order = metrics.DIMENSIONS[dim][1]
    rows = [(k, names.get(dim, {}).get(k, k), v) for k, v in by.items()]
    if order and spec["sort"] == "auto":
        return sorted(rows, key=lambda r: order.index(r[0]) if r[0] in order else 99)
    if dim in PEOPLE or spec["sort"] == "name":
        return sorted(rows, key=lambda r: str(r[1]).lower())
    up = spec["sort"] == "lowest"
    return sorted(rows, key=lambda r: ((figure(m, r[2])["value"] or 0) * (1 if up else -1), str(r[1]).lower()))


def change(m, now, before):
    """The difference to the period before, or why none is drawn."""
    a, b = now["value"], before["value"]
    if a is None or b is None:
        return {"note": "Nothing to compare in one of the two periods."}
    diff = round(a - b, 1)
    size = f"{abs(diff):g} points" if m.unit == "percent" else metrics.words(m.unit, abs(diff))
    out = {"difference": diff, "text": "No change" if not diff else f"{'+' if diff > 0 else '-'}{size}"}
    if min(now["n"], before["n"]) < SMALL:
        return {**out, "small": True, "note": f"Fewer than {SMALL} in one of the two periods: too few to speak of a trend."}
    if m.unit != "percent":
        out["percent"] = round(100 * (a - b) / b, 1) if b else None
    if m.better and a != b:
        out["good"] = (a > b) == (m.better == "up")
    return out


def run(spec, period, access, facts, hospital):
    """(result, records): the figures, and for every figure the records behind it, which stay on the server."""
    names = options(facts, hospital) if spec["group_by"] or spec["filters"] else {}
    before = periods.previous(period) if spec["comparison"] else None
    out, records, earlier, timed = [], {}, {}, spec["group_by"] in TIME
    whole = [METRICS[i].basis == "period" for i in spec["metrics"]]
    for m in (METRICS[i] for i in spec["metrics"]):
        items, left = _count(m, period, spec, access, facts)
        level = access.level(m, names_employees(spec), only_me(spec))
        row = {"id": m.id, "name": m.name, "unit": m.unit, "basis": m.basis, "average": m.average, "domain": m.domain, "total": _shown(m, items, left), "scope": level, "record": m.record,
               "left_out": [{"why": k, "n": n} for k, n in left.items()], "better": m.better,
               "about": {"definition": m.definition, "formula": m.formula, "period_by": m.period_by, "department": m.department, "sources": m.sources, "limits": list(m.limits),
                         "availability": m.availability}}
        records[m.id] = {"": [i.ref for i in items]} if m.record else {}
        if m.basis != "now" and before is not None:
            then = _count(m, before, spec, access, facts)
            row["previous"] = _shown(m, *then)
            if spec["group_by"] and not timed:
                earlier[m.id] = {k: (label, v) for k, label, v in _groups(m, before, spec, access, facts, then[0], names)}
            row["change"] = change(m, row["total"], row["previous"])
        elif before is not None:
            row["change"] = {"note": "Only the present situation is recorded, so there is no earlier period."}
        if spec["group_by"]:
            groups = _groups(m, period, spec, access, facts, items, names)
            hidden = {b["day"].replace(day=1).isoformat() for b in facts.invoices if b["day"] and not _bills_ok(facts, b["day"].replace(day=1))} if left.get(TOO_FEW_BILLS) else ()
            row["groups"] = [{"key": k, "label": label, **(NOT_SHOWN if k in hidden else figure(m, v))} for k, label, v in groups]
            row["adds_up"] = m.unit in ("count", "inr") and spec["group_by"] not in m.overlapping and not (m.basis == "as_of" and spec["group_by"] in TIME)
            if m.record:
                records[m.id].update({k: [i.ref for i in v] for k, _l, v in groups})
        out.append(row)
    if spec["group_by"] and not timed:
        _align(out, spec, [(k, label) for old in earlier.values() for k, (label, _v) in old.items()])
        for r in out:
            for g in r["groups"] if r["id"] in earlier else ():
                g["previous"] = figure(METRICS[r["id"]], earlier[r["id"]].get(g["key"], (None, []))[1])
                g["change"] = change(METRICS[r["id"]], g, g["previous"])
                if spec["group_by"] in PEOPLE:
                    g["change"].pop("good", None)         # workload of a person is neither good nor bad
    if timed and any(whole):
        for r in out:
            for g in r["groups"]:
                part = periods.cut(period, spec["group_by"], g["key"])
                if part:
                    g.update(tick=g["label"], part=part, label=f"{g['label']} ({part})")
    chart = spec["visualization"]
    if chart == "donut" and any(len(r["groups"]) > MAX_DONUT for r in out):
        chart = "bar"
    if chart == "auto":
        chart = "kpi" if not spec["group_by"] else "line" if spec["group_by"] in TIME and period.days > 1 and len(out[0]["groups"]) > 2 else "bar"
    result = {"spec": spec, "period": period.describe(), "comparison": before and before.describe(), "chart": chart, "group_by": spec["group_by"],
              "group_name": spec["group_by"] and metrics.DIMENSIONS[spec["group_by"]][0], "metrics": out, "filters": [
                  {"key": k, "name": metrics.DIMENSIONS[k][0], "values": ["Your own"] if v == [ME] else [names[k].get(x, x) for x in v]} for k, v in spec["filters"].items()]}
    return result, records


def title(spec, facts=None):
    names = [METRICS[i].name for i in spec["metrics"]]
    text = names[0] if len(names) == 1 else f"{names[0]} and {names[1].lower()}" if len(names) == 2 else f"{names[0]} and {len(names) - 1} more"
    if spec["group_by"]:
        text += f" by {metrics.DIMENSIONS[spec['group_by']][0].lower()}"
    return f"{text}, {periods.RANGES[spec['date_range']['key']].lower()}" if spec["date_range"]["key"] != "custom" else text
