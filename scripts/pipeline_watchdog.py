#!/usr/bin/env python3
"""长跑守护：阻止系统空闲睡眠，子进程退出后按断点续传重启。"""
import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from windows_power_request import keep_system_awake

ROOT = Path(__file__).resolve().parent.parent
CREATE_NO_WINDOW = 0x08000000
RESUME_GAP_SECONDS = 60


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("必须大于 0")
    return number


def load_env(env_file):
    env = dict(os.environ)
    if not env_file.exists():
        return env
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return env


def completed(output):
    return output.with_suffix(".txt").is_file()


def progress(output):
    chapters = words = 0
    if not output.exists():
        return chapters, words
    for line in output.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if record.get("type") != "chapter":
            continue
        chapters += 1
        try:
            words += int((record.get("data") or {}).get("words") or 0)
        except (TypeError, ValueError):
            pass
    return chapters, words


def restart_delay(failures, base, cap):
    return min(cap, base * (2 ** max(0, failures - 1)))


def clock_gap(wall_delta, monotonic_delta):
    return max(0.0, wall_delta - monotonic_delta)


def wait_for_process(proc, poll_seconds, on_resume=None):
    last_wall = time.time()
    last_monotonic = time.monotonic()
    while True:
        try:
            return proc.wait(timeout=poll_seconds)
        except subprocess.TimeoutExpired:
            now_wall = time.time()
            now_monotonic = time.monotonic()
            gap = clock_gap(now_wall - last_wall, now_monotonic - last_monotonic)
            if gap >= RESUME_GAP_SECONDS and on_resume is not None:
                on_resume(gap)
            last_wall, last_monotonic = now_wall, now_monotonic


def _lock_file(file):
    if os.name == "nt":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_file(file):
    if os.name == "nt":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_UN)


@contextmanager
def single_instance(lock_path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock = lock_path.open("a+", encoding="ascii")
    except OSError as exc:
        raise RuntimeError("同一输出文件已有守护实例在运行") from exc
    with lock:
        try:
            lock.seek(0, os.SEEK_END)
            if lock.tell() == 0:
                lock.write(str(os.getpid()))
                lock.flush()
            lock.seek(0)
            _lock_file(lock)
        except OSError as exc:
            raise RuntimeError("同一输出文件已有守护实例在运行") from exc
        try:
            yield
        finally:
            try:
                _unlock_file(lock)
            except OSError:
                pass


def pipeline_command(args, output):
    return [
        sys.executable,
        "-u",
        str(ROOT / "scripts" / "novel_pipeline.py"),
        "--total-words",
        str(args.total_words),
        "--max-chapters",
        str(args.max_chapters),
        "--genre",
        args.genre,
        "--output",
        str(output),
    ]


def supervise(args, output, log):
    env = load_env(ROOT / ".env.local")
    pipeline_log = output.with_suffix(".pipeline.log")
    pipeline_err = output.with_suffix(".pipeline.err.log")
    pid_file = output.with_suffix(".pipeline.pid")
    command = pipeline_command(args, output)

    with ExitStack() as power_stack:
        try:
            power_active = power_stack.enter_context(keep_system_awake())
        except OSError as exc:
            log("Windows 防休眠启用失败，拒绝在无保护状态长跑：%s" % exc)
            return 2
        if power_active:
            log("Windows 防休眠已启用（ES_CONTINUOUS | ES_SYSTEM_REQUIRED）")
        else:
            log("当前平台无 Windows 电源请求，请避免系统休眠")
        for attempt in range(1, args.max_restarts + 1):
            if completed(output):
                log("成书 txt 已存在，守护退出")
                return 0
            chapters, words = progress(output)
            log(
                "attempt %d/%d start; chapters=%d words=%d"
                % (attempt, args.max_restarts, chapters, words)
            )
            with pipeline_log.open("a", encoding="utf-8") as out, \
                    pipeline_err.open("a", encoding="utf-8") as err:
                out.write(
                    "\n===== attempt %d @ %s =====\n"
                    % (attempt, time.strftime("%Y-%m-%d %H:%M:%S"))
                )
                out.flush()
                try:
                    proc = subprocess.Popen(
                        command,
                        cwd=str(ROOT),
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=err,
                        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                        close_fds=True,
                    )
                except OSError as exc:
                    log("流水线启动失败：%s" % exc)
                    return_code = 127
                else:
                    pid_file.write_text(str(proc.pid), encoding="ascii")
                    log("pipeline pid=%d" % proc.pid)
                    try:
                        return_code = wait_for_process(
                            proc,
                            args.poll_seconds,
                            lambda gap: log("检测到系统休眠/唤醒，时钟空缺 %.0f 秒" % gap),
                        )
                    finally:
                        try:
                            if pid_file.read_text(encoding="ascii").strip() == str(proc.pid):
                                pid_file.unlink()
                        except FileNotFoundError:
                            pass
            chapters, words = progress(output)
            log(
                "attempt %d exit rc=%s; chapters=%d words=%d; done=%s"
                % (attempt, return_code, chapters, words, completed(output))
            )
            if completed(output):
                log("成书 txt 已生成，守护退出")
                return 0
            if attempt < args.max_restarts:
                delay = restart_delay(attempt, args.restart_delay_seconds, 900)
                log("%d 秒后续跑" % delay)
                time.sleep(delay)
        log("已达最大重启次数 %d，守护退出" % args.max_restarts)
        return 1


def build_parser():
    parser = argparse.ArgumentParser(description="小说流水线长跑守护（Windows 防休眠 + 断点续跑）")
    parser.add_argument("--output", required=True, type=Path, help="jsonl 进度文件")
    parser.add_argument("--total-words", type=positive_int, default=100000)
    parser.add_argument("--max-chapters", type=positive_int, default=40)
    parser.add_argument("--genre", default="玄幻")
    parser.add_argument("--poll-seconds", type=positive_int, default=30)
    parser.add_argument("--restart-delay-seconds", type=positive_int, default=60)
    parser.add_argument("--max-restarts", type=positive_int, default=8)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    output = args.output.expanduser().resolve()
    if output.suffix.lower() != ".jsonl":
        print("--output 必须是 .jsonl 文件", file=sys.stderr)
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    watchdog_log = output.with_suffix(".watchdog.log")

    def log(message):
        line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), message)
        print(line, flush=True)
        with watchdog_log.open("a", encoding="utf-8") as file:
            file.write(line + "\n")

    try:
        with single_instance(output.with_suffix(".watchdog.lock")):
            return supervise(args, output, log)
    except RuntimeError as exc:
        log(str(exc))
        return 2
    except KeyboardInterrupt:
        log("收到中断信号，守护退出")
        return 130


if __name__ == "__main__":
    sys.exit(main())
