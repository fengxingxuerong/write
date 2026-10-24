#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""伏笔台账解析：对象 / 裸数组 / 单条目三种模型输出形态都要兼容。"""
import json
import unittest

import foreshadow


class ForeshadowParseTest(unittest.TestCase):
    def test_standard_object(self):
        raw = '{"foreshadows":[{"desc":"黑珠","planted":1,"status":"open"}]}'
        out = foreshadow.parse_foreshadow_ledger(raw)
        self.assertEqual(len(out["foreshadows"]), 1)
        self.assertEqual(out["foreshadows"][0]["desc"], "黑珠")

    def test_bare_array_is_wrapped(self):
        raw = json.dumps([
            {"desc": "黑珠", "planted": 1, "status": "open"},
            {"desc": "旧疤", "planted": 1, "status": "open"},
        ], ensure_ascii=False)
        out = foreshadow.parse_foreshadow_ledger(raw)
        self.assertEqual(len(out["foreshadows"]), 2)
        self.assertEqual(out["foreshadows"][1]["desc"], "旧疤")

    def test_single_entry_object_is_wrapped(self):
        raw = '{"desc":"黑珠","planted":1,"status":"open"}'
        out = foreshadow.parse_foreshadow_ledger(raw)
        self.assertEqual(out["foreshadows"][0]["desc"], "黑珠")

    def test_code_fence_and_prose_are_tolerated(self):
        raw = '好的，台账如下：\n```json\n[{"desc":"黑珠","planted":1}]\n```\n以上。'
        out = foreshadow.parse_foreshadow_ledger(raw)
        self.assertEqual(len(out["foreshadows"]), 1)

    def test_non_dict_items_are_dropped(self):
        out = foreshadow.parse_foreshadow_ledger('[{"desc":"a"}, "bad", 3]')
        self.assertEqual(len(out["foreshadows"]), 1)

    def test_empty_or_garbage_returns_none(self):
        self.assertIsNone(foreshadow.parse_foreshadow_ledger(""))
        self.assertIsNone(foreshadow.parse_foreshadow_ledger("完全不是 JSON"))
        # 合法数组但没有任何对象条目：解析成功、条目为空（调用方据此保留旧台账）
        self.assertEqual(
            foreshadow.parse_foreshadow_ledger("[1,2,3]"),
            {"foreshadows": []},
        )

    def test_pipeline_reexports_parser(self):
        import novel_pipeline
        self.assertIs(novel_pipeline.parse_foreshadow_ledger,
                      foreshadow.parse_foreshadow_ledger)


if __name__ == "__main__":
    unittest.main()
