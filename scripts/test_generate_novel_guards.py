#!/usr/bin/env python3
"""长篇生成章节完整性与标题规范化回归。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import generate_novel as novel  # noqa: E402


class GenerateNovelGuardsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "novel.jsonl"
        self.outline = {
            "title": "测试小说",
            "protagonist": {"name": "林砚", "trait": "冷静", "origin": "外门弟子"},
            "world": {"power_system": "淬体"},
            "chapter_outlines": [{"idx": 1, "title": "第1章 开端", "goal": "主角发现异常", "target": 2000}],
        }
        self.output.write_text(json.dumps({"type": "outline", "data": self.outline}, ensure_ascii=False) + "\n", encoding="utf-8")

    def run_main(self, side_effect):
        argv = [
            "generate_novel.py", "--provider", "openai", "--genre", "悬疑",
            "--base-url", "https://example.invalid/v1/chat/completions",
            "--model", "test-model", "--api-key", "sk-short",
            "--total-words", "4000", "--max-chapters", "1",
            "--skip-quality-repair", "--output", str(self.output),
        ]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(novel, "call_llm", side_effect=side_effect):
            return novel.main()

    def test_scene_planning_failure_blocks_without_chapter(self):
        self.assertEqual(2, self.run_main(["not json", "not json"]))
        self.assertNotIn('"type":"chapter"', self.output.read_text(encoding="utf-8").replace(" ", ""))

    def test_empty_scene_blocks_without_chapter(self):
        plan = json.dumps({"scenes": [{"stage": "起", "goal": "主角发现异常", "beats": [], "targetWords": 2000}]}, ensure_ascii=False)
        self.assertEqual(2, self.run_main([plan, "", "", ""]))
        self.assertNotIn('"type":"chapter"', self.output.read_text(encoding="utf-8").replace(" ", ""))

    def test_short_chapter_blocks_without_chapter(self):
        plan = json.dumps({"scenes": [{"stage": "起", "goal": "主角发现异常", "beats": [], "targetWords": 2000}]}, ensure_ascii=False)
        self.assertEqual(2, self.run_main([plan, "太短。", ""]))
        self.assertNotIn('"type":"chapter"', self.output.read_text(encoding="utf-8").replace(" ", ""))

    def test_normalize_chapter_title(self):
        self.assertEqual("无脸男尸", novel.normalize_chapter_title("第1章 无脸男尸", 1))
        self.assertEqual("寒鸦组的赌约", novel.normalize_chapter_title("第 3 章：寒鸦组的赌约", 3))
        self.assertEqual("开端", novel.normalize_chapter_title("Chapter 2 开端", 2))
        self.assertEqual("第7章", novel.normalize_chapter_title("第7章", 7))

    def test_export_txt_does_not_duplicate_chapter_prefix(self):
        txt = novel.export_txt(self.output, "测试小说", [{"idx": 1, "title": "第1章 开端", "content": "正文"}])
        text = Path(txt).read_text(encoding="utf-8")
        self.assertIn("第 1 章  开端", text)
        self.assertNotIn("第 1 章  第1章", text)

    def test_chapter_block_reason(self):
        self.assertIn("缺失", novel.chapter_block_reason(1, 2000, 2000))
        self.assertIn("下限", novel.chapter_block_reason(0, 277, 2000))
        self.assertEqual("", novel.chapter_block_reason(0, 1500, 2000))


if __name__ == "__main__":
    unittest.main()
