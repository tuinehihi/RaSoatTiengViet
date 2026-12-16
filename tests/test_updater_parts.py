"""Kiểm tra tệp chia nhỏ, xóa thành phần cũ và cài model từ bộ cài.
Tests for split assets, retired-component removal and installer-side model install."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
import io
import json
import subprocess
import unittest
import zipfile

from updater import github
from updater.manifest import load_manifest, read_installed, removals
from updater.service import Updater, local_notice
from updater.version import APP_VERSION
from tools import make_release
from tests.test_updater import FakeClient, manifest, sha

ROOT = Path(__file__).resolve().parents[1]


def split_component(data, parts):
    # Thành phần models/gguf chia thành nhiều phần / A models/gguf component split into parts.
    whole = b"".join(parts)
    return {"kind": "zip", "target": "models/gguf", "since": "9.0.0", "size": len(whole), "sha256": sha(whole),
            "url": "https://example.test/g.zip.001",
            "parts": [{"url": f"https://example.test/g.zip.{index:03d}", "sha256": sha(part), "size": len(part)}
                      for index, part in enumerate(parts, 1)]}


class ManifestPartsTests(unittest.TestCase):
    def test_parts_and_removals_parse(self):
        data = manifest(**{"models-gguf": split_component(None, [b"ab", b"c"])})
        data["remove"] = ["models/bartpho"]
        _, items = load_manifest(data)
        gguf = next(item for item in items if item.name == "models-gguf")
        self.assertEqual([size for *_, size in gguf.parts], [2, 1])
        self.assertEqual(removals(data), ["models/bartpho"])
        data["remove"] = ["../ngoai"]
        with self.assertRaises(ValueError):
            removals(data)

    def test_parts_total_must_match(self):
        bad = split_component(None, [b"ab", b"c"])
        bad["size"] = 9
        with self.assertRaises(ValueError):
            load_manifest(manifest(**{"models-gguf": bad}))

    def test_download_joins_parts_and_checks_each(self):
        parts = [b"ab", b"c"]
        _, items = load_manifest(manifest(**{"models-gguf": split_component(None, parts)}))
        gguf = next(item for item in items if item.name == "models-gguf")
        served = {f"https://example.test/g.zip.{i:03d}": part for i, part in enumerate(parts, 1)}
        opener = lambda request, timeout: io.BytesIO(served[request.full_url])
        with TemporaryDirectory() as folder:
            path = github.download(gguf, Path(folder), opener=opener)
            self.assertEqual(path.read_bytes(), b"abc")
            served["https://example.test/g.zip.002"] = b"x"
            with self.assertRaises(ValueError):
                github.download(gguf, Path(folder) / "hong", opener=opener)

    def test_prefers_manifest_v2(self):
        release = {"assets": [{"name": "manifest.json", "browser_download_url": "https://x/old"},
                              {"name": "manifest-v2.json", "browser_download_url": "https://x/new"}]}
        opener = lambda request, timeout: io.BytesIO(json.dumps({"url": request.full_url}).encode())
        self.assertEqual(github.fetch_manifest(release, opener=opener)["url"], "https://x/new")


class ServiceRemovalTests(unittest.TestCase):
    def test_same_version_with_retired_folder_is_available(self):
        launched = []
        with TemporaryDirectory() as folder:
            (Path(folder) / "models" / "bartpho").mkdir(parents=True)
            data = manifest(APP_VERSION)
            data["remove"] = ["models/bartpho", "models/khong-co"]
            updater = Updater(folder, frozen=True, client=FakeClient(data),
                              launcher=lambda args, **kw: launched.append(args))
            updater.check(wait=True)
            state = updater.state()
            self.assertEqual(state["phase"], "available")
            self.assertIn("cần bổ sung", state["message"])
            self.assertIn("models/bartpho", state["message"])
            self.assertTrue(updater.start(on_ready=lambda: None, wait=True))
            plan = json.loads((Path(folder) / "updates" / APP_VERSION / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(plan["steps"], [])
            self.assertEqual(plan["remove"], [str(Path(folder) / "models" / "bartpho")])

    def test_local_notice_without_network(self):
        with TemporaryDirectory() as folder:
            self.assertTrue(local_notice(folder))
            app = Path(folder)
            for path in ("tools/llama.cpp/llama-server.exe", "models/nrl-spell-onnx/config.json", "models/gguf/q.gguf"):
                (app / path).parent.mkdir(parents=True, exist_ok=True)
                (app / path).write_bytes(b"x")
            self.assertEqual(local_notice(folder), "")
            (app / "models" / "bartpho").mkdir()
            self.assertTrue(local_notice(folder))


class ReleaseSplitTests(unittest.TestCase):
    def test_splits_large_zip_and_keeps_legacy_manifest_clean(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "app.exe").write_bytes(b"exe")
            (base / "g").mkdir()
            (base / "g" / "q.gguf").write_bytes(bytes(range(256)) * 40)
            (base / "p").mkdir()
            (base / "p" / "config.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(make_release, "ASSET_LIMIT", 4000), mock.patch.object(make_release, "PART_SIZE", 3000):
                out = make_release.main([APP_VERSION, "--exe", str(base / "app.exe"), "--output", str(base / "out"),
                                         "--zip", f"models/gguf={base / 'g'}", "--zip", f"models/p={base / 'p'}@1.0",
                                         "--remove", "models/bartpho"])
            v2 = json.loads((out / "manifest-v2.json").read_text(encoding="utf-8"))
            legacy = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(v2["components"]["models-gguf"]["parts"]), 4)
            self.assertEqual(v2["components"]["models-p"]["since"], "1.0")
            self.assertEqual(v2["remove"], ["models/bartpho"])
            self.assertNotIn("models-gguf", legacy["components"])
            self.assertNotIn("remove", legacy)
            self.assertFalse((out / "models-gguf.zip").exists())
            joined = b"".join((out / f"models-gguf.zip.{i:03d}").read_bytes() for i in range(1, 5))
            self.assertEqual(sha(joined), v2["components"]["models-gguf"]["sha256"])


class InstallerModeTests(unittest.TestCase):
    """Chạy apply_update.ps1 ở chế độ bộ cài / Run apply_update.ps1 in installer mode."""
    def run_script(self, source, app):
        return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               str(ROOT / "updater" / "apply_update.ps1"), "-Source", str(source), "-AppDir", str(app)],
                              capture_output=True, timeout=120)

    def test_joins_parts_installs_models_and_removes_retired(self):
        with TemporaryDirectory() as folder:
            source, app = Path(folder) / "src", Path(folder) / "app"
            source.mkdir()
            (app / "models" / "bartpho").mkdir(parents=True)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("q.gguf", b"gguf" * 100)
            whole = buffer.getvalue()
            parts = [whole[:150], whole[150:]]
            for index, part in enumerate(parts, 1):
                (source / f"g.zip.{index:03d}").write_bytes(part)
            data = manifest(**{"models-gguf": split_component(None, parts)})
            data["components"]["models-nom-onnx"]["target"] = "models/nom-onnx"
            data["remove"] = ["models/bartpho"]
            # nom không có tệp nhưng chưa cài: phải báo thiếu / nom has no file and is not installed: must fail.
            (source / "manifest-v2.json").write_text(json.dumps(data), encoding="utf-8")
            failed = self.run_script(source, app)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("nom.zip", (app / "logs" / "install.log").read_text(encoding="utf-8"))
            (app / "models" / "nom-onnx").mkdir(parents=True)  # đã có sẵn thì bỏ qua / present: skipped
            result = self.run_script(source, app)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertEqual((app / "models" / "gguf" / "q.gguf").read_bytes(), b"gguf" * 100)
            self.assertFalse((app / "models" / "bartpho").exists())
            self.assertFalse((app / "updates").exists())
            self.assertEqual(read_installed(app / "components.json", "x")["models-gguf"], "9.0.0")


if __name__ == "__main__":
    unittest.main()
