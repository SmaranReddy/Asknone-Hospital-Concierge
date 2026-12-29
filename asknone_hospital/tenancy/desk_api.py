"""HTTP routes of the patient desk and of the hospital website, and the static pages that use them (ADR-024). Thin, like api.py.

The pages under web/ hold no data and no secret: they are the same files for every hospital and get everything from this API.
"""
import mimetypes
from pathlib import Path as FilePath
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, Query, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .db import PgStore, TenantUnavailable
from .desk import BILL_REQUEST, PatientDesk
from .patient_site import PatientSite, answer, doctors, site
from . import bookings

WEB = FilePath(__file__).resolve().parents[2] / "web"
# Windows can have .js registered as text/plain; a browser then refuses the modules.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")
PAGE_HEADERS = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
                                           "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}

Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
QueryDay = Annotated[Optional[str], Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Ref = Annotated[str, Field(min_length=1, max_length=40)]
Short = Annotated[str, Field(max_length=300)]
Kind = Literal["new", "followup"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Registration(Body):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    sex: Literal["female", "male", "other", "not recorded"]
    birth_date: Day
    mobile: Annotated[str, Field(min_length=5, max_length=24)]
    title: Optional[Annotated[str, Field(max_length=12)]] = None
    city: Optional[Annotated[str, Field(max_length=60)]] = None
    state: Optional[Annotated[str, Field(max_length=60)]] = None
    language: Annotated[str, Field(max_length=30)] = "English"
    doctor_id: Optional[Ref] = None


class DeskBooking(Body):
    patient_id: Ref
    slot_id: int
    type: Kind = "followup"
    reason: Short = ""


class Move(Body):
    slot_id: int


class Why(Body):
    reason: Annotated[str, Field(min_length=1, max_length=300)]


class NewVisit(Body):
    patient_id: Ref
    doctor_id: Optional[Ref] = None
    type: Kind = "followup"
    reason: Short = ""
    appointment_id: Optional[Ref] = None


class TokenStatus(Body):
    status: Literal["WAITING", "CALLED", "IN_CONSULTATION", "DONE", "SKIPPED", "CANCELLED"]


class DeskRequest(Body):
    patient_id: Ref
    type: Annotated[str, Field(max_length=60)] = BILL_REQUEST
    note: Annotated[str, Field(min_length=1, max_length=2000)]


class Seen(Body):
    last_id: Annotated[int, Field(ge=0)]


class Question(Body):
    text: Annotated[str, Field(min_length=1, max_length=2000)]


class ChatBooking(Body):
    conversation: Ref
    slot_id: int
    type: Kind = "followup"
    reason: Short = ""


class ChatMove(Body):
    conversation: Ref
    slot_id: int


class InChat(Body):
    conversation: Ref


class FollowUp(Body):
    conversation: Ref
    day: Day


def _pdf(file):
    name, data = file
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})


def add_routes(app: FastAPI, v1: str, staff, family, HospitalId):
    def desk_of(scope: Annotated[object, Depends(staff)]) -> PatientDesk:
        return PatientDesk(scope)

    def site_of(scope: Annotated[object, Depends(family)]) -> PatientSite:
        return PatientSite(scope)

    Desk, Mine = Annotated[PatientDesk, Depends(desk_of)], Annotated[PatientSite, Depends(site_of)]

    # ------------------------------------------------------------------ patient desk
    @app.get(f"{v1}/desk/hospital", tags=["patient desk"])
    def hospital(d: Desk):
        return d.hospital()

    @app.get(f"{v1}/desk/patients", tags=["patient desk"])
    def search(d: Desk, q: Annotated[str, Query(max_length=80)] = "", limit: Annotated[int, Query(ge=1, le=100)] = 25):
        return d.search(q, limit)

    @app.post(f"{v1}/desk/patients", status_code=201, tags=["patient desk"])
    def register(body: Registration, d: Desk):
        return d.register(**body.model_dump())

    @app.get(f"{v1}/desk/patients/{{patient}}", tags=["patient desk"])
    def overview(patient: str, d: Desk):
        return d.overview(patient)

    @app.get(f"{v1}/desk/doctors", tags=["patient desk"])
    def desk_doctors(d: Desk):
        return d.doctors()

    @app.get(f"{v1}/desk/availability", tags=["patient desk"])
    def availability(d: Desk, doctor_id: Optional[str] = None):
        return d.availability(doctor_id)

    @app.get(f"{v1}/desk/slots", tags=["patient desk"])
    def slots(d: Desk, doctor_id: str, day: Annotated[str, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]):
        return d.slots(doctor_id, day)

    @app.get(f"{v1}/desk/appointments", tags=["patient desk"])
    def appointments(d: Desk, first: QueryDay = None, last: QueryDay = None, doctor_id: Optional[str] = None, status: Optional[str] = None):
        return d.appointments(first, last, doctor_id, status)

    @app.post(f"{v1}/desk/appointments", status_code=201, tags=["patient desk"])
    def book(body: DeskBooking, d: Desk):
        return d.book(body.patient_id, body.slot_id, body.type, body.reason)

    @app.post(f"{v1}/desk/appointments/{{appointment}}/move", tags=["patient desk"])
    def move(appointment: str, body: Move, d: Desk):
        return d.move(appointment, body.slot_id)

    @app.post(f"{v1}/desk/appointments/{{appointment}}/cancel", tags=["patient desk"])
    def cancel(appointment: str, body: Why, d: Desk):
        return d.cancel(appointment, body.reason)

    @app.post(f"{v1}/desk/appointments/{{appointment}}/no-show", tags=["patient desk"])
    def no_show(appointment: str, d: Desk):
        return d.no_show(appointment)

    @app.post(f"{v1}/desk/visits", status_code=201, tags=["patient desk"])
    def register_visit(body: NewVisit, d: Desk):
        return d.register_visit(body.patient_id, body.doctor_id, body.type, body.reason, body.appointment_id)

    @app.get(f"{v1}/desk/queue", tags=["patient desk"])
    def queue(d: Desk, day: QueryDay = None):
        return d.queue(day)

    @app.post(f"{v1}/desk/queue/{{token}}/status", tags=["patient desk"])
    def set_token(token: int, body: TokenStatus, d: Desk):
        return d.set_token(token, body.status)

    @app.get(f"{v1}/desk/bills", tags=["patient desk"])
    def bills(d: Desk):
        return d.bills()

    @app.get(f"{v1}/desk/bills/{{invoice}}/file", tags=["patient desk"])
    def bill_file(invoice: str, d: Desk):
        return _pdf(d.bill_file(invoice))

    @app.post(f"{v1}/desk/requests", status_code=201, tags=["patient desk"])
    def request(body: DeskRequest, d: Desk):
        return d.request(body.patient_id, body.type, body.note)

    @app.get(f"{v1}/desk/reports", tags=["patient desk"])
    def reports(d: Desk):
        return d.reports()

    @app.get(f"{v1}/desk/reports/{{report}}/file", tags=["patient desk"])
    def report_file(report: str, d: Desk):
        return _pdf(d.report_file(report))

    @app.post(f"{v1}/desk/reports/{{report}}/release", tags=["patient desk"])
    def release(report: str, d: Desk):
        return d.release_report(report)

    @app.get(f"{v1}/desk/activity", tags=["patient desk"])
    def activity(d: Desk, days: Annotated[int, Query(ge=1, le=60)] = 14):
        return d.activity(days)

    @app.get(f"{v1}/desk/notifications", tags=["patient desk"])
    def notifications(d: Desk):
        return d.notifications()

    @app.post(f"{v1}/desk/notifications/seen", tags=["patient desk"])
    def seen(body: Seen, d: Desk):
        return d.notifications_seen(body.last_id)

    # ------------------------------------------------------------------ the public website: the hospital in the path only says whose public text
    def live(hospital: HospitalId) -> PgStore:
        store = PgStore(app.state.db, hospital)
        with app.state.db.control() as con:
            if not con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s AND status='ACTIVE'", (hospital,)).fetchone():
                raise TenantUnavailable("This website is not available.")
        return store

    Public = Annotated[PgStore, Depends(live)]

    @app.get(f"{v1}/h/{{hospital}}/site", tags=["website"])
    def public_site(store: Public):
        return site(store)

    @app.get(f"{v1}/h/{{hospital}}/doctors", tags=["website"])
    def public_doctors(store: Public):
        return doctors(store)

    @app.get(f"{v1}/h/{{hospital}}/slots", tags=["website"])
    def public_slots(store: Public, doctor_id: str, day: Annotated[str, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]):
        return bookings.free_slots(store, doctor_id, day)

    @app.post(f"{v1}/h/{{hospital}}/ask", tags=["website"])
    def ask(body: Question, store: Public):
        return answer(store, body.text)

    # ------------------------------------------------------------------ the signed-in patient's chat
    door = f"{v1}/h/{{hospital}}/patient"

    @app.get(f"{door}/home", tags=["patient chat"])
    def home(m: Mine):
        return m.home()

    @app.post(f"{door}/chat", status_code=201, tags=["patient chat"])
    def open_chat(m: Mine):
        return m.open()

    @app.post(f"{door}/chat/{{conversation}}", status_code=201, tags=["patient chat"])
    def chat(conversation: str, body: Question, m: Mine):
        return m.send(conversation, body.text)

    @app.post(f"{door}/appointments", status_code=201, tags=["patient chat"])
    def patient_book(body: ChatBooking, m: Mine):
        return m.book(body.conversation, body.slot_id, body.type, body.reason)

    @app.post(f"{door}/appointments/{{appointment}}/move", tags=["patient chat"])
    def patient_move(appointment: str, body: ChatMove, m: Mine):
        return m.move(body.conversation, appointment, body.slot_id)

    @app.post(f"{door}/appointments/{{appointment}}/cancel", tags=["patient chat"])
    def patient_cancel(appointment: str, body: InChat, m: Mine):
        return m.cancel(body.conversation, appointment)

    @app.post(f"{door}/followup-requests", status_code=201, tags=["patient chat"])
    def patient_followup(body: FollowUp, m: Mine):
        return m.request_followup(body.conversation, body.day)

    @app.get(f"{door}/reports/{{report}}/file", tags=["patient chat"])
    def patient_report(report: str, m: Mine):
        return _pdf(m.report_file(report))

    # ------------------------------------------------------------------ pages
    if WEB.is_dir():
        @app.get("/h/{hospital}", include_in_schema=False)
        def website(hospital: HospitalId):
            return FileResponse(WEB / "site.html", headers=PAGE_HEADERS)

        @app.get("/staff", include_in_schema=False)
        def staff_page():
            return FileResponse(WEB / "staff.html", headers=PAGE_HEADERS)

        @app.get("/", include_in_schema=False)
        def start():
            return RedirectResponse("/staff")

        app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")
