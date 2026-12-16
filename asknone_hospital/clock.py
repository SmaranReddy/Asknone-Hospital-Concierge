"""The coordination clock: real UTC time, or an explicitly configured SIMULATION time for synthetic demonstrations (ADR-016).

Two clocks exist in AskNone, on purpose:

- the SECURITY clock is always the real clock: patient and staff sessions, one-time codes, OIDC token freshness (`iat`),
  configuration-registry approvals and operational log lines. A simulation never changes when a session expires or whether a
  login is fresh.
- the COORDINATION clock (this module) is what the hospital timeline runs on: data-port freshness, SLA due times and
  escalation, roster coverage and on-duty assignment, scheduling, follow-ups, and the timestamps of coordination records
  (messages, handoffs, their audit events).

By default the coordination clock IS the real clock (`SystemClock`). A simulation is switched on only by

    ASKNONE_SIMULATED_TIME = "<simulation start, ISO 8601 with offset>@<real instant it corresponds to, ISO 8601 with offset>"
    e.g.  2026-12-15T10:00:00+05:30@2026-12-16T09:12:00+00:00

The simulation clock then ADVANCES at the real rate from that pair: now = start + (real now - real anchor). Both anchors are
explicit, so every process on the same database (the patient surface, the staff surface, scripts/worker.py) computes the same
simulation time; a clock anchored on process start would drift between them. It never freezes (a frozen clock would never breach
an SLA) and never runs at another rate.

What it deliberately does NOT do:
- it never rewrites, re-stamps or refreshes any record. Freshness rules (ports.read_domain: the domain's age limit and the
  5-minute future-skew rule) are unchanged; they are simply judged against the simulation time, so a synthetic snapshot reads as
  it did at its generation time, and goes stale in simulation time exactly as a real feed would in real time;
- it is refused in production (auth.settings.validate_startup) and on the default demo database (a scratch ASKNONE_DB_PATH is
  required), and a database records which timeline it was written on (`deployment_meta.timeline`), so simulated records are never
  read on the real clock and real-time records are never read on a simulated clock (storage.Store.bind_timeline);
- a malformed value is an error, never a silent fallback to the real clock.
"""
from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional

ENV = "ASKNONE_SIMULATED_TIME"
SYSTEM, SIMULATED = "system", "simulated"


class ClockError(ValueError):
    """ASKNONE_SIMULATED_TIME is set but cannot be used."""


class SystemClock:
    mode = SYSTEM
    simulated = False

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def describe(self) -> str:
        return "real time (UTC)"


class SimulatedClock:
    mode = SIMULATED
    simulated = True

    def __init__(self, start: datetime, real_anchor: datetime, real_clock=None):
        if start.tzinfo is None or real_anchor.tzinfo is None:
            raise ClockError("both simulation anchors need a UTC offset")
        self.start = start.astimezone(timezone.utc)
        self.real_anchor = real_anchor.astimezone(timezone.utc)
        self._real = real_clock or (lambda: datetime.now(timezone.utc))

    def now(self) -> datetime:
        return self.start + (self._real() - self.real_anchor)

    def describe(self) -> str:
        return f"SIMULATION TIME, started at {self.start.isoformat(timespec='seconds')} (real {self.real_anchor.isoformat(timespec='seconds')})"

    def spec(self) -> str:
        return f"{self.start.isoformat(timespec='seconds')}@{self.real_anchor.isoformat(timespec='seconds')}"


def _parse(text: str, what: str) -> datetime:
    try:
        dt = datetime.fromisoformat(text.strip())
    except ValueError:
        raise ClockError(f"{ENV}: the {what} is not an ISO 8601 time") from None
    if dt.tzinfo is None:
        raise ClockError(f"{ENV}: the {what} needs a UTC offset (for example +05:30 or +00:00)")
    return dt


@lru_cache(maxsize=16)
def _from_spec(spec: str):
    if "@" not in spec:
        raise ClockError(f"{ENV} must be '<simulation start>@<real anchor>' (both ISO 8601 with an offset); a single time is "
                         "ambiguous across processes")
    start, real = spec.split("@", 1)
    return SimulatedClock(_parse(start, "simulation start"), _parse(real, "real anchor"))


def from_env(env=None):
    """The configured coordination clock. Raises ClockError for a malformed value (never falls back to real time)."""
    import os
    spec = ((env if env is not None else os.environ).get(ENV) or "").strip()
    return _from_spec(spec) if spec else SystemClock()


def simulation_spec(start: datetime, real_anchor: Optional[datetime] = None) -> str:
    """The ASKNONE_SIMULATED_TIME value for a simulation that starts at `start` now (or at `real_anchor`)."""
    return SimulatedClock(start, real_anchor or datetime.now(timezone.utc)).spec()


def now() -> datetime:
    """Coordination time from the environment. Code holding a Store uses store.now(), which honours an injected clock."""
    return from_env().now()
