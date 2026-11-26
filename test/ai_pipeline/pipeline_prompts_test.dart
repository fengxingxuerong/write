import 'package:flutter_test/flutter_test.dart';
import 'package:novel_writer/ai_pipeline/prompts/pipeline_prompts.dart';

/// pipeline_prompts 关键 prompt 的内容回归（防双端同步倒退）。
void main() {
  group('stateExtractPrompt', () {
    test('硬状态含人物关系条目与关系格式行（防关系张冠李戴，2026-09-23）', () {
      final String p = stateExtractPrompt('正文', '旧状态');
      expect(p, contains('人物关系'));
      expect(p, contains('关系：A是B的师父'));
      expect(p, contains('旧状态'));
    });

    test('旧状态为空时渲染（无）', () {
      expect(stateExtractPrompt('正文', ''), contains('（无）'));
    });
  });

  group('scenePrompt', () {
    test('携带场景上限、已完成场景与拒收反馈', () {
      final String p = scenePrompt(
        sceneNo: 2,
        totalScenes: 3,
        stage: '承',
        goal: '推进冲突',
        beats: const <String>[],
        prevText: '前文',
        targetWords: 600,
        completedGoals: const <String>['已取得工牌'],
        rejectionReason: '场景超长',
      );
      expect(p, contains('目标 600 字'));
      expect(p, contains('810 字'));
      expect(p, contains('已取得工牌'));
      expect(p, contains('上一稿已被拒收'));
      expect(p, contains('信息密度'));
    });
  });

  group('chapterCleanupPrompt', () {
    test('点名问题并给字数区间', () {
      final String p = chapterCleanupPrompt(
        '正文',
        issues: const <String>['水段：无推进铺陈'],
        minWords: 1500,
        maxWords: 2700,
      );
      expect(p, contains('水段：无推进铺陈'));
      expect(p, contains('不少于 1500 字'));
      expect(p, contains('不得超过 2700 字'));
    });
  });

  group('qualityReviewPrompt', () {
    test('qaEvidence 注入本地质检证据块（与 Python qa_evidence 同口径）', () {
      final String p = qualityReviewPrompt('正文', qaEvidence: '章末钩子检测：命中 ✅');
      expect(p, contains('本地质检证据'));
      expect(p, contains('章末钩子检测：命中'));
    });

    test('无证据时不渲染证据块', () {
      expect(qualityReviewPrompt('正文'), isNot(contains('本地质检证据')));
    });
  });
}
