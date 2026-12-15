"""Luồng cập nhật cho giao diện / Update workflow driven by the UI.

Các pha / Phases: idle → checking → latest | available | error
                  available → downloading → applying (ứng dụng đóng, script thay tệp / app closes, script swaps files).
"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import threading

from common.paths import APP_DIR, FROZEN, RESOURCE_DIR
from updater import github
from updater.manifest import INSTALLED_NAME, load_manifest, pending, read_installed, write_installed
from updater.version import APP_VERSION, EXE_NAME

SCRIPT_NAME = "apply_update.ps1"
_NO_WINDOW = 0x08000000 | 0x00000008 | 0x00000200  # CREATE_NO_WINDOW | DETACHED_PROCESS | NEW_PROCESS_GROUP


def size_text(size):
    # Hiển thị dung lượng dễ đọc / Human-readable size.
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class Updater:
    def __init__(self, app_dir=APP_DIR, frozen=FROZEN, client=github, launcher=subprocess.Popen):
        self._app_dir = Path(app_dir)
        self._frozen = frozen
        self._client = client
        self._launch = launcher
        self._lock = threading.Lock()
        self._plan = None
        self._state = {"phase": "idle", "message": "", "current": APP_VERSION, "latest": "",
                       "notes": "", "total": 0, "done": 0}

    @property
    def installed_path(self):
        return self._app_dir / INSTALLED_NAME

    def state(self):
        with self._lock:
            return dict(self._state)

    def _set(self, **values):
        with self._lock:
            self._state.update(values)

    def _busy(self):
        return self.state()["phase"] in ("checking", "downloading", "applying")

    # --- Kiểm tra / Check -------------------------------------------------
    def check(self, wait=False):
        if self._busy():
            return False
        self._set(phase="checking", message="Đang kiểm tra bản mới…", done=0, total=0)
        worker = threading.Thread(target=self._check, daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _check(self):
        try:
            release = self._client.latest_release()
            version, components = load_manifest(self._client.fetch_manifest(release))
            installed = read_installed(self.installed_path, APP_VERSION)
            todo = pending(components, installed)
        except Exception as exc:
            # 404: kho chưa có Release nào / 404: the repository has no release yet.
            if getattr(exc, "code", None) == 404:
                self._set(phase="latest", message=f"Chưa có bản phát hành nào; đang dùng {APP_VERSION}.")
            else:
                self._set(phase="error", message=f"Không kiểm tra được bản mới: {exc}")
            return
        if not todo:
            self._plan = None
            self._set(phase="latest", latest=version, message=f"Đang dùng bản mới nhất ({APP_VERSION}).")
            return
        self._plan = (version, todo)
        total = sum(item.size for item in todo)
        names = ", ".join(item.name for item in todo)
        self._set(phase="available", latest=version, total=total, notes=str(release.get("body") or "")[:2000],
                  message=f"Có bản {version}: cần tải {size_text(total)} ({names}).")

    # --- Tải và áp dụng / Download and apply ------------------------------
    def start(self, on_ready, wait=False):
        if self.state()["phase"] != "available" or not self._plan:
            return False
        if not self._frozen:
            self._set(message="Chỉ cập nhật được bản đã cài đặt (EXE), không phải khi chạy từ mã nguồn.")
            return False
        self._set(phase="downloading", done=0, message="Đang tải bản cập nhật…")
        worker = threading.Thread(target=self._download, args=(on_ready,), daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _download(self, on_ready):
        version, todo = self._plan
        folder = self._app_dir / "updates" / version
        finished = 0
        steps = []
        try:
            for item in todo:
                def progress(done, base=finished):
                    self._set(done=base + done)
                path = self._client.download(item, folder, progress)
                finished += item.size
                steps.append({"name": item.name, "kind": item.kind, "since": item.since,
                              "source": str(path), "target": str(self._app_dir / Path(item.target))})
            plan = self._write_plan(folder, steps)
            self._set(phase="applying", done=finished, message="Đang đóng ứng dụng để cài bản mới…")
            self._launch(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", str(folder / SCRIPT_NAME), "-PlanPath", str(plan)],
                         creationflags=_NO_WINDOW, close_fds=True)
        except Exception as exc:
            self._set(phase="error", message=f"Chưa cập nhật được: {exc}")
            return
        on_ready()

    def _write_plan(self, folder, steps):
        # Ghi mốc phiên bản trước khi thay tệp / Record the baseline before files change.
        installed = read_installed(self.installed_path, APP_VERSION)
        write_installed(self.installed_path, installed)
        # Chép script ra ngoài _MEIPASS vì thư mục đó mất khi EXE thoát.
        # Copy the script out of _MEIPASS, which is removed when the EXE exits.
        shutil.copyfile(RESOURCE_DIR / "updater" / SCRIPT_NAME, folder / SCRIPT_NAME)
        plan = folder / "plan.json"
        plan.write_text(json.dumps({
            "pid": os.getpid(), "app_dir": str(self._app_dir), "exe": EXE_NAME,
            "installed": str(self.installed_path), "cleanup": str(folder),
            "log": str(self._app_dir / "logs" / "update.log"), "steps": steps,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return plan
