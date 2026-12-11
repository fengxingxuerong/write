import 'dart:math' as math;

import 'package:characters/characters.dart';

import 'package:novel_writer/models/chapter.dart';

/// 跨章节一致性检查结果。
class ConsistencyReport {
  /// 构造。
  const ConsistencyReport({
    this.nameIssues = const <NameIssue>[],
    this.worldIssues = const <WorldIssue>[],
    this.plotIssues = const <PlotIssue>[],
    this.protagonistIssues = const <ProtagonistIssue>[],
  });

  /// 人名不一致问题。
  final List<NameIssue> nameIssues;

  /// 世界观设定冲突。
  final List<WorldIssue> worldIssues;

  /// 剧情逻辑矛盾。
  final List<PlotIssue> plotIssues;

  /// 主角连续性问题（连续多章主角完全未出场，2026-09-30 新增）。
  final List<ProtagonistIssue> protagonistIssues;

  /// 总问题数。
  int get totalIssues =>
      nameIssues.length +
      worldIssues.length +
      plotIssues.length +
      protagonistIssues.length;

  /// 是否有问题。
  bool get hasIssues => totalIssues > 0;

  /// 人类可读摘要。
  String get summary {
    if (!hasIssues) {
      return '一致性检测通过，未发现跨章矛盾。';
    }
    // 主角连续性是最严重的成书级问题，单独点名列在最前，避免被
    // 「人名 N 处」淹没——真机长篇就是主角消失 4 章却没被看见。
    final StringBuffer b = StringBuffer('检测到 $totalIssues 处跨章矛盾：');
    if (protagonistIssues.isNotEmpty) {
      b.write('主角连续性 ${protagonistIssues.length} 处、');
    }
    b.write(
      '人名 ${nameIssues.length} 处、'
      '世界观 ${worldIssues.length} 处、'
      '剧情 ${plotIssues.length} 处。',
    );
    return b.toString();
  }
}

/// 主角连续性问题（主角连续多章完全未出场）。
class ProtagonistIssue {
  /// 构造。
  const ProtagonistIssue({
    required this.protagonist,
    required this.absentFrom,
    required this.absentTo,
    required this.absentChapters,
    required this.totalChapters,
    required this.reason,
    this.recommendation,
  });

  /// 被推断出的主角名。
  final String protagonist;

  /// 缺席起始章序（1 基语义：由 [Chapter.order] 决定）。
  final int absentFrom;

  /// 缺席结束章序。
  final int absentTo;

  /// 连续缺席章数。
  final int absentChapters;

  /// 全书章数。
  final int totalChapters;

  /// 问题描述（人类可读）。
  final String reason;

  /// 修复建议。
  final String? recommendation;
}

/// 人名不一致。
class NameIssue {
  /// 构造。
  const NameIssue({
    this.nameA,
    this.chapterA,
    this.nameB,
    this.chapterB,
    required this.reason,
    this.recommendation,
  });

  /// 第一个名称。
  final String? nameA;

  /// 第一个名称出现的章节。
  final int? chapterA;

  /// 第二个名称。
  final String? nameB;

  /// 第二个名称出现的章节。
  final int? chapterB;

  /// 问题描述。
  final String reason;

  /// 修复建议。
  final String? recommendation;
}

/// 世界观冲突。
class WorldIssue {
  /// 构造。
  const WorldIssue({
    required this.chapterX,
    required this.sentenceX,
    required this.chapterY,
    required this.sentenceY,
    required this.reason,
  });

  /// 章节 X。
  final int chapterX;

  /// X 中的句子。
  final String sentenceX;

  /// 章节 Y。
  final int chapterY;

  /// Y 中的句子。
  final String sentenceY;

  /// 问题描述。
  final String reason;
}

/// 剧情矛盾。
class PlotIssue {
  /// 构造。
  const PlotIssue({
    required this.chapterX,
    required this.sentenceX,
    required this.chapterY,
    required this.sentenceY,
    required this.reason,
  });

  final int chapterX;
  final String sentenceX;
  final int chapterY;
  final String sentenceY;
  final String reason;
}

/// 跨章节一致性检查器（本地算法 + 正则推理，无需 LLM）。
///
/// 检测三类常见问题：
/// 1. 同一角色在不同章节名字不同（别字/混用/临时改名未说明）
/// 2. 世界观基础设定前后矛盾（灵气是否存在/修炼体系/货币/地名）
/// 3. 剧情逻辑冲突（角色已死又出现、师父变徒弟等）
class NovelConsistencyChecker {
  /// 私有构造。
  const NovelConsistencyChecker._();

  /// 对整本小说运行一致性检查。
  /// 跨章节一致性检查器（本地算法 + 正则推理，无需 LLM）。
  ///
  /// 检测三类常见问题：
  ///
  /// [protagonist] 非空时**额外**跑主角连续性检查（见 [protagonistContinuity]）。
  /// 为空则跳过该维度——书级体检拿不到主角名时宁可不报也不误报。
  static ConsistencyReport check(
    List<Chapter> chapters, {
    String? protagonist,
  }) {
    // 按 order 排序后逐章分析。
    final List<Chapter> sorted = List<Chapter>.from(chapters)
      ..sort((a, b) => a.order.compareTo(b.order));

    return ConsistencyReport(
      nameIssues: _checkNames(sorted),
      worldIssues: _checkWorldSettings(sorted),
      plotIssues: _checkPlot(sorted),
      protagonistIssues: protagonistContinuity(
        sorted,
        protagonist: protagonist,
      ),
    );
  }

  /// ============================================================
  /// 主角连续性（书级维度，2026-09-30 新增）。
  ///
  /// [protagonist] 为空时**不做推断**，直接返回空列表——书级体检拿不到
  /// 大纲主角名时，宁可不报也不误报（见下方「为何不复用 _extractPersonNames」）。
  /// 传入主角名是准确率最高的用法：`Novel` 的角色表 / 大纲 `protagonist` 字段
  /// 都有这个值。
  ///
  /// 【为何不复用 `_extractPersonNames` 推断主角】
  /// 该提取器要求「在**同一章内**出现 ≥2 次且带上下文线索（称谓/动作）」，
  /// 适合找「本章有哪些配角」，但不适合推断**贯穿全书的主角**：
  /// 主角在某一章可能只出现 1 次（那章是别人视角），于是他会被逐章漏掉，
  /// tracker 里根本攒不出「出场章集合」。真机长篇实测：按章提取后
  /// 陆沉的出场章数不足 3 章，连候选门槛都过不了 → 检测恒返回 0 条。
  /// 主角必须**按全书纯字面计数**，不依赖单章上下文。
  static List<ProtagonistIssue> protagonistContinuity(
    List<Chapter> chapters, {
    String? protagonist,
    int minChapterHits = 2,
    int absentRunFrom = 2,
  }) {
    final List<ProtagonistIssue> issues = <ProtagonistIssue>[];
    final String hero = (protagonist ?? '').trim();
    if (hero.length < 2 || chapters.length < 3) {
      return issues;
    }
    if (chapters.length < absentRunFrom + 1) {
      return issues;
    }
    // 按 order 升序扫描，逐章统计主角**纯字面**出现次数。
    final List<Chapter> sorted = List<Chapter>.from(chapters)
      ..sort((a, b) => a.order.compareTo(b.order));
    final List<bool> present = <bool>[];
    int presentCount = 0;
    for (final Chapter ch in sorted) {
      final int n = ch.content.split(hero).length - 1;
      final bool has = n >= minChapterHits;
      present.add(has);
      if (has) presentCount++;
    }
    // 主角在绝大多数章出场（或书太短）→ 无缺席可言，不报
    if (presentCount < 3) {
      return issues;
    }
    if (presentCount >= sorted.length) {
      return issues;
    }
    // 扫描连续缺席段。展示用章号取「章序 + 1」：[Chapter.order] 是 0 基下标，
    // 直接把它当章号报出去会整体错位一章（报「第 0 章」）。
    // 这里用 sorted 的下标（已按 order 升序）+1 作为对外章号，
    // 与导出/评审里「第 N 章」的 1 基口径一致。
    int? start;
    for (int i = 0; i < present.length; i++) {
      if (!present[i]) {
        start ??= i;
      } else if (start != null) {
        if (i - start >= absentRunFrom) {
          issues.add(
            ProtagonistIssue(
              protagonist: hero,
              absentFrom: start + 1,
              absentTo: i,
              absentChapters: i - start,
              totalChapters: sorted.length,
              reason:
                  '主角「$hero」自第 ${start + 1} 章起连续 '
                  '${i - start} 章完全未出场（全书 ${sorted.length} 章，'
                  '仅 $presentCount 章有他）——读者会认为中途换了主角，'
                  '须核对这几章的 POV 人物是否被写错',
              recommendation:
                  '核对第 ${start + 1}~$i 章：'
                  '若主角确实该出场，需把正文人名改回「$hero」；'
                  '若这几章本就是他人视角，需在大纲里显式标注 POV 切换',
            ),
          );
        }
        start = null;
      }
    }
    // 缺席一直延续到书末
    if (start != null && present.length - start >= absentRunFrom) {
      issues.add(
        ProtagonistIssue(
          protagonist: hero,
          absentFrom: start + 1,
          absentTo: sorted.length,
          absentChapters: present.length - start,
          totalChapters: sorted.length,
          reason:
              '主角「$hero」自第 ${start + 1} 章起至书末连续 '
              '${present.length - start} 章完全未出场（全书 ${sorted.length} 章）'
              '——书末主角消失，读者会认为换了主角或烂尾',
          recommendation:
              '核对第 ${start + 1}~${sorted.length} 章的 POV，'
              '确认主角是否被误写成他人',
        ),
      );
    }
    return issues;
  }

  /// ============================================================
  /// 1. 人名一致性：找类似名字（编辑距离 ≤ 1）
  /// ============================================================
  static List<NameIssue> _checkNames(List<Chapter> chapters) {
    // 候选名提取：每章找出 2~4 字"人名模式"高频词。
    // 简化：按"姓氏 + 1~3 字"列出在 ≥ 2 章中出现的 token。
    final Map<String, _NameTracker> tracker = <String, _NameTracker>{};

    for (final Chapter ch in chapters) {
      final Set<String> namesInChapter = _extractPersonNames(ch.content);
      for (final String name in namesInChapter) {
        tracker
            .putIfAbsent(name, () => _NameTracker(name, <int>{}))
            .chapters
            .add(ch.order);
      }
    }

    // 两两比对：编辑距离 ≤ 1 的两个名字若都跨章出现 → 疑似统一人名笔误
    //
    // 性能（2026-09-30 修）：旧实现对**全部**候选名做 O(n²) 两两编辑距离。
    // 真机 33 章 / 12.6 万字抽出 935 个候选名 → 436,645 次比对，
    // 桌面端全书体检要跑几十秒（实测测试进程被拖到超时）。
    //
    // 编辑距离 ≤ 1 蕴含「两串长度差 ≤ 1」，故按长度分桶后只需在
    // **同桶与相邻桶**内比对：3 个桶把比较量降到约 1/3，且结论完全等价
    // （长度差 ≥ 2 的两串编辑距离必然 ≥ 2，本就不会命中）。
    final List<NameIssue> issues = <NameIssue>[];
    final List<String> names = tracker.keys.toList();
    final Map<int, List<String>> byLen = <int, List<String>>{};
    for (final String n in names) {
      byLen.putIfAbsent(n.length, () => <String>[]).add(n);
    }
    final List<int> lens = byLen.keys.toList()..sort();
    final Set<String> reported = <String>{};
    void compare(String a, String b) {
      if (_editDistance(a, b) != 1) {
        return;
      }
      // 同一对只报一次（A~B 与 B~A 去重）
      final String key = a.compareTo(b) <= 0 ? '$a|$b' : '$b|$a';
      if (!reported.add(key)) {
        return;
      }
      final _NameTracker ta = tracker[a]!;
      final _NameTracker tb = tracker[b]!;
      // 两边都跨至少 2 章 → 更可能是笔误
      if (ta.chapters.length >= 2 && tb.chapters.length >= 2) {
        issues.add(
          NameIssue(
            nameA: ta.name,
            chapterA: ta.chapters.first,
            nameB: tb.name,
            chapterB: tb.chapters.first,
            reason: '「${ta.name}」与「${tb.name}」仅差一字，疑为同一人名笔误',
            recommendation: '确认正确名字，全书统一',
          ),
        );
      }
    }

    for (int i = 0; i < lens.length; i++) {
      for (int j = i; j < lens.length; j++) {
        if (j - i > 1) break; // 长度差 ≥ 2 不可能编辑距离 ≤ 1
        final List<String> A = byLen[lens[i]]!;
        final List<String> B = byLen[lens[j]]!;
        if (j == i) {
          for (int x = 0; x < A.length; x++) {
            for (int y = x + 1; y < A.length; y++) {
              compare(A[x], A[y]);
            }
          }
        } else {
          for (final String a in A) {
            for (final String b in B) {
              compare(a, b);
            }
          }
        }
      }
    }
    return issues;
  }

  /// 提取可能的人名 token（2~4 字 CJK 高频片段 + 上下文线索）。
  /// 简化：连续 2~4 个 CJK 且不在停用表的片段，且出现 ≥ 2 次，视为候选。
  static Set<String> _extractPersonNames(String text) {
    final Map<String, int> freq = <String, int>{};
    final List<String> chars = text.characters.toList();

    // 第一遍：纯频次统计（不依赖上下文）。
    for (int len = 2; len <= 4; len++) {
      for (int i = 0; i <= chars.length - len; i++) {
        final String token = chars.sublist(i, i + len).join();
        if (!_allCjk(token)) {
          continue;
        }
        if (_isStopName(token)) {
          continue;
        }
        // 「首字是姓才算人名」——与 Python `fanqie_metrics.looks_like_name`
        // 同口径。**本函数的文档注释一直这么写，实现却从未做这道闸**，于是
        // 「我不 / 也不 / 在琉 / 在琉璃」这类只靠后缀动词线索混进来的滑窗
        // 碎片也进了候选，两两编辑距离＝1 → 把干净的书报成「人名不一致 3 处」
        // （由 test/engine/quality/writing_ability_test.dart 抓出）。
        if (!_looksLikeName(chars, i, token)) {
          continue;
        }
        freq[token] = (freq[token] ?? 0) + 1;
      }
    }

    // 第二遍：对频次 ≥ 2 的候选检查是否有上下文线索（任一出现位置即可）。
    final Set<String> candidates = <String>{};
    // 性能（2026-09-30 修）：`contentChars` 原来在**每个候选**的循环体内
    // 重新 `text.characters.toList()`——一段 4000 字的章有上千个候选，
    // 于是要建上千次 4000 元素的列表（≈ 400 万次图素簇拆分），
    // 真机 33 章跑下来直接把测试拖到超时。提到循环外建一次即可，
    // 语义完全不变（text 在函数内不变）。
    final List<String> contentChars = chars;
    // 性能（2026-09-30 修）：code unit → char pos 映射建**一次**，
    // 供第二遍 O(1) 查表（旧实现每次都从文本开头重扫全文）。
    final List<int> posMap = _buildCharPosMap(text);
    for (final MapEntry<String, int> e in freq.entries) {
      if (e.value < 2) {
        continue;
      }
      // 人名候选不得以虚词/纯动作动词收尾（碎片过滤）。
      if (_isNonNameTail(e.key)) {
        continue;
      }
      // 遍历所有出现位置，任一位置上下文成立即采纳
      int searchFrom = 0;
      while (true) {
        final int idx = text.indexOf(e.key, searchFrom);
        if (idx < 0) {
          break;
        }
        final int charPos = _byteIndexToCharPos(text, idx, posMap);
        if (_hasNameContext(contentChars, charPos, e.key.characters.length)) {
          candidates.add(e.key);
          break;
        }
        searchFrom = idx + 1;
      }
    }
    return candidates;
  }

  /// 预建 code unit → character 下标映射，让 [_extractPersonNames] 第二遍
  /// 的位置换算从「每次从文本开头重扫」变成 O(1) 查表。
  ///
  /// 性能（2026-09-30 修）：旧实现每次调用都从**文本开头**用 `text.characters`
  /// 逐字扫到目标位置。而 [_extractPersonNames] 的第二遍对
  /// 「每个候选 × 每个出现位置」都调它——一章 4000 字有上千个候选，
  /// 于是要扫上千遍全文（≈ 400 万次图素簇迭代），真机 33 章累计 25 秒。
  /// 建一次映射后同一检查降到 1.4 秒（18 倍）。
  ///
  /// `map[i]` = 走完 i 个 UTF-16 code unit 后的 character 下标。
  /// 长度 = text.length + 1，于是 `map[text.length]` 也有定义（= 总字数）。
  static List<int> _buildCharPosMap(String text) {
    final List<int> map = List<int>.filled(text.length + 1, 0);
    int cu = 0;
    int pos = 0;
    for (final String ch in text.characters) {
      // 该码元簇占 [cu, cu + ch.length)
      for (int k = 0; k < ch.length; k++) {
        if (cu + k < map.length) map[cu + k] = pos;
      }
      cu += ch.length;
      pos++;
    }
    if (text.length < map.length) map[text.length] = pos;
    return map;
  }

  /// O(1) 版位置换算：用预建映射查表。
  static int _byteIndexToCharPos(String text, int byteIndex, List<int> map) {
    if (byteIndex <= 0) {
      return 0;
    }
    if (byteIndex >= map.length) {
      return map.isEmpty ? 0 : map.last;
    }
    return map[byteIndex];
  }

  /// 片段周围是否有"称呼上下文"（前缀后缀线索）。
  static bool _hasNameContext(List<String> chars, int start, int len) {
    // 前缀线索：姓氏 / 小 / 老
    if (start > 0) {
      final String prev = chars[start - 1];
      if (prev == '小' || prev == '老' || _isSurname(prev)) {
        return true;
      }
    }
    // 后缀线索：说/道/笑/看/来/去/走/回/进/出/站/坐
    final int after = start + len;
    if (after < chars.length) {
      final String next = chars[after];
      if (<String>[
        '说',
        '道',
        '笑',
        '看',
        '来',
        '去',
        '走',
        '回',
        '进',
        '出',
        '站',
        '坐',
        '叫',
        '问',
        '想',
        '听',
        '吃',
        '喝',
        '躺',
        '跪',
        '飞',
      ].contains(next)) {
        return true;
      }
    }
    return false;
  }

  /// 世界观断言分句用（编译一次常驻，旧实现在每章循环里重编）。
  static final RegExp _negationSplit = RegExp(r'[。！？\n]+');

  /// ============================================================
  /// 2. 世界观设定冲突：找否定模式反转（"有 X" vs "没有 X"）
  /// ============================================================
  static List<WorldIssue> _checkWorldSettings(List<Chapter> chapters) {
    final List<WorldIssue> issues = <WorldIssue>[];

    // 关键设定关键词表
    const List<String> keywords = <String>[
      '灵气',
      '斗气',
      '魔力',
      '元力',
      '真元',
      '灵石',
      '炼气',
      '筑基',
      '金丹',
      '宗门',
      '大陆',
      '帝国',
    ];

    // 提取每章关键句：含关键词及否定词的句子
    final Map<int, List<_Claim>> claims = <int, List<_Claim>>{};
    for (final Chapter ch in chapters) {
      final List<_Claim> chClaims = <_Claim>[];
      final List<String> sentences = ch.content.split(_negationSplit);
      for (final String sent in sentences) {
        for (final String kw in keywords) {
          if (sent.contains(kw)) {
            final bool negated = _isNegated(sent, kw);
            chClaims.add(_Claim(sentence: sent, keyword: kw, negated: negated));
          }
        }
      }
      claims[ch.order] = chClaims;
    }

    // 跨章节比对同一 keyword 的否定/肯定是否冲突
    for (int i = 0; i < chapters.length; i++) {
      for (int j = i + 1; j < chapters.length; j++) {
        final int oi = chapters[i].order;
        final int oj = chapters[j].order;
        for (final _Claim ci in claims[oi] ?? <_Claim>[]) {
          for (final _Claim cj in claims[oj] ?? <_Claim>[]) {
            if (ci.keyword == cj.keyword && ci.negated != cj.negated) {
              issues.add(
                WorldIssue(
                  chapterX: oi,
                  sentenceX: ci.sentence,
                  chapterY: oj,
                  sentenceY: cj.sentence,
                  reason:
                      '第 $oi 章「${ci.keyword}」(${ci.negated ? "否定" : "肯定"}) '
                      '与第 $oj 章「${cj.keyword}」(${cj.negated ? "否定" : "肯定"})设定相反',
                ),
              );
              // 每对 keyword 只报一次，避免爆炸
              break;
            }
          }
        }
      }
    }
    return issues.take(10).toList(); // 限制数量避免溢出
  }

  /// ============================================================
  /// 3. 剧情矛盾：检测已死角色/已发生事件的时间线反转
  /// ============================================================
  static List<PlotIssue> _checkPlot(List<Chapter> chapters) {
    final List<PlotIssue> issues = <PlotIssue>[];

    // 死/活/伤 状态动词的正则
    const List<String> deathPatterns = <String>[
      '死',
      '牺牲',
      '陨落',
      '殒命',
      '身亡',
      '毙命',
    ];

    // 性能（2026-09-30 修）：`_extractDeadCharacters` 原来在**内层**章循环里
    // 重算——同一章 A 要被扫 30 次（n-1 次），33 章就是 465 次全文扫描。
    // 提到外层按章预算一次，语义不变。
    final List<Set<String>> deadPerChapter = <Set<String>>[
      for (final Chapter ch in chapters)
        _extractDeadCharacters(ch.content, deathPatterns),
    ];

    for (int i = 0; i < chapters.length; i++) {
      for (int j = i + 1; j < chapters.length; j++) {
        final Chapter a = chapters[i];
        final Chapter b = chapters[j];
        // 检查 A 中的死角色 在 B 中是否还活着（直接出现且无复活/回忆标记）
        final Set<String> deadInA = deadPerChapter[i];
        if (deadInA.isEmpty) {
          continue;
        }
        for (final String name in deadInA) {
          // B 含此人 + 活的标记，且无"回忆""墓""灵位"等标记 → 报错
          if (b.content.contains(name) && !_hasFlashbackTag(b.content)) {
            issues.add(
              PlotIssue(
                chapterX: a.order,
                sentenceX: '第 ${a.order} 章「$name」已死',
                chapterY: b.order,
                sentenceY: '第 ${b.order} 章「$name」出现（无复活/回忆标记）',
                reason: '「$name」在第 ${a.order} 章已死亡，但第 ${b.order} 章仍作为活人出现',
              ),
            );
            if (issues.length >= 5) return issues; // 限制数量
          }
        }
      }
    }
    return issues;
  }

  /// 提取某章中"已死"的角色名（XX 死了 / 杀死了 XX）。
  static Set<String> _extractDeadCharacters(
    String content,
    List<String> patterns,
  ) {
    final Set<String> result = <String>{};
    for (final String pat in patterns) {
      // 搜索所有出现位置
      int searchFrom = 0;
      while (true) {
        final int idx = content.indexOf(pat, searchFrom);
        if (idx < 0) {
          break;
        }
        // 取该位置之前的 15 字符作窗口
        final int from = math.max(0, idx - 15);
        final String window = content.substring(from, idx);
        final List<String> chars = window.characters.toList();
        // 依次从前向后滑动，寻找可能的 CJK 2~4 字人名候选
        for (int startPos = 0; startPos < chars.length; startPos++) {
          for (int len = 2; len <= 4 && startPos + len <= chars.length; len++) {
            final String candidate = chars
                .sublist(startPos, startPos + len)
                .join();
            if (_allCjk(candidate) && !_isStopName(candidate)) {
              // 「像人名」+「不以虚词收尾」两道闸：与 [_extractPersonNames]
              // 拉齐口径，杜绝把滑窗碎片当死者（详见 [_looksLikeName]）。
              if (!_looksLikeName(chars, startPos, candidate)) {
                continue;
              }
              if (_isNonNameTail(candidate)) {
                continue;
              }
              result.add(candidate);
            }
          }
        }
        searchFrom = idx + 1;
      }
    }
    return result;
  }

  /// 人名候选的「像人名」闸：首字须为姓氏（或前一字是「小 / 老」这类昵称前缀）。
  ///
  /// 与 Python `scripts/fanqie_metrics.py::looks_like_name`（「首字是姓才算人名」）
  /// 同一口径——Python 侧是主流水线，口径以它为准。
  ///
  /// 修误报（由 `test/engine/quality/writing_ability_test.dart` 抓出）：
  /// 死亡词前 15 字的滑窗会把「被**退婚**羞辱，濒死」「说**明水**越」这类碎片当成
  /// 死者名字，而同一碎片又在后一章出现（「退婚的帖子当着满堂人的面」），于是把
  /// 一本正文毫无问题的书报成「剧情矛盾 5 处」；只靠后缀动词线索混进来的
  /// 「我不 / 也不 / 在琉」同理——检查器自己在造谣。哲学与 [_isNonNameTail] 一致：
  /// 宁可漏报，也不误报污染结论。
  static bool _looksLikeName(
    List<String> chars,
    int startPos,
    String candidate,
  ) {
    if (startPos > 0) {
      final String prev = chars[startPos - 1];
      if (prev == '小' || prev == '老') {
        return true;
      }
    }
    return _isSurname(candidate.characters.first);
  }

  /// 判断句子是否含有回忆/过去标记（闪回时出现的死人不算矛盾）。
  static bool _hasFlashbackTag(String content) {
    const List<String> tags = <String>[
      '回忆',
      '想起',
      '过去',
      '曾经',
      '那时',
      '当年',
      '墓',
      '灵位',
      '遗像',
      '梦中',
      '幻觉',
    ];
    return tags.any((String t) => content.contains(t));
  }

  /// ============================================================
  /// 工具方法
  /// ============================================================

  /// Levenshtein 编辑距离。
  static int _editDistance(String a, String b) {
    if (a == b) {
      return 0;
    }
    if (a.isEmpty) {
      return b.length;
    }
    if (b.isEmpty) {
      return a.length;
    }
    final List<int> prev = List<int>.generate(b.length + 1, (int i) => i);
    final List<int> curr = List<int>.filled(b.length + 1, 0);
    for (int i = 1; i <= a.length; i++) {
      curr[0] = i;
      for (int j = 1; j <= b.length; j++) {
        final int cost = a[i - 1] == b[j - 1] ? 0 : 1;
        curr[j] = math.min(
          math.min(curr[j - 1] + 1, prev[j] + 1),
          prev[j - 1] + cost,
        );
      }
      for (int j = 0; j <= b.length; j++) {
        prev[j] = curr[j];
      }
    }
    return curr[b.length];
  }

  /// 判断字符串是否全部由 CJK 构成。
  static bool _allCjk(String s) {
    for (final String ch in s.characters) {
      final int c = ch.codeUnitAt(0);
      final bool isCjk =
          (c >= 0x4E00 && c <= 0x9FFF) || (c >= 0x3400 && c <= 0x4DBF);
      if (!isCjk) {
        return false;
      }
    }
    return true;
  }

  /// 名字停用词（明显不是名字的 2~4 字组合）。
  static bool _isStopName(String s) {
    const Set<String> stops = <String>{
      '自己',
      '什么',
      '这个',
      '那个',
      '他们',
      '她们',
      '我们',
      '你们',
      '可是',
      '但是',
      '然后',
      '只是',
      '所以',
      '因为',
      '虽然',
      '不是',
      '已经',
      '可以',
      '没',
      '有',
    };
    return stops.contains(s);
  }

  /// 人名候选的**尾字黑名单**：以这些字收尾的 2~4 字片段几乎必是动词短语
  /// 或语法碎片，而非人名。
  ///
  /// 修 2026-10-02 实测误报：都市题材正文「陈越把…」「陈越听了一会儿」
  /// 「陈越不是…」被滑窗切成 `越把 / 越听 / 越不`，因**前一字是姓氏「陈」**
  /// 命中 [_hasNameContext] 的前缀线索而进候选；「笑了出来」「看了看」里的
  /// `笑了 / 看了` 则因后一字（来 / 看）在后缀线索表里进候选。这些碎片两两比
  /// 编辑距离＝1，于是把一本**正文毫无问题**的书报成「人名不一致 6 处」——
  /// 检查器自己在造谣（由 test/engine/quality/writing_ability_test.dart 抓出）。
  ///
  /// 中文人名极少以这些字收尾，故按尾字一刀切：宁可漏报一个真笔误，也不误报
  /// 污染结论（与 `protagonistContinuity`「未传主角名时不报」同哲学）。
  /// 真笔误（王小明 / 王晓明，尾字「明」）不受影响。
  ///
  /// 与 Python 侧对齐：`scripts/fanqie_review.py::looks_like_name` 要求候选**首字**
  /// 是姓氏，天然排除这类切片碎片；Dart 侧因用「窗口 + 前后线索」判候选，才需要
  /// 本尾字黑名单补上同一道闸。改任一端请同步另一端。
  static bool _isNonNameTail(String s) {
    const Set<String> badTails = <String>{
      // 语法虚词 / 时态助词 / 关联词
      '了', '着', '过', '的', '地', '得', '把', '被', '在', '是',
      '就', '都', '也', '很', '和', '与', '或', '而', '但', '并',
      // 纯动作动词——正是 [_hasNameContext] 后缀线索表里的那些字。
      // 它们跟在名字**后面**才是线索，出现在名字**末尾**就说明窗口切错了。
      '说', '道', '笑', '看', '来', '去', '走', '回', '进', '出',
      '站', '坐', '叫', '问', '想', '听', '吃', '喝', '躺', '跪', '飞',
    };
    if (s.isEmpty) {
      return true;
    }
    return badTails.contains(s.characters.last);
  }

  /// 常用姓氏（与 Python `scripts/fanqie_metrics.py::SURNAMES` 对齐 + 复姓）。
  ///
  /// 为什么要整表照搬 Python：Dart 侧原来只有 86 个（百家姓前段），**漏了
  /// 「陆 / 林 / 宋 / 程」这类真实在用的姓**，而本项目的实测主角就有「陆沉」
  /// 「林舟」。[_looksLikeDeadName] 用的是「首字是姓才算人名」，一旦漏姓，
  /// 真人物的死亡矛盾会被整条漏掉——口径以 Python 主流水线为准。
  static final Set<String> _surnames = <String>{
    // Python `fanqie_metrics.SURNAMES` 全表（主流水线口径，拆三段便于阅读）。
    ...'王李张刘陈杨黄赵周吴徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡'.split(''),
    ...'余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯'.split(''),
    ...'龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤柴桑关岳鲍盛赖樊温柯岑路桂傅齐应宗简'.split(''),
    // Dart 侧原有、Python 表未单列的（保留不删，姓氏表宁宽勿窄）。
    ...'褚卫尤施华戚葛郎鲁苗凤花俞柳倪滕殷毕安常乐时皮伍元卜和穆萧'.split(''),
    // 复姓整词识别（Python 仅按首字判，Dart 侧保留整词，识别更准）。
    '司马', '上官', '欧阳', '诸葛', '端木', '独孤', '慕容', '司徒', '尉迟', '长孙',
  };

  static bool _isSurname(String s) => _surnames.contains(s);

  /// 句子是否为否定形式（关键 setting 前有 "不"/"没"/"无"/"没有"）。
  static bool _isNegated(String sentence, String keyword) {
    final int idx = sentence.indexOf(keyword);
    if (idx < 0) {
      return false;
    }
    // 取关键词前 6 字符看是否有否定词
    final int from = math.max(0, idx - 6);
    final String prefix = sentence.substring(from, idx);
    const List<String> negs = <String>[
      '不',
      '没',
      '无',
      '没有',
      '并未',
      '不曾',
      '决不',
      '毫无',
    ];
    return negs.any((String n) => prefix.contains(n));
  }
}

/// 追踪某名字出现的章节。
class _NameTracker {
  _NameTracker(this.name, this.chapters);
  final String name;
  final Set<int> chapters;
}

/// 某章节中关于关键词的一条主张。
class _Claim {
  const _Claim({
    required this.sentence,
    required this.keyword,
    required this.negated,
  });
  final String sentence;
  final String keyword;
  final bool negated;
}
