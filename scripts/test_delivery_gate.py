#!/usr/bin/env python3
"""CI and the local one-click verifier must retain the same delivery gates."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_SUITES = (
    "verify_web.cjs",
    "verify_ai_failure.cjs",
    "verify_web_ai.cjs",
    "verify_relations.cjs",
)
PARITY_SUITES = (
    "verify_payoff_scene_parity_test.dart",
    "verify_payoff_drought_parity_test.dart",
)


def delivery_contract_errors(ci, local, analysis):
    errors = []
    for label, text in (("CI", ci), ("local verifier", local)):
        for required in (
            "scripts/verify_coverage.py",
            "scripts/package_windows.py",
            "scripts/build_windows.py",
            "scripts/smoke_windows_release.py",
            *WEB_SUITES,
            *PARITY_SUITES,
        ):
            if required not in text:
                errors.append(f"{label} is missing {required}")
    if "test/core/manuscript_parser_test.dart" not in ci:
        errors.append("CI is missing the Windows GBK decoder test")
    if "test/storage/manuscript_import_service_test.dart" not in ci:
        errors.append("CI is missing the Windows GBK import test")
    if "Windows Release startup and delivery smoke" not in ci:
        errors.append("CI is missing the packaged EXE delivery smoke")
    if "Compress-Archive" in ci:
        errors.append("CI still uses Compress-Archive instead of the portable package gate")
    if not re.search(r"(?m)^analyzer:\n(?:[ \t].*\n)*?[ \t]+exclude:\n[ \t]+- verify-logs/\*\*", analysis):
        errors.append("Dart analyzer does not exclude verify-logs artifacts")
    return errors


class DeliveryContractTest(unittest.TestCase):
    def test_repository_gates_are_complete(self):
        errors = delivery_contract_errors(
            (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"),
            (ROOT / "verify-novel.ps1").read_text(encoding="utf-8-sig"),
            (ROOT / "analysis_options.yaml").read_text(encoding="utf-8"),
        )
        self.assertEqual([], errors, "Delivery gate drift:\n" + "\n".join(errors))

    def test_removing_a_browser_suite_is_detected(self):
        ci = " ".join(WEB_SUITES + PARITY_SUITES) + " scripts/verify_coverage.py scripts/package_windows.py scripts/build_windows.py scripts/smoke_windows_release.py test/core/manuscript_parser_test.dart test/storage/manuscript_import_service_test.dart Windows Release startup and delivery smoke"
        local = ci
        analysis = "analyzer:\n  exclude:\n    - verify-logs/**\n"
        broken = local.replace("verify_relations.cjs", "")
        self.assertIn(
            "local verifier is missing verify_relations.cjs",
            delivery_contract_errors(ci, broken, analysis),
        )

    def test_legacy_packaging_is_detected(self):
        complete = " ".join(WEB_SUITES + PARITY_SUITES) + " scripts/verify_coverage.py scripts/package_windows.py scripts/build_windows.py scripts/smoke_windows_release.py test/core/manuscript_parser_test.dart test/storage/manuscript_import_service_test.dart Windows Release startup and delivery smoke"
        analysis = "analyzer:\n  exclude:\n    - verify-logs/**\n"
        self.assertIn(
            "CI still uses Compress-Archive instead of the portable package gate",
            delivery_contract_errors(complete + " Compress-Archive", complete, analysis),
        )


if __name__ == "__main__":
    unittest.main()
