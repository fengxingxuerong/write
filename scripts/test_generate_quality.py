#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generate_novel 质量修复验收器的离线回归测试。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_novel import (  # noqa: E402
    _quality_chunks,
    _sidecar_path,
    _quality_repair_candidate,
    _quality_repair_in_chunks,
    _quality_repair_prompt,
    dedup_chapters_by_idx,
    scene_prompt,
)
from fanqie_review import (  # noqa: E402
    chapter_word_limit,
    normalize_scene_targets,
    scene_output_issue,
)


class QualityRepairCandidateTest(unittest.TestCase):
    def test_accepts_non_degrading_repair(self):
        before = '主角推门。' * 300
        after = '“你来做。”主角推门。' * 200
        before_review = {'score': 60, 'blockers': []}
        after_review = {'score': 80, 'blockers': []}
        accepted, reason = _quality_repair_candidate(
            before, after, before_review, after_review, 2000)
        self.assertTrue(accepted, reason)

    def test_rejects_score_drop(self):
        before = '主角推门。' * 300
        after = '“你来做。”主角推门。' * 200
        accepted, reason = _quality_repair_candidate(
            before, after,
            {'score': 80, 'blockers': []},
            {'score': 70, 'blockers': []},
            2000)
        self.assertFalse(accepted)
        self.assertIn('质量分下降', reason)

    def test_rejects_large_length_drift(self):
        before = '主角推门。' * 300
        after = '主角推门。' * 100
        accepted, reason = _quality_repair_candidate(
            before, after,
            {'score': 60, 'blockers': []},
            {'score': 80, 'blockers': []},
            2000)
        self.assertFalse(accepted)
        self.assertIn('字数偏离', reason)

    def test_rejects_repair_above_chapter_budget(self):
        before = '主角推门。' * 600
        after = '主角推门。' * 800
        accepted, reason = _quality_repair_candidate(
            before, after,
            {'score': 60, 'blockers': []},
            {'score': 80, 'blockers': []},
            2000)
        self.assertFalse(accepted)
        self.assertIn('修复后超长', reason)

    def test_rejects_new_large_duplicated_block(self):
        before = '“继续。”主角推门。' * 300
        block = '陆昭沿着暗道向前，石块上的盐霜发出细微的崩响，他停下来听了很久。' * 4
        after = '“继续。”主角推门。' * 150 + block + '\n\n' + block
        accepted, reason = _quality_repair_candidate(
            before, after,
            {'score': 60, 'blockers': []},
            {'score': 80, 'blockers': []},
            2000)
        self.assertFalse(accepted)
        self.assertIn('新增长段重复', reason)

    def test_prompt_contains_quality_constraints(self):
        review = {
            'score': 50,
            'verdict': '需修',
            'problems': [{'action': '重写', 'type': '对白', 'msg': '对白太少'}],
            'redline': {'veto': [], 'warn': []},
        }
        prompt = _quality_repair_prompt(
            '正文', review, {'characters': [], 'facts': []},
            '玄幻', '林舟', '')
        self.assertIn('对白太少', prompt)
        self.assertIn('每句尽量不超过 25 字', prompt)
        self.assertIn('只输出改写后的正文', prompt)

    def test_rejects_unchanged_zero_dialogue(self):
        before = '主角推门。' * 150
        after = '主角继续推门。' * 150
        accepted, reason = _quality_repair_candidate(
            before, after,
            {'score': 60, 'blockers': []},
            {'score': 80, 'blockers': []},
            1000)
        self.assertFalse(accepted)
        self.assertIn('对白占比没有改善', reason)

    def test_sidecar_never_overwrites_output_without_jsonl_suffix(self):
        self.assertEqual(_sidecar_path('book', '.txt'), 'book.txt')
        self.assertEqual(_sidecar_path('book.jsonl', '.txt'), 'book.txt')

    def test_chunks_bound_each_request(self):
        chunks = _quality_chunks('a' * 5 + '\n\n' + 'b' * 5, max_chars=5)
        self.assertEqual(chunks, ['aaaaa', 'bbbbb'])
        with self.assertRaises(ValueError):
            _quality_chunks('正文', max_chars=0)

    def test_chunked_repair_reassembles_only_after_all_chunks_succeed(self):
        calls = []

        def fake_call(prompt, max_tokens):
            calls.append((prompt, max_tokens))
            return f'修复稿{len(calls)}'

        result = _quality_repair_in_chunks(
            'a' * 5 + '\n\n' + 'b' * 5,
            {'score': 50, 'problems': [], 'redline': {'veto': [], 'warn': []}},
            {'characters': [], 'facts': []}, '玄幻', '林舟', '',
            fake_call, max_chars=5)
        self.assertEqual(result, '修复稿1\n\n修复稿2')
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(max_tokens >= 600 for _, max_tokens in calls))

    def test_chunked_repair_aborts_when_one_chunk_fails(self):
        # 回归护栏：本方法体曾在 2026-09-28 被 SideReactionMetricTest 类插入截走，
        # 沦为类级永不执行代码（覆盖静默丢失）——恢复后必须继续被发现器执行。
        failed_calls = []

        def fail_second_call(prompt, max_tokens):
            failed_calls.append((prompt, max_tokens))
            return 'ok' if len(failed_calls) == 1 else ''

        failed = _quality_repair_in_chunks(
            'a' * 5 + '\n\n' + 'b' * 5,
            {'score': 50, 'problems': [], 'redline': {'veto': [], 'warn': []}},
            {'characters': [], 'facts': []}, '玄幻', '林舟', '',
            fail_second_call, max_chars=5)
        self.assertEqual(failed, '')
        self.assertEqual(len(failed_calls), 2)


class SceneOutputGateTest(unittest.TestCase):
    def test_rejects_scene_above_target_budget(self):
        issue = scene_output_issue('字' * 900, 600)
        self.assertIn('场景超长', issue)
        self.assertEqual(scene_output_issue(''.join(chr(0x4e00 + i) for i in range(810)), 600), '')

    def test_rejects_internal_and_cross_scene_large_repeat(self):
        block = '这是一段用于复现复制粘贴事故的长正文，包含完整动作与场景细节。' * 6
        self.assertIn('场景内大段重复', scene_output_issue(f'{block}\n\n{block}', 600))
        self.assertIn('与已完成场景大段重复',
                      scene_output_issue(block, 600, existing_text=f'前情。\n\n{block}'))

    def test_repeat_detection_does_not_depend_on_sampling_alignment(self):
        block = ''.join(chr(0x4e00 + i) for i in range(150))
        self.assertIn('场景内大段重复',
                      scene_output_issue(f'前缀。{block}\n\n{block}', 600))

    def test_normal_scene_passes(self):
        text = '陆昭推开舱门，盐霜从门轴落下。他听见身后有人低声喊他的名字。'
        self.assertEqual(scene_output_issue(text, 600), '')

    def test_scene_targets_sum_to_chapter_budget(self):
        scenes = normalize_scene_targets([
            {'targetWords': 5000}, {'targetWords': 1}, {'targetWords': -3},
        ], 2000)
        self.assertEqual(sum(s['targetWords'] for s in scenes), 2000)
        self.assertTrue(all(400 <= s['targetWords'] <= 1200 for s in scenes))

    def test_chapter_limit_has_fixed_headroom(self):
        self.assertEqual(chapter_word_limit(2000), 2700)

    def test_scene_prompt_carries_budget_and_retry_feedback(self):
        prompt = scene_prompt(
            2, 3, '承', '推进冲突', [], '前文', target_words=600,
            completed_scenes=['已取得工牌'], rejection_reason='场景超长')
        self.assertIn('目标 600 字', prompt)
        self.assertIn('810 字', prompt)
        self.assertIn('已取得工牌', prompt)
        self.assertIn('上一稿已被拒收', prompt)
        self.assertIn('信息密度', prompt)


class SideReactionMetricTest(unittest.TestCase):
    def test_side_reaction_density_zero_for_empty(self):
        from generate_novel import side_reaction_per_thousand
        self.assertEqual(side_reaction_per_thousand(''), 0.0)

    def test_side_reaction_density_counts_hits(self):
        from generate_novel import side_reaction_per_thousand
        text = '全场倒吸一口凉气，众人失声惊呼，脸色惨白，难以置信。' * 20
        d = side_reaction_per_thousand(text)
        self.assertGreater(d, 1.0)


class ReleaseProfileTest(unittest.TestCase):
    """压抑释放结构（爽点落点）——双端口径同测（Dart PipelineQa.releaseProfile）。"""

    FILLER = '文字填充。'  # 不含任何 THRILL_WORDS 的中性填充

    def test_empty_and_no_hit_is_none(self):
        from generate_novel import release_profile
        self.assertEqual(release_profile('')['verdict'], 'none')
        self.assertEqual(
            release_profile(self.FILLER * 200)['verdict'], 'none')

    def test_single_hit_is_single_not_structure(self):
        from generate_novel import release_profile
        # 单点即使位置极端也判 single：落点无结构可言，密度指标负责
        text = self.FILLER * 180 + '顿悟。' + self.FILLER * 10
        p = release_profile(text)
        self.assertEqual(p['verdict'], 'single')
        self.assertEqual(p['hits'], 1)

    def test_front_loaded_when_all_hits_in_first_half(self):
        from generate_novel import release_profile
        text = ('顿悟。' + self.FILLER * 60 + '识破。'
                + self.FILLER * 150)
        p = release_profile(text)
        self.assertEqual(p['verdict'], 'front_loaded')
        self.assertEqual(p['hits'], 2)
        self.assertLess(p['last'], 0.5)

    def test_late_start_when_first_hit_after_60pct(self):
        from generate_novel import release_profile
        text = (self.FILLER * 160 + '顿悟。'
                + self.FILLER * 40 + '识破。')
        p = release_profile(text)
        self.assertEqual(p['verdict'], 'late_start')
        self.assertGreater(p['first'], 0.6)

    def test_ok_when_release_spans_second_half(self):
        from generate_novel import release_profile
        text = (self.FILLER * 70 + '顿悟。'
                + self.FILLER * 60 + '识破。'
                + self.FILLER * 60)
        p = release_profile(text)
        self.assertEqual(p['verdict'], 'ok')
        self.assertGreaterEqual(p['last'], 0.5)
        self.assertLessEqual(p['first'], 0.6)

    def test_ev_fragment_carries_review_evidence(self):
        from generate_novel import release_ev_fragment
        ok_text = (self.FILLER * 70 + '顿悟。'
                   + self.FILLER * 60 + '识破。' + self.FILLER * 60)
        self.assertIn('结构正常', release_ev_fragment(ok_text))
        late_text = self.FILLER * 160 + '顿悟。' + self.FILLER * 40 + '识破。'
        self.assertIn('rhythm 维度不应高于 60', release_ev_fragment(late_text))
        front_text = ('顿悟。' + self.FILLER * 60 + '识破。'
                      + self.FILLER * 150)
        self.assertIn('前置泄洪', release_ev_fragment(front_text))
        self.assertIn('不适用', release_ev_fragment(self.FILLER * 200))

    def test_quality_check_records_release_verdict(self):
        from generate_novel import quality_check
        content = '顿悟。' + self.FILLER * 60 + '识破。' + self.FILLER * 150
        chapters = [{'idx': 1, 'content': content}]
        report = quality_check(chapters)
        self.assertEqual(report[0]['release'], 'front_loaded')
        self.assertEqual(chapters[0]['_release'], 'front_loaded')


class DedupChaptersByIdxTest(unittest.TestCase):
    """按章号去重保最新 + 升序排序的纯函数回归。

    断点续传 / 结构补章会就地 append，导致同 idx 出现新旧两份记录、且顺序
    可能乱——质检与导出必须同口径基于去重排序后的列表，否则重复统计/乱序导出。
    """

    @staticmethod
    def _ch(idx, tag):
        return {'idx': idx, 'content': f'第{idx}章内容-{tag}'}

    def test_dedup_keeps_latest_record(self):
        chapters = [self._ch(1, '旧'), self._ch(1, '新')]
        result = dedup_chapters_by_idx(chapters)
        self.assertEqual(len(result), 1)
        self.assertIn('新', result[0]['content'])

    def test_sorts_by_idx_ascending(self):
        chapters = [self._ch(3, 'c'), self._ch(1, 'a'), self._ch(2, 'b')]
        result = dedup_chapters_by_idx(chapters)
        self.assertEqual([c['idx'] for c in result], [1, 2, 3])

    def test_dedup_and_sort_combined(self):
        # 乱序 + 重复：3章应去重成 1/2/3，且第2章保留后写的新记录
        chapters = [self._ch(2, '旧'), self._ch(1, 'a'),
                    self._ch(2, '新'), self._ch(3, 'c')]
        result = dedup_chapters_by_idx(chapters)
        self.assertEqual([c['idx'] for c in result], [1, 2, 3])
        self.assertIn('新', result[1]['content'])

    def test_does_not_mutate_input(self):
        chapters = [self._ch(2, 'b'), self._ch(1, 'a')]
        snapshot = [dict(c) for c in chapters]
        dedup_chapters_by_idx(chapters)
        self.assertEqual(chapters, snapshot)

    def test_empty_returns_empty(self):
        self.assertEqual(dedup_chapters_by_idx([]), [])

    def test_single_chapter_unchanged(self):
        chapters = [self._ch(5, 'only')]
        result = dedup_chapters_by_idx(chapters)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['idx'], 5)


if __name__ == '__main__':
    unittest.main()
