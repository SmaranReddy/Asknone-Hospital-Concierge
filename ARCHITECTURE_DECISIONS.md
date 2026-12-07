# Architecture Decision Records

Record every significant technical decision here: what was decided, why, and what it costs. Supersede a record with a new ADR; don't edit history.

**Template:**
- **ADR-NNN: Title**
- **Status:** Proposed | Accepted | Superseded by ADR-NNN
- **Date:**
- **Context:** the requirement, and the constraints that are actually known
- **Options considered:** with their trade-offs
- **Decision:**
- **Consequences:** costs, risks, follow-ups

---

## ADR-001: Prototype is the behavioural reference during migration

- **Status:** Accepted
- **Date:** 2026-12-07
- **Context:** The Streamlit prototype encodes handoff, safety and memory rules backed by 263 tests. A production backend is to be built.
- **Decision:** Keep the prototype running, unchanged, until the new backend reaches parity under equivalent tests. Port its tested invariants rather than rewriting them from memory.
- **Consequences:** Two codebases exist for a while. Parity tests are required before the prototype is retired.

## ADR-002: Production backend stack (open proposal)

- **Status:** Proposed. Not yet evaluated for adoption.
- **Date:** 2026-12-07
- **Context:** `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` proposes:
  - a FastAPI modular monolith;
  - PostgreSQL with SQLAlchemy 2.x and Alembic;
  - a Postgres-backed job queue (no Redis);
  - SSE;
  - ports-and-adapters integrations, read-only first;
  - Claude Sonnet behind a deterministic safety floor.
- **Decision:** Pending. Before implementation, evaluate each choice against the requirements, then accept it, change it, or reject it in separate ADRs.
