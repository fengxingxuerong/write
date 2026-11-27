#!/usr/bin/env python3
"""模型自动质量对比的配对、聚合与脱敏回归。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tool"))

import author_study_common as common  # noqa: E402
import author_study_quality as quality  # noqa: E402


def fake_metrics(text):
    values = {key: 1.0 for key in quality.METRIC_KEYS}
    values["fanqie_score"] = 90.0 if "甲" in text else 70.0
    values["ai_depth_level"] = 1.0 if "甲" in text else 3.0
    values["has_hook"] = 1.0 if "钩子" in text else 0.0
    return values


class AuthorStudyQualityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "study1"
        (self.root / "samples").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def add_sample(self, sample_id, profile, content, repeat=1):
        relative = f"samples/{sample_id}.txt"
        common.write_text_atomic(self.root / relative, content)
        common.append_jsonl(self.root / "samples.jsonl", {
            "sample_id": sample_id,
            "run_id": "bench01",
            "profile": profile,
            "prompt_id": "scene01",
            "repeat": repeat,
            "status": "ok",
            "content": content,
            "text_file": relative,
            "words": common.count_words(content),
        })

    def run_quality(self, extra=None):
        output = Path(self.temp.name) / "quality.json"
        args = [
            "--study-id", "study1", "--run-id", "bench01", "--out-dir", str(Path(self.temp.name)),
            "--output-json", str(output),
        ]
        code = quality.main([*args, *(extra or [])])
        return code, json.loads(output.read_text(encoding="utf-8")) if output.exists() else None

    def test_pairs_models_and_aggregates_without_exposing_body(self):
        self.add_sample("a1", "intern-flash", "甲" * 1300 + "钩子")
        self.add_sample("b1", "bailu", "乙" * 1400)
        with mock.patch.object(quality, "metrics_of", side_effect=fake_metrics):
            code, data = self.run_quality()
        self.assertEqual(0, code)
        self.assertEqual(1, len(data["pairs"]))
        self.assertEqual(90.0, data["models"]["intern-flash"]["fanqie_score"]["avg"])
        self.assertEqual(70.0, data["models"]["bailu"]["fanqie_score"]["avg"])
        self.assertEqual(1.0, data["models"]["intern-flash"]["hook_rate"])
        markdown = quality.render_markdown(data)
        self.assertIn("自动质量对比", markdown)
        self.assertNotIn("甲" * 20, markdown)

    def test_missing_model_is_input_error(self):
        self.add_sample("a1", "intern-flash", "甲" * 1300)
        with mock.patch.object(quality, "metrics_of", side_effect=fake_metrics):
            code, data = self.run_quality()
        self.assertEqual(2, code)
        self.assertIsNone(data)

    def test_near_duplicate_pairs(self):
        rows = [
            {"sample_id": "a", "content": "重复内容" * 300},
            {"sample_id": "b", "content": "重复内容" * 300},
            {"sample_id": "c", "content": "完全不同" * 300},
        ]
        pairs = quality.near_duplicate_pairs(rows)
        self.assertEqual(1, len(pairs))
        self.assertEqual({"a", "b"}, {pairs[0]["sample_a"], pairs[0]["sample_b"]})

    def test_duplicate_sentence_rate(self):
        text = "这是重复句。这是重复句。这是另一句。"
        self.assertEqual(0.3333, quality.duplicate_sentence_rate(text))


if __name__ == "__main__":
    unittest.main()
