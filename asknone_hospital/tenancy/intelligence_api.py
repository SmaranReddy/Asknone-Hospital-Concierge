"""HTTP routes of AskNone Intelligence (ADR-027). Thin: every rule is in intelligence/service.py. The hospital is the session's; no request can name one."""
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, Path, Query, Response
from pydantic import Field

from .desk_api import Body, Day
from .intelligence.service import Intelligence

Id = Annotated[str, Field(min_length=1, max_length=60)]
RunId, SavedId = Annotated[str, Path(pattern=r"^RPT-[0-9A-F]{12}$")], Annotated[str, Path(pattern=r"^SVR-[0-9A-F]{12}$")]


class DateRange(Body):
    key: Id
    first: Optional[Day] = None
    last: Optional[Day] = None


class Spec(Body):
    """What a report shows. Checked against the metric catalogue and the person's permissions before anything runs."""
    metrics: Annotated[list[Id], Field(min_length=1, max_length=6)]
    date_range: DateRange
    group_by: Optional[Id] = None
    filters: Annotated[dict[Id, Annotated[list[Annotated[str, Field(min_length=1, max_length=120)]], Field(min_length=1, max_length=30)]], Field(max_length=8)] = {}
    comparison: Optional[Literal["previous"]] = None
    visualization: Id = "auto"
    sort: Id = "auto"


class NewReport(Body):
    spec: Spec
    title: Optional[Annotated[str, Field(max_length=120)]] = None


class AskQuestion(Body):
    question: Annotated[str, Field(min_length=1, max_length=2000)]


class Definition(Body):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    description: Annotated[str, Field(max_length=300)] = ""
    spec: Spec


def add_routes(app: FastAPI, v1: str, staff):
    def service(scope: Annotated[object, Depends(staff)]) -> Intelligence:
        return Intelligence(scope)

    Reports, base, tags = Annotated[Intelligence, Depends(service)], f"{v1}/intelligence", ["intelligence"]

    @app.get(f"{base}/catalogue", tags=tags)
    def catalogue(r: Reports):
        return r.catalogue()

    @app.get(f"{base}/overview", tags=tags)
    def overview(r: Reports, range: Annotated[str, Query(max_length=20)] = "last_30_days", department: Annotated[Optional[str], Query(max_length=120)] = None):
        return r.overview(range, department)

    @app.post(f"{base}/ask", tags=tags)
    def ask(body: AskQuestion, r: Reports):
        return r.ask(body.question)

    @app.post(f"{base}/reports", status_code=201, tags=tags)
    def run(body: NewReport, r: Reports):
        return r.run(body.spec.model_dump(exclude_none=True), body.title)

    @app.get(f"{base}/reports", tags=tags)
    def history(r: Reports, limit: Annotated[int, Query(ge=1, le=200)] = 50):
        return r.history(limit)

    @app.get(f"{base}/reports/{{report}}", tags=tags)
    def report(report: RunId, r: Reports):
        return r.report(report)

    @app.delete(f"{base}/reports/{{report}}", status_code=204, tags=tags)
    def delete_report(report: RunId, r: Reports):
        r.delete_report(report)

    @app.get(f"{base}/reports/{{report}}/file", tags=tags)
    def file(report: RunId, r: Reports, format: Literal["pdf", "xlsx", "csv"]):
        name, media, data = r.export(report, format)
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})

    @app.get(f"{base}/reports/{{report}}/records", tags=tags)
    def records(report: RunId, r: Reports, metric: Annotated[str, Query(max_length=60)], section: Annotated[int, Query(ge=0, le=40)] = 0, group: Annotated[str, Query(max_length=120)] = "",
                page: Annotated[int, Query(ge=1, le=1000)] = 1):
        return r.records(report, section, metric, group, page)

    @app.get(f"{base}/saved", tags=tags)
    def saved(r: Reports):
        return r.saved()

    @app.post(f"{base}/saved", status_code=201, tags=tags)
    def save(body: Definition, r: Reports):
        return r.save(body.name, body.description, body.spec.model_dump(exclude_none=True))

    @app.put(f"{base}/saved/{{saved_id}}", tags=tags)
    def change(saved_id: SavedId, body: Definition, r: Reports):
        return r.save(body.name, body.description, body.spec.model_dump(exclude_none=True), saved_id)

    @app.post(f"{base}/saved/{{saved_id}}/run", status_code=201, tags=tags)
    def run_saved(saved_id: SavedId, r: Reports):
        return r.run_saved(saved_id)

    @app.delete(f"{base}/saved/{{saved_id}}", status_code=204, tags=tags)
    def delete_saved(saved_id: SavedId, r: Reports):
        r.delete_saved(saved_id)
