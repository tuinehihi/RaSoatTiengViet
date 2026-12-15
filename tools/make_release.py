"""Đóng gói tệp cho một GitHub Release / Package the assets of a GitHub Release.

Ví dụ / Example:
  python tools/make_release.py 1.1.7 --exe RaSoatTiengViet.exe --zip models/bartpho --previous manifest_cu.json
  python tools/make_release.py 1.1.7 --exe RaSoatTiengViet.exe --zip runtime=C:/build/setup-runtime

Kết quả ở dist/release/v<phiên bản>/: EXE, các .zip và manifest.json. Tải tất cả lên Release có tag v<phiên bản>.
Output goes to dist/release/v<version>/: the EXE, zips and manifest.json. Upload them all to release tag v<version>.
Manifest cộng dồn: thành phần không đóng gói lại giữ nguyên liên kết cũ từ --previous.
The manifest is cumulative: components not rebuilt keep their old links from --previous.
"""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
# Cho phép chạy trực tiếp từ thư mục tools / Allow running this script directly from tools/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from updater.manifest import load_manifest, parse_version
from updater.version import APP_VERSION, EXE_NAME, MANIFEST_NAME, REPO

ROOT = Path(__file__).resolve().parents[1]
# Giới hạn mỗi tệp đính kèm của GitHub là 2 GiB / GitHub caps each release asset at 2 GiB.
ASSET_LIMIT = 2 * 1024 ** 3 - 1


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def zip_folder(source, output):
    # Model đã nén sẵn nên lưu thẳng; runtime thì nén / Models are stored as-is; other folders are deflated.
    method = zipfile.ZIP_STORED if "model" in output.stem else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(output, "w", method, allowZip64=True) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and ".cache" not in path.relative_to(source).parts:
                archive.write(path, path.relative_to(source).as_posix())


def component(name, kind, target, version, path):
    size = path.stat().st_size
    if size > ASSET_LIMIT:
        raise SystemExit(f"{path.name} nặng {size / 1024 ** 3:.2f} GB, vượt giới hạn 2 GB của GitHub. Hãy tách nhỏ.")
    return name, {"kind": kind, "target": target, "since": version, "size": size, "sha256": sha256(path),
                  "url": f"https://github.com/{REPO}/releases/download/v{version}/{path.name}"}


def parse_zip(spec):
    # "đích=nguồn" hoặc chỉ "đích" (nguồn trong dự án) / "target=source", or "target" inside the project.
    target, _, source = spec.partition("=")
    target = target.strip().replace("\\", "/").strip("/")
    return target, Path(source) if source else ROOT / target


def build(args):
    version = args.version.lstrip("v")
    parse_version(version)
    if parse_version(version) != parse_version(APP_VERSION):
        raise SystemExit(f"APP_VERSION trong updater/version.py là {APP_VERSION}, khác {version}. Hãy cập nhật trước khi build EXE.")
    output = Path(args.output or ROOT / "dist" / "release" / f"v{version}")
    output.mkdir(parents=True, exist_ok=True)
    components = {}
    if args.previous:
        _, old = load_manifest(Path(args.previous).read_text(encoding="utf-8"))
        components = {item.name: {"kind": item.kind, "target": item.target, "since": item.since,
                                  "size": item.size, "sha256": item.sha256, "url": item.url} for item in old}
    exe = output / EXE_NAME
    exe.write_bytes(Path(args.exe).read_bytes())
    name, item = component("app", "file", EXE_NAME, version, exe)
    components[name] = item
    for spec in args.zip:
        target, source = parse_zip(spec)
        if not source.is_dir():
            raise SystemExit(f"Không thấy thư mục {source}.")
        name = target.replace("/", "-")
        archive = output / f"{name}.zip"
        print(f"Nén {source} -> {archive.name}…")
        zip_folder(source, archive)
        components[name] = component(name, "zip", target, version, archive)[1]
    manifest = {"version": version, "components": components}
    load_manifest(manifest)  # tự kiểm tra / self-check
    (output / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Xong: {output}")
    print(f"Tạo Release tag v{version} tại https://github.com/{REPO}/releases/new và đính kèm mọi tệp trong thư mục trên.")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="phiên bản phát hành, ví dụ 1.1.7")
    parser.add_argument("--exe", required=True, help="tệp EXE đã build")
    parser.add_argument("--zip", action="append", default=[], help="thư mục cần đóng gói: đích[=nguồn]")
    parser.add_argument("--previous", help="manifest.json của bản trước để giữ thành phần cũ")
    parser.add_argument("--output", help="thư mục kết quả")
    return build(parser.parse_args(argv))


if __name__ == "__main__":
    main()
