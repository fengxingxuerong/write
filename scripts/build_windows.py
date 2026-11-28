#!/usr/bin/env python3
"""Build Windows Release, with a controlled MSVC/Ninja fallback for unregistered BuildTools."""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from package_windows import REQUIRED_RELEASE_FILES

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / "build" / "windows" / "x64" / "runner" / "Release"
NINJA_BUILD = ROOT / "build" / "windows" / "x64-ninja"
GENERATED_CONFIG = ROOT / "windows" / "flutter" / "ephemeral" / "generated_config.cmake"
VS_DETECTION_ERROR = "Unable to find suitable Visual Studio toolchain"


def console_text(value, encoding=None):
    encoding = encoding or getattr(sys.stdout, "encoding", None) or "utf-8"
    return value.encode(encoding, "replace").decode(encoding)


def resolve_flutter(value=None):
    if value:
        return str(Path(value).resolve())
    found = shutil.which("flutter.bat") or shutil.which("flutter")
    if found:
        return found
    for candidate in (Path("D:/flutter-sdk/bin/flutter.bat"), Path("D:/flutter/bin/flutter.bat")):
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("Flutter SDK not found; pass --flutter or add it to PATH")


def run_command(command, env):
    print("+ " + console_text(subprocess.list2cmdline([str(part) for part in command])), flush=True)
    return subprocess.run(
        [str(part) for part in command],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def print_result(result):
    if result.stdout:
        text = console_text(result.stdout)
        print(text, end="" if text.endswith("\n") else "\n", flush=True)


def validate_release(release=RELEASE):
    missing = [name for name in REQUIRED_RELEASE_FILES if not (release / name).is_file()]
    if missing:
        raise FileNotFoundError("incomplete Windows Release; missing: " + ", ".join(missing))


def find_msvc_tools():
    if os.name != "nt":
        return None
    roots = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
    for root in roots:
        if not root:
            continue
        base = Path(root) / "Microsoft Visual Studio" / "2022" / "BuildTools"
        vcvars = base / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        cmake = base / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "CMake" / "bin" / "cmake.exe"
        ninja = base / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "Ninja" / "ninja.exe"
        if vcvars.is_file() and cmake.is_file() and ninja.is_file():
            return vcvars, cmake, ninja
    return None


def quote_cmd_arg(value):
    text = str(value)
    if any(char in text for char in ('"', "\r", "\n", "%")):
        raise ValueError("unsafe path for cmd.exe: " + text)
    return '"' + text + '"'


def fallback_batch(tools):
    vcvars, cmake, ninja = tools
    configure = " ".join([
        quote_cmd_arg(cmake),
        "-S", quote_cmd_arg(ROOT / "windows"),
        "-B", quote_cmd_arg(NINJA_BUILD),
        "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_MAKE_PROGRAM=" + quote_cmd_arg(ninja),
        "-DCMAKE_INSTALL_PREFIX=" + quote_cmd_arg(RELEASE),
    ])
    build = f"{quote_cmd_arg(cmake)} --build {quote_cmd_arg(NINJA_BUILD)} --parallel"
    install = f"{quote_cmd_arg(cmake)} --install {quote_cmd_arg(NINJA_BUILD)}"
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        f"call {quote_cmd_arg(vcvars)}",
        "if errorlevel 1 exit /b %errorlevel%",
        configure,
        "if errorlevel 1 exit /b %errorlevel%",
        build,
        "if errorlevel 1 exit /b %errorlevel%",
        install,
        "if errorlevel 1 exit /b %errorlevel%",
        "exit /b 0",
        "",
    ])


def write_fallback_batch(tools, path=NINJA_BUILD / "msvc-release.bat"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fallback_batch(tools), encoding="utf-8", newline="")
    return path


def build_windows(flutter=None, env=None):
    env = dict(os.environ if env is None else env)
    flutter = resolve_flutter(flutter)
    result = run_command([flutter, "build", "windows", "--release"], env)
    print_result(result)
    if result.returncode == 0:
        validate_release()
        return 0
    if VS_DETECTION_ERROR not in (result.stdout or ""):
        return result.returncode
    if os.name != "nt":
        return result.returncode
    tools = find_msvc_tools()
    if not tools:
        print("ERROR: Flutter cannot detect Visual Studio and no complete MSVC/CMake/Ninja toolset was found.", file=sys.stderr)
        return 1
    if not GENERATED_CONFIG.is_file():
        print("ERROR: Flutter did not generate windows/flutter/ephemeral/generated_config.cmake; cannot use the fallback.", file=sys.stderr)
        return 1
    print("[fallback] Visual Studio is not registered; building with the installed MSVC toolset and Ninja.", flush=True)
    batch = write_fallback_batch(tools)
    result = run_command([os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(batch)], env)
    print_result(result)
    if result.returncode != 0:
        return result.returncode
    validate_release()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flutter", help="Flutter executable; defaults to PATH or the standard local SDK path")
    args = parser.parse_args(argv)
    try:
        return build_windows(args.flutter)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
