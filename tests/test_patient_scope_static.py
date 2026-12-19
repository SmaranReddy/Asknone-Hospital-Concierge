"""Static half of the 'no bypass' check for the patient surface (the dynamic half is in tests/test_patient_auth.py).

Patient-facing UI modules receive a PatientScope as `store`. Every `store.<name>` they use must be a PatientScope method, so a
patient screen cannot reach an unscoped Store operation (another patient's record, staff actions) by accident. They must not
import the storage layer, the MIMIC package or the agent directly either.
"""
import ast
import unittest
from pathlib import Path

from asknone_hospital.auth.scope import PatientScope

ROOT = Path(__file__).resolve().parent.parent
PATIENT_UI = ("ui/concierge.py", "ui/landing.py", "ui/patient_login.py")
FORBIDDEN_IMPORTS = ("asknone_hospital.storage", "asknone_hospital.mimic", "asknone_hospital.agent")


def tree(rel):
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


class PatientUiUsesOnlyTheScope(unittest.TestCase):
    def test_every_store_call_in_patient_ui_is_a_scope_method(self):
        allowed = {n for n in dir(PatientScope) if not n.startswith("_")}
        for rel in PATIENT_UI:
            used = {node.attr for node in ast.walk(tree(rel))
                    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "store"}
            self.assertFalse(used - allowed, f"{rel} uses unscoped store operations: {sorted(used - allowed)}")

    def test_patient_ui_does_not_import_storage_mimic_or_the_agent(self):
        for rel in PATIENT_UI:
            for node in ast.walk(tree(rel)):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    names = [mod] + [f"{mod}.{a.name}" for a in node.names]
                for n in names:
                    self.assertFalse(any(n == f or n.startswith(f + ".") for f in FORBIDDEN_IMPORTS), f"{rel} imports {n}")

    def test_auth_package_never_imports_mimic(self):
        for path in (ROOT / "asknone_hospital" / "auth").glob("*.py"):
            src = path.read_text(encoding="utf-8")
            self.assertNotIn("mimic import", src, path.name)
            self.assertNotIn("import asknone_hospital.mimic", src, path.name)
            self.assertNotIn("from ..mimic", src, path.name)


if __name__ == "__main__":
    unittest.main()
