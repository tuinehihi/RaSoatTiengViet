"""Đóng gói tệp cho một GitHub Release / Package the assets of a GitHub Release.

Ví dụ / Example:
  python tools/make_release.py 1.1.7 --exe RaSoatTiengViet.exe --zip models/bartpho --previous manifest_cu.json
  python tools/make_release.py 1.1.7 --exe RaSoatTiengViet.exe --zip runtime=C:/build/setup-runtime

  python tools/make_release.py 1.1.8 --exe RaSoatTiengViet.exe --zip models/gguf --remove models/bartpho --previous v1.1.7/manifest.json

Kết quả ở dist/release/v<phiên bản>/: EXE, các .zip (zip >1,9 GB chia thành .zip.001, .zip.002…), manifest.json
(dạng cũ cho bản ≤1.1.7) và manifest-v2.json. Tải tất cả lên Release có tag v<phiên bản>; bộ cài dùng lại các zip models-*.
Output goes to dist/release/v<version>/: the EXE, zips (zips over 1.9 GB split into .zip.001, .zip.002…), manifest.json
(old shape for ≤1.1.7) and manifest-v2.json. Upload them all to release tag v<version>; the installer reuses the models-* zips.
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
from updater.version import APP_VERSION, EXE_NAME, MANIFEST_NAME, MANIFEST_V2_NAME, REPO

ROOT = Path(__file__).resolve().parents[1]
# Giới hạn mỗi tệp đính kèm của GitHub là 2 GiB / GitHub caps each release asset at 2 GiB.
ASSET_LIMIT = 2 * 1024 ** 3 - 1
# Cỡ mỗi phần khi chia nhỏ / Size of each part when splitting.
PART_SIZE = 1900 * 1024 ** 2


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


def url(version, path):
    return f"https://github.com/{REPO}/releases/download/v{version}/{path.name}"


def split(path, part_size=PART_SIZE):
    """Chia tệp thành .001, .002… rồi xóa tệp gốc / Split into .001, .002… and delete the original."""
    parts = []
    with path.open("rb") as stream:
        for index in range(1, 1000):
            block = stream.read(part_size)
            if not block:
                break
            part = path.with_name(f"{path.name}.{index:03d}")
            part.write_bytes(block)
            parts.append(part)
    path.unlink()
    return parts


def component(name, kind, target, version, path):
    size = path.stat().st_size
    item = {"kind": kind, "target": target, "since": version, "size": size, "sha256": sha256(path),
            "url": url(version, path)}
    if size > ASSET_LIMIT:
        # Quá 2 GB: chia nhỏ, chỉ manifest-v2 dùng được / Over 2 GB: split; only manifest-v2 can use it.
        parts = split(path, PART_SIZE)
        item["url"] = url(version, parts[0])
        item["parts"] = [{"url": url(version, part), "sha256": sha256(part), "size": part.stat().st_size}
                         for part in parts]
    return name, item


def parse_zip(spec):
    # "đích[=nguồn][@since]": since là bản thành phần đổi lần cuối (mặc định bản đang phát hành).
    # "target[=source][@since]": since is the version the component last changed (default: this release).
    spec, _, since = spec.partition("@")
    target, _, source = spec.partition("=")
    target = target.strip().replace("\\", "/").strip("/")
    return target, Path(source) if source else ROOT / target, since.strip() or None


def build(args):
    version = args.version.lstrip("v")
    parse_version(version)
    if parse_version(version) != parse_version(APP_VERSION):
        raise SystemExit(f"APP_VERSION trong updater/version.py là {APP_VERSION}, khác {version}. Hãy cập nhật trước khi build EXE.")
    output = Path(args.output or ROOT / "dist" / "release" / f"v{version}")
    output.mkdir(parents=True, exist_ok=True)
    components, remove = {}, []
    if args.previous:
        old = json.loads(Path(args.previous).read_text(encoding="utf-8"))
        load_manifest(old)  # kiểm tra / validate
        components, remove = dict(old["components"]), list(old.get("remove", ()))
    exe = output / EXE_NAME
    exe.write_bytes(Path(args.exe).read_bytes())
    name, item = component("app", "file", EXE_NAME, version, exe)
    components[name] = item
    for spec in args.zip:
        target, source, since = parse_zip(spec)
        if not source.is_dir():
            raise SystemExit(f"Không thấy thư mục {source}.")
        name = target.replace("/", "-")
        archive = output / f"{name}.zip"
        print(f"Nén {source} -> {archive.name}…")
        zip_folder(source, archive)
        item = component(name, "zip", target, version, archive)[1]
        if since:
            parse_version(since)
            item["since"] = since
        components[name] = item
    for target in args.remove:
        target = target.strip().replace("\\", "/").strip("/")
        if target not in remove:
            remove.append(target)
        components = {name: item for name, item in components.items() if item["target"] != target}
    manifest = {"version": version, "components": components, "remove": remove}
    # Bản ≤1.1.7 không hiểu "parts": bỏ các thành phần chia nhỏ / ≤1.1.7 clients lack "parts": drop split ones.
    legacy = {"version": version, "components": {name: item for name, item in components.items() if "parts" not in item}}
    for name, data in ((MANIFEST_V2_NAME, manifest), (MANIFEST_NAME, legacy)):
        load_manifest(data)  # tự kiểm tra / self-check
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Xong: {output}")
    print(f"Tạo Release tag v{version} tại https://github.com/{REPO}/releases/new và đính kèm mọi tệp trong thư mục trên.")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="phiên bản phát hành, ví dụ 1.1.7")
    parser.add_argument("--exe", required=True, help="tệp EXE đã build")
    parser.add_argument("--zip", action="append", default=[], help="thư mục cần đóng gói: đích[=nguồn]")
    parser.add_argument("--remove", action="append", default=[], help="thư mục không còn dùng, xóa khi cập nhật")
    parser.add_argument("--previous", help="manifest-v2.json (hoặc manifest.json) của bản trước để giữ thành phần cũ")
    parser.add_argument("--output", help="thư mục kết quả")
    return build(parser.parse_args(argv))


if __name__ == "__main__":
    main()
