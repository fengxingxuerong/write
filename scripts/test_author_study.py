#!/usr/bin/env python3
"""作者研究采集脚本的脱敏、失败留痕、续跑与盲审回归。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tool"))

import author_study_blind as blind  # noqa: E402
import author_study_collect as collect  # noqa: E402
import author_study_common as common  # noqa: E402
import author_study_sample as sample  # noqa: E402


class CommonTest(unittest.TestCase):
    def test_redact_nested_secrets_and_key_patterns(self):
        value = {"error": "sk-short sk-other", "items": [{"authorization": "Bearer abc123"}]}
        cleaned = common.redact(value, ["sk-short"])
        text = json.dumps(cleaned)
        self.assertNotIn("sk-short", text)
        self.assertNotIn("sk-other", text)
        self.assertNotIn("abc123", text)

    def test_usage_unknown_is_not_zero(self):
        self.assertEqual(
            {"known": False, "input_tokens": None, "output_tokens": None, "total_tokens": None},
            common.normalize_usage({}),
        )
        self.assertEqual(
            {"known": True, "input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
            common.normalize_usage({"prompt_tokens": 12, "completion_tokens": 8}),
        )
        self.assertEqual(
            {"known": True, "input_tokens": 7, "output_tokens": 9, "total_tokens": 16},
            common.normalize_usage({"input_tokens": 7, "output_tokens": 9}),
        )
        self.assertEqual(
            {"known": True, "input_tokens": 5, "output_tokens": 6, "total_tokens": 11},
            common.normalize_usage({"prompt_eval_count": 5, "eval_count": 6}),
        )

    def test_research_outputs_are_excluded_from_quality_corpus(self):
        import ab_rules_parity as ab

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [
                root / "data" / "author-study" / "pilot30" / "sample.txt",
                root / "data" / "generated" / "novel.txt",
                root / "docs" / "human-eval" / "samples" / "chapter.txt",
                root / "verify-logs" / "smoke.txt",
            ]
            for path in paths:
                common.write_text_atomic(path, "正文")
            with mock.patch.object(ab, "ROOT", root):
                names = {name for name, _ in ab.load_corpus()}
        self.assertNotIn("sample.txt", names)
        self.assertEqual({"novel.txt", "chapter.txt", "smoke.txt"}, names)

    def test_append_jsonl_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            common.append_jsonl(path, {"id": 1})
            common.append_jsonl(path, {"id": 2})
            self.assertEqual([1, 2], [row["id"] for row in common.load_jsonl(path)])


class CollectorTest(unittest.TestCase):
    def test_diary_duplicate_requires_supersede_and_summary_uses_latest(self):
        with tempfile.TemporaryDirectory() as directory:
            base = ["--study-id", "study1", "--author-id", "author1", "--date", "2026-11-01", "--out-dir", directory]
            self.assertEqual(0, collect.main(["diary", *base, "--kept-words", "600", "--writing-minutes", "30"]))
            self.assertEqual(2, collect.main(["diary", *base, "--kept-words", "800"]))
            self.assertEqual(0, collect.main([
                "diary", *base, "--kept-words", "900", "--writing-minutes", "40", "--editing-minutes", "10",
                "--waiting-minutes", "5", "--continue-score", "8", "--supersede",
            ]))
            output = Path(directory) / "summary.json"
            self.assertEqual(0, collect.main([
                "summary", "--study-id", "study1", "--out-dir", directory, "--output", str(output),
            ]))
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(1, report["authors"][0]["recorded_days"])
            self.assertEqual(900, report["authors"][0]["kept_words"])
            self.assertEqual(1, report["authors"][0]["active_days"])
            self.assertEqual(50.0, report["authors"][0]["writing_minutes"] + report["authors"][0]["editing_minutes"])

    def test_event_payload_is_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(0, collect.main([
                "event", "--study-id", "study1", "--author-id", "author1", "--kind", "generation",
                "--payload-json", '{"error":"sk-short"}', "--out-dir", directory,
            ]))
            text = (Path(directory) / "study1" / "events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("sk-short", text)
            self.assertIn("***", text)


class SamplerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.prompts = self.directory / "prompts.jsonl"
        self.prompts.write_text(json.dumps({
            "id": "scene1",
            "system": "写一个中文场景。",
            "user": "主角在雨夜发现门缝里的信。",
            "model": "must-not-leak",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        self.base_args = [
            "--study-id", "study1", "--run-id", "run1", "--profile", "intern-flash",
            "--prompts-file", str(self.prompts), "--repeat", "1", "--out-dir", str(self.directory),
        ]

    def tearDown(self):
        self.temp.cleanup()

    def test_bundled_prompts_are_valid(self):
        rows = sample.load_prompts(ROOT / "tool" / "author_study_prompts.jsonl")
        self.assertEqual(6, len(rows))
        self.assertEqual([
            "scene01_night_shift",
            "scene02_evidence_conflict",
            "scene03_factory_archive",
            "scene04_forged_record",
            "scene05_sister_call",
            "scene06_library_hook",
        ], [row["id"] for row in rows])
        self.assertTrue(all(len(row["messages"]) == 2 for row in rows))

    def test_prompt_id_filters_dry_run_plan(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(sample, "request_chat") as request, \
                contextlib.redirect_stdout(output):
            code = sample.main([*self.base_args, "--prompt-id", "scene1"])
        self.assertEqual(0, code)
        plan = json.loads(output.getvalue())
        self.assertEqual(1, plan["prompt_count"])
        self.assertEqual(1, plan["planned_requests"])
        request.assert_not_called()

    def test_dry_run_never_calls_network_or_requires_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(sample, "request_chat") as request:
            self.assertEqual(0, sample.main([*self.base_args]))
        request.assert_not_called()

    def test_failover_records_attempts_and_redacts_keys(self):
        failed = {
            "http_status": 429, "elapsed_ms": 10, "first_content_ms": None, "content": "",
            "reasoning_chars": 0, "usage": common.normalize_usage({}), "finish": None, "error": "rate limited sk-short",
        }
        succeeded = {
            "http_status": 200, "elapsed_ms": 20, "first_content_ms": 5, "content": "雨夜，他拆开了信。",
            "reasoning_chars": 0, "usage": common.normalize_usage({"prompt_tokens": 10, "completion_tokens": 4}),
            "finish": "stop", "error": "",
        }
        env = {"INKSMITH_INTERN_KEY_1": "sk-short", "INKSMITH_INTERN_KEY_2": "sk-other"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sample, "request_chat", side_effect=[failed, succeeded]):
            self.assertEqual(0, sample.main([*self.base_args, "--yes", "--max-retries-per-key", "0"]))
        root = self.directory / "study1"
        calls = common.load_jsonl(root / "api_calls.jsonl")
        self.assertEqual(2, len(calls))
        self.assertEqual(calls[0]["logical_request_id"], calls[1]["logical_request_id"])
        self.assertEqual(["INKSMITH_INTERN_KEY_1", "INKSMITH_INTERN_KEY_2"], [row["key_env"] for row in calls])
        self.assertEqual(["failed", "ok"], [row["status"] for row in calls])
        self.assertFalse(calls[0]["usage"]["known"])
        self.assertIsNone(calls[0]["usage"]["total_tokens"])
        all_text = "\n".join(path.read_text(encoding="utf-8") for path in root.rglob("*") if path.is_file())
        self.assertNotIn("sk-short", all_text)
        self.assertNotIn("sk-other", all_text)
        self.assertNotIn("must-not-leak", (root / "api_calls.jsonl").read_text(encoding="utf-8"))
        rows = common.load_jsonl(root / "samples.jsonl")
        self.assertEqual("ok", rows[0]["status"])
        self.assertEqual(2, rows[0]["attempt_count"])

    def test_transient_failure_retries_same_key_with_backoff(self):
        failed = {
            "http_status": 503, "elapsed_ms": 10, "first_content_ms": None, "content": "",
            "reasoning_chars": 0, "usage": common.normalize_usage({}), "finish": None,
            "error": '{"error":"gateway_unavailable"}',
        }
        succeeded = {
            "http_status": 200, "elapsed_ms": 20, "first_content_ms": 5, "content": "正文",
            "reasoning_chars": 0, "usage": common.normalize_usage({}), "finish": "stop", "error": "",
        }
        env = {"INKSMITH_INTERN_KEY_1": "sk-short"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sample, "request_chat", side_effect=[failed, succeeded]) as request, \
                mock.patch.object(sample.time, "sleep") as sleep, \
                mock.patch.object(sample.random, "uniform", return_value=0):
            self.assertEqual(0, sample.main([*self.base_args, "--yes"]))
        self.assertEqual(2, request.call_count)
        sleep.assert_called_once_with(1.5)
        calls = common.load_jsonl(self.directory / "study1" / "api_calls.jsonl")
        self.assertEqual([1, 2], [row["key_attempt"] for row in calls])
        self.assertEqual(["INKSMITH_INTERN_KEY_1", "INKSMITH_INTERN_KEY_1"], [row["key_env"] for row in calls])

    def test_all_failed_is_nonzero_and_keeps_failure_sample(self):
        failed = {
            "http_status": 500, "elapsed_ms": 10, "first_content_ms": None, "content": "",
            "reasoning_chars": 0, "usage": common.normalize_usage({}), "finish": None, "error": "server error",
        }
        env = {"INKSMITH_INTERN_KEY_1": "sk-short", "INKSMITH_INTERN_KEY_2": "sk-other"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sample, "request_chat", return_value=failed):
            self.assertEqual(1, sample.main([*self.base_args, "--yes", "--max-retries-per-key", "0"]))
        root = self.directory / "study1"
        self.assertEqual(2, len(common.load_jsonl(root / "api_calls.jsonl")))
        row = common.load_jsonl(root / "samples.jsonl")[0]
        self.assertEqual("failed", row["status"])
        self.assertEqual("http_error", row["failure_reason"])

    def test_resume_skips_completed_sample_and_duplicate_run_is_rejected(self):
        succeeded = {
            "http_status": 200, "elapsed_ms": 20, "first_content_ms": 5, "content": "雨夜，他拆开了信。",
            "reasoning_chars": 0, "usage": common.normalize_usage({}), "finish": "stop", "error": "",
        }
        env = {"INKSMITH_INTERN_KEY_1": "sk-short"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sample, "request_chat", return_value=succeeded) as request:
            self.assertEqual(0, sample.main([*self.base_args, "--yes"]))
            self.assertEqual(0, sample.main([*self.base_args, "--yes", "--resume"]))
            self.assertEqual(1, request.call_count)
            self.assertEqual(2, sample.main([*self.base_args, "--yes"]))
            self.assertEqual(1, request.call_count)

    def test_bailu_request_uses_browser_user_agent(self):
        body = json.dumps({"choices": [{"message": {"content": "正文"}, "finish_reason": "stop"}], "usage": {}}).encode("utf-8")
        response = io.BytesIO(body)
        response.status = 200
        seen = {}

        def fake_urlopen(request, timeout):
            seen["user_agent"] = request.get_header("User-agent")
            return response

        with mock.patch.object(sample.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = sample.request_chat(
                sample.PROFILES["bailu"]["base_url"],
                "sk-short",
                {"model": "bailu-2.8", "messages": []},
                1,
                False,
                sample.PROFILES["bailu"]["headers"],
            )
        self.assertEqual("正文", result["content"])
        self.assertIn("Mozilla/5.0", seen["user_agent"])

    def test_stream_records_first_content_and_usage(self):
        body = (
            'data: {"choices":[{"delta":{"reasoning_content":"想"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"正文"},"finish_reason":null}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}}\n\n'
            'data: [DONE]\n\n'
        ).encode("utf-8")
        response = io.BytesIO(body)
        response.status = 200
        with mock.patch.object(sample.urllib.request, "urlopen", return_value=response):
            result = sample.request_chat("http://localhost/v1", "sk-short", {"stream": True}, 1, True)
        self.assertEqual("正文", result["content"])
        self.assertIsNotNone(result["first_content_ms"])
        self.assertEqual(5, result["usage"]["total_tokens"])


class BlindPackTest(unittest.TestCase):
    def test_blind_pack_hides_metadata_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sources.jsonl"
            source.write_text(json.dumps({
                "id": "deepseek-sample",
                "text": "第一章。雨停了。",
                "model": "deepseek-v4.1-flash-1017",
                "author": "author-secret",
                "_machine_hint": {"fanqie_score": 100},
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            out_dir = root / "blind"
            mapping = root / "private" / "mapping.json"
            args = [
                "--study-id", "study1", "--input", str(source), "--mapping", str(mapping), "--out-dir", str(out_dir),
            ]
            with mock.patch.dict(os.environ, {"INKSMITH_BLIND_SALT": "test-salt-123"}, clear=True):
                self.assertEqual(0, blind.main(args))
                self.assertEqual(0, blind.main(args))
            manifest = common.load_jsonl(out_dir / "manifest.jsonl")
            ratings = common.load_jsonl(out_dir / "ratings_template.jsonl")
            self.assertEqual(1, len(manifest))
            self.assertEqual(1, len(ratings))
            package_text = "\n".join(path.read_text(encoding="utf-8") for path in out_dir.rglob("*") if path.is_file())
            for hidden in ("deepseek-sample", "deepseek-v4.1-flash-1017", "author-secret", "fanqie_score"):
                self.assertNotIn(hidden, package_text)
            self.assertIn("deepseek-sample", mapping.read_text(encoding="utf-8"))

    def test_mapping_inside_blind_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sources.jsonl"
            source.write_text('{"id":"a","text":"正文"}\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"INKSMITH_BLIND_SALT": "test-salt-123"}, clear=True):
                code = blind.main([
                    "--study-id", "study1", "--input", str(source), "--mapping", str(root / "blind" / "map.json"),
                    "--out-dir", str(root / "blind"),
                ])
            self.assertEqual(2, code)


if __name__ == "__main__":
    unittest.main()
