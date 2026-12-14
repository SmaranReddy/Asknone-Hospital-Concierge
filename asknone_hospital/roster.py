"""Staff roster: who is on duty for which team, and deterministic person assignment (ADR-012).

The manifest names TEAMS and one configured contact per team; that never guaranteed anyone would accept. The roster adds
people and time:

- A shift is (staff member, team, start, end, primary|backup), stored in UTC. Weekends, nights and holidays are simply the
  absence of shifts: nothing is assumed about who works when.
- Assignment for a team at time t (deterministic, audited by the caller):
    1. on-duty PRIMARY members, then on-duty BACKUP members; ties broken by shift start, then staff id;
       people already tried for this request are skipped (a missed accept moves to the next person);
    2. if the team has no roster data in the last 7 days (ROSTER_WINDOW): the manifest's configured contact (basis 'configured_contact', the pre-roster
       behaviour), so an incomplete roster never silently drops the old routing;
    3. if the team has roster data but nobody is on duty: no person (basis 'nobody_on_duty'). The request stays with the TEAM
       queue, is audited as unstaffed, and its SLA clock keeps running into the escalation chain; an URGENT request is due
       immediately so the chain is reached without waiting for the accept SLA.
- Only active directory accounts that belong to the team are ever assigned.

Sources: demo shifts (seed_demo_roster, fabricated "(demo)" staff) and shifts entered by an authenticated supervisor
(roster.manage). A hospital rostering-system adapter is not built.
"""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

ROLES = ("primary", "backup")
MAX_SHIFT = timedelta(hours=24)

SCHEMA = """
CREATE TABLE IF NOT EXISTS roster_shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, hospital_id TEXT NOT NULL, staff_id TEXT NOT NULL, team TEXT NOT NULL,
    starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, role TEXT NOT NULL, source TEXT NOT NULL, created_by TEXT NOT NULL,
    created_at TEXT NOT NULL, cancelled_at TEXT, cancelled_by TEXT, cancel_reason TEXT);
CREATE INDEX IF NOT EXISTS idx_roster_team ON roster_shifts(hospital_id, team, starts_at)
"""


class RosterError(ValueError):
    pass


@dataclass(frozen=True)
class Assignment:
    team: str
    person: Optional[str]          # display label for the person (or the configured contact), None when nobody is on duty
    staff_id: Optional[str]        # directory account, when a rostered person was chosen
    basis: str                     # roster | configured_contact | nobody_on_duty


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def ensure_schema(con):
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            con.execute(stmt)


def _has_table(con, name) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def on_duty(con, hospital_id: str, team: str, now: datetime) -> list:
    """Active, team-member staff on duty now, in assignment order: [(staff_id, display_name, role)]."""
    if not (_has_table(con, "roster_shifts") and _has_table(con, "staff_accounts")):
        return []
    t = _iso(now)
    rows = con.execute("""SELECT r.staff_id, a.display_name, r.role, r.starts_at, a.teams_json FROM roster_shifts r
        JOIN staff_accounts a ON a.staff_id = r.staff_id AND a.active = 1 AND a.hospital_id = r.hospital_id
        WHERE r.hospital_id=? AND r.team=? AND r.cancelled_at IS NULL AND r.starts_at <= ? AND r.ends_at > ?""",
                       (hospital_id, team, t, t)).fetchall()
    rows = [r for r in rows if team in json.loads(r["teams_json"])]              # still a member of the team
    rows.sort(key=lambda r: (ROLES.index(r["role"]), r["starts_at"], r["staff_id"]))
    seen, out = set(), []
    for r in rows:
        if r["staff_id"] not in seen:
            seen.add(r["staff_id"])
            out.append((r["staff_id"], r["display_name"], r["role"]))
    return out


ROSTER_WINDOW = timedelta(days=7)


def team_has_roster(con, hospital_id: str, team: str, now: datetime) -> bool:
    """Whether the roster is authoritative for this team: it has a shift (cancelled ones included, since a cancellation means
    "unavailable") ending within the last ROSTER_WINDOW or later. A team whose roster has lapsed for longer falls back to its
    configured contact rather than being reported uncovered forever."""
    return _has_table(con, "roster_shifts") and con.execute(
        "SELECT 1 FROM roster_shifts WHERE hospital_id=? AND team=? AND ends_at > ? LIMIT 1",
        (hospital_id, team, _iso(now - ROSTER_WINDOW))).fetchone() is not None


def assign(con, hospital, team: str, now: datetime, exclude=()) -> Assignment:
    """Deterministic person for a team at `now` (see the module docstring)."""
    for staff_id, name, _role in on_duty(con, hospital.hospital_id, team, now):
        if staff_id not in exclude:
            return Assignment(team, name, staff_id, "roster")
    if team_has_roster(con, hospital.hospital_id, team, now):
        return Assignment(team, None, None, "nobody_on_duty")
    return Assignment(team, hospital.contact_for(team), None, "configured_contact")


def coverage(con, hospital, now: datetime) -> list:
    """Per manifest team: who is on duty now, and whether the team runs on the roster or on its configured contact."""
    out = []
    for team in hospital.teams:
        duty = on_duty(con, hospital.hospital_id, team, now)
        out.append({"team": team, "on_duty": [f"{n} ({r})" for _, n, r in duty],
                    "basis": "roster" if duty else ("nobody_on_duty" if team_has_roster(con, hospital.hospital_id, team, now)
                                                     else "configured_contact")})
    return out


# ---------------------------------------------------------------------------------------------------------------- changes
def add_shift(store, scope, staff_id: str, team: str, starts: datetime, ends: datetime, role: str = "primary") -> int:
    """A supervisor enters a shift (roster.manage). The person must be an active member of a manifest team."""
    p = scope.require("roster.manage")
    if role not in ROLES:
        raise RosterError(f"role must be one of {ROLES}")
    if team not in store.hospital.teams:
        raise RosterError(f"{team!r} is not a team of {store.hospital.hospital_id}")
    if starts.tzinfo is None or ends.tzinfo is None:
        raise RosterError("shift times must carry a time zone (they are stored in UTC)")
    if not (starts < ends <= starts + MAX_SHIFT):
        raise RosterError("a shift must end after it starts and last at most 24 hours")
    with store.connect() as con:
        ensure_schema(con)
        acct = con.execute("SELECT * FROM staff_accounts WHERE staff_id=? AND hospital_id=? AND active=1",
                           (staff_id, store.hospital.hospital_id)).fetchone()
        if not acct or team not in json.loads(acct["teams_json"]):
            raise RosterError(f"{staff_id} is not an active member of {team!r}")
        cur = con.execute("""INSERT INTO roster_shifts(hospital_id,staff_id,team,starts_at,ends_at,role,source,created_by,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (store.hospital.hospital_id, staff_id, team, _iso(starts), _iso(ends), role,
                                         "staff_entered", p.staff_id, _iso(datetime.now(timezone.utc))))
        store._audit(con, None, None, None, p.label, "roster.shift_added",
                     {"shift": cur.lastrowid, "staff_id": staff_id, "team": team, "starts_at": _iso(starts), "ends_at": _iso(ends),
                      "role": role, "by": p.staff_id})
        return cur.lastrowid


def cancel_shift(store, scope, shift_id: int, reason: str) -> bool:
    """Someone is unavailable (sick, called away): their shift stops counting at once."""
    p = scope.require("roster.manage")
    if not (reason or "").strip():
        raise RosterError("a reason is required")
    with store.connect() as con:
        ensure_schema(con)
        cur = con.execute("""UPDATE roster_shifts SET cancelled_at=?, cancelled_by=?, cancel_reason=? WHERE id=? AND hospital_id=?
            AND cancelled_at IS NULL""", (_iso(datetime.now(timezone.utc)), p.staff_id, reason, shift_id, store.hospital.hospital_id))
        if cur.rowcount != 1:
            return False
        store._audit(con, None, None, None, p.label, "roster.shift_cancelled", {"shift": shift_id, "reason": reason, "by": p.staff_id})
        return True


def list_shifts(store, now: datetime, hours: int = 24) -> list:
    with store.connect(write=False) as con:
        if not _has_table(con, "roster_shifts"):
            return []
        return [dict(r) for r in con.execute("""SELECT * FROM roster_shifts WHERE hospital_id=? AND cancelled_at IS NULL
            AND ends_at > ? AND starts_at < ? ORDER BY team, starts_at, staff_id""",
                                              (store.hospital.hospital_id, _iso(now), _iso(now + timedelta(hours=hours)))).fetchall()]


def seed_demo_roster(store, day: datetime) -> int:
    """Fabricated demo shifts for one UTC day: every demo account works 08:00-20:00 as primary for its teams, and the second
    member of a team (if any) is its backup. 20:00-08:00 is deliberately uncovered, to show the unstaffed path."""
    start = day.astimezone(timezone.utc).replace(hour=8, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=12)
    n = 0
    with store.connect() as con:
        ensure_schema(con)
        accounts = con.execute("SELECT * FROM staff_accounts WHERE hospital_id=? AND active=1 ORDER BY staff_id",
                               (store.hospital.hospital_id,)).fetchall()
        members = {}
        for a in accounts:
            for team in json.loads(a["teams_json"]):
                members.setdefault(team, []).append(a["staff_id"])
        for team, ids in members.items():
            for i, sid in enumerate(ids):
                con.execute("""INSERT INTO roster_shifts(hospital_id,staff_id,team,starts_at,ends_at,role,source,created_by,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (store.hospital.hospital_id, sid, team, _iso(start), _iso(end),
                                                   "primary" if i == 0 else "backup", "demo", "demo-seed", _iso(start)))
                n += 1
    return n
