"""Phiên bản ứng dụng / Application version.

Tăng APP_VERSION cùng PackageVersion trong installer/RaSoatTiengViet.iss khi phát hành.
Bump APP_VERSION together with PackageVersion in installer/RaSoatTiengViet.iss on release.
"""

APP_VERSION = "1.1.9.2"
# Kho công khai chứa các bản Release / Public repository hosting the releases.
REPO = "tuinehihi/RaSoatTiengViet"
# Tên tệp manifest đính kèm mỗi Release / Manifest asset name attached to each release.
MANIFEST_NAME = "manifest.json"
# Manifest có tệp chia nhỏ và danh sách xóa, chỉ bản ≥1.1.8 đọc / Split parts and removals, read by ≥1.1.8.
MANIFEST_V2_NAME = "manifest-v2.json"
# Tên EXE sau khi cài / Installed executable name.
EXE_NAME = "RaSoatTiengViet.exe"
