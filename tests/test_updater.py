"""Kiểm tra cập nhật qua GitHub Release / Tests for GitHub Release updates."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import io
import json
import shutil
import subprocess
import unittest
from unittest.mock import Mock
import zipfile

from updater import github
from updater.manifest import Component, load_manifest, parse_version, pending, read_installed
from updater.service import Updater
from updater.version import APP_VERSION
from tools import make_release

ROOT = Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(version="9.0.0", **extra):
    data = {"version": version, "components": {
        "app": {"kind": "file", "target": "RaSoatTiengViet.exe", "since": version,
                "url": "https://example.test/app.exe", "sha256": sha(b"exe"), "size": 3},
        "models-nom-onnx": {"kind": "zip", "target": "models/nom-onnx", "since": APP_VERSION,
                            "url": "https://example.test/nom.zip", "sha256": sha(b"zip"), "size": 3}}}
    data["components"].update(extra)
    return data


class FakeClient:
    """Thay GitHub bằng dữ liệu cố định / Stand-in for GitHub with fixed data."""
    def __init__(self, data, payloads=None):
        self.data, self.payloads = data, payloads or {}

    def latest_release(self):
        return {"tag_name": "v" + self.data["version"], "body": "Sửa lỗi", "assets": []}

    def fetch_manifest(self, release):
        return self.data

    def download(self, item, folder, progress=None):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{item.name}.bin"
        path.write_bytes(self.payloads.get(item.name, b"exe"))
        progress(item.size)
        return path


class ManifestTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(parse_version("v1.2.0"), (1, 2))
        self.assertGreater(parse_version("1.10"), parse_version("1.9.9"))
        with self.assertRaises(ValueError):
            parse_version("1.x")

    def test_rejects_unsafe_entries(self):
        for change in ({"target": "../evil.exe"}, {"target": "C:/Windows/x.exe"}, {"url": "http://x/a"},
                       {"sha256": "abc"}, {"kind": "exe"}):
            data = manifest()
            data["components"]["app"].update(change)
            with self.assertRaises(ValueError, msg=change):
                load_manifest(data)
        data = manifest()
        del data["components"]["app"]
        with self.assertRaises(ValueError):
            load_manifest(data)

    def test_pending_uses_installed_record(self):
        _, items = load_manifest(manifest())
        installed = {"_base": APP_VERSION}
        self.assertEqual([item.name for item in pending(items, installed)], ["app"])
        self.assertEqual(pending(items, {"_base": APP_VERSION, "app": "9.0.0"}), [])
        self.assertEqual(len(pending(items, {"_base": "0.1"})), 2)

    def test_read_installed_defaults_and_bad_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "components.json"
            self.assertEqual(read_installed(path, "1.0"), {"_base": "1.0"})
            path.write_text("[1,", encoding="utf-8")
            self.assertEqual(read_installed(path, "1.0"), {"_base": "1.0"})


class DownloadTests(unittest.TestCase):
    def item(self, data):
        return Component("app", "file", "RaSoatTiengViet.exe", "9", "https://x/app", sha(data), len(data))

    def test_verifies_hash_and_cleans_partial(self):
        opener = lambda request, timeout: io.BytesIO(b"good")
        with TemporaryDirectory() as folder:
            seen = []
            path = github.download(self.item(b"good"), Path(folder), seen.append, opener=opener)
            self.assertEqual(path.read_bytes(), b"good")
            self.assertEqual(seen[-1], 4)
            with self.assertRaises(ValueError):
                github.download(self.item(b"evil"), Path(folder) / "bad", opener=opener)
            self.assertEqual(list((Path(folder) / "bad").iterdir()), [])

    def test_manifest_asset_required(self):
        with self.assertRaises(LookupError):
            github.fetch_manifest({"assets": [{"name": "other"}]})


class ServiceTests(unittest.TestCase):
    def test_automatic_check_keeps_offline_notice_then_suggests_without_installing(self):
        class Reconnecting(FakeClient):
            online = False

            def latest_release(self):
                if not self.online:
                    raise OSError("offline")
                return super().latest_release()

        client = Reconnecting(manifest())
        with TemporaryDirectory() as folder:
            updater = Updater(folder, frozen=True, client=client)
            initial = updater.state()
            updater.check(wait=True, automatic=True)
            self.assertEqual(updater.state(), initial)
            client.online = True
            updater.check(wait=True, automatic=True)
            self.assertTrue(updater.state()["newer"])
            self.assertEqual(updater.state()["phase"], "available")
            self.assertFalse(updater.check(wait=True, automatic=True))
            self.assertFalse((Path(folder) / "updates").exists())

    def test_check_reports_available_and_latest(self):
        with TemporaryDirectory() as folder:
            updater = Updater(folder, frozen=True, client=FakeClient(manifest()))
            updater.check(wait=True)
            state = updater.state()
            self.assertEqual((state["phase"], state["latest"], state["total"]), ("available", "9.0.0", 3))
            same = Updater(folder, client=FakeClient(manifest(APP_VERSION)))
            same.check(wait=True)
            self.assertEqual(same.state()["phase"], "latest")

    def test_check_error_is_reported(self):
        class Broken(FakeClient):
            def latest_release(self):
                raise OSError("mất mạng")
        updater = Updater(".", client=Broken(manifest()))
        updater.check(wait=True)
        self.assertEqual(updater.state()["phase"], "error")
        self.assertIn("mất mạng", updater.state()["message"])

    def test_source_mode_cannot_apply(self):
        updater = Updater(".", frozen=False, client=FakeClient(manifest()))
        updater.check(wait=True)
        self.assertFalse(updater.start(on_ready=lambda: None))
        self.assertIn("bản đã cài", updater.state()["message"])

    def test_start_downloads_writes_plan_and_launches(self):
        launched, closed = [], []
        def launch(args, **kwargs):
            launched.append(args)
            self.assertFalse(kwargs["creationflags"] & 0x8)
            self.assertTrue(kwargs["creationflags"] & 0x08000000)
            plan = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
            Path(plan["ready"]).touch()
            return Mock()

        with TemporaryDirectory() as folder:
            updater = Updater(folder, frozen=True, client=FakeClient(manifest()),
                              launcher=launch)
            updater.check(wait=True)
            self.assertTrue(updater.start(on_ready=lambda: closed.append(True), wait=True))
            plan = json.loads((Path(folder) / "updates" / "9.0.0" / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual([step["name"] for step in plan["steps"]], ["app"])
            self.assertTrue((Path(folder) / "updates" / "9.0.0" / "apply_update.ps1").is_file())
            self.assertEqual(read_installed(Path(folder) / "components.json", "x")["_base"], APP_VERSION)
            self.assertIn("-PlanPath", launched[0])
            self.assertEqual((closed, updater.state()["phase"]), ([True], "applying"))

    def test_silent_exit_does_not_close_app_or_reuse_old_signal(self):
        with TemporaryDirectory() as folder:
            work = Path(folder) / "updates" / "9.0.0"
            work.mkdir(parents=True)
            (work / "updater.ready").touch()
            process = Mock()
            process.poll.return_value = 0
            updater = Updater(folder, frozen=True, client=FakeClient(manifest()),
                              launcher=Mock(return_value=process))
            updater.check(wait=True)
            close = Mock()
            updater.start(on_ready=close, wait=True)
            close.assert_not_called()
            self.assertEqual(updater.state()["phase"], "error")

    def test_manual_patch_overrides_stale_app_entry(self):
        with TemporaryDirectory() as folder:
            updater = Updater(folder, frozen=True, client=FakeClient(manifest(APP_VERSION)))
            updater.installed_path.write_text('{"app":"1.1.9"}', encoding="utf-8")
            updater.check(wait=True)
            self.assertEqual(updater.state()["phase"], "latest")


class ApplyScriptTests(unittest.TestCase):
    """Chạy script PowerShell thật trên thư mục tạm / Run the real PowerShell script on a temp folder."""
    def test_swaps_exe_and_folder(self):
        with TemporaryDirectory() as folder:
            app = Path(folder)
            (app / "Tool.exe").write_bytes(b"old")
            (app / "models" / "nom").mkdir(parents=True)
            (app / "models" / "nom" / "old.onnx").write_bytes(b"old")
            work = app / "updates" / "9"
            work.mkdir(parents=True)
            (work / "app.bin").write_bytes(b"new")
            with zipfile.ZipFile(work / "nom.zip", "w") as archive:
                archive.writestr("sub/new.onnx", b"new")
            shutil.copyfile(ROOT / "updater" / "apply_update.ps1", work / "apply_update.ps1")
            plan = work / "plan.json"
            plan.write_text(json.dumps({
                "pid": 999999, "app_dir": str(app), "exe": "khong-mo.exe", "installed": str(app / "components.json"),
                "cleanup": str(work), "log": str(app / "logs" / "update.log"), "steps": [
                    {"name": "app", "kind": "file", "since": "9", "source": str(work / "app.bin"),
                     "target": str(app / "Tool.exe")},
                    {"name": "models-nom", "kind": "zip", "since": "9", "source": str(work / "nom.zip"),
                     "target": str(app / "models" / "nom")}]}), encoding="utf-8")
            result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                     str(work / "apply_update.ps1"), "-PlanPath", str(plan)],
                                    capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertEqual((app / "Tool.exe").read_bytes(), b"new")
            self.assertEqual((app / "Tool.exe.bak").read_bytes(), b"old")
            self.assertEqual(sorted(p.name for p in (app / "models" / "nom").rglob("*.onnx")), ["new.onnx"])
            self.assertFalse(work.exists())
            installed = read_installed(app / "components.json", "x")
            self.assertEqual((installed["app"], installed["models-nom"]), ("9", "9"))
            self.assertIn("Cập nhật xong", (app / "logs" / "update.log").read_text(encoding="utf-8"))


class ReleaseToolTests(unittest.TestCase):
    def test_builds_cumulative_manifest(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "app.exe").write_bytes(b"exe")
            (base / "rt" / "lib").mkdir(parents=True)
            (base / "rt" / "lib" / "a.dll").write_bytes(b"dll")
            previous = base / "old.json"
            previous.write_text(json.dumps(manifest(APP_VERSION)), encoding="utf-8")
            out = make_release.main([APP_VERSION, "--exe", str(base / "app.exe"), "--zip", f"runtime={base / 'rt'}",
                                     "--previous", str(previous), "--output", str(base / "out")])
            version, items = load_manifest((out / "manifest.json").read_text(encoding="utf-8"))
            names = {item.name: item for item in items}
            self.assertEqual(set(names), {"app", "runtime", "models-nom-onnx"})
            self.assertEqual(names["models-nom-onnx"].url, "https://example.test/nom.zip")
            self.assertTrue(names["runtime"].url.endswith(f"/v{APP_VERSION}/runtime.zip"))
            with zipfile.ZipFile(out / "runtime.zip") as archive:
                self.assertEqual(archive.namelist(), ["lib/a.dll"])

    def test_version_must_match_app(self):
        with self.assertRaises(SystemExit):
            make_release.main(["99.0", "--exe", __file__, "--output", "unused"])


if __name__ == "__main__":
    unittest.main()
