#!/usr/bin/env python3
"""Coverage gate accepts valid LCOV and rejects false-green reports."""
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_coverage import coverage_errors, read_lcov  # noqa: E402


class CoverageGateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.lcov = Path(self.temp.name) / "lcov.info"

    def write(self, text):
        self.lcov.write_text(text, encoding="utf-8")

    def test_reads_counts_and_normalizes_windows_paths(self):
        self.write(
            "SF:lib\\example.dart\nLF:2\nLH:1\nend_of_record\n"
            "SF:./lib/other.dart\nLF:3\nLH:3\nend_of_record\n"
        )
        covered, hit, total = read_lcov(self.lcov)
        self.assertEqual({"lib/example.dart", "lib/other.dart"}, covered)
        self.assertEqual((4, 5), (hit, total))

    def test_low_coverage_fails(self):
        self.write("SF:lib/example.dart\nLF:10\nLH:7\nend_of_record\n")
        self.assertTrue(any("below 80.0%" in error for error in coverage_errors(self.lcov)))

    def test_missing_required_production_file_fails(self):
        self.write("SF:lib/example.dart\nLF:1\nLH:1\nend_of_record\n")
        errors = coverage_errors(self.lcov, required={"lib/required.dart"})
        self.assertIn("required production files missing from coverage: lib/required.dart", errors)

    def test_missing_file_fails(self):
        errors = coverage_errors(self.lcov, required=set())
        self.assertTrue(any("missing" in error for error in errors))

    def test_zero_denominator_fails(self):
        self.write("SF:lib/example.dart\nLF:0\nLH:0\nend_of_record\n")
        self.assertIn("coverage denominator is zero", coverage_errors(self.lcov, required=set()))

    def test_invalid_counts_fail(self):
        self.write("SF:lib/example.dart\nLF:2\nLH:3\nend_of_record\n")
        self.assertTrue(any("Invalid LCOV counts" in error for error in coverage_errors(self.lcov)))

    def test_truncated_record_fails(self):
        self.write("SF:lib/example.dart\nLH:1\n")
        self.assertTrue(any("missing LF/LH" in error for error in coverage_errors(self.lcov)))

    def test_missing_end_marker_fails_instead_of_dropping_counts(self):
        self.write("SF:lib/example.dart\nLF:1\nLH:1\n")
        self.assertTrue(any("missing end_of_record" in error for error in coverage_errors(self.lcov)))


if __name__ == "__main__":
    unittest.main()
