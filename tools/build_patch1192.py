"""Run python tools/build_patch1192.py PATH_TO_ISCC with v1.1.8 and v1.1.9.2 assets in dist/release."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "dist/release"
OUTPUT = RELEASE / "v1.1.9.2"


def verify(path, item):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"Unexpected SHA-256: {path}")


def build():
    (ROOT / "build").mkdir(exist_ok=True)
    manifest = json.loads((OUTPUT / "manifest-v2.json").read_text(encoding="utf8"))
    if manifest["version"] != "1.1.9.2":
        raise ValueError("Wrong release")
    for item in manifest["components"].values():
        if item["kind"] == "file":
            verify(OUTPUT / item["target"], item)
            continue
        with tempfile.TemporaryFile(dir=ROOT / "build") as joined:
            for part in item.get("parts", [item]):
                asset = RELEASE / "/".join(part["url"].split("/")[-2:])
                verify(asset, part)
                with asset.open("rb") as src:
                    shutil.copyfileobj(src, joined, 4 << 20)
            with zipfile.ZipFile(joined) as archive:
                item["files"] = {i.filename: i.file_size for i in archive.infolist()
                                 if not i.is_dir() and not i.filename.endswith((".md", ".gitattributes"))}
    (ROOT / "build/patch-inventory.json").write_text(json.dumps(manifest), encoding="utf8")
    subprocess.run([sys.argv[1], "/Qp", "installer/Universal1192.iss"], cwd=ROOT, check=True)


if __name__ == "__main__":
    build()
