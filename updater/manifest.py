"""Manifest bản phát hành và so phiên bản / Release manifest and version comparison.

Manifest mẫu / Example manifest:
{"version": "1.1.7", "components": {
   "app": {"kind": "file", "target": "RaSoatTiengViet.exe", "since": "1.1.7",
           "url": "https://github.com/.../RaSoatTiengViet.exe", "sha256": "...", "size": 37679322},
   "model-bartpho": {"kind": "zip", "target": "models/bartpho", "since": "1.1.7", ...}}}

"since" là phiên bản lần cuối thành phần thay đổi; manifest cộng dồn nên chỉ cần đọc bản mới nhất.
"since" is the version where the component last changed; manifests are cumulative, so only the latest is read.
"""
from dataclasses import dataclass
from pathlib import PurePosixPath
import json
import re

KINDS = ("file", "zip")
# Tệp ghi phiên bản từng thành phần đã cài / Records the installed version of each component.
INSTALLED_NAME = "components.json"
_SHA = re.compile(r"^[0-9a-f]{64}$")


def parse_version(text):
    """'v1.2.3' -> (1, 2, 3); sai định dạng thì báo lỗi / raises on malformed input."""
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    if not match:
        raise ValueError(f"Phiên bản không hợp lệ: {text!r}")
    parts = [int(part) for part in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()  # 1.2.0 == 1.2
    return tuple(parts)


def is_newer(candidate, current):
    return parse_version(candidate) > parse_version(current)


@dataclass(frozen=True)
class Component:
    """Một tệp tải về: EXE hoặc gói zip thay cả thư mục / One download: the EXE or a zip replacing a folder."""
    name: str
    kind: str
    target: str
    since: str
    url: str
    sha256: str
    size: int


def _safe_target(target):
    # Chỉ cho đường dẫn tương đối trong thư mục ứng dụng / Only relative paths inside the app folder.
    path = PurePosixPath(str(target).replace("\\", "/"))
    if not path.parts or path.is_absolute() or ".." in path.parts or ":" in path.parts[0]:
        raise ValueError(f"Đích cập nhật không an toàn: {target!r}")
    return path.as_posix()


def load_manifest(data):
    """Kiểm tra và đọc manifest / Validate and parse a manifest dict -> (version, [Component])."""
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    version = data["version"]
    parse_version(version)
    components = []
    for name, item in sorted(data.get("components", {}).items()):
        kind = item["kind"]
        sha = str(item["sha256"]).lower()
        if kind not in KINDS or not _SHA.match(sha) or not str(item["url"]).startswith("https://"):
            raise ValueError(f"Thành phần {name!r} trong manifest không hợp lệ.")
        if is_newer(item["since"], version):
            raise ValueError(f"Thành phần {name!r} mới hơn chính bản phát hành.")
        components.append(Component(name, kind, _safe_target(item["target"]), item["since"],
                                    item["url"], sha, int(item["size"])))
    if not any(item.kind == "file" and item.name == "app" for item in components):
        raise ValueError("Manifest thiếu thành phần 'app'.")
    return version, components


def read_installed(path, base_version):
    """Đọc components.json; lần đầu coi mọi thành phần ở base_version.
    Read components.json; on first use every component is assumed to be at base_version."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("_base", base_version)
    return data


def write_installed(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def pending(components, installed):
    """Các thành phần mới hơn bản đang có / Components newer than what is installed."""
    base = installed.get("_base", "0")
    return [item for item in components if is_newer(item.since, installed.get(item.name, base))]
