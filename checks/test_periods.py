import importlib.util
from datetime import datetime
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "matjari_family_commerce" / "periods.py"
spec = importlib.util.spec_from_file_location("family_periods", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PeriodTests(unittest.TestCase):
    def test_leap_month(self):
        self.assertEqual(module.bounds("monthly", datetime(2028, 2, 29, 23, 59)),
                         (datetime(2028, 2, 1), datetime(2028, 3, 1)))

    def test_year_rollover(self):
        self.assertEqual(module.bounds("monthly", datetime(2026, 12, 31)),
                         (datetime(2026, 12, 1), datetime(2027, 1, 1)))

    def test_week(self):
        self.assertEqual(module.bounds("weekly", datetime(2026, 12, 13, 23)),
                         (datetime(2026, 12, 7), datetime(2026, 12, 14)))
        self.assertEqual(module.bounds("weekly", datetime(2026, 12, 14))[0],
                         datetime(2026, 12, 14))

    def test_day(self):
        self.assertEqual(module.bounds("daily", datetime(2026, 12, 31, 23, 59)),
                         (datetime(2026, 12, 31), datetime(2027, 1, 1)))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            module.bounds("yearly", datetime(2026, 12, 31))


if __name__ == "__main__":
    unittest.main()
