#!/usr/bin/env python3
"""作者研究采样验收报告的通过、失败与数据完整性回归。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tool"))

import author_study_common as common  # noqa: E402
import author_study_report as report  # noqa: E402


class AuthorStudyReportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "study1"
        (self.root / "samples").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def add_sample(self, sample_id, content, status="ok", usage=None, prompt_messages=None, write_file=True, run_id="run1", profile="intern-flash"):
        messages = prompt_messages or [{"role": "user", "content": "写场景"}]
        relative = f"samples/{sample_id}.txt"
        if write_file:
            common.write_text_atomic(self.root / relative, content)
        row = {
            "sample_id": sample_id,
            "run_id": run_id,
            "profile": profile,
            "status": status,
            "content": content,
            "text_file": relative if write_file else None,
            "words": common.count_words(content),
            "messages": messages,
            "prompt_sha256": report.prompt_hash(messages),
            "usage": usage or {"known": True, "input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "elapsed_ms": 1000,
            "first_content_ms": 200,
            "logical_request_id": "req-" + sample_id,
            "failure_reason": "" if status == "ok" else "http_error",
        }
        common.append_jsonl(self.root / "samples.jsonl", row)
        common.append_jsonl(self.root / "api_calls.jsonl", {
            "logical_request_id": row["logical_request_id"],
            "profile": row["profile"],
            "status": status,
            "failure_reason": row["failure_reason"],
            "usage": row["usage"],
            "content_chars": len(content),
            "reasoning_chars": 0,
        })
        return row

    def run_report(self, extra=None):
        output = Path(self.temp.name) / "report.json"
        args = [
            "--study-id", "study1", "--out-dir", str(Path(self.temp.name)),
            "--min-samples", "2", "--output-json", str(output),
        ]
        code = report.main([*args, *(extra or [])])
        return code, json.loads(output.read_text(encoding="utf-8")) if output.exists() else None

    def test_pass_report_counts_usage_and_latency(self):
        self.add_sample("a", "字" * 1300)
        self.add_sample("b", "文" * 1400)
        code, data = self.run_report()
        self.assertEqual(0, code)
        self.assertEqual("PASS", data["status"])
        item = data["profiles"][0]
        self.assertEqual(2, item["ok_samples"])
        self.assertEqual(30, item["usage"]["total_tokens"])
        self.assertEqual(11.11, item["usage"]["known_tokens_per_1k_words"])
        self.assertEqual(0, item["reasoning_char_ratio"])
        self.assertEqual(0, item["usage"]["unknown_attempts"])
        self.assertEqual(1000, item["latency_ms"]["p95"])

    def test_failure_duplicates_missing_file_and_prompt_drift_fail(self):
        self.add_sample("a", "同" * 1300)
        self.add_sample("b", "同" * 1300)
        failed = self.add_sample("c", "", status="failed", usage={"known": False, "input_tokens": None, "output_tokens": None, "total_tokens": None})
        failed["prompt_sha256"] = "bad"
        common.write_jsonl_atomic(self.root / "samples.jsonl", common.load_jsonl(self.root / "samples.jsonl")[:-1] + [failed])
        self.add_sample("d", "缺" * 1300, write_file=False)
        code, data = self.run_report(["--min-samples", "4"])
        self.assertEqual(1, code)
        item = data["profiles"][0]
        self.assertEqual("FAIL", item["status"])
        self.assertEqual(1, len(item["duplicate_groups"]))
        self.assertIn("d", item["missing_text_file_ids"])
        self.assertIn("c", item["prompt_hash_mismatch_ids"])
        self.assertEqual(1, item["usage"]["unknown_attempts"])
        self.assertEqual(45, item["usage"]["total_tokens"])

    def test_run_id_filter_separates_iterations(self):
        self.add_sample("old", "旧" * 1300, run_id="run1")
        self.add_sample("new", "新" * 1300, run_id="run2")
        code, data = self.run_report(["--run-id", "run2", "--min-samples", "1"])
        self.assertEqual(0, code)
        self.assertEqual("run2", data["run_id"])
        self.assertEqual(1, data["profiles"][0]["samples"])

    def test_latest_sample_wins_and_all_failed_rates_are_na(self):
        self.add_sample("same", "", status="failed")
        self.add_sample("same", "新" * 1300, status="ok")
        code, data = self.run_report(["--min-samples", "1"])
        self.assertEqual(0, code)
        self.assertEqual(1, data["profiles"][0]["samples"])
        self.assertEqual(1, data["profiles"][0]["ok_samples"])
        self.assertEqual(0, data["profiles"][0]["failed_samples"])
        self.assertEqual(2, data["profiles"][0]["attempts"])
        self.assertEqual(30, data["profiles"][0]["usage"]["total_tokens"])

    def test_all_failed_rates_are_not_reported_as_100_percent(self):
        self.add_sample("a", "", status="failed")
        self.add_sample("b", "", status="failed")
        code, data = self.run_report(["--max-failure-rate", "1.0"])
        self.assertEqual(0, code)
        item = data["profiles"][0]
        self.assertIsNone(item["duplicate_rate"])
        self.assertIsNone(item["out_of_range_rate"])

    def test_profiles_do_not_share_usage_or_attempts(self):
        self.add_sample(
            "intern", "甲" * 1300, profile="intern-flash",
            usage={"known": True, "input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        )
        self.add_sample(
            "bailu", "乙" * 1300, profile="bailu",
            usage={"known": True, "input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
        )
        code, data = self.run_report(["--min-samples", "1"])
        self.assertEqual(0, code)
        totals = {item["profile"]: item["usage"]["total_tokens"] for item in data["profiles"]}
        self.assertEqual({"intern-flash": 15, "bailu": 30}, totals)
        self.assertTrue(all(item["attempts"] == 1 for item in data["profiles"]))

    def test_no_samples_is_input_error(self):
        code, _ = self.run_report()
        self.assertEqual(2, code)

    def test_markdown_does_not_include_sample_body(self):
        self.add_sample("a", "秘密正文" * 400)
        self.add_sample("b", "另一段正文" * 400)
        output = Path(self.temp.name) / "report.md"
        code = report.main([
            "--study-id", "study1", "--out-dir", str(Path(self.temp.name)),
            "--min-samples", "2", "--output-markdown", str(output),
        ])
        self.assertEqual(0, code)
        text = output.read_text(encoding="utf-8")
        self.assertIn("PASS", text)
        self.assertNotIn("秘密正文", text)


if __name__ == "__main__":
    unittest.main()
