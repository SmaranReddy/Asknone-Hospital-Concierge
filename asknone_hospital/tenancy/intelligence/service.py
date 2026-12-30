"""What a signed-in employee can do with reports. The only module the API calls.

The hospital and the person come from the session behind `scope`. Every method reads the person's permissions again; a stored report opens only for the
person who made it, and only while they may still see everything in it.
"""
import json
import secrets
from datetime import datetime, timedelta

from ...insights import DISPLAY_TZ
from ..access import Conflict
from ..desk import PatientDesk
from ..scope import NotFound
from . import ask as asking, engine, export, metrics, periods
from .engine import HOSPITAL, OWN, TEAM, Access, NoAccess, ReportError
from .facts import Facts

KEEP_RUNS, KEEP_OVERVIEWS, MAX_SAVED, PAGE = 200, 5, 100, 50
LEVELS = {HOSPITAL: "the whole hospital", TEAM: "your departments", OWN: "your own work"}
OPENS = {"request": "requests", "appointment": "appointments", "bill": "bills"}


def _when(at):
    return at.astimezone(DISPLAY_TZ).strftime("%d %b %Y, %H:%M")


def _name(text, what, most):
    text = " ".join((text or "").split())
    if not text or len(text) > most:
        raise ReportError(f"{what} needs between 1 and {most} characters")
    return text


class Intelligence:
    def __init__(self, scope):
        self.scope, self.store = scope, scope._store

    # ------------------------------------------------------------------ who is asking
    def _begin(self):
        p = self.scope.principal
        facts = Facts(self.store)
        access = Access(p, facts)
        if not access.any:
            self.scope._deny(p, "open reports")
        return p, facts, access

    def _log(self, con, p, event, **details):
        self.store._audit(con, None, None, None, p.label, event, {"staff_id": p.staff_id, "session": p.session_ref, **details})

    def _checked(self, p, spec, access, facts):
        try:
            return engine.validate(spec, access, facts, self.store.hospital)
        except NoAccess as exc:
            wanted = spec.get("metrics")
            self.store.audit(None, None, None, p.label, "report.refused", {"staff_id": p.staff_id, "session": p.session_ref, "metrics": [m for m in wanted if m in metrics.METRICS]})
            raise PermissionError(str(exc)) from None

    # ------------------------------------------------------------------ the catalogue as this person may use it
    def catalogue(self):
        p, facts, access = self._begin()
        mine = []
        for m in metrics.METRICS.values():
            level = access.level(m)
            if level:
                dims = [d for d in m.dims if d != "employee" or access.workforce]
                mine.append({"id": m.id, "name": m.name, "domain": m.domain, "domain_name": metrics.DOMAINS[m.domain], "unit": m.unit, "basis": m.basis, "scope": level,
                             "scope_name": LEVELS[level], "group_by": [d for d in dims if not (m.domain == "finance" and not access.all_bills) or d == "month"], "overlapping": list(m.overlapping),
                             "filter_by": [] if m.domain == "finance" and not access.all_bills else [d for d in dims if d in engine.FILTERS], "months_only": m.domain == "finance" and not access.all_bills,
                             "definition": m.definition, "formula": m.formula, "period_by": m.period_by, "department": m.department, "limits": list(m.limits), "sources": m.sources,
                             "availability": m.availability})
        known, whole = engine.options(facts, self.store.hospital), access.can("reports.hospital")
        known["department"] = {k: v for k, v in known["department"].items() if whole or k in access.teams}
        known["employee"] = known["employee"] if access.workforce and whole else {}
        doctors = None if access.can("reports.flow") else access.team_doctors or access.my_doctors
        known["doctor"] = {k: v for k, v in known["doctor"].items() if doctors is None or k in doctors}
        return {"metrics": mine, "unavailable": [{"id": u.id, "name": u.name, "why": u.why, "needs": u.needs, "instead": [metrics.METRICS[i].name for i in u.instead if access.level(metrics.METRICS[i])]}
                                                 for u in metrics.UNAVAILABLE.values()],
                "dimensions": {k: v[0] for k, v in metrics.DIMENSIONS.items()}, "ranges": periods.RANGES, "charts": list(engine.CHARTS), "version": metrics.VERSION,
                "options": {k: [{"value": a, "name": b} for a, b in sorted(v.items(), key=lambda x: str(x[1]).lower()) if k not in ("priority", "category", "status")] if k not in
                            ("priority", "category", "status") else [{"value": a, "name": b} for a, b in v.items()] for k, v in known.items()},
                "can_export": p.can("reports.export"), "max_metrics": engine.MAX_METRICS, "questions": asking.suggestions(access)}

    # ------------------------------------------------------------------ running and keeping
    def _document(self, p, title, sections, access, facts):
        notes = []
        if any(m["domain"] in ("requests", "sla", "escalation", "workforce") for s in sections for m in s["result"]["metrics"]) and access.can("reports.hospital"):
            facts.requests
            for n, what in ((facts.incomplete, "older requests have no complete history; only what their record still says is counted"), (facts.unusable, "imported requests without usable times are left out"),
                            (facts.inconsistent, "requests have a history that does not match their present state")):
                if n:
                    notes.append(f"{n} {what}.")
        levels = [x for x in (HOSPITAL, TEAM, OWN) if any(m["scope"] == x for s in sections for m in s["result"]["metrics"])]
        words = [LEVELS[x] + (f" ({', '.join(sorted(access.teams)) or 'none'})" if x == TEAM else "") for x in levels]
        return {"title": title, "hospital": self.store.hospital.hospital_name, "synthetic": self.store.synthetic, "as_of": facts.now.isoformat(timespec="seconds"), "as_of_text": _when(facts.now),
                "generated_text": _when(facts.now), "by": p.display_name, "scope_text": "; ".join(words), "sections": sections, "notes": notes, "version": metrics.VERSION}

    def _keep(self, p, kind, doc, spec, scope, records, question=None):
        run_id = f"RPT-{secrets.token_hex(6).upper()}"
        with self.store.connect() as con:
            con.execute("INSERT INTO report_runs(id,kind,staff_id,title,question,spec_json,scope_json,result_json,records_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (run_id, kind, p.staff_id, doc["title"], question, json.dumps(spec), json.dumps(scope), json.dumps(doc, ensure_ascii=False), json.dumps(records), self.store._ts()))
            old = con.execute("SELECT id FROM report_runs WHERE staff_id=? AND kind=? AND id<>? ORDER BY seq DESC", (p.staff_id, kind, run_id)).fetchall()
            for r in old[(KEEP_OVERVIEWS if kind == "overview" else KEEP_RUNS) - 1:]:
                con.execute("DELETE FROM report_runs WHERE id=? AND staff_id=?", (r["id"], p.staff_id))
            if kind == "report":
                self._log(con, p, "report.generated", report=run_id, metrics=spec["metrics"], period=doc["sections"][0]["result"]["period"]["first"] + "/" + doc["sections"][0]["result"]["period"]["last"],
                          group_by=spec["group_by"], filters=sorted(spec["filters"]))
        return run_id

    def run(self, spec, title=None, question=None):
        p, facts, access = self._begin()
        return self._run(p, facts, access, spec, title, question)

    def _run(self, p, facts, access, spec, title=None, question=None):
        spec, period = self._checked(p, spec, access, facts)
        result, records = engine.run(spec, period, access, facts, self.store.hospital)
        title = _name(title, "a title", 120) if title else engine.title(spec)
        doc = self._document(p, title, [{"title": title, "result": result}], access, facts)
        scope = [access.scope_of(metrics.METRICS[i], spec) for i in spec["metrics"]]
        return {"id": self._keep(p, "report", doc, spec, scope, [records], question), "can_export": p.can("reports.export"), **doc}

    def overview(self, range_key="last_30_days", department=None):
        p, facts, access = self._begin()
        period = periods.resolve(range_key, facts.now) if range_key != "custom" else None
        if period is None:
            raise ReportError("choose one of the named periods")
        if department is not None and (department not in self.store.hospital.teams or not (access.can("reports.hospital") or department in access.teams)):
            self.scope._deny(p, "see this department")
        sections, records, scope = [], [], []
        for title, ids, group, more in _panels(access, period):
            chosen = [metrics.METRICS[i] for i in ids if access.level(metrics.METRICS[i], group == "employee", more.get("me"))]
            chosen = [m for m in chosen if not group or group in m.dims]
            if not chosen:
                continue
            fits = department is not None and all("department" in m.dims and m.domain != "staffing" for m in chosen) and not more.get("me")
            if department is not None and not fits and more.get("needs_department"):
                continue
            filters = {"department": [department]} if fits else {"employee": [engine.ME]} if more.get("me") and "employee" in chosen[0].dims else {}
            months = chosen[0].domain == "finance" and not access.all_bills
            spec = {"metrics": [m.id for m in chosen], "date_range": {"key": "last_month" if months else range_key}, "group_by": group if not (months and group) else None, "filters": filters,
                    "comparison": "previous" if not group and any(m.basis != "now" for m in chosen) else None, "visualization": more.get("chart", "auto")}
            if months and group:
                continue
            spec, span = engine.validate(spec, access, facts, self.store.hospital)
            result, rec = engine.run(spec, span, access, facts, self.store.hospital)
            note = "Complete last month, as billing is shown by month." if months else "Not limited to the chosen department." if department is not None and not fits else ""
            sections.append({"title": title, "note": note, "key": more.get("key", ""), "result": result})
            records.append(rec)
            scope += [access.scope_of(m, spec) for m in chosen]
        doc = self._document(p, "Operations overview" + (f": {department}" if department else ""), sections, access, facts)
        run_id = self._keep(p, "overview", doc, {"range": range_key, "department": department}, scope, records)
        self.scope._audit_read(p, "report.overview")
        return {"id": run_id, "can_export": p.can("reports.export"), "departments": sorted(self.store.hospital.teams if access.can("reports.hospital") else access.teams), **doc}

    def ask(self, question):
        p, facts, access = self._begin()
        with self.store.connect(False) as con:
            names = [r["name"] for r in con.execute("SELECT name FROM patients").fetchall()] + [e["display_name"] for e in facts.employees] + [d["name"] for d in facts.doctors.values()]
        got = asking.understand(question, access, self.store.hospital, facts, names)
        out = {"question": got["question"], "status": got["status"], "message": got["message"], "choices": got.get("choices", []), "read_as": "", "unused": got.get("unused", []), "report": None,
               "answer": "", "wording": "computed"}
        if got["status"] != "report":
            self.store.audit(None, None, None, p.label, "report.asked", {"staff_id": p.staff_id, "session": p.session_ref, "outcome": got["status"]})
            return out
        try:
            report = self._run(p, facts, access, got["spec"], question=got["question"])
        except PermissionError as exc:
            return {**out, "status": "no_access", "message": str(exc)}
        except ReportError as exc:
            return {**out, "status": "clarify", "message": f"This cannot be shown: {exc}."}
        answer, wording = asking.explain(report, got["why"])
        out.update(report=report, answer=answer, wording=wording, read_as=asking.read_as(report))
        return out

    # ------------------------------------------------------------------ history
    def _own(self, table, id_, columns="*"):
        p, facts, access = self._begin()
        with self.store.connect(False) as con:
            row = con.execute(f"SELECT {columns} FROM {table} WHERE id=? AND staff_id=?", (id_, p.staff_id)).fetchone()
        if not row:
            raise NotFound("no such report")
        return p, facts, access, row

    def _stored(self, run_id):
        p, _facts, access, row = self._own("report_runs", run_id)
        if not access.covers(json.loads(row["scope_json"])):
            self.scope._deny(p, "open a report beyond the present permissions", run_id)
        return p, row

    def history(self, limit=50):
        p, _facts, access = self._begin()
        with self.store.connect(False) as con:
            rows = con.execute("SELECT id, title, question, scope_json, created_at FROM report_runs WHERE staff_id=? AND kind='report' ORDER BY seq DESC LIMIT ?", (p.staff_id, limit)).fetchall()
        return [{"id": r["id"], "title": r["title"], "question": r["question"], "created_at": r["created_at"], "opens": access.covers(json.loads(r["scope_json"]))} for r in rows]

    def report(self, run_id):
        p, row = self._stored(run_id)
        self.scope._audit_read(p, f"report.opened:{run_id}")
        return {"id": row["id"], "question": row["question"], "stored": True, "can_export": p.can("reports.export"), **json.loads(row["result_json"])}

    def delete_report(self, run_id):
        p, _facts, _access, _row = self._own("report_runs", run_id, "id")
        with self.store.connect() as con:
            con.execute("DELETE FROM report_runs WHERE id=? AND staff_id=?", (run_id, p.staff_id))
            self._log(con, p, "report.deleted", report=run_id)

    def export(self, run_id, fmt):
        """(file name, media type, bytes). Made on request and never stored, so there is no file or address to protect."""
        self.scope.require("reports.export")
        p, row = self._stored(run_id)
        if fmt not in export.FORMATS:
            raise ReportError("choose PDF, Excel or CSV")
        make, media = export.FORMATS[fmt]
        data = make(json.loads(row["result_json"]))
        with self.store.connect() as con:
            self._log(con, p, "report.exported", report=run_id, format=fmt, bytes=len(data))
        return f"asknone-report-{row['created_at'][:10]}-{run_id[-6:].lower()}.{fmt}", media, data

    # ------------------------------------------------------------------ the records behind a figure
    def records(self, run_id, section, metric, group="", page=1):
        """Only records that the person may open elsewhere in AskNone; the others are counted, not shown."""
        p, row = self._stored(run_id)
        try:
            refs = json.loads(row["records_json"])[section][metric][group]
        except (KeyError, IndexError):
            raise NotFound("there is no list behind this figure") from None
        kind = metrics.METRICS[metric].record
        wanted = dict.fromkeys(refs)
        rows = [r for r in getattr(self, f"_{OPENS[kind]}")(p, wanted)]
        with self.store.connect() as con:
            self._log(con, p, "report.records", report=run_id, metric=metric, shown=len(rows), withheld=len(wanted) - len(rows))
        start = (page - 1) * PAGE
        return {"kind": kind, "rows": rows[start:start + PAGE], "total": len(wanted), "shown": len(rows), "withheld": len(wanted) - len(rows), "page": page, "pages": max(1, -(-len(rows) // PAGE)),
                "note": "Each record is shown as it is now, which can differ from the moment of the report."}

    def _requests(self, p, wanted):
        return [{"id": h["id"], "type": h["handoff_type"], "priority": h["priority"], "status": h["status"], "department": h["assigned_to"], "created_at": h["created_at"],
                 "owner": h["accepted_by"], "patient": (h.get("patient") or {}).get("name")} for h in self.scope.list_handoffs() if h["id"] in wanted]

    def _appointments(self, p, wanted):
        if not wanted or not (p.can("appointments.manage") or p.can("visits.manage")):
            return []
        with self.store.connect(False) as con:
            days = sorted({r["start_at"][:10] for r in con.execute("SELECT id, start_at FROM appointments").fetchall() if r["id"] in wanted})
        out, desk = [], PatientDesk(self.scope)
        while days:                                       # the desk answers for at most three months at a time
            stop = (datetime.fromisoformat(days[0]) + timedelta(days=90)).date().isoformat()
            part = [d for d in days if d <= stop]
            out += [{"id": a["id"], "start_at": a["start_at"], "doctor": a["doctor"], "status": a["status"], "patient": (a["patient"] or {}).get("name")} for a in desk.appointments(part[0], part[-1])
                    if a["id"] in wanted]
            days = days[len(part):]
        return out

    def _bills(self, p, wanted):
        if not p.can("patient.view_financial"):
            return []
        return [{"id": b["id"], "issued_on": b["issued_on"], "total": b["total"], "paid": b["paid"], "due": b["due"], "status": b["status"], "patient": (b["patient"] or {}).get("name")}
                for b in PatientDesk(self.scope).bills() if b["id"] in wanted]

    # ------------------------------------------------------------------ saved definitions
    def saved(self):
        p, _facts, access = self._begin()
        with self.store.connect(False) as con:
            rows = con.execute("SELECT id, name, description, spec_json, created_at, updated_at FROM saved_reports WHERE staff_id=? ORDER BY lower(name), id", (p.staff_id,)).fetchall()
        return [self._shape(r, access) for r in rows]

    @staticmethod
    def _shape(r, access):
        spec = json.loads(r["spec_json"])
        known = [metrics.METRICS.get(i) for i in spec["metrics"]]
        return {"id": r["id"], "name": r["name"], "description": r["description"], "spec": spec, "created_at": r["created_at"], "updated_at": r["updated_at"],
                "metrics": [m.name for m in known if m], "opens": all(m and access.level(m, engine.names_employees(spec), engine.only_me(spec)) for m in known)}

    def save(self, name, description, spec, saved_id=None):
        """Keeps what was asked for, never figures. Checked like a report that runs now."""
        p, facts, access = self._begin()
        spec, _period = self._checked(p, spec, access, facts)
        name, description, now = _name(name, "a name", 80), " ".join((description or "").split())[:300], self.store._ts()
        with self.store.connect() as con:
            if saved_id is None:
                if con.execute("SELECT count(*) AS n FROM saved_reports WHERE staff_id=?", (p.staff_id,)).fetchone()["n"] >= MAX_SAVED:
                    raise Conflict(f"you have {MAX_SAVED} saved reports; delete one first")
                saved_id = f"SVR-{secrets.token_hex(6).upper()}"
                con.execute("INSERT INTO saved_reports(id,staff_id,name,description,spec_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                            (saved_id, p.staff_id, name, description, json.dumps(spec), now, now))
                self._log(con, p, "report.saved", saved=saved_id, metrics=spec["metrics"])
            else:
                if not con.execute("UPDATE saved_reports SET name=?, description=?, spec_json=?, updated_at=? WHERE id=? AND staff_id=?",
                                   (name, description, json.dumps(spec), now, saved_id, p.staff_id)).rowcount:
                    raise NotFound("no such report")
                self._log(con, p, "report.saved_changed", saved=saved_id, metrics=spec["metrics"])
        return next(r for r in self.saved() if r["id"] == saved_id)

    def run_saved(self, saved_id):
        p, facts, access, row = self._own("saved_reports", saved_id)
        return self._run(p, facts, access, json.loads(row["spec_json"]), title=row["name"])

    def delete_saved(self, saved_id):
        p, _facts, _access, _row = self._own("saved_reports", saved_id, "id")
        with self.store.connect() as con:
            con.execute("DELETE FROM saved_reports WHERE id=? AND staff_id=?", (saved_id, p.staff_id))
            self._log(con, p, "report.saved_deleted", saved=saved_id)


def _panels(access, period):
    """What the overview shows, most important first: (title, metrics, grouping, more). A panel without a metric this person may see is left out."""
    unit = "day" if period.days <= 31 else "week"
    broad = access.can("reports.hospital") or (access.can("reports.team") and bool(access.teams))
    work = [("Requests now and in this period", ("new_requests", "resolved_requests", "pending_requests", "waiting_requests", "overdue_requests", "sla_compliance"), None, {"key": "kpi"}),
            ("Response and escalation", ("time_to_accept", "first_response_time", "resolution_time", "breached_requests", "escalations", "reopened_requests"), None, {"key": "kpi"})] if broad else []
    charts = ([("New and resolved requests", ("new_requests", "resolved_requests"), unit, {})] if period.days > 1 else []) + [
        ("Pending and overdue requests by department", ("pending_requests", "overdue_requests"), "department", {}), ("Pending requests by status", ("pending_requests",), "status", {}),
        ("SLA compliance by department", ("sla_compliance",), "department", {}), ("New requests by category", ("new_requests",), "category", {}),
        ("Escalations by missed deadline", ("escalations",), "deadline", {}), ("Open requests by employee", ("owned_requests",), "employee", {})] if broad else []
    mine = [("Your own requests", ("accepted_requests", "owned_requests", "resolved_requests", "resolution_time"), None, {"key": "kpi", "me": True})] if access.own else []
    flow = [("Appointments and patient flow", ("appointments", "appointments_booked", "appointment_cancellations", "visits", "registrations", "queue_waiting_time"), None, {"key": "kpi"}),
            ("Appointments", ("appointments",), unit, {}) if period.days > 1 else ("Appointments by doctor", ("appointments",), "doctor", {}), ("Visits by doctor", ("visits",), "doctor", {})]
    money = [("Billing", ("bills_issued", "amount_billed", "amount_paid", "amount_outstanding", "bills_outstanding"), None, {"key": "kpi"}), ("Amount billed by bill status", ("amount_billed",), "bill_status", {})]
    people = [("Employees by account status", ("employees",), "membership", {}), ("Employees by role", ("employees",), "role", {})] if access.can("reports.admin") else []
    admin = [("Administration", ("admin_actions", "access_changes", "configuration_changes"), None, {"key": "kpi"}), ("Administrative actions by area", ("admin_actions",), "area", {})]
    if not broad and access.can("reports.finance"):
        return money + mine + flow
    return work + charts + mine + flow + money + people + admin
