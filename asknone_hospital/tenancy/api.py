"""HTTP API of the multi-tenant backend (ADR-022). Thin: every rule is in the scopes and services it calls.

    .venv\\Scripts\\python -m uvicorn asknone_hospital.tenancy.api:from_env --factory --port 8800        docs: /docs

Three separate doors, each with its own kind of session:
- /api/v1/platform/...   AskNone platform administrators
- /api/v1/...            hospital employees; the hospital is the one the SESSION has entered, never a parameter
- /api/v1/h/{hospital}/patient/...   patients and attendants; the hospital in the path only says where to look the session up

Request bodies refuse unknown fields, so a submitted hospital id is an error, not something silently ignored.
"""
import os
import secrets
from datetime import datetime
from typing import Annotated, Literal, Optional
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import config_registry, hospital_config
from ..auth import runtime as patient_runtime, settings
from ..auth.scope import AccessDenied, AuthRequired, PatientScope
from ..staff.scope import StaffAuthRequired, StaffForbidden
from . import desk_api, intelligence_api
from .db import BackendError, Database, PgStore, TenantUnavailable
from .hospital_admin import Conflict, HospitalAdmin
from .identity import Identity, NotSignedIn, SignInMismatch, TenantStaffAuth, TooManyAttempts
from .platform_admin import PlatformAdmin
from .profiles import demo_patient, number_for, open_demo, resolver_for
from .scope import NotFound, TenantStaffScope
from .sso import IdTokens, SsoError

HospitalId = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Name = Annotated[str, Field(min_length=1, max_length=120)]

COOKIE = "asknone_staff_"
NO_PRODUCTION = ("the multi-tenant backend refuses production: no hospital identity provider (SSO) is configured, MFA is not enforced and patients "
                 "cannot really sign in yet (MULTI_TENANCY.md, production blockers)")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Body):
    login: Name
    password: Annotated[str, Field(min_length=1, max_length=200)]


class PageLogin(Login):
    cookie: bool = False


class IdToken(Body):
    id_token: Annotated[str, Field(min_length=20, max_length=20000)]


Subject = Optional[Annotated[str, Field(min_length=1, max_length=255)]]
Why = Annotated[str, Field(min_length=10, max_length=500)]


class Enter(Body):
    hospital_id: Annotated[str, Field(max_length=63)]


class NewHospital(Body):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]
    name: Name


class Rename(Body):
    name: Name


class StatusChange(Body):
    status: Literal["ACTIVE", "SUSPENDED", "DEACTIVATED"]
    reason: Name


class FirstPerson(Body):
    login: Name
    display_name: Name
    subject: Subject = None


class NewAdministrator(FirstPerson):
    reason: Why


class WhyBody(Body):
    reason: Why


class Decision(Body):
    note: Annotated[str, Field(min_length=1, max_length=500)]


class AccessRequest(Body):
    staff_id: Name
    reason: Why


class Revocation(Body):
    reason: Name
    items: Optional[list[str]] = None


class Setting(Body):
    value: int


class ElevationRequest(Body):
    hospital_id: Annotated[str, Field(max_length=63)]
    patient_id: Annotated[str, Field(max_length=40)]
    reason: Annotated[str, Field(min_length=10, max_length=500)]
    minutes: int


class Place(Body):
    site_id: str
    department_id: Optional[str] = None
    ward_id: Optional[str] = None


class NewEmployee(Body):
    login: Name
    display_name: Name
    role_ids: list[str] = []
    placements: list[Place] = []
    subject: Subject = None
    reason: Optional[Why] = None


class RoleIds(Body):
    role_ids: list[str]
    reason: Optional[Why] = None


class Placements(Body):
    placements: list[Place]
    reason: Optional[Why] = None


class Reason(Body):
    reason: Name


class NewRole(Body):
    name: Name
    description: Annotated[str, Field(max_length=300)] = ""
    permissions: list[str]
    on_duty_only: bool = False


class RoleChange(Body):
    name: Optional[Name] = None
    description: Optional[Annotated[str, Field(max_length=300)]] = None
    permissions: Optional[list[str]] = None
    on_duty_only: Optional[bool] = None


class NewPlace(Body):
    name: Name
    parent_id: Optional[str] = None
    team: Optional[str] = None


class PlaceChange(Body):
    name: Optional[Name] = None
    team: Optional[str] = None
    active: Optional[bool] = None


class Proposal(Body):
    manifest: dict
    note: str = ""


class Note(Body):
    note: Annotated[str, Field(max_length=2000)] = ""


class Shift(Body):
    staff_id: str
    team: str
    starts: Annotated[datetime, Field(strict=False)]
    ends: Annotated[datetime, Field(strict=False)]
    role: Literal["primary", "backup"] = "primary"


class NewPatient(Body):
    name: Name
    age: Optional[Annotated[int, Field(ge=0, le=130)]] = None
    language: str = "English"
    specialty: Optional[Name] = None
    family_contact: Optional[Name] = None


class CareTeam(Body):
    relationship: Name


class NewRequest(Body):
    patient_id: str
    type: str
    note: Text


class Message(Body):
    text: Text


class Reassign(Body):
    team: str
    note: Annotated[str, Field(max_length=2000)] = ""


class Prescription(Body):
    medicine: Name
    instructions: Annotated[str, Field(min_length=1, max_length=500)]


class Review(Body):
    action: Literal["approve", "edit", "reject"]
    edited_body: Optional[str] = None


class PhoneRequest(Body):
    phone: Name


class DemoPatient(Body):
    who: Annotated[str, Field(max_length=120)] = ""


class PhoneCheck(Body):
    phone: Name
    code: Annotated[str, Field(max_length=12)]


STATUS = ((NotSignedIn, 401), (TooManyAttempts, 429), (StaffAuthRequired, 401), (AuthRequired, 401), (TenantUnavailable, 403), (StaffForbidden, 403), (AccessDenied, 403),
          (PermissionError, 403), (NotFound, 404), (KeyError, 404), (Conflict, 409), (SignInMismatch, 409), (hospital_config.ConfigError, 422),
          (ValueError, 422), (BackendError, 503))


def create_app(db: Database, identity: Identity) -> FastAPI:
    if settings.is_production():
        raise settings.StartupError(NO_PRODUCTION)
    app = FastAPI(title="AskNone multi-tenant backend", version="1", description="Synthetic data only. See MULTI_TENANCY.md.")
    app.state.db, app.state.identity = db, identity

    def fail(_request: Request, exc: Exception):
        code = next(c for kind, c in STATUS if isinstance(exc, kind))
        # An object of another hospital and an object that does not exist give the same answer; refusals never quote a record.
        body = {"detail": "Not found." if isinstance(exc, KeyError) else "This service is not available." if code == 503 else str(exc)}
        return JSONResponse(body, code, {"WWW-Authenticate": "Bearer"} if code == 401 else None)
    for kind, _code in STATUS:
        app.add_exception_handler(kind, fail)

    @app.middleware("http")
    async def never_cached(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # ------------------------------------------------------------------ who is asking
    def same_page(request: Request):
        """A cookie is sent by the browser whoever wrote the request. So a request that signs in or changes something with it must come from a page of
        this very address; the browser names the address, a script cannot."""
        if urlsplit(request.headers.get("origin") or "").netloc != request.headers.get("host"):
            raise StaffForbidden("This request did not come from the AskNone page.")

    def remember(request, response, token, cookie):
        """Every sign-in has a cookie of its own, and the page keeps only its number: two people in two tabs of one browser never act as each other."""
        if not cookie:
            return {"token": token}
        number = secrets.token_hex(8)
        response.set_cookie(f"{COOKIE}{number}", token, max_age=24 * 3600, path="/api/v1", httponly=True, samesite="strict", secure=request.url.scheme == "https")
        return {"session": number}

    def forget(response, number):
        if number:
            response.delete_cookie(f"{COOKIE}{number}", path="/api/v1", httponly=True, samesite="strict")

    def bearer(authorization: Annotated[Optional[str], Header()] = None) -> str:
        kind, _, token = (authorization or "").partition(" ")
        if kind.lower() != "bearer" or not token.strip():
            raise NotSignedIn("Please sign in.")
        return token.strip()

    Number = Annotated[Optional[str], Header(alias="X-AskNone-Session", max_length=200)]

    def staff_session(request: Request, authorization: Annotated[Optional[str], Header()] = None, number: Number = None) -> str:
        """The staff session of an API client (header) or of the staff page (cookie). Patients and platform administrators use the header only."""
        if authorization or not number:
            return bearer(authorization)
        if request.method not in ("GET", "HEAD"):
            same_page(request)
        token = request.cookies.get(f"{COOKIE}{number}")      # an unknown or malformed number is simply not signed in
        if not token:
            raise NotSignedIn("Please sign in again.")
        return token

    Token, StaffToken = Annotated[str, Depends(bearer)], Annotated[str, Depends(staff_session)]

    def staff(token: StaffToken) -> TenantStaffScope:
        """The employee inside the hospital their session has entered. Nothing in the request can name another."""
        s = identity.session(token, touch=True)
        if s is None:
            raise NotSignedIn("Please sign in again.")
        if s["tenant_id"] is None:
            raise StaffForbidden("Choose a hospital first.")
        store = PgStore(db, s["tenant_id"])
        return TenantStaffScope(TenantStaffAuth(identity, store), store, token)

    def admin(scope: Annotated[TenantStaffScope, Depends(staff)]) -> HospitalAdmin:
        return HospitalAdmin(scope, identity)

    def platform(token: Token) -> PlatformAdmin:
        identity.session(token, "platform", touch=True)
        return PlatformAdmin(identity, token)

    Staff, Admin, Platform = Annotated[TenantStaffScope, Depends(staff)], Annotated[HospitalAdmin, Depends(admin)], Annotated[PlatformAdmin, Depends(platform)]

    def done(scope, ok):
        if not ok:
            raise Conflict(scope.last_error or "this is not possible in the current state")
        return {"ok": True}

    v1 = "/api/v1"

    @app.get("/healthz", tags=["service"])
    def health():
        with db.control() as con:
            con.execute("SELECT 1")
        return {"status": "ok"}

    # ------------------------------------------------------------------ sign-in
    def check_password(body, kind="staff"):
        token, why = identity.sign_in_password(body.login, body.password, kind)
        if why == "locked":
            raise TooManyAttempts("Too many attempts for this user ID. Please try again in 15 minutes.")
        if not token:
            raise NotSignedIn("The user ID or the password is not correct.")
        return token

    @app.post(f"{v1}/auth/login", tags=["sign-in"])
    def login(body: PageLogin, request: Request, response: Response):
        """`cookie`: for the staff page. The session then lives in a cookie no script can read, and the answer holds no token."""
        if body.cookie:
            same_page(request)
        token = check_password(body)
        hospitals = identity.hospitals_of(identity.session(token)["user_id"])
        entered = hospitals[0]["hospital_id"] if len(hospitals) == 1 else None
        token = identity.enter(token, entered) if entered else token
        return remember(request, response, token, body.cookie) | {"hospital_id": entered, "hospitals": hospitals}

    @app.post(f"{v1}/platform/auth/login", tags=["platform"])
    def platform_login(body: Login):
        return {"token": check_password(body, "platform")}

    # single sign-on: the token of the identity provider is checked here, whoever sends it
    @app.get(f"{v1}/auth/methods", tags=["sign-in"])
    def methods():
        return {"method": "sso" if identity.sso else "password", "proves_person": bool(identity.sso and identity.sso.person_claim)}

    @app.post(f"{v1}/auth/sso/preview", tags=["sign-in"])
    def sso_preview(body: IdToken):
        return identity.preview_sso(body.id_token)

    @app.post(f"{v1}/auth/sso", tags=["sign-in"])
    def sso(body: IdToken):
        token = identity.sign_in_sso(body.id_token)
        hospitals = identity.hospitals_of(identity.session(token)["user_id"])
        entered = hospitals[0]["hospital_id"] if len(hospitals) == 1 else None
        return {"token": identity.enter(token, entered) if entered else token, "hospital_id": entered, "hospitals": hospitals}

    @app.post(f"{v1}/platform/auth/sso/preview", tags=["platform"])
    def platform_sso_preview(body: IdToken):
        return identity.preview_sso(body.id_token, "platform")

    @app.post(f"{v1}/platform/auth/sso", tags=["platform"])
    def platform_sso(body: IdToken):
        return {"token": identity.sign_in_sso(body.id_token, "platform")}

    @app.get(f"{v1}/me", tags=["sign-in"])
    def me(token: StaffToken):
        s = identity.session(token, touch=True)
        if s is None:
            raise NotSignedIn("Please sign in again.")
        out = {"login": s["login"], "verified_person": bool(s["person_key"]), "hospital_id": s["tenant_id"], "hospitals": identity.hospitals_of(s["user_id"])}
        if s["tenant_id"]:
            p = staff(token).principal
            out |= {"staff_id": p.staff_id, "display_name": p.display_name, "roles": p.roles, "teams": p.teams, "permissions": sorted(p.permissions)}
        return out

    @app.post(f"{v1}/me/hospital", tags=["sign-in"])
    def enter(body: Enter, token: StaffToken, request: Request, response: Response, number: Number = None):
        new = identity.enter(token, body.hospital_id)
        if new is None:
            raise StaffForbidden("You do not work at this hospital.")
        cookie = number is not None and not request.headers.get("authorization")
        if cookie:
            forget(response, number)
        return remember(request, response, new, cookie) | {"hospital_id": body.hospital_id}

    @app.post(f"{v1}/auth/logout", tags=["sign-in"])
    def logout(token: StaffToken, response: Response, number: Number = None):
        forget(response, number)
        return {"ok": identity.end(token)}

    @app.post(f"{v1}/platform/auth/logout", tags=["platform"])
    def platform_logout(token: Token):
        return {"ok": identity.end(token, kind="platform")}

    # ------------------------------------------------------------------ platform administration
    @app.get(f"{v1}/platform/hospitals", tags=["platform"])
    def hospitals(p: Platform):
        return p.hospitals()

    @app.get(f"{v1}/platform/usage", tags=["platform"])
    def usage(p: Platform):
        return p.usage()

    @app.post(f"{v1}/platform/hospitals", status_code=201, tags=["platform"])
    def create_hospital(body: NewHospital, p: Platform):
        return p.create_hospital(body.id, body.name)

    @app.get(f"{v1}/platform/hospitals/{{hospital}}", tags=["platform"])
    def hospital(hospital: HospitalId, p: Platform):
        return p.hospitals(hospital)[0]

    @app.patch(f"{v1}/platform/hospitals/{{hospital}}", tags=["platform"])
    def rename_hospital(hospital: HospitalId, body: Rename, p: Platform):
        p.rename_hospital(hospital, body.name)
        return p.hospitals(hospital)[0]

    @app.post(f"{v1}/platform/hospitals/{{hospital}}/status", tags=["platform"])
    def set_status(hospital: HospitalId, body: StatusChange, p: Platform):
        p.set_status(hospital, body.status, body.reason)
        return p.hospitals(hospital)[0]

    @app.post(f"{v1}/platform/hospitals/{{hospital}}/first-admin", status_code=201, tags=["platform"])
    def first_admin(hospital: HospitalId, body: FirstPerson, p: Platform):
        staff_id = p.assign_first_admin(hospital, body.login, body.display_name, body.subject)
        return {"staff_id": staff_id, "initial_password": p.first_password(hospital, staff_id)}

    @app.post(f"{v1}/platform/hospitals/{{hospital}}/first-approver", status_code=201, tags=["platform"])
    def first_approver(hospital: HospitalId, body: FirstPerson, p: Platform):
        """The first person who may approve patient access. Not the administrator: they cannot appoint their own approver."""
        staff_id = p.assign_first_approver(hospital, body.login, body.display_name, body.subject)
        return {"staff_id": staff_id, "initial_password": p.first_password(hospital, staff_id)}

    @app.get(f"{v1}/platform/hospitals/{{hospital}}/configuration", tags=["platform"])
    def hospital_configuration(hospital: HospitalId, p: Platform):
        return p.configuration(hospital)

    @app.get(f"{v1}/platform/me", tags=["platform"])
    def platform_me(p: Platform):
        u = p.user
        return {"user_id": u["user_id"], "login": u["login"], "display_name": u["user_name"], "verified_person": bool(u["person_key"])}

    @app.get(f"{v1}/platform/administrators", tags=["platform administrators"])
    def administrators(p: Platform):
        return p.administrators()

    @app.get(f"{v1}/platform/administrator-requests", tags=["platform administrators"])
    def administrator_requests(p: Platform):
        return p.administrator_requests()

    @app.post(f"{v1}/platform/administrator-requests", status_code=201, tags=["platform administrators"])
    def request_administrator(body: NewAdministrator, p: Platform):
        return {"id": p.request_administrator(body.login, body.display_name, body.reason, body.subject)}

    @app.post(f"{v1}/platform/administrator-requests/{{request_id}}/{{decision}}", tags=["platform administrators"])
    def decide_administrator(request_id: str, decision: Literal["approve", "reject", "withdraw"], body: Decision, p: Platform):
        return p.decide_administrator_request(request_id, decision, body.note)

    @app.post(f"{v1}/platform/administrators/{{user_id}}/deactivate", tags=["platform administrators"])
    def deactivate_administrator(user_id: str, body: Reason, p: Platform):
        p.deactivate_administrator(user_id, body.reason)
        return {"ok": True}

    @app.post(f"{v1}/platform/administrators/{{user_id}}/request-reactivation", status_code=201, tags=["platform administrators"])
    def reactivate_administrator(user_id: str, body: WhyBody, p: Platform):
        return {"id": p.request_reactivation(user_id, body.reason)}

    @app.post(f"{v1}/platform/administrators/{{user_id}}/end-sessions", tags=["platform administrators"])
    def end_administrator_sessions(user_id: str, body: Reason, p: Platform):
        return {"ended": p.end_administrator_sessions(user_id, body.reason)}

    @app.get(f"{v1}/platform/settings", tags=["platform"])
    def platform_settings(p: Platform):
        return p.settings()

    @app.put(f"{v1}/platform/settings/{{key}}", tags=["platform"])
    def change_setting(key: str, body: Setting, p: Platform):
        p.change_setting(key, body.value)
        return p.settings()

    @app.get(f"{v1}/platform/audit", tags=["platform"])
    def platform_audit(p: Platform, limit: Annotated[int, Query(ge=1, le=1000)] = 200, actor: Optional[str] = None):
        return p.audit(limit, actor)

    @app.get(f"{v1}/platform/elevations", tags=["platform"])
    def my_elevations(p: Platform):
        return p.elevations()

    @app.post(f"{v1}/platform/elevations", status_code=201, tags=["platform"])
    def request_elevation(body: ElevationRequest, p: Platform):
        return {"id": p.request_elevation(body.hospital_id, body.patient_id, body.reason, body.minutes)}

    @app.get(f"{v1}/platform/elevations/{{elevation}}/patient", tags=["platform"])
    def elevated_patient(elevation: str, p: Platform):
        return p.elevated_patient(elevation)

    # ------------------------------------------------------------------ hospital administration
    @app.get(f"{v1}/hospital/employees", tags=["hospital administration"])
    def employees(a: Admin):
        return a.employees()

    @app.post(f"{v1}/hospital/employees", status_code=201, tags=["hospital administration"])
    def add_employee(body: NewEmployee, a: Admin):
        return a.add_employee(body.login, body.display_name, body.role_ids, [x.model_dump() for x in body.placements], body.subject, body.reason)

    @app.put(f"{v1}/hospital/employees/{{staff_id}}/roles", tags=["hospital administration"])
    def set_roles(staff_id: str, body: RoleIds, a: Admin):
        return {"ok": True, **a.set_roles(staff_id, body.role_ids, body.reason)}

    @app.put(f"{v1}/hospital/employees/{{staff_id}}/placements", tags=["hospital administration"])
    def set_placements(staff_id: str, body: Placements, a: Admin):
        return {"ok": True, **a.set_placements(staff_id, [x.model_dump() for x in body.placements], body.reason)}

    @app.post(f"{v1}/hospital/employees/{{staff_id}}/revoke-access", tags=["patient access approval"])
    def revoke_access(staff_id: str, body: Revocation, a: Admin):
        return a.revoke_access(staff_id, body.reason, body.items)

    @app.post(f"{v1}/hospital/employees/{{staff_id}}/end-sessions", tags=["hospital administration"])
    def end_sessions(staff_id: str, body: Reason, a: Admin):
        return {"ended": a.end_sessions(staff_id, body.reason)}

    @app.get(f"{v1}/hospital/access-requests", tags=["patient access approval"])
    def access_requests(a: Admin):
        return a.access_requests()

    @app.post(f"{v1}/hospital/access-requests", status_code=201, tags=["patient access approval"])
    def request_access(body: AccessRequest, a: Admin):
        return {"id": a.request_access(body.staff_id, body.reason)}

    @app.post(f"{v1}/hospital/access-requests/{{request_id}}/{{decision}}", tags=["patient access approval"])
    def decide_access(request_id: str, decision: Literal["approve", "reject", "withdraw"], body: Decision, a: Admin):
        if decision == "withdraw":
            a.withdraw_access_request(request_id, body.note)
            return {"granted": []}
        return {"granted": a.decide_access(request_id, decision, body.note)}

    @app.post(f"{v1}/hospital/employees/{{staff_id}}/deactivate", tags=["hospital administration"])
    def deactivate(staff_id: str, body: Reason, a: Admin):
        return {"requests_returned_to_team": a.deactivate(staff_id, body.reason)}

    @app.post(f"{v1}/hospital/employees/{{staff_id}}/reactivate", tags=["hospital administration"])
    def reactivate(staff_id: str, a: Admin):
        a.reactivate(staff_id)
        return {"ok": True}

    @app.get(f"{v1}/hospital/structure", tags=["hospital administration"])
    def structure(a: Admin):
        return a.structure()

    Kind = Literal["sites", "departments", "wards"]

    @app.post(f"{v1}/hospital/structure/{{kind}}", status_code=201, tags=["hospital administration"])
    def add_place(kind: Kind, body: NewPlace, a: Admin):
        return {"id": a.add_place(kind, body.name, body.parent_id, body.team)}

    @app.patch(f"{v1}/hospital/structure/{{kind}}/{{place_id}}", tags=["hospital administration"])
    def change_place(kind: Kind, place_id: str, body: PlaceChange, a: Admin):
        a.change_place(kind, place_id, body.name, body.team, body.active)
        return {"ok": True}

    @app.get(f"{v1}/hospital/permissions", tags=["hospital administration"])
    def catalogue(a: Admin):
        return a.catalogue()

    @app.get(f"{v1}/hospital/roles", tags=["hospital administration"])
    def roles(a: Admin):
        return a.roles()

    @app.post(f"{v1}/hospital/roles", status_code=201, tags=["hospital administration"])
    def create_role(body: NewRole, a: Admin):
        return {"id": a.create_role(body.name, body.permissions, body.description, body.on_duty_only)}

    @app.patch(f"{v1}/hospital/roles/{{role_id}}", tags=["hospital administration"])
    def change_role(role_id: str, body: RoleChange, a: Admin):
        return {"ok": True, "employees_awaiting_approval": a.change_role(role_id, body.name, body.permissions, body.description, body.on_duty_only)}

    @app.delete(f"{v1}/hospital/roles/{{role_id}}", tags=["hospital administration"])
    def delete_role(role_id: str, a: Admin):
        a.delete_role(role_id)
        return {"ok": True}

    @app.get(f"{v1}/hospital/config/versions", tags=["hospital configuration"])
    def config_versions(s: Staff):
        return config_registry.Registry(s._store).versions(s)

    @app.get(f"{v1}/hospital/config/versions/{{fingerprint}}", tags=["hospital configuration"])
    def config_content(fingerprint: str, s: Staff):
        try:
            return config_registry.Registry(s._store).content(s, fingerprint)
        except config_registry.RegistryError:
            raise NotFound("no such configuration version") from None

    @app.post(f"{v1}/hospital/config/versions", status_code=201, tags=["hospital configuration"])
    def propose(body: Proposal, s: Staff):
        """Runs the conformance gate on throwaway databases first: allow about half a minute."""
        return config_registry.Registry(s._store).propose(s, body.manifest, body.note)

    @app.post(f"{v1}/hospital/config/versions/{{fingerprint}}/{{decision}}", tags=["hospital configuration"])
    def decide(fingerprint: str, decision: Literal["approve", "reject", "activate"], body: Note, s: Staff):
        getattr(config_registry.Registry(s._store), decision)(s, fingerprint, body.note)
        return {"ok": True}

    @app.get(f"{v1}/hospital/audit", tags=["hospital administration"])
    def hospital_audit(s: Staff, limit: Annotated[int, Query(ge=1, le=1000)] = 200):
        return s.list_audit(limit)

    @app.get(f"{v1}/hospital/audit/export", tags=["hospital administration"])
    def export_audit(a: Admin):
        return Response(a.export_audit(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="audit.csv"'})

    @app.get(f"{v1}/hospital/elevations", tags=["hospital administration"])
    def elevations(a: Admin):
        return a.elevations()

    @app.post(f"{v1}/hospital/elevations/{{elevation}}/{{decision}}", tags=["hospital administration"])
    def decide_elevation(elevation: str, decision: Literal["approve", "reject", "revoke"], a: Admin):
        return {"expires_at": a.decide_elevation(elevation, decision)}

    # ------------------------------------------------------------------ operations
    @app.get(f"{v1}/hospital/dashboard", tags=["operations"])
    def dashboard(s: Staff):
        return s.ops_report()

    @app.get(f"{v1}/hospital/insights", tags=["operations"])
    def insights(s: Staff):
        return s.insights()

    @app.get(f"{v1}/hospital/roster", tags=["operations"])
    def shifts(s: Staff, hours: Annotated[int, Query(ge=1, le=336)] = 24):
        return {"coverage": s.roster_coverage(), "shifts": s.roster_shifts(hours=hours)}

    @app.post(f"{v1}/hospital/roster", status_code=201, tags=["operations"])
    def add_shift(body: Shift, s: Staff):
        return {"id": s.add_shift(body.staff_id, body.team, body.starts, body.ends, body.role)}

    @app.post(f"{v1}/hospital/roster/{{shift_id}}/cancel", tags=["operations"])
    def cancel_shift(shift_id: int, body: Reason, s: Staff):
        if not s.cancel_shift(shift_id, body.reason):
            raise NotFound("no such shift")
        return {"ok": True}

    # ------------------------------------------------------------------ patients
    @app.get(f"{v1}/patients", tags=["patients"])
    def patients(s: Staff):
        return s.list_patients()

    @app.post(f"{v1}/patients", status_code=201, tags=["patients"])
    def register(body: NewPatient, s: Staff):
        return s.register_patient(**body.model_dump())

    @app.get(f"{v1}/patients/{{patient}}", tags=["patients"])
    def patient(patient: str, s: Staff):
        return s.get_patient(patient)

    @app.get(f"{v1}/patients/{{patient}}/clinical-history", tags=["patients"])
    def clinical(patient: str, s: Staff):
        return s.clinical_record(patient)

    @app.get(f"{v1}/patients/{{patient}}/requests", tags=["patients"])
    def patient_requests(patient: str, s: Staff):
        return s.patient_requests(patient)

    @app.put(f"{v1}/patients/{{patient}}/placement", tags=["patients"])
    def place_patient(patient: str, body: Place, s: Staff):
        return done(s, s.place_patient(patient, body.site_id, body.department_id, body.ward_id))

    @app.put(f"{v1}/patients/{{patient}}/care-team/{{staff_id}}", tags=["patients"])
    def join_care_team(patient: str, staff_id: str, body: CareTeam, s: Staff):
        return done(s, s.set_care_team(patient, staff_id, body.relationship))

    @app.delete(f"{v1}/patients/{{patient}}/care-team/{{staff_id}}", tags=["patients"])
    def leave_care_team(patient: str, staff_id: str, s: Staff):
        return done(s, s.set_care_team(patient, staff_id, None))

    @app.get(f"{v1}/patients/{{patient}}/prescriptions", tags=["patients"])
    def prescriptions(patient: str, s: Staff):
        return s.list_prescriptions(patient)

    @app.post(f"{v1}/patients/{{patient}}/prescriptions", status_code=201, tags=["patients"])
    def prescribe(patient: str, body: Prescription, s: Staff):
        return {"id": s.prescribe(patient, body.medicine, body.instructions)}

    @app.post(f"{v1}/prescriptions/{{rx_id}}/stop", tags=["patients"])
    def stop_prescription(rx_id: int, s: Staff):
        return done(s, s.stop_prescription(rx_id))

    @app.get(f"{v1}/clinical-drafts", tags=["patients"])
    def drafts(s: Staff):
        return s.list_drafts()

    @app.post(f"{v1}/clinical-drafts/{{content_id}}/review", tags=["patients"])
    def review(content_id: int, body: Review, s: Staff):
        return done(s, s.review_content(content_id, body.action, body.edited_body))

    # ------------------------------------------------------------------ requests and family conversations
    @app.get(f"{v1}/requests", tags=["requests"])
    def requests(s: Staff, status: Annotated[Optional[list[str]], Query()] = None):
        return s.list_handoffs(status)

    @app.post(f"{v1}/requests", status_code=201, tags=["requests"])
    def create_request(body: NewRequest, s: Staff):
        h, created = s.create_request(body.patient_id, body.type, body.note)
        return {"created": created, "request": h}

    @app.get(f"{v1}/requests/{{request_id}}", tags=["requests"])
    def one_request(request_id: str, s: Staff):
        return s.get_handoff(request_id)

    @app.get(f"{v1}/requests/{{request_id}}/audit", tags=["requests"])
    def request_audit(request_id: str, s: Staff):
        return s.handoff_audit(request_id)

    @app.post(f"{v1}/requests/{{request_id}}/accept", tags=["requests"])
    def accept(request_id: str, s: Staff):
        return done(s, s.accept(request_id))

    @app.post(f"{v1}/requests/{{request_id}}/reply", tags=["requests"])
    def reply(request_id: str, body: Message, s: Staff):
        return done(s, s.reply(request_id, body.text))

    @app.post(f"{v1}/requests/{{request_id}}/return", tags=["requests"])
    def return_to_ai(request_id: str, body: Note, s: Staff):
        return done(s, s.return_to_ai(request_id, body.note))

    @app.post(f"{v1}/requests/{{request_id}}/resolve", tags=["requests"])
    def resolve(request_id: str, body: Note, s: Staff):
        return done(s, s.resolve(request_id, body.note))

    @app.post(f"{v1}/requests/{{request_id}}/reassign", tags=["requests"])
    def reassign(request_id: str, body: Reassign, s: Staff):
        return done(s, s.reassign(request_id, body.team, body.note))

    # ------------------------------------------------------------------ patients and attendants
    door = f"{v1}/h/{{hospital}}/patient"

    def patient_auth(hospital: HospitalId):
        store = PgStore(db, hospital)
        with db.control() as con:
            live = con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s AND status='ACTIVE'", (hospital,)).fetchone()
        auth, why = patient_runtime.build(store, resolver=resolver_for(store)) if live else (None, "not active")
        if auth is None:
            raise TenantUnavailable("Sign-in is not available at this hospital.")
        return store, auth

    Door = Annotated[tuple, Depends(patient_auth)]

    def family(at: Door, token: Token) -> PatientScope:
        store, auth = at
        auth.authenticate(token, touch=True)
        return PatientScope(auth, store, token)

    Family = Annotated[PatientScope, Depends(family)]

    @app.post(f"{door}/auth/code", status_code=202, tags=["patient chat"])
    def patient_code(body: PhoneRequest, at: Door):
        out = at[1].request_code(number_for(at[0], body.phone))
        return {"status": out.status}

    @app.post(f"{door}/auth/verify", tags=["patient chat"])
    def patient_verify(body: PhoneCheck, at: Door):
        out = at[1].verify_code(number_for(at[0], body.phone), body.code)
        if not out.token:
            raise AuthRequired("That code is not valid.")
        return {"token": out.token}

    @app.post(f"{door}/auth/demo", tags=["patient chat"])
    def patient_demo(body: DemoPatient, at: Door):
        """Presenting only: a synthetic patient's session without a code. Refused unless the demo launcher switched it on (profiles.open_demo)."""
        store, auth = at
        if not open_demo(store):
            raise AuthRequired("Please sign in with a code.")
        patient = demo_patient(store, body.who)
        token = patient and auth.demo_sign_in(patient)
        if not token:
            raise NotFound("No patient is registered with that number or UHID.")
        return {"token": token}

    @app.post(f"{door}/auth/logout", tags=["patient chat"])
    def patient_logout(at: Door, token: Token):
        return {"ok": at[1].logout(token)}

    @app.get(f"{door}/me", tags=["patient chat"])
    def patient_me(f: Family):
        return f.get_patient()

    @app.post(f"{door}/conversations", status_code=201, tags=["patient chat"])
    def open_conversation(f: Family):
        cid = f.conversation_to_open()
        f.greet(cid)
        return {"id": cid, "messages": f.list_messages(cid)}

    @app.get(f"{door}/conversations/{{conversation}}/messages", tags=["patient chat"])
    def messages(conversation: str, f: Family):
        return f.list_messages(conversation)

    @app.post(f"{door}/conversations/{{conversation}}/messages", status_code=201, tags=["patient chat"])
    def send(conversation: str, body: Message, f: Family):
        f.send_message(conversation, body.text)
        return f.list_messages(conversation)

    intelligence_api.add_routes(app, v1, staff)
    desk_api.add_routes(app, v1, staff, family, HospitalId)
    return app


def from_env() -> FastAPI:
    from .. import config
    config.load()
    if settings.is_production():                          # before anything connects
        raise settings.StartupError(NO_PRODUCTION)
    mode = (os.environ.get("ASKNONE_BACKEND_AUTH") or "demo").strip().lower()
    if mode not in ("demo", "oidc"):
        raise settings.StartupError("ASKNONE_BACKEND_AUTH must be demo or oidc")
    try:
        sso = IdTokens.from_env() if mode == "oidc" else None
    except SsoError as exc:
        raise settings.StartupError(str(exc)) from None
    db = Database.from_env()
    return create_app(db, Identity(db, settings.auth_secret(), sso=sso))

