import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/legacy.dart';

import 'package:novel_writer/ai_pipeline/fixed_workflow_preset.dart';
import 'package:novel_writer/ai_pipeline/models/ai_pipeline_models.dart';
import 'package:novel_writer/ai_pipeline/services/env_keys_loader.dart';
import 'package:novel_writer/engine/generation_engine.dart';
import 'package:novel_writer/engine/llm_engine.dart';
import 'package:novel_writer/engine/template_engine.dart';
import 'package:novel_writer/features/generate/generate_viewmodel.dart';
import 'package:novel_writer/features/project_list/project_list_viewmodel.dart';
import 'package:novel_writer/models/llm_config.dart';
import 'package:novel_writer/models/reader_settings.dart';
import 'package:novel_writer/services/sensitive_words.dart';
import 'package:novel_writer/core/security/secret_store.dart';
import 'package:novel_writer/storage/app_database.dart';
import 'package:novel_writer/storage/chapter_repository.dart';
import 'package:novel_writer/storage/chapter_snapshot_service.dart';
import 'package:novel_writer/storage/chapter_trash_service.dart';
import 'package:novel_writer/storage/goal_repository.dart';
import 'package:novel_writer/storage/novel_repository.dart';
import 'package:novel_writer/storage/novel_backup_service.dart';
import 'package:novel_writer/storage/manuscript_import_service.dart';
import 'package:novel_writer/storage/setting_repository.dart';
import 'package:novel_writer/storage/trash_service.dart';

/// 全局主题模式由阅读设置中的 appTheme 派生，修改后立即持久化。
final Provider<ThemeMode> themeModeProvider = Provider<ThemeMode>((ref) {
  return switch (ref.watch(readerSettingsProvider).appTheme) {
    AppThemeMode.system => ThemeMode.system,
    AppThemeMode.light => ThemeMode.light,
    AppThemeMode.dark => ThemeMode.dark,
  };
});

/// 本地存储数据库句柄。
///
/// 必须由 [main] 在 `runApp` 前通过 `overrideWithValue` 注入已初始化的实例；
/// 默认实现抛 [UnimplementedError]，防止误用未初始化实例。
final Provider<AppDatabase> appDatabaseProvider = Provider<AppDatabase>((ref) {
  throw UnimplementedError(
    'appDatabaseProvider 必须在 runApp 前通过 overrideWithValue 注入 AppDatabase 实例',
  );
});

/// 敏感词检测服务（内置词库 + 用户词持久化到应用目录）。
final Provider<SensitiveWordsService> sensitiveWordsProvider =
    Provider<SensitiveWordsService>((ref) {
      final String dir = ref.watch(appDatabaseProvider).directory.path;
      return SensitiveWordsService(
        customPath: '$dir${Platform.pathSeparator}sensitive_words.json',
        statsPath: '$dir${Platform.pathSeparator}sensitive_stats.json',
      );
    });

/// 项目（Novel）仓库：负责单 json 文件的读写与索引维护。
final Provider<NovelRepository> novelRepositoryProvider =
    Provider<NovelRepository>((ref) {
      return NovelRepository(ref.watch(appDatabaseProvider));
    });

/// 章节仓库：在单 json 内对 chapters 做增删改与排序、自动保存。
final Provider<ChapterRepository> chapterRepositoryProvider =
    Provider<ChapterRepository>((ref) {
      return ChapterRepository(
        ref.watch(appDatabaseProvider),
        snapshots: ref.watch(chapterSnapshotServiceProvider),
      );
    });

/// 原稿导入服务：TXT / Markdown → 新作品。
final Provider<ManuscriptImportService> manuscriptImportServiceProvider =
    Provider<ManuscriptImportService>((ref) {
      return ManuscriptImportService(ref.watch(novelRepositoryProvider));
    });

/// 作品回收站：删除可恢复（30 天 / 最多 50 份）。
final Provider<TrashStore> trashStoreProvider = Provider<TrashStore>((ref) {
  return TrashService(ref.watch(appDatabaseProvider));
});

/// 章节回收站：删除单章可恢复（30 天 / 每本最多 50 章）。
final Provider<ChapterTrashStore> chapterTrashStoreProvider =
    Provider<ChapterTrashStore>((ref) {
      return ChapterTrashService(ref.watch(appDatabaseProvider));
    });

/// 设定仓库：角色 / 世界观的 CRUD（同样落盘到单 json）。
final Provider<SettingRepository> settingRepositoryProvider =
    Provider<SettingRepository>((ref) {
      return SettingRepository(ref.watch(appDatabaseProvider));
    });

/// 写作目标仓库（应用目录 goal.json）。
final Provider<GoalRepository> goalRepositoryProvider =
    Provider<GoalRepository>((ref) {
      return GoalRepository(ref.watch(appDatabaseProvider).directory.path);
    });

/// 生成引擎（可插拔）。默认使用 [TemplateEngine]（纯离线模板），
/// 用户可在设置页切换为 [LlmEngine]（云端 API / 本地 Ollama）。
///
/// 修复：使用 select 仅监听 useLlm 和 config 的实质变化，避免 settings
/// 对象每次更新都重建引擎（导致进行中的生成任务丢失）。
final Provider<GenerationEngine> generationEngineProvider =
    Provider<GenerationEngine>((ref) {
      final bool useLlm = ref.watch(
        llmSettingsProvider.select((s) => s.useLlm),
      );
      if (useLlm) {
        final LlmConfig config = ref.watch(
          llmSettingsProvider.select((s) => s.config),
        );
        return LlmEngine(config: config);
      }
      return const TemplateEngine();
    });

/// 章节版本快照服务（编辑器历史版本 / AI 覆盖留底）。
final Provider<ChapterSnapshotService> chapterSnapshotServiceProvider =
    Provider<ChapterSnapshotService>((ref) {
      return ChapterSnapshotService(
        directory: ref.watch(appDatabaseProvider).directory.path,
      );
    });

/// LLM 设置状态。
class LlmSettingsState {
  /// 是否启用 AI 生成（false = 纯模板）。
  final bool useLlm;

  /// LLM 连接配置。
  final LlmConfig config;

  /// 是否自动维护设定（生成后 AI 提取角色/世界观并落库）。
  final bool autoMemory;

  /// 构造状态。
  const LlmSettingsState({
    this.useLlm = false,
    this.config = const LlmConfig(),
    this.autoMemory = true,
  });

  /// 不可变更新副本。
  LlmSettingsState copyWith({
    bool? useLlm,
    LlmConfig? config,
    bool? autoMemory,
  }) {
    return LlmSettingsState(
      useLlm: useLlm ?? this.useLlm,
      config: config ?? this.config,
      autoMemory: autoMemory ?? this.autoMemory,
    );
  }
}

/// LLM 设置控制器：持状态 + 自动落盘。
class LlmSettingsController extends StateNotifier<LlmSettingsState> {
  /// 构造控制器。
  LlmSettingsController(this._repo)
    : super(const LlmSettingsState(useLlm: false)) {
    _load();
  }

  final LlmSettingsRepository _repo;

  Future<void> _load() async {
    try {
      final LlmConfig config = await _repo.load();
      final LlmEngineFlags flags = await _repo.loadFlags();
      if (!mounted) {
        return;
      }
      state = state.copyWith(
        config: config,
        useLlm: flags.useLlm,
        autoMemory: flags.autoMemory,
      );
    } catch (_) {
      // 读取失败用默认配置，不阻塞 UI。
    }
  }

  /// 启用/禁用 AI 引擎（持久化：重启后仍沿用上次选择）。
  Future<void> setUseLlm(bool use) async {
    state = state.copyWith(useLlm: use);
    await _saveFlags();
  }

  /// 更新配置并保存。
  Future<void> updateConfig(LlmConfig config) async {
    state = state.copyWith(config: config);
    await _repo.save(config);
  }

  /// 切换自动维护设定开关（持久化）。
  Future<void> setAutoMemory(bool v) async {
    state = state.copyWith(autoMemory: v);
    await _saveFlags();
  }

  /// 把当前状态里的两个开关写入仓库。
  Future<void> _saveFlags() async {
    await _repo.saveFlags(
      LlmEngineFlags(useLlm: state.useLlm, autoMemory: state.autoMemory),
    );
  }
}

/// LLM 设置（引擎开关 + 连接配置），全局唯一。
final StateNotifierProvider<LlmSettingsController, LlmSettingsState>
llmSettingsProvider =
    StateNotifierProvider<LlmSettingsController, LlmSettingsState>((ref) {
      final AppDatabase db = ref.watch(appDatabaseProvider);
      return LlmSettingsController(
        LlmSettingsRepository(
          db.directory.path,
          secretStore: const DpapiSecretStore(),
        ),
      );
    });

/// 快捷读取：当前是否使用 AI 引擎（select 避免连锁重建）。
final Provider<bool> useLlmProvider = Provider<bool>((ref) {
  return ref.watch(llmSettingsProvider.select((s) => s.useLlm));
});

/// 首次启动自动接入本机 AI：发现 `.env.local` 密钥 → 开启 AI 引擎并装配连接配置。
///
/// **为什么需要它**：一键生成页的 `useLlm` 默认是 `false`，于是新装用户点「生成」
/// 拿到的是语料库拼句的**离线占位草稿**，却以为那是 AI 写的——真机 2026-10-18
/// 整本《远航星》就是这么来的（详情见
/// `docs/archive/quality-enhancement-log/2026-10-20-offline-draft-and-consistency-fix.md`）。
/// 本机明明放着 `NOVEL_KEY_*`，不该让用户先去设置页翻一圈才发现「原来要手动开」。
///
/// **三条触发条件（缺一不做）**：
/// 1. **从未持久化过引擎开关**（[LlmSettingsRepository.hasPersistedFlags] 为 false）——
///    用户显式开/关过一次之后，开关就归用户，这里绝不再改；
/// 2. 本机 `.env.local` 能解析出密钥；
/// 3. 按固定分工装配后**写手主位**可用（AMD `DeepSeek-V4-Flash`）——一键生成是
///    「一个模型干全部活」，写手位是其中最贴题的那个；拿不到可用端点就不写。
///
/// 全程失败静默：自动接入只是便利路径，绝不允许它把启动搞崩。
///
/// 返回是否真的写入了配置（供测试与排查断言）。
Future<bool> autoEnableLlmFromLocalKeys(
  LlmSettingsRepository repo, {
  Map<String, String> Function()? loadLocalKeys,
}) async {
  try {
    if (await repo.hasPersistedFlags()) {
      return false;
    }
    final Map<String, String> keys = (loadLocalKeys ?? EnvKeysLoader.load)();
    if (keys.isEmpty) {
      return false;
    }
    final LlmConfig writer =
        FixedWorkflowPreset.roles(keys)[AiRole.writer]?.llm ??
        const LlmConfig();
    if (!writer.isConfigured) {
      return false;
    }
    await repo.save(writer);
    await repo.saveFlags(const LlmEngineFlags(useLlm: true));
    return true;
  } catch (_) {
    // 自动接入失败静默：照常启动，用户仍可在设置页手动配置。
    return false;
  }
}

/// 阅读器设置：全局唯一，启动自动加载、变更自动落盘。
final StateNotifierProvider<ReaderSettingsController, ReaderSettings>
readerSettingsProvider =
    StateNotifierProvider<ReaderSettingsController, ReaderSettings>((ref) {
      final AppDatabase db = ref.watch(appDatabaseProvider);
      return ReaderSettingsController(
        ReaderSettingsRepository(db.directory.path),
      );
    });

/// 阅读器设置控制器：持状态 + 自动落盘。
class ReaderSettingsController extends StateNotifier<ReaderSettings> {
  /// 构造控制器。
  ReaderSettingsController(this._repo) : super(const ReaderSettings()) {
    _load();
  }

  final ReaderSettingsRepository _repo;
  bool _hasUserMutation = false;

  Future<void> _load() async {
    try {
      final ReaderSettings s = await _repo.load();
      if (!mounted || _hasUserMutation) {
        return;
      }
      state = s;
    } catch (_) {
      // 读取失败用默认，不阻塞 UI。
    }
  }

  /// 更新设置并保存。
  Future<void> update(ReaderSettings s) async {
    _hasUserMutation = true;
    state = s;
    await _repo.save(s);
  }

  /// 更新并持久化应用主题，不影响阅读器主题。
  Future<void> setAppTheme(AppThemeMode mode) async {
    _hasUserMutation = true;
    state = state.copyWith(appTheme: mode);
    await _repo.save(state);
  }
}

/// 设置并持久化应用主题。
Future<void> setAppThemeMode(WidgetRef ref, ThemeMode mode) {
  final AppThemeMode value = switch (mode) {
    ThemeMode.system => AppThemeMode.system,
    ThemeMode.light => AppThemeMode.light,
    ThemeMode.dark => AppThemeMode.dark,
  };
  return ref.read(readerSettingsProvider.notifier).setAppTheme(value);
}

/// 快速读取：当前阅读器设置（select 仅监听必要字段时由调用方自行决定）。
@Deprecated('直接 watch readerSettingsProvider 即可，无需通过此中间层')
final Provider<ReaderSettings> readerSettingsStateProvider =
    Provider<ReaderSettings>((ref) {
      return ref.watch(readerSettingsProvider);
    });

/// 项目列表视图模型。
final StateNotifierProvider<ProjectListViewModel, ProjectListState>
projectListViewModelProvider =
    StateNotifierProvider<ProjectListViewModel, ProjectListState>((ref) {
      final NovelRepository repository = ref.watch(novelRepositoryProvider);
      return ProjectListViewModel(
        repository,
        backupService: NovelBackupService(repository),
      );
    });

/// 一键生成视图模型（按 novelId 区分，便于在各自工作区持有独立状态）。
final StateNotifierProviderFamily<GenerateViewModel, GenerateState, String>
generateViewModelProvider =
    StateNotifierProvider.family<GenerateViewModel, GenerateState, String>(
      (ref, String novelId) => GenerateViewModel(
        ref.watch(generationEngineProvider),
        ref.watch(chapterRepositoryProvider),
        ref.watch(settingRepositoryProvider),
        novelId,
        () => (
          llm: ref.read(llmSettingsProvider),
          sensitive: ref.read(sensitiveWordsProvider),
        ),
      ),
    );
