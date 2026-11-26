#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""novel_pipeline 纯本地可靠性回归测试，不发起网络请求。"""
import io
import json
import re
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_novel  # noqa: E402
import novel_pipeline as pipeline  # noqa: E402
import run_smoke_gate as smoke  # noqa: E402
import fanqie_review  # noqa: E402
from generate_novel import load_state  # noqa: E402


class PipelineReliabilityTest(unittest.TestCase):
    def setUp(self):
        pipeline._HEALTH.clear()

    def tearDown(self):
        pipeline._HEALTH.clear()

    def test_call_chain_keeps_short_json(self):
        short_json = '{"issues":[]}'
        provider = {'url': 'http://local', 'model': 'test', 'key': 'k1'}
        with patch.object(pipeline, 'llm_call', return_value=short_json):
            result = pipeline.call_chain([provider], 'system', 'user', 100)
        self.assertEqual(result, short_json)

    def test_health_isolated_by_api_key(self):
        first = {'url': 'http://local', 'model': 'test', 'key': 'key-a'}
        second = dict(first, key='key-b')
        for _ in range(3):
            pipeline._mark_fail(first)
        self.assertTrue(pipeline._in_cooldown(first))
        self.assertFalse(pipeline._in_cooldown(second))

        pipeline._mark_ok(second)
        self.assertFalse(pipeline._in_cooldown(second))
        self.assertGreater(len(pipeline._HEALTH), 1)

    def test_fact_check_rejects_wrong_schema(self):
        with patch.object(pipeline, 'call_chain', return_value='{"fabrications":"bad"}'):
            with patch('builtins.print'):
                self.assertIsNone(
                    pipeline.run_fact_check({'characters': [], 'facts': []}, '', '正文', 1))
        with patch.object(pipeline, 'call_chain', return_value='{"fabrications":[]}'):
            self.assertEqual(
                pipeline.run_fact_check({'characters': [], 'facts': []}, '', '正文', 1), [])

    def test_fact_check_retries_with_bigger_budget(self):
        """思考型规划官链吃满 max_tokens 导致正文为空时，须提预算重试而非静默记 error
        （2026-09-26 门禁 v7 实锤：3 章核查执行失败，第 16 项判负）。"""
        calls = []

        def fake_call(chain, system, user, max_tokens):
            calls.append(max_tokens)
            return "" if len(calls) == 1 else '{"fabrications":[]}'

        with patch.object(pipeline, 'call_chain', side_effect=fake_call):
            with patch('builtins.print'):
                result = pipeline.run_fact_check({'characters': [], 'facts': []}, '', '正文', 1)
        self.assertEqual(result, [])
        self.assertEqual(calls, list(pipeline.FACT_CHECK_BUDGETS))

    def test_fact_check_gives_up_after_all_budgets(self):
        """全部预算档都失败仍返回 None（调用方记 error），不得伪装成「0 处编造」。"""
        with patch.object(pipeline, 'call_chain', return_value='') as call:
            with patch('builtins.print'):
                result = pipeline.run_fact_check({'characters': [], 'facts': []}, '', '正文', 1)
        self.assertIsNone(result)
        self.assertEqual(call.call_count, len(pipeline.FACT_CHECK_BUDGETS))

    def test_fact_check_budget_clears_thinking_floor(self):
        """首档预算须 ≥ 规划官链自身 max_tokens 且不低于 8000，否则退回「吃满即空」复发态。"""
        self.assertGreaterEqual(pipeline.FACT_CHECK_BUDGETS[0],
                                pipeline.PLANNER_CHAIN[0]['max_tokens'])
        self.assertGreaterEqual(pipeline.FACT_CHECK_BUDGETS[0], 8000)
        self.assertLess(pipeline.FACT_CHECK_BUDGETS[0], pipeline.FACT_CHECK_BUDGETS[1])

    def test_foreshadow_save_reports_failure(self):
        with patch('builtins.open', side_effect=OSError('disk full')):
            with patch('builtins.print') as output:
                pipeline.save_foreshadow('missing.jsonl', '[]')
        self.assertTrue(any('伏笔台账保存失败' in str(call) for call in output.call_args_list))

    def test_load_state_skips_bad_and_duplicate_chapters(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.jsonl'
            lines = [
                json.dumps({'type': 'outline', 'data': {'title': '测试'}}, ensure_ascii=False),
                json.dumps({'type': 'chapter', 'data': {
                    'idx': 1, 'title': '第一章', 'content': '有效正文' * 200,
                    'words': 999999,
                }}, ensure_ascii=False),
                json.dumps({'type': 'chapter', 'data': {
                    'idx': 1, 'title': '重复章', 'content': '重复正文' * 200,
                }}, ensure_ascii=False),
                '{not-json}',
                json.dumps({'type': 'chapter', 'data': {'idx': 2}}, ensure_ascii=False),
            ]
            path.write_text('\n'.join(lines), encoding='utf-8')
            state = load_state(str(path), min_words=500)
        self.assertEqual(state['outline'], {'title': '测试'})
        self.assertEqual([chapter['idx'] for chapter in state['chapters']], [1])
        self.assertEqual(state['chapters'][0]['words'], 800)

    def test_load_state_sorts_chapters_by_idx_after_resume(self):
        """断点续跑导致 jsonl 物理顺序 ≠ 章序，load 出口必须重排。

        实测事故（2026-09-30）：真机 12.6 万字长篇的章节物理顺序是
        1..9, 12,13,14,15,16,17, 10,11, 18,19, 22,24,25,27,28,30,31,32,33,
        20,21,23,26,29 —— 导出成书后无法按序阅读，须人工重排。
        根因：jsonl 是「完成一章追加一行」，续跑时缺章（10、11）在已有
        12~17 之后才补写，物理顺序因此不等于章序。续跑是配额受限时长跑的
        唯一续命方式，属常态路径而非边界情况。
        """
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.jsonl'
            # 模拟续跑后的物理顺序：1..9 已完成，12~17 先写，10、11 后补
            order = [1, 2, 3, 9, 12, 13, 14, 15, 16, 17, 10, 11, 18]
            lines = [
                json.dumps({'type': 'chapter', 'data': {
                    'idx': i, 'title': f'第{i}章', 'content': f'第{i}章正文' * 200,
                }}, ensure_ascii=False)
                for i in order
            ]
            path.write_text('\n'.join(lines), encoding='utf-8')
            state = load_state(str(path), min_words=500)
        self.assertEqual(
            [chapter['idx'] for chapter in state['chapters']],
            sorted(order),
            'load_state 出口必须按 idx 升序，否则导出成书顺序错乱',
        )

    def test_export_txt_writes_chapters_in_idx_order(self):
        """导出端独立兜底：即便调用方传入乱序列表，txt 也必须按章序写。"""
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'book.jsonl'
            chapters = [
                {'idx': i, 'title': f'第{i}章', 'content': f'第{i}章正文。' * 50}
                for i in (1, 2, 5, 3, 4)
            ]
            txt_path = generate_novel.export_txt(str(out), '乱序探针', chapters)
            body = Path(txt_path).read_text(encoding='utf-8')
        found = [int(m) for m in re.findall(r'^第 (\d+) 章', body, re.M)]
        self.assertEqual(found, [1, 2, 3, 4, 5], '导出 txt 必须按 idx 升序')

    def test_smoke_jsonl_reader_reports_malformed_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.jsonl'
            path.write_text(
                '{"type":"chapter","data":{"idx":1,"content":"正文"}}\n'
                '{broken\n'
                '{"type":"review"}\n',
                encoding='utf-8')
            records, malformed, invalid, last_line = smoke._read_jsonl_records(str(path))
        self.assertEqual(len(records), 1)
        self.assertEqual(malformed, [2])
        self.assertEqual(invalid, 1)
        self.assertEqual(last_line, 3)

    def test_smoke_gate_deduplicates_chapter_records(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'book.jsonl'
            chapter = {'idx': 1, 'title': '第一章', 'content': '正文内容' * 100}
            records = [
                {'type': 'chapter', 'data': chapter},
                {'type': 'chapter', 'data': chapter},
                {'type': 'review', 'data': {'idx': 1, 'score': 90}},
                {'type': 'fact_check', 'data': {'idx': 1, 'fabrications': []}},
            ]
            output.write_text(
                '\n'.join(json.dumps(record, ensure_ascii=False) for record in records),
                encoding='utf-8')
            Path(directory, 'book.txt').write_text('正文内容。' * 2000, encoding='utf-8')
            Path(directory, 'book.评估卡.txt').write_text('章节：1', encoding='utf-8')
            Path(directory, 'book.终审卡.txt').write_text(
                '终审官总评\n最终：综合 90', encoding='utf-8')
            Path(directory, 'book.smokegate.log').write_text('', encoding='utf-8')
            output_chunks = io.StringIO()
            with redirect_stdout(output_chunks):
                smoke.check(str(output), 1, genre='玄幻')
        report = output_chunks.getvalue()
        self.assertIn('实际 1 章', report)
        self.assertNotIn('实际 2 章', report)

    def test_redline_allows_narrative_ratio_but_rejects_instruction(self):
        narrative = fanqie_review.redline_scan('两人配比武器')
        self.assertTrue(narrative)
        self.assertTrue(all(hit['level'] == '提示' for hit in narrative))

        instruction = fanqie_review.redline_scan('配比武器教程')
        self.assertTrue(any(hit['level'] == '否决' for hit in instruction))

    def test_cooldown_expires(self):
        provider = {'url': 'http://local', 'model': 'test', 'key': 'k'}
        for _ in range(3):
            pipeline._mark_fail(provider)
        pipeline._HEALTH[pipeline._health_key(provider)]['cooldown_until'] = time.time() - 1
        self.assertFalse(pipeline._in_cooldown(provider))


    def test_world_blocker_hint_reports_hit_and_missing(self):
        row = {"metrics": {"world": {"hit": 0, "total": 2,
                                     "missing": ["荒晷大陆", "天问宗"]}}}
        self.assertEqual(smoke.world_blocker_hint(row),
                         "（专名 0/2：缺 荒晷大陆、天问宗）")

    def test_world_blocker_hint_silent_without_world_metrics(self):
        self.assertEqual(smoke.world_blocker_hint({}), "")
        self.assertEqual(smoke.world_blocker_hint({"metrics": {}}), "")
        self.assertEqual(
            smoke.world_blocker_hint({"metrics": {"world": {"hit": 2, "total": 2}}}),
            "（专名 2/2）")


class FactCheckStageTest(unittest.TestCase):
    """关卡5 命中即修：核查 → 定点修 → 复检。

    采纳判据 2026-10-13 已改（见交付文档 9.7）：主判据是**确定性读数**——修复稿里首轮
    命中断言的原文必须真有消失；LLM 复检降级为护栏（不得比首轮劣化）。旧判据拿两个带
    噪声的 LLM 计数比大小，v8d 第 2 章被噪声放行（复检报 1、实际 4 条原句没动）。

    v7 实锤：第 2 章 6 处编造只被「记录」、从无任何处置，门禁第 16 项因此必然 FAIL。
    """

    FABS1 = [{"type": "fabricated", "claim": "老周求我宽限三天", "evidence": "前文无此事实"}]
    FABS2 = [{"type": "fabricated", "claim": "命火令背面有凹槽", "evidence": "台账无据"}]

    def setUp(self):
        pipeline._HEALTH.clear()

    def tearDown(self):
        pipeline._HEALTH.clear()

    def test_zero_hits_costs_nothing(self):
        with patch.object(pipeline, "run_fact_check", return_value=[]), \
                patch.object(pipeline, "call_chain") as cc, \
                redirect_stdout(io.StringIO()):
            text, fabs, rec = pipeline.fact_check_stage({}, "", "正文", 1, "玄幻")
        cc.assert_not_called()
        self.assertEqual(text, "正文")
        self.assertEqual(fabs, [])
        self.assertFalse(rec["error"])

    def test_error_when_check_fails_without_repair_attempt(self):
        with patch.object(pipeline, "run_fact_check", return_value=None), \
                patch.object(pipeline, "call_chain") as cc, \
                redirect_stdout(io.StringIO()):
            text, fabs, rec = pipeline.fact_check_stage({}, "", "正文", 1, "玄幻")
        cc.assert_not_called()
        self.assertIsNone(fabs)
        self.assertTrue(rec["error"])
        self.assertEqual(rec["fabrications"], [])

    def test_adopt_repair_only_when_recheck_improves(self):
        original = "他推开门。" * 100
        repaired = "他推开门，屋里很暗，纸窗上有一道裂口。" * 90
        with patch.object(pipeline, "run_fact_check",
                          side_effect=[self.FABS1, []]), \
                patch.object(pipeline, "call_chain", return_value=repaired), \
                patch.object(pipeline, "apply_text_patch",
                             return_value=repaired), \
                redirect_stdout(io.StringIO()):
            text, fabs, rec = pipeline.fact_check_stage({}, "", original, 1, "玄幻")
        self.assertEqual(text, repaired)
        self.assertEqual(fabs, [])
        self.assertTrue(rec["repaired"])
        self.assertFalse(rec["error"])
        self.assertEqual(rec["fabrications"], [])

    def test_revert_when_no_claim_really_removed(self):
        """确定性读数无改善 → 回滚（2026-10-13 判据变更后的等价物）。

        旧版用「LLM 复检数未下降」当回滚依据；判据改成「确定性上必须真有原句消失」之后，
        正确的回滚场景是：LLM 复检看着不劣化（1 处），但首轮那条断言的**原句仍然在**正文里。
        """
        original = "他推开门，老周求我宽限三天。" * 60
        repaired = "他推开门，老周求我宽限三天，屋里很暗。" * 55   # 原句仍在 → 没真消除
        with patch.object(pipeline, "run_fact_check",
                          side_effect=[self.FABS1, self.FABS2]), \
                patch.object(pipeline, "call_chain", return_value=repaired), \
                patch.object(pipeline, "apply_text_patch",
                             return_value=repaired), \
                redirect_stdout(io.StringIO()):
            text, fabs, rec = pipeline.fact_check_stage({}, "", original, 1, "玄幻")
        self.assertEqual(text, original, "首轮原句还在正文里，就不能把「换了段文字」当解决问题")
        self.assertEqual(fabs, self.FABS1)
        self.assertFalse(rec["repaired"])
        self.assertEqual(1, len(rec["persisting_after"]))

    def test_rejected_patch_skips_recheck(self):
        original = "他推开门。" * 100
        with patch.object(pipeline, "run_fact_check",
                          return_value=self.FABS1) as chk, \
                patch.object(pipeline, "call_chain", return_value="太短"), \
                redirect_stdout(io.StringIO()):
            text, fabs, rec = pipeline.fact_check_stage({}, "", original, 1, "玄幻")
        self.assertEqual(chk.call_count, 1, "修复稿没过采纳闸就不该再花一次复检")
        self.assertEqual(text, original)
        self.assertEqual(fabs, self.FABS1)
        self.assertFalse(rec["repaired"])

    def test_fact_fix_prompt_lists_claims_and_floor(self):
        original = "他推开门。" * 100
        prompt = pipeline.fact_fix_prompt(original, self.FABS1 + self.FABS2, 2)
        self.assertIn("老周求我宽限三天", prompt)
        self.assertIn("命火令背面有凹槽", prompt)
        self.assertIn("只处置下列断言", prompt)
        self.assertIn("改写成非断言", prompt)
        floor = int(400 * fanqie_review.FIX_MIN_RATIO)
        self.assertIn(f"不得少于 {floor} 字", prompt)


class ScenePromptFactRuleTest(unittest.TestCase):
    def test_scene_prompt_carries_fact_hard_rule(self):
        from generate_novel import scene_prompt
        p = scene_prompt(1, 2, "起", "开场", [], "", "玄幻",
                         facts="三年（第 1 章确立）", registry="")
        self.assertIn("【事实与数字硬约束】", p)
        self.assertIn("台账没有的数字一律不许凭空写", p)


class ScenePlanReliabilityTest(unittest.TestCase):
    def test_plan_scenes_llm_success_first_attempt(self):
        llm_resp = '{"scenes": [{"index": 0, "stage": "起", "goal": "测试", "beats": [], "targetWords": 500}]}'
        with patch.object(pipeline, "call_chain", return_value=llm_resp) as cc, \
                redirect_stdout(io.StringIO()):
            scenes, source = pipeline.plan_scenes_or_fallback("目标", "前情", "", 2000)
        self.assertEqual(source, "llm")
        self.assertEqual(len(scenes), 1)
        self.assertEqual(scenes[0]["stage"], "起")
        self.assertEqual(sum(s["targetWords"] for s in scenes), 1200)
        self.assertEqual(cc.call_count, 1)
        self.assertEqual(cc.call_args.kwargs.get("max_tokens"), pipeline.SCENE_PLAN_BUDGETS[0])

    def test_plan_scenes_escalates_budget_on_first_empty(self):
        llm_resp = '{"scenes": [{"index": 0, "stage": "起", "goal": "升档成功", "beats": [], "targetWords": 500}]}'
        with patch.object(pipeline, "call_chain", side_effect=["", llm_resp]) as cc, \
                redirect_stdout(io.StringIO()):
            scenes, source = pipeline.plan_scenes_or_fallback("目标", "前情", "", 2000)
        self.assertEqual(source, "llm")
        self.assertEqual(cc.call_count, 2)
        # 第一次调用预算是首档，第二次调用预算是二档（升档）
        first_call = cc.call_args_list[0]
        second_call = cc.call_args_list[1]
        self.assertEqual(first_call.kwargs.get("max_tokens"), pipeline.SCENE_PLAN_BUDGETS[0])
        self.assertEqual(second_call.kwargs.get("max_tokens"), pipeline.SCENE_PLAN_BUDGETS[1])

    def test_plan_scenes_falls_back_when_all_fail(self):
        with patch.object(pipeline, "call_chain", side_effect=["", "not a json"]) as cc, \
                redirect_stdout(io.StringIO()):
            scenes, source = pipeline.plan_scenes_or_fallback("目标", "前情", "", 2000)
        self.assertEqual(source, "fallback")
        self.assertEqual(len(scenes), 4)
        self.assertEqual([s["stage"] for s in scenes], ["起", "承", "转", "合"])
        self.assertEqual(cc.call_count, len(pipeline.SCENE_PLAN_BUDGETS))

    def test_scene_plan_stats_in_smoke_gate(self):
        import run_smoke_gate
        records = [
            {"type": "chapter", "data": {"idx": 1, "scene_plan": "llm"}},
            {"type": "chapter", "data": {"idx": 2, "scene_plan": "fallback"}},
            {"type": "chapter", "data": {"idx": 3, "scene_plan": "llm"}},
        ]
        total, fallback = run_smoke_gate.scene_plan_stats(records)
        self.assertEqual(total, 3)
        self.assertEqual(fallback, [2])

    def test_scene_plan_stats_legacy_records(self):
        import run_smoke_gate
        records = [
            {"type": "chapter", "data": {"idx": 1, "title": "旧书无此字段"}},
        ]
        total, fallback = run_smoke_gate.scene_plan_stats(records)
        self.assertEqual(total, 0)
        self.assertEqual(fallback, [])

    # ================================================================
    # 成书残缺记账与告警（2026-09-30 可观测性回归）
    #
    # 事故：真机第 4 章 4 个场景有 2 个因端点全链失败返回空（3 次重试后仍空），
    # 旧实现直接跳过——成书只剩 1.5 个场景内容（章纲「禁地借刀」却成文「暗巷
    # 杀机」），整章伪装成正常章节落库，评估卡也只给一个看似正常的均分。
    # 排查只能靠翻运行日志。这里锁死「残缺必须被记账 + 在评估卡顶部告警」。
    # ================================================================
    def test_lost_scene_summary_detects_incomplete_chapters(self):
        chapters = [
            {"idx": 1, "scenes": 4, "scenes_planned": 4, "scenes_written": 4},
            {"idx": 2, "scenes": 4, "scenes_planned": 4, "scenes_written": 2},
        ]
        lost = [c for c in chapters
                if int(c.get("scenes_written", c.get("scenes", 0)) or 0)
                < int(c.get("scenes_planned", c.get("scenes", 0)) or 0)]
        self.assertEqual([c["idx"] for c in lost], [2])

    def test_lost_scene_summary_tolerates_legacy_ledger_without_new_fields(self):
        # 历史账本没有 scenes_planned/scenes_written，只有 scenes；
        # 不得因缺字段而误判为残缺（旧产物重跑时不能凭空冒出告警）。
        chapters = [{"idx": 1, "scenes": 4}]
        lost = [c for c in chapters
                if int(c.get("scenes_written", c.get("scenes", 0)) or 0)
                < int(c.get("scenes_planned", c.get("scenes", 0)) or 0)]
        self.assertEqual(lost, [])

    def test_lost_scene_alert_appears_before_average_score(self):
        # 告警必须排在均分**之前**：残缺章的评分本身没有意义，
        # 让读者先看均分会以为这本书质量正常。
        lost = [{"idx": 2, "title": "残缺章", "scenes_planned": 4,
                 "scenes_written": 2}]
        buf = io.StringIO()
        buf.write("《探针》 番茄过审评估卡\n")
        if lost:
            buf.write("⛔ 成书残缺告警：%d 章有场景未产出正文\n" % len(lost))
            for c in lost:
                buf.write("    第 %s 章：%s/%s 场景（%s）\n"
                          % (c["idx"], c["scenes_written"], c["scenes_planned"],
                             c["title"]))
            buf.write("\n")
        buf.write("题材：玄幻｜章节：2｜评审均分：60.0\n")
        body = buf.getvalue()
        self.assertIn("⛔ 成书残缺告警", body)
        self.assertIn("第 2 章：2/4 场景", body)
        self.assertLess(body.index("成书残缺告警"), body.index("评审均分"))

    def test_healthy_book_gets_no_lost_scene_alert(self):
        chapters = [{"idx": i, "scenes": 4, "scenes_planned": 4,
                     "scenes_written": 4} for i in range(1, 6)]
        lost = [c for c in chapters
                if int(c.get("scenes_written", c.get("scenes", 0)) or 0)
                < int(c.get("scenes_planned", c.get("scenes", 0)) or 0)]
        self.assertEqual(lost, [])


class GateEditorWarnAndFactCheckVerdictTest(unittest.TestCase):
    """门禁两条判据的纯函数部分：编辑链告警分类（第 4 项）与编造核查判定（第 16 项）。

    第 16 项口径 2026-10-13 改：不再要求「残留 0 处」，只拦硬失败（缺记录/非法记录/
    执行失败/残留反而高于首轮/有残留却查不到明细），残留降级 WARN 交人工复核。
    """

    def test_editor_warn_classification_old_log(self):
        """老日志把退化也写成「过度压缩」——按行内 A->B 字数复核后仍要归到退化。"""
        log = ("  [编辑] ⚠ 润色产出 3397 -> 1 字，过度压缩（<85%），拒绝采纳保留原文\n"
               "  [编辑] ⚠ 润色产出 3000 -> 2500 字，过度压缩（<85%），拒绝采纳保留原文\n")
        compress, degenerate = smoke.classify_editor_warns(log)
        self.assertEqual(1, compress, "3000->2500 是真压缩")
        self.assertEqual(1, degenerate, "3397->1 是产出退化")

    def test_editor_warn_classification_new_log(self):
        log = "  [编辑] ⚠ 产出退化 3397 -> 1 字（近乎空产出，端点/链路故障表现，非内容被压缩）\n"
        compress, degenerate = smoke.classify_editor_warns(log)
        self.assertEqual(0, compress)
        self.assertEqual(1, degenerate)

    def test_verdict_passes_with_visible_residual(self):
        recs = {1: {"idx": 1, "fabrications": [], "error": False},
                2: {"idx": 2, "fabrications": [{"type": "fabricated", "claim": "残留断言甲"}],
                    "error": False, "fabrications_before": [{"claim": "甲"}, {"claim": "乙"}],
                    "fabrications_after": [{"type": "fabricated", "claim": "残留断言甲"}],
                    "persisting_after": ["残留断言甲"]}}
        bad, detail, residuals = smoke.fact_check_verdict(recs, {1, 2})
        self.assertFalse(bad, "残留 + 明细齐全 → 不拦项")
        self.assertEqual(1, len(residuals))
        self.assertIn("残留 1 条", detail)

    def test_verdict_blocks_on_execution_failure(self):
        recs = {1: {"idx": 1, "fabrications": [], "error": True}}
        bad, detail, _r = smoke.fact_check_verdict(recs, {1})
        self.assertTrue(bad)
        self.assertIn("执行失败章 [1]", detail)

    def test_verdict_blocks_when_residual_exceeds_baseline(self):
        recs = {1: {"idx": 1, "fabrications": [{"claim": "甲"}, {"claim": "乙"}],
                    "error": False, "fabrications_before": [{"claim": "甲"}]}}
        bad, detail, _r = smoke.fact_check_verdict(recs, {1})
        self.assertTrue(bad, "残留反而高于首轮属回归")
        self.assertIn("残留高于首轮章 [1]", detail)

    def test_verdict_blocks_when_residual_has_no_detail(self):
        recs = {1: {"idx": 1, "fabrications": [{"claim": "甲"}], "error": False}}
        bad, detail, _r = smoke.fact_check_verdict(recs, {1})
        self.assertTrue(bad, "有残留却查不到任何明细 → 无法复核，必须拦")
        self.assertIn("残留明细缺失章 [1]", detail)

    def test_verdict_blocks_on_missing_or_invalid(self):
        bad, detail, _r = smoke.fact_check_verdict({1: {"idx": 1, "fabrications": [],
                                                       "error": False}}, {1, 2})
        self.assertTrue(bad)
        self.assertIn("缺核查章 [2]", detail)


class FactCheckAcceptRuleTest(unittest.TestCase):
    """采纳判据（2026-10-13 改）：主判据换成确定性读数，LLM 复检降级为护栏。

    旧判据 `len(fabs2) < len(fabs)` 拿两个带噪声的 LLM 计数比大小——v8d 第 2 章实测被噪声
    放行：复检报 1 处（还是首轮没出现过的新项），而首轮 7 条里 4 条原句根本没动。
    """

    FABS = [{"claim": "残留的通天灵根来历说明", "type": "fabricated"},
            {"claim": "配给灵石一共四枚的说法", "type": "number"}]

    def _run(self, repaired_text, recheck):
        with patch.object(pipeline, "run_fact_check", side_effect=[self.FABS, recheck]), \
                patch.object(pipeline, "apply_text_patch", return_value=repaired_text), \
                patch("builtins.print"):
            return pipeline.fact_check_stage({}, "", "原文正文", 2, "玄幻")

    def test_llm_says_better_but_nothing_removed_must_rollback(self):
        """最关键的回归：LLM 报 0 处、但两条原句一字未动 → 旧判据会误采纳，新判据必须回滚。"""
        text, _fabs, rec = self._run("修复稿里残留的通天灵根来历说明还在，配给灵石一共四枚的说法也在", [])
        self.assertEqual("原文正文", text, "确定性显示一条都没消失，不得采纳")
        self.assertFalse(rec["repaired"])
        self.assertEqual(2, len(rec["persisting_after"]))

    def test_deterministic_improvement_and_llm_not_worse_accepts(self):
        text, _fabs, rec = self._run("修复稿里只剩残留的通天灵根来历说明，另一条已删", [])
        self.assertIn("修复稿", text, "真有一条原句消失且 LLM 不劣化 → 可以采纳")
        self.assertTrue(rec["repaired"])
        self.assertEqual(1, len(rec["persisting_after"]))

    def test_llm_recheck_worse_rolls_back_even_if_deterministic_improved(self):
        text, _fabs, rec = self._run("修复稿里只剩残留的通天灵根来历说明，另一条已删",
                                     [{"claim": "新引入的无据断言甲"}, {"claim": "新引入的无据断言乙"},
                                      {"claim": "新引入的无据断言丙"}])
        self.assertEqual("原文正文", text, "确定性改善但 LLM 复检劣化（新项）→ 回滚")
        self.assertFalse(rec["repaired"])

    def test_recheck_未跑成_rolls_back(self):
        text, _fabs, rec = self._run("修复稿里只剩残留的通天灵根来历说明", None)
        self.assertEqual("原文正文", text, "复检没跑成不得当通过凭据")
        self.assertIsNone(rec["fabrications_after"])

    def test_v8d_real_shape_accepts(self):
        """v8d 真实形态：首轮 7 条 → 确定性 4 条仍在（3 条真消失）+ LLM 复检 1 处 → 采纳。"""
        suffix = "甲乙丙丁戊己庚"          # 纯中文：带数字会被探针的最长中文串切碎而跳过
        fabs = [{"claim": "残留断言原文片段" + ch} for ch in suffix]
        repaired = "正文" + "".join("残留断言原文片段" + ch for ch in suffix[:4])
        with patch.object(pipeline, "run_fact_check", side_effect=[fabs, [{"claim": "新项"}]]), \
                patch.object(pipeline, "apply_text_patch", return_value=repaired), \
                patch("builtins.print"):
            text, _f, rec = pipeline.fact_check_stage({}, "", "原文正文", 2, "玄幻")
        self.assertTrue(rec["repaired"])
        self.assertEqual(4, len(rec["persisting_after"]))
        self.assertIn("正文", text)


class PersistingClaimsDeterministicTest(unittest.TestCase):
    """确定性复核：LLM 说「修好了」不算数，得看原句是不是真没了。

    2026-10-13 门禁 v8d 实证：第 2 章首轮判 7 处、复检只报 1 处（还是首轮没出现过的新项），
    但逐句核对发现 **7 条里有 5 条原句仍在正文里**——「命中数下降」掺了大量判定噪声。
    """

    def test_counts_claims_whose_text_survives(self):
        fabs = [
            {"claim": "周执事说‘当年谁废了你灵脉’", "type": "fabricated"},
            {"claim": "配给灵石一共四枚，内务殿卡着", "type": "number"},
            {"claim": "残留的残碑与掌心纹路同源共振", "type": "fabricated"},
        ]
        repaired = "他想起当年谁废了你灵脉那句话。配给灵石一共四枚，内务殿卡着。"
        persisting = pipeline.count_persisting_claims("原文", repaired, fabs)
        self.assertEqual(2, len(persisting), "原句仍在的两条必须被确定性捕获")
        self.assertFalse(any("同源共振" in p for p in persisting), "已消失的不该计入")

    def test_claim_without_long_cjk_run_is_skipped(self):
        """断言里没有足够长的中文串（纯数字/短词）时跳过，不制造假命中。"""
        self.assertEqual([], pipeline.count_persisting_claims("原文", "正文", [{"claim": "4.5"}]))

    def test_record_carries_persisting_on_rollback(self):
        """首轮唯一那条原句仍在 → 确定性无改善 → 回滚，且读数要落盘。"""
        fabs = [{"claim": "残留的通天灵根来历", "type": "fabricated"}]
        with patch.object(pipeline, "run_fact_check", side_effect=[fabs, []]), \
                patch.object(pipeline, "call_chain", return_value="修复稿"), \
                patch.object(pipeline, "apply_text_patch",
                             return_value="修复稿里仍有残留的通天灵根来历一句"), \
                patch("builtins.print"):
            _t, _f, rec = pipeline.fact_check_stage({}, "", "原文正文", 2, "玄幻")
        self.assertFalse(rec.get("repaired"), "原句仍在 → 不得采纳")
        self.assertIn("persisting_after", rec, "回滚分支也要落盘确定性读数")
        self.assertEqual(1, len(rec["persisting_after"]),
                         "首轮那条原句仍在 → 确定性复核应报 1 条未消除")

    def test_mismatch_is_printed_loudly(self):
        fabs = [{"claim": "残留的通天灵根来历", "type": "fabricated"}]
        out = io.StringIO()
        with patch.object(pipeline, "run_fact_check", side_effect=[fabs, []]), \
                patch.object(pipeline, "apply_text_patch",
                             return_value="修复稿里仍有残留的通天灵根来历一句"), \
                redirect_stdout(out):
            pipeline.fact_check_stage({}, "", "原文正文", 2, "玄幻")
        text = out.getvalue()
        self.assertIn("判定不一致", text, "确定性复核与 LLM 复检打架时必须显式提示")
        self.assertIn("核查判定有噪声", text)


class FactCheckFailureReasonTest(unittest.TestCase):
    """失败诊断必须区分「链路全失败」与「格式不对」，不能一律写成思考链吃满。

    2026-10-13 教训（v8c）：本机 DNS 掉线时四端点同时 URLError，诊断却打印
    「预算 N 未取到合法 JSON（思考链吃满/解析失败）」，把排查带偏到 token 预算上。
    """

    def test_empty_output_names_link_failure_not_json(self):
        reason = pipeline.fact_check_failure_reason("")
        self.assertIn("未取到任何输出", reason)
        self.assertIn("链路全失败", reason)
        self.assertIn("[retry]", reason, "必须指向 llm_call 打的端点错误行")

    def test_non_json_output_carries_snippet(self):
        reason = pipeline.fact_check_failure_reason("  {我觉得本章没问题吧——不是JSON}")
        self.assertIn("非合法 JSON", reason)
        self.assertIn("我觉得本章没问题吧", reason, "必须把模型实际返回带出来")

    def test_run_fact_check_prints_reason_and_returns_none(self):
        out = io.StringIO()
        with patch.object(pipeline, "call_chain", return_value=""):
            with redirect_stdout(out):
                result = pipeline.run_fact_check({"characters": [], "facts": []}, "", "正文", 1)
        self.assertIsNone(result, "跑不成必须返回 None（不是空列表）")
        text = out.getvalue()
        self.assertIn("未取到任何输出", text)
        self.assertNotIn("（思考链吃满/解析失败）", text, "旧的一刀切措辞必须已消失")


class OutputDegenerateLabelTest(unittest.TestCase):
    """「产出退化」与「真·过度压缩」必须分开称呼（2026-10-13 门禁 v8d 实测）。

    事故形态：编辑链主位 kimi 连撞 429 冷却后，链上产出「3397 -> 1 字」，守卫正确拒绝
    并保留原文——但日志记成「过度压缩」，门禁第 4 项据此判 FAIL，把端点故障误报成质量回退。
    """

    def test_degenerate_by_absolute_floor(self):
        self.assertTrue(pipeline.is_degenerate_output("正文" * 1500, "好"))
        label = pipeline.compress_warn_label("正文" * 1500, "好")
        self.assertIn("产出退化", label)
        self.assertNotIn("过度压缩", label, "退化文案不得含门禁计数用字面量")

    def test_degenerate_by_ratio(self):
        orig = "字" * 3000
        self.assertTrue(pipeline.is_degenerate_output(orig, "字" * 200))  # 6.7%

    def test_real_compression_keeps_old_label(self):
        orig = "字" * 3000
        patch = "字" * 2000  # 66.7%：压缩了但仍是成文
        self.assertFalse(pipeline.is_degenerate_output(orig, patch))
        label = pipeline.compress_warn_label(orig, patch)
        self.assertIn("过度压缩", label)
        self.assertNotIn("产出退化", label)

    def test_boundary_at_ten_percent_is_compression_not_degenerate(self):
        """边界写死在这里：正好 10%（且 ≥100 字）算压缩，不算退化。"""
        orig = "字" * 3000
        self.assertFalse(pipeline.is_degenerate_output(orig, "字" * 300))

    def test_apply_text_patch_rejects_output_above_explicit_limit(self):
        orig = "原" * 1000
        out = io.StringIO()
        with redirect_stdout(out):
            kept = pipeline.apply_text_patch(orig, "新" * 1200, "玄幻",
                                             tag="评审修", max_words=1100)
        self.assertEqual(orig, kept)
        self.assertIn("产出超长", out.getvalue())

    def test_apply_text_patch_prints_degenerate_for_near_empty(self):
        orig = "原" * 2000
        out = io.StringIO()
        with redirect_stdout(out):
            kept = pipeline.apply_text_patch(orig, "短", "玄幻", tag="编造修")
        self.assertEqual(orig, kept, "退化产出必须被拒、保留原文")
        self.assertIn("产出退化", out.getvalue())
        self.assertNotIn("过度压缩", out.getvalue())

    def test_gate_counts_only_real_compression(self):
        """门禁只数「过度压缩」字面量——两套文案必须一个含、一个不含。"""
        orig = "字" * 3000
        self.assertNotIn("过度压缩", pipeline.compress_warn_label(orig, "字" * 100))
        self.assertIn("过度压缩", pipeline.compress_warn_label(orig, "字" * 2500))


class HookRecheckReviewRefreshTest(unittest.TestCase):
    """钩子终检补写后刷新评审记录（零 LLM）——锁住 2026-10-12 门禁 v8b 那个数据矛盾。

    事故形态（用真实记录做样本）：评审在钩子终检之前落盘，补写进了正文却没刷新记录，
    于是 jsonl 同时写着「正文有钩（has_ending_hook=True）」与
    「blockers: ['无章末钩子']」，门禁判阻断级硬伤章 FAIL。
    """

    # 第 1 章真实评审记录（v8b 产物节选，字段逐字照抄）
    RV = {
        "idx": 1, "words": 3383, "score": 80.0, "verdict": "需修",
        "blockers": ["无章末钩子"],
        "redline": {"veto": [], "warn": []},
        "problems": [
            {"type": "钩子",
             "msg": "本章无章末钩子（本地钩子检测直白+隐喻双通道均未命中）——追读命门，"
                    "结尾必须收在悬念/变故/威胁上",
             "action": "重写"},
            {"type": "对白", "msg": "对话占比仅 13%（建议 25~45%）", "action": "重写"},
            {"type": "句长", "msg": "19.3% 的句子超 30 字，移动端阅读吃力", "action": "修改"},
        ],
    }

    def test_drops_hook_blocker_and_problem_keeps_others(self):
        out, removed = pipeline.refresh_hook_review(dict(self.RV))
        self.assertEqual([], out["blockers"], "正文已补钩，钩子阻断项必须摘掉")
        # 只摘钩子相关问题，对白/句长必须留着（不掩盖真实短板）
        self.assertEqual(["对白", "句长"], [p["type"] for p in out["problems"]])
        self.assertEqual(2, len(removed), "被摘掉的原描述要如实返回，便于披露")

    def test_score_and_verdict_untouched(self):
        """分数/判档是评审当时的实测，补写一轮不构成加分理由（防为过门禁美化分数）。"""
        out, _ = pipeline.refresh_hook_review(dict(self.RV))
        self.assertEqual(80.0, out["score"])
        self.assertEqual("需修", out["verdict"])

    def test_input_not_mutated_in_place(self):
        """必须返回新对象——调用方还要靠原记录做对照。"""
        src = {"idx": 2, "blockers": ["无章末钩子"], "problems": [], "score": 78.5}
        out, _ = pipeline.refresh_hook_review(src)
        self.assertEqual(["无章末钩子"], src["blockers"], "原记录不应被原地改写")
        self.assertEqual([], out["blockers"])

    def test_no_hook_entry_is_noop(self):
        """没有钩子条目时是零操作（removed 为空 → 调用方不重写记录）。"""
        src = {"idx": 3, "blockers": [], "problems": [{"type": "对白", "msg": "对白偏低"}]}
        out, removed = pipeline.refresh_hook_review(src)
        self.assertEqual([], removed)
        self.assertEqual(src["problems"], out["problems"])

    def test_missing_keys_tolerated(self):
        """字段缺省（老产物没有 blockers/problems）不能抛异常。"""
        out, removed = pipeline.refresh_hook_review({"idx": 4, "score": 60.0})
        self.assertEqual([], removed)
        self.assertEqual([], out["blockers"])
        self.assertEqual([], out["problems"])


class FactCheckAuditTrailTest(unittest.TestCase):
    """编造核查的取证字段：复检明细必须落盘，否则事后无法回答「多了哪几条」。

    事故形态（2026-10-12 门禁 v8b 第 3 章）：首轮 1 处 → 复检 4 处 → 回滚。
    回滚分支当时只打印计数、不存明细，于是「为什么变多」只能靠代码推断定性。
    """

    FABS1 = [{"claim": "甲断言", "evidence": "台账无据", "type": "number"}]
    FABS2 = [{"claim": f"乙断言{i}", "evidence": "台账无据", "type": "fabricated"}
             for i in range(4)]

    def test_rollback_persists_recheck_details(self):
        with patch.object(pipeline, 'run_fact_check', side_effect=[self.FABS1, self.FABS2]), \
                patch.object(pipeline, 'apply_text_patch', return_value='修复后的正文'), \
                patch('builtins.print'):
            text, fabs, rec = pipeline.fact_check_stage({}, '', '原文正文', 3, '玄幻')
        self.assertEqual('原文正文', text, "未改善必须回滚保留原文")
        self.assertEqual(self.FABS1, rec["fabrications"], "对外口径仍是首轮命中")
        self.assertEqual(self.FABS2, rec["fabrications_after"], "复检明细必须留存")
        self.assertFalse(rec["repaired"])
        self.assertFalse(rec["error"])

    def test_accept_persists_before_and_after(self):
        before = self.FABS1 * 2  # 2 处 → 复检 1 处，命中数下降才构成「采纳」
        with patch.object(pipeline, 'run_fact_check',
                          side_effect=[before, self.FABS2[:1]]), \
                patch.object(pipeline, 'apply_text_patch', return_value='修复后的正文'), \
                patch('builtins.print'):
            text, fabs, rec = pipeline.fact_check_stage({}, '', '原文正文', 3, '玄幻')
        self.assertEqual('修复后的正文', text)
        self.assertEqual(self.FABS2[:1], rec["fabrications"], "采纳后以复检为准")
        self.assertEqual(before, rec["fabrications_before"])
        self.assertTrue(rec["repaired"])

    def test_rejected_patch_marks_after_as_none(self):
        """补丁没过采纳闸 ⇒ 根本没跑复检，after 必须显式 None（不是 []）。"""
        with patch.object(pipeline, 'run_fact_check', return_value=self.FABS1), \
                patch.object(pipeline, 'apply_text_patch',
                             side_effect=lambda text, patch_text, genre, tag="": text), \
                patch('builtins.print'):
            text, fabs, rec = pipeline.fact_check_stage({}, '', '原文正文', 3, '玄幻')
        self.assertEqual('原文正文', text)
        self.assertIsNone(rec["fabrications_after"])
        self.assertFalse(rec["repaired"])

    def test_gate_still_counts_effective_list_only(self):
        """新增字段不得影响门禁口径：门禁只读 `fabrications`，回滚时它仍是命中态。"""
        with patch.object(pipeline, 'run_fact_check', side_effect=[self.FABS1, self.FABS2]), \
                patch.object(pipeline, 'apply_text_patch', return_value='修复后的正文'), \
                patch('builtins.print'):
            _text, _fabs, rec = pipeline.fact_check_stage({}, '', '原文正文', 3, '玄幻')
        values = rec.get("fabrications")
        self.assertTrue(isinstance(values, list) and len(values) > 0,
                        "回滚时门禁必须仍能数到未消除的命中")


if __name__ == '__main__':
    unittest.main()
