import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';

import 'package:novel_writer/core/security/secret_store.dart';
import 'package:novel_writer/features/export/export_service.dart';
import 'package:novel_writer/models/novel.dart';
import 'package:novel_writer/storage/app_database.dart';
import 'package:novel_writer/storage/chapter_repository.dart';
import 'package:novel_writer/storage/novel_repository.dart';

const String _novelId = 'delivery-smoke-novel';
const String _chapterContent = '第一章正文：保存后重启读回。';

Future<int> runDeliverySmoke(List<String> args) async {
  final String? directory = _argumentValue(args, '--delivery-smoke-dir');
  if (directory == null || directory.trim().isEmpty) {
    stderr.writeln('ERROR: --delivery-smoke-dir is required');
    return 2;
  }
  final String phase =
      _argumentValue(args, '--delivery-smoke-phase') ?? 'write';
  if (phase != 'write' && phase != 'verify') {
    stderr.writeln('ERROR: --delivery-smoke-phase must be write or verify');
    return 2;
  }
  final Directory root = Directory(directory).absolute;
  await root.create(recursive: true);
  final Map<String, Object?> checks = <String, Object?>{};
  int? exportBytes;
  try {
    if (phase == 'write') {
      await _writePhase(root, checks);
    } else {
      exportBytes = await _verifyPhase(root, checks);
    }
    final bool passed = checks.values.every((value) => value == true);
    final Map<String, Object?> report = <String, Object?>{
      'passed': passed,
      'phase': phase,
      'checks': checks,
      'novel_id': _novelId,
      'export_bytes': ?exportBytes,
    };
    await _writeReport(root, phase, report);
    stdout.writeln(jsonEncode(report));
    return passed ? 0 : 1;
  } catch (error, stack) {
    final String stackText = stack.toString();
    final Map<String, Object?> report = <String, Object?>{
      'passed': false,
      'phase': phase,
      'checks': checks,
      'error': error.toString(),
      'stack': stackText.length > 2000
          ? stackText.substring(0, 2000)
          : stackText,
    };
    await _writeReport(root, phase, report);
    stderr.writeln('ERROR: $error');
    return 1;
  }
}

Future<void> _writePhase(Directory root, Map<String, Object?> checks) async {
  const DpapiSecretStore store = DpapiSecretStore();
  const String plaintext = 'delivery-smoke-secret';
  final String protectedValue = await store.protect(plaintext);
  checks['dpapi_ciphertext_opaque'] =
      protectedValue.isNotEmpty && !protectedValue.contains(plaintext);
  checks['dpapi_roundtrip'] =
      await store.unprotect(protectedValue) == plaintext;

  final File secretFile = File('${root.path}/secret.json');
  await secretFile.writeAsString(
    jsonEncode(<String, String>{'apiKeyEncrypted': protectedValue}),
    flush: true,
  );
  checks['dpapi_secret_file_written'] = await secretFile.exists();

  var corruptedRejected = false;
  try {
    await store.unprotect(base64Encode(<int>[1, 2, 3]));
  } on PlatformException {
    corruptedRejected = true;
  }
  checks['dpapi_corrupt_rejected'] = corruptedRejected;

  final String novelsPath = '${root.path}/novels';
  // ignore: invalid_use_of_visible_for_testing_member
  final AppDatabase db = AppDatabase.initForTest(novelsPath);
  final NovelRepository repository = NovelRepository(db);
  final Novel novel = await repository.createNovel(
    id: _novelId,
    title: '交付冒烟作品',
    genre: 'xuanhuan',
    tone: '热血',
  );
  await ChapterRepository(
    db,
  ).saveGeneratedChapter(novel.id, 0, '第一章', _chapterContent);
  final Novel saved = await repository.getNovel(_novelId);
  checks['novel_created'] = saved.title == '交付冒烟作品';
  checks['chapter_saved'] = saved.chapters.single.content == _chapterContent;
}

Future<int> _verifyPhase(Directory root, Map<String, Object?> checks) async {
  const DpapiSecretStore store = DpapiSecretStore();
  final File secretFile = File('${root.path}/secret.json');
  final Map<String, dynamic> persisted =
      jsonDecode(await secretFile.readAsString()) as Map<String, dynamic>;
  checks['dpapi_persisted_roundtrip'] =
      await store.unprotect(persisted['apiKeyEncrypted'] as String) ==
      'delivery-smoke-secret';

  final String novelsPath = '${root.path}/novels';
  // ignore: invalid_use_of_visible_for_testing_member
  final AppDatabase db = AppDatabase.initForTest(novelsPath);
  final NovelRepository repository = NovelRepository(db);
  final Novel reloaded = await repository.getNovel(_novelId);
  checks['restart_persisted_content'] =
      reloaded.chapters.single.content == _chapterContent;
  checks['restart_persisted_index'] = (await repository.listNovels()).any(
    (item) => item.id == _novelId,
  );

  final String exported = await ExportService(
    repository,
  ).buildContent(reloaded, ExportFormat.txt);
  final File exportFile = File('${root.path}/export.txt');
  await exportFile.writeAsString(exported, flush: true);
  checks['export_written'] = await exportFile.readAsString() == exported;
  checks['export_contains_chapter'] = exported.contains(_chapterContent);
  return utf8.encode(exported).length;
}

Future<void> _writeReport(
  Directory root,
  String phase,
  Map<String, Object?> report,
) async {
  await File(
    '${root.path}/delivery-smoke-$phase-result.json',
  ).writeAsString(jsonEncode(report), flush: true);
}

String? _argumentValue(List<String> args, String name) {
  for (int i = 0; i < args.length; i++) {
    if (args[i] == name && i + 1 < args.length) {
      return args[i + 1];
    }
    if (args[i].startsWith('$name=')) {
      return args[i].substring(name.length + 1);
    }
  }
  return null;
}
