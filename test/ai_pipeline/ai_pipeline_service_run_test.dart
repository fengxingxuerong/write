import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:novel_writer/ai_pipeline/models/ai_pipeline_models.dart';
import 'package:novel_writer/ai_pipeline/prompts/pipeline_prompts.dart';
import 'package:novel_writer/ai_pipeline/services/ai_pipeline_service.dart';
import 'package:novel_writer/ai_pipeline/services/llm_router.dart';
import 'package:novel_writer/ai_pipeline/services/pipeline_storage.dart';
import 'package:novel_writer/core/errors/app_exceptions.dart';
import 'package:novel_writer/core/security/secret_store.dart';
import 'package:novel_writer/models/llm_config.dart';
import 'package:novel_writer/models/llm_usage.dart';

/// AiPipelineService.run 编排全流程测试（_FakeRouter 替身，零网络）。
///
/// 覆盖：启动取消、大纲规划失败、单章全流程（场景去重/标题/状态/伏笔台账）、
/// 场景规划失败默认骨架、场景续写、整章扩充、章末钩子补写采纳/被拒本地兜底、
/// 编辑润色采纳/过度压缩拒绝、低分自动重写、评分解析失败、断点续传跳过、
/// 目标字数/最大章数提前收官、每 5 章一致性审校 + 伏笔超时告警、
/// 未配置角色静默跳过。
void main() {
  late Directory tempDir;
  late PipelineStorage storage;

  setUp(() {
    tempDir = Directory.systemTemp.createTempSync('pipeline_svc_test_');
    storage = PipelineStorage(tempDir.path, secretStore: InMemorySecretStore());
  });

  tearDown(() {
    if (tempDir.existsSync()) {
      try {
        tempDir.deleteSync(recursive: true);
      } catch (_) {}
    }
  });

  // ---------------- Fake 基础设施 ----------------

  const LlmConfig fakeLlm = LlmConfig(
    provider: LlmProvider.openaiCompatible,
    model: 'fake-local',
    baseUrl: 'http://127.0.0.1:19110', // 本地地址免 Key → isConfigured=true
  );

  Map<AiRole, AiRoleConfig> roles(Iterable<AiRole> rs) =>
      <AiRole, AiRoleConfig>{
        for (final AiRole r in rs) r: AiRoleConfig(role: r, llm: fakeLlm),
      };

  // ---------------- 文本素材 ----------------

  /// 章末钩子尾句（含「就在这时/突然」信号词，PipelineQa 判有钩）。
  const String hookTail = '就在这时，门外突然传来一阵异动。';

  /// 平淡收尾（无钩子信号词）。
  const String blandTail = '林舟收拳而立，夜色归于平静。';

  String body(String tag) {
    const List<String> actions = <String>[
      '握紧拳头，迎着血煞盟的刀光侧身',
      '低头避开脚下的裂隙',
      '反手荡开迎面的一击',
      '借石壁转身推开同伴',
      '抢上台阶占据高处',
      '收刀护住身后的出口',
    ];
    return List<String>.generate(
      6,
      (int i) => '林舟${actions[i]}，第${i + 1}次交锋，$tag。',
    ).join();
  }

  String longBody(String tag) {
    const List<String> actions = <String>[
      '握紧拳头迎向刀光',
      '低头避开脚下裂隙',
      '反手荡开迎面一击',
      '借石壁转身推开同伴',
      '抢上台阶占据高处',
      '收刀护住身后出口',
      '俯身拾起湿铜哨',
      '侧耳听见梁木异响',
      '抬灯照亮墙角暗门',
      '迈步跨过积水石槽',
      '伸手按住松动门轴',
      '回身挡住追来的冷风',
    ];
    return List<String>.generate(
      12,
      (int i) => '林舟${actions[i]}，第${i + 1}次行动，$tag。',
    ).join();
  }

  /// 标准场景 1：钩子尾。
  final String scene1 = '${body('第一幕')}$hookTail';

  /// 标准场景 2：开头复述场景 1 结尾（触发衔接去重），结尾另带钩子。
  final String scene2 = '$hookTail${body('第二幕')}他抬头，竟然看见月亮变成了血色。';

  // ---------------- 配置/任务构造 ----------------

  AiPipelineConfig config({
    int totalWords = 100000,
    int maxChapters = 40,
    bool useEditor = false,
    bool useVerifier = false,
    bool useQualityReview = false,
    int qualityReviewEvery = 1,
    bool autoRewriteLowScore = false,
    int rewriteThreshold = 55,
    bool useStateTrack = false,
    String protagonist = '林舟',
    bool useChiefReview = false,
    Iterable<AiRole> activeRoles = const <AiRole>[
      AiRole.planner,
      AiRole.writer,
      AiRole.titler,
      AiRole.verifier,
    ],
  }) => AiPipelineConfig(
    totalWords: totalWords,
    maxChapters: maxChapters,
    genre: '玄幻',
    protagonist: protagonist,
    useEditor: useEditor,
    useVerifier: useVerifier,
    useQualityReview: useQualityReview,
    qualityReviewEvery: qualityReviewEvery,
    autoRewriteLowScore: autoRewriteLowScore,
    rewriteThreshold: rewriteThreshold,
    useStateTrack: useStateTrack,
    useChiefReview: useChiefReview,
    roles: roles(activeRoles),
  );

  // chiefSamples / chiefRewriteThreshold 属于 **AiPipelineTask**（不是
  // AiPipelineConfig）——模型里这两层的终审参数是分开的：config 只管
  // 「要不要跑终审」(useChiefReview)，采样次数与打回线挂在任务上。
  AiPipelineTask task(
    AiPipelineConfig cfg, {
    String id = 'task-1',
    int chiefSamples = 3,
    int chiefRewriteThreshold = 70,
  }) => AiPipelineTask(
    id: id,
    config: cfg,
    createdAt: DateTime(2026, 9, 1),
    chiefSamples: chiefSamples,
    chiefRewriteThreshold: chiefRewriteThreshold,
  );

  /// 全书大纲（1 章，目标 60 字——小而可控）。
  /// 预置大纲 JSON。
  ///
  /// [hook] 覆盖章纲 goal 里的钩子原文（用于回归「规划官写成 `类型（说明）`」
  /// 这一真机形态）。走 jsonEncode 序列化，括号/全角标点无需手工转义。
  String outlineJson({
    int idx = 1,
    int target = 500,
    String title = '觉醒',
    String? hook,
  }) {
    final String h = hook ?? '威胁逼近：血煞盟的人影一闪而逝';
    return jsonEncode(<String, dynamic>{
      'title': '测试之书',
      'world': '玄天大陆',
      'hook': '废柴觉醒',
      'chapter_outlines': <Map<String, dynamic>>[
        <String, dynamic>{
          'idx': idx,
          'title': title,
          'target': target,
          'goal': '林舟觉醒武魂｜钩子=$h',
        },
      ],
    });
  }

  /// 两场景规划（targetWords 300 → 137 字场景不触发续写阈值 120）。
  const String scenePlanJson =
      '{"scenes":[{"stage":"起","goal":"觉醒异象","targetWords":300},'
      '{"stage":"合","goal":"脱身","targetWords":300}]}';

  /// 常规应答器：按 prompt 标记分发，可用命名参数覆盖个别分支。
  String Function(String, String) baseRespond({
    String outline = '',
    String scenePlan = scenePlanJson,
    List<String>? sceneTexts,
    String hookPatch = '',
    String expansion = '',
    String sceneAdd = '',
    String title = '觉醒之夜',
    String verifierIssues = '{"issues":[]}',
    String quality = '',
    String state = '伤势：无\n境界：觉醒一层',
    String foreshadow =
        '{"foreshadows":[{"desc":"血煞盟的追杀令","status":"open","planted":1}]}',
    List<String>? editorOutputs,
    List<String>? chiefOutputs,
  }) {
    int sceneNo = 0;
    int editorNo = 0;
    int chiefNo = 0;
    final List<String> scenes = sceneTexts ?? <String>[scene1, scene2];
    return (String system, String user) {
      if (system == plannerSystemPrompt) {
        return user.contains('chapter_outlines') ? outline : scenePlan;
      }
      if (system == writerSystemPrompt) {
        if (user.contains('钩子句')) {
          return hookPatch;
        }
        if (user.contains('扩充到')) {
          return expansion;
        }
        if (user.contains('续写 300 字')) {
          return sceneAdd;
        }
        return scenes[(sceneNo++) % scenes.length];
      }
      if (system == titlerSystemPrompt) {
        return title;
      }
      // 终审官总评（Phase 3.5）。排在 editorSystemPrompt 之后但与之不同
      // 常量，故不受编辑分支影响。打回重写也走 editorSystemPrompt，
      // 由 editorOutputs 负责。
      if (system == chiefEditorSystemPrompt) {
        final List<String> outs = chiefOutputs ?? const <String>[];
        if (outs.isEmpty) {
          return '';
        }
        return outs[(chiefNo++) % outs.length];
      }
      if (system == editorSystemPrompt) {
        final List<String> outs = editorOutputs ?? const <String>[''];
        return outs[(editorNo++) % outs.length];
      }
      if (system == verifierSystemPrompt) {
        if (user.contains('"issues"')) {
          return verifierIssues;
        }
        if (user.contains('opening')) {
          return quality;
        }
        if (user.contains('状态管理员')) {
          return state;
        }
        if (user.contains('伏笔管理员')) {
          return foreshadow;
        }
      }
      return '';
    };
  }

  Future<AiPipelineTask> runTask(
    AiPipelineTask t,
    LlmRouter router, {
    bool Function()? isCancelled,
  }) async {
    int progress = 0;
    await AiPipelineService(storage, router: router).run(
      t,
      isCancelled: isCancelled ?? () => false,
      onProgress: () => progress++,
    );
    return t;
  }

  String joined(AiPipelineTask t) => t.log.join('\n');

  // ---------------- 编排用例专用素材/辅助 ----------------

  /// 场景正文开头（衔接去重用例：上一段结尾复述本句即被裁剪）。
  const String sceneHead = '林舟握紧拳头，迎着血煞盟的刀光侧身，';

  /// 章末补写钩子（含「就在这时/黑影」信号词，且不出现在正文里）。
  const String freshHook = '就在这时，院墙外忽然立着一道黑影，正看着他。';

  /// 平淡收尾场景（结尾无钩子信号词 → 触发章末钩子补写）。
  String blandScene(String tag) => '${body(tag)}$blandTail';

  /// 过短场景（72 字：>50 且 < 场景阈值 120 → 触发写手续写补字）。
  final String shortScene = '${'林舟握紧拳头，迎着血煞盟的刀光冲了上去，短幕。' * 3}$blandTail';

  /// 整章扩充产出（>200 字且无钩子信号词）。
  final String expansionText = List<String>.generate(
    40,
    (int i) => '扩写补丁：林舟提刀向前，脚步压过第${i + 1}块碎石，雾里的血煞盟退了一步。',
  ).join();

  /// 多章大纲 JSON（断点续传 / 提前收官类用例）。
  String multiOutlineJson(List<int> idxs, {int target = 500}) =>
      jsonEncode(<String, dynamic>{
        'title': '测试之书',
        'world': '玄天大陆',
        'hook': '废柴觉醒',
        'chapter_outlines': idxs
            .map(
              (int i) => <String, dynamic>{
                'idx': i,
                'title': '第$i章标题',
                'target': target,
                'goal': '林舟觉醒武魂｜钩子=威胁逼近：血煞盟的人影一闪而逝',
              },
            )
            .toList(),
      });

  /// 预置大纲（不给规划官留活干，直接进逐章阶段）。
  Map<String, dynamic> outlineOf(List<int> idxs, {int target = 500}) =>
      jsonDecode(multiOutlineJson(idxs, target: target))
          as Map<String, dynamic>;

  /// 五角色全装配（润色 / 低分重写类用例需要 editor 在位）。
  const List<AiRole> allRoles = <AiRole>[
    AiRole.planner,
    AiRole.writer,
    AiRole.editor,
    AiRole.titler,
    AiRole.verifier,
  ];

  // ---------------- 用例 ----------------

  // ================================================================
  // 残缺与主角记账（2026-09-30 可观测性）
  //
  // 实测事故：① 真机第 4 章 4 个场景有 2 个因端点全链失败返回空，成书残缺
  // 却伪装成正常章节；② 同书第 30~33 章主角「陆沉」0 次出场，POV 被换人。
  // 两者此前都只留在运行日志里，落库后无从核对。
  // ================================================================
  group('AiPipelineService 残缺与主角记账', () {
    /// 一段不含主角名的长正文（≥800 字，触发主角 0 次判定）。
    String noHeroLong([int seed = 1]) {
      const List<String> actions = <String>[
        '齐的刀已经收回',
        '齐转身走过石阶',
        '齐吹灭檐下的灯',
        '齐把湿斗篷搭上椅背',
        '齐推开临河的木窗',
        '齐拾起落在脚边的铜哨',
      ];
      return List<String>.generate(
        30,
        (int i) => '${actions[i % actions.length]}，第${i + 1}次，潮声落在第$seed盏灯下。',
      ).join();
    }

    test('主角 0 次出场（长章）→ 记入本章问题并 WARN', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 2000),
          sceneTexts: <String>[noHeroLong(1), noHeroLong(2)],
          // 显式给一个合法钩子：否则会走章纲钩子本地兜底，而兜底句本身会带上
          // 主角名（「XX回头。…」），导致「0 次出场」永远测不出来。
          hookPatch: freshHook,
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(protagonist: '陆沉')),
        router,
      );
      expect(t.status, PipelineTaskStatus.done, reason: joined(t));
      final PipelineChapter c = t.chapters.single;
      expect(c.protagonistMentions, 0);
      expect(
        c.issues.any((String e) => e.contains('主角') && e.contains('0 次出场')),
        isTrue,
        reason: '主角 0 次出场必须记入本章问题，否则只有日志留痕',
      );
    });

    test('主角正常出场 → 计数为正且不告警', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(protagonist: '林舟')),
        router,
      );
      expect(t.status, PipelineTaskStatus.done, reason: joined(t));
      final PipelineChapter c = t.chapters.single;
      expect(c.protagonistMentions, greaterThan(0));
      expect(
        c.issues.any((String e) => e.contains('0 次出场')),
        isFalse,
        reason: '主角有出场就不该报',
      );
    });

    test('未配置主角名 → 计数 -1（未记账），不误报', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
        ),
      );
      // protagonist 传空串 = 用户没填主角名
      final AiPipelineTask t = await runTask(
        task(config(protagonist: '')),
        router,
      );
      final PipelineChapter c = t.chapters.single;
      expect(c.protagonistMentions, -1, reason: '没配主角名就没有「主角」可数，-1 表示未记账');
      expect(c.issues.any((String e) => e.contains('0 次出场')), isFalse);
    });

    test('场景全部写出来 → 不记残缺', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);
      final PipelineChapter c = t.chapters.single;
      expect(c.scenesPlanned, greaterThan(0));
      expect(c.hasLostScenes, isFalse);
      expect(c.issues.any((String e) => e.contains('未产出正文')), isFalse);
    });
  });

  group('AiPipelineService.run 编排', () {
    test('单章全流程：大纲 → 场景去重 → 标题 → 状态/伏笔台账落盘', () async {
      final AiPipelineConfig cfg = config(useStateTrack: true);
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
      );
      final AiPipelineTask t = await runTask(task(cfg), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(t.chapterCount, 1);
      expect(joined(t), contains('[规划官] 《测试之书》共 1 章'));
      expect(joined(t), contains('[规划] 2 场景：起/合'));

      final PipelineChapter ch = t.chapters.single;
      expect(ch.idx, 1);
      expect(ch.title, '觉醒之夜'); // 标题官产出覆盖章纲里的标题
      expect(ch.content.startsWith(sceneHead), isTrue);
      // 第 2 场景开头复述了第 1 场景结尾（钩子句）→ 裁掉重叠
      expect(joined(t), contains('场景衔接重叠，已裁剪'));
      expect(ch.words, greaterThan(200));

      expect(t.stateTrack, contains('觉醒一层')); // 跨章状态清单
      expect(t.foreshadowLedger, contains('血煞盟的追杀令')); // 伏笔台账
      expect(router.systems, contains(verifierSystemPrompt));

      // 断点落盘：状态 / 章节 / 字数均持久化
      final AiPipelineTask? saved = await storage.loadTask(t.id);
      expect(saved?.status, PipelineTaskStatus.done);
      expect(saved?.chapters.single.content, ch.content);
      expect(saved?.totalWords, t.totalWords);
    });

    test('启动后取消：cancelled 且未生成任何章节', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
      );
      final AiPipelineTask t = await runTask(
        task(config()),
        router,
        isCancelled: () => true,
      );

      expect(t.status, PipelineTaskStatus.cancelled);
      expect(t.chapters, isEmpty);
      expect(joined(t), contains('[流水线] 已取消'));
      expect(router.systems, isNot(contains(writerSystemPrompt)));
      expect(
        (await storage.loadTask(t.id))?.status,
        PipelineTaskStatus.cancelled,
      );
    });

    test('路由取消异常会被流水线收敛为 cancelled', () async {
      final AiPipelineTask t = await runTask(
        task(config()),
        _CancellingRouter(),
      );
      expect(t.status, PipelineTaskStatus.cancelled);
      expect(joined(t), contains('[流水线] 已取消'));
    });

    test('大纲规划失败：failed 并记录原始产出', () async {
      final _FakeRouter router = _FakeRouter(baseRespond(outline: '这不是 JSON'));
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.failed);
      expect(t.error, contains('大纲规划失败'));
      expect(t.chapters, isEmpty);
      expect((await storage.loadTask(t.id))?.error, contains('大纲规划失败'));
    });

    test('场景规划连续失败：默认「起承转合」骨架兜底', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 1000),
          scenePlan: '规划官今天不在状态',
          sceneTexts: <String>[
            scene1,
            scene2,
            '${body('第三幕')}$hookTail',
            '${body('第四幕')}他抬头，竟然看见月亮变成了血色。',
          ],
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('使用默认「起承转合」骨架'));
      expect(joined(t), contains('[规划] 4 场景：起/承/转/合'));
      expect(t.totalWords, greaterThan(400));
    });

    test('写手全端点空响应：任务失败且不落空章', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson(), sceneTexts: const <String>['', '']),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.failed);
      expect(t.chapters, isEmpty);
      expect(t.error, contains('正文不足'));
      expect(joined(t), contains('[失败] 第 1 章正文不足'));
      expect((await storage.loadTask(t.id))?.status, PipelineTaskStatus.failed);
    });

    test('场景字数不足：写手续写补字拼进本章', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 400),
          sceneTexts: <String>[shortScene, scene2],
          sceneAdd: '续写补丁：血煞盟的刀锋已抵在他喉前。',
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[场景 1/2] 起：觉醒异象'));
      expect(t.chapters.single.content, contains('续写补丁'));
    });

    test('整章字数不足半数：向目标字数扩充', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 2000),
          expansion: expansionText,
          hookPatch: freshHook,
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('整章续写'));
      expect(t.chapters.single.content, contains('扩写补丁'));
      // 扩充后仍无钩子 → 钩子补写接手，补在最后
      expect(t.chapters.single.content, endsWith(freshHook));
      expect(t.chapters.single.words, greaterThan(500));
    });

    test('章末缺钩：LLM 补写钩子被采纳', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: freshHook,
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[钩子] 章末缺钩，自动补写钩子...'));
      expect(joined(t), contains('[钩子] 已补写钩子'));
      expect(joined(t), isNot(contains('本地兜底')));
      expect(t.chapters.single.content, endsWith(freshHook));
    });

    test('章末钩子补写被拒（指令残留）→ 章纲钩子本地兜底', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: '我拿到的指令是补写钩子，不是扩写正文。',
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(joined(t), contains('LLM 补写被拒'));
      expect(joined(t), contains('本地兜底'));
      final String content = t.chapters.single.content;
      expect(content, contains('血煞盟的人影一闪而逝')); // 章纲钩子原文
      expect(content, endsWith('他还没看清那是什么。')); // 兜底补的钩子信号
      expect(content, isNot(contains('我拿到的指令')));
    });

    // ================================================================
    // 大纲标注漏进成书（2026-09-30 真机致命 bug 回归）
    //
    // 事故：规划官的钩子**系统性**写成 `类型（说明）`（真机 5 章 5 中），
    // 旧 _localHookFallback 只按冒号切后半段，遇到括号时整段原样返回，于是
    // 「威胁逼近（周管事察觉异象，封铺捉贼）」被拼进成书第 1 章末尾——
    // 读者一眼判定机器产物，直接判废。下面三条锁死该行为。
    // ================================================================
    test('括号式章纲钩子：大纲标注绝不漏进成书（真机致命 bug 回归）', () async {
      // 与真机逐字一致：verify_effect.jsonl 第 1 章的钩子原文
      const String parenHook = '威胁逼近（周管事察觉异象，封铺捉贼，宿峥必须在搜身之前藏住古钱）';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(hook: parenHook),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: '我拿到的指令是补写钩子，不是扩写正文。', // 触发本地兜底
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      final String content = t.chapters.single.content;

      // 核心断言：类型词与外层括号都不许出现在正文里
      expect(content, isNot(contains('威胁逼近')));
      expect(content, isNot(contains('（周管事察觉异象')));
      expect(content, isNot(contains('）')));
      // 括号内的叙事素材应当被保留（钩子信号不能一并丢掉）
      expect(content, contains('周管事察觉异象'));
    });

    test('括号式钩子剥壳后仍是无主语的说明句时，不重复补主语', () async {
      // 「宿峥必须在搜身之前藏住古钱」已含主角名：
      // 若再补主语会读成「宿峥回头。宿峥必须……」，必须避免这种病句。
      const String parenHook = '威胁逼近（宿峥必须在搜身之前藏住古钱）';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(hook: parenHook),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: '我拿到的指令是补写钩子。',
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);
      final String content = t.chapters.single.content;
      expect(content, isNot(contains('宿峥回头。宿峥')));
      expect(content, isNot(contains('威胁逼近')));
    });

    test('钩子素材仍带大纲分隔符时放弃兜底，宁可无钩也不拼标注', () async {
      // 剥壳后仍残留 `＝`/`｜` → 不是可用叙事素材，必须放弃兜底。
      const String dirtyHook = '威胁逼近（宿峥＝必须在搜身之前藏住古钱）';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(hook: dirtyHook),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: '我拿到的指令是补写钩子。',
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);
      final String content = t.chapters.single.content;
      expect(content, isNot(contains('宿峥＝')));
      expect(content, isNot(contains('威胁逼近')));
    });

    test('右括号后带句号 + 内层引号含冒号（真机第 3 章原样）', () async {
      // 真机 verify_effect.jsonl 第 3 章钩子逐字原文。这一形态同时踩三个坑：
      //   ① 右括号后有句号 → 以 `$` 锚定的括号正则会整条失配；
      //   ② 失配后退回冒号切法 → 切在内层引号的冒号上（不是类型词后的冒号）；
      //   ③ 于是吐出「……'你会死得很难看'，……）。」，尾部 `）` 漏进正文。
      const String tricky = "选择困境（执事临走冷笑：'拔擢试上，你会死得很难看'，而血誓倒计时只剩九十天）。";
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(hook: tricky),
          sceneTexts: <String>[blandScene('第一幕'), blandScene('第二幕')],
          hookPatch: '我拿到的指令是补写钩子。',
        ),
      );
      final AiPipelineTask t = await runTask(task(config()), router);
      final String content = t.chapters.single.content;
      // 括号必须被正确剥掉，尾部不得残留右括号
      expect(content, isNot(contains('）')));
      expect(content, isNot(contains('（执事临走冷笑')));
      expect(content, isNot(contains('选择困境')));
      // 内层叙事素材保留
      expect(content, contains('九十天'));
    });

    test('场景超长拒收重试，不合格正文不落库', () async {
      int writerCalls = 0;
      final List<String> prompts = <String>[];
      final _FakeRouter router = _FakeRouter((String system, String user) {
        prompts.add(user);
        if (system == plannerSystemPrompt) {
          return user.contains('chapter_outlines')
              ? outlineJson()
              : scenePlanJson;
        }
        if (system == writerSystemPrompt) {
          writerCalls++;
          if (writerCalls == 1) {
            return '字' * 900;
          }
          return '林舟握紧拳头，迎着刀光向前，第$writerCalls 次退开。' * 5 + hookTail;
        }
        if (system == titlerSystemPrompt) {
          return '觉醒之夜';
        }
        return '';
      });
      final AiPipelineTask t = await runTask(task(config()), router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[场景拒收 1/3] 场景超长'));
      expect(prompts.any((String p) => p.contains('上一稿已被拒收')), isTrue);
      expect(t.chapters.single.content, isNot(contains('字字字')));
    });

    test('编辑润色：产出达标（≥85% 字数）即采纳', () async {
      final String polished = '${longBody('润色幕')}$hookTail';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 450),
          editorOutputs: <String>[polished],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(useEditor: true, activeRoles: allRoles)),
        router,
      );

      expect(t.status, PipelineTaskStatus.done, reason: joined(t));
      expect(joined(t), contains('[编辑] 润色完成'));
      expect(t.chapters.single.content, polished);
      expect(t.chapters.single.rawWords, greaterThan(200)); // 润色前字数留档
    });

    test('编辑润色：复制粘贴级重复稿拒绝采纳', () async {
      final String polished = '${longBody('润色幕')}$hookTail';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          editorOutputs: <String>['$polished\n\n$polished'],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(useEditor: true, activeRoles: allRoles)),
        router,
      );

      expect(joined(t), contains('新增长段重复'));
      expect(t.chapters.single.content, isNot(contains('润色幕')));
    });

    test('编辑润色：过度压缩（<85%）拒绝采纳并保留原文', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          editorOutputs: <String>['林舟握紧拳头，冲了上去。'],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(useEditor: true, activeRoles: allRoles)),
        router,
      );

      expect(joined(t), contains('过度压缩（<85%），拒绝采纳保留原文'));
      final PipelineChapter ch = t.chapters.single;
      expect(ch.content, contains('第一幕')); // 原文保留
      expect(ch.content, isNot(contains('林舟握紧拳头，冲了上去。')));
      expect(ch.words, greaterThan(200));
    });

    test('编辑无产出：保留原文并记录', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 450),
          editorOutputs: <String>[''],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(
          config(useEditor: true, activeRoles: allRoles),
          id: 'task-editor-empty',
        ),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[编辑] 润色失败，保留原文'));
      expect(t.chapters.single.content, contains('第一幕'));
    });

    test('低分自动重写：评分 40 < 55 触发编辑定向重写并替换正文', () async {
      const String lowScore =
          '{"scores":{"opening":30,"thrill":40,"hook":20,'
          '"motivation":50,"rhythm":60},"overall":40,"comment":"开篇迟缓"}';
      final String rewritten = '${longBody('重写幕')}$hookTail';
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(target: 450),
          quality: lowScore,
          editorOutputs: <String>[rewritten],
        ),
      );
      final AiPipelineTask t = await runTask(
        task(
          config(
            useQualityReview: true,
            autoRewriteLowScore: true,
            rewriteThreshold: 55,
            activeRoles: allRoles,
          ),
        ),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[评分] 第 1 章 综合 40 分'));
      expect(joined(t), contains('触发自动重写'));
      expect(t.chapters.single.content, contains('重写幕'));
      expect(
        t.chapters.single.issues.any((String e) => e.contains('已自动重写')),
        isTrue,
      );
      // 低分告警被「已重写」记录替换，不留重复告警
      expect(
        t.chapters.single.issues.any((String e) => e.contains('语义质量评分')),
        isFalse,
      );
    });

    test('低分自动重写产出过短：拒绝替换并保留原文', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          editorOutputs: const <String>['过短'],
          quality:
              '{"scores":{"opening":40,"thrill":40,"hook":40,'
              '"motivation":40,"rhythm":40},"overall":40,"comment":"需重写"}',
        ),
      );
      final AiPipelineTask t = await runTask(
        task(
          config(
            useEditor: true,
            useQualityReview: true,
            autoRewriteLowScore: true,
            activeRoles: allRoles,
          ),
        ),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      expect(t.chapters.single.content, contains(sceneHead));
      expect(joined(t), contains('低于最低'));
      expect(t.chapters.single.content, isNot(contains('过短')));
    });

    test('评分解析失败：跳过评分不阻断成书', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson(), quality: '模型今天不吐 JSON'),
      );
      final AiPipelineTask t = await runTask(
        task(config(useQualityReview: true, autoRewriteLowScore: true)),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('评分解析失败，跳过（不影响生成）'));
      expect(t.chapters.single.content, contains('第一幕'));
    });

    test('质量评审证据注入：verifier 评分 prompt 携带本地质检证据', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          quality:
              '{"scores":{"opening":80,"thrill":70,"hook":85,'
              '"motivation":75,"rhythm":80},"overall":78,"comment":"稳健"}',
        ),
      );
      final AiPipelineTask t = await runTask(
        task(config(useQualityReview: true)),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      // 与 Python 端 qa_ev 同口径：钩子命中 + 爽点/异动密度注入评分 prompt，
      // 治「评审 100 分但钩子无」的评分分裂（证据矛盾时 prompt 明令不得矛盾）。
      final String qrPrompt = router.users.firstWhere(
        (String u) => u.contains('请以网文编辑的眼光'),
        orElse: () => '',
      );
      expect(qrPrompt, isNotEmpty);
      expect(qrPrompt, contains('本地质检证据'));
      expect(qrPrompt, contains('章末钩子检测：命中'));
      expect(qrPrompt, contains('直白爽点'));
      expect(qrPrompt, contains('变强异动'));
    });

    test('断点续传：跳过已完成章节，并裁掉跨章衔接重叠', () async {
      final AiPipelineTask t0 = task(config())
        ..outline = outlineOf(<int>[1, 2], target: 450)
        ..chapters.add(
          const PipelineChapter(
            idx: 1,
            title: '旧章',
            content: '旧正文。$sceneHead',
            rawWords: 24,
            words: 24,
          ),
        );
      t0.totalWords = 24;
      final _FakeRouter router = _FakeRouter(baseRespond());
      final AiPipelineTask t = await runTask(t0, router);

      expect(t.status, PipelineTaskStatus.done, reason: joined(t));
      expect(joined(t), contains('[续传] 《测试之书》已有 1 章'));
      expect(joined(t), isNot(contains('===== 第 1 章'))); // 已完成章节不再重跑
      expect(joined(t), contains('===== 第 2 章'));
      expect(joined(t), contains('章节衔接重叠，已裁剪'));
      // 大纲是预置的：全书规划官一次都不该被叫
      expect(
        router.users.any((String u) => u.contains('chapter_outlines')),
        isFalse,
      );
      expect(t.chapterCount, 2);
      expect(
        t.chapters.firstWhere((PipelineChapter c) => c.idx == 2).title,
        '觉醒之夜',
      );
      expect(t.totalWords, greaterThan(200));
    });

    test('目标字数达标：提前收官，不再生成后续章', () async {
      final AiPipelineTask t0 = task(config(totalWords: 100))
        ..outline = outlineOf(<int>[1, 2]);
      final AiPipelineTask t = await runTask(t0, _FakeRouter(baseRespond()));

      expect(t.status, PipelineTaskStatus.done);
      expect(t.chapterCount, 1);
      expect(t.totalWords, greaterThanOrEqualTo(100));
      expect(joined(t), contains('[流水线] 完成：1 章'));
      expect(joined(t), isNot(contains('===== 第 2 章')));
    });

    test('最大章数上限：超限章节直接跳过', () async {
      final AiPipelineTask t0 = task(config(maxChapters: 1))
        ..outline = outlineOf(<int>[1, 2]);
      final AiPipelineTask t = await runTask(t0, _FakeRouter(baseRespond()));

      expect(t.status, PipelineTaskStatus.done);
      expect(t.chapterCount, 1);
      expect(joined(t), isNot(contains('===== 第 2 章')));
      expect(joined(t), contains('[流水线] 完成：1 章'));
    });

    test('伏笔埋设超时才告警（脏章号不刷屏）', () async {
      // planted=1：到第 5 章已 4 章，未到 5 章阈值 → 不告警。
      // 旧实现把缺失的 planted 当 curIdx（=0），于是每个缺章号的条目恒
      // 「已5章」必告警——告警一旦刷屏就等于没有告警。
      final _FakeRouter quiet = _FakeRouter(
        baseRespond(
          foreshadow:
              '{"foreshadows":[{"desc":"追杀令","status":"open","planted":1}]}',
        ),
      );
      final AiPipelineTask notYet0 = task(config(useVerifier: false))
        ..outline = outlineOf(<int>[5]);
      final AiPipelineTask notYet = await runTask(notYet0, quiet);
      expect(joined(notYet), isNot(contains('伏笔超时未收')));

      // planted=0（章号缺失，脏数据）：一律不告警。
      final _FakeRouter dirty = _FakeRouter(
        baseRespond(
          foreshadow:
              '{"foreshadows":[{"desc":"旧约","status":"open","planted":0}]}',
        ),
      );
      final AiPipelineTask bad0 = task(config(useVerifier: false))
        ..outline = outlineOf(<int>[5]);
      final AiPipelineTask bad = await runTask(bad0, dirty);
      expect(joined(bad), isNot(contains('伏笔超时未收')));
    });

    test('每 5 章审校官介入：一致性问题入库 + 伏笔台账更新', () async {
      final AiPipelineTask t0 = task(config(useVerifier: true))
        ..outline = outlineOf(<int>[5])
        ..chapters.add(
          const PipelineChapter(
            idx: 4,
            title: '旧章',
            content: '旧正文。',
            rawWords: 3,
            words: 3,
          ),
        );
      t0.totalWords = 3;
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          verifierIssues:
              '{"issues":[{"chapter":5,"type":"设定矛盾","desc":"境界忽高忽低"}]}',
          foreshadow:
              '{"foreshadows":[{"desc":"血煞盟的追杀令","status":"open","planted":1}]}',
        ),
      );
      final AiPipelineTask t = await runTask(t0, router);

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('[审校] ⚠ 第5章 设定矛盾: 境界忽高忽低'));
      // planted=1 → 到第 5 章已 4 章，未到 staleAfter=5 阈值，故不告警。
      // （旧实现把 planted 缺失当 curIdx、即 planted=0 → 恒「已5章」必告警，
      //   等于让每个缺章号的条目都刷屏；新实现按 ForeshadowEntry.isStale
      //   的脏数据守卫处理，planted<=0 一律不告警。）
      expect(joined(t), isNot(contains('伏笔超时未收')));
      // 台账内容查结构化字段（[伏笔] 日志只打印 open/closed 计数）。
      expect(
        t.ledger.items.map((ForeshadowEntry e) => e.desc),
        contains('血煞盟的追杀令'),
      );
      expect(t.ledger.open.length, 1);
      expect(
        t.chapters.last.issues.any((String e) => e.contains('第5章 设定矛盾')),
        isTrue,
      );
    });

    test('未配置角色静默跳过：标题回退章纲标题', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
      );
      final AiPipelineTask t = await runTask(
        task(
          config(
            activeRoles: <AiRole>[
              AiRole.planner,
              AiRole.writer,
              AiRole.verifier,
            ],
          ),
        ),
        router,
      );

      expect(t.status, PipelineTaskStatus.done);
      expect(joined(t), contains('标题官 未配置模型，跳过'));
      expect(router.systems, isNot(contains(titlerSystemPrompt)));
      expect(t.chapters.single.title, '觉醒'); // 章纲标题兜底
    });
  });

  // ==========================================================================
  // 2026-10-03 新增：Phase 3.5 终审官「通读级总评 + 打回重写权」
  //
  // 为什么补这块：此前 useChiefReview 在整个文件里零引用——终审阶段从未
  // 被测过。而它是本项目声称的「三级质量权力」里最重的一环（README 与
  // docs/交付文档.md 称终审官有打回权），一旦回归将静默失效：分数再低也
  // 不会有人改稿，且日志里看不出发生过什么。
  //
  // 覆盖重点（按风险排序）：
  //   1. ok=false（终审没跑出结论）时**绝不打回**——对不存在的低分改稿是纯破坏；
  //   2. 分数 ≥ 打回线不打回；
  //   3. 低于打回线且点名到章 → 打回 + 采纳 + 二审；
  //   4. 重写产出过不了采纳闸 → 保留原文但**照记轨迹**（「打回过但没改成」
  //      比「没打回」更需要被看见）；
  //   5. topIssues 为空时即使低分也不打回（无从点名）。
  // ==========================================================================
  group('Phase 3.5 终审打回重写权', () {
    /// 构造一份终审 JSON。[overall] 为 null 时表示「解析失败/无结论」。
    String chiefJson({
      int overall = 60,
      int chapter = 1,
      String issue = '节奏塌陷：第 3 章无推进',
      String evidence = '第 3 章 💥0.0/千字',
    }) => jsonEncode(<String, dynamic>{
      'overall': overall,
      'dimensions': <String, dynamic>{
        '开篇钩子': 70,
        '节奏曲线': 40,
        '人物弧光': 60,
        '爽点与期待感': 55,
        '伏笔回收': 60,
        '结局力度': 60,
      },
      'verdict': '需打磨',
      'top_issues': <Map<String, dynamic>>[
        <String, dynamic>{
          'chapter': chapter,
          'issue': issue,
          'evidence': evidence,
        },
      ],
      'fix_priority': <String>['补一处打脸', '加快节奏'],
    });

    /// 终审配置：chiefSamples 固定为 1，避免多采样合并干扰本组断言。
    ///
    /// 注意两个字段分属不同类：`useChiefReview` 在 AiPipelineConfig（决定
    /// 「跑不跑」），`chiefSamples` 在 AiPipelineTask（决定「跑几次」）。
    /// 模型把它们拆开了，初版误把两者都传给 config 而编译失败。
    /// ⚠ editor 角色**必须**在 activeRoles 里：终审官（Phase 3.5）是经
    /// `_runChiefPass` → `_call(task, AiRole.editor, chiefEditorSystemPrompt, …)`
    /// 调用的。若 editor 未配置，`_chainConfigured` 为 false，_runChiefPass
    /// **第一行就返回 overall:-1**（无结论）——所有终审断言都会拿到 -1，
    /// 而日志上看不出原因（因为它不是「解析失败」，是「压根没调用」）。
    AiPipelineTask chiefTask({bool useChiefReview = true}) => task(
      config(
        activeRoles: <AiRole>[
          AiRole.planner,
          AiRole.writer,
          AiRole.titler,
          AiRole.editor,
        ],
        useChiefReview: useChiefReview,
      ),
      chiefSamples: 1,
      chiefRewriteThreshold: 70,
    );

    test('终审开启时会跑通读级总评并落进 chiefReviews', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          chiefOutputs: <String>[chiefJson(overall: 82)],
        ),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(
        router.systems,
        contains(chiefEditorSystemPrompt),
        reason: 'useChiefReview=true 必须真的调用终审官',
      );
      expect(t.chiefReviews, isNotEmpty);
      expect(t.chiefReviews.first.overall, 82);
      expect(t.chiefReviews.first.round, 1);
    });

    test('终审关闭时完全不调用终审官', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
      );
      final AiPipelineTask t = await runTask(
        chiefTask(useChiefReview: false),
        router,
      );

      expect(router.systems, isNot(contains(chiefEditorSystemPrompt)));
      expect(t.chiefReviews, isEmpty);
    });

    test('ok=false（终审无结论）时绝不打回', () async {
      // 本组最重要的安全约束：终审返回非 JSON → 解析失败 → overall=-1 →
      // ok=false。此时若误打回，等于对着「一个从未存在的低分」去改稿——
      // 纯破坏且无从追溯。
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson(), chiefOutputs: <String>['']),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(t.chiefRewrites, isEmpty, reason: '终审没跑出结论时不得打回——否则是在对着不存在的分数改稿');
      expect(joined(t), isNot(contains('[打回]')));
      expect(t.chapters.single.content, isNotEmpty, reason: '正文必须原样保留');
    });

    test('分数 ≥ 打回线时不打回', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          chiefOutputs: <String>[chiefJson(overall: 85)],
        ),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(t.chiefReviews.first.overall, 85);
      expect(t.chiefRewrites, isEmpty);
      expect(joined(t), isNot(contains('[打回]')));
    });

    test('topIssues 为空时即使低分也不打回（无从点名）', () async {
      final String noIssues = jsonEncode(<String, dynamic>{
        'overall': 40,
        'dimensions': <String, dynamic>{'节奏曲线': 20},
        'verdict': '不建议',
        'top_issues': <dynamic>[],
        'fix_priority': <String>[],
      });
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson(), chiefOutputs: <String>[noIssues]),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(t.chiefReviews.first.overall, 40);
      expect(t.chiefRewrites, isEmpty, reason: '没有点名章就不能打回——不知道该改哪一章');
    });

    test('低于打回线且点名到章：打回 + 重写采纳 + 二审', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          // 第一轮终审低分点名第 1 章 → 触发打回；重写走 editorSystemPrompt；
          // 第二轮终审给高分。
          chiefOutputs: <String>[
            chiefJson(overall: 55),
            chiefJson(overall: 80),
          ],
          // ⚠ 重写产出的真实契约是**双向闸**（service 采纳条件 1407 行）：
          //   上限：patchReject(maxWords = oldWords * 2)——超长判「超长」拒收；
          //   下限：newWords >= oldWords * editorMinRatio(0.85)——过短判
          //         「压缩过度」拒收（与「编辑砍半守卫」同一口径）；
          //   卫生：patch 前 20+ 字不得与正文尾部 400 字重复、无指令残留/题材漂移。
          // 本夹具第 1 章约 295 汉字 → 产出须落在约 [251, 590] 区间，且开头
          // 不能复用 body 前缀（「林舟握紧拳头…」21 字会撞尾部重复检查）。
          // 初版给了 6 倍 body(...) 超上限；二版给了 28 字短补丁过不了下限
          // ——两版都只记住了闸的一半。此处用「全新开头句 + 2 倍 body(...)」
          // ≈275 字恰好落窗。语义也对：打回是「按终审指出的问题改写出改进后
          // 的整章级文本」，不是重写整章、更不是补丁式续写。
          editorOutputs: <String>[
            '林舟猛地侧身半步，刀锋贴着肩甲擦过去，火星溅上青石。${body('重写') * 2}',
          ],
        ),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(t.chiefRewrites, isNotEmpty, reason: '低分且点名到章必须打回');
      expect(t.chiefRewrites.first.chapterIdx, 1);
      expect(t.chiefRewrites.first.applied, isTrue, reason: '重写产出过采纳闸时应替换正文');
      expect(t.chiefRewrites.first.newWords, greaterThan(0));
      expect(
        t.chiefRewrites.length,
        lessThanOrEqualTo(2),
        reason: '打回章数受 chiefRewriteMax 限制（默认 2）',
      );
      expect(t.chiefReviews.length, 2, reason: '打回后必须二审，以二审为准');
      expect(t.chiefReviews.last.overall, 80, reason: '最终结论以二审为准');
    });

    test('打回数量受 chiefRewriteMax 限制（不会整本书重写）', () async {
      // 点名 1~5 章，但 chiefRewriteMax=2 → 最多改 2 章。
      final String manyIssues = jsonEncode(<String, dynamic>{
        'overall': 50,
        'dimensions': <String, dynamic>{'节奏曲线': 30},
        'verdict': '需打磨',
        'top_issues': <Map<String, dynamic>>[
          for (int i = 1; i <= 5; i++)
            <String, dynamic>{
              'chapter': i,
              'issue': '第 $i 章问题',
              'evidence': '指标 x',
            },
        ],
        'fix_priority': <String>['修'],
      });
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          chiefOutputs: <String>[manyIssues, chiefJson(overall: 80)],
          editorOutputs: <String>['林舟脚步一顿，陡然回头，拔刀挡住了那柄偷袭的长剑。'],
        ),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(
        t.chiefRewrites.length,
        lessThanOrEqualTo(2),
        reason: 'chiefRewriteMax 默认 2，打回数必须受限',
      );
    });

    test('重写产出过不了采纳闸时保留原文但照记轨迹', () async {
      // 空产出 → 采纳守卫拒绝 → applied=false，但**必须留下记录**：
      // 「打回过但没改成」比「没打回」更需要被看见（源码注释原话）。
      final _FakeRouter router = _FakeRouter(
        baseRespond(
          outline: outlineJson(),
          chiefOutputs: <String>[
            chiefJson(overall: 50),
            chiefJson(overall: 80),
          ],
          editorOutputs: <String>[''],
        ),
      );
      final AiPipelineTask t = await runTask(chiefTask(), router);

      expect(t.chiefRewrites, isNotEmpty, reason: '打回过就必须留痕');
      expect(t.chiefRewrites.first.applied, isFalse);
      expect(
        t.chiefRewrites.first.newWords,
        t.chiefRewrites.first.oldWords,
        reason: '未采纳时字数不应变化（正文原样保留）',
      );
      expect(t.chapters.single.content, isNotEmpty);
      expect(joined(t), contains('保留原文'), reason: '日志必须说清「打回了但没改成」');
    });
  });

  group('token 用量账本', () {
    test('每次模型调用记一条账、按当前章归档，并随任务落盘', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
        usage: const LlmUsage(inputTokens: 100, outputTokens: 40),
      );
      final AiPipelineTask t = await runTask(
        task(config(totalWords: 100000, maxChapters: 1)),
        router,
      );

      expect(t.llmLedger.callCount, greaterThan(1));
      // 第 1 条是全书大纲规划（不属于具体章节，记 0），其余都属于第 1 章。
      expect(t.llmLedger.entries.first.chapterIdx, 0);
      expect(
        t.llmLedger.entries
            .skip(1)
            .every((LlmLedgerEntry e) => e.chapterIdx == 1),
        isTrue,
        reason: '章节内所有调用都应记在第 1 章',
      );
      expect(t.llmLedger.total.inputTokens, t.llmLedger.callCount * 100);
      expect(t.llmLedger.total.outputTokens, t.llmLedger.callCount * 40);

      final AiPipelineTask back = AiPipelineTask.fromJson(
        jsonDecode(jsonEncode(t.toJson())) as Map<String, dynamic>,
      );
      expect(back.llmLedger.callCount, t.llmLedger.callCount);
      expect(back.llmLedger.total.inputTokens, t.llmLedger.total.inputTokens);
    });

    test('端点不返回 usage 时账本记未知，不写假数字', () async {
      final _FakeRouter router = _FakeRouter(
        baseRespond(outline: outlineJson()),
      );
      final AiPipelineTask t = await runTask(
        task(config(totalWords: 100000, maxChapters: 1)),
        router,
      );

      expect(t.llmLedger.callCount, greaterThan(0));
      expect(t.llmLedger.hasKnownUsage, isFalse);
      expect(t.llmLedger.estimatedCostUsd, isNull);
      expect(t.llmLedger.total.totalTokens, 0);
    });
  });
}

/// LlmRouter 测试替身：按 (system, user) 直出内容，零网络、零延时。
class _FakeRouter implements LlmRouter {
  /// 构造替身；[respond] 为应答器，[usage] 为每次调用返回的用量。
  _FakeRouter(this.respond, {this.usage = LlmUsage.empty});

  /// 应答器：system 提示 + user 提示 → 模型产出。
  final String Function(String system, String user) respond;

  /// 每次调用返回的用量（测试账本累计口径）。
  final LlmUsage usage;

  /// 全部 system 提示（断言「某角色是否被调用」）。
  final List<String> systems = <String>[];

  /// 全部 user 提示（断言「是否重复规划」等）。
  final List<String> users = <String>[];

  @override
  Future<LlmRouteResult> call(
    List<LlmConfig> chain, {
    required String system,
    required String user,
    double? temperature,
    void Function(String logLine)? onLog,
    bool Function()? isCancelled,
  }) async {
    systems.add(system);
    users.add(user);
    onLog?.call('替身直出（链长 ${chain.length}）');
    return LlmRouteResult(
      content: respond(system, user),
      used: chain.isEmpty ? null : chain.first,
      usage: usage,
    );
  }
}

/// 取消路由替身：模拟 HTTP 层收到停止信号。
class _CancellingRouter implements LlmRouter {
  @override
  Future<LlmRouteResult> call(
    List<LlmConfig> chain, {
    required String system,
    required String user,
    double? temperature,
    void Function(String logLine)? onLog,
    bool Function()? isCancelled,
  }) async {
    throw const GenerationCancelledException();
  }
}
