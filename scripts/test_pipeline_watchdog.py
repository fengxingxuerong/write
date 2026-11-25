#!/usr/bin/env python3
"""长跑守护的断点续跑、防休眠与单实例回归。"""
import argparse
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_watchdog as wd  # noqa: E402


@contextmanager
def fake_power_request():
    yield True


class FakeProcess:
    def __init__(self, return_code=1, on_wait=None):
        self.pid = 4321
        self.return_code = return_code
        self.on_wait = on_wait

    def wait(self, timeout=None):
        if self.on_wait is not None:
            self.on_wait()
        return self.return_code


class StateTest(unittest.TestCase):
    def test_completion_uses_exported_book_not_chapter_count(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "book.jsonl"
            output.write_text('{"type":"chapter","data":{"words":100}}\n', encoding="utf-8")
            self.assertFalse(wd.completed(output))
            output.with_suffix(".txt").write_text("正文", encoding="utf-8")
            self.assertTrue(wd.completed(output))

    def test_progress_skips_bad_lines_and_bad_word_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "book.jsonl"
            output.write_text(
                '{"type":"chapter","data":{"words":100}}\n'
                '{坏行\n'
                '{"type":"chapter","data":{"words":"坏值"}}\n'
                '{"type":"review","data":{"words":999}}\n',
                encoding="utf-8",
            )
            self.assertEqual((2, 100), wd.progress(output))

    def test_restart_backoff_is_capped(self):
        self.assertEqual(60, wd.restart_delay(1, 60, 900))
        self.assertEqual(120, wd.restart_delay(2, 60, 900))
        self.assertEqual(900, wd.restart_delay(20, 60, 900))

    def test_clock_gap_ignores_normal_scheduling_delay(self):
        self.assertEqual(0, wd.clock_gap(31, 31))
        self.assertEqual(300, wd.clock_gap(301, 1))


class WaitForProcessTest(unittest.TestCase):
    def test_reports_sleep_wake_gap(self):
        process = mock.Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired("pipeline", 30), 0]
        resumed = []
        with mock.patch.object(wd.time, "time", side_effect=[100, 400]), \
                mock.patch.object(wd.time, "monotonic", side_effect=[1000, 1001]):
            return_code = wd.wait_for_process(process, 30, resumed.append)
        self.assertEqual(0, return_code)
        self.assertEqual([299], resumed)


class SingleInstanceTest(unittest.TestCase):
    def test_lock_is_released_after_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "book.watchdog.lock"
            with wd.single_instance(lock):
                self.assertTrue(lock.is_file())
            self.assertEqual(str(os.getpid()), lock.read_text(encoding="ascii"))
            with wd.single_instance(lock):
                pass

    def test_second_instance_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "book.watchdog.lock"
            with wd.single_instance(lock):
                with self.assertRaisesRegex(RuntimeError, "已有守护实例"):
                    with wd.single_instance(lock):
                        self.fail("同一输出不能同时有两个守护")


class SuperviseTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "book.jsonl"
        self.args = argparse.Namespace(
            total_words=100,
            max_chapters=2,
            genre="玄幻",
            max_restarts=3,
            poll_seconds=1,
            restart_delay_seconds=1,
        )
        self.logs = []

    def test_real_child_is_restarted_until_book_is_exported(self):
        counter = Path(self.temp.name) / "attempts.txt"
        book = self.output.with_suffix(".txt")
        script = Path(self.temp.name) / "fake_pipeline.py"
        script.write_text(
            "from pathlib import Path\n"
            "counter = Path(%r)\n"
            "attempt = int(counter.read_text()) + 1 if counter.exists() else 1\n"
            "counter.write_text(str(attempt))\n"
            "if attempt >= 2:\n"
            "    Path(%r).write_text('正文', encoding='utf-8')\n"
            "    raise SystemExit(0)\n"
            "raise SystemExit(1)\n" % (str(counter), str(book)),
            encoding="utf-8",
        )
        command = [sys.executable, "-u", str(script)]
        with mock.patch.object(wd, "load_env", return_value={}), \
                mock.patch.object(wd, "keep_system_awake", fake_power_request), \
                mock.patch.object(wd, "pipeline_command", return_value=command), \
                mock.patch.object(wd.time, "sleep"):
            return_code = wd.supervise(self.args, self.output, self.logs.append)
        self.assertEqual(0, return_code)
        self.assertEqual("2", counter.read_text(encoding="ascii"))
        self.assertTrue(book.is_file())
        self.assertFalse(self.output.with_suffix(".pipeline.pid").exists())
        self.assertTrue(any("防休眠已启用" in line for line in self.logs))

    def test_max_restarts_stops_repeated_failures(self):
        with mock.patch.object(wd, "load_env", return_value={}), \
                mock.patch.object(wd, "keep_system_awake", fake_power_request), \
                mock.patch.object(wd.subprocess, "Popen", side_effect=[FakeProcess(1) for _ in range(3)]) as popen, \
                mock.patch.object(wd.time, "sleep"):
            return_code = wd.supervise(self.args, self.output, self.logs.append)
        self.assertEqual(1, return_code)
        self.assertEqual(3, popen.call_count)
        self.assertTrue(any("已达最大重启次数" in line for line in self.logs))

    def test_power_request_failure_refuses_to_start_pipeline(self):
        @contextmanager
        def failed_power_request():
            raise OSError("denied")
            yield

        with mock.patch.object(wd, "load_env", return_value={}), \
                mock.patch.object(wd, "keep_system_awake", failed_power_request), \
                mock.patch.object(wd.subprocess, "Popen") as popen:
            return_code = wd.supervise(self.args, self.output, self.logs.append)
        self.assertEqual(2, return_code)
        popen.assert_not_called()
        self.assertTrue(any("拒绝在无保护状态长跑" in line for line in self.logs))

    def test_parser_rejects_non_positive_values(self):
        parser = wd.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["--output", "book.jsonl", "--max-restarts", "0"])


if __name__ == "__main__":
    unittest.main()
