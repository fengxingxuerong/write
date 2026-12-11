import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:novel_writer/core/di/providers.dart';
import 'package:novel_writer/core/theme/app_tokens.dart';
import 'package:novel_writer/core/utils/entity_highlight.dart';
import 'package:novel_writer/models/chapter.dart';
import 'package:novel_writer/models/novel.dart';
import 'package:novel_writer/models/reader_settings.dart';

/// 阅读模式 / 排版预览。
///
/// 模拟电子书阅读器排版：三主题（白/米黄/夜间）、章节导航、字号/行距调节、
/// 衬线字体。设置全局持久化（app_settings.json）。纯本地渲染，零依赖。
class ReaderPage extends ConsumerStatefulWidget {
  /// 构造阅读页。
  const ReaderPage({super.key, required this.novel});

  /// 目标项目。
  final Novel novel;

  @override
  ConsumerState<ReaderPage> createState() => _ReaderPageState();
}

class _ReaderPageState extends ConsumerState<ReaderPage> {
  int _chapterIndex = 0;

  /// 角色名高亮开关（阅读模式专用，不持久化：只是看稿时的临时辅助）。
  bool _highlight = true;

  List<Chapter> get _chapters => widget.novel.chapters;

  ReaderSettings get _settings => ref.watch(readerSettingsProvider);

  void _prev() {
    if (_chapterIndex > 0) setState(() => _chapterIndex -= 1);
  }

  void _next() {
    if (_chapterIndex < _chapters.length - 1) {
      setState(() => _chapterIndex += 1);
    }
  }

  void _update(ReaderSettings s) {
    ref.read(readerSettingsProvider.notifier).update(s);
  }

  /// 主题 → 背景 / 前景色。
  (Color, Color) _palette(ReaderTheme theme) {
    switch (theme) {
      case ReaderTheme.light:
        return (Colors.white, const Color(0xFF1A1A1A));
      case ReaderTheme.sepia:
        return (const Color(0xFFF5EFE0), const Color(0xFF4A3F2F));
      case ReaderTheme.dark:
        return (const Color(0xFF121212), const Color(0xFFCFCFCF));
    }
  }

  /// 角色名高亮底色：三套阅读主题各配一层低饱和暖色（像荧光笔，不抢正文）。
  Color _entityTint(ReaderTheme theme) {
    switch (theme) {
      case ReaderTheme.light:
        return const Color(0x33E2A93B);
      case ReaderTheme.sepia:
        return const Color(0x40D89B2C);
      case ReaderTheme.dark:
        return const Color(0x33C98F2E);
    }
  }

  @override
  Widget build(BuildContext context) {
    final Chapter? current = _chapters.isEmpty
        ? null
        : _chapters[_chapterIndex];
    final (Color bg, Color fg) = _palette(_settings.theme);
    final Color barBg = switch (_settings.theme) {
      ReaderTheme.light => const Color(0xFFF7F7F7),
      ReaderTheme.sepia => const Color(0xFFEDE4CE),
      ReaderTheme.dark => const Color(0xFF1E1E1E),
    };
    // 夜间模式 AppBar 用深色，避免白底闪屏。
    final Color appBarBg = _settings.theme == ReaderTheme.dark
        ? const Color(0xFF1E1E1E)
        : bg;

    return Scaffold(
      backgroundColor: bg,
      appBar: AppBar(
        backgroundColor: appBarBg,
        foregroundColor: fg,
        title: Text('阅读模式 — ${widget.novel.title}'),
        actions: <Widget>[
          // 主题循环：白 → 米黄 → 夜间。
          IconButton(
            tooltip: '主题（白/米黄/夜间）',
            icon: const Icon(Icons.palette_outlined),
            onPressed: () {
              final ReaderTheme next = switch (_settings.theme) {
                ReaderTheme.light => ReaderTheme.sepia,
                ReaderTheme.sepia => ReaderTheme.dark,
                ReaderTheme.dark => ReaderTheme.light,
              };
              _update(_settings.copyWith(theme: next));
            },
          ),
          IconButton(
            tooltip: '衬线字体',
            icon: Icon(
              _settings.serif
                  ? Icons.font_download
                  : Icons.font_download_outlined,
            ),
            onPressed: () =>
                _update(_settings.copyWith(serif: !_settings.serif)),
          ),
          // 角色名高亮：看稿时快速辨认谁在说话/谁被提到。
          IconButton(
            tooltip: '角色名高亮',
            icon: Icon(_highlight ? Icons.highlight : Icons.highlight_off),
            onPressed: () => setState(() => _highlight = !_highlight),
          ),
          IconButton(
            tooltip: '减小字号',
            icon: const Icon(Icons.text_decrease),
            onPressed: () {
              if (_settings.fontSize > 12) {
                _update(_settings.copyWith(fontSize: _settings.fontSize - 1));
              }
            },
          ),
          IconButton(
            tooltip: '增大字号',
            icon: const Icon(Icons.text_increase),
            onPressed: () {
              if (_settings.fontSize < 32) {
                _update(_settings.copyWith(fontSize: _settings.fontSize + 1));
              }
            },
          ),
          // 行距循环：1.6 → 1.9 → 2.2。
          IconButton(
            tooltip: '行距（1.6/1.9/2.2）',
            icon: const Icon(Icons.format_line_spacing),
            onPressed: () {
              final double next = switch (_settings.lineHeight) {
                <= 1.7 => 1.9,
                <= 2.0 => 2.2,
                _ => 1.6,
              };
              _update(_settings.copyWith(lineHeight: next));
            },
          ),
        ],
      ),
      body: current == null
          ? Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Icon(
                    Icons.menu_book_outlined,
                    size: 32,
                    color: fg.withValues(alpha: 0.35),
                  ),
                  const SizedBox(height: AppTokens.s3),
                  Text('暂无章节', style: AppFonts.text(fg.withValues(alpha: 0.6))),
                ],
              ),
            )
          : SafeArea(
              child: Column(
                children: <Widget>[
                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 24,
                        vertical: 20,
                      ),
                      // 正文限宽居中：桌面窗口能拉到 2000px+，不限宽一行会到 60+ 字，
                      // 眼睛回下一行时找不到起点——这是阅读器最要命的一处。
                      child: Center(
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(
                            maxWidth: AppTokens.maxWidthReading,
                          ),
                          child: Column(
                            key: const Key('reader-body'),
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              Text(
                                current.title,
                                style: AppFonts.text(
                                  fg,
                                  size: _settings.fontSize + 8,
                                  weight: FontWeight.bold,
                                  height: 1.5,
                                  serifFace: _settings.serif,
                                ),
                              ),
                              const SizedBox(height: AppTokens.s2),
                              // 标题下一条短横线：把「章名」与「正文」分开，
                              // 不加这条时标题读起来像正文的第一段。
                              Container(
                                width: 48,
                                height: 2,
                                decoration: BoxDecoration(
                                  color: fg.withValues(alpha: 0.22),
                                  borderRadius: BorderRadius.circular(1),
                                ),
                              ),
                              const SizedBox(height: AppTokens.s6),
                              Text.rich(
                                entityHighlightedSpan(
                                  text: current.content.isEmpty
                                      ? '（本章暂无内容）'
                                      : current.content,
                                  baseStyle: AppFonts.text(
                                    fg,
                                    size: _settings.fontSize,
                                    height: _settings.lineHeight,
                                    letterSpacing: 0.5,
                                    serifFace: _settings.serif,
                                  ),
                                  entityNames: _highlight
                                      ? widget.novel.characters.map(
                                          (c) => c.name,
                                        )
                                      : const <String>[],
                                  highlightColor: _entityTint(_settings.theme),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
                  // 底部导航：进度条 + 上一章 / 页码 / 下一章。
                  Container(
                    color: barBg,
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        // 阅读进度：比「3 / 40 章」更快看出读到哪儿了。
                        LinearProgressIndicator(
                          value: _chapters.isEmpty
                              ? 0
                              : (_chapterIndex + 1) / _chapters.length,
                          minHeight: 3,
                          backgroundColor: fg.withValues(alpha: 0.08),
                          color: fg.withValues(alpha: 0.32),
                        ),
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 6),
                          child: Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: <Widget>[
                              IconButton(
                                tooltip: '上一章',
                                icon: const Icon(Icons.chevron_left),
                                onPressed: _chapterIndex > 0 ? _prev : null,
                              ),
                              Text(
                                '${_chapterIndex + 1} / ${_chapters.length} 章',
                                style: AppFonts.text(fg),
                              ),
                              IconButton(
                                tooltip: '下一章',
                                icon: const Icon(Icons.chevron_right),
                                onPressed: _chapterIndex < _chapters.length - 1
                                    ? _next
                                    : null,
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
    );
  }
}
