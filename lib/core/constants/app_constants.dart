/// 全局常量与通用工具。
///
/// 集中存放路径、默认上限、防抖时间等全局配置，避免魔法数字散落各处。
class AppConstants {
  /// 应用名称。
  static const String appName = '墨匠 InkSmith';

  /// 项目数据子目录名（位于 applicationSupportDirectory 下）。
  static const String novelsDirName = 'novels';

  /// 单章生成目标字数上限（性能安全线），可配置。
  static const int defaultMaxWordsPerChapter = 20000;

  /// 编辑器自动保存防抖时间（毫秒）。主理人裁定：失焦/退出立即保存 + 防抖 3 秒。
  static const int autosaveDebounceMs = 3000;

  /// 整本小说 JSON 编解码下沉后台 isolate 的字符量阈值。
  ///
  /// 单 json 全量写是本项目存储格式的基本操作；数百章 × 2 万字时
  /// `jsonEncode` 的输入可达数 MB，纯主 isolate 编码会掉帧。
  /// 内容字符量（含章节正文/存稿）超过该阈值才走 isolate，
  /// 小项目直接同步编解码，零 isolate 往返开销。
  static const int isolateJsonThresholdChars = 100000;

  /// 一键生成默认目标字数。
  static const int defaultTargetWords = 2000;

  /// 默认题材与基调（见 genre_presets.dart）。
  static const String defaultGenre = 'xuanhuan';
  static const String defaultTone = '热血';

  /// 中文字数统计。
  ///
  /// 规则：CJK 统一字符（含扩展 A、兼容区）每字计 1；
  /// 连续的 ASCII 字母/数字串计 1（一个英文单词/数字）。
  /// 模型层 [Chapter.wordCount] / [Novel.wordCount] 复用此实现。
  ///
  /// 逐码元扫描（旧实现迭代 `text.runes`）：全书体检里这段按章被调 4~6 次，
  /// 码元级读写省掉 Runes 迭代器的构建与逐码元装箱。口径不变——代理对的两个
  /// 码元都落在三个 CJK 区间外，与「一个图素簇一个 rune」同样走 else 分支。
  static int countWords(String text) {
    if (text.isEmpty) {
      return 0;
    }
    int count = 0;
    bool inAsciiWord = false;
    for (int i = 0; i < text.length; i++) {
      final int r = text.codeUnitAt(i);
      // CJK 统一表意文字（基本区 + 扩展 A + 兼容区）：每字计 1。
      if ((r >= 0x3400 && r <= 0x4DBF) ||
          (r >= 0x4E00 && r <= 0x9FFF) ||
          (r >= 0xF900 && r <= 0xFAFF)) {
        count++;
        inAsciiWord = false;
      }
      // ASCII 字母或数字：连续成一个词，计 1。
      else if ((r >= 0x41 && r <= 0x5A) ||
          (r >= 0x61 && r <= 0x7A) ||
          (r >= 0x30 && r <= 0x39)) {
        if (!inAsciiWord) {
          count++;
          inAsciiWord = true;
        }
      } else {
        inAsciiWord = false;
      }
    }
    return count;
  }

  /// 将任意字符串转换为安全的文件名片段（去除路径分隔符、控制字符等）。
  ///
  /// 超长标题截断到 80 个码点：导出文件名还要拼时间戳与扩展名，
  /// 不截断会超过常见文件系统 255 字节的单文件名上限导致导出失败。
  /// 全是点（如「..」）或以点结尾的名字在 Windows 上非法/有路径语义，一并处理。
  static String safeFileName(String input) {
    final String trimmed = input
        .trim()
        .replaceAll(RegExp(r'\s+'), '_')
        .replaceAll(RegExp(r'[\x00-\x1F\x7F]'), '');
    String cleaned = trimmed.replaceAll(RegExp(r'[\\/:*?"<>|]'), '_');
    cleaned = cleaned.replaceAll(RegExp(r'\.+$'), '');
    if (cleaned.runes.length > 80) {
      cleaned = String.fromCharCodes(cleaned.runes.take(80));
      cleaned = cleaned.replaceAll(RegExp(r'\.+$'), '');
    }
    return cleaned.isEmpty ? '未命名作品' : cleaned;
  }

  /// 生成本地时间戳（yyyyMMdd_HHmmss），不依赖 intl 以避免多余依赖。
  static String timestamp([DateTime? time]) {
    final DateTime t = time ?? DateTime.now();
    String p(int v) => v.toString().padLeft(2, '0');
    return '${t.year}${p(t.month)}${p(t.day)}_${p(t.hour)}${p(t.minute)}${p(t.second)}';
  }
}
