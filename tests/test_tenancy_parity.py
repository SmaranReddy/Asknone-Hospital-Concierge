"""The EXISTING coordination tests, unchanged, with PgStore in place of the SQLite Store (ADR-022): each test gets its own new hospital in
one shared PostgreSQL database. This is the evidence that the multi-tenant backend keeps the coordination rules.

ASKNONE_PARITY=<module>[:<class>],... runs a part of it (parallel runs). NOT_APPLICABLE lists what is left out, and why.
"""
import importlib
import os
import sys
import unittest
from unittest import mock

from tests import tenancy_helpers as th

MODULES = ("test_human_handoff", "test_memory", "test_journey_stages", "test_pain_points", "test_prototype", "test_reliability", "test_reopen",
           "test_followups", "test_scheduling", "test_safety", "test_repeat", "test_prescriptions", "test_insights", "test_metrics", "test_patient_auth",
           "test_identity_check", "test_data_ports", "test_data_ports_domains", "test_roster", "test_booking_picks", "test_language_context", "test_config_registry", "test_staff_auth")
SQLITE = "reads or prepares the SQLite file itself"
SCREEN = "opens the Streamlit demo, which runs on SQLite"
SIGN_IN = "the backend has its own sign-in: test_tenancy_rbac.SignIn"
CONFIG = "test_tenancy_demo.Configuration checks it on PostgreSQL"
NOT_APPLICABLE = {
    "test_config_registry.Lifecycle.test_tampered_content_is_refused": CONFIG,
    "test_config_registry.Lifecycle.test_invalid_or_foreign_content_is_never_stored": CONFIG,
    "test_config_registry.Lifecycle.test_rollback_reactivates_an_earlier_approved_version": CONFIG,
    "test_config_registry.Production.test_production_refuses_demo_approvals_and_synthetic_adapters": "the backend refuses production altogether",
    "test_config_registry.Production.test_production_needs_the_registry_not_a_self_declared_file": "start-up settings of the Streamlit app",
    "test_config_registry.Production.test_a_verified_approval_of_a_real_adapter_configuration_is_served": "the backend refuses production altogether",
    "test_config_registry.ConfigurationScreen.test_editor_proposes_and_approver_approves_through_the_ui": SCREEN,
    "test_staff_auth.SignIn.test_a_code_signs_in_once_and_the_principal_comes_from_the_directory": SIGN_IN,
    "test_staff_auth.SignIn.test_codes_expire": SIGN_IN,
    "test_staff_auth.SignIn.test_tokens_and_codes_are_never_stored_in_clear": SIGN_IN,
    "test_staff_auth.SignIn.test_unknown_account_gets_the_same_answer_and_no_code": SIGN_IN,
    "test_staff_auth.SignIn.test_wrong_codes_lock_the_challenge_and_cooldown_applies": SIGN_IN,
    "test_staff_auth.Configuration.test_a_non_demo_directory_needs_an_identity_provider": SIGN_IN,
    "test_staff_auth.Configuration.test_production_refuses_demo_staff_sign_in_and_unconfigured_oidc": SIGN_IN,
    "test_staff_auth.StaffSignInUi.test_staff_sections_need_a_verified_staff_session": SCREEN,
    "test_memory.Lifecycle.test_legacy_flat_reported_blob_is_migrated_into_structured_memory": SQLITE,
    "test_prescriptions.Storage.test_a_database_created_before_the_table_existed_upgrades_in_place": SQLITE,
    "test_prescriptions.Storage.test_reset_demo_data_still_works": "the shared database refuses a reset",
    "test_patient_auth.OtpRules.test_codes_and_numbers_are_never_stored_raw": SQLITE,
    "test_patient_auth.Sessions.test_tokens_are_random_and_stored_only_as_hashes": SQLITE,
    "test_insights.MetricDefinitions.test_missing_history_falls_back_to_the_row_and_is_reported": "deletes audit events, which the backend's role may not do",
    "test_insights.SyntheticHospitals.test_each_hospital_sees_only_its_own_teams_and_sources": "compares a fixed hospital id; see test_tenancy_demo",
    "test_insights.DashboardPage.test_a_coordinator_gets_no_figures": SCREEN,
    "test_insights.DashboardPage.test_supervisor_sees_the_dashboard_and_can_ask": SCREEN,
    "test_reliability.RobustnessAndErrors.test_hostile_and_odd_input_is_stored_verbatim_and_safe": "PostgreSQL cannot store NUL; see test_tenancy_isolation",
    "test_reliability.Migration.test_legacy_database_is_migrated_in_place_and_remains_usable": SQLITE,
    "test_reliability.Migration.test_legacy_silenced_conversations_are_released_and_legacy_closures_are_not_reopened": SQLITE,
    "test_reliability.Migration.test_an_older_demo_database_opens_and_works": SQLITE,
    "test_reliability.Persistence.test_reset_demo_data_restores_seed_values_and_clears_runtime_data": "the shared database refuses a reset",
    "test_data_ports.TenantBinding.test_a_database_belongs_to_one_hospital": "one file per hospital is the SQLite rule",
    "test_data_ports.TenantBinding.test_configuration_changes_for_the_same_hospital_are_audited_once": "compares fingerprints of a fixed hospital id",
    "test_data_ports.SecondHospital.test_handoff_audit_records_which_configuration_routed_it": "compares a fixed hospital id",
    "test_roster.Pages.test_auditor_sees_operations_and_a_coordinator_does_not": SCREEN,
    "test_roster.Pages.test_supervisor_sees_roster_and_operations": SCREEN,
}


def refuse(_store):
    raise AssertionError("this test opened a SQLite store: it would prove nothing about PostgreSQL")


class OnPostgres(unittest.TestSuite):
    """Runs its tests with the storage engine swapped."""

    def __init__(self, tests=(), module=None):
        super().__init__(tests)
        self.module = module

    def run(self, result, debug=False):
        from asknone_hospital import storage
        from asknone_hospital.staff import runtime as staff_runtime
        sqlite_store = storage.Store
        patches = [mock.patch.object(storage, "Store", th.store_factory), mock.patch.object(staff_runtime, "build", th.staff_auth_factory),
                   mock.patch.object(sqlite_store, "init_db", refuse)]
        # Also in the modules a test borrows its base class from: patching only its own module left it on SQLite without anybody noticing.
        patches += [mock.patch.object(m, "Store", th.store_factory) for name, m in list(sys.modules.items())
                    if name.startswith("tests.") and getattr(m, "Store", None) is sqlite_store]
        base = getattr(self.module, "Base", None)
        if hasattr(base, "raw"):                          # leak checks must search PostgreSQL, not an empty SQLite file
            patches.append(mock.patch.object(base, "raw", lambda case: th.dump(case.store)))
        if hasattr(self.module, "demo_raw"):
            patches += [mock.patch.object(self.module, "demo_raw", th.own_id(self.module.demo_raw)),
                        mock.patch.object(self.module.cr, "runtime_hospital", th.runtime_hospital)]
        for p in patches:
            p.start()
        try:
            return super().run(result, debug)
        finally:
            for p in reversed(patches):
                p.stop()


@th.needs_postgres
class Available(unittest.TestCase):
    def test_a_real_postgresql_server_runs_these_tests(self):
        with th.db().control() as con:
            self.assertGreaterEqual(int(con.execute("SHOW server_version_num").fetchone()["server_version_num"]), 150000)


def _each(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _each(t)
        else:
            yield t


def load_tests(loader, standard_tests, pattern):
    out = unittest.TestSuite([standard_tests])
    if not th.READY:
        return out
    part = [x.partition(":") for x in (os.environ.get("ASKNONE_PARITY") or ",".join(MODULES)).split(",")]
    for name, _, cls in part:
        module = importlib.import_module(f"tests.{name}")
        tests = [t for t in _each(loader.loadTestsFromModule(module))
                 if t.id().split(".", 1)[1] not in NOT_APPLICABLE and (not cls or type(t).__name__ == cls)]
        out.addTest(OnPostgres(tests, module))
    return out
