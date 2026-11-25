#!/usr/bin/env python3
"""Verify Windows Release startup, DPAPI, persistence, restart, and export."""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXECUTABLE = ROOT / "build" / "windows" / "x64" / "runner" / "Release" / "novel_writer.exe"
MUTEX_NAME = "Local\\MoJiangInkSmith_SingleInstance"


def existing_instance():
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenMutexW(0x00100000, False, MUTEX_NAME)
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


def visible_window_for_pid(pid):
    if os.name != "nt":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    found = []

    def inspect(window, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(window):
            found.append(window)
            return False
        return True

    user32.EnumWindows(callback_type(inspect), 0)
    return bool(found)


def wait_for_window(process, timeout, window_visible, monotonic=time.monotonic, sleep=time.sleep):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        code = process.poll()
        if code is not None:
            raise RuntimeError(f"Release exited before showing a window (exit={code})")
        if window_visible(process.pid):
            return
        sleep(0.1)
    raise RuntimeError(f"Release did not show a visible window within {timeout:g}s")


def smoke_startup(executable=EXECUTABLE, seconds=6.0, timeout=20.0):
    executable = Path(executable).resolve()
    if os.name != "nt":
        raise RuntimeError("Windows Release startup smoke is only supported on Windows")
    if not executable.is_file():
        raise FileNotFoundError(f"Windows executable missing: {executable}")
    if existing_instance():
        raise RuntimeError("InkSmith is already running; close it before the startup smoke test")
    log_path = ROOT / "verify-logs" / "windows-startup-smoke.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {executable} =====\n")
        log.flush()
        process = subprocess.Popen(
            [str(executable)],
            cwd=executable.parent,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_for_window(process, timeout, visible_window_for_pid)
            first_frame = time.monotonic()
            log.write(f"pid={process.pid} first_frame=visible\n")
            log.flush()
            deadline = first_frame + seconds
            while time.monotonic() < deadline:
                code = process.poll()
                if code is not None:
                    raise RuntimeError(f"Release exited after the first frame (exit={code})")
                time.sleep(0.1)
            log.write(f"pid={process.pid} stable_for={seconds:g}s\n")
            log.flush()
            return process.pid
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            log.write(f"pid={process.pid} final_exit={process.poll()}\n")
            log.flush()


def smoke_delivery(executable=EXECUTABLE, timeout=120):
    executable = Path(executable).resolve()
    if os.name != "nt":
        raise RuntimeError("Windows delivery smoke is only supported on Windows")
    if not executable.is_file():
        raise FileNotFoundError(f"Windows executable missing: {executable}")
    if existing_instance():
        raise RuntimeError("InkSmith is already running; close it before the delivery smoke test")
    required_by_phase = {
        "write": {
            "dpapi_ciphertext_opaque",
            "dpapi_roundtrip",
            "dpapi_secret_file_written",
            "dpapi_corrupt_rejected",
            "novel_created",
            "chapter_saved",
        },
        "verify": {
            "dpapi_persisted_roundtrip",
            "restart_persisted_content",
            "restart_persisted_index",
            "export_written",
            "export_contains_chapter",
        },
    }
    with tempfile.TemporaryDirectory(prefix="inksmith-delivery-") as directory:
        reports = {}
        for phase in ("write", "verify"):
            result_path = Path(directory) / f"delivery-smoke-{phase}-result.json"
            command = [
                str(executable), "--delivery-smoke", "--delivery-smoke-dir", directory,
                "--delivery-smoke-phase", phase,
            ]
            result = subprocess.run(
                command,
                cwd=executable.parent,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            if not result_path.is_file():
                raise RuntimeError(f"delivery {phase} smoke produced no result (exit={result.returncode}): {result.stdout[-1000:]}")
            report = json.loads(result_path.read_text(encoding="utf-8"))
            required = required_by_phase[phase]
            checks = report.get("checks") or {}
            missing = sorted(required - set(checks))
            failed = sorted(name for name in required if checks.get(name) is not True)
            if result.returncode != 0 or report.get("passed") is not True or missing or failed:
                raise RuntimeError(
                    f"delivery {phase} smoke failed (exit={result.returncode}, missing={missing}, failed={failed}): {report.get('error', '')}"
                )
            reports[phase] = report
        combined = {
            "passed": True,
            "phases": reports,
            "checks": {**reports["write"]["checks"], **reports["verify"]["checks"]},
            "novel_id": reports["write"].get("novel_id"),
            "export_bytes": reports["verify"].get("export_bytes"),
        }
        log_path = ROOT / "verify-logs" / "windows-delivery-smoke.json"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
        return combined


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", type=Path, default=EXECUTABLE)
    parser.add_argument("--seconds", type=float, default=6.0)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args(argv)
    if args.seconds <= 0 or args.timeout <= 0:
        parser.error("--seconds and --timeout must be positive")
    try:
        pid = smoke_startup(args.executable, args.seconds, args.timeout)
        report = smoke_delivery(args.executable)
    except (OSError, RuntimeError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"PASS: Windows Release pid={pid} showed a visible window and stayed alive for {args.seconds:g}s")
    print(f"PASS: Windows Release delivery smoke checks={len(report['checks'])} export_bytes={report.get('export_bytes')}")
    print(f"Log: {ROOT / 'verify-logs' / 'windows-startup-smoke.log'}")
    print(f"Log: {ROOT / 'verify-logs' / 'windows-delivery-smoke.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
