"""Gọi GitHub Release và tải tệp / GitHub Release calls and downloads."""
from urllib.request import Request, urlopen
import hashlib
import json

from updater.version import MANIFEST_NAME, REPO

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
    """Tải manifest.json đính kèm Release / Download the manifest asset of a release."""
    for asset in release.get("assets", []):
        if asset.get("name") == MANIFEST_NAME:
            with _get(asset["browser_download_url"], opener) as response:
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
    try:
        with _get(component.url, opener) as response, partial.open("wb") as output:
            while True:
                if cancelled and cancelled():
                    raise InterruptedError("Đã hủy tải bản cập nhật.")
                block = response.read(CHUNK)
                if not block:
                    break
                output.write(block)
                digest.update(block)
                done += len(block)
                if progress:
                    progress(done)
        if done != component.size or digest.hexdigest() != component.sha256:
            raise ValueError(f"Tệp {component.name} tải về bị hỏng (sai kích thước hoặc SHA-256).")
        partial.replace(final)
        return final
    finally:
        partial.unlink(missing_ok=True)
