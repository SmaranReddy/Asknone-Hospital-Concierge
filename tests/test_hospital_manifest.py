"""Hospital capability manifest (ADR-008): parity with the old constants, strict validation, safety floor, loading, production guard."""
import copy
import json
import os
import tempfile
import unittest

from asknone_hospital import constants, hospital_config as hc
from asknone_hospital.auth import settings

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
SNAPSHOT = os.path.join(FIXTURES, "legacy_constants_snapshot.json")
HOSPITAL_B = os.path.join(FIXTURES, "hospital_b", "manifest.json")
NEW_TYPES = {f"{d}_information_request" for d in hc.DATA_DOMAINS}     # added with the data ports (ADR-008, ADR-011)
NEW_TEAMS = {"Front desk"}      # demo "talk to a person" team, held by the patient-relations coordinator (pilot fix, 2026-12)


def demo_raw():
    with open(hc.DEFAULT_MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)


class DemoManifestParity(unittest.TestCase):
    """The demo manifest must reproduce, exactly, the hospital-specific literals that used to live in constants.py."""

    @classmethod
    def setUpClass(cls):
        with open(SNAPSHOT, encoding="utf-8") as fh:
            cls.old = json.load(fh)
        cls.cfg = hc.default()

    def test_routing_roster_and_escalation_match_the_old_literals(self):
        profiles = {k: list(v) for k, v in self.cfg.profiles.items() if k not in NEW_TYPES}
        self.assertEqual(profiles, self.old["HANDOFF_PROFILES"])
        self.assertEqual(set(self.cfg.profiles) - set(self.old["HANDOFF_PROFILES"]), NEW_TYPES)
        self.assertEqual(list(self.cfg.fallback_profile), self.old["FALLBACK_PROFILE"])
        self.assertEqual({k: v for k, v in self.cfg.teams.items() if k not in NEW_TEAMS}, self.old["DEMO_STAFF"])
        self.assertEqual(set(self.cfg.teams) - set(self.old["DEMO_STAFF"]), NEW_TEAMS)
        self.assertEqual({str(k): v for k, v in self.cfg.stage_owners.items()}, self.old["STAGE_OWNERS"])
        self.assertEqual(list(self.cfg.escalation_chain), self.old["ESCALATION_CHAIN"])
        self.assertEqual(self.cfg.escalated_sla_minutes, self.old["ESCALATED_SLA_MINUTES"])

    def test_thresholds_followups_languages_and_info_match(self):
        self.assertEqual(self.cfg.wait_escalation_minutes, self.old["WAIT_ESCALATION_MINUTES"])
        self.assertEqual(self.cfg.bill_overrun_percent, self.old["BILL_OVERRUN_PERCENT"])
        self.assertEqual(list(self.cfg.followup_days), self.old["FOLLOWUP_DAYS"])
        self.assertEqual(list(self.cfg.languages), self.old["LANGUAGES_SUPPORTED"])
        self.assertEqual(dict(self.cfg.hospital_info), self.old["DEMO_HOSPITAL_INFO"])

    def test_symptom_routing_by_stage_matches_the_old_hard_coded_rule(self):
        old_rule = lambda stage: {8: "Care navigator / specialist nurse"}.get(        # noqa: E731  (agent._symptom_team, removed)
            stage, "Ward nurse-in-charge / treating doctor" if stage in (5, 6, 7) else "OPD nurse / consulting doctor")
        for stage in range(1, 9):
            self.assertEqual(self.cfg.team_for("symptom_report", stage), old_rule(stage))

    def test_compatibility_names_in_constants_are_a_read_only_view_of_the_demo(self):
        self.assertEqual(dict(constants.HANDOFF_PROFILES), dict(self.cfg.profiles))
        self.assertEqual(constants.ESCALATION_CHAIN, list(self.cfg.escalation_chain))
        with self.assertRaises(TypeError):
            constants.DEMO_STAFF["New team"] = "x"                     # MappingProxyType
        self.assertTrue(all("(demo)" in v or "on duty" in v or "on call" in v or "Operations head" in v
                            for v in constants.DEMO_STAFF.values()))

    def test_demo_manifest_is_labelled_demo_and_unapproved(self):
        self.assertEqual(self.cfg.approval["status"], "demo")
        self.assertIsNone(self.cfg.approval["approved_by"])
        self.assertFalse(self.cfg.approved)


class Validation(unittest.TestCase):
    """Strict, fail-closed validation: one negative test per rule, using a modified copy of the demo manifest."""

    def problems(self, mutate):
        raw = demo_raw()
        mutate(raw)
        return hc.validate(raw)

    def assertRejected(self, mutate, fragment):
        problems = self.problems(mutate)
        self.assertTrue(any(fragment in p for p in problems), f"{fragment!r} not in {problems}")
        with self.assertRaises(hc.ConfigError):
            raw = demo_raw()
            mutate(raw)
            hc.from_dict(raw)

    def route(self, raw, t):
        return raw["routing"]["handoff_types"][t]

    def test_the_bundled_manifests_are_valid(self):
        self.assertEqual(hc.validate(demo_raw()), [])
        self.assertEqual(hc.load(HOSPITAL_B).hospital_id, "fixture-hospital-b")

    def test_structure(self):
        self.assertRejected(lambda r: r.update(extra_section={}), "unknown keys ['extra_section']")
        self.assertRejected(lambda r: r.pop("escalation"), "missing ['escalation']")
        self.assertRejected(lambda r: r.update(schema_version=2), "schema_version must be 1")
        self.assertRejected(lambda r: r["hospital"].update(id="Demo Hospital!"), "hospital.id")
        self.assertRejected(lambda r: r["approval"].update(status="approved"), "approved_by is required")
        self.assertRejected(lambda r: r["approval"].update(status="live"), "approval.status")
        self.assertRejected(lambda r: r.update(languages=["Hindi"]), "includes English")
        self.assertRejected(lambda r: r.update(languages=["English", "Tamil"]), "languages")
        self.assertRejected(lambda r: r["hospital_info"].pop("food"), "hospital_info is missing ['food']")

    def test_teams_and_routes(self):
        self.assertRejected(lambda r: self.route(r, "clinical_question").update(team="Nobody"), "'Nobody' is not a defined team")
        self.assertRejected(lambda r: r["routing"]["handoff_types"].pop("bill_overrun"), "no route for ['bill_overrun']")
        self.assertRejected(lambda r: r["routing"]["handoff_types"].update(made_up=dict(self.route(r, "bill_overrun"))),
                            "types the core never raises: ['made_up']")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(accept_sla_minutes=0), "accept_sla_minutes must be a positive")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(accept_sla_minutes=True), "accept_sla_minutes must be a positive")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(resolve_sla_minutes=10), "resolve SLA is shorter")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(priority="LOW"), "priority must be one of")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(reason=" "), "reason must be non-empty")
        self.assertRejected(lambda r: self.route(r, "bill_overrun").update(owner="x"), "unknown keys ['owner']")
        self.assertRejected(lambda r: self.route(r, "symptom_report")["team_by_stage"].update({"9": "Treating doctor"}), "team_by_stage")
        self.assertRejected(lambda r: self.route(r, "symptom_report")["team_by_stage"].update({"1": "Nobody"}), "team_by_stage[1]")
        self.assertRejected(lambda r: r["routing"]["fallback"].update(team=None), "routing.fallback.team is required")
        self.assertRejected(lambda r: r["journey"]["stage_owners"].pop("8"), "exactly the keys '1' to '8'")
        self.assertRejected(lambda r: r["journey"]["stage_owners"].update({"3": "Nobody"}), "stage_owners[3]")
        self.assertRejected(lambda r: r["teams"]["Treating doctor"].update(contact=""), "contact must be text or null")

    def test_safety_floor_cannot_be_configured_away(self):
        for t in hc.SAFETY_CRITICAL_TYPES:
            self.assertRejected(lambda r, t=t: self.route(r, t).update(priority="HIGH"), "priority must stay URGENT")
            self.assertRejected(lambda r, t=t: self.route(r, t).update(team=None), "a named team is required")
            self.assertRejected(lambda r, t=t: self.route(r, t).update(accept_sla_minutes=hc.SAFETY_ACCEPT_SLA_CEILING_MINUTES + 1),
                                "accept SLA must be at most")
            self.assertRejected(lambda r, t=t: self.route(r, t).update(team_by_stage={"1": "Treating doctor"}),
                                "team_by_stage is not allowed")

    def test_escalation_thresholds_and_followups(self):
        self.assertRejected(lambda r: r["escalation"].update(chain=[]), "escalation.chain must be a non-empty list")
        self.assertRejected(lambda r: r["escalation"].update(chain=["Nobody"]), "escalation.chain team 'Nobody'")
        self.assertRejected(lambda r: r["escalation"]["chain"].append(r["escalation"]["chain"][0]), "repeats a team")
        self.assertRejected(lambda r: r["escalation"].update(escalated_sla_minutes=-5), "escalated_sla_minutes")
        self.assertRejected(lambda r: r["thresholds"].update(wait_escalation_minutes=0), "wait_escalation_minutes")
        self.assertRejected(lambda r: r["thresholds"].update(bill_overrun_percent=0), "bill_overrun_percent")
        self.assertRejected(lambda r: r.update(followup_days=[7, 3]), "strictly increasing")
        self.assertRejected(lambda r: r.update(followup_days=[]), "followup_days")

    def test_data_domains(self):
        self.assertRejected(lambda r: r["data_domains"]["insurance"].update(adapter="fhir_r4"), "not implemented in this build")
        self.assertRejected(lambda r: r["data_domains"]["billing"].update(adapter="hl7v2_inbox"), "not implemented in this build")
        self.assertRejected(lambda r: r["data_domains"]["billing"].update(adapter="spreadsheet_magic"), "is unknown")
        self.assertRejected(lambda r: r["data_domains"].pop("billing"), "data_domains is missing ['billing']")
        self.assertRejected(lambda r: r["data_domains"].update(pharmacy={"adapter": "unavailable", "owner_team": "Treating doctor"}),
                            "unknown keys ['pharmacy']")
        self.assertRejected(lambda r: r["data_domains"]["billing"].update(owner_team="Nobody"), "owner_team 'Nobody'")
        self.assertRejected(lambda r: r["data_domains"]["billing"].update(max_age_minutes=0), "max_age_minutes")

    def test_every_problem_is_reported_at_once(self):
        def two_errors(r):
            r["thresholds"]["wait_escalation_minutes"] = 0
            r["escalation"]["chain"] = ["Nobody"]
        problems = self.problems(two_errors)
        self.assertTrue(any("wait_escalation" in p for p in problems) and any("Nobody" in p for p in problems), problems)


class Loading(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, raw, name="m.json"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw if isinstance(raw, str) else json.dumps(raw))
        return path

    def test_unreadable_or_malformed_files_fail_closed(self):
        with self.assertRaises(hc.ConfigError) as ctx:
            hc.load(os.path.join(self.tmp.name, "missing.json"))
        self.assertIn("cannot read", str(ctx.exception))
        with self.assertRaises(hc.ConfigError) as ctx:
            hc.load(self.write("{not json"))
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_active_manifest_follows_the_environment_variable(self):
        self.assertEqual(hc.active({}).hospital_id, "demo-hospital")
        self.assertEqual(hc.active({hc.ENV_VAR: HOSPITAL_B}).hospital_id, "fixture-hospital-b")
        hc._cache.clear()

    def test_fingerprint_identifies_the_exact_configuration(self):
        raw = demo_raw()
        self.assertEqual(hc.from_dict(raw).fingerprint, hc.from_dict(copy.deepcopy(raw)).fingerprint)
        raw["thresholds"]["wait_escalation_minutes"] = 46
        self.assertNotEqual(hc.from_dict(raw).fingerprint, hc.default().fingerprint)

    def test_a_loaded_manifest_cannot_be_changed_in_place(self):
        cfg = hc.default()
        with self.assertRaises(TypeError):
            cfg.teams["Treating doctor"] = "someone else"
        with self.assertRaises(TypeError):
            cfg.stage_owners[1] = "x"


class ProductionGuard(unittest.TestCase):
    PROD = {"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
            "ASKNONE_APP_SURFACE": "patient", "ASKNONE_AUTH_SECRET": "p" * 40}

    def test_the_demo_manifest_and_synthetic_adapters_are_production_blockers(self):
        # ADR-010: production no longer reads the file at startup (a file's approval is self-declared); these blockers are applied
        # to the registry's active version instead (tests/test_config_registry.py, Production).
        problems = hc.production_blockers(hc.default())
        self.assertTrue(any("approval status is 'demo'" in p for p in problems), problems)
        self.assertTrue(any("prototype_record" in p for p in problems), problems)
        self.assertTrue(any("self-declared" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_CONFIG_SOURCE": "file"})))

    def test_an_approved_manifest_without_synthetic_adapters_is_eligible(self):
        self.assertEqual(hc.production_blockers(hc.load(HOSPITAL_B)), [])
        self.assertEqual(settings.validate_startup({**self.PROD, hc.ENV_VAR: HOSPITAL_B}), [])

    def test_a_draft_manifest_is_refused_in_production_even_with_real_adapters(self):
        with open(HOSPITAL_B, encoding="utf-8") as fh:
            raw = json.load(fh)
        raw["approval"] = {"status": "draft", "approved_by": None, "approved_at": None}
        self.assertTrue(any("'draft'" in p for p in hc.production_blockers(hc.from_dict(raw))))

    def test_an_invalid_manifest_stops_every_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.json")
            raw = demo_raw()
            raw["routing"]["handoff_types"]["urgent_safety_escalation"]["priority"] = "NORMAL"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
            problems = settings.validate_startup({hc.ENV_VAR: path})              # development defaults
            self.assertTrue(any("priority must stay URGENT" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
