"""The catalogue and the permission matrix say what the code does (ADR-027)."""
import unittest

from asknone_hospital import hospital_config
from scripts import metric_catalog


class Documents(unittest.TestCase):
    def test_they_are_up_to_date(self):
        for name, make in metric_catalog.FILES.items():
            self.assertEqual((hospital_config.ROOT / name).read_text(encoding="utf-8"), make(), f"{name}: run scripts/metric_catalog.py")


if __name__ == "__main__":
    unittest.main()
