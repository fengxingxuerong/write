#!/usr/bin/env python3
"""Build and verify a portable Windows ZIP with an LF SHA-256 sidecar."""
import argparse
import hashlib
import os
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_RELEASE_FILES = (
    "novel_writer.exe",
    "flutter_windows.dll",
    "data/app.so",
    "data/icudtl.dat",
    "data/flutter_assets/AssetManifest.bin",
)


def project_version(pubspec=ROOT / "pubspec.yaml"):
    match = re.search(r"^version:\s*([^+\s]+)", pubspec.read_text(encoding="utf-8"), re.MULTILINE)
    if not match:
        raise ValueError(f"version not found in {pubspec}")
    return match.group(1)


def package_release(release, dist, license_file, version):
    executable = release / "novel_writer.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"Windows executable missing: {executable}")
    missing = [name for name in REQUIRED_RELEASE_FILES[1:] if not (release / name).is_file()]
    if missing:
        raise FileNotFoundError("incomplete Windows Release; missing: " + ", ".join(missing))
    if not license_file.is_file():
        raise FileNotFoundError(f"LICENSE missing: {license_file}")
    files = sorted(path for path in release.rglob("*") if path.is_file())
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / f"InkSmith-{version}-windows-x64.zip"
    temporary = archive.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for path in files:
            output.write(path, path.relative_to(release).as_posix())
        output.write(license_file, "LICENSE")
    with zipfile.ZipFile(temporary) as packaged:
        bad = packaged.testzip()
        if bad:
            raise ValueError(f"ZIP integrity check failed: {bad}")
        names = packaged.namelist()
        required = {"LICENSE", *REQUIRED_RELEASE_FILES}
        if not required.issubset(names):
            raise ValueError("ZIP is missing required files: " + ", ".join(sorted(required - set(names))))
        if any("\\" in name or name.startswith("/") or ".." in Path(name).parts for name in names):
            raise ValueError("ZIP contains an unsafe or non-portable path")
    os.replace(temporary, archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sidecar = archive.with_suffix(".zip.sha256")
    sidecar.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
    return archive, digest, len(files) + 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, default=ROOT / "build" / "windows" / "x64" / "runner" / "Release")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--license", type=Path, default=ROOT / "LICENSE")
    args = parser.parse_args(argv)
    try:
        archive, digest, count = package_release(
            args.release.resolve(), args.dist.resolve(), args.license.resolve(), project_version()
        )
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    print(f"Portable artifact: {archive}")
    print(f"ZIP entries: {count}")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
