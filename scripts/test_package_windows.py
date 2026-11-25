#!/usr/bin/env python3
"""Portable Windows package structure, integrity, and checksum regressions."""
import hashlib
import tempfile
import unittest
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_windows import package_release, project_version  # noqa: E402


class PackageWindowsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.release = root / "Release"
        self.release.mkdir()
        (self.release / "novel_writer.exe").write_bytes(b"MZ-test")
        (self.release / "flutter_windows.dll").write_bytes(b"dll")
        (self.release / "data").mkdir()
        (self.release / "data" / "flutter_assets").mkdir()
        (self.release / "data" / "flutter_assets" / "AssetManifest.bin").write_bytes(b"assets")
        (self.release / "data" / "app.so").write_bytes(b"aot")
        (self.release / "data" / "icudtl.dat").write_bytes(b"icu")
        self.dist = root / "dist"
        self.license = root / "LICENSE"
        self.license.write_bytes(b"license\n")

    def package(self):
        return package_release(self.release, self.dist, self.license, "1.2.3")

    def test_package_has_portable_paths_license_and_lf_checksum(self):
        archive, digest, count = self.package()
        self.assertEqual(6, count)
        with zipfile.ZipFile(archive) as packaged:
            self.assertIsNone(packaged.testzip())
            self.assertEqual(
                {
                    "novel_writer.exe", "flutter_windows.dll", "data/app.so", "data/icudtl.dat",
                    "data/flutter_assets/AssetManifest.bin", "LICENSE",
                },
                set(packaged.namelist()),
            )
            self.assertEqual(b"license\n", packaged.read("LICENSE"))
        sidecar = archive.with_suffix(".zip.sha256")
        self.assertEqual(
            f"{digest}  {archive.name}\n".encode("ascii"),
            sidecar.read_bytes(),
        )
        self.assertEqual(digest, hashlib.sha256(archive.read_bytes()).hexdigest())

    def test_missing_executable_fails_without_artifact(self):
        (self.release / "novel_writer.exe").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "executable missing"):
            self.package()
        self.assertFalse((self.dist / "InkSmith-1.2.3-windows-x64.zip").exists())

    def test_missing_license_fails(self):
        self.license.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "LICENSE missing"):
            self.package()

    def test_incomplete_release_fails_before_packaging(self):
        (self.release / "flutter_windows.dll").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "missing: flutter_windows.dll"):
            self.package()
        self.assertFalse(self.dist.exists())

    def test_rebuild_replaces_old_archive_instead_of_duplicating_entries(self):
        archive, _, _ = self.package()
        (self.release / "new.dll").write_bytes(b"new")
        archive, _, count = self.package()
        self.assertEqual(7, count)
        with zipfile.ZipFile(archive) as packaged:
            self.assertEqual(1, packaged.namelist().count("novel_writer.exe"))
            self.assertIn("new.dll", packaged.namelist())

    def test_project_version_ignores_build_number(self):
        pubspec = Path(self.temp.name) / "pubspec.yaml"
        pubspec.write_text("name: demo\nversion: 2.3.4+9\n", encoding="utf-8")
        self.assertEqual("2.3.4", project_version(pubspec))


if __name__ == "__main__":
    unittest.main()
