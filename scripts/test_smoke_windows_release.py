#!/usr/bin/env python3
"""Windows Release startup smoke decision and process-cleanup regressions."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke_windows_release as smoke  # noqa: E402


class FakeProcess:
    def __init__(self, pid=123, return_code=None):
        self.pid = pid
        self.return_code = return_code
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.return_code

    def terminate(self):
        self.terminated = True
        self.return_code = 0

    def kill(self):
        self.killed = True
        self.return_code = -9

    def wait(self, timeout=None):
        return self.return_code


class WaitForWindowTest(unittest.TestCase):
    def test_visible_window_completes(self):
        process = FakeProcess()
        smoke.wait_for_window(process, 1, lambda pid: pid == 123, monotonic=lambda: 0, sleep=lambda _: None)

    def test_early_exit_fails(self):
        process = FakeProcess(return_code=3)
        with self.assertRaisesRegex(RuntimeError, "exit=3"):
            smoke.wait_for_window(process, 1, lambda pid: True, monotonic=lambda: 0, sleep=lambda _: None)

    def test_timeout_without_window_fails(self):
        process = FakeProcess()
        times = iter([0, 0, 2])
        with self.assertRaisesRegex(RuntimeError, "within 1s"):
            smoke.wait_for_window(process, 1, lambda pid: False, monotonic=lambda: next(times), sleep=lambda _: None)


class SmokeStartupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.executable = root / "novel_writer.exe"
        self.executable.write_bytes(b"exe")

    def test_first_frame_and_stability_are_required(self):
        process = FakeProcess()
        with mock.patch.object(smoke, "ROOT", Path(self.temp.name)), \
                mock.patch.object(smoke, "os", SimpleNamespace(name="nt")), \
                mock.patch.object(smoke, "existing_instance", return_value=False), \
                mock.patch.object(smoke.subprocess, "Popen", return_value=process), \
                mock.patch.object(smoke, "wait_for_window") as wait, \
                mock.patch.object(smoke, "visible_window_for_pid", return_value=True), \
                mock.patch.object(smoke.time, "monotonic", side_effect=[0, 0, 7]), \
                mock.patch.object(smoke.time, "sleep"):
            self.assertEqual(123, smoke.smoke_startup(self.executable, seconds=6, timeout=20))
        wait.assert_called_once()
        self.assertTrue(process.terminated)
        log = (Path(self.temp.name) / "verify-logs" / "windows-startup-smoke.log").read_text(encoding="utf-8")
        self.assertIn("first_frame=visible", log)
        self.assertIn("stable_for=6s", log)

    def test_existing_instance_is_rejected_before_launch(self):
        with mock.patch.object(smoke, "os", SimpleNamespace(name="nt")), \
                mock.patch.object(smoke, "existing_instance", return_value=True), \
                mock.patch.object(smoke.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "already running"):
                smoke.smoke_startup(self.executable)
        popen.assert_not_called()

    def test_failed_window_wait_still_cleans_up_process(self):
        process = FakeProcess()
        with mock.patch.object(smoke, "ROOT", Path(self.temp.name)), \
                mock.patch.object(smoke, "os", SimpleNamespace(name="nt")), \
                mock.patch.object(smoke, "existing_instance", return_value=False), \
                mock.patch.object(smoke.subprocess, "Popen", return_value=process), \
                mock.patch.object(smoke, "wait_for_window", side_effect=RuntimeError("no window")):
            with self.assertRaisesRegex(RuntimeError, "no window"):
                smoke.smoke_startup(self.executable)
        self.assertTrue(process.terminated)

    def test_missing_executable_fails_before_launch(self):
        self.executable.unlink()
        with mock.patch.object(smoke, "os", SimpleNamespace(name="nt")), \
                mock.patch.object(smoke.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(FileNotFoundError, "executable missing"):
                smoke.smoke_startup(self.executable)
        popen.assert_not_called()


class DeliverySmokeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.executable = root / "novel_writer.exe"
        self.executable.write_bytes(b"exe")
        self.write_checks = {
            "dpapi_ciphertext_opaque": True,
            "dpapi_roundtrip": True,
            "dpapi_secret_file_written": True,
            "dpapi_corrupt_rejected": True,
            "novel_created": True,
            "chapter_saved": True,
        }
        self.verify_checks = {
            "dpapi_persisted_roundtrip": True,
            "restart_persisted_content": True,
            "restart_persisted_index": True,
            "export_written": True,
            "export_contains_chapter": True,
        }

    def run_fake(self, write_report=None, verify_report=None, write_code=0, verify_code=0, write_result=True, verify_result=True):
        write_report = write_report or {"passed": True, "phase": "write", "checks": self.write_checks, "novel_id": "delivery-smoke-novel"}
        verify_report = verify_report or {"passed": True, "phase": "verify", "checks": self.verify_checks, "export_bytes": 123}

        def fake_run(command, **kwargs):
            directory = Path(command[command.index("--delivery-smoke-dir") + 1])
            phase = command[command.index("--delivery-smoke-phase") + 1]
            if phase == "write":
                if write_result:
                    (directory / "delivery-smoke-write-result.json").write_text(json.dumps(write_report), encoding="utf-8")
                return subprocess.CompletedProcess(command, write_code, "write smoke output")
            if verify_result:
                (directory / "delivery-smoke-verify-result.json").write_text(json.dumps(verify_report), encoding="utf-8")
            return subprocess.CompletedProcess(command, verify_code, "verify smoke output")

        with mock.patch.object(smoke, "ROOT", Path(self.temp.name)), \
                mock.patch.object(smoke, "os", SimpleNamespace(name="nt")), \
                mock.patch.object(smoke, "existing_instance", return_value=False), \
                mock.patch.object(smoke.subprocess, "run", side_effect=fake_run) as run:
            result = smoke.smoke_delivery(self.executable)
        self.assertEqual(2, run.call_count)
        self.assertIn("--delivery-smoke", run.call_args_list[0].args[0])
        self.assertIn("write", run.call_args_list[0].args[0])
        self.assertIn("verify", run.call_args_list[1].args[0])
        return result

    def test_all_delivery_checks_pass_across_two_processes(self):
        report = self.run_fake()
        self.assertTrue(report["passed"])
        self.assertEqual(123, report["export_bytes"])
        self.assertEqual(11, len(report["checks"]))
        saved = Path(self.temp.name) / "verify-logs" / "windows-delivery-smoke.json"
        self.assertTrue(saved.is_file())

    def test_failed_write_check_is_rejected(self):
        self.write_checks["dpapi_roundtrip"] = False
        with self.assertRaisesRegex(RuntimeError, "delivery write smoke failed.*dpapi_roundtrip"):
            self.run_fake(write_report={"passed": False, "phase": "write", "checks": self.write_checks})

    def test_failed_verify_check_is_rejected(self):
        self.verify_checks["restart_persisted_content"] = False
        with self.assertRaisesRegex(RuntimeError, "delivery verify smoke failed.*restart_persisted_content"):
            self.run_fake(verify_report={"passed": False, "phase": "verify", "checks": self.verify_checks})

    def test_missing_verify_check_is_rejected(self):
        self.verify_checks.pop("export_written")
        with self.assertRaisesRegex(RuntimeError, "missing=.*export_written"):
            self.run_fake(verify_report={"passed": True, "phase": "verify", "checks": self.verify_checks})

    def test_nonzero_verify_exit_is_rejected_even_if_report_claims_pass(self):
        with self.assertRaisesRegex(RuntimeError, "delivery verify smoke failed.*exit=7"):
            self.run_fake(verify_code=7)

    def test_missing_write_result_file_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "delivery write smoke produced no result"):
            self.run_fake(write_result=False)

    def test_missing_verify_result_file_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "delivery verify smoke produced no result"):
            self.run_fake(verify_result=False)


if __name__ == "__main__":
    unittest.main()
