import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:novel_writer/core/di/providers.dart';
import 'package:novel_writer/core/security/secret_store.dart';
import 'package:novel_writer/engine/llm_engine.dart';
import 'package:novel_writer/engine/template_engine.dart';
import 'package:novel_writer/models/llm_config.dart';
import 'package:novel_writer/models/reader_settings.dart';
import 'package:novel_writer/storage/app_database.dart';

/// DI 容器装配测试（providers.dart）。
///
/// 覆盖：默认主题、未注入数据库的防误用护栏、各仓库/服务构造、
/// 引擎随 useLlm 开关切换、阅读设置落盘-回读、两个 ViewModel 构造。
void main() {
  late Directory tempDir;

  setUp(() {
    tempDir = Directory.systemTemp.createTempSync('providers_test_');
  });

  tearDown(() {
    if (tempDir.existsSync()) {
      try {
        tempDir.deleteSync(recursive: true);
      } catch (_) {}
    }
  });

  /// 构造注入了临时目录数据库的容器（替代 main() 里的启动注入）。
  ProviderContainer makeContainer() {
    final ProviderContainer c = ProviderContainer(
      overrides: [
        appDatabaseProvider.overrideWithValue(
          AppDatabase.initForTest(tempDir.path),
        ),
      ],
    );
    addTearDown(c.dispose);
    return c;
  }

  group('全局基础 provider', () {
    test('themeModeProvider 默认跟随系统', () {
      final ProviderContainer c = makeContainer();
      expect(c.read(themeModeProvider), ThemeMode.system);
    });

    test('appDatabaseProvider 未注入时抛 UnimplementedError（防误用护栏）', () {
      final ProviderContainer c = ProviderContainer();
      addTearDown(c.dispose);
      expect(
        () => c.read(appDatabaseProvider),
        throwsA(
          predicate<Object>((e) => e.toString().contains('UnimplementedError')),
        ),
      );
    });
  });

  group('仓库与服务装配', () {
    test('注入数据库后各仓库/服务均可构造', () {
      final ProviderContainer c = makeContainer();
      expect(c.read(novelRepositoryProvider), isNotNull);
      expect(c.read(chapterRepositoryProvider), isNotNull);
      expect(c.read(settingRepositoryProvider), isNotNull);
      expect(c.read(goalRepositoryProvider), isNotNull);
      expect(c.read(chapterSnapshotServiceProvider), isNotNull);
      expect(c.read(sensitiveWordsProvider), isNotNull);
    });
  });

  /// 各 Controller 构造时都会异步 `_load()` 一次（读旧配置）；
  /// 变更前先等这一拍落定，否则随后的写入会被初始加载覆盖。
  Future<void> settleInitialLoad() =>
      Future<void>.delayed(const Duration(milliseconds: 150));

  group('引擎切换', () {
    test('默认模板引擎，useLlm 打开后切到 LlmEngine', () async {
      final ProviderContainer c = makeContainer();
      expect(c.read(generationEngineProvider), isA<TemplateEngine>());
      expect(c.read(useLlmProvider), isFalse);
      await settleInitialLoad();

      await c.read(llmSettingsProvider.notifier).setUseLlm(true);

      expect(c.read(useLlmProvider), isTrue);
      expect(c.read(generationEngineProvider), isA<LlmEngine>());

      await c.read(llmSettingsProvider.notifier).setUseLlm(false);
      expect(c.read(generationEngineProvider), isA<TemplateEngine>());
    });
  });

  group('阅读设置', () {
    test('默认值为兜底常量，update 后状态即变', () async {
      final ProviderContainer c = makeContainer();
      final ReaderSettings before = c.read(readerSettingsProvider);
      expect(before.fontSize, 18);
      await settleInitialLoad();

      await c
          .read(readerSettingsProvider.notifier)
          .update(before.copyWith(fontSize: 22));
      expect(c.read(readerSettingsProvider).fontSize, 22);
    });

    test('落盘后新容器可回读（load/save 回环）', () async {
      final ProviderContainer c1 = makeContainer();
      c1.read(readerSettingsProvider); // 触发控制器创建
      await settleInitialLoad();
      await c1
          .read(readerSettingsProvider.notifier)
          .update(c1.read(readerSettingsProvider).copyWith(fontSize: 23));

      final ProviderContainer c2 = makeContainer();
      // _load 是构造函数里的异步拉取：轮询等待读到落盘值。
      for (int i = 0; i < 40; i++) {
        if (c2.read(readerSettingsProvider).fontSize == 23) {
          return;
        }
        await Future<void>.delayed(const Duration(milliseconds: 25));
      }
      fail('新容器 1s 内未加载到落盘的阅读设置');
    });

    test('应用主题切换后新容器可回读', () async {
      final ProviderContainer c1 = makeContainer();
      c1.read(themeModeProvider);
      await settleInitialLoad();
      await c1
          .read(readerSettingsProvider.notifier)
          .setAppTheme(AppThemeMode.dark);

      final ProviderContainer c2 = makeContainer();
      for (int i = 0; i < 40; i++) {
        if (c2.read(themeModeProvider) == ThemeMode.dark) {
          return;
        }
        await Future<void>.delayed(const Duration(milliseconds: 25));
      }
      fail('新容器 1s 内未加载到落盘的应用主题');
    });
  });

  group('ViewModel 装配', () {
    test('projectListViewModelProvider / generateViewModelProvider 可构造', () {
      final ProviderContainer c = makeContainer();
      expect(c.read(projectListViewModelProvider), isNotNull);
      expect(c.read(generateViewModelProvider('n1')), isNotNull);
    });
  });

  group('autoEnableLlmFromLocalKeys（首次启动自动接入本机 AI）', () {
    /// 一份最小可用的本机密钥（AMD + 商汤三 Key），与 .env.local 同形态。
    Map<String, String> sampleKeys() => <String, String>{
      'NOVEL_KEY_AMD': 'rc-0000000000000000000000000000000000000000',
      'NOVEL_KEY_SENSE_K1': 'sk-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
      'NOVEL_KEY_SENSE_K2': 'sk-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
      'NOVEL_KEY_SENSE_K3': 'sk-cccccccccccccccccccccccccccccccc',
    };

    LlmSettingsRepository repo() =>
        LlmSettingsRepository(tempDir.path, secretStore: InMemorySecretStore());

    test('首次启动 + 发现密钥：开启 AI 引擎并把写手主位装配为单模型配置', () async {
      final LlmSettingsRepository r = repo();
      expect(await r.hasPersistedFlags(), isFalse, reason: '前置：尚无任何持久化开关');

      final bool wrote = await autoEnableLlmFromLocalKeys(
        r,
        loadLocalKeys: sampleKeys,
      );
      expect(wrote, isTrue);

      final LlmEngineFlags flags = await r.loadFlags();
      expect(flags.useLlm, isTrue, reason: '本机有 Key 时不该让用户默认吃离线草稿');

      final LlmConfig cfg = await r.load();
      expect(cfg.isConfigured, isTrue);
      expect(cfg.model, 'DeepSeek-V4-Flash');
      expect(cfg.baseUrl, contains('developer.amd.com.cn'));
    });

    test('本机没有密钥：保持离线引擎，不写入任何东西', () async {
      final LlmSettingsRepository r = repo();
      final bool wrote = await autoEnableLlmFromLocalKeys(
        r,
        loadLocalKeys: () => <String, String>{},
      );
      expect(wrote, isFalse);
      expect(await r.hasPersistedFlags(), isFalse);
      expect((await r.loadFlags()).useLlm, isFalse);
    });

    test('用户显式关过 AI 引擎：不再被自动打开（开关归用户）', () async {
      final LlmSettingsRepository r = repo();
      // 用户曾经选择过（这里选择的是「关」）。
      await r.saveFlags(const LlmEngineFlags(useLlm: false));

      final bool wrote = await autoEnableLlmFromLocalKeys(
        r,
        loadLocalKeys: sampleKeys,
      );
      expect(wrote, isFalse, reason: '已持久化开关时不得覆盖用户的显式选择');
      expect((await r.loadFlags()).useLlm, isFalse);
    });

    test('密钥解析不出可用端点（写手主位为空）：不写入', () async {
      final LlmSettingsRepository r = repo();
      final bool wrote = await autoEnableLlmFromLocalKeys(
        r,
        // 只有一段无法识别为任何已支持密钥的文本。
        loadLocalKeys: () => <String, String>{'NOVEL_KEY_UNKNOWN': 'whatever'},
      );
      expect(wrote, isFalse);
      expect(await r.hasPersistedFlags(), isFalse);
    });
  });
}
