"""Exercise the patch planner and staging script with small local fixtures."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import zipfile


@unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
class PatchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.app = self.base / "Bản cũ"
        (self.app / "runtime").mkdir(parents=True)
        (self.app / "runtime/python.exe").touch()
        self.exe = self.app / "RaSoatTiengViet.exe"
        self.exe.write_bytes(b"MZ" + bytes(1 << 20) +
                             rb"assets\RaSoatTiengViet.ico ai\spelling_worker.py ui\ui.js")
        self.script = self.base / "prepare_patch1192.ps1"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "installer" / self.script.name, self.script)
        self.source = self.base / "source"
        self.source.mkdir()
        self.archive = self.source / "model.zip"
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("config.json", b"{}")
        data = {"version": "1.1.9.2", "components": {
            "app": {"kind": "file", "since": "1.1.9.2"},
            "model": {"kind": "zip", "since": "1.1.8", "target": "models/test",
                      "files": {"config.json": 2}, "url": "https://example.org/model.zip",
                      "sha256": hashlib.sha256(self.archive.read_bytes()).hexdigest()}}}
        (self.base / "patch-inventory.json").write_text(json.dumps(data), encoding="utf8")

    def run_helper(self, *args):
        return subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                               "-File", str(self.script), "-AppDir", str(self.app),
                               "-SourceDir", str(self.source), *args], timeout=30).returncode

    def test_missing_download_and_staged_files(self):
        self.archive.rename(self.base / "model.zip")
        self.assertEqual(self.run_helper(), 0)
        self.assertEqual((self.base / "downloads.txt").read_text().splitlines()[1], "model.zip")
        self.assertEqual(self.run_helper("-Stage"), 0)
        self.assertEqual((self.base / "payload/models/test/config.json").read_bytes(), b"{}")
        self.assertFalse((self.app / "models").exists())

    def test_complete_component_is_skipped(self):
        (self.app / "models/test").mkdir(parents=True)
        (self.app / "models/test/config.json").write_bytes(b"{}")
        self.archive.unlink()
        self.assertEqual(self.run_helper(), 0)
        self.assertEqual((self.base / "downloads.txt").read_bytes(), b"")

    def test_corrupt_archive_is_rejected(self):
        self.archive.write_bytes(b"bad")
        self.assertNotEqual(self.run_helper("-Stage"), 0)
        self.assertIn("SHA-256", (self.base / "patch-error.txt").read_text(encoding="utf8"))

    def test_unknown_executable_is_rejected(self):
        self.exe.write_bytes(b"MZ")
        self.assertNotEqual(self.run_helper(), 0)
        self.assertFalse((self.base / "downloads.txt").exists())
