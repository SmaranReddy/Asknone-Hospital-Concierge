"""The multi-tenant backend: many hospitals, one PostgreSQL database, one process (ADR-022, MULTI_TENANCY.md).

It wraps the existing coordination core (Store, StaffScope, PatientScope, workflow, roster, config registry); no coordination rule
lives here. The Streamlit demo never imports this package and keeps running on SQLite.
"""
