#!/usr/bin/env python3
"""Windows build entrypoint fallback and artifact validation regressions."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_windows as build  # noqa: E402


class BuildWindowsTest(unittest.TestCase):
    def test_console_text_replaces_unencodable_characters(self):
        self.assertEqual("?", build.console_text("√", "ascii"))

    def test_successful_flutter_build_validates_artifacts(self):
        with mock.patch.object(build, "resolve_flutter", return_value="flutter.bat"), \
                mock.patch.object(build, "run_command", return_value=subprocess.CompletedProcess([], 0, "Built")) as run, \
                mock.patch.object(build, "validate_release") as validate:
            self.assertEqual(0, build.build_windows(env={}))
        run.assert_called_once_with(["flutter.bat", "build", "windows", "--release"], {})
        validate.assert_called_once_with()

    def test_unrelated_flutter_failure_does_not_trigger_fallback(self):
        result = subprocess.CompletedProcess([], 7, "compiler failed")
        with mock.patch.object(build, "resolve_flutter", return_value="flutter.bat"), \
                mock.patch.object(build, "run_command", return_value=result), \
                mock.patch.object(build, "find_msvc_tools") as tools:
            self.assertEqual(7, build.build_windows(env={}))
        tools.assert_not_called()

    def test_vs_detection_failure_uses_batch_fallback(self):
        failed = subprocess.CompletedProcess([], 1, build.VS_DETECTION_ERROR)
        succeeded = subprocess.CompletedProcess([], 0, "installed")
        tools = (Path("vcvars64.bat"), Path("cmake.exe"), Path("ninja.exe"))
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "generated_config.cmake"
            config.write_text("generated", encoding="utf-8")
            batch = Path(directory) / "fallback.bat"
            with mock.patch.object(build, "resolve_flutter", return_value="flutter.bat"), \
                    mock.patch.object(build, "run_command", side_effect=[failed, succeeded]) as run, \
                    mock.patch.object(build, "find_msvc_tools", return_value=tools), \
                    mock.patch.object(build, "GENERATED_CONFIG", config), \
                    mock.patch.object(build, "write_fallback_batch", return_value=batch) as write, \
                    mock.patch.object(build, "validate_release") as validate, \
                    mock.patch.object(build.os, "name", "nt"), \
                    mock.patch.dict(os.environ, {"COMSPEC": "cmd.exe"}):
                self.assertEqual(0, build.build_windows(env={}))
            write.assert_called_once_with(tools)
            self.assertEqual(["cmd.exe", "/d", "/c", str(batch)], run.call_args_list[1].args[0])
            validate.assert_called_once_with()

    def test_missing_generated_config_blocks_fallback(self):
        failed = subprocess.CompletedProcess([], 1, build.VS_DETECTION_ERROR)
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(build, "resolve_flutter", return_value="flutter.bat"), \
                    mock.patch.object(build, "run_command", return_value=failed), \
                    mock.patch.object(build, "find_msvc_tools", return_value=(Path("a"), Path("b"), Path("c"))), \
                    mock.patch.object(build, "GENERATED_CONFIG", Path(directory) / "missing"), \
                    mock.patch.object(build, "write_fallback_batch") as write, \
                    mock.patch.object(build.os, "name", "nt"), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, build.build_windows(env={}))
            write.assert_not_called()

    def test_fallback_batch_checks_every_step(self):
        batch = build.fallback_batch((Path("vcvars.bat"), Path("cmake.exe"), Path("ninja.exe")))
        self.assertIn("-G Ninja", batch)
        self.assertIn("--build", batch)
        self.assertIn("--install", batch)
        self.assertEqual(4, batch.count("if errorlevel 1 exit /b %errorlevel%"))

    def test_unsafe_cmd_path_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsafe path"):
            build.quote_cmd_arg("bad%PATH%")

    def test_incomplete_release_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            release = Path(directory)
            (release / "novel_writer.exe").write_bytes(b"exe")
            with self.assertRaisesRegex(FileNotFoundError, "flutter_windows.dll"):
                build.validate_release(release)


if __name__ == "__main__":
    unittest.main()
