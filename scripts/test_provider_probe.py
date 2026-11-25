#!/usr/bin/env python3
"""Provider 验收探针的 dry-run、脱敏与 SSE 解析回归。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tool"))
import provider_probe as probe  # noqa: E402


class ProviderProbeTest(unittest.TestCase):
    def test_redact_removes_nested_secrets_and_key_patterns(self):
        secrets = ["sk-real-secret"]
        value = {"error": "sk-real-secret sk-other", "items": ["sk-real-secret"]}
        cleaned = probe.redact(value, secrets)
        self.assertNotIn("sk-real-secret", json.dumps(cleaned))
        self.assertNotIn("sk-other", json.dumps(cleaned))

    def test_reasoning_leak_is_detected(self):
        self.assertTrue(probe.reasoning_leak("</think_24b82c79><think>The user asks: x</think>答案"))
        self.assertTrue(probe.reasoning_leak("The user asks: x"))
        self.assertFalse(probe.reasoning_leak("雨夜里有脚步声。"))

    def test_parse_sse_content_reasoning_done_and_bad_line(self):
        self.assertEqual(
            {"done": False, "content": "正文", "reasoning": "思考"},
            probe.parse_sse_line('data: {"choices":[{"delta":{"content":"正文","reasoning_content":"思考"}}]}'),
        )
        self.assertEqual({"done": True}, probe.parse_sse_line("data: [DONE]"))
        self.assertIsNone(probe.parse_sse_line("data: {bad"))
        self.assertIsNone(probe.parse_sse_line(": ping"))

    def test_dry_run_never_calls_network(self):
        with mock.patch.dict(os.environ, {"TEST_PROVIDER_KEY": "secret"}, clear=True), \
                mock.patch.object(probe, "probe_key") as run_probe:
            code = probe.main(["--key-env", "TEST_PROVIDER_KEY"])
        self.assertEqual(0, code)
        run_probe.assert_not_called()

    def test_missing_key_fails_before_network(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(probe, "probe_key") as run_probe:
            code = probe.main(["--key-env", "MISSING_KEY", "--yes"])
        self.assertEqual(2, code)
        run_probe.assert_not_called()

    def test_low_budget_requires_writing(self):
        with self.assertRaises(SystemExit):
            probe.main(["--key-env", "TEST_PROVIDER_KEY", "--check-low-budget"])

    def test_report_is_redacted_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            fake_report = {"failures": [], "error": "sk-real-secret"}
            with mock.patch.dict(os.environ, {"TEST_PROVIDER_KEY": "sk-real-secret"}, clear=True), \
                    mock.patch.object(probe, "probe_key", return_value=fake_report):
                code = probe.main([
                    "--key-env", "TEST_PROVIDER_KEY",
                    "--yes", "--output", str(output),
                ])
            self.assertEqual(0, code)
            text = output.read_text(encoding="utf-8")
            self.assertNotIn("sk-real-secret", text)
            self.assertIn("***", text)


if __name__ == "__main__":
    unittest.main()
