"""Gọi GitHub Release và tải tệp / GitHub Release calls and downloads."""
from urllib.request import Request, urlopen
import hashlib
import json

from updater.version import MANIFEST_NAME, MANIFEST_V2_NAME, REPO

API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
# Tên client chung, không kèm thông tin người dùng / Generic client name, no user details.
HEADERS = {"User-Agent": "RaSoatTiengViet-updater", "Accept": "application/vnd.github+json"}
CHUNK = 1 << 20
TIMEOUT = 30


def _get(url, opener=urlopen):
    return opener(Request(url, headers=HEADERS), timeout=TIMEOUT)


def latest_release(opener=urlopen):
    """Bản Release mới nhất (bỏ qua bản nháp, bản thử) / Latest non-draft, non-prerelease release."""
    with _get(API_LATEST, opener) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_manifest(release, opener=urlopen):
    """Tải manifest-v2.json, không có thì manifest.json / Download manifest-v2.json, else manifest.json."""
    assets = {asset.get("name"): asset for asset in release.get("assets", [])}
    for name in (MANIFEST_V2_NAME, MANIFEST_NAME):
        if name in assets:
            with _get(assets[name]["browser_download_url"], opener) as response:
                return json.loads(response.read().decode("utf-8"))
    raise LookupError("Bản phát hành chưa có manifest.json.")


def download(component, folder, progress=None, cancelled=None, opener=urlopen):
    """Tải một thành phần vào folder, kiểm kích thước và SHA-256.
    Download one component into folder, verifying size and SHA-256. Returns the final path."""
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"{component.name}.{'zip' if component.kind == 'zip' else 'bin'}"
    partial = final.with_suffix(final.suffix + ".part")
    digest = hashlib.sha256()
    done = 0
    # Tệp chia nhỏ: tải lần lượt rồi nối vào một tệp / Split asset: download each part, appending to one file.
    pieces = component.parts or ((component.url, None, None),)
    try:
        with partial.open("wb") as output:
            for url, part_sha, part_size in pieces:
                piece = hashlib.sha256()
                start = done
                with _get(url, opener) as response:
                    while True:
                        if cancelled and cancelled():
                            raise InterruptedError("Đã hủy tải bản cập nhật.")
                        block = response.read(CHUNK)
                        if not block:
                            break
                        output.write(block)
                        digest.update(block)
                        piece.update(block)
                        done += len(block)
                        if progress:
                            progress(done)
                if part_sha and (done - start != part_size or piece.hexdigest() != part_sha):
                    raise ValueError(f"Một phần của {component.name} tải về bị hỏng.")
        if done != component.size or digest.hexdigest() != component.sha256:
            raise ValueError(f"Tệp {component.name} tải về bị hỏng (sai kích thước hoặc SHA-256).")
        partial.replace(final)
        return final
    finally:
        partial.unlink(missing_ok=True)
