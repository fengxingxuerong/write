import 'package:flutter_test/flutter_test.dart';
import 'package:novel_writer/core/constants/app_constants.dart';

/// AppConstants 单元测试
///
/// 覆盖：countWords（CJK 每字计 1、连续 ASCII 词计 1、标点不计）、
/// safeFileName、timestamp 格式、关键常量。
void main() {
  group('AppConstants.countWords', () {
    test('空串为 0', () {
      expect(AppConstants.countWords(''), equals(0));
    });
    test('CJK 每字计 1', () {
      expect(AppConstants.countWords('中文测试'), equals(4));
    });
    test('连续 ASCII 字母/数字串计 1', () {
      expect(AppConstants.countWords('hello'), equals(1));
      expect(AppConstants.countWords('12345'), equals(1));
    });
    test('标点与空白不计', () {
      expect(AppConstants.countWords('，。 '), equals(0));
    });
    test('混合文本（CJK + 英文单词）', () {
      // 4 个汉字 + 1 个英文单词 = 5
      expect(AppConstants.countWords('主角光环 hero'), equals(5));
    });
    test('纯数字计 1', () {
      expect(AppConstants.countWords('12345'), equals(1));
    });
    test('纯英文空格分隔计多词', () {
      expect(AppConstants.countWords('hello world test'), equals(3));
    });
    test('中文+英文+数字混合', () {
      // 3 CJK + 1 英文词 + 1 数字词 = 5
      expect(AppConstants.countWords('风云人物2024'), equals(5));
      // 2 CJK + 1 英文词 = 3
      expect(AppConstants.countWords('RPG游戏很棒'), equals(5));
    });
  });

  group('AppConstants.safeFileName', () {
    test('去除非法字符并合并空白', () {
      expect(AppConstants.safeFileName('我的/小说*?'), equals('我的_小说__'));
      expect(AppConstants.safeFileName('  a  b  '), equals('a_b'));
    });

    test('超长标题截断、全点与尾点处理', () {
      expect(AppConstants.safeFileName('书' * 300).runes.length, equals(80));
      expect(AppConstants.safeFileName('..'), equals('未命名作品'));
      expect(AppConstants.safeFileName('书名...'), equals('书名'));
    });
  });

  group('AppConstants.timestamp', () {
    test('格式为 yyyyMMdd_HHmmss', () {
      final ts = AppConstants.timestamp(DateTime(2026, 7, 31, 9, 5, 3));
      expect(ts, equals('20260731_090503'));
    });
  });

  group('AppConstants 常量', () {
    test('单章上限默认 20000', () {
      expect(AppConstants.defaultMaxWordsPerChapter, equals(20000));
    });
    test('自动保存防抖 3000ms', () {
      expect(AppConstants.autosaveDebounceMs, equals(3000));
    });
  });
}
