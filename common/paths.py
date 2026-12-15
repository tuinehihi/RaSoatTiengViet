"""Đường dẫn dùng chung / Shared filesystem locations.

APP_DIR: thư mục ghi được (models, logs, từ điển cá nhân); cạnh tệp EXE khi đóng gói.
         Writable app folder (models, logs, personal dictionary); next to the EXE when frozen.
RESOURCE_DIR: tài nguyên chỉ đọc đi kèm (ui, assets, data, mã worker); thư mục _MEIPASS khi đóng gói.
              Bundled read-only resources (ui, assets, data, worker code); _MEIPASS when frozen.
"""
from pathlib import Path
import sys

FROZEN = getattr(sys, "frozen", False)
# Gốc dự án khi chạy từ mã nguồn / Project root when running from source.
_SOURCE_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else _SOURCE_ROOT
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)) if FROZEN else _SOURCE_ROOT
