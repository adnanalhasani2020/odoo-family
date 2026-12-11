import unittest
from verify_odoo_log import verify


class TestRuntimeGate(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(verify("0 failed, 0 error(s) of 18 tests", 0), 18)
        self.assertEqual(verify("0 failures, 0 errors of 18 tests", 0), 18)

    def test_fail_closed(self):
        for log, rc in [
            ("", 0), ("0 failures, 0 errors of 0 tests", 0),
            ("1 failed, 0 error(s) of 18 tests", 0),
            ("0 failures, 1 errors of 18 tests", 0),
            ("0 failures, 0 errors of 18 tests", 1),
        ]:
            with self.subTest(log=log, rc=rc), self.assertRaises(ValueError):
                verify(log, rc)


if __name__ == "__main__":
    unittest.main()
